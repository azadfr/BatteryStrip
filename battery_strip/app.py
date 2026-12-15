from __future__ import annotations

import ctypes
import logging
import sys
import time
from ctypes import wintypes
from typing import Any

from PySide6.QtCore import QObject, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QAction, QColor, QCursor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QMenu, QMessageBox,
                               QSystemTrayIcon, QWidget)

from .autostart import set_autostart
from .bubble import BatteryBubble
from .collectors import FastCollector
from .config import ConfigStore
from .constants import APP_NAME, DEVICE_ORDER, HOST_WINDOW_TITLE, WM_APP_ACTIVATE_SETTINGS
from .models import DeviceReading, empty_readings, merge_fast_readings, merge_slow_readings
from .overlay import BatteryOverlay
from .settings import SettingsDialog
from .snapshot import save_snapshot
from .slow_worker import AudioDiscoveryWorker, SlowDiscoveryWorker
from .winapi import get_last_input_idle_seconds, get_taskbar_layout, is_fullscreen_foreground


from PySide6.QtCore import QThread


class FastWorker(QThread):
    result_ready = Signal(dict, float)

    def __init__(self, collector: FastCollector, previous: dict[str, DeviceReading], parent=None):
        super().__init__(parent)
        self.collector = collector
        self.previous = previous
        self.started_at = time.time()

    def run(self) -> None:
        try:
            self.result_ready.emit(self.collector.collect(self.previous), self.started_at)
        except Exception:
            logging.getLogger("battery_strip").exception("fast collector failed")


class _MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD), ("pt_x", wintypes.LONG), ("pt_y", wintypes.LONG)]


class HostWindow(QWidget):
    activate_requested = Signal()

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool)
        self.setWindowTitle(HOST_WINDOW_TITLE)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.winId()  # Create the HWND before the second process can signal us.

    def nativeEvent(self, event_type, message):  # noqa: N802
        try:
            msg = ctypes.cast(int(message), ctypes.POINTER(_MSG)).contents
            if int(msg.message) == WM_APP_ACTIVATE_SETTINGS:
                self.activate_requested.emit()
                return True, 0
        except Exception:
            pass
        return False, 0


