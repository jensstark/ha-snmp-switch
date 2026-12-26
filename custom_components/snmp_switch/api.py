"""Switch client: finds the ports of a switch and reads their counters over SNMP.

Standard MIBs cover every switch: SNMPv2-MIB (system), IF-MIB (ports,
counters), BRIDGE-MIB (port numbers, learned MAC addresses), LLDP-MIB
(neighbours), ENTITY-MIB / ENTITY-SENSOR-MIB (firmware, temperature).
TP-Link switches (enterprise 11863) add CPU and memory load, firmware,
serial number and loopback detection from their private MIBs.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import re
import time

from .snmp import SnmpTransport, SnmpValue

# SNMPv2-MIB system group
SYS_DESCR = "1.3.6.1.2.1.1.1.0"
SYS_OBJECT_ID = "1.3.6.1.2.1.1.2.0"
SYS_UPTIME = "1.3.6.1.2.1.1.3.0"
SYS_NAME = "1.3.6.1.2.1.1.5.0"
# IF-MIB ifTable and ifXTable columns
IF_DESCR = "1.3.6.1.2.1.2.2.1.2"
IF_TYPE = "1.3.6.1.2.1.2.2.1.3"
IF_SPEED = "1.3.6.1.2.1.2.2.1.5"
IF_ADMIN_STATUS = "1.3.6.1.2.1.2.2.1.7"
IF_OPER_STATUS = "1.3.6.1.2.1.2.2.1.8"
IF_LAST_CHANGE = "1.3.6.1.2.1.2.2.1.9"
IF_IN_OCTETS = "1.3.6.1.2.1.2.2.1.10"
IF_IN_DISCARDS = "1.3.6.1.2.1.2.2.1.13"
IF_IN_ERRORS = "1.3.6.1.2.1.2.2.1.14"
IF_OUT_OCTETS = "1.3.6.1.2.1.2.2.1.16"
IF_OUT_DISCARDS = "1.3.6.1.2.1.2.2.1.19"
IF_OUT_ERRORS = "1.3.6.1.2.1.2.2.1.20"
IF_NAME = "1.3.6.1.2.1.31.1.1.1.1"
IF_HC_IN_OCTETS = "1.3.6.1.2.1.31.1.1.1.6"
IF_HC_OUT_OCTETS = "1.3.6.1.2.1.31.1.1.1.10"
IF_HIGH_SPEED = "1.3.6.1.2.1.31.1.1.1.15"
IF_ALIAS = "1.3.6.1.2.1.31.1.1.1.18"
IF_DISCONTINUITY = "1.3.6.1.2.1.31.1.1.1.19"
# BRIDGE-MIB
BRIDGE_ADDRESS = "1.3.6.1.2.1.17.1.1.0"
BRIDGE_PORT_IF_INDEX = "1.3.6.1.2.1.17.1.4.1.2"
BRIDGE_FDB_PORT = "1.3.6.1.2.1.17.4.3.1.2"
# LLDP-MIB (IEEE 802.1AB)
LLDP_LOC_PORT_ID_SUBTYPE = "1.0.8802.1.1.2.1.3.7.1.2"
LLDP_REM_TABLE = "1.0.8802.1.1.2.1.4.1.1"
LLDP_REM_CHASSIS_ID = 5
LLDP_REM_PORT_ID = 7
LLDP_REM_PORT_DESC = 8
LLDP_REM_SYS_NAME = 9
LLDP_REM_SYS_DESC = 10
# ENTITY-MIB / ENTITY-SENSOR-MIB
ENT_PHYSICAL_NAME = "1.3.6.1.2.1.47.1.1.1.1.7"
ENT_PHYSICAL_SOFTWARE_REV = "1.3.6.1.2.1.47.1.1.1.1.10"
ENT_SENSOR_TYPE = "1.3.6.1.2.1.99.1.1.1.1"
ENT_SENSOR_SCALE = "1.3.6.1.2.1.99.1.1.1.2"
ENT_SENSOR_PRECISION = "1.3.6.1.2.1.99.1.1.1.3"
ENT_SENSOR_VALUE = "1.3.6.1.2.1.99.1.1.1.4"
ENT_SENSOR_CELSIUS = 8
# TP-Link private MIBs (TPLINK-SYSINFO-MIB, TPLINK-SYSMONITOR-MIB,
# TPLINK-LOOPBACKDETECTION-MIB)
TPLINK = "1.3.6.1.4.1.11863"
TPLINK_HW_VERSION = "1.3.6.1.4.1.11863.6.1.1.5.0"
TPLINK_SW_VERSION = "1.3.6.1.4.1.11863.6.1.1.6.0"
TPLINK_SERIAL = "1.3.6.1.4.1.11863.6.1.1.8.0"
TPLINK_CPU_1_MINUTE = "1.3.6.1.4.1.11863.6.4.1.1.1.1.3.1"
TPLINK_MEMORY = "1.3.6.1.4.1.11863.6.4.1.2.1.1.2.1"
TPLINK_LOOP_STATE = "1.3.6.1.4.1.11863.6.80.1.4.1.5"
TPLINK_BLOCK_STATE = "1.3.6.1.4.1.11863.6.80.1.4.1.6"

# Features a switch may offer beyond IF-MIB.
FEATURE_IFX = "ifx"  # ifXTable: names, 64-bit counters, ifHighSpeed
FEATURE_BRIDGE = "bridge"  # learned MAC addresses per port
FEATURE_LLDP = "lldp"  # neighbour per port
FEATURE_CPU = "cpu"
FEATURE_MEMORY = "memory"
FEATURE_LOOPBACK = "loopback"

# Interface types of physical ports: ethernetCsmacd, gigabitEthernet,
# fibreChannel, iso88023Csmacd.
PHYSICAL_IF_TYPES = {6, 7, 56, 117}
# Logical interfaces that also report ethernetCsmacd on some switches.
LOGICAL_NAME = re.compile(r"vlan|loopback|cpu|null|stack|tunnel|lag|port-channel|trunk", re.I)

MANUFACTURERS = {
    "9": "Cisco",
    "11": "HP",
    "171": "D-Link",
    "674": "Dell",
    "2011": "Huawei",
    "2636": "Juniper",
    "4413": "Broadcom",
    "4526": "NETGEAR",
    "11863": "TP-Link",
    "14988": "MikroTik",
    "25506": "H3C",
    "41112": "Ubiquiti",
    "47196": "Zyxel",
    "890": "Zyxel",
}

COUNTER32 = 1 << 32
COUNTER64 = 1 << 64
TIMETICKS = 1 << 32
# sysUpTime may be read a moment before ifLastChange, so a change in between
# can lie slightly ahead of it.
LAST_CHANGE_AHEAD_TICKS = 60 * 100
# How far sysUpTime and the local clock may drift apart between two polls
# before the switch counts as restarted.
RESTART_TOLERANCE_SECONDS = 30.0
RESTART_TOLERANCE_RATIO = 0.01


class SwitchError(Exception):
    """The switch answered with something unusable."""


@dataclass(frozen=True, slots=True)
class PortInfo:
    """A physical port as found on the switch."""

    if_index: int
    number: int
    if_name: str
    alias: str = ""


@dataclass(frozen=True, slots=True)
class TemperatureSensor:
    """An ENTITY-SENSOR-MIB sensor in degrees Celsius."""

    index: int
    name: str


@dataclass(slots=True)
class SwitchInfo:
    """What the switch is and offers; collected by the config and options flows."""

    unique_id: str
    name: str
    description: str
    object_id: str
    manufacturer: str | None
    model: str | None
    firmware: str | None
    serial: str | None
    mac: str | None
    ports: list[PortInfo]
    firmware_oid: str | None = None
    features: set[str] = field(default_factory=set)
    temperature_sensors: list[TemperatureSensor] = field(default_factory=list)


@dataclass(slots=True)
class Neighbour:
    """LLDP neighbour on a port."""

    name: str | None
    chassis_id: str | None
    port_id: str | None
    port_description: str | None
    system_description: str | None


@dataclass(slots=True)
class PortData:
    """One poll of one port."""

    if_index: int
    alias: str | None
    link: bool | None
    admin_up: bool | None
    speed: int | None  # Mbit/s
    in_octets: int | None
    out_octets: int | None
    in_errors: int | None
    out_errors: int | None
    in_discards: int | None
    out_discards: int | None
    last_change: datetime | None
    discontinuity: int | None
    last_change_ticks: int | None = None  # raw ifLastChange
    rx_rate: float | None = None  # Mbit/s
    tx_rate: float | None = None
    mac_count: int | None = None
    macs: list[str] = field(default_factory=list)
    neighbour: Neighbour | None = None
    loop: bool | None = None
    loop_state: str | None = None
    block_state: str | None = None

    @property
    def errors(self) -> int | None:
        """Return the receive and transmit errors."""
        return _sum(self.in_errors, self.out_errors)

    @property
    def discards(self) -> int | None:
        """Return the discarded packets in both directions."""
        return _sum(self.in_discards, self.out_discards)


@dataclass(slots=True)
class SwitchData:
    """One poll of the switch."""

    uptime: float | None  # seconds
    polled_at: float  # time.monotonic() of the poll
    ports: dict[int, PortData]  # by ifIndex
    firmware: str | None = None
    cpu: int | None = None
    memory: int | None = None
    temperatures: dict[int, float] = field(default_factory=dict)


def _sum(first: int | None, second: int | None) -> int | None:
    if first is None and second is None:
        return None
    return (first or 0) + (second or 0)


def text(value: SnmpValue) -> str | None:
    """Return an octet string as text (stripped), None when empty or missing."""
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    result = str(value).replace("\x00", "").strip()
    return result or None


def mac_text(value: SnmpValue) -> str | None:
    """Return a 6-byte octet string as MAC address, other values as text."""
    if isinstance(value, bytes) and len(value) == 6:
        return ":".join(f"{byte:02X}" for byte in value)
    raw = text(value)
    if raw is None:
        return None
    digits = re.sub(r"[^0-9A-Fa-f]", "", raw)
    if len(digits) == 12:
        return ":".join(digits[i : i + 2] for i in range(0, 12, 2)).upper()
    return raw


def number(value: SnmpValue) -> int | None:
    """Return an integer value, None for anything else."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def fdb_mac(index: str) -> str | None:
    """Return the MAC address of a forwarding table index (six decimal octets)."""
    parts = index.split(".")
    if len(parts) != 6 or not all(part.isdigit() and int(part) < 256 for part in parts):
        return None
    return ":".join(f"{int(part):02X}" for part in parts)


