# -*- coding: utf-8 -*-
"""
Reusable Qt animations for IMAP Studio.

Provides:
- fade_in / fade_out  (QGraphicsOpacityEffect-based)
- slide_in            (geometry animation from offset)
- pulse_color         (animated QSS property pulsing)
- count_up_label      (animated number ticker)
- Spinner             (rotating mint donut, indefinite)
- PulsingDot          (status dot with breathing pulse)
- GlowFrame           (frame with optional soft glow drop-shadow)
- shake               (small horizontal "no" wobble)
- expand_collapse     (animated max-height for sections)
"""

from PyQt5.QtCore import (
    Qt, QEasingCurve, QPropertyAnimation, QAbstractAnimation, QTimer,
    QObject, pyqtSignal, pyqtProperty, QPoint, QRect, QParallelAnimationGroup,
    QSequentialAnimationGroup, QVariantAnimation, QSize,
)
from PyQt5.QtGui import QColor, QPainter, QPen, QBrush
from PyQt5.QtWidgets import (
    QGraphicsOpacityEffect, QGraphicsDropShadowEffect, QWidget, QLabel,
)

try:
    from PyQt5 import sip  # PyQt5 >= 5.11 bundles sip here
except ImportError:  # pragma: no cover - fallback for older PyQt5
    try:
        import sip  # type: ignore
    except ImportError:
        sip = None


def _is_alive(obj):
    """Return False if `obj` is None or has been Qt-deleted.

    Animations scheduled via QTimer.singleShot can fire after their
    target widget has been replaced (e.g. mail list re-population).
    Without this guard PyQt raises:
        RuntimeError: wrapped C/C++ object of type <X> has been deleted
    """
    if obj is None:
        return False
    if sip is not None:
        try:
            if sip.isdeleted(obj):
                return False
        except (TypeError, ValueError):
            return False
    return True


# ──────────────────────────────────────────────────────────────────
# Fade helpers
# ──────────────────────────────────────────────────────────────────

def _ensure_opacity_effect(widget):
    eff = widget.graphicsEffect()
    if not isinstance(eff, QGraphicsOpacityEffect):
        eff = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(eff)
    return eff


def fade_in(widget, duration=220, start=0.0, end=1.0, easing=QEasingCurve.OutCubic,
            on_done=None):
    if not _is_alive(widget):
        return None
    eff = _ensure_opacity_effect(widget)
    eff.setOpacity(start)
    widget.show()
    anim = QPropertyAnimation(eff, b"opacity", widget)
    anim.setDuration(duration)
    anim.setStartValue(start)
    anim.setEndValue(end)
    anim.setEasingCurve(easing)
    if on_done:
        anim.finished.connect(on_done)
    anim.start(QAbstractAnimation.DeleteWhenStopped)
    # keep ref so it doesn't get GC'd before start
    widget._fade_in_anim = anim
    return anim


def fade_out(widget, duration=180, start=1.0, end=0.0, easing=QEasingCurve.InCubic,
             hide_on_done=False, on_done=None):
    if not _is_alive(widget):
        return None
    eff = _ensure_opacity_effect(widget)
    eff.setOpacity(start)
    anim = QPropertyAnimation(eff, b"opacity", widget)
    anim.setDuration(duration)
    anim.setStartValue(start)
    anim.setEndValue(end)
    anim.setEasingCurve(easing)

    def _done():
        if hide_on_done:
            widget.hide()
        if on_done:
            on_done()
    anim.finished.connect(_done)
    anim.start(QAbstractAnimation.DeleteWhenStopped)
    widget._fade_out_anim = anim
    return anim


# ──────────────────────────────────────────────────────────────────
# Slide helpers
# ──────────────────────────────────────────────────────────────────

