"""Read the current default console playback endpoint via Windows Core Audio.

No writes, no dependency on comtypes/pycaw, no audio stream opened. Called only
inside the existing background audio scan (or an explicit CLI diagnosis).
"""
from __future__ import annotations

import ctypes as C
import logging
import re
import sys
import uuid

from .audio_names import normalize_audio_device_name

LOGGER = logging.getLogger("battery_strip")
HRESULT = C.c_int32
U32 = C.c_uint32
GUID = C.c_ubyte * 16


def _guid(value):
    return GUID.from_buffer_copy(uuid.UUID(value).bytes_le)


class _PROPERTYKEY(C.Structure):
    _fields_ = [("fmtid", GUID), ("pid", U32)]


class _CountedArray(C.Structure):
    _fields_ = [("count", U32), ("pointer", C.c_void_p)]


class _Value(C.Union):
    # The counted-array member provides the actual PROPVARIANT union size
    # on both x86 and x64, not merely the size of a single pointer.
    _fields_ = [("pointer", C.c_void_p), ("array", _CountedArray), ("number", C.c_uint64)]


class _PROPVARIANT(C.Structure):
    _fields_ = [("vt", C.c_uint16), ("reserved", C.c_uint16 * 3), ("value", _Value)]


CLSID_ENUMERATOR = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_ENUMERATOR = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
FRIENDLY_KEY = _PROPERTYKEY(_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)
INSTANCE_KEY = _PROPERTYKEY(_guid("78C34FC8-104A-4ACA-9EA4-524D52996E57"), 256)
ADAPTER_NAME_KEY = _PROPERTYKEY(_guid("026E516E-B814-414B-83CD-856D6FEF4822"), 2)
CONTAINER_KEY = _PROPERTYKEY(_guid("8C7ED206-3F8A-4827-B3AB-AE9E1FAEFC6C"), 2)


def _bind(dll, name, args, result):
    fn = getattr(dll, name)
    fn.argtypes, fn.restype = args, result
    return fn


def _method(ptr, index, restype, *argtypes):
    table = C.cast(ptr, C.POINTER(C.POINTER(C.c_void_p))).contents
    return C.WINFUNCTYPE(restype, C.c_void_p, *argtypes)(table[index])


def _check(hr, operation):
    if hr < 0:
        raise OSError(f"{operation}: HRESULT 0x{hr & 0xffffffff:08X}")


def _release(ptr):
    if ptr.value:
        _method(ptr, 2, U32)(ptr)


def _read_property(store, key, clear):
    variant = _PROPVARIANT()
    try:
        hr = _method(store, 5, HRESULT, C.POINTER(_PROPERTYKEY), C.POINTER(_PROPVARIANT))(
            store, C.byref(key), C.byref(variant))
        if hr < 0 or not variant.value.pointer:
            return ""
        if variant.vt == 31:  # VT_LPWSTR
            return C.wstring_at(variant.value.pointer)
        if variant.vt == 72:  # VT_CLSID
            return str(uuid.UUID(bytes_le=C.string_at(variant.value.pointer, 16)))
        return ""
    finally:
        clear(C.byref(variant))


def default_render_endpoint(*, identity_only=False):
    """Return endpoint identity/details, {} if no default, None on query failure.

    Use eRender/eConsole: the ordinary Windows playback output, not the
    communications-only endpoint or a per-application sound routing setting.
    """
    if sys.platform != "win32":
        return None
    enumerator, endpoint, store = C.c_void_p(), C.c_void_p(), C.c_void_p()
    initialized = False
    uninitialize = None
    try:
        ole = C.WinDLL("ole32.dll")
        initialize = _bind(ole, "CoInitializeEx", [C.c_void_p, U32], HRESULT)
        uninitialize = _bind(ole, "CoUninitialize", [], None)
        create = _bind(ole, "CoCreateInstance", [C.POINTER(GUID), C.c_void_p, U32,
                                                 C.POINTER(GUID), C.POINTER(C.c_void_p)], HRESULT)
        clear = _bind(ole, "PropVariantClear", [C.POINTER(_PROPVARIANT)], HRESULT)
        free = _bind(ole, "CoTaskMemFree", [C.c_void_p], None)
        hr = initialize(None, 0)  # COINIT_MULTITHREADED
        if hr >= 0:
            initialized = True
        elif hr & 0xffffffff != 0x80010106:  # existing STA is also usable
            _check(hr, "CoInitializeEx")
        _check(create(C.byref(CLSID_ENUMERATOR), None, 1, C.byref(IID_ENUMERATOR), C.byref(enumerator)),
               "CoCreateInstance(MMDeviceEnumerator)")
        hr = _method(enumerator, 4, HRESULT, C.c_int32, C.c_int32, C.POINTER(C.c_void_p))(
            enumerator, 0, 0, C.byref(endpoint))
        if hr & 0xffffffff == 0x80070490:  # E_NOTFOUND
            return {}
        _check(hr, "GetDefaultAudioEndpoint")
        endpoint_id = C.c_void_p()
        try:
            hr = _method(endpoint, 5, HRESULT, C.POINTER(C.c_void_p))(endpoint, C.byref(endpoint_id))
            identity = C.wstring_at(endpoint_id.value) if hr >= 0 and endpoint_id.value else ""
        finally:
            if endpoint_id.value:
                free(endpoint_id)
        if identity_only and identity:
            return {"endpoint_id": identity}
        _check(_method(endpoint, 4, HRESULT, U32, C.POINTER(C.c_void_p))(endpoint, 0, C.byref(store)),
               "OpenPropertyStore")  # STGM_READ
        name = _read_property(store, FRIENDLY_KEY, clear)
        container = _read_property(store, CONTAINER_KEY, clear)
        instance = _read_property(store, INSTANCE_KEY, clear)
        adapter = _read_property(store, ADAPTER_NAME_KEY, clear)
        if not (name or container):
            raise OSError("default endpoint has no usable identity")
        return {"name": name, "container_id": container, "endpoint_id": identity,
                "instance_id": instance, "adapter_name": adapter}
    except Exception as exc:
        LOGGER.warning("default playback endpoint query failed: %s", exc)
        return None
    finally:
        for ptr in (store, endpoint, enumerator):
            try:
                _release(ptr)
            except Exception:
                LOGGER.exception("Core Audio interface release failed")
        if initialized and uninitialize:
            uninitialize()


