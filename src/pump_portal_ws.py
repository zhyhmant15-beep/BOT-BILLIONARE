from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Dict, Optional, Set, Union, Tuple

import httpx
import websockets

# ВАЖНО: относительные импорты из пакета src
from .config import Settings
from .rugcheck_client import RugcheckClient
from .storage import Database
from .dexscreener_client import DexscreenerClient

log = logging.getLogger("pumpportal")

MINT_RE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}(?:pump|bonk)?")

def solscan_link(mint: str) -> str:
    pure = mint.replace("pump", "").replace("bonk", "")
    return f"https://solscan.io/token/{pure}"

def pumpfun_link(mint: str) -> str:
    pure = mint.replace("pump", "").replace("bonk", "")
    return f"https://pump.fun/{pure}"

def dexs_link(pair: Optional[str], mint: str) -> str:
    if pair:
        return f"https://dexscreener.com/solana/{pair}"
    pure = mint.replace("pump", "").replace("bonk", "")
    return f"https://dexscreener.com/solana/{pure}"

class PumpPortalStream:
    """
    Получаем новые токены с Pump.fun, ждём короткую паузу,
    берём RugCheck + Dex, отправляем информативные уведомления.
    Плюс: повторная проверка RugCheck через заданный интервал.
    """

    def __init__(self, settings: Settings, db: Optional[Database], watchlist: Set[str]) -> None:
        self.ws_url = "wss://pumpportal.fun/api/data"
        self.settings = settings
        self.db = db
        self.watchlist = watchlist

        self.rug = (
            RugcheckClient(
                settings.rugcheck.base_url,
                settings.rugcheck.jwt_token,
                settings.rugcheck.timeout_seconds,
            )
            if getattr(settings, "rugcheck", None) and settings.rugcheck.enabled
            else None
        )
        self.dex = DexscreenerClient(chain_id=settings.app.chain)

        # настройки ожидания/ретраев (с дефолтами на случай отсутствия в конфиге)
        app = settings.app
        self.initial_delay = float(getattr(app, "new_token_initial_delay", 2.0))
        self.dex_retries = int(getattr(app, "dex_summary_retries", 6))
        self.dex_retry_delay = float(getattr(app, "dex_summary_retry_delay", 2.0))
        # повторная проверка RugCheck
        self.rc_recheck_after = int(getattr(settings.rugcheck, "recheck_after_seconds", 60))

    async def run(self) -> None:
        try:
            while True:
                try:
                    await self._connect_and_stream()
                except Exception as e:
                    log.exception("PumpPortal WS error: %s", e)
                await asyncio.sleep(self.settings.app.pump_ws_reconnect_delay)
        finally:
            try:
                await self.dex.aclose()
            except Exception:
                pass

    async def _connect_and_stream(self) -> None:
        async with websockets.connect(self.ws_url, ping_interval=20, ping_timeout=20) as ws:
            await ws.send(json.dumps({"method": "subscribeNewToken"}))
            log.info("Подписались на новые токены Pump.fun")

            async for msg in ws:
                try:
                    data = json.loads(msg)
                except Exception:
                    log.debug("Не удалось распарсить JSON: %s", msg[:200])
                    continue
                await self._handle_message(data)

    async def _handle_message(self, data: Dict[str, Any]) -> None:
        text = json.dumps(data, ensure_ascii=False)
        mint: Optional[str] = None
        for key in ("mint", "tokenMint", "address", "token", "ca", "contract_address"):
            v = data.get(key)
            if isinstance(v, str) and MINT_RE.match(v):
                mint = v
                break
        if mint is None:
            m = MINT_RE.search(text)
            if m:
                mint = m.group(0)

        symbol = data.get("symbol") or data.get("ticker") or None
        name = data.get("name") or None
        creator = data.get("creator") or data.get("deployer") or None

        if not mint:
            log.debug("REJECT no_mint_in_message: %s", text[:300])
            return

        # блеклисты из конфига
        bl_coins = set(self.settings.blacklists.coins or [])
        bl_devs = set(self.settings.blacklists.developers or [])
        if mint in bl_coins:
            await self._notify_reject(mint, "blacklist_coin_config", symbol, creator)
            log.info("REJECT blacklist_coin_config: %s", mint)
            return
        if creator and creator in bl_devs:
            await self._notify_reject(mint, f"blacklist_developer_config:{creator}", symbol, creator)
            log.info("REJECT blacklist_developer_config: %s (mint=%s)", creator, mint)
            return

        # небольшая пауза, чтобы Dex/RugCheck успели завестись
        if self.initial_delay > 0:
            await asyncio.sleep(self.initial_delay)

        # RugCheck (первая проверка)
        rug_status = "unknown"
        bundled = False
        if self.rug is not None and self.settings.rugcheck.enabled:
            try:
                report = await self.rug.get_report(mint)
                bundled = RugcheckClient.is_bundled(report)
                if bundled:
                    if self.db:
                        self.db.upsert_blacklist("coin", mint, reason="bundled_supply")
                        if creator:
                            self.db.upsert_blacklist("developer", creator, reason="bundled_supply")
                    await self._notify_reject(mint, "bundled_supply", symbol, creator)
                    log.info("REJECT bundled_supply: coin=%s dev=%s", mint, creator or "?")
                    return

                is_good = RugcheckClient.is_good(report)
                if self.settings.rugcheck.require_good and (is_good is False):
                    rug_status = "not_good"
                    await self._notify_reject(mint, "rugcheck_not_good", symbol, creator)
                    log.info("REJECT rugcheck_not_good: %s", mint)
                    return
                rug_status = "good" if is_good else "unknown"
            except Exception as e:
                rug_status = f"error:{e.__class__.__name__}"
                log.warning("RugCheck error for %s: %s", mint, e)

        # сохраняем токен
        if self.db:
            self.db.upsert_token(
                chain=self.settings.app.chain,
                mint=mint,
                symbol=symbol,
                name=name,
                creator=creator,
                raw=data,
            )

        # добавляем в watchlist + собираем Dex-сводку (с ретраями и несколькими источниками)
        if len(self.watchlist) < self.settings.app.max_watchlist:
            self.watchlist.add(mint)
            pair_addr, dex_summary = await self._collect_dex_summary_multi(mint)

            log.info("ACCEPT to watchlist: mint=%s symbol=%s", mint, symbol or "?")
            await self._notify_accept(mint, symbol, creator, rug_status, pair_addr, dex_summary)

            # отложенная повторная проверка RugCheck и, при изменении, follow-up
            if (self.rug is not None and self.settings.rugcheck.enabled
                and self.rc_recheck_after > 0):
                asyncio.create_task(self._delayed_rugcheck_followup(mint, symbol, creator, pair_addr))
        else:
            await self._notify_reject(mint, "watchlist_full", symbol, creator)
            log.info("REJECT watchlist_full: %s", mint)

    # ---------- RugCheck follow-up ----------
    async def _delayed_rugcheck_followup(self, mint: str, symbol: Optional[str], creator: Optional[str], pair_addr: Optional[str]):
        try:
            await asyncio.sleep(self.rc_recheck_after)
            if not self.rug:
                return
            report = await self.rug.get_report(mint)
            bundled = RugcheckClient.is_bundled(report)
            if bundled:
                if self.db:
                    self.db.upsert_blacklist("coin", mint, reason="bundled_supply_delayed")
                    if creator:
                        self.db.upsert_blacklist("developer", creator, reason="bundled_supply_delayed")
                await self._notify_reject(mint, "bundled_supply_delayed", symbol, creator)
                return

            is_good = RugcheckClient.is_good(report)
            # если стало явно not good — предупредим
            if is_good is False:
                msg = (
                    f"⚠️ <b>RugCheck update</b>\n"
                    f"mint: <code>{mint}</code>\n"
                    f"symbol: {symbol or '-'}  •  status: ❌ Not Good\n"
                    f"<a href=\"{dexs_link(pair_addr, mint)}\">Dexscreener</a> • "
                    f"<a href=\"{solscan_link(mint)}\">Solscan</a>"
                )
                await self._tg_send(msg)
        except Exception as e:
            log.debug("Delayed RugCheck followup error for %s: %s", mint, e)

    # ---------- Dex summary с несколькими источниками + ретраями ----------

    async def _collect_dex_summary_multi(self, mint: str) -> Tuple[Optional[str], Dict[str, Any]]:
        """
        Пытаемся несколько раз. На каждой попытке:
          1) token-pairs/v1/solana/{mint}
          2) latest/dex/pairs/{pairAddress} (если знаем pair)
          3) latest/dex/tokens/solana/{mint}
        Берём «лучшее из того, что есть».
        """
        best_pair = None
        best: Dict[str, Any] = {}

        for attempt in range(1, self.dex_retries + 1):
            pair_addr, snap = await self._try_sources(mint)

            # обновляем «лучшее», если появились новые поля
            if pair_addr and not best_pair:
                best_pair = pair_addr
            if (snap.get("price") and not best.get("price")) or \
               (snap.get("liq") and not best.get("liq")) or \
               (snap.get("vol5m") and not best.get("vol5m")):
                best.update({k: v for k, v in snap.items() if v not in (None, "", "-")})

            enough = (best_pair is not None) and any([
                best.get("price"),
                best.get("liq"),
                best.get("vol5m"),
            ])
            if enough:
                return best_pair, best

            if attempt < self.dex_retries:
                await asyncio.sleep(self.dex_retry_delay)

        return best_pair, best

    async def _try_sources(self, mint: str) -> Tuple[Optional[str], Dict[str, Any]]:
        pair_addr = None
        snap: Dict[str, Any] = {}

        try:
            # 1) token-pairs/v1/solana/{mint}
            pools = await self.dex.get_pools_by_token(mint)
            if pools:
                pool = pools[0]
                pair_addr = pool.get("pairAddress")
                details = await self.dex.get_pair(pair_addr) if pair_addr else {}
                pairs = (details or {}).get("pairs") or []
                if pairs:
                    p = pairs[0]
                    snap = self._extract_pair_snapshot(p)

            # 2) latest/dex/pairs/solana/{pairAddress}
            if pair_addr and not self._has_enough(snap):
                try:
                    latest_pair = await self.dex.get_latest_pair(pair_addr)
                    lpairs = (latest_pair or {}).get("pairs") or []
                    if lpairs:
                        snap2 = self._extract_pair_snapshot(lpairs[0])
                        if self._is_better(snap, snap2):
                            snap = snap2
                except Exception:
                    pass

            # 3) latest/dex/tokens/solana/{mint}
            if not self._has_enough(snap):
                try:
                    latest_token = await self.dex.get_latest_token(mint)
                    tpairs = (latest_token or {}).get("pairs") or []
                    if tpairs:
                        # берём первую активную
                        snap3 = self._extract_pair_snapshot(tpairs[0])
                        if not pair_addr:
                            pair_addr = tpairs[0].get("pairAddress") or pair_addr
                        if self._is_better(snap, snap3):
                            snap = snap3
                except Exception:
                    pass

        except Exception as e:
            log.debug("Dex multi-source error for %s: %s", mint, e)

        return pair_addr, snap

    @staticmethod
    def _extract_pair_snapshot(p: Dict[str, Any]) -> Dict[str, Any]:
        price = p.get("priceUsd")
        liq_usd = ((p.get("liquidity") or {}).get("usd"))
        vol5m = ((p.get("volume") or {}).get("m5"))
        tx5 = (p.get("txns") or {}).get("m5") or {}
        buys = tx5.get("buys")
        sells = tx5.get("sells")
        return {
            "price": price,
            "liq": liq_usd,
            "vol5m": vol5m,
            "buys5m": buys,
            "sells5m": sells,
        }

    @staticmethod
    def _has_enough(s: Dict[str, Any]) -> bool:
        return any([s.get("price"), s.get("liq"), s.get("vol5m")])

    @staticmethod
    def _is_better(old: Dict[str, Any], new: Dict[str, Any]) -> bool:
        # "лучше", если появилось больше непустых ключей
        def score(d: Dict[str, Any]) -> int:
            return sum(1 for k in ("price", "liq", "vol5m") if d.get(k))
        return score(new) > score(old)

    # ----------------------------
    # Telegram helpers
    # ----------------------------
    def _coerce_chat_id(self, chat_id_raw: str) -> Union[int, str]:
        if not chat_id_raw:
            return chat_id_raw
        s = str(chat_id_raw).strip()
        if s.startswith("-100") or s.lstrip("-").isdigit():
            try:
                return int(s)
            except Exception:
                return s
        return s  # '@channel'

    async def _tg_send(self, text: str) -> None:
        token = self.settings.telegram.bot_token
        chat_id_cfg = self.settings.telegram.chat_id
        if not (token and chat_id_cfg):
            return
        chat_id = self._coerce_chat_id(chat_id_cfg)
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                url = f"https://api.telegram.org/bot{token}/sendMessage"
                resp = await client.post(
                    url,
                    json={
                        "chat_id": chat_id,
                        "text": text,
                        "disable_web_page_preview": False,
                        "parse_mode": "HTML",
                    },
                )
                if resp.status_code != 200:
                    log.warning("Telegram send failed: %s %s", resp.status_code, resp.text)
        except Exception as e:
            log.debug("Telegram send exception: %s", e)

    async def _notify_reject(
        self, mint: str, reason: str, symbol: Optional[str], creator: Optional[str]
    ) -> None:
        if not self.settings.notifications.rejections:
            return
        text = (
            f"⛔️ <b>REJECT</b>\n"
            f"mint: <code>{mint}</code>\n"
            f"symbol: {symbol or '-'}\n"
            f"creator: {creator or '-'}\n"
            f"reason: <b>{reason}</b>\n"
            f"<a href=\"{dexs_link(None, mint)}\">Dexscreener</a> • "
            f"<a href=\"{solscan_link(mint)}\">Solscan</a>"
        )
        await self._tg_send(text)

    async def _notify_accept(
        self,
        mint: str,
        symbol: Optional[str],
        creator: Optional[str],
        rug_status: str,
        pair_addr: Optional[str],
        dex_summary: Dict[str, Any],
    ) -> None:
        if not self.settings.notifications.watchlist_accepts:
            return

        def _fmt(x, digits=2):
            try:
                return f"{float(x):,.{digits}f}"
            except Exception:
                return "-"

        price = _fmt(dex_summary.get("price"))
        liq = _fmt(dex_summary.get("liq"), 0)
        vol5 = _fmt(dex_summary.get("vol5m"), 0)
        buys = dex_summary.get("buys5m", "-")
        sells = dex_summary.get("sells5m", "-")

        rug_str = {
            "good": "✅ Good",
            "not_good": "❌ Not Good",
        }.get(rug_status, f"ℹ️ {rug_status}")

        text = (
            f"✅ <b>accepted_watchlist</b>\n"
            f"mint: <code>{mint}</code>\n"
            f"symbol: {symbol or '-'}  •  RugCheck: {rug_str}\n"
            f"💵 price: {price}  •  💧 liq: {liq}  •  ⏱ vol5m: {vol5}  •  tx5m: {buys}/{sells}\n"
            f"<a href=\"{dexs_link(pair_addr, mint)}\">Dexscreener</a> • "
            f"<a href=\"{solscan_link(mint)}\">Solscan</a> • "
            f"<a href=\"{pumpfun_link(mint)}\">Pump.fun</a>"
        )
        await self._tg_send(text)
