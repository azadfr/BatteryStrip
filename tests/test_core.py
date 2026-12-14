import json
import tempfile
import unittest
import zlib
from pathlib import Path

from battery_strip.collectors import parse_dualsense_report
from battery_strip.config import ConfigStore, DEFAULT_CONFIG
from battery_strip.models import DeviceReading, empty_readings, readings_from_json, readings_to_json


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


if __name__ == "__main__":
    unittest.main()
