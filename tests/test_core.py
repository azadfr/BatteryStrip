import json
import tempfile
import unittest
import zlib
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

from battery_strip.atk_battery import (
    ATK_NANO_BATTERY_QUERY,
    parse_atk_nano_battery_reply,
    read_atk_nano_battery,
    get_report_lengths,
)
from battery_strip.collectors import FastCollector, _classify_hid, parse_dualsense_report
from battery_strip.config import ConfigStore, DEFAULT_CONFIG
from battery_strip.models import (DeviceReading, battery_text_style, empty_readings,
                                   readings_from_json, readings_to_json)
from battery_strip.windows_battery import classify_audio_endpoints, windows_hfp_readings, scan_windows_pnp, PNP_TIMEOUT_SECONDS


class ReadingTests(unittest.TestCase):
    def test_status_text_variants(self):
        self.assertEqual(DeviceReading("mouse").status_text(), "未连接")
        self.assertEqual(DeviceReading("mouse", connected=True, transport="USB").status_text(), "USB")
        self.assertEqual(DeviceReading("mouse", connected=True, percent=100, charging=True).status_text(), "100%（充电中）")
        self.assertEqual(DeviceReading("mouse", connected=True, percent=25, estimated=True).status_text(), "≈25%")
        self.assertEqual(DeviceReading("mouse").status_text(enabled=False), "已隐藏")

    def test_readings_round_trip(self):
        readings = empty_readings()
        readings["ds5"] = DeviceReading("ds5", True, 75, False, "蓝牙", "DualSense", estimated=True)
        restored = readings_from_json(readings_to_json(readings))
        self.assertEqual(restored["ds5"].percent, 75)
        self.assertTrue(restored["ds5"].estimated)
        self.assertEqual(len(restored), 6)


class ConfigTests(unittest.TestCase):
    def test_defaults_and_atomic_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            store = ConfigStore(path)
            self.assertEqual(store.data["refresh_interval"], 60)
            self.assertEqual(store.data["order"], list(DEFAULT_CONFIG["order"]))
            store.set("refresh_interval", 999)
            self.assertEqual(store.data["refresh_interval"], 300)
            loaded = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["refresh_interval"], 300)

    def test_order_is_normalized_and_controller_switches_are_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"order": ["ds5", "xbox", "mouse", "xbox"],
                                        "enabled": {"xbox": False}}), encoding="utf-8")
            store = ConfigStore(path)
            self.assertEqual(store.data["order"], ["ds5", "xbox", "mouse", "keyboard", "headset", "microphone"])
            self.assertFalse(store.data["enabled"]["xbox"])
            self.assertTrue(store.data["enabled"]["ds5"])

    def test_low_battery_threshold_defaults_and_is_clamped_to_minimum_20(self):
        self.assertEqual(DEFAULT_CONFIG["low_battery_threshold"], 20)
        self.assertEqual(ConfigStore.__name__, "ConfigStore")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"low_battery_threshold": 5}), encoding="utf-8")
            store = ConfigStore(path)
            self.assertEqual(store.data["low_battery_threshold"], 20)
            migrated = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(migrated["low_battery_threshold"], 20)
            store.set("low_battery_threshold", 35)
            self.assertEqual(store.data["low_battery_threshold"], 35)
            store.set("low_battery_threshold", 120)
            self.assertEqual(store.data["low_battery_threshold"], 100)

    def test_low_battery_color_and_outline_follow_custom_threshold(self):
        config = {"low_battery_outline": True, "low_battery_threshold": 30}
        self.assertEqual(battery_text_style(29, config), ("#FFC400", True))
        self.assertEqual(battery_text_style(30, config), ("#FF9F43", False))
        self.assertEqual(battery_text_style(50, config), ("#FF9F43", False))
        self.assertEqual(battery_text_style(51, config), ("#FFFFFF", False))
        self.assertEqual(battery_text_style(19, {"low_battery_threshold": 10}), ("#FFC400", True))
        self.assertEqual(battery_text_style(25, {"low_battery_outline": False, "low_battery_threshold": 30}), ("#FFC400", False))


