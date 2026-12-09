"""Sensors of the SNMP Switch integration."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfDataRate,
    UnitOfInformation,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .api import FEATURE_BRIDGE, FEATURE_CPU, FEATURE_LLDP, FEATURE_MEMORY, PortData, SwitchData
from .const import MAX_LISTED_MACS
from .coordinator import SnmpSwitchConfigEntry, SnmpSwitchCoordinator
from .entity import PortEntity, SwitchEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PortSensorDescription(SensorEntityDescription):
    """A sensor of one port."""

    value_fn: Callable[[PortData], StateType]
    attributes_fn: Callable[[PortData], Mapping[str, Any]] | None = None
    feature: str | None = None


@dataclass(frozen=True, kw_only=True)
class SwitchSensorDescription(SensorEntityDescription):
    """A sensor of the switch."""

    value_fn: Callable[[SwitchData], StateType]
    feature: str | None = None


def _in_out(first: str, second: str) -> Callable[[PortData], Mapping[str, Any]]:
    def attributes(port: PortData) -> Mapping[str, Any]:
        return {"in": getattr(port, first), "out": getattr(port, second)}

    return attributes


def _neighbour_attributes(port: PortData) -> Mapping[str, Any]:
    neighbour = port.neighbour
    if neighbour is None:
        return {}
    return {
        "port_description": neighbour.port_description,
        "port_id": neighbour.port_id,
        "chassis_id": neighbour.chassis_id,
        "system_description": neighbour.system_description,
    }


def _mac_attributes(port: PortData) -> Mapping[str, Any]:
    if not port.macs or len(port.macs) > MAX_LISTED_MACS:
        return {}
    return {"macs": list(port.macs)}


def _rate(
    key: str, value_fn: Callable[[PortData], StateType], precision: int | None
) -> PortSensorDescription:
    return PortSensorDescription(
        key=key,
        translation_key=f"port_{key}",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=precision,
        value_fn=value_fn,
    )


PORT_SENSORS: tuple[PortSensorDescription, ...] = (
    _rate("speed", lambda port: port.speed, None),
    _rate("rx_rate", lambda port: port.rx_rate, 2),
    _rate("tx_rate", lambda port: port.tx_rate, 2),
    PortSensorDescription(
        key="received",
        translation_key="port_received",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
        value_fn=lambda port: port.in_octets,
    ),
    PortSensorDescription(
        key="sent",
        translation_key="port_sent",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
        value_fn=lambda port: port.out_octets,
    ),
    PortSensorDescription(
        key="errors",
        translation_key="port_errors",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda port: port.errors,
        attributes_fn=_in_out("in_errors", "out_errors"),
    ),
    PortSensorDescription(
        key="discards",
        translation_key="port_discards",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda port: port.discards,
        attributes_fn=_in_out("in_discards", "out_discards"),
    ),
    PortSensorDescription(
        key="mac_count",
        translation_key="port_mac_count",
        state_class=SensorStateClass.MEASUREMENT,
        feature=FEATURE_BRIDGE,
        value_fn=lambda port: port.mac_count,
        attributes_fn=_mac_attributes,
    ),
    PortSensorDescription(
        key="neighbour",
        translation_key="port_neighbour",
        feature=FEATURE_LLDP,
        value_fn=lambda port: port.neighbour.name if port.neighbour else None,
        attributes_fn=_neighbour_attributes,
    ),
)

SWITCH_SENSORS: tuple[SwitchSensorDescription, ...] = (
    SwitchSensorDescription(
        key="uptime",
        translation_key="uptime",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda switch: round(switch.uptime) if switch.uptime is not None else None,
    ),
    SwitchSensorDescription(
        key="cpu",
        translation_key="cpu",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        feature=FEATURE_CPU,
        value_fn=lambda switch: switch.cpu,
    ),
    SwitchSensorDescription(
        key="memory",
        translation_key="memory",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        feature=FEATURE_MEMORY,
        value_fn=lambda switch: switch.memory,
    ),
)

FIRMWARE = SwitchSensorDescription(
    key="firmware",
    translation_key="firmware",
    entity_category=EntityCategory.DIAGNOSTIC,
    value_fn=lambda switch: switch.firmware,
)

TEMPERATURE = SensorEntityDescription(
    key="temperature",
    translation_key="temperature",
    device_class=SensorDeviceClass.TEMPERATURE,
    native_unit_of_measurement=UnitOfTemperature.CELSIUS,
    state_class=SensorStateClass.MEASUREMENT,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SnmpSwitchConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors of the switch and of the selected ports."""
    coordinator = entry.runtime_data
    features = coordinator.features
    entities: list[SensorEntity] = [
        SwitchSensor(coordinator, description)
        for description in SWITCH_SENSORS
        if description.feature is None or description.feature in features
    ]
    if coordinator.firmware_oid:
        entities.append(SwitchSensor(coordinator, FIRMWARE))
    entities += [
        TemperatureSensor(coordinator, index, name)
        for index, name in coordinator.temperature_sensors.items()
    ]
    entities += [
        PortSensor(coordinator, description, port)
        for port in coordinator.ports
        for description in PORT_SENSORS
        if description.feature is None or description.feature in features
    ]
    async_add_entities(entities)


class SwitchSensor(SwitchEntity, SensorEntity):
    """A value of the switch."""

    entity_description: SwitchSensorDescription

    @property
    def native_value(self) -> StateType:
        """Return the value of the last poll."""
        switch = self.switch
        return self.entity_description.value_fn(switch) if switch is not None else None


class TemperatureSensor(SwitchEntity, SensorEntity):
    """A temperature sensor of ENTITY-SENSOR-MIB."""

    def __init__(self, coordinator: SnmpSwitchCoordinator, index: int, name: str) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, TEMPERATURE, suffix=f"_{index}")
        self._index = index
        self._attr_translation_placeholders = {"sensor": name}

    @property
    def native_value(self) -> float | None:
        """Return the temperature of the last poll."""
        switch = self.switch
        return switch.temperatures.get(self._index) if switch is not None else None


class PortSensor(PortEntity, SensorEntity):
    """A value of one port."""

    entity_description: PortSensorDescription
    _unrecorded_attributes = frozenset({"macs"})

    @property
    def native_value(self) -> StateType:
        """Return the value of the last poll."""
        port = self.port_data
        return self.entity_description.value_fn(port) if port is not None else None

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return the details of the value."""
        port = self.port_data
        attributes_fn = self.entity_description.attributes_fn
        if port is None or attributes_fn is None:
            return None
        return attributes_fn(port)
