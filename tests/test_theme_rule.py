"""Which themes there are, what a theme file may hold, and whether it is light or dark.

``openavc/core/themes.py`` owns each of these. The REST routes
(``api/themes.py``) and the AI's theme tools (``cloud/tools/system_tools.py``)
look a theme up there, the save and import doors check a theme's shape there,
and both doors record a chosen theme's light or dark treatment from the one
rule there: the luminance of the theme's page background, read as the panel
reads a colour (``web/panel/modules/lit.js``), and the theme's id only when
that colour cannot be read.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openavc.api import rest
from openavc.api import themes as themes_api
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core import themes
from openavc.core.project_loader import UISettings
from tests import gates

REPO = Path(__file__).resolve().parents[1]
LIT = REPO / "openavc" / "web" / "panel" / "modules" / "lit.js"
COLOURS = json.loads((REPO / "tests" / "fixtures" / "theme_colour_reads.json").read_text(encoding="utf-8"))["colours"]

PROJECT = {
    "project": {"id": "theme_rule", "name": "Theme Rule"},
    "devices": [], "variables": [], "macros": [],
    "ui": {"pages": [], "settings": {"theme_id": "dark-default"}},
}


def _theme(theme_id: str, **extra) -> dict:
    return {"name": "Acme", "id": theme_id, "version": "1.0.0", "variables": {"panel_bg": "#101010"}, **extra}


@pytest.fixture
def client(tmp_path):
    from openavc.core.engine import Engine
    from openavc.core.project_loader import load_project
    from openavc.main import app

    path = tmp_path / "project.avc"
    path.write_text(json.dumps(PROJECT), encoding="utf-8")
    engine = Engine(str(path))
    engine.project = load_project(str(path))
    engine._running = True
    rest.set_engine(engine)
    themes_api.set_engine(engine)
    try:
        yield TestClient(app)
    finally:
        rest.set_engine(None)
        themes_api.set_engine(None)


def _import(client, data) -> object:
    body = io.BytesIO(json.dumps(data).encode("utf-8"))
    return client.post("/api/themes/import", files={"file": ("acme.avctheme", body, "application/json")})


# --- The shape a saved or imported theme must have ---------------------------

NOT_TEXT_PICTURES = {
    "a number": {"page_defaults": {"background_image": 5}},
    "a list": {"page_defaults": {"background_image": ["assets://a.png"]}},
    "a variable holding a number": {
        "variables": {"panel_bg": "#101010", "brand_picture": 7},
        "page_defaults": {"background_image": "var(brand_picture)"},
    },
}

TAKEN_PICTURES = {
    "none": {"page_defaults": {"background_image": None}},
    "a picture": {"page_defaults": {"background_image": "assets://hall.png"}},
    "a variable holding a picture": {
        "variables": {"panel_bg": "#101010", "brand_picture": "assets://hall.png"},
        "page_defaults": {"background_image": "var(brand_picture)"},
    },
    "a variable the theme lacks": {"page_defaults": {"background_image": "var(nothing)"}},
    "no page defaults": {},
}


@pytest.mark.parametrize("extra", NOT_TEXT_PICTURES.values(), ids=list(NOT_TEXT_PICTURES))
def test_a_page_picture_that_is_not_text_is_refused_at_every_door(client, extra):
    created = client.post("/api/themes", json=_theme("acme-new", **extra))
    assert created.status_code == 400
    assert "picture" in created.json()["detail"]

    assert client.post("/api/themes", json=_theme("acme-kept")).status_code == 200
    updated = client.put("/api/themes/acme-kept", json=_theme("acme-kept", **extra))
    assert updated.status_code == 400
    assert client.get("/api/themes/acme-kept").json()["variables"] == {"panel_bg": "#101010"}

    imported = _import(client, _theme("acme-imported", **extra))
    assert imported.status_code == 400
    assert client.get("/api/themes/acme-new").status_code == 404
    assert client.get("/api/themes/acme-imported").status_code == 404


@pytest.mark.parametrize("extra", TAKEN_PICTURES.values(), ids=list(TAKEN_PICTURES))
def test_a_page_picture_that_is_text_or_none_is_taken(client, extra):
    assert client.post("/api/themes", json=_theme("acme-pic", **extra)).status_code == 200
    assert client.put("/api/themes/acme-pic", json=_theme("acme-pic", **extra)).status_code == 200
    assert _import(client, {**_theme("acme-pic-two", **extra)}).status_code == 200


def test_every_built_in_theme_has_the_shape_a_save_takes():
    for path in sorted(themes.BUILTIN_DIR.glob("*.json")):
        themes.check_theme(json.loads(path.read_text(encoding="utf-8")))


def _built_in_themes() -> list[dict]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(themes.BUILTIN_DIR.glob("*.json"))]


#: The controls a built-in theme colours with its accent from its element
#: defaults (the rest take the accent through the panel's stylesheet).
ACCENT_DEFAULTS = (("gauge", "gauge_color"), ("list", "item_active_bg"), ("matrix", "crosspoint_active_color"))


def test_the_built_in_themes_colour_gauges_lists_and_matrices_with_the_accent_drawn():
    """A gauge's fill, a list's selected row and a matrix's connected
    crosspoint follow the accent the panel draws, so a project's Accent Color
    or a theme override of the accent reaches them as it reaches a button."""
    for theme in _built_in_themes():
        for element_type, key in ACCENT_DEFAULTS:
            assert theme["element_defaults"][element_type][key] == "var(accent)", (theme["id"], element_type, key)


def test_no_built_in_element_default_copies_a_theme_colour_by_hand():
    """A control's own copy of a theme colour stays behind when a project
    overrides that colour. "transparent" is no colour to follow: a theme whose
    buttons have no background shares it with every control that has none."""
    for theme in _built_in_themes():
        colours = {
            value.lower(): name for name, value in theme["variables"].items()
            if isinstance(value, str) and value.lower() != "transparent"
        }
        copies = {
            f"{element_type}.{key}": colours[value.lower()]
            for element_type, defaults in theme["element_defaults"].items()
            for key, value in defaults.items()
            if isinstance(value, str) and value.lower() in colours
        }
        assert not copies, f"{theme['id']} writes these by hand: {copies}"


#: One control drawn from each of the theme's colours, and the override that moves it.
OVERRIDDEN = {
    "panel_text": ("label", "text_color"),
    "surface": ("slider", "bg_color"),
    "surface_border": ("group", "border_color"),
    "panel_bg": ("matrix", "bg_color"),
    "button_bg": ("camera_preset", "bg_color"),
    "button_text": ("camera_preset", "text_color"),
    "button_border": ("camera_preset", "border_color"),
}


@pytest.mark.parametrize("variable", OVERRIDDEN)
def test_a_projects_override_of_a_colour_reaches_the_controls_drawn_in_it(variable):
    element_type, key = OVERRIDDEN[variable]
    settings = UISettings.model_validate({"theme_id": "dark-default", "theme_overrides": {variable: "#123456"}})
    project = SimpleNamespace(ui=SimpleNamespace(settings=settings))
    assert themes.ElementDefaults(project, None).of()[element_type][key] == "#123456"


def test_every_variable_a_built_in_theme_names_is_one_the_panel_draws():
    """A ``var(name)`` in a built-in theme's defaults names a variable in the
    theme rule's table, which the panel always draws (the theme's own value,
    else the table's fallback)."""
    known = {variable.name for variable in themes.VARIABLES}
    for theme in _built_in_themes():
        sections = [theme.get("page_defaults") or {}, *(theme.get("element_defaults") or {}).values()]
        named = {
            match.group(1).strip()
            for section in sections
            for value in section.values()
            if isinstance(value, str) and (match := re.fullmatch(r"var\(([^)]+)\)", value))
        }
        assert named <= known, f"{theme['id']} names {sorted(named - known)}"


