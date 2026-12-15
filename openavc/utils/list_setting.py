"""THE reading of a list setting in ``system.json`` or the environment.

A list setting arrives as a list from ``system.json`` and as one string
separated by commas from an ``OPENAVC_`` variable, and a hand-edited file can
hold anything. ``list_entries`` turns each into the entries as written, for the
setting's own reader to trim and judge (``request_origin.parse_trusted_proxies``,
``system_names.parse_host_names``); ``entries_key`` is the same as a cache key.
"""

from __future__ import annotations

from typing import Any


def list_entries(value: Any) -> list[Any]:
    """A list setting's entries as ``system.json`` or the environment holds
    them: a list, or one string separated by commas (the form an
    ``OPENAVC_`` variable arrives in). Nothing is no entries, and any other
    single value is one. The entries are as written: the setting's own reader
    trims them and judges each."""
    if value is None:
        return []
    if isinstance(value, str):
        return value.split(",")
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def entries_key(value: Any) -> tuple[str, ...]:
    """``list_entries`` as a cache key. A hand-edited file can hold anything,
    and the key must hash, so a non-text entry becomes its repr: no reader
    takes that for a valid entry, and it is dropped with that reader's
    warning rather than raising on every request."""
    return tuple(e if isinstance(e, str) else repr(e) for e in list_entries(value))
