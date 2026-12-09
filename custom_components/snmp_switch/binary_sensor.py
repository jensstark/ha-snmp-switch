"""Binary sensors of the SNMP Switch integration."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import FEATURE_LOOPBACK, PortData
from .coordinator import SnmpSwitchConfigEntry
from .entity import PortEntity, SwitchEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PortBinarySensorDescription(BinarySensorEntityDescription):
    """A binary sensor of one port."""

    value_fn: Callable[[PortData], bool | None]
    attributes_fn: Callable[[PortData], Mapping[str, Any]]
    feature: str | None = None


def _link_attributes(port: PortData) -> Mapping[str, Any]:
    admin = None if port.admin_up is None else ("up" if port.admin_up else "down")
    return {
        "admin_status": admin,
        "last_change": port.last_change.isoformat() if port.last_change else None,
    }


PORT_BINARY_SENSORS: tuple[PortBinarySensorDescription, ...] = (
    PortBinarySensorDescription(
        key="link",
        translation_key="port_link",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=lambda port: port.link,
        attributes_fn=_link_attributes,
    ),
    PortBinarySensorDescription(
        key="loop",
        translation_key="port_loop",
        device_class=BinarySensorDeviceClass.PROBLEM,
        feature=FEATURE_LOOPBACK,
        value_fn=lambda port: port.loop,
        attributes_fn=lambda port: {
            "loop_state": port.loop_state,
            "block_state": port.block_state,
        },
    ),
)

REACHABLE = BinarySensorEntityDescription(
    key="reachable",
    translation_key="reachable",
    device_class=BinarySensorDeviceClass.CONNECTIVITY,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SnmpSwitchConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the reachability of the switch and the binary sensors of the ports."""
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [ReachableSensor(coordinator, REACHABLE)]
    entities += [
        PortBinarySensor(coordinator, description, port)
        for port in coordinator.ports
        for description in PORT_BINARY_SENSORS
        if description.feature is None or description.feature in coordinator.features
    ]
    async_add_entities(entities)


class ReachableSensor(SwitchEntity, BinarySensorEntity):
    """Whether the switch answered the last poll; stays available when it does not."""

    @property
    def available(self) -> bool:
        """Return True once the first poll has finished, answered or not."""
        return self.coordinator.data is not None or not self.coordinator.last_update_success

    @property
    def is_on(self) -> bool:
        """Return whether the last poll succeeded."""
        return self.coordinator.last_update_success


class PortBinarySensor(PortEntity, BinarySensorEntity):
    """A state of one port."""

    entity_description: PortBinarySensorDescription

    @property
    def is_on(self) -> bool | None:
        """Return the state of the last poll."""
        port = self.port_data
        return self.entity_description.value_fn(port) if port is not None else None

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return details of the state."""
        port = self.port_data
        return self.entity_description.attributes_fn(port) if port is not None else None
