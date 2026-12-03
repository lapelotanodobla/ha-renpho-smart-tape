"""Renpho smart tape measure (RF-BMF01) over Bluetooth."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant

from .tape import TapeConnection

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.EVENT,
    Platform.SENSOR,
    Platform.SWITCH,
]

type RenphoSmartTapeConfigEntry = ConfigEntry[TapeConnection]


async def async_setup_entry(hass: HomeAssistant, entry: RenphoSmartTapeConfigEntry) -> bool:
    tape = TapeConnection(hass, entry.data[CONF_ADDRESS], entry.title)
    entry.runtime_data = tape
    # Platforms first: the switch restores "keep connected" before the first connect.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    tape.start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RenphoSmartTapeConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.stop()
    return unloaded
