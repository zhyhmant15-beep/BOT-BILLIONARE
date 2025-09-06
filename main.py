# main.py
from __future__ import annotations

import asyncio
import logging
import sys

from src.config import Settings

# Опциональные импорты — если какого-то модуля нет, просто пропустим соответствующий воркер
try:
    from src.storage import Database
except Exception:  # noqa: BLE001
    Database = None  # type: ignore

try:
    from src.pump_portal_ws import PumpPortalStream
except Exception:  # noqa: BLE001
    PumpPortalStream = None  # type: ignore

try:
    from src.cex_watchers import CexWatcher
except Exception:  # noqa: BLE001
    CexWatcher = None  # type: ignore

try:
    from src.analyzer import Analyzer
except Exception:  # noqa: BLE001
    Analyzer = None  # type: ignore

try:
    from src.traders.bonkbot import BonkBotTrader
except Exception:  # noqa: BLE001
    BonkBotTrader = None  # type: ignore


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

log = logging.getLogger("main")


async def main() -> None:
    # 1) Конфиг
    settings = Settings.from_yaml("config.yaml")

    # Просто информативный лог про Telegram
    tg_ok = bool(settings.telegram.bot_token and settings.telegram.chat_id)
    log.info("Telegram notifier available=%s", tg_ok)

    # 2) База (если модуль есть)
    db = None
    if Database is not None:
        try:
            db = Database(settings.data.db_url, echo=settings.data.echo_sql)
        except Exception as e:  # noqa: BLE001
            log.warning("DB init error: %s", e)
    else:
        log.warning("src.storage.Database не найден — работа без БД")

    # 3) Watchlist общий для потоков
    watchlist: set[str] = set()

    # 4) Задачи
    tasks: list[asyncio.Task] = []

    # Pump.fun поток
    if PumpPortalStream is not None:
        try:
            pump = PumpPortalStream(settings, db, watchlist)  # db может быть None — код внутри должен терпимо относиться
            tasks.append(asyncio.create_task(pump.run(), name="pumpportal"))
        except Exception as e:  # noqa: BLE001
            log.exception("PumpPortal init/run error: %s", e)
    else:
        log.warning("src.pump_portal_ws.PumpPortalStream не найден — поток Pump.fun отключён")

    # CEX watcher
    if CexWatcher is not None:
        try:
            cex = CexWatcher(settings, db)
            tasks.append(asyncio.create_task(cex.run(), name="cex_watcher"))
        except Exception as e:  # noqa: BLE001
            log.exception("CEX watcher init/run error: %s", e)

    # Analyzer
    if Analyzer is not None:
        try:
            analyzer = Analyzer(settings, db, watchlist)
            tasks.append(asyncio.create_task(analyzer.run(), name="analyzer"))
        except Exception as e:  # noqa: BLE001
            log.exception("Analyzer init/run error: %s", e)

    # BonkBot трейдер (только если включён и модуль доступен)
    if getattr(settings.bonkbot, "enabled", False):
        if BonkBotTrader is None:
            log.warning("bonkbot.enabled=true, но модуль traders.bonkbot недоступен")
        else:
            try:
                trader = BonkBotTrader(settings.bonkbot)  # внутри может быть Telethon — запускаем как фон
                tasks.append(asyncio.create_task(trader.run(), name="bonkbot"))
            except Exception as e:  # noqa: BLE001
                log.exception("BonkBot init/run error: %s", e)

    if not tasks:
        log.error("Не запущено ни одной задачи. Проверь модули/конфиг.")
        return

    # 5) Ждём все задачи
    try:
        await asyncio.gather(*tasks)
    except asyncio.CancelledError:
        pass
    except Exception as e:  # noqa: BLE001
        log.exception("Fatal error: %s", e)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Остановка по Ctrl+C")
        sys.exit(0)
