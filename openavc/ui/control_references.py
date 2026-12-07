"""What in a project still names a control once it is deleted.

A control is named elsewhere by its id, in four forms:

- ``ui.<id>.<property>``, one of its state keys: in a field named ``key``,
  ``state_key`` or ``source_key`` at any depth of a control's bindings, a
  matrix's ``matrix_config``, a control's ``visibility`` and a macro step's
  params; as a macro step's own key, a condition's key (a step's
  ``condition`` and ``skip_if``, a trigger's conditions), a trigger's
  ``state_key`` and a variable's ``source_key``;
- ``$ui.<id>.<property>``, a value read from that key when it runs: in any
  other text field at those depths, as a step's value, a condition's value
  and a trigger's own value (``state_value``);
- ``ui.<event>.<id>``, an event the panel sends when it is touched, as a
  trigger's event pattern;
- a Sub-page Container's id, as the ``container`` of a Show Sub-page action
  or macro step (``ui.subpage``) that switches it.

:func:`find_control_references` is what each still names it from, once the
control is gone: a control (by page, or a master), a macro whose steps do, a
trigger, a variable. :func:`control_reference_report` says each one, with the
scripts beside the project that name one of its keys (a plain text search,
``core/device_references.find_script_references``); the AI's delete of a
control or a master answers with it (``cloud/tools/ui_tools``), and the
reconcile ends the control's keys (``core/project_reconcile``). What to do
about a step or a binding is the author's. The Builder's delete asks its twin, ``controlReferences`` in
``components/ui-builder/projectRewrites.ts``, which reads the rename's own
walk: a place that names the control is a place a rename of it rewrites.
``tests/fixtures/control_reference_cases.json`` holds the two to one answer.
Scripts are not read here: a door that can read them greps for the key.
Duck-typed: a project model or its JSON alike.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from openavc.ui.overrides import OVERRIDE_PREFIX, project_controls

#: The fields whose text is a state key, wherever they sit in bindings or a
#: step's params; every other text field may hold a ``$`` value reference.
STATE_KEY_FIELDS = frozenset({"key", "state_key", "source_key"})

#: The action and step that switch a Sub-page Container, by its id.
SUBPAGE_SWITCH = "ui.subpage"

_PANEL_EVENT = re.compile(r"^ui\.([^.]+)\.([^.]+)$")


def _read(holder: Any, name: str) -> Any:
    if isinstance(holder, Mapping):
        return holder.get(name)
    return getattr(holder, name, None)


def _listed(holder: Any, name: str) -> list:
    value = _read(holder, name)
    return list(value) if isinstance(value, (list, tuple)) else []


def _id_text(value: Any) -> str:
    return value if isinstance(value, str) else ""


class _Named:
    """The tests of whether a value names one control, by its id."""

    def __init__(self, element_id: str) -> None:
        self.element_id = element_id
        self.key_prefix = f"{OVERRIDE_PREFIX}{element_id}."

    def key(self, value: Any) -> bool:
        """``ui.<id>.<property>``."""
        return isinstance(value, str) and value.startswith(self.key_prefix)

    def value(self, value: Any) -> bool:
        """``$ui.<id>.<property>``."""
        return isinstance(value, str) and value.startswith("$") and self.key(value[1:])

    def switch(self, holder: Any) -> bool:
        """A Show Sub-page action or step that switches the control."""
        return _read(holder, "action") == SUBPAGE_SWITCH and _read(holder, "container") == self.element_id

    def event(self, pattern: Any) -> bool:
        """``ui.<event>.<id>``."""
        found = _PANEL_EVENT.match(pattern) if isinstance(pattern, str) else None
        return found is not None and found.group(2) == self.element_id

    def tree(self, value: Any) -> bool:
        """Any JSON-shaped value, walked to the bottom: a key field naming a
        key, any other text field naming a value, a switch of the control.
        Text that is an item of a list is neither."""
        if isinstance(value, (list, tuple)):
            return any(self.tree(item) for item in value)
        if not isinstance(value, Mapping):
            return False
        if self.switch(value):
            return True
        return any(self._field(name, inner) for name, inner in value.items())

    def _field(self, name: str, value: Any) -> bool:
        if not isinstance(value, str):
            return self.tree(value)
        return self.key(value) if name in STATE_KEY_FIELDS else self.value(value)

    def condition(self, condition: Any) -> bool:
        return self.key(_read(condition, "key")) or self.value(_read(condition, "value"))

    def control(self, element: Any) -> bool:
        return any(self.tree(_read(element, part)) for part in ("bindings", "matrix_config", "visibility"))

    def step(self, step: Any) -> bool:
        return (
            self.switch(step)
            or self.key(_read(step, "key"))
            or self.value(_read(step, "value"))
            or self.tree(_read(step, "params"))
            or self.condition(_read(step, "condition"))
            or self.condition(_read(step, "skip_if"))
            or any(self.step(inner) for branch in ("then_steps", "else_steps")
                   for inner in _listed(step, branch))
        )

    def trigger(self, trigger: Any) -> bool:
        return (
            self.key(_read(trigger, "state_key"))
            or self.value(_read(trigger, "state_value"))
            or self.event(_read(trigger, "event_pattern"))
            or any(self.condition(c) for c in _listed(trigger, "conditions"))
        )


def _references(project: Any, named: _Named) -> Iterator[dict[str, Any]]:
    ui = _read(project, "ui")
    for page in _listed(ui, "pages"):
        for element in _listed(page, "elements"):
            if named.control(element):
                yield {"kind": "binding", "page_id": _id_text(_read(page, "id")),
                       "element_id": _id_text(_read(element, "id"))}
    for master in _listed(ui, "master_elements"):
        if named.control(master):
            yield {"kind": "binding", "element_id": _id_text(_read(master, "id"))}
    for macro in _listed(project, "macros"):
        macro_id = _id_text(_read(macro, "id"))
        if any(named.step(step) for step in _listed(macro, "steps")):
            yield {"kind": "macro", "macro_id": macro_id}
        for trigger in _listed(macro, "triggers"):
            if named.trigger(trigger):
                yield {"kind": "trigger", "macro_id": macro_id, "trigger_id": _id_text(_read(trigger, "id"))}
    for variable in _listed(project, "variables"):
        if named.key(_read(variable, "source_key")):
            yield {"kind": "variable", "variable_id": _id_text(_read(variable, "id"))}


def find_control_references(project: Any, element_id: str) -> list[dict[str, Any]]:
    """What ``project`` still names the control ``element_id`` from, in the
    project's order: each control (``binding``: its page and id, a master's id
    alone), each macro whose steps do (``macro``), each trigger (``trigger``:
    its macro and id) and each variable (``variable``). None while a control
    with that id is still in the project: nothing it names is left behind."""
    if element_id in project_controls(project):
        return []
    return list(_references(project, _Named(element_id)))


#: The report's list each kind of reference is in.
_REPORT_KEYS = {"binding": "bindings", "macro": "macros", "trigger": "triggers", "variable": "variables"}


def _names_by_id(holders: list) -> dict[str, str]:
    return {
        _id_text(_read(h, "id")): _id_text(_read(h, "name")) or _id_text(_read(h, "id"))
        for h in holders
    }


def _sentence(ref: dict[str, Any], element_id: str, pages: dict[str, str], macros: dict[str, str]) -> str:
    named = f'"{element_id}"'
    kind = ref["kind"]
    if kind == "binding" and "page_id" in ref:
        page = pages.get(ref["page_id"], ref["page_id"])
        return f'Control "{ref["element_id"]}" on page "{page}" still names {named}.'
    if kind == "binding":
        return f'Master control "{ref["element_id"]}" still names {named}.'
    if kind == "macro":
        return f'Macro "{macros.get(ref["macro_id"], ref["macro_id"])}" has steps that still name {named}.'
    if kind == "trigger":
        macro = macros.get(ref["macro_id"], ref["macro_id"])
        return f'Trigger "{ref["trigger_id"]}" of macro "{macro}" still names {named}.'
    return f'Variable "{ref["variable_id"]}" still follows a key of {named}.'


def control_reference_report(
    project: Any, element_id: str, scripts_dir: Path | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """:func:`find_control_references` as one JSON body grouped by kind
    (``bindings``, ``macros``, ``triggers``, ``variables``), each entry its
    ids and the sentence that says it, then ``scripts``: each script in
    ``scripts_dir`` whose text holds ``ui.<id>.``. Empty kinds are left out,
    and so is everything while a control with that id is still in the
    project."""
    if element_id in project_controls(project):
        return {}
    pages = _names_by_id(_listed(_read(project, "ui"), "pages"))
    macros = _names_by_id(_listed(project, "macros"))
    report: dict[str, list[dict[str, Any]]] = {}
    for ref in _references(project, _Named(element_id)):
        where = {k: v for k, v in ref.items() if k != "kind"}
        entry = {**where, "message": _sentence(ref, element_id, pages, macros)}
        report.setdefault(_REPORT_KEYS[ref["kind"]], []).append(entry)
    if scripts_dir is not None:
        from openavc.core.device_references import find_script_references

        scripts = find_script_references(project, scripts_dir, f"{OVERRIDE_PREFIX}{element_id}.")
        if scripts:
            report["scripts"] = scripts
    return report
