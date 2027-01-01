"""How far a slider goes, and how far the command it sends to does."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from openavc.core.collection.there import Setting
from openavc.drivers.param_labels import readable_key
from openavc.drivers.usable_number import usable_number

#: The travel of one that says none of its own, and of a level meter.
_USUAL, _METER = (0, 100), (-60, 0)
#: What a number is called that says which one it is, and not how much of something.
_WHICH = frozenset({
    "number", "num", "no", "index", "id", "preset", "scene", "snapshot", "memory", "slot", "position", "look", "cue", "macro",
    "input", "output", "source", "channel", "page", "layout",
})


class Scale(NamedTuple):
    low: float
    high: float

    def __str__(self) -> str:
        return f"{self.low:g} to {self.high:g}"

    def holds(self, other: Scale) -> bool:
        return self.low <= other.low and other.high <= self.high

    def goes_past(self, other: Scale) -> bool:
        return self != other and self.holds(other)

    def has(self, value: Any, otherwise: bool = True) -> bool:
        """Whether a number is on it, ``otherwise`` for what is no number."""
        number = usable_number(value)
        return otherwise if number is None else self.low <= number <= self.high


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


def is_other_level(was: Setting, now: Setting) -> bool:
    """Whether a number means another level on the one than on the other, where
    both say how far they go. One of so many things is no level."""
    before, after = scale_of(was), scale_of(now)
    if before is None or after is None or before == after:
        return False
    return min(before.low, after.low) <= 0 and not (is_which_one(was) or is_which_one(now))


def is_which_one(setting: Setting) -> bool:
    """Whether a number says which of so many things it is, by the last word
    of what it is called: ``Preset Number`` is, ``Output Level`` is not."""
    return any(words and words[-1] in _WHICH for words in (readable_key(name).casefold().split() for name in (setting.id, setting.label)))


def _or(value: Any, other: float) -> float:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else other