def index_of(oid: str, column: str) -> str:
    """Return the index part of oid below column ('' when not below it)."""
    prefix = column + "."
    return oid[len(prefix) :] if oid.startswith(prefix) else ""


def by_index(rows: Iterable[tuple[str, SnmpValue]], column: str) -> dict[str, SnmpValue]:
    """Return the values of one table column keyed by their index."""
    result: dict[str, SnmpValue] = {}
    for oid, value in rows:
        if index := index_of(oid, column):
            result[index] = value
    return result


def manufacturer_of(object_id: str) -> str | None:
    """Return the manufacturer from the enterprise number in sysObjectID."""
    match = re.match(r"^1\.3\.6\.1\.4\.1\.(\d+)", object_id)
    return MANUFACTURERS.get(match.group(1)) if match else None


def counter_delta(old: int | None, new: int | None, modulus: int) -> int | None:
    """Return how far a counter advanced, or None after a reset.

    A counter that went down wrapped if it was in the upper half of its range
    and is now in the lower half; otherwise the agent reset it.
    """
    if old is None or new is None:
        return None
    if new >= old:
        return new - old
    if old >= modulus // 2 and new < modulus // 2:
        return new + modulus - old
    return None


def port_oids(if_index: int, features: set[str]) -> list[str]:
    """Return the OIDs read for one port on every poll."""
    columns = [
        IF_ADMIN_STATUS,
        IF_OPER_STATUS,
        IF_LAST_CHANGE,
        IF_IN_ERRORS,
        IF_OUT_ERRORS,
        IF_IN_DISCARDS,
        IF_OUT_DISCARDS,
    ]
    if FEATURE_IFX in features:
        columns += [IF_HIGH_SPEED, IF_HC_IN_OCTETS, IF_HC_OUT_OCTETS, IF_ALIAS, IF_DISCONTINUITY]
    else:
        columns += [IF_SPEED, IF_IN_OCTETS, IF_OUT_OCTETS]
    if FEATURE_LOOPBACK in features:
        columns += [TPLINK_LOOP_STATE, TPLINK_BLOCK_STATE]
    return [f"{column}.{if_index}" for column in columns]


