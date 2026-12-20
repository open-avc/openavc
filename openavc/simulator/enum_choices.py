"""An enum's ``values:`` as the Simulator UI's controls take them.

A ``values:`` entry is a bare value or a ``{value, label}`` pair: the value is
what the device reports and the state holds, the label only names it. A
control gets the values, each as declared, and a map of the labels any of
them carry, keyed by the value as text (the select control's ``labels``).
"""

from __future__ import annotations

from typing import Any


def select_fields(values: Any) -> dict:
    """A select control's ``options`` and, when any choice carries one, its
    ``labels``; empty when there is no choice to offer."""
    options, labels = choice_options(values)
    if not options:
        return {}
    return {"options": options, **_labels(labels)}


def child_choice_fields(values: Any) -> dict:
    """A child property's ``values`` as text and, when any choice carries one,
    its ``labels``; empty when there is no choice."""
    options, labels = choice_options(values)
    if not options:
        return {}
    return {"values": [str(v) for v in options], **_labels(labels)}


def _labels(labels: dict[str, str]) -> dict:
    return {"labels": labels} if labels else {}


def choice_options(values: Any) -> tuple[list, dict[str, str]]:
    """A ``values:`` list as the values a control sets, each as declared, and
    the label of each choice that carries one, keyed by its value as text. A
    ``{value, label}`` entry's value is the choice; one with no value is none."""
    choices = [_choice(entry) for entry in (values if isinstance(values, list) else [])]
    kept = [choice for choice in choices if choice is not None]
    return [value for value, _ in kept], {str(value): label for value, label in kept if label}


def _choice(entry: Any) -> tuple[Any, str | None] | None:
    """One ``values:`` entry as (value, label), or None for a mapping with no value."""
    if not isinstance(entry, dict):
        return entry, None
    if "value" not in entry:
        return None
    label = entry.get("label")
    return entry["value"], str(label) if label else None
