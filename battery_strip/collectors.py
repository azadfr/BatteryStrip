from __future__ import annotations

import ctypes
import logging
import re
import sys
import threading
import time
import zlib
from typing import Any

from .atk_battery import ATK_NANO_PID, ATK_NANO_VID, read_atk_nano_battery
from .constants import DEVICE_ORDER
from .rk_battery import is_rk_r75_name, is_rk_receiver, read_rk_battery
from .models import DeviceReading, empty_readings

LOGGER = logging.getLogger("battery_strip")

LOGITECH_VID = 0x046D
SONY_VID = 0x054C
SONY_DUALSENSE_PIDS = {0x0CE6, 0x0DF2, 0x0E5F}


def _safe_text(value: Any) -> str:
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8", "replace")
        except Exception:
            return repr(value)
    return str(value or "")


def _is_logitech(device: dict[str, Any]) -> bool:
    try:
        vid = int(device.get("vendor_id", 0) or 0)
    except (TypeError, ValueError):
        vid = 0
    name = " ".join((_safe_text(device.get("product_string")),
                     _safe_text(device.get("manufacturer_string")))).lower()
    return vid == LOGITECH_VID or "logitech" in name or "罗技" in name


def _device_name(device: dict[str, Any]) -> str:
    return (_safe_text(device.get("product_string")) or
            _safe_text(device.get("manufacturer_string")) or "HID 设备")


def _is_bluetooth_path(path: str) -> bool:
    p = path.lower()
    return any(token in p for token in ("bth", "bluetooth", "bthle"))


def _transport_from_path(path: str) -> str:
    if _is_bluetooth_path(path):
        return "蓝牙"
    if "\\\\?\\hid#" in path.lower() or "vid_" in path.lower():
        return "USB"
    return ""


def parse_dualsense_report(report: bytes | bytearray | list[int]) -> tuple[int | None, bool, bool] | None:
    """Parse standard DualSense USB (0x01) and Bluetooth (0x31) input reports.

    The status byte is at payload offset 52. USB has a one-byte report ID;
    Bluetooth has report ID + sequence/tag byte and a CRC32. The return tuple
    is (percent, charging, estimated). This is read-only; no output
    reports, calibration access, audio-mode access, or device-exclusive channel.
    """
    if not report:
        return None
    data = bytes(report)
    if data[0] == 0x01 and len(data) >= 54:
        status_index = 1 + 52
    elif data[0] == 0x31 and len(data) >= 78:
        # Bluetooth reports carry a CRC32 seeded with 0xA1. Reject malformed
        # frames rather than interpreting arbitrary bytes as a battery level.
        crc = zlib.crc32(b"\xA1")
        crc = zlib.crc32(data[:-4], crc) & 0xFFFFFFFF
        if int.from_bytes(data[-4:], "little") != crc:
            return None
        status_index = 2 + 52
    else:
        return None
    status = data[status_index]
    level = status & 0x0F
    charging_status = (status >> 4) & 0x0F
    if charging_status in (0x0, 0x1):
        percent = min(level * 10 + 5, 100)
        return percent, charging_status == 0x1, True
    if charging_status == 0x2:
        return 100, False, False
    return None


