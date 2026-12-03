# Renpho Smart Tape for Home Assistant

Local Bluetooth integration for the **Renpho RF-BMF01 smart body tape measure** (advertises as
`ES-Tape`). No cloud, no Renpho app. Home Assistant connects to the tape through your Bluetooth
adapter or ESPHome Bluetooth proxies whenever it is switched on.

Built the same way as [ha-renpho-food-scale](https://github.com/lapelotanodobla/ha-renpho-food-scale).
The protocol was confirmed on the tape itself, see [PROTOCOL.md](PROTOCOL.md).

## Entities

| Entity | What it is |
|---|---|
| `sensor.…_length` | Live length in cm while you slide the tape (up to 4 updates/s). Unavailable while the tape is off. |
| `sensor.…_last_measurement` | Length when you last pressed save, in cm. Kept while the tape is off. |
| `sensor.…_mode` | `length` or `circumference` (long press of M). In circumference mode the tape adds 22 mm for the locking pin, so lengths already include it. Kept while the tape is off. |
| `sensor.…_display_unit` | `cm` or `in`: what the tape's screen shows (short press of M). Lengths in Home Assistant stay in cm. Kept while the tape is off. |
| `event.…_activity` | `measured` (`cm`, `mode`), once per short press of save · `tare` when a long press of save zeroes the tape |
| `switch.…_keep_connected` | Turn off to release the tape so a phone or the Renpho app can connect (one connection at a time) |
| `binary_sensor.…_connected` | Diagnostic |

The tape does not say what you measured. To log waist, hips, arm… separately, pick the body part
in an `input_select` and use an automation on `event.…_activity` to copy `cm` into the matching
`input_number`.

## Install

HACS → three dots → Custom repositories → `https://github.com/lapelotanodobla/ha-renpho-smart-tape`,
category Integration → download → restart Home Assistant. Switch the tape on: it is discovered
automatically (Settings → Devices & services).

Requirements: Home Assistant 2026.1+, and a Bluetooth adapter or an ESPHome Bluetooth proxy with
active connections within range of the tape. Passive proxies discover it too (by Renpho
manufacturer data); the connection itself needs an adapter or proxy that can connect.

## Notes

- Lengths are always reported in cm: the tape sends metric whatever its display shows.
- After a long press of save (zero), lengths count from that point. A short press of save with the
  tape fully retracted looks the same to Home Assistant and is reported as `tare`.
- The tape reports no battery level, so there is no battery sensor.
- Debug logging (`custom_components.renpho_smart_tape: debug`) prints the tape's GATT services on
  the first connection and any frame the integration does not recognise.
- `tools/probe.py` scans for and dumps the tape from a computer, to grow PROTOCOL.md.
