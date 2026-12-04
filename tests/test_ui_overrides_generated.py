"""The override table, generated into the panel and the IDE.

``openavc/ui/overrides.py`` declares every property a ``ui.<element id>.<property>``
key changes on a panel control. ``python -m openavc.ui.overrides_gen`` renders it
into ``modules/override_properties.gen.js`` for the panel and ``uiOverrides.gen.ts``
for the IDE; this re-renders and compares both byte for byte, so a property changed
without regenerating, or a file edited by hand, fails CI.

Same arrangement as tests/test_theme_values_generated.py. What else lists the
properties (the panel's drawing rows, the script editor, the docs) is held to the
table by tests/test_ui_override_properties_mirror.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from openavc.ui.overrides import KINDS, OVERRIDE_PROPERTIES
from openavc.ui.overrides_gen import ARTIFACTS, render

REPO = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("artifact", sorted(ARTIFACTS))
def test_each_committed_artifact_matches_the_table(artifact: str) -> None:
    path = REPO / artifact
    assert path.is_file(), f"{artifact} is missing -- run 'python -m openavc.ui.overrides_gen'"
    committed = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert committed == render(artifact), (
        f"{artifact} does not match the override table -- regenerate with "
        f"'python -m openavc.ui.overrides_gen' (never edit it by hand)"
    )


def test_each_property_is_named_once_with_a_kind_the_ide_knows() -> None:
    names = [p.name for p in OVERRIDE_PROPERTIES]
    assert len(names) == len(set(names))
    assert {p.kind for p in OVERRIDE_PROPERTIES} <= set(KINDS)
