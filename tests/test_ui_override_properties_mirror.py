"""Every place that lists what a ``ui.<element id>.<property>`` key changes is held
to the override table, ``openavc/ui/overrides.py``.

A macro or script changes a control while the program runs by writing one of those
keys. The table is generated into the panel and the IDE
(tests/test_ui_overrides_generated.py); what is held here is what cannot import it:

- the panel draws each property from a row in ``overrides.js``, keyed on the table's
  names, so a property with no row would be offered and never drawn, and a row with
  no property drawn and never offered;
- the IDE's ``uiOverrideProperties.ts`` and the script editor's completions read the
  table rather than keep a list;
- the docs list the properties in four places.

The failure each guards against is silent: a property offered that the panel does
not draw is a control an integrator sets and watches do nothing, and one the panel
draws that nothing offers is a capability nobody finds -- which is how this got
reported in the first place, as "all UI automation requires Python".

Read with a regex rather than executed, like ``test_ui_page_review_mirrors.py``.
Each read asserts it found its rows, so a file reformatted out from under its regex
fails here rather than passing on nothing.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from openavc.ui.overrides import OVERRIDE_PROPERTIES

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs"
OVERRIDES_JS = REPO / "openavc" / "web" / "panel" / "modules" / "overrides.js"
IDE = REPO / "openavc" / "web" / "programmer" / "src"
PICKER_TS = IDE / "components" / "shared" / "uiOverrideProperties.ts"
COMPLETIONS_TS = IDE / "components" / "scripts" / "scriptCompletions.ts"

NAMES = [p.name for p in OVERRIDE_PROPERTIES]

#: The type the scripting reference gives each kind of value.
PYTHON_TYPE = {"string": "str", "boolean": "bool", "number": "float"}

#: What the guides' Value column says for a value with only two answers.
BOOLEAN_VALUE = "Yes / No"


def _between(text: str, start: str, end: str) -> str:
    at = text.index(start)
    return text[at:text.index(end, at)]


def _panel_drawing_rows() -> set[str]:
    """The property names `DRAWING` in overrides.js has a row for (its keys at the first indent)."""
    body = _between(OVERRIDES_JS.read_text(encoding="utf-8"), "const DRAWING = {", "\n};")
    found = set(re.findall(r"^    ([a-z_]+):", body, flags=re.M))
    assert found, "found no rows in overrides.js's DRAWING -- the regex is stale"
    return found


def test_the_panel_draws_each_property_the_table_lists_and_no_other():
    rows = _panel_drawing_rows()
    assert rows == set(NAMES), (
        "overrides.js's DRAWING and the override table (openavc/ui/overrides.py) have drifted.\n"
        f"  in the table, never drawn: {sorted(set(NAMES) - rows) or 'none'}\n"
        f"  drawn, not in the table: {sorted(rows - set(NAMES)) or 'none'}"
    )


def test_the_panel_draws_only_what_the_generated_names_list():
    src = OVERRIDES_JS.read_text(encoding="utf-8")
    assert "import { OVERRIDE_NAMES } from './override_properties.gen.js';" in src
    assert re.search(r"export const OVERRIDES = [^;]*OVERRIDE_NAMES\.includes\(name\)", src)


def test_the_ide_takes_the_table_and_writes_no_list_of_its_own():
    src = PICKER_TS.read_text(encoding="utf-8")
    assert 'from "../../api/uiOverrides.gen"' in src
    assert not re.search(r"""\bname:\s*["']""", src), (
        "uiOverrideProperties.ts lists properties itself; they belong in openavc/ui/overrides.py"
    )


QUOTED_WORD = r"""["']([a-z_]+)["']"""


def _string_lists(src: str) -> list[list[str]]:
    """Every array literal of quoted words in a TypeScript file, on one line or several.

    Each bracketed run is read, then kept when nothing but commas and whitespace sits
    between its words. One pattern that matched the words and their separators in a
    single pass backtracked in time doubling with each word on a run that never closed.
    """
    lists = []
    for body in re.findall(r"\[([^\[\]]*)\]", src):
        words = re.findall(QUOTED_WORD, body)
        if words and not re.sub(QUOTED_WORD, "", body).strip(", \t\r\n"):
            lists.append(words)
    return lists


