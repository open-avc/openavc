"""THE shape rule for a driver definition: whether each value the contract
declares is the kind of value it declares, read off ``spec.FIELDS`` and
``spec.DEFS`` and nothing else.

``ShapeWalk`` follows the definition through the registry the published
schema is generated from, and at each value it reaches it judges:

* its kind (``type``: a string, an integer, a number, a boolean, a mapping, a
  list), an integer written ``5.0`` passing as one, as the schema passes it;
* a number its kind takes that is no usable number (``usable_number``: an
  infinity, NaN, or an integer too large for a float), which the schema takes
  and no reader can use;
* a fixed set of values (``enum``, ``const``), naming the set; a value only a
  Python driver may use (``python_enum``) is named as needing one;
* the keys a mapping must carry (``required``); the definition's own
  required fields are the definition walk's to name;
* a text's pattern (``pattern``), in words of its own
  (``PATTERN_SENTENCES``), never the pattern itself; the driver's ``id`` is
  its own rule's (``driver_id``), which lets an id the library already
  serves keep its name;
* a number's range (``min``, ``max``, ``emin``), a text's length
  (``min_len``), a list's and a mapping's count of entries (``min_items``,
  ``min_props``) and the names a mapping's keys may take (``prop_names``),
  each only of a value of the kind it bounds, as the schema reads it;
* the forms a value may take (``one_of`` / ``any_of``): a value one form
  takes passes, a value of a kind no form takes is told the kinds, and a
  value of a kind several forms take that none passes is told so in one
  sentence. A choice of keys alone (one of ``when``, ``query_for``,
  ``when_state``) is named as that choice. Forms told apart by one key each
  pins to a value of its own (a simulator control's ``type``) judge a
  mapping by the form that key names, and a name no form has is refused
  naming the ones there are.

What it leaves to the definition walk's own checks and to the catalog's
schema run: a text's ``format`` (which the catalog's schema run does not
judge either), the negative and raw rules (``not_``, ``raw``), and a key the
contract does not declare (``unknown_key_errors``).
The ``discovery:`` block is not walked at all (``LEFT_FIELDS``), here or by
the unknown-key walk (``avcdriver_semantic.unknown_key_errors``): its reader
(``discovery_block``) judges it at every door, honouring the block's
``requires:`` gate, so its sentences are that reader's.
``tests/test_shape_walk.py`` holds it to the published schema: it never
refuses a value the schema takes, a number no reader can use apart, and
every refusal of the schema it does not make is of one of those kinds.

It reads the definition as handed to it; the null-as-absent read
(``spec.without_null_sections``) comes first, in the caller. A refusal is a
place (``commands.power.params.level.type``, ``responses[2]``) and a
sentence that opens with that place, so the walk's tags and the published
schema's paths are one spelling.

Purity contract: standard library plus ``spec`` and ``usable_number``, like every module the
definition walk imports; vendored into openavc-drivers and openavc-sdk with
it.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any

from openavc.drivers.spec import (
    CAPTURE_GROUP_PATTERN,
    CHILD_ID_SLOT_PATTERN,
    CHILD_TYPE_NAME_PATTERN,
    DEFS,
    DRIVER_ID_PATTERN,
    FIELDS,
    FILE_EXTENSION_PATTERN,
    OSC_ADDRESS_PATTERN,
    PLATFORM_VERSION_PATTERN,
    SEMVER_PATTERN,
    TAG_PATTERN,
    URL_PATTERN,
)
from openavc.drivers.usable_number import is_unusable_number

# How each JSON kind is named in a sentence, in the words the definition
# walk's own messages use.
_KIND_WORDS: dict[str, str] = {
    "string": "a string",
    "integer": "an integer",
    "number": "a number",
    "boolean": "a boolean (true or false)",
    "object": "a mapping",
    "array": "a list",
    "null": "empty",
}

_NODE_KINDS = ("one_of", "any_of")

# Top-level fields the walk leaves whole to another owner (the module
# docstring says which).
LEFT_FIELDS: tuple[str, ...] = ("discovery",)

# The registry keys the walk reads, and those it leaves to the definition
# walk's own checks, the catalog's schema run, the docs or the floors. Every
# key a registry node carries is in one of the two
# (``tests/test_shape_walk.py``), so a key the registry grows is placed here
# before it can go unjudged.
READ_KEYS = frozenset({
    "type", "enum", "python_enum", "const", "required", "fields", "extra",
    "items", "one_of", "any_of", "all_of", "ref", "any", "pattern", "min",
    "max", "emin", "min_len", "min_items", "min_props", "prop_names",
})
LEFT_KEYS = frozenset({
    "format", "not_", "raw", "doc", "req", "since",
    "since_values", "yaml_since_values", "since_with", "enhancement_since",
    "discovery_since", "discovery_since_forms",
})

# What a text that breaks each pattern the contract declares is told: what
# to write, never the pattern. ``tests/test_shape_walk.py`` fails a pattern
# the walk can reach that has no words here.
PATTERN_SENTENCES: dict[str, str] = {
    SEMVER_PATTERN: "must be a version written as three numbers, such as 1.0.0",
    URL_PATTERN: "must be a web address that starts with http:// or https://",
    PLATFORM_VERSION_PATTERN: "must be an OpenAVC release written as three numbers, such as 0.40.0",
    TAG_PATTERN: (
        "must be lowercase letters and digits, with a hyphen between words, such as video-wall"
    ),
    CHILD_TYPE_NAME_PATTERN: "this name cannot contain . * ? or [",
    CAPTURE_GROUP_PATTERN: "must be a capture group written as $1, $2 and so on",
    CHILD_ID_SLOT_PATTERN: "must contain {child_id}, where each child's id goes",
    FILE_EXTENSION_PATTERN: "must be a file ending that starts with a dot, such as .bin",
    OSC_ADDRESS_PATTERN: "must start with /",
}

# Patterns another rule owns. The driver's id is judged by ``driver_id``,
# which the author's doors ask unless the save keeps an id the library
# already serves (``check_driver_definition``'s ``keeps_id``).
LEFT_PATTERNS = frozenset({DRIVER_ID_PATTERN})


def _is_text(value: Any) -> bool:
    return isinstance(value, str)


def _is_boolean(value: Any) -> bool:
    return isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_integer(value: Any) -> bool:
    return _is_number(value) and (isinstance(value, int) or value.is_integer())


def _is_mapping(value: Any) -> bool:
    return isinstance(value, dict)


def _is_list(value: Any) -> bool:
    return isinstance(value, list)


def _is_null(value: Any) -> bool:
    return value is None


def _anything(value: Any) -> bool:
    return True


# How the published schema reads each JSON kind: a boolean is never a number,
# and ``5.0`` is an integer.
_KIND_TESTS = {
    "string": _is_text,
    "boolean": _is_boolean,
    "integer": _is_integer,
    "number": _is_number,
    "object": _is_mapping,
    "array": _is_list,
    "null": _is_null,
}

# Which value set each tier of driver is held to.
_TIER_ENUM = {"python": "python_enum"}

# What to say about the commonest wrong kinds: (the kind wanted, the kinds
# found, what to do). A single entry written where a list belongs, and a YAML
# word or number where text belongs.
_HINTS = (
    ("array", (str, dict), "; write a single entry as a one-item list"),
    ("string", (bool, int, float), "; put it in quotes"),
)


# What is said of a value of a number kind that is no usable number
# (``usable_number``): the schema's kinds take an infinity, NaN and an integer
# past a float as numbers, and no reader can use one.
UNUSABLE_NUMBER_SENTENCES = {
    "nan": "must be a number; .nan is not one",
    "inf": "must be a finite number, not .inf",
    "-inf": "must be a finite number, not -.inf",
    "too_large": "must be a number no larger than about 1.8e308",
}


def _unusable_number_sentence(value: Any) -> str:
    if isinstance(value, int):
        return UNUSABLE_NUMBER_SENTENCES["too_large"]
    if math.isnan(value):
        return UNUSABLE_NUMBER_SENTENCES["nan"]
    return UNUSABLE_NUMBER_SENTENCES["inf" if value > 0 else "-inf"]


def _is_unusable_number(kinds: tuple[str, ...], value: Any) -> bool:
    """A value a number kind takes that no reader can use."""
    numeric = "number" in kinds or "integer" in kinds
    return numeric and is_unusable_number(value)


def kind_fits(kind: str, value: Any) -> bool:
    """Whether ``value`` is of the JSON kind ``kind``, as the published
    schema reads it."""
    return _KIND_TESTS.get(kind, _anything)(value)


def _kinds(node: dict[str, Any]) -> tuple[str, ...]:
    declared = node.get("type") or ()
    return (declared,) if isinstance(declared, str) else tuple(declared)


def _names_a_ref(node: Any) -> bool:
    return isinstance(node, dict) and "ref" in node


def _resolved(node: Any) -> dict[str, Any]:
    """The registry node a reference names, followed until it names none."""
    for _ in range(32):
        if not _names_a_ref(node):
            break
        node = DEFS.get(node["ref"], {})
    return node if isinstance(node, dict) else {}


def _accepts_anything(node: dict[str, Any]) -> bool:
    return not node or node.get("any") is True


def _join(words: list[str], last: str = "or") -> str:
    if len(words) <= 1:
        return "".join(words)
    return f"{', '.join(words[:-1])} {last} {words[-1]}"


def _shown(value: Any) -> str:
    return f"'{value}'" if isinstance(value, str) else repr(value)


def _at(loc: str) -> str:
    return f"{loc}: " if loc else ""


def _inside(loc: str, key: Any) -> str:
    return f"{loc}.{key}" if loc else str(key)


class ShapeWalk:
    """One definition's values held to the kinds the registry declares.

    ``refusals`` is every place refused, with its sentence, in the order the
    registry declares the places: a value refused for its kind is not
    descended, so one wrong value is one sentence. ``tier`` is the driver's
    form ("yaml" or "python"); it decides which value set a field with a
    wider Python set (``python_enum``) is held to.
    """

    def __init__(self, tier: str = "yaml") -> None:
        self.tier = tier
        self.refusals: list[tuple[str, str]] = []

    def walk_definition(self, definition: dict[str, Any]) -> list[tuple[str, str]]:
        """Each top-level field the definition carries, against its node."""
        for name in [n for n in FIELDS if n in definition and n not in LEFT_FIELDS]:
            self.walk(FIELDS[name], definition[name], name)
        return self.refusals

    def walk(self, node: Any, value: Any, loc: str) -> None:
        """``value`` at ``loc`` against ``node``: judged, then descended."""
        node = _resolved(node)
        if _accepts_anything(node) or not self._judged(node, value, loc):
            return
        self._descend(node, value, loc)

    def refuses(self, node: Any, value: Any) -> bool:
        """Whether ``node`` refuses ``value`` anywhere (this walk's list is
        used for the answer)."""
        self.walk(node, value, "")
        return bool(self.refusals)

    def _refuse(self, loc: str, sentence: str) -> None:
        self.refusals.append((loc, f"{_at(loc)}{sentence}"))

    def _judged(self, node: dict[str, Any], value: Any, loc: str) -> bool:
        """The value's kind, then its value set, then its forms: the first
        that refuses says so, and nothing after it is asked."""
        checks = (
            self._fits_kind, self._is_usable, self._fits_const, self._fits_enum,
            self._fits_bounds, self._fits_forms,
        )
        return all(check(node, value, loc) for check in checks)

    def _descend(self, node: dict[str, Any], value: Any, loc: str) -> None:
        for part in node.get("all_of") or ():
            self.walk(part, value, loc)
        if isinstance(value, dict):
            self._mapping(node, value, loc)
        elif isinstance(value, list):
            self._entries(node.get("items"), value, loc)

    def _entries(self, item: Any, value: list[Any], loc: str) -> None:
        if item is None:
            return
        for i, entry in enumerate(value):
            self.walk(item, entry, f"{loc}[{i}]")

    def _fits_kind(self, node: dict[str, Any], value: Any, loc: str) -> bool:
        kinds = _kinds(node)
        if not kinds or any(kind_fits(kind, value) for kind in kinds):
            return True
        self._refuse(loc, f"must be {_kind_words(node, kinds)}{_hint(kinds, value)}")
        return False

    def _is_usable(self, node: dict[str, Any], value: Any, loc: str) -> bool:
        """A number the field's kind takes is also one a reader can use."""
        if not _is_unusable_number(_kinds(node), value):
            return True
        self._refuse(loc, _unusable_number_sentence(value))
        return False

    def _fits_const(self, node: dict[str, Any], value: Any, loc: str) -> bool:
        if "const" not in node or node["const"] == value:
            return True
        self._refuse(loc, f"must be {_shown(node['const'])}")
        return False

    def _fits_enum(self, node: dict[str, Any], value: Any, loc: str) -> bool:
        if "enum" not in node:
            return True
        allowed = node.get(_TIER_ENUM.get(self.tier, "enum"), node["enum"])
        if _in_set(value, allowed):
            return True
        self._refuse(loc, _enum_sentence(node, allowed, value))
        return False

    def _fits_bounds(self, node: dict[str, Any], value: Any, loc: str) -> bool:
        """A text's pattern and length, a number's range, a list's or a
        mapping's count of entries: each asked only of a value of the kind
        it bounds."""
        sentence = _bounds_sentence(node, value)
        if sentence is None:
            return True
        self._refuse(loc, sentence)
        return False

    def _fits_forms(self, node: dict[str, Any], value: Any, loc: str) -> bool:
        return all(self._fits_a_form(node[k], value, loc) for k in _NODE_KINDS if k in node)

    def _fits_a_form(self, forms: tuple[Any, ...], value: Any, loc: str) -> bool:
        """A value the node lets take one of several forms: it passes when one
        form takes it whole; otherwise the sentence that says the most."""
        resolved = [_resolved(form) for form in forms]
        if all(_keys_only(form) for form in resolved):
            return self._carries_one_of(resolved, value, loc)
        tag = _tag_of(resolved)
        if tag is not None and isinstance(value, dict):
            return self._fits_tagged_form(resolved, tag, value, loc)
        if any(not ShapeWalk(self.tier).refuses(form, value) for form in resolved):
            return True
        self._no_form_takes(resolved, value, loc)
        return False

    def _no_form_takes(self, forms: list[dict[str, Any]], value: Any, loc: str) -> None:
        """Said through the one form of the value's kind when there is one,
        or the one form whose required keys a mapping carries (an
        ``on_connect`` entry holding ``address`` is its OSC message)."""
        by_kind = [form for form in forms if _form_takes_kind(form, value)]
        carried = [form for form in by_kind if _carries_required(form, value)]
        if len(by_kind) > 1 and len(carried) == 1:
            by_kind = carried
        if len(by_kind) == 1:
            self.walk(by_kind[0], value, loc)
            return
        self._refuse(loc, _no_form_sentence(forms, by_kind, value))

    def _fits_tagged_form(
        self, forms: list[dict[str, Any]], tag: str, value: dict[Any, Any], loc: str,
    ) -> bool:
        """A mapping whose ``tag`` names its form: judged by that form, or
        refused naming the forms there are."""
        before = len(self.refusals)
        names = [form["fields"][tag]["const"] for form in forms]
        if tag not in value:
            self._refuse(loc, f"missing required '{tag}'")
        elif not _in_set(value[tag], names):
            named = _join([_shown(name) for name in names])
            self._refuse(_inside(loc, tag), f"must be {named}, not {_shown(value[tag])}")
        else:
            self.walk(forms[names.index(value[tag])], value, loc)
        return len(self.refusals) == before

    def _carries_one_of(self, forms: list[dict[str, Any]], value: Any, loc: str) -> bool:
        if not isinstance(value, dict):
            return True
        choices = [key for form in forms for key in form["required"]]
        if any(key in value for key in choices):
            return True
        self._refuse(loc, f"needs one of {_join([repr(k) for k in choices])}")
        return False

    def _mapping(self, node: dict[str, Any], value: dict[Any, Any], loc: str) -> None:
        # Never asked of the definition itself (``walk_definition`` reads its
        # fields), whose required fields the definition walk names.
        for key in [k for k in node.get("required") or () if k not in value]:
            self._refuse(loc, f"missing required '{key}'")
        self._key_names(node.get("prop_names"), value, loc)
        fields = node.get("fields") or {}
        for key in [k for k in fields if k in value]:
            self.walk(fields[key], value[key], _inside(loc, key))
        self._extra(node.get("extra"), fields, value, loc)

    def _key_names(self, names: Any, value: dict[Any, Any], loc: str) -> None:
        """Each key's name against the node its names are declared by, said
        at the key's own place."""
        if not isinstance(names, dict):
            return
        for key in value:
            self.walk(names, key, _inside(loc, key))

    def _extra(self, extra: Any, fields: dict[str, Any], value: dict[Any, Any], loc: str) -> None:
        """The keys a block of author-chosen names holds, each against the
        node its values are declared by."""
        if not isinstance(extra, dict):
            return
        for key in [k for k in value if k not in fields]:
            self.walk(extra, value[key], _inside(loc, key))


