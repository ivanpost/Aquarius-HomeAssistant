"""Small HA lifecycle double for transport tests, not a substitute for HA tests.

The protocol and MQTT client are real. HA's coordinator only supplies its
notification and background-task lifecycle in these tests.
"""

import asyncio
import sys
import types

import voluptuous as vol


def module(name):
    result = types.ModuleType(name)
    sys.modules[name] = result
    return result


class Coordinator:
    @classmethod
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, hass, logger, **kwargs):
        self.hass = hass
        self.updates = 0

    def async_set_updated_data(self, data):
        self.data = data
        self.updates += 1


class Flow:
    def __init_subclass__(cls, **kwargs):
        pass

    def async_show_menu(self, **kwargs):
        return {"type": "menu", **kwargs}

    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}

    async def async_set_unique_id(self, unique_id):
        self.unique_id = unique_id

    def _abort_if_unique_id_configured(self):
        pass

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}


class FakeHass:
    async def async_add_executor_job(self, function, *args):
        return await asyncio.to_thread(function, *args)


def install():
    if "homeassistant" in sys.modules:
        return
    module("homeassistant")
    config = module("homeassistant.config_entries")
    config.ConfigEntry = object
    config.ConfigFlow = Flow
    config.OptionsFlow = Flow
    constants = module("homeassistant.const")
    for key in ["HOST", "PASSWORD", "PORT", "SSL", "USERNAME"]:
        setattr(constants, f"CONF_{key}", key.lower())
    core = module("homeassistant.core")
    core.HomeAssistant = FakeHass
    core.callback = lambda function: function
    errors = module("homeassistant.exceptions")
    errors.HomeAssistantError = type("HomeAssistantError", (Exception,), {})
    module("homeassistant.helpers")
    coordinator = module("homeassistant.helpers.update_coordinator")
    coordinator.DataUpdateCoordinator = Coordinator
    validation = module("homeassistant.helpers.config_validation")
    validation.string = str
    validation.positive_int = vol.All(vol.Coerce(int), vol.Range(min=0))
    selector = module("homeassistant.helpers.selector")
    selector.SelectSelector = lambda config: vol.In(config["options"])
