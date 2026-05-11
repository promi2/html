# -*- coding: utf-8 -*-
"""
SOCKS4 / SOCKS5 / HTTP proxy support for stdlib imaplib + smtplib.

PySocks (`socks` module) is used to build a proxied socket, then wrapped
in SSL/TLS the same way stdlib does.

Proxy config dict shapes:
    None                                       -> direct
    {"kind":"socks5","host":..,"port":..,"user":..,"pass":..}
    {"kind":"socks4","host":..,"port":..,"user":..}
    {"kind":"http",  "host":..,"port":..,"user":..,"pass":..}
    {"kind":"https", ...}                      # treated as HTTP CONNECT

String parsers accept ALL of these formats:
    "socks5://user:pass@host:1080"
    "socks5://host:1080:user:pass"           # scheme + colon-creds (user format)
    "http://host:port:user:pass"             # scheme + colon-creds (user format)
    "host:port"
    "host:port:user:pass"
    "user:pass@host:port"
    "http://host:port"

Passwords may contain dashes, underscores and even colons; the LAST `:` that
still leaves a valid port number is treated as the host/port separator.
"""

import socket
import ssl
import re
import time
from urllib.parse import urlparse


# ── optional dependency: PySocks ────────────────────────────────

try:
    import socks  # PySocks
    HAS_SOCKS = True
except Exception:
    socks = None
    HAS_SOCKS = False


PROXY_KINDS = {"socks5", "socks4", "http", "https"}


# ── parsing ─────────────────────────────────────────────────────

_KIND_PREFIX_RE = re.compile(r"^(socks5h?|socks4a?|socks|https?)://", re.I)


def _norm_kind(k):
    k = (k or "").lower()
    if k in ("socks", "socks5h"): return "socks5"
    if k == "socks4a":            return "socks4"
    return k


def parse_proxy(s):
    """Parse various proxy string formats into a dict, or None if invalid.

    Handles the tricky case `scheme://host:port:user:pass` where urlparse
    would otherwise choke (because urlparse can't deal with extra colons
    inside the netloc).
    """
    if not s:
        return None
    s = s.strip()
    if not s:
        return None

    kind = "socks5"
    m = _KIND_PREFIX_RE.match(s)
    if m:
        kind = _norm_kind(m.group(1))
        s = s[m.end():]                       # strip the scheme

    user = ""; pwd = ""; host = ""; port = None

    # 1) anything before `@` is creds (last @, since passwords can't contain @
    #    safely but hosts certainly can't either — last @ is conventional).
    if "@" in s:
        cred, s = s.rsplit("@", 1)
        if ":" in cred:
            user, pwd = cred.split(":", 1)
        else:
            user = cred

    # 2) split on `:`; first two are host/port, the rest (if any) are
    #    user/pass and can contain dashes/underscores/colons in the password.
    parts = s.split(":")
    if len(parts) < 2:
        return None
    host = parts[0].strip("/")
    try:
        port = int(parts[1])
    except ValueError:
        return None
    if len(parts) >= 4 and not (user or pwd):
        user = parts[2]
        pwd = ":".join(parts[3:])             # rejoin in case pass had `:`
    elif len(parts) == 3 and not (user or pwd):
        # Rare: host:port:singleblob — treat as just user (no pass).
        user = parts[2]

    if not host or not port:
        return None
    if port < 1 or port > 65535:
        return None
    if kind not in PROXY_KINDS:
        return None
    return {"kind": kind, "host": host, "port": int(port),
            "user": user, "pass": pwd}


def proxy_to_str(cfg, mask_password=True):
    """Render a proxy dict as 'kind://user:****@host:port' for display."""
    if not cfg:
        return ""
    kind = cfg.get("kind", "socks5")
    host = cfg.get("host", "")
    port = cfg.get("port", "")
    user = cfg.get("user", "")
    pwd  = cfg.get("pass", "")
    auth = ""
    if user or pwd:
        if mask_password:
            auth = f"{user}:{'•' * 6 if pwd else ''}@"
        else:
            auth = f"{user}:{pwd}@"
    return f"{kind}://{auth}{host}:{port}"


def proxy_to_url(cfg):
    """Render proxy dict as a full URL with creds (internal use)."""
    if not cfg:
        return ""
    auth = ""
    if cfg.get("user") or cfg.get("pass"):
        auth = f"{cfg.get('user','')}:{cfg.get('pass','')}@"
    return f"{cfg['kind']}://{auth}{cfg['host']}:{cfg['port']}"


def short_label(cfg, max_len=22):
    """Compact label for badges, like 'socks5://203.0.113.5:1080'."""
    if not cfg:
        return "direct"
    s = f"{cfg.get('kind','socks5')}://{cfg.get('host','')}:{cfg.get('port','')}"
    if len(s) > max_len:
        s = s[:max_len - 1] + "…"
    return s


# ── socket factory ─────────────────────────────────────────────

_PROXY_MAP = {
    "socks5": "PROXY_TYPE_SOCKS5",
    "socks4": "PROXY_TYPE_SOCKS4",
    "http":   "PROXY_TYPE_HTTP",
    "https":  "PROXY_TYPE_HTTP",
}


