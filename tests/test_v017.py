import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from battery_strip.default_audio import PlaybackSchedule, annotate_default_output, default_headset_id
from battery_strip.native_audio import enrich_endpoint, connected_audio_rows
from battery_strip.windows_battery import build_audio_readings, scan_current_audio
from battery_strip.rk_battery import (RK_BATTERY_QUERY, is_rk_receiver, is_rk_query_collection,
    is_rk_r75_name, parse_rk_battery_reply, read_rk_battery)
from battery_strip.collectors import FastCollector, _classify_hid
from battery_strip.models import DeviceReading, empty_readings, merge_slow_readings, merge_fast_readings

VIVO = '001122334455'
BOSE = '112233445566'
C1 = '2b857e3f-5e43-446a-bb81-35b1ac065e98'
C2 = '8a169a79-773d-4f5d-a204-d0ee94991419'
C3 = 'a41834f5-74cf-4903-b99c-292e66060d74'

def receiver(**kw):
    return dict(dict(vendor_id=0x342D, product_id=0xE487, product_string='RK2.4G Dongle',
                     usage_page=0xFF60, usage=0x61, path=rb'\\?\hid#vid_342d&pid_e487&mi_01#123'), **kw)

def reply(value):
    data = bytearray(32)
    data[:4] = bytes([0x20, 1, 0, value])
    data[-1] = sum(data[:-1]) & 255
    return bytes(data)

def node(addr, profile='111E'):
    return f'BTHENUM\\{{0000{profile}-0000-1000-8000-00805F9B34FB}}_LOCALMFG&0002\\7&26731EC2&0&{addr}_C00000000'

