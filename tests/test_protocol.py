import json
import re
import unittest

from tests.bootstrap import ROOT, load

p = load("protocol")


class CommandTests(unittest.TestCase):
    def test_exact_legacy_yaml_packets(self):
        for path in (ROOT / "includes" / "switch").glob("sw*.yaml"):
            packets = re.findall(r'payload_(?:on|off):\s*"([^"]+)"', path.read_text(encoding="utf-8"))
            self.assertEqual(len(packets), 22)
            for channel in range(1, 11):
                with self.subTest(path=path.name, channel=channel):
                    self.assertEqual(p.manual_command(channel, 10), packets[(channel - 1) * 2])
                    self.assertEqual(p.manual_command(channel, 0), packets[(channel - 1) * 2 + 1])
            self.assertEqual(p.pause_command(10), packets[20])
            self.assertEqual(p.pause_command(0), packets[21])

    def test_high_bytes_and_checksum_carry(self):
        tokens = list(map(int, p.manual_command(30, 999).strip(".").split(".")))
        self.assertEqual(tokens[7:13], [0, 0, 2, 30, 3, 231])
        self.assertEqual(tokens[13:15], [1, 10])
        self.assertEqual(p.pause_command(1), ".1.2.3.4.3.2.1.0.0.7.0.1.0.8.9.8.7.6.7.8.9.9.")

    def test_invalid_manual_durations_and_channels(self):
        for channel, minutes in [(0, 5), (31, 5), (1, -1), (1, 1000), (1, 1.5), (True, 5), (1, False), ("1", 5)]:
            with self.subTest(channel=channel, minutes=minutes), self.assertRaises(ValueError):
                p.manual_command(channel, minutes)

    def test_pause_limits(self):
        p.pause_command(65535)
        for value in [-1, 65536, 1.5, True]:
            with self.assertRaises(ValueError):
                p.pause_command(value)

    def test_normalization(self):
        self.assertEqual(p.controller_id(" 21e "), "21E")
        self.assertEqual(p.topic_prefix("garden/297/"), "garden/297/")
        for value in ("", "ZZZ", "1234", "29", "2/7"):
            with self.assertRaises(ValueError):
                p.controller_id(value)
        for value in ("/", "297/+", "#", "297\0"):
            with self.assertRaises(ValueError):
                p.topic_prefix(value)


class TelemetryTests(unittest.TestCase):
    def test_diag_byte_is_validated_without_assuming_missing_means_zero(self):
        for value in (0, 13, 64, 77, 255):
            self.assertEqual(p.parse_sensor(json.dumps({"DiagByte": value}))["diag_byte"], value)
        for value in (-1, 256, 1.5, True, None, "bad"):
            self.assertNotIn("diag_byte", p.parse_sensor(json.dumps({"DiagByte": value})))
        self.assertNotIn("diag_byte", p.parse_sensor('{}'))

    def test_json_units_negative_temperature_and_disconnected_sensor(self):
        data = p.parse_sensor(json.dumps({"Chn": 513, "Pau": 0, "Alarm": 0, "Sens": {"Temp1": -3, "Temp2": 156, "Press": 35, "WSpd": 300, "Rain": "1", "Ms1": 42}}))
        self.assertEqual(data, {"channels": 513, "paused": False, "alarm": 0, "temperature_1": -3, "temperature_2": None, "pressure": 3.5, "flow": 300, "rain": True, "moisture_1": 42})
        self.assertEqual(p.parse_sensor('{"Sens":{"Temp1":254}}')["temperature_1"], -2)
        self.assertIsNone(p.parse_sensor('{"Sens":{"Temp2":-100}}')["temperature_2"])

    def test_json_invalid_values_do_not_become_real_measurements(self):
        result = p.parse_sensor('{"Chn":-1,"Pau":99,"Sens":{"Press":"NaN","WSpd":-1,"Ms1":101,"Rain":2,"Temp1":{}}}')
        self.assertNotIn("channels", result)
        self.assertNotIn("paused", result)
        self.assertTrue(all(value is None for value in result.values()))
        for payload in ("[]", "null", "{", "x" * 17000):
            with self.assertRaises(ValueError):
                p.parse_sensor(payload)

    def test_sensor_power_fields_are_already_decoded_by_esp(self):
        data = p.parse_sensor('{"Voltage":264,"Current":260}')
        self.assertEqual(data["voltage"], 26.4)
        self.assertEqual(data["current"], .260)
        self.assertIsNone(p.parse_sensor('{"Voltage":100,"Current":0}')["voltage"])
        self.assertIsNone(p.parse_sensor('{"Voltage":0,"Current":0}')["current"])

    def test_name_ranges_and_timestamp(self):
        self.assertEqual(p.parse_names("1796070000|Газон|Теплица", 1), (1796070000, {1: "Газон", 2: "Теплица"}))
        self.assertEqual(p.parse_names("1796070000|Капля", 11)[1], {11: "Капля"})
        with self.assertRaises(ValueError):
            p.parse_names("bad|Name", 1)

    def test_param_allows_wifi_diagnostics_but_ignores_avr_readings(self):
        self.assertEqual(p.parse_firmware('{"AvrVer":182,"EspVer":47,"RSSI":-57,"Cykl":12000,"Chn":123,"Sens":{"Temp1":99}}'), {"avr_version":"182", "esp_version":"47", "rssi":-57})
        self.assertEqual(p.parse_firmware('{"AvrVer":0,"EspVer":"bad"}'), {})
        for value in (10, -128, "bad", True):
            self.assertIsNone(p.parse_firmware(json.dumps({"RSSI":value}))["rssi"])