def make_socket(host, port, timeout=20, proxy_cfg=None):
    """Open a TCP socket to (host, port), optionally via a proxy."""
    if proxy_cfg:
        if not HAS_SOCKS:
            raise RuntimeError(
                "PySocks is not installed — pip install PySocks to use proxies."
            )
        proxy_type = getattr(socks, _PROXY_MAP[proxy_cfg["kind"]])
        s = socks.socksocket()
        s.set_proxy(
            proxy_type=proxy_type,
            addr=proxy_cfg["host"],
            port=int(proxy_cfg["port"]),
            rdns=True,
            username=proxy_cfg.get("user") or None,
            password=proxy_cfg.get("pass") or None,
        )
        s.settimeout(timeout)
        s.connect((host, port))
        return s
    return socket.create_connection((host, port), timeout=timeout)


def wrap_tls(sock, server_hostname, verify=True):
    """Wrap socket in TLS. If verify=False, cert checks are disabled."""
    ctx = ssl.create_default_context()
    if not verify:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx.wrap_socket(sock, server_hostname=server_hostname)


# ── proxy health test ──────────────────────────────────────────

# We try HTTPS first (port 443 is rarely blocked, and many proxies refuse
# clear-text 80). Endpoint must return JSON with at least "ip" and ideally
# country/region so we can show useful info on each tested proxy.
_TEST_ENDPOINTS = [
    # (host, port, want_tls, request_bytes)
    ("ifconfig.co",   443, True,
     b"GET /json HTTP/1.0\r\nHost: ifconfig.co\r\n"
     b"User-Agent: imap-studio/3\r\nAccept: application/json\r\n"
     b"Connection: close\r\n\r\n"),
    ("api.ipify.org", 443, True,
     b"GET /?format=json HTTP/1.0\r\nHost: api.ipify.org\r\n"
     b"Connection: close\r\n\r\n"),
    ("api.ipify.org", 80,  False,
     b"GET / HTTP/1.0\r\nHost: api.ipify.org\r\nConnection: close\r\n\r\n"),
]


def _parse_ip_country(body):
    """Pull (ip, country, region, city) from any of the json/text responses."""
    ip = ""; country = ""; region = ""; city = ""
    m = re.search(r'"ip"\s*:\s*"([^"]+)"', body)
    if m:
        ip = m.group(1)
    else:
        m = re.search(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b", body)
        if m:
            ip = m.group(1)
    m = re.search(r'"country(?:_iso)?"\s*:\s*"([^"]+)"', body)
    if m:
        country = m.group(1)
    else:
        m = re.search(r'"country_code"\s*:\s*"([^"]+)"', body)
        if m:
            country = m.group(1)
    m = re.search(r'"region(?:_name)?"\s*:\s*"([^"]+)"', body)
    if m:
        region = m.group(1)
    m = re.search(r'"city"\s*:\s*"([^"]+)"', body)
    if m:
        city = m.group(1)
    return ip, country, region, city


def _http_get_via_proxy(cfg, host, port, want_tls, req, timeout):
    """Open socket (via proxy if cfg), optional TLS, send req, read response."""
    raw = make_socket(host, port, timeout=timeout, proxy_cfg=cfg)
    try:
        s = wrap_tls(raw, host, verify=True) if want_tls else raw
        try:
            s.settimeout(timeout)
        except Exception:
            pass
        s.sendall(req)
        buf = b""
        while True:
            try:
                chunk = s.recv(4096)
            except Exception:
                break
            if not chunk:
                break
            buf += chunk
            if len(buf) > 16384:
                break
        try:
            s.close()
        except Exception:
            pass
        return buf
    except Exception:
        try: raw.close()
        except Exception: pass
        raise


def test_proxy(cfg, timeout=8):
    """
    Validate a proxy by routing an HTTPS request through it to a public
    IP-echo service.

    Returns:
        {"ok": bool, "ip": str, "country": str, "region": str, "city": str,
         "latency_ms": int, "endpoint": str, "error": str}
    """
    t0 = time.time()
    result = {"ok": False, "ip": "", "country": "", "region": "",
              "city": "", "latency_ms": 0, "endpoint": "", "error": ""}

    endpoints = _TEST_ENDPOINTS
    last_err = ""
    for host, port, want_tls, req in endpoints:
        try:
            buf = _http_get_via_proxy(cfg, host, port, want_tls, req, timeout)
            if not buf:
                last_err = f"no data from {host}"
                continue
            head, _, body = buf.partition(b"\r\n\r\n")
            text = body.decode("utf-8", "replace")
            ip, country, region, city = _parse_ip_country(text)
            if not ip:
                last_err = f"no ip in {host} response"
                continue
            result.update({
                "ok": True, "ip": ip, "country": country,
                "region": region, "city": city,
                "endpoint": host,
                "latency_ms": int((time.time() - t0) * 1000),
            })
            return result
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            continue
    result["error"] = last_err or "all endpoints failed"
    result["latency_ms"] = int((time.time() - t0) * 1000)
    return result


# ── multi-line parser (for "Bulk import proxies") ─────────────

def parse_proxies_text(text):
    """
    Parse a multi-line blob (one proxy per line, any of the supported formats).
    Returns (list_of_cfgs, list_of_bad_lines).
    Lines beginning with '#' or empty are ignored.
    """
    cfgs, bad = [], []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cfg = parse_proxy(line)
        if cfg:
            cfgs.append(cfg)
        else:
            bad.append(raw)
    return cfgs, bad
