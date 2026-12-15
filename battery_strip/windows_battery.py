from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import time
from typing import Any

LOGGER = logging.getLogger("battery_strip")
PNP_TIMEOUT_SECONDS = 30
WINDOWS_HFP_BATTERY_KEY = "{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2"


def _as_rows(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    return []


def scan_windows_pnp(should_stop=None) -> tuple[bool, list[dict[str, Any]], list[dict[str, Any]]]:
    """Read present Windows audio endpoints and HFP battery PnP properties.

    Windows stores classic-Bluetooth/HFP battery percentage on the Hands-Free
    AG/HF PnP node, not necessarily on the main Bluetooth device or audio
    endpoint. The property is read-only. This function is called only from a
    worker thread (or the explicit --once command).
    """
    if sys.platform != "win32":
        return False, [], []

    script = r"""
$ErrorActionPreference = 'Stop'
try {
  $utf8 = [System.Text.UTF8Encoding]::new($false)
  [Console]::OutputEncoding = $utf8
  $OutputEncoding = $utf8
} catch {}
$devices = @(Get-PnpDevice -PresentOnly -ErrorAction Stop | Where-Object { $_.Status -eq 'OK' })
$audio = @($devices | Where-Object { $_.Class -in @('AudioEndpoint','MEDIA') } |
    ForEach-Object { [pscustomobject]@{ name=[string]$_.FriendlyName; id=[string]$_.InstanceId; class=[string]$_.Class } })
$battery = @($devices | Where-Object {
    $_.Status -eq 'OK' -and $_.FriendlyName -match '(?i)Hands.?Free' -and $_.InstanceId -like 'BTHENUM*'
  } | ForEach-Object {
    $p = Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName '{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2' -ErrorAction SilentlyContinue
    if ($null -ne $p -and $null -ne $p.Data) {
      try {
        $v = [int]$p.Data
        if ($v -ge 0 -and $v -le 100) {
          [pscustomobject]@{ name=[string]$_.FriendlyName; id=[string]$_.InstanceId; percent=$v }
        }
      } catch {}
    }
  })
[pscustomobject]@{ audio=$audio; battery=$battery } | ConvertTo-Json -Depth 4 -Compress
"""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script]
        options = dict(text=True, encoding="utf-8", errors="replace", creationflags=flags)
        if should_stop is None:
            proc = subprocess.run(command, capture_output=True, timeout=PNP_TIMEOUT_SECONDS, check=False, **options)
        else:
            if should_stop():
                return False, [], []
            # Cancel the isolated PowerShell child when the overlay is paused
            # or shut down. A long timeout must not delay GUI shutdown.
            with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options) as child:
                deadline = time.monotonic() + PNP_TIMEOUT_SECONDS
                try:
                    while True:
                        if should_stop():
                            child.kill()
                            child.communicate()
                            return False, [], []
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired(command, PNP_TIMEOUT_SECONDS)
                        try:
                            stdout, stderr = child.communicate(timeout=min(0.25, remaining))
                            proc = subprocess.CompletedProcess(command, child.returncode, stdout, stderr)
                            break
                        except subprocess.TimeoutExpired:
                            continue
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.communicate()
        if proc.returncode != 0:
            LOGGER.warning("Windows PnP scan failed with exit code %s: %s", proc.returncode, proc.stderr.strip()[:500])
            return False, [], []
        payload = json.loads(proc.stdout.strip() or "{}")
        if not isinstance(payload, dict):
            return False, [], []
        audio_rows = _as_rows(payload.get("audio"))
        battery_rows = []
        for row in _as_rows(payload.get("battery")):
            try:
                percent = int(row.get("percent"))
            except (TypeError, ValueError):
                continue
            if 0 <= percent <= 100 and row.get("name"):
                battery_rows.append({
                    "name": str(row.get("name", "")),
                    "id": str(row.get("id", "")),
                    "percent": percent,
                })
        return True, audio_rows, battery_rows
    except subprocess.TimeoutExpired:
        LOGGER.warning("Windows PnP scan timed out after %s seconds; current connection state unknown", PNP_TIMEOUT_SECONDS)
        return False, [], []
    except (OSError, json.JSONDecodeError) as exc:
        LOGGER.warning("Windows PnP scan unavailable: %s", exc)
        return False, [], []


def _display_device_name(name: str) -> str:
    text = str(name or "").strip()
    # AudioEndpoint names often wrap the Bluetooth profile name in a generic
    # Windows endpoint prefix, e.g. "Headset Earphone (vivo TWS 3 Hands-Free AG Audio)".
    match = re.match(r"^(?:headphones|headset earphone|headset microphone|microphone)\s*\((.*)\)$", text, re.I)
    if match:
        text = match.group(1).strip()
    text = re.sub(r"\s+(?:Hands[- ]?Free(?:\s+(?:AG|HF))?|Handsfree(?:\s+(?:AG|HF))?|Stereo|AVRCP\s+Transport)(?:\s+Audio)?$", "", text, flags=re.I)
    return text.strip(" ()") or str(name or "Bluetooth audio device")


