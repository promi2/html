# -*- coding: utf-8 -*-
"""
Extract codes / verification info from email bodies.

Pipeline:
  1. Regex pre-filter: skip messages that obviously don't contain a code.
  2. If pre-filter matches, optionally call an LLM (NVIDIA NIM or Gemini) to
     get structured output {service, code, kind, note, expires_in}.
  3. If no AI keys available, fall back to a heuristic extractor that finds
     the most likely 4-8 digit code in the message.

This module is intentionally network-light: HTTP via stdlib `urllib.request`
so we don't drag a heavy SDK into the GUI app. Times out fast.

Public API
----------
    looks_like_code_email(subject, body, sender) -> bool
    heuristic_extract(subject, body, sender)     -> dict | None
    nvidia_extract(api_key, subject, body, sender, model=...) -> dict | None
    gemini_extract(api_key, subject, body, sender, model=...) -> dict | None
    extract(subject, body, sender, *, nvidia_key="", gemini_key="",
            prefer="nvidia", timeout=12) -> dict | None
"""

import json
import re
import ssl
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError


# ── Regex pre-filter ────────────────────────────────────────────

# Keywords across ru / en / uk / de / fr / es / fi
_KEYWORDS_RE = re.compile(
    r"(?:^|\W)("
    r"code|codice|c[óo]digo|coden?|code\s*d[e']?\s*v[ée]rification|"
    r"otp|one[\s\-]?time|two[\s\-]?factor|2fa|2-?step|tfa|"
    r"verification|verify|verifier|verifizier|verifi[ck]ation|"
    r"confirmation|confirm|confirma|best[äa]tig|"
    r"signin\s*code|sign[\s\-]?in|login\s*code|access\s*code|security\s*code|"
    r"password\s*reset|reset\s*password|"
    r"kaksivaiheinen|kirjautumiskoodi|"  # finnish
    r"k[óo]d|k[óo]du|"                   # cz/sk
    r"k\u043e\u0434|k\u043e\u0434\s*\u043f\u043e\u0434\u0442|"   # код / код подтверждения
    r"\u043f\u0440\u043e\u0432\u0435\u0440\u043e\u0447\u043d\u044b\u0439\s*\u043a\u043e\u0434|"  # проверочный код
    r"\u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0435\u043d\u0438|"   # подтверждени...
    r"\u0434\u0432\u0443\u0445\u0444\u0430\u043a\u0442\u043e\u0440|"   # двухфактор
    r"\u0432\u0445\u043e\u0434\s*\u0432\s*\u0430\u043a\u043a\u0430\u0443\u043d\u0442|"   # вход в аккаунт
    r"\u0432\u0435\u0440\u0438\u0444\u0438\u043a\u0430\u0446\u0438|"  # верификаци
    r"\u0432\u0445\u0456\u0434|\u043f\u0456\u0434\u0442\u0432\u0435\u0440\u0434"  # ukr: вхід / підтверд
    r")",
    re.IGNORECASE,
)

# Sequences of 4-8 digits surrounded by non-digits (typical OTP codes)
_DIGIT_CODE_RE = re.compile(r"(?<!\d)(\d{4,8})(?!\d)")

# Alphanumeric "EpicGames"-style codes (e.g. "F7B9-3A2K" or 6-letter)
_ALNUM_CODE_RE = re.compile(r"(?<![A-Z0-9])([A-Z0-9]{6,12}|[A-Z0-9]{3,5}-[A-Z0-9]{3,5})(?![A-Z0-9])")

# Words near a code we boost when found in same line (high signal)
_NEAR_CODE_RE = re.compile(
    r"(code|otp|verify|verification|confirm|2fa|"
    r"k\u043e\u0434|\u043f\u043e\u0434\u0442\u0432\u0435\u0440)",
    re.IGNORECASE,
)


