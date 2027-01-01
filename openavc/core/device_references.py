"""What in this project still points at a device, asked once for every door.

A device is not a leaf. By the time somebody deletes one it is named by device
groups, by macro steps buried in conditional branches, by triggers that watch
``device.<id>.connected``, by the show and do bindings of controls on pages a
panel is drawing right now, by the grant of a custom control or a custom page
that lets its own code reach it, by a plugin's settings (a message bridge's row
that sends it a command, a control surface's key), and by scripts. Deleting it
does not break any of them loudly: the macro step raises at run time, the
trigger never fires again, the bound control draws its floor, the plugin sends
to nothing, and nobody finds out until the room is in use.

So every door that deletes a device has to be able to say what it is about to
orphan -- and until this module existed, three different answers to that one
question were written three different ways, of three different qualities:

* the Builder's delete dialog (``deviceUtils.ts`` ``findDeviceReferences``) was
  thorough and correct;
* the AI's ``_find_references("device", ...)`` checked ``step["device"]`` at the
  top level of a macro and nothing else -- no groups, no ``then_steps``, no
  trigger, no ``show`` binding on a ``device.<id>.<prop>`` key. Being told the
  impact is empty when it is not is worse than being told nothing;
* the REST door ``DELETE /api/devices/{id}`` asked nothing at all.

This is the Builder's rule, ported, and it is now the only one on the server.
The Builder keeps its own copy because its dialog runs on UNSAVED project state
that the server has never seen -- so the two are pinned message for message by
``tests/test_device_references_parity.py``, the way ``page_review`` and
``reviewPage`` are. Edit one side and the test names the other.

A plugin's settings are the one part the Builder cannot read itself: a plugin
names what its own layout uses through a Python hook. What every plugin's
saved settings name is ``plugin_config.project_config_references``; this walk
reads it, the Builder is served it (``GET /api/devices/plugin-references``),
and each side picks the settings that name the device (``_setting_as_binding``:
a ``device_ref`` with its id, a ``state_key`` on one of its keys), one finding
per place, worded as the macro walk words one (``plugin_finding``).

What a door does with the answer
--------------------------------
It reports it. ``DELETE /api/devices/{id}`` returns the references on a
successful delete rather than refusing, which is the rule ``delete_variable``
and ``delete_macro`` already established and the rule the AI's own
``delete_device`` already followed. The only door with a human on it lists the
references BEFORE it calls DELETE, so a refusal would be a second gate behind
one that already works, and it would turn a 200 into a 409 for everything
deleting on purpose. The cost of that choice, stated plainly: a caller that
ignores the response body gets nothing -- but such a caller ignores a refusal's
body too, so the refusal would buy only the status code.

Reporting, and the one thing that is swept instead
--------------------------------------------------
Almost everything here is reported and left alone, because what to do about a
macro step or a bound control is the author's call and only they can make it.
Device-group membership is the exception, and ``drop_device_from_groups`` is
it: a group is a list of ids with no other content, so an id left in one after
its device is gone has nothing a person could decide about it. It cannot be
repaired, only removed, and until it is the group reports the ghost as an
offline device forever. The same reasoning the doors already apply to
monitors, which they drop outright -- a monitor whose key can never report
again is a tile reading "--" forever.

A group emptied by the sweep is kept, not deleted. An empty group is a legal
and useful state (the fan-out skips it cleanly), and deleting one because its
last member went would throw away a name, a place in the IDE and every macro
step and binding that points at it.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openavc.core.plugin_config import project_config_references
from openavc.core.ui_events import DESTINATION_ROUTE
from openavc.core.value_resolver import referenced_key
from openavc.ui.live_names import named_rows
from openavc.ui.matrix_model import resolve_axis

if TYPE_CHECKING:
    from openavc.core.macro_references import MacroReference

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class DeviceReference:
    """One thing that still names the device.

    ``message`` is the whole finding in one self-contained sentence and is the
    half that is pinned against the Builder -- it is what reaches a person or an
    AI, and two surfaces phrasing the same dependency differently is how they
    drift apart unnoticed. ``kind`` groups them; ``where`` carries the ids a
    caller needs to actually go and fix the reference.
    """

    kind: str
    message: str
    where: dict[str, Any] = field(default_factory=dict)


def _key_targets_device(value: Any, device_id: str) -> bool:
    """True when ``value`` is a state key aimed at this device.

    Anchored on both ends -- exactly ``device.<id>`` or beginning
    ``device.<id>.`` -- so ``device.proj1`` never matches a sibling
    ``device.proj10``. A bare ``startswith`` or a substring test over-reports,
    which on a delete confirmation is a warning about a device that is not
    affected. A leading ``$`` (a dynamic macro parameter such as
    ``$device.<id>.volume``) is tolerated.
    """
    if not isinstance(value, str):
        return False
    s = value[1:] if value.startswith("$") else value
    prefix = f"device.{device_id}"
    return s == prefix or s.startswith(f"{prefix}.")


def _value_names_device(value: Any, device_id: str) -> bool:
    """True when a condition's value names a key of this device
    (``$device.<id>.input``, ``value_resolver.referenced_key``): the condition
    compares with that key's value. A value written as text names nothing."""
    return _key_targets_device(referenced_key(value), device_id)


