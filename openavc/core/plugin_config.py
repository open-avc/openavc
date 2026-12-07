"""A plugin's CONFIG_SCHEMA and the config it describes: THE walk of the
schema, THE table of its field types, THE defaults a plugin runs with, and THE
checks every config-write path runs.

The walk (``schema_fields``) yields each field the schema declares, named by
its path through groups: a group is a heading, and the values of the fields
inside it are saved nested under the group's key (``connection.host`` is
``config["connection"]["host"]``). Each field says of itself what every reader
needs: its type, its default, its label, whether it is required, whether it
holds a login (``drivers/spec.is_secret_setting``). The readers that take a
schema ask it: the type check and the required check below, the defaults
(``with_defaults``), where the logins sit
(``core/plugin_secrets.py``), and the AI's plugin tools
(``cloud/tools/plugin_tools.py``: the settings ``get_plugin_config`` lists as
required, and a refused login's name, found by ``field_named``). The
settings form draws a schema through its copy of the walk
(``web/programmer/src/components/plugins/pluginSchemaFields.ts``: each level's
fields, a group's values, the logins), and both run
``tests/fixtures/plugin_schema_field_cases.json``.
``FIELD_TYPES`` is the one list of the types a field may declare, and what a
saved value of each must be.

THE defaults are ``with_defaults``: each field a config holds no value for at
its default, never over a value it holds. A plugin is handed its saved config
so filled (the loader's one door, ``PluginLoader.filled_config``, asks it
before it fills in the saved logins), the settings form and the AI's plugin
tools read it so filled (``with_plugin_defaults``), and a first enable writes
it over nothing (``core/project_loader.build_default_plugin_config``). A
setting a plugin update added therefore runs, and shows, at its default before
anyone saves; nothing is written until the next save.

The REST endpoint (openavc/api/plugins.py) and the cloud AI tool
(openavc/cloud/tools/plugin_tools.py) both persist plugin config; they must
accept and reject exactly the same shapes, so the validator lives here and
both import it, as is what both answer about the running plugin once the
change is saved (``config_save_applied``). The required check is THE answer to
which required settings a config leaves unset, each by its path and its label
(``missing_required_fields``; the device one of the same name in
``core/required_config.py`` reads a driver's schema): a config read and a save
answer it alike (``missing_required_answer``), for the plugin's page, which
says "Needs: ..." in the labels, and the AI's plugin tools.

Past the schema's types, a plugin may judge a proposed config itself through
an optional ``validate_config(config)`` class method: the parts it would skip
or misread, one sentence each (a control-surface plugin's key layouts, which no
schema describes). The rules stay in the plugin, the only thing that reads
them. Both doors refuse a save that adds one of those problems and save one
that only carries problems the stored config already had, so a project that
arrived with one can still be edited.

What a saved config names in the project (``config_references``, and
``project_config_references`` for every plugin of a project) is read for the
reference walks the delete doors ask (``core/macro_references.py``,
``core/device_references.py``): each
field typed as naming a part (``NAMING_TYPES``: the macro it runs, the device
or command it sends to, the state key it reads), a group's and a list row's
included, then what the plugin's own optional ``config_references(config)``
class method names in a layout no schema describes (a control surface's keys).
A field the settings form hides (``field_shown``, held to the form's copy by a
shared case file) names nothing: the form keeps a hidden field's value, and
the plugin acts on what the form shows.
"""

import copy
import inspect
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from openavc.core.required_config import is_blank
from openavc.drivers.spec import is_secret_setting
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: Every type a CONFIG_SCHEMA field may declare, with the Python types a saved
#: value of it must be, or None where a save does not check the value: a
#: select's options may be numbers or text, a group is a heading whose values
#: sit under it, and the text-like types and a mapping_list go unchecked
#: because a save re-sends the whole stored config, and a value the plugin
#: stored itself (``api.save_config``) is never checked, so a check there would
#: refuse a save for a value the person did not write. ``float`` takes a whole
#: number, which is how JSON carries ``1.0``; ``integer`` takes true and false.
#: A type not in this list is the plugin's own and is not checked either.
#: openavc-plugins' validate.py holds its list to this one.
FIELD_TYPES: dict[str, tuple[type, ...] | None] = {
    "string": (str,),
    "text": None,
    "integer": (int,),
    "float": (int, float),
    "boolean": (bool,),
    "select": None,
    "color": None,
    "state_key": None,
    "macro_ref": None,
    "device_ref": None,
    "command_ref": None,
    "group": None,
    "mapping_list": None,
}


