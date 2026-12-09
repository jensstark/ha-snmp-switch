"""The shared SNMP engine and switch clients."""

from __future__ import annotations

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, callback
from pysnmp.hlapi.v3arch.asyncio import SnmpEngine

from .api import SwitchClient
from .const import DOMAIN
from .snmp import PysnmpTransport, create_engine

DATA_ENGINE = f"{DOMAIN}_engine"


async def async_get_engine(hass: HomeAssistant) -> SnmpEngine:
    """Return the shared SNMP engine, created in the executor (it loads MIB files)."""
    engine: SnmpEngine | None = hass.data.get(DATA_ENGINE)
    if engine is not None:
        return engine
    created: SnmpEngine = await hass.async_add_executor_job(create_engine)
    hass.data[DATA_ENGINE] = created

    @callback
    def _close(_event: Event) -> None:
        created.close_dispatcher()

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _close)
    return created


async def async_create_client(
    hass: HomeAssistant, host: str, port: int, community: str
) -> SwitchClient:
    """Return a switch client using the shared engine."""
    engine = await async_get_engine(hass)
    return SwitchClient(PysnmpTransport(engine, host, port, community), host)
