"""Fixtures: a fake SNMP agent modelled on a 10-port TP-Link switch."""

from __future__ import annotations

from collections.abc import Generator, Sequence
from typing import Any
from unittest.mock import MagicMock, patch

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.snmp_switch import api
from custom_components.snmp_switch.api import SwitchClient
from custom_components.snmp_switch.const import (
    CONF_COMMUNITY,
    CONF_FEATURES,
    CONF_PORTS,
    CONF_SCAN_INTERVAL_SECONDS,
    CONF_TEMPERATURE_SENSORS,
    DOMAIN,
)
from custom_components.snmp_switch.coordinator import CONF_DEVICE, CONF_FIRMWARE_OID
from custom_components.snmp_switch.snmp import SnmpConnectionError, SnmpValue

HOST = "switch.example.lan"
COMMUNITY = "secret-community"
SWITCH_MAC = "02:00:00:00:00:05"
NEIGHBOUR_MAC = bytes.fromhex("020000000001")
FIRST_IF_INDEX = 49152
UP_PORTS = {1, 3, 4, 5, 6, 8, 10}
SPEEDS = {1: 100, 3: 1000, 4: 1000, 5: 1000, 6: 100, 8: 100, 10: 10000}
MACS_PER_PORT = {1: 1, 3: 2, 4: 3, 5: 1, 8: 1, 10: 1}
LOOP_PORT = 7

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable the custom integration in every test."""


def if_index(port: int) -> int:
    """Return the ifIndex of a port number."""
    return FIRST_IF_INDEX + port


def build_agent(
    *,
    tplink: bool = True,
    ifx: bool = True,
    bridge: bool = True,
    lldp: bool = True,
    temperature: bool = True,
) -> dict[str, SnmpValue]:
    """Return the objects of the fake agent."""
    values: dict[str, SnmpValue] = {
        api.SYS_DESCR: b"Example 10-Port Managed Switch",
        api.SYS_OBJECT_ID: "1.3.6.1.4.1.11863.5.214" if tplink else "1.3.6.1.4.1.99999.1",
        api.SYS_UPTIME: 100_000,
        api.SYS_NAME: b"switch-1",
        # A logical interface that also claims to be Ethernet.
        f"{api.IF_TYPE}.1": 6,
    }
    values[f"{api.IF_DESCR}.1"] = b"Vlan-interface1"
    if ifx:
        values[f"{api.IF_NAME}.1"] = b"Vlan-interface1"
    if bridge:
        values[api.BRIDGE_ADDRESS] = bytes.fromhex(SWITCH_MAC.replace(":", ""))
    for port in range(1, 11):
        index = if_index(port)
        up = port in UP_PORTS
        values |= {
            f"{api.IF_TYPE}.{index}": 6,
            f"{api.IF_DESCR}.{index}": f"Port {port} description".encode(),
            f"{api.IF_ADMIN_STATUS}.{index}": 1,
            f"{api.IF_OPER_STATUS}.{index}": 1 if up else 2,
            f"{api.IF_LAST_CHANGE}.{index}": 5_000 if up else 0,
            f"{api.IF_IN_ERRORS}.{index}": 3 if port == 5 else 0,
            f"{api.IF_OUT_ERRORS}.{index}": 1 if port == 5 else 0,
            f"{api.IF_IN_DISCARDS}.{index}": 0,
            f"{api.IF_OUT_DISCARDS}.{index}": 2 if port == 4 else 0,
        }
        if ifx:
            values |= {
                f"{api.IF_NAME}.{index}": f"two-gigabitEthernet 1/0/{port}".encode(),
                f"{api.IF_ALIAS}.{index}": b"uplink" if port == 4 else b"",
                f"{api.IF_HIGH_SPEED}.{index}": SPEEDS.get(port, 0),
                f"{api.IF_HC_IN_OCTETS}.{index}": 1_000_000 * port,
                f"{api.IF_HC_OUT_OCTETS}.{index}": 2_000_000 * port,
                f"{api.IF_DISCONTINUITY}.{index}": 0,
            }
        else:
            values |= {
                f"{api.IF_SPEED}.{index}": SPEEDS.get(port, 0) * 1_000_000,
                f"{api.IF_IN_OCTETS}.{index}": 1_000_000 * port,
                f"{api.IF_OUT_OCTETS}.{index}": 2_000_000 * port,
            }
        if bridge:
            values[f"{api.BRIDGE_PORT_IF_INDEX}.{port}"] = index
        if lldp:
            values[f"{api.LLDP_LOC_PORT_ID_SUBTYPE}.{port}"] = 5
        if tplink:
            values[f"{api.TPLINK_LOOP_STATE}.{index}"] = b"Loop" if port == LOOP_PORT else b"---"
            values[f"{api.TPLINK_BLOCK_STATE}.{index}"] = b"---"
    if bridge:
        number = 0
        for port, count in MACS_PER_PORT.items():
            for _ in range(count):
                number += 1
                values[f"{api.BRIDGE_FDB_PORT}.2.0.0.0.1.{number}"] = port
        # The switch's own address: bridge port 0.
        values[f"{api.BRIDGE_FDB_PORT}.2.0.0.0.0.5"] = 0
    if lldp:
        row = "0.4.1"
        values |= {
            f"{api.LLDP_REM_TABLE}.{api.LLDP_REM_CHASSIS_ID}.{row}": NEIGHBOUR_MAC,
            f"{api.LLDP_REM_TABLE}.{api.LLDP_REM_PORT_ID}.{row}": NEIGHBOUR_MAC,
            f"{api.LLDP_REM_TABLE}.{api.LLDP_REM_PORT_DESC}.{row}": b"LAN:4",
            f"{api.LLDP_REM_TABLE}.{api.LLDP_REM_SYS_NAME}.{row}": b"router-1",
            f"{api.LLDP_REM_TABLE}.{api.LLDP_REM_SYS_DESC}.{row}": b"Example router",
        }
    if tplink:
        values |= {
            api.TPLINK_HW_VERSION: b"SG3210X-M2 1.0",
            api.TPLINK_SW_VERSION: b"1.0.27 Build 20260804",
            api.TPLINK_SERIAL: b"SERIAL123",
            api.TPLINK_CPU_1_MINUTE: 4,
            api.TPLINK_MEMORY: 29,
        }
    if temperature:
        values |= {
            f"{api.ENT_SENSOR_TYPE}.1": 8,
            f"{api.ENT_SENSOR_TYPE}.2": 10,  # rpm: not a temperature
            f"{api.ENT_SENSOR_SCALE}.1": 9,
            f"{api.ENT_SENSOR_PRECISION}.1": 1,
            f"{api.ENT_SENSOR_VALUE}.1": 455,
            f"{api.ENT_PHYSICAL_NAME}.1": b"Board",
        }
    return values


def _oid_key(oid: str) -> tuple[int, ...]:
    return tuple(int(part) for part in oid.split("."))


class FakeTransport:
    """In-memory SNMP agent."""

    def __init__(self, values: dict[str, SnmpValue]) -> None:
        """Initialize the agent."""
        self.values = values
        self.down = False
        self.gets: list[Sequence[str]] = []
        self.walks: list[str] = []

    async def get(self, oids: Sequence[str]) -> dict[str, SnmpValue]:
        """Read the OIDs."""
        if self.down:
            raise SnmpConnectionError("timeout")
        self.gets.append(list(oids))
        return {oid: self.values.get(oid) for oid in oids}

    async def walk(self, root: str) -> list[tuple[str, SnmpValue]]:
        """Read a subtree."""
        if self.down:
            raise SnmpConnectionError("timeout")
        self.walks.append(root)
        prefix = root + "."
        return sorted(
            ((oid, value) for oid, value in self.values.items() if oid.startswith(prefix)),
            key=lambda item: _oid_key(item[0]),
        )

    def advance(self, seconds: float, rx_bytes: int, tx_bytes: int) -> None:
        """Let time pass on the switch and move bytes through every port."""
        ticks = self.values[api.SYS_UPTIME]
        assert isinstance(ticks, int)
        self.values[api.SYS_UPTIME] = ticks + round(seconds * 100)
        for column, amount in (
            (api.IF_HC_IN_OCTETS, rx_bytes),
            (api.IF_HC_OUT_OCTETS, tx_bytes),
            (api.IF_IN_OCTETS, rx_bytes),
            (api.IF_OUT_OCTETS, tx_bytes),
        ):
            for oid, value in list(self.values.items()):
                if oid.startswith(column + ".") and isinstance(value, int):
                    self.values[oid] = value + amount


@pytest.fixture
def agent() -> FakeTransport:
    """Return the fake agent of a TP-Link switch."""
    return FakeTransport(build_agent())


@pytest.fixture
def client(agent: FakeTransport) -> SwitchClient:
    """Return a client of the fake agent."""
    return SwitchClient(agent, HOST)


@pytest.fixture(autouse=True)
def patch_transport(agent: FakeTransport) -> Generator[MagicMock]:
    """Route every client of the integration to the fake agent."""
    engine = MagicMock()
    with (
        patch("custom_components.snmp_switch.engine.create_engine", return_value=engine),
        patch(
            "custom_components.snmp_switch.engine.PysnmpTransport",
            side_effect=lambda *_args: agent,
        ),
    ):
        yield engine


ENTRY_DATA: dict[str, Any] = {CONF_HOST: HOST, CONF_PORT: 161, CONF_COMMUNITY: COMMUNITY}


def entry_options(ports: Sequence[int] = tuple(range(1, 11))) -> dict[str, Any]:
    """Return options as the config flow creates them for the fake agent."""
    return {
        CONF_SCAN_INTERVAL_SECONDS: 30,
        CONF_PORTS: {
            str(if_index(port)): {
                "number": port,
                "if_name": f"two-gigabitEthernet 1/0/{port}",
                "label": "Uplink" if port == 4 else "",
            }
            for port in ports
        },
        CONF_FEATURES: ["bridge", "cpu", "ifx", "lldp", "loopback", "memory"],
        CONF_FIRMWARE_OID: api.TPLINK_SW_VERSION,
        CONF_TEMPERATURE_SENSORS: {"1": "Board"},
        CONF_DEVICE: {
            "manufacturer": "TP-Link",
            "model": "SG3210X-M2 1.0",
            "description": "Example 10-Port Managed Switch",
            "firmware": "1.0.27 Build 20260804",
            "serial": "SERIAL123",
            "mac": SWITCH_MAC,
        },
    }


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return a config entry for the fake switch."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="switch-1",
        unique_id=SWITCH_MAC,
        data=dict(ENTRY_DATA),
        options=entry_options(),
    )
    entry.add_to_hass(hass)
    return entry


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up the entry and wait for the first poll."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.fixture
async def init_entry(hass: HomeAssistant, entry: MockConfigEntry) -> MockConfigEntry:
    """Return a set-up entry."""
    await setup_entry(hass, entry)
    return entry
