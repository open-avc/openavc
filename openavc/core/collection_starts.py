"""What works by itself in a project, and whether it belongs with a collection.

Each macro and each function of a script is a :class:`Logic`: the variables it
sets, whether it does more than that, and what starts it with nobody pressing
anything (:class:`Start`: a macro's trigger, a script's listener).
:class:`Here` is what a collection holds so far, and answers for each start:

- it listens to a control, a macro or a page here, to a variable something here
  changes, or to an event something here sends: it belongs;
- all it does is set variables, and one is shown here: it belongs, since what
  is shown would go stale without it;
- anything else starts by itself on something that is not here. It is never
  taken unasked: that is a schedule, or an amplifier that mutes itself.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import NamedTuple

from openavc.core.collection_names import (
    COMMAND, CONTROL, LISTEN, MACRO, PAGE, SCRIPT, SEND, STATUS, VARIABLE, WRITE, Ref,
)
from openavc.core.collection_refs import References
from openavc.core.collection_room import Room
from openavc.core.collection_told import Said, Told
from openavc.core.collection_script import ScriptNames
from openavc.core.collection_script_part import part_of
from openavc.core.pattern_index import is_glob, matches
from openavc.core.project_loader import MacroConfig, TriggerConfig

_ON_STATE, _ON_EVENT = "on_state_change", "on_event"


class Start(NamedTuple):
    """One thing that starts it: a trigger's id (empty for a function), its
    kind, and the keys or events it listens for, as a script's listener has them."""

    id: str
    type: str
    listens: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Logic:
    """One macro (its id) or one function of a script (``<script>:<function>``)."""

    kind: str
    id: str
    name: str
    sets: frozenset[str]
    acts: bool
    starts: tuple[Start, ...]


@dataclass
class Here:
    """What a collection holds so far: its controls, macros and pages, the
    variables it changes, the events it sends, and each variable shown with
    the control showing it."""

    controls: set[str] = field(default_factory=set)
    macros: set[str] = field(default_factory=set)
    pages: set[str] = field(default_factory=set)
    changes: set[str] = field(default_factory=set)
    sends: set[str] = field(default_factory=set)
    shows: dict[str, str] = field(default_factory=dict)

    def wants(self, logic: Logic, start: Start) -> bool:
        if not start.listens:
            return False
        keeps_shown = not logic.acts and not logic.sets.isdisjoint(self.shows)
        return keeps_shown or any(self._heard(call, pattern) for call, pattern in start.listens)

    def _heard(self, call: str, pattern: str) -> bool:
        if call == _ON_EVENT and pattern != "*" and any(matches(event, pattern) for event in self.sends):
            return True
        kind, name = _about(call, pattern)
        return name in {VARIABLE: self.changes, CONTROL: self.controls, MACRO: self.macros, PAGE: self.pages}.get(kind, ())

    def heard_by_pattern(self, logic: Logic) -> list[str]:
        """Each pattern of ``logic``'s that picks out some controls here by a
        part of their names (``ui.press.source_*``)."""
        abouts = ((pattern, *_about(call, pattern)) for start in logic.starts for call, pattern in start.listens)
        return [
            pattern for pattern, kind, name in abouts
            if kind == CONTROL and is_glob(name) and name.strip("*") and any(matches(id_, name) for id_ in self.controls)
        ]

    def shown_by(self, logic: Logic) -> str | None:
        """A variable shown here that ``logic`` sets, and might be wanted for:
        any when it starts by itself, else one nothing here changes."""
        return next((v for v in self.shows if v in logic.sets and (logic.starts or v not in self.changes)), None)


def _about(call: str, pattern: str) -> tuple[str, str]:
    """What a key or an event listened for is about: a kind, and a name or a pattern of one."""
    family, _, rest = pattern.partition(".")
    word, _, last = rest.partition(".")
    if call == _ON_STATE:
        if (family, word) == ("system", "macro"):
            return MACRO, last.partition(".")[0]
        return {"ui": (CONTROL, word), "var": (VARIABLE, rest)}.get(family, ("", ""))
    if family == "state":
        return _about(_ON_STATE, last)
    if family == "ui":
        return (PAGE if word == "page" else CONTROL), last
    return (MACRO, last) if family == "macro" else ("", "")


def logic_in(room: Room) -> list[Logic]:
    """Every macro, then every function of every script that is on."""
    return [*(_macro(macro) for macro in room.project.macros), *_functions(room)]


def _macro(macro: MacroConfig) -> Logic:
    effects = _Effects.of(lambda references: references.macro(macro.model_dump(mode="json")))
    starts = tuple(_trigger(trigger) for trigger in macro.triggers if trigger.enabled)
    return Logic(MACRO, macro.id, macro.name, frozenset(effects.sets), effects.acts, starts)


def _trigger(trigger: TriggerConfig) -> Start:
    call, pattern = {
        "state_change": (_ON_STATE, trigger.state_key), "event": (_ON_EVENT, trigger.event_pattern),
    }.get(trigger.type, ("", None))
    return Start(trigger.id, trigger.type, ((call, pattern),) if pattern else ())


def _functions(room: Room) -> Iterator[Logic]:
    for script in room.scripts:
        listens = {handler.name: handler.listens for handler in room.handlers(script)}
        for name in room.functions(script):
            effects = _Effects.of(_reader(room, part_of(room.source(script), [name])))
            starts = (Start("", "listener", listens[name]),) if name in listens else ()
            yield Logic(SCRIPT, f"{script}:{name}", f"{name} in {script}.py", frozenset(effects.sets), effects.acts, starts)


def _reader(room: Room, source: str) -> Callable[[References], object]:
    return lambda references: ScriptNames(source, references, room.is_device, "").rewritten()


@dataclass
class _Effects:
    """The variables something sets, and whether it does more than that."""

    sets: set[str] = field(default_factory=set)
    acts: bool = False

    @classmethod
    def of(cls, read: Callable[[References], object]) -> _Effects:
        effects = cls()
        read(References(effects.visit, tell=effects.tell))
        return effects

    def tell(self, told: Told, where: str) -> Said:
        self.acts = True
        return Said.same(told)

    def visit(self, ref: Ref, where: str) -> str:
        if ref.kind == VARIABLE and ref.use == WRITE:
            self.sets.add(ref.name)
        elif ref.kind in (COMMAND, MACRO, SCRIPT) and ref.use not in (STATUS, LISTEN) or ref.use in (WRITE, SEND):
            self.acts = True
        return ref.name


def what_starts(starts: Iterable[Start]) -> str:
    """Triggers in a few words, for a person."""
    return "schedule" if all(start.type == "schedule" for start in starts) else "other triggers"
