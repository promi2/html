# -*- coding: utf-8 -*-
"""
Bundled SVG icons (24×24, 2px stroke) in a clean, minimalist style.

Each icon string uses `currentColor` for stroke so the helper can recolour
it on the fly. Returns a `QIcon` ready to drop into any QPushButton /
QToolButton / QAction.

No external dependencies (just PyQt5.QtSvg, which ships with PyQt5).

Public API:
    icon(name, color=None, size=20) -> QIcon
    pixmap(name, color=None, size=20) -> QPixmap
    names() -> list[str]
"""

import re
from PyQt5.QtCore import Qt, QSize, QByteArray
from PyQt5.QtGui import QIcon, QPixmap, QPainter
from PyQt5.QtSvg import QSvgRenderer


# 24×24 viewbox, 2px stroke, rounded line caps. Single-color via "currentColor".

_SVG_CORE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
    'viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
)


SVG = {
    # Mail / Inbox
    "mail":    '<rect x="2" y="4" width="20" height="16" rx="2"/>'
               '<path d="M2 7l10 7 10-7"/>',
    "inbox":   '<path d="M22 12h-6l-2 3h-4l-2-3H2"/>'
               '<path d="M5.5 5l1 7h11l1-7"/>'
               '<rect x="2" y="12" width="20" height="8" rx="2"/>',
    "send":    '<path d="M22 2L11 13"/>'
               '<path d="M22 2l-7 20-4-9-9-4 20-7z"/>',
    "reply":   '<polyline points="9 17 4 12 9 7"/>'
               '<path d="M20 18v-2a4 4 0 0 0-4-4H4"/>',
    "forward": '<polyline points="15 17 20 12 15 7"/>'
               '<path d="M4 18v-2a4 4 0 0 1 4-4h12"/>',
    "trash":   '<polyline points="3 6 5 6 21 6"/>'
               '<path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>'
               '<path d="M10 11v6"/><path d="M14 11v6"/>'
               '<path d="M9 6V4a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2"/>',
    "archive": '<rect x="2" y="3" width="20" height="5" rx="1"/>'
               '<path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/>'
               '<path d="M10 12h4"/>',
    "edit":    '<path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/>'
               '<path d="M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/>',
    "plus":    '<path d="M12 5v14"/><path d="M5 12h14"/>',
    "refresh": '<path d="M3 12a9 9 0 0 1 15-6.7L21 8"/>'
               '<polyline points="21 3 21 8 16 8"/>'
               '<path d="M21 12a9 9 0 0 1-15 6.7L3 16"/>'
               '<polyline points="3 21 3 16 8 16"/>',
    "search":  '<circle cx="11" cy="11" r="7"/>'
               '<path d="M21 21l-4.3-4.3"/>',
    "filter":  '<polygon points="22 3 2 3 10 12.5 10 19 14 21 14 12.5 22 3"/>',
    "settings":'<circle cx="12" cy="12" r="3"/>'
               '<path d="M19.4 15a1.65 1.65 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.65 1.65 0 0 0-1.8-.3 1.65 1.65 0 0 0-1 1.5V21a2 2 0 0 1-4 0v-.1a1.65 1.65 0 0 0-1-1.5 1.65 1.65 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.65 1.65 0 0 0 .3-1.8 1.65 1.65 0 0 0-1.5-1H3a2 2 0 0 1 0-4h.1a1.65 1.65 0 0 0 1.5-1 1.65 1.65 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.65 1.65 0 0 0 1.8.3h0a1.65 1.65 0 0 0 1-1.5V3a2 2 0 0 1 4 0v.1a1.65 1.65 0 0 0 1 1.5 1.65 1.65 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.65 1.65 0 0 0-.3 1.8v0a1.65 1.65 0 0 0 1.5 1H21a2 2 0 0 1 0 4h-.1a1.65 1.65 0 0 0-1.5 1z"/>',
    "eye":     '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/>'
               '<circle cx="12" cy="12" r="3"/>',
    "eye_off": '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/>'
               '<path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/>'
               '<path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/>'
               '<line x1="1" y1="1" x2="23" y2="23"/>',
    "flag":    '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/>'
               '<line x1="4" y1="22" x2="4" y2="15"/>',
    "star":    '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
    "paperclip":'<path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/>',
    "lock":    '<rect x="3" y="11" width="18" height="11" rx="2"/>'
               '<path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "shield":  '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "key":     '<circle cx="8" cy="15" r="4"/>'
               '<path d="M10.85 12.15L19 4"/>'
               '<path d="M18 5l3 3"/>'
               '<path d="M15 8l3 3"/>',
    "zap":     '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
    "bell":    '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/>'
               '<path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
    "bot":     '<rect x="3" y="11" width="18" height="10" rx="2"/>'
               '<circle cx="12" cy="5" r="2"/>'
               '<path d="M12 7v4"/>'
               '<line x1="8" y1="16" x2="8" y2="16"/>'
               '<line x1="16" y1="16" x2="16" y2="16"/>',
    "terminal":'<polyline points="4 17 10 11 4 5"/>'
               '<line x1="12" y1="19" x2="20" y2="19"/>',
    "server":  '<rect x="2" y="3" width="20" height="7" rx="2"/>'
               '<rect x="2" y="14" width="20" height="7" rx="2"/>'
               '<line x1="6" y1="6.5" x2="6.01" y2="6.5"/>'
               '<line x1="6" y1="17.5" x2="6.01" y2="17.5"/>',
    "globe":   '<circle cx="12" cy="12" r="10"/>'
               '<line x1="2" y1="12" x2="22" y2="12"/>'
               '<path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
    "chevron_down":  '<polyline points="6 9 12 15 18 9"/>',
    "chevron_right": '<polyline points="9 18 15 12 9 6"/>',
    "chevron_up":    '<polyline points="6 15 12 9 18 15"/>',
    "more":          '<circle cx="12" cy="12" r="1"/>'
                     '<circle cx="19" cy="12" r="1"/>'
                     '<circle cx="5" cy="12" r="1"/>',
    "x":             '<line x1="18" y1="6" x2="6" y2="18"/>'
                     '<line x1="6" y1="6" x2="18" y2="18"/>',
    "check":         '<polyline points="20 6 9 17 4 12"/>',
    "play":          '<polygon points="6 4 20 12 6 20 6 4"/>',
    "pause":         '<rect x="6" y="4" width="4" height="16" rx="1"/>'
                     '<rect x="14" y="4" width="4" height="16" rx="1"/>',
    "stop":          '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "download":      '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
                     '<polyline points="7 10 12 15 17 10"/>'
                     '<line x1="12" y1="15" x2="12" y2="3"/>',
    "upload":        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
                     '<polyline points="17 8 12 3 7 8"/>'
                     '<line x1="12" y1="3" x2="12" y2="15"/>',
    "user":          '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/>'
                     '<circle cx="12" cy="7" r="4"/>',
    "users":         '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/>'
                     '<circle cx="9" cy="7" r="4"/>'
                     '<path d="M23 21v-2a4 4 0 0 0-3-3.87"/>'
                     '<path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "folder":        '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    "folder_open":   '<path d="M3 7a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
                     '<path d="M2 12l3-3h17l-3 9H5z"/>',
    "external":      '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
                     '<polyline points="15 3 21 3 21 9"/>'
                     '<line x1="10" y1="14" x2="21" y2="3"/>',
    "telegram":      '<path d="M22 3L2 11l6 3 2 7 4-5 7 5z"/>'
                     '<path d="M8 14l13-11"/>',
    "nvidia":        '<path d="M2 8c2-2 6-3 10-3s8 1 10 3v8c-2 2-6 3-10 3s-8-1-10-3z"/>'
                     '<path d="M7 12c2-2 3-3 5-3s3 1 5 3"/>'
                     '<circle cx="12" cy="12" r="1"/>',
    "sparkles":      '<path d="M12 3l1.5 4.5L18 9l-4.5 1.5L12 15l-1.5-4.5L6 9l4.5-1.5z"/>'
                     '<path d="M19 16l.7 2L22 19l-2.3.7L19 22l-.7-2.3L16 19l2.3-1z"/>'
                     '<path d="M5 4l.5 1.5L7 6l-1.5.5L5 8l-.5-1.5L3 6l1.5-.5z"/>',
    "image":         '<rect x="3" y="3" width="18" height="18" rx="2"/>'
                     '<circle cx="8.5" cy="8.5" r="1.5"/>'
                     '<polyline points="21 15 16 10 5 21"/>',
    "code":          '<polyline points="16 18 22 12 16 6"/>'
                     '<polyline points="8 6 2 12 8 18"/>',
    "at_sign":       '<circle cx="12" cy="12" r="4"/>'
                     '<path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-3.92 7.94"/>',
    "ban":           '<circle cx="12" cy="12" r="10"/>'
                     '<line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/>',
    "map_pin":       '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/>'
                     '<circle cx="12" cy="10" r="3"/>',
    "clock":         '<circle cx="12" cy="12" r="10"/>'
                     '<polyline points="12 6 12 12 16 14"/>',
    "wifi":          '<path d="M1 9l11-7 11 7"/>'
                     '<path d="M5 13l7-5 7 5"/>'
                     '<path d="M9 17l3-2 3 2"/>'
                     '<line x1="12" y1="20" x2="12" y2="20"/>',
}


