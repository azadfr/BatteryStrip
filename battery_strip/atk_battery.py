from __future__ import annotations

import ctypes
import logging
import sys
from typing import Any

LOGGER = logging.getLogger("battery_strip")

# Exact receiver identity reported by the user's Windows PnP inventory.
ATK_NANO_VID = 0x373B
ATK_NANO_PID = 0x1216
ATK_NANO_USAGE_PAGE = 0xFF05
ATK_NANO_USAGE = 0x0001
ATK_NANO_REPORT_LENGTH = 64

# ATK BITMOUSE read-only battery query for the NK mouse NANO receiver.
# HID report ID 0x08 + command payload + zero padding to 64 bytes.
ATK_NANO_BATTERY_QUERY = bytes((
    0x08, 0x7D, 0x72, 0x02, 0x00, 0x01, 0x07, 0x01,
)) + bytes(ATK_NANO_REPORT_LENGTH - 8)


def parse_atk_nano_battery_reply(report: bytes | bytearray | list[int]) -> int | None:
    """Return the battery percentage from a valid 373B:1216 BITMOUSE reply.

    The response is accepted only when it is the expected 64-byte report,
    carries report ID 0x08, success status 0, command 0x07, one-byte payload,
    and a percentage in the inclusive 0..100 range. No response is not treated
    as 0%; sleeping mice and receiver contention are common causes.
    """
    if not report:
        return None
    data = bytes(report)
    if len(data) != ATK_NANO_REPORT_LENGTH:
        return None
    if data[0] != 0x08 or data[1] != 0x72:
        return None
    if data[2] != 0x00 or data[5] != 0x07 or data[6] != 0x01:
        return None
    percent = int(data[7])
    if not 0 <= percent <= 100:
        return None
    return percent


def _hid_path(device_info: dict[str, Any]) -> bytes | str | None:
    raw_path = device_info.get("path_raw")
    if isinstance(raw_path, bytes) and raw_path:
        return raw_path
    if isinstance(raw_path, str) and raw_path:
        return raw_path.encode("utf-8", "replace")
    path = device_info.get("path")
    if isinstance(path, bytes):
        return path
    if isinstance(path, str) and path:
        return path.encode("utf-8", "replace")
    return None



