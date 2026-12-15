"""Read-only Windows classic Bluetooth and PnP queries (no PowerShell or inquiry).

PnP presence is NOT a Bluetooth connection test. Match HFP/A2DP service nodes
by remote Bluetooth address, and only trust the battery of a connected peer.
"""
from __future__ import annotations

import ctypes as C
import logging
import re
import sys
import uuid

from .audio_names import normalize_audio_device_name
from .default_audio import default_render_endpoint, annotate_default_output

LOGGER = logging.getLogger("battery_strip")
U32 = C.c_uint32
BOOL = C.c_int32
U16 = C.c_uint16
HANDLE = C.c_void_p


class _SYSTEMTIME(C.Structure):
    _fields_ = [(n, U16) for n in ("year", "month", "day_of_week", "day", "hour", "minute", "second", "milliseconds")]


class _BT_SEARCH(C.Structure):
    _fields_ = [("dwSize", U32), ("fReturnAuthenticated", BOOL),
                ("fReturnRemembered", BOOL), ("fReturnUnknown", BOOL),
                ("fReturnConnected", BOOL), ("fIssueInquiry", BOOL),
                ("cTimeoutMultiplier", C.c_ubyte), ("hRadio", HANDLE)]


class _BT_INFO(C.Structure):
    _fields_ = [("dwSize", U32), ("Address", C.c_uint64), ("ulClassofDevice", U32),
                ("fConnected", BOOL), ("fRemembered", BOOL), ("fAuthenticated", BOOL),
                ("stLastSeen", _SYSTEMTIME), ("stLastUsed", _SYSTEMTIME),
                ("szName", C.c_wchar * 248)]


class _DEVPROPKEY(C.Structure):
    _fields_ = [("fmtid", C.c_ubyte * 16), ("pid", U32)]


def _key(guid, pid):
    return _DEVPROPKEY((C.c_ubyte * 16).from_buffer_copy(uuid.UUID(guid).bytes_le), pid)


BATTERY_KEY = _key("104EA319-6EE2-4701-BD47-8DDBF425BBE5", 2)
FRIENDLY_NAME = _key("a45c254e-df1c-4efd-8020-67d146a850e0", 14)
DEVICE_DESC = _key("a45c254e-df1c-4efd-8020-67d146a850e0", 2)
CONTAINER_ID = _key("8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c", 2)
CR_SUCCESS = 0
CR_BUFFER_SMALL = 0x1A
FILTER_ENUMERATOR = 0x1
FILTER_PRESENT = 0x100
FILTER_CLASS = 0x200
ERROR_NO_MORE_ITEMS = 259


def _bind(dll, name, args, result):
    fn = getattr(dll, name)
    fn.argtypes = args
    fn.restype = result
    return fn


def classic_devices():
    """Return address -> {name, connected, cod}; no active discovery or pairing."""
    dll = C.WinDLL("bthprops.cpl", use_last_error=True)
    first = _bind(dll, "BluetoothFindFirstDevice", [C.POINTER(_BT_SEARCH), C.POINTER(_BT_INFO)], HANDLE)
    next_ = _bind(dll, "BluetoothFindNextDevice", [HANDLE, C.POINTER(_BT_INFO)], BOOL)
    close = _bind(dll, "BluetoothFindDeviceClose", [HANDLE], BOOL)
    search = _BT_SEARCH()
    search.dwSize = C.sizeof(search)
    search.fReturnAuthenticated = search.fReturnRemembered = search.fReturnConnected = 1
    # hRadio=NULL: all local radios. fIssueInquiry=FALSE: no active scan.
    info = _BT_INFO()
    info.dwSize = C.sizeof(info)
    C.set_last_error(0)
    handle = first(C.byref(search), C.byref(info))
    if not handle:
        err = C.get_last_error()
        if err == ERROR_NO_MORE_ITEMS:
            return {}
        raise OSError(f"BluetoothFindFirstDevice: {err}")
    devices = {}
    try:
        while True:
            addr = f"{info.Address & 0xffffffffffff:012X}"
            previous = devices.get(addr)
            if not previous or info.fConnected:
                devices[addr] = {"name": str(info.szName), "connected": bool(info.fConnected), "cod": int(info.ulClassofDevice)}
            info.dwSize = C.sizeof(info)
            C.set_last_error(0)
            if not next_(handle, C.byref(info)):
                err = C.get_last_error()
                if err != ERROR_NO_MORE_ITEMS:
                    raise OSError(f"BluetoothFindNextDevice: {err}")
                break
    finally:
        close(handle)
    return devices


