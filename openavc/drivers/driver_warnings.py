"""The warnings a driver definition draws: rules an author should see that
never block anything.

Everything ``validate_driver_definition`` returns is an error to every one of
its callers (the loader drops the driver, the save routes refuse it, catalog
CI fails the build), so a rule that only wants to say "are you sure?" lives
here. The walk (``avcdriver_semantic.validate_driver_warnings``) asks each
rule in turn and tags what it says; ``validate_driver_issues`` carries the
warnings beside the errors. One function per rule, in the order they report:

* ``masked_default_warnings``: a masked config field with a default
* ``port_open_warnings``: a ``discovery.port_open`` hint the TCP scan can
  never match
* ``ir_code_set_warnings``: an IR code-set driver (``ir_codes: true``) on a
  transport with a connection of its own, where an IR device rides a
  bridge (``ir_code``'s rule says what a bridge-riding driver may declare)
* ``unlabeled_param_warnings``: a command parameter with no label
* ``needed_param_warnings``: a command parameter its templates cannot go
  without (``needed_params``) that does not say ``required: true``
* ``unsendable_query_warnings``: a poll, start-up or follow-up line that runs
  a command with a required parameter, which such a line never gives
* ``credential_name_warnings``: a parameter or config field named like a
  credential (``spec.CREDENTIAL_NAME_ENDINGS``) that is not marked secret;
  ``drivers.check`` asks it of a Python driver too
* ``undeclared_color_warnings``: a command parameter named like a color
  (``spec.COLOR_NAME_ENDINGS``), or a command's red, green and blue together,
  with no ``color_form``; ``drivers.check`` asks it of a Python driver too
* ``poll_length_warnings``: a poll cycle longer than the poll interval
* ``unwatched_silence_warnings``: a device whose silence nothing notices
* ``high_byte_warnings``: a framing byte above 7F written so that it is sent
  as two (``"\\xFE"`` in double quotes). The device never answers a driver with
  one, so a door that loads a driver says it too (``driver_loader``)

The per-field rules yield a field's name or place only with what it draws,
so the walk writes one into a tag only when there is a warning to tag.

The poll and silence rules read what the driver does at its default config
(``_AtDefaults``) and the numbers the runtime acts on from ``spec``: the line
gap, the transports it applies to, and the transports the poll loop watches
for silence. Some of those reads raise on a value no driver should carry (a
number too large for a float), so each rule reads in the order it always has.

Purity contract: standard library plus the sibling contract modules, like the
rest of the validator, which the community catalog and the SDK run copies of.
"""

from __future__ import annotations

from typing import Any, Callable, Iterator, NamedTuple

from openavc.drivers.child_ids import page_starts
from openavc.drivers.declared_names import DeclaredSections
from openavc.drivers.needed_params import needed_unmarked, unsendable_query_lines
from openavc.drivers.param_aid_checks import (
    ParamSite, judge_every, param_sites, pattern_takes_a_color,
)
from openavc.drivers.roster_source import config_child_ids
from openavc.drivers.transport_choice import declared_transport, effective_transport
from openavc.drivers.spec import (
    DEFAULT_LINE_GAP_S,
    LINE_GAP_TRANSPORTS,
    LIVENESS_TRANSPORTS,
    NUMERIC_TYPES,
    PORT_OPEN_TRANSPORTS,
    SILENCE_CHECK_TRANSPORTS,
    is_secret_setting,
    named_like_a_color,
    named_like_a_credential,
    takes_text,
    transport_has,
    transport_traits,
)
from openavc.drivers.tagged_errors import TaggedErrors
from openavc.drivers.usable_number import usable_number
from openavc.transport.binary_helpers import escaped_bytes, high_characters

def masked_default_warnings(driver_def: dict[str, Any]) -> Iterator[tuple[Any, list[str]]]:
    """Each config field that draws the masked-default warning, with it."""
    defaults = _mapping(driver_def.get("default_config"))
    for field_name, field_def in _mapping(driver_def.get("config_schema")).items():
        found = _masked_default(field_name, field_def, defaults)
        if found:
            yield field_name, found


