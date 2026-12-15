from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
import sys
import time
from typing import Any

from PySide6.QtCore import QThread, Signal

from .constants import BATTERY_LEVEL_UUID
from .windows_battery import classify_audio_endpoints, scan_windows_pnp, windows_hfp_readings

LOGGER = logging.getLogger("battery_strip")


def _classify_ble_name(name: str) -> list[str]:
    text = (name or "").casefold()
    result: list[str] = []
    if any(word in text for word in ("mouse", "mice", "鼠标")):
        result.append("mouse")
    if any(word in text for word in ("keyboard", "键盘")):
        result.append("keyboard")
    if any(word in text for word in ("headset", "headphone", "earbud", "earphone", "buds", "tws", "耳机")):
        result.append("headset")
    if any(word in text for word in ("microphone", "mic", "麦克风")):
        result.append("microphone")
    return result


def _run_pnp_audio_scan(should_stop=None) -> tuple[bool, dict[str, dict[str, str]], dict[str, dict[str, Any]]]:
    """Read AudioEndpoint presence plus the Windows HFP battery property."""
    ok, audio_rows, battery_rows = scan_windows_pnp(should_stop)
    if not ok:
        return False, {}, {}
    return True, classify_audio_endpoints(audio_rows), windows_hfp_readings(battery_rows)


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
            try:
                audio_ok, audio, windows_battery = _run_pnp_audio_scan(self.isInterruptionRequested)
                self.result_ready.emit({
                    "audio_scan_ok": audio_ok,
                    "audio": audio,
                    "windows_battery": windows_battery,
                    "ble": {},
                })
            except Exception:
                LOGGER.exception("Windows PnP/audio battery scan failed")
                self.result_ready.emit({"audio_scan_ok": False, "audio": {}, "windows_battery": {}, "ble": {}})

        # PnP and BLE run independently. The AudioEndpoint result is published
        # as soon as PowerShell finishes; the GUI never waits for the BLE scan.
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="PnPScan") as pool:
            pnp_future = pool.submit(pnp_task)
            if self.isInterruptionRequested():
                return
            try:
                ble_rows = asyncio.run(_scan_ble(self.isInterruptionRequested))
            except Exception:
                LOGGER.exception("BLE discovery failed")
                ble_rows = {}
            self.result_ready.emit({"audio_scan_ok": False, "audio": {}, "windows_battery": {}, "ble": ble_rows})
            try:
                pnp_future.result()
            except Exception:
                pass