def slide_in(widget, dx=0, dy=14, duration=240,
             easing=QEasingCurve.OutCubic, with_fade=True):
    """Slide widget from offset (dx,dy) -> (0,0) with optional fade."""
    if not _is_alive(widget):
        # Common when QTimer.singleShot fires after the list rebuilt itself.
        return None
    pos = widget.pos()
    start_pos = QPoint(pos.x() + dx, pos.y() + dy)
    end_pos = QPoint(pos.x(), pos.y())
    widget.move(start_pos)

    anim_pos = QPropertyAnimation(widget, b"pos", widget)
    anim_pos.setDuration(duration)
    anim_pos.setStartValue(start_pos)
    anim_pos.setEndValue(end_pos)
    anim_pos.setEasingCurve(easing)

    group = QParallelAnimationGroup(widget)
    group.addAnimation(anim_pos)

    if with_fade:
        eff = _ensure_opacity_effect(widget)
        eff.setOpacity(0.0)
        widget.show()
        anim_op = QPropertyAnimation(eff, b"opacity", widget)
        anim_op.setDuration(duration)
        anim_op.setStartValue(0.0)
        anim_op.setEndValue(1.0)
        anim_op.setEasingCurve(easing)
        group.addAnimation(anim_op)

    group.start(QAbstractAnimation.DeleteWhenStopped)
    widget._slide_in_anim = group
    return group


def shake(widget, magnitude=8, duration=320):
    """Tiny horizontal shake to indicate error/invalid."""
    if not _is_alive(widget):
        return None
    pos = widget.pos()
    seq = QSequentialAnimationGroup(widget)
    pattern = [magnitude, -magnitude, magnitude * 0.7, -magnitude * 0.7,
               magnitude * 0.4, -magnitude * 0.4, 0]
    per = max(20, int(duration / len(pattern)))
    for dx in pattern:
        a = QPropertyAnimation(widget, b"pos")
        a.setDuration(per)
        a.setStartValue(widget.pos())
        a.setEndValue(QPoint(pos.x() + int(dx), pos.y()))
        a.setEasingCurve(QEasingCurve.OutQuad)
        seq.addAnimation(a)
    seq.start(QAbstractAnimation.DeleteWhenStopped)
    widget._shake_anim = seq
    return seq


# ──────────────────────────────────────────────────────────────────
# Count-up label
# ──────────────────────────────────────────────────────────────────

def count_up_label(label, start, end, duration=420, suffix="", prefix="",
                   easing=QEasingCurve.OutCubic, fmt=None):
    """Animate a QLabel's text from `start` to `end` numerically."""
    if not _is_alive(label):
        return None
    if start == end:
        label.setText(f"{prefix}{end}{suffix}" if fmt is None else fmt(end))
        return None
    anim = QVariantAnimation(label)
    anim.setDuration(duration)
    anim.setStartValue(int(start))
    anim.setEndValue(int(end))
    anim.setEasingCurve(easing)

    def _on_value(v):
        try:
            label.setText(f"{prefix}{int(v)}{suffix}" if fmt is None else fmt(int(v)))
        except RuntimeError:
            pass
    anim.valueChanged.connect(_on_value)
    anim.start(QAbstractAnimation.DeleteWhenStopped)
    label._count_anim = anim
    return anim


# ──────────────────────────────────────────────────────────────────
# Rotating spinner
# ──────────────────────────────────────────────────────────────────

class Spinner(QWidget):
    """Small indefinite rotating arc spinner. Set ~16-24px size."""

    def __init__(self, parent=None, size=18, color="#5BE3C4",
                 thickness=2, fps=30):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._size = size
        self._color = QColor(color)
        self._thick = thickness
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(int(1000 / fps))
        self._timer.timeout.connect(self._tick)
        self._running = False

    def start(self):
        if not self._running:
            self._timer.start()
            self._running = True
        self.show()

    def stop(self):
        self._timer.stop()
        self._running = False
        self.hide()

    def isRunning(self):
        return self._running

    def setColor(self, color):
        self._color = QColor(color)
        self.update()

    def _tick(self):
        self._angle = (self._angle + 14) % 360
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect().adjusted(self._thick, self._thick,
                                    -self._thick, -self._thick)
        # background track
        track = QColor(self._color)
        track.setAlpha(48)
        pen = QPen(track, self._thick)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, 0, 360 * 16)
        # foreground arc
        fg = QColor(self._color)
        pen2 = QPen(fg, self._thick)
        pen2.setCapStyle(Qt.RoundCap)
        p.setPen(pen2)
        # rotate by current angle, draw 90° arc
        p.drawArc(rect, -self._angle * 16, 90 * 16)


