from __future__ import annotations

import sys
from pathlib import Path


def project_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def app_path(filename: str) -> Path:
    return project_dir() / filename
