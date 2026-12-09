"""Coordinator of the SNMP Switch integration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SwitchClient, SwitchData, SwitchError
from .const import (
    CONF_FEATURES,
    CONF_PORTS,
    CONF_SCAN_INTERVAL_SECONDS,
    CONF_TEMPERATURE_SENSORS,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    DOMAIN,
)
from .snmp import SnmpConnectionError

_LOGGER = logging.getLogger(__name__)

type SnmpSwitchConfigEntry = ConfigEntry[SnmpSwitchCoordinator]

CONF_DEVICE = "device"
CONF_FIRMWARE_OID = "firmware_oid"


@dataclass(frozen=True, slots=True)
class SelectedPort:
    """A port chosen in the options."""

    if_index: int
    number: int
    if_name: str
    label: str

    @property
    def title(self) -> str:
        """Return the name used in entity names: 'Port 4 Uplink'."""
        return f"Port {self.number} {self.label}".strip()


def selected_ports(options: dict[str, Any]) -> list[SelectedPort]:
    """Return the selected ports from the options, by port number."""
    ports = [
        SelectedPort(
            if_index=int(if_index),
            number=int(port.get("number", 0)),
            if_name=str(port.get("if_name", "")),
            label=str(port.get("label", "")).strip(),
        )
        for if_index, port in dict(options.get(CONF_PORTS, {})).items()
    ]
    return sorted(ports, key=lambda port: (port.number, port.if_index))


class SnmpSwitchCoordinator(DataUpdateCoordinator[SwitchData | None]):
    """Polls one switch.

    The first refresh runs in the background, so ``data`` is ``None`` until
    the switch has answered once.
    """

    config_entry: SnmpSwitchConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: SnmpSwitchConfigEntry, client: SwitchClient
    ) -> None:
        """Initialize the coordinator."""
        seconds = int(entry.options.get(CONF_SCAN_INTERVAL_SECONDS, DEFAULT_SCAN_INTERVAL_SECONDS))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {client.host}",
            update_interval=timedelta(seconds=seconds),
        )
        self.client = client
        self.ports = selected_ports(dict(entry.options))
        self.features = set(entry.options.get(CONF_FEATURES, []))
        self.firmware_oid: str | None = entry.options.get(CONF_FIRMWARE_OID)
        self.temperature_sensors = {
            int(index): str(name)
            for index, name in dict(entry.options.get(CONF_TEMPERATURE_SENSORS, {})).items()
        }

    async def _async_update_data(self) -> SwitchData:
        """Read the switch; rates come from the change since the last poll."""
        try:
            return await self.client.poll(
                [port.if_index for port in self.ports],
                self.features,
                firmware_oid=self.firmware_oid,
                temperature_sensors=list(self.temperature_sensors),
                previous=self.data,
            )
        except SnmpConnectionError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        except SwitchError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="invalid_data",
                translation_placeholders={"error": str(err)},
            ) from err
