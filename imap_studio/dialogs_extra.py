# -*- coding: utf-8 -*-
"""Additional v2 dialogs: ProxyPool, Settings, BulkCheck.

Kept in a separate module so the original `dialogs.py` stays readable.
`dialogs.py` re-exports everything from here so callers can keep using
`from dialogs import ProxyPoolDialog, SettingsDialog, BulkCheckDialog`.
"""

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QDialog, QFormLayout, QVBoxLayout, QHBoxLayout, QLineEdit, QLabel,
    QPushButton, QComboBox, QCheckBox, QSpinBox, QFileDialog, QMessageBox,
    QWidget, QListWidget, QListWidgetItem, QTabWidget, QDoubleSpinBox,
    QProgressBar, QPlainTextEdit,
)

import proxy_net
import proxy_pool
import storage
import telegram_notify
from theme import (
    ACCENT, ACCENT_D, ACCENT_DD, BORDER, BORDER2, TEXT, TEXT2, TEXT3,
    RED, RED_D, GREEN, YELLOW, CARD, PANEL,
)
from animations import PulsingDot


# ──────────────────────────────────────────────────────────────────
# Proxy Pool dialog
# ──────────────────────────────────────────────────────────────────

class _ProxyRow(QWidget):
    """One row inside the ProxyPoolDialog list."""

    def __init__(self, entry):
        super().__init__()
        self.entry = entry
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 7, 10, 7)
        h.setSpacing(10)

        if entry.get("last_ok"):
            status = "ok"
        elif entry.get("last_check"):
            status = "err"
        else:
            status = "unknown"
        dot_color = {"ok": GREEN, "err": RED, "unknown": TEXT3}.get(status, TEXT3)
        self.dot = PulsingDot(color=dot_color, size=9, pulsing=False)
        h.addWidget(self.dot)

        col = QVBoxLayout()
        col.setSpacing(2)
        kind = (entry.get("kind") or "socks5").upper()
        host = entry.get("host", "?")
        port = entry.get("port", "?")
        line1 = QLabel(f"<b style='color:{ACCENT};'>{kind}</b>  &middot;  {host}:{port}")
        line1.setStyleSheet(f"color: {TEXT}; font-size: 12px;")
        col.addWidget(line1)

        bits = []
        if entry.get("user"):
            bits.append(f"\U0001F464 {entry['user']}")
        if entry.get("tag"):
            bits.append(f"\U0001F3F7 {entry['tag']}")
        if entry.get("last_ip"):
            bits.append(f"\U0001F310 {entry['last_ip']}")
        # GeoIP from last test
        geo_bits = []
        if entry.get("last_country"):
            geo_bits.append(entry["last_country"])
        if entry.get("last_region"):
            geo_bits.append(entry["last_region"])
        if entry.get("last_city"):
            geo_bits.append(entry["last_city"])
        if geo_bits:
            bits.append("\U0001F4CD " + ", ".join(geo_bits))
        if entry.get("last_lat"):
            bits.append(f"\u23F1 {int(entry['last_lat'])}ms")
        if entry.get("last_check"):
            bits.append(f"\u00B7 {entry['last_check']}")
        text = "  ".join(bits)
        if not text and entry.get("last_error"):
            text = "\u26A0  " + entry["last_error"][:80]
        elif not text:
            text = "\u2026 не проверялся"
        line2 = QLabel(text)
        line2.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        line2.setWordWrap(True)
        col.addWidget(line2)
        h.addLayout(col, 1)

        self.test_btn = QPushButton("проверить")
        self.test_btn.setObjectName("filter_btn")
        self.test_btn.setCursor(Qt.PointingHandCursor)
        h.addWidget(self.test_btn)

        self.del_btn = QPushButton("\u2715")
        self.del_btn.setObjectName("filter_btn")
        self.del_btn.setFixedSize(28, 26)
        self.del_btn.setCursor(Qt.PointingHandCursor)
        h.addWidget(self.del_btn)

    def update_status(self, ok):
        self.dot.setColor(QColor(GREEN if ok else RED))


