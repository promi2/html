# IMAP Studio v3

Multi-provider IMAP/SMTP клиент. Один интерфейс, много аккаунтов, прокси на каждого, пароли в OS keyring. На PyQt5.

> Это клиент **для своих собственных ящиков**.
> Не credential-checker, не bulk-валидатор, не combo-сорт. Если ты пришёл за этим — это другая папка.

---

## Что нового в v3

- **Письма грузятся по уму.** В списке — только заголовки. При открытии письма — **только текст**. HTML и внешние картинки тянутся **по клику**, ленточкой над содержимым («Показать HTML» / «Загрузить картинки»). Чекбокс «всегда от этого отправителя» — запоминает выбор и больше не спрашивает (см. `~/.imap_studio/sender_prefs.json`).
- **Поиск.** В шапке две пилюли — `FOLDER` (искать только в текущей папке) и `GLOBAL` (искать одновременно во всех аккаунтах). Печатаешь — клиентский фильтр в реальном времени. `Enter` — IMAP-поиск на сервере. `Ctrl+F` — фокус в поле поиска. `Ctrl+Shift+F` — то же самое, но сразу глобально.
- **Фильтр по отправителю.** Правый клик по карточке письма → «Только от: …». Над списком появляется чип `from: foo@bar.com` с крестиком; список мгновенно режется до писем этого отправителя (без сетевого запроса). Alt-/Shift-клик по строке «отправитель» в карточке — то же самое.
- **Парсер прокси.** Понимает форматы:
  - `host:port`
  - `host:port:user:pass`
  - `scheme://host:port`
  - `scheme://host:port:user:pass`
  - `scheme://user:pass@host:port`
  - **С суффиксом `_country-XX`** в пароле — оно его не теряет (`http://residential.bpproxy.at:1000:bpuser-ThJdMITB:jGMCW9fVncaaSB7XVDcC_country-UA` парсится как надо).
- **Реальный тест прокси.** Раздел Proxy Pool (`Ctrl+P`) — кнопка «Test» делает HTTPS-handshake через прокси и тянет `ifconfig.co` / `api.ipify.org`, потом показывает IP / страну / город / latency. Зелёный/красный статус. Тестятся параллельно.
- **Сайдбар сгруппирован по доменам/провайдерам.** Цвета на аватарах подобраны под бренды (Gmail — алый, Outlook — синий, Yandex — жёлтый, Rambler — фиолетовый и т.д.).
- **Unified Inbox.** Тумблер в шапке — собирает свежие письма со всех аккаунтов в один список.
- **Bulk-операции.** На выбранных письмах — массовый флаг / удаление, в одной транзакции, через прогресс-бар.
- **Monitor.** Фоновый watcher по INBOX — ловит входящие, опционально прогоняет тему/тело через AI-извлекатель кодов (NVIDIA NIM API) и шлёт хит в Telegram. Тест-кнопка `Telegram` — пишет в чат прямо сейчас, чтобы убедиться.
- **Команд-палитра** (`Ctrl+K`) — Raycast-стиль, все действия и аккаунты в одном меню.

---

## Установка

```bash
pip install -r requirements.txt
python main.py
```

Зависимости:
- `PyQt5` — UI
- `PySocks` — SOCKS прокси (без него HTTP-прокси работает, SOCKS — нет)
- `keyring` — OS credential store

На Linux для нормального keyring установи `secretstorage` или `kwallet5` под свой DE; иначе пароли пойдут в XOR-обфусцированный `~/.imap_studio/secrets.bin` — это **не криптография**, это «затереть глазами».

---

## Шорткаты

| Шорткат | Что делает |
|---|---|
| `Ctrl+N` | Добавить аккаунт |
| `Ctrl+I` | Импорт списком (`email:password` или `email:password:proxy` по одному в строке) |
| `Ctrl+L` | Тест логина текущего аккаунта |
| `Ctrl+Shift+L` | Bulk-проверка логинов параллельно |
| `Ctrl+P` | Proxy Pool — загрузка / тест / round-robin |
| `Ctrl+,` | Настройки |
| `Ctrl+K` | Командная палитра |
| `Ctrl+F` | Фокус в поиск (в текущей папке) |
| `Ctrl+Shift+F` | Фокус в поиск **глобально** (по всем аккаунтам) |
| `F5` | Перечитать папки и письма |
| `Esc` | Сбросить поиск |

