"""A project holds no number that is not finite.

A NaN or an infinity in a project is written to project.avc as a bare ``NaN``
or ``Infinity``, which no browser reads: the panel drops the whole UI and the
Programmer cannot fetch the project. Every model refuses one, wherever it is;
a load removes one a project already holds, with a note; the writer refuses
one last of all.
"""

from __future__ import annotations

import json
import math
import typing
from typing import Annotated

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from openavc.core.project_changes import ProjectInvalidError, _check_valid
from openavc.core.project_loader import (
    DeviceConfig,
    MacroStep,
    PageBackground,
    ProjectConfig,
    SnapConfig,
    UIElement,
    VariableConfig,
    load_project,
    project_text,
)
from openavc.core.project_migration import CURRENT_VERSION
from openavc.core.project_update import CHANGED
from openavc.core.sent_project import read_sent_project

NAN, INF = float("nan"), float("inf")


def _models(root: type[BaseModel]) -> list[type[BaseModel]]:
    """Every model a project is made of, reached from ``root``."""
    seen: list[type[BaseModel]] = []
    stack = [root]
    while stack:
        model = stack.pop()
        if model in seen:
            continue
        seen.append(model)
        for info in model.model_fields.values():
            stack += [t for t in _types(info.annotation) if isinstance(t, type) and issubclass(t, BaseModel)]
    return seen


def _types(annotation) -> list:
    args = typing.get_args(annotation)
    return [annotation, *[t for arg in args for t in _types(arg)]]


def test_every_number_field_on_a_project_model_takes_finite_numbers_only():
    """The schema refuses it at every door, and the generated table says so."""
    for model in _models(ProjectConfig):
        for name, info in model.model_fields.items():
            if float not in _types(info.annotation):
                continue
            annotated = Annotated[info.annotation, *info.metadata] if info.metadata else info.annotation
            adapter = TypeAdapter(annotated)
            for value in (NAN, INF, "NaN", "1e999"):
                with pytest.raises(ValidationError):
                    adapter.validate_python(value)
                    pytest.fail(f"{model.__name__}.{name} takes {value!r}")


@pytest.mark.parametrize("build", [
    lambda: PageBackground(image_opacity=NAN),
    lambda: UIElement(id="s", type="slider", min=NAN),
    lambda: UIElement(id="s", type="slider", max="1e999"),
    lambda: UIElement(id="s", type="label", style={"font_size": INF}),
    lambda: UIElement(id="s", type="label", custom_config={"rows": [1, NAN]}),
    lambda: UIElement(id="s", type="label", a_later_field=-INF),
    lambda: SnapConfig(x=NAN),
    lambda: MacroStep(action="state.set", key="var.x", value=NAN),
    lambda: VariableConfig(id="x", default=INF),
    lambda: DeviceConfig(id="d", driver="acme_widget", config={"gain": NAN}),
], ids=["background", "slider min", "slider max as text", "style", "custom config", "unknown key",
        "snap", "step value", "variable default", "device config"])
def test_each_model_refuses_one_wherever_it_is(build):
    with pytest.raises(ValidationError):
        build()


def test_the_refusal_names_where_it_is():
    with pytest.raises(ValidationError) as caught:
        UIElement(id="s", type="label", style={"font_size": INF})
    [error] = caught.value.errors()
    assert error["msg"] == "style.font_size should be a finite number"


def _project(style: dict) -> dict:
    return {
        "openavc_version": CURRENT_VERSION,
        "project": {"id": "p", "name": "Finite"},
        "ui": {"pages": [{"id": "main", "name": "Main", "elements": [
            {"id": "title", "type": "label", "text": "Hello", "style": style},
        ]}]},
    }


def test_a_save_refuses_a_project_that_holds_one():
    with pytest.raises(ValidationError) as caught:
        read_sent_project(_project({"font_size": INF}), repair=False)
    assert "style.font_size should be a finite number" in str(caught.value)


def test_an_import_removes_one_and_says_where():
    project, notes = read_sent_project(_project({"font_size": INF, "color": "#fff"}), repair=True)
    assert project.ui.pages[0].elements[0].style == {"color": "#fff"}
    [note] = notes.notes
    assert (note.kind, note.location, note.page_id, note.element_id) == (CHANGED, "Main > title", "main", "title")
    assert note.message == '"style.font_size" was not a number, so it now reads as its default.'


@pytest.mark.parametrize("text", ["1e999", "NaN", "-Infinity"])
def test_text_that_reads_as_no_finite_number_in_a_number_field_is_removed_at_a_load(tmp_path, text):
    """An earlier release's library import kept such text as it was sent; the
    number field refuses it now, so a load that kept it would not open."""
    data = _project({})
    data["ui"]["pages"][0]["elements"].append({"id": "level", "type": "slider", "min": text, "max": 10})
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(data))

    slider = load_project(path).ui.pages[0].elements[1]

    assert (slider.min, slider.max) == (None, 10)
    project, notes = read_sent_project(data, repair=True)
    assert project.ui.pages[0].elements[1].min is None
    assert [(n.location, n.message) for n in notes.notes] == [
        ("Main > level", '"min" was not a number, so it now reads as its default.')]


def test_text_in_a_free_form_setting_is_kept():
    """Only a number field refuses it: a label may read "inf"."""
    project, notes = read_sent_project(_project({"content": "NaN", "label": "inf"}), repair=True)
    assert project.ui.pages[0].elements[0].style == {"content": "NaN", "label": "inf"}
    assert not notes


def test_an_edit_to_the_running_project_that_adds_one_is_refused():
    """A change made by setting a field is checked as the file it would write."""
    project, _ = read_sent_project(_project({}), repair=False)
    project.ui.pages[0].elements[0].icon_size = NAN
    with pytest.raises(ProjectInvalidError):
        _check_valid(project)


def test_a_saved_project_that_holds_one_loads_without_it_and_is_saved_clean(tmp_path):
    """A file an earlier release wrote with a bare NaN opens again."""
    path = tmp_path / "project.avc"
    data = _project({"font_size": NAN})
    data["ui"]["pages"][0]["background"] = {"image_opacity": INF}
    data["ui"]["pages"][0]["elements"].append({"id": "level", "type": "slider", "min": NAN, "max": 10})
    data["macros"] = [{"id": "m", "name": "Start", "steps": [{"action": "state.set", "key": "var.x", "value": NAN}]}]
    path.write_text(json.dumps(data))  # json writes them bare, as the earlier save did

    project = load_project(path)

    page = project.ui.pages[0]
    assert page.elements[0].style == {}
    assert page.elements[1].min is None and page.elements[1].max == 10
    assert page.background.image_opacity == 1.0
    assert project.macros[0].steps[0].value is None
    json.loads(path.read_text(), parse_constant=lambda word: pytest.fail(f"{word} written"))


def test_the_writer_refuses_one_that_reached_it_unchecked():
    project, _ = read_sent_project(_project({}), repair=False)
    project.ui.pages[0].elements[0].icon_size = INF
    with pytest.raises(ValueError):
        project_text(project)


def test_a_finite_number_anywhere_is_kept():
    project, notes = read_sent_project(_project({"font_size": 1.5, "opacity": 0}), repair=True)
    assert project.ui.pages[0].elements[0].style == {"font_size": 1.5, "opacity": 0}
    assert not notes
    assert math.isfinite(json.loads(project_text(project))["ui"]["pages"][0]["elements"][0]["style"]["font_size"])
