# -*- coding: utf-8 -*-
"""Dialog windows: Add-account, Compose, Bulk-import, Proxy Pool, Settings, Bulk Check."""

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QDialog, QFormLayout, QVBoxLayout, QHBoxLayout, QLineEdit, QLabel,
    QPushButton, QComboBox, QCheckBox, QSpinBox, QTextEdit, QFileDialog,
    QMessageBox, QGridLayout, QFrame, QWidget, QListWidget, QListWidgetItem,
    QTabWidget, QDoubleSpinBox, QProgressBar, QScrollArea, QToolButton,
    QSizePolicy, QPlainTextEdit, QHeaderView,
)

import providers
from proxy_net import parse_proxy, proxy_to_url, HAS_SOCKS
import proxy_net
import proxy_pool
import storage
import telegram_notify
from theme import (
    ACCENT, ACCENT2, ACCENT3, ACCENT_D, ACCENT_DD, ACCENT_ALT,
    BORDER, BORDER2, BORDER3, TEXT, TEXT2, TEXT3, RED, RED_D, GREEN, ORANGE,
    YELLOW, CARD, CARD2, CARD3, PANEL, PANEL2, BG,
)
from animations import fade_in, slide_in, shake, PulsingDot, Spinner, add_soft_shadow


# ──────────────────────────────────────────────────────────────────

