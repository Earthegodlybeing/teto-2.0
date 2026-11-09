"""gui_home.py - the Teto look: the status orb, her picture, and the Home page (PySide6 widgets).

    Orb(28)                      a glowing ball that shows what Teto does: set_state("listening", "#ff3d6a")
    Mascot(220)                  her picture for the current mood (Dawid's own files in data/theme/); a plain
                                 heart when there are none. set_image(path)
    StatCard("Voice", on_click)  a small clickable card: set_value("Listening", "say your command")
    HomePage(window)             the first page: greeting, her picture, what she is doing, four cards, the latest chat

Dawid 2026-10-23: "remake the gui so it looks better", Teto-themed, with a Home page and a status orb, from his
reference pictures. Which state wins and which picture goes with it is decided in gui_core (teto_state,
mood_image), so it is tested without Qt. Pictures: data/theme/idle.png, thinking.png, playful.png (also happy,
listening, speaking, working, alert, ready); a picture with a see-through background is drawn as a sticker, any
other one in a rounded frame. The animations run only while the widget is on screen.
"""
import math
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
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

    def __init__(self, parent=None):
        super().__init__(parent)
        self._started = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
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

    def __init__(self, *, open_page, toggle_voice, parent=None):
        super().__init__(parent)
        self.open_page = open_page
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(14)

        hero = QFrame()
        hero.setObjectName("hero")
        row = QHBoxLayout(hero)
        row.setContentsMargins(22, 18, 26, 18)
        row.setSpacing(22)
        self.mascot = Mascot(220)
        row.addWidget(self.mascot, 0, Qt.AlignmentFlag.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(6)
        words.addStretch(1)
        self.hello = _label("", "heroHello")
        words.addWidget(self.hello)
        status = QHBoxLayout()
        status.setSpacing(8)
        self.orb = Orb(22)
        status.addWidget(self.orb)
        self.state_label = _label("", "heroState")
        status.addWidget(self.state_label)
        status.addStretch(1)
        words.addLayout(status)
        self.quip = _label("", "heroQuip", wrap=True)
        words.addWidget(self.quip)
        words.addSpacing(10)
        buttons = QHBoxLayout()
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
            buttons.addWidget(button)
        buttons.addStretch(1)
        words.addLayout(buttons)
        words.addStretch(1)
        row.addLayout(words, 1)
        layout.addWidget(hero)

        grid = QGridLayout()
        grid.setSpacing(12)
        self.cards = {}
        for column, (name, page) in enumerate((("Voice", "Chat"), ("Jobs", "Jobs"), ("Notifications", "Notifications"),
                                               ("Brain", "Models"))):  # fmt: skip
            card = StatCard(name)
            card.clicked.connect(lambda page=page: open_page(page))
            card.setToolTip(f"Open {page}")
            grid.addWidget(card, 0, column)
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
        box.addWidget(self.recent, 1)
        layout.addWidget(recent, 1)
        self._quip_turn = 0
        self._quip_state = None
        self.show_recent([])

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
