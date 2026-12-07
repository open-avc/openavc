"""The override table: what a ``ui.<element id>.<property>`` key changes on a panel control.

A macro step, a button's Set Variable or Control action, a script or the AI writes
``ui.<element id>.<property>``, and every panel showing that control draws the value
over whatever the control's own bindings drew; clearing the key puts the control
back as authored. ``OVERRIDE_PROPERTIES`` is the one list of those properties: each
one's name, what the IDE calls it, the kind of value it takes, the hint the IDE
shows, and the element types it applies to (none named: every type).

``python -m openavc.ui.overrides_gen`` renders it into the panel
(``web/panel/modules/override_properties.gen.js``, the names ``overrides.js``
draws a row for) and the IDE
(``web/programmer/src/api/uiOverrides.gen.ts``, which the key pickers and the script
editor read through ``uiOverrideProperties.ts``). A new property is a row here, then
its drawing row in ``overrides.js``, then the docs' lists;
``tests/test_ui_override_properties_mirror.py`` fails until all three agree.

THE judgement of a ``ui.`` write is here too: :func:`override_key_note` says,
from the project's controls (:func:`project_controls`) and this table, when a
key changes nothing on a panel, naming the control the project does not have
or the properties the panel draws on the one it does. A write is never refused
for it (a ``ui.`` key is also plain state an outside client may keep): REST,
the Programmer's WebSocket and the AI's state tool store it and answer with
the sentence (:func:`override_write_note`), and the script check and the macro
lint mark the line or step with it (:func:`override_notes`).

When a key ends is ``core/project_reconcile``'s: a change that takes a control
away (deleted, renamed, or a project replacing the running one) ends every
key under its id, read through :func:`project_controls`; what still names a
deleted control is ``ui/control_references``'.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from openavc.ui.page_structure import placed_controls

#: The kinds of value a property takes, as the IDE's pickers type them: a boolean
#: one is picked Yes / No, because the panel hides a control on ``false`` only.
KINDS = ("string", "boolean", "number")


@dataclass(frozen=True)
class OverrideProperty:
    name: str
    """The key's last part: ``ui.<element id>.<name>``."""
    label: str
    """What the author picks it by."""
    kind: str
    """The kind of value it takes, one of ``KINDS``."""
    hint: str
    """What it does, shown beside it in the IDE."""
    applies_to: tuple[str, ...] = ()
    """The element types the panel draws it on; empty for every type."""


OVERRIDE_PROPERTIES: tuple[OverrideProperty, ...] = (
    OverrideProperty(
        "label", "Label", "string",
        "The words on the control, or its caption, replacing the ones it was given.",
    ),
    OverrideProperty("visible", "Visible", "boolean", "Show or hide the control. No hides it."),
    OverrideProperty("bg_color", "Background color", "string", "A CSS color, e.g. #e67e22."),
    OverrideProperty("text_color", "Text color", "string", "A CSS color, e.g. #ffffff."),
    OverrideProperty("opacity", "Opacity", "number", "0 to 1. Below 1 fades the control."),
    OverrideProperty(
        "url", "URL", "string",
        "The page a Web Page element shows, in place of its own URL. Clearing the key puts "
        "that one back.",
        applies_to=("web",),
    ),
)

#: The namespace an override key is written under: ``ui.<element id>.<property>``.
OVERRIDE_PREFIX = "ui."


def drawn_on(element_type: str) -> tuple[str, ...]:
    """The properties the panel draws on a control of ``element_type``, in the table's order."""
    return tuple(
        p.name for p in OVERRIDE_PROPERTIES
        if not p.applies_to or element_type in p.applies_to
    )


def _read(holder: Any, name: str) -> Any:
    if isinstance(holder, Mapping):
        return holder.get(name)
    return getattr(holder, name, None)


def _listed(holder: Any, name: str) -> list:
    value = _read(holder, name)
    return list(value) if isinstance(value, (list, tuple)) else []


def project_controls(project: Any) -> dict[str, str]:
    """Each control in ``project`` a panel can draw an override on, by id: its
    type. Every page's controls (a sub-page is a page) and the master
    elements; a project model or its JSON alike."""
    ui = _read(project, "ui")
    placed = placed_controls(_listed(ui, "pages"), _listed(ui, "master_elements"))
    return {str(element_id): str(_read(control, "type")) for _page, element_id, control in placed}


def _and_listed(names: tuple[str, ...]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def drawn_words() -> str:
    """The table in one phrase, for a sentence that names every property:
    what the panel draws on every control, then what it draws on some types
    only (``url on a 'web' control``)."""
    every = tuple(p.name for p in OVERRIDE_PROPERTIES if not p.applies_to)
    some = [
        f"{p.name} on a {' or '.join(repr(t) for t in p.applies_to)} control"
        for p in OVERRIDE_PROPERTIES if p.applies_to
    ]
    return ", and ".join([f"{_and_listed(every)} on every control", *some])


def _built_when_run(key: str) -> bool:
    """A key as a script or step writes one it fills in when it runs."""
    return "*" in key or "$" in key


def override_key_note(key: str, controls: Mapping[str, str]) -> str | None:
    """Why a write of ``key`` changes nothing on a panel, judged against
    ``controls`` (:func:`project_controls`): the control it names is not in
    the project, or the panel does not draw that property on it. None for a
    key the panel draws, any key outside ``ui.``, and a key built when it runs
    (``*`` or ``$`` in it), which names no control to judge."""
    if not key.startswith(OVERRIDE_PREFIX) or _built_when_run(key):
        return None
    element_id, _, prop = key[len(OVERRIDE_PREFIX):].partition(".")
    element_type = controls.get(element_id)
    if element_type is None:
        return (
            f"No control in this project has the id '{element_id}', so '{key}' changes "
            f"nothing on a panel. Check the control's id in the UI Builder."
        )
    drawn = drawn_on(element_type)
    if prop in drawn:
        return None
    return (
        f"The panel draws {_and_listed(drawn)} on '{element_id}', and '{key}' names "
        f"none of them, so it changes nothing on a panel."
    )


def override_write_note(key: str, project: Any) -> str | None:
    """:func:`override_key_note` for one write a door takes, against
    ``project``'s controls; None with no project."""
    if project is None or not key.startswith(OVERRIDE_PREFIX):
        return None
    return override_key_note(key, project_controls(project))


def with_override_warning(answer: dict[str, Any], key: str, project: Any) -> dict[str, Any]:
    """``answer`` (a door's reply to a write it stored) with ``warning`` added
    when :func:`override_write_note` has one for ``key``."""
    warning = override_write_note(key, project)
    return {**answer, "warning": warning} if warning else answer


def override_notes(project: Any) -> Callable[[str], str | None]:
    """:func:`override_key_note` for every write one lint reads, against
    ``project``'s controls, read once; with no project, never a note."""
    if project is None:
        return lambda _key: None
    controls = project_controls(project)
    return lambda key: override_key_note(key, controls)
