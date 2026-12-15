from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QFormLayout, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from .constants import DEVICE_LABELS, DEVICE_ORDER
from .config import ConfigStore
from .models import DeviceReading, empty_readings


class SettingsDialog(QDialog):
    def __init__(self, store: ConfigStore, on_changed: Callable[[], bool | None], parent=None):
        super().__init__(parent)
        self.store = store
        self.on_changed = on_changed
        self.readings = empty_readings()
        self.setWindowTitle("电量托盘 · 设置")
        self.setMinimumWidth(560)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, False)
        self._row_widgets: list[QWidget] = []
        self._device_checks: dict[str, QCheckBox] = {}
        self._status_labels: dict[str, QLabel] = {}
        self._build_ui()
        self._sync_controls()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        title = QLabel("设备显示与任务栏顺序")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        root.addWidget(title)
        hint = QLabel("勾选控制显示；使用 ↑ / ↓ 调整顺序，修改立即生效并写入 config.json。")
        hint.setStyleSheet("color: #68707A;")
        root.addWidget(hint)

        self.rows_frame = QFrame()
        self.rows_frame.setFrameShape(QFrame.Shape.StyledPanel)
        self.rows_layout = QVBoxLayout(self.rows_frame)
        self.rows_layout.setContentsMargins(8, 8, 8, 8)
        self.rows_layout.setSpacing(4)
        root.addWidget(self.rows_frame)
        self._rebuild_rows()

        options_title = QLabel("行为与刷新")
        options_title.setStyleSheet("font-size: 15px; font-weight: 700;")
        root.addWidget(options_title)
        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(8)
        root.addLayout(grid)

        self.option_checks: dict[str, QCheckBox] = {}
        options = [
            ("bubble_follow_mouse", "气泡跟随鼠标"),
            ("bubble_extra_info", "气泡附带补充说明"),
            ("show_last_read.mouse", "显示鼠标上次读数时间"),
            ("show_last_read.keyboard", "显示键盘上次读数时间"),
            ("controllers_only_when_connected", "手柄仅在连接时显示"),
            ("autostart", "开机自启（双入口）"),
        ]
        for index, (key, label) in enumerate(options):
            checkbox = QCheckBox(label)
            checkbox.toggled.connect(lambda checked, k=key: self._option_changed(k, checked))
            self.option_checks[key] = checkbox
            grid.addWidget(checkbox, index // 2, index % 2)

        low_battery_row = QHBoxLayout()
        self.low_battery_check = QCheckBox("启用低电量黄字描边")
        self.low_battery_check.toggled.connect(
            lambda checked: self._option_changed("low_battery_outline", checked)
        )
        self.option_checks["low_battery_outline"] = self.low_battery_check
        low_battery_row.addWidget(self.low_battery_check)
        low_battery_row.addSpacing(8)
        low_battery_row.addWidget(QLabel("电量低于"))
        self.low_battery_threshold_spin = QSpinBox()
        self.low_battery_threshold_spin.setRange(20, 100)
        self.low_battery_threshold_spin.setSuffix("%")
        self.low_battery_threshold_spin.setFixedWidth(82)
        self.low_battery_threshold_spin.valueChanged.connect(self._low_battery_threshold_changed)
        low_battery_row.addWidget(self.low_battery_threshold_spin)
        low_battery_row.addWidget(QLabel("时触发（最低20%）"))
        low_battery_row.addStretch(1)
        root.addLayout(low_battery_row)

        refresh_row = QHBoxLayout()
        refresh_row.addWidget(QLabel("刷新间隔"))
        self.refresh_spin = QSpinBox()
        self.refresh_spin.setRange(10, 300)
        self.refresh_spin.setSuffix(" 秒")
        self.refresh_spin.setFixedWidth(110)
        self.refresh_spin.valueChanged.connect(self._refresh_changed)
        refresh_row.addWidget(self.refresh_spin)
        refresh_row.addStretch(1)
        root.addLayout(refresh_row)

        footer = QHBoxLayout()
        footer.addStretch(1)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.hide)
        footer.addWidget(close_button)
        root.addLayout(footer)

    def _rebuild_rows(self) -> None:
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        self._row_widgets.clear()
        self._device_checks.clear()
        self._status_labels.clear()
        order = self.store.data.get("order", list(DEVICE_ORDER))
        for index, kind in enumerate(order):
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(4, 3, 4, 3)
            row_layout.setSpacing(8)
            check = QCheckBox(DEVICE_LABELS[kind])
            check.setMinimumWidth(118)
            check.setChecked(bool(self.store.data.get("enabled", {}).get(kind, True)))
            check.toggled.connect(lambda checked, k=kind: self._device_toggled(k, checked))
            status = QLabel()
            status.setMinimumWidth(145)
            status.setStyleSheet("color: #66717D;")
            up = QPushButton("↑")
            down = QPushButton("↓")
            up.setFixedWidth(34)
            down.setFixedWidth(34)
            up.setEnabled(index > 0)
            down.setEnabled(index < len(order) - 1)
            up.clicked.connect(lambda _=False, k=kind: self._move_device(k, -1))
            down.clicked.connect(lambda _=False, k=kind: self._move_device(k, 1))
            row_layout.addWidget(check)
            row_layout.addWidget(status, 1)
            row_layout.addWidget(up)
            row_layout.addWidget(down)
            self.rows_layout.addWidget(row)
            self._row_widgets.append(row)
            self._device_checks[kind] = check
            self._status_labels[kind] = status
        self._refresh_status_labels()

    def _sync_controls(self) -> None:
        cfg = self.store.data
        for key, checkbox in self.option_checks.items():
            if key.startswith("show_last_read."):
                value = cfg.get("show_last_read", {}).get(key.split(".", 1)[1], False)
            else:
                value = cfg.get(key, False)
            checkbox.blockSignals(True)
            checkbox.setChecked(bool(value))
            checkbox.blockSignals(False)
        self.low_battery_threshold_spin.blockSignals(True)
        self.low_battery_threshold_spin.setValue(int(cfg.get("low_battery_threshold", 20)))
        self.low_battery_threshold_spin.blockSignals(False)
        self.refresh_spin.blockSignals(True)
        self.refresh_spin.setValue(int(cfg.get("refresh_interval", 60)))
        self.refresh_spin.blockSignals(False)

    def _refresh_status_labels(self) -> None:
        enabled = self.store.data.get("enabled", {})
        for kind, label in self._status_labels.items():
            reading = self.readings.get(kind, DeviceReading(kind))
            label.setText(reading.status_text(bool(enabled.get(kind, True))))

    def set_readings(self, readings: dict[str, DeviceReading]) -> None:
        self.readings = readings
        self._refresh_status_labels()

    def _notify_changed(self) -> bool:
        result = self.on_changed()
        return result is not False

    def _device_toggled(self, kind: str, checked: bool) -> None:
        self.store.set(f"enabled.{kind}", bool(checked))
        self._notify_changed()
        self._refresh_status_labels()

    def _option_changed(self, key: str, checked: bool) -> None:
        if key.startswith("show_last_read."):
            self.store.set(key, bool(checked))
        else:
            self.store.set(key, bool(checked))
        if not self._notify_changed() and key == "autostart":
            # The application callback rolls the persisted value back to the
            # previously applied state if either startup entry could not be set.
            previous = bool(self.store.data.get("autostart", False))
            self.option_checks[key].blockSignals(True)
            self.option_checks[key].setChecked(previous)
            self.option_checks[key].blockSignals(False)

    def _low_battery_threshold_changed(self, value: int) -> None:
        self.store.set("low_battery_threshold", max(20, min(100, int(value))))
        self._notify_changed()

    def _refresh_changed(self, value: int) -> None:
        self.store.set("refresh_interval", int(value))
        self._notify_changed()

    def _move_device(self, kind: str, direction: int) -> None:
        order = list(self.store.data.get("order", list(DEVICE_ORDER)))
        old_index = order.index(kind)
        new_index = old_index + direction
        if new_index < 0 or new_index >= len(order):
            return
        order[old_index], order[new_index] = order[new_index], order[old_index]
        self.store.set("order", order)
        self._notify_changed()
        self._rebuild_rows()
        self._sync_controls()

    def closeEvent(self, event) -> None:  # noqa: N802
        event.ignore()
        self.hide()
