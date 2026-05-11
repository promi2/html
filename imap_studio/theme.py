# -*- coding: utf-8 -*-
"""Dark theme palette + global QSS for IMAP Studio."""

# ── Palette ──────────────────────────────────────────────────────
# Deep near-black with emerald/cyan accents.

BG       = "#0A0E14"
BG2      = "#0E131C"
PANEL    = "#0F141F"
PANEL2   = "#121826"
CARD     = "#161B2A"
CARD2    = "#1C2236"
CARD3    = "#222a40"
HOVER    = "#202840"
# Softer borders: previous values had too much contrast against CARD
# and read as hard frames in screenshots. Pulled closer to PANEL.
BORDER   = "#171C2C"   # was #1E2438
BORDER2  = "#222840"   # was #2A3148
BORDER3  = "#2E3654"   # was #384062

ACCENT   = "#5BE3C4"      # mint
ACCENT2  = "#7DFFE0"
ACCENT3  = "#3ECCAE"
ACCENT_D = "#19432E"
ACCENT_DD = "#0E2820"
ACCENT_GLOW = "#5BE3C4"

ACCENT_ALT  = "#7C5CFC"   # purple — for "unread" badges, etc.
ACCENT_ALT2 = "#9B6FFF"
ACCENT_ALT_D = "#2A1F5C"

ACCENT_ORANGE = "#FFB454"
ACCENT_PINK   = "#FF6FAF"
ACCENT_BLUE   = "#5FB6FF"

TEXT     = "#E8F4F0"
TEXT2    = "#8A9AA8"
TEXT3    = "#525E73"
TEXT_DARK = "#07211B"

RED      = "#FF5A7A"
RED_D    = "#5B1A2C"
RED_DD   = "#2D0F1A"
ORANGE   = "#FFB454"
GREEN    = "#5BE3C4"
GREEN_D  = "#1C5A48"
YELLOW   = "#FFD66B"
GRAY     = "#4C5A6E"


# Gradients (CSS-style, used inside QSS via qlineargradient)
def grad(c1, c2, vertical=True):
    if vertical:
        return f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {c1}, stop:1 {c2})"
    return f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c1}, stop:1 {c2})"


GRAD_ACCENT      = grad(ACCENT2, ACCENT3)
GRAD_ACCENT_ALT  = grad("#A18CFF", ACCENT_ALT)
GRAD_BG          = grad(BG, BG2)
GRAD_CARD        = grad(CARD, CARD2)
GRAD_PANEL       = grad(PANEL, PANEL2)
GRAD_TOPBAR      = grad(PANEL2, PANEL)
GRAD_RED         = grad("#FF7E97", RED)