def _kind_words(node: dict[str, Any], kinds: tuple[str, ...]) -> str:
    """What the value must be: its kinds, or a mapping with the keys it has
    to carry."""
    required = list(node.get("required") or ())
    if kinds != ("object",) or not required:
        return _join([_KIND_WORDS.get(k, k) for k in kinds])
    return f"a mapping with {_join(required, 'and')}"


def _bounds_sentence(node: dict[str, Any], value: Any) -> str | None:
    """What a value outside the node's bounds is told, or None when it is
    inside them (or of a kind they do not bound)."""
    if isinstance(value, str):
        return _text_sentence(node, value)
    if _is_number(value):
        return _range_sentence(node, value)
    if isinstance(value, (list, dict)) and len(value) < node.get(_COUNTS[type(value)], 0):
        return _count_sentence(type(value), node[_COUNTS[type(value)]])
    return None


# The key that bounds each kind's count of entries.
_COUNTS = {list: "min_items", dict: "min_props"}


def _text_sentence(node: dict[str, Any], value: str) -> str | None:
    least = node.get("min_len", 0)
    if len(value) < least:
        return "must not be empty" if least == 1 else f"must be at least {least} characters long"
    pattern = node.get("pattern")
    if _pattern_holds(pattern, value):
        return None
    return PATTERN_SENTENCES.get(pattern, "is not written the way this field takes")


