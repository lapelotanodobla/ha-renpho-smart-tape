"""Whether Home Assistant currently holds the tape's Bluetooth connection."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RenphoSmartTapeConfigEntry
from .entity import TapeEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RenphoSmartTapeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([ConnectedSensor(entry.runtime_data)])


class ConnectedSensor(TapeEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _needs_connection = False

    def __init__(self, tape) -> None:
        super().__init__(tape, "connected")

    @property
    def is_on(self) -> bool:
        return self.tape.connected
