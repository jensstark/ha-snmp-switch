"""Base entities of the SNMP Switch integration."""

from __future__ import annotations

from typing import Any

from homeassistant.const import CONF_HOST
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import PortData, SwitchData
from .const import DOMAIN
from .coordinator import CONF_DEVICE, SelectedPort, SnmpSwitchConfigEntry, SnmpSwitchCoordinator


def port_unique_id_prefix(entry: SnmpSwitchConfigEntry, if_index: int | None) -> str:
    """Return the unique ID prefix of one port's entities (None: of all ports)."""
    if if_index is None:
        return f"{entry.unique_id}_port_"
    return f"{entry.unique_id}_port_{if_index}_"


def switch_device_info(entry: SnmpSwitchConfigEntry) -> DeviceInfo:
    """Return the device of the switch, from what the flows found out."""
    device: dict[str, Any] = dict(entry.options.get(CONF_DEVICE, {}))
    mac = device.get("mac")
    return DeviceInfo(
        identifiers={(DOMAIN, str(entry.unique_id))},
        connections={(CONNECTION_NETWORK_MAC, mac.lower())} if mac else set(),
        name=entry.title,
        manufacturer=device.get("manufacturer"),
        model=device.get("model") or device.get("description"),
        sw_version=device.get("firmware"),
        serial_number=device.get("serial"),
        configuration_url=f"http://{entry.data[CONF_HOST]}",
    )


class SwitchEntity(CoordinatorEntity[SnmpSwitchCoordinator]):
    """Entity of the switch itself."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: SnmpSwitchCoordinator, description: EntityDescription, suffix: str = ""
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self.entity_description = description
        self._attr_unique_id = f"{entry.unique_id}_{description.key}{suffix}"
        self._attr_device_info = switch_device_info(entry)

    @property
    def switch(self) -> SwitchData | None:
        """Return the last poll."""
        return self.coordinator.data

    @property
    def available(self) -> bool:
        """Return whether the switch has answered."""
        return super().available and self.coordinator.data is not None


class PortEntity(SwitchEntity):
    """Entity of one port; its name starts with 'Port <number> <label>'."""

    def __init__(
        self,
        coordinator: SnmpSwitchCoordinator,
        description: EntityDescription,
        port: SelectedPort,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, description)
        entry = coordinator.config_entry
        self.port = port
        self._attr_unique_id = f"{port_unique_id_prefix(entry, port.if_index)}{description.key}"
        self._attr_translation_placeholders = {"port": port.title}

    @property
    def port_data(self) -> PortData | None:
        """Return the last poll of this port."""
        data = self.coordinator.data
        return data.ports.get(self.port.if_index) if data is not None else None

    @property
    def available(self) -> bool:
        """Return whether the port was in the last poll."""
        return super().available and self.port_data is not None
