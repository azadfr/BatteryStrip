from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from .constants import SNAPSHOT_NAME
from .models import DeviceReading, empty_readings, readings_from_json, readings_to_json
from .paths import app_path


def load_snapshot(path: Path | None = None) -> dict[str, DeviceReading]:
    snapshot_path = path or app_path(SNAPSHOT_NAME)
    try:
        raw = json.loads(snapshot_path.read_text(encoding="utf-8"))
        return readings_from_json(raw.get("devices", raw))
    except (OSError, json.JSONDecodeError, AttributeError):
        return empty_readings()


def save_snapshot(readings: dict[str, DeviceReading], path: Path | None = None) -> None:
    snapshot_path = path or app_path(SNAPSHOT_NAME)
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {"saved_at": time.time(), "devices": readings_to_json(readings)}
    fd, tmp_name = tempfile.mkstemp(prefix="devices.", suffix=".tmp", dir=snapshot_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, snapshot_path)
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