class PlaybackSwitchTests(unittest.TestCase):
    def setUp(self):
        self.audio = [dict(name='vivo TWS 3', aliases=['vivo TWS 3 Stereo'], id=VIVO, connected=True, kind='headset', transport='蓝牙', container_ids=[C1]),
                      dict(name='Bose QC35', aliases=['Bose Stereo', 'Bose Hands-Free AG'], id=BOSE, connected=True, kind='headset', transport='蓝牙', container_ids=[C2])]
        self.battery = [dict(id=VIVO, percent=93, connected=True), dict(id=BOSE, percent=50, connected=True)]

    def test_probe_change_forces_scan_before_battery_interval(self):
        a, b = {'endpoint_id':'vivo'}, {'endpoint_id':'bose'}
        s = PlaybackSchedule()
        self.assertEqual(s.decision(a, 0), (True, True))
        s.completed(a, 0, 60)
        self.assertEqual(s.decision(a, 2), (False, False))
        self.assertEqual(s.decision(b, 4), (True, True))
        s.completed(b, 4, 60)
        self.assertEqual(s.decision(a, 6), (True, True))
        self.assertEqual(s.decision(b, 64), (True, False))
        s.reset()
        self.assertEqual(s.decision(b, 65), (True, True))

    def test_real_endpoint_alias_bridges_profile_container(self):
        self.assertEqual(default_headset_id(self.audio, {'name':'耳机 (Bose Stereo)', 'container_id':C3, 'endpoint_id':'real'}), BOSE)
        self.assertEqual(default_headset_id(self.audio, {'name':'耳机 (2- vivo TWS 3 Stereo)', 'container_id':C3, 'endpoint_id':'real2'}), VIVO)
        self.assertIsNone(default_headset_id(self.audio, {'name':'扬声器 (Realtek)', 'container_id':C3, 'endpoint_id':'other'}))

    def test_parent_address_wins_over_alias(self):
        self.assertEqual(default_headset_id(self.audio, {'name':'Bose Stereo', 'container_id':C2, 'physical_addresses':[VIVO]}), VIVO)
        self.assertIsNone(default_headset_id(self.audio, {'name':'Bose Stereo', 'physical_addresses':['ABCDEF123456']}))

    def test_shared_container_does_not_select_first_row(self):
        self.audio[0]['container_ids'].append(C3)
        self.audio[1]['container_ids'].append(C3)
        self.assertEqual(default_headset_id(self.audio, {'name':'Bose Stereo', 'container_id':C3}), BOSE)
        self.assertIsNone(default_headset_id(self.audio, {'name':'Unknown', 'container_id':C3}))

    def test_physical_node_enriches_identity(self):
        pnp = MagicMock()
        pnp.ancestry.return_value = [r'SWD\MMDEVAPI\endpoint', node(BOSE)]
        pnp.container_id.return_value = C2
        endpoint = enrich_endpoint({'endpoint_id':'endpoint', 'name':'Headphones'}, pnp)
        self.assertEqual(endpoint['physical_addresses'], [BOSE])
        self.assertEqual(default_headset_id(self.audio, endpoint), BOSE)

    def test_service_alias_and_physical_node_included(self):
        physical = f'BTHENUM\\DEV_{BOSE}\\123'
        rows, bat = connected_audio_rows({BOSE:{'name':'Bose QC35','connected':True}}, [node(BOSE), physical], lambda _:50,
                                         lambda n:C2 if n==physical else C3, lambda _: 'Bose Stereo')
        self.assertIn(C2, rows[0]['container_ids'])
        self.assertIn('Bose Stereo', rows[0]['aliases'])
        self.assertEqual(default_headset_id(rows, {'container_id':C2}), BOSE)

    def test_switch_and_merge_no_old_battery(self):
        current = empty_readings()
        for addr, alias, expect in [(VIVO, 'vivo TWS 3 Stereo', 93), (BOSE, 'Bose Stereo', 50), (VIVO, 'vivo TWS 3 Stereo', 93)]:
            annotate_default_output(self.audio, {'name':alias, 'container_id':C3, 'endpoint_id':addr})
            readings = build_audio_readings(self.audio, self.battery)
            current = merge_slow_readings(current, {'audio_scan_ok':True, 'audio_readings':{k:r.as_dict() for k,r in readings.items()}})
            self.assertEqual(current['headset'].percent, expect)
        annotate_default_output(self.audio, {'name':'Realtek', 'endpoint_id':'speakers'})
        self.assertIsNone(build_audio_readings(self.audio,self.battery)['headset'].percent)

    def test_fallback_does_not_mutate_native_result(self):
        self.audio[0]['has_hfp'] = True
        annotate_default_output(self.audio, {'container_id':C1})
        original = [self.battery[1]]
        with patch('battery_strip.windows_battery.scan_windows_pnp', return_value=(True, [], [dict(id=node(VIVO),name='vivo',percent=93)])):
            ok, rows, batteries = scan_current_audio(native_result=(True,self.audio,original))
        self.assertTrue(ok)
        self.assertEqual(len(original),1)
        self.assertEqual(build_audio_readings(rows,batteries)['headset'].percent,93)