@pytest.mark.parametrize("theme_id", [5, None, ["acme"]], ids=["a number", "null", "a list"])
def test_an_id_that_is_not_text_is_refused_not_a_server_error(client, theme_id):
    resp = client.post("/api/themes", json=_theme("acme", id=theme_id))
    assert resp.status_code == 400
    assert "Theme ID" in resp.json()["detail"]


def test_an_id_with_a_line_break_after_it_is_refused(client, tmp_path):
    """The id is the file's name: one character past the rule is refused, a
    line break at its end included."""
    resp = client.post("/api/themes", json=_theme("acme\n"))
    assert resp.status_code == 400
    assert not any((tmp_path / "themes").glob("acme*"))


@pytest.mark.parametrize("variables", [5, "dark", ["#000"]], ids=["a number", "text", "a list"])
def test_variables_that_are_not_named_values_are_refused(client, variables):
    resp = client.post("/api/themes", json=_theme("acme", variables=variables))
    assert resp.status_code == 400
    assert "variables" in resp.json()["detail"]


@pytest.mark.parametrize("content", [[], "acme", 5], ids=["a list", "text", "a number"])
def test_an_imported_file_that_is_no_theme_is_refused_not_a_server_error(client, content):
    resp = _import(client, content)
    assert resp.status_code == 400


