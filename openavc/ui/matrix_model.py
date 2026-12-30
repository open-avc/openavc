"""What a matrix is, once the shorthand is expanded.

A matrix element is two lists: the sources you can pick from, and the
destinations you can send them to. Everything else -- the crosspoint grid, the
list of dropdowns -- is a way of drawing those two lists.

Before project format 0.10.0 the lists did not exist. A matrix was two counts,
two label arrays and four glob patterns, and the renderer expanded them by
substituting a 1-based index into a ``*``. That shape can only express one
thing: a rectangular frame whose ports are numbered 1..N, contiguous, on one
device, reporting plain integers. The driver corpus is not that::

    a Chazy decoder routes six independent planes through one child entity
    a Crestron NVX takes an IP address or an rtsp:// URL as its source
    a Gefen frame's output ids are strings
    an Atlona DSP's destinations are children called `input`
    an 8x8 frame with two ports patched is a six-row list, not an 8x8 grid

So each destination carries **its own** route key rather than sharing a pattern,
and ``value`` is opaque -- whatever the device reports and accepts. Those two
changes are what make subsets, gaps, non-contiguous ids, string ids, and
destinations spread across several devices all sayable, and they need no new
machinery for multiple routing planes either: the plane is part of the state
key, so one element covers one plane and a page that needs two carries two
elements.

The shorthand is not gone, it is a GENERATOR. ``{from: {count: 128, route_key:
"device.mx.output.*.input"}}`` is still the terse way to say "all 128 outputs of
this Extron", and it is what every project written before 0.10.0 migrates to, so
nothing needs re-authoring.

Where this runs
---------------
**Once, on the server** (matrix plan D6). The panel and the Builder canvas -- an
iframe of the same panel -- both receive lists that are already resolved, so the
translation from config to rows-and-columns exists in exactly one renderer.

The one other place that resolves is the page review, which exists twice by
design (``page_review.py`` and ``reviewPage`` in pageReview.ts) and is
pinned message-for-message by ``tests/test_ui_review_parity.py``. Its TypeScript
half therefore mirrors this module, as the Builder's matrixModel.ts, and the
same test that catches a review drifting catches a resolver drifting -- which is
not true of a renderer, and is why the renderer does not get a copy.

Which source a report names
---------------------------
THE route rule is ``route_matches`` below, in a mode (``ROUTE_MATCH_MODES``):
``port``, a panel matrix's, also matches two values naming one port number;
``exact``, which a plugin's routing matrix declares (``route_match`` in its
``SURFACE_LAYOUT``, ``core/plugin_extension_rules.py``), does not, since its
sources are names. The panel's modules/matrix.js and the Builder's
matrixModel.ts carry it too, and the IDE's plugin routing matrix compares
through the Builder's copy; tests/test_matrix_route_parity.py holds all three
to one corpus.

Pure stdlib, so ``control_minimums.py`` can ask it how many rows a matrix draws
without either of them growing an import.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

#: Every key the matrix renderer reads out of ``matrix_config``.
#:
#: The page review reads this to name keys nothing reads; ``matrix_config_problems``
#: below reads it to check the ones that ARE read are shaped right.
MATRIX_CONFIG_KEYS = frozenset({
    "sources", "destinations",
    "audio_follow_video", "show_lock", "show_mute", "presets",
})

#: What a generator entry (``{from: ..., exclude: ..., overrides: ...}``) may say.
GENERATOR_KEYS = frozenset({"from", "exclude", "overrides"})

#: What a resolved source entry carries. ``report_value`` is the second value --
#: see ``source_report_value``.
SOURCE_KEYS = frozenset({"value", "label", "label_key", "report_value"})

#: What a resolved destination entry carries. ``route`` is the per-destination
#: action-list override; absent means the element's own ``bindings.do.route``.
#: ``lock_key`` is the variable backing this row's lock.
DESTINATION_KEYS = frozenset({
    "value", "label", "label_key", "route_key", "audio_route_key", "route",
    "lock_key",
})

#: The state-key prefixes an unauthenticated panel may write, which is what a
#: lock has to be stored under to be a lock at all. Mirrors
#: ``state_store.PANEL_WRITABLE_PREFIXES``; kept here as a literal rather than
#: imported because this module is pure stdlib and is mirrored into TypeScript.
PANEL_WRITABLE_PREFIXES = ("var.", "plugin.")

#: How each axis names an entry nobody labelled. These are the captions the
#: pattern-form renderer produced ("In 1", "Out 3"), kept so a migrated project
#: draws the same words it drew before.
_DEFAULT_LABEL_PREFIX = {"sources": "In", "destinations": "Out"}

# ASCII digits only, as JavaScript's \d: Python's would also read the digits of
# other scripts, which the panel reads as a word.
_NUMERIC = re.compile(r"^[+-]?\d+(?:\.\d+)?$", re.ASCII)
_DIGIT_RUN = re.compile(r"\d+", re.ASCII)

# What JavaScript's String.prototype.trim() takes off either end: its white
# space (a byte-order mark among it) and its line ends. Python's own strip()
# would also take the ASCII separator controls and leave the byte-order mark.
_JS_SPACE = (
    "\t\n\v\f\r          "
    "        　﻿"
)


# --- The comparison every match goes through -------------------------------


def route_value(value: Any) -> float | int | str | None:
    """A routed-source value in comparable form, or None when nothing is routed.

    Mirrors ``routeValue`` in the panel's modules/matrix.js, which is the copy that decides what a
    panel actually lights, and ``matrixRouteValue`` in the Builder's matrixModel.ts:
    tests/test_matrix_route_parity.py runs all three over one corpus of reports
    and the answer each must get. Everything about which crosspoint is lit used to go
    through ``parseInt``, and ``parseInt('IN1')`` is NaN -- so a switcher that
    labels its ports lit no crosspoint at all and flagged every output as an
    audio mismatch while audio and video were byte-for-byte identical.

    0 counts as unrouted rather than as port zero: every routing driver in the
    corpus numbers its ports from 1, and AV gear conventionally reports 0 for an
    idle port.
    """
    if value is None:
        return None
    # bool before number: JavaScript's `typeof true` is 'boolean', so the panel
    # takes it down the string branch. Python would call it an int and compare
    # True equal to 1.
    if isinstance(value, int | float) and not isinstance(value, bool):
        return _routed_number(_as_double(value))
    text = str(value).strip(_JS_SPACE)
    if text == "":
        return None
    if _NUMERIC.match(text):
        # Unrouted as the number it spells: "00" and "0.0" are a zero.
        return _routed_number(float(text))
    return text.lower()


def _routed_number(number: float) -> int | float | None:
    """A number a device reported: 0 and the non-finite ones mean nothing is routed."""
    if not math.isfinite(number) or number == 0:
        return None
    return int(number) if number.is_integer() else number


def _as_double(value: int | float) -> float:
    """A number as JavaScript holds it: a double, so a whole number past 2**53
    is the nearest one the panel can hold, as its text form already is."""
    try:
        return float(value)
    except OverflowError:
        return math.inf


def _route_digits(text: str) -> int | None:
    """The single digit run in a string, or None when it does not have exactly one."""
    runs = _DIGIT_RUN.findall(text)
    return int(runs[0]) if len(runs) == 1 else None


def source_report_value(entry: Mapping[str, Any] | None) -> Any:
    """What this source looks like when the DEVICE names it.

    Usually the same thing it is routed by, which is why a source carries one
    value and every project written so far says it once. Two vocabularies is a
    real shape though, and ``at_atdm_0604a`` is the corpus case: its route
    command takes ``"0"`` and it reports back ``"Mic"``. One value cannot be
    both, so that source could never light -- and worse, ``"0"`` is what every
    renderer reads as "nothing is routed".

    So a source may carry a second value. ``value`` is what gets SENT and
    ``report_value`` is what gets MATCHED; omit it and they are the same, which
    is every other driver in the corpus.
    """
    if not isinstance(entry, Mapping):
        return None
    reported = entry.get("report_value")
    return entry.get("value") if reported is None else reported


#: The default mode: a panel's matrix, whose sources are a switcher's ports.
PORT = "port"
#: The mode a plugin's routing matrix declares (``route_match`` in its
#: ``SURFACE_LAYOUT``), whose sources are names: "Stagebox / 01" and
#: "Laptop / 01" are two sources, though they share a number.
EXACT = "exact"
#: Whether two values naming the same single port number match, by mode. The
#: two modes differ there and nowhere else: both read a value with
#: ``route_value``, so case and the spaces at either end never count, and both
#: match identical values. ``ROUTE_MATCH_MODES`` in the panel's
#: modules/matrix.js and ``MATRIX_ROUTE_MATCH_MODES`` in the Builder's
#: matrixModel.ts are its copies, and ``core/plugin_extension_rules.py``
#: names its words for a layout's ``route_match``.
ROUTE_MATCH_MODES: dict[str, bool] = {PORT: True, EXACT: False}


def route_matches(a: Any, b: Any, mode: str = PORT) -> bool:
    """Do two routed-source values name the same source, in ``mode``
    (``ROUTE_MATCH_MODES``)?

    Equality first, so identical values can never read as a mismatch. Then, in
    the port mode, a single embedded number, so a device reporting 'IN2' or
    'HDMI 3' still lights its crosspoint -- but only when there is exactly one
    digit run, so nothing is guessed from a source NAME ('Laptop') or from a
    value carrying two numbers ('1080p60').
    """
    x, y = route_value(a), route_value(b)
    if x is None or y is None:
        return False
    # ``is True``, so a mode no copy knows guesses no number.
    return x == y or (ROUTE_MATCH_MODES.get(mode) is True and _same_port(x, y))


def _same_port(x: float | int | str, y: float | int | str) -> bool:
    """Whether two routed values name the one port number: a number, or the
    single digit run in a word."""
    dx = x if isinstance(x, int | float) else _route_digits(x)
    dy = y if isinstance(y, int | float) else _route_digits(y)
    return dx is not None and dx == dy


# --- Resolution ------------------------------------------------------------


def _substitute(pattern: Any, value: Any) -> str | None:
    """A key pattern with ``*`` replaced by this entry's value.

    First occurrence only, matching JavaScript's ``String.replace`` with a string
    needle -- which is what the pattern form has always done. A pattern with no
    ``*`` is a concrete key every entry shares, and that is allowed: several
    destinations can legitimately watch one key.
    """
    if not isinstance(pattern, str) or not pattern:
        return None
    return pattern.replace("*", str(value), 1)


def _entry_key(value: Any) -> str:
    """How ``exclude`` and ``overrides`` name an entry.

    JSON object keys are strings, so ``overrides: {1: ...}`` arrives as ``"1"``
    however it was typed. Both sides go through str() rather than through
    ``route_value``: this is addressing an entry in a list somebody wrote, not
    deciding whether two devices mean the same port.
    """
    return str(value)


def _normalise_entry(raw: Any, axis: str, position: int) -> dict[str, Any] | None:
    """One explicitly authored entry, filled out.

    A bare scalar is allowed and means "just this value" -- ``sources: [1, 2, 5]``
    is a real thing somebody will write, and rejecting it would be pedantry.
    """
    if isinstance(raw, Mapping):
        entry = dict(raw)
    elif isinstance(raw, str | int | float) and not isinstance(raw, bool):
        entry = {"value": raw}
    else:
        return None
    if "value" not in entry:
        return None
    return _with_default_label(entry, axis, position)


def _named(value: Any) -> bool:
    """Whether a name is one: anything but nothing and empty text, a 0 among
    them. ``isNamed`` in the panel's modules/matrix.js and the Builder."""
    return value is not None and str(value) != ""