class DualSenseParserTests(unittest.TestCase):
    def test_usb_report(self):
        report = bytearray(64)
        report[0] = 0x01
        report[53] = 0x10 | 6  # 65%, charging
        self.assertEqual(parse_dualsense_report(report), (65, True, True))

    def test_bluetooth_report(self):
        report = bytearray(78)
        report[0] = 0x31
        report[54] = 0x20 | 10  # full
        crc = zlib.crc32(b"\xA1")
        crc = zlib.crc32(report[:-4], crc) & 0xFFFFFFFF
        report[-4:] = crc.to_bytes(4, "little")
        self.assertEqual(parse_dualsense_report(report), (100, False, False))

    def test_invalid_report_is_not_guessed(self):
        self.assertIsNone(parse_dualsense_report(bytes([0x01, 0x00])))


class ATKNanoTests(unittest.TestCase):
    def test_query_is_exactly_one_64_byte_read_only_report(self):
        self.assertEqual(len(ATK_NANO_BATTERY_QUERY), 64)
        self.assertEqual(ATK_NANO_BATTERY_QUERY[:8], bytes.fromhex("08 7D 72 02 00 01 07 01"))
        self.assertEqual(ATK_NANO_BATTERY_QUERY[8:], bytes(56))

    def test_parse_valid_reply(self):
        reply = bytearray(64)
        reply[0] = 0x08
        reply[1] = 0x72
        reply[2] = 0x00
        reply[5] = 0x07
        reply[6] = 0x01
        reply[7] = 86
        self.assertEqual(parse_atk_nano_battery_reply(reply), 86)

    def test_reject_invalid_or_unverified_reply(self):
        reply = bytearray(64)
        reply[0] = 0x08
        reply[1] = 0x72
        reply[2] = 0x00
        reply[5] = 0x07
        reply[6] = 0x01
        reply[7] = 101
        self.assertIsNone(parse_atk_nano_battery_reply(reply))
        reply[7] = 50
        reply[5] = 0x0F
        self.assertIsNone(parse_atk_nano_battery_reply(reply))
        self.assertIsNone(parse_atk_nano_battery_reply(bytes(63)))

    def test_nano_receiver_keyboard_collection_is_not_a_keyboard(self):
        base = {
            "vendor_id": 0x373B,
            "product_id": 0x1216,
            "product_string": "NK mouse NANO dongle",
        }
        self.assertEqual(_classify_hid({**base, "usage_page": 0x01, "usage": 0x02}), "mouse")
        self.assertIsNone(_classify_hid({**base, "usage_page": 0x01, "usage": 0x06}))
        self.assertIsNone(_classify_hid({**base, "usage_page": 0xFF05, "usage": 0x0001}))

    def test_reader_uses_only_the_exact_vendor_collection(self):
        reply = bytearray(64)
        reply[0], reply[1], reply[2] = 0x08, 0x72, 0x00
        reply[5], reply[6], reply[7] = 0x07, 0x01, 91

        class FakeHidDevice:
            def __init__(self):
                self.written = None
                self.opened = None
                self.closed = False

            def open_path(self, path):
                self.opened = path

            def set_nonblocking(self, _value):
                return None

            def write(self, data):
                self.written = bytes(data)
                return len(data)

            def read(self, _length, timeout_ms=0):
                self.timeout_ms = timeout_ms
                return list(reply)

            def close(self):
                self.closed = True

        fake = FakeHidDevice()
        fake_module = SimpleNamespace(device=lambda: fake)
        info = {
            "vendor_id": 0x373B, "product_id": 0x1216,
            "usage_page": 0xFF05, "usage": 0x0001,
            "max_input_report_length": 64, "max_output_report_length": 64,
            "path_raw": b"hid-test-path",
        }
        with patch.dict(sys.modules, {"hid": fake_module}):
            found, percent, _detail = read_atk_nano_battery([info])
        self.assertTrue(found)
        self.assertEqual(percent, 91)
        self.assertEqual(fake.opened, b"hid-test-path")
        self.assertEqual(fake.written, ATK_NANO_BATTERY_QUERY)
        self.assertTrue(fake.closed)

    def test_fast_collector_reports_nano_mouse_and_does_not_create_keyboard(self):
        reply = bytearray(64)
        reply[0], reply[1], reply[2] = 0x08, 0x72, 0x00
        reply[5], reply[6], reply[7] = 0x07, 0x01, 88

        class FakeHidDevice:
            def open_path(self, _path): pass
            def set_nonblocking(self, _value): pass
            def write(self, data): return len(data)
            def read(self, _length, timeout_ms=0): return list(reply)
            def close(self): pass

        class FakeEnumerator:
            def enumerate(self):
                return [
                    {"vendor_id": 0x373B, "product_id": 0x1216, "usage_page": 0x01, "usage": 0x02,
                     "product_string": "NK mouse NANO dongle", "path": "mouse-path"},
                    {"vendor_id": 0x373B, "product_id": 0x1216, "usage_page": 0x01, "usage": 0x06,
                     "product_string": "NK mouse NANO dongle", "path": "keyboard-path"},
                    {"vendor_id": 0x373B, "product_id": 0x1216, "usage_page": 0xFF05, "usage": 0x0001,
                     "max_input_report_length": 64, "max_output_report_length": 64, "path_raw": b"vendor-path"},
                ]

        with patch.dict(sys.modules, {"hid": SimpleNamespace(device=lambda: FakeHidDevice())}):
            readings = FastCollector(hid_enumerator=FakeEnumerator()).collect()
        self.assertEqual(readings["mouse"].percent, 88)
        self.assertTrue(readings["mouse"].connected)
        self.assertFalse(readings["keyboard"].connected)


