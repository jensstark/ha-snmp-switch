"""Tests of the diagnostics."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.snmp_switch.diagnostics import async_get_config_entry_diagnostics

from .conftest import COMMUNITY, HOST, SWITCH_MAC, FakeTransport, if_index, setup_entry


async def test_diagnostics(hass: HomeAssistant, init_entry: MockConfigEntry) -> None:
    result = await async_get_config_entry_diagnostics(hass, init_entry)
    text = json.dumps(result, default=str)
    for secret in (COMMUNITY, HOST, SWITCH_MAC, "SERIAL123", "router-1"):
        assert secret not in text
    assert result["last_update_success"] is True
    assert result["poll"]["cpu"] == 4
    port = result["poll"]["ports"][if_index(4)]
    assert port["neighbour"] is True
    assert port["mac_count"] == 3
    assert len(result["entry"]["ports"]) == 10


async def test_diagnostics_before_first_poll(
    hass: HomeAssistant, entry: MockConfigEntry, agent: FakeTransport
) -> None:
    agent.down = True
    await setup_entry(hass, entry)
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["poll"] is None
    assert result["last_update_success"] is False
