import asyncio
import unittest

from tests.bootstrap import load

c = load("commands")


class CommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.notifications = []
        self.tracker = c.CommandTracker(lambda:self.notifications.append(True))

    def tearDown(self):
        self.tracker.close()

    async def test_only_new_live_matching_chn_from_command_broker_confirms(self):
        receipt = self.tracker.begin("main", 3, True, 5, 10)
        for host, revision, mask, retained in (("main", 6, 4, True), ("reserve", 6, 4, False), ("main", 5, 4, False), ("main", 6, 0, False)):
            self.tracker.observe(host, revision, mask, retained)
            self.assertFalse(receipt.future.done())
        self.tracker.observe("main", 7, 4, False)
        self.assertEqual(await receipt.future, "confirmed")
        self.assertIn("SENSOR.Chn", receipt.reason)
        self.assertFalse(self.tracker.pending)

    async def test_stop_confirms_bit_clear_not_all_channels_off(self):
        receipt = self.tracker.begin("main", 1, False, 0, 10)
        self.tracker.observe("main", 1, 2, False)
        self.assertEqual(await receipt.future, "confirmed")

    async def test_timeout_does_not_retry_or_invent_state(self):
        receipt = self.tracker.begin("main", 1, True, 0, .001)
        self.assertEqual(await receipt.future, "unconfirmed")
        self.assertEqual(len(self.notifications), 1)
        self.assertFalse(self.tracker.pending)

    async def test_new_command_supersedes_previous_wait_for_same_channel(self):
        old = self.tracker.begin("main", 1, True, 0, 10)
        new = self.tracker.begin("main", 1, False, 0, 10)
        self.assertEqual(await old.future, "superseded")
        self.tracker.observe("main", 1, 1, False)
        self.assertFalse(new.future.done())
        self.tracker.observe("main", 2, 0, False)
        self.assertEqual(await new.future, "confirmed")

    async def test_disconnect_completes_only_that_brokers_pending_commands(self):
        main = self.tracker.begin("main", 1, True, 0, 10)
        other = self.tracker.begin("reserve", 2, True, 0, 10)
        self.tracker.disconnect("main")
        self.assertEqual(await main.future, "unconfirmed")
        self.assertFalse(other.future.done())

    async def test_close_cancels_wait_without_sending_stop(self):
        receipt = self.tracker.begin("main", 1, True, 0, 10)
        self.tracker.close()
        self.assertEqual(await receipt.future, "unconfirmed")
        self.assertFalse(self.tracker.pending)