---

## Поиск (IMAP-стороне)

В строке поиска можно писать просто слово (упадёт в `SUBJECT OR FROM OR BODY`) или короткие ключи:
- `from:noreply@funpay.com`
- `subject:code`
- `to:something@example.com`
- `unseen` / `непрочит`
- `flagged`

`Enter` отправляет запрос на IMAP-сервер (не качает всё подряд). Печатание без Enter — клиентский фильтр по уже подгруженному списку.

---

## Формат accounts.txt (для bulk-импорта)

Одна строка — один аккаунт. Любой из:
```
me@gmail.com:my-app-password
me@gmail.com:my-app-password:socks5://user:pass@1.2.3.4:1080
me@yandex.ru:secret:http://residential.bpproxy.at:1000:bpuser-ThJdMITB:jGMCW9fVncaaSB7XVDcC_country-UA
```

Двоеточия в пароле прокси переживут парсер: он сначала определяет схему / хост / порт, потом всё что справа идёт как `user:pass[_country-XX]`.

---

## Безопасность

- Пароли **не** хранятся в JSON. JSON содержит только email / host / port / proxy / label.
- Пароли — в OS keyring. На Linux без Secret Service — XOR-фолбэк (см. выше).
- TLS всегда (993 / 465 / 587). Сертификаты проверяются.
- **Никакие токены не зашиты в код.** NVIDIA / Telegram токены — только через Settings → Monitor, хранятся в keyring.
- Прокси-пароли парсятся локально и не пишутся в логи.

---

## Файлы

```
imap_studio/
  main.py             ← entry point + MainWindow
  providers.py        ← IMAP/SMTP host map по доменам (~54 провайдера)
  proxy_net.py        ← PySocks-сокет helper
  proxy_pool.py       ← парсер строк, пул, round-robin, real-test
  imap_net.py         ← IMAP4_SSL с прокси
  smtp_net.py         ← SMTP с прокси
  mailparse.py        ← парсинг RFC822 → dict (text/html/preview/from/to/...)
  storage.py          ← keyring + accounts.json + settings.json + sender_prefs.json
  theme.py            ← палитра + QSS
  widgets.py          ← AccountRow / FolderRow / MailCard / StatCard / ProxyChip
  animations.py       ← fade/slide/pulse
  icons.py            ← бандл SVG (Lucide-style)
  dialogs.py          ← Add account / Compose / Bulk import / Proxy Pool / Settings / Bulk check
  dialogs_extra.py    ← вспомогательные диалоги
  workers.py          ← QThread workers (IMAP/SMTP в фоне) + Unified + Bulk + Search
  monitor.py          ← фоновый IMAP IDLE / POLL + диспетчер хитов
  ai_extract.py       ← NVIDIA NIM клиент для извлечения кодов
  telegram_notify.py  ← отправка хитов в Telegram
  requirements.txt
  README.md
```

Конфиг и кэш — в `~/.imap_studio/`.

---

## Что НЕ делает (явно)

- Не валидирует чужие credentials. Bulk-импорт просто добавляет аккаунты в UI; никакого «прогнать 1000 пар и сохранить рабочие».
- Не имеет встроенного OAuth flow. Пользуйся App Password — так стабильнее.
- Не кеширует все письма локально. Это лёгкий клиент, не Thunderbird. (Заголовки кешируются в памяти на время сессии.)

---

## После тестирования

> Если кто-то давал NVIDIA API key или Telegram bot token прямо в чате — **обнули их сейчас**.
>
> - NVIDIA: build.nvidia.com → API Keys → Revoke
> - Telegram: написать `@BotFather` → `/revoke` или `/token` для нового
>
> Эти токены утекают мгновенно; ротация — рутина.

---

*v3.0  ·  для своих собственных ящиков*