def _with_default_label(entry: dict[str, Any], axis: str, position: int) -> dict[str, Any]:
    """An entry with no name gets its axis's "In 3" / "Out 2", by its position.

    THE rule for what a row nobody named is called; the panel draws it
    (``entryLabel`` in its modules/matrix.js), the Builder resolves it the same
    way (``withDefaultLabel``), and tests/test_matrix_naming_parity.py holds the
    three to one corpus.

    The position is where it was written, before anything is excluded or
    dropped. An entry carrying a ``label_key`` gets the words as its
    ``caption`` instead of its ``label``: the device is about to say what it is
    called, and a ``label`` of "Out 2" would win over "Lobby TV" the moment the
    renderer prefers the authored name. The panel draws the caption only until
    the device's name arrives. Asked last, so an override naming either one is
    honoured. A generated entry and an authored one both ask it.
    """
    if not _named(entry.get("label")):
        words = f"{_DEFAULT_LABEL_PREFIX[axis]} {position + 1}"
        entry["caption" if entry.get("label_key") else "label"] = words
    return entry


#: Text that is a whole number, as a count may be written: "8", " -2 ".
_WHOLE_TEXT = re.compile(r"\s*[+-]?[0-9]+\s*")


def whole_count(raw: Any) -> int:
    """A count as written: a number's whole part (true is 1), or text only
    when it is a whole number ("8", never "2.5" or "1e3"); 0 for anything else.

    A generator's count, and the floor's count of a repeated part, both read
    one this way. The Builder's twin is ``wholeCount`` in matrixModel.ts.
    """
    if isinstance(raw, int | float):
        return int(raw) if math.isfinite(raw) else 0
    if isinstance(raw, str) and _WHOLE_TEXT.fullmatch(raw):
        return int(raw)
    return 0


