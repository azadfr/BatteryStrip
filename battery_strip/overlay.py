from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .constants import (DETAIL_FONT_PX, ICON_PX, ICON_TEXT_GAP, ITEM_GAP,
                        LEFT_PADDING, PERCENT_FONT_PX, RIGHT_PADDING)
from .icons import draw_device_icon
from .models import DeviceReading, empty_readings
from .winapi import get_taskbar_layout, set_clickthrough_topmost


class BatteryOverlay(QWidget):
    def __init__(self, config: dict[str, Any], readings: dict[str, DeviceReading]):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool |
                 Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setObjectName("BatteryStripOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.config = config
        self.readings = readings or empty_readings()
        self._items: list[dict[str, Any]] = []
        self._content_width = 0
        self._taskbar_height = 40
        self._rebuild_layout()
        self.resize(self._content_width, self._taskbar_height)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        set_clickthrough_topmost(int(self.winId()))

    def apply_config(self, config: dict[str, Any]) -> None:
        self.config = config
        self._rebuild_layout()
        self.resize(self._content_width, self._taskbar_height)
        self.update()

    def set_readings(self, readings: dict[str, DeviceReading]) -> None:
        self.readings = readings
        self._rebuild_layout()
        self.resize(self._content_width, self._taskbar_height)
        self.update()

    def _visible_kinds(self) -> list[str]:
        order = self.config.get("order", list(self.readings))
        enabled = self.config.get("enabled", {})
        only_connected = bool(self.config.get("controllers_only_when_connected", False))
        visible: list[str] = []
        for kind in order:
            if not enabled.get(kind, True):
                continue
            reading = self.readings.get(kind, DeviceReading(kind))
            if only_connected and kind in ("xbox", "ds5") and not reading.connected:
                continue
            visible.append(kind)
        return visible

    def _text_font(self) -> QFont:
        font = QFont("Segoe UI")
        font.setPixelSize(PERCENT_FONT_PX)
        font.setBold(True)
        return font

    def _rebuild_layout(self) -> None:
        font = self._text_font()
        metrics = QFontMetricsF(font)
        visible = self._visible_kinds()
        items: list[dict[str, Any]] = []
        x = float(LEFT_PADDING)
        for index, kind in enumerate(visible):
            reading = self.readings.get(kind, DeviceReading(kind))
            text = reading.strip_text()
            text_width = metrics.horizontalAdvance(text) + 3.0  # protect glyph overhang
            item_width = ICON_PX + ICON_TEXT_GAP + text_width
            item_rect = QRectF(x, 0, item_width, max(28, self._taskbar_height))
            icon_rect = QRectF(x, 0, ICON_PX, ICON_PX)
            text_x = x + ICON_PX + ICON_TEXT_GAP
            items.append({
                "kind": kind,
                "rect": item_rect,
                "icon": icon_rect,
                "text": text,
                "text_x": text_x,
                "text_width": text_width,
                "reading": reading,
            })
            x += item_width
            if index != len(visible) - 1:
                x += ITEM_GAP
        self._content_width = max(LEFT_PADDING + RIGHT_PADDING, int(round(x + RIGHT_PADDING)))
        self._items = items

    def set_taskbar_height(self, height: int) -> None:
        height = max(28, int(height))
        if height == self._taskbar_height:
            return
        self._taskbar_height = height
        self._rebuild_layout()
        self.resize(self._content_width, self._taskbar_height)
        self.update()

    def reposition(self) -> None:
        layout = get_taskbar_layout(self._content_width)
        self._taskbar_height = layout.height
        self._rebuild_layout()
        self.setGeometry(layout.x, layout.y, self._content_width, self._taskbar_height)
        if self.isVisible():
            set_clickthrough_topmost(int(self.winId()))

    def hit_test(self, global_x: int, global_y: int) -> tuple[str, QRectF] | None:
        local_x = global_x - self.x()
        local_y = global_y - self.y()
        for item in self._items:
            if item["rect"].contains(local_x, local_y):
                r = item["rect"]
                global_rect = QRectF(r.x() + self.x(), r.y() + self.y(), r.width(), r.height())
                return item["kind"], global_rect
        return None

    def item_rect_for(self, kind: str) -> QRectF | None:
        for item in self._items:
            if item["kind"] == kind:
                r = item["rect"]
                return QRectF(r.x() + self.x(), r.y() + self.y(), r.width(), r.height())
        return None

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        font = self._text_font()
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        baseline = (self.height() - metrics.height()) / 2.0 + metrics.ascent()
        icon_y = (self.height() - ICON_PX) / 2.0

        for item in self._items:
            kind = item["kind"]
            icon_rect = item["icon"]
            icon_rect.moveTop(icon_y)
            draw_device_icon(painter, kind, icon_rect)
            reading: DeviceReading = item["reading"]
            color = QColor("#FFFFFF")
            low_outline = False
            if reading.percent is not None:
                if reading.percent < 15:
                    color = QColor("#FFC400")
                    low_outline = bool(self.config.get("low_battery_outline", True))
                elif reading.percent < 20:
                    color = QColor("#FFC400")
                elif reading.percent <= 50:
                    color = QColor("#FF9F43")
            path = QPainterPath()
            path.addText(item["text_x"], baseline, font, item["text"])
            if low_outline:
                painter.setPen(QPen(QColor("#FFC400"), 1.0))
                painter.setBrush(QColor("#FFC400"))
                painter.drawPath(path)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawPath(path)
        painter.end()
