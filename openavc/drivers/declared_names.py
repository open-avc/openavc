"""What a driver definition declares, for the load-time checks that follow a name.

Many of the contract's checks are cross-references: a ``{config_field}``
template in a push block, a ``when:`` gate on a query or a registration, an
``instances:`` roster sized from a setting, a child property a response rule
writes. Each asks the same question of the definition (is this name declared?),
so the answer is read here once and every check gets the same one, and the
sections those names point into are read once too (``DeclaredSections``,
which the walk hands to the command and query-entry checks). A name that
is not declared gets the nearest one that is (``did_you_mean``), and a mapping
whose keys a Python driver builds at runtime is marked (``UNEVALUATED_KEY``),
so a check does not report a name it could not see. THE walk over every entry a
definition declares a value for is here too (``typed_entries``: the enum
lists' and the text fields' checks ask it), and which child type a command
is addressed to (``addressed_child_type``).

Purity contract, as for ``avcdriver_semantic``: standard library and the
sibling ``spec`` table only. The module is vendored with the rest of the
driver contract (openavc-drivers' catalog CI, openavc-sdk).
"""

from __future__ import annotations

import difflib
from collections.abc import Iterator, Mapping
from typing import Any

from openavc.drivers.spec import CHILD_RESERVED_PROP_SCHEMA, CONFIG_FIELD_SOURCES

# Placeholder key standing in for a mapping whose KEYS were built at runtime
# rather than written out. A YAML definition can never contain one: the reader
# that produces it (``python_info``) only ever substitutes it for a Python
# driver's computed block. The checks that follow a name are shared by both
# surfaces, so the marker is defined with them rather than in the reader that
# emits it: a name missing from a mapping holding it may still be declared.
UNEVALUATED_KEY = "<unevaluated>"


def field_unit(place: str, block: Mapping[Any, Any], field: str) -> tuple[str, Any]:
    """One field of ``block`` as a check's ``judged`` takes it: its place and
    its value. A field left out beside keys merged in may be among them, so
    the block itself stands for it."""
    if field not in block and UNEVALUATED_KEY in block:
        return place, block
    return f"{place}.{field}", block.get(field)


# Names the platform substitutes without the driver declaring them, each only
# where something fills it. A command and a setting's write are filled from
# the three push tokens as well as the config (``_push_params`` supplies
# ``push_callback_url`` and, for an sse session, ``push_session``). The port a
# push listener opened is put in the device's config (``push``), so it fills
# every template the config fills. ``child_id`` is filled by a query line read
# once per child or after a reply that names one
# (``query_entry.fill_child_line``) and by nothing else: a command that acts
# on a child declares a parameter for it.
LISTENER_PORT = "listener_port"
PLATFORM_SUBSTITUTIONS = frozenset({"push_callback_url", LISTENER_PORT, "push_session"})
CHILD_SUBSTITUTION = "child_id"


class DeclaredSections:
    """The sections other parts of a definition name into, read once: the
    response rules, the commands, the device's own state variables and the
    child types. A YAML definition and a Python driver's ``DRIVER_INFO`` as
    ``python_info`` reads it are read alike.

    Each is the definition's own value when it is the shape it should be (a
    list of rules, a mapping for the rest) and empty when it is anything
    else, so every check that follows a name into one of them reads the same
    thing. A section that is there in another shape is named in
    ``misshapen``; whether that is refused, and how, is the walk's decision
    where it checks the section (``avcdriver_semantic._DefinitionWalk``), not
    this read's. ``RosterNames`` (``child_type_checks``) reads the state
    variables as written instead, on purpose.
    """

    def __init__(self, driver_def: dict[str, Any]) -> None:
        self.misshapen: set[str] = set()
        self.responses: list[Any] = self._read(driver_def, "responses", list)
        self.commands: dict[Any, Any] = self._read(driver_def, "commands", dict)
        self.state_variables: dict[Any, Any] = self._read(driver_def, "state_variables", dict)
        self.child_types: dict[Any, Any] = self._read(driver_def, "child_entity_types", dict)

    def _read(self, driver_def: dict[str, Any], key: str, shape: type) -> Any:
        value = driver_def.get(key)
        if isinstance(value, shape):
            return value
        if key in driver_def:
            self.misshapen.add(key)
        return shape()


def config_field_names(driver_def: dict[str, Any]) -> set[str]:
    """Every config field a template, a gate or a roster may name.

    The keys of ``config_schema``, ``default_config`` and ``config_derived``:
    a derived key resolves into config at runtime, so it counts like a
    declared field. A source that is not a mapping contributes nothing.
    """
    names: set[str] = set()
    for source in CONFIG_FIELD_SOURCES:
        block = driver_def.get(source)
        if isinstance(block, dict):
            names.update(block)
    return names


def substitution_names(driver_def: dict[str, Any]) -> set[str]:
    """Every name a command's template may fill from outside its own params:
    what the placeholder checks (``command_checks``, ``unjudged_placeholders``)
    and the parameters a command needs (``needed_params``, which
    ``yaml_driver_info`` marks) ask.

    The runtime builds a command's substitution map as ``{**self.config,
    **self._push_params(), **params}``, and ``self.config`` is the driver's
    declared defaults merged with the device's own settings, so a name
    resolves exactly when it is a config field or the platform supplies it.
    Every shipped YAML driver declares every name it interpolates, so nothing
    beyond the platform's tokens is assumed. A field name that is not text is
    left out: no template can name it, and a did-you-mean sorts these names.
    """
    fields = {name for name in config_field_names(driver_def) if isinstance(name, str)}
    return fields | PLATFORM_SUBSTITUTIONS