def _condition_reads_device(condition: Any, device_id: str) -> bool:
    """True when a step's condition reads this device: its key, or a key its value names."""
    if condition is None:
        return False
    return _key_targets_device(getattr(condition, "key", None), device_id) or _value_names_device(
        getattr(condition, "value", None), device_id,
    )


def _group_contains_device(project: Any, group_id: Any, device_id: str) -> bool:
    """True when device group ``group_id`` exists and lists the device.

    A ``group.command`` step names a group, not a device, so this is what
    resolves it back to the devices it actually drives.
    """
    if not isinstance(group_id, str):
        return False
    for group in getattr(project, "device_groups", None) or []:
        if group.id == group_id:
            return device_id in (group.device_ids or [])
    return False


def _tree_references_device(value: Any, device_id: str, project: Any) -> bool:
    """Recursively test a value tree for a reference to the device.

    Catches a state key at any depth, and any object node that is a command
    action or step targeting the device directly (``device: "<id>"``) or via a
    ``group.command`` whose group contains it. Macro-step params, ``state.set``
    values and the show/do binding trees on UI elements all nest device
    references at arbitrary depth, so none of them can be checked one level
    deep.
    """
    if isinstance(value, str):
        return _key_targets_device(value, device_id)
    if isinstance(value, (list, tuple)):
        return any(_tree_references_device(v, device_id, project) for v in value)
    if isinstance(value, dict):
        if value.get("device") == device_id:
            return True
        if _group_contains_device(project, value.get("group"), device_id):
            return True
        return any(_tree_references_device(v, device_id, project) for v in value.values())
    return False


def _step_targets_device(step: Any, device_id: str, project: Any) -> bool:
    """True when one macro step targets the device.

    A direct ``device.command``, a ``group.command`` on a group containing it, a
    ``state.set`` or guard key, or a ``$device.<id>`` reference buried in params
    or the set value. Does NOT descend into ``then_steps``/``else_steps`` -- the
    caller walks those so each nested step is counted on its own.
    """
    if getattr(step, "device", None) == device_id:
        return True
    if _group_contains_device(project, getattr(step, "group", None), device_id):
        return True
    if _key_targets_device(getattr(step, "key", None), device_id):
        return True
    if _condition_reads_device(getattr(step, "condition", None), device_id):
        return True
    if _condition_reads_device(getattr(step, "skip_if", None), device_id):
        return True
    if _tree_references_device(getattr(step, "params", None), device_id, project):
        return True
    if _tree_references_device(getattr(step, "value", None), device_id, project):
        return True
    return False


def _count_step_references(steps: Any, device_id: str, project: Any) -> int:
    """Count steps referencing the device, recursing into conditional branches."""
    count = 0
    for step in steps or []:
        if _step_targets_device(step, device_id, project):
            count += 1
        count += _count_step_references(getattr(step, "then_steps", None), device_id, project)
        count += _count_step_references(getattr(step, "else_steps", None), device_id, project)
    return count


