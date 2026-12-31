"""The values a command's parameter or a state variable lists, each with the
label a person reads."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def listed_values(declared: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each as a ``{value, label}`` pair. The driver may write one as that or
    as the bare value, and both read the same here."""
    raw = declared.get("values")
    if not isinstance(raw, Sequence) or isinstance(raw, str | bytes):
        return []
    return [pair for entry in raw if (pair := _pair(entry)) is not None]


def _pair(entry: Any) -> dict[str, Any] | None:
    if isinstance(entry, Mapping):
        return {"value": entry["value"], "label": str(entry.get("label") or entry["value"])} if "value" in entry else None
    if isinstance(entry, str | int | float) and not isinstance(entry, bool):
        return {"value": entry, "label": str(entry)}
    return None
