"""Protocol tests: our RF-BMF01 (advertises "ES-Tape", capture 2026-12-03) and the two frames
posted on the HA community forum (2023-12-30, an "ES_TAPE" that also sent OK frames)."""

import importlib.util
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).parent
_spec = importlib.util.spec_from_file_location(
    "protocol", ROOT.parent / "custom_components/renpho_smart_tape/protocol.py"
)
protocol = importlib.util.module_from_spec(_spec)
sys.modules["protocol"] = protocol  # dataclasses (Python <= 3.13) look the module up
_spec.loader.exec_module(protocol)

ZERO_LIVE = bytes.fromhex("2A30303030303B30303030303B30303030504D0A")  # *00000;00000;0000PM
SENT_6_5_CM = bytes.fromhex("2A30303635303B30303030303B30303030534D0A")  # *00650;00000;0000SM


FRAME_RE = re.compile(r"^\d\d:\d\d:\d\d 5cb8 ((?:[0-9a-f]{2} ?)+)$")


def frame(text: str) -> bytes:
    return text.encode() + b"\n"


def captured(name):
    """Every notification in a probe.py dump, in order."""
    out = []
    for line in (ROOT / "fixtures" / name).read_text().splitlines():
        if m := FRAME_RE.match(line.strip()):
            out.append(bytes.fromhex(m.group(1)))
    return out


def test_every_captured_frame_parses_except_the_zero_filler():
    frames = captured("dump-1720.log")
    assert len(frames) == 353
    filler = [f for f in frames if f == bytes(20)]
    assert len(filler) == 82
    readings = [protocol.parse(f) for f in frames if f != bytes(20)]
    assert all(readings)
    assert all(protocol.parse(f) is None for f in filler)
    assert {r.display_unit for r in readings} == {"cm", "in"}
    assert max(r.mm for r in readings) == 330.0


def test_switching_the_display_unit_keeps_the_metric_value():
    # 17:20:40-43 and 17:20:48-50 in the capture: the unit button flips I <-> M at a constant length.
    frames = [protocol.parse(f) for f in captured("dump-1720.log") if f != bytes(20)]
    flips = [(a, b) for a, b in zip(frames, frames[1:]) if a.display_unit != b.display_unit]
    assert [(a.mm, a.display_unit, b.mm, b.display_unit) for a, b in flips] == [
        (319.0, "in", 319.0, "cm"),
        (209.0, "cm", 209.0, "in"),
    ]


def test_forum_captures_parse():
    assert protocol.parse(ZERO_LIVE) == protocol.Reading(0.0, False, "cm")
    assert protocol.parse(SENT_6_5_CM) == protocol.Reading(65.0, True, "cm")
    assert protocol.parse(frame("*02010;00000;0000PI")) == protocol.Reading(201.0, False, "in")
    assert frame("*00650;00000;0000SM") == SENT_6_5_CM


def test_full_tape_and_tenths():
    assert protocol.parse(frame("*11510;00000;0000SM")) == protocol.Reading(1151.0, True)
    assert protocol.parse(frame("*15005;00000;0000PM")) == protocol.Reading(1500.5, False)


def test_rejects_malformed_and_unknown_frames():
    assert protocol.parse(SENT_6_5_CM[:-1]) is None  # short
    assert protocol.parse(b"#" + SENT_6_5_CM[1:]) is None  # header
    assert protocol.parse(SENT_6_5_CM[:-1] + b"\r") is None  # terminator
    assert protocol.parse(frame("*0065A;00000;0000SM")) is None  # not a number
    assert protocol.parse(frame("*00650,00000;0000SM")) is None  # separator
    assert protocol.parse(frame("*00650;00000;0000XM")) is None  # unknown kind
    assert protocol.parse(frame("*00650;00000;0000SX")) is None  # unknown display unit
    assert protocol.parse(frame("*00650;00000;0002SM")) is None  # unknown mode
    assert protocol.parse(bytes(20)) is None  # filler


def feed_all(state, frames):
    events = []
    for f in frames:
        if (reading := protocol.parse(f)) is not None:
            events += state.feed(reading)
    return events