class AddAccountDialog(QDialog):
    """
    Add a single account. Auto-fills IMAP/SMTP from domain. User can override.

    Returns (when accepted): dict ready to store.
    """

    def __init__(self, parent=None, edit_account=None):
        super().__init__(parent)
        self.setWindowTitle("Добавить аккаунт" if not edit_account else "Изменить аккаунт")
        self.setFixedWidth(540)
        self.edit_account = edit_account

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 22)
        layout.setSpacing(12)

        title = QLabel("Новый IMAP-аккаунт" if not edit_account else "Изменить аккаунт")
        title.setStyleSheet(f"font-size: 18px; font-weight: 700; color: {TEXT};")
        layout.addWidget(title)

        self.hint = QLabel("Email — пароль определит IMAP/SMTP автоматически")
        self.hint.setStyleSheet(f"font-size: 11px; color: {TEXT3};")
        layout.addWidget(self.hint)

        # Email + password
        form = QFormLayout()
        form.setSpacing(8)
        form.setContentsMargins(0, 8, 0, 0)

        self.email_input = QLineEdit()
        self.email_input.setPlaceholderText("you@example.com")
        self.email_input.setFixedHeight(36)
        self.email_input.textChanged.connect(self._on_email_changed)

        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.Password)
        self.password_input.setPlaceholderText("Пароль или App Password")
        self.password_input.setFixedHeight(36)

        self.show_pw = QCheckBox("Показать пароль")
        self.show_pw.toggled.connect(
            lambda c: self.password_input.setEchoMode(QLineEdit.Normal if c else QLineEdit.Password)
        )

        form.addRow(self._lbl("Email"), self.email_input)
        form.addRow(self._lbl("Пароль"), self.password_input)

        layout.addLayout(form)
        layout.addWidget(self.show_pw)

        # Provider note
        self.provider_lbl = QLabel("")
        self.provider_lbl.setStyleSheet(f"font-size: 11px; color: {ACCENT};")
        self.provider_lbl.setWordWrap(True)
        layout.addWidget(self.provider_lbl)

        # Advanced section toggle
        self.adv_btn = QPushButton("▸ Расширенные настройки (host, порт, прокси)")
        self.adv_btn.setObjectName("filter_btn")
        self.adv_btn.setCheckable(True)
        self.adv_btn.toggled.connect(self._toggle_adv)
        layout.addWidget(self.adv_btn)

        self.adv = QWidget()
        adv_l = QGridLayout(self.adv)
        adv_l.setContentsMargins(0, 4, 0, 4)
        adv_l.setSpacing(6)

        self.imap_host = QLineEdit()
        self.imap_port = QSpinBox(); self.imap_port.setRange(1, 65535); self.imap_port.setValue(993)
        self.smtp_host = QLineEdit()
        self.smtp_port = QSpinBox(); self.smtp_port.setRange(1, 65535); self.smtp_port.setValue(465)
        self.verify_ssl = QCheckBox("Проверять SSL-сертификат")
        self.verify_ssl.setChecked(True)

        self.proxy_input = QLineEdit()
        self.proxy_input.setPlaceholderText("socks5://user:pass@host:1080 — или пусто")

        adv_l.addWidget(self._lbl("IMAP host"), 0, 0); adv_l.addWidget(self.imap_host, 0, 1)
        adv_l.addWidget(self._lbl("port"),      0, 2); adv_l.addWidget(self.imap_port, 0, 3)
        adv_l.addWidget(self._lbl("SMTP host"), 1, 0); adv_l.addWidget(self.smtp_host, 1, 1)
        adv_l.addWidget(self._lbl("port"),      1, 2); adv_l.addWidget(self.smtp_port, 1, 3)
        adv_l.addWidget(self._lbl("Прокси"),    2, 0); adv_l.addWidget(self.proxy_input, 2, 1, 1, 3)
        adv_l.addWidget(self.verify_ssl,        3, 1, 1, 3)

        self.adv.hide()
        layout.addWidget(self.adv)

        # Status
        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet(f"font-size: 11px; color: {TEXT2};")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        # Buttons
        btns = QHBoxLayout()
        self.test_btn = QPushButton("Проверить подключение")
        self.test_btn.clicked.connect(self._on_test_login)
        self.ok_btn = QPushButton("Сохранить")
        self.ok_btn.setObjectName("accent_btn")
        self.ok_btn.clicked.connect(self._on_save)
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(self.reject)
        btns.addWidget(self.test_btn)
        btns.addStretch()
        btns.addWidget(cancel)
        btns.addWidget(self.ok_btn)
        layout.addLayout(btns)

        # If editing — prefill
        if edit_account:
            self.email_input.setText(edit_account.get("email", ""))
            self.email_input.setReadOnly(True)
            self.password_input.setText(edit_account.get("password", ""))
            self.imap_host.setText(edit_account.get("imap_host", ""))
            self.imap_port.setValue(int(edit_account.get("imap_port") or 993))
            self.smtp_host.setText(edit_account.get("smtp_host", ""))
            self.smtp_port.setValue(int(edit_account.get("smtp_port") or 465))
            self.verify_ssl.setChecked(bool(edit_account.get("verify_ssl", True)))
            proxy = edit_account.get("proxy")
            if proxy:
                self.proxy_input.setText(proxy_to_url(proxy))
            self.adv_btn.setChecked(True)
            self._toggle_adv(True)

    # ---- helpers ----

    def _lbl(self, text):
        lbl = QLabel(text)
        lbl.setStyleSheet(f"font-size: 11px; color: {TEXT3}; font-weight: 600;")
        return lbl

    def _on_email_changed(self, txt):
        info = providers.lookup(txt)
        if info:
            ih, ip, sh, sp, label, notes = info
            if ih:
                self.provider_lbl.setText(f"✓ {label}  →  IMAP {ih}:{ip}, SMTP {sh}:{sp}" +
                                          (f"\n· {notes}" if notes else ""))
                if not self.adv.isVisible():
                    self.imap_host.setText(ih)
                    self.imap_port.setValue(ip)
                    self.smtp_host.setText(sh)
                    self.smtp_port.setValue(sp)
            else:
                self.provider_lbl.setText(f"⚠ {label} — {notes or 'IMAP не поддерживается'}")
        else:
            self.provider_lbl.setText("? Неизвестный домен — заполни хост вручную (раздел «Расширенные настройки»)")
            self.imap_host.clear()
            self.smtp_host.clear()

    def _toggle_adv(self, on):
        self.adv.setVisible(on)
        self.adv_btn.setText(("▾" if on else "▸") + " Расширенные настройки (host, порт, прокси)")
        # Make sure IMAP/SMTP fields are populated when advanced opens
        if on and not self.imap_host.text():
            info = providers.lookup(self.email_input.text())
            if info and info[0]:
                self.imap_host.setText(info[0]); self.imap_port.setValue(info[1])
                self.smtp_host.setText(info[2]); self.smtp_port.setValue(info[3])

    # ---- "Test" button just builds a dict and shows it. The actual login
    #      test is fired by the main window after Save (so we don't need the
    #      QThread machinery duplicated in here).

    def _collect(self):
        email = self.email_input.text().strip()
        pw    = self.password_input.text()
        if not email or "@" not in email:
            return None, "Email пустой или без @"
        if not pw:
            return None, "Пароль пустой"

        ih = self.imap_host.text().strip()
        ip = self.imap_port.value()
        sh = self.smtp_host.text().strip()
        sp = self.smtp_port.value()
        if not ih or not sh:
            info = providers.lookup(email)
            if info and info[0]:
                ih = ih or info[0]; ip = ip or info[1]
                sh = sh or info[2]; sp = sp or info[3]
            else:
                return None, "IMAP/SMTP не определены — открой «Расширенные» и впиши вручную"

        proxy_str = self.proxy_input.text().strip()
        proxy = parse_proxy(proxy_str) if proxy_str else None
        if proxy_str and not proxy:
            return None, "Прокси-строка не распарсилась (нужен формат socks5://user:pass@host:1080)"
        if proxy and not HAS_SOCKS:
            return None, "PySocks не установлен — pip install PySocks"

        return {
            "email": email,
            "password": pw,
            "imap_host": ih, "imap_port": ip,
            "smtp_host": sh, "smtp_port": sp,
            "proxy": proxy,
            "verify_ssl": bool(self.verify_ssl.isChecked()),
            "label": providers.label_for(email),
        }, ""

    def _on_test_login(self):
        # The dialog itself doesn't fire IMAP — the main window will,
        # because of QThread ownership. We just validate input here.
        acc, err = self._collect()
        if err:
            self.status_lbl.setStyleSheet(f"font-size: 11px; color: {RED};")
            self.status_lbl.setText(err)
            return
        self.status_lbl.setStyleSheet(f"font-size: 11px; color: {ACCENT};")
        self.status_lbl.setText("Поля валидны. Нажми «Сохранить» — проверка логина выполнится после.")

    def _on_save(self):
        acc, err = self._collect()
        if err:
            self.status_lbl.setStyleSheet(f"font-size: 11px; color: {RED};")
            self.status_lbl.setText(err)
            return
        self._result = acc
        self.accept()

    def result_account(self):
        return getattr(self, "_result", None)