def _generate(spec: Mapping[str, Any], axis: str) -> list[dict[str, Any]]:
    """Expand a generator entry into the list it stands for."""
    source = spec.get("from")
    source = source if isinstance(source, Mapping) else {}

    values = source.get("values")
    if not isinstance(values, Sequence) or isinstance(values, str | bytes):
        count = whole_count(source.get("count"))
        values = list(range(1, count + 1)) if count > 0 else []

    labels = source.get("labels")
    labels = labels if isinstance(labels, Sequence) and not isinstance(labels, str) else ()

    exclude = spec.get("exclude")
    listed = isinstance(exclude, Sequence) and not isinstance(exclude, str | bytes)
    excluded = {_entry_key(v) for v in exclude} if listed else set()
    overrides = spec.get("overrides")
    overrides = overrides if isinstance(overrides, Mapping) else {}

    entries: list[dict[str, Any]] = []
    for position, value in enumerate(values):
        if _entry_key(value) in excluded:
            continue
        label = labels[position] if position < len(labels) else None
        entry: dict[str, Any] = {"value": value}
        if _named(label):
            entry["label"] = str(label)
        for pattern_key, entry_key in (
            ("label_key", "label_key"),
            ("route_key", "route_key"),
            ("audio_route_key", "audio_route_key"),
            ("lock_key", "lock_key"),
        ):
            resolved = _substitute(source.get(pattern_key), value)
            if resolved:
                entry[entry_key] = resolved
        if isinstance(source.get("route"), list):
            entry["route"] = source["route"]

        override = overrides.get(_entry_key(value))
        if isinstance(override, Mapping):
            entry.update(override)
        entries.append(_with_default_label(entry, axis, position))
    return entries


