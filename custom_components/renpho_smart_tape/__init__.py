"""Renpho smart tape measure (RF-BMF01) over Bluetooth."""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, STATE_NOT_HOME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .assignment import DEFAULT_TOLERANCE_CM, NAMES, Assigner
from .const import (
    CONF_BODY_PART,
    CONF_CIRCUMFERENCE_ONLY,
    CONF_PERSON,
    CONF_TOLERANCE,
    DEFAULT_BODY_PART,
    DOMAIN,
    OFF,
)
from .protocol import TapeEvent
from .tape import TapeConnection

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.SENSOR,
    Platform.SWITCH,
]
STORAGE_VERSION = 1

type RenphoSmartTapeConfigEntry = ConfigEntry[TapeConnection]


def _store(hass: HomeAssistant, entry: ConfigEntry) -> Store:
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")


def measurement_name(hass: HomeAssistant, tape: TapeConnection) -> str:
    """'Waist', or 'Waist (Alex)' when the default body part belongs to a person."""
    name = NAMES[tape.assigner.body_part]
    if tape.person and (state := hass.states.get(tape.person)) is not None:
        return f"{name} ({state.name})"
    return name


async def async_setup_entry(hass: HomeAssistant, entry: RenphoSmartTapeConfigEntry) -> bool:
    tape = TapeConnection(hass, entry.data[CONF_ADDRESS], entry.title)
    entry.runtime_data = tape
    part = entry.options.get(CONF_BODY_PART, DEFAULT_BODY_PART)
    if part != OFF:
        person = entry.options.get(CONF_PERSON) or None
        key = f"{person}/{part}" if person else part
        store = _store(hass, entry)
        saved = await store.async_load() or {}
        histories: dict[str, list[float]] = saved.get("history", {})
        tape.assigner = Assigner(
            part,
            entry.options.get(CONF_TOLERANCE, DEFAULT_TOLERANCE_CM),
            entry.options.get(CONF_CIRCUMFERENCE_ONLY, False),
            histories.get(key, []),
        )
        tape.person = person
        if person:
            tape.person_away = lambda: (
                (state := hass.states.get(person)) is not None and state.state == STATE_NOT_HOME
            )

        @callback
        def save() -> None:
            # Every person and body part keeps its own history: switching back loses nothing.
            histories[key] = tape.assigner.history
            store.async_delay_save(lambda: {"history": histories}, 1)

        tape.on_history_change = save
        entry.async_on_unload(tape.add_event_listener(lambda event: _notify(hass, entry, tape, event)))
    # Platforms first: the switch restores "keep connected" before the first connect.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    tape.start()
    return True


@callback
def _notify(hass: HomeAssistant, entry: ConfigEntry, tape: TapeConnection, event: TapeEvent) -> None:
    """Say so when a saved length was not filed under the default body part."""
    notification_id = f"{DOMAIN}_{entry.entry_id}_unassigned"
    if event.type != "measured":
        return
    if event.data["body_part"] is not None:
        persistent_notification.async_dismiss(hass, notification_id)
        return
    assigner = tape.assigner
    name = measurement_name(hass, tape)
    low, high = assigner.usual_range()
    if tape.person_away():
        reason = f"{hass.states.get(tape.person).name} is away"
    elif assigner.circumference_only and event.data["mode"] != "circumference":
        reason = "it was taken in length mode, not circumference mode"
    else:
        reason = f"expected between {low:g} and {high:g} cm"
    persistent_notification.async_create(
        hass,
        f"{event.data['cm']:g} cm was not saved as {name}: {reason}. "
        f"To keep it anyway, press **Save last measurement as {name}** on the {entry.title} device.",
        title=entry.title,
        notification_id=notification_id,
    )


async def async_unload_entry(hass: HomeAssistant, entry: RenphoSmartTapeConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await _store(hass, entry).async_remove()