class Pnp:
    def __init__(self):
        dll = C.WinDLL("cfgmgr32.dll")
        self.size = _bind(dll, "CM_Get_Device_ID_List_SizeW", [C.POINTER(U32), C.c_wchar_p, U32], U32)
        self.ids = _bind(dll, "CM_Get_Device_ID_ListW", [C.c_wchar_p, C.POINTER(C.c_wchar), U32, U32], U32)
        self.locate = _bind(dll, "CM_Locate_DevNodeW", [C.POINTER(U32), C.c_wchar_p, U32], U32)
        self.parent = _bind(dll, "CM_Get_Parent", [C.POINTER(U32), U32, U32], U32)
        self.dev_id = _bind(dll, "CM_Get_Device_IDW", [U32, C.POINTER(C.c_wchar), U32, U32], U32)
        self.prop = _bind(dll, "CM_Get_DevNode_PropertyW", [U32, C.POINTER(_DEVPROPKEY), C.POINTER(U32), C.c_void_p, C.POINTER(U32), U32], U32)

    def list_ids(self, filter_text, flags):
        for _ in range(3):  # device list can change between sizing and reading
            size = U32()
            status = self.size(C.byref(size), filter_text, flags)
            if status != CR_SUCCESS:
                raise OSError(f"CM_Get_Device_ID_List_SizeW: 0x{status:X}")
            if size.value <= 1:
                return []
            if size.value > 2_000_000:
                raise OSError("PnP list unexpectedly large")
            buf = C.create_unicode_buffer(size.value)
            status = self.ids(filter_text, buf, size.value, flags)
            if status == CR_SUCCESS:
                return [s for s in buf[:].split("\0") if s]
            if status != CR_BUFFER_SMALL:
                raise OSError(f"CM_Get_Device_ID_ListW: 0x{status:X}")
        raise OSError("PnP device list changed repeatedly")

    def property(self, instance, key):
        dev = U32()
        if self.locate(C.byref(dev), instance, 0) != CR_SUCCESS:
            return None, b""
        # Known battery property is one byte; name is normally a short UTF-16 string.
        buf = (C.c_ubyte * 2048)()
        size, kind = U32(C.sizeof(buf)), U32()
        status = self.prop(dev, C.byref(key), C.byref(kind), buf, C.byref(size), 0)
        if status != CR_SUCCESS or size.value > C.sizeof(buf):
            return None, b""
        return kind.value, bytes(buf[:size.value])

    def ancestry(self, instance):
        """Return actual PnP instance/parents of an audio endpoint (bounded)."""
        dev = U32()
        if not instance or self.locate(C.byref(dev), instance, 0) != CR_SUCCESS:
            return []
        result = []
        for _ in range(8):
            buf = C.create_unicode_buffer(1024)
            if self.dev_id(dev, buf, len(buf), 0) != CR_SUCCESS:
                break
            result.append(buf.value)
            parent = U32()
            if self.parent(C.byref(parent), dev, 0) != CR_SUCCESS or parent.value == dev.value:
                break
            dev = parent
        return result

    def battery(self, instance):
        kind, data = self.property(instance, BATTERY_KEY)
        # The user's Get-PnpDeviceProperty explicitly reported DEVPROP_TYPE_BYTE.
        if kind == 0x03 and len(data) == 1 and data[0] <= 100:
            return data[0]
        return None

    def container_id(self, instance):
        kind, data = self.property(instance, CONTAINER_ID)
        return str(uuid.UUID(bytes_le=data)) if kind == 0x0D and len(data) == 16 else ""

    def name(self, instance):
        for key in (FRIENDLY_NAME, DEVICE_DESC):
            kind, data = self.property(instance, key)
            if kind == 0x12 and data:
                name = data.decode("utf-16-le", errors="replace").rstrip("\0").strip()
                if name:
                    return name
        return ""


