# -*- coding: utf-8 -*-
"""Custom QWidget rows used in the lists (accounts, folders, mail cards)."""

from PyQt5.QtCore import (
    Qt, QSize, pyqtSignal, QPropertyAnimation, QEasingCurve, QPoint,
    QAbstractAnimation, QTimer, pyqtProperty,
)
from PyQt5.QtGui import (
    QPainter, QColor, QPen, QBrush, QLinearGradient, QFontMetrics,
)
from PyQt5.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QSizePolicy,
    QGraphicsDropShadowEffect, QCheckBox, QFrame, QToolButton,
)

import icons
from theme import (
    BG, BG2, PANEL, PANEL2, CARD, CARD2, CARD3, HOVER, BORDER, BORDER2, BORDER3,
    ACCENT, ACCENT2, ACCENT3, ACCENT_D, ACCENT_DD, ACCENT_ALT, ACCENT_ALT_D,
    ACCENT_ORANGE, ACCENT_PINK, ACCENT_BLUE,
    TEXT, TEXT2, TEXT3, TEXT_DARK,
    RED, RED_D, GREEN, GREEN_D, ORANGE, YELLOW, GRAY,
    GRAD_ACCENT, GRAD_ACCENT_ALT,
)
from animations import PulsingDot, count_up_label, fade_in


# ──────────────────────────────────────────────────────────────────
# Provider group header (collapsible domain section)
# ──────────────────────────────────────────────────────────────────

class ProviderGroupHeader(QWidget):
    """A header row for grouped account list (e.g. 'GMAIL · 4')."""
    toggled = pyqtSignal(bool)  # emits expanded state

    def __init__(self, label, count=0, color=None, expanded=True):
        super().__init__()
        self._expanded = expanded
        self._color = color or ACCENT
        self.setFixedHeight(28)
        self.setCursor(Qt.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 4, 14, 4)
        layout.setSpacing(8)

        self.caret = QLabel("▾" if expanded else "▸")
        self.caret.setFixedWidth(10)
        self.caret.setStyleSheet(f"color: {self._color}; font-size: 10px;")

        self.lbl = QLabel(label.upper())
        self.lbl.setStyleSheet(
            f"font-size: 10px; letter-spacing: 2px; font-weight: 800; "
            f"color: {self._color};"
        )

        self.cnt = QLabel(str(count))
        self.cnt.setStyleSheet(
            f"font-size: 9px; color: {TEXT3}; "
            f"background: {CARD}; padding: 2px 7px; border-radius: 8px;"
        )

        layout.addWidget(self.caret)
        layout.addWidget(self.lbl)
        layout.addStretch()
        layout.addWidget(self.cnt)

    def set_count(self, n):
        self.cnt.setText(str(n))

    def set_expanded(self, expanded):
        if expanded == self._expanded:
            return
        self._expanded = expanded
        self.caret.setText("▾" if expanded else "▸")

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._expanded = not self._expanded
            self.caret.setText("▾" if self._expanded else "▸")
            self.toggled.emit(self._expanded)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # subtle accent line under header
        c = QColor(self._color); c.setAlpha(40)
        p.setPen(QPen(c, 1))
        p.drawLine(12, self.height() - 1, self.width() - 14, self.height() - 1)
        super().paintEvent(e)


# ──────────────────────────────────────────────────────────────────
# Account row (sidebar item)
# ──────────────────────────────────────────────────────────────────