def _strip_html(text):
    if not text:
        return ""
    t = re.sub(r"(?is)<style.*?>.*?</style>", " ", text)
    t = re.sub(r"(?is)<script.*?>.*?</script>", " ", t)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def looks_like_code_email(subject, body, sender=""):
    """Cheap heuristic — does this email plausibly contain a code?"""
    blob = " ".join([subject or "", _strip_html(body or "")[:4000], sender or ""])
    if _KEYWORDS_RE.search(blob):
        return True
    # If subject contains a numeric code already → probably yes
    if subject and _DIGIT_CODE_RE.search(subject):
        return True
    return False


# ── Heuristic (no AI) extractor ────────────────────────────────

def _guess_service(sender):
    if not sender:
        return ""
    sender_low = sender.lower()
    # try to grab the brand name from common patterns
    m = re.search(r"@([\w\-]+)\.", sender_low)
    if m:
        brand = m.group(1)
        if brand in ("noreply", "no-reply", "mail", "info", "auth", "accounts",
                     "security", "verification", "support", "service"):
            # second-level domain
            m2 = re.search(r"@[\w\-]+\.([\w\-]+)\.", sender_low)
            if m2:
                brand = m2.group(1)
        return brand.capitalize()
    return ""


def heuristic_extract(subject, body, sender=""):
    text = (subject or "") + "\n" + _strip_html(body or "")[:6000]
    if not text.strip():
        return None
    # 1. line containing both keyword and digit
    best = None
    for line in text.splitlines():
        if _NEAR_CODE_RE.search(line):
            m = _DIGIT_CODE_RE.search(line)
            if m:
                best = m.group(1)
                break
    # 2. otherwise first 4-8 digit run in body
    if not best:
        m = _DIGIT_CODE_RE.search(text)
        if m:
            best = m.group(1)
    # 3. otherwise alphanumeric token next to keyword
    if not best:
        for line in text.splitlines():
            if _NEAR_CODE_RE.search(line):
                m = _ALNUM_CODE_RE.search(line)
                if m:
                    best = m.group(1)
                    break
    if not best:
        return None
    return {
        "service": _guess_service(sender),
        "code":    best,
        "kind":    "otp" if best.isdigit() else "alnum",
        "note":    "heuristic (no AI)",
        "expires_in": "",
        "engine":  "heuristic",
    }


# ── LLM call helpers ───────────────────────────────────────────

_SYSTEM_PROMPT = (
    "You extract one-time verification codes from emails.\n"
    "Return ONLY a JSON object, no markdown, no commentary.\n"
    "Schema: {\"service\": str, \"code\": str, \"kind\": str, "
    "\"note\": str, \"expires_in\": str}.\n"
    "- service: brand or website the code is for (e.g. 'Epic Games', 'Gmail', 'Steam').\n"
    "- code: the actual verification code as a plain string (digits or alphanumeric, "
    "without surrounding spaces).\n"
    "- kind: one of 'otp' (numeric one-time code), 'alnum' (mixed letters+digits), "
    "'link' (no plain code, only a click-to-verify URL), 'unknown'.\n"
    "- note: short explanation (1 line) about what action this code is for "
    "(e.g. 'sign-in', 'password reset', '2FA setup').\n"
    "- expires_in: if the email mentions expiry, copy it as a short phrase "
    "(e.g. '10 minutes'). Otherwise empty string.\n"
    "If the email is NOT a verification/OTP email, return "
    "{\"service\":\"\",\"code\":\"\",\"kind\":\"unknown\","
    "\"note\":\"not a code email\",\"expires_in\":\"\"}.\n"
)


def _build_user_prompt(subject, body, sender):
    body = _strip_html(body or "")[:4000]
    return (
        f"Sender: {sender or '(unknown)'}\n"
        f"Subject: {subject or '(no subject)'}\n"
        f"---\n"
        f"{body}\n"
        f"---"
    )