def _masked_default(field_name: Any, field_def: Any, defaults: dict[str, Any]) -> list[str]:
    """A masked config field whose default sits in plain text in the file.

    Worth a nudge, never a refusal: the value an author puts there is nearly
    always the factory default the manufacturer prints in its own manual, a
    starting point for whoever commissions the device rather than a secret.
    The rule worth having is "don't ship a site password", and a driver file
    cannot tell the two apart, so the nudge is the honest ceiling. (The same
    stance is declared on the ``secret`` field in spec.py, which is what the
    published schema and every editor read.)
    """
    if not isinstance(field_def, dict) or not is_secret_setting(field_name, field_def):
        return []
    if not _has_value(field_def.get("default")) and not _has_value(defaults.get(field_name)):
        return []
    return [
        f"Config field '{field_name}' is masked but has a default "
        f"value, which is stored in plain text inside the driver "
        f"file. That is fine for a published factory default, but "
        f"never put a real site password here."
    ]


def _has_value(value: Any) -> bool:
    return value is not None and value != ""


def port_open_warnings(driver_def: dict[str, Any]) -> list[str]:
    """A ``port_open`` hint on a driver no TCP connect sweep can reach.

    The hint is matched against a TCP port scan, so on a driver that only
    speaks UDP or OSC it can never fire. The rule on the field itself only
    rejects ports that are too generic; nothing else notices a port on the
    wrong protocol, so the hint ships looking declared and does nothing. A
    nudge rather than a refusal because the device may genuinely also listen
    on TCP; it is the driver that has no way to be found that way.
    """
    discovery = driver_def.get("discovery")
    if not isinstance(discovery, dict) or not discovery.get("port_open"):
        return []
    # One that is no transport is the transport refusal's to name.
    declared = _with_extras(declared_transport(driver_def), driver_def)
    transports = {t for t in declared if transport_traits(t) is not None}
    if not transports or transports & set(PORT_OPEN_TRANSPORTS):
        return []
    return [
        f"discovery.port_open is matched against a TCP port scan, but "
        f"this driver's transport is "
        f"{', '.join(sorted(transports))}, so the hint can never fire. "
        f"Drop it, or add a transport that listens on TCP."
    ]


def ir_code_set_warnings(driver_def: dict[str, Any]) -> list[str]:
    """An IR code-set driver whose transport opens a connection of its own.

    Its codes go out through the IR bridge port a device is bound to, and an
    IR device has no address of its own, so the transport is ``bridge``
    (one on which a driver sends no lines, ``spec.TransportTraits``). A
    nudge rather than a refusal: the platform runs it, and binding a device
    of it to an IR port makes it ride the bridge."""
    if driver_def.get("ir_codes") is not True:
        return []
    # One that is no transport is the transport refusal's to name.
    traits = transport_traits(declared_transport(driver_def))
    if traits is None or traits.line_form is None:
        return []
    return [
        "An IR code-set device (ir_codes: true) emits through an IR bridge port and has no "
        "address of its own. Set the transport to bridge so it is added from a bridge's IR port."
    ]


def _with_extras(first: Any, driver_def: dict[str, Any]) -> list[str]:
    """``first`` and the driver's ``transports:`` list, as declared, less any
    entry that is not text: a transport is a name, and one written as another
    kind is the shape walk's to name (``transports[0]: must be a string``)."""
    declared = [first]
    extra = driver_def.get("transports")
    if isinstance(extra, list):
        declared.extend(extra)
    return [t for t in declared if isinstance(t, str)]


def unlabeled_param_warnings(driver_def: dict[str, Any]) -> Iterator[tuple[Any, Any, list[str]]]:
    """Each command parameter that draws the no-label warning, as (command,
    parameter, the warning); a command or params block that is not a mapping
    has none."""
    for cmd_name, param_name, param_def in _command_params(driver_def):
        found = _unlabeled(cmd_name, param_name, param_def)
        if found:
            yield cmd_name, param_name, found


def _command_params(driver_def: dict[str, Any]) -> Iterator[tuple[Any, Any, Any]]:
    """Each parameter a command declares, as (command, parameter, its
    definition)."""
    for cmd_name, cmd_def in DeclaredSections(driver_def).commands.items():
        params = cmd_def.get("params") if isinstance(cmd_def, dict) else None
        for param_name, param_def in _mapping(params).items():
            yield cmd_name, param_name, param_def


def _unlabeled(cmd_name: Any, param_name: Any, param_def: Any) -> list[str]:
    """A command parameter with no label is named on every form by its key
    made readable (``param_labels.py``), which often says too little
    ("Value", "Src"). A nudge per field, never a refusal: the field works
    either way."""
    if not isinstance(param_def, dict):
        return []
    label = param_def.get("label")
    if isinstance(label, str) and label.strip():
        return []
    return [
        f"Command '{cmd_name}' parameter '{param_name}' has no label, so "
        f"forms show its key made readable. Give it a label that says "
        f"what to enter."
    ]


