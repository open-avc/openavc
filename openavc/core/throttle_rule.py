"""THE rule for a throttle's values: a trigger's, and a macro's own.

A trigger and a macro each carry an ``overlap`` (what a start does while the
macro is already running) and times in seconds (a trigger's delay, debounce
and cooldown; a macro's cooldown). Their words and their floor are declared on
the models (``project_loader.TriggerConfig`` and ``MacroConfig``: ``OneOf``
and ``SECONDS_MIN``) and read from there, so one sentence refuses each wrong
value wherever it is written: the macro lint on a trigger's row
(``macro_validation``), and the AI assistant's macro doors, which write a
macro's own pair (``macro_settings_refusal``). A time in seconds is also how a
step's delay, timeout and cooldown are checked (``is_seconds``).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from openavc.core.project_loader import SECONDS_MIN, MacroConfig, TriggerConfig, choice_rule


def is_seconds(value: Any) -> bool:
    """A number of seconds: a number, never a boolean, finite, ``SECONDS_MIN`` or more."""
    return (
        isinstance(value, int | float) and not isinstance(value, bool)
        and math.isfinite(value) and value >= SECONDS_MIN
    )


def _seconds_fields(model: type) -> tuple[str, ...]:
    """A model's times in seconds: each field it bounds at ``SECONDS_MIN``."""
    return tuple(
        name for name, info in model.model_fields.items()
        if any(getattr(rule, "ge", None) == SECONDS_MIN for rule in info.metadata)
    )


_SECONDS = {model: _seconds_fields(model) for model in (TriggerConfig, MacroConfig)}


def throttle_problems(model: type, values: Mapping[str, Any]) -> list[str]:
    """What a trigger's (``model`` TriggerConfig) or a macro's own (MacroConfig)
    throttle says wrong: an ``overlap`` its model does not declare, and a time
    outside the bound the model declares. The save refuses such a time; this
    says why. Only the fields ``values`` holds are checked."""
    found: list[str] = []
    overlap = values.get("overlap")
    words = choice_rule(model, "overlap").words
    if overlap and overlap not in words:
        found.append(f"overlap '{overlap}' is not valid. Use: {', '.join(words)}")
    found.extend(
        f"'{field}' must be a number of seconds, {SECONDS_MIN} or more"
        for field in _SECONDS[model]
        if field in values and not is_seconds(values[field])
    )
    return found


def macro_settings_refusal(settings: Mapping[str, Any]) -> str | None:
    """A macro door's refusal of the macro's own ``overlap`` and
    ``cooldown_seconds`` as it writes them, in ``validate_macro``'s form, or
    None when the macro model takes them."""
    problems = throttle_problems(MacroConfig, settings)
    return "Macro validation failed: " + "; ".join(problems) if problems else None
