"""Length and mode sensors."""

from __future__ import annotations

from time import monotonic

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfLength
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later

from . import RenphoSmartTapeConfigEntry, measurement_name
from .entity import TapeEntity
from .protocol import DISPLAY_UNITS, MODES

LIVE_MIN_INTERVAL = 0.25  # sliding the tape can stream readings; 4/s is plenty and spares the recorder


def _cm(mm: float | None) -> float | None:
    return None if mm is None else round(mm / 10, 2)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RenphoSmartTapeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    tape = entry.runtime_data
    entities = [LiveLengthSensor(tape), LastMeasurementSensor(tape), ModeSensor(tape), DisplayUnitSensor(tape)]
    if tape.assigner is not None:
        entities.append(DefaultMeasurementSensor(tape, measurement_name(hass, tape)))
    async_add_entities(entities)


class LiveLengthSensor(TapeEntity, SensorEntity):
    """What the display shows right now, in cm."""

    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.CENTIMETERS
    _attr_suggested_display_precision = 1

    def __init__(self, tape) -> None:
        super().__init__(tape, "length")
        self._last_write = 0.0
        self._pending: CALLBACK_TYPE | None = None

    @property
    def native_value(self) -> float | None:
        return _cm(self.tape.state.live_mm)

    @callback
    def _handle_update(self) -> None:
        if self._pending:
            return  # a write is already scheduled and will pick up the latest value
        wait = self._last_write + LIVE_MIN_INTERVAL - monotonic()
        if wait <= 0 or not self.tape.connected:
            self._write_now()
        else:
            self._pending = async_call_later(self.hass, wait, self._write_later)

    @callback
    def _write_later(self, _now) -> None:
        self._pending = None
        self._write_now()

    @callback
    def _write_now(self) -> None:
        self._last_write = monotonic()
        self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        if self._pending:
            self._pending()
            self._pending = None


class LastMeasurementSensor(TapeEntity, RestoreSensor):
    """Last length sent with the OK button. Kept while the tape is off."""

    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.CENTIMETERS
    _attr_suggested_display_precision = 1
    _needs_connection = False

    def __init__(self, tape) -> None:
        super().__init__(tape, "last_measurement")
        self._restored: float | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) is not None:
            self._restored = last.native_value

    @property
    def native_value(self) -> float | None:
        measured = _cm(self.tape.state.measured_mm)
        return measured if measured is not None else self._restored


class _TapeSettingSensor(TapeEntity, RestoreSensor):
    """A setting the tape reports in every frame. Kept while the tape is off."""

    _attr_device_class = SensorDeviceClass.ENUM
    _needs_connection = False
    _state_attr: str

    def __init__(self, tape) -> None:
        super().__init__(tape, self._state_attr)
        self._restored: str | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_sensor_data()) is not None:
            self._restored = last.native_value

    @property
    def native_value(self) -> str | None:
        return getattr(self.tape.state, self._state_attr) or self._restored


class ModeSensor(_TapeSettingSensor):
    """Length or circumference (long press of M). In circumference mode the tape adds 22 mm."""

    _attr_options = list(MODES.values())
    _state_attr = "mode"


class DisplayUnitSensor(_TapeSettingSensor):
    """What the tape's screen shows (short press of M). Lengths in HA are always cm."""

    _attr_options = list(DISPLAY_UNITS.values())
    _state_attr = "display_unit"


class DefaultMeasurementSensor(TapeEntity, SensorEntity):
    """Saved lengths that fit the default body part (and person): its history over time."""

    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.CENTIMETERS
    _attr_suggested_display_precision = 1
    _attr_state_class = SensorStateClass.MEASUREMENT
    _needs_connection = False

    def __init__(self, tape, name: str) -> None:
        super().__init__(tape, "default_measurement")
        # One entity (and statistics) per person and body part.
        self._attr_unique_id = f"{tape.address}_{tape.person or 'default'}_{tape.assigner.body_part}"
        self._attr_translation_placeholders = {"measurement": name}
        self._attr_extra_state_attributes = {"body_part": tape.assigner.body_part, "person": tape.person}

    @property
    def native_value(self) -> float | None:
        return self.tape.assigner.latest