def needed_param_warnings(driver_def: dict[str, Any]) -> Iterator[tuple[Any, Any, list[str]]]:
    """Each command parameter its templates cannot go without that does not
    say ``required: true``, with the warning it draws.

    The platform treats it as required either way (``needed_params``): a
    placeholder sent as written is never a value. The warning is so the file
    says what the platform does, and the Builder's Required box with it. A
    nudge, never a refusal: the driver works as the platform reads it."""
    for cmd_name, param_name in needed_unmarked(driver_def):
        yield cmd_name, param_name, [
            f"Command '{cmd_name}' sends parameter '{param_name}', which has no "
            f"default, so a send that leaves it out is refused. Say required: "
            f"true, or give it a default."
        ]


def unsendable_query_warnings(driver_def: dict[str, Any]) -> Iterator[tuple[str, list[str]]]:
    """Each poll, start-up or follow-up line that runs a command with a
    required parameter, with the warning it draws: such a line passes no
    values, so the command is refused every time the line is sent."""
    for place, command, required in unsendable_query_lines(driver_def):
        names = ", ".join(f"'{name}'" for name in required)
        yield place, [
            f"{place} runs command '{command}', which requires {names}, so it is "
            f"refused every time this line is sent: a query line passes no "
            f"values. Give it a default, or send a line of its own here."
        ]


def credential_name_warnings(
    driver_def: dict[str, Any], judged: Callable[[str, Any], bool] = judge_every,
) -> TaggedErrors:
    """Each command or action parameter, then each config field, that takes
    text (``spec.takes_text``), is named like a credential
    (``spec.named_like_a_credential``) and is not a secret
    (``spec.is_secret_setting``), as the warning, tagged with its place.

    A nudge, never a refusal: the mark is what makes a value secret, and only
    the author knows whether a ``pin`` is one. A field that takes a number or
    a choice draws nothing, since a secret takes text
    (``param_aid_checks.secret_type_errors``). ``judged(place, definition)``
    skips one a Python driver's checker could not read whole. A config field
    merged in or built in code is keyed by a marker no credential's name ends
    in, so it is passed over."""
    warnings = TaggedErrors()
    fields = (_ConfigField(name, field_def) for name, field_def in _mapping(driver_def.get("config_schema")).items())
    for site in (*param_sites(driver_def), *fields):
        if _unmarked_credential(site.name, site.definition) and judged(site.place, site.definition):
            warnings.at(site.place, (
                f"{site.where} is named like a credential but is not marked secret, so "
                "what is typed shows on screen and is saved in the project file. Mark "
                "it secret if it holds a password, PIN or key."
            ))
    return warnings


class _ConfigField(NamedTuple):
    """A config field, named as ``param_aid_checks.ParamSite`` names a
    parameter: its place and words written out only when asked."""

    name: Any
    definition: Any

    @property
    def place(self) -> str:
        return f"config_schema.{self.name}"

    @property
    def where(self) -> str:
        return f"Config field '{self.name}'"


def _unmarked_credential(name: Any, definition: Any) -> bool:
    return (
        named_like_a_credential(name)
        and takes_text(definition)
        and not is_secret_setting(name, definition)
    )


def undeclared_color_warnings(
    driver_def: dict[str, Any], judged: Callable[[str, Any], bool] = judge_every,
) -> TaggedErrors:
    """Each command parameter that looks like a color and does not say how the
    device takes one (``color_form``), then each command whose red, green and
    blue do not, as the warning, tagged with its place.

    A nudge, never a refusal: only the author knows whether the device takes a
    code or a word such as ``red``, and the command works either way. A choice
    draws nothing, nor does a parameter whose ``pattern`` refuses every text
    form, since the device takes one of its own. A reading draws nothing
    either: most that are named for a color hold its name. ``judged(place,
    definition)`` skips one a Python driver's checker could not read whole."""
    warnings = TaggedErrors()
    commands = DeclaredSections(driver_def).commands
    warnings.at_each(
        (site.place, _undeclared_color_words(site.where))
        for site in param_sites({"commands": commands})
        if _undeclared_color(site) and judged(site.place, site.definition)
    )
    warnings.at_each(
        (f"commands.{command}", _undeclared_levels_words(command))
        for command, cmd_def in commands.items()
        if _undeclared_levels(cmd_def) and judged(f"commands.{command}", cmd_def)
    )
    return warnings