def native_report_lengths(info: dict[str, Any], expected_usage=(ATK_NANO_USAGE_PAGE, ATK_NANO_USAGE)) -> tuple[int, int] | None:
    """Read the exact HID collection's capabilities via Windows Hid.dll.

    HIDAPI enumerate() does not expose the maximum report lengths on Windows.
    Open a metadata-only handle, confirm the usage again and release it before
    the normal HIDAPI query. Lengths include the report ID.
    """
    if sys.platform != "win32":
        return None
    path = _hid_path(info)
    if not path:
        return None
    from ctypes import wintypes as w

    class HIDP_CAPS(ctypes.Structure):
        _fields_ = [
            ("Usage", w.USHORT), ("UsagePage", w.USHORT),
            ("InputReportByteLength", w.USHORT), ("OutputReportByteLength", w.USHORT),
            ("FeatureReportByteLength", w.USHORT), ("Reserved", w.USHORT * 17),
            ("NumberLinkCollectionNodes", w.USHORT),
            ("NumberInputButtonCaps", w.USHORT), ("NumberInputValueCaps", w.USHORT),
            ("NumberInputDataIndices", w.USHORT),
            ("NumberOutputButtonCaps", w.USHORT), ("NumberOutputValueCaps", w.USHORT),
            ("NumberOutputDataIndices", w.USHORT),
            ("NumberFeatureButtonCaps", w.USHORT), ("NumberFeatureValueCaps", w.USHORT),
            ("NumberFeatureDataIndices", w.USHORT),
        ]

    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        hid_dll = ctypes.WinDLL("hid", use_last_error=True)
        kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p,
                                       w.DWORD, w.DWORD, w.HANDLE]
        kernel.CreateFileW.restype = w.HANDLE
        kernel.CloseHandle.argtypes = [w.HANDLE]
        kernel.CloseHandle.restype = w.BOOL
        hid_dll.HidD_GetPreparsedData.argtypes = [w.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
        hid_dll.HidD_GetPreparsedData.restype = ctypes.c_ubyte
        hid_dll.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
        hid_dll.HidD_FreePreparsedData.restype = ctypes.c_ubyte
        hid_dll.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
        hid_dll.HidP_GetCaps.restype = w.LONG
        path_text = path.decode("utf-8") if isinstance(path, bytes) else path
        # No read/write access requested; share read/write, OPEN_EXISTING.
        handle = kernel.CreateFileW(path_text, 0, 3, None, 3, 0, None)
        if handle is None or handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            preparsed = ctypes.c_void_p()
            if not hid_dll.HidD_GetPreparsedData(handle, ctypes.byref(preparsed)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                data = HIDP_CAPS()
                status = hid_dll.HidP_GetCaps(preparsed, ctypes.byref(data))
                if status != 0x00110000:
                    raise OSError(f"HidP_GetCaps NTSTATUS=0x{status & 0xffffffff:08X}")
                if (data.UsagePage, data.Usage) != expected_usage:
                    raise ValueError(f"unexpected HID usage {data.UsagePage:04X}:{data.Usage:04X}")
                return int(data.InputReportByteLength), int(data.OutputReportByteLength)
            finally:
                hid_dll.HidD_FreePreparsedData(preparsed)
        finally:
            kernel.CloseHandle(handle)
    except Exception as exc:
        LOGGER.warning("HID native report capability query failed: %s", exc)
        return None


def get_report_lengths(info: dict[str, Any]) -> tuple[int, int]:
    """Obtain actual report lengths; missing metadata is not a zero-byte report."""
    try:
        input_len = int(info.get("max_input_report_length", 0) or 0)
        output_len = int(info.get("max_output_report_length", 0) or 0)
    except (TypeError, ValueError):
        input_len = output_len = 0
    if input_len > 0 and output_len > 0:
        return input_len, output_len
    return native_report_lengths(info) or (input_len, output_len)


def read_atk_nano_battery(devices: list[dict[str, Any]], timeout_ms: int = 250) -> tuple[bool, int | None, str]:
    """Read the NK NANO receiver using only its exact vendor HID collection.

    Returns (receiver_present, percent, detail). The query is sent only when
    exactly one FF05:0001 collection for VID:PID 373B:1216 is present and both
    report lengths are 64 bytes. No DPI, pairing, lighting, firmware, reset, or
    configuration commands are sent.
    """
    matches: list[dict[str, Any]] = []
    for item in devices:
        try:
            vid = int(item.get("vendor_id", 0) or 0)
            pid = int(item.get("product_id", 0) or 0)
            usage_page = int(item.get("usage_page", 0) or 0)
            usage = int(item.get("usage", 0) or 0)
        except (TypeError, ValueError):
            continue
        if (vid == ATK_NANO_VID and pid == ATK_NANO_PID and
                usage_page == ATK_NANO_USAGE_PAGE and usage == ATK_NANO_USAGE):
            matches.append(item)

    if not matches:
        return False, None, "未发现 373B:1216 / FF05:0001 电量接口"
    if len(matches) != 1:
        LOGGER.warning("ATK NANO battery query skipped: expected one FF05:0001 collection, found %d", len(matches))
        return True, None, "匹配到多个电量接口，为避免误发命令已跳过"

    info = matches[0]
    input_len, output_len = get_report_lengths(info)
    if input_len != ATK_NANO_REPORT_LENGTH or output_len != ATK_NANO_REPORT_LENGTH:
        LOGGER.warning("ATK NANO battery query skipped: unexpected report lengths input=%s output=%s", input_len, output_len)
        return True, None, f"HID 报告长度不匹配（输入 {input_len} / 输出 {output_len}，要求均为 64）"

    path = _hid_path(info)
    if not path:
        return True, None, "已发现电量接口，但 HID 路径为空"

    try:
        import hid
        handle = hid.device()
        handle.open_path(path)
        try:
            handle.set_nonblocking(False)
            written = handle.write(ATK_NANO_BATTERY_QUERY)
            if int(written or 0) != len(ATK_NANO_BATTERY_QUERY):
                LOGGER.warning("ATK NANO battery query short write: %s/64", written)
                return True, None, "电量查询写入不完整"
            response = handle.read(ATK_NANO_REPORT_LENGTH, timeout_ms=max(50, int(timeout_ms)))
            percent = parse_atk_nano_battery_reply(response or [])
            if percent is None:
                LOGGER.info("ATK NANO receiver did not return a valid battery reply (possibly asleep or busy)")
                return True, None, "接收器未返回有效电量（鼠标可能休眠或接口被其他软件占用）"
            return True, percent, "ATK BITMOUSE 只读电量；充电状态暂未读取"
        finally:
            handle.close()
    except Exception as exc:
        LOGGER.warning("ATK NANO battery query failed: %s", exc)
        return True, None, f"ATK 电量接口读取失败：{type(exc).__name__}"