def closest_name(name: str, candidates: set[str]) -> str | None:
    """The nearest declared name, for a did-you-mean suggestion."""
    close = difflib.get_close_matches(str(name), sorted(map(str, candidates)), n=1, cutoff=0.7)
    return close[0] if close else None


def did_you_mean(name: str, candidates: set[str]) -> str:
    """`` (did you mean 'x'?)`` naming the nearest declared name, or nothing."""
    closest = closest_name(name, candidates)
    return f" (did you mean '{closest}'?)" if closest else ""


def declared_id_kind(type_def: dict[str, Any]) -> Any:
    """A child type's ``id_format.type`` as written, ``integer`` when absent.

    The checks compare it with ``integer`` or ``string``, so a value that is
    neither (a typo, a number) asks for no id check here; the child-type
    check reports the value itself. ``child_ids.child_id_kind``, the runtime's
    reading, takes a non-text kind as ``integer`` instead.
    """
    id_format = type_def.get("id_format")
    id_format = id_format if isinstance(id_format, dict) else {}
    return id_format.get("type", "integer")


def child_variables(type_def: Any) -> dict[str, Any]:
    """THE reading of a child type's variables: its declared
    ``state_variables``, then each property every child has that the type
    does not declare itself (``online``, ``label``, ``offline_reason``,
    ``offline_detail``: ``spec.CHILD_RESERVED_PROP_SCHEMA``), a copy of each.

    A type that declares one of them keeps its own (its label, its help).
    The runtime's schema of a child (``BaseDriver._effective_child_schema``),
    a reply rule's typing of a child's values (``child_routes``), the
    checker's reading of a child's reply map (``yaml_text``), the commands it
    lets a child-addressed command set (:func:`child_writable_props`) and the
    simulator (``yaml_auto``) all ask this, so a child's ``online`` is a flag
    wherever it is read. The Driver Builder's copy, ``childVariables.ts``,
    runs the same case table (``tests/fixtures/child_variables_cases.json``)."""
    declared = type_def.get("state_variables") if isinstance(type_def, dict) else None
    variables = dict(declared) if isinstance(declared, dict) else {}
    for name, spec in CHILD_RESERVED_PROP_SCHEMA.items():
        variables.setdefault(name, dict(spec))
    return variables


def typed_entries(driver_def: Mapping[str, Any]) -> Iterator[tuple[str, Any]]:
    """THE walk over every entry a driver file declares a value for, where it
    sits: ``(place, entry)`` for each device state variable, each child
    type's, each command's and each action's parameter, each config field and
    each table column under it, and each device setting, in the order the
    sections are checked. ``entry`` is as written, a mapping or not; a name a
    Python driver built at runtime is passed over. The enum lists'
    (``enum_options.option_lists``) and the text fields' (``yaml_text``)
    checks walk these."""
    yield from _named_entries("state_variables", driver_def.get("state_variables"))
    for name, type_def in _named(driver_def.get("child_entity_types")):
        yield from _named_entries(f"child_entity_types.{name}.state_variables", _get(type_def, "state_variables"))
    for name, command in _named(driver_def.get("commands")):
        yield from _named_entries(f"commands.{name}.params", _get(command, "params"))
    actions = driver_def.get("actions")
    for i, action in enumerate(actions if isinstance(actions, list) else ()):
        yield from _named_entries(f"actions[{i}].params", _get(action, "params"))
    config = driver_def.get("config_schema")
    yield from _named_entries("config_schema", config)
    for name, field in _named(config):
        yield from _named_entries(f"config_schema.{name}.columns", _get(field, "columns"))
    yield from _named_entries("device_settings", driver_def.get("device_settings"))


def _named_entries(section: str, block: Any) -> Iterator[tuple[str, Any]]:
    yield from ((f"{section}.{name}", entry) for name, entry in _named(block))


def _named(block: Any) -> Iterator[tuple[Any, Any]]:
    if isinstance(block, Mapping):
        yield from ((name, entry) for name, entry in block.items() if name != UNEVALUATED_KEY)


def _get(block: Any, key: str) -> Any:
    return block.get(key) if isinstance(block, Mapping) else None


def addressed_child_type(params: Any, child_types: Any) -> Any:
    """The child type a command is addressed to: the declared type its one
    ``child_id`` parameter names, or None when it has none, several, or
    names a type the driver does not declare. Such a command may write that
    child's own variables (``sets:``, ``query_for:``)."""
    named = [
        p.get("child_type")
        for p in (params.values() if isinstance(params, Mapping) else ())
        if isinstance(p, Mapping) and p.get("type") == "child_id"
    ]
    if len(named) != 1 or not isinstance(child_types, Mapping):
        return None
    return named[0] if isinstance(named[0], str) and named[0] in child_types else None


def child_writable_props(type_def: Any) -> set[str]:
    """Every property a driver may write on a child of this type: its
    variables as :func:`child_variables` reads them.

    The checks that need this used to compare against the raw declaration
    alone, so a YAML driver reporting presence, which is the single commonest
    thing a child roster does, was told the key it was writing did not exist,
    while the runtime always allowed it: the driver worked, and
    ``python -m openavc.drivers.check``, the Driver Builder and catalog CI all
    said it was broken.
    """
    return set(child_variables(type_def))


def declared_enum_values(decl: dict[str, Any]) -> list[str] | None:
    """The values an enum state variable or setting declares, as text.

    Each entry of ``values:`` is a value or a ``{value, label}`` mapping; a
    mapping without ``value`` names none. None when ``values`` is not a list,
    which the checks read as "any value".
    """
    values = decl.get("values")
    if not isinstance(values, list):
        return None
    return [
        str(v.get("value")) if isinstance(v, dict) else str(v)
        for v in values
        if not isinstance(v, dict) or "value" in v
    ]
