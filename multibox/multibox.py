"""
multibox.py — provider-aware IMAP/SMTP checker & viewer.

Single-file PyQt5 app that handles exactly five providers:

    rambler.ru      — plain IMAP/SMTP, works as a normal mailbox.
    firstmail.ltd   — plain IMAP, NO SMTP (receive-only by design).
    mail.ru         — plain IMAP/SMTP, requires per-app password.
    outlook.com     — basic auth disabled by Microsoft since 2024-09-16,
                      so AUTH=XOAUTH2 only. Without a registered Azure
                      client_id we can only honestly report this.
    protonmail.com  — Proton does NOT expose public IMAP/SMTP. The
                      only way to plug in is to run Proton Bridge
                      locally and point this tool at 127.0.0.1.

Each provider tab carries:
  • a banner with the real-world limitations of that provider,
  • email:pass + .txt-import,
  • "Проверить" → multi-threaded IMAP login probe,
  • INBOX list with text-only viewer,
  • "Написать" (where SMTP is available).

Per-provider quirks live in :class:`Provider` objects; the rest of
the app is provider-agnostic.

Run with:
    python multibox.py
"""

from __future__ import annotations

import email
import email.header
import email.utils
import imaplib
import smtplib
import socket
import ssl
import sys
import time
import traceback
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Callable, Optional

from PyQt5.QtCore import (
    QObject,
    QSize,
    Qt,
    QThread,
    pyqtSignal,
)
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


# --------------------------------------------------------------------------- #
# Provider profiles                                                            #
# --------------------------------------------------------------------------- #


@dataclass
class Provider:
    """Connection profile + UX-level notes for a single provider."""

    key: str
    title: str
    domains: tuple[str, ...]          # accepted email domains (suffix match)
    imap_host: Optional[str]
    imap_port: int = 993
    smtp_host: Optional[str] = None   # None → SMTP not available
    smtp_port: int = 465
    smtp_starttls: bool = False       # True → SMTP on 587 with STARTTLS
    # Honest banner shown above the input row in the GUI.
    banner: str = ""
    # Lifecycle hooks that may be overridden per provider — see usage below.
    pre_login_check: Optional[Callable[["Account"], Optional[str]]] = None


def _outlook_pre_check(acc: "Account") -> Optional[str]:
    """Tell the user the truth before we even open a socket to MS."""
    return (
        "Microsoft отключил Basic Auth для personal Outlook/Hotmail "
        "16 сентября 2024. Этот аккаунт умеет логиниться только через "
        "OAuth2 (XOAUTH2) — без зарегистрированного client_id и "
        "браузерного редиректа сделать нельзя. Пробуем basic LOGIN — "
        "он почти наверняка вернёт LOGIN failed."
    )


def _protonmail_pre_check(acc: "Account") -> Optional[str]:
    return (
        "Proton не выставляет IMAP/SMTP в интернет. Чтобы пользоваться "
        "Proton аккаунтом из обычного клиента, нужно установить Proton "
        "Bridge (платная подписка), запустить его — он откроет IMAP на "
        "127.0.0.1:1143 и SMTP на 127.0.0.1:1025 — и в этой вкладке "
        "указать как email/Bridge-password выданные Bridge креды."
    )