def _status(value: SnmpValue) -> bool | None:
    """IF-MIB status: up(1) → True; down(2), lowerLayerDown(7)... → False."""
    status = number(value)
    if status is None:
        return None
    return status == 1


def _loop(state: str | None) -> bool | None:
    """TP-Link loop state: '---' (or empty) means no loop on the port."""
    if state is None:
        return None
    return state.strip().strip("-").strip().lower() not in {"", "n/a", "no", "none", "normal"}


class SwitchClient:
    """Reads one switch over SNMP."""

    def __init__(self, transport: SnmpTransport, host: str) -> None:
        """Initialize the client."""
        self.transport = transport
        self.host = host

    async def discover(self) -> SwitchInfo:
        """Find out what the switch is, which ports it has and what it offers."""
        system = await self.transport.get(
            [SYS_DESCR, SYS_OBJECT_ID, SYS_UPTIME, SYS_NAME, BRIDGE_ADDRESS]
        )
        if system.get(SYS_UPTIME) is None and system.get(SYS_DESCR) is None:
            raise SwitchError("the agent returned no system information")
        object_id = text(system.get(SYS_OBJECT_ID)) or ""
        features: set[str] = set()

        if_types = by_index(await self.transport.walk(IF_TYPE), IF_TYPE)
        if_names = by_index(await self.transport.walk(IF_NAME), IF_NAME)
        aliases: dict[str, SnmpValue] = {}
        if if_names:
            features.add(FEATURE_IFX)
            aliases = by_index(await self.transport.walk(IF_ALIAS), IF_ALIAS)
        else:
            if_names = by_index(await self.transport.walk(IF_DESCR), IF_DESCR)
        bridge_ports = by_index(
            await self.transport.walk(BRIDGE_PORT_IF_INDEX), BRIDGE_PORT_IF_INDEX
        )
        ports = self._ports(if_types, if_names, aliases, bridge_ports)
        if not ports:
            raise SwitchError("no physical ports found")
        if bridge_ports:
            features.add(FEATURE_BRIDGE)
        if await self.transport.walk(LLDP_LOC_PORT_ID_SUBTYPE):
            features.add(FEATURE_LLDP)

        mac = mac_text(system.get(BRIDGE_ADDRESS))
        model = firmware = firmware_oid = serial = None
        if object_id.startswith(TPLINK + "."):
            tplink = await self.transport.get(
                [TPLINK_HW_VERSION, TPLINK_SW_VERSION, TPLINK_SERIAL, TPLINK_CPU_1_MINUTE,
                 TPLINK_MEMORY, f"{TPLINK_LOOP_STATE}.{ports[0].if_index}"]
            )  # fmt: skip
            model = text(tplink.get(TPLINK_HW_VERSION))
            if firmware := text(tplink.get(TPLINK_SW_VERSION)):
                firmware_oid = TPLINK_SW_VERSION
            serial = text(tplink.get(TPLINK_SERIAL))
            if number(tplink.get(TPLINK_CPU_1_MINUTE)) is not None:
                features.add(FEATURE_CPU)
            if number(tplink.get(TPLINK_MEMORY)) is not None:
                features.add(FEATURE_MEMORY)
            if tplink.get(f"{TPLINK_LOOP_STATE}.{ports[0].if_index}") is not None:
                features.add(FEATURE_LOOPBACK)
        if firmware is None:
            firmware_oid, firmware = await self._entity_firmware()

        return SwitchInfo(
            unique_id=mac or self.host,
            name=text(system.get(SYS_NAME)) or self.host,
            description=text(system.get(SYS_DESCR)) or "",
            object_id=object_id,
            manufacturer=manufacturer_of(object_id),
            model=model,
            firmware=firmware,
            serial=serial,
            mac=mac,
            ports=ports,
            firmware_oid=firmware_oid,
            features=features,
            temperature_sensors=await self._temperature_sensors(),
        )

    @staticmethod
    def _ports(
        if_types: Mapping[str, SnmpValue],
        if_names: Mapping[str, SnmpValue],
        aliases: Mapping[str, SnmpValue],
        bridge_ports: Mapping[str, SnmpValue],
    ) -> list[PortInfo]:
        """Return the physical ports, numbered as the switch numbers them.

        BRIDGE-MIB maps the bridge port numbers (the numbers printed on the
        front panel) to interfaces. Without it, physical interfaces are
        numbered in ifIndex order.
        """
        candidates: dict[int, int] = {}
        for bridge_port, if_index in bridge_ports.items():
            if (index := number(if_index)) is not None and bridge_port.isdigit():
                candidates[index] = int(bridge_port)
        if not candidates:
            physical = sorted(
                int(index)
                for index, if_type in if_types.items()
                if index.isdigit()
                and number(if_type) in PHYSICAL_IF_TYPES
                and not LOGICAL_NAME.search(text(if_names.get(index)) or "")
            )
            candidates = {index: position for position, index in enumerate(physical, 1)}
        return [
            PortInfo(
                if_index=index,
                number=port_number,
                if_name=text(if_names.get(str(index))) or f"Port {port_number}",
                alias=text(aliases.get(str(index))) or "",
            )
            for index, port_number in sorted(candidates.items(), key=lambda item: item[1])
        ]

    async def _entity_firmware(self) -> tuple[str | None, str | None]:
        """Return OID and value of the first software revision in ENTITY-MIB."""
        for oid, value in await self.transport.walk(ENT_PHYSICAL_SOFTWARE_REV):
            if revision := text(value):
                return oid, revision
        return None, None

    async def _temperature_sensors(self) -> list[TemperatureSensor]:
        """Return the ENTITY-SENSOR-MIB sensors that measure degrees Celsius."""
        types = by_index(await self.transport.walk(ENT_SENSOR_TYPE), ENT_SENSOR_TYPE)
        indices = [
            int(index)
            for index, kind in types.items()
            if index.isdigit() and number(kind) == ENT_SENSOR_CELSIUS
        ]
        if not indices:
            return []
        names = await self.transport.get([f"{ENT_PHYSICAL_NAME}.{index}" for index in indices])
        return [
            TemperatureSensor(
                index, text(names.get(f"{ENT_PHYSICAL_NAME}.{index}")) or f"Sensor {index}"
            )
            for index in indices
        ]

    async def poll(
        self,
        if_indices: Iterable[int],
        features: set[str],
        *,
        firmware_oid: str | None = None,
        temperature_sensors: Iterable[int] = (),
        previous: SwitchData | None = None,
    ) -> SwitchData:
        """Read the selected ports and the switch values; compute the rates."""
        indices = list(if_indices)
        sensors = list(temperature_sensors)
        oids = [SYS_UPTIME]
        for if_index in indices:
            oids += port_oids(if_index, features)
        if FEATURE_CPU in features:
            oids.append(TPLINK_CPU_1_MINUTE)
        if FEATURE_MEMORY in features:
            oids.append(TPLINK_MEMORY)
        if firmware_oid:
            oids.append(firmware_oid)
        for index in sensors:
            oids += [
                f"{ENT_SENSOR_VALUE}.{index}",
                f"{ENT_SENSOR_SCALE}.{index}",
                f"{ENT_SENSOR_PRECISION}.{index}",
            ]
        values = await self.transport.get(oids)
        polled_at = time.monotonic()
        if all(value is None for value in values.values()):
            raise SwitchError("the agent returned no values")

        ticks = number(values.get(SYS_UPTIME))
        uptime = ticks / 100 if ticks is not None else None
        now = datetime.now().astimezone()
        ports = {
            if_index: self._port(if_index, values, features, ticks, now) for if_index in indices
        }
        data = SwitchData(
            uptime=uptime,
            polled_at=polled_at,
            ports=ports,
            firmware=text(values.get(firmware_oid)) if firmware_oid else None,
            cpu=number(values.get(TPLINK_CPU_1_MINUTE)),
            memory=number(values.get(TPLINK_MEMORY)),
            temperatures={
                index: temperature
                for index in sensors
                if (temperature := _temperature(values, index)) is not None
            },
        )
        if features & {FEATURE_BRIDGE, FEATURE_LLDP}:
            bridge = await self._bridge_ports()
            if FEATURE_BRIDGE in features:
                await self._mac_counts(ports, bridge)
            if FEATURE_LLDP in features and bridge:
                await self._neighbours(ports, bridge)
        keep_last_change(previous, data)
        compute_rates(previous, data, 64 if FEATURE_IFX in features else 32)
        return data

    @staticmethod
    def _port(
        if_index: int,
        values: Mapping[str, SnmpValue],
        features: set[str],
        ticks: int | None,
        now: datetime,
    ) -> PortData:
        def value(column: str) -> SnmpValue:
            return values.get(f"{column}.{if_index}")

        if FEATURE_IFX in features:
            speed = number(value(IF_HIGH_SPEED))
            in_octets, out_octets = number(value(IF_HC_IN_OCTETS)), number(value(IF_HC_OUT_OCTETS))
        else:
            raw_speed = number(value(IF_SPEED))
            speed = raw_speed // 1_000_000 if raw_speed is not None else None
            in_octets, out_octets = number(value(IF_IN_OCTETS)), number(value(IF_OUT_OCTETS))
        changed = number(value(IF_LAST_CHANGE))
        loop_state = text(value(TPLINK_LOOP_STATE))
        return PortData(
            if_index=if_index,
            alias=text(value(IF_ALIAS)),
            link=_status(value(IF_OPER_STATUS)),
            admin_up=_status(value(IF_ADMIN_STATUS)),
            speed=speed,
            in_octets=in_octets,
            out_octets=out_octets,
            in_errors=number(value(IF_IN_ERRORS)),
            out_errors=number(value(IF_OUT_ERRORS)),
            in_discards=number(value(IF_IN_DISCARDS)),
            out_discards=number(value(IF_OUT_DISCARDS)),
            last_change=last_change_time(ticks, changed, now),
            discontinuity=number(value(IF_DISCONTINUITY)),
            last_change_ticks=changed,
            loop=_loop(loop_state) if FEATURE_LOOPBACK in features else None,
            loop_state=loop_state,
            block_state=text(value(TPLINK_BLOCK_STATE)),
        )

    async def _bridge_ports(self) -> dict[str, int]:
        """Map bridge port numbers to ifIndex."""
        rows = by_index(await self.transport.walk(BRIDGE_PORT_IF_INDEX), BRIDGE_PORT_IF_INDEX)
        return {port: index for port, value in rows.items() if (index := number(value)) is not None}

    async def _mac_counts(self, ports: dict[int, PortData], bridge: Mapping[str, int]) -> None:
        """Collect the learned MAC addresses per port (BRIDGE-MIB forwarding table).

        dot1dTpFdbTable is indexed by the address itself, as six decimal octets.
        """
        for port in ports.values():
            port.mac_count = 0
            port.macs = []
        for oid, value in await self.transport.walk(BRIDGE_FDB_PORT):
            if_index = bridge.get(str(number(value)))
            if if_index not in ports:
                continue
            port = ports[if_index]
            port.mac_count = (port.mac_count or 0) + 1
            if (mac := fdb_mac(index_of(oid, BRIDGE_FDB_PORT))) is not None:
                port.macs.append(mac)
        for port in ports.values():
            port.macs.sort()

    async def _neighbours(self, ports: dict[int, PortData], bridge: Mapping[str, int]) -> None:
        """Attach the LLDP neighbours.

        lldpRemTable is indexed by time mark, local port number and remote
        index; the local port number is the bridge port number.
        """
        columns: dict[tuple[str, int], dict[int, SnmpValue]] = {}
        for oid, value in await self.transport.walk(LLDP_REM_TABLE):
            parts = index_of(oid, LLDP_REM_TABLE).split(".")
            if len(parts) < 4 or not all(part.isdigit() for part in parts[:4]):
                continue
            column, local_port, remote = int(parts[0]), parts[2], int(parts[3])
            columns.setdefault((local_port, remote), {})[column] = value
        for (local_port, _remote), row in sorted(columns.items()):
            port = ports.get(bridge.get(local_port, -1))
            if port is None or port.neighbour is not None:
                continue
            chassis = mac_text(row.get(LLDP_REM_CHASSIS_ID))
            port.neighbour = Neighbour(
                name=text(row.get(LLDP_REM_SYS_NAME)) or chassis,
                chassis_id=chassis,
                port_id=mac_text(row.get(LLDP_REM_PORT_ID)),
                port_description=text(row.get(LLDP_REM_PORT_DESC)),
                system_description=text(row.get(LLDP_REM_SYS_DESC)),
            )