def resolve_axis(config: Mapping[str, Any] | None, axis: str) -> list[dict[str, Any]]:
    """One axis of a matrix, as the list the renderer draws.

    ``axis`` is ``"sources"`` or ``"destinations"``. Three authoring forms land
    here and leave identical: an explicit list, a generator object, and nothing
    at all (which resolves to nothing -- a matrix that says nothing about its
    destinations has none, and the page review says so rather than the renderer
    inventing a 4x4 that can never route).
    """
    if not isinstance(config, Mapping):
        return []
    spec = config.get(axis)
    if isinstance(spec, Mapping):
        return _generate(spec, axis)
    if isinstance(spec, Sequence) and not isinstance(spec, str | bytes):
        entries = []
        for position, raw in enumerate(spec):
            entry = _normalise_entry(raw, axis, position)
            if entry is not None:
                entries.append(entry)
        return entries
    return []


def crosspoints(config: Any) -> int:
    """How many crosspoints a matrix would draw at most, counted without
    working its rows out: a count of a million is answered as fast as one of 8."""
    return _axis_most(config, "sources") * _axis_most(config, "destinations") if isinstance(config, Mapping) else 0


def _axis_most(config: Mapping[str, Any], axis: str) -> int:
    spec = config.get(axis)
    source = spec.get("from") if isinstance(spec, Mapping) else {"values": spec}
    if not isinstance(source, Mapping):
        return 0
    values = source.get("values")
    if isinstance(values, Sequence) and not isinstance(values, str | bytes):
        return len(values)
    return max(whole_count(source.get("count")), 0)


