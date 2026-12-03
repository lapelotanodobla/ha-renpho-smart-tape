"""File the last saved length under the default body part although it did not look like it."""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RenphoSmartTapeConfigEntry, measurement_name
from .const import DOMAIN
from .entity import TapeEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RenphoSmartTapeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    tape = entry.runtime_data
    if tape.assigner is not None:
        async_add_entities([AssignLastButton(tape, measurement_name(hass, tape), entry.entry_id)])


class AssignLastButton(TapeEntity, ButtonEntity):
    """Available while the last saved length was not filed under the default body part."""

    _needs_connection = False

    def __init__(self, tape, name: str, entry_id: str) -> None:
        super().__init__(tape, "assign_last")
        self._attr_unique_id = f"{tape.address}_{tape.person or 'default'}_{tape.assigner.body_part}_assign_last"
        self._attr_translation_placeholders = {"measurement": name}
        self._notification_id = f"{DOMAIN}_{entry_id}_unassigned"

    @property
    def available(self) -> bool:
        return self.tape.state.measured_mm is not None and not self.tape.last_assigned

    async def async_press(self) -> None:
        self.tape.assign_last()
        persistent_notification.async_dismiss(self.hass, self._notification_id)
