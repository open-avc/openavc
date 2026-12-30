"""THE things a Color Picker can set the color of, and how it connects to each.

Most are lights. A Color Picker runs a light through up to four things its
driver declares: the command that sets the color, the reading that holds it,
the light's own dimmer and the dimmer's reading. Anything else with a command
that takes a color is offered too: the ring on a microphone, the text a display
shows. A driver says which of its commands and readings are those with
``color_form`` (``spec.COLOR_FORMS``), so connecting a picker is one choice and
nothing more: the Builder's "Device" list is :func:`color_lights`, and choosing
a row writes what the row holds.

Only what a driver declares is offered. Nothing is told by a command's name: a
device whose driver says nothing about color is connected by hand.

- A command sets a color when a parameter it requires is a whole color or part
  of one. A command that takes brightness and no other part is a dimmer.
- A command that can be sent without its color does something else, in the
  color picked. It is a row by its own label, after those that set a color, and
  changes nothing about them: a light stays one row beside its test pattern.
- A command with a required ``child_id`` parameter sets one light, zone or
  group of the device, so each one registered is a row of its own.
- What a command needs that nobody but the author knows, such as a channel
  number, is asked once: a dimmer that takes the same parameter gets the same
  answer, and one that needs anything else is left to the author.
- A reading is the one the command's ``sets`` names; without that, the only one
  the light has while only one command sets it. Two readings with nothing to
  tell them apart connect neither.

Pure: takes plain dicts, so a test needs no running engine. The rule for which
parameters the picked color fills, :func:`picked_params`, has a twin in the
Builder (``pickedColorParams.ts``), held to one corpus by
``tests/test_color_lights.py``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.drivers.spec import COLOR_BRIGHTNESS, COLOR_TEXT_FORMS
from openavc.drivers.usable_number import number_value

#: What a control's action writes for the value just picked (``value_resolver``).
PICKED = "$value"


@dataclass(frozen=True)
class ColorDevice:
    """One device of the project, as its driver describes it."""

    device_id: str
    name: str
    info: Mapping[str, Any]
    #: Each registered child, by type: ``local_id``, ``padded``, ``label`` and
    #: its own ``schema`` of readings.
    children: Mapping[str, list[Mapping[str, Any]]] = field(default_factory=dict)


@dataclass(frozen=True)
class _Light:
    """What one command is for: the device, or one of its children."""

    device: ColorDevice
    schema: Mapping[str, Any]
    child_type: str = ""
    child: Mapping[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        if not self.child:
            return self.device.name
        return str(self.child.get("label") or f"{self.kind} {self.child.get('padded')}")

    @property
    def kind(self) -> str:
        """What it is to its device, in the driver's words: ``Lamp``, ``Zone``.
        Blank for a device that is one light."""
        types = _mapping(self.device.info.get("child_entity_types"))
        return str(_mapping(types.get(self.child_type)).get("label") or self.child_type)

    @property
    def place(self) -> str:
        """Where its readings are kept: ``device.<id>``, and the child's under it."""
        own = f".{self.child_type}.{self.child['padded']}" if self.child else ""
        return f"device.{self.device.device_id}{own}"

    def readings(self, forms: Iterable[str]) -> list[str]:
        """The readings its driver says hold one of ``forms``."""
        wanted = set(forms)
        return [name for name, var in self.schema.items() if _mapping(var).get("color_form") in wanted]


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _params(command: Any) -> dict[str, Mapping[str, Any]]:
    return {name: _mapping(pdef) for name, pdef in _mapping(_mapping(command).get("params")).items()}


def picked_params(command: Any) -> dict[str, str]:
    """The parameters of ``command`` a picked color fills, each with
    ``$value``; empty when its driver declares none. A command may take a
    second color, like a background: the pick fills the first, and the first of
    each part."""
    filled: dict[str, str] = {}
    for name, pdef in _params(command).items():
        form = pdef.get("color_form")
        if form is not None:
            filled.setdefault("whole" if form in COLOR_TEXT_FORMS else form, name)
    return dict.fromkeys(filled.values(), PICKED)


def _parts(command: Any) -> set[str]:
    """The forms of the color a command cannot be sent without."""
    return {pdef["color_form"] for pdef in _params(command).values() if pdef.get("color_form") and pdef.get("required")}


