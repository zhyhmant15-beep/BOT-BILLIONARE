# Настройка и запуск (Dexscreener + Pump.fun + RugCheck + FakeVolume + Telegram + BonkBot)

## 1) Требования
- Python 3.11+
- Аккаунт Telegram (для BonkBot через Telethon) и/или бот-токен (для уведомлений)
- (Опционально) JWT токен для RugCheck API

## 2) Установка
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

## 3) Конфигурирование
Откройте `config.yaml` и заполните разделы:

### 3.1 Telegram уведомления
```yaml
telegram:
  bot_token: "123456789:AA..."
  chat_id: "123456789"        # ваш user_id/группа/канал, или @username
```
> Если оставить пустым — уведомления отключены.

### 3.2 RugCheck
```yaml
rugcheck:
  enabled: true
  require_good: true
  blacklist_on_bundled: true
  jwt_token: ""  # при наличии
```
- Бот будет работать **только** с токенами со статусом `Good` и немедленно заносить в БЛ монету и девелопера, если обнаружен bundled supply.

### 3.3 Фильтры/Чёрные списки/Фейковый объём
- Разделы `filters`, `blacklists`, `fake_volume` уже описаны в README.md; подстройте пороги под свою толерантность к риску.

### 3.4 BonkBot (торговля)
```yaml
bonkbot:
  enabled: true
  api_id: 123456         # https://my.telegram.org, раздел API Development
  api_hash: "xxxxxxxxxxxxxxxx"
  session_file: "./bonk.session"
  bot_username: "bonkbot"
  default_buy_sol: 0.05
  slippage_percent: 10
  dry_run: true          # Сначала оставьте true — проверите логи и уведомления
```
#### Инициализация Telethon-сессии
Один раз выполните авторизацию, чтобы записался файл сессии:
```bash
python auth_bonkbot.py
# введите API_ID, API_HASH и путь к session (например, ./bonk.session)
# в терминале появится запрос кода из Telegram → введите его
```
После успешной авторизации `bonk.session` сохранится рядом с проектом.

### 3.5 Стратегия торговли
```yaml
trade:
  enabled: true
  on_events:
    buy: ["tier1"]      # можно: pump, tier1
    sell: ["rug"]       # можно: rug, cex_listing
  buy_amount_sol: 0.05
  sell_percent: 100
  slippage_percent: 10
```
> Покупка/продажа совершаются через BonkBot: отправляем команды `/buy <mint> <amount> SOL [slippage X%]` и `/sell <mint> <percent>%` в личные сообщения боту **с вашего аккаунта** (Telethon).

**Важно:** включите `dry_run: true` на старте, чтобы проверить, какие команды отправлялись бы. Когда будете готовы — поставьте `false`.

## 4) Запуск
```bash
python main.py
```
Приложение поднимет:
- поток Pump.fun → пополнение watchlist новыми токенами;
- анализатор Dexscreener → метрики + правила (pump/rug/tier1/fake_volume);
- RugCheck gate → допускает только `Good` и без bundled supply (иначе → БЛ);
- CEX watchers → фиксация упоминаний листингов;
- Telegram-уведомления → события/сделки;
- (опц.) BonkBot через Telethon.

## 5) Проверка работы
- В терминале увидите логи `pump_portal`, `analyzer`, `trade` и т.д.
- В Telegram должны приходить уведомления (если заполнен `telegram`).
- При `trade.enabled: true` и `bonkbot.enabled: true`: в логах появятся `[DRY RUN] BonkBot BUY/SELL...` (пока `dry_run: true`).

## 6) Частые вопросы
- **Команды BonkBot и подтверждения:** скрипт отправляет простые команды. Для сложных режимов (подтверждения, inline-клавиатуры) предварительно настройте в BonkBot «быстрые сделки» и необходимые параметры по умолчанию в интерфейсе бота.
- **Безопасность:** храните API_HASH, session-файл и JWT в приватном месте. Сессия Telethon даёт доступ к вашему аккаунту.
- **Группы/каналы:** если хотите слать уведомления в канал — добавьте бота в канал/группу как админа и укажите `chat_id` канала.

## 7) Остановка
Ctrl+C — процессы остановятся корректно, Telethon отключится, HTTP-клиенты закроются.
