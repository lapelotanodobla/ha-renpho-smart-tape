"""The default-body-part check (pure Python)."""

import importlib.util
import pathlib
import sys

_spec = importlib.util.spec_from_file_location(
    "assignment", pathlib.Path(__file__).parent.parent / "custom_components/renpho_smart_tape/assignment.py"
)
assignment = importlib.util.module_from_spec(_spec)
sys.modules["assignment"] = assignment
_spec.loader.exec_module(assignment)


def test_without_history_only_the_plausible_range_applies():
    a = assignment.Assigner("waist")
    assert a.usual_range() == (50, 150)
    assert a.fits(85.0, "length")
    assert not a.fits(6.5, "length")  # a quick test pull
    assert not a.fits(170.0, "length")


def test_with_history_it_must_be_close_to_the_recent_median():
    a = assignment.Assigner("waist")
    for cm in (85.0, 86.0, 84.5):
        a.record(cm)
    assert a.usual_range() == (80.0, 90.0)
    assert a.fits(87.3, "circumference")
    assert not a.fits(62.1, "circumference")  # someone else, or another body part
    assert not a.fits(95.0, "circumference")


def test_history_keeps_the_last_five_and_follows_slow_change():
    a = assignment.Assigner("waist", tolerance_cm=3)
    for cm in (90, 89, 88, 87, 86, 85, 84):
        assert a.fits(cm, "length")
        a.record(cm)
    assert a.history == [88, 87, 86, 85, 84] and a.latest == 84
    assert a.usual_range() == (83, 89)


def test_circumference_only_rejects_length_mode():
    a = assignment.Assigner("waist", circumference_only=True)
    assert not a.fits(85.0, "length")
    assert a.fits(85.0, "circumference")


def test_every_body_part_has_a_range_and_a_name():
    assert set(assignment.BODY_PARTS) == set(assignment.NAMES)
    assert all(low < high for low, high in assignment.BODY_PARTS.values())
