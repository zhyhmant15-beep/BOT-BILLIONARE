# Solana Pattern Bot — Dexscreener + Pump.fun

Бот парсит данные из Dexscreener и Pump.fun (PumpPortal), хранит метрики в SQLite и отмечает события:
- **rug** (обвал/дренаж ликвидности),
- **pump** (резкий рост за короткий период),
- **tier1** (топ по краткосрочному объёму среди наблюдаемых токенов),
- **cex_listing** (обнаружены анонсы листинга на CEX — Binance/OKX/MEXC и т.п.).

## Быстрый старт
```bash
python -m venv .venv && . .venv/bin/activate  # (Windows: .venv\Scripts\activate)
pip install -r requirements.txt
python main.py
```
Конфиг: `config.yaml`.

## Файлы
- `main.py` — точка входа (оркестратор задач).
- `src/config.py` — загрузка настроек.
- `src/storage.py` — модели БД (SQLAlchemy, SQLite).
- `src/dexscreener_client.py` — клиент Dexscreener API.
- `src/pump_portal_ws.py` — WebSocket к PumpPortal (поток новых токенов).
- `src/analyzer.py` — сбор метрик и запуск правил детекции.
- `src/rules.py` — эвристики rug/pump/tier1/cex.
- `src/utils.py` — утилиты.
- `src/cex_watchers/*.py` — парсеры анонсов CEX (Binance/OKX/MEXC).
- `requirements.txt` — зависимости.

## Примечания
- Для Pump.fun используем публичный `wss://pumpportal.fun/api/data` (новые токены/трейды).
- Для Dexscreener используем официальные REST эндпойнты `/latest/dex/*`, `/token-pairs/*`, `/tokens/*`.
- Для CEX — простые парсеры публичных страниц анонсов (без приватных API).

⚠️ Код демонстрационный: события детектируются по прозрачным правилам из `config.yaml`. Под свои риски/цели отрегулируйте пороги и расписания.


## Новое: Фильтры и Чёрные списки
- `filters.allowed_quote_symbols`: какие котируемые символы допускаем (пример: `SOL`, `USDC`). Пусто — разрешаем любые.
- `filters.min_liquidity_usd`, `filters.min_fdv_usd`, `filters.min_volume_5m_usd`, `filters.min_pair_age_minutes` — пороги допуска токена к анализу.
- `filters.exclude_symbols_exact` — чёрный список **символов** (без регистра).
- `filters.include_symbol_regex` — если указан, символ токена должен соответствовать этому шаблону.
- `blacklists.coins` — список **mint** токенов, которые полностью игнорируются.
- `blacklists.developers` — список адресов создателей/деплойеров; токены таких разработчиков игнорируются на этапе Pump.fun потока.


## Детекция фейкового объёма
Добавлен модуль-флаг `fake_volume` в `config.yaml`:
- `enabled`: включает эвристику.
- `max_vol_over_abs_return_ratio_5m`: порог для `volume.m5 / max(|priceChange.m5|, 1e-4)` — высокий объём при плоской цене → подозрительно.
- `min_txns_5m`: минимум сделок в окне 5m, чтобы правило сработало.
- `allow_suspicious`: если `false`, токены с фейк‑объёмом исключаются из дальнейшего анализа (метрики не пишутся, события по ним не детектируются, кроме `fake_volume`).

### Внешняя проверка (Pocket Universe или иной сервис)
В `external_checks.pocket_universe` можно указать ваш прокси‑endpoint (`base_url`) и `api_key`. 
Ожидается ответ JSON вида: `{ "fakeVolume": true|false, "score": <number> }`. 
Если внешний сервис сообщил `true` — токен помечается как `fake_volume`. Если `false` — подозрение снимается.
> Прямого публичного API у Pocket Universe может не быть — используйте свой сервер/прокси, который обращается к их внутренним источникам или иным провайдерам и возвращает унифицированный ответ.


## RugCheck.xyz интеграция
- В `config.yaml` раздел `rugcheck`:
  - `enabled`: включить запрос отчёта RugCheck для каждого нового токена (Pump.fun поток).
  - `require_good`: если включено — **взаимодействуем только** с токенами со статусом `'Good'` по RugCheck (иначе токен пропускается).
  - `blacklist_on_bundled`: если RugCheck укажет, что **supply bundled** — токен и его `creator` добавляются в **персистентный** чёрный список (таблица `blacklists`), и токен отбрасывается.
  - `jwt_token`: при наличии добавляется в заголовок `Authorization: Bearer <token>` (по документации Swagger `https://api.rugcheck.xyz/swagger/index.html`). 
  - `base_url`, `timeout_seconds`: настраиваемые.
- Персистентные чёрные списки хранятся в таблице `blacklists` (`type`: `coin`/`developer`). Анализатор учитывает их вместе с конфигом.


### Telegram + BonkBot
См. `SETUP.md` для пошаговой настройки уведомлений и торговли через BonkBot (Telethon).