def _trigger_fields(trigger: Any, device_id: str) -> list[tuple[str, Any, str]]:
    """One trigger's fields that name the device, each as (field, what it
    holds, the word the sentence names it by): its state key, its event
    pattern, a State Change trigger's own value naming one of its keys, then
    its guards (``_guard_fields``)."""
    found: list[tuple[str, Any, str]] = []
    state_key = getattr(trigger, "state_key", None)
    if _key_targets_device(state_key, device_id):
        found.append(("state_key", state_key, "trigger"))
    pattern = getattr(trigger, "event_pattern", None)
    if _event_pattern_targets_device(pattern, device_id):
        found.append(("event_pattern", pattern, "trigger"))
    state_value = getattr(trigger, "state_value", None)
    if getattr(trigger, "type", None) == "state_change" and _value_names_device(state_value, device_id):
        found.append(("state_value", state_value, "trigger"))
    return found + _guard_fields(trigger, device_id)


def _guard_fields(trigger: Any, device_id: str) -> list[tuple[str, Any, str]]:
    """Each guard of one trigger that names the device: its key, or failing
    that a key its value names."""
    found: list[tuple[str, Any, str]] = []
    for condition in getattr(trigger, "conditions", None) or []:
        if _key_targets_device(getattr(condition, "key", None), device_id):
            found.append(("condition", condition.key, "trigger condition"))
        elif _value_names_device(getattr(condition, "value", None), device_id):
            found.append(("condition_value", condition.value, "trigger condition"))
    return found


def _trigger_references(macro: Any, trigger: Any, device_id: str) -> list[DeviceReference]:
    """What one trigger of ``macro`` says about the device, field by field."""
    where = {
        "macro_id": macro.id,
        "macro_name": macro.name,
        "trigger_id": getattr(trigger, "id", "") or "",
    }
    return [
        DeviceReference(
            kind="trigger",
            message=f'Macro "{macro.name}" {said}: {value}',
            where={**where, "field": field, "value": value},
        )
        for field, value, said in _trigger_fields(trigger, device_id)
    ]


def _event_pattern_targets_device(pattern: Any, device_id: str) -> bool:
    """True when an event trigger pattern targets the device.

    Device lifecycle events are ``device.<event>.<deviceId>`` (connected,
    disconnected, error, ...), so the id is matched only as a whole dotted
    segment -- never ``proj10`` for ``proj1`` -- and a wildcard glob that fans
    out to every device is not a reference to this one.
    """
    if not isinstance(pattern, str) or not pattern.startswith("device."):
        return False
    return device_id in pattern.split(".")


#: Where a reference kept in a matrix row's own route is said to be.
ROW_ROUTES_SLOT = "matrix_config.destinations"

#: Where a custom control's, or a custom page's, grant of the device is said to be.
GRANT_SLOT = "grant.devices"


def _grant_names_device(holder: Any, device_id: str) -> bool:
    """Whether a control's or a page's grant lists the device among those it
    may read and command. A grant names devices by id, not by state key."""
    grant = getattr(holder, "grant", None)
    devices = grant.get("devices") if isinstance(grant, dict) else getattr(grant, "devices", None)
    return isinstance(devices, list) and device_id in devices


def _row_routes_reference_device(element: Any, device_id: str, project: Any) -> bool:
    """Whether a matrix row's own route names the device. The panel runs it
    instead of the element's ``do.route`` for that row
    (``ui_events.DESTINATION_ROUTE``), so it is a ``do`` binding kept in
    ``matrix_config``: every row's is read, as written, whichever row a route
    reaches."""
    if getattr(element, "type", None) != "matrix":
        return False
    return any(
        isinstance(row.get(DESTINATION_ROUTE), list)
        and _tree_references_device(row[DESTINATION_ROUTE], device_id, project)
        for row in resolve_axis(getattr(element, "matrix_config", None), "destinations")
    )


def _element_reference(
    element: Any, device_id: str, project: Any, message: str, where: dict[str, Any]
) -> DeviceReference | None:
    """One UI element's reference, with the binding slots that carry it.

    The verdict is taken over the whole ``bindings`` dict, which is the walk the
    Builder makes, a matrix's row routes (``ROW_ROUTES_SLOT``), the live names
    of a control's own rows (``live_names.named_rows``) and a custom control's
    grant (``GRANT_SLOT``); the per-slot pass only fills in WHICH
    slots so a caller can go straight to them. It never changes the answer.
    """
    bindings = getattr(element, "bindings", None) or {}
    slots = _naming_slots(element, bindings, device_id, project)
    if not slots and not _tree_references_device(bindings, device_id, project):
        return None
    return DeviceReference(kind="binding", message=message, where={**where, "slots": slots})


