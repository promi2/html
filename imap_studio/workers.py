# -*- coding: utf-8 -*-
"""
Background QThread workers — all IMAP/SMTP traffic runs here.

Includes parallel bulk workers (BulkCheckWorker, BulkFlagWorker, BulkDeleteWorker,
UnifiedInboxWorker, ProxyTestWorker, ProxyPoolTestWorker) that use a
ThreadPoolExecutor internally so the UI stays responsive while many accounts
are processed at once.
"""

import re
import socket
import imaplib
import smtplib
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid

from PyQt5.QtCore import QThread, pyqtSignal

from imap_net import SocksIMAP4_SSL
from smtp_net import SocksSMTP_SSL, SocksSMTP
from mailparse import parse_raw
import proxy_net


# ── Standardised error mapping ──────────────────────────────

def _err(e):
    if isinstance(e, imaplib.IMAP4.error):
        msg = str(e).replace("b'", "'")
        return f"IMAP error: {msg[:200]}"
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return f"SMTP auth failed: {e.smtp_code} {e.smtp_error}"
    if isinstance(e, smtplib.SMTPException):
        return f"SMTP error: {e}"
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "Timeout connecting to server"
    if isinstance(e, ConnectionRefusedError):
        return "Connection refused (check host/port/proxy)"
    if isinstance(e, socket.gaierror):
        return f"DNS/address error: {e}"
    if isinstance(e, OSError) and "proxy" in str(e).lower():
        return f"Proxy error: {e}"
    return f"{type(e).__name__}: {str(e)[:200]}"


# ── Connection helpers ─────────────────────────────────────

def open_imap(account, timeout=20):
    m = SocksIMAP4_SSL(
        host=account["imap_host"],
        port=int(account["imap_port"]),
        timeout=timeout,
        proxy_cfg=account.get("proxy"),
        verify_ssl=account.get("verify_ssl", True),
    )
    m.login(account["email"], account["password"])
    return m


def open_smtp(account, timeout=30):
    port = int(account.get("smtp_port", 465))
    if port == 465:
        s = SocksSMTP_SSL(
            host=account["smtp_host"], port=port, timeout=timeout,
            proxy_cfg=account.get("proxy"),
            verify_ssl=account.get("verify_ssl", True),
        )
    else:
        s = SocksSMTP(
            host=account["smtp_host"], port=port, timeout=timeout,
            proxy_cfg=account.get("proxy"),
            verify_ssl=account.get("verify_ssl", True),
        )
        s.ehlo()
        s.starttls_safe()
        s.ehlo()
    s.login(account["email"], account["password"])
    return s


# ── Per-folder light helpers ──────────────────────────────

def _select_folder(m, folder, readonly=True):
    try:
        m.select(f'"{folder}"', readonly=readonly)
    except Exception:
        m.select(folder, readonly=readonly)


def _parse_list_line(raw):
    try:
        line = raw.decode("utf-8", errors="ignore") if isinstance(raw, bytes) else raw
    except Exception:
        line = str(raw)
    m = re.match(r'\(([^)]*)\)\s+"([^"]*)"\s+(.+)', line)
    if not m:
        return None
    flags, delim, name = m.group(1), m.group(2), m.group(3).strip()
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1]
    return name, flags, delim


# ── Single-account workers (kept from v1) ──────────────────

class TestLoginWorker(QThread):
    ok = pyqtSignal(dict)
    err = pyqtSignal(str)

    def __init__(self, account, test_smtp=True):
        super().__init__()
        self.account = account
        self.test_smtp = test_smtp

    def run(self):
        info = {"imap_ok": False, "smtp_ok": False, "capabilities": "", "smtp_err": ""}
        try:
            m = open_imap(self.account, timeout=20)
            info["imap_ok"] = True
            try:
                caps = m.capability()
                if caps and caps[1]:
                    info["capabilities"] = b" ".join(caps[1]).decode("ascii", errors="ignore")
            except Exception:
                pass
            try: m.logout()
            except Exception: pass
        except Exception as e:
            self.err.emit(_err(e))
            return

        if self.test_smtp and self.account.get("smtp_host"):
            try:
                s = open_smtp(self.account, timeout=20)
                info["smtp_ok"] = True
                try: s.quit()
                except Exception: pass
            except Exception as e:
                info["smtp_err"] = _err(e)

        self.ok.emit(info)