# --- The lookup ---------------------------------------------------------------

def test_an_unreadable_custom_theme_is_no_theme(client, tmp_path):
    (tmp_path / "themes").mkdir(exist_ok=True)
    (tmp_path / "themes" / "acme-broken.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "themes" / "acme-list.json").write_text("[1, 2]", encoding="utf-8")
    assert client.get("/api/themes/acme-broken").status_code == 404
    assert client.get("/api/themes/acme-list").status_code == 404
    listed = [t["id"] for t in client.get("/api/themes").json()["themes"]]
    assert "acme-broken" not in listed and "dark-default" in listed


def test_a_built_in_id_is_found_before_a_custom_file_of_the_same_name(client, tmp_path):
    (tmp_path / "themes").mkdir(exist_ok=True)
    (tmp_path / "themes" / "dark-default.json").write_text(json.dumps(_theme("dark-default", name="Acme")), encoding="utf-8")
    got = client.get("/api/themes/dark-default").json()
    assert got["_source"] == "builtin" and got["name"] != "Acme"


def test_a_built_in_theme_is_answered_without_a_project():
    """The open route the panel fetches its theme from reads a built-in
    before it asks where the project's own themes are."""
    def no_project():
        raise AssertionError("asked for the custom folder")

    assert themes.find_theme("dark-default", no_project)["_source"] == "builtin"


@pytest.mark.parametrize("theme_id", ["../cloud", "/etc/passwd"])
def test_an_id_that_leaves_the_themes_folder_is_refused(tmp_path, theme_id):
    with pytest.raises(themes.ThemeRefused):
        themes.find_theme(theme_id, tmp_path)


# --- Light or dark ------------------------------------------------------------

_LIT_SCRIPT = """
const { rgbChannels, relativeLuminance } = await import(process.argv[1]);
const colours = JSON.parse(process.argv[2]);
console.log(JSON.stringify(colours.map((c) => {
    const rgb = rgbChannels(c);
    return rgb ? { rgb, luminance: relativeLuminance(rgb) } : null;
})));
"""


def test_a_colour_is_read_as_the_panel_reads_it():
    """Run under Node: lit.js's read of every colour in the case file."""
    if shutil.which("node") is None:
        gates.skip_or_fail(gates.NODE, "node not installed")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _LIT_SCRIPT, LIT.as_uri(), json.dumps(COLOURS)],
        capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    panel = json.loads(proc.stdout)
    for colour, read in zip(COLOURS, panel):
        rgb = themes.rgb_channels(colour)
        if read is None:
            assert rgb is None, colour
            continue
        assert list(rgb or ()) == read["rgb"], colour
        assert themes.relative_luminance(rgb) == pytest.approx(read["luminance"], abs=1e-12), colour


MODE_CASES = {
    "a light background whose id lacks light": ({"id": "paper", "variables": {"panel_bg": "#fafafa"}}, "light"),
    "a dark background whose id says light": ({"id": "lightning", "variables": {"panel_bg": "#101010"}}, "dark"),
    "a background the panel cannot read, an id saying light": ({"id": "light-sky", "variables": {"panel_bg": "white"}}, "light"),
    "a background the panel cannot read, another id": ({"id": "night", "variables": {"panel_bg": "white"}}, "dark"),
    "no background, the minimal id": ({"id": "minimal", "variables": {}}, "light"),
    "no variables at all": ({"id": "acme"}, "dark"),
    "variables that are not named values": ({"id": "light-ish", "variables": 5}, "light"),
    "an id that is not text": ({"id": 5, "variables": {}}, "dark"),
}