@dataclass(frozen=True)
class SchemaField:
    """One field a plugin's CONFIG_SCHEMA declares: its path through groups
    and its definition."""

    path: tuple[str, ...]
    definition: dict[str, Any]

    @property
    def name(self) -> str:
        """The field as a person and a message name it: ``connection.host``."""
        return ".".join(self.path)

    @property
    def type(self) -> Any:
        return self.definition.get("type")

    @property
    def label(self) -> str:
        """The field as the settings form labels it: its label, else its own
        key."""
        return _label(self.path[-1], self.definition)

    @property
    def is_group(self) -> bool:
        return self.type == "group"

    @property
    def required(self) -> bool:
        """Whether the plugin cannot start until a value is set here: marked
        required with no default. A group is a heading, never required."""
        return (
            not self.is_group
            and bool(self.definition.get("required"))
            and "default" not in self.definition
        )

    @property
    def is_login(self) -> bool:
        """Whether the field holds a login. A group and a mapping_list do not
        (a row has no id to file one under)."""
        return self.type not in ("group", "mapping_list") and is_secret_setting(
            self.path[-1], self.definition,
        )

    def default(self) -> Any:
        """The value a new config gets here, a copy it owns; ``NO_DEFAULT``
        when it gets none. A mapping_list starts as an empty list, a group as
        an empty dict."""
        if self.is_group:
            return {}
        if "default" in self.definition:
            return copy.deepcopy(self.definition["default"])
        return [] if self.type == "mapping_list" else NO_DEFAULT


#: ``SchemaField.default`` for a field a new config leaves unset.
NO_DEFAULT: Any = object()


def schema_fields(schema: Any, _prefix: tuple[str, ...] = ()) -> Iterator[SchemaField]:
    """Every field ``schema`` declares, in order, a group before the fields
    inside it. A field that is not a dict, or a group's ``fields`` that is not,
    is passed over: the plugin is refused when it starts, with a sentence
    naming it (``plugin_declarations.config_schema_problem``), and the readers
    that run before the start must not raise on it."""
    if not isinstance(schema, dict):
        return
    for key, definition in schema.items():
        if not isinstance(definition, dict):
            continue
        field = SchemaField((*_prefix, str(key)), definition)
        yield field
        if field.is_group:
            yield from schema_fields(definition.get("fields"), field.path)


def field_named(schema: Any, name: str) -> SchemaField | None:
    """The field ``schema`` declares at ``name``, its path through groups
    written dotted (``connection.host``), or None where it declares none: a
    field that is not a group holds no fields, whatever it carries."""
    return next((field for field in schema_fields(schema) if field.name == name), None)


def _holder(config: Any, field: SchemaField) -> dict | None:
    """The dict in ``config`` that holds ``field``'s value: the config for a
    top-level field, its group's dict for one inside a group, an empty one
    for a group not saved yet. None when a group on the way is saved as
    something other than a dict, so nothing inside it is read."""
    node = config
    for part in field.path[:-1]:
        if not isinstance(node, dict):
            return None
        node = node.get(part, {})
    return node if isinstance(node, dict) else None