class ListFoldersWorker(QThread):
    ok = pyqtSignal(list)
    err = pyqtSignal(str)

    def __init__(self, account):
        super().__init__()
        self.account = account

    def run(self):
        try:
            m = open_imap(self.account)
            status, data = m.list()
            folders = []
            if status == "OK":
                for raw in data:
                    if not raw:
                        continue
                    p = _parse_list_line(raw)
                    if p:
                        folders.append(p)
            try: m.logout()
            except Exception: pass
            self.ok.emit(folders)
        except Exception as e:
            self.err.emit(_err(e))


class FetchHeadersWorker(QThread):
    progress = pyqtSignal(int, int)
    ok = pyqtSignal(list)
    err = pyqtSignal(str)

    def __init__(self, account, folder, limit=200, search="ALL"):
        super().__init__()
        self.account = account
        self.folder = folder
        self.limit = limit
        self.search = search
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            m = open_imap(self.account)
            _select_folder(m, self.folder, readonly=True)

            status, data = m.uid("SEARCH", None, self.search)
            if status != "OK" or not data or not data[0]:
                self.ok.emit([])
                try: m.logout()
                except Exception: pass
                return
            uids = data[0].split()
            uids = uids[-self.limit:]
            uids.reverse()

            results = []
            total = len(uids)
            for i, uid in enumerate(uids, 1):
                if self._stop:
                    break
                try:
                    status, hdr = m.uid("FETCH", uid,
                        "(FLAGS BODY.PEEK[HEADER.FIELDS (SUBJECT FROM TO DATE)])")
                    if status != "OK" or not hdr:
                        continue
                    raw = b""
                    flags_str = ""
                    for chunk in hdr:
                        if isinstance(chunk, tuple):
                            raw += chunk[1] or b""
                            if chunk[0]:
                                flags_str += chunk[0].decode("utf-8", errors="ignore")
                        elif isinstance(chunk, bytes):
                            flags_str += chunk.decode("utf-8", errors="ignore")
                    parsed = parse_raw(raw)
                    parsed["uid"] = uid.decode() if isinstance(uid, bytes) else str(uid)
                    parsed["unread"] = "\\Seen" not in flags_str
                    parsed["flagged"] = "\\Flagged" in flags_str
                    parsed["answered"] = "\\Answered" in flags_str
                    results.append(parsed)
                except Exception:
                    continue
                if i % 5 == 0 or i == total:
                    self.progress.emit(i, total)

            try: m.logout()
            except Exception: pass
            self.ok.emit(results)
        except Exception as e:
            self.err.emit(_err(e))


class FetchFullWorker(QThread):
    ok = pyqtSignal(dict, bytes)
    err = pyqtSignal(str)

    def __init__(self, account, folder, uid, mark_seen=True):
        super().__init__()
        self.account = account
        self.folder = folder
        self.uid = uid
        self.mark_seen = mark_seen

    def run(self):
        try:
            m = open_imap(self.account)
            _select_folder(m, self.folder, readonly=False)
            status, data = m.uid("FETCH", self.uid, "(RFC822)")
            if status != "OK" or not data or not data[0]:
                self.err.emit("Сообщение не найдено")
                try: m.logout()
                except Exception: pass
                return
            raw = b""
            for chunk in data:
                if isinstance(chunk, tuple):
                    raw += chunk[1] or b""
            if self.mark_seen:
                try: m.uid("STORE", self.uid, "+FLAGS", "\\Seen")
                except Exception: pass
            try: m.logout()
            except Exception: pass

            parsed = parse_raw(raw)
            parsed["uid"] = self.uid
            self.ok.emit(parsed, raw)
        except Exception as e:
            self.err.emit(_err(e))


