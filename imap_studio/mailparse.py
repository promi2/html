# -*- coding: utf-8 -*-
"""Email parsing helpers (Subject/From/Date/Body/Attachments)."""

import email
import email.policy
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime, parseaddr
from html import unescape
import re


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


def decode_str(s):
    if s is None:
        return ""
    if isinstance(s, bytes):
        try:
            s = s.decode("utf-8")
        except UnicodeDecodeError:
            s = s.decode("latin-1", errors="ignore")
    try:
        return str(make_header(decode_header(s)))
    except Exception:
        return s


def address_pair(s):
    """Return (display_name, email_addr)."""
    if not s:
        return ("", "")
    name, addr = parseaddr(s)
    return (decode_str(name), addr)


def parse_date(date_str):
    """Return (iso_str, pretty_str)."""
    if not date_str:
        return ("", "")
    try:
        dt = parsedate_to_datetime(date_str)
        return (dt.isoformat(timespec="seconds"),
                dt.strftime("%d.%m.%Y %H:%M"))
    except Exception:
        return (date_str, date_str)


def _decode_payload(part):
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def html_to_text(html):
    """Cheap HTML → text. (For preview only; the viewer uses real HTML.)"""
    if not html:
        return ""
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", html,
               flags=re.IGNORECASE | re.DOTALL)
    s = _HTML_TAG_RE.sub(" ", s)
    s = unescape(s)
    s = _WHITESPACE_RE.sub(" ", s)
    return s.strip()


def get_body(msg):
    """
    Extract best-effort body. Returns dict {plain, html, preview}.
    Attachments are NOT included here.
    """
    plain_parts = []
    html_parts = []

    if msg.is_multipart():
        for part in msg.walk():
            cd = (part.get("Content-Disposition") or "").lower()
            if "attachment" in cd:
                continue
            ctype = part.get_content_type()
            if ctype == "text/plain":
                plain_parts.append(_decode_payload(part))
            elif ctype == "text/html":
                html_parts.append(_decode_payload(part))
    else:
        ctype = msg.get_content_type()
        body = _decode_payload(msg)
        if ctype == "text/html":
            html_parts.append(body)
        else:
            plain_parts.append(body)

    plain = "\n".join(p for p in plain_parts if p).strip()
    html  = "\n".join(p for p in html_parts  if p).strip()

    if plain:
        preview = plain
    elif html:
        preview = html_to_text(html)
    else:
        preview = ""
    preview = preview[:240].strip()

    if not plain and html:
        plain = html_to_text(html)

    return {"plain": plain, "html": html, "preview": preview}


def get_attachments_meta(msg):
    """Return list of attachment dicts (without payload) for UI display."""
    out = []
    if not msg.is_multipart():
        return out
    for part in msg.walk():
        cd = (part.get("Content-Disposition") or "").lower()
        fname = part.get_filename()
        if "attachment" in cd or fname:
            name = decode_str(fname or "attachment")
            payload = part.get_payload(decode=True)
            size = len(payload) if payload else 0
            out.append({
                "filename": name,
                "size": size,
                "content_type": part.get_content_type(),
            })
    return out


def get_attachment_payload(msg, filename):
    """Return raw bytes for a named attachment, or None."""
    if not msg.is_multipart():
        return None
    for part in msg.walk():
        fname = decode_str(part.get_filename() or "")
        if fname == filename:
            return part.get_payload(decode=True)
    return None


def parse_raw(raw_bytes):
    """Parse raw RFC822 bytes into our dict view."""
    msg = email.message_from_bytes(raw_bytes, policy=email.policy.default)
    subject = decode_str(msg.get("Subject", "(без темы)"))
    from_name, from_addr = address_pair(msg.get("From"))
    to_name,   to_addr   = address_pair(msg.get("To"))
    date_iso, date_pretty = parse_date(msg.get("Date"))
    body = get_body(msg)
    attachments = get_attachments_meta(msg)

    return {
        "subject":     subject,
        "from_name":   from_name,
        "from_addr":   from_addr,
        "to_name":     to_name,
        "to_addr":     to_addr,
        "date_iso":    date_iso,
        "date_pretty": date_pretty,
        "plain":       body["plain"],
        "html":        body["html"],
        "preview":     body["preview"],
        "attachments": attachments,
        "_raw_msg":    msg,
    }