def with_defaults(schema: Any, config: Any) -> Any:
    """``config`` with each field ``schema`` declares and ``config`` holds no
    value for given its default (``SchemaField.default``), at its path: THE
    defaults a plugin is handed and the settings form draws. A saved config
    that predates a plugin update holds nothing for a field the update added;
    the plugin runs with its default (``PluginLoader.filled_config`` asks
    this before it fills in the saved logins) and the form shows it (the
    config read answers this alone, so a login stays the marker there).
    Nothing is written: the defaults reach the project at its next save. A
    new config is this over nothing (``project_loader.build_default_plugin_config``).

    A value ``config`` holds is never written over, whatever it is (a blank,
    a null). Nor, for a field inside a group, is the same key written at the
    top level by hand outside any field the schema declares there: a plugin
    that reads its settings flat lets the group's value win, so a filled one
    would hide what was written. A group saved as something other than a
    dict is left as it is, nothing inside it filled. A default the field's
    own type check refuses (``"5"`` for an integer) is not filled either.

    ``config`` is never changed: the answer is a copy wherever something was
    filled, sharing what was not. One that is not a dict is answered as it
    is."""
    if not isinstance(config, dict):
        return config
    filled = dict(config)
    flat = _written_flat(schema, config)
    copied: set[tuple[str, ...]] = set()
    for field in schema_fields(schema):
        _fill_default(filled, field, flat, copied)
    return filled


def _written_flat(schema: Any, config: dict) -> set[str]:
    """The keys ``config`` holds at the top level outside any field
    ``schema`` declares there: a grouped field's value written by hand."""
    declared = {field.path[0] for field in schema_fields(schema) if len(field.path) == 1}
    return set(config) - declared


def _fill_default(filled: dict, field: SchemaField, flat: set[str], copied: set) -> None:
    """``field``'s default into ``filled``, unless it has none, a value is
    held at its path, its key is written flat (``_written_flat``) for a
    field inside a group, or the field's own type check refuses it
    (``_fits``): the settings form saves what it draws, so a wrong-typed
    default filled would refuse every save of the plugin's settings."""
    value = field.default()
    if not _fillable(field, value, flat):
        return
    key = field.path[-1]
    holder = _own_holder(filled, field.path[:-1], copied)
    if holder is not None and key not in holder:
        holder[key] = value


def _fillable(field: SchemaField, value: Any, flat: set[str]) -> bool:
    """Whether ``value``, ``field``'s default, may be filled in."""
    if value is NO_DEFAULT or _written_flat_for(field, flat):
        return False
    return _fits(field, value)


def _written_flat_for(field: SchemaField, flat: set[str]) -> bool:
    """Whether ``field`` sits inside a group and its key is written flat."""
    return len(field.path) > 1 and field.path[-1] in flat


def _own_holder(filled: dict, group: tuple[str, ...], copied: set) -> dict | None:
    """The dict in ``filled`` a field of ``group`` sits in, each group on the
    way made, or copied the first time it is written into so the config
    ``with_defaults`` was handed stays as it was. None when a group on the
    way is saved as something other than a dict."""
    node = filled
    for depth in range(1, len(group) + 1):
        part = group[depth - 1]
        child = node.get(part)
        if part not in node:
            child = node[part] = {}
            copied.add(group[:depth])
        elif not isinstance(child, dict):
            return None
        elif group[:depth] not in copied:
            child = node[part] = dict(child)
            copied.add(group[:depth])
        node = child
    return node


def validate_plugin_config(config: dict, schema: dict) -> str | None:
    """Validate plugin config value types against its CONFIG_SCHEMA.

    Returns error string or None, each wrong value named by its path. Checks
    only the types of values that are present. Required fields that are
    absent are NOT an error here — a config form is saved incrementally
    during first-time setup, so a partially-filled config must persist.
    Missing required fields are a start-time concern, reported separately via
    missing_required_fields() so the write paths can attach a warning instead
    of rejecting the save.
    """
    errors = [e for e in (_type_problem(config, f) for f in schema_fields(schema)) if e]
    if errors:
        return "Plugin config validation failed: " + "; ".join(errors)
    return None


def _type_problem(config: dict, field: SchemaField) -> str | None:
    holder = _holder(config, field)
    value = holder.get(field.path[-1]) if holder is not None else None
    if _fits(field, value):
        return None
    return f"Config field '{field.name}' should be {field.type}, got {type(value).__name__}"