class FlagWorker(QThread):
    ok = pyqtSignal()
    err = pyqtSignal(str)

    def __init__(self, account, folder, uid, flag, add=True):
        super().__init__()
        self.account = account
        self.folder = folder
        self.uid = uid
        self.flag = flag
        self.add = add

    def run(self):
        try:
            m = open_imap(self.account)
            _select_folder(m, self.folder, readonly=False)
            op = "+FLAGS" if self.add else "-FLAGS"
            m.uid("STORE", self.uid, op, self.flag)
            try: m.logout()
            except Exception: pass
            self.ok.emit()
        except Exception as e:
            self.err.emit(_err(e))


class DeleteWorker(QThread):
    ok = pyqtSignal()
    err = pyqtSignal(str)

    def __init__(self, account, folder, uid, trash_folder=None):
        super().__init__()
        self.account = account
        self.folder = folder
        self.uid = uid
        self.trash_folder = trash_folder

    def run(self):
        try:
            m = open_imap(self.account)
            _select_folder(m, self.folder, readonly=False)
            if self.trash_folder:
                try: m.uid("COPY", self.uid, f'"{self.trash_folder}"')
                except Exception: pass
            m.uid("STORE", self.uid, "+FLAGS", "\\Deleted")
            try: m.expunge()
            except Exception: pass
            try: m.logout()
            except Exception: pass
            self.ok.emit()
        except Exception as e:
            self.err.emit(_err(e))


class MoveWorker(QThread):
    ok = pyqtSignal()
    err = pyqtSignal(str)

    def __init__(self, account, src_folder, dest_folder, uid):
        super().__init__()
        self.account = account
        self.src = src_folder
        self.dest = dest_folder
        self.uid = uid

    def run(self):
        try:
            m = open_imap(self.account)
            _select_folder(m, self.src, readonly=False)
            m.uid("COPY", self.uid, f'"{self.dest}"')
            m.uid("STORE", self.uid, "+FLAGS", "\\Deleted")
            try: m.expunge()
            except Exception: pass
            try: m.logout()
            except Exception: pass
            self.ok.emit()
        except Exception as e:
            self.err.emit(_err(e))


class SendWorker(QThread):
    ok = pyqtSignal()
    err = pyqtSignal(str)

    def __init__(self, account, to_addr, subject, body_plain, body_html=None,
                 cc=None, bcc=None, save_to_sent=True, sent_folder=None,
                 reply_to_msgid=None, in_reply_to_refs=None):
        super().__init__()
        self.account = account
        self.to_addr = to_addr
        self.subject = subject
        self.body_plain = body_plain
        self.body_html = body_html
        self.cc = cc or ""
        self.bcc = bcc or ""
        self.save_to_sent = save_to_sent
        self.sent_folder = sent_folder
        self.reply_to_msgid = reply_to_msgid
        self.in_reply_to_refs = in_reply_to_refs

    def _build(self):
        if self.body_html:
            msg = MIMEMultipart("alternative")
            msg.attach(MIMEText(self.body_plain or "", "plain", "utf-8"))
            msg.attach(MIMEText(self.body_html, "html", "utf-8"))
        else:
            msg = MIMEText(self.body_plain or "", "plain", "utf-8")
        msg["Subject"] = self.subject or ""
        msg["From"] = self.account["email"]
        msg["To"] = self.to_addr
        if self.cc:
            msg["Cc"] = self.cc
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid()
        if self.reply_to_msgid:
            msg["In-Reply-To"] = self.reply_to_msgid
            msg["References"] = (self.in_reply_to_refs or "") + " " + self.reply_to_msgid
        return msg

    def run(self):
        try:
            msg = self._build()
            recipients = [a.strip() for a in
                          (self.to_addr + "," + self.cc + "," + self.bcc).split(",")
                          if a.strip()]
            s = open_smtp(self.account, timeout=30)
            s.sendmail(self.account["email"], recipients, msg.as_bytes())
            try: s.quit()
            except Exception: pass

            if self.save_to_sent and self.sent_folder:
                try:
                    m = open_imap(self.account, timeout=20)
                    m.append(self.sent_folder, "\\Seen", None, msg.as_bytes())
                    try: m.logout()
                    except Exception: pass
                except Exception:
                    pass
            self.ok.emit()
        except Exception as e:
            self.err.emit(_err(e))