def _http_post_json(url, headers, payload, timeout=12):
    data = json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, headers=headers, method="POST")
    ctx = ssl.create_default_context()
    with urlopen(req, timeout=timeout, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _coerce_json(text):
    """LLMs sometimes wrap JSON in markdown. Strip and parse."""
    if not text:
        return None
    s = text.strip()
    # strip fenced code blocks ```json ... ```
    m = re.search(r"```(?:json)?\s*(.+?)\s*```", s, re.S)
    if m:
        s = m.group(1).strip()
    # cut anything before first '{' / after last '}'
    if "{" in s and "}" in s:
        s = s[s.index("{"): s.rindex("}") + 1]
    try:
        return json.loads(s)
    except Exception:
        return None


# ── NVIDIA NIM ─────────────────────────────────────────────────
# OpenAI-compatible chat completion at https://integrate.api.nvidia.com/v1/chat/completions

NVIDIA_DEFAULT_MODEL = "meta/llama-3.1-70b-instruct"


def nvidia_extract(api_key, subject, body, sender,
                   model=NVIDIA_DEFAULT_MODEL, timeout=12):
    if not api_key:
        return None
    payload = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 200,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user",   "content": _build_user_prompt(subject, body, sender)},
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type":  "application/json",
        "Accept":        "application/json",
    }
    try:
        r = _http_post_json(
            "https://integrate.api.nvidia.com/v1/chat/completions",
            headers, payload, timeout=timeout,
        )
    except (HTTPError, URLError, TimeoutError) as e:
        raise RuntimeError(f"nvidia http: {e}")
    try:
        text = r["choices"][0]["message"]["content"]
    except Exception:
        raise RuntimeError(f"nvidia bad response: {str(r)[:200]}")
    js = _coerce_json(text)
    if not isinstance(js, dict):
        return None
    js["engine"] = "nvidia"
    return js


# ── Gemini (Google) ───────────────────────────────────────────

GEMINI_DEFAULT_MODEL = "gemini-1.5-flash"


def gemini_extract(api_key, subject, body, sender,
                   model=GEMINI_DEFAULT_MODEL, timeout=12):
    if not api_key:
        return None
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{model}:generateContent?key={api_key}")
    payload = {
        "contents": [{
            "role": "user",
            "parts": [{"text": _SYSTEM_PROMPT + "\n\n" +
                       _build_user_prompt(subject, body, sender)}]
        }],
        "generationConfig": {
            "temperature": 0.0,
            "maxOutputTokens": 200,
            "responseMimeType": "application/json",
        }
    }
    try:
        r = _http_post_json(
            url, {"Content-Type": "application/json"}, payload, timeout=timeout,
        )
    except (HTTPError, URLError, TimeoutError) as e:
        raise RuntimeError(f"gemini http: {e}")
    try:
        text = r["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        raise RuntimeError(f"gemini bad response: {str(r)[:200]}")
    js = _coerce_json(text)
    if not isinstance(js, dict):
        return None
    js["engine"] = "gemini"
    return js


# ── Top-level dispatcher ──────────────────────────────────────

def extract(subject, body, sender="", *,
            nvidia_key="", gemini_key="", prefer="nvidia",
            nvidia_model=NVIDIA_DEFAULT_MODEL,
            gemini_model=GEMINI_DEFAULT_MODEL,
            timeout=12):
    """
    Try AI providers in `prefer` order; fall back to heuristic if all fail or
    if no keys are configured. Returns dict or None.
    """
    if not looks_like_code_email(subject, body, sender):
        return None

    order = []
    if prefer == "gemini":
        if gemini_key: order.append(("gemini", gemini_key, gemini_model))
        if nvidia_key: order.append(("nvidia", nvidia_key, nvidia_model))
    else:
        if nvidia_key: order.append(("nvidia", nvidia_key, nvidia_model))
        if gemini_key: order.append(("gemini", gemini_key, gemini_model))

    last_err = ""
    for kind, key, model in order:
        try:
            if kind == "nvidia":
                r = nvidia_extract(key, subject, body, sender,
                                   model=model, timeout=timeout)
            else:
                r = gemini_extract(key, subject, body, sender,
                                   model=model, timeout=timeout)
            if r and r.get("code"):
                return r
            # if AI says "not a code email", honour that
            if r is not None and r.get("kind") == "unknown" and not r.get("code"):
                return None
        except Exception as e:
            last_err = str(e)
            continue

    # fallback heuristic
    h = heuristic_extract(subject, body, sender)
    if h:
        if last_err:
            h["note"] = (h.get("note") or "") + f"  (AI fallback: {last_err[:80]})"
        return h
    return None