def names():
    return list(SVG.keys())


def _svg_bytes(name: str, color: str) -> bytes:
    body = SVG.get(name)
    if body is None:
        # blank
        body = ''
    svg = _SVG_CORE.format(body=body)
    # Replace currentColor with explicit color (QSvgRenderer doesn't process CSS).
    svg = svg.replace('currentColor', color)
    return svg.encode("utf-8")


def pixmap(name: str, color: str = None, size: int = 20) -> QPixmap:
    color = color or "#E8F4F0"
    data = QByteArray(_svg_bytes(name, color))
    renderer = QSvgRenderer(data)
    pm = QPixmap(QSize(size, size))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    renderer.render(p)
    p.end()
    return pm


def icon(name: str, color: str = None, size: int = 20) -> QIcon:
    return QIcon(pixmap(name, color=color, size=size))


def write_files(folder):
    """Write all icons as .svg files in `folder` (helper for inspection)."""
    import os
    os.makedirs(folder, exist_ok=True)
    for n, body in SVG.items():
        with open(os.path.join(folder, f"{n}.svg"), "w", encoding="utf-8") as f:
            f.write(_SVG_CORE.format(body=body))


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "dump":
        target = sys.argv[2] if len(sys.argv) > 2 else "./icons"
        write_files(target)
        print(f"wrote {len(SVG)} icons to {target}")
