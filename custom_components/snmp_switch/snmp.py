"""Thin SNMP v2c transport on pysnmp: GET in chunks and GETBULK walks.

Values come back as plain Python types: ``int`` for numbers and time ticks,
``bytes`` for octet strings, ``str`` for IP addresses and object identifiers,
``None`` where the agent has no such object or instance.
"""

from __future__ import annotations

from collections.abc import Sequence
import logging
from typing import Any, Protocol, cast

from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData,
    ContextData,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    UdpTransportTarget,
    bulk_walk_cmd,
    get_cmd,
)
from pysnmp.proto.rfc1902 import IpAddress, ObjectIdentifier, OctetString
from pysnmp.proto.rfc1905 import EndOfMibView, NoSuchInstance, NoSuchObject
from pysnmp.smi import view

from .const import GET_CHUNK, MAX_REPETITIONS, REQUEST_RETRIES, REQUEST_TIMEOUT

_LOGGER = logging.getLogger(__name__)

type SnmpValue = int | bytes | str | None


class SnmpError(Exception):
    """Base error of the SNMP transport."""


class SnmpConnectionError(SnmpError):
    """The agent did not answer (timeout, unknown host, wrong community)."""


class SnmpTransport(Protocol):
    """What the switch client needs from SNMP."""

    async def get(self, oids: Sequence[str]) -> dict[str, SnmpValue]:
        """Read the given OIDs; missing objects map to None."""

    async def walk(self, root: str) -> list[tuple[str, SnmpValue]]:
        """Read every object below root (GETBULK)."""


def create_engine() -> SnmpEngine:
    """Create an SNMP engine with its MIBs loaded (blocking, run in the executor).

    Same approach as Home Assistant's own snmp integration: loading the MIB
    modules reads files, which must not happen in the event loop.
    """
    engine = SnmpEngine()
    mib_view_controller = view.MibViewController(
        engine.message_dispatcher.mib_instrum_controller.get_mib_builder()
    )
    engine.cache["mibViewController"] = mib_view_controller
    mib_view_controller.mibBuilder.load_modules()
    return engine


def convert(value: object) -> SnmpValue:
    """Convert a pysnmp value to a plain Python value."""
    if isinstance(value, (NoSuchObject, NoSuchInstance, EndOfMibView)):
        return None
    if isinstance(value, IpAddress):
        return str(value.prettyPrint())
    if isinstance(value, OctetString):
        return bytes(value.asOctets())
    if isinstance(value, ObjectIdentity):
        # OID values arrive resolved against the MIB view.
        return oid_text(value.get_oid())
    if isinstance(value, ObjectIdentifier):
        return ".".join(str(part) for part in value.asTuple())
    try:
        return int(cast(Any, value))
    except TypeError, ValueError:
        return None


def object_type(oid: str) -> ObjectType:
    """Return the request object of a numeric OID."""
    return ObjectType(ObjectIdentity(oid))


def oid_text(oid: Any) -> str:  # noqa: ANN401 - pysnmp ObjectName, untyped
    """Return the dotted numeric form of an OID returned by pysnmp."""
    return ".".join(str(part) for part in oid.asTuple())


class PysnmpTransport:
    """SNMP v2c transport for one agent."""

    def __init__(self, engine: SnmpEngine, host: str, port: int, community: str) -> None:
        """Initialize the transport; nothing is sent yet."""
        self._engine = engine
        self._host = host
        self._port = port
        self._auth = CommunityData(community, mpModel=1)
        self._target: UdpTransportTarget | None = None

    async def _get_target(self) -> UdpTransportTarget:
        if self._target is None:
            try:
                self._target = await UdpTransportTarget.create(
                    (self._host, self._port), timeout=REQUEST_TIMEOUT, retries=REQUEST_RETRIES
                )
            except Exception as err:
                # pysnmp raises a plain PySnmpError for names it cannot resolve.
                raise SnmpConnectionError(f"{self._host}: {err}") from err
        return self._target

    def _failed(self, message: str) -> SnmpConnectionError:
        # Resolve the host again on the next request.
        self._target = None
        return SnmpConnectionError(message)

    async def get(self, oids: Sequence[str]) -> dict[str, SnmpValue]:
        """Read the OIDs in chunks of GET_CHUNK varbinds."""
        target = await self._get_target()
        result: dict[str, SnmpValue] = {}
        for start in range(0, len(oids), GET_CHUNK):
            chunk = list(oids[start : start + GET_CHUNK])
            error_indication, error_status, _index, var_binds = await get_cmd(
                self._engine,
                self._auth,
                target,
                ContextData(),
                *(object_type(oid) for oid in chunk),
            )
            if error_indication:
                raise self._failed(f"{self._host}: {error_indication}")
            if error_status:
                # One bad OID spoils the whole request (genErr, noSuchName):
                # read the chunk one by one so the others still arrive.
                _LOGGER.debug("%s: %s, reading one by one", self._host, error_status)
                for oid in chunk:
                    result.update(await self._get_one(target, oid))
                continue
            for oid, value in var_binds:
                result[oid_text(oid)] = convert(value)
        return result

    async def _get_one(self, target: UdpTransportTarget, oid: str) -> dict[str, SnmpValue]:
        error_indication, error_status, _index, var_binds = await get_cmd(
            self._engine, self._auth, target, ContextData(), object_type(oid)
        )
        if error_indication:
            raise self._failed(f"{self._host}: {error_indication}")
        if error_status:
            return {oid: None}
        return {oid_text(name): convert(value) for name, value in var_binds}

    async def walk(self, root: str) -> list[tuple[str, SnmpValue]]:
        """Read the subtree below root; an agent error ends the walk early."""
        target = await self._get_target()
        rows: list[tuple[str, SnmpValue]] = []
        async for error_indication, error_status, _index, var_binds in bulk_walk_cmd(
            self._engine,
            self._auth,
            target,
            ContextData(),
            0,
            MAX_REPETITIONS,
            ObjectType(ObjectIdentity(root)),
            lexicographicMode=False,
        ):
            if error_indication:
                raise self._failed(f"{self._host}: {error_indication}")
            if error_status:
                _LOGGER.debug("%s: walk of %s ended with %s", self._host, root, error_status)
                break
            rows.extend((oid_text(oid), convert(value)) for oid, value in var_binds)
        return rows