def _pattern_holds(pattern: str | None, value: str) -> bool:
    """Whether ``value`` matches ``pattern`` as the schema reads it (found
    anywhere in the text); a field with no pattern, or one another rule
    owns, holds."""
    if pattern is None or pattern in LEFT_PATTERNS:
        return True
    return re.search(_schema_regex(pattern), value) is not None


def _schema_regex(pattern: str) -> str:
    """``pattern`` as JSON Schema reads it: a closing ``$`` is the end of the
    text, where Python's also matches before a final newline."""
    body = pattern[:-1]
    escapes = len(body) - len(body.rstrip("\\"))
    if pattern.endswith("$") and escapes % 2 == 0:
        return body + r"\Z"
    return pattern


def _range_sentence(node: dict[str, Any], value: float) -> str | None:
    low, high, above = node.get("min"), node.get("max"), node.get("emin")
    if _in_range(value, low, high, above):
        return None
    return f"must be {_range_words(low, high, above)}, not {_number_words(value)}"


def _in_range(value: float, low: Any, high: Any, above: Any) -> bool:
    """Whether ``value`` is at least ``low``, at most ``high`` and more
    than ``above``, each bound that is declared."""
    bounds = ((low, lambda b: value >= b), (high, lambda b: value <= b), (above, lambda b: value > b))
    return all(bound is None or holds(bound) for bound, holds in bounds)