class AccountRow(QWidget):
    """Sidebar item: avatar circle + email label + status dot + delete."""
    clicked = pyqtSignal()
    delete_clicked = pyqtSignal()
    edit_clicked = pyqtSignal()
    check_clicked = pyqtSignal()

    def __init__(self, email_addr, provider_label, is_active=False,
                 status="unknown", unread=0, proxy_label=""):
        super().__init__()
        self.email_addr = email_addr
        self.is_active = is_active
        self.status = status   # 'ok' / 'err' / 'unknown' / 'busy'
        self._hovered = False
        self._unread = unread
        self.setFixedHeight(54)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 7, 8, 7)
        layout.setSpacing(10)

        initial = email_addr[0].upper() if email_addr else "?"
        avatar_bg = ACCENT_D if is_active else CARD
        avatar_bd = ACCENT if is_active else BORDER2
        text_color = ACCENT if is_active else TEXT2

        self.avatar = QLabel(initial)
        self.avatar.setFixedSize(34, 34)
        self.avatar.setAlignment(Qt.AlignCenter)
        # 1px border (was 1.5px) — softer in the sidebar.
        self.avatar.setStyleSheet(f"""
            background: {avatar_bg};
            color: {text_color};
            border: 1px solid {avatar_bd};
            border-radius: 17px;
            font-size: 13px;
            font-weight: 800;
        """)

        local = email_addr.split("@", 1)[0] if "@" in email_addr else email_addr
        dom = email_addr.split("@", 1)[1] if "@" in email_addr else ""
        local_disp = local[:20] + ("…" if len(local) > 20 else "")

        self.lbl_top = QLabel(local_disp)
        self.lbl_top.setStyleSheet(
            f"font-size: 12px; color: {TEXT if is_active else TEXT2}; "
            f"font-weight: {'700' if is_active else '600'};"
        )
        sub_bits = []
        if dom:
            sub_bits.append(f"@{dom}")
        if proxy_label:
            sub_bits.append(f"🛰 {proxy_label}")
        self.lbl_sub = QLabel("  ·  ".join(sub_bits) if sub_bits else provider_label)
        self.lbl_sub.setStyleSheet(f"font-size: 10px; color: {TEXT3};")

        text_box = QVBoxLayout()
        text_box.setContentsMargins(0, 0, 0, 0)
        text_box.setSpacing(1)
        text_box.addWidget(self.lbl_top)
        text_box.addWidget(self.lbl_sub)

        # status dot (animated when busy)
        self.dot = PulsingDot(color=self._status_color(), size=9,
                              pulsing=(status == "busy"))

        self.unread_lbl = QLabel(str(unread) if unread > 0 else "")
        self.unread_lbl.setFixedHeight(20)
        self.unread_lbl.setAlignment(Qt.AlignCenter)
        self.unread_lbl.setMinimumWidth(22)
        if unread > 0:
            self.unread_lbl.setStyleSheet(f"""
                background: {ACCENT_ALT};
                color: white;
                border-radius: 10px;
                padding: 0 7px;
                font-size: 10px;
                font-weight: 800;
            """)

        # action buttons (shown on hover) — clear SVG icons + Russian tooltips
        self.actions = QWidget()
        ah = QHBoxLayout(self.actions)
        ah.setContentsMargins(0, 0, 0, 0)
        ah.setSpacing(2)

        self.chk_btn = self._icon_btn("check", "Проверить подключение")
        self.edit_btn = self._icon_btn("edit",  "Редактировать аккаунт")
        self.del_btn  = self._icon_btn("x",     "Удалить аккаунт",
                                       danger=True)
        self.chk_btn.clicked.connect(lambda: self.check_clicked.emit())
        self.edit_btn.clicked.connect(lambda: self.edit_clicked.emit())
        self.del_btn.clicked.connect(lambda: self.delete_clicked.emit())
        ah.addWidget(self.chk_btn)
        ah.addWidget(self.edit_btn)
        ah.addWidget(self.del_btn)
        self.actions.hide()

        layout.addWidget(self.avatar)
        layout.addLayout(text_box, 1)
        layout.addWidget(self.dot)
        if unread > 0:
            layout.addWidget(self.unread_lbl)
        layout.addWidget(self.actions)

        self.setCursor(Qt.PointingHandCursor)

    def _icon_btn(self, icon_name, tip, danger=False):
        """Compact hover-action button using a project SVG icon.

        Replaces the old emoji-glyph buttons ("⚡", "✎") which were
        ambiguous about what they did.
        """
        b = QToolButton()
        b.setFixedSize(24, 24)
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        b.setIcon(icons.icon(icon_name, TEXT2, 14))
        b.setIconSize(QSize(14, 14))
        hov_color = RED if danger else ACCENT
        hov_bg = RED_D if danger else ACCENT_DD
        b.setStyleSheet(f"""
            QToolButton {{
                background: transparent;
                border: 1px solid transparent;
                border-radius: 12px;
                padding: 0;
            }}
            QToolButton:hover {{
                background: {hov_bg};
                border-color: {hov_color};
            }}
        """)
        return b

    # Backwards-compat: callers that still reference _mini_btn elsewhere.
    _mini_btn = _icon_btn

    def _status_color(self):
        return {
            "ok": GREEN, "err": RED, "busy": YELLOW, "checking": ORANGE,
            "unknown": TEXT3,
        }.get(self.status, TEXT3)

    def set_status(self, status):
        self.status = status
        self.dot.setColor(self._status_color())
        self.dot.setPulsing(status in ("busy", "checking"))

    def set_unread(self, n):
        prev = self._unread
        self._unread = n
        if n <= 0:
            self.unread_lbl.setText("")
            self.unread_lbl.hide()
            return
        self.unread_lbl.show()
        self.unread_lbl.setStyleSheet(f"""
            background: {ACCENT_ALT};
            color: white;
            border-radius: 10px;
            padding: 0 7px;
            font-size: 10px;
            font-weight: 800;
        """)
        count_up_label(self.unread_lbl, max(0, prev), n, duration=350)

    def enterEvent(self, e):
        self._hovered = True
        self.actions.show()
        self.update()

    def leaveEvent(self, e):
        self._hovered = False
        self.actions.hide()
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            # ignore clicks on action buttons themselves
            child = self.childAt(e.pos())
            if child and isinstance(child, QPushButton):
                return
            self.clicked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(6, 4, -6, -4)
        if self.is_active:
            # gradient background card with accent edge
            grad = QLinearGradient(0, 0, r.width(), 0)
            grad.setColorAt(0, QColor(ACCENT_DD))
            grad.setColorAt(1, QColor(CARD2))
            p.setBrush(QBrush(grad))
            p.setPen(QPen(QColor(ACCENT_D), 1))
            p.drawRoundedRect(r, 10, 10)
            # accent stripe
            p.setBrush(QBrush(QColor(ACCENT)))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r.x() + 0, r.y() + 6, 3, r.height() - 12, 2, 2)
        elif self._hovered:
            p.setBrush(QBrush(QColor(CARD)))
            p.setPen(QPen(QColor(BORDER2), 1))
            p.drawRoundedRect(r, 10, 10)
        super().paintEvent(e)


