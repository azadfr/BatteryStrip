"""Friendly-name normalization for Windows Bluetooth audio devices."""
from __future__ import annotations

import re

_WRAPPER = re.compile(
    r"^(?:headphones|headset earphone|headset microphone|microphone)\s*\((.*)\)$",
    re.I,
)
_PROFILE_SUFFIX = re.compile(
    r"\s+(?:Hands[- ]?Free(?:\s+(?:AG|HF))?|Handsfree(?:\s+(?:AG|HF))?|Stereo|AVRCP\s+Transport)(?:\s+Audio)?$",
    re.I,
)
_BOSE_QC35 = re.compile(
    r"(?<![A-Z0-9])(?:BOSE\s*)?(?:QC[\s-]*35|QUIETCOMFORT[\s-]*35)(?:\s*(II|2))?(?![A-Z0-9])",
    re.I,
)


def is_bose_qc35_name(name: str) -> bool:
    """Recognize QC35 / QuietComfort 35 (including QC35 II) Windows names."""
    return bool(_BOSE_QC35.search(str(name or "")))


def normalize_audio_device_name(name: str) -> str:
    """Remove Windows profile wrappers and canonicalize Bose QC35 aliases."""
    original = str(name or "").strip()
    text = original
    wrapped = _WRAPPER.match(text)
    if wrapped:
        text = wrapped.group(1).strip()
    text = _PROFILE_SUFFIX.sub("", text).strip(" ()")

    match = _BOSE_QC35.search(text)
    if match:
        generation = " II" if (match.group(1) or "").casefold() in ("ii", "2") else ""
        return f"Bose QC35{generation}"
    return text or original or "Bluetooth audio device"