PROVIDERS: dict[str, Provider] = {
    "rambler": Provider(
        key="rambler",
        title="Rambler",
        domains=("rambler.ru", "lenta.ru", "ro.ru", "myrambler.ru", "autorambler.ru"),
        imap_host="imap.rambler.ru",
        smtp_host="smtp.rambler.ru",
        banner=(
            "Rambler / Lenta / ro.ru / myrambler / autorambler.\n"
            "Чистый IMAP+SMTP, AUTH=PLAIN. Логин = полный email, "
            "пароль обычный (не app-password)."
        ),
    ),
    "firstmail": Provider(
        key="firstmail",
        title="Firstmail",
        domains=(
            "firstmail.ltd", "firstmail.io",
            # Burner-domains commonly bundled with firstmail accounts.
            "npktby.live", "rambler.ru",  # rambler is also sold via fm, hence intentional duplicate
        ),
        imap_host="imap.firstmail.ltd",
        smtp_host=None,   # ← KEY POINT: firstmail.ltd is RECEIVE-ONLY
        banner=(
            "Firstmail.ltd — это RECEIVE-ONLY сервис: они держат IMAP/POP3 "
            "под 70+ доменов, но НЕ предоставляют исходящий SMTP. "
            "«Написать» отключено для этой вкладки by design."
        ),
    ),
    "mailru": Provider(
        key="mailru",
        title="Mail.ru",
        domains=("mail.ru", "inbox.ru", "list.ru", "bk.ru", "internet.ru"),
        imap_host="imap.mail.ru",
        smtp_host="smtp.mail.ru",
        banner=(
            "Mail.ru / inbox.ru / list.ru / bk.ru / internet.ru.\n"
            "Mail.ru обязательно требует «пароль для внешних приложений»: "
            "обычный пароль от аккаунта НЕ примет. Включи 2FA в настройках "
            "и выпиши app-password, его вставляй сюда."
        ),
    ),
    "outlook": Provider(
        key="outlook",
        title="Outlook",
        domains=("outlook.com", "hotmail.com", "live.com", "msn.com", "outlook.ru"),
        imap_host="outlook.office365.com",
        smtp_host="smtp-mail.outlook.com",
        smtp_port=587,
        smtp_starttls=True,
        banner=(
            "Outlook / Hotmail / Live / MSN — personal accounts.\n"
            "16 сентября 2024 Microsoft окончательно отключил Basic Auth "
            "для potrebitelskih (personal) аккаунтов. Реально пускает "
            "ТОЛЬКО XOAUTH2 c зарегистрированным Azure client_id и "
            "браузерным редиректом, что в публичном файле зашивать нельзя.\n"
            "Этот чекер попробует basic LOGIN и честно покажет ответ "
            "сервера — обычно 'LOGIN failed' для IMAP и "
            "'SmtpClientAuthentication is disabled' для SMTP."
        ),
        pre_login_check=_outlook_pre_check,
    ),
    "protonmail": Provider(
        key="protonmail",
        title="Protonmail",
        # Domains aren't useful here — connection is to localhost Bridge.
        domains=("protonmail.com", "proton.me", "pm.me"),
        imap_host=None,    # set by user when configuring Bridge
        smtp_host=None,
        banner=(
            "Proton не выставляет IMAP/SMTP наружу. Используется Proton "
            "Bridge: десктопное приложение от Proton, которое работает "
            "локально и поднимает 127.0.0.1:1143 (IMAP) и 127.0.0.1:1025 "
            "(SMTP). Этот чекер умеет подключаться к Bridge — задай хост "
            "вручную в строке ниже (по умолчанию 127.0.0.1)."
        ),
        pre_login_check=_protonmail_pre_check,
    ),
}


def detect_provider(email_addr: str) -> Optional[Provider]:
    addr = (email_addr or "").strip().lower()
    if "@" not in addr:
        return None
    domain = addr.rsplit("@", 1)[1]
    for prov in PROVIDERS.values():
        if domain in prov.domains:
            return prov
    return None


# --------------------------------------------------------------------------- #
# Account                                                                      #
# --------------------------------------------------------------------------- #


@dataclass
class Account:
    email: str
    password: str
    provider_key: str
    # Per-account overrides (used by Protonmail Bridge: 127.0.0.1:1143 etc.).
    imap_host: Optional[str] = None
    imap_port: Optional[int] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_starttls: Optional[bool] = None
    # Filled in by the checker:
    last_ok: Optional[bool] = None
    last_error: str = ""
    last_latency_ms: int = 0
    last_caps: tuple[str, ...] = field(default_factory=tuple)
    inbox_count: int = 0

    @property
    def provider(self) -> Provider:
        return PROVIDERS[self.provider_key]

    def effective_imap(self) -> tuple[Optional[str], int]:
        prov = self.provider
        return (self.imap_host or prov.imap_host, self.imap_port or prov.imap_port)

    def effective_smtp(self) -> tuple[Optional[str], int, bool]:
        prov = self.provider
        return (
            self.smtp_host or prov.smtp_host,
            self.smtp_port or prov.smtp_port,
            self.smtp_starttls if self.smtp_starttls is not None else prov.smtp_starttls,
        )


# --------------------------------------------------------------------------- #
# IMAP / SMTP helpers                                                          #
# --------------------------------------------------------------------------- #


def _decode_header(raw: Optional[str]) -> str:
    if not raw:
        return ""
    try:
        parts = email.header.decode_header(raw)
        out = []
        for value, enc in parts:
            if isinstance(value, bytes):
                out.append(value.decode(enc or "utf-8", "replace"))
            else:
                out.append(value)
        return "".join(out).strip()
    except Exception:
        return raw


