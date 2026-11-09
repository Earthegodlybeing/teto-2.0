"""gui_home.py - the Teto look: the status orb, her picture, and the Home page (PySide6 widgets).

    Orb(28)                      a glowing ball that shows what Teto does: set_state("listening", "#ff3d6a")
    Mascot(220)                  her picture for the current mood (Dawid's own files in data/theme/); a plain
                                 heart when there are none. set_image(path)
    TetoCard()                   the Home page's big card: Dawid's own frame (assets/ui/frame.png) with her mood
                                 picture, a live face under it and what she is doing. set_image(path), set_state(...)
    FaceView(100, 80)            only the live face, small: it sits beside the Chat page's message box
    StatCard("Voice", on_click)  a small clickable card: set_value("Listening", "say your command")
    HomePage(window)             the first page: her card on the left; greeting, four cards and the latest chat beside it

Dawid 2026-10-23: "remake the gui so it looks better", Teto-themed, with a Home page and a status orb, from his
reference pictures. Which state wins and which picture goes with it is decided in gui_core (teto_state,
mood_image), so it is tested without Qt. Pictures: data/theme/idle.png, thinking.png, playful.png (also happy,
listening, speaking, working, alert, ready); a picture with a see-through background is drawn as a sticker, any
other one in a rounded frame. The animations run only while the widget is on screen.

Dawid 2026-11-09: he drew a card frame and a face with six expressions and asked for them in the window, in "teto
red/pink + whites", mixed with the pictures already there. So the Home page became a card and a column: the card is
his frame with her mood picture on its screen and his face under it, alive (gui_core.face_name: asleep when idle,
blinking when awake, a moving mouth while she talks, angry when something waits), all on one white plate ("make the
faces have one color"). The same day he drew the frame glitching (four pictures): it plays for half a second when her
state changes and now and then in between (gui_core.frame_name), and her picture and face jump a little with it.
Only Dawid's own drawings were recoloured (tools/make_ui_art.py); her pictures are shown as they are, and
tools/cut_out.py removes a flat background so they float on the card ("remove the background of the teto images").
Without assets/ui the card still works: a plain pink border, no face.
"""
import math
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import gui_core

FRAME_MS = 33  # about 30 pictures a second while something moves


def _label(text, name=None, wrap=False):
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


class _Animated(QWidget):
    """A widget that redraws itself on a timer, but only while it is visible (a hidden page costs nothing)."""

    def __init__(self, parent=None, interval=FRAME_MS):
        super().__init__(parent)
        self._started = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(interval)
        self._timer.timeout.connect(self.update)

    def phase(self):
        return time.monotonic() - self._started

    def showEvent(self, event):
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)


class Orb(_Animated):
    """The status dot, animated like before but flat (Dawid 2026-11-09: "make it the old way but instead of sphere
    use circle"): a flat circle in the colour of what Teto is doing, with a soft glow that breathes when idle, a quick
    bright pulse while listening, a turning ring while thinking or working, and rings going out while she talks.
    It redraws on a timer only while it is visible (_Animated)."""

    def __init__(self, size=28, parent=None):
        super().__init__(parent)
        self.state, self.color = "idle", QColor("#8a7480")
        self.setFixedSize(QSize(size, size))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def set_state(self, state, color):
        if state != self.state or QColor(color) != self.color:
            self.state, self.color = state, QColor(color)
            self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._paint(painter, self.phase())
        finally:
            painter.end()

    def _paint(self, painter, t):
        side = min(self.width(), self.height())
        center = QPointF(self.width() / 2, self.height() / 2)
        speed = {"listening": 5.0, "speaking": 3.2, "alert": 3.0, "thinking": 2.0, "working": 1.6}.get(self.state, 1.1)
        pulse = 0.5 + 0.5 * math.sin(t * speed)  # 0..1
        core = side * (0.27 + 0.03 * pulse)
        # the glow around it
        glow = QRadialGradient(center, side / 2)
        outer = QColor(self.color)
        outer.setAlpha(int(70 + 90 * pulse) if self.state != "idle" else int(40 + 40 * pulse))
        glow.setColorAt(0.0, outer)
        fade = QColor(self.color)
        fade.setAlpha(0)
        glow.setColorAt(1.0, fade)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(center, side / 2, side / 2)
        if self.state == "speaking":  # rings going out
            for k in range(2):
                grow = (t * 0.9 + k * 0.5) % 1.0
                ring = QColor(self.color)
                ring.setAlpha(int(200 * (1 - grow)))
                painter.setPen(QPen(ring, max(1.0, side / 22)))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                radius = core + (side / 2 - core) * grow
                painter.drawEllipse(center, radius, radius)
        # the circle itself: one flat colour, no light spot or shading (that made it look like a ball)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.color)
        painter.drawEllipse(center, core, core)
        if self.state in ("thinking", "working"):  # a ring that turns
            pen = QPen(self.color.lighter(130), max(1.5, side / 14))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            box = QRectF(center.x() - side * 0.42, center.y() - side * 0.42, side * 0.84, side * 0.84)
            painter.drawArc(box, int(-t * 360 * 16) % (360 * 16), 100 * 16)