@pytest.mark.parametrize("theme,expected", MODE_CASES.values(), ids=list(MODE_CASES))
def test_light_or_dark(theme, expected):
    assert themes.theme_mode(theme) == expected


def test_the_two_treatments_are_the_schemas_words():
    """The project schema names the theme a light or a dark project with no
    theme id draws; the rule answers in exactly those words."""
    _, by_theme = UISettings.BLANK_FROM["theme_id"]
    assert set(themes.MODES) == set(by_theme)
    for mode, theme_id in by_theme.items():
        assert themes.theme_mode(themes.find_theme(theme_id, None)) == mode


def test_the_theme_list_says_whether_each_theme_is_light_or_dark(client):
    created = client.post("/api/themes", json=_theme("paper", variables={"panel_bg": "#fafafa"}))
    assert created.json()["mode"] == "light", "the answer to the save says it, before the list is read again"
    imported = _import(client, _theme("paper-two", variables={"panel_bg": "#fafafa"}))
    assert imported.json()["mode"] == "light"
    listed = {t["id"]: t["mode"] for t in client.get("/api/themes").json()["themes"]}
    assert listed["paper"] == "light"
    assert listed["dark-default"] == "dark"
    assert listed["light-modern"] == "light"


@pytest.fixture
def ai(tmp_path, monkeypatch):
    project = SimpleNamespace(ui=SimpleNamespace(settings=UISettings.model_validate({"theme_id": "dark-default"})))
    engine = MagicMock()
    engine.project = project
    engine.project_path = tmp_path / "project.avc"
    rest.set_engine(engine)
    themes_api.set_engine(engine)

    async def apply_edit(_engine, mutate):
        mutate(project)

    monkeypatch.setattr("openavc.cloud.tools.system_tools.apply_tool_edit", apply_edit)
    try:
        yield AIToolHandler(MagicMock(), MagicMock(), MagicMock()), project, tmp_path
    finally:
        rest.set_engine(None)
        themes_api.set_engine(None)


async def test_the_ai_records_light_for_a_light_theme_whose_id_lacks_light(ai):
    handler, project, tmp_path = ai
    (tmp_path / "themes").mkdir()
    (tmp_path / "themes" / "paper.json").write_text(json.dumps(_theme("paper", variables={"panel_bg": "#fafafa"})), encoding="utf-8")
    assert (await handler._apply_theme({"theme_id": "paper"}))["status"] == "applied"
    assert project.ui.settings.theme_id == "paper"
    assert project.ui.settings.theme == "light"


async def test_the_ai_finds_a_theme_where_the_panel_does(ai):
    handler, project, tmp_path = ai
    (tmp_path / "themes").mkdir()
    (tmp_path / "themes" / "acme-broken.json").write_text("{not json", encoding="utf-8")
    assert "error" in await handler._get_theme({"theme_id": "acme-broken"})
    assert "error" in await handler._apply_theme({"theme_id": "acme-broken"})
    assert project.ui.settings.theme_id == "dark-default"
    assert (await handler._get_theme({"theme_id": "light-modern"}))["_source"] == "builtin"


async def test_the_ai_choosing_a_theme_blanks_each_setting_over_the_old_one(ai):
    """Choosing a theme through the assistant clears what the Builder's choice clears:
    every setting the theme rule says paints over a theme, which was tuned for the
    theme before it."""
    handler, project, _ = ai
    settings = project.ui.settings
    settings.accent_color = "#ff0000"
    settings.font_family = "monospace"
    settings.theme_overrides = {"accent": "#123456"}
    result = await handler._apply_theme({"theme_id": "light-modern"})
    assert result["status"] == "applied"
    assert sorted(result["cleared"]) == sorted(s.setting for s in themes.SETTINGS_OVER_THEME)
    for entry in themes.SETTINGS_OVER_THEME:
        assert getattr(settings, entry.setting) == entry.blank, entry.setting
    assert (settings.theme_id, settings.theme) == ("light-modern", "light")


async def test_the_ai_choosing_a_theme_says_it_cleared_nothing_when_nothing_was_set(ai):
    handler, project, _ = ai
    result = await handler._apply_theme({"theme_id": "light-modern"})
    assert result == {"status": "applied", "theme_id": "light-modern", "cleared": []}


# --- What a project's theme gives each control type --------------------------


