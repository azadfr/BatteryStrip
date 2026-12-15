from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .constants import CONFIG_NAME, DEVICE_ORDER
from .paths import app_path

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "enabled": {kind: True for kind in DEVICE_ORDER},
    "order": list(DEVICE_ORDER),
    "refresh_interval": 60,
    "bubble_follow_mouse": False,
    "bubble_extra_info": False,
    "show_last_read": {"mouse": False, "keyboard": False},
    "low_battery_outline": True,
    "low_battery_threshold": 20,
    "controllers_only_when_connected": False,
    "autostart": False,
}


def _merge_defaults(raw: Any) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if not isinstance(raw, dict):
        return cfg
    for key in ("bubble_follow_mouse", "bubble_extra_info", "low_battery_outline",
                "controllers_only_when_connected", "autostart"):
        if key in raw:
            cfg[key] = bool(raw[key])
    if isinstance(raw.get("enabled"), dict):
        for kind in DEVICE_ORDER:
            if kind in raw["enabled"]:
                cfg["enabled"][kind] = bool(raw["enabled"][kind])
    if isinstance(raw.get("show_last_read"), dict):
        for kind in ("mouse", "keyboard"):
            if kind in raw["show_last_read"]:
                cfg["show_last_read"][kind] = bool(raw["show_last_read"][kind])
    try:
        cfg["low_battery_threshold"] = max(20, min(100, int(raw.get("low_battery_threshold", 20))))
    except (TypeError, ValueError):
        cfg["low_battery_threshold"] = 20
    try:
        cfg["refresh_interval"] = max(10, min(300, int(raw.get("refresh_interval", 60))))
    except (TypeError, ValueError):
        cfg["refresh_interval"] = 60
    order = raw.get("order")
    if isinstance(order, list):
        valid: list[str] = []
        for kind in order:
            if kind in DEVICE_ORDER and kind not in valid:
                valid.append(kind)
        cfg["order"] = valid + [kind for kind in DEVICE_ORDER if kind not in valid]
    return cfg


class ConfigStore:
    def __init__(self, path: Path | None = None):
        self.path = path or app_path(CONFIG_NAME)
        self.data = self.load()

    def load(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = None
        cfg = _merge_defaults(raw)
        # Persist newly introduced settings (and normalized out-of-range values)
        # when an older config.json is opened for the first time after upgrade.
        if raw is None or not isinstance(raw, dict) or raw.get("low_battery_threshold") != cfg["low_battery_threshold"]:
            self._write(cfg)
        return cfg

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix="config.", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, self.path)
        finally:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass

    def save(self) -> None:
        self.data = _merge_defaults(self.data)
        self._write(self.data)

    def set(self, dotted_key: str, value: Any) -> None:
        parts = dotted_key.split(".")
        target: dict[str, Any] = self.data
        for part in parts[:-1]:
            node = target.get(part)
            if not isinstance(node, dict):
                node = {}
                target[part] = node
            target = node
        target[parts[-1]] = value
        self.save()