def _range_words(low: Any, high: Any, above: Any) -> str:
    """The range a number must fall in, in words."""
    lower = (
        f"more than {_number_words(above)}" if above is not None
        else f"at least {_number_words(low)}" if low is not None else None
    )
    if high is None:
        return str(lower)
    if lower is None:
        return f"no more than {_number_words(high)}"
    if above is None:
        return f"from {_number_words(low)} to {_number_words(high)}"
    return f"{lower} and no more than {_number_words(high)}"


def _number_words(value: Any) -> str:
    """A number as an author wrote it: a whole one without a decimal point."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _count_sentence(kind: type, least: int) -> str:
    if kind is list:
        return "must list at least one entry" if least == 1 else f"must list at least {least} entries"
    return "must not be empty" if least == 1 else f"must hold at least {least} entries"


def _enum_sentence(node: dict[str, Any], allowed: Any, value: Any) -> str:
    named = _join([_shown(v) for v in allowed])
    if _in_set(value, node.get("python_enum") or ()):
        return f"{_shown(value)} needs a Python driver; a YAML driver takes {named}"
    return f"must be {named}, not {_shown(value)}"


def _no_form_sentence(forms: list[dict[str, Any]], by_kind: list[Any], value: Any) -> str:
    if by_kind:
        return "is not in any of the forms it can take"
    kinds = _form_kinds(forms)
    return f"must be {_join([_KIND_WORDS.get(k, k) for k in kinds])}{_hint(kinds, value)}"


def _in_set(value: Any, allowed: Any) -> bool:
    """Membership as the schema reads it: by value, and never a boolean for a
    number or a number for a boolean."""
    return any(v == value and isinstance(v, bool) == isinstance(value, bool) for v in allowed)


def _keys_only(node: dict[str, Any]) -> bool:
    """A form that only says which keys must be there."""
    return set(node) == {"required"}


def _tag_of(forms: list[dict[str, Any]]) -> str | None:
    """The key every form pins to a value of its own (``const``), which names
    the form a mapping takes (a simulator control's ``type``); None when the
    forms are not told apart that way."""
    pinned = [
        {key for key, sub in (form.get("fields") or {}).items() if isinstance(sub, dict) and "const" in sub}
        for form in forms
    ]
    shared = set.intersection(*pinned) if pinned else set()
    for tag in sorted(shared):
        names = [form["fields"][tag]["const"] for form in forms]
        if len(set(map(repr, names))) == len(names):
            return tag
    return None


def _alternatives(form: dict[str, Any]) -> list[dict[str, Any]]:
    return [_resolved(f) for k in _NODE_KINDS for f in form.get(k, ())]


def _kinds_of_form(form: dict[str, Any]) -> tuple[str, ...]:
    return _kinds(form) or tuple(_form_kinds(_alternatives(form)))


def _form_kinds(forms: list[dict[str, Any]]) -> list[str]:
    """Every kind the forms take, each once, in order."""
    return list(dict.fromkeys(kind for form in forms for kind in _kinds_of_form(form)))


def _carries_required(form: dict[str, Any], value: Any) -> bool:
    """A mapping holding every key the form requires (one requiring none
    is carried by any mapping)."""
    return isinstance(value, dict) and all(key in value for key in form.get("required") or ())


def _form_takes_kind(form: dict[str, Any], value: Any) -> bool:
    kinds = _form_kinds([form])
    return not kinds or any(kind_fits(kind, value) for kind in kinds)


def _hint_applies(kinds: Any, kind: str, found: tuple[type, ...], value: Any) -> bool:
    if kind not in kinds or "number" in kinds:
        return False
    return isinstance(value, found)


def _hint(kinds: tuple[str, ...] | list[str], value: Any) -> str:
    """What to do about the commonest wrong kinds (``_HINTS``)."""
    for kind, found, hint in _HINTS:
        if _hint_applies(kinds, kind, found, value):
            return hint
    return ""


def _within(inner: str, outer: str) -> bool:
    return inner == outer or inner.startswith((outer + ".", outer + "["))


def _named_in(message: str, path: str) -> bool:
    """Whether ``message`` names each part of ``path``, a refusal's place
    inside the one the message is tagged with (``params.level.label``): the
    field, and the name of the entry holding it. An entry of a list is named
    by its place (``args[2]``) or by the list alone, and one of a value map by
    the map. ``params`` is not asked for (a message says "param 'level'")."""
    path = _VALUE_MAP.sub(r"\1", path)
    parts = [part for part in path.split(".") if part != "params"]
    return all(_part_named(message, *_INDEXED.match(part).groups()) for part in parts)


#: A value map in a place, and the author's key inside it.
_VALUE_MAP = re.compile(r"(\bmap)\..*")

#: One part of a place: a name, and the entry's index when it is a list's.
_INDEXED = re.compile(r"([^\[]*)((?:\[\d+\])*)")


def _part_named(message: str, name: str, index: str) -> bool:
    indexed = re.escape(index)
    after = rf"(?:{indexed}|(?!\[\d))" if index else ""
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w){after}", message) is not None


def _speaks_for(place: str, message: str, loc: str) -> bool:
    """Whether a message tagged with ``place`` already says what is wrong at
    ``loc``: it is tagged with that place or one inside it, or with one
    holding it and names it. One that names another field of the same
    declaration (its ``scale``, where ``loc`` is its ``label``) does not."""
    if _within(place, loc):
        return True
    return _within(loc, place) and _named_in(message, loc[len(place):].lstrip("."))


def unsaid(
    refusals: list[tuple[str, str]], said: list[tuple[str, str]]
) -> list[tuple[str, str]]:
    """The refusals none of the messages in ``said``, each with its place,
    speaks for (``_speaks_for``)."""
    return [
        (loc, sentence) for loc, sentence in refusals
        if not any(_speaks_for(place, message, loc) for place, message in said)
    ]


def shape_refusals(definition: dict[str, Any], tier: str = "yaml") -> list[tuple[str, str]]:
    """Every place in ``definition`` whose value is not the kind the contract
    declares, with its sentence (``ShapeWalk``)."""
    return ShapeWalk(tier).walk_definition(definition)


def transport_refusal(value: Any, tier: str = "yaml") -> str | None:
    """THE sentence for a driver's ``transport`` that is none of the
    transports a driver of ``tier`` may name (``FIELDS["transport"]``: a YAML
    driver's ``enum``, a Python driver's ``python_enum``), naming them; None
    for one that is. A null or a blank value names none. The author's doors
    refuse with it and a load door names it, so it reads the same at both."""
    node = FIELDS["transport"]
    allowed = node["python_enum"] if tier == "python" else node["enum"]
    if _in_set(value, allowed):
        return None
    if value is None:
        named = _join([_shown(v) for v in allowed])
        return f"transport: must be {named}, not {'None' if tier == 'python' else 'null'}"
    return f"transport: {_enum_sentence(node if tier != 'python' else {}, allowed, value)}"


def section_shape(
    field: str, value: Any, judged: Callable[[str, Any], bool], tier: str = "yaml",
) -> list[str]:
    """``shape_of``'s sentences for one section a reader may not have seen
    whole (a Python driver's, read from its source). One of the wrong kind is
    said whatever it holds; a refusal inside it only when ``judged(field,
    value)`` says the reader saw all of it (``python_info``'s skip)."""
    refusals = shape_of(field, value, tier)
    if any(place == field for place, _ in refusals):
        return [message for _, message in refusals]
    if refusals and not judged(field, value):
        return []
    return [message for _, message in refusals]


def shape_of(field: str, value: Any, tier: str = "yaml") -> list[tuple[str, str]]:
    """The refusals of one top-level field's ``value`` (none for a field the
    contract does not declare)."""
    walk = ShapeWalk(tier)
    if field in FIELDS:
        walk.walk(FIELDS[field], value, field)
    return walk.refusals
