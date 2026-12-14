from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Windows 10 电量托盘")
    parser.add_argument("--silent", action="store_true", help="静默启动，不打开设置窗口")
    parser.add_argument("--once", action="store_true", help="命令行打印六类设备当前/快照读数后退出")
    parser.add_argument("--snap", metavar="PNG", help="将当前条子渲染为 PNG 后退出")
    parser.add_argument("--no-activate", action="store_true", help="已有实例时不唤起设置窗口")
    parser.add_argument("--settings", action="store_true", help="启动后打开设置窗口")
    return parser.parse_args()



def _attach_parent_console() -> None:
    """Windowed PyInstaller builds attach to an existing shell for CLI modes."""
    if sys.platform != "win32" or sys.stdout is not None:
        return
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        if kernel32.AttachConsole(0xFFFFFFFF):  # ATTACH_PARENT_PROCESS
            try:
                kernel32.SetConsoleOutputCP(65001)
            except Exception:
                pass
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
            sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
            return
    except Exception:
        pass
    # A double-clicked --once invocation has no parent console. Avoid a crash;
    # callers that need output should invoke the EXE from cmd or PowerShell.
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
    sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _print_once() -> int:
    from battery_strip.collectors import FastCollector
    from battery_strip.config import ConfigStore
    from battery_strip.constants import DEVICE_LABELS, DEVICE_ORDER
    from battery_strip.snapshot import load_snapshot

    store = ConfigStore()
    previous = load_snapshot()
    readings = FastCollector().collect(previous)
    # The slow PnP/BLE worker owns audio endpoint state; keep the last known snapshot.
    for kind in ("headset", "microphone"):
        readings[kind] = previous.get(kind, readings[kind])
    enabled = store.data.get("enabled", {})
    for kind in DEVICE_ORDER:
        reading = readings[kind]
        status = reading.status_text(bool(enabled.get(kind, True)))
        print(f"{DEVICE_LABELS[kind]}: {status}")
    return 0


def _save_snap(path_text: str) -> int:
    from battery_strip.winapi import set_process_dpi_awareness
    set_process_dpi_awareness()

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication

    from battery_strip.config import ConfigStore
    from battery_strip.overlay import BatteryOverlay
    from battery_strip.snapshot import load_snapshot
    from battery_strip.winapi import get_taskbar_layout

    output = Path(path_text).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication(["电量托盘", "--snap"])
    app.setQuitOnLastWindowClosed(False)
    store = ConfigStore()
    overlay = BatteryOverlay(store.data, load_snapshot())
    layout = get_taskbar_layout(overlay.width())
    overlay.set_taskbar_height(layout.height)
    overlay.resize(overlay.width(), layout.height)
    app.processEvents()
    pixmap = QPixmap(overlay.size())
    pixmap.fill(Qt.GlobalColor.transparent)
    overlay.render(pixmap)
    if not pixmap.save(str(output), "PNG"):
        print(f"无法写入 PNG：{output}", file=sys.stderr)
        return 2
    print(str(output))
    return 0


def main() -> int:
    args = _parse_args()

    if args.once:
        _attach_parent_console()
        return _print_once()
    if args.snap:
        _attach_parent_console()
        return _save_snap(args.snap)

    if sys.platform != "win32":
        print("电量托盘的常驻窗口和设备采集仅支持 Windows 10/11。", file=sys.stderr)
        return 2

    # This guard intentionally runs before QApplication to avoid duplicate
    # Qt initialization and startup flashes from the Startup-folder + Run pair.
    from battery_strip.single_instance import SingleInstance
    instance = SingleInstance()
    if not instance.acquire():
        # Startup's two autostart entries both pass --silent. The second must
        # exit quietly rather than unexpectedly opening the first instance.
        if not args.no_activate and not args.silent:
            instance.notify_existing()
        return 0

    from battery_strip.winapi import set_process_dpi_awareness
    set_process_dpi_awareness()

    from PySide6.QtWidgets import QApplication

    from battery_strip.app import BatteryStripController
    from battery_strip.config import ConfigStore
    from battery_strip.logging_setup import configure_logging
    from battery_strip.snapshot import load_snapshot

    logger = configure_logging()
    logger.info("starting %s", " ".join(sys.argv[1:]))
    app = QApplication(sys.argv[:1])
    app.setApplicationName("电量托盘")
    app.setOrganizationName("BatteryStrip")
    app.setQuitOnLastWindowClosed(False)

    store = ConfigStore()
    controller = BatteryStripController(app, store, load_snapshot(), show_settings=args.settings and not args.silent)
    # Keep strong references until QApplication exits.
    try:
        return app.exec()
    finally:
        instance.close()
        logger.info("application stopped")


if __name__ == "__main__":
    raise SystemExit(main())