def _body_text(msg: email.message.Message) -> str:
    """Return the best-effort text body of an :class:`email.message.Message`.

    Strategy: prefer text/plain; if absent, strip HTML; if both absent, "".
    """
    text: Optional[str] = None
    html: Optional[str] = None
    for part in msg.walk():
        ctype = part.get_content_type()
        disp = (part.get("Content-Disposition") or "").lower()
        if "attachment" in disp:
            continue
        try:
            payload = part.get_payload(decode=True)
            if payload is None:
                continue
            charset = part.get_content_charset() or "utf-8"
            chunk = payload.decode(charset, "replace")
        except Exception:
            continue
        if ctype == "text/plain" and text is None:
            text = chunk
        elif ctype == "text/html" and html is None:
            html = chunk
    if text:
        return text
    if html:
        import re
        # Strip <style>/<script>, then tags, then collapse whitespace.
        html = re.sub(r"(?is)<(style|script).*?</\1\s*>", "", html)
        html = re.sub(r"(?s)<br\s*/?>", "\n", html)
        html = re.sub(r"(?s)</p\s*>", "\n\n", html)
        html = re.sub(r"(?s)<[^>]+>", "", html)
        from html import unescape  # local import to avoid name clash
        html = unescape(html)
        return re.sub(r"\n{3,}", "\n\n", html).strip()
    return ""


