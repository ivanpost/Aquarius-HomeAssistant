import unittest

from tests.bootstrap import load

ControllerState = load("state").ControllerState


class StateTests(unittest.TestCase):
    def setUp(self):
        self.state = ControllerState(["main", "reserve"])
        for host in self.state.brokers:
            self.state.set_connected(host, True)

    def lwt(self, host="main", value="1", now=100):
        self.state.ingest(host, "tele/Aquarius/LWT", value, True, now)

    def feed(self, host="main", payload='{"Chn":1,"Pau":0,"Alarm":0}', retained=False, now=100):
        self.state.ingest(host, "tele/Aquarius/SENSOR", payload, retained, now)

    def test_retained_lwt_alone_defines_availability(self):
        self.lwt()
        self.assertEqual(self.state.active_host(), "main")
        self.assertIsNone(self.state.channel_on(1))
        self.feed(retained=True)
        self.assertTrue(self.state.channel_on(1))

    def test_bit_64_suppresses_pressure_and_flow_even_if_readings_are_nonzero(self):
        self.lwt()
        self.assertIsNone(self.state.has_water_sensors)
        self.feed(payload='{"DiagByte":13,"Sens":{"Press":0,"WSpd":0}}', retained=True)
        self.assertTrue(self.state.has_water_sensors)
        self.assertEqual(self.state.value("pressure"), 0)
        self.feed(payload='{"DiagByte":77,"Sens":{"Press":35,"WSpd":9}}')
        self.assertFalse(self.state.has_water_sensors)
        self.assertIsNone(self.state.value("pressure"))
        self.assertIsNone(self.state.value("flow"))
        self.feed(payload='{"Sens":{"Press":12,"WSpd":1}}', now=101)
        self.assertFalse(self.state.has_water_sensors)
        self.assertIsNone(self.state.value("pressure"))
        self.feed(payload='{"DiagByte":13}', now=102)
        self.assertTrue(self.state.has_water_sensors)
        self.assertEqual(self.state.value("pressure"), 1.2)

    def test_missing_invalid_or_param_diag_does_not_invent_or_replace_capabilities(self):
        self.lwt()
        self.feed(payload='{"Sens":{"Press":35}}')
        self.assertIsNone(self.state.has_water_sensors)
        self.state.ingest("main", "tele/Aquarius/PARAM", '{"DiagByte":0}', False, 101)
        self.assertIsNone(self.state.has_water_sensors)
        self.feed(payload='{"DiagByte":64}', now=102)
        self.feed(payload='{"DiagByte":-1}', now=103)
        self.assertFalse(self.state.has_water_sensors)
        self.feed(payload='{"DiagByte":0}', retained=True, now=104)
        self.assertFalse(self.state.has_water_sensors)
        self.state.set_connected("main", False)
        self.assertIsNone(self.state.has_water_sensors)

    def test_water_sensor_capability_follows_the_active_broker_without_mixing_routes(self):
        self.lwt()
        self.lwt("reserve")
        self.feed(payload='{"Chn":0,"DiagByte":64,"Sens":{"Press":35}}')
        self.feed("reserve", payload='{"Chn":0,"DiagByte":0,"Sens":{"Press":25}}', retained=True, now=101)
        self.assertEqual(self.state.active_host(), "main")
        self.assertFalse(self.state.has_water_sensors)
        self.assertIsNone(self.state.value("pressure"))
        self.feed("reserve", payload='{"Chn":0}', now=102)
        self.assertTrue(self.state.has_water_sensors)
        self.assertEqual(self.state.value("pressure"), 2.5)
        self.state.set_connected("reserve", False)
        self.assertFalse(self.state.has_water_sensors)
        self.assertIsNone(self.state.value("pressure"))


    def test_sensor_alone_cannot_mark_device_online(self):
        self.feed()
        self.assertIsNone(self.state.active_host())
        self.lwt(value="0")
        self.feed(now=101)
        self.assertIsNone(self.state.active_host())
        self.assertFalse(self.state.brokers["main"].online)

    def test_silence_does_not_expire_lwt_or_measurements(self):
        self.lwt()
        self.feed(payload='{"Chn":1,"Sens":{"Temp1":20}}')
        self.state.ingest("main", "tele/Aquarius/PARAM", '{"AvrVer":182}', False, 999999)
        self.assertEqual(self.state.active_host(), "main")
        self.assertEqual(self.state.value("temperature_1"), 20)
        self.assertTrue(self.state.channel_on(1))

    def test_offline_lwt_invalidates_state_immediately(self):
        self.lwt()
        self.feed()
        self.lwt(value="0", now=101)
        self.assertIsNone(self.state.active_host())
        self.assertIsNone(self.state.value("channels"))

    def test_reconnect_needs_lwt_but_not_live_sensor(self):
        self.lwt()
        self.feed()
        self.state.set_connected("main", False)
        self.state.set_connected("main", True)
        self.assertIsNone(self.state.active_host())
        self.lwt(now=102)
        self.assertEqual(self.state.active_host(), "main")
        self.assertIsNone(self.state.value("channels"))
        self.feed(retained=True, payload='{"Chn":2}', now=103)
        self.assertTrue(self.state.channel_on(2))

    def test_primary_preferred_until_live_sensor_resolves_two_online_routes(self):
        self.lwt()
        self.lwt("reserve", now=101)
        self.feed("reserve", payload='{"Chn":2}', retained=True, now=101)
        self.assertEqual(self.state.active_host(), "main")
        self.feed("reserve", payload='{"Chn":2}', now=103)
        self.assertEqual(self.state.active_host(), "reserve")
        self.state.set_connected("reserve", False)
        self.assertEqual(self.state.active_host(), "main")

    def test_only_sensor_can_supply_measurements_and_channels(self):
        self.lwt()
        self.feed(payload='{"Chn":1,"Sens":{"Temp1":20}}')
        self.state.ingest("main", "tele/Aquarius/PARAM", '{"AvrVer":182,"EspVer":47,"Chn":0,"RSSI":-40,"Cykl":12000,"Sens":{"Temp1":99}}', False, 200)
        self.state.ingest("main", "aqua_kontr", "malformed old stream", False, 201)
        self.assertEqual(self.state.value("channels"), 1)
        self.assertEqual(self.state.value("temperature_1"), 20)
        self.assertEqual(self.state.value("avr_version"), "182")
        self.assertEqual(self.state.value("rssi"), -40)
        self.assertIsNone(self.state.value("cycles"))

    def test_moisture_requires_firmware_strictly_greater_than_200(self):
        self.lwt()
        self.feed(payload='{"Sens":{"Ms1":42,"Ms2":0}}')
        for version in (None, 182, 200, 201, 212):
            if version is not None:
                self.state.ingest("main", "tele/Aquarius/PARAM", '{"AvrVer":%d}' % version, True, 101)
            if version is None or version <= 200:
                self.assertIsNone(self.state.value("moisture_1"))
            else:
                self.assertEqual(self.state.value("moisture_1"), 42)
                self.assertEqual(self.state.value("moisture_2"), 0)
        self.lwt(value="0")
        self.assertTrue(self.state.is_30_channel)
        self.assertIsNone(self.state.value("moisture_1"))

    def test_retained_state_cannot_overwrite_live_reading_on_same_connection(self):
        self.lwt()
        self.feed(payload='{"Chn":2}')
        self.feed(payload='{"Chn":1}', retained=True, now=101)
        self.assertTrue(self.state.channel_on(2))
        self.assertEqual(self.state.brokers["main"].channel_revision, 1)

    def test_names_use_newest_timestamp_from_either_broker(self):
        self.state.ingest("main", "names10", "200|Газон", True, 100)
        self.state.ingest("reserve", "names10", "100|Старое", True, 101)
        self.assertEqual(self.state.names[1], "Газон")
        self.state.ingest("reserve", "names30", "10|Теплица", True, 101)
        self.assertEqual(self.state.names[11], "Теплица")

    def test_malformed_sensor_does_not_change_revision_or_state(self):
        self.lwt()
        self.feed()
        with self.assertRaises(ValueError):
            self.feed(payload="garbage")
        self.assertEqual(self.state.brokers["main"].channel_revision, 1)
        self.assertTrue(self.state.channel_on(1))
