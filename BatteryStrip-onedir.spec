# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_dynamic_libs

PROJECT = Path(SPECPATH).resolve()
hiddenimports = ["hid"] + collect_submodules("bleak.backends.winrt")
try:
    hiddenimports += collect_submodules("winrt")
except Exception:
    pass
binaries = []
try:
    binaries += collect_dynamic_libs("hid")
except Exception:
    pass
datas = [(str(PROJECT / "config.default.json"), ".")]
try:
    datas += collect_data_files("bleak", include_py_files=False)
except Exception:
    pass

a = Analysis(
    [str(PROJECT / "main.py")],
    pathex=[str(PROJECT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "test"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BatteryStrip",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(PROJECT / "assets" / "app.ico"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="BatteryStrip",
)
