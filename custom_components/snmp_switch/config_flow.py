"""Config, reconfigure and options flows of the SNMP Switch integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import probatio as vol

from .api import SwitchError, SwitchInfo
from .const import (
    CONF_COMMUNITY,
    CONF_FEATURES,
    CONF_PORTS,
    CONF_SCAN_INTERVAL_SECONDS,
    CONF_SELECTED,
    CONF_TEMPERATURE_SENSORS,
    DEFAULT_COMMUNITY,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    DOMAIN,
    LABEL_PREFIX,
    MAX_LABELLED_PORT,
    MAX_SCAN_INTERVAL_SECONDS,
    MIN_SCAN_INTERVAL_SECONDS,
)
from .coordinator import CONF_DEVICE, CONF_FIRMWARE_OID, SnmpSwitchConfigEntry
from .engine import async_create_client
from .snmp import SnmpConnectionError

_LOGGER = logging.getLogger(__name__)

COMMUNITY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
PORT_SELECTOR = NumberSelector(
    NumberSelectorConfig(min=1, max=65535, step=1, mode=NumberSelectorMode.BOX)
)
INTERVAL_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=MIN_SCAN_INTERVAL_SECONDS,
        max=MAX_SCAN_INTERVAL_SECONDS,
        step=1,
        unit_of_measurement="s",
        mode=NumberSelectorMode.BOX,
    )
)


def _connection_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    host = (
        vol.Required(CONF_HOST, default=defaults[CONF_HOST])
        if defaults.get(CONF_HOST)
        else vol.Required(CONF_HOST)
    )
    return vol.Schema(
        {
            host: str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): PORT_SELECTOR,
            vol.Required(
                vol.Secret(CONF_COMMUNITY),
                default=defaults.get(CONF_COMMUNITY, DEFAULT_COMMUNITY),
            ): COMMUNITY_SELECTOR,
        }
    )


async def _discover(hass: HomeAssistant, data: Mapping[str, Any]) -> tuple[SwitchInfo | None, str]:
    """Examine the switch; return its description or an error key."""
    client = await async_create_client(
        hass, str(data[CONF_HOST]).strip(), int(data[CONF_PORT]), str(data[CONF_COMMUNITY])
    )
    try:
        return await client.discover(), ""
    except SnmpConnectionError:
        return None, "cannot_connect"
    except SwitchError:
        return None, "no_ports"
    except Exception:
        _LOGGER.exception("Unexpected error while examining the switch")
        return None, "unknown"


def _ports_selector(info: SwitchInfo) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(
                    value=str(port.if_index), label=f"Port {port.number} ({port.if_name})"
                )
                for port in info.ports
            ],
            multiple=True,
            mode=SelectSelectorMode.LIST,
        )
    )


def _labels_schema(
    info: SwitchInfo, selected: list[str], labels: Mapping[str, str]
) -> vol.Schema | None:
    """One optional text field per selected port (key label_<number>); None without ports."""
    fields: dict[Any, Any] = {}
    for port in info.ports:
        if str(port.if_index) not in selected or port.number > MAX_LABELLED_PORT:
            continue
        default = labels.get(str(port.if_index), port.alias)
        fields[vol.Optional(f"{LABEL_PREFIX}{port.number}", default=default)] = str
    return vol.Schema(fields) if fields else None


def _options(
    info: SwitchInfo,
    selected: list[str],
    labels: Mapping[str, Any],
    interval: int,
) -> dict[str, Any]:
    """Build the entry options from the discovery and the user's choices."""
    return {
        CONF_SCAN_INTERVAL_SECONDS: interval,
        CONF_PORTS: {
            str(port.if_index): {
                "number": port.number,
                "if_name": port.if_name,
                "label": str(labels.get(f"{LABEL_PREFIX}{port.number}", "")).strip(),
            }
            for port in info.ports
            if str(port.if_index) in selected
        },
        CONF_FEATURES: sorted(info.features),
        CONF_FIRMWARE_OID: info.firmware_oid,
        CONF_TEMPERATURE_SENSORS: {
            str(sensor.index): sensor.name for sensor in info.temperature_sensors
        },
        CONF_DEVICE: {
            "manufacturer": info.manufacturer,
            "model": info.model,
            "description": info.description,
            "firmware": info.firmware,
            "serial": info.serial,
            "mac": info.mac,
        },
    }


def _current_labels(options: Mapping[str, Any]) -> dict[str, str]:
    return {
        if_index: str(port.get("label", ""))
        for if_index, port in dict(options.get(CONF_PORTS, {})).items()
    }


