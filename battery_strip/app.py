from __future__ import annotations

import ctypes
import logging
import sys
import time
from ctypes import wintypes
from typing import Any

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QMenu, QMessageBox,
                               QSystemTrayIcon, QWidget)

from .autostart import set_autostart
from .bubble import BatteryBubble
from .collectors import FastCollector
from .config import ConfigStore
from .constants import APP_NAME, DEVICE_ORDER, HOST_WINDOW_TITLE, WM_APP_ACTIVATE_SETTINGS
from .models import DeviceReading, empty_readings
from .mouse_hook import GlobalMouseHook
from .overlay import BatteryOverlay
from .settings import SettingsDialog
from .snapshot import save_snapshot
from .slow_worker import SlowDiscoveryWorker
from .winapi import (get_last_input_idle_seconds, get_taskbar_layout, is_fullscreen_foreground,
                     physical_to_logical)


from PySide6.QtCore import QThread


class FastWorker(QThread):
    result_ready = Signal(dict)

    def __init__(self, collector: FastCollector, previous: dict[str, DeviceReading], parent=None):
        super().__init__(parent)
        self.collector = collector
        self.previous = previous
        self.started_at = time.time()

    def run(self) -> None:
        try:
            self.result_ready.emit(self.collector.collect(self.previous))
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
        self.mouse_hook = GlobalMouseHook(self)
        self.mouse_hook.moved.connect(self._on_mouse_move, Qt.ConnectionType.QueuedConnection)
        if not self.mouse_hook.install():
            self.logger.warning("Global mouse hook could not be installed; hover bubbles are unavailable")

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
        if self.settings is not None:
            self.settings.set_readings(self.readings)
        if self._hover_kind:
            self._refresh_hover_bubble()
        return True

    def _start_fast_collection(self) -> None:
        if self.fast_worker and self.fast_worker.isRunning():
            return
        worker = FastWorker(self.collector, dict(self.readings), self)
        self.fast_worker = worker
        worker.result_ready.connect(lambda result, w=worker: self._on_fast_result(result, w))
        worker.finished.connect(lambda w=worker: self._fast_finished(w))
        worker.start()

    def _fast_finished(self, worker: FastWorker) -> None:
        if self.fast_worker is worker:
            self.fast_worker = None
        worker.deleteLater()

    def _start_slow_collection(self) -> None:
        if self.slow_worker and self.slow_worker.isRunning():
            return
        worker = SlowDiscoveryWorker(self)
        self.slow_worker = worker
        worker.result_ready.connect(self._on_slow_result)
        worker.finished.connect(lambda w=worker: self._slow_finished(w))
        worker.start()

    def _slow_finished(self, worker: SlowDiscoveryWorker) -> None:
        if self.slow_worker is worker:
            self.slow_worker = None
        worker.deleteLater()
        if self._pending_slow_refresh and not self._was_fullscreen and not self._was_idle:
            self._pending_slow_refresh = False
            self._start_slow_collection()

    def _on_fast_result(self, readings: dict[str, DeviceReading], worker: FastWorker) -> None:
        if self._was_fullscreen or self._was_idle:
            return
        # Preserve BLE values that arrived while this fast worker was in flight.
        for kind in ("mouse", "keyboard"):
            current = self.readings.get(kind, DeviceReading(kind))
            incoming = readings.get(kind, DeviceReading(kind))
            same_name = (not current.name or not incoming.name or
                         current.name.casefold() == incoming.name.casefold())
            if (current.source == "BLE Battery Service" and current.timestamp > worker.started_at
                    and same_name):
                readings[kind] = current
        # Audio endpoint state is owned by the independent PnP/BLE worker.
        for kind in ("headset", "microphone"):
            readings[kind] = self.readings.get(kind, DeviceReading(kind))
        self.readings = readings
        self._apply_readings()

    def _on_slow_result(self, result: dict[str, Any]) -> None:
        if self._was_fullscreen or self._was_idle:
            return
        audio_scan_ok = bool(result.get("audio_scan_ok", False))
        audio = result.get("audio", {}) or {}
        ble = result.get("ble", {}) or {}

        if audio_scan_ok:
            for kind in ("headset", "microphone"):
                row = audio.get(kind)
                old = self.readings.get(kind, DeviceReading(kind))
                if row:
                    same = bool(old.name and old.name.casefold() == str(row.get("name", "")).casefold())
                    if old.source == "BLE Battery Service" and old.connected and old.name and not same:
                        continue
                    self.readings[kind] = DeviceReading(
                        kind=kind, connected=True,
                        percent=old.percent if same else None,
                        charging=old.charging if same else False,
                        transport=str(row.get("transport", "") or (old.transport if same else "")),
                        name=str(row.get("name", "") or old.name),
                        detail=old.detail if same else "音频端点已连接",
                        source=old.source if same else "Windows PnP AudioEndpoint",
                        timestamp=old.timestamp if same and old.timestamp else time.time(),
                        estimated=old.estimated if same else False,
                    )
                else:
                    if old.source == "BLE Battery Service" and old.connected:
                        continue
                    self.readings[kind] = DeviceReading(kind=kind)

        # Prefer Windows' HFP battery property when it exists. The property is
        # attached to the Hands-Free AG PnP node (not the AudioEndpoint node),
        # and is the same value Windows Settings displays for many classic-BT
        # headsets. It is read-only and does not imply charging state.
        windows_battery = result.get("windows_battery", {}) or {}
        for kind, data in windows_battery.items():
            if kind not in ("headset", "microphone") or not isinstance(data, dict):
                continue
            reading = DeviceReading.from_dict(kind, data)
            if reading.connected and reading.percent is not None:
                self.readings[kind] = reading

        for kind, data in ble.items():
            if kind not in DEVICE_ORDER or not isinstance(data, dict):
                continue
            old = self.readings.get(kind, DeviceReading(kind))
            # Do not replace a fresh Windows HFP value with a BLE result for
            # the same headset; HFP is the known working source for vivo TWS 3.
            if kind == "headset" and old.source == "Windows HFP Battery Property" and old.connected:
                continue
            self.readings[kind] = DeviceReading.from_dict(kind, data)
            if old.connected and not self.readings[kind].name:
                self.readings[kind].name = old.name

        self._apply_readings()

    def _apply_readings(self) -> None:
        self.overlay.set_readings(self.readings)
        self.overlay.reposition()
        if self.settings is not None:
            self.settings.set_readings(self.readings)
        save_snapshot(self.readings)
        if self._hover_kind:
            self._refresh_hover_bubble()

    def _tick(self) -> None:
        fullscreen = is_fullscreen_foreground()
        if fullscreen:
            if not self._was_fullscreen:
                self._was_fullscreen = True
                self.overlay.hide()
                self.bubble.hide()
                self._hover_kind = None
                self._last_bubble_cursor = None
                if self.slow_worker and self.slow_worker.isRunning():
                    self.slow_worker.requestInterruption()
                self.logger.info("fullscreen detected; overlay and collection paused")
            return

        idle = get_last_input_idle_seconds() >= 300.0
        if self._was_fullscreen:
            self._was_fullscreen = False
            self.overlay.show()
            self.overlay.reposition()
            self.logger.info("fullscreen ended")
            if idle:
                self._was_idle = True
                return
            self._force_refresh()
            return

        if idle:
            self._was_idle = True
            if self.slow_worker and self.slow_worker.isRunning():
                self.slow_worker.requestInterruption()
            return
        if self._was_idle:
            self._was_idle = False
            self._force_refresh()
            return

        now = time.monotonic()
        interval = max(10, min(300, int(self.store.data.get("refresh_interval", 60))))
        if now >= self._fast_due:
            self._fast_due = now + interval
            self._start_fast_collection()
        if now >= self._slow_due:
            self._slow_due = now + interval
            self._start_slow_collection()

    def _force_refresh(self) -> None:
        self._fast_due = time.monotonic() + max(10, int(self.store.data.get("refresh_interval", 60)))
        self._slow_due = self._fast_due
        self._start_fast_collection()
        if self.slow_worker and self.slow_worker.isRunning():
            self._pending_slow_refresh = True
        else:
            self._pending_slow_refresh = False
            self._start_slow_collection()

    def _reposition(self) -> None:
        if self.overlay.isVisible():
            self.overlay.reposition()

    def _on_mouse_move(self, x: int, y: int) -> None:
        x, y = physical_to_logical(x, y)
        self._last_cursor = (x, y)
        if self._was_fullscreen or not self.overlay.isVisible():
            self.bubble.hide()
            self._hover_kind = None
            return
        hit = self.overlay.hit_test(x, y)
        if not hit:
            if self._hover_kind is not None:
                self._hover_kind = None
                self._last_bubble_cursor = None
                self.bubble.hide()
            return
        kind, item_rect = hit
        follow = bool(self.store.data.get("bubble_follow_mouse", False))
        if kind != self._hover_kind:
            self._hover_kind = kind
            self._last_bubble_cursor = (x, y)
            self._show_bubble(kind, item_rect, (x, y))
        elif follow:
            anchor = self._last_bubble_cursor
            if anchor is None or abs(x - anchor[0]) + abs(y - anchor[1]) >= 12:
                self._last_bubble_cursor = (x, y)
                self._show_bubble(kind, item_rect, (x, y))

    def _show_bubble(self, kind: str, item_rect, cursor: tuple[int, int] | None) -> None:
        layout = get_taskbar_layout(self.overlay.width())
        reading = self.readings.get(kind, DeviceReading(kind))
        self.bubble.show_for(kind, reading, self.store.data, item_rect, cursor, layout.screen)

    def _refresh_hover_bubble(self) -> None:
        if not self._hover_kind:
            return
        item_rect = self.overlay.item_rect_for(self._hover_kind)
        if not item_rect:
            self._hover_kind = None
            self.bubble.hide()
            return
        self._show_bubble(self._hover_kind, item_rect, self._last_cursor)
        if self._last_cursor:
            self._last_bubble_cursor = self._last_cursor

    def shutdown(self) -> None:
        self._pending_slow_refresh = False
        try:
            self.mouse_hook.uninstall()
        except Exception:
            pass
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
