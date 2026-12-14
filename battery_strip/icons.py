from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

WHITE = QColor("#FFFFFF")


def _pen() -> QPen:
    pen = QPen(WHITE, 1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def draw_device_icon(p: QPainter, kind: str, rect: QRectF) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(_pen())
    p.setBrush(Qt.BrushStyle.NoBrush)
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()

    if kind == "mouse":
        body = QRectF(x + w * .22, y + h * .04, w * .56, h * .92)
        p.drawRoundedRect(body, w * .27, w * .27)
        p.drawLine(x + w * .50, y + h * .08, x + w * .50, y + h * .39)
        p.drawLine(x + w * .50, y + h * .22, x + w * .50, y + h * .32)
    elif kind == "keyboard":
        body = QRectF(x + w * .04, y + h * .20, w * .92, h * .62)
        p.drawRoundedRect(body, 2.3, 2.3)
        for row in range(2):
            yy = y + h * (.39 + row * .20)
            for col in range(5):
                xx = x + w * (.19 + col * .155)
                p.drawPoint(int(xx), int(yy))
        p.drawLine(x + w * .31, y + h * .72, x + w * .69, y + h * .72)
    elif kind in ("xbox", "ds5"):
        path = QPainterPath()
        path.moveTo(x + w * .20, y + h * .30)
        path.cubicTo(x + w * .10, y + h * .27, x + w * .08, y + h * .56, x + w * .14, y + h * .82)
        path.cubicTo(x + w * .18, y + h * .98, x + w * .32, y + h * .88, x + w * .40, y + h * .70)
        path.lineTo(x + w * .60, y + h * .70)
        path.cubicTo(x + w * .68, y + h * .88, x + w * .82, y + h * .98, x + w * .86, y + h * .82)
        path.cubicTo(x + w * .92, y + h * .56, x + w * .90, y + h * .27, x + w * .80, y + h * .30)
        path.cubicTo(x + w * .66, y + h * .34, x + w * .62, y + h * .40, x + w * .50, y + h * .40)
        path.cubicTo(x + w * .38, y + h * .40, x + w * .34, y + h * .34, x + w * .20, y + h * .30)
        p.drawPath(path)
        # D-pad
        cx, cy = x + w * .30, y + h * .57
        p.drawLine(cx - w * .10, cy, cx + w * .10, cy)
        p.drawLine(cx, cy - h * .12, cx, cy + h * .12)
        # Face buttons
        p.drawEllipse(QRectF(x + w * .67, y + h * .48, w * .08, h * .08))
        p.drawEllipse(QRectF(x + w * .76, y + h * .58, w * .08, h * .08))
        if kind == "ds5":
            p.drawRoundedRect(QRectF(x + w * .43, y + h * .48, w * .14, h * .08), 1.5, 1.5)
            p.drawLine(x + w * .50, y + h * .48, x + w * .50, y + h * .56)
        else:
            p.drawEllipse(QRectF(x + w * .45, y + h * .48, w * .10, h * .10))
    elif kind == "headset":
        arc = QRectF(x + w * .12, y + h * .06, w * .76, h * .84)
        p.drawArc(arc, 0, 180 * 16)
        p.drawRoundedRect(QRectF(x + w * .09, y + h * .46, w * .22, h * .39), 2.2, 2.2)
        p.drawRoundedRect(QRectF(x + w * .69, y + h * .46, w * .22, h * .39), 2.2, 2.2)
    elif kind == "microphone":
        capsule = QRectF(x + w * .34, y + h * .03, w * .32, h * .60)
        p.drawRoundedRect(capsule, w * .16, w * .16)
        p.drawArc(QRectF(x + w * .19, y + h * .25, w * .62, h * .55), 180 * 16, 180 * 16)
        p.drawLine(x + w * .50, y + h * .80, x + w * .50, y + h * .94)
        p.drawLine(x + w * .33, y + h * .94, x + w * .67, y + h * .94)

    p.restore()