def _naming_slots(element: Any, bindings: Any, device_id: str, project: Any) -> list[str]:
    """Which of an element's slots name the device: its binding keys, then a
    matrix's row routes, then a list whose rows have live names of it, then its
    grant."""
    slots = sorted(
        slot
        for slot, binding in bindings.items()
        if _tree_references_device(binding, device_id, project)
    )
    if _row_routes_reference_device(element, device_id, project):
        slots.append(ROW_ROUTES_SLOT)
    slots += sorted({name for name, key, _row in named_rows(element) if _key_targets_device(key, device_id)})
    if _grant_names_device(element, device_id):
        slots.append(GRANT_SLOT)
    return slots


def _page_references(page: Any, device_id: str, project: Any) -> list[DeviceReference]:
    """One page's references: the page's own grant, when it is handed over to
    markup and lists the device, then each of its elements."""
    refs: list[DeviceReference] = []
    if _grant_names_device(page, device_id):
        refs.append(DeviceReference(
            kind="binding",
            message=f'UI page "{page.name}"',
            where={"page_id": page.id, "slots": [GRANT_SLOT]},
        ))
    for element in page.elements or []:
        ref = _element_reference(
            element, device_id, project,
            f'UI page "{page.name}" element "{element.label or element.id}"',
            {"page_id": page.id, "element_id": element.id},
        )
        if ref is not None:
            refs.append(ref)
    return refs


def find_device_references(project: Any, device_id: str) -> list[DeviceReference]:
    """Everything in the project that still names ``device_id``.

    Walked in a fixed order -- device groups, then each macro's steps and
    triggers, then each page (its own grant, then its elements), then master
    elements, then each plugin's settings -- because the Builder walks it in
    that order and the two are compared finding for finding.
    """
    refs: list[DeviceReference] = []

    # Device group membership. A group.command acts on this device, and an id
    # left behind in a group after the delete is itself a broken reference.
    for group in getattr(project, "device_groups", None) or []:
        if device_id in (group.device_ids or []):
            refs.append(DeviceReference(
                kind="device_group",
                message=f'Device group "{group.name}"',
                where={"group_id": group.id, "group_name": group.name},
            ))

    for macro in getattr(project, "macros", None) or []:
        step_hits = _count_step_references(macro.steps, device_id, project)
        if step_hits > 0:
            refs.append(DeviceReference(
                kind="macro",
                message=f'Macro "{macro.name}": {step_hits} step(s)',
                where={"macro_id": macro.id, "macro_name": macro.name, "steps": step_hits},
            ))
        for trigger in getattr(macro, "triggers", None) or []:
            refs.extend(_trigger_references(macro, trigger, device_id))

    ui = getattr(project, "ui", None)
    for page in getattr(ui, "pages", None) or []:
        refs.extend(_page_references(page, device_id, project))

    # Master elements are repeated across pages and carry their own bindings, so
    # a device named only by one is bound on every page it appears on -- and was
    # invisible to all three of the old scanners.
    for master in getattr(ui, "master_elements", None) or []:
        ref = _element_reference(
            master, device_id, project,
            f'UI master element "{master.label or master.id}"',
            {"element_id": master.id},
        )
        if ref is not None:
            refs.append(ref)

    return refs + _plugin_references(project, device_id)


def plugin_finding(setting: dict[str, str]) -> tuple[str, dict[str, str]]:
    """The sentence and the ids for one plugin setting a walk reports
    (``plugin_config.project_config_references``): ``Plugin "<name>":
    <place>``, and the plugin, its name, the place and, for a setting its
    schema types, the field. The macro walk reports one the same way."""
    where = {key: value for key, value in setting.items() if key not in ("type", "value")}
    return f'Plugin "{setting["plugin_name"]}": {setting["place"]}', where