def style_qss():
    return f"""
    QWidget {{
        background: {BG};
        color: {TEXT};
        font-family: "Segoe UI", "SF Pro Text", Inter, Arial, sans-serif;
        font-size: 13px;
    }}

    /* ── Root layout ──────────────────────────────── */
    #root {{ background: {BG}; }}

    /* ── Top toolbar ──────────────────────────────── */
    #topbar {{
        background: {GRAD_TOPBAR};
        border-bottom: 1px solid {BORDER};
    }}
    #logo {{
        font-size: 15px;
        font-weight: 800;
        letter-spacing: 2px;
        color: {ACCENT};
    }}
    #logo_sub {{
        font-size: 9px;
        letter-spacing: 3px;
        color: {TEXT3};
    }}
    #status_lbl {{
        font-size: 11px;
        color: {TEXT2};
    }}

    /* ── Sidebar ──────────────────────────────────── */
    #sidebar {{
        background: {GRAD_PANEL};
        border-right: 1px solid {BORDER};
    }}
    #sidebar_inner {{ background: transparent; }}
    #section_title {{
        font-size: 10px;
        font-weight: 800;
        letter-spacing: 3px;
        color: {TEXT3};
        padding: 10px 16px 6px 16px;
    }}
    #section_title_accent {{
        font-size: 10px;
        font-weight: 800;
        letter-spacing: 3px;
        color: {ACCENT};
        padding: 10px 16px 6px 16px;
    }}

    /* ── List widgets ────────────────────────────── */
    QListWidget {{
        background: transparent;
        border: none;
        outline: none;
        padding: 2px 0;
    }}
    QListWidget::item {{
        background: transparent;
        border: none;
        margin: 0;
        padding: 0;
    }}
    QListWidget::item:hover {{ background: transparent; }}
    QListWidget::item:selected {{ background: transparent; }}

    /* ── Buttons ──────────────────────────────────── */
    QPushButton {{
        background: {CARD};
        color: {TEXT};
        border: 1px solid {BORDER2};
        border-radius: 7px;
        padding: 7px 14px;
        font-size: 12px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background: {CARD2};
        border-color: {ACCENT};
        color: {ACCENT};
    }}
    QPushButton:pressed {{ background: {HOVER}; }}
    QPushButton:disabled {{
        color: {TEXT3};
        border-color: {BORDER};
        background: {PANEL};
    }}

    QPushButton#accent_btn {{
        background: {GRAD_ACCENT};
        color: {TEXT_DARK};
        border: 1px solid {ACCENT};
        font-weight: 700;
    }}
    QPushButton#accent_btn:hover {{
        background: {ACCENT2};
        color: {TEXT_DARK};
    }}
    QPushButton#accent_btn:pressed {{ background: {ACCENT3}; }}

    QPushButton#alt_btn {{
        background: {GRAD_ACCENT_ALT};
        color: white;
        border: 1px solid {ACCENT_ALT};
        font-weight: 700;
    }}
    QPushButton#alt_btn:hover {{ background: {ACCENT_ALT2}; }}

    QPushButton#danger_btn {{
        background: transparent;
        color: {RED};
        border: 1px solid {RED_D};
    }}
    QPushButton#danger_btn:hover {{
        background: {RED_D};
        color: {TEXT};
    }}

    QPushButton#icon_btn {{
        background: transparent;
        border: 1px solid {BORDER2};
        border-radius: 17px;
        font-size: 16px;
        padding: 0;
        color: {TEXT2};
    }}
    QPushButton#icon_btn:hover {{
        color: {ACCENT};
        border-color: {ACCENT};
        background: {ACCENT_DD};
    }}

    QPushButton#filter_btn {{
        background: transparent;
        color: {TEXT3};
        border: 1px solid transparent;
        padding: 5px 10px;
        font-size: 10px;
        font-weight: 700;
        letter-spacing: 1px;
        border-radius: 5px;
    }}
    QPushButton#filter_btn:hover {{ color: {TEXT2}; background: {CARD}; }}
    QPushButton#filter_btn:checked {{
        color: {ACCENT};
        border: 1px solid {ACCENT_D};
        background: {ACCENT_DD};
    }}

    QPushButton#chip {{
        background: {CARD};
        color: {TEXT2};
        border: 1px solid {BORDER2};
        border-radius: 12px;
        padding: 3px 10px;
        font-size: 10px;
        font-weight: 600;
    }}
    QPushButton#chip:checked {{
        background: {ACCENT_DD};
        color: {ACCENT};
        border-color: {ACCENT};
    }}

    /* ── Inputs ──────────────────────────────────── */
    QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{
        background: {CARD};
        color: {TEXT};
        border: 1px solid {BORDER2};
        border-radius: 7px;
        padding: 8px 11px;
        font-size: 13px;
        selection-background-color: {ACCENT_D};
        selection-color: {TEXT};
    }}
    QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus {{
        border-color: {ACCENT};
        background: {CARD2};
    }}
    QLineEdit:hover, QTextEdit:hover, QComboBox:hover, QSpinBox:hover {{
        border-color: {BORDER3};
    }}
    QComboBox::drop-down {{ width: 24px; border: none; }}
    QComboBox::down-arrow {{ width: 10px; height: 10px; }}
    QComboBox QAbstractItemView {{
        background: {CARD};
        color: {TEXT};
        border: 1px solid {BORDER2};
        selection-background-color: {HOVER};
        outline: none;
        padding: 4px;
    }}

    /* ── Progress / Scrollbar ─────────────────────── */
    QProgressBar {{
        background: {PANEL};
        border: 1px solid {BORDER};
        border-radius: 4px;
        text-align: center;
        font-size: 10px;
        color: {TEXT2};
        height: 14px;
    }}
    QProgressBar::chunk {{
        background: {GRAD_ACCENT};
        border-radius: 3px;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 4px 1px;
    }}
    QScrollBar::handle:vertical {{
        background: {BORDER3};
        border-radius: 3px;
        min-height: 36px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {ACCENT}; }}
    QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}

    QScrollBar:horizontal {{
        background: transparent;
        height: 8px;
        margin: 1px 4px;
    }}
    QScrollBar::handle:horizontal {{
        background: {BORDER3};
        border-radius: 3px;
        min-width: 36px;
    }}
    QScrollBar::handle:horizontal:hover {{ background: {ACCENT}; }}
    QScrollBar::sub-line:horizontal, QScrollBar::add-line:horizontal {{ width: 0; }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

    QMenu {{
        background: {CARD};
        color: {TEXT};
        border: 1px solid {BORDER2};
        border-radius: 8px;
        padding: 6px;
    }}
    QMenu::item {{
        padding: 7px 22px 7px 14px;
        border-radius: 5px;
        font-size: 12px;
    }}
    QMenu::item:selected {{ background: {HOVER}; color: {ACCENT}; }}
    QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}

    QToolTip {{
        background: {CARD2};
        color: {TEXT};
        border: 1px solid {ACCENT_D};
        padding: 5px 9px;
        border-radius: 5px;
    }}

    /* ── Dialogs ─────────────────────────────────── */
    QDialog {{ background: {GRAD_BG}; }}

    QCheckBox {{ color: {TEXT2}; font-size: 12px; spacing: 7px; }}
    QCheckBox::indicator {{
        width: 16px; height: 16px;
        border: 1px solid {BORDER2};
        background: {CARD};
        border-radius: 4px;
    }}
    QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
    QCheckBox::indicator:checked {{
        background: {ACCENT};
        border: 1px solid {ACCENT};
    }}

    QRadioButton {{ color: {TEXT2}; font-size: 12px; spacing: 7px; }}
    QRadioButton::indicator {{
        width: 14px; height: 14px;
        border: 1px solid {BORDER2};
        background: {CARD};
        border-radius: 7px;
    }}
    QRadioButton::indicator:hover {{ border-color: {ACCENT}; }}
    QRadioButton::indicator:checked {{
        background: {ACCENT};
        border: 3px solid {CARD};
    }}

    QTabWidget::pane {{ border: 1px solid {BORDER}; background: {BG}; border-radius: 6px; }}
    QTabBar::tab {{
        background: {PANEL};
        color: {TEXT2};
        padding: 8px 16px;
        border: 1px solid {BORDER};
        border-bottom: none;
        margin-right: 1px;
        border-top-left-radius: 5px;
        border-top-right-radius: 5px;
        font-size: 11px;
        font-weight: 600;
        letter-spacing: 1px;
    }}
    QTabBar::tab:selected {{
        background: {BG};
        color: {ACCENT};
        border-bottom: 1px solid {ACCENT};
    }}
    QTabBar::tab:hover {{ color: {TEXT}; }}

    /* ── Splitter ─────────────────────────────────── */
    QSplitter::handle {{ background: {BORDER}; }}
    QSplitter::handle:horizontal {{ width: 1px; }}
    QSplitter::handle:vertical {{ height: 1px; }}
    QSplitter::handle:hover {{ background: {ACCENT_D}; }}

    /* ── HeaderView (for QTableView) ──────────────── */
    QHeaderView::section {{
        background: {PANEL};
        color: {TEXT3};
        border: none;
        border-bottom: 1px solid {BORDER};
        padding: 6px 8px;
        font-size: 10px;
        font-weight: 700;
        letter-spacing: 1px;
    }}
    QTableView {{
        background: {BG};
        color: {TEXT};
        gridline-color: {BORDER};
        border: none;
        selection-background-color: {ACCENT_DD};
        selection-color: {TEXT};
    }}
    """
