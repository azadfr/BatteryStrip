from __future__ import annotations

import base64
import os
import subprocess
import sys
from pathlib import Path

APP_RUN_VALUE = "BatteryStrip"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _launch_target() -> tuple[str, str, str]:
    if getattr(sys, "frozen", False):
        target = str(Path(sys.executable).resolve())
        arguments = "--silent"
        working = str(Path(target).parent)
        return target, arguments, working
    python = Path(sys.executable).resolve()
    pythonw = python.with_name("pythonw.exe") if python.name.lower() == "python.exe" else python
    project = Path(__file__).resolve().parent.parent
    target = str(pythonw)
    arguments = f'"{project / "main.py"}" --silent'
    return target, arguments, str(project)


def _startup_shortcut() -> Path:
    appdata = Path(os.environ.get("APPDATA", Path.home()))
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "BatteryStrip.lnk"


def _create_shortcut(path: Path, target: str, arguments: str, working: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "$w=New-Object -ComObject WScript.Shell;"
        f"$s=$w.CreateShortcut({_powershell_quote(str(path))});"
        f"$s.TargetPath={_powershell_quote(target)};"
        f"$s.Arguments={_powershell_quote(arguments)};"
        f"$s.WorkingDirectory={_powershell_quote(working)};"
        "$s.WindowStyle=7;$s.Save()"
    )
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        capture_output=True, text=True, timeout=12, creationflags=flags, check=False,
    )
    if result.returncode != 0 or not path.exists():
        raise RuntimeError((result.stderr or result.stdout or "创建启动快捷方式失败").strip())


def set_autostart(enabled: bool) -> None:
    r"""Set both HKCU\Run and the per-user Startup-folder shortcut. No elevation."""
    if sys.platform != "win32":
        raise RuntimeError("开机自启只能在 Windows 上配置")
    import winreg

    shortcut = _startup_shortcut()
    try:
        if enabled:
            target, arguments, working = _launch_target()
            _create_shortcut(shortcut, target, arguments, working)
            command = f'"{target}" {arguments}'
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, APP_RUN_VALUE, 0, winreg.REG_SZ, command)
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    try:
                        winreg.DeleteValue(key, APP_RUN_VALUE)
                    except FileNotFoundError:
                        pass
            except FileNotFoundError:
                pass
            try:
                shortcut.unlink()
            except FileNotFoundError:
                pass
    except Exception:
        # Do not leave one of the two startup entries half-configured.
        try:
            shortcut.unlink()
        except OSError:
            pass
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, APP_RUN_VALUE)
        except OSError:
            pass
        raise