class SearchWorker(QThread):
    ok = pyqtSignal(list)
    err = pyqtSignal(str)

    def __init__(self, account, folder, criteria, limit=100):
        super().__init__()
        self.account = account
        self.folder = folder
        self.criteria = criteria
        self.limit = limit

    def run(self):
        try:
            m = open_imap(self.account)
            _select_folder(m, self.folder, readonly=True)
            status, data = m.uid("SEARCH", None, self.criteria)
            uids = []
            if status == "OK" and data and data[0]:
                uids = data[0].split()
            uids = uids[-self.limit:]
            uids.reverse()
            results = []
            for uid in uids:
                try:
                    status, hdr = m.uid("FETCH", uid,
                        "(FLAGS BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE)])")
                    if status != "OK" or not hdr:
                        continue
                    raw = b""
                    flags_str = ""
                    for chunk in hdr:
                        if isinstance(chunk, tuple):
                            raw += chunk[1] or b""
                            if chunk[0]:
                                flags_str += chunk[0].decode("utf-8", errors="ignore")
                    parsed = parse_raw(raw)
                    parsed["uid"] = uid.decode() if isinstance(uid, bytes) else str(uid)
                    parsed["unread"] = "\\Seen" not in flags_str
                    results.append(parsed)
                except Exception:
                    continue
            try: m.logout()
            except Exception: pass
            self.ok.emit(results)
        except Exception as e:
            self.err.emit(_err(e))


# ── Parallel bulk workers ─────────────────────────────────

class BulkCheckWorker(QThread):
    """Test IMAP login for many accounts in parallel.

    Emits `progress(email, status, message)` per account where status is
    'busy', 'ok', or 'err'. Emits `done(summary_dict)` at the end.
    """
    progress = pyqtSignal(str, str, str)
    done = pyqtSignal(dict)

    def __init__(self, accounts, concurrency=5, timeout=18, test_smtp=False):
        super().__init__()
        self.accounts = list(accounts)
        self.concurrency = max(1, int(concurrency))
        self.timeout = timeout
        self.test_smtp = test_smtp
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def _check_one(self, acc):
        email = acc["email"]
        if self._stop.is_set():
            return email, "skip", "stopped"
        self.progress.emit(email, "busy", "")
        try:
            m = open_imap(acc, timeout=self.timeout)
            try:
                m.noop()
            except Exception:
                pass
            try: m.logout()
            except Exception: pass
            smtp_ok, smtp_err = None, ""
            if self.test_smtp and acc.get("smtp_host"):
                try:
                    s = open_smtp(acc, timeout=self.timeout)
                    smtp_ok = True
                    try: s.quit()
                    except Exception: pass
                except Exception as e:
                    smtp_ok = False
                    smtp_err = _err(e)
            msg = "ok"
            if self.test_smtp:
                msg = f"imap ok; smtp {'ok' if smtp_ok else 'err'}"
                if smtp_err:
                    msg += f": {smtp_err[:80]}"
            return email, "ok", msg
        except Exception as e:
            return email, "err", _err(e)

    def run(self):
        ok_count = 0
        err_count = 0
        with ThreadPoolExecutor(max_workers=self.concurrency) as ex:
            futs = {ex.submit(self._check_one, a): a for a in self.accounts}
            for fut in as_completed(futs):
                email, status, msg = fut.result()
                if status == "ok":
                    ok_count += 1
                elif status == "err":
                    err_count += 1
                self.progress.emit(email, status, msg)
                if self._stop.is_set():
                    break
        self.done.emit({
            "total": len(self.accounts),
            "ok": ok_count,
            "err": err_count,
            "stopped": self._stop.is_set(),
        })


