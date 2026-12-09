"""Tests of the config, reconfigure and options flows."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.snmp_switch.const import (
    CONF_COMMUNITY,
    CONF_FEATURES,
    CONF_PORTS,
    CONF_SCAN_INTERVAL_SECONDS,
    CONF_SELECTED,
    DOMAIN,
)
from custom_components.snmp_switch.coordinator import CONF_DEVICE, CONF_FIRMWARE_OID

from .conftest import COMMUNITY, HOST, SWITCH_MAC, FakeTransport, if_index, setup_entry

USER_INPUT: dict[str, Any] = {CONF_HOST: f" {HOST} ", CONF_PORT: 161.0, CONF_COMMUNITY: COMMUNITY}


async def test_user_flow(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "ports"
    assert result["description_placeholders"] == {"model": "SG3210X-M2 1.0", "ports": "10"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "Core switch", CONF_SELECTED: [str(if_index(1)), str(if_index(4))]},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "labels"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"label_1": " Heater ", "label_4": "Uplink"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Core switch"
    assert result["data"] == {CONF_HOST: HOST, CONF_PORT: 161, CONF_COMMUNITY: COMMUNITY}
    options = result["options"]
    assert options[CONF_SCAN_INTERVAL_SECONDS] == 30
    assert options[CONF_PORTS] == {
        str(if_index(1)): {"number": 1, "if_name": "two-gigabitEthernet 1/0/1", "label": "Heater"},
        str(if_index(4)): {"number": 4, "if_name": "two-gigabitEthernet 1/0/4", "label": "Uplink"},
    }
    assert options[CONF_FEATURES] == ["bridge", "cpu", "ifx", "lldp", "loopback", "memory"]
    assert options[CONF_DEVICE]["mac"] == SWITCH_MAC
    assert result["result"].unique_id == SWITCH_MAC


async def test_user_flow_label_defaults_and_no_ports(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: " ", CONF_SELECTED: []}
    )
    # No port chosen: nothing to label, the entry is created right away.
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "switch-1"
    assert result["options"][CONF_PORTS] == {}


async def test_label_defaults_from_alias(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "x", CONF_SELECTED: [str(if_index(4))]}
    )
    schema = result["data_schema"]
    assert schema is not None
    assert schema({}) == {"label_4": "uplink"}


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ("down", "cannot_connect"),
        ("empty", "no_ports"),
        ("crash", "unknown"),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant, agent: FakeTransport, change: str, error: str
) -> None:
    saved = dict(agent.values)
    if change == "down":
        agent.down = True
    elif change == "empty":
        agent.values.clear()
        agent.values["1.3.6.1.2.1.1.3.0"] = 1
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    crash = patch(
        "custom_components.snmp_switch.api.SwitchClient.discover",
        side_effect=RuntimeError("boom"),
    )
    with crash if change == "crash" else nullcontext():
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    agent.down = False
    agent.values.update(saved)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["step_id"] == "ports"


async def test_already_configured(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: "192.0.2.5"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "192.0.2.5"


async def test_ports_step_without_discovery(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    flow = hass.config_entries.flow._progress[result["flow_id"]]
    result = await flow.async_step_ports({CONF_NAME: "x"})
    assert result["step_id"] == "user"
    result = await flow.async_step_labels({})
    assert result["step_id"] == "user"


async def test_reconfigure(
    hass: HomeAssistant, entry: MockConfigEntry, agent: FakeTransport
) -> None:
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    agent.down = True
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_COMMUNITY: "new"}
    )
    assert result["errors"] == {"base": "cannot_connect"}

    agent.down = False
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_COMMUNITY: "new"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_COMMUNITY] == "new"


async def test_reconfigure_wrong_device(
    hass: HomeAssistant, entry: MockConfigEntry, agent: FakeTransport
) -> None:
    agent.values["1.3.6.1.2.1.17.1.1.0"] = bytes.fromhex("0200000000ff")
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"


async def test_options_flow(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await setup_entry(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    assert result["description_placeholders"] == {"ports": "10"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_SCAN_INTERVAL_SECONDS: 60.0, CONF_SELECTED: [str(if_index(4)), str(if_index(10))]},
    )
    assert result["step_id"] == "labels"
    # The current label is the default.
    assert result["data_schema"] is not None
    assert result["data_schema"]({}) == {"label_4": "Uplink", "label_10": ""}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"label_4": "Uplink FritzBox", "label_10": "NAS"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SCAN_INTERVAL_SECONDS] == 60
    assert entry.options[CONF_PORTS][str(if_index(10))]["label"] == "NAS"
    assert entry.options[CONF_FIRMWARE_OID] is not None
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("sensor.switch_1_port_10_speed") is not None


async def test_options_flow_no_ports(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL_SECONDS: 30, CONF_SELECTED: []}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_PORTS] == {}


async def test_options_flow_unreachable(
    hass: HomeAssistant, entry: MockConfigEntry, agent: FakeTransport
) -> None:
    agent.down = True
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_options_labels_without_discovery(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow = hass.config_entries.options._progress[result["flow_id"]]
    flow._info = None
    result = await flow.async_step_labels({})
    assert result["step_id"] == "init"
