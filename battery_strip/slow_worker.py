from __future__ import annotations

import asyncio
import logging
import threading
import sys
import time
from typing import Any

from PySide6.QtCore import QThread, Signal

from .constants import BATTERY_LEVEL_UUID
from .windows_battery import build_audio_readings, scan_current_audio
from .default_audio import default_render_endpoint, endpoint_signature, PlaybackSchedule
from .native_audio import scan_native_audio
from .rk_battery import is_rk_r75_name

LOGGER = logging.getLogger("battery_strip")


def _classify_ble_name(name: str) -> list[str]:
    text = (name or "").casefold()
    result: list[str] = []
    if any(word in text for word in ("mouse", "mice", "鼠标")):
        result.append("mouse")
    if is_rk_r75_name(name) or any(word in text for word in ("keyboard", "键盘")):
        result.append("keyboard")
    if any(word in text for word in ("headset", "headphone", "earbud", "earphone", "buds", "tws", "耳机")):
        result.append("headset")
    if any(word in text for word in ("microphone", "mic", "麦克风")):
        result.append("microphone")
    return result


def _run_pnp_audio_scan(should_stop=lambda: False):
    ok, audio_rows, battery_rows = scan_current_audio(should_stop)
    return ok, {kind: reading.as_dict() for kind, reading in build_audio_readings(audio_rows, battery_rows).items()} if ok else {}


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
            if not value or len(value) != 1 or not 0 <= int(value[0]) <= 100:
                continue
            percent = int(value[0])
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
    """Only BLE discovery. Audio is owned by its separate worker."""
    result_ready = Signal(dict)

    def run(self) -> None:
        if self.isInterruptionRequested():
            return
        try:
            ble_rows = asyncio.run(_scan_ble(self.isInterruptionRequested))
        except Exception:
            LOGGER.exception("BLE discovery failed")
            ble_rows = {}
        if not self.isInterruptionRequested():
            self.result_ready.emit({"ble": ble_rows})


class AudioDiscoveryWorker(QThread):
    """One persistent worker, cheap default-endpoint probes every two seconds.

    No polling on the GUI thread, no extra Qt timer and no dependency on BLE.
    Native PnP/HFP runs on the configured interval or immediately after a
    playback change. A fallback PowerShell scan is cancellable on a switch.
    """
    result_ready = Signal(dict, int)
    PROBE_SECONDS = 2.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._active = False
        self._interval = 60
        self._generation = 0

    def configure(self, active, interval):
        interval = max(10, min(300, int(interval)))
        with self._lock:
            if (active, interval) != (self._active, self._interval):
                self._active, self._interval = bool(active), interval
                self._generation += 1
                self._wake.set()
            return self._generation

    def state(self):
        with self._lock:
            return self._active, self._interval, self._generation

    def stop(self):
        self.requestInterruption()
        self._wake.set()

    def _wait(self, seconds):
        self._wake.wait(seconds)
        self._wake.clear()

    def _publish(self, result, generation):
        ok, rows, batteries = result
        readings = {kind: r.as_dict() for kind, r in build_audio_readings(rows, batteries).items()} if ok else {}
        self.result_ready.emit({"audio_scan_complete": True, "audio_scan_ok": ok,
                                "audio_readings": readings}, generation)

    def run(self):
        schedule = PlaybackSchedule()
        last_generation = -1
        while not self.isInterruptionRequested():
            active, interval, generation = self.state()
            if not active:
                self._wait(self.PROBE_SECONDS)
                continue
            if generation != last_generation:
                schedule.reset()
                last_generation = generation

            def stopped():
                a, _, g = self.state()
                return self.isInterruptionRequested() or not a or g != generation

            try:
                endpoint = default_render_endpoint(identity_only=True)
                scan, changed = schedule.decision(endpoint, time.monotonic())
                if not scan or stopped():
                    self._wait(self.PROBE_SECONDS)
                    continue
                signature = endpoint_signature(endpoint)
                native = scan_native_audio(stopped)
                if stopped():
                    continue
                # Never apply results for the previous output if it switched
                # while PnP was being enumerated.
                if endpoint_signature(default_render_endpoint(identity_only=True)) != signature:
                    schedule.reset()
                    self._wait(0.2)
                    continue
                if changed or not native[0]:
                    self._publish(native, generation)
                if native[0]:
                    next_probe = time.monotonic() + self.PROBE_SECONDS
                    switched = False

                    def cancel_fallback():
                        nonlocal next_probe, switched
                        if stopped() or switched:
                            return True
                        now = time.monotonic()
                        if now >= next_probe:
                            next_probe = now + self.PROBE_SECONDS
                            switched = endpoint_signature(default_render_endpoint(identity_only=True)) != signature
                        return switched

                    result = scan_current_audio(cancel_fallback, native_result=native)
                    if stopped():
                        continue
                    if switched or endpoint_signature(default_render_endpoint(identity_only=True)) != signature:
                        schedule.reset()
                        continue
                    # For changed outputs, native results were already sent.
                    # Publish again only if the fallback added a battery.
                    if not changed or result[2] != native[2]:
                        self._publish(result, generation)
                schedule.completed(endpoint, time.monotonic(), interval)
            except Exception:
                LOGGER.exception("audio refresh worker failed")
                if not stopped():
                    self._publish((False, [], []), generation)
                schedule.reset()
            self._wait(self.PROBE_SECONDS)