class RKTests(unittest.TestCase):
    def test_aliases_and_report_format(self):
        self.assertTrue(is_rk_r75_name('RK R75 PRO'))
        self.assertTrue(is_rk_r75_name('R75Pro'))
        self.assertFalse(is_rk_r75_name('Other R75Pro'))
        self.assertEqual(len(RK_BATTERY_QUERY),33)
        self.assertEqual(RK_BATTERY_QUERY[:3],b'\x00\x20\x01')
        self.assertEqual(RK_BATTERY_QUERY[-1],0x21)
        self.assertEqual(parse_rk_battery_reply(reply(76)),76)
        self.assertEqual(parse_rk_battery_reply(b'\0'+reply(76)),76)

    def test_bad_frames(self):
        for data in [b'', reply(0), reply(101), reply(76)[:-1], reply(76)[:-1]+b'\x00', b'\x21'+reply(76)[1:]]:
            self.assertIsNone(parse_rk_battery_reply(data))

    def test_strict_receiver_match(self):
        self.assertTrue(is_rk_query_collection(receiver()))
        self.assertFalse(is_rk_receiver(receiver(product_string='R75Pro')))
        self.assertFalse(is_rk_query_collection(receiver(path=rb'\\?\hid#vid_342d&pid_e487&mi_04#123')))
        self.assertFalse(is_rk_query_collection(receiver(product_string='Dongle DFU Interface')))
        self.assertFalse(is_rk_query_collection(receiver(usage_page=1,usage=6)))
        self.assertFalse(is_rk_query_collection(receiver(vendor_id=1)))
        self.assertEqual(_classify_hid(receiver(usage_page=1,usage=2)),None)
        self.assertEqual(_classify_hid(receiver(usage_page=1,usage=6)), 'keyboard')

    def test_wrong_length_and_ambiguous_never_open(self):
        with patch.dict(sys.modules,{'hid':SimpleNamespace(device=lambda:self.fail('must not open HID'))}), patch('battery_strip.rk_battery.rk_report_lengths',return_value=(65,65)):
            self.assertIsNone(read_rk_battery([receiver()])[1])
            self.assertIsNone(read_rk_battery([receiver(),receiver()])[1])
            self.assertFalse(read_rk_battery([receiver(product_string='R75Pro')])[0])

    def test_one_valid_query(self):
        handle = MagicMock()
        handle.write.return_value=33
        handle.read.side_effect=[[],reply(76)]
        with patch.dict(sys.modules,{'hid':SimpleNamespace(device=lambda:handle)}), patch('battery_strip.rk_battery.rk_report_lengths',return_value=(33,33)):
            found, percent, _ = read_rk_battery([receiver()])
        self.assertTrue(found)
        self.assertEqual(percent,76)
        handle.write.assert_called_once_with(RK_BATTERY_QUERY)
        handle.close.assert_called_once()

    def test_wired_r75_not_queried_or_given_old_ble_percentage(self):
        wired = dict(vendor_id=0x342D,product_id=0xE487,product_string='R75Pro',usage_page=1,usage=6,path=r'\\?\hid#vid_342d&pid_e487&mi_00#1',bus_type=1)
        c=FastCollector(SimpleNamespace(enumerate=lambda:[wired, receiver()]))
        previous=empty_readings(); previous['keyboard']=DeviceReading('keyboard',True,42,transport='蓝牙',name='R75Pro',source='BLE Battery Service',timestamp=10)
        with patch('battery_strip.collectors.read_rk_battery') as read:
            r=c.collect(previous)
        read.assert_not_called()
        self.assertEqual(r['keyboard'].status_text(),'USB')
        self.assertIsNone(merge_fast_readings(previous,r,0)['keyboard'].percent)

    def test_2_4g_valid_and_timeout(self):
        c=FastCollector(SimpleNamespace(enumerate=lambda:[receiver(usage_page=1,usage=6),receiver()]))
        with patch('battery_strip.collectors.read_rk_battery',return_value=(True,76,'valid')):
            r=c.collect()
        self.assertEqual((r['keyboard'].percent,r['keyboard'].transport),(76,'无线接收器'))
        with patch('battery_strip.collectors.read_rk_battery',return_value=(True,None,'timeout')):
            r=c.collect(r)
        self.assertIsNone(r['keyboard'].percent)
        self.assertFalse(r['keyboard'].connection_known)

    def test_ble_only_matching_local_rk_and_no_overwrite_receiver(self):
        old=empty_readings(); old['keyboard']=DeviceReading('keyboard',True,transport='蓝牙',name='RK R75 PRO')
        data=DeviceReading('keyboard',True,72,transport='蓝牙',name='R75Pro',source='BLE Battery Service').as_dict()
        r=merge_slow_readings(old,{'ble':{'keyboard':data}})
        self.assertEqual((r['keyboard'].percent,r['keyboard'].name),(72,'RK R75 PRO'))
        old['keyboard']=DeviceReading('keyboard',True,80,transport='无线接收器',name='RK 2.4G 键盘',source='RK SONiX')
        self.assertEqual(merge_slow_readings(old,{'ble':{'keyboard':data}})['keyboard'].percent,80)
        self.assertIsNone(merge_slow_readings(empty_readings(),{'ble':{'keyboard':data}})['keyboard'].percent)

if __name__=='__main__': unittest.main()
