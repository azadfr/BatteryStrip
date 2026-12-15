from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from .constants import DEVICE_LABELS


def battery_text_style(percent: int | None, config: dict[str, Any]) -> tuple[str, bool]:
    """Return (text color, yellow outline) for the configured low-battery threshold.

    The threshold is clamped to 20..100. Below it, text is yellow and the
    optional outline is applied. The existing static color bands remain intact.
    """
    if percent is None:
        return "#FFFFFF", False
    try:
        threshold = max(20, min(100, int(config.get("low_battery_threshold", 20))))
    except (TypeError, ValueError):
        threshold = 20
    if percent < threshold:
        return "#FFC400", bool(config.get("low_battery_outline", True))
    if percent < 20:
        return "#FFC400", False
    if percent <= 50:
        return "#FF9F43", False
    return "#FFFFFF", False


@dataclass(slots=True)
class DeviceReading:
    kind: str
    connected: bool = False
    percent: int | None = None
    charging: bool = False
    transport: str = ""
    name: str = ""
    detail: str = ""
    source: str = ""
    timestamp: float = 0.0
    estimated: bool = False
    connection_known: bool = True
    selection_state: str = ""  # headset slot: multiple connected, no selected output

    @property
    def label(self) -> str:
        return DEVICE_LABELS.get(self.kind, self.kind)

    def bubble_title(self) -> str:
        """Show the actual device name only for a confirmed connected device."""
        return (self.name.strip() or self.label) if self.connected and self.connection_known else self.label

    def status_text(self, enabled: bool = True) -> str:
        if not enabled:
            return "已隐藏"
        if self.selection_state == "not_selected":
            return "未选中耳机"
        if not self.connection_known:
            return "连接状态未知"
        if not self.connected:
            return "未连接"
        if self.percent is None:
            if self.transport.upper() == "USB":
                return "USB"
            return "电量未知"
        text = ("≈" if self.estimated else "") + f"{self.percent}%"
        if self.charging:
            text += "（充电中）"
        return text

    def strip_text(self) -> str:
        if not self.connection_known or not self.connected:
            return "--"
        if self.percent is None:
            return "USB" if self.transport.upper() == "USB" else "--"
        return ("≈" if self.estimated else "") + f"{self.percent}%"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, kind: str, data: dict[str, Any] | None) -> "DeviceReading":
        if not isinstance(data, dict):
            return cls(kind=kind)
        allowed = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        allowed["kind"] = kind
        try:
            if allowed.get("percent") is not None:
                allowed["percent"] = max(0, min(100, int(allowed["percent"])))
            allowed["connected"] = bool(allowed.get("connected", False))
            allowed["connection_known"] = bool(allowed.get("connection_known", True))
            allowed["charging"] = bool(allowed.get("charging", False))
            allowed["estimated"] = bool(allowed.get("estimated", False))
            allowed["timestamp"] = float(allowed.get("timestamp", 0.0) or 0.0)
            for field in ("transport", "name", "detail", "source", "selection_state"):
                allowed[field] = str(allowed.get(field, "") or "")
            return cls(**allowed)
        except (TypeError, ValueError):
            return cls(kind=kind)

    def last_read_text(self) -> str:
        if not self.timestamp:
            return "上次读数：暂无"
        return "上次读数：" + datetime.fromtimestamp(self.timestamp).strftime("%H:%M:%S")


def empty_readings() -> dict[str, DeviceReading]:
    from .constants import DEVICE_ORDER

    return {kind: DeviceReading(kind=kind) for kind in DEVICE_ORDER}


def readings_to_json(readings: dict[str, DeviceReading]) -> dict[str, Any]:
    return {kind: reading.as_dict() for kind, reading in readings.items()}


def readings_from_json(data: Any) -> dict[str, DeviceReading]:
    from .constants import DEVICE_ORDER

    if not isinstance(data, dict):
        return empty_readings()
    return {kind: DeviceReading.from_dict(kind, data.get(kind)) for kind in DEVICE_ORDER}


def merge_fast_readings(current, incoming, started_at):
    """Apply fast readings without ever replacing independently owned audio."""
    result = dict(incoming)
    for kind in ("mouse", "keyboard"):
        old = current.get(kind, DeviceReading(kind))
        new = result.get(kind, DeviceReading(kind))
        same = not old.name or not new.name or old.name.casefold() == new.name.casefold()
        if old.source == "BLE Battery Service" and old.timestamp > started_at and same:
            if kind == "keyboard":
                from .rk_battery import is_rk_r75_name
                if new.source == "RK SONiX" or (is_rk_r75_name(old.name) and new.transport != "蓝牙"):
                    continue
            result[kind] = old
    for kind in ("headset", "microphone"):
        result[kind] = current.get(kind, DeviceReading(kind))
    return result


def merge_slow_readings(current, result):
    """A successful native scan owns audio state, including disconnects.

    A completed but failed audio scan clears stale percentages and reports
    unknown connection state. BLE-only messages do not clear audio; BLE cannot
    resurrect a disconnected classic headset or replace its HFP reading.
    """
    updated = dict(current)
    if result.get("audio_scan_ok"):
        audio = result.get("audio_readings", {})
        for kind in ("headset", "microphone"):
            updated[kind] = DeviceReading.from_dict(kind, audio.get(kind))
    elif result.get("audio_scan_complete"):
        for kind in ("headset", "microphone"):
            updated[kind] = DeviceReading(kind, connection_known=False,
                detail="Windows 音频查询失败；无法确认连接状态")
    for kind, data in (result.get("ble", {}) or {}).items():
        if kind not in ("mouse", "keyboard", "headset", "microphone") or not isinstance(data, dict):
            continue
        old = updated.get(kind, DeviceReading(kind))
        new = DeviceReading.from_dict(kind, data)
        if not new.connected or new.percent is None:
            continue
        if kind in ("headset", "microphone"):
            if not old.connected or old.percent is not None or not old.name or old.name.casefold() != new.name.casefold():
                continue
        if kind == "mouse" and old.source == "ATK BITMOUSE" and old.connected:
            continue
        if kind == "keyboard":
            from .rk_battery import is_rk_r75_name
            if old.source == "RK SONiX":
                continue  # a separate advertising device cannot replace the receiver
            if is_rk_r75_name(new.name):
                # A GATT response is not proof of this computer's keyboard link.
                # Only attach it to a matching locally connected Bluetooth HID.
                if not (old.connected and old.transport == "蓝牙" and is_rk_r75_name(old.name)):
                    continue
                # Keep the actual HID name so subsequent fast scans do not
                # discard a valid GATT reading due to a different alias.
                new.name = old.name
            elif is_rk_r75_name(old.name):
                continue
        updated[kind] = new
    return updated
