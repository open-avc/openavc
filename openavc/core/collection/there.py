"""What a device can be told to do and what it reports, by its driver, looked
up by what a name says (``core/collection/alike``).

:class:`Setting` is one setting of a command, or one thing reported, as a
driver declares it; what a collection keeps of the driver it was saved with
(``CommandInfo``, ``SettingInfo``) reads as the same.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Any, NamedTuple

from openavc.core.collection.alike import Named, is_same_value, said, the_same
from openavc.core.collection.file import CommandInfo, DeviceRole, SettingInfo
from openavc.core.collection.names import Shape
from openavc.core.collection.told import as_text
from openavc.core.condition_eval import same_value
from openavc.drivers.command_model import read_command
from openavc.drivers.listed_values import listed_values
from openavc.drivers.param_labels import readable_key
from openavc.drivers.spec import CHILD_RESERVED_PROPS, NUMERIC_TYPES, PLATFORM_DEVICE_KEYS
from openavc.drivers.truth_words import read_truth
from openavc.drivers.usable_number import usable_number
from openavc.ui.live_names import name_variable
from openavc.ui.matrix_inference import declared_routes


class Listed(NamedTuple):
    """One value a setting takes, as it is sent, and its label, empty when the
    driver gives it none."""

    value: Any
    label: str = ""

    @property
    def text(self) -> str:
        return as_text(self.value)

    @property
    def called(self) -> str:
        return self.label or self.text

    @property
    def is_plain_number(self) -> bool:
        """Whether it is a number that means itself, and no code of the device's own."""
        return not self.label and usable_number(self.text) is not None


ON_OR_OFF = (Listed(True, "On"), Listed(False, "Off"))


@dataclass(frozen=True)
class Setting:
    id: str
    label: str = ""
    type: str = ""
    low: float | None = None
    high: float | None = None
    #: The values it takes and no other. Of a saved one, those that were used.
    values: tuple[Listed, ...] = ()
    is_listed: bool = False
    is_required: bool = False
    child_type: str = ""
    #: Whether it is what a child entity is called.
    names_it: bool = False

    @classmethod
    def declared(cls, id_: str, definition: Any, child_type: str = "") -> Setting:
        held = definition if isinstance(definition, Mapping) else {}
        type_ = str(held.get("type") or "")
        found = tuple(Listed(one["value"], _own(one["label"], one["value"])) for one in listed_values(held))
        return cls(
            id_, _own(held.get("label"), ""), type_, _number(held.get("min")), _number(held.get("max")),
            ON_OR_OFF if type_ == "boolean" else found, bool(found) or type_ == "boolean", bool(held.get("required")), child_type,
        )

    @classmethod
    def saved(cls, id_: str, info: SettingInfo, child_type: str = "") -> Setting:
        values = tuple(Listed(value, label) for value, label in info.values.items())
        return cls(
            id_, info.label, info.type, info.min, info.max, ON_OR_OFF if info.type == "boolean" else values,
            info.listed, child_type=child_type, names_it=info.names_it,
        )

    @classmethod
    def of(cls, role: DeviceRole, reading: str) -> Setting:
        """Something a device reported, as a collection keeps it, a child
        entity's (``zone.*.level``) by its own name."""
        return cls.saved(reading.rpartition(".*.")[2], role.reading_info.get(reading, SettingInfo()))

    @property
    def named(self) -> Named:
        return Named(self.id, self.label)

    @property
    def called(self) -> str:
        return self.label or readable_key(self.id)

    @property
    def is_number(self) -> bool:
        return self.type in NUMERIC_TYPES and not self.is_listed

    @property
    def is_any_text(self) -> bool:
        """Whether nothing says which values it has."""
        return not self.is_listed and not self.is_number

    @property
    def has_codes(self) -> bool:
        """Whether it is given one of the values it lists, just as it is written."""
        return self.is_listed and self.type != "boolean"

    @property
    def sort(self) -> str:
        """Whether it is a number or one of some words, empty where its driver does not say."""
        return "number" if self.is_number else "word" if self.is_listed else ""

    def takes(self, value: Any) -> bool:
        """Whether a value is one of those it lists, as a condition compares it."""
        return any(same_value(one.value, value) or one.text == as_text(value) for one in self.values)

    def can_be(self, value: Any) -> bool:
        """Whether it is ever a value, as far as its driver says."""
        if self.is_number:
            return usable_number(value) is not None or isinstance(value, bool)
        return not self.is_listed or self.takes(value)

    def lists(self, text: str) -> bool:
        return any(one.text == text for one in self.values)

    def value(self, text: str) -> Listed:
        """One of its values by its text, or any other as it is."""
        return next((one for one in self.values if one.text == text), Listed(text))

    def the_one(self, meant: Listed) -> Listed | None:
        """The one of its values that says the same as another driver's."""
        mine = {one.text: one for one in self.values}
        found = the_same(Named(meant.text, meant.label), (Named(id_, one.label) for id_, one in mine.items()), is_same_value)
        return mine.get(found) or self._by_truth(meant)

    def _by_truth(self, meant: Listed) -> Listed | None:
        """On or off, whatever word it has for it, where one side is a boolean."""
        if self.type != "boolean" and not isinstance(meant.value, bool):
            return None
        truth = _truth(meant)
        same = [one for one in self.values if truth is not None and _truth(one) == truth]
        return same[0] if len(same) == 1 else None


def _truth(one: Listed) -> bool | None:
    """On or off, by a word: a number is a code of the device's own."""
    words = [word for word in (one.value, one.label) if isinstance(word, (bool, str)) and not str(word).strip().isdecimal()]
    return next((truth for word in words if (truth := read_truth(word)) is not None), None)