def heart_path(rect):
    """A plain heart filling rect (the fallback picture, and the bullet of the Home page)."""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    path = QPainterPath()
    path.moveTo(x + w / 2, y + h * 0.95)
    path.cubicTo(x - w * 0.15, y + h * 0.55, x + w * 0.05, y - h * 0.05, x + w / 2, y + h * 0.25)
    path.cubicTo(x + w * 0.95, y - h * 0.05, x + w * 1.15, y + h * 0.55, x + w / 2, y + h * 0.95)
    return path


class Mascot(_Animated):
    """Her picture for the current mood. A picture with a see-through edge is a sticker that bobs a little over a
    soft pink glow; any other picture sits in a rounded frame with a pink ring. No picture: a heart and a hint."""

    def __init__(self, size=220, *, ring="#ff5fa2", bob=True, round_frame=False, parent=None):
        super().__init__(parent)
        self.setFixedSize(QSize(size, size))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.ring = QColor(ring)
        self.bob = bob
        self.round_frame = round_frame  # a circle (the small avatar) instead of a rounded square
        self.path = None
        self._pixmap = None
        self._sticker = False
        self._cache = {}
        self._scaled = {}  # (path, width, height, mode) -> the picture at that size (scaling every frame is slow)

    def set_image(self, path):
        if path == self.path:
            return
        self.path = path
        if path is None:
            self._pixmap, self._sticker = None, False
        else:
            if path not in self._cache:
                pixmap = QPixmap(str(path))
                self._cache[path] = (pixmap, _see_through(pixmap))
            self._pixmap, self._sticker = self._cache[path]
            if self._pixmap.isNull():
                self._pixmap = None
        self.update()

    def _fit(self, width, height, mode):
        key = (self.path, int(width), int(height), mode)
        if key not in self._scaled:
            self._scaled[key] = self._pixmap.scaled(QSize(int(width), int(height)), mode,
                                                    Qt.TransformationMode.SmoothTransformation)  # fmt: skip
        return self._scaled[key]

    def has_picture(self):
        return self._pixmap is not None

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            t = self.phase()
            lift = 3.5 * math.sin(t * 1.6) if self.bob else 0.0
            if self._pixmap is None:
                self._paint_heart(painter, lift)
            elif self._sticker and not self.round_frame:
                self._paint_sticker(painter, lift)
            else:
                self._paint_framed(painter)
        finally:
            painter.end()

    def _paint_heart(self, painter, lift):
        side = self.width()
        glow = QRadialGradient(QPointF(side / 2, side * 0.55), side * 0.5)
        glow.setColorAt(0.0, QColor(255, 95, 162, 90))
        glow.setColorAt(1.0, QColor(255, 95, 162, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QRectF(0, 0, side, side))
        box = QRectF(side * 0.2, side * 0.2 + lift, side * 0.6, side * 0.55)
        fill = QLinearGradient(box.topLeft(), box.bottomRight())
        fill.setColorAt(0.0, QColor("#ff6fae"))
        fill.setColorAt(1.0, QColor("#e2345e"))
        painter.setBrush(fill)
        painter.setPen(QPen(QColor("#1a1419"), max(2.0, side / 60)))
        painter.drawPath(heart_path(box))
        if side >= 120:
            painter.setPen(QColor("#b9a3b0"))
            font = QFont(painter.font())
            font.setPointSizeF(max(7.0, side / 26))
            painter.setFont(font)
            painter.drawText(QRectF(0, side * 0.8, side, side * 0.2), Qt.AlignmentFlag.AlignCenter,
                             "add your Teto pictures in data/theme")  # fmt: skip

    def _paint_sticker(self, painter, lift):
        side = self.width()
        shadow = QRadialGradient(QPointF(side / 2, side * 0.9), side * 0.45)
        shadow.setColorAt(0.0, QColor(255, 95, 162, 80))
        shadow.setColorAt(1.0, QColor(255, 95, 162, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow)
        painter.drawEllipse(QRectF(side * 0.1, side * 0.75, side * 0.8, side * 0.25))
        scaled = self._fit(side, side, Qt.AspectRatioMode.KeepAspectRatio)
        painter.drawPixmap(QPointF((side - scaled.width()) / 2, (side - scaled.height()) / 2 + lift), scaled)

    def _paint_framed(self, painter):
        side = self.width()
        ring = max(2.0, side / 50)
        box = QRectF(ring, ring, side - 2 * ring, side - 2 * ring)
        clip = QPainterPath()
        if self.round_frame:
            clip.addEllipse(box)
        else:
            clip.addRoundedRect(box, side * 0.14, side * 0.14)
        scaled = self._fit(box.width(), box.height(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        painter.save()
        painter.setClipPath(clip)
        painter.fillPath(clip, QColor("#ffffff"))
        # centred left-right, from the top (faces sit near the top of most pictures)
        painter.drawPixmap(QPointF(box.x() - (scaled.width() - box.width()) / 2, box.y()), scaled)
        painter.restore()
        painter.setPen(QPen(self.ring, ring))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(clip)


def _see_through(pixmap):
    """True when the picture's corners are transparent (a cut-out sticker)."""
    if pixmap.isNull() or not pixmap.hasAlphaChannel():
        return False
    image = pixmap.toImage()
    w, h = image.width() - 1, image.height() - 1
    return all(image.pixelColor(x, y).alpha() < 20 for x, y in ((0, 0), (w, 0), (0, h), (w, h)))


CARD_MS = 50  # the card and the small face redraw 20 times a second: the mouth moves 8 and the glitch 12 times
FRAME_SIZE = (452, 624)  # assets/ui/frame*.png: Dawid's frame with its shards and sparkles, calm and glitching
JITTER = {"frame_glitch2": 5, "frame_glitch4": -5}  # her picture and face jump sideways with these frames (units)
SCREEN = (111, 61, 240, 536)  # the dark screen inside it: x, y, width, height
FACE_SIZE = (720, 576)  # every assets/ui/face_*.png (the plate, and room for the mouth under it)
TWINKLES = (  # little stars around the card: x, y (in frame units), size, speed, start
    (424, 232, 9, 1.3, 0.0), (398, 468, 12, 0.9, 2.1), (60, 300, 8, 1.7, 4.0), (88, 196, 6, 1.1, 1.2),
    (372, 590, 7, 1.5, 3.3),
)  # fmt: skip


def star_path(center, size):
    """A four-point sparkle, like the ones on Dawid's frame."""
    x, y, thin = center.x(), center.y(), size * 0.22
    path = QPainterPath()
    path.moveTo(x, y - size)
    for px, py in ((x + thin, y - thin), (x + size, y), (x + thin, y + thin), (x, y + size), (x - thin, y + thin),
                   (x - size, y), (x - thin, y - thin)):  # fmt: skip
        path.lineTo(px, py)
    path.closeSubpath()
    return path


class TetoCard(_Animated):
    """The big card of the Home page: Dawid's frame, on its screen her mood picture, under it his face (alive: it
    blinks, talks, sleeps, gets angry: gui_core.face_name) and what she is doing in words. The frame glitches
    for half a second (his animation: gui_core.frame_name) whenever her state changes and now and then in between.
    It keeps the frame's shape at any size. Missing drawings (no assets/ui) only mean a plain border and no face."""

    def __init__(self, folder=None, parent=None):
        super().__init__(parent, CARD_MS)
        self.folder = Path(folder) if folder is not None else gui_core.UI_DIR
        self.state, self.color = "idle", QColor("#8a7480")
        self.label, self.detail = "Idle", ""
        self.path = None
        self._pixmap = None
        self._sticker = False
        self._pictures = {}  # path -> (pixmap, is it a sticker)
        self._art = {}  # name -> Dawid's drawing, or None when the file is missing
        self._scaled = {}  # (what, width, height, mode) -> the picture at that size (scaling every frame is slow)
        self._glitch_at = None  # phase() when the running glitch burst began
        self._next_glitch = gui_core.GLITCH_PAUSES[0] / 3  # the first one soon after the page opens
        self._bursts = 0
        self.setMinimumSize(QSize(204, 280))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    # -- what it shows -------------------------------------------------------------------------------------
    def set_image(self, path):
        if path == self.path:
            return
        self.path = path
        if path is None:
            self._pixmap, self._sticker = None, False
        else:
            if path not in self._pictures:
                pixmap = QPixmap(str(path))
                self._pictures[path] = (pixmap, _see_through(pixmap))
            self._pixmap, self._sticker = self._pictures[path]
            if self._pixmap.isNull():
                self._pixmap = None
        self.update()

    def set_state(self, state, color, label="", detail=""):
        if state != self.state:
            self.glitch()  # a change of state shows: the frame glitches
        self.state, self.color, self.label, self.detail = state, QColor(color), label, detail
        self.update()

    def glitch(self):
        """Start a glitch burst now."""
        self._glitch_at = self.phase()
        self._bursts += 1
        burst = len(gui_core.FRAME_GLITCH) / gui_core.GLITCH_FPS
        self._next_glitch = self._glitch_at + burst + gui_core.GLITCH_PAUSES[self._bursts % len(gui_core.GLITCH_PAUSES)]

    def frame(self):
        """The frame shown right now: (its name, the drawing or None). A missing glitch picture: the calm frame."""
        now = self.phase()
        if now >= self._next_glitch:
            self.glitch()
        name = "frame" if self._glitch_at is None else gui_core.frame_name(now - self._glitch_at)
        drawing = self.art(name)
        return (name, drawing) if drawing is not None else ("frame", self.art("frame"))

    def has_picture(self):
        return self._pixmap is not None

    def art(self, name):
        """Dawid's drawing assets/ui/<name>.png, or None."""
        if name not in self._art:
            pixmap = QPixmap(str(self.folder / f"{name}.png"))
            self._art[name] = None if pixmap.isNull() else pixmap
        return self._art[name]

    def face(self):
        """The face shown right now: (its name, the drawing or None)."""
        name = gui_core.face_name(self.state, self.phase())
        return name, self.art(f"face_{name}")

    def card_size(self, width, height):
        """The biggest size with the frame's shape that fits in width x height."""
        scale = max(0.1, min(width / FRAME_SIZE[0], height / FRAME_SIZE[1]))
        return QSize(int(FRAME_SIZE[0] * scale), int(FRAME_SIZE[1] * scale))

    # -- painting ------------------------------------------------------------------------------------------
    def _fit(self, key, pixmap, width, height, mode=Qt.AspectRatioMode.IgnoreAspectRatio):
        key = (key, int(width), int(height), mode)
        if key not in self._scaled:
            if len(self._scaled) > 60:  # a window dragged through many sizes
                self._scaled.clear()
            self._scaled[key] = pixmap.scaled(QSize(max(1, int(width)), max(1, int(height))), mode,
                                              Qt.TransformationMode.SmoothTransformation)  # fmt: skip
        return self._scaled[key]

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            self._paint(painter, self.phase())
        finally:
            painter.end()

    def _paint(self, painter, t):
        scale = min(self.width() / FRAME_SIZE[0], self.height() / FRAME_SIZE[1])
        left = (self.width() - FRAME_SIZE[0] * scale) / 2
        top = (self.height() - FRAME_SIZE[1] * scale) / 2

        def box(x, y, w, h):  # frame units -> this widget
            return QRectF(left + x * scale, top + y * scale, w * scale, h * scale)

        sx, sy, sw, sh = SCREEN
        frame_name, frame = self.frame()
        jump = JITTER.get(frame_name, 0)
        screen = box(sx - 2, sy - 2, sw + 4, sh + 4)  # a little under the border, whose inner edge is ragged
        back = QLinearGradient(screen.topLeft(), screen.bottomLeft())
        back.setColorAt(0.0, QColor("#150a11"))
        back.setColorAt(1.0, QColor("#3a1527"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(back)
        painter.drawRect(screen)
        glow = QRadialGradient(box(sx, sy + 290, sw, 10).center(), sw * scale * 0.75)
        tint = QColor(self.color)
        tint.setAlpha(int(46 + 30 * math.sin(t * 1.4)) if self.state != "idle" else 26)
        glow.setColorAt(0.0, tint)
        fade = QColor(self.color)
        fade.setAlpha(0)
        glow.setColorAt(1.0, fade)
        painter.save()
        painter.setClipRect(screen)
        painter.setBrush(glow)
        painter.drawRect(screen)
        self._paint_picture(painter, box(sx + 10 + jump, sy + 14, sw - 20, sw - 20), t)
        self._paint_face(painter, box(sx + 8 - jump, sy + 244, sw - 16, (sw - 16) * FACE_SIZE[1] / FACE_SIZE[0]))
        self._paint_words(painter, box(sx, sy + 432, sw, 84), scale)
        painter.restore()
        if frame is not None:
            painter.drawPixmap(box(0, 0, *FRAME_SIZE).topLeft(),
                               self._fit(frame_name, frame, FRAME_SIZE[0] * scale, FRAME_SIZE[1] * scale))  # fmt: skip
        else:  # no drawings: a plain border in her pink
            painter.setPen(QPen(QColor("#ff5fa2"), max(2.0, 4 * scale)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(screen, 8 * scale, 8 * scale)
        painter.setPen(Qt.PenStyle.NoPen)
        for x, y, size, speed, start in TWINKLES:
            shine = 0.5 + 0.5 * math.sin(t * speed + start)
            star = QColor("#ffffff") if size >= 8 else QColor("#ff8fbd")
            star.setAlpha(int(40 + 215 * shine * shine))
            painter.setBrush(star)
            painter.drawPath(star_path(box(x, y, 0, 0).topLeft(), size * scale * (0.7 + 0.3 * shine)))

    def _paint_picture(self, painter, area, t):
        side = area.width()
        if self._pixmap is None:  # no pictures yet: a heart
            heart = QRectF(area.x() + side * 0.2, area.y() + side * 0.2 + 3 * math.sin(t * 1.6), side * 0.6,
                           side * 0.55)  # fmt: skip
            fill = QLinearGradient(heart.topLeft(), heart.bottomRight())
            fill.setColorAt(0.0, QColor("#ff6fae"))
            fill.setColorAt(1.0, QColor("#e2345e"))
            painter.setBrush(fill)
            painter.setPen(QPen(QColor("#1a1419"), max(2.0, side / 60)))
            painter.drawPath(heart_path(heart))
            painter.setPen(QColor("#b9a3b0"))
            font = QFont(painter.font())
            font.setPixelSize(max(8, int(side / 17)))
            painter.setFont(font)
            painter.drawText(QRectF(area.x(), area.y() + side * 0.8, side, side * 0.2),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                             "add your Teto pictures in data/theme")  # fmt: skip
            painter.setPen(Qt.PenStyle.NoPen)
            return
        if self._sticker:  # a cut-out: it floats over the screen and bobs a little
            scaled = self._fit(self.path, self._pixmap, side, side, Qt.AspectRatioMode.KeepAspectRatio)
            painter.drawPixmap(QPointF(area.x() + (side - scaled.width()) / 2,
                                       area.y() + (side - scaled.height()) / 2 + 3 * math.sin(t * 1.6)), scaled)  # fmt: skip
            return
        clip = QPainterPath()  # a photo: rounded corners, a thin white edge
        clip.addRoundedRect(area, side * 0.07, side * 0.07)
        scaled = self._fit(self.path, self._pixmap, side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        painter.save()
        painter.setClipPath(clip, Qt.ClipOperation.IntersectClip)
        painter.fillPath(clip, QColor("#ffffff"))
        painter.drawPixmap(QPointF(area.x() - (scaled.width() - side) / 2, area.y()), scaled)
        painter.restore()
        painter.setPen(QPen(QColor(255, 255, 255, 215), max(1.5, side / 90)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(clip)
        painter.setPen(Qt.PenStyle.NoPen)

    def _paint_face(self, painter, area):
        name, drawing = self.face()
        if drawing is not None:
            painter.drawPixmap(area.topLeft(), self._fit(f"face_{name}", drawing, area.width(), area.height()))

    def _paint_words(self, painter, area, scale):
        font = QFont(self.font())
        font.setBold(True)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.5 * scale)
        size = max(9, int(25 * scale))
        font.setPixelSize(size)
        while size > 8 and QFontMetricsF(font).horizontalAdvance(self.label.upper()) > area.width() - 22 * scale:
            size -= 1  # "SOMETHING NEW" is wider than the screen at the full size
            font.setPixelSize(size)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        upper = QRectF(area.x(), area.y(), area.width(), area.height() * 0.5)
        painter.drawText(upper, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, self.label.upper())
        font.setBold(False)
        font.setPixelSize(max(8, int(13 * scale)))
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.4 * scale)
        painter.setFont(font)
        painter.setPen(QColor("#f7a8c0"))
        lower = QRectF(area.x() + 8 * scale, area.y() + area.height() * 0.54, area.width() - 16 * scale,
                       area.height() * 0.46)  # fmt: skip
        painter.drawText(lower, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
                         | Qt.TextFlag.TextWordWrap, self.detail)  # fmt: skip
        painter.setPen(Qt.PenStyle.NoPen)


class FaceView(_Animated):
    """Dawid's face alone, small (the Chat page: the message box is where you talk to her, so she looks at you from
    beside it: asleep when idle, blinking when awake, a stare while she thinks, a moving mouth while she talks).
    Hidden when the drawings are missing."""

    def __init__(self, width=100, height=80, folder=None, parent=None):
        super().__init__(parent, CARD_MS)
        self.folder = Path(folder) if folder is not None else gui_core.UI_DIR
        self.state = "idle"
        self._art = {}
        self._scaled = {}
        self.setFixedSize(QSize(width, height))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setToolTip("Teto. Her eyes show what she is doing.")
        self.setVisible(self.art("open") is not None)

    def set_state(self, state):
        if state != self.state:
            self.state = state
            self.update()

    def art(self, name):
        if name not in self._art:
            pixmap = QPixmap(str(self.folder / f"face_{name}.png"))
            self._art[name] = None if pixmap.isNull() else pixmap
        return self._art[name]

    def face(self):
        """The face shown right now: (its name, the drawing or None)."""
        name = gui_core.face_name(self.state, self.phase())
        return name, self.art(name)

    def paintEvent(self, _event):
        name, drawing = self.face()
        if drawing is None:
            return
        if name not in self._scaled:
            self._scaled[name] = drawing.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                Qt.TransformationMode.SmoothTransformation)  # fmt: skip
        scaled = self._scaled[name]
        painter = QPainter(self)
        try:
            painter.drawPixmap(QPointF((self.width() - scaled.width()) / 2, (self.height() - scaled.height()) / 2),
                               scaled)  # fmt: skip
        finally:
            painter.end()


class StatCard(QFrame):
    """A small card on the Home page: a title, a big value, one line of detail. Clicking it opens its page."""

    clicked = Signal()

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("statCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(2)
        self.title = _label(title.upper(), "statTitle")
        self.value = _label("", "statValue")
        self.detail = _label("", "statDetail")
        for widget in (self.title, self.value, self.detail):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(widget)

    def set_value(self, value, detail="", tone=""):
        self.value.setText(value)
        self.detail.setText(detail)
        if self.property("tone") != tone:
            self.setProperty("tone", tone)
            self.style().unpolish(self)
            self.style().polish(self)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class HomePage(QWidget):
    """The first page. `open_page(name)` switches pages; `toggle_voice()` presses the Chat page's Voice button."""

    CARD_SHARE = 0.43  # the card takes at most this much of the page's width
    CARD_SHARE_NARROW = 0.37  # ... of a page narrower than NARROW (the words beside it need the room)
    NARROW = 860

    def __init__(self, *, open_page, toggle_voice, parent=None):
        super().__init__(parent)
        self.open_page = open_page
        page = QHBoxLayout(self)
        page.setContentsMargins(20, 14, 24, 16)
        page.setSpacing(16)
        self.mascot = TetoCard()  # (the name from before the card: it still shows her mood picture)
        page.addWidget(self.mascot, 0, Qt.AlignmentFlag.AlignVCenter)
        layout = QVBoxLayout()
        layout.setSpacing(12)
        page.addLayout(layout, 1)

        hero = QFrame()
        hero.setObjectName("hero")
        words = QVBoxLayout(hero)
        words.setContentsMargins(20, 16, 20, 18)
        words.setSpacing(6)
        self.hello = _label("", "heroHello", wrap=True)
        words.addWidget(self.hello)
        status = QHBoxLayout()
        status.setSpacing(8)
        self.orb = Orb(22)
        status.addWidget(self.orb)
        self.state_label = _label("", "heroState", wrap=True)
        status.addWidget(self.state_label, 1)
        words.addLayout(status)
        self.quip = _label("", "heroQuip", wrap=True)
        words.addWidget(self.quip)
        words.addSpacing(8)
        buttons = QGridLayout()  # the main one on its own row: three in a row do not fit beside her card
        buttons.setSpacing(8)
        self.chat_button = QPushButton("Chat with Teto")
        self.chat_button.setObjectName("primary")
        self.chat_button.clicked.connect(lambda: open_page("Chat"))
        self.voice_button = QPushButton("Start listening")
        self.voice_button.setObjectName("heroButton")
        self.voice_button.setToolTip('Same as the Voice button on the Chat page: listen for "hey Teto"')
        self.voice_button.clicked.connect(toggle_voice)
        self.jobs_button = QPushButton("Chat jobs")
        self.jobs_button.setObjectName("heroButton")
        self.jobs_button.clicked.connect(lambda: open_page("Jobs"))
        for button in (self.chat_button, self.voice_button, self.jobs_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        buttons.addWidget(self.chat_button, 0, 0, 1, 2)
        buttons.addWidget(self.voice_button, 1, 0)
        buttons.addWidget(self.jobs_button, 1, 1)
        words.addLayout(buttons)
        layout.addWidget(hero)

        grid = QGridLayout()
        grid.setSpacing(12)
        self.cards = {}
        for column, (name, page) in enumerate((("Voice", "Chat"), ("Jobs", "Jobs"), ("Notifications", "Notifications"),
                                               ("Brain", "Models"))):  # fmt: skip
            card = StatCard(name)
            card.clicked.connect(lambda page=page: open_page(page))
            card.setToolTip(f"Open {page}")
            grid.addWidget(card, column // 2, column % 2)  # two by two: the column beside her card is narrow
            self.cards[name] = card
        layout.addLayout(grid)

        recent = QFrame()
        recent.setObjectName("card")
        box = QVBoxLayout(recent)
        box.setContentsMargins(18, 14, 18, 14)
        box.setSpacing(6)
        box.addWidget(_label("Latest in chat", "cardTitle"))
        self.recent = _label("", "recent", wrap=True)
        self.recent.setTextFormat(Qt.TextFormat.PlainText)
        self.recent.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.recent.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)  # it gives way first
        box.addWidget(self.recent, 1)
        layout.addWidget(recent, 1)
        self._quip_turn = 0
        self._quip_state = None
        self.show_recent([])

    def resizeEvent(self, event):
        """Her card is as tall as the page allows, never wider than CARD_SHARE of it."""
        super().resizeEvent(event)
        share = self.CARD_SHARE if self.width() >= self.NARROW else self.CARD_SHARE_NARROW
        self.mascot.setFixedSize(self.mascot.card_size(self.width() * share, self.height() - 30))

    def show_state(self, state, color, *, jobs=0, unread=0, voice_on=False, model="", hour=12, picture=None):
        label, detail = gui_core.state_text(state, jobs=jobs, unread=unread)
        self.hello.setText(gui_core.greeting(hour))
        self.orb.set_state(state, color)
        self.state_label.setText(f"{label}  ·  {detail}")
        if state != self._quip_state:  # a new line when her state changes, not at every refresh
            self._quip_state = state
            self._quip_turn += 1
            self.quip.setText(gui_core.quip(state, self._quip_turn))
        self.mascot.set_image(picture)
        self.mascot.set_state(state, color, label, detail)
        self.voice_button.setText("Stop listening" if voice_on else "Start listening")
        listening = state == "listening"
        self.cards["Voice"].set_value("Listening" if listening else ("On" if voice_on else "Off"),
                                      "say your command" if listening else ('say "hey Teto"' if voice_on
                                                                            else "press Start listening"),
                                      "on" if voice_on else "")  # fmt: skip
        self.cards["Jobs"].set_value(str(jobs) if jobs else "None", "running now" if jobs else "nothing running",
                                     "busy" if jobs else "")  # fmt: skip
        self.cards["Notifications"].set_value(str(unread) if unread else "All seen",
                                              "new for you" if unread else "nothing new",
                                              "alert" if unread else "")  # fmt: skip
        self.cards["Brain"].set_value(_short_model(model), "loaded model" if model else "not loaded yet", "")

    def show_recent(self, lines):
        shown = gui_core.recent_lines(lines, count=9)
        self.recent.setText("\n".join(shown) if shown else "Nothing yet. Say hi to her on the Chat page :)")


def _short_model(model):
    model = (model or "").strip()
    if not model or model == "...":
        return "—"
    return model if len(model) <= 18 else model[:17] + "…"
