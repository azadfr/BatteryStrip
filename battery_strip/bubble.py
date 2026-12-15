from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .constants import DETAIL_FONT_PX
from .models import DeviceReading
from .winapi import Rect as WinRect, set_clickthrough_topmost


class BatteryBubble(QWidget):
    def __init__(self):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                 Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus |
                 Qt.WindowType.WindowTransparentForInput)
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.lines: list[str] = []
        self._font = QFont("Segoe UI")
        self._font.setPixelSize(DETAIL_FONT_PX)
        self._font.setWeight(QFont.Weight.DemiBold)
        self._line_height = 18
        self._padding_x = 10
        self._padding_y = 7

    def show_for(self, kind: str, reading: DeviceReading, config: dict[str, Any],
                 item_rect: QRectF, cursor: tuple[int, int] | None, screen: WinRect) -> None:
        label = reading.bubble_title()
        status = reading.status_text(enabled=True)
        lines = [f"{label} · {status}"]
        if config.get("bubble_extra_info", False):
            extra = reading.detail or reading.source
            if reading.estimated and extra and "估算" not in extra:
                extra += "（估算）"
            if extra:
                lines.append(extra)
            elif reading.transport:
                lines.append(reading.transport)
        last_read = config.get("show_last_read", {})
        if kind in ("mouse", "keyboard") and last_read.get(kind, False):
            if reading.timestamp:
                stamp = datetime.fromtimestamp(reading.timestamp).strftime("%H:%M:%S")
                lines.append(f"上次读数：{stamp}")
            else:
                lines.append("上次读数：暂无")
        changed = self.lines != lines
        if changed:
            self.lines = lines
            self._resize_to_text()

        if config.get("bubble_follow_mouse", False) and cursor:
            x = cursor[0] + 14
            y = cursor[1] - self.height() - 12
        else:
            x = int(item_rect.center().x() - self.width() / 2)
            y = int(item_rect.top() - self.height() - 6)
            if y < screen.top + 2:
                y = int(item_rect.bottom() + 6)

        x = max(screen.left + 2, min(x, screen.right - self.width() - 2))
        y = max(screen.top + 2, min(y, screen.bottom - self.height() - 2))
        position = QPoint(x, y)
        if self.pos() != position:
            self.move(position)
        if not self.isVisible():
            self.show()
            self.raise_()
            set_clickthrough_topmost(int(self.winId()))
            self.update()
        elif changed:
            self.update()

    def _resize_to_text(self) -> None:
        metrics = QFontMetrics(self._font)
        width = max((metrics.horizontalAdvance(line) for line in self.lines), default=40)
        height = self._padding_y * 2 + max(1, len(self.lines)) * self._line_height
        self.setFixedSize(width + self._padding_x * 2, height)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        painter.setPen(QPen(QColor(255, 255, 255, 50), 1))
        painter.setBrush(QColor(24, 27, 32, 238))
        painter.drawRoundedRect(rect, 7, 7)
        painter.setFont(self._font)
        painter.setPen(QColor("#FFFFFF"))
        y = self._padding_y + QFontMetrics(self._font).ascent()
        for index, line in enumerate(self.lines):
            if index:
                painter.setPen(QColor("#C6CBD2"))
            painter.drawText(self._padding_x, y, line)
            y += self._line_height
        painter.end()