# ──────────────────────────────────────────────────────────────────
# Folder row
# ──────────────────────────────────────────────────────────────────

class FolderRow(QWidget):
    """Folder pill: name + count."""
    clicked = pyqtSignal(str)

    def __init__(self, name, display_name=None, icon=None, count=0,
                 is_active=False):
        super().__init__()
        self.name = name
        self.is_active = is_active
        self._hovered = False
        self.setFixedHeight(32)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 4, 16, 4)
        layout.setSpacing(10)

        self.ic = QLabel(icon or "▸")
        self.ic.setFixedWidth(14)
        self.ic.setStyleSheet(f"""
            font-size: 13px;
            color: {ACCENT if is_active else TEXT3};
        """)

        self.lbl = QLabel(display_name or name)
        self.lbl.setStyleSheet(f"""
            font-size: 12px;
            color: {TEXT if is_active else TEXT2};
            font-weight: {'700' if is_active else '500'};
        """)

        self.cnt = QLabel(str(count) if count > 0 else "")
        self.cnt.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        if count > 0:
            self.cnt.setStyleSheet(f"""
                font-size: 10px;
                color: {ACCENT if is_active else TEXT3};
                background: {ACCENT_DD if is_active else 'transparent'};
                padding: 1px 7px;
                border-radius: 8px;
                font-weight: 700;
            """)

        layout.addWidget(self.ic)
        layout.addWidget(self.lbl, 1)
        layout.addWidget(self.cnt)
        self.setCursor(Qt.PointingHandCursor)

    def enterEvent(self, e):
        self._hovered = True
        self.update()

    def leaveEvent(self, e):
        self._hovered = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.name)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(10, 2, -10, -2)
        if self.is_active:
            p.setBrush(QBrush(QColor(ACCENT_DD)))
            p.setPen(QPen(QColor(ACCENT_D), 1))
            p.drawRoundedRect(r, 8, 8)
        elif self._hovered:
            p.setBrush(QBrush(QColor(CARD)))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, 8, 8)
        super().paintEvent(e)


# ──────────────────────────────────────────────────────────────────
# Mail card (item in the email list)
# ──────────────────────────────────────────────────────────────────