def _temperature(values: Mapping[str, SnmpValue], index: int) -> float | None:
    """Return an ENTITY-SENSOR-MIB value in degrees Celsius."""
    raw = number(values.get(f"{ENT_SENSOR_VALUE}.{index}"))
    if raw is None:
        return None
    # entPhySensorScale: units(9) is 10^0, each step is a factor of 1000.
    scale = number(values.get(f"{ENT_SENSOR_SCALE}.{index}")) or 9
    precision = number(values.get(f"{ENT_SENSOR_PRECISION}.{index}")) or 0
    return round(raw * 1000.0 ** (scale - 9) / 10.0**precision, 3)


def last_change_time(ticks: int | None, changed: int | None, now: datetime) -> datetime | None:
    """Return when a port last changed, None when unknown or not since the start.

    ticks (sysUpTime) wraps after 497 days. A change clearly ahead of it
    therefore happened before the wrap.
    """
    if ticks is None or not changed:
        return None
    age = ticks - changed
    if age < -LAST_CHANGE_AHEAD_TICKS:
        age += TIMETICKS
    return now - timedelta(seconds=max(age, 0) / 100)


def restarted(previous: SwitchData, current: SwitchData) -> bool:
    """Return whether the switch restarted between two polls.

    Without a restart sysUpTime advances like the local clock, also across its
    wrap. An unknown uptime counts as a restart.
    """
    if previous.uptime is None or current.uptime is None:
        return True
    advanced = ((round(current.uptime * 100) - round(previous.uptime * 100)) % TIMETICKS) / 100
    elapsed = current.polled_at - previous.polled_at
    tolerance = RESTART_TOLERANCE_SECONDS + elapsed * RESTART_TOLERANCE_RATIO
    return abs(advanced - elapsed) > tolerance


