"""Diagnostics of the SNMP Switch integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_COMMUNITY, CONF_PORTS
from .coordinator import CONF_DEVICE, SnmpSwitchConfigEntry

TO_REDACT = {CONF_COMMUNITY, CONF_HOST, "mac", "serial", "unique_id", "title"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SnmpSwitchConfigEntry
) -> dict[str, Any]:
    """Return the entry and the last poll without community, addresses or neighbours."""
    coordinator = entry.runtime_data
    options = {key: value for key, value in entry.options.items() if key != CONF_PORTS}
    options[CONF_DEVICE] = async_redact_data(dict(entry.options.get(CONF_DEVICE, {})), TO_REDACT)
    result: dict[str, Any] = {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": options,
            "ports": [
                {"if_index": port.if_index, "number": port.number, "if_name": port.if_name}
                for port in coordinator.ports
            ],
        },
        "last_update_success": coordinator.last_update_success,
        "poll": None,
    }
    data = coordinator.data
    if data is not None:
        result["poll"] = {
            "uptime": data.uptime,
            "cpu": data.cpu,
            "memory": data.memory,
            "firmware": data.firmware,
            "temperatures": data.temperatures,
            "ports": {
                if_index: {
                    "link": port.link,
                    "admin_up": port.admin_up,
                    "speed": port.speed,
                    "rx_rate": port.rx_rate,
                    "tx_rate": port.tx_rate,
                    "errors": port.errors,
                    "discards": port.discards,
                    "mac_count": port.mac_count,
                    "neighbour": port.neighbour is not None,
                    "loop_state": port.loop_state,
                }
                for if_index, port in data.ports.items()
            },
        }
    return result
