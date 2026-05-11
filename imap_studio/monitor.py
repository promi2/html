# -*- coding: utf-8 -*-
"""
Background email monitor.

For each enabled (account, folder) it watches for new messages and, when a
message looks like a verification email, runs `ai_extract.extract` and pushes
a notification to Telegram.

Implementation:
- One QThread per (account, folder).
- Uses IMAP IDLE when the server advertises it (≈ real-time push).
- Falls back to polling every `poll_interval_sec` for servers without IDLE.
- A small SQLite-less seen-set in memory (and a JSON file for restart) keeps
  us from re-processing the same UIDs.
- Emits Qt signals so the GUI can show live activity.

Public API (singleton-ish manager):
    MonitorManager(get_settings_cb, get_accounts_cb, get_folders_for_account_cb)
        .reload(...)
        .stop_all()
        .on_event signal -> (level, message)
        .on_hit   signal -> (account, folder, mail_dict, ai_payload)
"""

import json
import re
import threading
import time
import socket
from pathlib import Path

from PyQt5.QtCore import QThread, pyqtSignal, QObject

from imap_net import SocksIMAP4_SSL
from mailparse import parse_raw, decode_str
import ai_extract
import telegram_notify
import storage


# ── Persistent "seen" set per account+folder ──────────────────

SEEN_FILE = storage.APP_DIR / "monitor_seen.json"


