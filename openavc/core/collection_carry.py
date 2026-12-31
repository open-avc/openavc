"""Which setting of another make's command takes what a setting was given: the
one that says the same, or the one that is as much what the command is about.
Nothing is taken for the same because it is the only one left, or has the same
code.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator
from functools import partial

from openavc.core.collection_alike import said
from openavc.core.collection_offer import Doing, Offer
from openavc.core.collection_there import Command, Listed, Setting
from openavc.drivers.truth_words import read_truth
from openavc.ui.matrix_inference import is_source_param

#: Words a setting is called by that do not say what it is: it is what the command says.
_ANYTHING = frozenset({"number", "num", "no", "n", "value", "val", "id", "index", "name", "level", "state"})


def by_name(doing: Doing, command: Command) -> tuple[Offer, set[str]]:
    """A command with everything that says the same in its place, and the
    settings that have one."""
    pairs = list(_values_there(doing, command))
    fixed, done = {there.id: value for _name, there, value in pairs}, {name for name, _there, _value in pairs}
    names = carried(doing, command, fixed, [one for one in to_carry(doing) if one.id not in done])
    return Offer(command, fixed, names), {*done, *names}


# --- A value the setting there lists too ---


def _values_there(doing: Doing, command: Command) -> Iterator[tuple[str, Setting, Listed]]:
    """Each value that a setting there lists too."""
    about = _about(doing.command, command)
    listing = [one for one in command.settings.values() if one.is_listed]
    for setting, value in doing.written:
        has = {one.id: found for one in listing if (found := one.the_one(value))}
        there = _its_place(setting, value, [one for one in listing if one.id in has], about)
        if there is not None:
            listing.remove(there)
            yield setting.id, there, has[there.id]


def _its_place(setting: Setting, value: Listed, has: list[Setting], about: frozenset[str]) -> Setting | None:
    """The setting that says the same as the one a value was for, or the only
    one that has the value."""
    same = [one for one in has if one.named.is_same(setting.named)]
    near = same or [one for one in has if _is_for_the_same(one, setting, value, about)]
    return near[0] if len(near) == 1 else None


def _is_for_the_same(there: Setting, setting: Setting, value: Listed, about: frozenset[str]) -> bool:
    """Whether the value is enough to tell what a setting is for: ``HDMI 1``
    is, on the same side of a route, and ``On`` or ``2`` is not."""
    if not any(map(str.isalpha, value.called)) or read_truth(value.called) is not None:
        return _says_nothing_else(there, about) and _says_nothing_else(setting, about)
    return is_source_param(there.id) == is_source_param(setting.id)


# --- A value that goes along as it is ---


def to_carry(doing: Doing) -> list[Setting]:
    """The settings whose value goes along as it is: those worked out as it
    runs, child entities, and any value that is not one of a list."""
    written = dict(doing.use.written)
    return [one for id_, one in doing.command.settings.items() if id_ not in written or not one.is_listed]


def carried(doing: Doing, command: Command, fixed: Iterable[str], settings: Iterable[Setting]) -> dict[str, str]:
    """Which of a command's settings takes each of ``settings``: the one that
    says the same; else the one that is as much the command's own matter as
    this one is (``Recall Preset`` takes a ``number`` here and a ``preset``
    there); else the only child entity it is given."""
    there = {id_: one for id_, one in command.settings.items() if id_ not in fixed}
    left, names = {one.id: one for one in settings}, dict[str, str]()
    about = _about(doing.command, command)
    for alike in (_is_same, partial(_is_as_plain, about), _are_children):
        for old, new in _pairs(doing, left.values(), there.values(), alike):
            names[old] = new
            del left[old], there[new]
    return names


def _is_same(one: Setting, other: Setting) -> bool:
    return one.named.is_same(other.named)


def _is_as_plain(about: frozenset[str], one: Setting, other: Setting) -> bool:
    """Whether both are what the command itself is about, or both a route's source."""
    sources = [is_source_param(one.id), is_source_param(other.id)]
    if one.child_type or all(sources):
        return sources[0] == sources[1]
    return _says_nothing_else(one, about) and _says_nothing_else(other, about)


def _are_children(one: Setting, other: Setting) -> bool:
    return bool(one.child_type and other.child_type)


def _pairs(
    doing: Doing, settings: Iterable[Setting], there: Collection[Setting], alike: Callable[[Setting, Setting], bool],
) -> list[tuple[str, str]]:
    """Each setting with the one there that is like it, where neither is like another."""
    near = {old.id: [new.id for new in there if can_take(new, old, doing) and alike(new, old)] for old in settings}
    times = Counter(new for found in near.values() for new in found)
    return [(old, found[0]) for old, found in near.items() if len(found) == 1 and times[found[0]] == 1]


def can_take(there: Setting, setting: Setting, doing: Doing) -> bool:
    """Whether a setting there can be given what this one was."""
    if there.child_type or setting.child_type:
        return _are_children(there, setting)
    written = doing.given(setting)
    if there.is_listed:
        return written is None and (setting.is_listed or not setting.type)
    return setting.type != "boolean" and (not there.is_number or _is_numeric(there, setting, written))


def _is_numeric(there: Setting, setting: Setting, written: Listed | None) -> bool:
    """Whether what a setting is given is a number, or nothing says it is not:
    a driver that only sends text calls a level text too, so one worked out as
    it runs goes where the setting is called the same."""
    if written:
        return setting.is_number or written.is_plain_number
    return setting.is_number or not setting.type or (setting.is_any_text and _is_same(there, setting))


def _about(*commands: Command) -> frozenset[str]:
    return frozenset(word for one in commands for name in (one.id, one.label) for word in said(name))


def _says_nothing_else(setting: Setting, about: frozenset[str]) -> bool:
    return set(said(setting.id)) <= _ANYTHING | about
