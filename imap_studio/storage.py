# -*- coding: utf-8 -*-
"""
Persistence for IMAP Studio.

- Account metadata (email, label, imap/smtp host/port, proxy ref, last folder)
  is saved in JSON next to ~/.imap_studio.
- Passwords are saved in the OS keyring (Windows Credential Manager /
  macOS Keychain / Linux Secret Service / KWallet).
- Proxy pool (list of named proxies) is saved in a separate JSON,
  with proxy passwords going to keyring too.
- App settings (concurrency, timeouts, theme tweaks) saved in settings.json.

If keyring is not available we fall back to an XOR-obfuscated file. NOT real
encryption — only "harder to grep". The app shows a warning in that case.
"""

import json
import os
import base64
import uuid
from pathlib import Path


APP_DIR = Path.home() / ".imap_studio"
APP_DIR.mkdir(exist_ok=True)

ACCOUNTS_FILE  = APP_DIR / "accounts.json"
PROXIES_FILE   = APP_DIR / "proxies.json"
SETTINGS_FILE  = APP_DIR / "settings.json"
FALLBACK_FILE  = APP_DIR / "secrets.bin"

KEYRING_SERVICE         = "imap_studio"
KEYRING_SERVICE_PROXY   = "imap_studio_proxy"
KEYRING_SERVICE_MONITOR = "imap_studio_monitor"

# Names of monitor-related secrets stored in keyring.
MONITOR_SECRET_KEYS = (
    "nvidia_key",
    "gemini_key",
    "telegram_bot_token",
    "telegram_chat_id",
)


# ────────────────────────────────────────────────────────────────
# Keyring availability probe
# ────────────────────────────────────────────────────────────────

_KEYRING_OK  = False
_KEYRING_ERR = ""

try:
    import keyring
    try:
        keyring.set_password(KEYRING_SERVICE, "__probe__", "ok")
        v = keyring.get_password(KEYRING_SERVICE, "__probe__")
        if v == "ok":
            _KEYRING_OK = True
            try:
                keyring.delete_password(KEYRING_SERVICE, "__probe__")
            except Exception:
                pass
        else:
            _KEYRING_ERR = "keyring round-trip failed"
    except Exception as e:
        _KEYRING_ERR = f"keyring probe failed: {e}"
except Exception as e:
    _KEYRING_ERR = f"keyring not installed: {e}"


def keyring_status():
    return (_KEYRING_OK, _KEYRING_ERR)


# ────────────────────────────────────────────────────────────────
# Fallback obfuscation (NOT encryption — only resists casual grep)
# ────────────────────────────────────────────────────────────────

_FALLBACK_KEY = b"imap_studio_xor_key_not_real_security"


def _xor(data: bytes) -> bytes:
    k = _FALLBACK_KEY
    return bytes(b ^ k[i % len(k)] for i, b in enumerate(data))


def _fallback_load() -> dict:
    if not FALLBACK_FILE.exists():
        return {}
    try:
        data = base64.b64decode(FALLBACK_FILE.read_bytes())
        return json.loads(_xor(data).decode("utf-8"))
    except Exception:
        return {}


def _fallback_save(d: dict):
    raw = json.dumps(d, ensure_ascii=False).encode("utf-8")
    FALLBACK_FILE.write_bytes(base64.b64encode(_xor(raw)))


# ────────────────────────────────────────────────────────────────
# Account passwords
# ────────────────────────────────────────────────────────────────

def set_password(email_addr: str, password: str):
    if _KEYRING_OK:
        keyring.set_password(KEYRING_SERVICE, email_addr, password)
    else:
        d = _fallback_load()
        d[f"acc::{email_addr}"] = password
        _fallback_save(d)


def get_password(email_addr: str):
    if _KEYRING_OK:
        try:
            return keyring.get_password(KEYRING_SERVICE, email_addr)
        except Exception:
            return None
    return _fallback_load().get(f"acc::{email_addr}")


def delete_password(email_addr: str):
    if _KEYRING_OK:
        try:
            keyring.delete_password(KEYRING_SERVICE, email_addr)
        except Exception:
            pass
    else:
        d = _fallback_load()
        d.pop(f"acc::{email_addr}", None)
        _fallback_save(d)


# ────────────────────────────────────────────────────────────────
# Proxy passwords (separate keyring service to keep them isolated)
# ────────────────────────────────────────────────────────────────

def set_proxy_password(proxy_id: str, password: str):
    if not password:
        return
    if _KEYRING_OK:
        keyring.set_password(KEYRING_SERVICE_PROXY, proxy_id, password)
    else:
        d = _fallback_load()
        d[f"prx::{proxy_id}"] = password
        _fallback_save(d)


def get_proxy_password(proxy_id: str):
    if _KEYRING_OK:
        try:
            return keyring.get_password(KEYRING_SERVICE_PROXY, proxy_id)
        except Exception:
            return None
    return _fallback_load().get(f"prx::{proxy_id}")


def delete_proxy_password(proxy_id: str):
    if _KEYRING_OK:
        try:
            keyring.delete_password(KEYRING_SERVICE_PROXY, proxy_id)
        except Exception:
            pass
    else:
        d = _fallback_load()
        d.pop(f"prx::{proxy_id}", None)
        _fallback_save(d)


