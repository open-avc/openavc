"""What runs what in a project or in a collection: a control the macros and the
functions of scripts it calls, a macro the ones its steps do, and any of them
what listens for it (a macro's trigger, a function's ``on_event`` or
``on_state_change``) or for a variable it sets.

Something in a script is for the controls that run the function it is in, and
is called by their names (:meth:`Runs.called`): a person knows ``Volume``, and
not ``set_fader in room.py``.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any, NamedTuple

from openavc.core.collection.names import (
    CONTROL, EVENT, LISTEN, MACRO, PAGE, SCRIPT, SEND, STATUS, VARIABLE, WRITE, Part, Ref, in_words,
)
from openavc.core.collection.refs import References
from openavc.core.collection.script import ScriptNames
from openavc.core.collection.script_part import ScriptUnreadable, functions_in, handlers_in
from openavc.core.pattern_index import matches

ON_STATE, ON_EVENT = "on_state_change", "on_event"
#: The most names said of what runs something.
_NAMES = 3


def about(call: str, pattern: str) -> tuple[str, str]:
    """What a key or an event listened for is about: a kind, and a name or a pattern of one."""
    family, _, rest = pattern.partition(".")
    word, _, last = rest.partition(".")
    if call == ON_STATE:
        if (family, word) == ("system", "macro"):
            return MACRO, last.partition(".")[0]
        return {"ui": (CONTROL, word), "var": (VARIABLE, rest)}.get(family, ("", ""))
    if family == "state":
        return about(ON_STATE, last)
    if family == "ui":
        return (PAGE if word == "page" else CONTROL), last
    return {"macro": (MACRO, last), "custom": (EVENT, rest)}.get(family, ("", ""))


def listens(trigger: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    """What a macro's trigger listens for, as a script's listener has it."""
    call, pattern = {
        "state_change": (ON_STATE, trigger.get("state_key")), "event": (ON_EVENT, trigger.get("event_pattern")),
    }.get(str(trigger.get("type")), ("", None))
    return ((call, pattern),) if pattern else ()


def function_in(script: str, function: str) -> Part:
    """One function of a script, as a part of its own."""
    return Part(SCRIPT, f"{script}:{function}")


class Held(NamedTuple):
    """What there is to run: pages and macros as plain JSON, each script's
    source by its id, and the script a function is in."""

    pages: Iterable[dict[str, Any]]
    macros: Iterable[dict[str, Any]]
    scripts: Mapping[str, str]
    script_with: Callable[[str], str] = lambda function: ""


class Runs:
    def __init__(self, held: Held) -> None:
        self._next: dict[Part, set[Part]] = {}
        self._names: dict[Part, str] = {}  # each control and macro, as a person knows it
        self._sets: dict[tuple[str, str], set[Part]] = {}  # what sets a variable or sends an event
        self._listens: list[tuple[Part, tuple[tuple[str, str], ...]]] = []
        self._walk = References(self._visit, script_with=held.script_with)
        for page in held.pages:
            self._read_page(page)
        for macro in held.macros:
            self._read_macro(macro)
        for script, source in held.scripts.items():
            self._read_script(script, source)
        for part, heard in self._listens:
            for starts in (one for call, pattern in heard for one in self._what_starts(*about(call, pattern))):
                self._next.setdefault(starts, set()).add(part)

    # --- Asking it ---

    @property
    def controls(self) -> list[str]:
        return [part.id for part in self._names if part.kind == CONTROL]

    def behind(self, part: Part) -> set[Part]:
        """One of them with everything it runs, by way of another or not."""
        found: set[Part] = set()
        reached = {part}
        while reached:
            found |= reached
            reached = {after for one in reached for after in self._next.get(one, ())} - found
        return found

    def called(self, script: str) -> Callable[[str], str]:
        """What something in a script is for, by the function it is in: the
        controls closest to it, else a macro, else the function itself."""
        def words(function: str) -> str:
            names = self._closest(function_in(script, function)) if function else []
            return _few(names) or (f"{function} in {script}.py" if function else f"{script}.py")

        return words

    def _closest(self, part: Part) -> list[str]:
        before = {part}
        reached, macros = {part}, list[str]()
        while reached:
            reached = {one for one, after in self._next.items() if not after.isdisjoint(reached)} - before
            before |= reached
            found = [name for one, name in self._names.items() if one in reached and one.kind == CONTROL]
            if found:
                return list(dict.fromkeys(found))
            macros = macros or [name for one, name in self._names.items() if one in reached]
        return macros

    # --- Reading it ---

    def _read_page(self, page: dict[str, Any]) -> None:
        self._names |= {Part(CONTROL, one["id"]): in_words(one) for one in page.get("elements") or []}
        self._walk.page(page)

    def _read_macro(self, macro: dict[str, Any]) -> None:
        part = Part(MACRO, macro["id"])
        self._names[part] = macro.get("name") or macro["id"]
        self._walk.macro(macro)
        self._listens += [(part, listens(one)) for one in macro.get("triggers") or [] if one.get("enabled", True)]

    def _read_script(self, script: str, source: str) -> None:
        try:
            functions, handlers = functions_in(source), handlers_in(source)
        except ScriptUnreadable:
            return
        self._walk.at = SCRIPT, script
        ScriptNames(source, self._walk, lambda name: False, str).rewritten()
        for name, node in functions.items():
            used = {one.id for one in ast.walk(node) if isinstance(one, ast.Name)} & functions.keys()
            self._next.setdefault(function_in(script, name), set()).update(function_in(script, other) for other in used)
        self._listens += [(function_in(script, one.name), one.listens) for one in handlers]

    def _visit(self, ref: Ref, where: str) -> str:
        part = self._walk.part
        if ref.kind == MACRO and ref.use not in (STATUS, LISTEN):
            self._next.setdefault(part, set()).add(Part(MACRO, ref.name))
        elif ref.kind == SCRIPT:
            self._next.setdefault(part, set()).add(function_in(ref.name, ref.child_type))
        elif (ref.kind, ref.use) in ((VARIABLE, WRITE), (EVENT, SEND)):
            self._sets.setdefault((ref.kind, ref.name), set()).add(part)
        return ref.name

    def _what_starts(self, kind: str, name: str) -> Iterator[Part]:
        """What there is that something listened for comes from. Every control
        at once is none of them."""
        if kind in (CONTROL, MACRO) and name.strip("*"):
            yield from (part for part in self._names if part.kind == kind and matches(part.id, name))
        elif kind in (VARIABLE, EVENT):
            yield from self._what_sets(kind, name)

    def _what_sets(self, kind: str, name: str) -> Iterator[Part]:
        return (part for (of, one), parts in self._sets.items() if of == kind and matches(one, name) for part in parts)


def _few(names: list[str]) -> str:
    more = len(names) - _NAMES
    return ", ".join(names[:_NAMES]) + (f" and {more} more" if more > 0 else "")
