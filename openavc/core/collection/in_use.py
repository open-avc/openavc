"""What the picture of a collection shows: its controls as they look in use,
though nothing is connected.

Its devices are connected and each child entity has the name it had where the
collection was saved. Each destination of a matrix has a source. Where several
controls each stand for a value of their own of one reading, as a row of source
buttons does, the first is the one that is on, and a list has its first row
picked. Anything else has nothing to show: a switch on its own could be on or
off, and a level could be anything.
"""

from __future__ import annotations

from collections.abc import Mapping
from itertools import cycle
from typing import Any

from openavc.core.collection.children import child_words
from openavc.core.collection.file import Collection


def in_use(held: Collection) -> dict[str, Any]:
    """What its controls read, by state key."""
    called = _names(held)
    controls = [element.model_dump(mode="json") for page in held.all_pages() for element in page.elements]
    shows = [shown for control in controls if (shown := (control.get("bindings") or {}).get("show"))]
    state = _picked(shows) | _lists(shows, called) | _connected(shows, held)
    for control in controls:
        state |= _matrix(control.get("matrix_config") or {}, called)
    return state


def _names(held: Collection) -> dict[str, str]:
    """What each child entity it uses is called, by the start of its state keys."""
    called: dict[str, str] = {}
    for device, role in held.devices.items():
        for type_, uses in role.children.items():
            called |= {f"device.{device}.{type_}.{id_}": name or child_words(type_, id_, name) for id_, name in uses.used.items()}
    return called


def _connected(shows: list[dict[str, Any]], held: Collection) -> dict[str, Any]:
    """That each of its devices is connected, where a control shows it."""
    read = {reading["key"] for shown in shows for reading in shown.values() if isinstance(reading, dict) and reading.get("key")}
    return {key: True for device in held.devices if (key := f"device.{device}.connected") in read}


def _picked(shows: list[dict[str, Any]]) -> dict[str, Any]:
    """The value of the first of several controls that are each on at a value of their own."""
    on_at: dict[str, list[Any]] = {}
    for shown in shows:
        look = shown.get("look") or {}
        value = (look.get("condition") or {}).get("equals")
        if look.get("key") and value is not None:
            on_at.setdefault(look["key"], []).append(value)
    return {key: values[0] for key, values in on_at.items() if any(value != values[0] for value in values)}


def _lists(shows: list[dict[str, Any]], called: Mapping[str, str]) -> dict[str, Any]:
    """The rows of each list that has one for every child entity, and its first row picked."""
    state: dict[str, Any] = {}
    for shown in shows:
        pattern = (shown.get("items") or {}).get("key_pattern") or ""
        rows = _rows(pattern, called)
        picked = (shown.get("value") or {}).get("key")
        state |= {pattern.replace("*", id_, 1): words for id_, words in rows.items()}
        state |= {picked: id_ for id_ in list(rows)[:1] if picked}
    return state


def _rows(pattern: str, called: Mapping[str, str]) -> dict[str, str]:
    """The child entities a list's pattern stands for, by id, and what each is called."""
    entity, star, _name = pattern.partition("*")
    return {of.removeprefix(entity): words for of, words in called.items() if star and of.startswith(entity)}


def _matrix(config: dict[str, Any], called: Mapping[str, str]) -> dict[str, Any]:
    """What one matrix reads: the name of each child entity in it, and a source on each destination."""
    sources, destinations = (rows if isinstance(rows := config.get(axis), list) else [] for axis in ("sources", "destinations"))
    routed = [source["value"] for source in sources if source["value"] not in (0, "0")]  # which is no source
    keys = [row["label_key"] for row in (*sources, *destinations) if row.get("label_key")]
    return {
        **{key: called[of] for key in keys if (of := key.rpartition(".")[0]) in called},
        **{row["route_key"]: value for row, value in zip(destinations, cycle(routed)) if row.get("route_key")},
    }