def _load_seen():
    if not SEEN_FILE.exists():
        return {}
    try:
        return json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_seen(d):
    try:
        SEEN_FILE.write_text(
            json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


_seen_lock = threading.Lock()
_seen_cache = _load_seen()


def _seen_key(email, folder):
    return f"{email}::{folder}"


def _is_seen(email, folder, uid):
    with _seen_lock:
        ks = _seen_cache.get(_seen_key(email, folder)) or []
        return uid in ks


def _mark_seen(email, folder, uid, cap=500):
    with _seen_lock:
        k = _seen_key(email, folder)
        lst = _seen_cache.get(k) or []
        if uid in lst:
            return
        lst.append(uid)
        if len(lst) > cap:
            lst = lst[-cap:]
        _seen_cache[k] = lst
        _save_seen(_seen_cache)


# ── Per-folder watcher ────────────────────────────────────────

class _Watcher(QThread):

    event = pyqtSignal(str, str)         # level, message
    hit   = pyqtSignal(str, str, dict, dict)   # account_email, folder, mail, ai

    def __init__(self, account, folder, settings_provider):
        super().__init__()
        self.account = account
        self.folder  = folder
        self._stop = threading.Event()
        self._settings_provider = settings_provider

    def stop(self):
        self._stop.set()

    def _settings(self):
        try:
            return self._settings_provider() or {}
        except Exception:
            return {}

    def _open(self, timeout):
        m = SocksIMAP4_SSL(
            host=self.account["imap_host"],
            port=int(self.account["imap_port"]),
            timeout=timeout,
            proxy_cfg=self.account.get("proxy"),
            verify_ssl=self.account.get("verify_ssl", True),
        )
        m.login(self.account["email"], self.account["password"])
        return m

    def _select(self, m):
        try:
            m.select(f'"{self.folder}"', readonly=True)
        except Exception:
            m.select(self.folder, readonly=True)

    def _fetch_uid(self, m, uid):
        st, hdr = m.uid("FETCH", uid,
            "(FLAGS BODY.PEEK[HEADER.FIELDS (SUBJECT FROM TO DATE)])")
        flags_str = ""
        raw = b""
        if st != "OK" or not hdr:
            return None
        for chunk in hdr:
            if isinstance(chunk, tuple):
                raw += chunk[1] or b""
                if chunk[0]:
                    flags_str += chunk[0].decode("utf-8", errors="ignore")
        parsed = parse_raw(raw)
        parsed["uid"] = uid.decode() if isinstance(uid, bytes) else str(uid)
        parsed["unread"] = "\\Seen" not in flags_str
        return parsed

    def _fetch_body(self, m, uid):
        st, data = m.uid("FETCH", uid, "(RFC822)")
        if st != "OK" or not data or not data[0]:
            return None
        raw = b""
        for chunk in data:
            if isinstance(chunk, tuple):
                raw += chunk[1] or b""
        try:
            return parse_raw(raw)
        except Exception:
            return None

    def _capabilities_have_idle(self, m):
        try:
            st, caps = m.capability()
            if st != "OK" or not caps:
                return False
            blob = b" ".join(caps).decode("ascii", "ignore").upper()
            return "IDLE" in blob.split()
        except Exception:
            return False

    def _process_uid(self, m, uid):
        if _is_seen(self.account["email"], self.folder, uid):
            return
        hdr = self._fetch_uid(m, uid)
        if not hdr:
            _mark_seen(self.account["email"], self.folder, uid)
            return
        subj = hdr.get("subject") or ""
        sender = hdr.get("from_addr") or hdr.get("from_name") or ""
        preview = (hdr.get("preview") or "")

        # If pre-filter doesn't match, skip cheaply.
        if not ai_extract.looks_like_code_email(subj, preview, sender):
            _mark_seen(self.account["email"], self.folder, uid)
            return

        # We need the body. Fetch full RFC822.
        body_msg = self._fetch_body(m, uid)
        if body_msg:
            body = body_msg.get("body_plain") or body_msg.get("body_html") or ""
        else:
            body = preview

        s = self._settings()
        ai_out = None
        try:
            ai_out = ai_extract.extract(
                subj, body, sender,
                nvidia_key=s.get("nvidia_key", ""),
                gemini_key=s.get("gemini_key", ""),
                prefer=s.get("ai_provider", "nvidia"),
                timeout=s.get("ai_timeout", 12),
            )
        except Exception as e:
            self.event.emit("warn", f"AI extract failed: {e}")

        _mark_seen(self.account["email"], self.folder, uid)

        if not ai_out or not (ai_out.get("code") or "").strip():
            return  # no code → no notify

        # Notify Telegram (best-effort).
        bot   = s.get("telegram_bot_token", "")
        chat  = s.get("telegram_chat_id", "")
        if bot and chat and s.get("telegram_enabled", True):
            msg = telegram_notify.format_code_message(
                ai_out,
                account=self.account["email"],
                folder=self.folder,
                date_pretty=hdr.get("date_pretty") or "",
            )
            try:
                telegram_notify.send_message(bot, chat, msg)
                self.event.emit("ok", f"→ TG {self.account['email']} · {ai_out.get('service','?')} · {ai_out.get('code')}")
            except Exception as e:
                self.event.emit("err", f"TG send failed: {e}")

        self.hit.emit(self.account["email"], self.folder, hdr, ai_out)

    def _scan_recent_once(self, m, limit):
        st, data = m.uid("SEARCH", None, "ALL")
        if st != "OK" or not data or not data[0]:
            return []
        uids = data[0].split()[-limit:]
        return [u.decode() if isinstance(u, bytes) else str(u) for u in uids]

    def _idle_loop(self, m, idle_secs):
        """Run IDLE for up to idle_secs, then return."""
        # Talk to IMAP server raw — imaplib doesn't have built-in IDLE in stdlib.
        tag = m._new_tag()
        try:
            m.send(b"%s IDLE\r\n" % tag)
        except Exception:
            return False
        # Read continuation marker '+'
        try:
            line = m.readline()
            if not line.startswith(b"+"):
                # bad continuation
                return False
        except Exception:
            return False

        end_at = time.time() + idle_secs
        got_event = False
        # We poll the socket file with a short timeout.
        try:
            sock = m.sock
            sock.settimeout(2.0)
        except Exception:
            sock = None

        while not self._stop.is_set() and time.time() < end_at:
            try:
                line = m.readline()
            except socket.timeout:
                continue
            except Exception:
                break
            if not line:
                break
            line_str = line.decode("utf-8", "ignore").strip()
            # Any untagged response (EXISTS, EXPUNGE, RECENT) → mailbox changed
            if " EXISTS" in line_str or " RECENT" in line_str or " FETCH" in line_str:
                got_event = True
                break

        # End IDLE
        try:
            m.send(b"DONE\r\n")
            # consume tagged completion
            try:
                m.readline()
            except Exception:
                pass
        except Exception:
            pass
        return got_event

    def run(self):
        idle_supported = None
        backoff = 5
        m = None
        try:
            while not self._stop.is_set():
                s = self._settings()
                if not s.get("monitor_enabled", True):
                    self._stop.wait(2.0)
                    continue
                timeout = int(s.get("imap_timeout", 25))
                poll    = max(10, int(s.get("monitor_poll_sec", 30)))
                limit   = int(s.get("monitor_initial_limit", 30))

                if m is None:
                    try:
                        m = self._open(timeout=timeout)
                        self._select(m)
                        idle_supported = self._capabilities_have_idle(m)
                        self.event.emit("info",
                            f"watching {self.account['email']} · {self.folder} "
                            f"({'IDLE' if idle_supported else 'POLL'})")
                        # initial uid set goes to seen, so we only notify on NEW mail
                        for uid in self._scan_recent_once(m, limit):
                            if not _is_seen(self.account["email"], self.folder, uid):
                                _mark_seen(self.account["email"], self.folder, uid)
                        backoff = 5
                    except Exception as e:
                        self.event.emit("err",
                            f"monitor login {self.account['email']}: {e}")
                        m = None
                        self._stop.wait(backoff)
                        backoff = min(backoff * 2, 120)
                        continue

                try:
                    if idle_supported:
                        # IDLE bursts of up to 28 min (server limit ~29min)
                        got = self._idle_loop(m, idle_secs=min(poll * 10, 28 * 60))
                        # On change OR on natural exit, re-scan ALL and process new UIDs
                        try:
                            self._select(m)
                        except Exception:
                            pass
                        for uid in self._scan_recent_once(m, limit):
                            if self._stop.is_set():
                                break
                            self._process_uid(m, uid)
                    else:
                        # polling mode
                        try:
                            self._select(m)
                        except Exception:
                            pass
                        for uid in self._scan_recent_once(m, limit):
                            if self._stop.is_set():
                                break
                            self._process_uid(m, uid)
                        self._stop.wait(poll)
                except Exception as e:
                    self.event.emit("warn",
                        f"monitor {self.account['email']}: {e} (reconnecting)")
                    try: m.logout()
                    except Exception: pass
                    m = None
                    self._stop.wait(backoff)
                    backoff = min(backoff * 2, 120)
                    continue
        finally:
            if m is not None:
                try: m.logout()
                except Exception: pass


# ── Manager ───────────────────────────────────────────────────

class MonitorManager(QObject):
    event = pyqtSignal(str, str)                          # level, msg
    hit   = pyqtSignal(str, str, dict, dict)              # account, folder, hdr, ai

    def __init__(self, settings_provider):
        super().__init__()
        self._settings_provider = settings_provider
        self._watchers = {}   # key: (email, folder) -> _Watcher
        self._lock = threading.Lock()

    def _key(self, email, folder):
        return (email, folder)

    def _bus(self, level, msg):
        self.event.emit(level, msg)

    def _bus_hit(self, email, folder, hdr, ai):
        self.hit.emit(email, folder, hdr, ai)

    def start(self, account, folder):
        k = self._key(account["email"], folder)
        with self._lock:
            if k in self._watchers:
                return
            w = _Watcher(account, folder, self._settings_provider)
            w.event.connect(self._bus)
            w.hit.connect(self._bus_hit)
            w.start()
            self._watchers[k] = w
        self._bus("info", f"+ {account['email']} · {folder}")

    def stop(self, email, folder):
        k = self._key(email, folder)
        with self._lock:
            w = self._watchers.pop(k, None)
        if w:
            w.stop()
            self._bus("info", f"– {email} · {folder}")

    def reload(self, jobs):
        """
        Reconcile running watchers to `jobs` = list of (account_dict, folder_name).
        Adds missing, stops removed, leaves existing untouched.
        """
        want = {(j[0]["email"], j[1]): j[0] for j in jobs}
        # Stop removed
        with self._lock:
            current = list(self._watchers.keys())
        for k in current:
            if k not in want:
                self.stop(*k)
        # Start new
        for (email, folder), acc in want.items():
            k = (email, folder)
            with self._lock:
                running = k in self._watchers
            if not running:
                self.start(acc, folder)

    def stop_all(self):
        with self._lock:
            keys = list(self._watchers.keys())
        for k in keys:
            self.stop(*k)

    def running_count(self):
        with self._lock:
            return len(self._watchers)

    def running_jobs(self):
        with self._lock:
            return list(self._watchers.keys())
