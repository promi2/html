# -*- coding: utf-8 -*-
"""
Proxy pool — list of named proxies with stored test results and assignment
modes for accounts (per-account / round-robin / sticky-by-domain).

Each entry shape (kept in proxies.json; passwords in keyring):
    {
        "id":       "px_xxxxxxxxxxxx",
        "name":     "Hadiach UA #1",
        "kind":     "socks5",            # socks5 / socks4 / http / https
        "host":     "1.2.3.4",
        "port":     1080,
        "user":     "u",
        # "pass":   "p"          -> NEVER stored here, only in keyring
        "tag":      "residential",        # residential / dc / mobile / custom
        "last_ok":      True,
        "last_ip":      "1.2.3.4",
        "last_country": "UA",
        "last_region":  "Poltava Oblast",
        "last_city":    "Hadiach",
        "last_lat":     320,             # ms
        "last_check":   "2026-05-11 04:20",
        "enabled":      True
    }
"""

import time
from datetime import datetime

import storage
import proxy_net


VALID_TAGS = ("residential", "dc", "mobile", "custom")


# ── Persistence (with password hydration from keyring) ──────────

def load_pool():
    """Load proxies and hydrate `pass` from keyring."""
    pool = storage.load_proxies()
    for px in pool:
        pwd = storage.get_proxy_password(px["id"])
        if pwd is not None:
            px["pass"] = pwd
        else:
            px.setdefault("pass", "")
    return pool


def save_pool(pool):
    """Save proxies, moving `pass` to keyring; never store passwords in JSON."""
    sanitized = []
    for px in pool:
        pid = px.get("id") or storage.new_proxy_id()
        pwd = px.get("pass", "")
        if pwd:
            storage.set_proxy_password(pid, pwd)
        # write without password
        rec = {k: v for k, v in px.items() if k != "pass"}
        rec["id"] = pid
        sanitized.append(rec)
    storage.save_proxies(sanitized)


def remove(pool, proxy_id):
    """Remove proxy by id, also delete its keyring entry."""
    pool = [p for p in pool if p.get("id") != proxy_id]
    storage.delete_proxy_password(proxy_id)
    save_pool(pool)
    return pool


# ── Cfg <-> Entry helpers ───────────────────────────────────────

def to_cfg(entry):
    """Entry -> proxy_net cfg dict (used for actual connections)."""
    if not entry:
        return None
    return {
        "kind": entry.get("kind", "socks5"),
        "host": entry.get("host", ""),
        "port": int(entry.get("port", 0)),
        "user": entry.get("user", "") or "",
        "pass": entry.get("pass", "") or "",
    }


def from_cfg(cfg, name="", tag="custom"):
    """Build a pool entry from a proxy_net cfg dict."""
    return {
        "id":           storage.new_proxy_id(),
        "name":         name or proxy_net.short_label(cfg, max_len=40),
        "kind":         cfg.get("kind", "socks5"),
        "host":         cfg.get("host", ""),
        "port":         int(cfg.get("port", 0)),
        "user":         cfg.get("user", "") or "",
        "pass":         cfg.get("pass", "") or "",
        "tag":          tag if tag in VALID_TAGS else "custom",
        "last_ok":      None,
        "last_ip":      "",
        "last_country": "",
        "last_region":  "",
        "last_city":    "",
        "last_lat":     0,
        "last_check":   "",
        "enabled":      True,
    }


# ── Bulk import / dedupe ────────────────────────────────────────

def _key(entry):
    return (entry.get("kind"), entry.get("host"),
            int(entry.get("port", 0)), entry.get("user") or "")


def import_text(pool, text, tag="custom"):
    """
    Parse a text blob (one proxy per line), append non-duplicates to pool.
    Returns (added, skipped_existing, bad_lines).
    """
    cfgs, bad = proxy_net.parse_proxies_text(text)
    existing = {_key(p) for p in pool}
    added, dup = 0, 0
    for c in cfgs:
        e = from_cfg(c, tag=tag)
        k = _key(e)
        if k in existing:
            dup += 1
            continue
        existing.add(k)
        pool.append(e)
        added += 1
    return added, dup, bad


# ── Assignment strategies ───────────────────────────────────────

def assign_round_robin(accounts, pool, per_proxy=1):
    """
    Mutate `accounts`, setting account['proxy_id'] using RR over enabled proxies.
    `per_proxy` accounts share each proxy.
    Returns the mutated accounts list (in-place mutation but returned for chain).
    """
    enabled = [p for p in pool if p.get("enabled", True)]
    if not enabled:
        for a in accounts:
            a["proxy_id"] = ""
        return accounts
    idx = 0
    used = 0
    for a in accounts:
        a["proxy_id"] = enabled[idx]["id"]
        used += 1
        if used >= max(1, per_proxy):
            idx = (idx + 1) % len(enabled)
            used = 0
    return accounts


def resolve(accounts, pool):
    """
    Build {email: (cfg, label)} mapping from accounts using their proxy_id.
    If account has no proxy_id or pool is empty, cfg is None ("direct").
    """
    pool_by_id = {p["id"]: p for p in pool}
    out = {}
    for a in accounts:
        pid = a.get("proxy_id") or ""
        entry = pool_by_id.get(pid)
        if entry:
            out[a["email"]] = (to_cfg(entry), entry.get("name") or
                               proxy_net.short_label(to_cfg(entry)))
        else:
            out[a["email"]] = (None, "")
    return out


def resolve_id(proxy_id, pool=None):
    """Look up a single proxy by id and return its proxy_net cfg dict, or None.

    Convenience for the common case "I just have one account, give me its
    proxy config". Callers that already loaded the pool can pass it in to
    avoid re-reading from disk.
    """
    if not proxy_id:
        return None
    if pool is None:
        try:
            pool = load_pool()
        except Exception:
            return None
    for entry in pool:
        if entry.get("id") == proxy_id:
            return to_cfg(entry)
    return None


# ── Test helpers ────────────────────────────────────────────────

def stamp_result(entry, test_result):
    """Apply a proxy_net.test_proxy() result onto an entry in-place."""
    entry["last_ok"]      = bool(test_result.get("ok"))
    entry["last_ip"]      = test_result.get("ip", "") or ""
    entry["last_country"] = test_result.get("country", "") or ""
    entry["last_region"]  = test_result.get("region", "") or ""
    entry["last_city"]    = test_result.get("city", "") or ""
    entry["last_lat"]     = int(test_result.get("latency_ms", 0) or 0)
    entry["last_error"]   = test_result.get("error", "") or ""
    entry["last_check"]   = datetime.now().strftime("%Y-%m-%d %H:%M")
    return entry
