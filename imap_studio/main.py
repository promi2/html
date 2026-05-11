# -*- coding: utf-8 -*-
"""
IMAP Studio v2 — multi-provider IMAP/SMTP desktop client with
proxy pool, parallel bulk ops, unified inbox, email monitor with
AI code extraction + Telegram notifications, command palette,
provider-grouped sidebar and smooth animations.

Run: python main.py
"""

import sys
import re
from functools import partial

from PyQt5.QtCore import (
    Qt, QSize, QTimer, pyqtSignal, QPoint,
)
from PyQt5.QtGui import (
    QPalette, QColor, QKeySequence,
)
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel,
    QPushButton, QLineEdit, QListWidget, QListWidgetItem, QFrame, QSplitter,
    QMessageBox, QTextBrowser, QCheckBox, QSizePolicy,
    QShortcut, QToolButton, QMenu, QAction, QDialog, QFileDialog,
    QButtonGroup, QGraphicsDropShadowEffect, QStackedWidget, QScrollArea,
)

import providers
import storage
import proxy_pool
import icons
from theme import (
    BG, BG2, PANEL, PANEL2, CARD, CARD2, CARD3, HOVER,
    BORDER, BORDER2, BORDER3,
    ACCENT, ACCENT2, ACCENT3, ACCENT_D, ACCENT_DD,
    ACCENT_ALT, ACCENT_ORANGE, ACCENT_PINK, ACCENT_BLUE,
    TEXT, TEXT2, TEXT3, TEXT_DARK,
    RED, RED_D, GREEN, GREEN_D, ORANGE, YELLOW, GRAY,
    style_qss,
)
from widgets import (
    AccountRow, MailCard, ProviderGroupHeader,
)
from animations import (
    fade_in, slide_in, PulsingDot, add_soft_shadow,
)
from dialogs import (
    AddAccountDialog, ComposeDialog, BulkImportDialog,
    ProxyPoolDialog, SettingsDialog, BulkCheckDialog,
)
from workers import (
    TestLoginWorker, ListFoldersWorker, FetchHeadersWorker, FetchFullWorker,
    FlagWorker, DeleteWorker, SendWorker, SearchWorker,
    UnifiedInboxWorker, BulkFlagWorker, BulkDeleteWorker,
)
from proxy_net import HAS_SOCKS, proxy_to_str
from monitor import MonitorManager


APP_TITLE = "IMAP Studio"
APP_VERSION = "3.0"

DEFAULT_FOLDERS = [
    # (raw_name_or_alias, display_name, icon_name)
    ("INBOX",       "Входящие",     "inbox"),
    ("Sent",        "Отправленные", "send"),
    ("Drafts",      "Черновики",    "edit"),
    ("Spam",        "Спам",         "shield"),
    ("Junk",        "Junk",         "shield"),
    ("Trash",       "Корзина",      "trash"),
    ("Archive",     "Архив",        "archive"),
]


# Per-provider accent color (for avatars + sidebar headers)
PROVIDER_COLORS = {
    "gmail.com":         "#EA4335",
    "googlemail.com":    "#EA4335",
    "outlook.com":       "#0078D4",
    "hotmail.com":       "#0078D4",
    "live.com":          "#0078D4",
    "office365.com":     "#0078D4",
    "msn.com":           "#0078D4",
    "yahoo.com":         "#7B0099",
    "ymail.com":         "#7B0099",
    "icloud.com":        "#A2AAAD",
    "me.com":            "#A2AAAD",
    "mac.com":           "#A2AAAD",
    "aol.com":           "#00B6F0",
    "yandex.ru":         "#FFCC00",
    "yandex.com":        "#FFCC00",
    "ya.ru":             "#FFCC00",
    "mail.ru":           "#0050FF",
    "bk.ru":             "#0050FF",
    "list.ru":           "#0050FF",
    "inbox.ru":          "#0050FF",
    "rambler.ru":        "#5BE3C4",
    "ro.ru":             "#5BE3C4",
    "lenta.ru":          "#5BE3C4",
    "myrambler.ru":      "#5BE3C4",
    "autorambler.ru":    "#5BE3C4",
    "rambler.ua":        "#5BE3C4",
    "i.ua":              "#FFB454",
    "ukr.net":           "#3A75C4",
    "meta.ua":           "#FF6FAF",
    "bigmir.net":        "#7C5CFC",
    "zoho.com":          "#E42527",
    "fastmail.com":      "#4051B5",
    "tutanota.com":      "#840EAA",
    "tuta.io":           "#840EAA",
    "proton.me":         "#6D4AFF",
    "protonmail.com":    "#6D4AFF",
    "pm.me":             "#6D4AFF",
    "gmx.com":           "#1D9F47",
    "gmx.de":            "#1D9F47",
    "gmx.net":           "#1D9F47",
    "web.de":            "#FFCB05",
    "t-online.de":       "#E20074",
    "freenet.de":        "#00B760",
    "seznam.cz":         "#CD0000",
    "wp.pl":             "#FF1A1A",
    "onet.pl":           "#FF6600",
    "interia.pl":        "#147BD1",
    "qq.com":            "#FAAD14",
    "163.com":           "#D81E06",
    "126.com":           "#1E80FF",
    "sina.com":          "#FFCB05",
    "naver.com":         "#03C75A",
    "daum.net":          "#0066CC",
    "kakao.com":         "#FFCD00",
}


def provider_color(email_addr):
    if not email_addr or "@" not in email_addr:
        return ACCENT
    dom = email_addr.rsplit("@", 1)[-1].lower().strip()
    return PROVIDER_COLORS.get(dom, ACCENT)


def provider_label(email_addr):
    if not email_addr or "@" not in email_addr:
        return "Custom IMAP"
    info = providers.lookup(email_addr)
    if info:
        return info[4]
    return email_addr.rsplit("@", 1)[-1].lower().strip()


# ──────────────────────────────────────────────────────────────────
# Command palette (Ctrl+K)
# ──────────────────────────────────────────────────────────────────

class CommandPalette(QDialog):
    """Spotlight-style overlay: type to fuzzy-find commands and accounts."""
    triggered = pyqtSignal(dict)

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self._actions = list(actions)
        self._filtered = list(self._actions)

        wrap = QFrame()
        wrap.setObjectName("cp_wrap")
        wrap.setStyleSheet(f"""
            #cp_wrap {{
                background: {CARD};
                border: 1px solid {BORDER3};
                border-radius: 14px;
            }}
        """)
        add_soft_shadow(wrap, radius=40, alpha=180, dy=8)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(80, 80, 80, 80)
        outer.addWidget(wrap, 1, Qt.AlignTop)

        v = QVBoxLayout(wrap)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(icons.pixmap("search", TEXT2, 18))
        head.addWidget(ic)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Найти команду или почту…")
        self.q.setStyleSheet(f"""
            QLineEdit {{
                background: transparent;
                border: none;
                color: {TEXT};
                font-size: 16px;
                padding: 6px 2px;
            }}
        """)
        self.q.textChanged.connect(self._refilter)
        head.addWidget(self.q, 1)
        hint = QLabel("ESC чтобы закрыть")
        hint.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        head.addWidget(hint)
        v.addLayout(head)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet(f"color: {BORDER2}; background: {BORDER}; max-height: 1px;")
        v.addWidget(line)

        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.SingleSelection)
        self.list.setStyleSheet(f"""
            QListWidget {{ background: transparent; border: none; }}
            QListWidget::item {{ padding: 0; margin: 0; }}
        """)
        v.addWidget(self.list, 1)
        self.list.itemActivated.connect(self._activate)

        self.resize(640, 480)
        self._render()
        QTimer.singleShot(0, self.q.setFocus)

    def _refilter(self, txt):
        t = (txt or "").strip().lower()
        if not t:
            self._filtered = list(self._actions)
        else:
            tokens = [tok for tok in t.split() if tok]

            def matches(a):
                hay = (a.get("title", "") + " " + a.get("subtitle", "") +
                       " " + " ".join(a.get("tags", []))).lower()
                return all(tok in hay for tok in tokens)
            self._filtered = [a for a in self._actions if matches(a)]
        self._render()

    def _render(self):
        self.list.clear()
        for a in self._filtered:
            row = self._row(a)
            it = QListWidgetItem()
            it.setSizeHint(QSize(0, 46))
            self.list.addItem(it)
            self.list.setItemWidget(it, row)
        if self._filtered:
            self.list.setCurrentRow(0)

    def _row(self, a):
        w = QWidget()
        lo = QHBoxLayout(w)
        lo.setContentsMargins(10, 4, 10, 4)
        lo.setSpacing(10)
        ic_lbl = QLabel()
        ic_lbl.setFixedSize(28, 28)
        ic_lbl.setAlignment(Qt.AlignCenter)
        ic_lbl.setStyleSheet(f"""
            background: {ACCENT_DD};
            border-radius: 8px;
        """)
        icon_name = a.get("icon", "terminal")
        ic_lbl.setPixmap(icons.pixmap(icon_name, ACCENT, 16))
        lo.addWidget(ic_lbl)

        tx = QVBoxLayout()
        tx.setSpacing(0)
        t = QLabel(a.get("title", ""))
        t.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: 700;")
        s = QLabel(a.get("subtitle", ""))
        s.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        tx.addWidget(t)
        tx.addWidget(s)
        lo.addLayout(tx, 1)

        kbd = a.get("shortcut", "")
        if kbd:
            k = QLabel(kbd)
            k.setStyleSheet(f"""
                color: {TEXT3};
                background: {CARD2};
                padding: 2px 8px;
                border: 1px solid {BORDER2};
                border-radius: 4px;
                font-size: 10px;
                font-weight: 700;
            """)
            lo.addWidget(k)
        return w

    def _activate(self, *_):
        idx = self.list.currentRow()
        if 0 <= idx < len(self._filtered):
            self.triggered.emit(self._filtered[idx])
            self.accept()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Down, Qt.Key_Up):
            n = self.list.count()
            if n:
                cur = self.list.currentRow()
                nxt = (cur + (1 if e.key() == Qt.Key_Down else -1)) % n
                self.list.setCurrentRow(nxt)
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._activate()
            return
        if e.key() == Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(e)


# ──────────────────────────────────────────────────────────────────
# Monitor activity panel
# ──────────────────────────────────────────────────────────────────