def keep_last_change(previous: SwitchData | None, current: SwitchData) -> None:
    """Keep the time of the last change while the raw ifLastChange is the same.

    The time is computed from the local clock and differs by milliseconds on
    every poll; without this each poll would write a new state to the database.
    """
    if previous is None or restarted(previous, current):
        return
    for if_index, port in current.ports.items():
        old = previous.ports.get(if_index)
        if (
            old is not None
            and old.last_change is not None
            and old.last_change_ticks == port.last_change_ticks
        ):
            port.last_change = old.last_change


def compute_rates(previous: SwitchData | None, current: SwitchData, bits: int) -> None:
    """Set rx/tx rates (Mbit/s) of current from the counter change since previous.

    The interval comes from sysUpTime (the switch's own clock) when possible.
    No rate is given after a restart of the switch, a counter discontinuity or
    a counter that went down without wrapping.
    """
    if previous is None:
        return
    seconds: float | None = None
    if previous.uptime is not None and current.uptime is not None:
        delta = counter_delta(round(previous.uptime * 100), round(current.uptime * 100), TIMETICKS)
        if delta is None:
            return  # the switch restarted: all counters started again
        seconds = delta / 100
    if not seconds:
        seconds = current.polled_at - previous.polled_at
    if seconds <= 0:
        return
    modulus = COUNTER64 if bits == 64 else COUNTER32
    for if_index, port in current.ports.items():
        old = previous.ports.get(if_index)
        if old is None or old.discontinuity != port.discontinuity:
            continue
        rx = counter_delta(old.in_octets, port.in_octets, modulus)
        tx = counter_delta(old.out_octets, port.out_octets, modulus)
        port.rx_rate = round(rx * 8 / seconds / 1_000_000, 3) if rx is not None else None
        port.tx_rate = round(tx * 8 / seconds / 1_000_000, 3) if tx is not None else None