class ProxyPoolDialog(QDialog):
    """Manage proxy pool: add / edit / remove / bulk-load / test / round-robin."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Прокси-пул")
        self.resize(820, 580)

        self.pool = proxy_pool.load_pool()

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(10)

        title = QLabel("Прокси-пул")
        title.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {TEXT};")
        v.addWidget(title)
        sub = QLabel(
            "Управляй прокси отдельно от аккаунтов. Бесплатные тесты IP+пинг. "
            "Можно загружать пачками из текста."
        )
        sub.setStyleSheet(f"font-size: 11px; color: {TEXT3};")
        sub.setWordWrap(True)
        v.addWidget(sub)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.btn_add = QPushButton("+  Добавить прокси")
        self.btn_add.setObjectName("accent_btn")
        self.btn_paste = QPushButton("\u21EA  Импорт из текста")
        self.btn_test_all = QPushButton("\u26A1  Проверить все")
        self.btn_clear = QPushButton("Очистить пул")
        self.btn_clear.setObjectName("danger_btn")
        tools.addWidget(self.btn_add)
        tools.addWidget(self.btn_paste)
        tools.addWidget(self.btn_test_all)
        tools.addStretch()
        tools.addWidget(self.btn_clear)
        v.addLayout(tools)

        self.btn_add.clicked.connect(self._on_add)
        self.btn_paste.clicked.connect(self._on_bulk)
        self.btn_test_all.clicked.connect(self._on_test_all)
        self.btn_clear.clicked.connect(self._on_clear)

        self.stat_lbl = QLabel("")
        self.stat_lbl.setStyleSheet(f"font-size: 11px; color: {TEXT2};")
        v.addWidget(self.stat_lbl)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        v.addWidget(self.progress)

        self.list = QListWidget()
        self.list.setStyleSheet(
            f"background: {PANEL}; border: 1px solid {BORDER}; border-radius: 8px;"
        )
        v.addWidget(self.list, 1)

        bottom = QHBoxLayout()
        self.btn_assign = QPushButton("\u21C6  Распределить по аккаунтам (round-robin)")
        self.btn_assign.setObjectName("alt_btn")
        bottom.addWidget(self.btn_assign)
        bottom.addStretch()
        self.btn_close = QPushButton("Закрыть")
        self.btn_close.clicked.connect(self.accept)
        bottom.addWidget(self.btn_close)
        v.addLayout(bottom)

        self.btn_assign.clicked.connect(self._on_assign_clicked)
        self._assign_requested = False

        self._refresh()
        self._test_worker = None
        self._single = None

    def _refresh(self):
        self.list.clear()
        for entry in self.pool:
            row = _ProxyRow(entry)
            row.test_btn.clicked.connect(lambda _, e=entry: self._test_one(e))
            row.del_btn.clicked.connect(lambda _, e=entry: self._remove(e))
            item = QListWidgetItem()
            item.setSizeHint(row.sizeHint())
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
        ok = sum(1 for e in self.pool if e.get("last_ok"))
        bad = sum(1 for e in self.pool if e.get("last_check") and not e.get("last_ok"))
        un = len(self.pool) - ok - bad
        self.stat_lbl.setText(
            f"всего: {len(self.pool)}   \u00B7   \u2713 живые: {ok}   "
            f"\u00B7   \u2717 битые: {bad}   \u00B7   ? не проверены: {un}"
        )

    def _save(self):
        proxy_pool.save_pool(self.pool)

    def _on_add(self):
        dlg = AddProxyDialog(self)
        if dlg.exec_() == QDialog.Accepted:
            entry = dlg.result_entry()
            if entry:
                self.pool.append(entry)
                self._save()
                self._refresh()

    def _on_bulk(self):
        dlg = BulkLoadProxiesDialog(self)
        if dlg.exec_() == QDialog.Accepted:
            text = dlg.text()
            added, skipped_existing, bad = proxy_pool.import_text(
                self.pool, text, tag="custom"
            )
            self._save()
            self._refresh()
            QMessageBox.information(
                self,
                "Импорт прокси",
                f"Добавлено: {added}\nУже было: {skipped_existing}\n"
                f"Не распознано строк: {len(bad)}",
            )

    def _on_clear(self):
        if not self.pool:
            return
        ans = QMessageBox.question(
            self, "Очистить пул?",
            f"Удалить все {len(self.pool)} прокси из пула?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        for e in list(self.pool):
            storage.delete_proxy_password(e["id"])
        self.pool = []
        self._save()
        self._refresh()

    def _remove(self, entry):
        proxy_pool.remove(self.pool, entry["id"])
        self._save()
        self._refresh()

    def _test_one(self, entry):
        from workers import ProxyTestWorker
        cfg = proxy_pool.to_cfg(entry)
        self._single = ProxyTestWorker(cfg, timeout=8)

        def _ok(res):
            proxy_pool.stamp_result(entry, res)
            self._save()
            self._refresh()

        def _err(msg):
            proxy_pool.stamp_result(
                entry,
                {"ok": False, "ip": "", "latency_ms": 0, "error": msg},
            )
            self._save()
            self._refresh()

        self._single.ok.connect(_ok)
        self._single.err.connect(_err)
        self._single.start()

    def _on_test_all(self):
        if not self.pool:
            return
        from workers import ProxyPoolTestWorker
        self.progress.setVisible(True)
        self.progress.setRange(0, len(self.pool))
        self.progress.setValue(0)
        self._test_worker = ProxyPoolTestWorker(
            self.pool, concurrency=8, timeout=8
        )
        self._done_count = 0

        def _on_one(pid, res):
            for e in self.pool:
                if e["id"] == pid:
                    proxy_pool.stamp_result(e, res)
                    break
            self._done_count += 1
            self.progress.setValue(self._done_count)

        def _on_done(summary):
            self._save()
            self.progress.setVisible(False)
            self._refresh()
            QMessageBox.information(
                self,
                "Проверка прокси",
                f"Готово.\nВсего: {summary['total']}\n"
                f"Живые: {summary['ok']}\nБитые: {summary['err']}",
            )

        self._test_worker.progress.connect(_on_one)
        self._test_worker.done.connect(_on_done)
        self._test_worker.start()

    def _on_assign_clicked(self):
        self._assign_requested = True
        self.accept()

    def assign_requested(self):
        return self._assign_requested


class AddProxyDialog(QDialog):
    """Add a single proxy to the pool (manual)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Добавить прокси")
        self.setFixedWidth(480)

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(10)

        title = QLabel("Новый прокси")
        title.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {TEXT};")
        v.addWidget(title)

        form = QFormLayout()
        form.setSpacing(8)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Hadiach UA #1 (необязательно)")
        self.kind = QComboBox()
        self.kind.addItems(["socks5", "socks4", "http", "https"])
        self.host = QLineEdit()
        self.host.setPlaceholderText("1.2.3.4 или host.com")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(1080)
        self.user = QLineEdit()
        self.user.setPlaceholderText("логин (необязательно)")
        self.pwd = QLineEdit()
        self.pwd.setEchoMode(QLineEdit.Password)
        self.pwd.setPlaceholderText("пароль (необязательно)")
        self.tag = QComboBox()
        self.tag.addItems(["custom", "residential", "dc", "mobile"])

        form.addRow("Имя", self.name)
        form.addRow("Тип", self.kind)
        form.addRow("Хост", self.host)
        form.addRow("Порт", self.port)
        form.addRow("User", self.user)
        form.addRow("Pass", self.pwd)
        form.addRow("Тэг", self.tag)
        v.addLayout(form)

        hint = QLabel(
            "Можно вставить готовую строку — она распарсится автоматически."
        )
        hint.setStyleSheet(f"color: {TEXT3}; font-size: 10px;")
        v.addWidget(hint)

        self.host.textChanged.connect(self._try_autoparse)

        btns = QHBoxLayout()
        c = QPushButton("Отмена")
        c.clicked.connect(self.reject)
        ok = QPushButton("Сохранить")
        ok.setObjectName("accent_btn")
        ok.clicked.connect(self._on_ok)
        btns.addStretch()
        btns.addWidget(c)
        btns.addWidget(ok)
        v.addLayout(btns)

    def _try_autoparse(self, txt):
        if not txt or ("://" not in txt and ":" not in txt):
            return
        cfg = proxy_net.parse_proxy(txt)
        if cfg and cfg.get("host"):
            self.host.blockSignals(True)
            self.host.setText(cfg["host"])
            self.host.blockSignals(False)
            self.port.setValue(int(cfg.get("port") or 1080))
            self.kind.setCurrentText(cfg.get("kind", "socks5"))
            self.user.setText(cfg.get("user", ""))
            self.pwd.setText(cfg.get("pass", ""))

    def _on_ok(self):
        host = self.host.text().strip()
        if not host:
            QMessageBox.warning(self, "Пусто", "Введите host.")
            return
        self._entry = {
            "id": storage.new_proxy_id(),
            "name": self.name.text().strip(),
            "kind": self.kind.currentText(),
            "host": host,
            "port": int(self.port.value()),
            "user": self.user.text().strip(),
            "pass": self.pwd.text(),
            "tag": self.tag.currentText(),
            "enabled": True,
            "last_ok": False,
            "last_ip": "",
            "last_lat": 0,
            "last_check": "",
        }
        self.accept()

    def result_entry(self):
        return getattr(self, "_entry", None)


