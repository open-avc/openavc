"""Which child entities a control's commands only pick from, and do not work: a
route's source. Picking one uses none of it up, so a collection added again
keeps it, where one that is worked becomes the next (``children.py``).

A source is picked where the command also names what it goes to. One that is
sent everywhere names nothing else ("input 1 to every output"), and could as
well be a command for the input itself, so there the control says which: it is
picked while nothing of it is shown but its name.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from openavc.core.collection.names import PICK, Shape, commands_in, mapping
from openavc.ui.live_names import name_key
from openavc.ui.matrix_inference import is_source_param

#: One child entity: its device, its type and its id as a state key spells it.
One = tuple[str, str, str | None]
Shapes = Callable[[str], Shape]

#: What is read of a child entity.
_OF_ONE = re.compile(r"device\.([^.]+)\.([^.]+)\.([^.]+)\.")


def picked(element: Mapping[str, Any], shape: Shapes) -> set[One]:
    """Each source a control's commands only pick."""
    shown = set(_shown(element, shape))
    return {one for one, goes_somewhere in _sources(element, shape) if goes_somewhere or one not in shown}


def _sources(element: Mapping[str, Any], shape: Shapes) -> Iterator[tuple[One, bool]]:
    """Each source a command is given, and whether the command names where it goes."""
    for node in commands_in(element):
        device, params = node["device"], mapping(node.get("params"))
        of = shape(device)
        for name, (child_type, use) in of.takes(node["command"]).items():
            if name in params and is_source_param(name):
                yield (device, child_type, of.child_text(child_type, params[name])), use == PICK


def _shown(element: Mapping[str, Any], shape: Shapes) -> Iterator[One]:
    """Each child entity that something other than the name is shown of."""
    for text in _texts(element):
        key = text.removeprefix("$")
        found = _OF_ONE.match(key)
        if found and not name_key(key, lambda device: shape(device).child_types):
            yield found[1], found[2], found[3]


def _texts(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, (Mapping, list, tuple)):
        for inner in node.values() if isinstance(node, Mapping) else node:
            yield from _texts(inner)