# Match the remote address, not the service GUID or the local adapter ID.
_SERVICE = re.compile(r"^BTHENUM\\\{0000([0-9A-F]{4})-0000-1000-8000-00805F9B34FB\}.*\\[^\\]*&([0-9A-F]{12})_[^\\]*$", re.I)
_AUDIO_PROFILES = {"1108", "110B", "111E", "1131"}  # headset, A2DP sink, HFP hands-free, headset HS
_HFP_PROFILES = {"1108", "111E", "1131"}


def service_identity(instance):
    m = _SERVICE.match(instance)
    return (m.group(1).upper(), m.group(2).upper()) if m else (None, None)


def connected_audio_rows(devices, instances, read_battery, read_container=None, read_name=None):
    """Pure selection, testable using the real hardware ID format."""
    profiles = {}
    physical_nodes = {}
    for instance in instances:
        match = re.match(r"^BTHENUM\\DEV_([0-9A-F]{12})(?:\\|$)", instance, re.I)
        if match:
            physical_nodes.setdefault(match.group(1).upper(), []).append(instance)
    for instance in instances:
        profile, addr = service_identity(instance)
        peer = devices.get(addr, {})
        if profile not in _AUDIO_PROFILES or not peer.get("connected"):
            continue
        name = normalize_audio_device_name(str(peer.get("name", "")).strip())
        if not name or "logitech" in name.casefold() or "罗技" in name:
            continue
        entry = profiles.setdefault(addr, {"name": name, "hfp": [], "stereo": False, "cod": peer.get("cod", 0), "containers": set(), "aliases": {str(peer.get("name", ""))}})
        if read_container is not None:
            container = read_container(instance)
            if isinstance(container, str) and container:
                entry["containers"].add(container)
        if read_name is not None:
            alias = read_name(instance)
            if isinstance(alias, str) and alias:
                entry["aliases"].add(alias)
        if profile in _HFP_PROFILES:
            entry["hfp"].append(instance)
        else:
            entry["stereo"] = True
    audio, battery = [], []
    for addr, entry in sorted(profiles.items()):
        name = entry["name"]
        for instance in physical_nodes.get(addr, []):
            if read_container is not None:
                container = read_container(instance)
                if isinstance(container, str) and container:
                    entry["containers"].add(container)
            if read_name is not None:
                alias = read_name(instance)
                if isinstance(alias, str) and alias:
                    entry["aliases"].add(alias)
        # Explicit slot tags avoid classifying every Hands-Free node as a microphone.
        audio.append({"name": name, "id": addr, "transport": "蓝牙", "kind": "headset", "connected": True, "has_hfp": bool(entry["hfp"]), "container_ids": sorted(entry["containers"]), "aliases": sorted(entry["aliases"])})
        if entry["hfp"]:
            audio.append({"name": name + " 麦克风", "id": addr, "transport": "蓝牙", "kind": "microphone", "connected": True})
        for instance in sorted(entry["hfp"]):
            percent = read_battery(instance)
            if isinstance(percent, int) and not isinstance(percent, bool) and 0 <= percent <= 100:
                battery.append({"name": name, "id": addr, "percent": percent, "connected": True})
                break
    return audio, battery


