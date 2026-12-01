"""Exercise the installed aiomqtt client against a tiny local MQTT 3.1.1 peer.

No connection to Aquarius, Home Assistant, or the manufacturer's cloud is made.
"""

import asyncio
import contextlib
import json
import struct
import sys
import unittest

from tests.bootstrap import load
from tests.test_runtime import make_coordinator

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

p = load("protocol")
flow_module = load("config_flow")


def packet(first, body):
    length = len(body)
    remaining = []
    while True:
        digit = length % 128
        length //= 128
        remaining.append(digit | (128 if length else 0))
        if not length:
            return bytes([first, *remaining]) + body


async def receive(reader):
    first = (await reader.readexactly(1))[0]
    length = 0
    multiplier = 1
    for _ in range(4):
        digit = (await reader.readexactly(1))[0]
        length += (digit & 127) * multiplier
        if not digit & 128:
            return first, await reader.readexactly(length)
        multiplier *= 128
    raise ValueError("bad MQTT length")


class LocalBroker:
    def __init__(self):
        self.writers = set()
        self.published = []
        self.mask = 0
        self.subscribed = []

    async def start(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def close(self):
        for writer in tuple(self.writers):
            writer.close()
        self.server.close()
        await self.server.wait_closed()

    async def handle(self, reader, writer):
        self.writers.add(writer)
        try:
            while True:
                first, body = await receive(reader)
                kind = first >> 4
                if kind == 1:
                    writer.write(packet(0x20, b"\x00\x00"))
                elif kind == 8:
                    writer.write(packet(0x90, body[:2] + b"\x00"))
                    length = int.from_bytes(body[2:4], "big")
                    topic = body[4:4+length].decode()
                    self.subscribed.append(topic)
                    initial = {"297/tele/Aquarius/LWT":"1", "297/tele/Aquarius/SENSOR":json.dumps({"Chn":0,"Pau":0,"Alarm":0}), "297/tele/Aquarius/PARAM":json.dumps({"AvrVer":182,"EspVer":47})}
                    if topic in initial:
                        encoded = topic.encode()
                        writer.write(packet(0x31, struct.pack("!H", len(encoded)) + encoded + initial[topic].encode()))
                elif kind == 3:
                    length = int.from_bytes(body[:2], "big")
                    topic = body[2:2 + length].decode()
                    payload = body[2 + length:].decode()
                    self.published.append((topic, payload, first & 15))
                    if payload == p.manual_command(1, 10):
                        self.mask = 1
                    if payload == p.manual_command(1, 0):
                        self.mask = 0
                    if payload in (p.manual_command(1, 10), p.manual_command(1, 0)):
                        response_topic = b"297/tele/Aquarius/SENSOR"
                        response = json.dumps({"Chn": self.mask, "Pau": 0, "Alarm": 0}).encode()
                        writer.write(packet(0x30, struct.pack("!H", len(response_topic)) + response_topic + response))
                elif kind == 12:
                    writer.write(packet(0xD0, b""))
                elif kind == 14:
                    break
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.writers.discard(writer)
            writer.close()
            with contextlib.suppress(ConnectionError):
                await writer.wait_closed()


async def until(predicate, seconds=4):
    async with asyncio.timeout(seconds):
        while not predicate():
            await asyncio.sleep(0.01)


class WireTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.broker = LocalBroker()
        await self.broker.start()
        self.coordinator = make_coordinator("127.0.0.1", "", self.broker.port)

    async def asyncTearDown(self):
        await self.coordinator.async_stop()
        await self.broker.close()

    async def test_real_client_is_silent_then_sends_each_manual_command_once(self):
        self.coordinator.start()
        await until(lambda: self.coordinator.online and self.coordinator.value("channels") == 0)
        self.assertEqual(self.coordinator.value("channels"), 0)
        self.assertEqual(self.broker.published, [])
        self.assertNotIn("297/aqua_kontr", self.broker.subscribed)
        receipt = await self.coordinator.async_start_channel(1, 10)
        self.assertEqual(await receipt.future, "confirmed")
        self.assertEqual(self.coordinator.value("channels"), 1)
        receipt = await self.coordinator.async_stop_channel(1)
        self.assertEqual(await receipt.future, "confirmed")
        self.assertEqual(self.coordinator.value("channels"), 0)
        self.assertEqual(self.broker.published, [("297/aqua_smart", p.manual_command(1, 10), 0), ("297/aqua_smart", p.manual_command(1, 0), 0)])
        # A dropped MQTT session immediately removes permission to send.
        for writer in tuple(self.broker.writers):
            writer.close()
        await until(lambda: not self.coordinator.online)
        with self.assertRaises(Exception):
            await self.coordinator.async_start_channel(1, 5)

    async def test_configuration_check_subscribes_without_hardware_commands(self):
        error = await flow_module._check_brokers(self.coordinator.hass, self.coordinator.entry.data)
        self.assertIsNone(error)
        self.assertEqual(self.broker.published, [])
