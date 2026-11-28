"""The picker on the Theme Studio's preview names the section a click opens.

Hovering a control in the Theme Studio's preview outlines it and shows a name
tag; clicking it opens that kind of control's section in the editor. The tag is
drawn by the panel (`THEME_STUDIO_NAMES` in `web/panel/modules/theme.js`); the
sections are the Builder's (`ELEMENT_SECTIONS` in `elementControls.ts`), each
named as the element palette names its type (`ELEMENT_TYPES` in
`uiBuilderHelpers.ts`). The panel's list is a hand-written copy of the
palette's names, in another language. A type renamed on one side only would tag
a control "Group" and open "Container".

Read with a regex rather than executed, like `test_ui_override_properties_mirror.py`:
the point is to catch one side being edited without the other.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
THEME_JS = REPO / "openavc" / "web" / "panel" / "modules" / "theme.js"
UI_BUILDER = REPO / "openavc" / "web" / "programmer" / "src" / "components" / "ui-builder"
SECTIONS_TS = UI_BUILDER / "elementControls.ts"
PALETTE_TS = UI_BUILDER / "uiBuilderHelpers.ts"

#: `button: 'Button',` inside the THEME_STUDIO_NAMES object.
_PANEL_NAME = re.compile(r"""\b([a-z_]+):\s*'([^']+)'""")

#: `type: "button",` followed by `controls: [` in one ELEMENT_SECTIONS entry.
_SECTION = re.compile(r"""type:\s*"([a-z_]+)",\s*\n\s*controls:""")

#: `{ type: "group", label: "Container", ...` in one ELEMENT_TYPES entry.
_PALETTE_ENTRY = re.compile(r"""\{\s*type:\s*"([a-z_]+)",\s*label:\s*"([^"]+)\"""")


def _block(path: Path, opening: str, closing: str) -> str:
    src = path.read_text(encoding="utf-8")
    start = src.index(opening)
    return src[start:src.index(closing, start)]


def _panel_names() -> dict[str, str]:
    found = dict(_PANEL_NAME.findall(_block(THEME_JS, "export const THEME_STUDIO_NAMES = {", "};")))
    assert found, "found no names in THEME_STUDIO_NAMES -- the regex is stale"
    return found


def _section_types() -> list[str]:
    found = _SECTION.findall(_block(SECTIONS_TS, "export const ELEMENT_SECTIONS", "\n];"))
    assert found, "found no sections in ELEMENT_SECTIONS -- the regex is stale"
    return found


def _palette_names() -> dict[str, str]:
    found = dict(_PALETTE_ENTRY.findall(_block(PALETTE_TS, "export const ELEMENT_TYPES", "\n];")))
    assert found, "found no entries in ELEMENT_TYPES -- the regex is stale"
    return found


def test_every_section_is_a_type_the_palette_names():
    unnamed = sorted(set(_section_types()) - set(_palette_names()))
    assert not unnamed, f"a Theme Studio section whose type the element palette does not list: {unnamed}"


def test_the_picker_names_each_control_after_its_section():
    palette = _palette_names()
    sections = {type_: palette[type_] for type_ in _section_types() if type_ in palette}
    panel = _panel_names()
    assert panel == sections, (
        "the Theme Studio picker's names and the Builder's sections have drifted.\n"
        f"  named by the picker only: {sorted(set(panel.items()) - set(sections.items())) or 'none'}\n"
        f"  a section the picker names otherwise: {sorted(set(sections.items()) - set(panel.items())) or 'none'}\n"
        "Update THEME_STUDIO_NAMES in theme.js to the element palette's names."
    )
