import unittest
from unittest.mock import patch

from airpods_checker.bluetooth import (
    ScanBusy,
    analyze_device,
    bluetooth_status,
    parse_bluetoothctl_output,
    scan_nearby_devices,
)


SAMPLE_BLUEZ_OUTPUT = """\
[NEW] Device AA:BB:CC:DD:EE:FF AirPods Pro
[CHG] Device AA:BB:CC:DD:EE:FF RSSI: -48
[CHG] Device AA:BB:CC:DD:EE:FF UUID: Audio Sink (0000110b-0000-1000-8000-00805f9b34fb)
[CHG] Device AA:BB:CC:DD:EE:FF ManufacturerData.Key: 0x004c
[CHG] Device AA:BB:CC:DD:EE:FF ManufacturerData.Value:
  0x07 0x19 0x01 0x02
[NEW] Device 11:22:33:44:55:66 Office Speaker
[CHG] Device 11:22:33:44:55:66 RSSI: -71
[CHG] Device 11:22:33:44:55:66 UUID: Audio Sink (0000110b-0000-1000-8000-00805f9b34fb)
"""


class ParseBluetoothOutputTests(unittest.TestCase):
    def test_parses_device_properties_and_manufacturer_id(self):
        devices = parse_bluetoothctl_output(SAMPLE_BLUEZ_OUTPUT)
        self.assertEqual(len(devices), 2)
        airpods, speaker = devices
        self.assertEqual(airpods["name"], "AirPods Pro")
        self.assertEqual(airpods["rssi"], -48)
        self.assertIn("004c", airpods["manufacturer_ids"])
        self.assertIn("0000110b-0000-1000-8000-00805f9b34fb", airpods["uuids"])
        self.assertEqual(speaker["name"], "Office Speaker")
        self.assertEqual(speaker["rssi"], -71)
        self.assertEqual(speaker["manufacturer_ids"], [])

    def test_parses_info_command_properties(self):
        output = """\
Device AA:BB:CC:DD:EE:FF
        Name: AirPods Max
        Alias: AirPods Max
        Connected: no
        RSSI: -62
        UUID: Headset (00001108-0000-1000-8000-00805f9b34fb)
        ManufacturerData.Key: 0x004C
        ManufacturerData.Value:
          0x01 0x02 0x03
"""
        device = parse_bluetoothctl_output(output)[0]
        self.assertEqual(device["name"], "AirPods Max")
        self.assertEqual(device["rssi"], -62)
        self.assertIn("004c", device["manufacturer_ids"])
        self.assertFalse(device["connected"])
        analysis = analyze_device(device)
        self.assertTrue(analysis["candidate"])
        self.assertTrue(analysis["has_apple_manufacturer_id"])
        self.assertEqual(analysis["verdict"], "未検証")
        self.assertIn("偽装可能", analysis["summary"])

    def test_apple_company_id_does_not_make_device_an_airpods_candidate(self):
        device = {
            "address": "11:22:33:44:55:66",
            "name": "Apple Watch",
            "rssi": None,
            "uuids": [],
            "manufacturer_ids": ["004c"],
            "connected": False,
        }
        analysis = analyze_device(device)
        self.assertFalse(analysis["candidate"])
        self.assertTrue(analysis["has_apple_manufacturer_id"])
        self.assertEqual(analysis["verdict"], "未検証")
        self.assertEqual(analysis["masked_address"], "11:22:33:••:••:••")

    def test_name_match_is_case_insensitive_and_not_a_verdict(self):
        device = {
            "address": "01:02:03:04:05:06",
            "name": "my airpods clone",
            "uuids": [],
            "manufacturer_ids": [],
        }
        analysis = analyze_device(device)
        self.assertTrue(analysis["candidate"])
        self.assertEqual(analysis["verdict"], "未検証")
        self.assertFalse(analysis["has_apple_manufacturer_id"])

    def test_missing_bluetoothctl_returns_actionable_status(self):
        with patch("airpods_checker.bluetooth.shutil.which", return_value=None):
            status = bluetooth_status()
        self.assertFalse(status["ready"])
        self.assertEqual(status["reason"], "missing_bluetoothctl")
        self.assertTrue(any("apt install bluez" in item for item in status["setup"]))

    def test_powered_off_adapter_is_reported_without_turning_it_on(self):
        show_output = "Controller 00:11:22:33:44:55 (public)\n\tAlias: Local Adapter\n\tPowered: no\n"
        with patch("airpods_checker.bluetooth.shutil.which", return_value="/usr/bin/bluetoothctl"):
            with patch("airpods_checker.bluetooth._run_show", return_value=(0, show_output)):
                status = bluetooth_status()
        self.assertFalse(status["ready"])
        self.assertEqual(status["reason"], "adapter_off")
        self.assertTrue(any("Bluetooth 設定" in item for item in status["setup"]))

    def test_scan_lock_prevents_overlapping_scans(self):
        import airpods_checker.bluetooth as bluetooth_module

        bluetooth_module._SCAN_LOCK.acquire()
        try:
            with self.assertRaises(ScanBusy):
                scan_nearby_devices(5)
        finally:
            bluetooth_module._SCAN_LOCK.release()


if __name__ == "__main__":
    unittest.main()