class UnifiedInboxWorker(QThread):
    """Pull recent N messages from every account in parallel."""
    progress = pyqtSignal(str, int, int)            # email, done_i, total_n
    account_done = pyqtSignal(str, list, str)       # email, headers, err
    done = pyqtSignal(list)                         # merged headers, newest first

    def __init__(self, accounts, folder="INBOX", per_account=20,
                 concurrency=5, timeout=20):
        super().__init__()
        self.accounts = list(accounts)
        self.folder = folder
        self.per_account = per_account
        self.concurrency = max(1, int(concurrency))
        self.timeout = timeout
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def _fetch_one(self, acc):
        email = acc["email"]
        if self._stop.is_set():
            return email, [], "stopped"
        out = []
        try:
            m = open_imap(acc, timeout=self.timeout)
            _select_folder(m, self.folder, readonly=True)
            status, data = m.uid("SEARCH", None, "ALL")
            if status != "OK" or not data or not data[0]:
                try: m.logout()
                except Exception: pass
                return email, [], ""
            uids = data[0].split()[-self.per_account:]
            uids.reverse()
            total = len(uids)
            for i, uid in enumerate(uids, 1):
                if self._stop.is_set():
                    break
                try:
                    st, hdr = m.uid("FETCH", uid,
                        "(FLAGS BODY.PEEK[HEADER.FIELDS (SUBJECT FROM TO DATE)])")
                    if st != "OK" or not hdr:
                        continue
                    raw = b""
                    flags_str = ""
                    for chunk in hdr:
                        if isinstance(chunk, tuple):
                            raw += chunk[1] or b""
                            if chunk[0]:
                                flags_str += chunk[0].decode("utf-8", errors="ignore")
                    parsed = parse_raw(raw)
                    parsed["uid"] = uid.decode() if isinstance(uid, bytes) else str(uid)
                    parsed["unread"] = "\\Seen" not in flags_str
                    parsed["flagged"] = "\\Flagged" in flags_str
                    parsed["account"] = email
                    parsed["folder"] = self.folder
                    out.append(parsed)
                except Exception:
                    continue
                if i % 5 == 0 or i == total:
                    self.progress.emit(email, i, total)
            try: m.logout()
            except Exception: pass
            return email, out, ""
        except Exception as e:
            return email, [], _err(e)

    def run(self):
        all_headers = []
        with ThreadPoolExecutor(max_workers=self.concurrency) as ex:
            futs = [ex.submit(self._fetch_one, a) for a in self.accounts]
            for fut in as_completed(futs):
                email, headers, err = fut.result()
                self.account_done.emit(email, headers, err)
                all_headers.extend(headers)
                if self._stop.is_set():
                    break

        def _sort_key(h):
            return h.get("date_ts") or 0
        all_headers.sort(key=_sort_key, reverse=True)
        self.done.emit(all_headers)


class BulkFlagWorker(QThread):
    """Flag/unflag many UIDs across multiple (account, folder, [uids]) groups."""
    progress = pyqtSignal(str, int, int)        # email, done, total
    done = pyqtSignal(dict)

    def __init__(self, jobs, flag="\\Seen", add=True, concurrency=4):
        """jobs: list of {account, folder, uids: [..]}"""
        super().__init__()
        self.jobs = list(jobs)
        self.flag = flag
        self.add = add
        self.concurrency = max(1, int(concurrency))
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def _do(self, job):
        email = job["account"]["email"]
        if self._stop.is_set():
            return email, 0, 0, "stopped"
        ok, total = 0, len(job["uids"])
        try:
            m = open_imap(job["account"], timeout=20)
            _select_folder(m, job["folder"], readonly=False)
            op = "+FLAGS" if self.add else "-FLAGS"
            for i, uid in enumerate(job["uids"], 1):
                if self._stop.is_set():
                    break
                try:
                    m.uid("STORE", uid, op, self.flag)
                    ok += 1
                except Exception:
                    pass
                if i % 5 == 0 or i == total:
                    self.progress.emit(email, i, total)
            try: m.logout()
            except Exception: pass
            return email, ok, total, ""
        except Exception as e:
            return email, ok, total, _err(e)

    def run(self):
        ok_total, n_total = 0, 0
        with ThreadPoolExecutor(max_workers=self.concurrency) as ex:
            futs = [ex.submit(self._do, j) for j in self.jobs]
            for fut in as_completed(futs):
                email, ok, total, err = fut.result()
                ok_total += ok
                n_total += total
                if self._stop.is_set():
                    break
        self.done.emit({"ok": ok_total, "total": n_total,
                        "stopped": self._stop.is_set()})