def classify_audio_endpoints(rows: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """Map Windows AudioEndpoint names to the separate headset/microphone slots."""
    audio: dict[str, dict[str, str]] = {}
    for row in rows:
        name = str(row.get("name", "") or "").strip()
        identity = str(row.get("id", "") or "")
        if not name:
            continue
        text = f"{name} {identity}".casefold()
        if "logitech" in text or "罗技" in text:
            continue
        is_bluetooth = any(token in text for token in ("bth", "bluetooth", "tws", "hands-free", "handsfree"))
        transport = "蓝牙" if is_bluetooth else ("USB" if "usb" in text else "")
        display_name = _display_device_name(name)

        headset_match = any(token in text for token in (
            "headphone", "headset", "earphone", "earbud", "buds", "tws",
            "耳机", "hands-free", "handsfree",
        ))
        microphone_match = any(token in text for token in (
            "microphone", "mic ", "麦克风",
        )) or ("hands-free" in text or "handsfree" in text) and "audio" in text

        if headset_match:
            audio.setdefault("headset", {"name": display_name, "transport": transport})
        if microphone_match:
            audio.setdefault("microphone", {"name": f"{display_name} 麦克风", "transport": transport})
    return audio


def windows_hfp_readings(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Convert HFP battery properties into a real headset reading."""
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = str(row.get("name", "") or "").strip()
        try:
            percent = int(row.get("percent"))
        except (TypeError, ValueError):
            continue
        if not name or not 0 <= percent <= 100:
            continue
        display_name = _display_device_name(name)
        result.setdefault("headset", {
            "kind": "headset",
            "connected": True,
            "percent": percent,
            "charging": False,
            "transport": "蓝牙",
            "name": display_name,
            "detail": "Windows HFP 电量属性；此属性不提供充电状态",
            "source": "Windows HFP Battery Property",
            "timestamp": time.time(),
            "estimated": False,
        })
    return result


def scan_current_audio(should_stop=lambda: False):
    """The GUI and CLI use the same native, connection-checked path."""
    from .native_audio import scan_native_audio, service_identity
    ok, audio, battery = scan_native_audio(should_stop)
    if not ok or should_stop():
        return False, [], []
    # Keep the previously proven PowerShell property reader as a fallback only
    # for a peer whose connection was independently confirmed. Never select an
    # arbitrary cached battery. Normally CfgMgr32 supplies the value directly.
    missing = {r["id"] for r in audio if r.get("kind") == "headset"
               and r.get("transport") == "蓝牙" and r.get("connected") is True and r.get("has_hfp")}
    missing -= {r["id"] for r in battery}
    if missing:
        LOGGER.info("native HFP property missing; trying connection-filtered PnP fallback")
        fallback_ok, _, fallback = scan_windows_pnp(should_stop)
        if fallback_ok:
            for row in fallback:
                _, addr = service_identity(row.get("id", ""))
                if addr in missing:
                    battery.append({**row, "id": addr, "connected": True})
                    missing.remove(addr)
    return (False, [], []) if should_stop() else (True, audio, battery)


def build_audio_readings(audio_rows, battery_rows):
    """Only accept native rows marked connected; never use cached PnP rows alone."""
    from .models import DeviceReading
    audio = {k: DeviceReading(k) for k in ("headset", "microphone")}
    rows = [r for r in audio_rows if r.get("connected") is True]
    batteries = {r["id"]: r for r in battery_rows if r.get("connected") is True
                 and r.get("id") and isinstance(r.get("percent"), int)
                 and not isinstance(r["percent"], bool) and 0 <= r["percent"] <= 100}
    # Prefer a confirmed Bluetooth headset with a real battery value. Stable
    # ordering when multiple devices are connected; never select historical peers.
    rows.sort(key=lambda r: (r.get("id") not in batteries, r.get("transport") != "蓝牙", str(r.get("name", "")).casefold()))
    for row in rows:
        name = str(row.get("name", ""))
        if not name or "logitech" in name.casefold() or "罗技" in name:
            continue
        explicit = row.get("kind")
        if explicit in audio:
            candidates = {explicit: {"name": name, "transport": row.get("transport", "")}}
        else:
            candidates = classify_audio_endpoints([row])
        for kind, data in candidates.items():
            if audio[kind].connected:
                continue
            battery = batteries.get(row.get("id")) if kind == "headset" else None
            audio[kind] = DeviceReading(kind=kind, connected=True,
                percent=battery["percent"] if battery else None,
                name=data["name"], transport=data["transport"],
                source="Windows HFP Battery Property" if battery else "Windows native audio",
                detail="Windows HFP 电量属性；不提供充电状态" if battery else "Windows 已确认连接；未读取到独立电量",
                timestamp=time.time())
    return audio
