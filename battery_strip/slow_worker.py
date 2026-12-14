from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
import time
from typing import Any

from PySide6.QtCore import QThread, Signal

from .constants import BATTERY_LEVEL_UUID


def _classify_ble_name(name: str) -> list[str]:
    text = (name or "").casefold()
    result: list[str] = []
    if any(word in text for word in ("mouse", "mice", "鼠标")):
        result.append("mouse")
    if any(word in text for word in ("keyboard", "键盘")):
        result.append("keyboard")
    if any(word in text for word in ("headset", "headphone", "earbud", "earphone", "buds", "耳机")):
        result.append("headset")
    if any(word in text for word in ("microphone", "mic", "麦克风")):
        result.append("microphone")
    return result


def _run_pnp_audio_scan() -> tuple[bool, list[dict[str, str]]]:
    if sys.platform != "win32":
        return False, []
    script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$items = @(Get-PnpDevice -Class AudioEndpoint -PresentOnly | Where-Object { $_.Status -eq 'OK' } |
  Select-Object @{Name='name';Expression={$_.FriendlyName}}, @{Name='id';Expression={$_.InstanceId}})
ConvertTo-Json -InputObject $items -Compress
"""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
            creationflags=flags, check=False,
        )
        if proc.returncode != 0:
            return False, []
        raw = json.loads(proc.stdout.strip() or "[]")
        if isinstance(raw, dict):
            raw = [raw]
        rows = []
        for item in raw if isinstance(raw, list) else []:
            if isinstance(item, dict) and item.get("name"):
                rows.append({"name": str(item.get("name", "")), "id": str(item.get("id", ""))})
        return True, rows
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return False, []


async def _scan_ble(should_stop=lambda: False) -> dict[str, dict[str, Any]]:
    """Scan BLE and read only the standard Battery Service (0x180F / 0x2A19)."""
    if sys.platform != "win32":
        return {}
    try:
        from bleak import BleakClient, BleakScanner
    except Exception:
        return {}

    found: dict[str, dict[str, Any]] = {}
    try:
        devices = await BleakScanner.discover(timeout=2.2)
    except Exception:
        return found

    # Only connect to devices whose advertised name is useful to one of our four
    # peripheral categories. A failed or unsupported GATT read is not guessed.
    attempted = 0
    for device in devices:
        if should_stop() or attempted >= 4:
            break
        name = getattr(device, "name", None) or ""
        if "logitech" in name.casefold() or "罗技" in name:
            continue
        metadata = getattr(device, "metadata", {}) or {}
        manufacturer_data = metadata.get("manufacturer_data", {}) if isinstance(metadata, dict) else {}
        if isinstance(manufacturer_data, dict) and 0x046D in manufacturer_data:
            continue
        categories = _classify_ble_name(name)
        if not categories:
            continue
        if all(kind in found for kind in categories):
            continue
        try:
            attempted += 1
            async with BleakClient(device, timeout=2.0) as client:
                value = await client.read_gatt_char(BATTERY_LEVEL_UUID)
            if not value:
                continue
            percent = max(0, min(100, int(value[0])))
            reading = {
                "connected": True,
                "percent": percent,
                "charging": False,
                "transport": "蓝牙",
                "name": name,
                "detail": "标准 BLE Battery Service",
                "source": "BLE Battery Service",
                "timestamp": time.time(),
                "estimated": False,
            }
            for kind in categories:
                found.setdefault(kind, dict(reading))
        except Exception:
            # Devices without the standard service, or devices busy with Windows,
            # remain visible as connected (when PnP/HID says so) with unknown charge.
            continue
    return found


class SlowDiscoveryWorker(QThread):
    result_ready = Signal(dict)

    def run(self) -> None:
        def pnp_task() -> None:
            audio_ok, audio_rows = _run_pnp_audio_scan()
            audio: dict[str, dict[str, str]] = {}
            for row in audio_rows:
                name = row.get("name", "")
                if "logitech" in name.casefold() or "罗技" in name:
                    continue
                identity = row.get("id", "")
                text = f"{name} {identity}".casefold()
                is_bluetooth = "bth" in text or "bluetooth" in text
                transport = "蓝牙" if is_bluetooth else ("USB" if "usb" in text else "")
                if any(word in text for word in ("headphone", "headset", "earphone", "earbud", "耳机", "buds")):
                    audio.setdefault("headset", {"name": name, "transport": transport})
                    if any(word in text for word in ("headset", "earbud", "earphone", "耳机", "buds")):
                        audio.setdefault("microphone", {"name": name, "transport": transport})
                if any(word in text for word in ("microphone", "microphone array", "mic ", "麦克风")):
                    audio.setdefault("microphone", {"name": name, "transport": transport})
            self.result_ready.emit({"audio_scan_ok": audio_ok, "audio": audio, "ble": {}})

        # PnP and BLE run independently. The AudioEndpoint result is published
        # as soon as PowerShell finishes; the GUI never waits for the BLE scan.
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="PnPScan") as pool:
            pnp_future = pool.submit(pnp_task)
            if self.isInterruptionRequested():
                return
            try:
                ble_rows = asyncio.run(_scan_ble(self.isInterruptionRequested))
            except Exception:
                ble_rows = {}
            self.result_ready.emit({"audio_scan_ok": False, "audio": {}, "ble": ble_rows})
            try:
                pnp_future.result(timeout=6)
            except Exception:
                pass