# ──────────────────────────────────────────────────────────────────

class ComposeDialog(QDialog):
    """Compose / Reply / Forward dialog.

    Call sites use keyword arguments:
        ComposeDialog(account=acc, parent=self)
        ComposeDialog(account=acc, parent=self, reply_to_mail=mail)
        ComposeDialog(account=acc, parent=self, forward_mail=mail)

    `account` is the sender dict (must contain "email"). `reply_to_mail` and
    `forward_mail` are parsed-mail dicts as produced by mailparse.parse_raw.
    """

    def __init__(self, account=None, parent=None, reply_to_mail=None,
                 forward_mail=None, to="", subject="", body=""):
        super().__init__(parent)

        # Account / sender info ------------------------------------------------
        if isinstance(account, dict):
            self._account = account
            from_email = account.get("email", "")
        elif isinstance(account, str):
            self._account = {"email": account}
            from_email = account
        else:
            self._account = {}
            from_email = ""

        # Pre-fill from reply / forward ---------------------------------------
        self._in_reply_to = ""
        self._references = ""
        if reply_to_mail:
            if not to:
                to = reply_to_mail.get("from_addr", "") or ""
            if not subject:
                orig_sub = reply_to_mail.get("subject", "") or ""
                subject = orig_sub if orig_sub.lower().startswith("re:") \
                    else f"Re: {orig_sub}"
            if not body:
                body = self._quote_block(reply_to_mail, prefix="reply")
            self._in_reply_to, self._references = self._extract_refs(reply_to_mail)
        elif forward_mail:
            if not subject:
                orig_sub = forward_mail.get("subject", "") or ""
                subject = orig_sub if orig_sub.lower().startswith("fwd:") \
                    else f"Fwd: {orig_sub}"
            if not body:
                body = self._quote_block(forward_mail, prefix="forward")

        title = "Новое письмо"
        if reply_to_mail:
            title = "Ответ"
        elif forward_mail:
            title = "Переслать"
        self.setWindowTitle(title)
        self.resize(720, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(8)

        head = QLabel(f"От: {from_email}" if from_email else "От: —")
        head.setStyleSheet(f"font-size: 12px; color: {TEXT3};")
        layout.addWidget(head)

        # To
        to_row = QHBoxLayout()
        lt = QLabel("Кому"); lt.setFixedWidth(60)
        lt.setStyleSheet(f"font-size: 12px; color: {TEXT3}; font-weight: 600;")
        self.to_input = QLineEdit(to)
        self.to_input.setPlaceholderText("recipient@example.com")
        to_row.addWidget(lt); to_row.addWidget(self.to_input)
        layout.addLayout(to_row)

        # CC
        cc_row = QHBoxLayout()
        lc = QLabel("Копия"); lc.setFixedWidth(60)
        lc.setStyleSheet(f"font-size: 12px; color: {TEXT3}; font-weight: 600;")
        self.cc_input = QLineEdit()
        cc_row.addWidget(lc); cc_row.addWidget(self.cc_input)
        layout.addLayout(cc_row)

        # Subject
        sub_row = QHBoxLayout()
        ls = QLabel("Тема"); ls.setFixedWidth(60)
        ls.setStyleSheet(f"font-size: 12px; color: {TEXT3}; font-weight: 600;")
        self.subject_input = QLineEdit(subject)
        sub_row.addWidget(ls); sub_row.addWidget(self.subject_input)
        layout.addLayout(sub_row)

        # Body
        self.body_input = QTextEdit(body)
        self.body_input.setPlaceholderText("Текст письма…")
        layout.addWidget(self.body_input, 1)

        # Buttons
        btns = QHBoxLayout()
        cancel = QPushButton("Отмена"); cancel.clicked.connect(self.reject)
        send = QPushButton("Отправить ▸"); send.setObjectName("accent_btn")
        send.clicked.connect(self._on_send)
        btns.addStretch()
        btns.addWidget(cancel)
        btns.addWidget(send)
        layout.addLayout(btns)

        # Place focus where the user is most likely to start typing.
        if reply_to_mail or forward_mail:
            if not to:
                self.to_input.setFocus()
            else:
                self.body_input.setFocus()
        else:
            self.to_input.setFocus()

    # ── helpers ──────────────────────────────────────────────────────────

    @staticmethod
    def _quote_block(mail, prefix="reply"):
        text = (mail.get("plain") or mail.get("text") or "").rstrip()
        if not text and mail.get("html"):
            try:
                from mailparse import html_to_text
                text = html_to_text(mail.get("html")).rstrip()
            except Exception:
                text = ""
        if prefix == "reply":
            who = mail.get("from_name") or mail.get("from_addr") or ""
            when = mail.get("date_pretty") or mail.get("date_iso") or ""
            header = f"\n\n{when} {who} писал(а):\n" if (who or when) else "\n\n"
            quoted = "\n".join(f"> {ln}" for ln in text.splitlines()) if text else ""
            return header + quoted
        # forward
        header = (
            "\n\n----- Пересланное сообщение -----\n"
            f"От:    {mail.get('from_name') or ''} <{mail.get('from_addr') or ''}>\n"
            f"Дата:  {mail.get('date_pretty') or mail.get('date_iso') or ''}\n"
            f"Тема:  {mail.get('subject') or ''}\n"
            f"Кому:  {mail.get('to_addr') or ''}\n\n"
        )
        return header + text

    @staticmethod
    def _extract_refs(mail):
        """Pull Message-ID / References from the raw email.Message if available."""
        msg = mail.get("_raw_msg") if isinstance(mail, dict) else None
        if msg is None:
            return ("", "")
        try:
            mid = (msg.get("Message-ID") or msg.get("Message-Id") or "").strip()
        except Exception:
            mid = ""
        try:
            refs = (msg.get("References") or "").strip()
        except Exception:
            refs = ""
        # The new References should chain: <old refs> <Message-ID>
        new_refs = (refs + " " + mid).strip() if mid else refs
        return (mid, new_refs)

    def _on_send(self):
        if not self.to_input.text().strip():
            QMessageBox.warning(self, "Пусто", "Введите адрес получателя.")
            return
        plain = self.body_input.toPlainText()
        self._result = {
            "to": self.to_input.text().strip(),
            "cc": self.cc_input.text().strip(),
            "bcc": "",
            "subject": self.subject_input.text().strip(),
            # SendWorker reads body_plain / body_html via these keys:
            "plain": plain,
            "html":  None,
            # Legacy keys some call sites still look at:
            "body": plain,
            "in_reply_to": self._in_reply_to,
            "references":  self._references,
        }
        self.accept()

    def result_message(self):
        """Return the message dict expected by `_send` in main.py."""
        return getattr(self, "_result", None)

    # Backwards-compat alias for any external caller still using the v2 name.
    def result_compose(self):
        return self.result_message()


# ──────────────────────────────────────────────────────────────────

class BulkImportDialog(QDialog):
    """
    Bulk import accounts from a text file.

    Format (one per line, '#' = comment):
        email:password
        email;password
        email:password:socks5://user:pass@host:port

    All accounts share the same auto-detected host map; user can edit them
    individually afterwards.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Импорт списка аккаунтов")
        self.resize(620, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(8)

        title = QLabel("Импорт твоих аккаунтов из списка")
        title.setStyleSheet(f"font-size: 16px; font-weight: 700; color: {TEXT};")
        layout.addWidget(title)

        hint = QLabel(
            "По одному в строке. Поддерживается:\n"
            "  email:password\n"
            "  email;password\n"
            "  email:password:socks5://user:pass@host:1080\n"
            "Только твои собственные ящики."
        )
        hint.setStyleSheet(f"font-size: 11px; color: {TEXT3};")
        layout.addWidget(hint)

        self.area = QTextEdit()
        self.area.setPlaceholderText("you@gmail.com:apppass\nyou@rambler.ru:secret")
        layout.addWidget(self.area, 1)

        # File picker
        row = QHBoxLayout()
        open_btn = QPushButton("📂 Открыть .txt"); open_btn.clicked.connect(self._open_file)
        row.addWidget(open_btn)
        row.addStretch()
        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet(f"font-size: 11px; color: {TEXT2};")
        row.addWidget(self.status_lbl)
        layout.addLayout(row)

        # Auto-validate + auto-load INBOX text (post-import)
        self.chk_auto_validate = QCheckBox(
            "После импорта: проверить логин и подгрузить INBOX (только текст)"
        )
        self.chk_auto_validate.setChecked(True)
        self.chk_auto_validate.setToolTip(
            "Сразу после добавления — фоновая проверка IMAP-подключения для\n"
            "каждого аккаунта и подтягивание заголовков INBOX. Письма "
            "открываются текстом, без HTML и картинок."
        )
        layout.addWidget(self.chk_auto_validate)

        # Buttons
        btns = QHBoxLayout()
        cancel = QPushButton("Отмена"); cancel.clicked.connect(self.reject)
        ok = QPushButton("Импортировать"); ok.setObjectName("accent_btn")
        ok.clicked.connect(self._on_ok)
        btns.addStretch()
        btns.addWidget(cancel); btns.addWidget(ok)
        layout.addLayout(btns)

    def auto_validate_enabled(self):
        return bool(getattr(self, "chk_auto_validate", None)
                    and self.chk_auto_validate.isChecked())

    def _open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open accounts file", "", "Text files (*.txt);;All files (*)"
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                self.area.setPlainText(f.read())
            self.status_lbl.setText(f"Загружен файл: {path}")
        except Exception as e:
            self.status_lbl.setStyleSheet(f"font-size: 11px; color: {RED};")
            self.status_lbl.setText(f"Не открылось: {e}")

    def _parse_line(self, line):
        line = line.strip()
        if not line or line.startswith("#"):
            return None
        # Split first by ":" but be careful with proxy URL having ":/"
        # Strategy: find email by "@", then password, optional proxy URL.
        if "@" not in line:
            return None

        sep = None
        for s in (":", ";"):
            if s in line:
                sep = s
                break
        if not sep:
            return None
        parts = line.split(sep, 2)
        if len(parts) < 2:
            return None
        email = parts[0].strip()
        pw    = parts[1].strip()
        proxy_str = parts[2].strip() if len(parts) >= 3 else ""
        if "@" not in email or not pw:
            return None
        return (email, pw, proxy_str)

    def _on_ok(self):
        from proxy_net import parse_proxy
        lines = self.area.toPlainText().splitlines()
        out = []
        skipped = 0
        for line in lines:
            parsed = self._parse_line(line)
            if not parsed:
                if line.strip():
                    skipped += 1
                continue
            email, pw, proxy_str = parsed
            info = providers.lookup(email)
            if not info or not info[0]:
                skipped += 1
                continue
            ih, ip, sh, sp, label, _notes = info
            proxy = parse_proxy(proxy_str) if proxy_str else None
            out.append({
                "email": email,
                "password": pw,
                "imap_host": ih, "imap_port": ip,
                "smtp_host": sh, "smtp_port": sp,
                "proxy": proxy,
                "verify_ssl": True,
                "label": label,
            })
        self._result = out
        if not out:
            self.status_lbl.setStyleSheet(f"font-size: 11px; color: {RED};")
            self.status_lbl.setText(f"Ни одной строки не разобрано (пропущено: {skipped}).")
            return
        self.status_lbl.setStyleSheet(f"font-size: 11px; color: {ACCENT};")
        self.status_lbl.setText(f"Готово: {len(out)} аккаунтов (пропущено: {skipped}).")
        self.accept()

    def result_accounts(self):
        return getattr(self, "_result", [])

# v2 dialogs (kept in a separate file for readability):
from dialogs_extra import (  # noqa: E402,F401
    ProxyPoolDialog, AddProxyDialog, BulkLoadProxiesDialog,
    SettingsDialog, BulkCheckDialog,
)
