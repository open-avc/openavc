"""A plugin's CONFIG_SCHEMA and the config it describes: THE walk of the
schema, THE table of its field types, and THE checks every config-write path
runs.

The walk (``schema_fields``) yields each field the schema declares, named by
its path through groups: a group is a heading, and the values of the fields
inside it are saved nested under the group's key (``connection.host`` is
``config["connection"]["host"]``). Each field says of itself what every reader
needs: its type, its default, whether it is required, whether it holds a login
(``drivers/spec.is_secret_setting``). The readers that take a schema ask it:
the type check and the required check below, the defaults an enable writes and
the setup fields (``core/project_loader.py``), and where the logins sit
(``core/plugin_secrets.py``). ``FIELD_TYPES`` is the one list of the types a
field may declare, and what a saved value of each must be.

The REST endpoint (openavc/api/plugins.py) and the cloud AI tool
(openavc/cloud/tools/plugin_tools.py) both persist plugin config; they must
accept and reject exactly the same shapes, so the validator lives here and
both import it, as is what both answer about the running plugin once the
change is saved (``config_save_applied``).

Past the schema's types, a plugin may judge a proposed config itself through
an optional ``validate_config(config)`` class method: the parts it would skip
or misread, one sentence each (a control-surface plugin's key layouts, which no
schema describes). The rules stay in the plugin, the only thing that reads
them. Both doors refuse a save that adds one of those problems and save one
that only carries problems the stored config already had, so a project that
arrived with one can still be edited.
"""

import copy
import inspect
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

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
    accepted = FIELD_TYPES.get(field.type) if isinstance(field.type, str) else None
    if accepted is None:
        return None
    holder = _holder(config, field)
    value = holder.get(field.path[-1]) if holder is not None else None
    if value is None or isinstance(value, accepted):
        return None
    return f"Config field '{field.name}' should be {field.type}, got {type(value).__name__}"


def missing_required_fields(config: dict, schema: dict) -> list[str]:
    """Names of required schema fields (with no default) absent from config.

    Group fields are reported dotted (``group.field``). The plugin can't
    start until these are set, but their absence must not block saving the
    fields the user has filled in so far.
    """
    return [
        field.name for field in schema_fields(schema)
        if field.required and _absent(config, field)
    ]


def _absent(config: dict, field: SchemaField) -> bool:
    holder = _holder(config, field)
    return holder is not None and field.path[-1] not in holder


def _schema_for_plugin(plugin_id: str) -> dict | None:
    from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY

    plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
    if plugin_class is None:
        return None
    schema: Any = getattr(plugin_class, "CONFIG_SCHEMA", None)
    if not schema or not isinstance(schema, dict):
        return None
    return schema


def validate_config_for_plugin(plugin_id: str, config: dict) -> str | None:
    """Validate config value types against the installed plugin's CONFIG_SCHEMA.

    Returns error string or None. A plugin that isn't installed (or has no
    schema) validates clean — config for missing plugins is stored as-is so
    it survives until the plugin is installed.
    """
    schema = _schema_for_plugin(plugin_id)
    if schema is None:
        return None
    return validate_plugin_config(config, schema)


def missing_required_for_plugin(plugin_id: str, config: dict) -> list[str]:
    """Required-field names still absent from config, per the plugin's schema.

    Empty for a plugin that isn't installed or declares no schema.
    """
    schema = _schema_for_plugin(plugin_id)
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
    from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY

    plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
    hook = getattr(plugin_class, "validate_config", None) if plugin_class else None
    if not callable(hook):
        return []
    if inspect.iscoroutinefunction(hook):
        log.warning("Plugin '%s': validate_config must not be async; not asked", plugin_id)
        return []
    try:
        answer = hook(copy.deepcopy(config))
    except Exception:
        log.exception("Plugin '%s': validate_config failed; config not checked", plugin_id)
        return []
    if not isinstance(answer, (list, tuple)):
        log.warning("Plugin '%s': validate_config did not return a list; ignored", plugin_id)
        return []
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