def _takes_color(command: Any) -> bool:
    """Whether a picked color goes in the command at all, required or not: the
    Builder's "Commands that take a color" (``pickedColorParams.ts``)."""
    return any(pdef.get("color_form") not in (None, COLOR_BRIGHTNESS) for pdef in _params(command).values())


def _sets_color(command: Any) -> bool:
    """Whether setting a color is what the command is for: it cannot be sent
    without one."""
    return bool(_parts(command) - {COLOR_BRIGHTNESS})


def _child_param(command: Any) -> tuple[str, str]:
    """The parameter naming which child a command is for and the child's type,
    or two blanks for a command on the device itself."""
    for name, pdef in _params(command).items():
        if pdef.get("type") == "child_id" and pdef.get("required"):
            return name, str(pdef.get("child_type") or "")
    return "", ""


def _commands_for(device: ColorDevice, child_type: str) -> dict[str, Mapping[str, Any]]:
    commands = _mapping(device.info.get("commands"))
    return {name: _mapping(cmd) for name, cmd in commands.items() if _child_param(cmd)[1] == child_type}


def _color_commands(commands: Mapping[str, Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """The commands that set a color. Where one takes the whole color, those
    that take it in parts are the same color written another way."""
    setting = {name: cmd for name, cmd in commands.items() if _sets_color(cmd)}
    whole = {name: cmd for name, cmd in setting.items() if _parts(cmd) & COLOR_TEXT_FORMS.keys()}
    return whole or setting


def _tinted_commands(commands: Mapping[str, Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """The commands that do something else, such as show a line of text, and
    take a color to do it in."""
    return {name: cmd for name, cmd in commands.items() if _takes_color(cmd) and not _sets_color(cmd)}


def _set_by(command: Mapping[str, Any], readings: list[str], alone: bool) -> str | None:
    """Which of ``readings`` the command changes: the one its ``sets`` gives a
    parameter that is a color, else the only one, when it is the only command
    (``alone``) to change it."""
    colors = {"{%s}" % name for name, pdef in _params(command).items() if pdef.get("color_form")}
    named = [name for name, value in _mapping(command.get("sets")).items() if value in colors and name in readings]
    if named:
        return named[0]
    return readings[0] if alone and len(readings) == 1 else None


def _reading(light: _Light, name: str | None) -> dict[str, str] | None:
    if name is None:
        return None
    return {"key": f"{light.place}.{name}", "label": str(_mapping(light.schema[name]).get("label") or name)}


def _action(light: _Light, name: str, command: Mapping[str, Any]) -> dict[str, Any]:
    """The control's action that sends ``command`` to ``light``."""
    child_param, _ = _child_param(command)
    aimed = {child_param: str(light.child["local_id"])} if light.child else {}
    return {
        "action": "device.command", "device": light.device.device_id, "command": name,
        "params": {**aimed, **picked_params(command)},
    }


def _label(name: str, command: Mapping[str, Any]) -> str:
    return str(command.get("label") or name)


def _unfilled(command: Mapping[str, Any], action: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What the command still needs that nobody but the author knows, each with
    how its driver declares it (``def``), for the box it is typed in."""
    return [
        {"param": name, "label": _label(name, pdef), "def": dict(pdef)} for name, pdef in _params(command).items()
        if pdef.get("required") and pdef.get("default") is None and name not in action["params"]
    ]


def _dimmer(light: _Light, commands: Mapping[str, Mapping[str, Any]], asked: set[str]) -> dict[str, Any] | None:
    """The light's own dimmer: its command, the range it takes, the reading
    that follows it and which of the parameters the color command asks for
    (``asked``) it needs too. None for a light whose driver declares none, and
    for one of a kind that reports a brightness when this one does not."""
    dimmers = {name: cmd for name, cmd in commands.items() if _parts(cmd) == {COLOR_BRIGHTNESS}}
    for name, command in dimmers.items():
        action = _action(light, name, command)
        needs = [need["param"] for need in _unfilled(command, action)]
        if not asked.issuperset(needs):
            continue
        level = next(pdef for pdef in _params(command).values() if pdef.get("color_form"))
        reading = _set_by(command, light.readings([COLOR_BRIGHTNESS]), alone=len(dimmers) == 1)
        if reading is not None and not _same_scale(level, _mapping(light.schema[reading])):
            reading = None
        return {
            "action": action, "command_label": _label(name, command), "reading": _reading(light, reading),
            "min": number_value(level.get("min")), "max": number_value(level.get("max")), "needs": needs,
        }
    return None


def _same_scale(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether full brightness is the same number in both. The low ends may
    differ: a light that takes 1 to 100 reports 0 while it is off."""
    return number_value(one.get("max")) == number_value(other.get("max"))


def _reporting(lights: list[_Light], forms: Iterable[str]) -> list[_Light]:
    """The lights that report one of ``forms``, or all of them when none does:
    a bridge lists its white lamps and plugs beside its color ones, and only
    what each reports tells them apart."""
    return [light for light in lights if light.readings(forms)] or lights


def _targets(device: ColorDevice, child_type: str) -> list[_Light]:
    if not child_type:
        return [_Light(device, _mapping(device.info.get("state_variables")))]
    children = device.children.get(child_type, [])
    return [_Light(device, _mapping(child.get("schema")), child_type, child) for child in children]


@dataclass(frozen=True)
class _Offer:
    """One command offered for a light: how its row is named and what else of
    the light goes with it."""

    name: str
    command: Mapping[str, Any]
    #: The row goes by the light's own name, not the command's.
    named: bool = False
    #: No other command sets the light's color.
    alone: bool = False
    #: The light's commands, to find its dimmer among.
    dimmers: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return _label(self.name, self.command)


def _offers(commands: Mapping[str, Mapping[str, Any]], one_kind: bool) -> list[_Offer]:
    """What is offered of ``commands``, those that set a color first. A light
    goes by its own name while that says which command it is: not with two
    colors to set, nor for a device's own command beside those of its children
    (``one_kind`` false)."""
    colors = _color_commands(commands)
    alone = len(colors) == 1
    setting = [_Offer(name, cmd, named=alone and one_kind, alone=alone, dimmers=commands) for name, cmd in colors.items()]
    return setting + [_Offer(name, cmd) for name, cmd in _tinted_commands(commands).items()]


def _row(light: _Light, offer: _Offer, dimmable: bool) -> dict[str, Any]:
    """The row of the list that connects a picker to ``light`` through ``offer``."""
    action = _action(light, offer.name, offer.command)
    needs = _unfilled(offer.command, action)
    reading = _set_by(offer.command, light.readings(COLOR_TEXT_FORMS), offer.alone)
    device = light.device
    return {
        "id": ":".join((light.place, offer.name)),
        "device_id": device.device_id,
        "device_name": device.name,
        "label": light.name if offer.named else " · ".join([light.name] * bool(light.child) + [offer.label]),
        "kind": light.kind,
        "action": action,
        "command_label": offer.label,
        "reading": _reading(light, reading),
        "needs": needs,
        "dimmer": _dimmer(light, offer.dimmers, {need["param"] for need in needs}) if dimmable else None,
    }


def _rows(device: ColorDevice, child_type: str, one_kind: bool) -> list[dict[str, Any]]:
    """A row for each light of one kind and each command offered for it, listed
    under its device's name."""
    offers = _offers(_commands_for(device, child_type), one_kind or bool(child_type))
    lights = _targets(device, child_type)
    dimmable = _reporting(lights, [COLOR_BRIGHTNESS])
    return [_row(light, offer, light in dimmable) for light in _reporting(lights, COLOR_TEXT_FORMS) for offer in offers]


def _color_child_types(device: ColorDevice, counts: Callable[[Any], bool]) -> list[str]:
    """What the device's commands that ``counts`` picks are for: ``""`` for the
    device itself, else a child type, each once."""
    commands = _mapping(device.info.get("commands")).values()
    return list(dict.fromkeys(_child_param(cmd)[1] for cmd in commands if counts(cmd)))


def color_lights(devices: Iterable[ColorDevice]) -> dict[str, list[dict[str, Any]]]:
    """Everything a Color Picker can set the color of (``lights``), in the
    project's order, and the devices that have some and have not listed them yet
    (``waiting``)."""
    lights: list[dict[str, Any]] = []
    waiting: list[dict[str, Any]] = []
    for device in devices:
        one_kind = len(_color_child_types(device, _sets_color)) == 1
        found = {kind: _rows(device, kind, one_kind) for kind in _color_child_types(device, _takes_color)}
        lights += [row for rows in found.values() for row in rows]
        listed = [rows for child_type, rows in found.items() if child_type]
        if listed and not any(listed):
            waiting.append({"device_id": device.device_id, "device_name": device.name})
    return {"lights": lights, "waiting": waiting}