class BatteryStripController(QObject):
    def __init__(self, app: QApplication, store: ConfigStore,
                 readings: dict[str, DeviceReading], show_settings: bool = False):
        super().__init__(app)
        self.app = app
        self.store = store
        self.logger = logging.getLogger("battery_strip")
        self.readings = readings or empty_readings()
        self.collector = FastCollector()
        self.fast_worker: FastWorker | None = None
        self.slow_worker: SlowDiscoveryWorker | None = None
        self.audio_worker = AudioDiscoveryWorker(self)
        self.audio_worker.result_ready.connect(self._on_audio_result, Qt.ConnectionType.QueuedConnection)
        self._audio_generation = 0
        self._fast_due = 0.0
        self._slow_due = 0.0
        self._pending_slow_refresh = False
        self._was_fullscreen = False
        self._was_idle = False
        self._hover_kind: str | None = None
        self._last_cursor: tuple[int, int] | None = None
        self._last_bubble_cursor: tuple[int, int] | None = None
        self._autostart_applied = bool(self.store.data.get("autostart", False))

        self.overlay = BatteryOverlay(self.store.data, self.readings)
        self.overlay.reposition()
        self.overlay.show()
        self.overlay.raise_()
        self.overlay.reposition()

        self.bubble = BatteryBubble()
        # The overlay is click-through, so QWidget mouse events are not reliable.
        # Qt's global cursor coordinates already match Qt widget geometry. A
        # small polling timer avoids low-level hooks and DPI double conversion.
        self.hover_timer = QTimer(self)
        self.hover_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.hover_timer.setInterval(150)
        self.hover_timer.timeout.connect(self._poll_hover)
        self.hover_timer.start()

        self.settings: SettingsDialog | None = None

        self.host = HostWindow()
        self.host.activate_requested.connect(self.open_settings)

        self.tray = QSystemTrayIcon(self._make_tray_icon(), self)
        menu = QMenu()
        self.tray_menu = menu
        settings_action = QAction("设置", menu)
        settings_action.triggered.connect(self.open_settings)
        quit_action = QAction("退出", menu)
        quit_action.triggered.connect(self.app.quit)
        menu.addAction(settings_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

        self.tick_timer = QTimer(self)
        self.tick_timer.setInterval(500)
        self.tick_timer.timeout.connect(self._tick)
        self.tick_timer.start()

        self.position_timer = QTimer(self)
        self.position_timer.setInterval(2000)
        self.position_timer.timeout.connect(self._reposition)
        self.position_timer.start()

        self.app.aboutToQuit.connect(self.shutdown)
        self.audio_worker.start()
        self._tick()
        if show_settings:
            QTimer.singleShot(0, self.open_settings)

    def _make_tray_icon(self) -> QIcon:
        pixmap = QPixmap(32, 32)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#FFFFFF"), 2.2))
        painter.setBrush(QColor("#303741"))
        painter.drawRoundedRect(6, 7, 19, 18, 4, 4)
        painter.setBrush(QColor("#FFC400"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(10, 11, 11, 10, 2, 2)
        painter.end()
        return QIcon(pixmap)

    def _tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_settings()

    def open_settings(self) -> None:
        if self.settings is None:
            self.settings = SettingsDialog(self.store, self._on_config_changed)
        self.settings.set_readings(self.readings)
        self.settings.show()
        self.settings.raise_()
        self.settings.activateWindow()

    def _on_config_changed(self) -> bool:
        cfg = self.store.data
        requested_autostart = bool(cfg.get("autostart", False))
        if requested_autostart != self._autostart_applied:
            try:
                set_autostart(requested_autostart)
                self._autostart_applied = requested_autostart
                self.logger.info("autostart changed: %s", requested_autostart)
            except Exception as exc:
                self.logger.exception("autostart update failed")
                self.store.set("autostart", self._autostart_applied)
                QMessageBox.warning(self.settings, APP_NAME, f"开机自启设置失败：\n{exc}")
                return False
        self.overlay.apply_config(cfg)
        self.overlay.reposition()
        interval = max(10, min(300, int(cfg.get("refresh_interval", 60))))
        self._fast_due = time.monotonic() + interval
        self._slow_due = self._fast_due
        self._configure_audio(not self._was_fullscreen and not self._was_idle)
        if self.settings is not None:
            self.settings.set_readings(self.readings)
        self._refresh_hover_bubble()
        return True

    def _start_fast_collection(self) -> None:
        if self.fast_worker is not None:
            return
        worker = FastWorker(self.collector, dict(self.readings), self)
        self.fast_worker = worker
        worker.result_ready.connect(self._on_fast_result, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self._fast_finished, Qt.ConnectionType.QueuedConnection)
        worker.start()

    @Slot()
    def _fast_finished(self) -> None:
        worker = self.sender()
        if self.fast_worker is worker:
            self.fast_worker = None
        worker.deleteLater()

    def _start_slow_collection(self) -> None:
        if self.slow_worker is not None:
            return
        worker = SlowDiscoveryWorker(self)
        self.slow_worker = worker
        worker.result_ready.connect(self._on_slow_result, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self._slow_finished, Qt.ConnectionType.QueuedConnection)
        worker.start()

    @Slot()
    def _slow_finished(self) -> None:
        worker = self.sender()
        if self.slow_worker is worker:
            self.slow_worker = None
        worker.deleteLater()
        if self._pending_slow_refresh and not self._was_fullscreen and not self._was_idle:
            self._pending_slow_refresh = False
            self._start_slow_collection()

    @Slot(dict, float)
    def _on_fast_result(self, readings: dict[str, DeviceReading], started_at: float) -> None:
        if self._was_fullscreen or self._was_idle or self.sender() is not self.fast_worker:
            return
        self.readings = merge_fast_readings(self.readings, readings, started_at)
        self._apply_readings()

    @Slot(dict)
    def _on_slow_result(self, result: dict[str, Any]) -> None:
        if self._was_fullscreen or self._was_idle or self.sender() is not self.slow_worker:
            self.logger.info("slow result ignored (paused or superseded)")
            return
        self.readings = merge_slow_readings(self.readings, result)
        self._apply_readings()

    def _configure_audio(self, active: bool) -> None:
        interval = self.store.data.get("refresh_interval", 60)
        self._audio_generation = self.audio_worker.configure(active, interval)

    @Slot(dict, int)
    def _on_audio_result(self, result, generation):
        if self._was_fullscreen or self._was_idle or generation != self._audio_generation:
            return
        self.readings = merge_slow_readings(self.readings, result)
        self.logger.info("audio applied: %s (%s)", self.readings["headset"].status_text(),
                         self.readings["headset"].name or "-")
        self._apply_readings()

    def _apply_readings(self) -> None:
        self.overlay.set_readings(self.readings)
        self.overlay.reposition()
        if self.settings is not None:
            self.settings.set_readings(self.readings)
        save_snapshot(self.readings)
        self._refresh_hover_bubble()

    def _tick(self) -> None:
        fullscreen = is_fullscreen_foreground()
        if fullscreen:
            if not self._was_fullscreen:
                self._was_fullscreen = True
                self._configure_audio(False)
                self.overlay.hide()
                self.bubble.hide()
                self._hover_kind = None
                self._last_bubble_cursor = None
                self._last_cursor = None
                self.hover_timer.stop()
                if self.slow_worker and self.slow_worker.isRunning():
                    self.slow_worker.requestInterruption()
                self.logger.info("fullscreen detected; overlay and collection paused")
            return

        idle = get_last_input_idle_seconds() >= 300.0
        if self._was_fullscreen:
            self._was_fullscreen = False
            self.overlay.show()
            self.overlay.reposition()
            self.hover_timer.start()
            self.logger.info("fullscreen ended")
            if idle:
                self._was_idle = True
                return
            self._force_refresh()
            return

        if idle:
            self._was_idle = True
            self._configure_audio(False)
            if self.slow_worker and self.slow_worker.isRunning():
                self.slow_worker.requestInterruption()
            return
        if self._was_idle:
            self._was_idle = False
            self._force_refresh()
            return

        self._configure_audio(True)
        now = time.monotonic()
        interval = max(10, min(300, int(self.store.data.get("refresh_interval", 60))))
        if now >= self._fast_due:
            self._fast_due = now + interval
            self._start_fast_collection()
        if now >= self._slow_due:
            self._slow_due = now + interval
            self._start_slow_collection()

    def _force_refresh(self) -> None:
        self._configure_audio(True)
        self._fast_due = time.monotonic() + max(10, int(self.store.data.get("refresh_interval", 60)))
        self._slow_due = self._fast_due
        self._start_fast_collection()
        if self.slow_worker is not None:
            self._pending_slow_refresh = True
        else:
            self._pending_slow_refresh = False
            self._start_slow_collection()

    def _reposition(self) -> None:
        if self.overlay.isVisible():
            before = self.overlay.geometry()
            self.overlay.reposition()
            if self.overlay.geometry() != before:
                self._refresh_hover_bubble()

    def _poll_hover(self, force: bool = False) -> None:
        if self._was_fullscreen or not self.overlay.isVisible():
            if self.bubble.isVisible():
                self.bubble.hide()
            self._hover_kind = None
            self._last_cursor = None
            self._last_bubble_cursor = None
            return
        point = QCursor.pos()
        x, y = point.x(), point.y()
        cursor = (x, y)
        if not force and cursor == self._last_cursor:
            return
        self._last_cursor = cursor
        hit = self.overlay.hit_test(x, y)
        if not hit:
            self._hover_kind = None
            self._last_bubble_cursor = None
            if self.bubble.isVisible():
                self.bubble.hide()
            return
        kind, item_rect = hit
        follow = bool(self.store.data.get("bubble_follow_mouse", False))
        anchor = self._last_bubble_cursor
        if (force or kind != self._hover_kind or not self.bubble.isVisible()
                or (follow and (anchor is None or abs(x - anchor[0]) + abs(y - anchor[1]) >= 12))):
            self._hover_kind = kind
            self._last_bubble_cursor = cursor
            self._show_bubble(kind, item_rect, cursor)

    def _show_bubble(self, kind: str, item_rect, cursor: tuple[int, int] | None) -> None:
        layout = get_taskbar_layout(self.overlay.width())
        reading = self.readings.get(kind, DeviceReading(kind))
        self.bubble.show_for(kind, reading, self.store.data, item_rect, cursor, layout.screen)

    def _refresh_hover_bubble(self) -> None:
        # A layout/readings change may move the slot under a stationary cursor.
        self._poll_hover(force=True)

    def shutdown(self) -> None:
        self._pending_slow_refresh = False
        self.audio_worker.stop()
        self.hover_timer.stop()
        self.bubble.hide()
        self.overlay.hide()
        self.tray.hide()
        # Workers are independent and bounded; wait briefly so Qt never destroys
        # a running QThread object during normal shutdown.
        if self.fast_worker and self.fast_worker.isRunning():
            self.fast_worker.wait(1500)
        if self.slow_worker and self.slow_worker.isRunning():
            self.slow_worker.requestInterruption()
            self.slow_worker.wait(17000)
        if self.audio_worker.isRunning():
            self.audio_worker.wait()