class BulkDeleteWorker(QThread):
    """Delete many UIDs across multiple (account, folder, [uids]) groups."""
    progress = pyqtSignal(str, int, int)
    done = pyqtSignal(dict)

    def __init__(self, jobs, trash_folder=None, concurrency=4):
        super().__init__()
        self.jobs = list(jobs)
        self.trash_folder = trash_folder
        self.concurrency = max(1, int(concurrency))
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def _do(self, job):
        email = job["account"]["email"]
        ok, total = 0, len(job["uids"])
        try:
            m = open_imap(job["account"], timeout=20)
            _select_folder(m, job["folder"], readonly=False)
            for i, uid in enumerate(job["uids"], 1):
                if self._stop.is_set():
                    break
                try:
                    if self.trash_folder:
                        try:
                            m.uid("COPY", uid, f'"{self.trash_folder}"')
                        except Exception:
                            pass
                    m.uid("STORE", uid, "+FLAGS", "\\Deleted")
                    ok += 1
                except Exception:
                    pass
                if i % 5 == 0 or i == total:
                    self.progress.emit(email, i, total)
            try: m.expunge()
            except Exception: pass
            try: m.logout()
            except Exception: pass
            return email, ok, total, ""
        except Exception as e:
            return email, ok, total, _err(e)

    def run(self):
        ok_total, n_total = 0, 0
        with ThreadPoolExecutor(max_workers=self.concurrency) as ex:
            futs = [ex.submit(self._do, j) for j in self.jobs]
            for fut in as_completed(futs):
                email, ok, total, err = fut.result()
                ok_total += ok
                n_total += total
                if self._stop.is_set():
                    break
        self.done.emit({"ok": ok_total, "total": n_total,
                        "stopped": self._stop.is_set()})


# ── Proxy testing ─────────────────────────────────────────

class ProxyTestWorker(QThread):
    ok = pyqtSignal(dict)        # one proxy test result
    err = pyqtSignal(str)

    def __init__(self, proxy_cfg, timeout=8):
        super().__init__()
        self.cfg = proxy_cfg
        self.timeout = timeout

    def run(self):
        try:
            r = proxy_net.test_proxy(self.cfg, timeout=self.timeout)
            self.ok.emit(r)
        except Exception as e:
            self.err.emit(f"{type(e).__name__}: {e}")


class ProxyPoolTestWorker(QThread):
    """Test many proxies in parallel."""
    progress = pyqtSignal(str, dict)    # proxy_id, result
    done = pyqtSignal(dict)

    def __init__(self, proxies, concurrency=8, timeout=8):
        """proxies: list of pool entries (with `id`)."""
        super().__init__()
        self.proxies = list(proxies)
        self.concurrency = max(1, int(concurrency))
        self.timeout = timeout
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def _check(self, entry):
        if self._stop.is_set():
            return entry.get("id"), {"ok": False, "error": "stopped",
                                     "ip": "", "latency_ms": 0}
        cfg = {
            "kind": entry["kind"], "host": entry["host"],
            "port": int(entry["port"]),
            "user": entry.get("user") or "",
            "pass": entry.get("pass") or "",
        }
        r = proxy_net.test_proxy(cfg, timeout=self.timeout)
        return entry["id"], r

    def run(self):
        ok_count, err_count = 0, 0
        with ThreadPoolExecutor(max_workers=self.concurrency) as ex:
            futs = [ex.submit(self._check, p) for p in self.proxies]
            for fut in as_completed(futs):
                pid, r = fut.result()
                if r.get("ok"):
                    ok_count += 1
                else:
                    err_count += 1
                self.progress.emit(pid, r)
                if self._stop.is_set():
                    break
        self.done.emit({"ok": ok_count, "err": err_count,
                        "total": len(self.proxies),
                        "stopped": self._stop.is_set()})
