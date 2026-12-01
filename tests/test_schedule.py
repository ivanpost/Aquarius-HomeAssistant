from datetime import datetime, timezone
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

import yaml

from tests.bootstrap import load, ROOT

s = load("schedule")


def config(days=("mon", "wed", "fri"), start="06:00:00", minutes=17, entity="switch.renamed"):
    return {"variables": {"aquarius_schedule": {"channel_entity": entity, "weekdays": list(days), "start_time": start, "minutes": minutes}}}


class ScheduleTests(unittest.TestCase):
    def test_next_weekday_uses_ha_timezone(self):
        p = s.Program.from_config(config())
        zone = ZoneInfo("Europe/Samara")
        # Tuesday in Samara although still Monday in UTC.
        now = datetime.fromisoformat("2026-11-30T22:00:00+00:00")
        self.assertEqual(p.next_run(now, zone).isoformat(), "2026-12-02T06:00:00+04:00")

    def test_past_occurrence_is_never_replayed(self):
        p = s.Program.from_config(config(days=["tue"]))
        zone = ZoneInfo("Europe/Samara")
        now = datetime.fromisoformat("2026-12-01T06:01:00+04:00")
        self.assertEqual(p.next_run(now, zone).date().isoformat(), "2026-12-08")
        self.assertFalse(p.due(now.replace(minute=0), now, zone))

    def test_current_trigger_allows_short_loop_delay_but_not_manual_or_wrong_day(self):
        p = s.Program.from_config(config(days=["tue"]))
        zone = ZoneInfo("Europe/Samara")
        triggered = datetime.fromisoformat("2026-12-01T06:00:02.321+04:00")
        self.assertTrue(p.due(triggered, triggered, zone))
        self.assertFalse(p.due(triggered.replace(tzinfo=None), triggered, zone))
        self.assertFalse(p.due(triggered.replace(hour=7), triggered.replace(hour=7), zone))
        wrong_day = triggered.replace(day=2)
        self.assertFalse(p.due(wrong_day, wrong_day, zone))

    def test_spring_dst_nonexistent_time_is_skipped(self):
        p = s.Program.from_config(config(days=["sun"], start="02:30:00"))
        zone = ZoneInfo("Europe/Berlin")
        now = datetime.fromisoformat("2027-03-28T00:00:00+01:00")
        self.assertEqual(p.next_run(now, zone).isoformat(), "2027-04-04T02:30:00+02:00")

    def test_fall_dst_fold_is_not_repeated_after_an_attempt(self):
        p = s.Program.from_config(config(days=["sun"], start="02:30:00"))
        zone = ZoneInfo("Europe/Berlin")
        now = datetime.fromisoformat("2027-10-31T02:45:00+02:00")
        self.assertEqual(p.next_run(now, zone).isoformat(), "2027-10-31T02:30:00+01:00")
        self.assertEqual(p.next_run(now, zone, "2027-10-31T02:30:00").date().isoformat(), "2027-11-07")

    def test_invalid_inputs_are_rejected(self):
        for kwargs in ({"minutes":0}, {"minutes":1000}, {"minutes":1.5}, {"days":[]}, {"days":["bad"]}, {"entity":"number.duration"}, {"start":"06:00:00+04:00"}):
            with self.subTest(kwargs=kwargs), self.assertRaises((ValueError, TypeError)):
                s.Program.from_config(config(**kwargs))

    def test_blueprint_uses_time_trigger_and_does_not_change_manual_duration(self):
        class Loader(yaml.SafeLoader):
            pass
        Loader.add_constructor("!input", lambda loader, node: ("input", loader.construct_scalar(node)))
        blueprint = yaml.load((ROOT / "custom_components/aquarius/blueprints/channel_schedule_v1.yaml").read_text(encoding="utf-8"), Loader=Loader)
        self.assertEqual(blueprint["triggers"][0]["trigger"], "time")
        self.assertEqual(blueprint["triggers"][0]["weekday"], ("input", "weekdays"))
        self.assertEqual(blueprint["actions"][0]["action"], "aquarius.run_program")
        self.assertNotIn("number.", str(blueprint))
