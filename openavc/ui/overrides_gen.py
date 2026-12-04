"""Render the override table into the panel and the IDE.

What a ``ui.<element id>.<property>`` key changes on a panel control is written once,
in ``openavc/ui/overrides.py``. This writes the property names to
``openavc/web/panel/modules/override_properties.gen.js`` (the panel draws a row for
each) and the whole table to
``openavc/web/programmer/src/api/uiOverrides.gen.ts`` (the IDE).

Data only. Run:  python -m openavc.ui.overrides_gen
A test compares both committed files against a fresh render, so a property changed
without regenerating, or a file edited by hand, fails CI.
"""

from __future__ import annotations

import json

from openavc.ui.overrides import OVERRIDE_PROPERTIES, OverrideProperty
from openavc.utils.generated import write_artifacts

TS_ARTIFACT = "openavc/web/programmer/src/api/uiOverrides.gen.ts"
PANEL_ARTIFACT = "openavc/web/panel/modules/override_properties.gen.js"

BANNER = """\
// GENERATED FILE - DO NOT EDIT.
// Rendered from the override table (openavc/ui/overrides.py).
// Regenerate with:  python -m openavc.ui.overrides_gen
// A test compares this file against a fresh render, so hand edits fail CI.
//
// Each property a `ui.<element id>.<property>` key changes on a panel control,
// in the order the IDE offers them.
"""

TS_BODY = """
/** One property a `ui.<element id>.<property>` key changes on a panel control. */
export interface UiOverrideProperty {
  /** The key suffix: `ui.<element id>.<name>`. */
  readonly name: string;
  /** What the author picks it by. */
  readonly label: string;
  /** The kind of value it takes, shown as the row's type badge. */
  readonly type: "string" | "boolean" | "number";
  readonly hint: string;
  /** The element types the panel reads it on, when that is not every type. A
   *  picker offers the key on those alone. */
  readonly appliesTo?: readonly string[];
}

export const UI_OVERRIDE_PROPERTIES: readonly UiOverrideProperty[] = %(table)s;
"""

PANEL_BODY = """
export const OVERRIDE_NAMES = %(names)s;
"""

_BODIES = {TS_ARTIFACT: TS_BODY, PANEL_ARTIFACT: PANEL_BODY}

#: The committed files, each rendered from the same table.
ARTIFACTS = tuple(_BODIES)


def _ide_row(p: OverrideProperty) -> dict:
    row = {"name": p.name, "label": p.label, "type": p.kind, "hint": p.hint}
    if p.applies_to:
        row["appliesTo"] = list(p.applies_to)
    return row


def render(artifact: str) -> str:
    table = json.dumps([_ide_row(p) for p in OVERRIDE_PROPERTIES], indent=2, ensure_ascii=False)
    names = json.dumps([p.name for p in OVERRIDE_PROPERTIES], indent=4)
    return BANNER + _BODIES[artifact] % {"table": table, "names": names}


def main() -> int:
    return write_artifacts(ARTIFACTS, render)


if __name__ == "__main__":
    raise SystemExit(main())