_WRAPPER = re.compile(r"^(?:headphones?|headset(?: earphone)?|speakers?|耳机|头戴式耳机|扬声器|头戴式耳麦|耳麦)\s*[（(](.*)[）)]$", re.I)
_PREFIX = re.compile(r"^\d+\s*-\s*")


def _name_key(value):
    value = str(value or "").strip()
    match = _WRAPPER.fullmatch(value)
    if match:
        value = match.group(1).strip()
    value = _PREFIX.sub("", value)
    return " ".join(normalize_audio_device_name(value).casefold().split()) if value else ""


def _container_key(value):
    try:
        key = uuid.UUID(str(value))
        # Null/system containers are not a unique physical headset identity.
        return str(key) if key.int not in (0, (1 << 128) - 1, (1 << 64) - 1) else ""
    except (TypeError, ValueError, AttributeError):
        return ""


def endpoint_signature(endpoint):
    """Distinguish failed query, no device, and the actual Core Audio endpoint."""
    if endpoint is None:
        return None
    if not endpoint:
        return ()
    identity = str(endpoint.get("endpoint_id", "") or "").casefold()
    if identity:
        return ("endpoint", identity)
    return tuple(str(endpoint.get(k, "") or "").casefold() for k in
                 ("instance_id", "container_id", "name", "adapter_name"))



class PlaybackSchedule:
    """Pure refresh policy: cheap endpoint probes independent of battery interval."""
    def __init__(self):
        self.initialized = False
        self.signature = None
        self.due = 0.0

    def reset(self):
        self.initialized = False
        self.due = 0.0

    def decision(self, endpoint, now):
        changed = not self.initialized or endpoint_signature(endpoint) != self.signature
        return changed or now >= self.due, changed

    def completed(self, endpoint, now, interval):
        self.initialized = True
        self.signature = endpoint_signature(endpoint)
        self.due = now + max(10, min(300, int(interval)))

def default_headset_id(rows, endpoint):
    """Prefer verified Bluetooth address and container identity, then unique aliases.

    The endpoint's SWD container can differ from its BTHENUM service container.
    A physical parent address wins. Never override a positive container match
    to another headset, or an explicit Bluetooth address for a different peer.
    A unique exact audio-endpoint alias can bridge different profile containers
    only for a real Core Audio endpoint, not an arbitrary supplied name.
    """
    if not endpoint:
        return None
    candidates = [r for r in rows if r.get("connected") is True and r.get("kind") == "headset"
                  and r.get("transport") == "蓝牙" and r.get("id")]
    addresses = {str(a).upper() for a in endpoint.get("physical_addresses", []) if a}
    if addresses:
        matched = {r["id"] for r in candidates if str(r["id"]).upper() in addresses}
        return next(iter(matched)) if len(matched) == 1 and len(addresses) == 1 else None
    targets = {_container_key(c) for c in [endpoint.get("container_id"), *endpoint.get("container_ids", [])]} - {""}
    if targets:
        matched = {r["id"] for r in candidates if targets & {_container_key(c) for c in r.get("container_ids", [])}}
        if len(matched) == 1:
            return next(iter(matched))
        if matched:
            # Shared profile/container IDs are not a unique physical identity.
            # Resolve only an unambiguous alias among the matching candidates.
            candidates = [r for r in candidates if r["id"] in matched]
    # Some Windows drivers expose the adapter name rather than the peer name.
    # Exact aliases only; never substring matching or "first connected".
    keys = {_name_key(endpoint.get(k)) for k in ("name", "adapter_name")} - {""}
    if not keys:
        return None
    real_endpoint = bool(endpoint.get("endpoint_id") or endpoint.get("instance_id"))
    matched = set()
    for row in candidates:
        known = {_container_key(c) for c in row.get("container_ids", [])} - {""}
        if targets and known and not (targets & known) and not real_endpoint:
            continue
        aliases = {_name_key(n) for n in [row.get("name"), *row.get("aliases", [])]} - {""}
        if keys & aliases:
            matched.add(row["id"])
    return next(iter(matched)) if len(matched) == 1 else None


def annotate_default_output(rows, endpoint):
    """Attach selection metadata to native audio rows without changing API shape."""
    selected = default_headset_id(rows, endpoint)
    for row in rows:
        if row.get("kind") == "headset" and row.get("transport") == "蓝牙":
            row["default_render"] = row.get("id") == selected and selected is not None
            row["default_output_checked"] = endpoint is not None
            row["default_output_name"] = (endpoint or {}).get("name", "")
            row["default_output_id"] = (endpoint or {}).get("endpoint_id", "")
            row["default_output_container"] = (endpoint or {}).get("container_id", "")
    return selected