def enrich_endpoint(endpoint, pnp):
    """Bridge the Core Audio endpoint to its actual Bluetooth device parent."""
    if not endpoint:
        return endpoint
    endpoint = dict(endpoint)
    instance = endpoint.get("instance_id", "")
    identity = endpoint.get("endpoint_id", "")
    swd = "SWD\\MMDEVAPI\\" + identity if identity else ""
    if not instance and not swd:
        return endpoint
    instance = instance or swd
    nodes = pnp.ancestry(instance)
    if not nodes and swd and instance.casefold() != swd.casefold():
        instance = swd
        nodes = pnp.ancestry(swd)
    addresses, containers = set(), set()
    for node in nodes:
        _, addr = service_identity(node)
        physical = re.match(r"^BTHENUM\\DEV_([0-9A-F]{12})(?:\\|$)", node, re.I)
        if physical:
            addr = physical.group(1).upper()
        if addr:
            addresses.add(addr)
        # Do not collect shared parent/root containers from other devices.
        if addr or node.casefold() == instance.casefold():
            container = pnp.container_id(node)
            if isinstance(container, str) and container:
                containers.add(container)
    endpoint["physical_addresses"] = sorted(addresses)
    endpoint["container_ids"] = sorted(containers)
    return endpoint


def scan_native_audio(should_stop=lambda: False):
    """Return (ok, confirmed audio rows, battery rows). No active Bluetooth inquiry."""
    if sys.platform != "win32" or should_stop():
        return False, [], []
    try:
        peers = classic_devices()
        pnp = Pnp()
        ids = pnp.list_ids("BTHENUM", FILTER_ENUMERATOR | FILTER_PRESENT)
        audio, battery = connected_audio_rows(peers, ids, pnp.battery, pnp.container_id, pnp.name)
        endpoint = enrich_endpoint(default_render_endpoint(), pnp)
        selected = annotate_default_output(audio, endpoint)
        LOGGER.info("default playback: %s; endpoint=%s; adapter=%s; matched headset: %s",
                    (endpoint or {}).get("name") or ("none" if endpoint is not None else "query failed"),
                    (endpoint or {}).get("endpoint_id", "-"),
                    (endpoint or {}).get("adapter_name", "-"),
                    next((r["name"] for r in audio if r.get("default_render")), "none"))
        LOGGER.info("classic Bluetooth connected: %s; HFP battery: %s",
                    ", ".join(p["name"] for p in peers.values() if p["connected"]) or "none",
                    ", ".join(f"{r['name']}={r['percent']}%" for r in battery) or "none")
        if should_stop():
            return False, [], []
        # Keep non-Bluetooth audio endpoints; never infer a Bluetooth connection
        # from an installed endpoint or a cached name. No extra dependency.
        known_names = [p["name"].casefold() for p in peers.values() if p["name"]]
        for guid in ("{c166523c-fe0c-4a94-a586-f1a80cfbbf3e}", "{4d36e96c-e325-11ce-bfc1-08002be10318}"):
            try:
                endpoints = pnp.list_ids(guid, FILTER_CLASS | FILTER_PRESENT)
            except OSError as exc:
                LOGGER.warning("optional audio class scan failed: %s", exc)
                continue
            for instance in endpoints:
                if should_stop():
                    return False, [], []
                if instance.upper().startswith(("BTHENUM\\", "BTHHFENUM\\", "BTHLEDEVICE\\", "BTHLE\\")):
                    continue
                name = pnp.name(instance)
                text = name.casefold()
                if not name or any(n in text for n in known_names) or any(s in text for s in ("bluetooth", "hands-free", "handsfree", "tws", "蓝牙")):
                    continue
                # Restrict to USB or internal microphone endpoints; unknown
                # SWD endpoints may be disconnected Bluetooth profiles.
                if instance.upper().startswith(("USB\\", "INTELAUDIO\\", "HDAUDIO\\")) or "usb" in text or "麦克风阵列" in text or "microphone array" in text:
                    audio.append({"name": name, "id": instance, "connected": True})
        return True, audio, battery
    except Exception:
        LOGGER.exception("native Windows audio scan failed")
        return False, [], []
