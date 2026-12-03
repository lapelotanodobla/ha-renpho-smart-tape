# Renpho smart tape RF-BMF01: BLE protocol

**Confirmed 2026-12-03 on our tape** with `tools/probe.py` from a Mac. Captures:
`dump-1720.log` (sliding, cm ↔ inch display), `dump-1724.log` (save presses), `dump-1740.log`
(length ↔ circumference mode) and `dump-1744.log` (zeroing), all in `tests/fixtures/`. It matches a December 2023 Home Assistant community post ("Connect a Body Tape
Measure to Homeassistant using ESPHome"), whose tape advertised as `ES_TAPE`.

## Advertising
- Name **`ES-Tape`** (sent in the scan response; the forum's tape: `ES_TAPE`).
- Manufacturer id **`0x1A10`** (Renpho, as on the food and bathroom scales), data
  `00 08 00 0a 78 66 a5 66 78 4c 01 03`. `00 08` tells it apart from the food scale (`00 0d`) and
  bathroom scales (`00 04`); the six bytes after `00 0a` look like the MAC, reversed.
- **The length is not in the broadcast:** it needs a GATT connection. macOS let two programs share
  one connection; Home Assistant should treat it as one connection at a time.

## GATT
| service | char | props | use |
|---|---|---|---|
| `0783B03E-8535-B5A0-7140-A304D2495CB7` | `…5CB8` | notify | **all tape data** |
| same | `…5CBA` | write without response | unused (nothing sent to it yet) |

That is the whole GATT table: **no battery (`180F`) and no device information (`180A`)**, and the
display shows no battery either. **No handshake:** subscribe and frames arrive.

## Frames: 20 bytes of ASCII, one per notification, ~10 per second

```
*03880;00000;0000PM\n    live, 38.8 cm, display in cm
*03880;00000;0000SM\n    save pressed at 38.8 cm
*03190;00000;0000PI\n    live, 31.9 cm, display in inches
*03000;00000;0001PM\n    live, 30.0 cm in circumference mode (27.8 cm of tape + 22 mm pin)
```

| bytes | example | meaning |
|---|---|---|
| 0 | `*` | start |
| 1–5 | `03880` | **length in 0.1 mm** as the display shows it, always metric (38.8 cm). Switching the display unit keeps the same number; circumference mode adds 22 mm; zeroing restarts from 0 |
| 6, 12 | `;` | separators |
| 7–11, 13–15 | `00000`, `000` | unknown, zero in every frame so far |
| 16 | `0` / `1` | **mode**: `0` length, `1` circumference |
| 17 | `P` / `S` | `P` live; `S` **save pressed**: a burst of about 4 identical `S` frames per press, with `P` frames in between presses |
| 18 | `M` / `I` | display unit: `M` cm, `I` inches |
| 19 | `\n` | end |

While the tape reads 0 it also sends **all-zero 20-byte filler frames** between the `*00000` ones.

## Buttons (manual, checked against the captures)
| button | short press | long press |
|---|---|---|
| ✓ save | **burst of `S` frames** at the current length (17:24) | **zero**: the length jumps straight to 0, then a burst of `S` frames **at 0**; later lengths count from that point and never go below 0 (17:40, 17:44) |
| ⏻ power | on | off |
| M | display cm ↔ inches: last byte `M` ↔ `I`, same number (17:20) | **length ↔ circumference**: byte 16 `0` ↔ `1`, and the length gains or loses **22 mm** (manual: 2.1 cm / 0.84 in), e.g. 27.8 ↔ 30.0 cm (17:40) |

So a burst of `S` at 0 is a zeroing. A short press with the tape fully retracted would look the same.

## Still open
- Whether anything is sent before the tape switches off, and how long the zero point lasts.
- Meaning of the remaining zero fields and of the write characteristic (could Home Assistant zero
  the tape or switch modes? the Renpho app would have to show the commands).