def _undeclared_color_words(where: str) -> str:
    return (
        f"{where} is named like a color but does not say how the device takes "
        "one, so a Color Picker cannot fill it in. If it takes a code such as "
        "FF8000, or 255,128,0, say which under Color (color_form in the file)."
    )


def _undeclared_levels_words(command: Any) -> str:
    return (
        f"Command '{command}' takes red, green and blue but does not say they are "
        "one color, so a Color Picker cannot fill them in. If they are, say which part "
        "each is under Color (color_form in the file), with its min and max."
    )


def _undeclared_color(site: ParamSite) -> bool:
    if not named_like_a_color(site.name) or not takes_text(site.definition):
        return False
    said = any(site.definition.get(key) for key in ("color_form", *_CHOICES))
    return not said and pattern_takes_a_color(site.definition.get("pattern"))


#: What makes a text parameter a choice from the device's own list.
_CHOICES = ("values", "options_state", "options_from")


def _undeclared_levels(cmd_def: Any) -> bool:
    """Whether a command needs a red, a green and a blue number and none says
    it is part of a color. Each is required: a color is all three, where an
    adjustment, such as a white balance, changes the ones it is given."""
    params = _mapping(cmd_def.get("params")) if isinstance(cmd_def, dict) else {}
    levels = [_mapping(params.get(part)) for part in ("red", "green", "blue")]
    return all(map(_needed_number, levels)) and not any(level.get("color_form") for level in levels)


def _needed_number(pdef: dict[str, Any]) -> bool:
    return pdef.get("type") in NUMERIC_TYPES and pdef.get("required") is True


class _AtDefaults:
    """What the driver does at its default config: the config, the transport
    it opens (the config's, else the driver's), its poll queries and, read
    when asked, its poll interval."""

    def __init__(self, driver_def: dict[str, Any]) -> None:
        self.config = _mapping(driver_def.get("default_config"))
        self.transport = effective_transport(self.config, driver_def)
        polling = driver_def.get("polling")
        self.queries = polling.get("queries") if isinstance(polling, dict) else None

    def number(self, field: str) -> float | None:
        """A config field read as a number, None when it is not one."""
        return _number(self.config.get(field))


def _mapping(value: Any) -> dict[Any, Any]:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> float | None:
    return usable_number(value)


