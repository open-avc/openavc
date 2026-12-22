"""What the panel does on its own, held together across the places that name it.

Each automatic behavior is a project setting, a choice a control can make for
itself, something the panel draws, a row in the Programmer and a section of
docs/panel-automatic-behavior.md. Node runs the panel's rule for which choice
applies (``web/panel/modules/automatic.js``) over one corpus and the server's
(``openavc/ui/automatic.py``) answers the same corpus. The rest are lists: a
setting with no row in the Programmer cannot be turned off there, and a name the
docs promise to a project's stylesheet has to be one the panel writes.
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from openavc.core.project_loader import ElementAutomatic, UISettings
from openavc.ui.automatic import chosen, setting_name
from tests import gates

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "openavc" / "web" / "panel"
BUILDER = ROOT / "openavc" / "web" / "programmer" / "src" / "components" / "ui-builder" / "automatic"
STARTERS = BUILDER / "starters"
DOCS = (ROOT / "docs" / "panel-automatic-behavior.md").read_text(encoding="utf-8")
ROWS = (BUILDER / "behaviors.ts").read_text(encoding="utf-8")

SETTINGS = {name for name in UISettings.model_fields if name.startswith("auto_")} | {"show_error_messages"}
BEHAVIORS = sorted(ElementAutomatic.model_fields)

_SCRIPT = """
const { chosen } = await import(process.argv[1]);
const { readFileSync } = await import('node:fs');
const corpus = JSON.parse(readFileSync(0, 'utf8'));
console.log(JSON.stringify(corpus.map(([settings, element, behavior]) => chosen(settings, element, behavior))));
"""


def _corpus() -> list[tuple]:
    cases: list[tuple] = []
    for behavior in BEHAVIORS:
        looks = ["pulse", "wheel", "progress", "off"] if behavior == "macro_running" else [True, False]
        values = [None, *looks]
        projects = [{}, *({setting_name(behavior): value} for value in values)]
        elements = [{}, {"automatic": None}, {"automatic": {}},
                    *({"automatic": {behavior: value}} for value in values)]
        cases += itertools.product(projects, elements, [behavior])
    return cases


def test_the_panel_and_the_server_choose_alike() -> None:
    if shutil.which("node") is None:
        gates.skip_or_fail(gates.NODE, "node not installed")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _SCRIPT, (PANEL / "modules" / "automatic.js").as_uri()],
        input=json.dumps(_corpus()), capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    for case, got in zip(_corpus(), json.loads(proc.stdout), strict=True):
        assert got == chosen(*case), case


def test_every_setting_is_one_the_programmer_offers() -> None:
    assert set(re.findall(r'^    setting: "(\w+)"', ROWS, re.M)) == SETTINGS


def test_every_choice_a_control_has_is_one_the_programmer_offers() -> None:
    offered = dict(re.findall(r'^    setting: "(\w+)",\n    control: "(\w+)"', ROWS, re.M))
    assert sorted(offered.values()) == BEHAVIORS
    assert {behavior: setting for setting, behavior in offered.items()} == {b: setting_name(b) for b in BEHAVIORS}


def test_everything_is_on_until_a_project_turns_it_off() -> None:
    settings = UISettings()
    for name in SETTINGS:
        assert getattr(settings, name) == ("pulse" if name == "auto_macro_running" else True), name
    assert ElementAutomatic().model_dump(exclude_none=True) == {}


def _panel_source() -> str:
    files = [PANEL / "panel.js", *(PANEL / "modules").glob("*.js"), *PANEL.glob("*.css")]
    return "\n".join(path.read_text(encoding="utf-8") for path in files)


def test_the_names_promised_to_a_stylesheet_are_ones_the_panel_writes() -> None:
    table = DOCS.split("These names do not change between versions:")[1].split("\n## ")[0]
    promised = re.findall(r"^\| `([^`]+)` \|", table, re.M)
    assert len(promised) >= 14
    source = _panel_source()
    for name in promised:
        written = name.lstrip(".")
        in_js = "dataset." + re.sub(r"-(\w)", lambda m: m[1].upper(), written.removeprefix("data-"))
        assert f"'{written}'" in source or in_js in source, name
    lock = (PANEL / "modules" / "lock.js").read_text(encoding="utf-8")
    for name in re.findall(r"`\.(lock-[a-z]+)`", DOCS):
        assert f'class="{name}"' in lock or f"'{name}'" in lock, name
    offered = set(re.findall(r'\{ name: "([.\[-][^"]+)"', ROWS))
    assert offered <= {f"[{name}]" if name.startswith("data-") else name for name in promised}


def test_each_example_is_the_one_the_docs_show() -> None:
    files = sorted(STARTERS.iterdir())
    assert files
    for path in files:
        assert path.read_text(encoding="utf-8").strip() in DOCS, path.name
        assert f'./starters/{path.name}?raw"' in ROWS, path.name


def test_each_row_opens_a_section_the_docs_have() -> None:
    headings = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^## (.+)$", DOCS, re.M)}
    anchors = set(re.findall(r'^    anchor: "([^"]+)"', ROWS, re.M))
    assert anchors and anchors <= headings


@pytest.mark.parametrize("label", re.findall(r'^    label: "([^"]+)"', ROWS, re.M))
def test_each_behavior_is_in_the_docs_table(label: str) -> None:
    assert f"| {label} |" in DOCS


def test_every_change_under_a_finger_is_one_the_touch_effects_switch_turns_off() -> None:
    css = re.sub(r"/\*.*?\*/", "", (PANEL / "panel-elements.css").read_text(encoding="utf-8"), flags=re.S)
    touched = [(selector.strip(), body.strip()) for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
               if re.search(r":(hover|active)\b", selector) and "scrollbar" not in selector]
    assert len(touched) >= 10
    for selector, body in touched:
        assert 'data-auto-off~="touch-effects"' in selector or body == "cursor: grabbing;", selector
