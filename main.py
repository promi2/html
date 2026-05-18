# -*- coding: utf-8 -*-
"""
Epic Games Multi-Account Bot — v18
==================================

Полный отказ от Selenium / SeleniumBase / AdsPower.
В основе — **Patchright (https://github.com/Kaliiiiiiiiii-Vinyzu/patchright)**:
patched Playwright, который НЕ вызывает CDP-метод `Runtime.enable` (главный
маркер автоматизации, по которому hCaptcha палит ботов до показа картинок).

Конфигурация под Epic-Games-friendly setup (по vogler/free-games-claimer @ dev):
  • channel="chrome"  — реальный Google Chrome, не Playwright Chromium.
                         Нужен Widevine, H.264, реальный JA4 TLS-fingerprint.
  • headless=False    — headless = +50 к risk-score у hCaptcha.
  • --ignore-gpu-blocklist + --enable-unsafe-webgpu — WebGL Hardware,
    а не Software (Issue vogler #483: «captcha can't be solved and always
    fails with Incorrect response» = именно это).
  • Нативная proxy-авторизация Playwright (`proxy={server, username, password}`)
    — никаких extension-bridge'ей, Chrome принимает auth-параметры
    через CDP `Fetch.continueWithAuth`.
  • Persistent profile per email — куки и hCaptcha-cookies живут между
    запусками (можно «прогреть» профиль зайдя руками за день до автологина).

Запуск:
    pip install -r requirements.txt
    # accounts.txt — формат:  email:password:link
    # proxies.txt — формат:   host:port:user:pass  (по одной на аккаунт)
    python main.py
"""

import os
import re
import sys
import json
import time
import math
import email as email_lib
import random
import socket
import imaplib
import threading
from pathlib import Path
from email.header import decode_header
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

# Patchright drop-in API (точно как Playwright).
# Если patchright не установлен — fallback на Playwright (deprecated, не stealth).
try:
    from patchright.sync_api import sync_playwright, TimeoutError as PWTimeout
    USING_PATCHRIGHT = True
except ImportError:
    print("⚠️  patchright не установлен — пробую обычный Playwright.")
    print("   Поставь: pip install patchright")
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    USING_PATCHRIGHT = False


# ============================================================================
# КОНФИГУРАЦИЯ
# ============================================================================

EPIC_LOGIN_URL = "https://www.epicgames.com/account/personal?lang=ru"

# Ждём решения капчи юзером (сек)
CAPTCHA_WAIT_TIMEOUT = 300

# Сколько секунд ждать после логина перед автозакрытием браузера.
# 0 = закрыть сразу, не ждать пользователя.
POST_LOGIN_WAIT = int(os.environ.get("POST_LOGIN_WAIT", "15"))

# Таймаут ожидания капчи (сек). Если капча не решена за это время —
# пропускаем аккаунт и идём к следующему.
CAPTCHA_SOLVE_TIMEOUT = int(os.environ.get("CAPTCHA_SOLVE_TIMEOUT", "180"))

# Параллельность — сколько аккаунтов одновременно
MAX_WORKERS = int(os.environ.get("MAX_WORKERS", "4"))

# Сколько аккаунтов делят один прокси.
#   1 = 1 акк → 1 прокси (по умолчанию, безопасно)
#   3 = 1й-3й аккаунт под прокси #1, 4й-6й под прокси #2 и т.д.
# Если прокси меньше чем нужно — оставшиеся аккаунты идут БЕЗ прокси
# (и про это явно пишем в лог).
ACCOUNTS_PER_PROXY = int(os.environ.get("ACCOUNTS_PER_PROXY", "1"))

# Сколько раз пытаемся при «Хибна відповідь / Incorrect response»
LOGIN_RETRIES = 2

# Сколько ждать стабилизации URL после редиректа с /login
URL_STABLE_SECONDS = 4

# Если хочешь явно указать путь к Chrome — оверрайдни ENV CHROME_BINARY=...
CHROME_BINARY = os.environ.get("CHROME_BINARY")


def _find_patchright_chromium():
    """Ищем bundled Chromium от patchright/playwright.
    Системный Chrome (channel='chrome') игнорирует --load-extension,
    поэтому при наличии расширений переключаемся на bundled Chromium."""
    # Linux/macOS: ~/.cache/ms-playwright
    # Windows: %LOCALAPPDATA%\ms-playwright
    candidates = [
        Path.home() / ".cache" / "ms-playwright",
    ]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.insert(0, Path(local_app) / "ms-playwright")
    cache_dir = None
    for c in candidates:
        if c.is_dir():
            cache_dir = c
            break
    if not cache_dir:
        return None
    # Ищем chromium-XXXX/chrome-linux64/chrome (Linux)
    # или chromium-XXXX/chrome-win/chrome.exe (Windows)
    for d in sorted(cache_dir.iterdir(), reverse=True):
        if d.is_dir() and d.name.startswith("chromium-"):
            for variant in [
                d / "chrome-linux64" / "chrome",
                d / "chrome-linux" / "chrome",
                d / "chrome-win" / "chrome.exe",
                d / "chrome-win64" / "chrome.exe",
            ]:
                if variant.exists():
                    return str(variant)
    return None

# Папка с persistent профилями (один профиль = один аккаунт)
PROFILES_DIR = Path(os.environ.get("PROFILES_DIR", "./profiles")).resolve()
PROFILES_DIR.mkdir(parents=True, exist_ok=True)

# Папка под дампы куки (Cookie Editor JSON + Netscape cookies.txt)
COOKIES_DIR = Path(os.environ.get("COOKIES_DIR", "./cookies")).resolve()
COOKIES_DIR.mkdir(parents=True, exist_ok=True)

# Папка с расширениями Chrome (Cookie Editor и т.д.)
EXTENSIONS_DIR = Path(os.environ.get("EXTENSIONS_DIR", "./extensions")).resolve()
EXTENSIONS_DIR.mkdir(parents=True, exist_ok=True)

# Стартовое позиционирование окон (по сетке)
WINDOW_W   = 1100
WINDOW_H   = 800
WINDOW_GAP = 30

_window_index_lock = threading.Lock()
_window_index_counter = [0]


