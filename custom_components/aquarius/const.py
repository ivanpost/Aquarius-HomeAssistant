"""Constants for the Aquarius integration."""

DOMAIN = "aquarius"
DEFAULT_HOST = "mqtt.hi-garden.ru"
DEFAULT_RESERVE_HOST = "mqtt.hi-device.ru"
DEFAULT_PORT = 18883
DEFAULT_MINUTES = 5
COMMAND_CONFIRM_TIMEOUT = 10
VERSION = "0.3.3"
MAX_MINUTES = 999
CONF_CONTROLLER_ID = "controller_id"
CONF_PREFIX = "topic_prefix"
CONF_CHANNEL_COUNT = "channel_count"
CONF_RESERVE_HOST = "reserve_host"
CONF_DEFAULT_MINUTES = "default_minutes"
CONF_PUMP_CHANNEL = "pump_channel"
CONF_HAS_PRESSURE_SENSOR = "has_pressure_sensor"
CONF_PRESSURE_SENSOR_MODE = "pressure_sensor_mode"
PRESSURE_SENSOR_MODES = ("auto", "present", "absent")

TOPICS = (
    "tele/Aquarius/LWT",
    "tele/Aquarius/SENSOR",
    "tele/Aquarius/PARAM",
    "names10",
    "names30",
)