class MailCard(QWidget):
    """Compact email card in the list (left of full view)."""
    clicked = pyqtSignal()
    checked_changed = pyqtSignal(bool)
    sender_clicked = pyqtSignal(str)

    def __init__(self, mail, show_account=False, show_check=True):
        super().__init__()
        self.mail = mail
        self.setMinimumHeight(80)
        self._hovered = False
        self._checked = False
        self._show_check = show_check

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(10)

        # checkbox (left side, shown on hover)
        self.chk = QCheckBox()
        self.chk.setFixedWidth(20)
        self.chk.toggled.connect(self._on_chk)
        self.chk.setVisible(False)

        # unread bar
        self.bar = QWidget()
        self.bar.setFixedWidth(3)
        if mail.get("unread"):
            self.bar.setStyleSheet(f"background: {ACCENT}; border-radius: 1px;")
        else:
            self.bar.setStyleSheet("background: transparent;")

        # sender + subject + preview
        from_disp = mail.get("from_name") or mail.get("from_addr") or "(no sender)"
        from_disp = self._trim(from_disp, 36)
        subj = self._trim(mail.get("subject") or "(без темы)", 80)
        prev = self._trim(mail.get("preview") or "", 90)

        weight = "800" if mail.get("unread") else "500"

        from_text = from_disp
        if show_account and mail.get("account"):
            from_text = f"{from_disp}   ·   {mail['account']}"

        self.lbl_from = QLabel(from_text)
        self.lbl_from.setStyleSheet(
            f"font-size: 12px; color: {TEXT if mail.get('unread') else TEXT2}; "
            f"font-weight: {weight};"
        )
        self.lbl_subj = QLabel(subj)
        self.lbl_subj.setStyleSheet(
            f"font-size: 13px; color: {TEXT}; font-weight: {weight};"
        )
        self.lbl_prev = QLabel(prev)
        self.lbl_prev.setStyleSheet(f"font-size: 11px; color: {TEXT3};")

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(3)
        col.addWidget(self.lbl_from)
        col.addWidget(self.lbl_subj)
        col.addWidget(self.lbl_prev)

        # right: date + chips
        self.lbl_date = QLabel(mail.get("date_pretty") or "")
        self.lbl_date.setStyleSheet(f"font-size: 10px; color: {TEXT3};")
        self.lbl_date.setAlignment(Qt.AlignRight | Qt.AlignTop)

        chips = QHBoxLayout()
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(4)
        chips.addStretch()
        if mail.get("attachments"):
            att = QLabel("📎")
            att.setStyleSheet(f"font-size: 12px; color: {TEXT2};")
            chips.addWidget(att)
        if mail.get("flagged"):
            f = QLabel("⚑")
            f.setStyleSheet(f"font-size: 12px; color: {YELLOW};")
            chips.addWidget(f)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(4)
        right.addWidget(self.lbl_date)
        right.addLayout(chips)
        right.addStretch()

        if show_check:
            layout.addWidget(self.chk)
        layout.addWidget(self.bar)
        layout.addLayout(col, 1)
        layout.addLayout(right)

        self.setCursor(Qt.PointingHandCursor)

    def _on_chk(self, on):
        self._checked = on
        self.checked_changed.emit(on)
        self.update()

    def set_checked(self, on):
        if self.chk.isChecked() != on:
            self.chk.blockSignals(True)
            self.chk.setChecked(on)
            self.chk.blockSignals(False)
            self._checked = on
            self.update()

    def is_checked(self):
        return self._checked

    def _trim(self, s, n):
        if not s:
            return ""
        return s if len(s) <= n else s[:n - 1] + "…"

    def enterEvent(self, e):
        self._hovered = True
        if self._show_check:
            self.chk.setVisible(True)
        self.update()

    def leaveEvent(self, e):
        self._hovered = False
        if self._show_check and not self._checked:
            self.chk.setVisible(False)
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        child = self.childAt(e.pos())
        if isinstance(child, QCheckBox):
            return
        # Shift-click / Alt-click on the from line filters by sender.
        if child is self.lbl_from and (
            e.modifiers() & (Qt.AltModifier | Qt.ShiftModifier)
        ):
            addr = (self.mail.get("from_addr")
                    or self.mail.get("from_name") or "").strip()
            if addr:
                self.sender_clicked.emit(addr)
                return
        self.clicked.emit()

    def contextMenuEvent(self, e):
        from PyQt5.QtWidgets import QMenu, QAction
        m = QMenu(self)
        addr = (self.mail.get("from_addr")
                or self.mail.get("from_name") or "").strip()
        if addr:
            a = QAction(f"Только от: {addr[:36]}", m)
            a.triggered.connect(lambda: self.sender_clicked.emit(addr))
            m.addAction(a)
        a2 = QAction("Открыть", m)
        a2.triggered.connect(lambda: self.clicked.emit())
        m.addAction(a2)
        m.exec_(e.globalPos())

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(6, 4, -6, -4)
        if self._checked:
            p.setBrush(QBrush(QColor(ACCENT_DD)))
            p.setPen(QPen(QColor(ACCENT_D), 1))
            p.drawRoundedRect(r, 8, 8)
        elif self._hovered:
            p.setBrush(QBrush(QColor(CARD)))
            p.setPen(QPen(QColor(BORDER2), 1))
            p.drawRoundedRect(r, 8, 8)
        # bottom hairline
        p.setPen(QPen(QColor(BORDER), 1))
        p.drawLine(14, self.height() - 1, self.width() - 14, self.height() - 1)
        super().paintEvent(e)