def _own(label: Any, value: Any) -> str:
    """A label a driver gives, empty for one that only repeats the value."""
    return label.strip() if isinstance(label, str) and label.strip() != str(value) else ""


def _number(value: Any) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


@dataclass(frozen=True)
class Command:
    """One command, and its settings by their ids."""

    id: str
    label: str = ""
    settings: Mapping[str, Setting] = field(default_factory=dict)
    #: Its settings as the driver declares them, empty for a saved one.
    defined: Mapping[str, Any] = field(default_factory=dict)
    #: Whether its driver has a person asked before they send it by hand, or says it restarts the device.
    asks_first: bool = False
    #: What it changes, as declared: each reading, with the value or ``{setting}`` it is set to.
    sets: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def saved(cls, id_: str, info: CommandInfo, children: Mapping[str, str], given: Iterable[str]) -> Command:
        """One as a collection keeps it, with each setting it is given."""
        empty = SettingInfo()
        return cls(id_, info.label, {
            name: Setting.saved(name, info.settings.get(name, empty), children.get(name, "")) for name in given
        }, sets=info.sets)

    @property
    def named(self) -> Named:
        return Named(self.id, self.label)

    @property
    def called(self) -> str:
        return self.label or readable_key(self.id)


class There:
    """One device in the project."""

    def __init__(self, name: str, info: Mapping[str, Any]) -> None:
        self.name, self._info = name, info
        self.driver_name = str(info.get("name") or "")
        self._commands: dict[str, Command] = {}

    # --- Commands ---

    @cached_property
    def shape(self) -> Shape:
        return Shape.of(self.defined, self.child_types, declared_routes(self._info))

    @property
    def defined(self) -> Mapping[str, Any]:
        """The commands as the driver declares them."""
        return self._info.get("commands") or {}

    @property
    def child_types(self) -> Mapping[str, Any]:
        return self._info.get("child_entity_types") or {}

    def command(self, id_: str) -> Command:
        if id_ not in self._commands:
            held = _held(self.defined.get(id_))
            children, params = self.shape.child_params.get(id_, {}), _held(held.get("params"))
            settings = {name: Setting.declared(name, one, children.get(name, "")) for name, one in params.items()}
            self._commands[id_] = Command(
                id_, _own(held.get("label"), ""), settings, params, read_command(id_, held).asks_first,
                dict(self._sets(held, settings.values())),
            )
        return self._commands[id_]

    def _sets(self, held: Mapping[str, Any], settings: Iterable[Setting]) -> Iterator[tuple[str, Any]]:
        """What a command changes: of the only child entity it is given, or of the device."""
        types = [one.child_type for one in settings if one.child_type]
        for name, value in _held(held.get("sets")).items():
            of_child = f"{types[0]}.*.{name}" if len(types) == 1 else ""
            yield of_child if of_child in self.readings else str(name), value

    @cached_property
    def commands(self) -> list[Command]:
        return [self.command(id_) for id_ in self.defined]

    @property
    def put_forward(self) -> list[str]:
        """The commands its driver puts forward on the device's own page."""
        held = self._info.get("quick_actions")
        return [id_ for id_ in held if isinstance(id_, str)] if isinstance(held, list) else []

    @cached_property
    def _called(self) -> _Index:
        return _Index(Named(id_, _own(_held(one).get("label"), "")) for id_, one in self.defined.items())

    def same_command(self, one: Named) -> Command | None:
        found = self._called.the_same(one)
        return self.command(found) if found else None

    # --- What it reports ---

    @cached_property
    def readings(self) -> dict[str, Setting]:
        """Its own, and each child entity's as ``zone.*.level``."""
        found = {id_: Setting.declared(id_, one) for id_, one in _held(self._info.get("state_variables")).items()}
        for type_, definition in self.child_types.items():
            its = _held(_held(definition).get("state_variables"))
            found |= {f"{type_}.*.{id_}": Setting.declared(id_, one) for id_, one in its.items()}
            name = self.name_reading(type_)
            if name in found:
                found[name] = replace(found[name], names_it=True)
        return found

    def name_reading(self, type_: str) -> str:
        """What a child entity of a type is called, as a reading: ``zone.*.name``."""
        return f"{type_}.*.{name_variable(_held(self.child_types.get(type_)))}"

    def has_reading(self, reading: str) -> bool:
        """Whether it reports one, what OpenAVC gives every device included."""
        type_, star, last = reading.partition(".*")
        if star:
            return type_ in self.child_types and (not last or last[1:] in CHILD_RESERVED_PROPS or reading in self.readings)
        return reading in PLATFORM_DEVICE_KEYS or reading in self.readings

    def reading_called(self, reading: str) -> str:
        """What a reading is called, one it does not have too."""
        return self.readings.get(reading, Setting(reading.rpartition(".")[2])).called

    def same_reading(self, one: Named, type_: str = "") -> str:
        """The one that says the same, among those of a type of child entity or the device's own."""
        there = {id_: held for id_, held in self.readings.items() if id_.rpartition(".*.")[0] == type_}
        found = the_same(one, (held.named for held in there.values()))
        return next((id_ for id_, held in there.items() if held.id == found), "") if found else ""


class _Index:
    """Names by what they say, so that one is found without reading them all."""

    def __init__(self, names: Iterable[Named]) -> None:
        self._held: dict[tuple[str, ...], list[Named]] = {}
        for one in names:
            for its in {said(one.id), said(one.label)}:
                self._held.setdefault(its, []).append(one)

    def the_same(self, one: Named) -> str:
        near = [other for its in {said(one.id), said(one.label)} for other in self._held.get(its, ())]
        return the_same(one, dict.fromkeys(near))


def _held(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}
