"""Config flow: Bluetooth discovery, or pick a nearby tape."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback
from homeassistant.helpers import selector

from .assignment import DEFAULT_TOLERANCE_CM, NAMES
from .const import (
    CONF_BODY_PART,
    CONF_CIRCUMFERENCE_ONLY,
    CONF_PERSON,
    CONF_TOLERANCE,
    DEFAULT_BODY_PART,
    DOMAIN,
    LOCAL_NAMES,
    OFF,
)

MANUFACTURER_ID = 0x1A10  # Renpho, shared with its scales (food scale 00 0d, bathroom 00 04)
DATA_PREFIX = b"\x00\x08"


def _is_tape(info: BluetoothServiceInfoBleak) -> bool:
    """By name (active scan) or by manufacturer data (also seen by passive proxies)."""
    data = info.manufacturer_data.get(MANUFACTURER_ID, b"")
    return (info.name or "").lower().startswith(LOCAL_NAMES) or data.startswith(DATA_PREFIX)


class RenphoSmartTapeConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return RenphoSmartTapeOptionsFlow()

    def __init__(self) -> None:
        self._discovery: BluetoothServiceInfoBleak | None = None
        self._found: dict[str, str] = {}

    def _title(self, info: BluetoothServiceInfoBleak) -> str:
        return f"Renpho smart tape {info.address[-5:]}"

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._discovery = discovery_info
        self.context["title_placeholders"] = {"name": self._title(discovery_info)}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        assert self._discovery is not None
        title = self._title(self._discovery)
        if user_input is not None:
            return self.async_create_entry(
                title=title, data={CONF_ADDRESS: self._discovery.address}
            )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm", description_placeholders={"name": title}
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=self._found[address], data={CONF_ADDRESS: address}
            )
        current = self._async_current_ids(include_ignore=False)
        for info in async_discovered_service_info(self.hass, connectable=True):
            if _is_tape(info) and info.address not in current:
                self._found[info.address] = self._title(info)
        if not self._found:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(self._found)}),
        )


class RenphoSmartTapeOptionsFlow(OptionsFlowWithReload):
    """Default body part (and person) that saved lengths go to unless they do not fit."""

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        options = self.config_entry.options
        person = options.get(CONF_PERSON)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(
                    CONF_BODY_PART, default=options.get(CONF_BODY_PART, DEFAULT_BODY_PART)
                ): vol.In({OFF: "Off", **NAMES}),
                vol.Optional(
                    CONF_PERSON, **({"description": {"suggested_value": person}} if person else {})
                ): selector.EntitySelector(selector.EntitySelectorConfig(domain="person")),
                vol.Required(
                    CONF_TOLERANCE, default=options.get(CONF_TOLERANCE, DEFAULT_TOLERANCE_CM)
                ): selector.NumberSelector(selector.NumberSelectorConfig(
                    min=1, max=20, step=0.5, unit_of_measurement="cm",
                    mode=selector.NumberSelectorMode.BOX,
                )),
                vol.Required(
                    CONF_CIRCUMFERENCE_ONLY, default=options.get(CONF_CIRCUMFERENCE_ONLY, False)
                ): bool,
            }),
        )