class IMAPSession:
    """Thin context manager around :class:`imaplib.IMAP4_SSL`."""

    def __init__(self, host: str, port: int, timeout: float = 12.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.conn: Optional[imaplib.IMAP4_SSL] = None

    def __enter__(self) -> imaplib.IMAP4_SSL:
        ctx = ssl.create_default_context()
        self.conn = imaplib.IMAP4_SSL(
            self.host, self.port, ssl_context=ctx, timeout=self.timeout
        )
        return self.conn

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.conn is None:
            return
        try:
            self.conn.logout()
        except Exception:
            try:
                self.conn.shutdown()
            except Exception:
                pass


def imap_check(acc: Account, timeout: float = 12.0) -> dict:
    """Probe IMAP login + select INBOX. Returns a result dict."""
    host, port = acc.effective_imap()
    if not host:
        return {
            "ok": False,
            "status": "NO HOST",
            "error": "IMAP host не указан (для Protonmail запусти Proton Bridge "
                     "и пропиши 127.0.0.1:1143)",
            "caps": (),
            "inbox": 0,
            "latency_ms": 0,
        }
    t0 = time.monotonic()
    try:
        with IMAPSession(host, port, timeout=timeout) as c:
            caps = tuple(x.decode() if isinstance(x, bytes) else x for x in c.capabilities)
            typ, data = c.login(acc.email, acc.password)
            if typ != "OK":
                raise imaplib.IMAP4.error(b" ".join(data) if data else b"login failed")
            typ2, n = c.select("INBOX", readonly=True)
            inbox = int(n[0]) if typ2 == "OK" and n and n[0] else 0
        return {
            "ok": True,
            "status": "OK",
            "error": "",
            "caps": caps,
            "inbox": inbox,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }
    except imaplib.IMAP4.error as e:
        return {
            "ok": False,
            "status": "AUTH FAILED",
            "error": (e.args[0].decode("utf-8", "replace")
                      if e.args and isinstance(e.args[0], bytes)
                      else str(e)),
            "caps": (),
            "inbox": 0,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }
    except (socket.timeout, TimeoutError):
        return {
            "ok": False,
            "status": "TIMEOUT",
            "error": f"IMAP {host}:{port} не ответил за {timeout:.0f}s",
            "caps": (),
            "inbox": 0,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }
    except (socket.gaierror, ConnectionError, OSError) as e:
        return {
            "ok": False,
            "status": "NETWORK",
            "error": f"{type(e).__name__}: {e}",
            "caps": (),
            "inbox": 0,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }


def imap_fetch_recent(
    acc: Account, limit: int = 30, timeout: float = 20.0
) -> tuple[list[dict], str]:
    """Return [{uid, date, from, subject, preview}], err."""
    host, port = acc.effective_imap()
    if not host:
        return [], "IMAP host не задан"
    try:
        with IMAPSession(host, port, timeout=timeout) as c:
            typ, _ = c.login(acc.email, acc.password)
            if typ != "OK":
                return [], "IMAP login failed"
            c.select("INBOX", readonly=True)
            typ, ids = c.search(None, "ALL")
            if typ != "OK" or not ids or not ids[0]:
                return [], ""
            id_list = ids[0].split()
            id_list = id_list[-limit:][::-1]  # newest first
            out = []
            for uid in id_list:
                typ, data = c.fetch(uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                if typ != "OK":
                    continue
                hdr_text = ""
                for chunk in data:
                    if isinstance(chunk, tuple) and len(chunk) > 1:
                        hdr_text = chunk[1].decode("utf-8", "replace")
                        break
                msg = email.message_from_string(hdr_text)
                out.append({
                    "uid": uid.decode() if isinstance(uid, bytes) else uid,
                    "date": _decode_header(msg.get("Date")),
                    "from": _decode_header(msg.get("From")),
                    "subject": _decode_header(msg.get("Subject")) or "(без темы)",
                })
            return out, ""
    except imaplib.IMAP4.error as e:
        return [], (e.args[0].decode("utf-8", "replace")
                    if e.args and isinstance(e.args[0], bytes) else str(e))
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"


def imap_fetch_body(acc: Account, uid: str, timeout: float = 20.0) -> tuple[str, str]:
    """Return (text_body, err)."""
    host, port = acc.effective_imap()
    if not host:
        return "", "IMAP host не задан"
    try:
        with IMAPSession(host, port, timeout=timeout) as c:
            c.login(acc.email, acc.password)
            c.select("INBOX", readonly=True)
            typ, data = c.fetch(uid, "(BODY.PEEK[])")
            if typ != "OK":
                return "", "FETCH failed"
            raw = b""
            for chunk in data:
                if isinstance(chunk, tuple) and len(chunk) > 1:
                    raw = chunk[1]
                    break
            msg = email.message_from_bytes(raw)
            return _body_text(msg), ""
    except imaplib.IMAP4.error as e:
        return "", (e.args[0].decode("utf-8", "replace")
                    if e.args and isinstance(e.args[0], bytes) else str(e))
    except Exception as e:
        return "", f"{type(e).__name__}: {e}"


def smtp_send(acc: Account, to_addr: str, subject: str, body: str,
              timeout: float = 20.0) -> tuple[bool, str]:
    """Send a plain-text message via the account's SMTP. Returns (ok, error)."""
    host, port, starttls = acc.effective_smtp()
    if not host:
        return False, (
            f"{acc.provider.title} не предоставляет SMTP — отправка через этот "
            "аккаунт невозможна."
        )
    msg = EmailMessage()
    msg["From"] = acc.email
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=acc.email.rsplit("@", 1)[-1])
    msg.set_content(body or "")
    ctx = ssl.create_default_context()
    try:
        if starttls:
            s = smtplib.SMTP(host, port, timeout=timeout)
            try:
                s.starttls(context=ctx)
                s.login(acc.email, acc.password)
                s.send_message(msg)
            finally:
                try: s.quit()
                except Exception: pass
        else:
            s = smtplib.SMTP_SSL(host, port, context=ctx, timeout=timeout)
            try:
                s.login(acc.email, acc.password)
                s.send_message(msg)
            finally:
                try: s.quit()
                except Exception: pass
        return True, ""
    except smtplib.SMTPAuthenticationError as e:
        return False, f"SMTP AUTH refused: {e.smtp_code} {e.smtp_error!r}"
    except (socket.timeout, TimeoutError):
        return False, f"SMTP {host}:{port} timed out after {timeout:.0f}s"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


# --------------------------------------------------------------------------- #
# Worker threads                                                               #
# --------------------------------------------------------------------------- #


class CheckWorker(QThread):
    """Probe one account; emit a result dict.

    Decoupled from the GUI so the window stays responsive during a slow
    Outlook 'Authentication unsuccessful' round-trip.
    """
    done = pyqtSignal(object, dict)   # (account, result-dict)

    def __init__(self, acc: Account, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.acc = acc

    def run(self) -> None:
        res = imap_check(self.acc)
        self.done.emit(self.acc, res)


class FetchHeadersWorker(QThread):
    done = pyqtSignal(object, list, str)   # (account, headers, error)

    def __init__(self, acc: Account, limit: int = 30, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.acc = acc
        self.limit = limit

    def run(self) -> None:
        headers, err = imap_fetch_recent(self.acc, limit=self.limit)
        self.done.emit(self.acc, headers, err)


class FetchBodyWorker(QThread):
    done = pyqtSignal(object, str, str, str)   # (account, uid, body, error)

    def __init__(self, acc: Account, uid: str, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.acc = acc
        self.uid = uid

    def run(self) -> None:
        body, err = imap_fetch_body(self.acc, self.uid)
        self.done.emit(self.acc, self.uid, body, err)


class SendWorker(QThread):
    done = pyqtSignal(object, bool, str)   # (account, ok, error)

    def __init__(self, acc: Account, to_addr: str, subject: str,
                 body: str, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.acc = acc
        self.to_addr = to_addr
        self.subject = subject
        self.body = body

    def run(self) -> None:
        ok, err = smtp_send(self.acc, self.to_addr, self.subject, self.body)
        self.done.emit(self.acc, ok, err)


# --------------------------------------------------------------------------- #
# UI                                                                           #
# --------------------------------------------------------------------------- #


def _mono(widget: QWidget) -> QWidget:
    """Apply a monospace font in-place and return the widget."""
    f = QFont()
    f.setStyleHint(QFont.Monospace)
    f.setFamily("monospace")
    f.setPointSize(10)
    widget.setFont(f)
    return widget


class ComposeDialog(QDialog):
    def __init__(self, acc: Account, parent: Optional[QWidget] = None,
                 to: str = "", subject: str = "", body: str = ""):
        super().__init__(parent)
        self.setWindowTitle(f"Новое письмо — {acc.email}")
        self.resize(540, 420)

        form = QFormLayout()
        self.to_input = QLineEdit(to)
        self.to_input.setPlaceholderText("кому@example.com")
        self.subject_input = QLineEdit(subject)
        self.subject_input.setPlaceholderText("Тема")
        self.body_input = QPlainTextEdit(body)
        self.body_input.setPlaceholderText("Текст письма…")

        form.addRow("От:", QLabel(acc.email))
        form.addRow("Кому:", self.to_input)
        form.addRow("Тема:", self.subject_input)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.body_input)

        btns = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel,
            parent=self,
        )
        btns.button(QDialogButtonBox.Ok).setText("Отправить")
        btns.button(QDialogButtonBox.Cancel).setText("Отмена")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def message(self) -> dict:
        return {
            "to": self.to_input.text().strip(),
            "subject": self.subject_input.text().strip(),
            "body": self.body_input.toPlainText(),
        }


class ProviderTab(QWidget):
    """A single provider tab: input row + accounts list + mail viewer."""

    def __init__(self, provider: Provider, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.provider = provider
        self.accounts: list[Account] = []
        # Track workers so they aren't GC'd mid-flight.
        self._workers: list[QThread] = []
        self._build_ui()

    # ----- UI construction ------------------------------------------------- #

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        banner = QLabel(self.provider.banner)
        banner.setWordWrap(True)
        banner.setStyleSheet(
            "padding: 8px 10px;"
            "background: #1e2a44;"
            "color: #cfd6e6;"
            "border-radius: 6px;"
        )
        root.addWidget(banner)

        # Optional Bridge host override for Protonmail.
        if self.provider.key == "protonmail":
            host_row = QHBoxLayout()
            host_row.addWidget(QLabel("Bridge IMAP:"))
            self.bridge_imap = QLineEdit("127.0.0.1:1143")
            self.bridge_imap.setMaximumWidth(180)
            host_row.addWidget(self.bridge_imap)
            host_row.addWidget(QLabel("Bridge SMTP:"))
            self.bridge_smtp = QLineEdit("127.0.0.1:1025")
            self.bridge_smtp.setMaximumWidth(180)
            host_row.addWidget(self.bridge_smtp)
            host_row.addStretch()
            root.addLayout(host_row)

        # Input row.
        input_row = QHBoxLayout()
        self.email_input = QLineEdit()
        self.email_input.setPlaceholderText("email")
        self.pwd_input = QLineEdit()
        self.pwd_input.setPlaceholderText("пароль (или app-password)")
        self.pwd_input.setEchoMode(QLineEdit.Password)
        self.btn_show_pwd = QToolButton()
        self.btn_show_pwd.setText("показать")
        self.btn_show_pwd.setCheckable(True)
        self.btn_show_pwd.toggled.connect(self._toggle_pwd)
        self.btn_add = QPushButton("Добавить")
        self.btn_add.clicked.connect(self._on_add_clicked)
        self.btn_txt = QPushButton("Импорт .txt")
        self.btn_txt.clicked.connect(self._on_import_txt)

        input_row.addWidget(self.email_input, 2)
        input_row.addWidget(self.pwd_input, 2)
        input_row.addWidget(self.btn_show_pwd)
        input_row.addWidget(self.btn_add)
        input_row.addWidget(self.btn_txt)
        root.addLayout(input_row)

        # Main splitter: accounts list | (headers list / viewer).
        splitter = QSplitter(Qt.Horizontal)

        self.accounts_list = QListWidget()
        self.accounts_list.setMinimumWidth(260)
        self.accounts_list.currentItemChanged.connect(self._on_account_changed)
        _mono(self.accounts_list)
        splitter.addWidget(self.accounts_list)

        right = QSplitter(Qt.Vertical)
        self.headers_list = QListWidget()
        _mono(self.headers_list)
        self.headers_list.currentItemChanged.connect(self._on_header_changed)
        right.addWidget(self.headers_list)

        self.viewer = QTextEdit()
        self.viewer.setReadOnly(True)
        _mono(self.viewer)
        right.addWidget(self.viewer)
        right.setSizes([200, 320])

        splitter.addWidget(right)
        splitter.setSizes([280, 720])
        root.addWidget(splitter, 1)

        # Bottom action row.
        action_row = QHBoxLayout()
        self.btn_recheck = QPushButton("Перепроверить выбранный")
        self.btn_recheck.clicked.connect(self._on_recheck)
        self.btn_refresh = QPushButton("Обновить INBOX")
        self.btn_refresh.clicked.connect(self._on_refresh_inbox)
        self.btn_compose = QPushButton("Написать")
        self.btn_compose.clicked.connect(self._on_compose)
        # Firstmail has no SMTP → grey out and explain via tooltip.
        # Protonmail also has provider.smtp_host=None, but the per-account
        # Bridge override fills it in, so keep Compose enabled there.
        if self.provider.smtp_host is None and self.provider.key != "protonmail":
            self.btn_compose.setEnabled(False)
            self.btn_compose.setToolTip(
                "Этот провайдер не предоставляет SMTP — отправлять нечем."
            )
        self.btn_remove = QPushButton("Убрать из списка")
        self.btn_remove.clicked.connect(self._on_remove_account)

        for b in (self.btn_recheck, self.btn_refresh, self.btn_compose, self.btn_remove):
            action_row.addWidget(b)
        action_row.addStretch()
        root.addLayout(action_row)

    # ----- helpers --------------------------------------------------------- #

    def _toggle_pwd(self, on: bool) -> None:
        self.pwd_input.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password)

    def _bridge_overrides(self, acc: Account) -> None:
        """If the user changed Bridge host:port for Protonmail, apply them."""
        if self.provider.key != "protonmail":
            return
        try:
            ih, ip_ = self.bridge_imap.text().split(":")
            acc.imap_host = ih.strip()
            acc.imap_port = int(ip_)
        except Exception:
            acc.imap_host = "127.0.0.1"
            acc.imap_port = 1143
        try:
            sh, sp = self.bridge_smtp.text().split(":")
            acc.smtp_host = sh.strip()
            acc.smtp_port = int(sp)
            acc.smtp_starttls = False
        except Exception:
            acc.smtp_host = "127.0.0.1"
            acc.smtp_port = 1025
            acc.smtp_starttls = False

    def _current_account(self) -> Optional[Account]:
        item = self.accounts_list.currentItem()
        if item is None:
            return None
        idx = self.accounts_list.row(item)
        if 0 <= idx < len(self.accounts):
            return self.accounts[idx]
        return None

    def _refresh_account_row(self, idx: int) -> None:
        acc = self.accounts[idx]
        if acc.last_ok is None:
            badge, color = "•", "#8893a8"
        elif acc.last_ok:
            badge, color = "OK", "#3ddc97"
        else:
            badge, color = acc.last_error_status(), "#ff6464"
        label = f"[{badge:^6}]  {acc.email:<32}  {acc.last_latency_ms:>4}ms"
        if acc.last_ok:
            label += f"  INBOX:{acc.inbox_count}"
        item = self.accounts_list.item(idx)
        item.setText(label)
        item.setForeground(_qcolor(color))

    # ----- account ops ----------------------------------------------------- #

    def _on_add_clicked(self) -> None:
        email_ = self.email_input.text().strip()
        pwd = self.pwd_input.text()
        if not email_ or not pwd:
            return
        # Allow `email:pass` paste into the email field.
        if ":" in email_ and not pwd:
            email_, _, pwd = email_.partition(":")
        if "@" not in email_:
            return
        acc = Account(email=email_, password=pwd, provider_key=self.provider.key)
        self._bridge_overrides(acc)
        self._add_account_widget(acc)
        self.email_input.clear()
        self.pwd_input.clear()
        self._check_account(acc)

    def _on_import_txt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Открыть .txt со списком email:pass",
            filter="Text files (*.txt);;All files (*)",
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError as e:
            QMessageBox.warning(self, "Файл", f"Не удалось прочитать: {e}")
            return
        added = 0
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or ":" not in line:
                continue
            email_, _, pwd = line.partition(":")
            email_ = email_.strip()
            pwd = pwd.strip()
            if "@" not in email_ or not pwd:
                continue
            acc = Account(email=email_, password=pwd, provider_key=self.provider.key)
            self._bridge_overrides(acc)
            self._add_account_widget(acc)
            self._check_account(acc)
            added += 1
        if added == 0:
            QMessageBox.information(
                self, "Импорт",
                "В файле не нашлось ни одной строки 'email:pass'."
            )

    def _add_account_widget(self, acc: Account) -> None:
        self.accounts.append(acc)
        item = QListWidgetItem(f"[  •   ]  {acc.email}")
        self.accounts_list.addItem(item)
        self.accounts_list.setCurrentRow(self.accounts_list.count() - 1)

    def _on_remove_account(self) -> None:
        idx = self.accounts_list.currentRow()
        if idx < 0:
            return
        self.accounts.pop(idx)
        self.accounts_list.takeItem(idx)
        self.headers_list.clear()
        self.viewer.clear()

    # ----- check / fetch flow --------------------------------------------- #

    def _check_account(self, acc: Account) -> None:
        # Pre-login banner for Outlook/Proton — surface honestly.
        if self.provider.pre_login_check is not None:
            note = self.provider.pre_login_check(acc)
            if note:
                self._set_status(f"{acc.email}: {note}")
        w = CheckWorker(acc, parent=self)
        w.done.connect(self._on_check_done)
        w.finished.connect(lambda _w=w: self._reap_worker(_w))
        self._workers.append(w)
        w.start()

    def _on_check_done(self, acc: Account, res: dict) -> None:
        acc.last_ok = bool(res["ok"])
        acc.last_error = res["error"]
        acc.last_latency_ms = int(res["latency_ms"])
        acc.last_caps = tuple(res["caps"])
        acc.inbox_count = int(res["inbox"])
        if acc in self.accounts:
            self._refresh_account_row(self.accounts.index(acc))
        if acc.last_ok:
            self._set_status(
                f"{acc.email}: OK ({acc.last_latency_ms} ms, INBOX:{acc.inbox_count})"
            )
            self._load_inbox(acc)
        else:
            self._set_status(f"{acc.email}: {res['status']} — {res['error']}")
            self.headers_list.clear()
            self.viewer.setPlainText(
                f"⚠ {res['status']}\n\n{res['error']}"
            )

    def _on_recheck(self) -> None:
        acc = self._current_account()
        if acc:
            self._check_account(acc)

    def _on_refresh_inbox(self) -> None:
        acc = self._current_account()
        if acc and acc.last_ok:
            self._load_inbox(acc)

    def _on_account_changed(self, _curr, _prev) -> None:
        self.headers_list.clear()
        self.viewer.clear()
        acc = self._current_account()
        if acc and acc.last_ok:
            self._load_inbox(acc)

    def _load_inbox(self, acc: Account) -> None:
        self.headers_list.clear()
        self.viewer.setPlainText("Загружаю INBOX…")
        w = FetchHeadersWorker(acc, parent=self)
        w.done.connect(self._on_headers_done)
        w.finished.connect(lambda _w=w: self._reap_worker(_w))
        self._workers.append(w)
        w.start()

    def _on_headers_done(self, acc: Account, headers: list, err: str) -> None:
        if self._current_account() is not acc:
            return
        self.headers_list.clear()
        if err:
            self.viewer.setPlainText(f"⚠ {err}")
            return
        if not headers:
            self.viewer.setPlainText("(INBOX пустой)")
            return
        for h in headers:
            label = f"{h['date'][:25]:<25}  {h['from'][:30]:<30}  {h['subject']}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, h["uid"])
            self.headers_list.addItem(item)
        self.viewer.setPlainText(f"Выбери письмо слева ({len(headers)} шт.)")

    def _on_header_changed(self, curr, _prev) -> None:
        if curr is None:
            return
        acc = self._current_account()
        if acc is None:
            return
        uid = curr.data(Qt.UserRole)
        if not uid:
            return
        self.viewer.setPlainText("Загружаю тело…")
        w = FetchBodyWorker(acc, uid, parent=self)
        w.done.connect(self._on_body_done)
        w.finished.connect(lambda _w=w: self._reap_worker(_w))
        self._workers.append(w)
        w.start()

    def _on_body_done(self, acc: Account, uid: str, body: str, err: str) -> None:
        if self._current_account() is not acc:
            return
        if err:
            self.viewer.setPlainText(f"⚠ {err}")
            return
        self.viewer.setPlainText(body or "(пусто)")

    # ----- compose --------------------------------------------------------- #

    def _on_compose(self) -> None:
        acc = self._current_account()
        if acc is None:
            return
        if not acc.last_ok:
            QMessageBox.warning(
                self, "Compose",
                "Сначала аккаунт должен успешно залогиниться по IMAP."
            )
            return
        smtp_host, _, _ = acc.effective_smtp()
        if not smtp_host:
            QMessageBox.information(
                self, "Compose",
                f"{acc.provider.title} не предоставляет SMTP — отправлять нечем."
            )
            return
        # Pre-fill subject with a recognisable test marker.
        dlg = ComposeDialog(
            acc, parent=self,
            subject=f"multibox test — {acc.email}",
            body=(f"Отправлено через multibox.py на {time.strftime('%Y-%m-%d %H:%M:%S')}.\n"
                  f"Этот аккаунт ({acc.email}) залогинился по IMAP за "
                  f"{acc.last_latency_ms} ms (INBOX:{acc.inbox_count})."),
        )
        if dlg.exec_() != QDialog.Accepted:
            return
        msg = dlg.message()
        if not msg["to"] or "@" not in msg["to"]:
            QMessageBox.warning(self, "Compose", "Поле 'Кому' пустое или некорректное.")
            return
        self._set_status(f"{acc.email}: отправляю…")
        w = SendWorker(acc, msg["to"], msg["subject"], msg["body"], parent=self)
        w.done.connect(self._on_send_done)
        w.finished.connect(lambda _w=w: self._reap_worker(_w))
        self._workers.append(w)
        w.start()

    def _on_send_done(self, acc: Account, ok: bool, err: str) -> None:
        if ok:
            self._set_status(f"{acc.email}: отправлено")
            QMessageBox.information(self, "Отправка", "Письмо отправлено.")
        else:
            self._set_status(f"{acc.email}: SMTP — {err}")
            QMessageBox.warning(self, "Отправка", err)

    # ----- misc ------------------------------------------------------------ #

    def _set_status(self, text: str) -> None:
        win = self.window()
        sb = getattr(win, "statusBar", None)
        if callable(sb):
            sb().showMessage(text, 8000)

    def _reap_worker(self, w: QThread) -> None:
        try:
            self._workers.remove(w)
        except ValueError:
            pass
        w.deleteLater()


def _qcolor(hex_: str):
    from PyQt5.QtGui import QColor
    return QColor(hex_)


# Add a small helper on Account for the badge string used in the list row.
def _last_error_status(self: Account) -> str:
    if self.last_ok is None:
        return "  •  "
    if self.last_ok:
        return "  OK  "
    err = (self.last_error or "").lower()
    if "timeout" in err: return "TIMOUT"
    if "auth" in err or "login" in err: return " AUTH "
    if "host" in err or "name or service" in err: return " DNS  "
    return " FAIL "
Account.last_error_status = _last_error_status   # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# Main window                                                                  #
# --------------------------------------------------------------------------- #


class MultiBox(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("multibox — provider-aware IMAP checker")
        self.resize(1100, 720)
        self._build_ui()

    def _build_ui(self) -> None:
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.provider_tabs: dict[str, ProviderTab] = {}
        for key in ("rambler", "firstmail", "mailru", "outlook", "protonmail"):
            tab = ProviderTab(PROVIDERS[key], self)
            self.tabs.addTab(tab, PROVIDERS[key].title)
            self.provider_tabs[key] = tab
        self.setCentralWidget(self.tabs)
        self.setStatusBar(QStatusBar(self))
        self.statusBar().showMessage("Готов. Вставь email:pass на нужной вкладке.")


# --------------------------------------------------------------------------- #
# Entry point                                                                  #
# --------------------------------------------------------------------------- #


def _excepthook(exc_type, exc, tb):
    """Don't let one stray exception kill the whole GUI silently."""
    sys.stderr.write("".join(traceback.format_exception(exc_type, exc, tb)))
    try:
        QMessageBox.critical(
            None, "multibox — uncaught exception",
            f"{exc_type.__name__}: {exc}",
        )
    except Exception:
        pass


def main() -> int:
    sys.excepthook = _excepthook
    app = QApplication(sys.argv)
    app.setApplicationName("multibox")
    # Dark-ish palette so the banners are readable.
    app.setStyleSheet("""
        QMainWindow, QWidget { background: #0e1424; color: #e6ecf7; }
        QListWidget { background: #14182a; border: 1px solid #232a44; }
        QTextEdit, QPlainTextEdit, QLineEdit {
            background: #14182a; border: 1px solid #232a44;
            padding: 4px;
        }
        QPushButton, QToolButton {
            background: #1d2440; border: 1px solid #2a3258;
            padding: 5px 10px; border-radius: 4px;
            color: #e6ecf7;
        }
        QPushButton:hover, QToolButton:hover { background: #283155; }
        QPushButton:disabled { color: #5b6480; background: #161b2e; }
        QTabBar::tab {
            padding: 8px 16px; background: #14182a; color: #cdd5e8;
            border: 1px solid #232a44; border-bottom: none;
        }
        QTabBar::tab:selected { background: #1d2440; color: #ffffff; }
    """)
    w = MultiBox()
    w.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