def _fits(field: SchemaField, value: Any) -> bool:
    """Whether a save's type check takes ``value`` at ``field``: None, a
    value of a type ``FIELD_TYPES`` lists for it, or any value of a type it
    does not check."""
    accepted = FIELD_TYPES.get(field.type) if isinstance(field.type, str) else None
    return accepted is None or value is None or isinstance(value, accepted)


def required_field_names(schema: Any) -> list[str]:
    """Every field ``schema`` requires a value in before the plugin can start
    (required, with no default), by its dotted path through groups, as
    ``missing_required_fields`` names one."""
    return [field.name for field in schema_fields(schema) if field.required]


def missing_required_fields(config: dict, schema: dict) -> list[tuple[str, str]]:
    """Each required schema field (with no default) config leaves unset, as
    its dotted path (``group.field``) and its label (``SchemaField.label``),
    in the order the settings form shows them.

    Unset is absent, or blank as a device's required setting is
    (``core/required_config.is_blank``: None or text of nothing but spaces),
    or inside a group saved as something other than a dict. A field the form
    hides (``shown_fields``) is not asked for. A login the project marks as
    saved holds the marker, so it is set: one this system does not have is
    asked for by the form's login box (``needs_login``). The plugin can't
    start until these are set, but their absence must not block saving the
    fields the user has filled in so far.
    """
    return [
        (field.name, field.label) for field, holder in shown_fields(schema, config)
        if field.required and (holder is None or is_blank(holder.get(field.path[-1])))
    ]


def missing_required_answer(missing: list[tuple[str, str]]) -> dict[str, list[str]]:
    """What a config read or save answers about ``missing``
    (``missing_required_fields``): ``missing_required``, the paths sorted,
    and ``missing_required_labels``, the labels in the form's order, which the
    plugin's page shows as "Needs: ..." and the AI tells the person."""
    return {
        "missing_required": sorted(name for name, _ in missing),
        "missing_required_labels": [label for _, label in missing],
    }


def missing_required_warning(plugin_id: str, missing: list[tuple[str, str]]) -> str:
    """The sentence a save that leaves ``missing`` unset answers, each by its
    label and its path."""
    named = ", ".join(f"{label} ({name})" for name, label in missing)
    return (
        f"Config saved, but required field(s) {named} are not set yet. "
        f"Plugin '{plugin_id}' can't run until they are."
    )


#: The field types that name a part of the project: the macro a field runs,
#: the device or the command it sends to, the state key it reads or writes.
NAMING_TYPES = ("macro_ref", "device_ref", "command_ref", "state_key")

#: The optional class method a plugin names its own references with.
REFERENCES_HOOK = "config_references"


def field_shown(definition: Any, values: Any) -> bool:
    """Whether the settings form shows a field beside ``values``, the values
    next to it (its siblings, or the other fields of a list's row).

    A field shows unless its ``visible_when``, an object, names a value one
    of them does not hold exactly: true is not 1, 1 is 1.0, a missing value
    matches nothing, and null matches only a saved null. A ``visible_when``
    that is not an object is no rule. The form's copy is
    ``components/plugins/pluginFieldShown.ts``; both run
    ``tests/fixtures/plugin_field_shown_cases.json``.
    """
    rule = definition.get("visible_when") if isinstance(definition, dict) else None
    if not isinstance(rule, dict):
        return True
    held = values if isinstance(values, dict) else {}
    return all(key in held and _same(held[key], wanted) for key, wanted in rule.items())


def _same(held: Any, wanted: Any) -> bool:
    """Equal as the form's ``===`` compares two values read from JSON: a
    boolean only to a boolean, a number to a number of the same value, and
    an object or a list to nothing."""
    if isinstance(held, (dict, list)) or isinstance(wanted, (dict, list)):
        return False
    if isinstance(held, bool) or isinstance(wanted, bool):
        return type(held) is type(wanted) and held == wanted
    return bool(held == wanted)