def axis_count(config: Mapping[str, Any] | None, axis: str) -> int:
    """How many entries this axis draws.

    The question ``control_minimums`` asks, and the only one it asks -- a floor
    is a function of the counts, not of what anything is called.
    """
    return len(resolve_axis(config, axis))


def resolve_matrix_config(config: Mapping[str, Any] | None) -> dict[str, Any]:
    """``matrix_config`` with both axes expanded into lists.

    Every other key is passed through untouched: presets, the lock and mute
    flags and audio-follow-video are read straight by the renderer and have no
    shorthand to expand.
    """
    resolved = dict(config) if isinstance(config, Mapping) else {}
    resolved["sources"] = resolve_axis(config, "sources")
    resolved["destinations"] = resolve_axis(config, "destinations")
    return resolved


# --- The schema -------------------------------------------------------------
#
# What a matrix_config MAY say, as opposed to what happens to survive being
# stored. Those were the same thing until now: matrix_config is dict[str, Any]
# at every layer, so an invented shape round-tripped through save, reload and
# export perfectly and drew nothing. Every rule below names a real silence --
# a list of eight destinations that resolves to six, a generator whose count
# sits one level too high, a key on the wrong axis -- and the sentence it
# produces is what somebody reads instead of staring at an empty box.


#: The keys a generator's ``from`` may carry, per axis. Read straight off what
#: ``_generate`` above actually substitutes: a source has no route, so
#: ``route_key`` on the sources axis is a line that does nothing, which is
#: exactly the mistake worth catching.
_GENERATOR_FROM_KEYS = {
    "sources": frozenset({"count", "values", "labels", "label_key"}),
    "destinations": frozenset({
        "count", "values", "labels", "label_key",
        "route_key", "audio_route_key", "route", "lock_key",
    }),
}

#: The keys one written-out entry may carry, per axis.
_ENTRY_KEYS = {"sources": SOURCE_KEYS, "destinations": DESTINATION_KEYS}

#: What a preset button is: a caption and the macro it runs (the panel's
#: modules/matrix.js reads exactly these two).
_PRESET_KEYS = frozenset({"name", "macro"})

#: The matrix_config keys that are simply on or off.
_FLAG_KEYS = ("audio_follow_video", "show_lock", "show_mute")


def _type_name(value: Any) -> str:
    """What a wrong value IS, in words an author recognises."""
    if isinstance(value, bool):
        return "true/false"
    if isinstance(value, Mapping):
        return "an object"
    if isinstance(value, str):
        return "text"
    if isinstance(value, int | float):
        return "a number"
    if isinstance(value, Sequence):
        return "a list"
    return "nothing" if value is None else type(value).__name__


def _unknown(keys: Any, allowed: frozenset[str]) -> list[str]:
    return sorted(str(k) for k in keys if str(k) not in allowed)


