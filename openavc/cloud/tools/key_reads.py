"""Which parts of a macro's steps and triggers, and of the plugins' settings,
read a state key, for the AI's ``check_references`` and ``delete_variable``
(``macro_tools``).

A condition reads its own key and the key its value names (``$var.wanted``,
``value_resolver.referenced_key``); a trigger reads the key it watches, the
key a State Change trigger's own value names, and each guard's. A plugin
setting typed as a state key reads the key it holds.
"""

from __future__ import annotations

from typing import Any

from openavc.core.device_references import plugin_finding
from openavc.core.plugin_config import project_config_references
from openavc.core.value_resolver import referenced_key


def condition_reads(condition: Any, key: str) -> bool:
    """A condition that tests ``key``, or compares with it (a value that names
    it, ``$key``; ``value_resolver.referenced_key``)."""
    if condition is None:
        return False
    return getattr(condition, "key", None) == key or referenced_key(getattr(condition, "value", None)) == key


def _trigger_fields_reading(trigger: Any, key: str) -> list[str]:
    """The fields of one trigger that read ``key``: it watches it
    (``state_key``), its own value compares with it (``state_value``), and
    each guard that tests it (``condition``) or compares with it
    (``condition_value``)."""
    fields = ["state_key"] if trigger.state_key == key else []
    if trigger.type == "state_change" and referenced_key(trigger.state_value) == key:
        fields.append("state_value")
    for condition in trigger.conditions:
        if condition.key == key:
            fields.append("condition")
        elif condition_reads(condition, key):
            fields.append("condition_value")
    return fields


def triggers_reading(macros: Any, key: str) -> list[dict[str, Any]]:
    """Each trigger field across the project's macros that reads ``key``."""
    return [
        {"macro_id": m.id, "trigger_id": t.id, "field": field}
        for m in macros
        for t in m.triggers
        for field in _trigger_fields_reading(t, key)
    ]


def plugin_settings_reading(project: Any, key: str) -> list[dict[str, Any]]:
    """Each place the project's plugins' saved settings name ``key`` (a setting
    typed as a state key, ``plugin_config.project_config_references``), plugin
    by plugin, one per place, reported as the device and macro walks report a
    plugin setting (``device_references.plugin_finding``)."""
    found: list[dict[str, Any]] = []
    placed: set[tuple[str, str]] = set()
    for setting in project_config_references(getattr(project, "plugins", None)):
        place = (setting["plugin_id"], setting["place"])
        if not _holds_key(setting, key) or place in placed:
            continue
        placed.add(place)
        message, where = plugin_finding(setting)
        found.append({**where, "message": message})
    return found


def _holds_key(setting: dict[str, str], key: str) -> bool:
    """A plugin setting typed as a state key whose value is ``key``."""
    return setting["type"] == "state_key" and setting["value"] == key