def test_the_list_reader_reads_a_list_written_over_several_lines():
    src = 'const A = [\n  "label",\n  "visible",\n];\nconst B = ["x", \'y\'];\nconst C = [a, "b"];\nconst D = [];'
    assert _string_lists(src) == [["label", "visible"], ["x", "y"]]


def test_the_list_reader_takes_time_in_proportion_to_its_input():
    src = '["_"' + ' "_"' * 25
    started = time.perf_counter()
    assert _string_lists(src) == []
    # wall-clock bound: a regular expression cannot be interrupted while it runs,
    # so its complexity can only be timed. One pass takes milliseconds here and
    # the backtracking it replaced takes seconds; the bound sits between.
    assert time.perf_counter() - started < 0.5


def test_the_script_editor_reads_the_table():
    src = COMPLETIONS_TS.read_text(encoding="utf-8")
    assert re.search(r'import \{[^}]*\buiOverridesFor\b[^}]*\} from "\.\./shared/uiOverrideProperties"', src)
    lists = [words for words in _string_lists(src) if len(set(words) & set(NAMES)) > 1]
    assert not lists, f"scriptCompletions.ts keeps its own list of override properties: {lists}"


def test_the_scripting_reference_gives_each_key_its_type():
    doc = (DOCS / "scripting-api-reference.md").read_text(encoding="utf-8")
    rows = dict(re.findall(r"^\| `ui\.<element_id>\.([a-z_]+)` \| `([a-z]+)` \|", doc, flags=re.M))
    assert rows, "found no ui.<element_id>.* rows in scripting-api-reference.md -- the regex is stale"
    assert rows == {p.name: PYTHON_TYPE[p.kind] for p in OVERRIDE_PROPERTIES}


def _property_tables(doc: str) -> list[dict[str, str]]:
    """Each `| Property | Value | Effect |` table in a doc, as its rows' Property -> Value."""
    tables = []
    for block in re.findall(r"^\| Property \| Value \| Effect \|\n\|[-| ]+\|\n((?:\|.*\n)+)", doc, flags=re.M):
        tables.append(dict(re.findall(r"^\| \*\*(.+?)\*\* \| (.+?) \|", block, flags=re.M)))
    return tables


@pytest.mark.parametrize("name", ["macros-and-triggers.md", "ui-builder.md"])
def test_each_guide_s_table_names_every_property_by_its_label(name):
    tables = _property_tables((DOCS / name).read_text(encoding="utf-8"))
    assert tables, f"found no Property | Value | Effect table in {name} -- the regex is stale"
    for table in tables:
        assert set(table) == {p.label for p in OVERRIDE_PROPERTIES}, name
        for p in OVERRIDE_PROPERTIES:
            assert (table[p.label] == BOOLEAN_VALUE) == (p.kind == "boolean"), (name, p.label)


def test_the_scripting_guide_names_each_key_and_where_it_applies():
    doc = (DOCS / "scripting-guide.md").read_text(encoding="utf-8")
    line = next((x for x in doc.splitlines() if x.startswith("Available override keys for any element:")), None)
    assert line, "the scripting guide no longer says which override keys there are -- the regex is stale"
    every, _, some = line.partition(";")
    assert re.findall(r"`([a-z_]+)`", every) == [p.name for p in OVERRIDE_PROPERTIES if not p.applies_to]
    assert set(re.findall(r"`([a-z_]+)`", some.split(".", 1)[0])) == {
        p.name for p in OVERRIDE_PROPERTIES if p.applies_to}


def test_the_ui_builder_example_sets_each_property():
    doc = (DOCS / "ui-builder.md").read_text(encoding="utf-8")
    block = _between(doc, "### Direct UI Control from Macros and Scripts", "\n```\n\n")
    found = re.findall(r"^state\.set → ui\.[a-z_]+\.([a-z_]+) →", block, flags=re.M)
    assert found, "found no state.set lines under Direct UI Control -- the regex is stale"
    assert sorted(found) == sorted(NAMES)
