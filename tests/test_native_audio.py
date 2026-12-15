import unittest
from unittest.mock import patch
from battery_strip.native_audio import connected_audio_rows, service_identity, Pnp, BATTERY_KEY, scan_native_audio
from battery_strip.windows_battery import build_audio_readings, scan_current_audio
from battery_strip.models import DeviceReading, empty_readings, merge_fast_readings, merge_slow_readings


def node(addr, profile="111E"):
    return (f"BTHENUM\\{{0000{profile}-0000-1000-8000-00805F9B34FB}}_LOCALMFG&0002"
            f"\\7&26731EC2&0&{addr}_C00000000")


class NativeAudioTests(unittest.TestCase):
    def setUp(self):
        self.vivo = "001122334455"
        self.old = "000000000001"
        self.devices = {self.vivo: {"name": "vivo TWS 3", "connected": True},
                        self.old: {"name": "Bose", "connected": False}}
        self.ids = [node(self.old), node(self.vivo, "110B"), node(self.vivo)]

    def test_address_not_service_guid(self):
        self.assertEqual(service_identity(node(self.vivo)), ("111E", self.vivo))
        self.assertEqual(service_identity("BTHHFENUM\\BTHHFPAUDIO"), (None, None))

    def test_connected_bose_qc35_is_selected_from_its_hfp_profile(self):
        addr = "112233445566"
        bose_node = node(addr, "111E")
        devices = {addr: {"name": "Bose QuietComfort 35", "connected": True}}
        audio, battery = connected_audio_rows(devices, [bose_node], lambda _instance: 50)
        reading = build_audio_readings(audio, battery)["headset"]
        self.assertTrue(reading.connected)
        self.assertEqual(reading.name, "Bose QC35")
        self.assertEqual(reading.percent, 50)
        self.assertEqual(reading.source, "Windows HFP Battery Property")

    def test_historical_battery_never_queried(self):
        queried = []
        def read(instance):
            queried.append(instance)
            return 100
        rows, battery = connected_audio_rows(self.devices, self.ids, read)
        self.assertEqual(queried, [node(self.vivo)])
        result = build_audio_readings(rows, battery)
        self.assertEqual(result["headset"].name, "vivo TWS 3")
        self.assertEqual(result["headset"].percent, 100)
        self.assertIsNone(result["microphone"].percent)

    def test_disconnect_removes_old_reading(self):
        self.devices[self.vivo]["connected"] = False
        rows, battery = connected_audio_rows(self.devices, self.ids, lambda _: self.fail("must not read cached device"))
        current = empty_readings()
        current["headset"] = DeviceReading("headset", True, 100, name="vivo TWS 3")
        result = merge_slow_readings(current, {"audio_scan_ok": True, "audio_readings": {k:v.as_dict() for k,v in build_audio_readings(rows,battery).items()}})
        self.assertFalse(result["headset"].connected)
        self.assertIsNone(result["headset"].percent)

    def test_missing_battery_does_not_mean_disconnected(self):
        rows, battery = connected_audio_rows(self.devices, self.ids, lambda _: None)
        result = build_audio_readings(rows, battery)
        self.assertTrue(result["headset"].connected)
        self.assertEqual(result["headset"].status_text(), "电量未知")

    def test_pnp_byte_and_range(self):
        pnp = object.__new__(Pnp)
        with patch.object(pnp, "property", return_value=(3, b"\x60")) as read:
            self.assertEqual(pnp.battery("id"), 96)
            read.assert_called_once_with("id", BATTERY_KEY)
        for kind, data in [(3,b"\xff"), (3,b"\x60\x00"), (0x12,b"\x60")]:
            with patch.object(pnp, "property", return_value=(kind,data)):
                self.assertIsNone(pnp.battery("id"))

    def test_native_scan_mock_windows(self):
        with patch("battery_strip.native_audio.sys.platform", "win32"), patch("battery_strip.native_audio.classic_devices", return_value=self.devices), patch("battery_strip.native_audio.Pnp") as cls:
            cls.return_value.list_ids.side_effect = [self.ids, [], []]
            cls.return_value.battery.return_value = 96
            ok, rows, battery = scan_native_audio()
        self.assertTrue(ok)
        self.assertEqual(build_audio_readings(rows, battery)["headset"].percent, 96)

    def test_powershell_fallback_only_for_confirmed_address(self):
        rows, battery = connected_audio_rows(self.devices, self.ids, lambda _: None)
        fallback = [{"name": "Bose Hands-Free AG", "id": node(self.old), "percent": 50},
                    {"name": "vivo TWS 3 Hands-Free AG", "id": node(self.vivo), "percent": 96}]
        with patch("battery_strip.native_audio.scan_native_audio", return_value=(True, rows, battery)), patch("battery_strip.windows_battery.scan_windows_pnp", return_value=(True, [], fallback)):
            ok, audio, battery = scan_current_audio()
        self.assertTrue(ok)
        self.assertEqual(len(battery), 1)
        self.assertEqual(build_audio_readings(audio, battery)["headset"].percent, 96)

    def test_raw_pnp_rows_are_not_connection_proof(self):
        result = build_audio_readings([{"name":"vivo TWS 3", "id":self.vivo}], [{"name":"vivo TWS 3", "id":self.vivo,"percent":100}])
        self.assertFalse(result["headset"].connected)

    def test_fast_update_preserves_audio(self):
        current = empty_readings()
        current["headset"] = DeviceReading("headset", True, 100, name="vivo TWS 3", source="Windows HFP Battery Property")
        incoming = empty_readings()
        incoming["mouse"] = DeviceReading("mouse", True, 76, source="ATK BITMOUSE")
        result = merge_fast_readings(current, incoming, 0)
        self.assertEqual(result["headset"].percent, 100)
        self.assertEqual(result["mouse"].percent, 76)

    def test_ble_cannot_replace_hfp_or_atk_or_resurrect_headset(self):
        current = empty_readings()
        current["headset"] = DeviceReading("headset", True, 100, name="vivo TWS 3", source="Windows HFP Battery Property")
        current["mouse"] = DeviceReading("mouse", True, 76, source="ATK BITMOUSE")
        ble = {k: {"connected": True, "percent": 30, "name": "Other", "source": "BLE Battery Service"} for k in ("headset", "mouse")}
        result = merge_slow_readings(current, {"ble": ble})
        self.assertEqual(result["headset"].percent, 100)
        self.assertEqual(result["mouse"].percent, 76)
        result = merge_slow_readings(result, {"audio_scan_ok": True, "audio_readings": {}, "ble": ble})
        self.assertFalse(result["headset"].connected)

    def test_ble_only_message_preserves_audio(self):
        current = empty_readings()
        current["headset"] = DeviceReading("headset", True, 100, name="vivo TWS 3")
        self.assertEqual(merge_slow_readings(current, {"audio_scan_ok": False})["headset"].percent, 100)

    def test_completed_failed_scan_suppresses_stale_percentage(self):
        current = empty_readings()
        current["headset"] = DeviceReading("headset", True, 93, name="vivo TWS 3")
        result = merge_slow_readings(current, {"audio_scan_complete": True, "audio_scan_ok": False})
        self.assertIsNone(result["headset"].percent)
        self.assertEqual(result["headset"].strip_text(), "--")
        self.assertEqual(result["headset"].status_text(), "连接状态未知")
        self.assertEqual(DeviceReading.from_dict("headset", result["headset"].as_dict()).status_text(), "连接状态未知")

    def test_bubble_title_uses_actual_device_name(self):
        self.assertEqual(DeviceReading("headset", True, 93, name="vivo TWS 3").bubble_title(), "vivo TWS 3")
        self.assertEqual(DeviceReading("headset", name="old device").bubble_title(), "耳机")
        self.assertEqual(DeviceReading("headset", True, 93).bubble_title(), "耳机")
        self.assertEqual(DeviceReading("headset", True, 93, name="old device", connection_known=False).bubble_title(), "耳机")

    def test_connected_again_after_failed_scan(self):
        current = empty_readings()
        current = merge_slow_readings(current, {"audio_scan_complete": True, "audio_scan_ok": False})
        rows, battery = connected_audio_rows(self.devices, self.ids, lambda _: 93)
        result = merge_slow_readings(current, {"audio_scan_complete": True, "audio_scan_ok": True,
            "audio_readings": {k:v.as_dict() for k,v in build_audio_readings(rows,battery).items()}})
        self.assertEqual(result["headset"].status_text(), "93%")
        self.assertEqual(result["headset"].bubble_title(), "vivo TWS 3")

if __name__ == "__main__":
    unittest.main()