class WindowsBluetoothBatteryTests(unittest.TestCase):
    def test_hands_free_audio_endpoint_maps_to_headset_and_microphone(self):
        result = classify_audio_endpoints([{
            "name": "Headset Earphone (vivo TWS 3 Hands-Free AG Audio)",
            "id": r"BTHENUM\{0000111E-0000-1000-8000-00805F9B34FB}",
        }])
        self.assertEqual(result["headset"]["name"], "vivo TWS 3")
        self.assertEqual(result["microphone"]["name"], "vivo TWS 3 麦克风")
        self.assertEqual(result["headset"]["transport"], "蓝牙")

    def test_windows_media_class_names_from_hardware_inventory_are_recognized(self):
        result = classify_audio_endpoints([
            {"name": "vivo TWS 3 Hands-Free AG Audio", "id": r"BTHENUM\{0000111E}"},
            {"name": "vivo TWS 3 Stereo", "id": r"BTHENUM\{0000110B}"},
        ])
        self.assertEqual(result["headset"]["name"], "vivo TWS 3")
        self.assertEqual(result["microphone"]["name"], "vivo TWS 3 麦克风")
        self.assertEqual(result["microphone"]["transport"], "蓝牙")

    def test_hfp_battery_property_becomes_exact_reading(self):
        result = windows_hfp_readings([{
            "name": "vivo TWS 3 Hands-Free AG",
            "id": r"BTHENUM\{0000111E-0000-1000-8000-00805F9B34FB}",
            "percent": 96,
        }])
        self.assertEqual(result["headset"]["percent"], 96)
        self.assertTrue(result["headset"]["connected"])
        self.assertEqual(result["headset"]["source"], "Windows HFP Battery Property")
        self.assertFalse(result["headset"]["charging"])

    def test_bose_qc35_aliases_are_recognized_and_normalized(self):
        from battery_strip.audio_names import is_bose_qc35_name, normalize_audio_device_name
        self.assertTrue(is_bose_qc35_name("Bose QC35 Hands-Free AG"))
        self.assertTrue(is_bose_qc35_name("Bose QuietComfort 35 II Stereo"))
        self.assertEqual(normalize_audio_device_name("Bose QC35 Hands-Free AG"), "Bose QC35")
        self.assertEqual(normalize_audio_device_name("Bose QuietComfort 35 II Stereo"), "Bose QC35 II")

    def test_bose_qc35_stereo_endpoint_is_classified_as_headset(self):
        result = classify_audio_endpoints([{
            "name": "Bose QuietComfort 35 Stereo",
            "id": r"BTHENUM\{0000110B-0000-1000-8000-00805F9B34FB}",
        }])
        self.assertEqual(result["headset"]["name"], "Bose QC35")
        self.assertEqual(result["headset"]["transport"], "蓝牙")

    def test_bose_qc35_hfp_battery_is_reported(self):
        result = windows_hfp_readings([{
            "name": "Bose QC35 Hands-Free AG",
            "id": r"BTHENUM\{0000111E-0000-1000-8000-00805F9B34FB}",
            "percent": 50,
        }])
        self.assertEqual(result["headset"]["name"], "Bose QC35")
        self.assertEqual(result["headset"]["percent"], 50)