def _generator_problems(spec: Mapping[str, Any], axis: str, where: str) -> list[str]:
    """One axis written as a generator."""
    problems: list[str] = []
    stray = _unknown(spec, GENERATOR_KEYS)
    if stray:
        problems.append(
            f"{where}.{axis} is a generator, so it may only say "
            f"{', '.join(sorted(GENERATOR_KEYS))} -- not {', '.join(repr(s) for s in stray)}. "
            f"A count goes inside 'from'.",
        )
    source = spec.get("from")
    if "from" in spec and not isinstance(source, Mapping):
        problems.append(
            f"{where}.{axis}.from must be an object saying what to generate, "
            f"not {_type_name(source)}.",
        )
    elif isinstance(source, Mapping):
        stray = _unknown(source, _GENERATOR_FROM_KEYS[axis])
        if stray:
            problems.append(
                f"{where}.{axis}.from sets {', '.join(repr(s) for s in stray)}, which "
                f"nothing expands. It may say "
                f"{', '.join(sorted(_GENERATOR_FROM_KEYS[axis]))}.",
            )
        if "count" in source and not isinstance(source["count"], int | str):
            problems.append(
                f"{where}.{axis}.from.count must be a whole number, "
                f"not {_type_name(source['count'])}.",
            )
        for key in ("values", "labels", "route"):
            value = source.get(key)
            if key in source and (
                not isinstance(value, Sequence) or isinstance(value, str | bytes)
            ):
                problems.append(
                    f"{where}.{axis}.from.{key} must be a list, not {_type_name(value)}.",
                )
    exclude = spec.get("exclude")
    if "exclude" in spec and (
        not isinstance(exclude, Sequence) or isinstance(exclude, str | bytes)
    ):
        problems.append(
            f"{where}.{axis}.exclude must be a list of the values to leave out, "
            f"not {_type_name(exclude)}.",
        )
    overrides = spec.get("overrides")
    if "overrides" in spec and not isinstance(overrides, Mapping):
        problems.append(
            f"{where}.{axis}.overrides must be an object keyed by value, "
            f"not {_type_name(overrides)}.",
        )
    elif isinstance(overrides, Mapping):
        for key, value in overrides.items():
            if not isinstance(value, Mapping):
                problems.append(
                    f"{where}.{axis}.overrides['{key}'] must be an object of the "
                    f"fields to change, not {_type_name(value)}.",
                )
            else:
                stray = _unknown(value, _ENTRY_KEYS[axis] - {"value"})
                if stray:
                    problems.append(
                        f"{where}.{axis}.overrides['{key}'] sets "
                        f"{', '.join(repr(s) for s in stray)}, which a "
                        f"{axis[:-1]} does not have.",
                    )
    return problems


def _entry_problems(entry: Any, axis: str, position: int, where: str) -> list[str]:
    """One written-out entry."""
    at = f"{where}.{axis}[{position}]"
    if isinstance(entry, str | int | float) and not isinstance(entry, bool):
        return []
    if not isinstance(entry, Mapping):
        return [
            f"{at} must be an entry object or a bare value, not {_type_name(entry)} -- "
            f"and an entry the renderer cannot read is dropped, so the list draws "
            f"shorter than it was written.",
        ]
    problems: list[str] = []
    if "value" not in entry:
        problems.append(
            f"{at} has no 'value', so it is dropped and the list draws one entry "
            f"shorter. A value is whatever the device reports and accepts for it "
            f"(a port number, a name, an address).",
        )
    elif isinstance(entry["value"], bool) or not isinstance(
        entry["value"], str | int | float,
    ):
        problems.append(
            f"{at}.value must be a number or text, not {_type_name(entry['value'])}.",
        )
    stray = _unknown(entry, _ENTRY_KEYS[axis])
    if stray:
        problems.append(
            f"{at} sets {', '.join(repr(s) for s in stray)}, which a {axis[:-1]} "
            f"does not have. It may say {', '.join(sorted(_ENTRY_KEYS[axis]))}.",
        )
    if "route" in entry and not isinstance(entry["route"], list):
        problems.append(
            f"{at}.route must be a list of actions (an empty list makes the row "
            f"deliberately do nothing), not {_type_name(entry['route'])}.",
        )
    if "report_value" in entry and (
        isinstance(entry["report_value"], bool)
        or not isinstance(entry["report_value"], str | int | float)
    ):
        problems.append(
            f"{at}.report_value must be a number or text -- it is what the device "
            f"calls this source when it reports one -- not "
            f"{_type_name(entry['report_value'])}.",
        )
    return problems