def _seconds(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


def poll_length_warnings(driver_def: dict[str, Any]) -> list[str]:
    """A poll cycle that takes longer than the poll interval.

    Each line of a poll waits ``inter_command_delay`` after it, or
    DEFAULT_LINE_GAP_S over LINE_GAP_TRANSPORTS when no delay is set, and the
    next cycle starts one poll interval after this one ends. So a cycle longer
    than the interval keeps the device answering polls more than half the time
    and refreshes every reading less than half as often as the interval says.
    Checked at the driver's default config and, when a child roster is sized
    by a config field, with every such field at the largest value the driver
    accepts (the field's ``max``, else the child id's ``max``). OSC lines go
    out differently and are not counted here.
    """
    at = _AtDefaults(driver_def)
    cycle = _poll_cycle(at)
    if cycle is None:
        return []
    child_types = DeclaredSections(driver_def).child_types
    at_default = cycle.verdict(_poll_lines(at.queries, child_types, at.config))
    if at_default:
        return [
            f"Each poll sends {at_default}. Poll less per cycle, or set a longer "
            f"poll_interval in default_config."
        ]
    schema = _mapping(driver_def.get("config_schema"))
    largest, raised = _largest_rosters(child_types, schema, at.config)
    if not raised:
        return []
    at_largest = cycle.verdict(_poll_lines(at.queries, child_types, largest))
    if not at_largest:
        return []
    return [
        f"At the largest roster this driver accepts ({', '.join(raised)}), "
        f"each poll sends {at_largest}. Poll less per child, set a longer "
        f"poll_interval, or lower the roster's max to the largest unit the "
        f"driver supports."
    ]


class _PollCycle:
    """One poll's lines, spaced ``gap`` apart, against its interval."""

    def __init__(self, gap: float, delay: float, interval: float) -> None:
        self.gap = gap
        self.interval = interval
        self.spacing = f"{round(gap * 1000)} ms apart"
        if delay <= 0:
            self.spacing += " (the spacing used when no inter_command_delay is set)"

    def verdict(self, lines: int) -> str | None:
        """How long ``lines`` take and what that does, or None when they fit."""
        cycle = lines * self.gap
        if cycle <= self.interval:
            return None
        return (
            f"{lines} lines, {_seconds(cycle)} s at {self.spacing}, longer than the "
            f"{_seconds(self.interval)} s poll interval: the device answers polls more "
            f"than half the time, and each reading refreshes every "
            f"{_seconds(cycle + self.interval)} s"
        )


def _poll_cycle(at: _AtDefaults) -> _PollCycle | None:
    """The poll at the default config, or None when it is not counted: no
    spacing on this transport, no positive interval, no query list."""
    delay = at.number("inter_command_delay") or 0.0
    gap = _line_gap(at.transport, delay)
    if gap is None:
        return None
    interval = at.number("poll_interval")
    if gap <= 0 or _no_interval(interval):
        return None
    if not isinstance(at.queries, list):
        return None
    return _PollCycle(gap, delay, interval)


def _line_gap(transport: Any, delay: float) -> float | None:
    """The time between a poll's lines on ``transport``, None for a transport
    whose lines are not counted."""
    if transport in LINE_GAP_TRANSPORTS:
        return delay if delay > 0 else DEFAULT_LINE_GAP_S
    if transport_has(transport, "delay_only"):
        return delay
    return None


def _no_interval(interval: float | None) -> bool:
    """No interval to measure against: missing, zero or below. A NaN passes,
    and then every cycle reads as longer than it (``cycle <= nan`` is false)."""
    return not interval or interval <= 0


def _poll_lines(
    queries: list[Any], child_types: dict[str, Any], config: dict[str, Any]
) -> int:
    """How many lines one poll cycle sends with this config.

    Counted the way ConfigurableDriver._expand_query expands them: a string
    is one line, a ``{send}`` entry one line while its ``when:`` field is
    truthy, an ``each_child`` entry one line per child the declaration
    registers (none while the roster is empty), or one per page of
    ``page_size`` children. A ``when_state:`` gate, on an entry or on the
    whole poll, is counted as sent: the device's state is not known here, and
    the poll is as long as it gets while the gate is open. A roster the device resizes
    (``count_from_state`` beside ``count_from``) is counted at its config field
    (``roster_source.config_child_ids``), which is what the runtime builds before
    the first report and what a matrix of that size reports anyway.
    """
    lines = 0
    for entry in queries:
        if isinstance(entry, str):
            lines += 1
        elif isinstance(entry, dict) and not _held_off(entry, config):
            lines += _entry_lines(entry, child_types, config)
    return lines


def _held_off(entry: dict[str, Any], config: dict[str, Any]) -> bool:
    """An entry whose ``when:`` names a config field that is off."""
    when = entry.get("when")
    if not isinstance(when, str) or not when:
        return False
    return not config.get(when)


def _entry_lines(
    entry: dict[str, Any], child_types: dict[str, Any], config: dict[str, Any]
) -> int:
    """How many lines one mapping entry sends."""
    child_type = entry.get("each_child")
    if child_type is None:
        return 1 if isinstance(entry.get("send"), str) else 0
    if not isinstance(child_type, str):
        return 0  # no child type it can name; the errors walk says so
    ids = config_child_ids(child_types.get(child_type), config)
    return len(page_starts(ids, entry.get("page_size"))) if ids else 0


def _largest_rosters(
    child_types: dict[str, Any], schema: dict[str, Any], config: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """``config`` with every roster's config field at the largest value the
    driver accepts, and each field raised, as "<its label> <value>"."""
    largest = dict(config)
    raised: list[str] = []
    for type_def in child_types.values():
        roster = _sized_by_config(type_def, schema)
        if roster is None:
            continue
        field, top, name = roster
        current = _number(largest.get(field))
        if current is not None and current >= top:
            continue
        largest[field] = top
        raised.append(f"{name} {top}")
    return largest, raised


def _sized_by_config(type_def: Any, schema: dict[str, Any]) -> tuple[str, int, str] | None:
    """A roster sized by a config field, as (the field, the largest value it
    takes, its label); None for any other roster or one with no usable
    maximum. The field's ``max`` wins over the child id's."""
    if not isinstance(type_def, dict):
        return None
    instances = type_def.get("instances")
    field = instances.get("count_from") if isinstance(instances, dict) else None
    if not isinstance(field, str) or not field:
        return None
    field_def = _mapping(schema.get(field))
    top = field_def.get("max")
    id_format = type_def.get("id_format")
    if top is None and isinstance(id_format, dict):
        top = id_format.get("max")
    if not _a_count(top):
        return None
    return field, top, _label(field_def, field)


def _a_count(value: Any) -> bool:
    """A whole number of one or more, a boolean not counting as one."""
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return value >= 1


def _label(field_def: dict[str, Any], field: str) -> str:
    label = field_def.get("label")
    if isinstance(label, str) and label:
        return label
    return field


def unwatched_silence_warnings(driver_def: dict[str, Any]) -> list[str]:
    """A device that stops answering would keep reading connected.

    The poll loop drops a connection whose polls draw nothing, but only on
    SILENCE_CHECK_TRANSPORTS and only for a driver that sends polls; a
    ``liveness:`` block covers every LIVENESS_TRANSPORTS link. A driver with no
    response rules reads nothing, so it has nothing to watch.
    """
    if not _reads_replies_unprobed(driver_def):
        return []
    at = _AtDefaults(driver_def)
    declared = _with_extras(at.transport, driver_def)
    transports = [t for t in dict.fromkeys(declared) if t in LIVENESS_TRANSPORTS]
    polls = _sends_polls(at)
    unwatched = [
        t for t in transports if not polls or t not in SILENCE_CHECK_TRANSPORTS
    ]
    if not unwatched:
        return []
    return [_unwatched_message(" or ".join(unwatched), polls)]


def _reads_replies_unprobed(driver_def: dict[str, Any]) -> bool:
    """A driver with response rules to read and no liveness block."""
    if driver_def.get("liveness"):
        return False
    return bool(DeclaredSections(driver_def).responses)


def _unwatched_message(over: str, polls: bool) -> str:
    if polls:
        reason = f"polls over {over} are not checked for a reply"
    else:
        reason = "it sends no poll at its default config"
    return (
        f"Nothing notices if the device stops answering over {over}: {reason}, "
        f"and there is no liveness block, so the device reads connected for as "
        f"long as the connection stays open. Add a liveness block that asks "
        f"something the device answers in every state."
    )


def _sends_polls(at: _AtDefaults) -> bool:
    """Whether the driver polls at its default config: queries and a
    positive interval. A NaN interval is no poll here."""
    interval = at.number("poll_interval")
    if not at.queries:
        return False
    return interval is not None and interval > 0


#: What ends a line or goes around a command, set by the driver or, over it, by
#: the device's config.
_LINE_BYTES = ("delimiter", "command_prefix", "command_suffix")

#: The fields that hold bytes put around what is sent or read, by the section
#: they are in ("" is the definition itself). A command's own text is not one:
#: a message on a display may carry an accent.
_BYTE_FIELDS = (
    ("", _LINE_BYTES),
    ("default_config", _LINE_BYTES),
    ("send_frame", ("header", "after_length")),
    ("auth", ("line_ending",)),
)


def _in_yaml(typed: str) -> str:
    return "in a driver file, in single quotes: '" + typed.replace("'", "''") + "'"


def _in_python(typed: str) -> str:
    return f"in Python, {typed!r}"


def high_byte_warnings(
    driver_def: dict[str, Any], *, python: bool = False
) -> Iterator[tuple[str, str]]:
    """Each byte field holding a character from U+0080 to U+00FF, as (its
    place, the warning), which spells the byte as the file does: YAML, or a
    ``DRIVER_INFO`` when ``python``."""
    in_the_file = _in_python if python else _in_yaml
    for place, value in _byte_values(driver_def):
        characters = high_characters(value)
        if characters:
            yield place, f"{place}: {_sent_as_two(characters)} ({in_the_file(escaped_bytes(value))})"


def _byte_values(driver_def: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """Each byte field written as text, as (its place, the text)."""
    for section, keys in _BYTE_FIELDS:
        block = _mapping(driver_def.get(section)) if section else driver_def
        inside = f"{section}." if section else ""
        yield from ((inside + key, block[key]) for key in keys if isinstance(block.get(key), str))


def _sent_as_two(characters: list[str]) -> str:
    """What each character is sent as, and the escape for the byte instead."""
    names = ", ".join(c if c.isprintable() else f"U+{ord(c):04X}" for c in characters)
    sent = ", ".join(c.encode("utf-8").hex(" ").upper() for c in characters)
    meant = ", ".join(f"{ord(c):02X}" for c in characters)
    typed = ", ".join(escaped_bytes(c) for c in characters)
    what, is_sent, byte = (
        ("character", "is", "byte") if len(characters) == 1 else ("characters", "are each", "bytes")
    )
    return (
        f"the {what} {names} {is_sent} sent as two bytes ({sent}). To send the {byte} {meant}, "
        f"write {typed}"
    )