def _setting_as_binding(setting: dict[str, str]) -> Any:
    """A plugin setting as the walk reads a binding (``_tree_references_device``):
    a device setting as an action naming that device, a state key as the key.
    Any other type names no device; a command is named beside its device,
    which is the reference. The Builder's ``settingAsBinding`` is the same."""
    if setting["type"] == "device_ref":
        return {"device": setting["value"]}
    return setting["value"] if setting["type"] == "state_key" else None


def _plugin_references(project: Any, device_id: str) -> list[DeviceReference]:
    """Each plugin setting that names the device, plugin by plugin in the
    project's order, one finding per place: a control surface's key that
    sends to the device and shows one of its keys is one place."""
    refs: list[DeviceReference] = []
    placed: set[tuple[str, str]] = set()
    for setting in project_config_references(getattr(project, "plugins", None)):
        place = (setting["plugin_id"], setting["place"])
        if place in placed or not _tree_references_device(_setting_as_binding(setting), device_id, project):
            continue
        placed.add(place)
        message, where = plugin_finding(setting)
        refs.append(DeviceReference(kind="plugin", message=message, where=where))
    return refs


def drop_device_from_groups(groups: Any, device_id: str) -> list[Any]:
    """Every group with ``device_id`` removed from its membership.

    Returns the new list; groups that did not list it come back untouched, and
    a group left empty is kept rather than deleted (see the module docstring).
    Mirrors ``monitors.drop_monitors_for_device``, which every delete door
    already calls beside this one.
    """
    swept: list[Any] = []
    for group in groups or []:
        members = list(group.device_ids or [])
        if device_id in members:
            group = group.model_copy(
                update={"device_ids": [d for d in members if d != device_id]}
            )
        swept.append(group)
    return swept


def find_script_references(project: Any, scripts_dir: Path, ref_id: str) -> list[dict[str, Any]]:
    """Grep the project's scripts for ``ref_id``.

    Deliberately a plain substring test and deliberately not part of the
    parity corpus: a script is Python the platform does not parse, the Builder
    cannot read one at all, and a loose hit before a destructive delete is a
    cheap warning while a missed one is a broken room. Paths are
    containment-checked like the scripts API route, and ``scripts_dir`` is
    passed in rather than assumed -- the scripts live beside the LOADED project
    file, and every non-dev deployment puts that somewhere other than
    ``projects/default``.
    """
    from openavc.utils.paths import safe_path_within

    hits: list[dict[str, Any]] = []
    for script in getattr(project, "scripts", None) or []:
        try:
            script_path = safe_path_within(scripts_dir, script.file)
            if script_path is None or not script_path.exists():
                continue
            if ref_id in script_path.read_text(encoding="utf-8"):
                hits.append({"script_id": script.id, "file": script.file})
        except (OSError, UnicodeDecodeError):
            log.debug("Failed to read script '%s' for reference check", script.file)
    return hits


_REPORT_KEYS = {
    "device_group": "device_groups",
    "macro": "macros",
    "trigger": "triggers",
    "binding": "bindings",
    "plugin": "plugins",
    "script": "scripts",
}


def as_reference_report(
    refs: Iterable[DeviceReference | MacroReference], scripts: list[dict[str, Any]] | None = None
) -> dict[str, list[dict[str, Any]]]:
    """The references as one JSON body, grouped by kind, empties dropped.

    A device's references and a macro's (``macro_references``, whose kinds are
    some of these) are reported through it alike, so a delete answers the same
    way whatever it deleted. A macro's scripts come as findings of their own
    (``find_macro_uses``), a device's as ``scripts``, the grep's hits.

    One shape for both doors: it is what ``DELETE /api/devices/{id}`` returns
    and what the AI's ``delete_device`` and ``check_references`` hand back, so a
    person reading an API response and an AI reading a tool result are looking
    at the same thing. Each entry carries its sentence alongside its ids --
    the ids are for going and fixing it, the sentence is for saying what it is.
    """
    report: dict[str, list[dict[str, Any]]] = {}
    for ref in refs:
        report.setdefault(_REPORT_KEYS[ref.kind], []).append({**ref.where, "message": ref.message})
    if scripts:
        report.setdefault("scripts", []).extend(scripts)
    return report