@dataclass(frozen=True)
class ConfigReference:
    """One part of the project a plugin's saved settings name.

    ``type`` is the field type that names it (``NAMING_TYPES``), ``value``
    the id or key it names, ``where`` the setting as a person finds it: in
    the settings form's words for a typed field ("Inbound, row 2, Macro"), in
    the plugin's own for one its hook names ("Page 2, Key 5"). ``field`` is a
    typed field's path in the saved config (``inbound[1].macro_id``), None
    for one the plugin named itself.
    """

    type: str
    value: str
    where: str
    field: str | None = None


def config_references(plugin_id: str, config: Any) -> list[ConfigReference]:
    """Each part of the project ``config``, the plugin's saved settings, names.

    Its schema's typed fields first (``NAMING_TYPES``, in schema order, a
    list's rows field by field), then what the plugin's optional
    ``config_references(config)`` class method answers: a list of
    ``{"type", "value", "where"}``, one per part its own layout names. Read
    for an installed plugin, running or not (its class is registered when it
    is found on disk); one that is not installed names nothing, since
    nothing says how to read its settings. The hook is handed a copy. One
    that raises, is async, or answers with anything but a list adds nothing
    and is logged, the typed fields still read; an entry with no naming
    type, no id or no place is dropped. Nothing is made up for it: a broken
    hook is the plugin's to fix.
    """
    if not isinstance(config, dict) or _plugin_class(plugin_id) is None:
        return []
    refs = _typed_references(schema_for_plugin(plugin_id), config)
    answer = _hook_answer(plugin_id, REFERENCES_HOOK, config)
    return refs + [ref for ref in map(_hook_reference, answer) if ref is not None]


def project_config_references(plugins: Any) -> list[dict[str, str]]:
    """Each part the project's plugins' saved settings name (``plugins``, the
    project's plugins section), plugin by plugin in the project's order,
    switched on or off: ``config_references``' answer, each as
    ``{"plugin_id", "plugin_name", "type", "value", "place"}``, plus
    ``field``, its path in the saved config, for a setting the schema types.

    The macro and device walks read it, and ``GET /api/devices/plugin-references``
    serves it to the Programmer, whose delete warning runs on unsaved
    project state but reads a plugin's settings as saved: the settings form
    saves as it is edited."""
    return [
        _project_setting(plugin_id, ref)
        for plugin_id, entry in (plugins or {}).items()
        for ref in config_references(plugin_id, getattr(entry, "config", None))
    ]


def _project_setting(plugin_id: str, ref: ConfigReference) -> dict[str, str]:
    setting = {
        "plugin_id": plugin_id,
        "plugin_name": plugin_name(plugin_id),
        "type": ref.type,
        "value": ref.value,
        "place": ref.where,
    }
    if ref.field:
        setting["field"] = ref.field
    return setting


def shown_fields(schema: Any, config: Any) -> Iterator[tuple[SchemaField, dict | None]]:
    """Each field ``schema`` declares that the settings form shows beside
    ``config``, in order, with the dict holding its value (``_holder``: None
    inside a group saved as something other than a dict). A field its
    ``visible_when`` hides (``field_shown``), and every field of a hidden
    group, is passed over: the plugin acts on what the form shows. Read
    with the defaults filled (``with_defaults``), as the form draws it and the
    plugin is handed it, so a field shown by a choice left at its default is
    shown here too."""
    config = with_defaults(schema, config)
    hidden: set[tuple[str, ...]] = set()
    for field in schema_fields(schema):
        holder = _holder(config, field) if isinstance(config, dict) else None
        if field.path[:-1] in hidden or not field_shown(field.definition, holder):
            hidden.add(field.path)
            continue
        yield field, holder


def _typed_references(schema: Any, config: dict) -> list[ConfigReference]:
    """Each field ``schema`` types as naming a part, with a value chosen, the
    form's labels on the way: a field the form hides, and every field of a
    hidden group, is passed over (``shown_fields``)."""
    refs: list[ConfigReference] = []
    places: dict[tuple[str, ...], str] = {}
    for field, holder in shown_fields(schema, config):
        if holder is None:
            continue
        place = _place(places.get(field.path[:-1]), field.path[-1], field.definition)
        places[field.path] = place
        refs += _field_references(field, holder.get(field.path[-1]), place)
    return refs


