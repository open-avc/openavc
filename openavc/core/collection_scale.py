"""How far a slider goes, and how far the command it sends to does."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from openavc.core.collection_there import Setting

#: The travel of one that says none of its own, and of a level meter.
_USUAL, _METER = (0, 100), (-60, 0)


class Scale(NamedTuple):
    low: float
    high: float

    def __str__(self) -> str:
        return f"{self.low:g} to {self.high:g}"

    def holds(self, other: Scale) -> bool:
        return self.low <= other.low and other.high <= self.high


def scale_of(setting: Setting) -> Scale | None:
    """How far a setting goes, None where its driver does not say at both ends."""
    return None if setting.low is None or setting.high is None else Scale(setting.low, setting.high)


def scale_sent(control: Mapping[str, Any]) -> Scale | None:
    """How far what a slider or a fader sends goes, None for any other control.
    An end of what it sends that is left out is that end of its own travel."""
    if control.get("type") not in ("slider", "fader"):
        return None
    shown = sorted(_or(control.get(name), usual) for name, usual in zip(("min", "max"), _USUAL))
    low, high = sorted(_or(control.get(name), end) for name, end in zip(("output_min", "output_max"), shown))
    return Scale(low, high)


def scale_shown(control: Mapping[str, Any]) -> Scale | None:
    """How far what a control shows goes, None for one that shows no level."""
    if control.get("type") not in ("gauge", "level_meter", "slider", "fader"):
        return None
    ends = _METER if control["type"] == "level_meter" else _USUAL
    low, high = sorted(_or(control.get(name), usual) for name, usual in zip(("min", "max"), ends))
    return Scale(low, high)


def is_other_level(was: Scale, now: Scale) -> bool:
    """Whether a number means another level on the one than on the other. One
    of so many things, from 1 up, is no level."""
    return was != now and min(was.low, now.low) <= 0


def _or(value: Any, other: float) -> float:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else other
