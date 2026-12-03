"""Base entity for the Renpho smart tape."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, MANUFACTURER, MODEL
from .tape import TapeConnection


class TapeEntity(Entity):
    """Pushes state whenever the connection manager reports a change."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _needs_connection = True  # unavailable while the tape is off / not connected

    def __init__(self, tape: TapeConnection, key: str) -> None:
        self.tape = tape
        self._attr_translation_key = key
        self._attr_unique_id = f"{tape.address}_{key}"
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, tape.address)},
            identifiers={(DOMAIN, tape.address)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            name=tape.name,
        )

    @property
    def available(self) -> bool:
        return self.tape.connected or not self._needs_connection

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.tape.add_listener(self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
