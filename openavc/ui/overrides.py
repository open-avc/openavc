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
"""

from __future__ import annotations

from dataclasses import dataclass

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