def test_live_updates_never_fire_and_sent_does():
    state = protocol.TapeState()
    assert state.feed(protocol.parse(ZERO_LIVE)) == []
    assert state.live_mm == 0.0 and state.measured_mm is None
    assert state.feed(protocol.parse(SENT_6_5_CM)) == [
        protocol.TapeEvent("measured", {"cm": 6.5, "mode": "length"})
    ]
    assert state.measured_mm == 65.0


def test_one_measurement_per_ok_press_in_the_capture():
    # 17:24 capture: OK once at 38.8 cm, then pressed repeatedly at 21.1 cm. Each press sends a
    # burst of 4 'S' frames (32 in all; one burst of 8 has only filler between two presses).
    frames = captured("dump-1724.log")
    assert sum(1 for f in frames if (r := protocol.parse(f)) and r.sent) == 32
    events = feed_all(protocol.TapeState(), frames)
    assert [e.data["cm"] for e in events] == [38.8] + [21.1] * 6
    assert {e.type for e in events} == {"measured"}


def test_no_ok_press_means_no_measurement():
    assert feed_all(protocol.TapeState(), captured("dump-1720.log")) == []


def test_a_burst_counts_once_and_the_next_press_counts_again():
    state = protocol.TapeState()
    sent, live = protocol.parse(SENT_6_5_CM), protocol.parse(frame("*00650;00000;0000PM"))
    assert len(state.feed(sent)) == 1
    assert state.feed(sent) == [] and state.feed(sent) == []  # rest of the burst
    assert state.feed(live) == []
    assert len(state.feed(sent)) == 1  # same length, new press


def test_disconnect_keeps_the_last_measurement_only():
    state = protocol.TapeState()
    sent = protocol.parse(SENT_6_5_CM)
    state.feed(sent)
    state.disconnected()
    assert state.live_mm is None and state.measured_mm == 65.0
    assert len(state.feed(sent)) == 1  # a new connection starts fresh


def test_circumference_mode_flag_and_its_22_mm_pin_offset():
    # 17:40 capture: long presses of M at a constant 27.8 cm (length) / 30.0 cm (circumference).
    readings = [r for f in captured("dump-1740.log") if (r := protocol.parse(f))]
    assert {r.mode for r in readings} == {"length", "circumference"}
    flips = [(a.mode, a.mm, b.mode, b.mm) for a, b in zip(readings, readings[1:]) if a.mode != b.mode]
    assert flips[-3:] == [
        ("circumference", 300.0, "length", 278.0),
        ("length", 278.0, "circumference", 300.0),
        ("circumference", 300.0, "length", 278.0),
    ]
    assert protocol.parse(frame("*03000;00000;0001PM")).mode == "circumference"


def test_long_press_of_save_is_a_tare_not_a_measurement():
    # 17:44 capture: 29.9 cm, long press of save -> reads 0 and sends a save burst at 0,
    # then 9.7 cm more reads 9.7 (measured from the new zero), no short press.
    for name in ("dump-1744.log", "dump-1740.log"):
        state = protocol.TapeState()
        assert feed_all(state, captured(name)) == [protocol.TapeEvent("tare")], name
        assert state.measured_mm is None
    readings = [r for f in captured("dump-1744.log") if (r := protocol.parse(f))]
    assert max(r.mm for r in readings[readings.index(next(r for r in readings if r.sent)):]) == 98.0


def test_measured_event_carries_the_mode():
    state = protocol.TapeState()
    assert state.feed(protocol.parse(frame("*03000;00000;0001SM"))) == [
        protocol.TapeEvent("measured", {"cm": 30.0, "mode": "circumference"})
    ]
    assert state.mode == "circumference"


def test_state_follows_the_display_unit():
    # 17:20 capture: short presses of M flip the display at 31.9 cm and 20.9 cm.
    state = protocol.TapeState()
    seen = []
    for f in captured("dump-1720.log"):
        if (r := protocol.parse(f)) is not None:
            state.feed(r)
            if not seen or seen[-1] != state.display_unit:
                seen.append(state.display_unit)
    assert seen == ["in", "cm", "in"]