# ──────────────────────────────────────────────────────────────────
# Stat card (small KPI tile)
# ──────────────────────────────────────────────────────────────────

class StatCard(QWidget):
    def __init__(self, title, value=0, color=None, icon=""):
        super().__init__()
        color = color or ACCENT
        self.setFixedHeight(64)
        self.setMinimumWidth(140)

        h = QHBoxLayout(self)
        h.setContentsMargins(14, 10, 14, 10)
        h.setSpacing(10)

        self.icon_lbl = QLabel(icon)
        self.icon_lbl.setFixedSize(30, 30)
        self.icon_lbl.setAlignment(Qt.AlignCenter)
        self.icon_lbl.setStyleSheet(f"""
            background: {ACCENT_DD};
            color: {color};
            border-radius: 15px;
            font-size: 16px;
        """)

        col = QVBoxLayout()
        col.setSpacing(0)
        self.value_lbl = QLabel(str(value))
        self.value_lbl.setStyleSheet(
            f"font-size: 18px; color: {TEXT}; font-weight: 800;"
        )
        self.title_lbl = QLabel(title.upper())
        self.title_lbl.setStyleSheet(
            f"font-size: 9px; letter-spacing: 2px; color: {TEXT3}; font-weight: 700;"
        )
        col.addWidget(self.value_lbl)
        col.addWidget(self.title_lbl)

        h.addWidget(self.icon_lbl)
        h.addLayout(col, 1)

        self._color = color

    def set_value(self, n, animated=True):
        try:
            cur = int(self.value_lbl.text())
        except Exception:
            cur = 0
        if animated:
            count_up_label(self.value_lbl, cur, int(n), duration=400)
        else:
            self.value_lbl.setText(str(n))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(0, 0, -1, -1)
        p.setBrush(QBrush(QColor(CARD)))
        p.setPen(QPen(QColor(BORDER2), 1))
        p.drawRoundedRect(r, 10, 10)
        # accent stripe on left
        p.setBrush(QBrush(QColor(self._color)))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(r.x() + 0, r.y() + 8, 3, r.height() - 16, 2, 2)
        super().paintEvent(e)


# ──────────────────────────────────────────────────────────────────
# Proxy chip row
# ──────────────────────────────────────────────────────────────────

class ProxyChip(QWidget):
    """A small inline chip showing a proxy and its status."""

    def __init__(self, label, status="unknown", ip=""):
        super().__init__()
        self.setFixedHeight(26)
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 2, 10, 2)
        h.setSpacing(6)
        color = {
            "ok": GREEN, "err": RED, "busy": YELLOW, "unknown": TEXT3,
        }.get(status, TEXT3)
        self.dot = PulsingDot(color=color, size=8, pulsing=(status == "busy"))
        h.addWidget(self.dot)
        self.lbl = QLabel(label)
        self.lbl.setStyleSheet(f"font-size: 11px; color: {TEXT}; font-weight: 600;")
        h.addWidget(self.lbl)
        if ip:
            ip_lbl = QLabel(ip)
            ip_lbl.setStyleSheet(f"font-size: 10px; color: {TEXT3};")
            h.addWidget(ip_lbl)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(0, 0, -1, -1)
        p.setBrush(QBrush(QColor(CARD)))
        p.setPen(QPen(QColor(BORDER2), 1))
        p.drawRoundedRect(r, 12, 12)
        super().paintEvent(e)