# ──────────────────────────────────────────────────────────────────
# Pulsing status dot
# ──────────────────────────────────────────────────────────────────

class PulsingDot(QWidget):
    """Round status dot. If `pulsing=True`, breathes."""

    def __init__(self, parent=None, color="#5BE3C4", size=10, pulsing=False):
        super().__init__(parent)
        self.setFixedSize(size + 4, size + 4)
        self._size = size
        self._color = QColor(color)
        self._scale = 1.0
        self._t = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        self._pulsing = False
        self.setPulsing(pulsing)

    def setColor(self, color):
        self._color = QColor(color)
        self.update()

    def setPulsing(self, on):
        self._pulsing = on
        if on:
            self._timer.start()
        else:
            self._timer.stop()
            self._scale = 1.0
            self.update()

    def _tick(self):
        import math
        self._t += 0.10
        self._scale = 0.78 + 0.22 * (0.5 + 0.5 * math.sin(self._t))
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx, cy = self.width() / 2, self.height() / 2
        # halo
        halo = QColor(self._color)
        halo.setAlpha(60 if self._pulsing else 30)
        p.setBrush(QBrush(halo))
        p.setPen(Qt.NoPen)
        halo_r = (self._size / 2 + 3) * (self._scale if self._pulsing else 1.0)
        p.drawEllipse(int(cx - halo_r), int(cy - halo_r),
                      int(halo_r * 2), int(halo_r * 2))
        # core
        p.setBrush(QBrush(self._color))
        r = self._size / 2
        p.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))


# ──────────────────────────────────────────────────────────────────
# Glow drop-shadow helper
# ──────────────────────────────────────────────────────────────────

def add_glow(widget, color="#5BE3C4", radius=24, alpha=120):
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(radius)
    eff.setOffset(0, 0)
    c = QColor(color); c.setAlpha(alpha)
    eff.setColor(c)
    widget.setGraphicsEffect(eff)
    return eff


def add_soft_shadow(widget, radius=18, alpha=80, dy=4):
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(radius)
    eff.setOffset(0, dy)
    c = QColor(0, 0, 0); c.setAlpha(alpha)
    eff.setColor(c)
    widget.setGraphicsEffect(eff)
    return eff


# ──────────────────────────────────────────────────────────────────
# Expand/collapse
# ──────────────────────────────────────────────────────────────────

def expand_collapse(widget, expanded, duration=220,
                    easing=QEasingCurve.OutCubic,
                    full_height=None):
    """
    Animate maximumHeight of `widget` between 0 and `full_height`.
    If `full_height` is None, sizeHint().height() is used.
    """
    if full_height is None:
        full_height = max(widget.sizeHint().height(),
                          widget.minimumSizeHint().height())

    anim = QPropertyAnimation(widget, b"maximumHeight", widget)
    anim.setDuration(duration)
    anim.setEasingCurve(easing)
    if expanded:
        widget.setMaximumHeight(0)
        widget.show()
        anim.setStartValue(0)
        anim.setEndValue(full_height)
    else:
        anim.setStartValue(widget.maximumHeight() or full_height)
        anim.setEndValue(0)
        anim.finished.connect(lambda: widget.hide() if not expanded else None)
    anim.start(QAbstractAnimation.DeleteWhenStopped)
    widget._exp_anim = anim
    return anim
