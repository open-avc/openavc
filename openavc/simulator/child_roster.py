"""Which children a generated simulator holds: the three places its child
roster comes from, each read as a list of ids.

A child type's children are, in the order yaml_auto adds them: the ids its
``instances:`` block declares, read against this instance's config
(``declared_ids``); the children the ``simulator:`` section's dotted state
seeds name (``output.2.input: 5`` names output 2; ``seeded_children``); and
the project's children, which the manager delivers after construction
(``project_ids``). yaml_auto holds the roster and seeds each new child's
variables with their defaults; this module only reads. The rules worth
knowing before changing anything here:

* **The simulator's own reader of what a source gives, on purpose.** There
  are three: drivers/declared_roster.py is the runtime roster, and
  child_ids.declared_child_ids the authoring prediction. Which source a
  block names is the one reading all three ask (``roster_source.roster_source``).
  This one seeds the simulated device from config alone, so a followed
  count is never read (the simulator IS the device; there is no reported
  count yet), and a count that does not read as a whole number, or an
  ``ids`` that is not a list, is no children. A new ``instances:`` form is
  added to all three.
* **Ids are the wire's text.** The roster holds each id as unpadded text,
  the form a regex capture or an expanded ``{child_id}`` query carries; a
  project child's padded id is read back through the type's ``id_format``,
  and one it cannot read is kept as it is. A declared id and a dotted seed's
  are read the same way, so a padded one is not a second child. ``roster_id`` is that reading, the
  runtime's own rule (``child_ids.coerce_child_local_id``), and an id looked
  up in the roster is read by it first.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from typing import Any, NamedTuple

from openavc.drivers.child_ids import coerce_child_local_id
from openavc.drivers.roster_source import roster_source


def declared_ids(type_def: Any, config: dict) -> list:
    """The ids a child type's ``instances:`` block declares for this
    instance's config (the driver's defaults under its own), in order, each
    as the wire carries it (``wire_id``); empty when it declares none. One
    reader per source, the one the block names (``roster_source``): a
    literal list, a count, a comma list from a config field."""
    inst = type_def.get("instances") if isinstance(type_def, dict) else None
    kind = roster_source(inst).kind
    if kind == "ids":
        ids = _listed_ids(inst["ids"]) if isinstance(inst["ids"], list) else []
    elif kind in ("count", "count_from"):
        ids = _counted_ids(inst, config)
    elif kind == "ids_from" and isinstance(inst["ids_from"], str):
        ids = _ids_from_field(config.get(inst["ids_from"], ""))
    else:
        ids = []
    return [wire_id(type_def, local_id) for local_id in ids]


def _listed_ids(ids: list) -> list:
    """``ids:``: each string or integer, as written; anything else skipped."""
    return [i for i in ids if isinstance(i, (str, int)) and not isinstance(i, bool)]


def _counted_ids(inst: dict, config: dict) -> list[int]:
    """``count``, else the config field ``count_from`` names, as 1..N."""
    raw = inst.get("count")
    if raw is None and inst.get("count_from"):
        raw = config.get(inst.get("count_from"), "")
    return list(range(1, _whole_number(raw) + 1))


def _whole_number(raw: Any) -> int:
    """A count as written or typed into a config field; 0 for one that is
    blank or does not read as a whole number."""
    try:
        text = str(raw).strip()
        return int(text) if text != "" else 0
    except (TypeError, ValueError):
        return 0


def _ids_from_field(raw: Any) -> list[str]:
    """``ids_from``: the config field's comma list, each part trimmed, the
    empty ones dropped."""
    return [part.strip() for part in str(raw or "").split(",") if part.strip()]


class SeededChild(NamedTuple):
    """A dotted state key and the child it names."""

    #: The key as the section writes it.
    key: str
    child_type: str
    #: The id as the roster holds it (``roster_id``).
    child_id: str
    variable: str

    @property
    def held_key(self) -> str:
        """The key the child's value is held under: ``key`` unless its id is
        padded."""
        return f"{self.child_type}.{self.child_id}.{self.variable}"


def seeded_children(
    state_keys: Iterable[str], child_types: dict, child_vars: Callable[[str], dict],
) -> Iterator[SeededChild]:
    """The child each dotted state key ``<type>.<id>.<variable>`` names, where
    the variable is one its declared type declares, in key order. With no
    child types nothing is read."""
    if not child_types:
        return
    for key in state_keys:
        parts = key.split(".")
        if len(parts) != 3:
            continue
        ctype, cid, prop = parts
        if ctype in child_types and prop in child_vars(ctype):
            yield SeededChild(key, ctype, roster_id(child_types[ctype], cid), prop)


def project_ids(type_def: Any, entries: dict) -> list:
    """The project's children of one type, each padded id as the id the wire
    carries, or as its text when the type's id_format cannot read it (an id
    the driver could not route still names a child)."""
    return [wire_id(type_def, padded) for padded in entries]


def wire_id(type_def: Any, raw: Any) -> Any:
    """An id as the wire carries it: read through the type's id_format
    (``child_ids.coerce_child_local_id``, the runtime's rule), so an integer
    type's ``"002"`` is 2 and a text type's ``"002"`` stays ``"002"``; the
    text as given when the type cannot read it. What a ``{child_id}`` query
    is filled with."""
    # `is not None` and not `or`: local id 0 is a real id and falsy.
    local = coerce_child_local_id(type_def, raw)
    return local if local is not None else str(raw)


def roster_id(type_def: Any, raw: Any) -> str:
    """The roster's text for an id (``wire_id`` as text): the key a project
    label, a captured id or a query's child is looked up by."""
    return str(wire_id(type_def, raw))
