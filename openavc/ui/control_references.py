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
  and a trigger's own value (``state_value``), and inside the sentence of a
  help request's message (``value_resolver.embedded_refs``);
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
about a step or a binding is the author's. The Builder's delete asks its
twin, ``controlReferences`` in ``components/ui-builder/projectRewrites.ts``,
which reads the rename's own walk: a place that names the control is a place
a rename of it rewrites.
``tests/fixtures/control_reference_cases.json`` holds the two to one answer.
A project model is read as its JSON (``model_dump``), so the walk reads
plain values only and any JSON reads without raising.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from openavc.core.value_resolver import embedded_refs
from openavc.ui.live_names import named_rows
from openavc.ui.overrides import OVERRIDE_PREFIX, project_controls

#: The fields whose text is a state key, wherever they sit in bindings or a
#: step's params; every other text field may hold a ``$`` value reference.
STATE_KEY_FIELDS = frozenset({"key", "state_key", "source_key"})

#: The action and step that switch a Sub-page Container, by its id.
SUBPAGE_SWITCH = "ui.subpage"

#: The step whose message resolves references inside its sentence.
HELP_REQUEST = "help.request"

_PANEL_EVENT = re.compile(r"^ui\.([^.]+)\.([^.]+)$")


def _as_json(project: Any) -> Any:
    """A project model as its JSON; JSON as it is."""
    dump = getattr(project, "model_dump", None)
    return dump(mode="json") if callable(dump) else project


def _get(holder: Any, name: str) -> Any:
    return holder.get(name) if isinstance(holder, Mapping) else None


def _items(holder: Any, name: str) -> list:
    value = _get(holder, name)
    return value if isinstance(value, list) else []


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
        return _get(holder, "action") == SUBPAGE_SWITCH and _get(holder, "container") == self.element_id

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
        return self.key(_get(condition, "key")) or self.value(_get(condition, "value"))

    def control(self, element: Any) -> bool:
        return any(self.tree(_get(element, part)) for part in ("bindings", "matrix_config", "visibility")) or any(
            self.key(key) for _name, key, _row in named_rows(element)
        )

    def step(self, step: Any) -> bool:
        """A macro step, its branches' steps included."""
        return self._step_itself(step) or any(
            self.step(inner) for branch in ("then_steps", "else_steps") for inner in _items(step, branch)
        )

    def help_message(self, step: Any) -> bool:
        """A help request whose message names one of its values inside the sentence."""
        return _get(step, "action") == HELP_REQUEST and any(
            self.key(key) for key in embedded_refs(_get(step, "message"))
        )

    def _step_itself(self, step: Any) -> bool:
        return (
            self.switch(step)
            or self.key(_get(step, "key"))
            or self.value(_get(step, "value"))
            or self.help_message(step)
            or self.tree(_get(step, "params"))
            or self.condition(_get(step, "condition"))
            or self.condition(_get(step, "skip_if"))
        )

    def trigger(self, trigger: Any) -> bool:
        return (
            self.key(_get(trigger, "state_key"))
            or self.value(_get(trigger, "state_value"))
            or self.event(_get(trigger, "event_pattern"))
            or any(self.condition(c) for c in _items(trigger, "conditions"))
        )


def _control_references(ui: Any, named: _Named) -> Iterator[dict[str, Any]]:
    """Each control on each page, then each master, that names it."""
    for page in _items(ui, "pages"):
        page_id = _id_text(_get(page, "id"))
        for element in filter(named.control, _items(page, "elements")):
            yield {"kind": "binding", "page_id": page_id, "element_id": _id_text(_get(element, "id"))}
    for master in filter(named.control, _items(ui, "master_elements")):
        yield {"kind": "binding", "element_id": _id_text(_get(master, "id"))}


def _macro_references(macro: Any, named: _Named) -> Iterator[dict[str, Any]]:
    """The macro, when its steps name it, then each of its triggers that does."""
    macro_id = _id_text(_get(macro, "id"))
    if any(named.step(step) for step in _items(macro, "steps")):
        yield {"kind": "macro", "macro_id": macro_id}
    for trigger in filter(named.trigger, _items(macro, "triggers")):
        yield {"kind": "trigger", "macro_id": macro_id, "trigger_id": _id_text(_get(trigger, "id"))}


def _references(project: Any, named: _Named) -> Iterator[dict[str, Any]]:
    yield from _control_references(_get(project, "ui"), named)
    for macro in _items(project, "macros"):
        yield from _macro_references(macro, named)
    for variable in _items(project, "variables"):
        if named.key(_get(variable, "source_key")):
            yield {"kind": "variable", "variable_id": _id_text(_get(variable, "id"))}


def find_control_references(project: Any, element_id: str) -> list[dict[str, Any]]:
    """What ``project`` still names the control ``element_id`` from, in the
    project's order: each control (``binding``: its page and id, a master's id
    alone), each macro whose steps do (``macro``), each trigger (``trigger``:
    its macro and id) and each variable (``variable``). None while a control
    with that id is still in the project: nothing it names is left behind."""
    data = _as_json(project)
    if element_id in project_controls(data):
        return []
    return list(_references(data, _Named(element_id)))


#: The report's list each kind of reference is in.
_REPORT_KEYS = {"binding": "bindings", "macro": "macros", "trigger": "triggers", "variable": "variables"}


def _names_by_id(holders: list) -> dict[str, str]:
    return {
        _id_text(_get(h, "id")): _id_text(_get(h, "name")) or _id_text(_get(h, "id"))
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
    data = _as_json(project)
    if element_id in project_controls(data):
        return {}
    pages = _names_by_id(_items(_get(data, "ui"), "pages"))
    macros = _names_by_id(_items(data, "macros"))
    report: dict[str, list[dict[str, Any]]] = {}
    for ref in _references(data, _Named(element_id)):
        where = {k: v for k, v in ref.items() if k != "kind"}
        entry = {**where, "message": _sentence(ref, element_id, pages, macros)}
        report.setdefault(_REPORT_KEYS[ref["kind"]], []).append(entry)
    if scripts_dir is not None:
        from openavc.core.device_references import find_script_references

        scripts = find_script_references(project, scripts_dir, f"{OVERRIDE_PREFIX}{element_id}.")
        if scripts:
            report["scripts"] = scripts
    return report
