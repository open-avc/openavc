"""What in this project still names a macro, asked once for every door.

A macro is reached from more places than the one that runs it on a press. By
the time somebody deletes one it may be called by another macro's step (inside
a conditional's branch as easily as at the top), fired after another macro's
run by an event trigger on ``macro.completed.<id>``, run by a control on every
page through a master element, run by a matrix's preset button, shown as a
progress readout, and run by a script. Deleting it breaks none of them loudly:
the calling step fails at run time, the trigger never fires again, and the
button takes a press and does nothing.

So this answers the question the delete doors ask -- what will this orphan --
in one place, built as ``device_references`` is: it reports, never refuses,
never edits. What to do about a calling step or a bound control is the
author's call.

What names a macro
------------------
- **Another macro's step.** A ``macro`` step naming it, counted per macro with
  the steps inside conditional branches included. The macro's own steps are
  left out: they go with it.
- **Another macro's trigger.** An event trigger whose pattern is
  ``macro.<event>.<id>`` -- ``macro.completed.<id>`` when the run finished,
  ``macro.error.<id>`` when it stopped on a failed step, and the rest of the
  family in ``event_bus.EVENTS``. The id is matched as the third segment, never
  anywhere in the pattern, so a macro whose id is ``completed`` is not named by
  ``macro.completed.lights_on``; and a glob such as ``macro.completed.*``
  listens to every macro, which is not a reference to this one. The macro's own
  triggers go with it, like its steps.
- **A control.** Any object in a control's bindings, or in a matrix's
  ``matrix_config``, whose ``macro`` is the id: a Run Macro action wherever an
  action can sit (a press list, a held Off or Long Press action, a value_map's
  options, a matrix row's own route), a macro's progress shown as a value, and a
  matrix preset button. One finding per control, naming the slots that carry
  it. Page elements, then master elements, which are drawn on every page they
  list.
- **A custom control's own code.** A control or a page handed over to markup
  runs a macro by naming it in a message to the panel, so its code (the entry
  file and what it loads, comments left out: ``custom_ui_review.control_text``)
  is searched for the id as text, wherever ``page_references.custom_file_places``
  finds a ``custom_file``, master elements included. Read only when the caller hands over the files
  (``control_text``); the finding names the slot ``custom_file``.
- **A plugin's settings.** A setting its schema types as a macro
  (``macro_ref``), a group's or a list row's included, and a macro the plugin
  names in a layout of its own (a control surface's keys), as
  ``plugin_config.config_references`` reads them: one finding per setting, in
  the place a person finds it. A plugin switched off is read too, since
  switching it on runs its settings; one that is not installed is not, since
  nothing says how to read its settings.
- **A script.** Python the platform does not parse, so it is a plain text
  search (``device_references.find_script_references``), one finding per
  script naming its file. A loose hit before a delete is a cheap warning; a
  missed one is a button that stops working.

``find_macro_uses`` is the walk with the project's files read: the custom
controls' code in its ``ui/`` folder and the scripts beside it. Both doors
ask it: the AI's ``check_references`` and ``delete_macro``, reported through
``device_references.as_reference_report`` in the device report's shape, and
``POST /api/macros/{id}/references``, which the IDE's delete dialog posts its
unsaved macros and UI to and lists in the walk's order.

The helpers the walk is built on (``count_steps``, ``tree_has``,
``binding_slots``, ``ui_elements``) take what they look for as a function, so
the AI's variable check walks a project with the same ones.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from openavc.core.custom_ui_review import control_text_reader
from openavc.core.device_references import find_script_references
from openavc.core.plugin_config import ConfigReference, config_references, plugin_name
from openavc.core.project_unit import SCRIPTS_DIR, UI_DIR
from openavc.ui.page_references import custom_file_places

#: The first segment of every event a macro's run sends (``event_bus.EVENTS``).
MACRO_EVENT_PREFIX = "macro"

#: Where a reference in a custom control's own code is said to be.
CUSTOM_FILE_SLOT = "custom_file"


@dataclass(frozen=True)
class MacroReference:
    """One thing that still names the macro.

    ``message`` is the finding in one self-contained sentence, phrased as the
    device walk phrases the same dependency. ``kind`` groups them (``macro``,
    ``trigger``, ``binding``, ``plugin``, ``script``); ``where`` carries the
    ids a caller needs to go and fix the reference.
    """

    kind: str
    message: str
    where: dict[str, Any] = field(default_factory=dict)


class PlacedElement(NamedTuple):
    """A control with where it lives: the ids to find it, and how to say it."""

    where: dict[str, Any]
    said: str
    element: Any


def count_steps(steps: Any, matches: Callable[[Any], bool]) -> int:
    """Count the steps ``matches`` accepts, conditional branches included."""
    count = 0
    for step in steps or []:
        if matches(step):
            count += 1
        count += count_steps(getattr(step, "then_steps", None), matches)
        count += count_steps(getattr(step, "else_steps", None), matches)
    return count


def tree_has(value: Any, matches: Callable[[Any], bool]) -> bool:
    """True when ``matches`` accepts any node of a value tree, at any depth."""
    if matches(value):
        return True
    if isinstance(value, (list, tuple)):
        return any(tree_has(v, matches) for v in value)
    if isinstance(value, dict):
        return any(tree_has(v, matches) for v in value.values())
    return False


def binding_slots(bindings: Any, matches: Callable[[Any], bool]) -> list[str]:
    """The slots of a control's bindings where ``matches`` finds a use.

    A control saves ``{"show": {"look": ..., "value": ...}, "do": {"press":
    [...]}}``, and the use can sit at any depth under a slot (an action in a
    press list, a key in a look), so each slot is walked whole and named the
    way it is written: ``do.press``, ``show.look``.
    """
    if not isinstance(bindings, dict):
        return []
    slots = []
    for group, inner in bindings.items():
        if isinstance(inner, dict):
            slots += [
                f"{group}.{slot}" for slot, binding in inner.items()
                if tree_has(binding, matches)
            ]
        elif tree_has(inner, matches):
            slots.append(group)
    return slots


def ui_elements(project: Any) -> Iterator[PlacedElement]:
    """Every control with where it lives: page elements, then master elements."""
    ui = getattr(project, "ui", None)
    for page in getattr(ui, "pages", None) or []:
        for element in page.elements or []:
            yield PlacedElement(
                {"page_id": page.id, "element_id": element.id},
                f'UI page "{page.name}" element "{element.label or element.id}"',
                element,
            )
    for master in getattr(ui, "master_elements", None) or []:
        yield PlacedElement(
            {"element_id": master.id},
            f'UI master element "{master.label or master.id}"',
            master,
        )


def _matrix_slots(element: Any, matches: Callable[[Any], bool]) -> list[str]:
    """The ``matrix_config`` parts of a matrix where ``matches`` finds a use: a
    preset button's macro (``matrix_config.presets``), a row's own route
    (``matrix_config.destinations``, the device walk's ``ROW_ROUTES_SLOT``).
    Read on a matrix only, as the device walk reads it: another control's
    leftover ``matrix_config`` runs nothing."""
    matrix_config = getattr(element, "matrix_config", None)
    if getattr(element, "type", None) != "matrix" or not isinstance(matrix_config, dict):
        return []
    return [f"matrix_config.{part}" for part, value in matrix_config.items() if tree_has(value, matches)]


def pattern_names_macro(pattern: Any, macro_id: str) -> bool:
    """True when an event pattern listens to this macro's runs:
    ``macro.<event>.<id>``, the id the whole third segment."""
    if not isinstance(pattern, str):
        return False
    parts = pattern.split(".")
    return len(parts) == 3 and parts[0] == MACRO_EVENT_PREFIX and parts[2] == macro_id


def _calls_macro(macro_id: str) -> Callable[[Any], bool]:
    """Whether a step is a ``macro`` step that runs ``macro_id``."""
    return lambda step: getattr(step, "action", None) == "macro" and getattr(step, "macro", None) == macro_id


def _trigger_reference(macro: Any, trigger: Any, macro_id: str) -> MacroReference | None:
    """One trigger of ``macro`` that listens to ``macro_id``'s runs, or None."""
    pattern = getattr(trigger, "event_pattern", None)
    if not pattern_names_macro(pattern, macro_id):
        return None
    return MacroReference(
        kind="trigger",
        message=f'Macro "{macro.name}" trigger: {pattern}',
        where={
            "macro_id": macro.id,
            "macro_name": macro.name,
            "trigger_id": getattr(trigger, "id", "") or "",
            "field": "event_pattern",
            "value": pattern,
        },
    )


def _macro_references(macro: Any, macro_id: str) -> list[MacroReference]:
    """What one other macro says about ``macro_id``: its calling steps, counted,
    then each of its triggers on ``macro_id``'s runs."""
    refs: list[MacroReference] = []
    calls = count_steps(macro.steps, _calls_macro(macro_id))
    if calls:
        refs.append(MacroReference(
            kind="macro",
            message=f'Macro "{macro.name}": {calls} step(s)',
            where={"macro_id": macro.id, "macro_name": macro.name, "steps": calls},
        ))
    triggers = (_trigger_reference(macro, t, macro_id) for t in getattr(macro, "triggers", None) or [])
    return refs + [ref for ref in triggers if ref is not None]


def _binding_references(project: Any, macro_id: str) -> list[MacroReference]:
    """Each control whose bindings or ``matrix_config`` name the macro, page
    elements then master elements, naming the slots that carry it."""

    def names_macro(node: Any) -> bool:
        return isinstance(node, dict) and node.get("macro") == macro_id

    refs: list[MacroReference] = []
    for placed in ui_elements(project):
        element = placed.element
        slots = binding_slots(getattr(element, "bindings", None), names_macro) + _matrix_slots(element, names_macro)
        if slots:
            refs.append(MacroReference(kind="binding", message=placed.said, where={**placed.where, "slots": slots}))
    return refs


def _custom_code_reference(page: Any, use: Any, masters: dict[str, Any]) -> MacroReference:
    """The finding for one ``custom_file`` use whose code names the macro: a
    page handed over to markup, a control on a page, or a master element
    (``page`` None)."""
    if use.what == "page":
        return MacroReference(
            kind="binding",
            message=f'UI page "{page.name}"',
            where={"page_id": page.id, "slots": [CUSTOM_FILE_SLOT]},
        )
    if page is None:
        return MacroReference(
            kind="binding",
            message=f'UI master element "{masters.get(use.holder_id) or use.holder_id}"',
            where={"element_id": use.holder_id, "slots": [CUSTOM_FILE_SLOT]},
        )
    labels = {element.id: element.label for element in page.elements or []}
    return MacroReference(
        kind="binding",
        message=f'UI page "{page.name}" element "{labels.get(use.holder_id) or use.holder_id}"',
        where={"page_id": page.id, "element_id": use.holder_id, "slots": [CUSTOM_FILE_SLOT]},
    )


def _custom_code_references(
    project: Any, macro_id: str, control_text: Callable[[str], str],
) -> list[MacroReference]:
    """Each page handed over to markup, custom control and custom master
    element whose own code names the macro (``custom_file_places``)."""
    ui = getattr(project, "ui", None)
    masters = {m.id: m.label for m in getattr(ui, "master_elements", None) or []}
    return [
        _custom_code_reference(page, use, masters)
        for page, use in custom_file_places(project)
        if macro_id in control_text(use.file)
    ]


def _plugin_references(project: Any, macro_id: str) -> list[MacroReference]:
    """Each plugin setting that names the macro, plugin by plugin in the
    project's order, each in the place a person finds it."""
    return [
        _plugin_reference(plugin_id, ref)
        for plugin_id, entry in (getattr(project, "plugins", None) or {}).items()
        for ref in config_references(plugin_id, getattr(entry, "config", None))
        if ref.type == "macro_ref" and ref.value == macro_id
    ]


def _plugin_reference(plugin_id: str, ref: ConfigReference) -> MacroReference:
    """The finding for one plugin setting that runs the macro; ``field``,
    its path in the saved config, for a setting the plugin's schema types."""
    name = plugin_name(plugin_id)
    where = {"plugin_id": plugin_id, "plugin_name": name, "place": ref.where}
    if ref.field:
        where["field"] = ref.field
    return MacroReference(kind="plugin", message=f'Plugin "{name}": {ref.where}', where=where)


def find_macro_references(
    project: Any, macro_id: str, *, control_text: Callable[[str], str] | None = None,
) -> list[MacroReference]:
    """Everything in the project that still names ``macro_id``.

    Walked in a fixed order -- each other macro's steps and triggers, then page
    elements, then master elements -- the device walk's order. With
    ``control_text`` (``custom_ui_review.control_text_reader``), the custom
    controls and pages whose own code names it come next. Each plugin's
    settings come last.
    """
    others = (m for m in getattr(project, "macros", None) or [] if m.id != macro_id)
    refs = [ref for macro in others for ref in _macro_references(macro, macro_id)]
    refs += _binding_references(project, macro_id)
    if control_text is not None:
        refs += _custom_code_references(project, macro_id, control_text)
    return refs + _plugin_references(project, macro_id)


def _script_reference(hit: dict[str, Any]) -> MacroReference:
    """The finding for one script whose text names the macro."""
    return MacroReference(kind="script", message=f'Script "{hit["file"]}"', where=dict(hit))


def find_macro_uses(project: Any, macro_id: str, project_dir: Path) -> list[MacroReference]:
    """Everything that still names ``macro_id``, the project's files read:
    the walk (``find_macro_references``) with the custom controls' code in
    ``project_dir``'s ``ui/`` folder, then each script in its ``scripts/``
    folder whose text names it. ``project_dir`` is the loaded project file's
    folder, wherever the deployment keeps it."""
    control_text = control_text_reader(project_dir / UI_DIR)
    refs = find_macro_references(project, macro_id, control_text=control_text)
    scripts = find_script_references(project, project_dir / SCRIPTS_DIR, macro_id)
    return refs + [_script_reference(hit) for hit in scripts]
