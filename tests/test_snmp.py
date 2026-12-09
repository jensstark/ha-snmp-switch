"""Tests of the pysnmp transport."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from pysnmp.proto.rfc1902 import (
    Counter64,
    Integer32,
    IpAddress,
    ObjectIdentifier,
    ObjectName,
    OctetString,
    TimeTicks,
)
from pysnmp.proto.rfc1905 import EndOfMibView, NoSuchInstance, NoSuchObject
from pysnmp.smi.rfc1902 import ObjectIdentity
import pytest

from custom_components.snmp_switch import snmp
from custom_components.snmp_switch.snmp import (
    PysnmpTransport,
    SnmpConnectionError,
    convert,
    create_engine,
)

UPTIME = "1.3.6.1.2.1.1.3.0"


def test_convert() -> None:
    assert convert(Integer32(5)) == 5
    assert convert(Counter64(2**40)) == 2**40
    assert convert(TimeTicks(100)) == 100
    assert convert(OctetString(b"\x02\x00")) == b"\x02\x00"
    assert convert(IpAddress("192.0.2.1")) == "192.0.2.1"
    assert convert(ObjectIdentifier("1.3.6.1.4.1.11863")) == "1.3.6.1.4.1.11863"
    assert convert(NoSuchObject()) is None
    assert convert(NoSuchInstance()) is None
    assert convert(EndOfMibView()) is None
    assert convert(object()) is None
    resolved = MagicMock(spec=ObjectIdentity)
    resolved.get_oid.return_value = ObjectName("1.3.6.1.4.1.11863.5.214")
    assert convert(resolved) == "1.3.6.1.4.1.11863.5.214"


def test_create_engine() -> None:
    engine = create_engine()
    assert "mibViewController" in engine.cache
    engine.close_dispatcher()


def _bind(oid: str, value: Any) -> tuple[ObjectName, Any]:
    return ObjectName(oid), value


@pytest.fixture
def target() -> AsyncMock:
    """Patch the UDP target factory."""
    with patch.object(
        snmp.UdpTransportTarget, "create", AsyncMock(return_value=MagicMock())
    ) as create:
        yield create


def _transport() -> PysnmpTransport:
    return PysnmpTransport(MagicMock(), "switch.example.lan", 161, "public")


async def test_get_in_chunks(target: AsyncMock) -> None:
    oids = [f"1.3.6.1.2.1.2.2.1.8.{index}" for index in range(25)]

    async def get_cmd(*args: Any) -> tuple[Any, ...]:
        return None, 0, 0, [_bind(str(obj[0]), Integer32(1)) for obj in args[4:]]

    with (
        patch.object(snmp, "ObjectType", lambda identity: (identity,)),
        patch.object(snmp, "ObjectIdentity", lambda oid: oid),
        patch.object(snmp, "get_cmd", side_effect=get_cmd) as mock_get,
    ):
        result = await _transport().get(oids)
    assert mock_get.call_count == 2
    assert result == dict.fromkeys(oids, 1)
    target.assert_awaited_once()


async def test_get_no_answer_resolves_again(target: AsyncMock) -> None:
    transport = _transport()
    with patch.object(snmp, "get_cmd", AsyncMock(return_value=("No SNMP response", 0, 0, []))):
        with pytest.raises(SnmpConnectionError, match="No SNMP response"):
            await transport.get([UPTIME])
        with pytest.raises(SnmpConnectionError):
            await transport.get([UPTIME])
    assert target.await_count == 2


async def test_get_error_status_reads_one_by_one(target: AsyncMock) -> None:
    calls: list[int] = []

    async def get_cmd(*args: Any) -> tuple[Any, ...]:
        objects = args[4:]
        calls.append(len(objects))
        if len(objects) > 1:
            return None, 5, 1, []  # genErr for the whole request
        oid = str(objects[0][0])
        if oid.endswith(".2"):
            return None, 2, 1, []  # noSuchName for this one
        return None, 0, 0, [_bind(oid, Integer32(7))]

    with (
        patch.object(snmp, "ObjectType", lambda identity: (identity,)),
        patch.object(snmp, "ObjectIdentity", lambda oid: oid),
        patch.object(snmp, "get_cmd", side_effect=get_cmd),
    ):
        result = await _transport().get(["1.3.6.1.1", "1.3.6.1.2"])
    assert calls == [2, 1, 1]
    assert result == {"1.3.6.1.1": 7, "1.3.6.1.2": None}


async def test_get_one_by_one_no_answer(target: AsyncMock) -> None:
    replies = iter([(None, 5, 1, []), ("timeout", 0, 0, [])])
    with (
        patch.object(snmp, "get_cmd", AsyncMock(side_effect=lambda *_: next(replies))),
        pytest.raises(SnmpConnectionError, match="timeout"),
    ):
        await _transport().get([UPTIME, "1.3.6.1.2.1.1.5.0"])


async def test_unresolvable_host() -> None:
    with (
        patch.object(snmp.UdpTransportTarget, "create", AsyncMock(side_effect=OSError("no host"))),
        pytest.raises(SnmpConnectionError, match="no host"),
    ):
        await _transport().get([UPTIME])


def _walker(*replies: tuple[Any, ...]) -> Any:
    async def bulk_walk_cmd(*_args: Any, **_kwargs: Any) -> AsyncIterator[tuple[Any, ...]]:
        for reply in replies:
            yield reply

    return bulk_walk_cmd


async def test_walk(target: AsyncMock) -> None:
    walker = _walker(
        (None, 0, 0, [_bind("1.3.6.1.2.1.2.2.1.3.1", Integer32(6))]),
        (None, 0, 0, [_bind("1.3.6.1.2.1.2.2.1.3.2", Integer32(6))]),
        (None, 5, 1, []),
        (None, 0, 0, [_bind("1.3.6.1.2.1.2.2.1.3.3", Integer32(6))]),
    )
    with patch.object(snmp, "bulk_walk_cmd", walker):
        rows = await _transport().walk("1.3.6.1.2.1.2.2.1.3")
    # The agent error ends the walk.
    assert rows == [("1.3.6.1.2.1.2.2.1.3.1", 6), ("1.3.6.1.2.1.2.2.1.3.2", 6)]


async def test_walk_no_answer(target: AsyncMock) -> None:
    with (
        patch.object(snmp, "bulk_walk_cmd", _walker(("timeout", 0, 0, []))),
        pytest.raises(SnmpConnectionError, match="timeout"),
    ):
        await _transport().walk("1.3.6.1.2.1.2.2.1.3")
