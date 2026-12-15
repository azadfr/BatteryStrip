"""Experimental Royal Kludge R75-family 2.4G read-only battery adapter.

The supported receiver signatures are published for the R75/RK 2.4G dongle,
not yet verified on this user's exact R75 Pro. Do not send the query to a
wired VIA collection, a DFU interface, or another product sharing the VID.
Protocol references are listed in v0.1.7更新说明.md.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

from .atk_battery import _hid_path, native_report_lengths

LOGGER = logging.getLogger("battery_strip")
RK_VID = 0x342D
RK_PIDS = {0xE485, 0xE487}
RK_USAGE = (0xFF60, 0x0061)
RK_REPORT_LENGTH = 33
# Report ID 0 + 32-byte SONiX payload. The last byte is its additive checksum.
RK_BATTERY_QUERY = bytes([0, 0x20, 0x01]) + bytes(29) + bytes([0x21])


def _text(value):
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value or "")


def _name(value):
    return re.sub(r"[\s_-]+", "", _text(value).casefold())


def is_rk_r75_name(name):
    return _name(name) in {"r75pro", "rkr75pro", "royalkludger75pro", "rkroyalkludger75pro",
                           "rkr75", "royalkludger75", "rkroyalkludger75"}


def is_rk_receiver(info):
    """Only published receiver identities; E487 is also a wired VIA PID."""
    if info.get("vendor_id") != RK_VID:
        return False
    pid = info.get("product_id")
    product = _name(info.get("product_string"))
    if pid == 0xE487:
        return product == "rk2.4gdongle"
    if pid == 0xE485:
        return product in {"rkroyalkludger75", "rkr75dongle", "rkroyalkludger75dongle"}
    return False


def is_rk_query_collection(info):
    if not is_rk_receiver(info) or (info.get("usage_page"), info.get("usage")) != RK_USAGE:
        return False
    path = _text(_hid_path(info)).casefold()
    # E487 report channel is interface 1; interface 4 is a DFU collection.
    m = re.search(r"&mi_([0-9a-f]{2})(?:[&#\\]|$)", path)
    if not m or "dfu" in path or int(m.group(1), 16) == 4:
        return False
    if info.get("product_id") == 0xE487 and int(m.group(1), 16) != 1:
        return False
    return True


def rk_report_lengths(info):
    # Verify native HID capabilities on this exact collection before writing.
    if not is_rk_query_collection(info):
        return (None, None)
    return native_report_lengths(info, RK_USAGE) or (None, None)


def parse_rk_battery_reply(report):
    """HIDAPI removes the leading zero for unnumbered Windows input reports."""
    if not report:
        return None
    try:
        data = bytes(report)
    except (TypeError, ValueError):
        return None
    if len(data) == 33 and data[0] == 0:
        data = data[1:]
    if len(data) != 32 or data[:3] != b"\x20\x01\x00":
        return None
    if (sum(data[:-1]) & 0xff) != data[-1]:
        return None
    # Zero is reported in some sleeping/placeholder frames; don't invent 0%.
    return data[3] if 1 <= data[3] <= 100 else None


def read_rk_battery(devices, timeout_ms=250):
    """Return (recognized receiver present, percent, detail). One read-only request."""
    present = any(is_rk_receiver(d) for d in devices)
    if not present:
        return False, None, "未发现已知 RK 接收器"
    rows = [d for d in devices if is_rk_query_collection(d)]
    if len(rows) != 1:
        detail = f"RK 电量接口未能唯一确认（{len(rows)} 个）；未发送查询"
        LOGGER.info(detail)
        return True, None, detail
    info = rows[0]
    lengths = rk_report_lengths(info)
    if lengths != (RK_REPORT_LENGTH, RK_REPORT_LENGTH):
        detail = f"RK HID 报告长度不匹配：{lengths}；未发送查询"
        LOGGER.info(detail)
        return True, None, detail
    path = _hid_path(info)
    try:
        import hid
        handle = hid.device()
        handle.open_path(path)
        try:
            # Drain a small bounded number of queued frames; no commands yet.
            handle.set_nonblocking(True)
            for _ in range(8):
                if not handle.read(RK_REPORT_LENGTH):
                    break
            handle.set_nonblocking(False)
            if handle.write(RK_BATTERY_QUERY) != len(RK_BATTERY_QUERY):
                return True, None, "RK 电量查询写入不完整"
            deadline = time.monotonic() + max(50, int(timeout_ms)) / 1000.0
            for _ in range(8):
                remaining = int((deadline - time.monotonic()) * 1000)
                if remaining <= 0:
                    break
                reply = handle.read(RK_REPORT_LENGTH, timeout_ms=remaining)
                if not reply:
                    break
                percent = parse_rk_battery_reply(reply)
                if percent is not None:
                    return True, percent, "RK SONiX 2.4G 只读电量；充电状态未知"
            return True, None, "RK 未返回有效电量（可能休眠、断开或协议不兼容）"
        finally:
            handle.close()
    except Exception as exc:
        LOGGER.warning("RK battery query failed: %s", exc)
        return True, None, f"RK 电量查询失败：{type(exc).__name__}"