# ────────────────────────────────────────────────────────────────
# Monitor secrets (API tokens) — kept separate from accounts/proxies
# ────────────────────────────────────────────────────────────────

def set_monitor_secret(name: str, value: str):
    """name in MONITOR_SECRET_KEYS"""
    if not value:
        delete_monitor_secret(name)
        return
    if _KEYRING_OK:
        keyring.set_password(KEYRING_SERVICE_MONITOR, name, value)
    else:
        d = _fallback_load()
        d[f"mon::{name}"] = value
        _fallback_save(d)


def get_monitor_secret(name: str) -> str:
    if _KEYRING_OK:
        try:
            v = keyring.get_password(KEYRING_SERVICE_MONITOR, name)
            return v or ""
        except Exception:
            return ""
    return _fallback_load().get(f"mon::{name}", "") or ""


def delete_monitor_secret(name: str):
    if _KEYRING_OK:
        try:
            keyring.delete_password(KEYRING_SERVICE_MONITOR, name)
        except Exception:
            pass
    else:
        d = _fallback_load()
        d.pop(f"mon::{name}", None)
        _fallback_save(d)


# ────────────────────────────────────────────────────────────────
# Accounts.json (metadata only)
# ────────────────────────────────────────────────────────────────

def load_accounts() -> list:
    if not ACCOUNTS_FILE.exists():
        return []
    try:
        return json.loads(ACCOUNTS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_accounts(accounts: list):
    ACCOUNTS_FILE.write_text(
        json.dumps(accounts, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# ────────────────────────────────────────────────────────────────
# Proxies.json (proxy pool metadata; passwords in keyring)
# ────────────────────────────────────────────────────────────────

def new_proxy_id() -> str:
    return "px_" + uuid.uuid4().hex[:12]


def load_proxies() -> list:
    if not PROXIES_FILE.exists():
        return []
    try:
        return json.loads(PROXIES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_proxies(proxies: list):
    PROXIES_FILE.write_text(
        json.dumps(proxies, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# ────────────────────────────────────────────────────────────────
# Settings
# ────────────────────────────────────────────────────────────────

DEFAULT_SETTINGS = {
    "concurrency":         5,     # parallel workers in bulk operations
    "imap_timeout":        25,
    "smtp_timeout":        25,
    "preview_letters":     50,    # how many headers to load per folder by default
    "unified_per_account": 20,    # how many recent items per account in unified inbox
    "verify_ssl":          True,
    "auto_refresh_min":    0,     # 0 = off; otherwise refresh inbox every N minutes
    "show_account_avatar": True,
    "group_by_provider":   True,
    "compact_list":        False,
    "animation_speed":     1.0,   # multiplier — lower = faster
    # Monitor
    "monitor_enabled":     False,
    "telegram_enabled":    True,
    "monitor_poll_sec":    30,
    "monitor_initial_limit": 30,
    "ai_provider":         "nvidia",   # "nvidia" | "gemini" | "off"
    "ai_timeout":          12,
    "nvidia_model":        "meta/llama-3.1-70b-instruct",
    "gemini_model":        "gemini-1.5-flash",
    # Per-account list of (account_email, folder) pairs to monitor
    "monitor_jobs":        [],    # list of [email, folder] pairs
}


def load_settings() -> dict:
    """Plain settings without secrets. Use effective_settings() to merge secrets."""
    if not SETTINGS_FILE.exists():
        return dict(DEFAULT_SETTINGS)
    try:
        d = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return dict(DEFAULT_SETTINGS)
    out = dict(DEFAULT_SETTINGS)
    out.update(d)
    return out


def save_settings(d: dict):
    """Strip any secret keys before serialising to JSON (keep them in keyring)."""
    clean = {k: v for k, v in d.items() if k not in MONITOR_SECRET_KEYS}
    SETTINGS_FILE.write_text(
        json.dumps(clean, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def effective_settings() -> dict:
    """Settings + hydrated monitor secrets — pass this dict into runtime code."""
    s = load_settings()
    for k in MONITOR_SECRET_KEYS:
        if not s.get(k):
            s[k] = get_monitor_secret(k)
    return s


# ────────────────────────────────────────────────────────────────
# Per-sender display preferences (load images / always show HTML)
# Used by the mail viewer to remember "always show images from this sender".
# ────────────────────────────────────────────────────────────────

SENDER_PREFS_FILE = APP_DIR / "sender_prefs.json"


def load_sender_prefs() -> dict:
    """Returns {sender_email_lower: {"images": bool, "html": bool}}."""
    if not SENDER_PREFS_FILE.exists():
        return {}
    try:
        d = json.loads(SENDER_PREFS_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_sender_prefs(prefs: dict):
    SENDER_PREFS_FILE.write_text(
        json.dumps(prefs, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def set_sender_pref(email_addr: str, *, images=None, html=None):
    """Update one sender's flags; pass None to leave a flag unchanged."""
    if not email_addr:
        return
    key = email_addr.strip().lower()
    prefs = load_sender_prefs()
    cur = dict(prefs.get(key, {}))
    if images is not None:
        cur["images"] = bool(images)
    if html is not None:
        cur["html"] = bool(html)
    prefs[key] = cur
    save_sender_prefs(prefs)