def matrix_config_problems(
    config: Any, *, where: str = "matrix_config",
) -> list[str]:
    """Everything wrong with a matrix_config, said one sentence at a time.

    Empty for a config that will draw what it says. Every problem here is one
    the renderer answers by drawing LESS than was written and saying nothing:
    the point of the check is that silence.

    Deliberately not a check of what the values MEAN -- whether a route key
    names a real device, whether two entries collide, whether an axis came out
    empty. Those need the project or the driver registry and are the page
    review's, which warns rather than refuses because they are judgement calls.
    This one is structure, and structure is answerable without asking anybody.
    """
    if config is None:
        return []
    if not isinstance(config, Mapping):
        return [f"{where} must be an object, not {_type_name(config)}."]

    problems: list[str] = []
    for axis in ("sources", "destinations"):
        if axis not in config:
            continue
        spec = config[axis]
        if isinstance(spec, Mapping):
            problems.extend(_generator_problems(spec, axis, where))
        elif isinstance(spec, Sequence) and not isinstance(spec, str | bytes):
            for position, entry in enumerate(spec):
                problems.extend(_entry_problems(entry, axis, position, where))
        else:
            problems.append(
                f"{where}.{axis} must be a list of entries or a generator object, "
                f"not {_type_name(spec)}.",
            )

    for flag in _FLAG_KEYS:
        if flag in config and not isinstance(config[flag], bool):
            problems.append(
                f"{where}.{flag} must be true or false, not {_type_name(config[flag])}.",
            )

    presets = config.get("presets")
    if "presets" in config and (
        not isinstance(presets, Sequence) or isinstance(presets, str | bytes)
    ):
        problems.append(f"{where}.presets must be a list, not {_type_name(presets)}.")
    elif isinstance(presets, Sequence) and not isinstance(presets, str | bytes):
        for position, preset in enumerate(presets):
            at = f"{where}.presets[{position}]"
            if not isinstance(preset, Mapping):
                problems.append(
                    f"{at} must be an object with a name and the macro it runs, "
                    f"not {_type_name(preset)}.",
                )
                continue
            stray = _unknown(preset, _PRESET_KEYS)
            if stray:
                problems.append(
                    f"{at} sets {', '.join(repr(s) for s in stray)}; a preset button "
                    f"is a 'name' and the 'macro' it runs.",
                )
    return problems


def destination_for(config: Mapping[str, Any] | None, value: Any) -> dict[str, Any] | None:
    """The destination a panel just routed to, found by the value it sent.

    The panel sends the destination's own opaque ``value``, not a row index, so
    this is how the server finds whose ``route`` override to run. Matching goes
    through ``route_matches`` for the same reason the crosspoints do: a panel
    that read ``"2"`` off a dropdown and a project that wrote ``2`` are naming
    one destination.
    """
    rows = resolve_axis(config, "destinations")
    place = destination_place(rows, value)
    return None if place is None else rows[place]


def destination_place(rows: Sequence[Mapping[str, Any]], value: Any) -> int | None:
    """Where among the resolved destinations ``rows`` the one a route with
    ``value`` reaches is: the first whose value matches (``destination_for``).
    A later row with the same value is never routed to. The Builder's twin is
    ``matrixDestinationPlace`` (``matrixModel.ts``)."""
    return next(
        (place for place, entry in enumerate(rows) if route_matches(entry.get("value"), value)), None,
    )


def resolve_element(element: Any) -> None:
    """Expand one element's matrix config in place, if it is a matrix.

    Takes a plain dict (an already-dumped element) because this runs on the way
    OUT to a renderer, never on the project the Builder edits -- resolving what
    an author is editing would materialise their generator into a list on the
    next save, and the terse form is the point of having one.
    """
    if not isinstance(element, dict) or element.get("type") != "matrix":
        return
    element["matrix_config"] = resolve_matrix_config(element.get("matrix_config"))


def resolve_ui(ui: Any) -> Any:
    """A dumped UI definition with every matrix element resolved.

    Mutates and returns the dict it is given; callers hand it a fresh
    ``model_dump`` rather than the live project.
    """
    if not isinstance(ui, dict):
        return ui
    for page in ui.get("pages") or ():
        if isinstance(page, dict):
            for element in page.get("elements") or ():
                resolve_element(element)
    for element in ui.get("master_elements") or ():
        resolve_element(element)
    return ui