class DiagnosticRegressionTests(unittest.TestCase):
    def test_missing_hid_lengths_use_native_caps(self):
        info = {"vendor_id": 0x373B, "product_id": 0x1216, "usage_page": 0xFF05, "usage": 1}
        with patch("battery_strip.atk_battery.native_report_lengths", return_value=(64, 64)) as native:
            self.assertEqual(get_report_lengths(info), (64, 64))
            native.assert_called_once_with(info)

    def test_invalid_native_lengths_never_write(self):
        info = {"vendor_id": 0x373B, "product_id": 0x1216, "usage_page": 0xFF05, "usage": 1}
        with patch("battery_strip.atk_battery.native_report_lengths", return_value=(65, 64)):
            with patch.dict(sys.modules, {"hid": SimpleNamespace(device=lambda: self.fail("must not open HID"))}):
                found, percent, detail = read_atk_nano_battery([info])
        self.assertTrue(found)
        self.assertIsNone(percent)
        self.assertIn("65", detail)

    def test_pnp_scans_once_with_relaxed_timeout(self):
        payload = {"audio": [{"name": "vivo TWS 3 Stereo", "id": "BTHENUM"}],
                   "battery": [{"name": "vivo TWS 3 Hands-Free AG", "id": "BTHENUM", "percent": 96}]}
        with patch("battery_strip.windows_battery.sys.platform", "win32"):
            with patch("battery_strip.windows_battery.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")) as run:
                ok, audio, battery = scan_windows_pnp()
        self.assertTrue(ok)
        self.assertEqual(battery[0]["percent"], 96)
        self.assertEqual(run.call_args.kwargs["timeout"], PNP_TIMEOUT_SECONDS)
        self.assertGreater(PNP_TIMEOUT_SECONDS, 5)
        self.assertEqual(run.call_args.args[0][-1].count("Get-PnpDevice -PresentOnly"), 1)

    def test_cancelled_pnp_does_not_spawn_a_process(self):
        with patch("battery_strip.windows_battery.sys.platform", "win32"):
            with patch("battery_strip.windows_battery.subprocess.Popen") as popen:
                self.assertEqual(scan_windows_pnp(lambda: True), (False, [], []))
                popen.assert_not_called()

    def test_timeout_is_not_success(self):
        import subprocess
        with patch("battery_strip.windows_battery.sys.platform", "win32"):
            with patch("battery_strip.windows_battery.subprocess.run", side_effect=subprocess.TimeoutExpired(["powershell"], 30)):
                self.assertEqual(scan_windows_pnp(), (False, [], []))


if __name__ == "__main__":
    unittest.main()