class SnmpSwitchConfigFlow(ConfigFlow, domain=DOMAIN):
    """One config entry per switch."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._data: dict[str, Any] = {}
        self._info: SwitchInfo | None = None
        self._name = ""
        self._selected: list[str] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: SnmpSwitchConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return SnmpSwitchOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for host, port and community."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_HOST] = str(user_input[CONF_HOST]).strip()
            user_input[CONF_PORT] = int(user_input[CONF_PORT])
            info, error = await _discover(self.hass, user_input)
            if info is None:
                errors["base"] = error
            else:
                await self.async_set_unique_id(info.unique_id)
                self._abort_if_unique_id_configured(
                    updates={
                        CONF_HOST: user_input[CONF_HOST],
                        CONF_PORT: user_input[CONF_PORT],
                        CONF_COMMUNITY: user_input[CONF_COMMUNITY],
                    }
                )
                self._data = user_input
                self._info = info
                return await self.async_step_ports()
        return self.async_show_form(
            step_id="user", data_schema=_connection_schema(user_input or {}), errors=errors
        )

    async def async_step_ports(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Name the switch and choose the ports that get entities."""
        if self._info is None:
            return await self.async_step_user()
        info = self._info
        if user_input is not None:
            self._name = str(user_input[CONF_NAME]).strip() or info.name
            self._selected = list(user_input.get(CONF_SELECTED, []))
            return await self.async_step_labels()
        return self.async_show_form(
            step_id="ports",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME, default=info.name): str,
                    vol.Optional(
                        CONF_SELECTED, default=[str(port.if_index) for port in info.ports]
                    ): _ports_selector(info),
                }
            ),
            description_placeholders={
                "model": info.model or info.description or info.name,
                "ports": str(len(info.ports)),
            },
        )

    async def async_step_labels(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Name what is connected to each port (optional)."""
        if self._info is None:
            return await self.async_step_user()
        info = self._info
        schema = _labels_schema(info, self._selected, {})
        if user_input is not None or schema is None:
            return self.async_create_entry(
                title=self._name,
                data=self._data,
                options=_options(
                    info, self._selected, user_input or {}, DEFAULT_SCAN_INTERVAL_SECONDS
                ),
            )
        return self.async_show_form(step_id="labels", data_schema=schema)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change host, port or community of the same switch."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_HOST] = str(user_input[CONF_HOST]).strip()
            user_input[CONF_PORT] = int(user_input[CONF_PORT])
            info, error = await _discover(self.hass, user_input)
            if info is None:
                errors["base"] = error
            else:
                await self.async_set_unique_id(info.unique_id)
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_connection_schema(user_input or dict(entry.data)),
            errors=errors,
        )


class SnmpSwitchOptionsFlow(OptionsFlow):
    """Polling interval, ports and what is connected to them."""

    def __init__(self) -> None:
        """Initialize the flow."""
        self._info: SwitchInfo | None = None
        self._selected: list[str] = []
        self._interval = DEFAULT_SCAN_INTERVAL_SECONDS

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Examine the switch again and show interval and port selection."""
        entry: SnmpSwitchConfigEntry = self.config_entry
        if self._info is None:
            info, error = await _discover(self.hass, entry.data)
            if info is None:
                return self.async_abort(reason=error)
            self._info = info
        info = self._info
        if user_input is not None:
            self._interval = int(user_input[CONF_SCAN_INTERVAL_SECONDS])
            self._selected = list(user_input.get(CONF_SELECTED, []))
            return await self.async_step_labels()
        known = {str(port.if_index) for port in info.ports}
        previous = [index for index in dict(entry.options.get(CONF_PORTS, {})) if index in known]
        interval = entry.options.get(CONF_SCAN_INTERVAL_SECONDS, DEFAULT_SCAN_INTERVAL_SECONDS)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL_SECONDS, default=interval): INTERVAL_SELECTOR,
                    vol.Optional(CONF_SELECTED, default=previous): _ports_selector(info),
                }
            ),
            description_placeholders={"ports": str(len(info.ports))},
        )

    async def async_step_labels(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Name what is connected to each port."""
        if self._info is None:
            return await self.async_step_init()
        info = self._info
        schema = _labels_schema(info, self._selected, _current_labels(self.config_entry.options))
        if user_input is not None or schema is None:
            return self.async_create_entry(
                data=_options(info, self._selected, user_input or {}, self._interval)
            )
        return self.async_show_form(step_id="labels", data_schema=schema)
