# -*- coding: utf-8 -*-
"""
Tiny Telegram Bot API client — no python-telegram-bot dependency.

Stdlib only (urllib + json). Use:
    send_message(bot_token, chat_id, text, parse_mode="HTML")
    test(bot_token, chat_id) -> (ok: bool, info: str)
    format_code_message(payload) -> str
"""

import json
import ssl
import html
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import URLError, HTTPError


_API = "https://api.telegram.org/bot"


def _post(token, method, params, timeout=15):
    url = f"{_API}{token}/{method}"
    data = urlencode(params).encode("utf-8")
    req = Request(url, data=data, method="POST")
    ctx = ssl.create_default_context()
    with urlopen(req, timeout=timeout, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def send_message(bot_token, chat_id, text,
                 parse_mode="HTML", disable_web_page_preview=True,
                 timeout=15):
    if not bot_token or not chat_id:
        raise RuntimeError("telegram: missing bot_token or chat_id")
    params = {
        "chat_id": str(chat_id),
        "text":    text[:4000],
        "disable_web_page_preview": "true" if disable_web_page_preview else "false",
    }
    if parse_mode:
        params["parse_mode"] = parse_mode
    try:
        r = _post(bot_token, "sendMessage", params, timeout=timeout)
    except HTTPError as e:
        body = ""
        try: body = e.read().decode("utf-8", "replace")[:200]
        except Exception: pass
        raise RuntimeError(f"telegram http {e.code}: {body}")
    except (URLError, TimeoutError) as e:
        raise RuntimeError(f"telegram network: {e}")
    if not r.get("ok"):
        raise RuntimeError(f"telegram api: {r.get('description', r)}")
    return r


def test(bot_token, chat_id, timeout=10):
    """Probe by sending a tiny ping message. Returns (ok, info)."""
    try:
        # getMe first — validates token
        url = f"{_API}{bot_token}/getMe"
        req = Request(url)
        ctx = ssl.create_default_context()
        with urlopen(req, timeout=timeout, context=ctx) as resp:
            r = json.loads(resp.read().decode("utf-8"))
        if not r.get("ok"):
            return False, f"getMe: {r.get('description', r)}"
        bot_username = r["result"].get("username", "?")
        # getChat — validates chat_id
        url2 = f"{_API}{bot_token}/getChat?chat_id={chat_id}"
        with urlopen(Request(url2), timeout=timeout, context=ctx) as resp:
            r2 = json.loads(resp.read().decode("utf-8"))
        if not r2.get("ok"):
            return False, f"getChat: {r2.get('description', r2)}"
        return True, f"@{bot_username} → chat {chat_id}"
    except HTTPError as e:
        return False, f"http {e.code}"
    except (URLError, TimeoutError) as e:
        return False, f"network: {e}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def format_code_message(payload, account="", folder="", date_pretty=""):
    """
    Format the AI extract output as a nicely styled HTML Telegram message.
    `payload` = dict from ai_extract.extract().
    """
    service     = (payload.get("service") or "").strip() or "?"
    code        = (payload.get("code")    or "").strip() or "—"
    kind        = (payload.get("kind")    or "").strip()
    note        = (payload.get("note")    or "").strip()
    expires_in  = (payload.get("expires_in") or "").strip()
    engine      = (payload.get("engine")  or "").strip()

    lines = [f"🔑 <b>{html.escape(service)}</b>"]
    lines.append(f"<code>{html.escape(code)}</code>")
    sub = []
    if account:    sub.append(f"📬 {html.escape(account)}")
    if folder:     sub.append(f"📂 {html.escape(folder)}")
    if date_pretty:sub.append(f"⏱ {html.escape(date_pretty)}")
    if sub:
        lines.append(" · ".join(sub))
    if note and note != "not a code email":
        lines.append(f"<i>{html.escape(note)}</i>")
    if expires_in:
        lines.append(f"⏳ {html.escape(expires_in)}")
    if engine:
        lines.append(f"<tg-spoiler>via {html.escape(engine)}</tg-spoiler>")
    return "\n".join(lines)