def _next_window_position():
    """Возвращаем (x, y) для следующего окна. Позиции зацикливаются,
    чтобы окна не уезжали за пределы экрана при ретраях."""
    with _window_index_lock:
        idx = _window_index_counter[0]
        _window_index_counter[0] += 1
    # Определяем размер экрана (по умолчанию 1920x1080 если неизвестно)
    scr_w = int(os.environ.get("SCREEN_W", "1920"))
    scr_h = int(os.environ.get("SCREEN_H", "1080"))
    cols = max(1, scr_w // (WINDOW_W + WINDOW_GAP))
    rows = max(1, (scr_h - 40) // (WINDOW_H + WINDOW_GAP))  # -40 для панели задач
    max_slots = cols * rows
    slot = idx % max_slots  # зацикливаем чтобы не уехать за экран
    col = slot % cols
    row = slot // cols
    x = col * (WINDOW_W + WINDOW_GAP)
    y = row * (WINDOW_H + WINDOW_GAP)
    return x, y


# ============================================================================
# ЗАГРУЗКА accounts.txt / proxies.txt
# ============================================================================

DEFAULT_LINK = "https://store.epicgames.com/ru/"


def load_accounts(path="accounts.txt"):
    """
    Поддерживаемые форматы строки (поля разделены ':'):

      ОСНОВНОЙ (рекомендованный):
        mailbox_email : mailbox_password : epic_email : epic_password [: link]

      старые форматы (бэк-компат):
        epic_email : epic_password                       (без IMAP, без link)
        epic_email : epic_password : imap_password       (IMAP, mailbox=epic_email)
        epic_email : epic_password : link                (link, без IMAP)
        epic_email : epic_password : imap_password : link  (всё, mailbox=epic_email)

    Link определяется по префиксу http(s):// и снимается из строки первым,
    поэтому двоеточия внутри ссылки нас не пугают.

    Дальше различаем форматы по числу полей и по тому, есть ли '@' в третьем
    поле (если есть → значит это уже epic_email из нового формата, а первое
    поле — почтовый ящик).
    """
    if not os.path.exists(path):
        print(f"❌ Файл {path} не найден")
        return []
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue

            # 1) выдрать link если он есть (последний кусок начинающийся с http)
            m = re.search(r"\s*(https?://\S+)\s*$", line)
            if m:
                link = m.group(1).strip()
                rest = line[: m.start()].rstrip(":").rstrip().lstrip()
            else:
                link = DEFAULT_LINK
                rest = line

            parts = [p.strip() for p in rest.split(":")]
            if len(parts) < 2:
                print(f"⚠️  Пропускаю строку (мало полей): {line[:60]}")
                continue

            mailbox_email = ""
            imap_password = ""
            epic_email = ""
            epic_password = ""

            if len(parts) >= 4 and "@" in parts[2]:
                # НОВЫЙ ФОРМАТ: mail:mail_pass:epic_email:epic_pass[:...]
                mailbox_email = parts[0]
                imap_password = parts[1]
                epic_email    = parts[2]
                epic_password = parts[3]
            elif len(parts) == 4:
                # старый «полный» формат: epic_email:epic_pass:imap_pass:???
                # (4-й кусок — это что-то странное; берём только первые 3)
                epic_email    = parts[0]
                epic_password = parts[1]
                imap_password = parts[2]
                mailbox_email = epic_email
            elif len(parts) == 3:
                # epic_email:epic_pass:imap_pass — mailbox = epic_email
                epic_email    = parts[0]
                epic_password = parts[1]
                imap_password = parts[2]
                mailbox_email = epic_email
            elif len(parts) == 2:
                epic_email    = parts[0]
                epic_password = parts[1]
                mailbox_email = epic_email

            if not epic_email or not epic_password:
                print(f"⚠️  Пропускаю строку (нет email/password): {line[:60]}")
                continue

            out.append({
                "email":         epic_email,
                "password":      epic_password,
                "mailbox_email": mailbox_email or epic_email,
                "imap_password": imap_password,
                "link":          link,
            })
    return out


def load_proxies(path="proxies.txt"):
    """Поддерживаемые форматы:
        host:port:user:pass
        http://host:port:user:pass
        https://host:port:user:pass
        socks5://host:port:user:pass
        http://user:pass@host:port
    """
    if not os.path.exists(path):
        print(f"❌ Файл {path} не найден")
        return []
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue

            # отрываем схему, если она есть
            scheme = "http"
            for sch in ("http://", "https://", "socks5://", "socks4://"):
                if line.lower().startswith(sch):
                    scheme = sch.rstrip("/").rstrip(":")
                    line = line[len(sch):]
                    break

            host = port = user = password = None

            # вариант с '@' → "user:pass@host:port"
            if "@" in line:
                creds, _, hp = line.rpartition("@")
                if ":" in creds:
                    user, password = creds.split(":", 1)
                if ":" in hp:
                    host, port = hp.split(":", 1)
            else:
                # классика — host:port:user:pass
                parts = line.split(":")
                if len(parts) < 2:
                    print(f"⚠️  Пропускаю прокси (нет host:port): {raw.strip()[:60]}")
                    continue
                host, port = parts[0], parts[1]
                if len(parts) >= 4:
                    user = parts[2]
                    password = ":".join(parts[3:])

            if not host or not port:
                print(f"⚠️  Пропускаю прокси (не понял формат): {raw.strip()[:60]}")
                continue

            out.append({
                "scheme":   scheme,
                "host":     host,
                "port":     port,
                "user":     user or "",
                "password": password or "",
            })
    return out


def proxy_to_playwright(p):
    """Playwright/Patchright принимает {server, username, password} нативно.
    Никаких runtime-extension'ов и proxy-bridge — Patchright решает auth
    через CDP `Fetch.continueWithAuth`.
    """
    if p is None:
        return None
    scheme = p.get("scheme") or "http"
    cfg = {"server": f"{scheme}://{p['host']}:{p['port']}"}
    if p.get("user"):
        cfg["username"] = p["user"]
    if p.get("password"):
        cfg["password"] = p["password"]
    return cfg


# ============================================================================
# COOKIE DUMP — формат Cookie Editor (JSON), один файл на аккаунт
# ============================================================================

def _safe_email(email):
    return email.replace("@", "_at_").replace("/", "_").replace(":", "_")


def _cookies_to_cookie_editor(cookies):
    """Playwright-куки → формат Cookie Editor JSON (импорт прямо в расширение)."""
    out = []
    for c in cookies:
        same_site_raw = (c.get("sameSite") or "Lax").lower()
        # Cookie Editor ждёт: no_restriction, lax, strict, unspecified
        same_site = {
            "none":   "no_restriction",
            "lax":    "lax",
            "strict": "strict",
        }.get(same_site_raw, "lax")

        domain = c.get("domain", "")
        expires = c.get("expires", -1)
        is_session = (expires is None or expires == -1 or expires == 0)

        entry = {
            "domain":   domain,
            "hostOnly": (not domain.startswith(".")) if domain else False,
            "httpOnly": bool(c.get("httpOnly", False)),
            "name":     c.get("name", ""),
            "path":     c.get("path", "/"),
            "sameSite": same_site,
            "secure":   bool(c.get("secure", False)),
            "session":  is_session,
            "storeId":  "0",
            "value":    c.get("value", ""),
        }
        if not is_session:
            entry["expirationDate"] = float(expires)
        out.append(entry)
    return out


def dump_cookies(context, email, label="dump"):
    """Снимаем все куки из контекста и кладём в ./cookies/<email>.json
    (формат Cookie Editor — можно импортировать в расширение одной кнопкой)."""
    safe = _safe_email(email)
    COOKIES_DIR.mkdir(parents=True, exist_ok=True)
    out_path = COOKIES_DIR / f"{safe}.json"

    try:
        all_cookies = context.cookies()
    except Exception as e:
        print(f"[{email}] ⚠️  Не получилось снять cookies ({label}): {e}")
        return

    ce_all = _cookies_to_cookie_editor(all_cookies)
    try:
        out_path.write_text(
            json.dumps(ce_all, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception as e:
        print(f"[{email}] ⚠️  Не получилось записать cookies ({label}): {e}")
        return

    print(f"[{email}] 💾 Cookies сохранены ({label}): {len(all_cookies)} шт. → {out_path}")


# ============================================================================
# IMAP — авто-подтягивание кода Epic из почты
# ============================================================================
# Формат accounts.txt:
#   email : epic_password : imap_password : link
# IMAP_password — пароль от почты (для рамблера это обычно пароль приложения).

IMAP_MAP = {
    # Rambler
    "rambler.ru":     ("imap.rambler.ru",       993),
    "lenta.ru":       ("imap.rambler.ru",       993),
    "ro.ru":          ("imap.rambler.ru",       993),
    "myrambler.ru":   ("imap.rambler.ru",       993),
    "autorambler.ru": ("imap.rambler.ru",       993),
    "rambler.ua":     ("imap.rambler.ru",       993),
    # Mail.ru
    "mail.ru":        ("imap.mail.ru",          993),
    "list.ru":        ("imap.mail.ru",          993),
    "inbox.ru":       ("imap.mail.ru",          993),
    "bk.ru":          ("imap.mail.ru",          993),
    "internet.ru":    ("imap.mail.ru",          993),
    # Yandex
    "yandex.ru":      ("imap.yandex.ru",        993),
    "yandex.com":     ("imap.yandex.ru",        993),
    "ya.ru":          ("imap.yandex.ru",        993),
    "yandex.ua":      ("imap.yandex.ru",        993),
    # Foreign
    "gmail.com":      ("imap.gmail.com",        993),
    "googlemail.com": ("imap.gmail.com",        993),
    "outlook.com":    ("outlook.office365.com", 993),
    "hotmail.com":    ("outlook.office365.com", 993),
    "live.com":       ("outlook.office365.com", 993),
    "yahoo.com":      ("imap.mail.yahoo.com",   993),
    "yahoo.co.uk":    ("imap.mail.yahoo.com",   993),
    "icloud.com":     ("imap.mail.me.com",      993),
    "me.com":         ("imap.mail.me.com",      993),
    "proton.me":      ("imap.protonmail.com",   993),
    "protonmail.com": ("imap.protonmail.com",   993),
    "gmx.com":        ("imap.gmx.com",          993),
    "gmx.net":        ("imap.gmx.net",          993),
    "web.de":         ("imap.web.de",           993),
    "zoho.com":       ("imap.zoho.com",         993),
}


def _guess_imap(domain):
    domain = domain.lower()
    if domain in IMAP_MAP:
        return IMAP_MAP[domain]
    for prefix in ("mail", "imap"):
        host = f"{prefix}.{domain}"
        try:
            socket.gethostbyname(host)
            return (host, 993)
        except Exception:
            pass
    return None


def _decode_str(raw):
    """Декодим Subject/From, какой бы кодировки они ни были."""
    if not raw:
        return ""
    try:
        decoded = decode_header(raw)
        return "".join(
            (b.decode(enc or "utf-8", errors="ignore") if isinstance(b, bytes) else b)
            for b, enc in decoded
        )
    except Exception:
        return str(raw)


def _msg_text(msg):
    """Собираем body письма (text/plain + text/html) в одну строку."""
    parts = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype not in ("text/plain", "text/html"):
                continue
            try:
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                charset = part.get_content_charset() or "utf-8"
                parts.append(payload.decode(charset, errors="ignore"))
            except Exception:
                pass
    else:
        try:
            payload = msg.get_payload(decode=True)
            if payload is not None:
                charset = msg.get_content_charset() or "utf-8"
                parts.append(payload.decode(charset, errors="ignore"))
        except Exception:
            pass
    return "\n".join(parts)


_HTML_TAG_RE     = re.compile(r"<[^>]+>")
_HTML_STYLE_RE   = re.compile(r"<(style|script)[^>]*>.*?</\1>", re.I | re.S)
_HTML_ENTITY_RE  = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z]+);")


def _strip_html(text):
    """HTML → plain text. Достаточно прямолинейно — для извлечения кода хватит."""
    if not text:
        return ""
    # html → text
    text = _HTML_STYLE_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    # decode html-entities
    try:
        import html as _html_mod
        text = _html_mod.unescape(text)
    except Exception:
        pass
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# 6-значные числа, на которые мы НЕ хотим срабатывать (даты, копирайты, ID-ки).
_BANNED_CODES = {"123456", "000000", "111111", "222222", "333333",
                 "444444", "555555", "666666", "777777", "888888", "999999"}


def _extract_code(text):
    """
    Эпик присылает ровно 6-значный код. После strip HTML письмо превращается
    в одну строку plain text, и нужный код всегда стоит ОТДЕЛЬНО (вокруг него
    нет соседних цифр) — поэтому простой `\\b\\d{6}\\b` норм работает на любом
    языке (Russian/English/Ukrainian/Finnish/etc).
    """
    plain = _strip_html(text)
    if not plain:
        return None

    # Ищем ВСЕ 6-значные числа, идём по тексту слева направо. Эпик ставит код
    # самым первым большим числом в письме — берём его.
    candidates = re.findall(r"(?<!\d)(\d{6})(?!\d)", plain)
    for c in candidates:
        if c in _BANNED_CODES:
            continue
        # игнорируем «годы»-подобные числа: 19xxxx, 20xxxx — но 6 цифр редко такое
        return c
    return None


def fetch_epic_code(mailbox_email, imap_password, since_dt,
                    total_wait=180, poll_every=5, page=None):
    """
    Опрашиваем IMAP, ищем СВЕЖЕЕ письмо (>= since_dt - 30s) от Epic, в котором
    есть 6-значный код. Возвращаем код или None после total_wait сек.

    Если передан page — каждый poll проверяем URL: если уже ушли с /login,
    значит логин прошёл и код больше не нужен (возвращаем None).

    Стратегия: не доверяем серверной IMAP-фильтрации (рамблер/мейлру иногда
    игнорят SUBJECT/FROM с не-ASCII или просто игнорят не-стандартный синтаксис).
    Берём последние 30 писем INBOX, фильтруем в Python: must be from epic + дата
    >= since_dt - 30s + есть 6-значный код в теле.
    """
    if "@" not in mailbox_email:
        return None
    domain = mailbox_email.split("@", 1)[1]
    server = _guess_imap(domain)
    if not server:
        print(f"[{mailbox_email}] ⚠️  Не знаю IMAP-сервер для {domain}")
        return None
    host, port = server

    cutoff = since_dt - timedelta(seconds=30)
    deadline = time.time() + total_wait
    seen_uids = set()
    poll = 0
    while time.time() < deadline:
        poll += 1
        # Если передан page — проверяем, не залогинились ли мы уже.
        if page is not None:
            try:
                pu = (page.url or "").lower()
            except Exception:
                pu = ""
            if pu and "/login" not in pu and "epicgames.com" in pu:
                print(f"[{mailbox_email}] ✅ Логин прошёл (URL ушёл с /login) — "
                      f"прекращаю поиск кода в IMAP.")
                return None
        try:
            conn = imaplib.IMAP4_SSL(host, port, timeout=15)
            try:
                conn.login(mailbox_email, imap_password)
            except imaplib.IMAP4.error as e:
                print(f"[{mailbox_email}] ⚠️  IMAP-логин не прошёл: {e}")
                return None
            conn.select("INBOX")

            # Просто берём последние 30 писем INBOX — фильтруем в Python.
            # Серверный IMAP-search на рамблере и мейлру капризный с UTF-8.
            ids = []
            try:
                typ, data = conn.search(None, "ALL")
                if typ == "OK" and data and data[0]:
                    ids = data[0].split()[-30:]
            except Exception as e:
                print(f"[{mailbox_email}] ⚠️  IMAP search ALL: {e}")

            checked = 0
            epic_seen = 0
            for mid in reversed(ids):
                if mid in seen_uids:
                    continue
                seen_uids.add(mid)
                checked += 1
                try:
                    typ, msg_data = conn.fetch(mid, "(RFC822)")
                    if typ != "OK" or not msg_data or not msg_data[0]:
                        continue
                    msg = email_lib.message_from_bytes(msg_data[0][1])

                    subject = _decode_str(msg.get("Subject", ""))
                    from_   = _decode_str(msg.get("From", ""))
                    from_lo = from_.lower()
                    # должно быть от Epic'а
                    if ("epic" not in from_lo) and ("acct.epic" not in from_lo):
                        continue
                    epic_seen += 1
                    # дата — ОБЯЗАТЕЛЬНО свежее cutoff
                    try:
                        date_hdr = parsedate_to_datetime(msg.get("Date", ""))
                        if date_hdr and date_hdr.tzinfo is None:
                            date_hdr = date_hdr.replace(tzinfo=timezone.utc)
                    except Exception:
                        date_hdr = None
                    if date_hdr is None:
                        # без даты пропускаем — слишком рискованно
                        continue
                    if date_hdr < cutoff:
                        # письмо старое (старый код, не наш) — игнорируем
                        continue
                    body = _msg_text(msg)
                    code = _extract_code(subject + "\n" + body)
                    if code:
                        try: conn.logout()
                        except Exception: pass
                        when = date_hdr.strftime("%H:%M:%S")
                        print(f"[{mailbox_email}] ✓ Найден код {code} "
                              f"(poll #{poll}, письмо от {when}, "
                              f"subject={subject[:60]!r})")
                        return code
                except Exception:
                    pass

            try: conn.logout()
            except Exception: pass
            print(f"[{mailbox_email}] poll #{poll}: проверил {checked} писем, "
                  f"от Epic {epic_seen}, свежего кода нет — ещё подожду...")
        except Exception as e:
            print(f"[{mailbox_email}] ⚠️  IMAP-poll: {e}")
        time.sleep(poll_every)
    return None


# ============================================================================
# ЧЕЛОВЕЧНЫЕ ВВОД И КЛИКИ (поверх Playwright API)
# ============================================================================
# ВАЖНО: Playwright (а тем более Patchright) уже вызывает CDP
# Input.dispatchMouseEvent / Input.dispatchKeyEvent для всех своих кликов
# и набора текста. У этих событий isTrusted=true. Поэтому мы используем
# обычные Playwright-методы (page.click, page.type, page.mouse.move) — они
# уже «честные», и patchright дополнительно патчит Input.coordinatesLeak
# (CRBug #1477537).

def human_pause(a=0.3, b=0.9):
    time.sleep(random.uniform(a, b))


def human_click(page, locator):
    """Клик с человечными задержками. Playwright делает scroll-into-view +
    mouse.move + mouse.down/up — это уже trusted CDP-события."""
    try:
        locator.scroll_into_view_if_needed()
    except Exception:
        pass
    human_pause(0.20, 0.45)
    # delay= между mousedown и mouseup — даёт «реалистичный» press time
    locator.click(delay=random.randint(40, 110))
    human_pause(0.10, 0.25)


def human_type(page, locator, text, with_typo=True):
    """Человечный ввод через Playwright type() с переменной задержкой
    между клавишами + редкие «опечатка → Backspace → правильная буква».

    with_typo=False — выключает опечатки. ОБЯЗАТЕЛЬНО для числовых полей
    (2FA-код, OTP), потому что input filter режет латинскую букву, а Backspace
    после неё удаляет уже-введённую цифру → код получается кривой.
    """
    try:
        human_click(page, locator)
    except Exception:
        try:
            locator.focus()
        except Exception:
            pass
    human_pause(0.22, 0.55)

    # Если все символы цифры — отключаем typo автоматически (на всякий случай)
    if with_typo and all(c.isdigit() for c in text):
        with_typo = False

    typo_made = False
    typo_pool = "abcdefghijklmnoprstuvqwxyz"

    for i, ch in enumerate(text):
        # Иногда (~6%) опечатка → Backspace → правильно
        if (with_typo and not typo_made and i > 1 and i < len(text) - 1
                and random.random() < 0.06):
            wrong = random.choice(typo_pool)
            if wrong == ch.lower():
                wrong = random.choice(typo_pool)
            page.keyboard.type(wrong, delay=random.randint(60, 140))
            time.sleep(random.uniform(0.12, 0.32))
            page.keyboard.press("Backspace")
            time.sleep(random.uniform(0.08, 0.22))
            typo_made = True
        else:
            typo_made = False

        page.keyboard.type(ch, delay=random.randint(60, 140))

        r = random.random()
        if r < 0.05 and i > 2:
            time.sleep(random.uniform(0.40, 1.20))   # пауза «подумать»
        elif r < 0.20:
            time.sleep(random.uniform(0.16, 0.32))
        else:
            time.sleep(random.uniform(0.06, 0.14))


def warm_up(page):
    """Поведенческий baseline после загрузки страницы.
    hCaptcha risk-engine собирает mousemove/scroll/timing с момента load —
    если бот сразу полез в input, он получает максимальный score."""
    try:
        viewport = page.viewport_size or {"width": 1280, "height": 800}
        vw, vh = viewport["width"], viewport["height"]
    except Exception:
        vw, vh = 1280, 800

    # Стартуем мышь не из (0,0) а из правдоподобной точки
    page.mouse.move(random.uniform(60, 220), random.uniform(60, 220))
    actions = random.randint(5, 8)
    long_pause_at = random.randint(1, max(1, actions - 2))

    for i in range(actions):
        tx = random.uniform(vw * 0.15, vw * 0.85)
        ty = random.uniform(vh * 0.15, vh * 0.85)
        # Playwright mouse.move с steps делает «безье»-подобную кривую
        # с равномерным шагом — для anti-bot этого достаточно (главное
        # что не телепорт).
        page.mouse.move(tx, ty, steps=random.randint(12, 28))
        if i == long_pause_at:
            time.sleep(random.uniform(0.55, 1.20))
        else:
            time.sleep(random.uniform(0.15, 0.45))
        # Скролл колесом
        if random.random() < 0.55:
            try:
                dy = random.choice([1, -1]) * random.randint(40, 200)
                page.mouse.wheel(0, dy)
            except Exception:
                pass
            time.sleep(random.uniform(0.30, 0.70))
            if random.random() < 0.4:
                try:
                    page.mouse.wheel(0, -int(dy * 0.6))
                except Exception:
                    pass
                time.sleep(random.uniform(0.20, 0.45))


# ============================================================================
# WebGL / GPU ПРОВЕРКА (читаем chrome://gpu → если WebGL=Software, ругаемся)
# ============================================================================

def check_webgl_hardware(page, email):
    """
    На chrome://gpu Chrome выводит таблицу. Если WebGL = Software-only,
    hCaptcha score сразу неудачный (см. vogler issue #483).
    Здесь просто проверяем JS API и ругаемся в консоль.
    """
    try:
        info = page.evaluate("""
            () => {
                try {
                    const canvas = document.createElement('canvas');
                    const gl = canvas.getContext('webgl2') ||
                               canvas.getContext('webgl');
                    if (!gl) return {ok: false, reason: 'no-webgl'};
                    const dbg = gl.getExtension('WEBGL_debug_renderer_info');
                    if (!dbg) return {ok: true, vendor: '?', renderer: '?'};
                    return {
                        ok:       true,
                        vendor:   gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL),
                        renderer: gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL),
                    };
                } catch (e) {
                    return {ok: false, reason: String(e)};
                }
            }
        """)
        if not info.get("ok"):
            print(f"[{email}] ⚠️  WebGL недоступен ({info.get('reason')}). "
                  f"hCaptcha почти гарантированно отвалится с «Incorrect response».")
            return False

        renderer = (info.get("renderer") or "").lower()
        bad_markers = ("swiftshader", "software", "llvmpipe", "google software")
        if any(b in renderer for b in bad_markers):
            print(f"[{email}] ⚠️  WebGL = Software ({info.get('renderer')}). "
                  f"hCaptcha почти гарантированно отвалится. "
                  f"Запусти на машине с GPU или включи hardware acceleration в Chrome.")
            return False
        print(f"[{email}] ✅ WebGL = Hardware: {info.get('renderer')}")
        return True
    except Exception as e:
        print(f"[{email}] ⚠️  WebGL-проверка упала: {e}")
        return False


# ============================================================================
# ДЕТЕКТ КАПЧИ / ОШИБКИ ЛОГИНА
# ============================================================================

CAPTCHA_IFRAMES = [
    'iframe[src*="hcaptcha.com/captcha"]',
    'iframe[src*="hcaptcha.com/checkbox"]',
    'iframe[src*="newassets.hcaptcha.com"]',
    'iframe[src*="cloudflare.com/cdn-cgi/challenge"]',
    'iframe[src*="recaptcha/api2/bframe"]',
    'iframe[src*="arkoselabs.com"]',
]

CAPTCHA_DETECT_JS = r"""
(sels) => {
    function v(el){
        if(!el) return false;
        const s = window.getComputedStyle(el);
        const r = el.getBoundingClientRect();
        return el.offsetParent !== null
            && s.display    !== 'none'
            && s.visibility !== 'hidden'
            && parseFloat(s.opacity || '1') > 0.1
            && r.width  > 200
            && r.height > 200;
    }
    for (const sel of sels) {
        const els = document.querySelectorAll(sel);
        for (const el of els) {
            if (v(el)) return true;
        }
    }
    return false;
}
"""


def captcha_present(page):
    """True если на странице ВИДИМЫЙ challenge-iframe hCaptcha/CF/Arkose."""
    try:
        return bool(page.evaluate(CAPTCHA_DETECT_JS, CAPTCHA_IFRAMES))
    except Exception:
        return False


ERROR_MARKERS = (
    "хибна відповідь", "хибна вiдповiдь",
    "оновіть сторінку", "оновіть сторiнку",
    "incorrect response", "incorrect captcha", "wrong response",
    "please refresh", "errors.com",
    "неверный ответ",
)


def login_error_present(page):
    """Видна ли «Хибна відповідь / Incorrect response»."""
    try:
        body = (page.evaluate("() => document.body ? document.body.innerText : ''")
                or "").lower()
    except Exception:
        return False
    return any(s in body for s in ERROR_MARKERS)


def wait_for_captcha_solve(page, email, timeout=None):
    """Ждём пока юзер сам решит видимую капчу.

    timeout=None → используем CAPTCHA_SOLVE_TIMEOUT (по умолчанию 180с).
    После таймаута — возвращаем False (капча не решена), скрипт продолжит.
    """
    if not captcha_present(page):
        return True
    effective_timeout = timeout if timeout is not None else CAPTCHA_SOLVE_TIMEOUT
    print(f"[{email}] 🛡️  Капча видна — реши руками в окне Chrome "
          f"(таймаут {effective_timeout}с)...")
    started  = time.time()
    last_log = 0
    deadline = time.time() + effective_timeout
    while time.time() < deadline:
        time.sleep(2)
        try:
            if page.is_closed():
                print(f"[{email}] 🚪 Окно закрыто — выхожу из ожидания капчи.")
                return False
        except Exception:
            return False
        if not captcha_present(page):
            print(f"[{email}] ✅ Капча решена ("
                  f"{int(time.time() - started)}с).")
            return True
        if time.time() - last_log > 30:
            elapsed = int(time.time() - started)
            remaining = int(deadline - time.time())
            print(f"[{email}] ⏳ Жду решения капчи (прошло {elapsed}с, "
                  f"осталось {remaining}с)...")
            last_log = time.time()
    print(f"[{email}] ⏱️  Таймаут ожидания капчи ({effective_timeout}с). "
          f"Пропускаю.")
    return False


SIGNIN_BTN_SELECTOR = (
    "button#sign-in, "
    "button:has-text('Войти'), "
    "button:has-text('Увійти'), "
    "button:has-text('Sign in'), "
    "button:has-text('Sign In'), "
    "button:has-text('Log In')"
)
CONTINUE_BTN_SELECTOR = (
    "button:has-text('Так, продовжити'), "
    "button:has-text('Yes, continue'), "
    "button:has-text('Да, продолжить'), "
    "button:has-text('Continue'), "
    "button:has-text('Продовжити'), "
    "button:has-text('Продолжить')"
)
TWOFA_MARKERS = (
    "введите код", "введіть код", "verification code",
    "two-factor", "двухфакторн", "двофакторн",
    "security code", "код безопасности", "код безпеки",
    "authenticator app", "введите 6-значный",
)


def _click_first_visible(page, email, selector, label):
    """Если есть видимая кнопка по селектору — кликаем. True если кликнули."""
    try:
        btns = page.locator(selector)
        cnt  = btns.count()
        for i in range(cnt):
            b = btns.nth(i)
            try:
                if b.is_visible() and b.is_enabled():
                    print(f"[{email}] 🔘 «{label}» — кликаю.")
                    human_pause(0.3, 0.8)
                    human_click(page, b)
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def wait_url_off_login(page, email,
                       timeout=CAPTCHA_WAIT_TIMEOUT,
                       stable_seconds=URL_STABLE_SECONDS):
    """
    Ждём пока URL уйдёт со страницы /login. Параллельно:
      - кликаем «Так, продовжити / Yes, continue» (verify-new-device)
      - повторно жмём Sign In если кнопка снова доступна (после ручной капчи
        Epic иногда требует ещё один клик — форма не auto-submit'ится)
      - детектим 2FA-экран и просим юзера ввести код руками
      - детектим «Incorrect response» и отдаём epic_error
    Returns: (url, status) where status in {"ok", "epic_error", "timeout"}.
    """
    deadline       = time.time() + timeout
    last_url       = None
    last_change    = time.time()
    last_log       = 0
    last_signin_at = 0.0
    last_yes_at    = 0.0
    twofa_logged   = False
    error_seen_at  = None

    while time.time() < deadline:
        url = ""
        body_low = ""
        try:
            url = page.url or ""
        except Exception:
            pass
        try:
            body_low = (page.evaluate(
                "() => (document.body && document.body.innerText) || ''"
            ) or "").lower()
        except Exception:
            pass

        url_low = url.lower()

        # Детект «Incorrect response» — подтверждаем 2 секунды
        if body_low and any(s in body_low for s in ERROR_MARKERS):
            if error_seen_at is None:
                error_seen_at = time.time()
                print(f"[{email}] ❌ Epic показал «Incorrect response». "
                      f"Подтверждаю стабильность ошибки 2 сек...")
            elif time.time() - error_seen_at >= 2.0:
                print(f"[{email}] 🔁 Прерываю ожидание — это hCaptcha-score "
                      f"reject, ретраить тут бесполезно.")
                return (url, "epic_error")
        else:
            error_seen_at = None

        # 2FA detect
        if not twofa_logged and any(s in body_low for s in TWOFA_MARKERS):
            print(f"[{email}] 🔐 Epic просит 2FA-код. Введи в окне Chrome "
                  f"руками — скрипт ждёт.")
            twofa_logged = True

        # «Так, продовжити / Yes, continue» — verify-new-device popup
        if "/login" in url_low or "epicgames.com" in url_low:
            if time.time() - last_yes_at > 5:
                # на password-странице тоже есть «Continue» (продолжить с email),
                # её не трогаем: ищем именно "Yes" варианты
                if any(t.lower() in body_low for t in
                       ("так, продовжити", "yes, continue", "да, продолжить")):
                    if _click_first_visible(page, email, CONTINUE_BTN_SELECTOR,
                                            "Yes, continue"):
                        last_yes_at = time.time()
                        time.sleep(1.5)

        # MFA-settings review — Epic иногда после 2FA вкидывает страницу
        # «Подтвердите способы двухфакторной аутентификации». Email там уже
        # «Основной», просто жмём «Подтвердить» и едем дальше — она пропускаемая.
        if "/login/review/mfa-settings" in url_low:
            if _click_first_visible(
                page, email,
                "button:has-text('Подтвердить'), "
                "button:has-text('Підтвердити'), "
                "button:has-text('Confirm'), "
                "button:has-text('Continue')",
                "MFA-settings → Подтвердить",
            ):
                time.sleep(2.0)

        # Если мы всё ещё на /login и Sign In снова активен — значит после
        # капчи форма не auto-submit'илась, надо клик повторить.
        if "/login" in url_low and (time.time() - last_signin_at) > 8:
            if not captcha_present(page):
                if _click_first_visible(page, email, SIGNIN_BTN_SELECTOR,
                                        "Sign In (повторный после капчи)"):
                    last_signin_at = time.time()
                    time.sleep(1.5)

        # URL поменялся → засекаем заново
        if url != last_url:
            last_url    = url
            last_change = time.time()
        elif url:
            off_login = ("/login" not in url_low) and ("errors.com" not in url_low)
            if off_login and (time.time() - last_change) >= stable_seconds:
                print(f"[{email}] ✅ URL ушёл с /login и стабилизировался: {url[:90]}")
                return (url, "ok")

        if time.time() - last_log > 30:
            remaining = int(deadline - time.time())
            print(f"[{email}] ⏳ Жду редиректа (осталось {remaining}с). "
                  f"URL: {(url or '')[:90]}")
            last_log = time.time()
        time.sleep(2.0)

    print(f"[{email}] ⚠️  Таймаут ожидания редиректа.")
    return (last_url or "", "timeout")


# ============================================================================
# ЛОГИН-ПОТОК
# ============================================================================

def click_yes_continue_if_present(page, email, max_wait=8):
    """Epic иногда показывает «Так, продовжити / Yes, continue» (новый девайс)."""
    deadline = time.time() + max_wait
    while time.time() < deadline:
        try:
            for txt in ("Так, продовжити", "Yes, continue", "Да, продолжить"):
                btns = page.locator(f"button:has-text(\"{txt}\")")
                cnt  = btns.count()
                for i in range(cnt):
                    b = btns.nth(i)
                    if b.is_visible():
                        print(f"[{email}] 🔘 «{txt}» — кликаю.")
                        human_click(page, b)
                        time.sleep(2)
                        return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


# ── Email verification (после Sign In Epic иногда просит 6-значный код) ──

def handle_email_verification(page, email, mailbox_email, imap_password,
                              max_wait=30):
    """Если Epic показал страницу с вводом 6-значного кода — пытаемся
    автоматически вытянуть его из почтового ящика `mailbox_email` по IMAP и
    ввести.

    Возвращаем:
      • True  — код запрошен и введён автоматически
      • False — код запрошен, но ввести не смогли (нет imap_password,
                IMAP не отдал код, и т.п.) → дальше ждать ручной ввод
      • None  — страница кода не появилась (нечего делать)
    """
    # Если уже залогинены (URL ушёл с /login) — код не нужен.
    try:
        cur = (page.url or "").lower()
    except Exception:
        cur = ""
    if cur and "/login" not in cur and "epicgames.com" in cur:
        print(f"[{email}] ✅ Уже залогинен (URL: {cur[:80]}) — код не нужен.")
        return None

    # Засекаем СЕЙЧАС, потому что Epic шлёт письмо РОВНО в момент когда юзер
    # дошёл до этой страницы. Всё что было раньше — старые коды, не наши.
    started = datetime.now(timezone.utc)

    deadline = time.time() + max_wait
    code_input = None
    while time.time() < deadline:
        # Проверяем URL каждую итерацию — если ушли с /login, значит
        # логин прошёл без кода.
        try:
            loop_url = (page.url or "").lower()
        except Exception:
            loop_url = ""
        if loop_url and "/login" not in loop_url and "epicgames.com" in loop_url:
            print(f"[{email}] ✅ URL ушёл с /login — код не нужен.")
            return None

        try:
            for sel in (
                "input[autocomplete='one-time-code']",
                "input[name='code']",
                "input[name='otp']",
                "input[id*='code' i]",
                "input[aria-label*='code' i]",
                "input[aria-label*='код' i]",
            ):
                inp = page.locator(sel).first
                try:
                    if inp.count() > 0 and inp.is_visible():
                        code_input = inp
                        break
                except Exception:
                    pass
            if code_input:
                break
        except Exception:
            pass
        time.sleep(1)

    if not code_input:
        return None  # Epic кода не просил — ничего не делаем

    print(f"[{email}] 📧 Epic просит код подтверждения с почты.")

    if not imap_password or not mailbox_email:
        print(f"[{email}] ⚠️  imap_password не задан в accounts.txt — "
              f"введи код руками в окне браузера.")
        return False

    # Ещё раз проверяем URL — может логин уже прошёл пока искали поле.
    try:
        pre_imap_url = (page.url or "").lower()
    except Exception:
        pre_imap_url = ""
    if pre_imap_url and "/login" not in pre_imap_url and "epicgames.com" in pre_imap_url:
        print(f"[{email}] ✅ URL ушёл с /login перед IMAP — код не нужен.")
        return None

    print(f"[{email}] 📬 Тяну код из IMAP {mailbox_email} (only mail >= "
          f"{started.strftime('%H:%M:%S')} UTC)...")
    code = fetch_epic_code(mailbox_email, imap_password, since_dt=started,
                           total_wait=180, poll_every=5, page=page)
    if not code:
        print(f"[{email}] ⚠️  Не нашёл свежий код в {mailbox_email}. "
              f"Введи руками.")
        return False

    # Если юзер УЖЕ начал вводить код руками — не трогаем.
    try:
        cur_val = (code_input.input_value() or "").strip()
    except Exception:
        cur_val = ""
    if cur_val and any(c.isdigit() for c in cur_val):
        print(f"[{email}] ✋ Поле 2FA уже не пустое ('{cur_val}') — "
              f"не перетираю, юзер вводит руками. Код из IMAP: {code}")
        return False

    print(f"[{email}] 🔢 Код {code}, ввожу...")
    try:
        human_pause(0.4, 1.0)
        try:
            code_input.fill("")
        except Exception:
            pass
        # ВАЖНО: для 2FA-поля typo выключаем — иначе Backspace после
        # отбракованной буквы съест настоящую цифру.
        human_type(page, code_input, code, with_typo=False)
        time.sleep(random.uniform(0.6, 1.3))

        # Перепроверим что в поле то что мы ожидаем (а не что-то урезанное).
        try:
            actual = (code_input.input_value() or "").strip()
        except Exception:
            actual = ""
        if actual and actual != code:
            print(f"[{email}] ⚠️  Поле содержит '{actual}' вместо '{code}' — "
                  f"переливаю.")
            try:
                code_input.fill(code)
                time.sleep(random.uniform(0.4, 0.8))
            except Exception as e:
                print(f"[{email}] ⚠️  fill() не сработал: {e}")

        url_before = ""
        try:
            url_before = page.url or ""
        except Exception:
            pass

        # Submit (Continue / Подтвердить / Verify / Войти)
        submit_btn_sel = (
            "button:has-text('Continue'), "
            "button:has-text('Продолжить'), "
            "button:has-text('Продовжити'), "
            "button:has-text('Verify'), "
            "button:has-text('Подтвердить'), "
            "button:has-text('Підтвердити'), "
            "button[type='submit']"
        )
        try:
            btn = page.locator(submit_btn_sel).first
            if btn.count() > 0 and btn.is_visible():
                human_click(page, btn)
        except Exception:
            # некоторые формы саб-митятся сами при вводе 6-го символа
            pass

        # Ждём пока 2FA-форма исчезнет (URL поменяется или поле кода пропадёт).
        # Без этого wait_url_off_login сразу же попадёт на 2FA-страницу и
        # будет тыкать «Sign In» снова, ломая нам все.
        deadline2 = time.time() + 25
        gone = False
        retried = False
        while time.time() < deadline2:
            try:
                still_visible = code_input.is_visible()
            except Exception:
                still_visible = False
            try:
                url_now = page.url or ""
            except Exception:
                url_now = ""
            if not still_visible or url_now != url_before:
                gone = True
                break
            # Если форма стоит больше 8 сек — попробуем ещё раз клик.
            if not retried and time.time() - deadline2 > -17:
                try:
                    btn2 = page.locator(submit_btn_sel).first
                    if btn2.count() > 0 and btn2.is_visible():
                        human_click(page, btn2)
                        retried = True
                except Exception:
                    pass
            time.sleep(1)

        if gone:
            print(f"[{email}] ✅ 2FA-код принят, страница перешла дальше.")
        else:
            print(f"[{email}] ⚠️  2FA-форма всё ещё на экране. "
                  f"Проверь вручную (мб старый код или typo).")
        return True
    except Exception as e:
        print(f"[{email}] ⚠️  Не получилось ввести код: {e}")
        return False


def login_account(page, email, password, link, imap_password="", mailbox_email=""):
    """
    Полный логин-flow:
      1. goto страницы логина (Patchright не вызывает Runtime.enable, что
         главное для hCaptcha score).
      2. warm_up — 5-8 безье-движений + скроллы.
      3. Email → human_type → клик «Продовжити».
      4. (Если hCaptcha видимая — wait_for_captcha_solve.)
      5. Password → human_type → клик «Войти».
      6. (Опционально) Email-код подтверждения — авто через IMAP.
      7. wait_url_off_login (или error).
      8. (Опционально) «Да, продолжить» → goto link.
    """
    print(f"[{email}] 🌐 Открываю {EPIC_LOGIN_URL}")
    try:
        page.goto(EPIC_LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
    except PWTimeout:
        print(f"[{email}] ⚠️  Долгая загрузка страницы — продолжаю всё равно.")

    # Сразу WebGL-чек
    check_webgl_hardware(page, email)

    time.sleep(random.uniform(2.0, 4.0))
    warm_up(page)
    time.sleep(random.uniform(0.4, 1.0))

    for attempt in range(1, LOGIN_RETRIES + 1):
        try:
            # ---- email ----
            print(f"[{email}] ✍️  Ввожу email (попытка {attempt}/{LOGIN_RETRIES})...")
            email_field = page.locator(
                "input#email, input[name='email'], input[type='email']"
            ).first
            email_field.wait_for(state="visible", timeout=30000)
            human_pause(0.6, 1.4)
            try:
                email_field.fill("")
            except Exception:
                pass
            human_type(page, email_field, email)
            time.sleep(random.uniform(0.5, 1.1))

            # «Продовжити» (двух-стейджная форма Epic)
            try:
                cont = page.locator(
                    "button#continue, button:has-text('Продовжити'), "
                    "button:has-text('Continue'), button:has-text('Продолжить')"
                ).first
                cont.wait_for(state="visible", timeout=5000)
                human_pause(0.4, 1.0)
                human_click(page, cont)
                time.sleep(random.uniform(2.0, 3.5))
            except PWTimeout:
                pass  # форма однопшаговая

            if not wait_for_captcha_solve(page, email):
                print(f"[{email}] ❌ Капча не решена — пропускаю аккаунт.")
                return False

            # ---- password ----
            print(f"[{email}] 🔑 Ввожу пароль...")
            pass_field = page.locator(
                "input[type='password'], input#password, input[name='password']"
            ).first
            pass_field.wait_for(state="visible", timeout=30000)
            human_pause(0.6, 1.4)
            try:
                pass_field.fill("")
            except Exception:
                pass
            human_type(page, pass_field, password)
            time.sleep(random.uniform(0.8, 1.7))

            if not wait_for_captcha_solve(page, email):
                print(f"[{email}] ❌ Капча не решена — пропускаю аккаунт.")
                return False

            # ---- Sign In ----
            print(f"[{email}] 🚀 Нажимаю Sign In...")
            signin = page.locator(
                "button#sign-in, "
                "button:has-text('Войти'), "
                "button:has-text('Увійти'), "
                "button:has-text('Sign in'), "
                "button:has-text('Sign In'), "
                "button:has-text('Log In')"
            ).first
            signin.wait_for(state="visible", timeout=15000)
            human_pause(0.4, 1.1)
            human_click(page, signin)

            # ---- Капча после Sign In ----
            if not wait_for_captcha_solve(page, email):
                print(f"[{email}] ❌ Капча после Sign In не решена — пропускаю.")
                return False

            # ---- Email-код подтверждения (если просит) ----
            handle_email_verification(page, email,
                                      mailbox_email or email,
                                      imap_password)

            # ---- Ждём редирект off /login ----
            final_url, status = wait_url_off_login(page, email)

            if status == "epic_error" or login_error_present(page):
                print(f"[{email}] ❌ Epic вернул «Хибна відповідь» (попытка {attempt}).")
                if attempt < LOGIN_RETRIES:
                    print(f"[{email}] 🔄 Нужен свежий браузер — возвращаю 'retry'.")
                    return "retry"
                else:
                    return False
            if status == "timeout":
                print(f"[{email}] ⏱️  Таймаут ожидания редиректа. Сдаюсь.")
                return False

            # ---- "Да, продолжить" ----
            click_yes_continue_if_present(page, email, max_wait=8)
            time.sleep(random.uniform(2, 4))

            # ---- Текущую вкладку явно выкидываем на post-login страницу ----
            # Иногда после 2FA Epic зависает где-нибудь на /id/login/code или
            # на пустой /id (без редиректа). Прижимаем явно.
            try:
                cur_url = (page.url or "").lower()
            except Exception:
                cur_url = ""
            if "account/personal" not in cur_url:
                print(f"[{email}] 🏠 Перехожу на accounts.epicgames.com/account/personal...")
                try:
                    page.goto(EPIC_LOGIN_URL,
                              wait_until="domcontentloaded", timeout=60000)
                except PWTimeout:
                    pass
                time.sleep(random.uniform(1.5, 3.0))
                # тут может всплыть «Так, продовжити» ещё раз
                click_yes_continue_if_present(page, email, max_wait=5)

            # ---- открыть финальный link В НОВОЙ ВКЛАДКЕ ----
            # context — тот же, куки залогиненной сессии общие у всех вкладок.
            print(f"[{email}] 🔗 Открываю {link[:70]} в НОВОЙ вкладке...")
            try:
                new_page = page.context.new_page()
                try:
                    new_page.goto(link, wait_until="domcontentloaded", timeout=60000)
                except PWTimeout:
                    pass
                # активируем новую вкладку, чтобы она была на виду
                try:
                    new_page.bring_to_front()
                except Exception:
                    pass
            except Exception as e:
                print(f"[{email}] ⚠️  Не получилось открыть новую вкладку ({e}), "
                      f"открою в текущей.")
                try:
                    page.goto(link, wait_until="domcontentloaded", timeout=60000)
                except PWTimeout:
                    pass
            time.sleep(random.uniform(2, 4))

            # ---- Дамп cookies сразу после открытия store-страницы ----
            dump_cookies(page.context, email, label="after-link")

            return True

        except PWTimeout as e:
            print(f"[{email}] ⏱️  Timeout: {e}")
            if attempt >= LOGIN_RETRIES:
                return False
            time.sleep(random.uniform(2, 4))
        except Exception as e:
            print(f"[{email}] ❌ Ошибка: {type(e).__name__}: {e}")
            if attempt >= LOGIN_RETRIES:
                return False
            time.sleep(random.uniform(2, 4))

    return False


# ============================================================================
# WORKER (один аккаунт)
# ============================================================================

def _deep_merge(dst, src):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = v


def _write_chrome_json(path: Path, overrides: dict):
    base = {}
    if path.exists():
        try:
            base = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            base = {}
    _deep_merge(base, overrides)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"⚠️  Не получилось записать {path}: {e}")


def _disable_chrome_prompts(profile_dir: Path):
    """Прижимаем «сохранить пароль?», предложения автозаполнения, перевода и
    прочие всплывашки которые перекрывают форму и мешают hCaptcha сканировать
    мышь. Пишем минимальный Preferences-JSON в профиль ДО запуска Chrome.

    Chrome читает 2 файла на старте:
      • <user_data_dir>/Local State        — browser-wide (важно для start-up)
      • <user_data_dir>/Default/Preferences — per-profile (читается при выборе)

    Кладём флаги в ОБА — иначе на новом профиле Local State выигрывает и
    бабл «Сохранить пароль?» всё равно вылезает.
    """
    pref_overrides = {
        "credentials_enable_service":      False,
        "credentials_enable_autosignin":   False,
        "profile": {
            "password_manager_enabled":        False,
            "password_manager_leak_detection": False,
            "default_content_setting_values": {
                "notifications": 2,    # block
            },
        },
        "translate": {"enabled": False},
        "translate_blocked_languages": ["en", "ru", "uk", "fi", "de"],
        "autofill": {
            "credit_card_enabled": False,
            "profile_enabled":     False,
        },
        "savingbrowserplugins": False,
    }
    _write_chrome_json(profile_dir / "Default" / "Preferences", pref_overrides)
    # Local State — то что Chrome читает ПЕРВЫМ при старте.
    _write_chrome_json(profile_dir / "Local State", {
        "browser": {
            "enabled_labs_experiments": [],
        },
        "credentials_enable_service":    False,
        "credentials_enable_autosignin": False,
        "profile": {
            "password_manager_enabled":        False,
            "password_manager_leak_detection": False,
        },
    })


def run_account(account, proxy):
    """Один Patchright-контекст на аккаунт. Каждый поток крутит свой
    sync_playwright() — Playwright-sync не thread-safe со shared instance.

    При ошибке капчи («Хибна відповідь») — закрываем браузер ПОЛНОСТЬЮ
    и открываем новое чистое окно с нуля (LOGIN_RETRIES попыток).
    """
    email         = account["email"]
    password      = account["password"]
    link          = account["link"]
    imap_password = account.get("imap_password", "")
    mailbox_email = account.get("mailbox_email", "") or email

    safe_email = _safe_email(email)
    profile_dir = PROFILES_DIR / safe_email
    profile_dir.mkdir(parents=True, exist_ok=True)

    # Прижимаем «сохранить пароль?» и прочие popup'ы ДО запуска Chrome.
    _disable_chrome_prompts(profile_dir)

    proxy_cfg = proxy_to_playwright(proxy)
    if proxy_cfg:
        print(f"[{email}] 🛰️  Прокси: {proxy['host']}:{proxy['port']} (auth)")

    # Подгружаем расширения из ./extensions/ (каждая подпапка = расширение)
    ext_paths = []
    if EXTENSIONS_DIR.is_dir():
        for child in sorted(EXTENSIONS_DIR.iterdir()):
            if child.is_dir() and (child / "manifest.json").exists():
                ext_paths.append(str(child))
            # Если внутри подпапки есть ещё подпапка-версия (напр. 1.12.1_0)
            elif child.is_dir():
                for sub in sorted(child.iterdir()):
                    if sub.is_dir() and (sub / "manifest.json").exists():
                        ext_paths.append(str(sub))
                        break
    # Резолвим абсолютные пути для расширений
    ext_paths = [str(Path(p).resolve()) for p in ext_paths]
    if ext_paths:
        print(f"[{email}] 🧩 Загружаю расширения: {ext_paths}")
    else:
        print(f"[{email}] ℹ️  Папка extensions/ пуста — расширения не загружены.")

    if not USING_PATCHRIGHT:
        print(f"[{email}] ⚠️  Patchright не установлен — будет обычный Playwright. "
              f"hCaptcha скорее всего детектнёт через Runtime.enable.")

    for attempt in range(1, LOGIN_RETRIES + 1):
        win_x, win_y = _next_window_position()

        args = [
            "--hide-crash-restore-bubble",
            "--ignore-gpu-blocklist",      # WebGL Software → Hardware
            "--enable-unsafe-webgpu",      # WebGPU Disabled → Hardware
            f"--window-position={win_x},{win_y}",
            f"--window-size={WINDOW_W},{WINDOW_H}",
            "--no-default-browser-check",
            "--no-first-run",
            "--password-store=basic",
            "--disable-save-password-bubble",
            "--disable-features="
                "PasswordManagerOnboarding,"
                "PasswordCheck,"
                "AutofillServerCommunication,"
                "AutofillEnableAccountWalletStorage,"
                "Translate,"
                "InterestFeedContentSuggestions,"
                "ChromeWhatsNewUI,"
                "OptimizationHints",
            "--disable-prompt-on-repost",
            "--disable-popup-blocking",
            "--disable-translate",
            "--disable-infobars",
            "--disable-notifications",
        ]
        if ext_paths:
            joined = ",".join(ext_paths)
            args.append(f"--load-extension={joined}")
            args.append(f"--disable-extensions-except={joined}")
            args.append("--enable-extensions")

        launch_kwargs = dict(
            user_data_dir=str(profile_dir),
            headless=False,
            args=args,
            viewport=None,
            no_viewport=True,
            ignore_default_args=[
                "--enable-automation",
                "--disable-extensions",
                "--disable-component-extensions-with-background-pages",
                "--disable-default-apps",
            ],
            locale="ru-RU",
            timezone_id="Europe/Kiev",
        )
        if CHROME_BINARY:
            launch_kwargs["executable_path"] = CHROME_BINARY
        elif ext_paths:
            # Системный Chrome (channel='chrome') игнорирует --load-extension.
            # Используем bundled Chromium от patchright — он поддерживает расширения.
            bundled = _find_patchright_chromium()
            if bundled:
                launch_kwargs["executable_path"] = bundled
                if attempt == 1:
                    print(f"[{email}] 🧩 Используем bundled Chromium для расширений: {bundled}")
            else:
                launch_kwargs["channel"] = "chrome"
                if attempt == 1:
                    print(f"[{email}] ⚠️  Bundled Chromium не найден — расширения могут не загрузиться.")
                    print(f"[{email}]    Выполни: python -m patchright install chromium")
        else:
            launch_kwargs["channel"] = "chrome"
        if proxy_cfg:
            launch_kwargs["proxy"] = proxy_cfg

        print(f"[{email}] 🚀 Запускаю Chrome (попытка {attempt}/{LOGIN_RETRIES})...")

        try:
            with sync_playwright() as pw:
                try:
                    context = pw.chromium.launch_persistent_context(**launch_kwargs)
                except Exception as e:
                    msg = str(e)
                    if "Executable doesn't exist" in msg or "executablePath" in msg:
                        print(f"[{email}] ❌ Не нашёл Google Chrome.")
                        print(f"[{email}]    Поставь Chrome (https://www.google.com/chrome/)")
                        print(f"[{email}]    или укажи путь: CHROME_BINARY=C:\\path\\to\\chrome.exe python main.py")
                        return False
                    raise

                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    try:
                        context.add_cookies([
                            {
                                "name":   "OptanonAlertBoxClosed",
                                "value":  "2024-01-01T00:00:00.000Z",
                                "domain": ".epicgames.com",
                                "path":   "/",
                            },
                            {
                                "name":   "HasAcceptedAgeGates",
                                "value":  "USK:9007199254740991,RU:9007199254740991,UA:9007199254740991",
                                "domain": "store.epicgames.com",
                                "path":   "/",
                            },
                        ])
                    except Exception:
                        pass

                    result = login_account(page, email, password, link,
                                           imap_password=imap_password,
                                           mailbox_email=mailbox_email)

                    if result == "retry":
                        print(f"[{email}] 🔄 Закрываю браузер и открываю с чистого листа...")
                        try:
                            dump_cookies(context, email, label=f"before-retry-{attempt}")
                        except Exception:
                            pass
                        try:
                            context.close()
                        except Exception:
                            pass
                        time.sleep(random.uniform(4, 7))
                        continue

                    ok = bool(result)
                    if ok:
                        print(f"[{email}] ✅ ГОТОВО.")
                    else:
                        print(f"[{email}] ❌ Не удалось залогиниться.")

                    if POST_LOGIN_WAIT > 0:
                        print(f"[{email}] 🕐 Окно остаётся открытым {POST_LOGIN_WAIT}с "
                              f"(POST_LOGIN_WAIT). Потом закроется автоматически.")
                        wait_deadline = time.time() + POST_LOGIN_WAIT
                        while time.time() < wait_deadline:
                            try:
                                pages = context.pages
                            except Exception:
                                break
                            if not pages:
                                break
                            time.sleep(3)
                    else:
                        print(f"[{email}] 🔒 Закрываю браузер (POST_LOGIN_WAIT=0).")
                    return ok
                finally:
                    try:
                        dump_cookies(context, email, label="final")
                    except Exception:
                        pass
                    try:
                        context.close()
                    except Exception:
                        pass
        except Exception as e:
            print(f"[{email}] 💥 Фатальная ошибка: {type(e).__name__}: {e}")
            if attempt < LOGIN_RETRIES:
                print(f"[{email}] 🔄 Пробую ещё раз с новым окном...")
                time.sleep(random.uniform(3, 5))
                continue
            return False

    print(f"[{email}] ❌ Все {LOGIN_RETRIES} попыток исчерпаны.")
    return False


# ============================================================================
# MAIN
# ============================================================================

def main():
    print("=" * 70)
    print("Epic Games Bot v18 — Patchright + real Chrome")
    print("=" * 70)
    if USING_PATCHRIGHT:
        print("✅ Patchright detected — Runtime.enable patched, CDP-leaks closed.")
    else:
        print("⚠️  Patchright НЕ detected — будет обычный Playwright. Капча с большой вероятностью отвалится.")
    print()

    accounts = load_accounts()
    proxies  = load_proxies()
    if not accounts:
        print("❌ Аккаунтов не найдено. Заполни accounts.txt и перезапусти.")
        return

    print(f"📦 Аккаунтов: {len(accounts)}, прокси: {len(proxies)}, "
          f"параллельно: {min(MAX_WORKERS, len(accounts))}")

    # ACCOUNTS_PER_PROXY: 1 прокси на N аккаунтов. Если прокси не хватает —
    # хвост идёт без прокси.
    pairs = []
    for i, acc in enumerate(accounts):
        proxy_idx = i // max(1, ACCOUNTS_PER_PROXY)
        prx = proxies[proxy_idx] if proxy_idx < len(proxies) else None
        pairs.append((acc, prx))
    # лог: какой прокси каким аккаунтам достался
    print(f"🔗 ACCOUNTS_PER_PROXY={ACCOUNTS_PER_PROXY} → распределение:")
    for i, (acc, prx) in enumerate(pairs):
        if prx:
            print(f"     {acc['email']:<35}  →  {prx['host']}:{prx['port']}")
        else:
            print(f"     {acc['email']:<35}  →  (без прокси)")

    workers = min(MAX_WORKERS, len(accounts))
    results = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(run_account, acc, prx): acc["email"]
                   for acc, prx in pairs}
        for fut in as_completed(futures):
            email = futures[fut]
            try:
                results[email] = fut.result()
            except Exception as e:
                print(f"[{email}] 💥 worker exception: {e}")
                results[email] = False

    print()
    print("=" * 70)
    print("ИТОГИ")
    print("=" * 70)
    ok_n  = sum(1 for v in results.values() if v)
    bad_n = len(results) - ok_n
    for email, v in results.items():
        flag = "✅" if v else "❌"
        print(f"  {flag} {email}")
    print()
    print(f"OK: {ok_n}  /  Fail: {bad_n}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n⛔ Прервано пользователем.")
        sys.exit(0)