def _room(tmp_path, settings: dict, theme: dict | None = None):
    """A project with these settings beside a custom theme, and its path."""
    if theme:
        (tmp_path / "themes").mkdir()
        (tmp_path / "themes" / f"{theme['id']}.json").write_text(json.dumps(theme), encoding="utf-8")
    project = SimpleNamespace(ui=SimpleNamespace(settings=UISettings.model_validate(settings)))
    return project, tmp_path / "project.avc"


def test_a_custom_themes_defaults_are_the_projects(tmp_path):
    room = _room(tmp_path, {"theme_id": "acme"}, _theme("acme", element_defaults={"slider": {"thumb_size": 5}}))
    assert themes.ElementDefaults(*room).of() == {"slider": {"thumb_size": 5}}


def test_a_default_naming_a_variable_is_drawn_with_the_projects_settings_over_it(tmp_path):
    """As the panel paints it: ``theme_overrides`` first, then the settings that
    each paint one variable, a blank one leaving the theme's."""
    theme = _theme("acme", variables={"accent": "#111111", "surface": "#222222", "danger": "#333333"},
                   element_defaults={"gauge": {"a": "var(accent)", "b": "var(surface)", "c": "var(danger)"}})
    room = _room(tmp_path, {
        "theme_id": "acme", "accent_color": "#abcdef",
        "theme_overrides": {"accent": "#000000", "surface": "#444444", "danger": ""},
    }, theme)
    assert themes.ElementDefaults(*room).of() == {"gauge": {"a": "#abcdef", "b": "#444444", "c": "#333333"}}


def test_control_defaults_written_in_the_overrides_are_not_the_themes(tmp_path):
    """The panel paints ``theme_overrides`` as variables and draws no control
    default out of it."""
    overrides = {"theme_id": "acme", "theme_overrides": {"element_defaults": {"slider": {"thumb_size": 9}}}}
    room = _room(tmp_path, overrides, _theme("acme", element_defaults={"slider": {"thumb_size": 5}}))
    assert themes.ElementDefaults(*room).of()["slider"] == {"thumb_size": 5}


def test_a_project_with_no_theme_id_draws_the_built_in_ones_defaults():
    light = SimpleNamespace(ui=SimpleNamespace(settings=UISettings(theme="light")))
    built_in = themes.for_older_panels(themes.find_theme("light-modern", None))["element_defaults"]
    assert themes.ElementDefaults(light, None).of()["slider"] == built_in["slider"]


@pytest.mark.parametrize("theme_id", ["gone", "../outside"])
def test_a_theme_that_cannot_be_had_gives_nothing_and_makes_no_folder(tmp_path, theme_id):
    project, path = _room(tmp_path, {"theme_id": "acme"})
    project.ui.settings.theme_id = theme_id
    assert themes.ElementDefaults(project, path).of() == {}
    assert not (tmp_path / "themes").exists()


def test_each_blank_is_a_fresh_copy():
    first, second = themes.blank_settings_over_theme(), themes.blank_settings_over_theme()
    assert first == {s.setting: s.blank for s in themes.SETTINGS_OVER_THEME}
    first["theme_overrides"]["accent"] = "#000000"
    assert second["theme_overrides"] == {}
    assert themes.blank_settings_over_theme()["theme_overrides"] == {}


@pytest.mark.parametrize(("own", "gauge"), [
    ("", {"a": "#abcdef"}),        # the project's, its accent over it
    ("acme", {"a": "#abcdef"}),    # the project's by name is the project's
    ("rival", {"a": "#222222"}),   # its own, as it is
    ("gone", {"a": "#abcdef"}),    # one that cannot be had
])
def test_a_page_is_drawn_in_its_own_theme_and_the_projects_settings_are_for_the_projects(tmp_path, own, gauge):
    defaults = {"gauge": {"a": "var(accent)"}}
    room = _room(tmp_path, {"theme_id": "acme", "accent_color": "#abcdef"},
                 _theme("acme", variables={"accent": "#111111"}, element_defaults=defaults))
    rival = _theme("rival", variables={"accent": "#222222"}, element_defaults=defaults)
    (tmp_path / "themes" / "rival.json").write_text(json.dumps(rival), encoding="utf-8")
    assert themes.ElementDefaults(*room).of(SimpleNamespace(theme_id=own)) == {"gauge": gauge}