class MonitorPanel(QFrame):
    open_settings = pyqtSignal()
    toggle_enabled = pyqtSignal(bool)
    test_telegram = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setObjectName("mon_panel")
        self.setStyleSheet(f"""
            #mon_panel {{
                background: {CARD};
                border: 1px solid {BORDER2};
                border-radius: 10px;
            }}
        """)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(icons.pixmap("bot", ACCENT, 16))
        head.addWidget(ic)
        title = QLabel("EMAIL MONITOR")
        title.setStyleSheet(
            f"color: {ACCENT}; font-size: 10px; letter-spacing: 2px; font-weight: 800;"
        )
        head.addWidget(title)
        head.addStretch()

        self.dot = PulsingDot(color=TEXT3, size=9, pulsing=False)
        head.addWidget(self.dot)

        self.toggle = QToolButton()
        self.toggle.setCheckable(True)
        self.toggle.setText("OFF")
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.setStyleSheet(f"""
            QToolButton {{
                background: transparent;
                color: {TEXT3};
                border: 1px solid {BORDER2};
                border-radius: 11px;
                padding: 2px 12px;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 1px;
            }}
            QToolButton:checked {{
                background: {ACCENT_DD};
                color: {ACCENT};
                border: 1px solid {ACCENT};
            }}
        """)
        self.toggle.toggled.connect(self._on_toggle)
        head.addWidget(self.toggle)

        cog = QToolButton()
        cog.setIcon(icons.icon("settings", TEXT2, 14))
        cog.setIconSize(QSize(14, 14))
        cog.setFixedSize(22, 22)
        cog.setCursor(Qt.PointingHandCursor)
        cog.setStyleSheet(f"""
            QToolButton {{ background: transparent; border: none; }}
            QToolButton:hover {{ background: {HOVER}; border-radius: 11px; }}
        """)
        cog.clicked.connect(lambda: self.open_settings.emit())
        head.addWidget(cog)

        v.addLayout(head)

        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.l_running = QLabel("0 watchers")
        self.l_running.setStyleSheet(f"color: {TEXT}; font-size: 12px; font-weight: 700;")
        srow.addWidget(self.l_running)
        srow.addStretch()
        self.l_hits = QLabel("0 hits")
        self.l_hits.setStyleSheet(f"color: {TEXT2}; font-size: 11px;")
        srow.addWidget(self.l_hits)
        v.addLayout(srow)

        self.l_last = QLabel("Не запущен. Включи в настройках мониторинга.")
        self.l_last.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        self.l_last.setWordWrap(True)
        v.addWidget(self.l_last)

        bot = QHBoxLayout()
        bot.setSpacing(6)
        self.btn_test = QPushButton("Тест Telegram")
        self.btn_test.setIcon(icons.icon("telegram", ACCENT, 12))
        self.btn_test.setIconSize(QSize(12, 12))
        self.btn_test.setCursor(Qt.PointingHandCursor)
        self.btn_test.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {TEXT2};
                border: 1px solid {BORDER2}; border-radius: 6px;
                padding: 4px 10px; font-size: 10px; font-weight: 700;
                letter-spacing: 1px;
            }}
            QPushButton:hover {{ color: {ACCENT}; border-color: {ACCENT}; }}
        """)
        self.btn_test.clicked.connect(lambda: self.test_telegram.emit())
        bot.addStretch()
        bot.addWidget(self.btn_test)
        v.addLayout(bot)

        self._hits = 0
        self._running = 0

    def _on_toggle(self, on):
        self.toggle.setText("ON" if on else "OFF")
        self.dot.setColor(GREEN if on else TEXT3)
        self.dot.setPulsing(on and self._running > 0)
        self.toggle_enabled.emit(on)

    def set_enabled_state(self, on):
        self.toggle.blockSignals(True)
        self.toggle.setChecked(on)
        self.toggle.setText("ON" if on else "OFF")
        self.toggle.blockSignals(False)
        self.dot.setColor(GREEN if on else TEXT3)
        self.dot.setPulsing(on and self._running > 0)

    def update_running(self, n):
        self._running = n
        self.l_running.setText(f"{n} watcher" + ("s" if n != 1 else ""))
        self.dot.setPulsing(self.toggle.isChecked() and n > 0)

    def on_event(self, level, msg):
        col = {
            "info": TEXT2, "warn": ORANGE, "error": RED, "ok": GREEN,
        }.get(level, TEXT2)
        self.l_last.setStyleSheet(f"color: {col}; font-size: 11px;")
        self.l_last.setText(msg[:200])

    def on_hit(self, email, folder, hdr, ai):
        self._hits += 1
        self.l_hits.setText(f"{self._hits} hit" + ("s" if self._hits != 1 else ""))
        srv = (ai.get("service") or "").strip() or "?"
        code = (ai.get("code") or "").strip() or "?"
        self.l_last.setStyleSheet(f"color: {ACCENT}; font-size: 11px; font-weight: 700;")
        self.l_last.setText(f"⚡ {srv} · {code}  →  {email}")


# ──────────────────────────────────────────────────────────────────
# Pill toggle button
# ──────────────────────────────────────────────────────────────────

class _PillButton(QToolButton):
    def __init__(self, text, icon_name=None):
        super().__init__()
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        if icon_name:
            self.setIcon(icons.icon(icon_name, TEXT3, 12))
            self.setIconSize(QSize(12, 12))
        self.setStyleSheet(f"""
            QToolButton {{
                background: transparent; color: {TEXT3};
                border: 1px solid transparent;
                border-radius: 11px;
                padding: 4px 12px;
                font-size: 10px;
                font-weight: 700;
                letter-spacing: 1px;
            }}
            QToolButton:hover {{ color: {TEXT2}; background: {CARD}; }}
            QToolButton:checked {{
                color: {ACCENT};
                background: {ACCENT_DD};
                border: 1px solid {ACCENT_D};
            }}
        """)


# ──────────────────────────────────────────────────────────────────
# Main window
# ──────────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_TITLE} v{APP_VERSION}")
        self.resize(1380, 860)
        self.setMinimumSize(1024, 640)
        self.setStyleSheet(style_qss())

        self.accounts = self._load_accounts_with_pw()
        self.current_account = None
        self.current_folder = None
        self.folders = []
        self.mails = []
        self.current_mail = None
        self.search_mode = False
        self.search_scope = "folder"          # folder | global
        self.sender_filter = ""                # if set, list filters to that sender
        self.view_mode = "single"
        self._collapsed_groups = set()
        self._row_widgets = {}
        self._threads = []

        # mail viewer state — text-only by default, HTML/images by user opt-in.
        self._viewer_show_html = False
        self._viewer_show_remote = False
        # per-sender persistent prefs from storage (e.g. "always show images from x")
        try:
            self._sender_prefs = storage.load_sender_prefs()
        except Exception:
            self._sender_prefs = {}

        self.monitor = MonitorManager(self._monitor_settings_provider)
        self.monitor.event.connect(self._on_monitor_event)
        self.monitor.hit.connect(self._on_monitor_hit)

        self._build_ui()
        self._wire_shortcuts()
        self._refresh_accounts_list()
        self._refresh_folder_list()

        if self.accounts:
            self._select_account(self.accounts[0]["email"])
        else:
            self._show_welcome()

        s = storage.effective_settings()
        if s.get("monitor_enabled"):
            QTimer.singleShot(800, self._reload_monitor_from_settings)
            self.mon_panel.set_enabled_state(True)

    # ── account load/save ─────────────────────────────────────────

    def _load_accounts_with_pw(self):
        meta = storage.load_accounts()
        out = []
        for m in meta:
            email = m.get("email")
            if not email:
                continue
            pw = storage.get_password(email) or ""
            d = dict(m)
            d["password"] = pw
            pid = d.get("proxy_id")
            if pid and not d.get("proxy"):
                cfg = proxy_pool.resolve_id(pid)
                if cfg:
                    d["proxy"] = cfg
            out.append(d)
        return out

    def _persist_accounts(self):
        meta = []
        for a in self.accounts:
            m = {k: v for k, v in a.items()
                 if k not in ("password",) and not k.startswith("_")}
            meta.append(m)
            if a.get("password"):
                storage.set_password(a["email"], a["password"])
        storage.save_accounts(meta)

    # ── UI build ──────────────────────────────────────────────────

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_topbar())

        body = QSplitter(Qt.Horizontal)
        body.setHandleWidth(1)
        body.addWidget(self._build_sidebar())
        body.addWidget(self._build_middle())
        body.addWidget(self._build_right())
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 1)
        body.setStretchFactor(2, 2)
        body.setSizes([300, 440, 700])
        layout.addWidget(body, 1)

        layout.addWidget(self._build_statusbar())

    def _build_topbar(self):
        bar = QWidget()
        bar.setObjectName("topbar")
        bar.setFixedHeight(56)
        lo = QHBoxLayout(bar)
        lo.setContentsMargins(18, 0, 14, 0)
        lo.setSpacing(14)

        lic = QLabel()
        lic.setPixmap(icons.pixmap("mail", ACCENT, 18))
        logo = QLabel("IMAP STUDIO")
        logo.setObjectName("logo")
        sub = QLabel(f"v{APP_VERSION}")
        sub.setObjectName("logo_sub")
        lo.addWidget(lic)
        lo.addWidget(logo)
        lo.addWidget(sub)
        lo.addSpacing(20)

        self.btn_view_single = _PillButton("ACCOUNT", icon_name="user")
        self.btn_view_unified = _PillButton("UNIFIED", icon_name="globe")
        view_group = QButtonGroup(self)
        view_group.setExclusive(True)
        view_group.addButton(self.btn_view_single)
        view_group.addButton(self.btn_view_unified)
        self.btn_view_single.setChecked(True)
        self.btn_view_single.toggled.connect(
            lambda on: on and self._set_view_mode("single"))
        self.btn_view_unified.toggled.connect(
            lambda on: on and self._set_view_mode("unified"))
        lo.addWidget(self.btn_view_single)
        lo.addWidget(self.btn_view_unified)
        lo.addSpacing(20)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(
            "Поиск:  тема, отправитель, текст…   (Enter — IMAP)"
        )
        self.search_input.returnPressed.connect(self._on_search_submit)
        self.search_input.textChanged.connect(self._on_search_typing)
        sic = QLabel()
        sic.setPixmap(icons.pixmap("search", TEXT3, 14))

        # search scope toggle (Folder / Global)
        self.btn_scope_folder = QToolButton()
        self.btn_scope_folder.setText("FOLDER")
        self.btn_scope_folder.setCheckable(True)
        self.btn_scope_folder.setChecked(True)
        self.btn_scope_global = QToolButton()
        self.btn_scope_global.setText("GLOBAL")
        self.btn_scope_global.setCheckable(True)
        scope_group = QButtonGroup(self)
        scope_group.setExclusive(True)
        scope_group.addButton(self.btn_scope_folder)
        scope_group.addButton(self.btn_scope_global)
        scope_css = (
            f"QToolButton {{ font-size: 9px; font-weight: 800; "
            f"letter-spacing: 1.5px; color: {TEXT3}; background: transparent; "
            f"border: 1px solid {BORDER2}; padding: 3px 8px; border-radius: 6px; }} "
            f"QToolButton:hover {{ color: {TEXT2}; }} "
            f"QToolButton:checked {{ color: {ACCENT}; "
            f"background: {ACCENT_DD}; border-color: {ACCENT_D}; }}"
        )
        self.btn_scope_folder.setStyleSheet(scope_css)
        self.btn_scope_global.setStyleSheet(scope_css)
        self.btn_scope_folder.toggled.connect(
            lambda on: on and self._set_search_scope("folder"))
        self.btn_scope_global.toggled.connect(
            lambda on: on and self._set_search_scope("global"))

        # sender-filter chip (visible only when sender filter is active)
        self.sender_chip = QFrame()
        self.sender_chip.setObjectName("sender_chip")
        self.sender_chip.setStyleSheet(
            f"#sender_chip {{ background: {ACCENT_DD}; "
            f"border: 1px solid {ACCENT_D}; border-radius: 8px; }} "
            f"QLabel {{ color: {ACCENT}; font-size: 10px; font-weight: 800; }}"
        )
        sh = QHBoxLayout(self.sender_chip)
        sh.setContentsMargins(8, 2, 4, 2)
        sh.setSpacing(4)
        self.sender_chip_lbl = QLabel("")
        sh.addWidget(self.sender_chip_lbl)
        sc_x = QToolButton()
        sc_x.setText("\u2715")
        sc_x.setStyleSheet(
            f"QToolButton {{ background: transparent; border: none; "
            f"color: {ACCENT}; font-weight: 800; font-size: 11px; "
            f"padding: 0 4px; }} "
            f"QToolButton:hover {{ color: {TEXT}; }}"
        )
        sc_x.setCursor(Qt.PointingHandCursor)
        sc_x.clicked.connect(self._clear_sender_filter)
        sh.addWidget(sc_x)
        self.sender_chip.setVisible(False)

        s_wrap = QFrame()
        s_wrap.setObjectName("search_wrap")
        s_wrap.setStyleSheet(f"""
            #search_wrap {{
                background: {CARD};
                border: 1px solid {BORDER2};
                border-radius: 9px;
            }}
            #search_wrap:hover {{ border-color: {BORDER3}; }}
            #search_wrap:focus-within {{ border-color: {ACCENT}; }}
            QLineEdit {{
                background: transparent; border: none;
                padding: 7px 6px; font-size: 12px;
            }}
        """)
        s_lo = QHBoxLayout(s_wrap)
        s_lo.setContentsMargins(10, 0, 8, 0)
        s_lo.setSpacing(6)
        s_lo.addWidget(sic)
        s_lo.addWidget(self.sender_chip)
        s_lo.addWidget(self.search_input, 1)
        s_lo.addWidget(self.btn_scope_folder)
        s_lo.addWidget(self.btn_scope_global)
        kbd = QLabel("Ctrl+F")
        kbd.setStyleSheet(
            f"color: {TEXT3}; font-size: 10px; font-weight: 700; "
            f"background: {BG2}; padding: 2px 6px; border-radius: 5px;"
        )
        s_lo.addWidget(kbd)
        s_wrap.setMaximumWidth(720)
        s_wrap.setMinimumWidth(360)
        lo.addWidget(s_wrap, 1)

        self.btn_compose = QPushButton(" Compose")
        self.btn_compose.setObjectName("accent_btn")
        self.btn_compose.setIcon(icons.icon("edit", "#07211B", 14))
        self.btn_compose.setIconSize(QSize(14, 14))
        self.btn_compose.clicked.connect(self._compose_new)
        lo.addWidget(self.btn_compose)

        # Quick proxy txt-import (lives next to Compose so it's actually
        # discoverable instead of buried inside Proxy Pool).
        self.btn_proxy_import = self._top_icon_btn(
            "server", "Загрузить прокси из .txt"
        )
        self.btn_proxy_import.clicked.connect(self._import_proxies_txt)
        lo.addWidget(self.btn_proxy_import)

        self.btn_refresh = self._top_icon_btn("refresh", "Обновить (F5)")
        self.btn_refresh.clicked.connect(self._refresh_current)
        lo.addWidget(self.btn_refresh)

        self.btn_menu = self._top_icon_btn("more", "Меню")
        self.btn_menu.clicked.connect(self._show_menu)
        lo.addWidget(self.btn_menu)

        self.status_lbl = QLabel("Готово")
        self.status_lbl.setObjectName("status_lbl")
        lo.addWidget(self.status_lbl)

        return bar

    def _top_icon_btn(self, icon_name, tip):
        b = QToolButton()
        b.setIcon(icons.icon(icon_name, TEXT2, 16))
        b.setIconSize(QSize(16, 16))
        b.setToolTip(tip)
        b.setFixedSize(34, 34)
        b.setCursor(Qt.PointingHandCursor)
        b.setStyleSheet(f"""
            QToolButton {{
                background: transparent; border: 1px solid {BORDER2};
                border-radius: 7px;
            }}
            QToolButton:hover {{
                background: {ACCENT_DD};
                border-color: {ACCENT};
            }}
        """)
        return b

    def _show_menu(self):
        menu = QMenu(self)
        menu.setStyleSheet(self.styleSheet())

        def _act(text, icon_name, fn, shortcut=""):
            a = QAction(icons.icon(icon_name, TEXT2, 14), text, self)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            a.triggered.connect(fn)
            menu.addAction(a)
            return a

        _act("Добавить аккаунт…", "plus", self._add_account, "Ctrl+N")
        _act("Импорт списком…", "upload", self._bulk_import, "Ctrl+I")
        menu.addSeparator()
        _act("Bulk-проверка логинов", "zap", self._bulk_check, "Ctrl+Shift+L")
        _act("Проверить активный логин", "check", self._test_current_login, "Ctrl+L")
        _act("Удалить активный аккаунт", "trash", self._delete_current_account)
        menu.addSeparator()
        _act("Прокси-пул…", "server", self._open_proxy_pool, "Ctrl+P")
        _act("Импорт прокси из .txt…", "upload", self._import_proxies_txt)
        _act("Настройки…", "settings", self._open_settings, "Ctrl+,")
        menu.addSeparator()
        _act("Командная палитра", "terminal", self._open_command_palette, "Ctrl+K")
        _act("О программе", "sparkles", self._about)

        pos = self.btn_menu.mapToGlobal(QPoint(0, self.btn_menu.height() + 2))
        menu.exec_(pos)

    # ── sidebar ───────────────────────────────────────────────────

    def _build_sidebar(self):
        side = QFrame()
        side.setObjectName("sidebar")
        side.setMinimumWidth(260)
        side.setMaximumWidth(420)

        lo = QVBoxLayout(side)
        lo.setContentsMargins(0, 8, 0, 0)
        lo.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(16, 6, 12, 4)
        head.setSpacing(6)
        t = QLabel("ACCOUNTS")
        t.setObjectName("section_title_accent")
        head.addWidget(t)
        head.addStretch()
        self.cnt_accounts = QLabel("0")
        self.cnt_accounts.setStyleSheet(
            f"color: {TEXT3}; font-size: 10px; background: {CARD};"
            f"padding: 2px 8px; border-radius: 8px; font-weight: 700;"
        )
        head.addWidget(self.cnt_accounts)
        add_btn = QToolButton()
        add_btn.setIcon(icons.icon("plus", ACCENT, 14))
        add_btn.setIconSize(QSize(14, 14))
        add_btn.setFixedSize(22, 22)
        add_btn.setCursor(Qt.PointingHandCursor)
        add_btn.setToolTip("Добавить аккаунт (Ctrl+N)")
        add_btn.setStyleSheet(f"""
            QToolButton {{
                background: transparent;
                border: 1px solid {BORDER2};
                border-radius: 11px;
            }}
            QToolButton:hover {{
                background: {ACCENT_DD};
                border-color: {ACCENT};
            }}
        """)
        add_btn.clicked.connect(self._add_account)
        head.addWidget(add_btn)
        hw = QWidget()
        hw.setLayout(head)
        lo.addWidget(hw)

        self.account_list = QListWidget()
        self.account_list.setObjectName("sidebar_inner")
        self.account_list.setSpacing(0)
        self.account_list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        lo.addWidget(self.account_list, 1)

        fhead = QHBoxLayout()
        fhead.setContentsMargins(16, 8, 12, 4)
        ft = QLabel("FOLDERS")
        ft.setObjectName("section_title")
        fhead.addWidget(ft)
        fhead.addStretch()
        self.cnt_folders = QLabel("")
        self.cnt_folders.setStyleSheet(f"color: {TEXT3}; font-size: 9px;")
        fhead.addWidget(self.cnt_folders)
        fhw = QWidget()
        fhw.setLayout(fhead)
        lo.addWidget(fhw)

        self.folder_list = QListWidget()
        self.folder_list.setObjectName("sidebar_inner")
        self.folder_list.setMaximumHeight(280)
        lo.addWidget(self.folder_list)

        self.mon_panel = MonitorPanel()
        self.mon_panel.toggle_enabled.connect(self._on_monitor_toggle)
        self.mon_panel.open_settings.connect(self._open_settings)
        self.mon_panel.test_telegram.connect(self._on_monitor_test_tg)
        mw = QWidget()
        mwlo = QVBoxLayout(mw)
        mwlo.setContentsMargins(10, 8, 10, 10)
        mwlo.addWidget(self.mon_panel)
        lo.addWidget(mw)

        return side

    # ── middle: bulk-ops toolbar + mail list ─────────────────────

    def _build_middle(self):
        mid = QWidget()
        mid.setStyleSheet(f"background: {BG};")
        mid_lo = QVBoxLayout(mid)
        mid_lo.setContentsMargins(0, 0, 0, 0)
        mid_lo.setSpacing(0)

        title = QWidget()
        title.setFixedHeight(46)
        title.setStyleSheet(f"background: {PANEL}; border-bottom: 1px solid {BORDER};")
        th = QHBoxLayout(title)
        th.setContentsMargins(14, 0, 14, 0)
        th.setSpacing(10)

        self.folder_title = QLabel("Входящие")
        self.folder_title.setStyleSheet(f"color: {TEXT}; font-size: 14px; font-weight: 700;")
        self.folder_sub = QLabel("0 писем")
        self.folder_sub.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        th.addWidget(self.folder_title)
        th.addWidget(self.folder_sub)
        th.addStretch()

        self.f_all = _PillButton("ALL")
        self.f_unread = _PillButton("UNREAD", icon_name="mail")
        self.f_flagged = _PillButton("FLAGGED", icon_name="star")
        self.f_all.setChecked(True)
        for b, key in ((self.f_all, "all"), (self.f_unread, "unread"),
                       (self.f_flagged, "flagged")):
            b.clicked.connect(partial(self._set_filter, key))
        th.addWidget(self.f_all)
        th.addWidget(self.f_unread)
        th.addWidget(self.f_flagged)
        mid_lo.addWidget(title)

        self.bulk_bar = QFrame()
        self.bulk_bar.setObjectName("bulk_bar")
        self.bulk_bar.setStyleSheet(f"""
            #bulk_bar {{
                background: {ACCENT_DD};
                border-bottom: 1px solid {ACCENT_D};
            }}
        """)
        self.bulk_bar.setFixedHeight(38)
        self.bulk_bar.setVisible(False)
        bh = QHBoxLayout(self.bulk_bar)
        bh.setContentsMargins(14, 0, 14, 0)
        bh.setSpacing(8)
        self.bulk_lbl = QLabel("Выбрано: 0")
        self.bulk_lbl.setStyleSheet(
            f"color: {ACCENT}; font-size: 11px; font-weight: 700; letter-spacing: 1px;"
        )
        bh.addWidget(self.bulk_lbl)
        bh.addStretch()
        self.btn_bulk_read = self._bulk_btn(" Прочитано", "check")
        self.btn_bulk_unread = self._bulk_btn(" Непрочитано", "eye_off")
        self.btn_bulk_flag = self._bulk_btn(" Флаг", "star")
        self.btn_bulk_trash = self._bulk_btn(" В корзину", "trash", danger=True)
        self.btn_bulk_clear = self._bulk_btn(" Снять", "x")
        self.btn_bulk_read.clicked.connect(lambda: self._bulk_flag("\\Seen", True))
        self.btn_bulk_unread.clicked.connect(lambda: self._bulk_flag("\\Seen", False))
        self.btn_bulk_flag.clicked.connect(lambda: self._bulk_flag("\\Flagged", True))
        self.btn_bulk_trash.clicked.connect(self._bulk_delete)
        self.btn_bulk_clear.clicked.connect(self._bulk_clear)
        for b in (self.btn_bulk_read, self.btn_bulk_unread,
                  self.btn_bulk_flag, self.btn_bulk_trash, self.btn_bulk_clear):
            bh.addWidget(b)
        mid_lo.addWidget(self.bulk_bar)

        self.mail_list = QListWidget()
        self.mail_list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.mail_list.setSpacing(0)
        self.mail_list.itemClicked.connect(self._on_mail_clicked)
        mid_lo.addWidget(self.mail_list, 1)

        self.empty_lbl = QLabel("Нет писем для отображения")
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.empty_lbl.setStyleSheet(f"color: {TEXT3}; font-size: 13px; padding: 24px;")
        self.empty_lbl.hide()
        mid_lo.addWidget(self.empty_lbl)

        return mid

    def _bulk_btn(self, text, icon_name, danger=False):
        b = QPushButton(text)
        col = RED if danger else ACCENT
        b.setIcon(icons.icon(icon_name, col, 12))
        b.setIconSize(QSize(12, 12))
        b.setCursor(Qt.PointingHandCursor)
        b.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {col};
                border: 1px solid {RED_D if danger else ACCENT_D};
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 700;
            }}
            QPushButton:hover {{
                background: {RED_D if danger else ACCENT_D};
                color: {TEXT};
            }}
        """)
        return b

    # ── right: viewer ───────────────────────────────────────────

    def _build_right(self):
        right = QWidget()
        right.setStyleSheet(f"background: {BG};")
        rlo = QVBoxLayout(right)
        rlo.setContentsMargins(0, 0, 0, 0)
        rlo.setSpacing(0)

        bar = QWidget()
        bar.setFixedHeight(46)
        bar.setStyleSheet(f"background: {PANEL}; border-bottom: 1px solid {BORDER};")
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(14, 0, 14, 0)
        bh.setSpacing(6)
        self.btn_reply = self._action_btn("Ответить", "reply")
        self.btn_forward = self._action_btn("Переслать", "forward")
        self.btn_flag = self._action_btn("Флаг", "star")
        self.btn_delete = self._action_btn("Удалить", "trash", danger=True)
        self.btn_reply.clicked.connect(self._reply_current)
        self.btn_forward.clicked.connect(self._forward_current)
        self.btn_flag.clicked.connect(self._toggle_flag_current)
        self.btn_delete.clicked.connect(self._delete_current_mail)
        for b in (self.btn_reply, self.btn_forward, self.btn_flag, self.btn_delete):
            bh.addWidget(b)
            b.setEnabled(False)
        bh.addStretch()
        rlo.addWidget(bar)

        hdr = QWidget()
        hdr.setStyleSheet(f"background: {BG};")
        hlo = QVBoxLayout(hdr)
        hlo.setContentsMargins(20, 16, 20, 4)
        hlo.setSpacing(4)
        self.v_subject = QLabel("")
        self.v_subject.setWordWrap(True)
        self.v_subject.setStyleSheet(
            f"color: {TEXT}; font-size: 18px; font-weight: 800; "
            f"letter-spacing: -0.1px;"
        )
        self.v_from = QLabel("")
        self.v_from.setStyleSheet(f"color: {TEXT2}; font-size: 12px;")
        self.v_from.setTextInteractionFlags(Qt.LinksAccessibleByMouse)
        self.v_from.linkActivated.connect(self._on_viewer_link)
        self.v_to = QLabel("")
        self.v_to.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        self.v_date = QLabel("")
        self.v_date.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        hlo.addWidget(self.v_subject)
        hlo.addWidget(self.v_from)
        hlo.addWidget(self.v_to)
        hlo.addWidget(self.v_date)
        rlo.addWidget(hdr)

        # «Ленточка» — появляется только если в письме есть HTML/внешние картинки,
        # предлагает загрузить их по клику и запомнить выбор для этого отправителя.
        self.viewer_ribbon = QFrame()
        self.viewer_ribbon.setObjectName("viewer_ribbon")
        self.viewer_ribbon.setStyleSheet(
            f"#viewer_ribbon {{ background: {CARD}; border: 1px solid {BORDER2}; "
            f"border-radius: 10px; }} "
            f"QLabel {{ color: {TEXT2}; font-size: 11px; }}"
        )
        rib_lo = QHBoxLayout(self.viewer_ribbon)
        rib_lo.setContentsMargins(12, 8, 8, 8)
        rib_lo.setSpacing(8)
        rib_icon = QLabel()
        rib_icon.setPixmap(icons.pixmap("image", ACCENT, 14))
        self.ribbon_lbl = QLabel(
            "Письмо содержит HTML и/или внешние картинки. Сейчас показывается только текст."
        )
        self.btn_show_html = QPushButton(" Показать HTML")
        self.btn_show_html.setObjectName("alt_btn")
        self.btn_show_html.setIcon(icons.icon("code", TEXT, 12))
        self.btn_show_html.setIconSize(QSize(12, 12))
        self.btn_show_html.setCursor(Qt.PointingHandCursor)
        self.btn_show_html.clicked.connect(self._on_show_html_clicked)
        self.btn_show_images = QPushButton(" Загрузить картинки")
        self.btn_show_images.setObjectName("alt_btn")
        self.btn_show_images.setIcon(icons.icon("image", TEXT, 12))
        self.btn_show_images.setIconSize(QSize(12, 12))
        self.btn_show_images.setCursor(Qt.PointingHandCursor)
        self.btn_show_images.clicked.connect(self._on_show_images_clicked)
        self.chk_always_sender = QCheckBox("всегда от этого отправителя")
        self.chk_always_sender.setStyleSheet(
            f"QCheckBox {{ color: {TEXT3}; font-size: 10px; }} "
            f"QCheckBox::indicator {{ width: 13px; height: 13px; "
            f"border: 1px solid {BORDER2}; border-radius: 3px; background: {BG2}; }} "
            f"QCheckBox::indicator:checked {{ background: {ACCENT}; "
            f"border-color: {ACCENT}; }}"
        )
        rib_lo.addWidget(rib_icon)
        rib_lo.addWidget(self.ribbon_lbl, 1)
        rib_lo.addWidget(self.btn_show_html)
        rib_lo.addWidget(self.btn_show_images)
        rib_lo.addWidget(self.chk_always_sender)
        self.viewer_ribbon.setVisible(False)

        wrap_ribbon = QWidget()
        wlo = QHBoxLayout(wrap_ribbon)
        wlo.setContentsMargins(20, 4, 20, 4)
        wlo.addWidget(self.viewer_ribbon)
        rlo.addWidget(wrap_ribbon)

        self.viewer = QTextBrowser()
        self.viewer.setOpenExternalLinks(True)
        self.viewer.setOpenLinks(False)
        self.viewer.anchorClicked.connect(self._on_viewer_anchor_clicked)
        self.viewer.setStyleSheet(f"""
            QTextBrowser {{
                background: {BG}; border: none;
                color: {TEXT}; padding: 14px 18px;
                font-size: 13px; line-height: 1.55;
            }}
            QScrollBar:vertical {{
                background: {BG}; width: 9px; margin: 4px 2px 4px 2px;
            }}
            QScrollBar::handle:vertical {{
                background: {BORDER2}; border-radius: 4px; min-height: 30px;
            }}
            QScrollBar::handle:vertical:hover {{ background: {ACCENT_D}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                background: transparent; height: 0;
            }}
        """)
        rlo.addWidget(self.viewer, 1)

        return right

    def _action_btn(self, text, icon_name, danger=False):
        b = QPushButton(" " + text)
        col = RED if danger else TEXT2
        b.setIcon(icons.icon(icon_name, col, 14))
        b.setIconSize(QSize(14, 14))
        b.setCursor(Qt.PointingHandCursor)
        b.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {col};
                border: 1px solid {BORDER2};
                border-radius: 6px;
                padding: 5px 12px;
                font-size: 11px; font-weight: 700;
            }}
            QPushButton:hover {{
                background: {CARD};
                color: {RED if danger else ACCENT};
                border-color: {RED if danger else ACCENT};
            }}
            QPushButton:disabled {{
                color: {TEXT3}; border-color: {BORDER};
            }}
        """)
        return b

    def _build_statusbar(self):
        bar = QFrame()
        bar.setFixedHeight(26)
        bar.setStyleSheet(
            f"background: {PANEL2}; border-top: 1px solid {BORDER};"
        )
        h = QHBoxLayout(bar)
        h.setContentsMargins(14, 0, 14, 0)
        h.setSpacing(10)

        self.kr_lbl = QLabel("")
        self.kr_lbl.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        try:
            kr = storage.keyring_status()
            if isinstance(kr, tuple):
                self.kr_lbl.setText(
                    "🔑 keyring (OS)" if kr[0] else "🔑 локальный (XOR)"
                )
            elif isinstance(kr, str) and kr:
                self.kr_lbl.setText(f"🔑 {kr}")
        except Exception:
            pass
        h.addWidget(self.kr_lbl)
        h.addStretch()

        socks = "PySocks: OK" if HAS_SOCKS else "PySocks: NOT FOUND"
        self.socks_lbl = QLabel(socks)
        self.socks_lbl.setStyleSheet(
            f"color: {ACCENT if HAS_SOCKS else ORANGE};"
            f"font-size: 10px; font-weight: 700;"
        )
        h.addWidget(self.socks_lbl)

        h.addWidget(QLabel("·"))
        ver = QLabel(f"v{APP_VERSION}")
        ver.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        h.addWidget(ver)
        return bar

    def _show_welcome(self):
        self.viewer.setHtml(f"""
        <div style='padding: 30px 20px; color: {TEXT2}; font-size: 13px;'>
            <h2 style='color: {ACCENT}; margin: 0 0 12px 0;'>IMAP Studio v{APP_VERSION}</h2>
            <p style='color: {TEXT3};'>
                Multi-provider клиент: Gmail / Outlook / Yahoo / Yandex / Mail.ru /
                Rambler / iCloud / любой IMAP, через прокси, в несколько потоков,
                с мониторингом и AI-извлечением кодов в Telegram.
            </p>
            <p style='margin-top: 18px;'><b>Чтобы начать:</b></p>
            <ul style='color: {TEXT2}; margin-top: 4px;'>
                <li>Добавь аккаунт — <b style='color: {ACCENT};'>+</b> в разделе ACCOUNTS</li>
                <li>Или импортируй пачку — <b>Меню → Импорт списком</b></li>
                <li>Прокси-пул — <b>Ctrl+P</b></li>
                <li>Настройки и мониторинг — <b>Ctrl+,</b></li>
                <li>Командная палитра — <b>Ctrl+K</b></li>
            </ul>
        </div>
        """)

    # ── shortcuts ────────────────────────────────────────────────

    def _wire_shortcuts(self):
        for k, fn in (
            ("Ctrl+N", self._add_account),
            ("Ctrl+I", self._bulk_import),
            ("Ctrl+L", self._test_current_login),
            ("Ctrl+Shift+L", self._bulk_check),
            ("Ctrl+P", self._open_proxy_pool),
            ("Ctrl+,", self._open_settings),
            ("Ctrl+K", self._open_command_palette),
            ("Ctrl+F", self._focus_search),
            ("Ctrl+Shift+F", lambda: (
                self.btn_scope_global.setChecked(True),
                self._focus_search(),
            )),
            ("F5", self._refresh_current),
            ("Escape", self._clear_search),
        ):
            QShortcut(QKeySequence(k), self).activated.connect(fn)

    # ── accounts list ───────────────────────────────────────────

    def _refresh_accounts_list(self):
        self.account_list.clear()
        self._row_widgets = {}
        self.cnt_accounts.setText(str(len(self.accounts)))

        s = storage.effective_settings()
        group = bool(s.get("group_by_provider", True))

        if group:
            buckets = {}
            for a in self.accounts:
                dom = (a.get("email", "").rsplit("@", 1) + [""])[1].lower()
                buckets.setdefault(dom, []).append(a)
            keys = sorted(buckets.keys())
            for dom in keys:
                arr = buckets[dom]
                color = provider_color(arr[0]["email"]) if arr else ACCENT
                header_label = provider_label(arr[0]["email"]) if arr else dom
                head = ProviderGroupHeader(
                    label=header_label,
                    count=len(arr),
                    color=color,
                    expanded=(dom not in self._collapsed_groups),
                )
                head.toggled.connect(partial(self._on_group_toggled, dom))
                hit = QListWidgetItem()
                hit.setSizeHint(QSize(0, 30))
                hit.setFlags(Qt.NoItemFlags)
                self.account_list.addItem(hit)
                self.account_list.setItemWidget(hit, head)
                if dom in self._collapsed_groups:
                    continue
                for acc in arr:
                    self._add_account_row(acc, color)
        else:
            for acc in self.accounts:
                self._add_account_row(acc, provider_color(acc["email"]))

        QTimer.singleShot(0, self._stagger_accounts)

    def _stagger_accounts(self):
        s = storage.effective_settings()
        speed = float(s.get("animation_speed", 1.0)) or 1.0
        per = max(10, int(28 * speed))
        widgets = [self.account_list.itemWidget(self.account_list.item(i))
                   for i in range(self.account_list.count())]
        for i, w in enumerate(widgets):
            if not w:
                continue
            QTimer.singleShot(i * per, partial(slide_in, w, 0, 8, 220))

    def _add_account_row(self, acc, color):
        email = acc["email"]
        plabel = provider_label(email)
        active = (self.current_account is not None and
                  self.current_account.get("email") == email)
        proxy_lbl = ""
        if acc.get("proxy"):
            try:
                proxy_lbl = proxy_to_str(acc["proxy"])[:24]
            except Exception:
                proxy_lbl = ""
        try:
            row = AccountRow(
                email_addr=email,
                provider_label=plabel,
                is_active=active,
                status=acc.get("_status", "unknown"),
                unread=int(acc.get("_unread", 0)),
                proxy_label=proxy_lbl,
            )
        except TypeError:
            row = AccountRow(email, plabel, active)
        initial = email[0].upper() if email else "?"
        try:
            row.avatar.setStyleSheet(f"""
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {color}, stop:1 {self._darken(color, 0.55)});
                color: white;
                border: 1.5px solid {self._darken(color, 0.6)};
                border-radius: 17px;
                font-size: 13px; font-weight: 800;
            """)
            row.avatar.setText(initial)
        except Exception:
            pass

        try:
            row.clicked.connect(partial(self._select_account, email))
        except Exception:
            pass
        for sig, fn in (("check_clicked",  self._test_login_for),
                        ("delete_clicked", self._delete_account_email),
                        ("edit_clicked",   self._edit_account_email)):
            s = getattr(row, sig, None)
            if s is not None:
                try:
                    s.connect(partial(fn, email))
                except Exception:
                    pass

        it = QListWidgetItem()
        it.setSizeHint(QSize(0, 56))
        self.account_list.addItem(it)
        self.account_list.setItemWidget(it, row)
        self._row_widgets[email] = row

    def _on_group_toggled(self, dom, expanded):
        if expanded:
            self._collapsed_groups.discard(dom)
        else:
            self._collapsed_groups.add(dom)
        self._refresh_accounts_list()

    def _darken(self, hex_color, factor=0.7):
        try:
            c = QColor(hex_color)
            return c.darker(int(100 / factor)).name()
        except Exception:
            return hex_color

    def _find_account(self, email):
        for a in self.accounts:
            if a.get("email") == email:
                return a
        return None

    def _select_account(self, email):
        acc = self._find_account(email)
        if not acc:
            return
        self.current_account = acc
        for em, row in self._row_widgets.items():
            try:
                row.is_active = (em == email)
                row.update()
            except Exception:
                pass
        self._set_view_mode("single")
        self._refresh_folder_list()
        self._select_folder("INBOX")
        self._load_folders_from_server()

    def _norm(self, n):
        return (n or "").strip().lower().replace("\\", "/")

    # ── folders ─────────────────────────────────────────────────

    def _refresh_folder_list(self):
        self.folder_list.clear()
        if not self.current_account:
            return
        added = set()
        for raw, disp, ic in DEFAULT_FOLDERS:
            self._add_folder_row(raw, disp, ic, active=(raw == self.current_folder))
            added.add(self._norm(raw))
        for name, _flags, _delim in self.folders:
            if self._norm(name) in added:
                continue
            self._add_folder_row(name, name, "folder",
                                 active=(name == self.current_folder))
            added.add(self._norm(name))

    def _add_folder_row(self, raw, disp, icon_name, active=False, count=0):
        row = QWidget()
        row.setFixedHeight(32)
        lo = QHBoxLayout(row)
        lo.setContentsMargins(20, 4, 16, 4)
        lo.setSpacing(8)
        ic = QLabel()
        col = ACCENT if active else TEXT3
        ic.setPixmap(icons.pixmap(icon_name, col, 14))
        lo.addWidget(ic)
        lbl = QLabel(disp)
        lbl.setStyleSheet(
            f"color: {TEXT if active else TEXT2}; "
            f"font-size: 12px; font-weight: {'700' if active else '500'};"
        )
        lo.addWidget(lbl, 1)
        if count:
            cnt = QLabel(str(count))
            cnt.setStyleSheet(
                f"color: {ACCENT if active else TEXT3}; "
                f"background: {ACCENT_DD if active else 'transparent'};"
                f"padding: 1px 7px; border-radius: 8px; font-size: 10px; font-weight: 700;"
            )
            lo.addWidget(cnt)
        row.setCursor(Qt.PointingHandCursor)
        row.mousePressEvent = lambda e, r=raw: self._select_folder(r)
        if active:
            row.setStyleSheet(f"""
                QWidget {{ background: {ACCENT_DD}; border-radius: 8px; }}
            """)

        it = QListWidgetItem()
        it.setSizeHint(QSize(0, 32))
        self.folder_list.addItem(it)
        self.folder_list.setItemWidget(it, row)

    def _select_folder(self, name):
        self.current_folder = name
        disp = name
        for raw, d, _ in DEFAULT_FOLDERS:
            if self._norm(raw) == self._norm(name):
                disp = d
                break
        self.folder_title.setText(disp)
        self._refresh_folder_list()
        self._fetch_mails()

    # ── server folder list ──────────────────────────────────────

    def _load_folders_from_server(self):
        if not self.current_account:
            return
        self._set_status("Loading folders…")
        w = ListFoldersWorker(self.current_account)
        w.ok.connect(self._on_folders_ok)
        w.err.connect(self._on_folders_err)
        w.finished.connect(lambda: self._set_status("Готово"))
        self._threads.append(w)
        w.start()

    def _on_folders_ok(self, folders):
        self.folders = folders
        self._refresh_folder_list()

    def _on_folders_err(self, msg):
        self._set_status(f"Ошибка папок: {msg[:80]}", error=True)

    # ── mail fetch ──────────────────────────────────────────────

    def _fetch_mails(self):
        if self.view_mode == "unified":
            self._fetch_unified()
            return
        if not self.current_account or not self.current_folder:
            self.mails = []
            self._refresh_mail_list([])
            return
        self._set_status(f"Загружаю {self.current_folder}…")
        s = storage.effective_settings()
        per = max(20, int(s.get("preview_letters", 50)))
        try:
            w = FetchHeadersWorker(self.current_account, self.current_folder,
                                   limit=per)
        except TypeError:
            w = FetchHeadersWorker(self.current_account, self.current_folder)
        w.ok.connect(self._on_mails_ok)
        w.err.connect(self._on_mails_err)
        w.finished.connect(lambda: self._set_status("Готово"))
        self._threads.append(w)
        w.start()

    def _on_mails_ok(self, mails):
        self.mails = mails or []
        self._refresh_mail_list(self.mails)
        unread = sum(1 for m in mails if m.get("unread"))
        if self.current_account:
            self.current_account["_unread"] = unread
            row = self._row_widgets.get(self.current_account["email"])
            if row and hasattr(row, "set_unread"):
                row.set_unread(unread)

    def _on_mails_err(self, msg):
        self._set_status(f"Ошибка писем: {msg[:80]}", error=True)
        self.mails = []
        self._refresh_mail_list([])

    def _fetch_unified(self):
        if not self.accounts:
            self.mails = []
            self._refresh_mail_list([])
            return
        self._set_status(f"Unified Inbox · загружаю {len(self.accounts)} ящиков…")
        s = storage.effective_settings()
        per_acc = max(5, int(s.get("unified_per_account", 20)))
        conc = max(1, int(s.get("concurrency", 5)))
        w = UnifiedInboxWorker(
            self.accounts, folder="INBOX",
            per_account=per_acc, concurrency=conc,
        )
        w.done.connect(self._on_unified_done)
        if hasattr(w, "account_done"):
            w.account_done.connect(self._on_unified_account_done)
        w.finished.connect(lambda: self._set_status("Готово"))
        self._threads.append(w)
        w.start()

    def _on_unified_account_done(self, email, headers, err):
        row = self._row_widgets.get(email)
        if row and hasattr(row, "set_status"):
            row.set_status("err" if err else "ok")
            if not err and hasattr(row, "set_unread"):
                row.set_unread(sum(1 for h in headers if h.get("unread")))

    def _on_unified_done(self, merged):
        self.mails = merged
        self._refresh_mail_list(merged, show_account=True)
        self.folder_title.setText("Unified Inbox")
        self.folder_sub.setText(f"{len(merged)} писем · {len(self.accounts)} аккаунтов")

    # ── mail list rendering ────────────────────────────────────

    def _refresh_mail_list(self, mails, show_account=False):
        self.mail_list.clear()
        f = self._current_filter()
        # client-side filters: read/flagged + sender + search-text (live typing).
        sender_q = (self.sender_filter or "").strip().lower()
        live_q = ""
        if not self.search_mode:
            live_q = (self.search_input.text() or "").strip().lower()
        filtered = []
        for m in mails:
            if f == "unread" and not m.get("unread"):
                continue
            if f == "flagged" and not m.get("flagged"):
                continue
            if sender_q:
                addr = (m.get("from_addr") or "").strip().lower()
                name = (m.get("from_name") or "").strip().lower()
                if sender_q not in addr and sender_q not in name:
                    continue
            if live_q:
                hay = " ".join([
                    m.get("subject") or "",
                    m.get("from_name") or "",
                    m.get("from_addr") or "",
                    m.get("preview") or "",
                    m.get("to_addr") or "",
                ]).lower()
                if live_q not in hay:
                    continue
            filtered.append(m)
        if sender_q or live_q:
            self.folder_sub.setText(
                f"{len(filtered)} / {len(mails)} писем · фильтр"
            )
        else:
            self.folder_sub.setText(f"{len(filtered)} писем")
        if not filtered:
            self.empty_lbl.show()
            self.mail_list.hide()
        else:
            self.empty_lbl.hide()
            self.mail_list.show()
        for m in filtered:
            try:
                card = MailCard(m, show_account=show_account, show_check=True)
            except TypeError:
                card = MailCard(m)
            if hasattr(card, "clicked"):
                card.clicked.connect(partial(self._on_mail_card_clicked, m))
            if hasattr(card, "checked_changed"):
                card.checked_changed.connect(partial(self._on_mail_checked, m))
            if hasattr(card, "sender_clicked"):
                card.sender_clicked.connect(self._filter_by_sender)
            it = QListWidgetItem()
            it.setSizeHint(QSize(0, 86))
            self.mail_list.addItem(it)
            self.mail_list.setItemWidget(it, card)
        QTimer.singleShot(0, self._stagger_mail_cards)

    def _stagger_mail_cards(self):
        s = storage.effective_settings()
        speed = float(s.get("animation_speed", 1.0)) or 1.0
        per = max(10, int(28 * speed))
        for i in range(self.mail_list.count()):
            w = self.mail_list.itemWidget(self.mail_list.item(i))
            if w:
                QTimer.singleShot(
                    min(i, 24) * per,
                    partial(slide_in, w, 14, 0, 220),
                )

    def _current_filter(self):
        if self.f_unread.isChecked(): return "unread"
        if self.f_flagged.isChecked(): return "flagged"
        return "all"

    def _set_filter(self, key):
        self.f_all.setChecked(key == "all")
        self.f_unread.setChecked(key == "unread")
        self.f_flagged.setChecked(key == "flagged")
        self._refresh_mail_list(self.mails,
                                show_account=(self.view_mode == "unified"))

    def _on_mail_card_clicked(self, mail):
        acc = self.current_account
        if mail.get("account"):
            other = self._find_account(mail["account"])
            if other:
                acc = other
        if not acc:
            return
        folder = mail.get("folder") or self.current_folder or "INBOX"
        self._open_mail(acc, folder, mail.get("uid"))

    def _on_mail_clicked(self, item):
        pass

    def _on_mail_checked(self, mail, on):
        sel = self._selected_mails()
        n = len(sel)
        self.bulk_bar.setVisible(n > 0)
        self.bulk_lbl.setText(f"Выбрано: {n}")

    def _selected_mails(self):
        out = []
        for i in range(self.mail_list.count()):
            w = self.mail_list.itemWidget(self.mail_list.item(i))
            if isinstance(w, MailCard) and getattr(w, "is_checked", lambda: False)():
                out.append(w.mail)
        return out

    def _bulk_clear(self):
        for i in range(self.mail_list.count()):
            w = self.mail_list.itemWidget(self.mail_list.item(i))
            if isinstance(w, MailCard) and hasattr(w, "set_checked"):
                w.set_checked(False)
        self.bulk_bar.setVisible(False)

    def _bulk_flag(self, flag, add=True):
        sel = self._selected_mails()
        if not sel:
            return
        groups = {}
        for m in sel:
            email = m.get("account") or (self.current_account or {}).get("email")
            folder = m.get("folder") or self.current_folder
            if not email or not folder:
                continue
            acc = self._find_account(email)
            if not acc:
                continue
            key = (email, folder)
            groups.setdefault(key, {"account": acc, "folder": folder, "uids": []})
            groups[key]["uids"].append(m["uid"])
        jobs = list(groups.values())
        if not jobs:
            return
        s = storage.effective_settings()
        conc = max(1, int(s.get("concurrency", 5)))
        self._set_status(f"Flag bulk: {sum(len(j['uids']) for j in jobs)} писем…")
        w = BulkFlagWorker(jobs, flag=flag, add=add, concurrency=conc)
        w.done.connect(lambda d: self._set_status(
            f"Готово: {d.get('ok', 0)}/{d.get('total', 0)}"))
        w.finished.connect(lambda: self._fetch_mails())
        self._threads.append(w)
        w.start()
        self._bulk_clear()

    def _bulk_delete(self):
        sel = self._selected_mails()
        if not sel:
            return
        if QMessageBox.question(
            self, "Удалить", f"Удалить {len(sel)} писем?",
            QMessageBox.Yes | QMessageBox.No
        ) != QMessageBox.Yes:
            return
        groups = {}
        for m in sel:
            email = m.get("account") or (self.current_account or {}).get("email")
            folder = m.get("folder") or self.current_folder
            if not email or not folder:
                continue
            acc = self._find_account(email)
            if not acc:
                continue
            key = (email, folder)
            groups.setdefault(key, {"account": acc, "folder": folder, "uids": []})
            groups[key]["uids"].append(m["uid"])
        jobs = list(groups.values())
        if not jobs:
            return
        s = storage.effective_settings()
        conc = max(1, int(s.get("concurrency", 5)))
        trash = self._find_trash_folder()
        self._set_status(f"Удаляю {sum(len(j['uids']) for j in jobs)} писем…")
        w = BulkDeleteWorker(jobs, trash_folder=trash, concurrency=conc)
        w.done.connect(lambda d: self._set_status(
            f"Удалено: {d.get('ok', 0)}/{d.get('total', 0)}"))
        w.finished.connect(lambda: self._fetch_mails())
        self._threads.append(w)
        w.start()
        self._bulk_clear()

    # ── single-mail view ──────────────────────────────────────

    def _open_mail(self, account, folder, uid):
        self._set_status("Загружаю письмо…")
        try:
            w = FetchFullWorker(account, folder, uid, mark_seen=True)
        except TypeError:
            w = FetchFullWorker(account, folder, uid)
        w.ok.connect(partial(self._on_full_ok, account, folder))
        w.err.connect(self._on_full_err)
        w.finished.connect(lambda: self._set_status("Готово"))
        self._threads.append(w)
        w.start()

    def _on_full_ok(self, account, folder, *args):
        mail = args[0] if args else None
        if not mail:
            return
        self.current_mail = mail
        self.current_mail["_account"] = account["email"]
        self.current_mail["_folder"] = folder
        self.v_subject.setText(mail.get("subject") or "(без темы)")
        from_name = mail.get("from_name") or ""
        from_addr = mail.get("from_addr") or ""
        # render "Имя <addr>" with a clickable link on the address itself — click filters list
        addr_link = ""
        if from_addr:
            esc = from_addr.replace('"', '%22')
            addr_link = (
                f"&nbsp;·&nbsp;"
                f"<a href='action:filter-sender?addr={esc}' "
                f"style='color:{ACCENT}; text-decoration: none;'>фильтр</a>"
            )
        self.v_from.setText(
            f"<span style='color:{TEXT};font-weight:700'>{from_name or from_addr}</span> "
            f"<span style='color:{TEXT3}'>&lt;{from_addr}&gt;</span>{addr_link}"
        )
        to_addr = mail.get("to_addr") or ""
        self.v_to.setText(f"кому: {to_addr}  ·  {account['email']}")
        self.v_date.setText(mail.get("date_pretty") or mail.get("date") or "")

        # Decide modes based on per-sender preferences (or defaults).
        sender_key = (from_addr or "").strip().lower()
        pref = self._sender_prefs.get(sender_key, {}) if sender_key else {}
        # Reset state per-mail to safe defaults; honour per-sender prefs.
        self._viewer_show_html = bool(pref.get("html", False))
        self._viewer_show_remote = bool(pref.get("images", False))
        # Pre-check the "всегда от этого отправителя" box if pref already exists.
        self.chk_always_sender.blockSignals(True)
        self.chk_always_sender.setChecked(
            bool(pref.get("images") or pref.get("html"))
        )
        self.chk_always_sender.blockSignals(False)

        self._render_current_mail()
        for b in (self.btn_reply, self.btn_forward, self.btn_flag, self.btn_delete):
            b.setEnabled(True)
        fade_in(self.viewer, duration=200)

    def _render_current_mail(self):
        """Render `self.current_mail` honouring viewer-mode flags."""
        mail = self.current_mail or {}
        html = mail.get("html") or ""
        # mailparse.parse_raw stores the text body under "plain"; older
        # builds sometimes used "text" — accept both, then fall back to a
        # cheap HTML->text conversion so the viewer never renders empty.
        plain = mail.get("plain") or mail.get("text") or ""
        if not plain and html:
            try:
                from mailparse import html_to_text
                plain = html_to_text(html)
            except Exception:
                plain = ""
        has_html = bool(html)
        # Detect remote content (img src=http…, background-image:url(http…)).
        has_remote = False
        if has_html:
            has_remote = bool(re.search(
                r"(?i)<img[^>]+src\s*=\s*[\"']?https?://", html
            )) or bool(re.search(
                r"(?i)url\(\s*[\"']?https?://", html
            ))

        if self._viewer_show_html and has_html:
            rendered = self._sanitize_html(
                html, allow_remote=self._viewer_show_remote
            )
            self.viewer.setHtml(rendered)
        else:
            self.viewer.setPlainText(plain or "(пусто)")

        # Ribbon visibility: show if there's HTML at all, or remote content blocked.
        show_ribbon = bool(
            (has_html and not self._viewer_show_html) or
            (has_remote and not self._viewer_show_remote)
        )
        self.viewer_ribbon.setVisible(show_ribbon)
        # Refine ribbon text
        if show_ribbon:
            parts = []
            if has_html and not self._viewer_show_html:
                parts.append("есть HTML-версия")
            if has_remote and not self._viewer_show_remote:
                parts.append("есть внешние картинки")
            self.ribbon_lbl.setText(
                "Письмо · " + ", ".join(parts) +
                " · сейчас показывается только текст."
            )
        self.btn_show_html.setVisible(has_html and not self._viewer_show_html)
        self.btn_show_images.setVisible(has_remote and not self._viewer_show_remote)

    def _on_show_html_clicked(self):
        self._viewer_show_html = True
        self._maybe_persist_sender_pref()
        self._render_current_mail()

    def _on_show_images_clicked(self):
        self._viewer_show_html = True       # images implies HTML render
        self._viewer_show_remote = True
        self._maybe_persist_sender_pref()
        self._render_current_mail()

    def _maybe_persist_sender_pref(self):
        """If «всегда от этого отправителя» is on, save the current mode prefs."""
        if not self.chk_always_sender.isChecked():
            return
        m = self.current_mail or {}
        addr = (m.get("from_addr") or "").strip().lower()
        if not addr:
            return
        try:
            storage.set_sender_pref(
                addr,
                images=self._viewer_show_remote,
                html=self._viewer_show_html,
            )
            self._sender_prefs = storage.load_sender_prefs()
        except Exception:
            pass

    def _on_viewer_link(self, url):
        """v_from has an inline «filter» link — redirect to sender filter."""
        if not url:
            return
        if url.startswith("action:filter-sender?addr="):
            addr = url.split("=", 1)[1]
            self._filter_by_sender(addr)

    def _on_viewer_anchor_clicked(self, qurl):
        s = qurl.toString()
        if s.startswith("action:filter-sender?addr="):
            self._filter_by_sender(s.split("=", 1)[1])
            return
        # Обычные внешние ссылки — отдаём в браузер явно (иначе viewer
        # попытается рендерить внутри себя из-за setOpenLinks(False)).
        from PyQt5.QtGui import QDesktopServices
        QDesktopServices.openUrl(qurl)

    def _on_full_err(self, msg):
        self._set_status(f"Ошибка письма: {msg[:80]}", error=True)
        QMessageBox.warning(self, "Ошибка", msg)

    def _sanitize_html(self, html, allow_remote=False):
        h = re.sub(r"(?is)<script.*?</script>", "", html or "")
        h = re.sub(r"(?is)<style.*?</style>", "", h)
        h = re.sub(r"(?is)\son\w+=\s*\"[^\"]*\"", "", h)
        h = re.sub(r"(?is)\son\w+=\s*\'[^\']*\'", "", h)
        if not allow_remote:
            # Strip remote img/iframe/source/embed and background URLs to avoid traffic.
            h = re.sub(
                r"(?is)<img\s+[^>]*?src\s*=\s*[\"']https?://[^\"']*[\"'][^>]*/?>",
                "<span style='color:#666;font-size:10px;'>[картинка скрыта]</span>", h
            )
            h = re.sub(
                r"(?is)<iframe\b[^>]*>.*?</iframe>",
                "", h
            )
            h = re.sub(
                r"(?is)url\(\s*[\"']?https?://[^\)]+\)",
                "none", h
            )
        return h

    # ── compose / reply / forward / delete / flag ──

    def _compose_new(self):
        if not self.current_account and self.accounts:
            self.current_account = self.accounts[0]
        if not self.current_account:
            self._add_account()
            return
        d = ComposeDialog(account=self.current_account, parent=self)
        if d.exec_() != QDialog.Accepted:
            return
        msg = d.result_message() if hasattr(d, "result_message") else None
        if not msg:
            return
        self._send(msg)

    def _reply_current(self):
        if not self.current_mail or not self.current_account:
            return
        d = ComposeDialog(account=self.current_account, parent=self,
                          reply_to_mail=self.current_mail)
        if d.exec_() != QDialog.Accepted:
            return
        msg = d.result_message() if hasattr(d, "result_message") else None
        if msg:
            self._send(msg)

    def _forward_current(self):
        if not self.current_mail or not self.current_account:
            return
        d = ComposeDialog(account=self.current_account, parent=self,
                          forward_mail=self.current_mail)
        if d.exec_() != QDialog.Accepted:
            return
        msg = d.result_message() if hasattr(d, "result_message") else None
        if msg:
            self._send(msg)

    def _send(self, msg):
        sent_folder = self._find_sent_folder()
        try:
            w = SendWorker(
                self.current_account,
                to_addr=msg.get("to", ""),
                subject=msg.get("subject", ""),
                body_plain=msg.get("plain", ""),
                body_html=msg.get("html", None),
                cc=msg.get("cc", ""),
                bcc=msg.get("bcc", ""),
                save_to_sent=True,
                sent_folder=sent_folder,
                reply_to_msgid=msg.get("in_reply_to"),
                in_reply_to_refs=msg.get("references"),
            )
        except TypeError:
            w = SendWorker(self.current_account, msg)
        w.ok.connect(lambda *_: self._set_status("Отправлено"))
        w.err.connect(lambda m: self._set_status(f"Ошибка SMTP: {m[:80]}", error=True))
        self._threads.append(w)
        w.start()

    def _find_sent_folder(self):
        if not self.folders:
            return None
        wanted = ("sent", "отправленные", "[gmail]/sent mail")
        for name, _f, _d in self.folders:
            if self._norm(name) in wanted:
                return name
        return "Sent"

    def _find_trash_folder(self):
        if not self.folders:
            return None
        wanted = ("trash", "корзина", "deleted", "[gmail]/trash")
        for name, _f, _d in self.folders:
            if self._norm(name) in wanted:
                return name
        return "Trash"

    def _toggle_flag_current(self):
        if not self.current_mail or not self.current_account:
            return
        on = not bool(self.current_mail.get("flagged"))
        w = FlagWorker(self.current_account, self.current_mail["_folder"],
                       self.current_mail["uid"], "\\Flagged", add=on)
        w.ok.connect(lambda *_: self._fetch_mails())
        w.err.connect(lambda m: self._set_status(f"Flag err: {m[:60]}", error=True))
        self._threads.append(w)
        w.start()

    def _delete_current_mail(self):
        if not self.current_mail or not self.current_account:
            return
        if QMessageBox.question(self, "Удалить", "Удалить это письмо?",
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            w = DeleteWorker(self.current_account, self.current_mail["_folder"],
                             self.current_mail["uid"],
                             trash_folder=self._find_trash_folder())
        except TypeError:
            w = DeleteWorker(self.current_account, self.current_mail["_folder"],
                             self.current_mail["uid"])
        w.ok.connect(lambda *_: self._fetch_mails())
        w.err.connect(lambda m: self._set_status(f"Delete err: {m[:60]}", error=True))
        self._threads.append(w)
        w.start()

    # ── account management ──────────────────────────────────

    def _add_account(self):
        d = AddAccountDialog(parent=self)
        if d.exec_() != QDialog.Accepted:
            return
        acc = d.result_account() if hasattr(d, "result_account") else None
        if not acc:
            return
        self.accounts.append(acc)
        self._persist_accounts()
        self._refresh_accounts_list()
        self._select_account(acc["email"])

    def _bulk_import(self):
        d = BulkImportDialog(parent=self)
        if d.exec_() != QDialog.Accepted:
            return
        new_accs = []
        if hasattr(d, "result_accounts"):
            new_accs = d.result_accounts() or []
        if not new_accs:
            return
        existing = {a["email"] for a in self.accounts}
        added_emails = []
        for a in new_accs:
            if a["email"] in existing:
                continue
            self.accounts.append(a)
            existing.add(a["email"])
            added_emails.append(a["email"])
        self._persist_accounts()
        self._refresh_accounts_list()
        self._set_status(f"Импортировано {len(added_emails)} аккаунтов")

        # Post-import: auto-validate each new account; on first OK we also
        # auto-select it so the user immediately sees a populated INBOX.
        if added_emails and getattr(d, "auto_validate_enabled", lambda: False)():
            self._auto_validate_after_import(added_emails)

    def _auto_validate_after_import(self, emails):
        """Background-test login for each freshly-imported account.

        Mail viewer is left in its default text-only mode so the INBOX
        opens as plain text, without HTML or remote images.
        """
        first = emails[0] if emails else None
        # Force text-only viewer for the upcoming auto-open.
        self._viewer_show_html = False
        self._viewer_show_remote = False
        for em in emails:
            row = self._row_widgets.get(em)
            if row and hasattr(row, "set_status"):
                row.set_status("checking")
            try:
                w = TestLoginWorker(self._find_account(em), test_smtp=False)
            except TypeError:
                w = TestLoginWorker(self._find_account(em))
            w.ok.connect(partial(self._on_auto_validate_ok, em, em == first))
            w.err.connect(partial(self._on_login_err, em))
            self._threads.append(w)
            w.start()

    def _on_auto_validate_ok(self, email, is_first, *_):
        self._on_login_ok(email)
        if is_first:
            # Trigger folder list + INBOX header fetch for the first account.
            try:
                self._select_account(email)
            except Exception as e:
                self._set_status(f"INBOX автозагрузка: {e}", error=True)

    def _delete_account_email(self, email):
        if QMessageBox.question(
            self, "Удалить аккаунт",
            f"Удалить {email}? (пароль также удалится из keyring)",
            QMessageBox.Yes | QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.accounts = [a for a in self.accounts if a.get("email") != email]
        try: storage.delete_password(email)
        except Exception: pass
        if self.current_account and self.current_account.get("email") == email:
            self.current_account = None
        self._persist_accounts()
        self._refresh_accounts_list()

    def _delete_current_account(self):
        if self.current_account:
            self._delete_account_email(self.current_account["email"])

    def _edit_account_email(self, email):
        acc = self._find_account(email)
        if not acc:
            return
        try:
            d = AddAccountDialog(parent=self, prefill=acc)
        except TypeError:
            d = AddAccountDialog(parent=self)
        if d.exec_() != QDialog.Accepted:
            return
        new_acc = d.result_account() if hasattr(d, "result_account") else None
        if not new_acc:
            return
        for i, a in enumerate(self.accounts):
            if a.get("email") == email:
                self.accounts[i] = new_acc
                break
        if email != new_acc["email"]:
            try: storage.delete_password(email)
            except Exception: pass
        self._persist_accounts()
        self._refresh_accounts_list()
        self._select_account(new_acc["email"])

    def _test_current_login(self):
        if not self.current_account:
            return
        self._test_login_for(self.current_account["email"])

    def _test_login_for(self, email):
        acc = self._find_account(email)
        if not acc:
            return
        row = self._row_widgets.get(email)
        if row and hasattr(row, "set_status"):
            row.set_status("busy")
        self._set_status(f"Проверяю {email}…")
        try:
            w = TestLoginWorker(acc, test_smtp=False)
        except TypeError:
            w = TestLoginWorker(acc)
        w.ok.connect(partial(self._on_login_ok, email))
        w.err.connect(partial(self._on_login_err, email))
        self._threads.append(w)
        w.start()

    def _on_login_ok(self, email, *_):
        row = self._row_widgets.get(email)
        if row and hasattr(row, "set_status"): row.set_status("ok")
        acc = self._find_account(email)
        if acc: acc["_status"] = "ok"
        self._set_status(f"{email}: OK")

    def _on_login_err(self, email, msg):
        row = self._row_widgets.get(email)
        if row and hasattr(row, "set_status"): row.set_status("err")
        acc = self._find_account(email)
        if acc: acc["_status"] = "err"
        self._set_status(f"{email}: {msg[:80]}", error=True)

    def _bulk_check(self):
        if not self.accounts:
            QMessageBox.information(self, "Нет аккаунтов",
                                    "Сначала добавьте хотя бы один аккаунт.")
            return
        s = storage.effective_settings()
        conc = int(s.get("concurrency", 5))
        try:
            d = BulkCheckDialog(self.accounts, parent=self, test_smtp=False,
                                concurrency=conc)
        except TypeError:
            d = BulkCheckDialog(self.accounts, parent=self)
        d.exec_()
        self._refresh_accounts_list()

    # ── proxy / settings dialogs ────────────────────────────

    def _open_proxy_pool(self):
        d = ProxyPoolDialog(parent=self)
        d.exec_()
        for a in self.accounts:
            pid = a.get("proxy_id")
            if pid:
                cfg = proxy_pool.resolve_id(pid)
                if cfg:
                    a["proxy"] = cfg
        self._refresh_accounts_list()

    def _import_proxies_txt(self):
        """Open a .txt file and bulk-import every proxy line into the pool.

        Supports every format parse_proxy understands:
            host:port
            host:port:user:pass
            scheme://host:port[:user:pass]
            scheme://user:pass@host:port
            (with `_country-XX` suffixes in the password preserved)
        """
        path, _ = QFileDialog.getOpenFileName(
            self, "Открыть .txt со списком прокси",
            "", "Text files (*.txt);;All files (*)"
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except Exception as e:
            QMessageBox.warning(self, "Не открылось", f"Файл нельзя прочесть:\n{e}")
            return
        if not text.strip():
            self._set_status("Файл пустой — прокси не добавлены")
            return
        try:
            pool = proxy_pool.load_pool()
            added, dup, bad = proxy_pool.import_text(pool, text, tag="custom")
            proxy_pool.save_pool(pool)
        except Exception as e:
            QMessageBox.warning(self, "Ошибка импорта", str(e))
            return
        # Refresh per-account proxy cfg so labels under each row update.
        for a in self.accounts:
            pid = a.get("proxy_id")
            if pid:
                cfg = proxy_pool.resolve_id(pid, pool=pool)
                if cfg:
                    a["proxy"] = cfg
        self._refresh_accounts_list()
        summary = f"Прокси добавлено: {added}"
        if dup:
            summary += f" · дублей пропущено: {dup}"
        if bad:
            summary += f" · нераспознано строк: {len(bad)}"
        self._set_status(summary)

    def _open_settings(self):
        d = SettingsDialog(parent=self)
        if d.exec_() == QDialog.Accepted:
            self._set_status("Настройки сохранены")
            self._refresh_accounts_list()
            s = storage.effective_settings()
            if s.get("monitor_enabled"):
                self.mon_panel.set_enabled_state(True)
                self._reload_monitor_from_settings()
            else:
                self.mon_panel.set_enabled_state(False)
                self.monitor.stop_all()
                self.mon_panel.update_running(0)

    # ── monitor wiring ──────────────────────────────────────

    def _monitor_settings_provider(self):
        return storage.effective_settings()

    def _on_monitor_toggle(self, on):
        s = storage.load_settings()
        s["monitor_enabled"] = on
        storage.save_settings(s)
        if on:
            self._reload_monitor_from_settings()
        else:
            self.monitor.stop_all()
            self.mon_panel.update_running(0)
            self.mon_panel.on_event("info", "Monitor выключен.")

    def _reload_monitor_from_settings(self):
        s = storage.effective_settings()
        cfg_jobs = s.get("monitor_jobs") or []
        if not cfg_jobs:
            cfg_jobs = [[a["email"], "INBOX"] for a in self.accounts]
        jobs = []
        for entry in cfg_jobs:
            if not isinstance(entry, (list, tuple)) or len(entry) < 2:
                continue
            email, folder = entry[0], entry[1]
            acc = self._find_account(email)
            if acc:
                jobs.append((acc, folder))
        self.monitor.reload(jobs)
        self.mon_panel.update_running(self.monitor.running_count())

    def _on_monitor_event(self, level, msg):
        self.mon_panel.on_event(level, msg)
        self.mon_panel.update_running(self.monitor.running_count())

    def _on_monitor_hit(self, email, folder, hdr, ai):
        self.mon_panel.on_hit(email, folder, hdr, ai)

    def _on_monitor_test_tg(self):
        from telegram_notify import test as tg_test
        s = storage.effective_settings()
        tok = s.get("telegram_bot_token") or ""
        chat = s.get("telegram_chat_id") or ""
        if not tok or not chat:
            QMessageBox.warning(self, "Telegram",
                                "Сначала укажите Telegram bot token и chat_id в "
                                "Настройках → Monitor.")
            return
        ok, err = tg_test(tok, chat)
        if ok:
            self.mon_panel.on_event("ok", "Telegram OK")
            QMessageBox.information(self, "Telegram", "OK — сообщение отправлено.")
        else:
            self.mon_panel.on_event("error", f"Telegram fail: {err[:80]}")
            QMessageBox.warning(self, "Telegram", err)

    # ── view mode ───────────────────────────────────────────

    def _set_view_mode(self, mode):
        self.view_mode = mode
        self.btn_view_single.setChecked(mode == "single")
        self.btn_view_unified.setChecked(mode == "unified")
        if mode == "unified":
            self.folder_title.setText("Unified Inbox")
            self.folder_sub.setText(f"{len(self.accounts)} аккаунтов")
            self._fetch_unified()
        else:
            if self.current_account and self.current_folder:
                self.folder_title.setText(self.current_folder)
                self._fetch_mails()

    def _refresh_current(self):
        if self.view_mode == "unified":
            self._fetch_unified()
        else:
            self._load_folders_from_server()
            self._fetch_mails()

    # ── search ──────────────────────────────────────────────

    def _on_search_typing(self, _txt):
        """Live, client-side filter as the user types."""
        if self.search_mode:
            # When an IMAP-search is active, clearing the input drops back to folder.
            if not (self.search_input.text() or "").strip():
                self._clear_search()
            return
        self._refresh_mail_list(
            self.mails,
            show_account=(self.view_mode == "unified"),
        )

    def _set_search_scope(self, scope):
        """Switch between folder-scoped and unified/global search."""
        if scope not in ("folder", "global"):
            return
        self.search_scope = scope
        self._set_status(
            "Search scope: folder" if scope == "folder"
            else "Search scope: GLOBAL (all accounts · all folders)"
        )
        if scope == "global":
            # Visually hint: switch to unified view to make it obvious.
            try:
                self._set_view_mode("unified")
            except Exception:
                pass

    def _on_search_submit(self):
        q = (self.search_input.text() or "").strip()
        if not q:
            self._clear_search()
            return
        if self.search_scope == "global":
            self._run_global_search(q)
            return
        if not self.current_account or not self.current_folder:
            return
        crit = self._build_imap_search(q)
        self._set_status(f"Search: {q}")
        try:
            w = SearchWorker(self.current_account, self.current_folder, crit, limit=200)
        except TypeError:
            w = SearchWorker(self.current_account, self.current_folder, crit)
        w.ok.connect(lambda res: self._on_mails_ok(res))
        w.err.connect(self._on_mails_err)
        self._threads.append(w)
        w.start()
        self.search_mode = True

    def _run_global_search(self, q):
        """Run the query across every account's INBOX in parallel."""
        if not self.accounts:
            return
        self._set_status(f"Global search: {q} …")
        self.view_mode = "unified"
        accounts = list(self.accounts)
        crit = self._build_imap_search(q)
        s = storage.effective_settings()
        per_acc = max(20, int(s.get("unified_per_account", 20)))
        conc = max(1, int(s.get("concurrency", 5)))
        try:
            w = UnifiedInboxWorker(accounts, per_account=per_acc,
                                   concurrency=conc, search=crit)
        except TypeError:
            # older signature — fall back, then post-filter client-side.
            w = UnifiedInboxWorker(accounts, per_account=per_acc,
                                   concurrency=conc)
        w.account_done.connect(self._on_unified_account_done)
        w.done.connect(self._on_unified_done)
        w.finished.connect(lambda: self._set_status("Global search — готово"))
        self._threads.append(w)
        w.start()
        self.search_mode = True

    def _clear_search(self):
        self.search_input.blockSignals(True)
        self.search_input.clear()
        self.search_input.blockSignals(False)
        if self.search_mode:
            self.search_mode = False
            if self.view_mode == "unified":
                self._fetch_unified()
            else:
                self._fetch_mails()
        else:
            # Live filter just got emptied — redraw the (untouched) list.
            self._refresh_mail_list(
                self.mails,
                show_account=(self.view_mode == "unified"),
            )

    def _build_imap_search(self, q):
        safe = q.replace("\"", "")
        return f'(OR (OR (SUBJECT "{safe}") (FROM "{safe}")) (BODY "{safe}"))'

    # ── sender filter ───────────────────────────────────────

    def _filter_by_sender(self, addr):
        """Pin a sender filter — list shows only mails from this addr/name."""
        addr = (addr or "").strip()
        if not addr:
            return
        self.sender_filter = addr
        short = addr if len(addr) <= 36 else addr[:34] + "…"
        self.sender_chip_lbl.setText(f"from: {short}")
        self.sender_chip.setVisible(True)
        # Re-render whatever's currently loaded (no extra network call).
        self._refresh_mail_list(
            self.mails,
            show_account=(self.view_mode == "unified"),
        )
        self._set_status(f"Фильтр по отправителю: {short}")

    def _clear_sender_filter(self):
        if not self.sender_filter:
            return
        self.sender_filter = ""
        self.sender_chip.setVisible(False)
        self._refresh_mail_list(
            self.mails,
            show_account=(self.view_mode == "unified"),
        )
        self._set_status("Фильтр по отправителю снят")

    def _focus_search(self):
        """Ctrl+F handler — jump focus to the search field."""
        try:
            self.search_input.setFocus(Qt.ShortcutFocusReason)
            self.search_input.selectAll()
        except Exception:
            pass

    # ── command palette ────────────────────────────────────

    def _open_command_palette(self):
        actions = self._build_command_actions()
        d = CommandPalette(actions, parent=self)
        d.triggered.connect(self._handle_cmd)
        d.exec_()

    def _build_command_actions(self):
        out = [
            {"id": "add_account",   "title": "Добавить аккаунт",
             "subtitle": "Form / wizard", "icon": "plus",
             "shortcut": "Ctrl+N", "tags": ["account", "add"]},
            {"id": "bulk_import",   "title": "Импорт списком",
             "subtitle": "email:password per line", "icon": "upload",
             "shortcut": "Ctrl+I", "tags": ["import", "bulk"]},
            {"id": "bulk_check",    "title": "Bulk-проверка логинов",
             "subtitle": "Параллельная проверка IMAP", "icon": "zap",
             "shortcut": "Ctrl+Shift+L", "tags": ["bulk", "check"]},
            {"id": "proxy_pool",    "title": "Прокси-пул",
             "subtitle": "Загрузка / тест / round-robin", "icon": "server",
             "shortcut": "Ctrl+P", "tags": ["proxy", "pool"]},
            {"id": "settings",      "title": "Настройки",
             "subtitle": "Concurrency, monitor, AI", "icon": "settings",
             "shortcut": "Ctrl+,", "tags": ["settings", "config"]},
            {"id": "refresh",       "title": "Обновить",
             "subtitle": "Перечитать папки и письма", "icon": "refresh",
             "shortcut": "F5", "tags": ["refresh", "reload"]},
            {"id": "view_unified",  "title": "Unified Inbox",
             "subtitle": "Объединить все ящики", "icon": "globe",
             "tags": ["unified", "inbox"]},
            {"id": "view_single",   "title": "Single Account view",
             "subtitle": "Один аккаунт за раз", "icon": "user",
             "tags": ["single", "view"]},
            {"id": "compose",       "title": "Compose",
             "subtitle": "Написать письмо", "icon": "edit",
             "tags": ["compose", "new"]},
            {"id": "monitor_on",    "title": "Включить мониторинг",
             "subtitle": "AI код-детектор + Telegram", "icon": "bot",
             "tags": ["monitor", "on"]},
            {"id": "monitor_off",   "title": "Выключить мониторинг",
             "subtitle": "Остановить все watchers", "icon": "pause",
             "tags": ["monitor", "off"]},
        ]
        for a in self.accounts:
            out.append({
                "id": f"open_account::{a['email']}",
                "title": a["email"],
                "subtitle": provider_label(a["email"]),
                "icon": "user",
                "tags": ["account", a["email"]],
            })
        return out

    def _handle_cmd(self, a):
        cmd = a.get("id", "")
        if cmd == "add_account":     self._add_account()
        elif cmd == "bulk_import":   self._bulk_import()
        elif cmd == "bulk_check":    self._bulk_check()
        elif cmd == "proxy_pool":    self._open_proxy_pool()
        elif cmd == "settings":      self._open_settings()
        elif cmd == "refresh":       self._refresh_current()
        elif cmd == "view_unified":  self._set_view_mode("unified")
        elif cmd == "view_single":   self._set_view_mode("single")
        elif cmd == "compose":       self._compose_new()
        elif cmd == "monitor_on":
            self.mon_panel.set_enabled_state(True)
            self._on_monitor_toggle(True)
        elif cmd == "monitor_off":
            self.mon_panel.set_enabled_state(False)
            self._on_monitor_toggle(False)
        elif cmd.startswith("open_account::"):
            email = cmd.split("::", 1)[1]
            self._select_account(email)

    # ── about / status ────────────────────────────────────

    def _about(self):
        QMessageBox.about(self, "IMAP Studio",
            f"<h3 style='color:{ACCENT};'>IMAP Studio v{APP_VERSION}</h3>"
            "<p>Multi-provider IMAP/SMTP клиент с прокси-пулом, многопоточностью, "
            "Unified Inbox и мониторингом писем с AI-детекцией кодов.</p>"
            "<p style='color:#888;'>Built with PyQt5. SOCKS via PySocks.</p>")

    def _set_status(self, txt, error=False):
        self.status_lbl.setStyleSheet(
            f"font-size: 11px; color: {RED if error else TEXT2};"
        )
        self.status_lbl.setText(txt)

    def closeEvent(self, e):
        try:
            self.monitor.stop_all()
        except Exception:
            pass
        e.accept()


# ──────────────────────────────────────────────────────────────────

def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setApplicationVersion(APP_VERSION)
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(BG))
    pal.setColor(QPalette.WindowText, QColor(TEXT))
    pal.setColor(QPalette.Base, QColor(CARD))
    pal.setColor(QPalette.AlternateBase, QColor(CARD2))
    pal.setColor(QPalette.Text, QColor(TEXT))
    pal.setColor(QPalette.Button, QColor(CARD))
    pal.setColor(QPalette.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.HighlightedText, QColor(BG))
    app.setPalette(pal)

    w = MainWindow()
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
