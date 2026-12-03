"""Tape activity: a length saved with the save button, or the tape zeroed."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RenphoSmartTapeConfigEntry
from .entity import TapeEntity
from .protocol import TapeEvent


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RenphoSmartTapeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([TapeActivityEvent(entry.runtime_data)])


class TapeActivityEvent(TapeEntity, EventEntity):
    """measured {cm, mode}: once per short press of save, also when the same length is saved twice.
    tare: a long press of save zeroed the tape; later lengths are measured from that point.
    """

    _attr_event_types = ["measured", "tare"]
    _needs_connection = False

    def __init__(self, tape) -> None:
        super().__init__(tape, "activity")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.tape.add_event_listener(self._on_event))

    @callback
    def _handle_update(self) -> None:
        """Readings changing is not an event; only decoded TapeEvents are."""

    @callback
    def _on_event(self, event: TapeEvent) -> None:
        self._trigger_event(event.type, event.data)
        self.async_write_ha_state()
