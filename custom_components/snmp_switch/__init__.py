"""SNMP Switch: ports, traffic and neighbours of a managed switch over SNMP v2c."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import CONF_COMMUNITY, DEFAULT_PORT, DOMAIN, PLATFORMS
from .coordinator import SnmpSwitchConfigEntry, SnmpSwitchCoordinator
from .engine import async_create_client
from .entity import port_unique_id_prefix


async def async_setup_entry(hass: HomeAssistant, entry: SnmpSwitchConfigEntry) -> bool:
    """Set up the entry; the switch is first read in the background."""
    client = await async_create_client(
        hass,
        entry.data[CONF_HOST],
        int(entry.data.get(CONF_PORT, DEFAULT_PORT)),
        entry.data[CONF_COMMUNITY],
    )
    coordinator = SnmpSwitchCoordinator(hass, entry, client)
    entry.runtime_data = coordinator
    _remove_deselected_ports(hass, entry, coordinator)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(
        hass, coordinator.async_refresh(), name=f"{DOMAIN} first refresh {entry.title}"
    )
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


@callback
def _remove_deselected_ports(
    hass: HomeAssistant, entry: SnmpSwitchConfigEntry, coordinator: SnmpSwitchCoordinator
) -> None:
    """Remove the entities of ports that are no longer selected."""
    registry = er.async_get(hass)
    keep = {port_unique_id_prefix(entry, port.if_index) for port in coordinator.ports}
    marker = port_unique_id_prefix(entry, None)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id.startswith(marker) and not any(
            entity.unique_id.startswith(prefix) for prefix in keep
        ):
            registry.async_remove(entity.entity_id)


async def _async_update_listener(hass: HomeAssistant, entry: SnmpSwitchConfigEntry) -> None:
    """Reload when the options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SnmpSwitchConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
