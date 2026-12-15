from __future__ import annotations

import argparse
import contextlib
import io
import os
import sys
from pathlib import Path


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Windows 10 电量托盘")
    parser.add_argument("--silent", action="store_true", help="静默启动，不打开设置窗口")
    parser.add_argument("--once", action="store_true", help="命令行打印六类设备当前/快照读数后退出")
    parser.add_argument("--snap", metavar="PNG", help="将当前条子渲染为 PNG 后退出")
    parser.add_argument("--diagnose", action="store_true", help="打印 HID / Windows 蓝牙电量诊断信息后退出")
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
    from battery_strip.models import merge_slow_readings
    from battery_strip.snapshot import load_snapshot
    from battery_strip.windows_battery import build_audio_readings, scan_current_audio

    store = ConfigStore()
    previous = load_snapshot()
    readings = FastCollector().collect(previous)
    pnp_ok, audio_rows, battery_rows = scan_current_audio()
    readings = merge_slow_readings(readings, {"audio_scan_complete": True, "audio_scan_ok": pnp_ok,
        "audio_readings": {k: v.as_dict() for k, v in build_audio_readings(audio_rows, battery_rows).items()} if pnp_ok else {}})
    if not pnp_ok:
        print("注意：Windows 音频查询失败；连接状态未知，不显示旧电量。")
    enabled = store.data.get("enabled", {})
    for kind in DEVICE_ORDER:
        reading = readings[kind]
        status = reading.status_text(bool(enabled.get(kind, True)))
        print(f"{DEVICE_LABELS[kind]}: {status}")
    return 0


def _print_diagnose() -> int:
    from battery_strip import __version__
    from battery_strip.atk_battery import ATK_NANO_PID, ATK_NANO_VID, ATK_NANO_USAGE_PAGE, ATK_NANO_USAGE, get_report_lengths
    from battery_strip.collectors import FastCollector, HidEnumerator
    from battery_strip.rk_battery import RK_VID, is_rk_r75_name, is_rk_query_collection, rk_report_lengths
    from battery_strip.constants import DEVICE_LABELS, DEVICE_ORDER
    from battery_strip.snapshot import load_snapshot
    from battery_strip.models import merge_slow_readings
    from battery_strip.windows_battery import build_audio_readings, scan_current_audio

    import logging
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s", stream=sys.stdout)
    print(f"BatteryStrip {__version__}")
    print("=== HID inventory (selected devices) ===")
    devices = HidEnumerator(cache_seconds=0).enumerate()
    selected = 0
    for item in devices:
        try:
            vid = int(item.get("vendor_id", 0) or 0)
            pid = int(item.get("product_id", 0) or 0)
            usage_page = int(item.get("usage_page", 0) or 0)
            usage = int(item.get("usage", 0) or 0)
        except (TypeError, ValueError):
            continue
        name = str(item.get("product_string", "") or item.get("manufacturer_string", ""))
        if (vid == ATK_NANO_VID and pid == ATK_NANO_PID) or vid == RK_VID or is_rk_r75_name(name) or "mouse" in name.casefold() or "keyboard" in name.casefold() or (usage_page, usage) == (1, 6):
            selected += 1
            lengths = (item.get("max_input_report_length"), item.get("max_output_report_length"))
            if (vid, pid, usage_page, usage) == (ATK_NANO_VID, ATK_NANO_PID, ATK_NANO_USAGE_PAGE, ATK_NANO_USAGE):
                lengths = get_report_lengths(item)
            elif is_rk_query_collection(item):
                lengths = rk_report_lengths(item)
            print(f"VID:PID={vid:04X}:{pid:04X} usage={usage_page:04X}:{usage:04X} "
                  f"in={lengths[0]} out={lengths[1]} name={name} interface={item.get('interface_number', '?')} "
                  f"RK_query_candidate={is_rk_query_collection(item)}")
    if not selected:
        print("(no matching HID entries)")

    print("\n=== Fast collector readings ===")
    readings = FastCollector().collect(load_snapshot())
    for kind in DEVICE_ORDER:
        reading = readings[kind]
        print(f"{DEVICE_LABELS[kind]}: {reading.status_text()} | source={reading.source or '-'} | detail={reading.detail or '-'}")

    print("\n=== Native Windows audio / HFP battery ===")
    import time
    started = time.monotonic()
    ok, audio_rows, battery_rows = scan_current_audio()
    print(f"Native scan: {'OK' if ok else 'FAILED'} ({time.monotonic()-started:.2f}s)")
    headset_rows = [r for r in audio_rows if r.get("kind") == "headset" and r.get("transport") == "蓝牙"]
    if headset_rows:
        print("Windows default output: " + (headset_rows[0].get("default_output_name") or
              ("none/unmatched" if headset_rows[0].get("default_output_checked") else "query failed")))
        print("Default endpoint ID: " + (headset_rows[0].get("default_output_id") or "-"))
        print("Default endpoint container: " + (headset_rows[0].get("default_output_container") or "-"))
    for row in audio_rows:
        selected = " | default playback" if row.get("default_render") else ""
        print(f"Connected audio: {row.get('name', '')} | {row.get('kind', '')}{selected}")
        if row.get("kind") == "headset":
            print(f"  aliases={row.get('aliases', [])}; containers={row.get('container_ids', [])}")
    for row in battery_rows:
        print(f"HFP battery: {row.get('name', '')} = {row.get('percent')}%")
    readings = merge_slow_readings(readings, {"audio_scan_complete": True, "audio_scan_ok": ok,
        "audio_readings": {k: v.as_dict() for k, v in build_audio_readings(audio_rows, battery_rows).items()} if ok else {}})
    print("\n=== Final merged readings (same audio path as GUI) ===")
    for kind in DEVICE_ORDER:
        reading = readings[kind]
        print(f"{DEVICE_LABELS[kind]}: {reading.status_text()} | {reading.name or '-'} | source={reading.source or '-'}")
    if not ok:
        print("Native audio query failed; connection unknown, old percentages suppressed.")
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
    if args.diagnose:
        _attach_parent_console()
        # GUI-subsystem EXEs can return the PowerShell prompt before finishing.
        # Keep an independent UTF-8 diagnostic file in the EXE directory.
        buf = io.StringIO()
        code = 0
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                code = _print_diagnose()
            except Exception:
                import traceback
                traceback.print_exc()
                code = 1
        text = buf.getvalue()
        output_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
        try:
            (output_dir / "diagnose.txt").write_text(text, encoding="utf-8")
        except OSError as exc:
            print(f"诊断文件写入失败：{exc}", file=sys.stderr)
        print(text, end="")
        return code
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
    from battery_strip import __version__
    logger.info("starting %s %s", __version__, " ".join(sys.argv[1:]))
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