class HidEnumerator:
    """Thread-safe HID enumeration cache; the device list is reused for 2 seconds."""

    def __init__(self, cache_seconds: float = 2.0):
        self.cache_seconds = cache_seconds
        self._lock = threading.Lock()
        self._expires = 0.0
        self._cached: list[dict[str, Any]] = []

    def enumerate(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            if now < self._expires:
                return list(self._cached)
            devices: list[dict[str, Any]] = []
            try:
                import hid  # hidapi package
                for item in hid.enumerate():
                    normalized = dict(item)
                    normalized["path_raw"] = item.get("path", "")
                    normalized["path"] = _safe_text(item.get("path", ""))
                    normalized["product_string"] = _safe_text(item.get("product_string", ""))
                    normalized["manufacturer_string"] = _safe_text(item.get("manufacturer_string", ""))
                    devices.append(normalized)
            except Exception:
                # HID library is optional at runtime; BLE/XInput can still work.
                LOGGER.exception("HID enumeration failed")
                devices = []
            self._cached = devices
            self._expires = now + self.cache_seconds
            return list(devices)


def _classify_hid(device: dict[str, Any]) -> str | None:
    if _is_logitech(device):
        return None
    try:
        vid = int(device.get("vendor_id", 0) or 0)
        pid = int(device.get("product_id", 0) or 0)
        usage_page = int(device.get("usage_page", 0) or 0)
        usage = int(device.get("usage", 0) or 0)
    except (TypeError, ValueError):
        vid = pid = usage_page = usage = 0
    name = _device_name(device).lower()

    # The NK mouse NANO receiver is a composite HID device. Its MI_02 keyboard
    # collection is an auxiliary interface, not a physical keyboard. Only its
    # standard mouse collection is assigned to the mouse slot; the dedicated
    # FF05:0001 collection is handled by read_atk_nano_battery().
    if vid == ATK_NANO_VID and pid == ATK_NANO_PID:
        return "mouse" if usage_page == 0x01 and usage == 0x02 else None

    # A multi-interface RK receiver may expose a consumer/mouse collection.
    # Do not turn it into a second physical mouse or keyboard.
    if is_rk_receiver(device) or is_rk_r75_name(name):
        return "keyboard" if usage_page == 0x01 and usage == 0x06 else None

    if vid == SONY_VID and (pid in SONY_DUALSENSE_PIDS or "dualsense" in name or "wireless controller" in name):
        return "ds5"
    if usage_page == 0x01 and usage == 0x02:
        return "mouse"
    if usage_page == 0x01 and usage == 0x06:
        return "keyboard"
    if any(word in name for word in ("mouse", "鼠标")):
        return "mouse"
    if any(word in name for word in ("keyboard", "键盘")):
        return "keyboard"
    return None


def _same_device(previous: DeviceReading, name: str) -> bool:
    return bool(previous.connected and previous.name and name and
                previous.name.casefold() == name.casefold())


def _read_dualsense_report(path: str) -> tuple[int | None, bool, bool] | None:
    try:
        import hid
        device = hid.device()
        path_arg: Any = path.encode("utf-8", "replace") if isinstance(path, str) else path
        device.open_path(path_arg)
        try:
            get_input_report = getattr(device, "get_input_report", None)
            if callable(get_input_report):
                for report_id, length in ((0x01, 64), (0x31, 78)):
                    try:
                        result = get_input_report(report_id, length)
                        parsed = parse_dualsense_report(result or [])
                        if parsed:
                            return parsed
                    except Exception:
                        continue
            # Non-blocking fallback: never wait on a slow Bluetooth read.
            try:
                data = device.read(78, timeout_ms=5)
                parsed = parse_dualsense_report(data or [])
                if parsed:
                    return parsed
            except Exception:
                pass
        finally:
            device.close()
    except Exception:
        return None
    return None


class _XInputGamepad(ctypes.Structure):
    _fields_ = [("wButtons", ctypes.c_ushort), ("bLeftTrigger", ctypes.c_ubyte),
                ("bRightTrigger", ctypes.c_ubyte), ("sThumbLX", ctypes.c_short),
                ("sThumbLY", ctypes.c_short), ("sThumbRX", ctypes.c_short),
                ("sThumbRY", ctypes.c_short)]


class _XInputState(ctypes.Structure):
    _fields_ = [("dwPacketNumber", ctypes.c_ulong), ("Gamepad", _XInputGamepad)]


class _XInputBattery(ctypes.Structure):
    _fields_ = [("BatteryType", ctypes.c_ubyte), ("BatteryLevel", ctypes.c_ubyte)]


class _XInput:
    BATTERY_DEVTYPE_GAMEPAD = 0
    BATTERY_TYPE_DISCONNECTED = 0x00
    BATTERY_TYPE_WIRED = 0x01
    BATTERY_TYPE_ALKALINE = 0x02
    BATTERY_TYPE_NIMH = 0x03
    BATTERY_TYPE_UNKNOWN = 0xFF

    def __init__(self) -> None:
        self.dll = None
        if sys.platform != "win32":
            return
        for dll_name in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
            try:
                self.dll = ctypes.WinDLL(dll_name)
                break
            except OSError:
                continue
        if self.dll:
            self.dll.XInputGetState.argtypes = [ctypes.c_uint, ctypes.POINTER(_XInputState)]
            self.dll.XInputGetState.restype = ctypes.c_uint
            try:
                self.dll.XInputGetBatteryInformation.argtypes = [ctypes.c_uint, ctypes.c_ubyte,
                                                                  ctypes.POINTER(_XInputBattery)]
                self.dll.XInputGetBatteryInformation.restype = ctypes.c_uint
            except AttributeError:
                pass

    def first_connected(self) -> DeviceReading:
        for index in range(4):
            state = _XInputState()
            if not self.dll or self.dll.XInputGetState(index, ctypes.byref(state)) != 0:
                continue
            reading = DeviceReading(kind="xbox", connected=True, name=f"Xbox 控制器 {index + 1}",
                                    source="XInput", timestamp=time.time())
            battery_fn = getattr(self.dll, "XInputGetBatteryInformation", None)
            if not battery_fn:
                reading.detail = "当前 XInput 运行库未提供电量接口"
                return reading
            battery = _XInputBattery()
            result = battery_fn(index, self.BATTERY_DEVTYPE_GAMEPAD, ctypes.byref(battery))
            if result == 0:
                if battery.BatteryType == self.BATTERY_TYPE_WIRED:
                    reading.transport = "USB"
                    reading.detail = "有线控制器；无内置电池"
                elif battery.BatteryType in (self.BATTERY_TYPE_DISCONNECTED, self.BATTERY_TYPE_UNKNOWN):
                    reading.detail = "XInput 未返回可用电池类型"
                else:
                    # Microsoft's XInput API exposes only four ranges. Use each
                    # range midpoint; never label these values as exact readings.
                    levels = {0: 5, 1: 25, 2: 55, 3: 85}
                    reading.percent = levels.get(int(battery.BatteryLevel))
                    reading.estimated = True
                    reading.detail = "XInput 四档电量区间中点估算，非精确百分比"
            else:
                reading.detail = "控制器已连接，但电量接口未返回数据"
            return reading
        return DeviceReading(kind="xbox")


class FastCollector:
    """Fast local collector. It never invokes PowerShell, PnP, BLE or GATT."""

    def __init__(self, hid_enumerator: HidEnumerator | None = None):
        self.hid = hid_enumerator or HidEnumerator(cache_seconds=2.0)
        self.xinput = _XInput()

    def collect(self, previous: dict[str, DeviceReading] | None = None) -> dict[str, DeviceReading]:
        previous = previous or empty_readings()
        now = time.time()
        result = {kind: DeviceReading.from_dict(kind, previous.get(kind).as_dict() if previous.get(kind) else None)
                  for kind in DEVICE_ORDER}

        devices = self.hid.enumerate()
        candidates: dict[str, list[dict[str, Any]]] = {"mouse": [], "keyboard": [], "ds5": []}
        for device in devices:
            kind = _classify_hid(device)
            if kind:
                candidates[kind].append(device)

        for kind in ("mouse", "keyboard"):
            rows = candidates[kind]
            if not rows:
                result[kind] = DeviceReading(kind=kind)
                continue
            # Prefer an explicitly attached R75 Pro over its parked receiver.
            device = next((d for d in rows if kind == "keyboard" and is_rk_r75_name(_device_name(d))
                           and not is_rk_receiver(d)), rows[0])
            name = _device_name(device)
            path = _safe_text(device.get("path", ""))
            old = previous.get(kind, DeviceReading(kind))
            same = _same_device(old, name)
            is_nano = (device.get("vendor_id"), device.get("product_id")) == (ATK_NANO_VID, ATK_NANO_PID)
            transport = _transport_from_path(path) or (old.transport if same else "")
            if kind == "keyboard" and is_rk_r75_name(name) and not is_rk_receiver(device):
                # Recent HIDAPI versions expose the bus explicitly; Bluetooth
                # HID paths do not always contain a readable BTH substring.
                bus = device.get("bus_type")
                if bus == 2 or str(bus).casefold() in {"bluetooth", "hid_api_bus_bluetooth"}:
                    transport = "蓝牙"
                elif bus == 1 or str(bus).casefold() in {"usb", "hid_api_bus_usb"}:
                    transport = "USB"
                if old.transport != transport:
                    same = False  # never carry wireless battery into a wired reading
            result[kind] = DeviceReading(
                kind=kind, connected=True,
                percent=old.percent if same else None,
                charging=old.charging if same else False,
                transport="无线接收器" if is_nano or is_rk_receiver(device) else transport,
                name=name,
                detail=old.detail if same else "",
                source=old.source if same and old.source == "BLE Battery Service" else "HID",
                timestamp=old.timestamp if same and old.timestamp else now,
                estimated=old.estimated if same else False,
            )

        # Dedicated ATK BITMOUSE read for the exact NK mouse NANO receiver.
        # The reader sends only the documented read-only battery command, and
        # only after validating the unique FF05:0001 / 64-byte HID collection.
        atk_found, atk_percent, atk_detail = read_atk_nano_battery(devices)
        if atk_found:
            old = previous.get("mouse", DeviceReading("mouse"))
            name = "ATK/VXE NK 鼠标"
            same = bool(old.connected and old.name and old.name.casefold() in {
                name.casefold(), "nk mouse nano dongle",
            })
            result["mouse"] = DeviceReading(
                kind="mouse", connected=True,
                percent=atk_percent if atk_percent is not None else (old.percent if same else None),
                charging=False,
                transport="无线接收器",
                name=name,
                detail=atk_detail if atk_percent is not None or not same else (old.detail or atk_detail),
                source="ATK BITMOUSE" if atk_percent is not None else (old.source if same and old.percent is not None else "ATK BITMOUSE"),
                timestamp=now if atk_percent is not None else (old.timestamp if same else 0.0),
                estimated=False,
            )

        # RK receiver battery: do not query a parked dongle if the R75 Pro
        # itself is already detected in wired/Bluetooth mode. Keep other
        # keyboards working and never treat a silent receiver as a 0% battery.
        direct_rk = any(is_rk_r75_name(_device_name(d)) and not is_rk_receiver(d)
                        for d in candidates["keyboard"])
        if not direct_rk:
            rk_found, rk_percent, rk_detail = read_rk_battery(devices)
            if rk_found:
                name = "RK 2.4G 键盘"
                if rk_percent is not None:
                    result["keyboard"] = DeviceReading("keyboard", connected=True,
                        percent=rk_percent, transport="无线接收器", name=name,
                        detail=rk_detail, source="RK SONiX", timestamp=time.time())
                elif not result["keyboard"].connected or result["keyboard"].transport == "无线接收器":
                    # USB dongle presence alone does not establish the RF link.
                    result["keyboard"] = DeviceReading("keyboard", connection_known=False,
                        transport="无线接收器", name=name, detail=rk_detail, source="RK SONiX")

        ds_rows = candidates["ds5"]
        if ds_rows:
            device = ds_rows[0]
            name = _device_name(device)
            path = _safe_text(device.get("path", ""))
            old = previous.get("ds5", DeviceReading("ds5"))
            parsed = _read_dualsense_report(path)
            if parsed:
                percent, charging, estimated = parsed
                result["ds5"] = DeviceReading(
                    kind="ds5", connected=True, percent=percent, charging=charging,
                    transport=_transport_from_path(path), name=name,
                    detail="DualSense HID 10% 档位中点换算" if estimated else "DualSense 已满电",
                    source="DualSense HID", timestamp=now, estimated=estimated,
                )
            else:
                same = _same_device(old, name)
                result["ds5"] = DeviceReading(
                    kind="ds5", connected=True,
                    percent=old.percent if same else None,
                    charging=old.charging if same else False,
                    transport=_transport_from_path(path), name=name,
                    detail=old.detail if same else "已连接；当前 HID 报告未提供可读电量",
                    source=old.source if same else "HID",
                    timestamp=old.timestamp if same and old.timestamp else now,
                    estimated=old.estimated if same else False,
                )
        else:
            result["ds5"] = DeviceReading(kind="ds5")

        result["xbox"] = self.xinput.first_connected()
        if not result["xbox"].connected:
            # Keep no stale XInput reading after disconnect.
            result["xbox"] = DeviceReading(kind="xbox")

        # Headset and microphone connection state comes from the slow PnP worker.
        for kind in ("headset", "microphone"):
            if kind in previous:
                result[kind] = DeviceReading.from_dict(kind, previous[kind].as_dict())
        return result
