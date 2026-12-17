"""Constants for the Lunatico Dragonfly integration."""

DOMAIN = "lunatico_dragonfly"
MANUFACTURER = "Lunatico Astronomia"
MODEL = "Dragonfly"

CONF_CONNECTION = "connection"
DEFAULT_DIRECT_PORT = 80
DEFAULT_BRIDGE_PORT = 8080

CONF_SCAN_INTERVAL = "scan_interval"
CONF_ROOF = "roof"
CONF_ROOF_ENABLED = "roof_enabled"
CONF_OPEN_RELAY = "open_relay"
CONF_CLOSE_RELAY = "close_relay"
CONF_OPEN_SENSOR = "open_sensor"
CONF_CLOSED_SENSOR = "closed_sensor"
CONF_BUTTON_MODE = "button_mode"
CONF_PULSE_SECONDS = "pulse_seconds"
CONF_TRAVEL_TIMEOUT = "travel_timeout"
CONF_MOVE_REQUIRES_ON = "move_requires_on"
CONF_OPEN_BLOCKED_BY = "open_blocked_by"

DEFAULT_SCAN_INTERVAL_SECONDS = 5
# While the roof is moving, poll this often so a limit switch is noticed promptly.
MOVING_POLL_SECONDS = 1
DEFAULT_PULSE_SECONDS = 0.5
DEFAULT_TRAVEL_TIMEOUT_SECONDS = 60
