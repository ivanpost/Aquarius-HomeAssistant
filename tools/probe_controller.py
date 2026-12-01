"""Passively read LWT/SENSOR. This diagnostic never publishes MQTT packets."""

import argparse
import asyncio
import getpass
import importlib
import json
import os
from pathlib import Path
import sys
import types
import uuid

import aiomqtt

root = Path(__file__).resolve().parents[1]
package = types.ModuleType("aquarius_probe")
package.__path__ = [str(root / "custom_components" / "aquarius")]
sys.modules[package.__name__] = package
protocol = importlib.import_module("aquarius_probe.protocol")


async def probe(args, password):
    prefix = protocol.topic_prefix(args.prefix or args.controller)
    seen = set()
    async with aiomqtt.Client(hostname=args.host, port=args.port, username=args.controller, password=password, identifier=f"ha_probe_{uuid.uuid4().hex[:12]}", timeout=10) as client:
        topics = ["tele/Aquarius/LWT", "tele/Aquarius/SENSOR"]
        if args.show_metadata:
            topics.append("tele/Aquarius/PARAM")
        for suffix in topics:
            await client.subscribe(prefix + suffix, qos=0)
        try:
            async with asyncio.timeout(args.seconds):
                async for message in client.messages:
                    topic = str(message.topic).removeprefix(prefix)
                    payload = bytes(message.payload).decode("utf-8")
                    try:
                        if topic.endswith("LWT"):
                            values = {"online": payload.strip() == "1"}
                        elif topic.endswith("SENSOR"):
                            values = protocol.parse_sensor(payload)
                            if args.show_json:
                                print(json.dumps({"sensor_json": json.loads(payload)}, ensure_ascii=True), flush=True)
                        elif topic.endswith("PARAM"):
                            metadata = json.loads(payload)
                            values = {"fields": list(metadata), "firmware": {key: value for key, value in metadata.items() if any(token in key.lower() for token in ("ver", "avr", "esp", "firm"))}}
                        else:
                            continue
                    except ValueError:
                        print(json.dumps({"topic": topic, "invalid_payload": True}))
                        continue
                    signature = (topic, json.dumps(values, sort_keys=True))
                    if signature not in seen:
                        print(json.dumps({"topic": topic, "retained": message.retain, "values": values}, ensure_ascii=True), flush=True)
                        seen.add(signature)
        except TimeoutError:
            pass
    if not seen:
        raise SystemExit("No telemetry received")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--controller", required=True)
    parser.add_argument("--host", default="mqtt.hi-garden.ru")
    parser.add_argument("--port", type=int, default=18883)
    parser.add_argument("--prefix")
    parser.add_argument("--seconds", type=int, default=12)
    parser.add_argument("--show-json", action="store_true", help="Print SENSOR JSON to inspect firmware field names")
    parser.add_argument("--show-metadata", action="store_true", help="Inspect PARAM field names and firmware identity only")
    args = parser.parse_args()
    password = os.environ.get("AQUARIUS_MQTT_PASSWORD") or getpass.getpass("MQTT password: ")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(probe(args, password))
