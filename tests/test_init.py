"""Tests of setup, entities and polling."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.snmp_switch.const import CONF_PORTS, DOMAIN

from .conftest import SWITCH_MAC, FakeTransport, entry_options, if_index, setup_entry


def entity_id(hass: HomeAssistant, domain: str, unique_id: str) -> str:
    """Return the entity ID of a unique ID."""
    result = er.async_get(hass).async_get_entity_id(domain, DOMAIN, unique_id)
    assert result is not None, unique_id
    return result


def state(hass: HomeAssistant, entity: str) -> str:
    """Return the state of an entity that must exist."""
    current = hass.states.get(entity)
    assert current is not None, entity
    return current.state


def port_uid(port: int, key: str) -> str:
    """Return the unique ID of a port entity."""
    return f"{SWITCH_MAC}_port_{if_index(port)}_{key}"


async def test_entities(hass: HomeAssistant, init_entry: MockConfigEntry) -> None:
    link = hass.states.get("binary_sensor.switch_1_port_4_uplink_link")
    assert link is not None
    assert link.state == STATE_ON
    assert link.name == "switch-1 Port 4 Uplink Link"
    assert link.attributes["admin_status"] == "up"
    assert link.attributes["last_change"] is not None
    assert state(hass, "binary_sensor.switch_1_port_2_link") == STATE_OFF

    speed = hass.states.get("sensor.switch_1_port_4_uplink_speed")
    assert speed is not None
    assert speed.state == "1000"
    assert speed.attributes["unit_of_measurement"] == "Mbit/s"
    # Rates need two polls.
    assert state(hass, "sensor.switch_1_port_4_uplink_receive_rate") == "unknown"

    errors = hass.states.get("sensor.switch_1_port_5_errors")
    assert errors is not None
    assert errors.state == "4"
    assert errors.attributes["in"] == 3
    assert errors.attributes["out"] == 1
    macs = hass.states.get("sensor.switch_1_port_4_uplink_mac_addresses")
    assert macs is not None
    assert macs.state == "3"
    assert macs.attributes["macs"] == [f"02:00:00:00:01:0{number}" for number in (4, 5, 6)]
    # Ports without learned addresses list none.
    empty = hass.states.get("sensor.switch_1_port_2_mac_addresses")
    assert empty is not None
    assert "macs" not in empty.attributes

    neighbour = hass.states.get("sensor.switch_1_port_4_uplink_neighbour")
    assert neighbour is not None
    assert neighbour.state == "router-1"
    assert neighbour.attributes["port_description"] == "LAN:4"
    assert state(hass, "sensor.switch_1_port_3_neighbour") == "unknown"

    loop = hass.states.get("binary_sensor.switch_1_port_7_loop")
    assert loop is not None
    assert loop.state == STATE_ON
    assert loop.attributes["loop_state"] == "Loop"

    assert state(hass, "binary_sensor.switch_1_reachable") == STATE_ON
    # 1000 s, shown in hours.
    assert abs(float(state(hass, "sensor.switch_1_uptime")) - 1000 / 3600) < 0.001
    assert state(hass, "sensor.switch_1_cpu_load") == "4"
    assert state(hass, "sensor.switch_1_memory_usage") == "29"
    assert state(hass, "sensor.switch_1_firmware") == "1.0.27 Build 20260804"
    assert state(hass, "sensor.switch_1_temperature_board") == "45.5"

    # Byte counters exist but are disabled by default.
    registry = er.async_get(hass)
    received = registry.async_get(entity_id(hass, "sensor", port_uid(4, "received")))
    assert received is not None
    assert received.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_device(hass: HomeAssistant, init_entry: MockConfigEntry) -> None:
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, SWITCH_MAC), init_entry.entry_id
    )
    assert device is not None
    assert device.name == "switch-1"
    assert device.manufacturer == "TP-Link"
    assert device.model == "SG3210X-M2 1.0"
    assert device.sw_version == "1.0.27 Build 20260804"
    assert device.serial_number == "SERIAL123"
    assert device.configuration_url == "http://switch.example.lan"


async def test_rates_after_second_poll(
    hass: HomeAssistant,
    init_entry: MockConfigEntry,
    agent: FakeTransport,
    freezer: FrozenDateTimeFactory,
) -> None:
    agent.advance(30, rx_bytes=3_750_000, tx_bytes=375_000)
    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert state(hass, "sensor.switch_1_port_4_uplink_receive_rate") == "1.0"
    assert state(hass, "sensor.switch_1_port_4_uplink_send_rate") == "0.1"


async def test_unreachable(
    hass: HomeAssistant,
    init_entry: MockConfigEntry,
    agent: FakeTransport,
    freezer: FrozenDateTimeFactory,
) -> None:
    agent.down = True
    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    # The reachability stays available and turns off; the rest is unavailable.
    assert state(hass, "binary_sensor.switch_1_reachable") == STATE_OFF
    assert state(hass, "sensor.switch_1_port_4_uplink_speed") == STATE_UNAVAILABLE

    agent.down = False
    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert state(hass, "binary_sensor.switch_1_reachable") == STATE_ON


async def test_unreachable_at_start(
    hass: HomeAssistant, entry: MockConfigEntry, agent: FakeTransport
) -> None:
    agent.down = True
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert state(hass, "binary_sensor.switch_1_reachable") == STATE_OFF
    assert state(hass, "sensor.switch_1_uptime") == STATE_UNAVAILABLE


async def test_invalid_answer(
    hass: HomeAssistant, entry: MockConfigEntry, agent: FakeTransport
) -> None:
    agent.values.clear()
    await setup_entry(hass, entry)
    assert state(hass, "binary_sensor.switch_1_reachable") == STATE_OFF


async def test_port_missing_from_poll(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    options = entry_options()
    options[CONF_PORTS]["1"] = {"number": 11, "if_name": "gone", "label": ""}
    hass.config_entries.async_update_entry(entry, options=options)
    await setup_entry(hass, entry)
    # The switch answers None for an unknown ifIndex: the link is unknown.
    assert state(hass, "binary_sensor.switch_1_port_11_link") == "unknown"


async def test_deselected_ports_are_removed(
    hass: HomeAssistant, init_entry: MockConfigEntry
) -> None:
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("sensor", DOMAIN, port_uid(10, "speed")) is not None
    hass.config_entries.async_update_entry(init_entry, options=entry_options([4, 5]))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert registry.async_get_entity_id("sensor", DOMAIN, port_uid(10, "speed")) is None
    assert registry.async_get_entity_id("sensor", DOMAIN, port_uid(4, "speed")) is not None
    # Entities of the switch itself stay.
    assert registry.async_get_entity_id("sensor", DOMAIN, f"{SWITCH_MAC}_uptime") is not None


async def test_unload_and_engine_shutdown(
    hass: HomeAssistant, init_entry: MockConfigEntry, patch_transport: MagicMock
) -> None:
    assert await hass.config_entries.async_unload(init_entry.entry_id)
    assert init_entry.state is ConfigEntryState.NOT_LOADED
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    patch_transport.close_dispatcher.assert_called_once()


async def test_uplink_lists_no_addresses(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    with patch("custom_components.snmp_switch.sensor.MAX_LISTED_MACS", 2):
        await setup_entry(hass, entry)
    uplink = hass.states.get("sensor.switch_1_port_4_uplink_mac_addresses")
    assert uplink is not None
    assert uplink.state == "3"
    assert "macs" not in uplink.attributes
    port_3 = hass.states.get("sensor.switch_1_port_3_mac_addresses")
    assert port_3 is not None
    assert port_3.attributes["macs"] == ["02:00:00:00:01:02", "02:00:00:00:01:03"]
