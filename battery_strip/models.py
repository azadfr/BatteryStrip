from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from .constants import DEVICE_LABELS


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

    @property
    def label(self) -> str:
        return DEVICE_LABELS.get(self.kind, self.kind)

    def status_text(self, enabled: bool = True) -> str:
        if not enabled:
            return "已隐藏"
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
        if not self.connected:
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
            allowed["charging"] = bool(allowed.get("charging", False))
            allowed["estimated"] = bool(allowed.get("estimated", False))
            allowed["timestamp"] = float(allowed.get("timestamp", 0.0) or 0.0)
            for field in ("transport", "name", "detail", "source"):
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
