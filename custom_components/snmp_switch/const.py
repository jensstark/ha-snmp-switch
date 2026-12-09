"""Constants of the SNMP Switch integration."""

from __future__ import annotations

from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "snmp_switch"
PLATFORMS: Final = [Platform.BINARY_SENSOR, Platform.SENSOR]

DEFAULT_PORT: Final = 161
DEFAULT_COMMUNITY: Final = "public"

CONF_COMMUNITY: Final = "community"
CONF_SCAN_INTERVAL_SECONDS: Final = "scan_interval_seconds"
DEFAULT_SCAN_INTERVAL_SECONDS: Final = 30
MIN_SCAN_INTERVAL_SECONDS: Final = 10
MAX_SCAN_INTERVAL_SECONDS: Final = 600

# Options: the selected ports as {ifIndex (str): {"number", "if_name", "label"}}
# and the features found when the switch was last examined.
CONF_PORTS: Final = "ports"
CONF_FEATURES: Final = "features"
CONF_TEMPERATURE_SENSORS: Final = "temperature_sensors"
# Selection field of the flows, and the per-port label fields "label_<number>".
CONF_SELECTED: Final = "selected_ports"
LABEL_PREFIX: Final = "label_"
# Translations exist for label_1 ... label_MAX_LABELLED_PORT.
MAX_LABELLED_PORT: Final = 64

# Seconds per SNMP request and retries; the switch answers within milliseconds.
REQUEST_TIMEOUT: Final = 2.0
REQUEST_RETRIES: Final = 2
# Varbinds per GET and max-repetitions per GETBULK. Some switches (TP-Link
# Omada) time out on GETBULK with 25 repetitions but are reliable at 10.
GET_CHUNK: Final = 20
MAX_REPETITIONS: Final = 10
# Ports with more learned addresses (uplinks) list none in the attribute.
MAX_LISTED_MACS: Final = 16
