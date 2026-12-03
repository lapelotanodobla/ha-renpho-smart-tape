"""Renpho RF-BMF01 smart tape protocol (pure Python, no Home Assistant imports).

One 20-byte ASCII line per notification on characteristic ...5CB8:
    * LLLLL ; 00000 ; 000C K U \\n
    L = length in tenths of a millimetre as the display shows it, whatever the display unit
    C = mode: '0' length, '1' circumference (the tape then adds 22 mm for the locking pin)
    K = 'P' (live) or 'S' (save pressed: a burst of ~4 identical frames per press;
        a long press zeroes the tape and sends the burst at 0)
    U = display unit: 'M' (cm) or 'I' (inches)
The tape also sends all-zero 20-byte filler frames while it reads 0.

See PROTOCOL.md in the repository for the evidence behind each field.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SERVICE_UUID = "0783b03e-8535-b5a0-7140-a304d2495cb7"
NOTIFY_UUID = "0783b03e-8535-b5a0-7140-a304d2495cb8"

FRAME_LEN = 20
LIVE = "P"
SENT = "S"
DISPLAY_UNITS = {"M": "cm", "I": "in"}
MODES = {"0": "length", "1": "circumference"}


@dataclass(frozen=True)
class Reading:
    mm: float  # 0.1 mm resolution on the wire, in every display unit
    sent: bool  # True when the OK button sent it, False while the tape is sliding
    display_unit: str = "cm"  # what the tape's screen shows: "cm" or "in"
    mode: str = "length"  # "length" or "circumference" (value already includes the pin offset)


def parse(data: bytes) -> Reading | None:
    """Return the reading, or None for filler frames and anything else we do not understand."""
    if (
        len(data) != FRAME_LEN
        or data[0:1] != b"*"
        or data[19:20] != b"\n"
        or data[6:7] != b";"
        or data[12:13] != b";"
        or not data[1:6].isdigit()
    ):
        return None
    mode, kind, unit = chr(data[16]), chr(data[17]), chr(data[18])
    if kind not in (LIVE, SENT) or unit not in DISPLAY_UNITS or mode not in MODES:
        return None
    return Reading(int(data[1:6]) / 10, kind == SENT, DISPLAY_UNITS[unit], MODES[mode])


@dataclass(frozen=True)
class TapeEvent:
    """Something worth telling the user about (becomes an HA event)."""

    type: str  # "measured" | "tare"
    data: dict = field(default_factory=dict)


@dataclass
class TapeState:
    """Current readings, updated frame by frame. feed() returns the events a reading causes."""

    live_mm: float | None = None
    measured_mm: float | None = None
    mode: str | None = None
    display_unit: str | None = None
    _in_burst: bool = False

    def feed(self, reading: Reading) -> list[TapeEvent]:
        self.live_mm = reading.mm
        self.mode = reading.mode
        self.display_unit = reading.display_unit
        # One press sends ~4 'S' frames in a row; live frames come in between presses.
        first, self._in_burst = reading.sent and not self._in_burst, reading.sent
        if not first:
            return []
        if reading.mm == 0:
            # A long press zeroes the reading and sends it. (A save with the tape retracted looks
            # the same, and a 0 cm measurement means nothing anyway.)
            return [TapeEvent("tare")]
        self.measured_mm = reading.mm
        return [TapeEvent("measured", {"cm": round(reading.mm / 10, 2), "mode": reading.mode})]

    def disconnected(self) -> None:
        self.live_mm = None
        self._in_burst = False
