"""Default body part: file each saved length under one body part unless it does not look like it.

Pure Python, no Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

# Plausible adult circumferences in cm, used until a body part has some history.
BODY_PARTS: dict[str, tuple[float, float]] = {
    "neck": (25, 60),
    "chest": (60, 160),
    "waist": (50, 150),
    "hips": (60, 160),
    "arm": (15, 60),
    "thigh": (30, 90),
    "calf": (20, 60),
}
NAMES = {part: part.capitalize() for part in BODY_PARTS}
HISTORY_LEN = 5  # recent values the check compares against
MIN_HISTORY = 3  # below this, only the plausible range applies
DEFAULT_TOLERANCE_CM = 5.0


@dataclass
class Assigner:
    """Decides whether a saved length belongs to ``body_part``, and remembers the ones that do."""

    body_part: str
    tolerance_cm: float = DEFAULT_TOLERANCE_CM
    circumference_only: bool = False
    history: list[float] = field(default_factory=list)  # cm, oldest first

    @property
    def latest(self) -> float | None:
        return self.history[-1] if self.history else None

    def usual_range(self) -> tuple[float, float]:
        """What fits right now, in cm."""
        if len(self.history) < MIN_HISTORY:
            return BODY_PARTS[self.body_part]
        middle = median(self.history)
        return middle - self.tolerance_cm, middle + self.tolerance_cm

    def fits(self, cm: float, mode: str) -> bool:
        if self.circumference_only and mode != "circumference":
            return False
        low, high = self.usual_range()
        return low <= cm <= high

    def record(self, cm: float) -> None:
        self.history = [*self.history, cm][-HISTORY_LEN:]