def _place(holder_place: str | None, key: str, definition: dict) -> str:
    """A setting as the form labels it, after the groups it sits in."""
    label = _label(key, definition)
    return f"{holder_place}, {label}" if holder_place else label


def _label(key: str, definition: dict) -> str:
    label = definition.get("label")
    return label if isinstance(label, str) and label.strip() else key


def _field_references(field: SchemaField, value: Any, place: str) -> list[ConfigReference]:
    """What one shown field names: its value when it is typed as naming a
    part, each row's naming fields when it is a list."""
    if field.type == "mapping_list":
        return _row_references(field, value, place)
    if field.type in NAMING_TYPES and _chosen(value):
        return [ConfigReference(field.type, value, place, field.name)]
    return []


def _row_references(field: SchemaField, rows: Any, place: str) -> list[ConfigReference]:
    """Each row's shown fields (``item_schema``) that name a part, ``row 1``
    the first."""
    item_schema = field.definition.get("item_schema")
    if not isinstance(item_schema, dict) or not isinstance(rows, list):
        return []
    return [
        ConfigReference(
            cell["type"], row[key],
            f"{place}, row {index + 1}, {_label(key, cell)}", f"{field.name}[{index}].{key}",
        )
        for index, row in enumerate(rows) if isinstance(row, dict)
        for key, cell in item_schema.items()
        if isinstance(cell, dict) and cell.get("type") in NAMING_TYPES
        and field_shown(cell, row) and _chosen(row.get(key))
    ]


def _chosen(value: Any) -> bool:
    """Whether a naming field holds a choice: an id or key, not left blank."""
    return isinstance(value, str) and bool(value)


def _hook_reference(entry: Any) -> ConfigReference | None:
    """One entry of a plugin's ``config_references`` answer, or None when it
    is not ``{"type", "value", "where"}`` with a naming type, an id and a
    place."""
    if not isinstance(entry, dict):
        return None
    ref = ConfigReference(entry.get("type"), entry.get("value"), entry.get("where"))
    return ref if _complete(ref) else None


def _complete(ref: ConfigReference) -> bool:
    """Whether a reference a hook answered names a part and says where."""
    if ref.type not in NAMING_TYPES:
        return False
    return _chosen(ref.value) and _chosen(ref.where.strip() if isinstance(ref.where, str) else None)


def _plugin_class(plugin_id: str) -> Any:
    from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY

    return _PLUGIN_CLASS_REGISTRY.get(plugin_id)


def plugin_name(plugin_id: str) -> str:
    """The installed plugin's name (its ``PLUGIN_INFO`` name), else its id."""
    info = getattr(_plugin_class(plugin_id), "PLUGIN_INFO", None)
    name = info.get("name") if isinstance(info, dict) else None
    return name if isinstance(name, str) and name else plugin_id


def _hook_answer(plugin_id: str, name: str, config: dict) -> list | tuple:
    """What the installed plugin class's optional hook ``name`` answers
    about a copy of ``config``. Nothing, logged, when it is async, raises or
    answers with anything but a list; nothing when there is no hook."""
    plugin_class = _plugin_class(plugin_id)
    hook = getattr(plugin_class, name, None) if plugin_class else None
    if not callable(hook):
        return []
    if inspect.iscoroutinefunction(hook):
        log.warning("Plugin '%s': %s must not be async; not asked", plugin_id, name)
        return []
    try:
        answer = hook(copy.deepcopy(config))
    except Exception:  # Catch-all: a plugin's hook is arbitrary code
        log.exception("Plugin '%s': %s failed; its answer is not read", plugin_id, name)
        return []
    if not isinstance(answer, (list, tuple)):
        log.warning("Plugin '%s': %s did not return a list; ignored", plugin_id, name)
        return []
    return answer


