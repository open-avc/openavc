"""A theme the running project draws is not deleted from under it.

Deleting it would leave every panel drawing the fallback with nothing said,
so the delete door refuses while the project draws the theme, the way an
asset still shown is refused, and the refusal says what to do first. The
order of the answers is the door's: a built-in is refused as a built-in and a
theme that is not there is not found, whatever the project names.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from openavc.api import themes
from openavc.api.errors import StructuredApiError
from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.core.project_migration import CURRENT_VERSION

LOOK = {"id": "hall-look", "name": "Hall look", "version": "1.0.0", "variables": {"panel_bg": "#111111"}}


def _project(settings: dict, own: tuple = ()) -> dict:
    return {
        "openavc_version": CURRENT_VERSION,
        "project": {"id": "hall", "name": "Hall"},
        "ui": {"settings": settings, "pages": [
            {"id": "main", "name": "Main", "elements": []},
            *({"id": name.lower(), "name": name, "theme_id": "hall-look"} for name in own),
        ]},
    }


@pytest.fixture
def hall(tmp_path: Path, monkeypatch):
    """A running project with a theme of its own beside it; ``hall(settings)``
    starts it with those UI settings, and a page with that theme for its own
    for each name in ``own``, and records every frame it sends."""
    def start(settings: dict, own: tuple = ()) -> Engine:
        project_file = tmp_path / "project.avc"
        project_file.write_text(json.dumps(_project(settings, own)), encoding="utf-8")
        (tmp_path / "themes").mkdir(exist_ok=True)
        (tmp_path / "themes" / "hall-look.json").write_text(json.dumps(LOOK), encoding="utf-8")
        engine = Engine(str(project_file))
        engine.project = load_project(engine.project_path)
        engine.sent = []

        async def broadcast(message: dict) -> None:
            engine.sent.append(message)

        engine.broadcast_ws = broadcast
        monkeypatch.setattr(themes, "_engine", engine)
        return engine

    return start


def _look_file(engine: Engine) -> Path:
    return Path(engine.project_path).parent / "themes" / "hall-look.json"


async def test_the_theme_the_project_draws_is_not_deleted(hall):
    engine = hall({"theme_id": "hall-look"})

    with pytest.raises(StructuredApiError) as refused:
        await themes.delete_theme("hall-look")

    assert refused.value.status_code == 409
    assert refused.value.fields == {"code": "theme_in_use", "theme_id": "hall-look"}
    assert refused.value.detail == (
        "This project draws 'Hall look'. Choose another theme for the project first, "
        "then this one can be deleted."
    )
    assert _look_file(engine).exists()
    assert engine.sent == []


@pytest.mark.parametrize(("own", "sentence"), [
    (("Amp",), "The page 'Amp' draws 'Hall look'. Choose another theme for that page first, "),
    (("Amp", "Screen"), "The pages 'Amp', 'Screen' draw 'Hall look'. Choose another theme for those pages first, "),
])
async def test_a_theme_a_page_has_for_its_own_is_not_deleted(hall, own, sentence):
    engine = hall({"theme_id": ""}, own)

    with pytest.raises(StructuredApiError) as refused:
        await themes.delete_theme("hall-look")

    assert refused.value.fields["code"] == "theme_in_use"
    assert refused.value.detail == sentence + "then this one can be deleted."
    assert _look_file(engine).exists()


async def test_a_theme_the_project_does_not_draw_is_deleted(hall):
    engine = hall({"theme_id": ""})

    assert await themes.delete_theme("hall-look") == {"status": "deleted", "theme_id": "hall-look"}

    assert not _look_file(engine).exists()
    assert engine.sent == [{"type": "themes.changed", "theme_id": "hall-look"}]


@pytest.mark.parametrize(("settings", "theme_id", "status"), [
    ({"theme_id": ""}, "dark-default", 403),  # drawn as the blank theme, and built in
    ({"theme_id": "gone"}, "gone", 404),
])
async def test_a_built_in_or_missing_theme_answers_as_before(hall, settings, theme_id, status):
    hall(settings)

    with pytest.raises(HTTPException) as answered:
        await themes.delete_theme(theme_id)

    assert answered.value.status_code == status