class BulkLoadProxiesDialog(QDialog):
    """Paste / load a multi-line list of proxies."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Импорт прокси из текста")
        self.resize(620, 460)

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(8)

        title = QLabel("Импорт прокси")
        title.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {TEXT};")
        v.addWidget(title)

        hint = QLabel(
            "По одному в строке. Поддерживаются:\n"
            "  host:port\n"
            "  host:port:user:pass\n"
            "  user:pass@host:port\n"
            "  socks5://user:pass@host:port\n"
            "  http://host:port\n"
            "Строки с # — комментарии."
        )
        hint.setStyleSheet(f"color: {TEXT3}; font-size: 11px;")
        v.addWidget(hint)

        self.area = QPlainTextEdit()
        self.area.setPlaceholderText(
            "socks5://u:p@1.2.3.4:1080\n1.2.3.4:1080:user:pass\n# comment\nhttp://5.6.7.8:8080"
        )
        v.addWidget(self.area, 1)

        row = QHBoxLayout()
        open_btn = QPushButton("\U0001F4C2 Открыть .txt")
        open_btn.clicked.connect(self._open_file)
        row.addWidget(open_btn)
        row.addStretch()
        v.addLayout(row)

        btns = QHBoxLayout()
        c = QPushButton("Отмена")
        c.clicked.connect(self.reject)
        ok = QPushButton("Импортировать")
        ok.setObjectName("accent_btn")
        ok.clicked.connect(self.accept)
        btns.addStretch()
        btns.addWidget(c)
        btns.addWidget(ok)
        v.addLayout(btns)

    def _open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open proxies file", "",
            "Text files (*.txt);;All files (*)",
        )
        if not path:
            return
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                self.area.setPlainText(f.read())
        except Exception as e:
            QMessageBox.warning(self, "Ошибка", f"Не открылось: {e}")

    def text(self):
        return self.area.toPlainText()


# ──────────────────────────────────────────────────────────────────
# Settings dialog
# ──────────────────────────────────────────────────────────────────

class SettingsDialog(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.resize(640, 600)

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(10)

        title = QLabel("Настройки")
        title.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {TEXT};")
        v.addWidget(title)

        tabs = QTabWidget()
        v.addWidget(tabs, 1)

        # — General tab —
        gen = QWidget()
        gl = QFormLayout(gen)
        gl.setSpacing(8)
        gl.setContentsMargins(14, 14, 14, 14)

        self.concurrency = QSpinBox()
        self.concurrency.setRange(1, 50)
        self.imap_timeout = QSpinBox()
        self.imap_timeout.setRange(5, 120)
        self.smtp_timeout = QSpinBox()
        self.smtp_timeout.setRange(5, 120)
        self.preview_letters = QSpinBox()
        self.preview_letters.setRange(10, 500)
        self.unified_per_account = QSpinBox()
        self.unified_per_account.setRange(5, 200)
        self.auto_refresh_min = QSpinBox()
        self.auto_refresh_min.setRange(0, 240)
        self.auto_refresh_min.setSuffix(" мин")
        self.animation_speed = QDoubleSpinBox()
        self.animation_speed.setRange(0.3, 2.0)
        self.animation_speed.setSingleStep(0.1)
        self.animation_speed.setDecimals(2)
        self.group_by_provider = QCheckBox(
            "Группировать аккаунты по доменам"
        )
        self.show_account_avatar = QCheckBox("Цветной аватар-кружок по домену")
        self.compact_list = QCheckBox("Компактный список писем")
        self.verify_ssl = QCheckBox("Проверять SSL-сертификаты")

        gl.addRow("Параллельных потоков (bulk):", self.concurrency)
        gl.addRow("IMAP timeout, сек:", self.imap_timeout)
        gl.addRow("SMTP timeout, сек:", self.smtp_timeout)
        gl.addRow("Писем на папку:", self.preview_letters)
        gl.addRow("Писем на аккаунт (Unified):", self.unified_per_account)
        gl.addRow("Auto-refresh inbox:", self.auto_refresh_min)
        gl.addRow("Скорость анимаций (\u00D7):", self.animation_speed)
        gl.addRow("", self.group_by_provider)
        gl.addRow("", self.show_account_avatar)
        gl.addRow("", self.compact_list)
        gl.addRow("", self.verify_ssl)
        tabs.addTab(gen, "Общие")

        # — Monitor tab —
        mon = QWidget()
        ml = QVBoxLayout(mon)
        ml.setContentsMargins(14, 14, 14, 14)
        ml.setSpacing(8)

        head = QLabel("Мониторинг писем")
        head.setStyleSheet(f"font-size: 14px; font-weight: 800; color: {ACCENT};")
        ml.addWidget(head)
        desc = QLabel(
            "Сканирует входящие во включённых ящиках, ловит верификации/OTP "
            "и пересылает в Telegram. Использует AI (NVIDIA NIM или Gemini), "
            "при отсутствии ключей — regex fallback."
        )
        desc.setStyleSheet(f"font-size: 11px; color: {TEXT3};")
        desc.setWordWrap(True)
        ml.addWidget(desc)

        f = QFormLayout()
        f.setSpacing(8)
        self.monitor_enabled = QCheckBox("Включить фоновый мониторинг")
        self.telegram_enabled = QCheckBox("Отправлять уведомления в Telegram")
        self.monitor_poll_sec = QSpinBox()
        self.monitor_poll_sec.setRange(5, 600)
        self.monitor_poll_sec.setSuffix(" с")
        self.monitor_initial_limit = QSpinBox()
        self.monitor_initial_limit.setRange(10, 200)
        self.monitor_initial_limit.setSuffix(" писем")

        self.ai_provider = QComboBox()
        self.ai_provider.addItems(["nvidia", "gemini", "off"])
        self.nvidia_model = QLineEdit()
        self.nvidia_model.setPlaceholderText("meta/llama-3.1-70b-instruct")
        self.gemini_model = QLineEdit()
        self.gemini_model.setPlaceholderText("gemini-1.5-flash")

        self.nvidia_key = QLineEdit()
        self.nvidia_key.setEchoMode(QLineEdit.Password)
        self.nvidia_key.setPlaceholderText("nvapi-...")
        self.gemini_key = QLineEdit()
        self.gemini_key.setEchoMode(QLineEdit.Password)
        self.gemini_key.setPlaceholderText("AIza...")
        self.tg_bot = QLineEdit()
        self.tg_bot.setEchoMode(QLineEdit.Password)
        self.tg_bot.setPlaceholderText("123456:AAA...")
        self.tg_chat = QLineEdit()
        self.tg_chat.setPlaceholderText("ваш chat_id (число)")

        show_secrets = QCheckBox("Показать токены")
        def _toggle_eye(on):
            mode = QLineEdit.Normal if on else QLineEdit.Password
            for w in (self.nvidia_key, self.gemini_key, self.tg_bot):
                w.setEchoMode(mode)
        show_secrets.toggled.connect(_toggle_eye)

        f.addRow("", self.monitor_enabled)
        f.addRow("", self.telegram_enabled)
        f.addRow("Polling interval:", self.monitor_poll_sec)
        f.addRow("Сразу заглянуть в:", self.monitor_initial_limit)
        f.addRow("AI provider:", self.ai_provider)
        f.addRow("NVIDIA model:", self.nvidia_model)
        f.addRow("Gemini model:", self.gemini_model)
        f.addRow("NVIDIA API key:", self.nvidia_key)
        f.addRow("Gemini API key:", self.gemini_key)
        f.addRow("Telegram bot token:", self.tg_bot)
        f.addRow("Telegram chat_id:", self.tg_chat)
        f.addRow("", show_secrets)
        ml.addLayout(f)

        row = QHBoxLayout()
        self.test_tg = QPushButton("\U0001F4E8 Тест Telegram")
        self.test_tg.clicked.connect(self._on_test_tg)
        row.addWidget(self.test_tg)
        row.addStretch()
        self.tg_test_status = QLabel("")
        self.tg_test_status.setStyleSheet(f"font-size: 11px; color: {TEXT3};")
        row.addWidget(self.tg_test_status)
        ml.addLayout(row)

        tabs.addTab(mon, "Monitor")

        btns = QHBoxLayout()
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Сохранить")
        save.setObjectName("accent_btn")
        save.clicked.connect(self._on_save)
        btns.addStretch()
        btns.addWidget(cancel)
        btns.addWidget(save)
        v.addLayout(btns)

        self._load_settings()

    def _load_settings(self):
        s = storage.effective_settings()
        self.concurrency.setValue(int(s.get("concurrency", 5)))
        self.imap_timeout.setValue(int(s.get("imap_timeout", 25)))
        self.smtp_timeout.setValue(int(s.get("smtp_timeout", 25)))
        self.preview_letters.setValue(int(s.get("preview_letters", 50)))
        self.unified_per_account.setValue(int(s.get("unified_per_account", 20)))
        self.auto_refresh_min.setValue(int(s.get("auto_refresh_min", 0)))
        self.animation_speed.setValue(float(s.get("animation_speed", 1.0)))
        self.group_by_provider.setChecked(bool(s.get("group_by_provider", True)))
        self.show_account_avatar.setChecked(bool(s.get("show_account_avatar", True)))
        self.compact_list.setChecked(bool(s.get("compact_list", False)))
        self.verify_ssl.setChecked(bool(s.get("verify_ssl", True)))

        self.monitor_enabled.setChecked(bool(s.get("monitor_enabled", False)))
        self.telegram_enabled.setChecked(bool(s.get("telegram_enabled", True)))
        self.monitor_poll_sec.setValue(int(s.get("monitor_poll_sec", 30)))
        self.monitor_initial_limit.setValue(int(s.get("monitor_initial_limit", 30)))
        self.ai_provider.setCurrentText(s.get("ai_provider", "nvidia"))
        self.nvidia_model.setText(s.get("nvidia_model", ""))
        self.gemini_model.setText(s.get("gemini_model", ""))
        self.nvidia_key.setText(s.get("nvidia_key", ""))
        self.gemini_key.setText(s.get("gemini_key", ""))
        self.tg_bot.setText(s.get("telegram_bot_token", ""))
        self.tg_chat.setText(s.get("telegram_chat_id", ""))

    def _on_save(self):
        s = storage.load_settings()
        s.update({
            "concurrency":           int(self.concurrency.value()),
            "imap_timeout":          int(self.imap_timeout.value()),
            "smtp_timeout":          int(self.smtp_timeout.value()),
            "preview_letters":       int(self.preview_letters.value()),
            "unified_per_account":   int(self.unified_per_account.value()),
            "auto_refresh_min":      int(self.auto_refresh_min.value()),
            "animation_speed":       float(self.animation_speed.value()),
            "group_by_provider":     bool(self.group_by_provider.isChecked()),
            "show_account_avatar":   bool(self.show_account_avatar.isChecked()),
            "compact_list":          bool(self.compact_list.isChecked()),
            "verify_ssl":            bool(self.verify_ssl.isChecked()),
            "monitor_enabled":       bool(self.monitor_enabled.isChecked()),
            "telegram_enabled":      bool(self.telegram_enabled.isChecked()),
            "monitor_poll_sec":      int(self.monitor_poll_sec.value()),
            "monitor_initial_limit": int(self.monitor_initial_limit.value()),
            "ai_provider":           self.ai_provider.currentText(),
            "nvidia_model":          self.nvidia_model.text().strip() or "meta/llama-3.1-70b-instruct",
            "gemini_model":          self.gemini_model.text().strip() or "gemini-1.5-flash",
        })
        storage.save_settings(s)
        storage.set_monitor_secret("nvidia_key",         self.nvidia_key.text().strip())
        storage.set_monitor_secret("gemini_key",         self.gemini_key.text().strip())
        storage.set_monitor_secret("telegram_bot_token", self.tg_bot.text().strip())
        storage.set_monitor_secret("telegram_chat_id",   self.tg_chat.text().strip())
        self.accept()

    def _on_test_tg(self):
        bot = self.tg_bot.text().strip()
        chat = self.tg_chat.text().strip()
        if not bot or not chat:
            self.tg_test_status.setStyleSheet(f"font-size: 11px; color: {RED};")
            self.tg_test_status.setText("введи bot token и chat_id")
            return
        self.tg_test_status.setStyleSheet(f"font-size: 11px; color: {TEXT3};")
        self.tg_test_status.setText("проверяю...")
        QTimer.singleShot(50, lambda: self._do_test_tg(bot, chat))

    def _do_test_tg(self, bot, chat):
        try:
            ok, info = telegram_notify.test(bot, chat, timeout=8)
        except Exception as e:
            ok, info = False, f"{type(e).__name__}: {e}"
        if ok:
            self.tg_test_status.setStyleSheet(f"font-size: 11px; color: {GREEN};")
            try:
                telegram_notify.send_message(
                    bot, chat,
                    "\U0001F44B <b>IMAP Studio</b> &middot; тестовое сообщение от Monitor",
                    parse_mode="HTML",
                )
                self.tg_test_status.setText(f"\u2713 {info} \u00B7 отправлено тестовое сообщение")
            except Exception as e:
                self.tg_test_status.setText(f"\u2713 {info} \u00B7 send упал: {e}")
        else:
            self.tg_test_status.setStyleSheet(f"font-size: 11px; color: {RED};")
            self.tg_test_status.setText(f"\u2717 {info}")


# ──────────────────────────────────────────────────────────────────
# Bulk check dialog
# ──────────────────────────────────────────────────────────────────

class _BulkRow(QWidget):
    def __init__(self, email_addr):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 7, 12, 7)
        h.setSpacing(10)
        self.dot = PulsingDot(color=TEXT3, size=9, pulsing=False)
        h.addWidget(self.dot)
        self.email_lbl = QLabel(email_addr)
        self.email_lbl.setStyleSheet(f"font-size: 12px; color: {TEXT}; font-weight: 600;")
        h.addWidget(self.email_lbl, 1)
        self.msg = QLabel("в очереди")
        self.msg.setStyleSheet(f"font-size: 11px; color: {TEXT3};")
        h.addWidget(self.msg)

    def update(self, status, message):
        col = {"busy": YELLOW, "ok": GREEN, "err": RED, "skip": TEXT3}.get(status, TEXT3)
        self.dot.setColor(QColor(col))
        self.dot.setPulsing(status == "busy")
        if status == "ok":
            color = GREEN
        elif status == "err":
            color = RED
        else:
            color = TEXT3
        self.msg.setStyleSheet(f"font-size: 11px; color: {color};")
        text = {
            "busy": "проверка...",
            "ok":   message or "ok",
            "err":  message or "err",
            "skip": "пропущен",
        }.get(status, message)
        self.msg.setText(text)


class BulkCheckDialog(QDialog):
    """Run BulkCheckWorker and show per-account live status."""

    def __init__(self, accounts, parent=None, test_smtp=False, concurrency=5):
        super().__init__(parent)
        self.accounts = list(accounts)
        self.setWindowTitle("Массовая проверка логинов")
        self.resize(720, 560)

        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(10)

        title = QLabel("Массовая проверка логинов")
        title.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {TEXT};")
        v.addWidget(title)

        smtp_note = "SMTP тоже" if test_smtp else "только IMAP"
        sub = QLabel(
            f"Аккаунтов: {len(self.accounts)}  \u00B7  потоков: {concurrency}  "
            f"\u00B7  {smtp_note}"
        )
        sub.setStyleSheet(f"font-size: 11px; color: {TEXT3};")
        v.addWidget(sub)

        self.stats = QLabel("запускаю...")
        self.stats.setStyleSheet(f"font-size: 12px; color: {TEXT2};")
        v.addWidget(self.stats)

        self.bar = QProgressBar()
        self.bar.setRange(0, max(1, len(self.accounts)))
        self.bar.setValue(0)
        v.addWidget(self.bar)

        self.list = QListWidget()
        self.list.setStyleSheet(
            f"background: {PANEL}; border: 1px solid {BORDER}; border-radius: 8px;"
        )
        v.addWidget(self.list, 1)

        self._rows = {}
        for acc in self.accounts:
            row = _BulkRow(acc["email"])
            item = QListWidgetItem()
            item.setSizeHint(row.sizeHint())
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
            self._rows[acc["email"]] = row

        btns = QHBoxLayout()
        self.stop_btn = QPushButton("Остановить")
        self.stop_btn.setObjectName("danger_btn")
        self.close_btn = QPushButton("Закрыть")
        self.close_btn.clicked.connect(self.accept)
        btns.addWidget(self.stop_btn)
        btns.addStretch()
        btns.addWidget(self.close_btn)
        v.addLayout(btns)

        from workers import BulkCheckWorker
        self.worker = BulkCheckWorker(
            self.accounts,
            concurrency=concurrency,
            test_smtp=test_smtp,
            timeout=18,
        )
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self.stop_btn.clicked.connect(self.worker.stop)
        self.worker.start()

        self._done = 0
        self._ok = 0
        self._err = 0

    def _on_progress(self, email, status, msg):
        row = self._rows.get(email)
        if row:
            row.update(status, msg)
        if status in ("ok", "err", "skip"):
            self._done += 1
            if status == "ok":
                self._ok += 1
            elif status == "err":
                self._err += 1
            self.bar.setValue(self._done)
            self.stats.setText(
                f"\u2713 {self._ok}    \u2717 {self._err}    из {len(self.accounts)}"
            )

    def _on_done(self, summary):
        suffix = "    (остановлено)" if summary.get("stopped") else ""
        self.stats.setText(
            f"Готово.  \u2713 {summary['ok']}    \u2717 {summary['err']}    "
            f"всего: {summary['total']}{suffix}"
        )
