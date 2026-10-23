"""gui_icons.py - the small line icons of the window's rail, drawn with QPainter (no image files to ship).

    icon("Chat", dim="#a39aa6", bright="#ece6ea")   # a QIcon: dim normally, bright when checked or hovered

Each drawing works on a 20 x 20 grid with round line ends, in the spirit of the rest of the window: plain lines,
no fills, so they read well on the dark rail at any scale (the pixmap is drawn at twice the size for sharp edges).
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)

SIZE = 20
SCALE = 2  # drawn at 40 x 40 and shown at 20 x 20: sharp on high-DPI screens too


def _chat(painter):  # a speech bubble
    path = QPainterPath()
    path.addRoundedRect(QRectF(3, 3.5, 14, 10), 3, 3)
    painter.drawPath(path)
    painter.drawPolyline(QPolygonF([QPointF(7, 13.5), QPointF(5.5, 17), QPointF(10.5, 13.5)]))


def _jobs(painter):  # a console: the jobs are scripts that run on their own
    path = QPainterPath()
    path.addRoundedRect(QRectF(2.5, 4, 15, 12), 2.5, 2.5)
    painter.drawPath(path)
    painter.drawPolyline(QPolygonF([QPointF(6, 8), QPointF(8.5, 10), QPointF(6, 12)]))
    painter.drawLine(QPointF(10.5, 12), QPointF(14, 12))


def _memory(painter):  # a little database
    painter.drawEllipse(QRectF(4, 2.5, 12, 4.5))
    painter.drawLine(QPointF(4, 4.75), QPointF(4, 15.25))
    painter.drawLine(QPointF(16, 4.75), QPointF(16, 15.25))
    painter.drawArc(QRectF(4, 7.75, 12, 4.5), 180 * 16, 180 * 16)
    painter.drawArc(QRectF(4, 13, 12, 4.5), 180 * 16, 180 * 16)


def _models(painter):  # a chip
    path = QPainterPath()
    path.addRoundedRect(QRectF(5, 5, 10, 10), 2, 2)
    painter.drawPath(path)
    painter.drawRect(QRectF(8, 8, 4, 4))
    for at in (7.5, 10, 12.5):
        painter.drawLine(QPointF(at, 2.5), QPointF(at, 5))
        painter.drawLine(QPointF(at, 15), QPointF(at, 17.5))
        painter.drawLine(QPointF(2.5, at), QPointF(5, at))
        painter.drawLine(QPointF(15, at), QPointF(17.5, at))


def _stacks(painter):  # layers: the AI team
    painter.drawPolygon(QPolygonF([QPointF(10, 3), QPointF(17, 6.5), QPointF(10, 10), QPointF(3, 6.5)]))
    painter.drawPolyline(QPolygonF([QPointF(3, 10), QPointF(10, 13.5), QPointF(17, 10)]))
    painter.drawPolyline(QPolygonF([QPointF(3, 13.5), QPointF(10, 17), QPointF(17, 13.5)]))


def _settings(painter):  # three sliders
    for y, knob in ((5, 7), (10, 13), (15, 9)):
        painter.drawLine(QPointF(3, y), QPointF(knob - 2.2, y))
        painter.drawLine(QPointF(knob + 2.2, y), QPointF(17, y))
        painter.drawEllipse(QPointF(knob, y), 2.2, 2.2)


def _notifications(painter):  # a bell
    path = QPainterPath()
    path.moveTo(4.5, 14.5)
    path.cubicTo(6, 13, 6, 11, 6, 8.5)
    path.cubicTo(6, 5.5, 8, 4, 10, 4)
    path.cubicTo(12, 4, 14, 5.5, 14, 8.5)
    path.cubicTo(14, 11, 14, 13, 15.5, 14.5)
    path.closeSubpath()
    painter.drawPath(path)
    painter.drawLine(QPointF(10, 2.2), QPointF(10, 4))
    painter.drawArc(QRectF(8.2, 15.2, 3.6, 2.8), 180 * 16, 180 * 16)


def _home(painter):  # a little house with a heart in the door
    painter.drawPolyline(QPolygonF([QPointF(2.5, 9.5), QPointF(10, 3), QPointF(17.5, 9.5)]))
    painter.drawPolyline(QPolygonF([QPointF(4.5, 8), QPointF(4.5, 17), QPointF(15.5, 17), QPointF(15.5, 8)]))
    heart = QPainterPath()
    heart.moveTo(10, 14.6)
    heart.cubicTo(6.8, 12.4, 7.4, 9.4, 10, 10.9)
    heart.cubicTo(12.6, 9.4, 13.2, 12.4, 10, 14.6)
    painter.drawPath(heart)


DRAWINGS = {
    "Home": _home,
    "Chat": _chat,
    "Jobs": _jobs,
    "Memory": _memory,
    "Models": _models,
    "AI Stacks": _stacks,
    "Notifications": _notifications,
    "Settings": _settings,
}


def pixmap(name, color):
    """The drawing for one page in one colour (a transparent QPixmap). KeyError for an unknown name."""
    draw = DRAWINGS[name]
    image = QPixmap(SIZE * SCALE, SIZE * SCALE)
    image.setDevicePixelRatio(SCALE)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        draw(painter)
    finally:
        painter.end()
    return image


def icon(name, *, dim, bright):
    """A QIcon for a checkable rail button: dim normally, bright when hovered or checked."""
    result = QIcon()
    result.addPixmap(pixmap(name, dim), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(pixmap(name, bright), QIcon.Mode.Active, QIcon.State.Off)
    result.addPixmap(pixmap(name, bright), QIcon.Mode.Normal, QIcon.State.On)
    result.addPixmap(pixmap(name, bright), QIcon.Mode.Active, QIcon.State.On)
    return result
