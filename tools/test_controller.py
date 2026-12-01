"""Explicit bench test: one timed ON, one OFF, passive SENSOR.Chn confirmation.

Uses the component's real coordinator and aiomqtt, with only HA lifecycle
objects replaced by the local test double. No read requests or program writes.
Run only against a controller whose owner has authorized physical switching.
"""

import argparse
import asyncio
import getpass
import json
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.bootstrap import load
from tests.ha_stub import FakeHass, install

install()
c = load("coordinator")
p = load("protocol")


async def test(args, password):
    published = []
    subscribed = []
    client_class = c.aiomqtt.Client

    class ObservedClient(client_class):
        async def subscribe(self, topic, **kwargs):
            subscribed.append(topic)
            return await super().subscribe(topic, **kwargs)

        async def publish(self, topic, payload=None, **kwargs):
            published.append({"topic": topic, "payload": payload, **kwargs})
            return await super().publish(topic, payload, **kwargs)

    c.aiomqtt.Client = ObservedClient
    entry = SimpleNamespace(
        data={"controller_id":args.controller, "channel_count":args.channels, "host":args.host,
              "reserve_host":"", "port":args.port, "topic_prefix":args.controller+"/",
              "username":args.controller, "password":password, "ssl":False}, options={},
        async_create_background_task=lambda hass, coro, name:asyncio.create_task(coro, name=name),
    )
    coordinator = c.AquariusCoordinator(FakeHass(), entry, None)
    start_attempted = stop_attempted = False
    try:
        coordinator.start()
        async with asyncio.timeout(15):
            while not coordinator.online or coordinator.value("channels") is None:
                await asyncio.sleep(.05)
        before = int(coordinator.value("channels"))
        if before & (1 << (args.channel - 1)):
            raise RuntimeError("Selected channel is already on; bench test not started")
        if published:
            raise RuntimeError("Unexpected MQTT publication before manual action")
        print(json.dumps({"controller":args.controller,"initial_chn":before,"availability":"LWT=1",
                          "subscribed":subscribed,"startup_publications":len(published)},ensure_ascii=False),flush=True)
        start_attempted = True
        receipt = await coordinator.async_start_channel(args.channel, 1)
        on_status = await receipt.future
        print(json.dumps({"action":"on","status":on_status,"chn":coordinator.value("channels"),"reason":receipt.reason},ensure_ascii=False),flush=True)
        stop_attempted = True
        receipt = await coordinator.async_stop_channel(args.channel)
        off_status = await receipt.future
        print(json.dumps({"action":"off","status":off_status,"chn":coordinator.value("channels"),"reason":receipt.reason},ensure_ascii=False),flush=True)
        expected = [p.manual_command(args.channel, 1),p.manual_command(args.channel, 0)]
        if [item["payload"] for item in published] != expected:
            raise RuntimeError("Unexpected or repeated publications")
        print(json.dumps({"published":published,"only_one_on_and_one_off":True},ensure_ascii=False),flush=True)
        if on_status != "confirmed" or off_status != "confirmed":
            raise RuntimeError("One or more channel states were not confirmed")
    finally:
        try:
            if start_attempted and not stop_attempted:
                receipt = await coordinator.async_stop_channel(args.channel)
                print(json.dumps({"cleanup_stop":await receipt.future},ensure_ascii=False),flush=True)
        finally:
            await coordinator.async_stop()
            c.aiomqtt.Client = client_class


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controller", required=True, type=p.controller_id)
    parser.add_argument("--channel", type=int, default=1, choices=range(1,31))
    parser.add_argument("--channels", type=int, default=10, choices=[6,10,30])
    parser.add_argument("--host", default="mqtt.hi-garden.ru")
    parser.add_argument("--port", type=int, default=18883)
    args = parser.parse_args()
    password = getpass.getpass("MQTT password: ")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(test(args, password))
