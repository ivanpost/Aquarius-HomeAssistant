"""Import the protocol without importing Home Assistant's package initializer."""

import importlib
from pathlib import Path
import sys
import types

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "aquarius_under_test"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(ROOT / "custom_components" / "aquarius")]
sys.modules.setdefault(PACKAGE, package)


def load(name):
    return importlib.import_module(f"{PACKAGE}.{name}")


def raw_fields(**overrides):
    fields = [0] * 37
    defaults = {1: 13, 2: 25, 3: 40, 4: 3, 5: 255, 6: 20, 7: 0, 8: 1, 9: 2, 12: 2, 19: 0, 20: 181, 27: 60, 28: 0, 29: 45, 30: 20, 31: 0, 35: 10, 36: 164}
    defaults.update({int(key.removeprefix("p")): value for key, value in overrides.items()})
    for index, value in defaults.items():
        fields[index] = value
    return fields[1:]


def raw_payload(**overrides):
    return ".".join(map(str, raw_fields(**overrides)))
