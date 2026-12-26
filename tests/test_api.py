"""Tests of the switch client."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.snmp_switch import api
from custom_components.snmp_switch.api import (
    COUNTER32,
    COUNTER64,
    TIMETICKS,
    PortData,
    SwitchClient,
    SwitchData,
    SwitchError,
    compute_rates,
    counter_delta,
    keep_last_change,
    last_change_time,
    restarted,
)

from .conftest import (
    HOST,
    LOOP_PORT,
    MACS_PER_PORT,
    SPEEDS,
    SWITCH_MAC,
    UP_PORTS,
    FakeTransport,
    build_agent,
    if_index,
)

ALL_PORTS = [if_index(port) for port in range(1, 11)]


async def test_discover_tplink(client: SwitchClient) -> None:
    info = await client.discover()
    assert info.unique_id == SWITCH_MAC
    assert info.mac == SWITCH_MAC
    assert info.name == "switch-1"
    assert info.description == "Example 10-Port Managed Switch"
    assert info.manufacturer == "TP-Link"
    assert info.model == "SG3210X-M2 1.0"
    assert info.firmware == "1.0.27 Build 20260804"
    assert info.firmware_oid == api.TPLINK_SW_VERSION
    assert info.serial == "SERIAL123"
    assert info.features == {"bridge", "cpu", "ifx", "lldp", "loopback", "memory"}
    assert [sensor.name for sensor in info.temperature_sensors] == ["Board"]
    # Numbered by bridge port; the VLAN interface is not a port.
    assert [(port.number, port.if_index) for port in info.ports] == [
        (port, if_index(port)) for port in range(1, 11)
    ]
    assert info.ports[3].if_name == "two-gigabitEthernet 1/0/4"
    assert info.ports[3].alias == "uplink"
    assert info.ports[0].alias == ""


async def test_discover_generic_switch() -> None:
    agent = FakeTransport(
        build_agent(tplink=False, ifx=False, bridge=False, lldp=False, temperature=False)
    )
    agent.values[f"{api.ENT_PHYSICAL_SOFTWARE_REV}.1"] = b""
    agent.values[f"{api.ENT_PHYSICAL_SOFTWARE_REV}.2"] = b"7.1"
    info = await SwitchClient(agent, HOST).discover()
    # Without a bridge address the host identifies the switch.
    assert info.unique_id == HOST
    assert info.mac is None
    assert info.manufacturer is None
    assert info.model is None
    assert info.features == set()
    assert info.firmware == "7.1"
    assert info.firmware_oid == f"{api.ENT_PHYSICAL_SOFTWARE_REV}.2"
    assert info.temperature_sensors == []
    # Ports from ifType in ifIndex order; names from ifDescr; VLAN left out.
    assert [(port.number, port.if_index) for port in info.ports] == [
        (port, if_index(port)) for port in range(1, 11)
    ]
    assert info.ports[0].if_name == "Port 1 description"


async def test_discover_without_names_or_temperature_names() -> None:
    agent = FakeTransport(build_agent(tplink=False))
    del agent.values[f"{api.ENT_PHYSICAL_NAME}.1"]
    del agent.values[f"{api.IF_NAME}.{if_index(2)}"]
    info = await SwitchClient(agent, HOST).discover()
    assert info.temperature_sensors[0].name == "Sensor 1"
    assert info.ports[1].if_name == "Port 2"
    assert info.firmware is None
    assert info.firmware_oid is None


async def test_discover_tplink_without_extras() -> None:
    agent = FakeTransport(build_agent())
    for oid in (api.TPLINK_CPU_1_MINUTE, api.TPLINK_MEMORY, api.TPLINK_SW_VERSION):
        del agent.values[oid]
    del agent.values[f"{api.TPLINK_LOOP_STATE}.{if_index(1)}"]
    info = await SwitchClient(agent, HOST).discover()
    assert info.features == {"bridge", "ifx", "lldp"}
    assert info.firmware is None


async def test_discover_errors() -> None:
    with pytest.raises(SwitchError, match="no system information"):
        await SwitchClient(FakeTransport({}), HOST).discover()
    agent = FakeTransport({api.SYS_UPTIME: 1, api.SYS_DESCR: b"router"})
    with pytest.raises(SwitchError, match="no physical ports"):
        await SwitchClient(agent, HOST).discover()


async def test_poll(agent: FakeTransport, client: SwitchClient) -> None:
    info = await client.discover()
    # Malformed LLDP rows are skipped.
    agent.values[f"{api.LLDP_REM_TABLE}.9.1"] = b"short index"
    data = await client.poll(
        ALL_PORTS, info.features, firmware_oid=info.firmware_oid, temperature_sensors=[1]
    )
    assert data.uptime == 1000.0
    assert data.cpu == 4
    assert data.memory == 29
    assert data.firmware == "1.0.27 Build 20260804"
    assert data.temperatures == {1: 45.5}
    for number in range(1, 11):
        port = data.ports[if_index(number)]
        assert port.link is (number in UP_PORTS)
        assert port.admin_up is True
        assert port.speed == SPEEDS.get(number, 0)
        assert port.mac_count == MACS_PER_PORT.get(number, 0)
        assert len(port.macs) == port.mac_count
        assert port.loop is (number == LOOP_PORT)
        # No previous poll: no rates yet.
        assert port.rx_rate is None
        assert (port.last_change is not None) is (number in UP_PORTS)
    # Forwarding table index = the address as six decimal octets.
    assert data.ports[if_index(3)].macs == ["02:00:00:00:01:02", "02:00:00:00:01:03"]
    port_5 = data.ports[if_index(5)]
    assert (port_5.errors, port_5.in_errors, port_5.out_errors) == (4, 3, 1)
    assert data.ports[if_index(4)].discards == 2
    neighbour = data.ports[if_index(4)].neighbour
    assert neighbour is not None
    assert neighbour.name == "router-1"
    assert neighbour.port_description == "LAN:4"
    assert neighbour.chassis_id == neighbour.port_id == "02:00:00:00:00:01"
    assert neighbour.system_description == "Example router"
    assert data.ports[if_index(3)].neighbour is None
    assert data.ports[if_index(7)].loop_state == "Loop"


async def test_poll_rates(agent: FakeTransport, client: SwitchClient) -> None:
    info = await client.discover()
    first = await client.poll(ALL_PORTS, info.features)
    agent.advance(30, rx_bytes=3_750_000, tx_bytes=375_000)
    second = await client.poll(ALL_PORTS, info.features, previous=first)
    port = second.ports[if_index(4)]
    # 3.75 MB in 30 s = 1 Mbit/s; the switch's uptime gives the interval.
    assert port.rx_rate == 1.0
    assert port.tx_rate == 0.1


async def test_poll_generic_switch() -> None:
    agent = FakeTransport(
        build_agent(tplink=False, ifx=False, bridge=False, lldp=False, temperature=False)
    )
    client = SwitchClient(agent, HOST)
    first = await client.poll(ALL_PORTS, set())
    assert first.ports[if_index(10)].speed == 10000
    assert first.ports[if_index(2)].speed == 0
    assert first.ports[if_index(1)].mac_count is None
    assert first.ports[if_index(1)].loop is None
    assert first.cpu is None
    agent.advance(10, rx_bytes=1_250_000, tx_bytes=0)
    second = await client.poll(ALL_PORTS, set(), previous=first)
    assert second.ports[if_index(1)].rx_rate == 1.0
    assert second.ports[if_index(1)].tx_rate == 0.0


async def test_poll_lldp_without_bridge_mapping(client: SwitchClient, agent: FakeTransport) -> None:
    for oid in [oid for oid in agent.values if oid.startswith(api.BRIDGE_PORT_IF_INDEX + ".")]:
        del agent.values[oid]
    data = await client.poll(ALL_PORTS, {"bridge", "lldp", "ifx"})
    assert data.ports[if_index(4)].neighbour is None
    assert data.ports[if_index(4)].mac_count == 0


async def test_poll_no_answer() -> None:
    with pytest.raises(SwitchError, match="no values"):
        await SwitchClient(FakeTransport({}), HOST).poll(ALL_PORTS, set())


def _sample(
    uptime: float | None, polled_at: float, octets: int | None, disc: int = 0
) -> SwitchData:
    port = PortData(
        if_index=1,
        alias=None,
        link=True,
        admin_up=True,
        speed=1000,
        in_octets=octets,
        out_octets=octets,
        in_errors=0,
        out_errors=0,
        in_discards=None,
        out_discards=None,
        last_change=None,
        discontinuity=disc,
    )
    return SwitchData(uptime=uptime, polled_at=polled_at, ports={1: port})


def test_compute_rates() -> None:
    current = _sample(130.0, 1030.0, 1_250_000)
    compute_rates(_sample(100.0, 1000.0, 0), current, 64)
    assert current.ports[1].rx_rate == round(1_250_000 * 8 / 30 / 1e6, 3)
    # Without uptime the local clock is used.
    current = _sample(None, 1010.0, 1_250_000)
    compute_rates(_sample(None, 1000.0, 0), current, 64)
    assert current.ports[1].rx_rate == 1.0
    # Uptime unchanged: fall back to the local clock as well.
    current = _sample(100.0, 1010.0, 1_250_000)
    compute_rates(_sample(100.0, 1000.0, 0), current, 32)
    assert current.ports[1].rx_rate == 1.0


@pytest.mark.parametrize(
    ("previous", "current"),
    [
        # The switch restarted.
        (_sample(100.0, 1000.0, 0), _sample(5.0, 1030.0, 1000)),
        # Counter discontinuity.
        (_sample(100.0, 1000.0, 0), _sample(130.0, 1030.0, 1000, disc=7)),
        # Counter went down without wrapping.
        (_sample(100.0, 1000.0, 5000), _sample(130.0, 1030.0, 1000)),
        # No time passed.
        (_sample(None, 1000.0, 0), _sample(None, 1000.0, 1000)),
        # Port not in the previous poll.
        (SwitchData(uptime=100.0, polled_at=1000.0, ports={}), _sample(130.0, 1030.0, 1000)),
    ],
)
def test_compute_rates_without_result(previous: SwitchData, current: SwitchData) -> None:
    compute_rates(previous, current, 64)
    assert current.ports[1].rx_rate is None


def test_compute_rates_first_poll() -> None:
    current = _sample(130.0, 1030.0, 1000)
    compute_rates(None, current, 64)
    assert current.ports[1].rx_rate is None


def test_counter_delta() -> None:
    assert counter_delta(10, 25, COUNTER32) == 15
    assert counter_delta(COUNTER32 - 10, 5, COUNTER32) == 15
    assert counter_delta(COUNTER64 - 1, 0, COUNTER64) == 1
    assert counter_delta(5000, 1000, COUNTER32) is None
    assert counter_delta(None, 1, COUNTER32) is None
    assert counter_delta(1, None, COUNTER32) is None


def test_helpers() -> None:
    assert api.text(b" name\x00 ") == "name"
    assert api.text(b"") is None
    assert api.text(None) is None
    assert api.text("plain") == "plain"
    assert api.mac_text(bytes.fromhex("0200000000ab")) == "02:00:00:00:00:AB"
    assert api.mac_text(b"02-00-00-00-00-ab") == "02:00:00:00:00:AB"
    assert api.mac_text(b"LAN:4") == "LAN:4"
    assert api.mac_text(None) is None
    assert api.number(5) == 5
    assert api.number(b"5") is None
    assert api.number(True) is None
    assert api.manufacturer_of("1.3.6.1.4.1.9.1.1") == "Cisco"
    assert api.manufacturer_of("1.3.6.1.4.1.11863.5.214") == "TP-Link"
    assert api.manufacturer_of("1.3.6.1.4.1.424242") is None
    assert api.manufacturer_of("") is None
    assert api.index_of("1.2.3.4", "1.2") == "3.4"
    assert api.index_of("1.3.3.4", "1.2") == ""
    assert api.fdb_mac("2.0.0.0.1.255") == "02:00:00:00:01:FF"
    assert api.fdb_mac("2.0.0.0.1") is None
    assert api.fdb_mac("2.0.0.0.1.256") is None
    assert api.fdb_mac("2.0.0.0.1.x") is None


def test_port_oids() -> None:
    assert f"{api.IF_HC_IN_OCTETS}.5" in api.port_oids(5, {"ifx"})
    assert f"{api.IF_IN_OCTETS}.5" not in api.port_oids(5, {"ifx"})
    assert f"{api.IF_IN_OCTETS}.5" in api.port_oids(5, set())
    assert f"{api.TPLINK_LOOP_STATE}.5" in api.port_oids(5, {"loopback"})


def test_status_and_loop() -> None:
    assert api._status(1) is True
    assert api._status(7) is False
    assert api._status(None) is None
    assert api._loop("---") is False
    assert api._loop("") is False
    assert api._loop("Loop") is True
    assert api._loop(None) is None


def test_temperature_scale() -> None:
    values = {f"{api.ENT_SENSOR_VALUE}.3": 45, f"{api.ENT_SENSOR_SCALE}.3": 9}
    assert api._temperature(values, 3) == 45.0
    values = {f"{api.ENT_SENSOR_VALUE}.3": 45_000, f"{api.ENT_SENSOR_SCALE}.3": 8}
    assert api._temperature(values, 3) == 45.0
    assert api._temperature({}, 3) is None


def test_port_sums() -> None:
    port = _sample(None, 0.0, None).ports[1]
    assert port.discards is None
    assert port.errors == 0


async def test_poll_unusual_forwarding_index(agent: FakeTransport, client: SwitchClient) -> None:
    info = await client.discover()
    # Counted, but no address can be read from a malformed index.
    agent.values[f"{api.BRIDGE_FDB_PORT}.2.0.0.1"] = 1
    data = await client.poll(
        ALL_PORTS, info.features, firmware_oid=info.firmware_oid, temperature_sensors=[]
    )
    port = data.ports[if_index(1)]
    assert port.mac_count == MACS_PER_PORT[1] + 1
    assert len(port.macs) == MACS_PER_PORT[1]


async def test_poll_keeps_last_change(agent: FakeTransport, client: SwitchClient) -> None:
    features = {"ifx"}
    port = if_index(4)
    first = await client.poll(ALL_PORTS, features)
    # The switch's clock is never exactly in step with the local one.
    agent.advance(0.07, rx_bytes=0, tx_bytes=0)
    second = await client.poll(ALL_PORTS, features, previous=first)
    assert first.ports[port].last_change is not None
    assert second.ports[port].last_change == first.ports[port].last_change
    # A new link change gives a new time.
    agent.values[f"{api.IF_LAST_CHANGE}.{port}"] = 100_000
    third = await client.poll(ALL_PORTS, features, previous=second)
    assert third.ports[port].last_change is not None
    assert third.ports[port].last_change > first.ports[port].last_change
    assert third.ports[if_index(5)].last_change == first.ports[if_index(5)].last_change


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("ticks", "changed", "expected"),
    [
        (100_000, 40_000, NOW - timedelta(seconds=600)),
        (None, 40_000, None),
        (100_000, None, None),
        # Not changed since the switch started.
        (100_000, 0, None),
        # Changed while the values were being read.
        (100_000, 100_050, NOW),
        # Changed 20 s before sysUpTime wrapped, 30 s ago.
        (1_000, TIMETICKS - 2_000, NOW - timedelta(seconds=30)),
    ],
)
def test_last_change_time(
    ticks: int | None, changed: int | None, expected: datetime | None
) -> None:
    assert last_change_time(ticks, changed, NOW) == expected


@pytest.mark.parametrize(
    ("uptime", "elapsed", "new_uptime", "expected"),
    [
        (1000.0, 30.0, 1030.1, False),
        # sysUpTime wrapped.
        (TIMETICKS / 100 - 10, 30.0, 20.0, False),
        # Restart, also with a high uptime before.
        (1000.0, 30.0, 5.0, True),
        (TIMETICKS / 100 - 100_000, 30.0, 5.0, True),
        # Long outage: the new uptime is already above the old one.
        (600.0, 7200.0, 3600.0, True),
        (None, 30.0, 30.0, True),
        (30.0, 30.0, None, True),
    ],
)
def test_restarted(
    uptime: float | None, elapsed: float, new_uptime: float | None, expected: bool
) -> None:
    previous = _sample(uptime, 1000.0, 0)
    assert restarted(previous, _sample(new_uptime, 1000.0 + elapsed, 0)) is expected


@pytest.mark.parametrize(
    ("new_uptime", "new_ticks", "kept"),
    [
        (1030.0, 5000, True),
        (1030.0, 102_000, False),
        # The same raw value after a restart is a different time.
        (60.0, 5000, False),
    ],
)
def test_keep_last_change(new_uptime: float, new_ticks: int, kept: bool) -> None:
    previous, current = _sample(1000.0, 1000.0, 0), _sample(new_uptime, 1030.0, 0)
    old, new = previous.ports[1], current.ports[1]
    old.last_change, old.last_change_ticks = NOW, 5000
    new.last_change, new.last_change_ticks = NOW + timedelta(milliseconds=8), new_ticks
    keep_last_change(previous, current)
    assert (new.last_change == NOW) is kept


def test_keep_last_change_without_previous_value() -> None:
    current = _sample(1030.0, 1030.0, 0)
    current.ports[1].last_change = NOW
    keep_last_change(None, current)
    keep_last_change(SwitchData(uptime=1000.0, polled_at=1000.0, ports={}), current)
    keep_last_change(_sample(1000.0, 1000.0, 0), current)
    assert current.ports[1].last_change == NOW