def schema_for_plugin(plugin_id: str) -> dict | None:
    """The installed plugin's ``CONFIG_SCHEMA``, as written; None when it is
    not installed or declares no schema that is a dict."""
    plugin_class = _plugin_class(plugin_id)
    if plugin_class is None:
        return None
    schema: Any = getattr(plugin_class, "CONFIG_SCHEMA", None)
    if not schema or not isinstance(schema, dict):
        return None
    return schema


def with_plugin_defaults(plugin_id: str, config: Any) -> Any:
    """``config`` with the installed plugin's defaults filled
    (``with_defaults``): what the plugin runs with, before its saved logins,
    and what the settings form and the AI's plugin tools read. As it is for
    a plugin that is not installed."""
    return with_defaults(schema_for_plugin(plugin_id), config)


def validate_config_for_plugin(plugin_id: str, config: dict) -> str | None:
    """Validate config value types against the installed plugin's CONFIG_SCHEMA.

    Returns error string or None. A plugin that isn't installed (or has no
    schema) validates clean — config for missing plugins is stored as-is so
    it survives until the plugin is installed.
    """
    schema = schema_for_plugin(plugin_id)
    if schema is None:
        return None
    return validate_plugin_config(config, schema)


def missing_required_for_plugin(plugin_id: str, config: dict) -> list[tuple[str, str]]:
    """The required settings config leaves unset, per the installed plugin's
    schema (``missing_required_fields``: each one's path and label).

    Empty for a plugin that isn't installed or declares no schema.
    """
    schema = schema_for_plugin(plugin_id)
    if schema is None:
        return []
    return missing_required_fields(config, schema)


def config_save_applied(outcome, plugin_id: str, loader) -> str:
    """What a save of ``plugin_id``'s config answers as ``applied``, at the
    settings form and the AI's plugin tool alike: what the project change
    that saved it did to the plugin (``ApplyOutcome.plugin_move``: its
    reconcile handed the config hot, restarted the plugin, started it, or
    could not start it), else ``unchanged`` when the plugin runs with that
    config already and ``not_running`` when nothing runs it."""
    move = outcome.plugin_move(plugin_id)
    if move is not None:
        return move
    return "unchanged" if loader.is_running(plugin_id) else "not_running"


def plugin_config_problems(plugin_id: str, config: dict) -> list[str]:
    """The installed plugin's own sentences about what ``config`` gets wrong.

    Asks the plugin class's optional ``validate_config``. A plugin that is not
    installed or has no hook has no opinion, and so does a hook that raises or
    answers with anything but a list of sentences: a broken hook never blocks
    a save. The hook is handed a copy, so it cannot change what is stored.
    """
    answer = _hook_answer(plugin_id, "validate_config", config)
    return [s for s in answer if isinstance(s, str) and s.strip()]


def config_problems_added(
    plugin_id: str, new_config: dict, stored_config: dict | None,
) -> tuple[list[str], list[str]]:
    """Split the plugin's problems with ``new_config`` in two: the ones this
    save adds (refused) and the ones the stored config already had (saved,
    and reported). A config editor that re-sends a whole stored config must
    not be refused for a problem it did not write and cannot draw.

    Sentences are compared with their list positions blanked, and counted:
    deleting an entry ahead of a stored problem renumbers it ("buttons[1]"
    becomes "buttons[0]") without making it new, while a second copy of a
    stored problem still is one.
    """
    problems = plugin_config_problems(plugin_id, new_config)
    if not problems:
        return [], []
    before = Counter(_unplaced(p) for p in plugin_config_problems(plugin_id, stored_config or {}))
    added: list[str] = []
    kept: list[str] = []
    for problem in problems:
        key = _unplaced(problem)
        if before[key] > 0:
            before[key] -= 1
            kept.append(problem)
        else:
            added.append(problem)
    return added, kept


def _unplaced(sentence: str) -> str:
    return re.sub(r"\[\d+\]", "[]", sentence)
