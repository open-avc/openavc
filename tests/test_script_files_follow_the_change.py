"""A script's ``.py`` file moves with the project change that adds or drops
the script, at both doors that do (the AI's script tools and the IDE's
script routes), on a running engine whose save is made to fail.

- A create writes its file inside the change, under the project's lock,
  and a change that is not applied takes the file back: a new file is
  removed, and a file that was already at that path gets its bytes back.
- A delete removes the file only once the project file holds the change. A
  change that is not applied keeps the file, the record and the running
  script, which the failed change's undo loads again from that file.
- The assistant's own lock is taken before the project's, never inside it.
- A backup being read when the change comes holds both halves of it or
  neither: the change waits for the read, up to a bound.
"""

from __future__ import annotations

import asyncio
import base64
import errno
import json
import logging
import textwrap
import threading
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from openavc.api import rest
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core import backup_manager, project_changes, project_replace
from openavc.core.engine import Engine
from openavc.core.project_changes import ProjectNotAppliedError
from openavc.core.project_loader import load_project
from openavc.core.script_engine import ScriptEngine

LIGHTS = textwrap.dedent("""\
    from openavc import on_state_change

    @on_state_change("var.lights")
    async def lights_heard(key, old_value, new_value):
        pass
""")
NEW = "x = 1\n"


def _project() -> dict:
    return {
        "openavc_version": "0.17.0",
        "project": {"id": "p", "name": "P"},
        "scripts": [{"id": "lights", "file": "lights.py", "enabled": True}],
    }


@pytest.fixture
async def engine(tmp_path):
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(_project()), encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "lights.py").write_text(LIGHTS, encoding="utf-8")
    eng = Engine(str(path))
    eng.project = load_project(eng.project_path)
    eng._running = True
    eng.scripts = ScriptEngine(eng.state, eng.events, eng.devices, tmp_path, eng.macros)
    eng.scripts.install()
    eng.scripts.load_scripts([s.model_dump() for s in eng.project.scripts])
    rest.set_engine(eng)
    try:
        yield eng
    finally:
        rest.set_engine(None)
        eng.scripts.unload_all()


@pytest.fixture
def full_disk(monkeypatch):
    """Every save of the project fails, as on a full disk."""
    async def refuse(path, project):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(project_changes, "save_project_async", refuse)


def _scripts(eng) -> Path:
    return eng.project_path.parent / "scripts"


def _what_holds(eng) -> dict:
    """The project's scripts in memory and on disk, and what runs."""
    return {
        "records": [s.id for s in eng.project.scripts],
        "on disk": [s["id"] for s in json.loads(eng.project_path.read_text())["scripts"]],
        "running": sorted(eng.scripts._scripts),
        "files": sorted(p.name for p in _scripts(eng).iterdir()),
    }


@pytest.fixture
def assistant():
    handler = AIToolHandler(MagicMock(), MagicMock(), MagicMock())
    handler._find_references = lambda kind, ref: {}
    return handler


@pytest.fixture
async def ide(engine, isolated_auth_config):
    isolated_auth_config.set("auth", "programmer_username", "engineer")
    isolated_auth_config.set("auth", "programmer_password", "disposable-script-password")
    app = FastAPI()
    app.include_router(rest.router)
    credential = base64.b64encode(b"engineer:disposable-script-password").decode()
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://testserver",
        headers={"Authorization": "Basic " + credential},
    ) as client:
        yield client


# --- the assistant ------------------------------------------------------------------------------


async def test_the_assistant_writes_a_new_script_only_inside_the_change(engine, assistant):
    """Nothing is written while another change holds the project, and the
    assistant's own lock is already held by then: it is taken first."""
    async with engine._reload_lock:
        task = asyncio.create_task(assistant._run_tool(
            "create_script", assistant._create_script, {"id": "shades", "source": NEW},
        ))
        for _ in range(20):
            await asyncio.sleep(0)
        assert assistant._project_lock.locked()
        assert not (_scripts(engine) / "shades.py").exists()

    assert await task == {"status": "created", "id": "shades"}
    assert (_scripts(engine) / "shades.py").read_text(encoding="utf-8") == NEW


async def test_a_create_the_assistant_could_not_save_leaves_no_file(engine, assistant, full_disk):
    before = _what_holds(engine)

    with pytest.raises(ProjectNotAppliedError):
        await assistant._create_script({"id": "shades", "source": NEW})

    assert _what_holds(engine) == before


async def test_a_create_the_assistant_could_not_save_puts_back_the_file_it_replaced(
    engine, assistant, full_disk,
):
    (_scripts(engine) / "shades.py").write_text("kept = True\n", encoding="utf-8")

    with pytest.raises(ProjectNotAppliedError):
        await assistant._create_script({"id": "shades", "source": NEW})

    assert (_scripts(engine) / "shades.py").read_text(encoding="utf-8") == "kept = True\n"


async def test_a_delete_the_assistant_could_not_save_keeps_the_script(engine, assistant, full_disk):
    before = _what_holds(engine)

    with pytest.raises(ProjectNotAppliedError):
        await assistant._delete_script({"script_id": "lights"})

    assert _what_holds(engine) == before
    assert (_scripts(engine) / "lights.py").read_text(encoding="utf-8") == LIGHTS


async def test_the_assistant_removes_a_deleted_script_once_the_project_file_holds_it(
    engine, assistant, monkeypatch,
):
    saved = project_changes.save_project_async
    present_at_save: list[bool] = []

    async def save(path, project):
        present_at_save.append((_scripts(engine) / "lights.py").exists())
        await saved(path, project)

    monkeypatch.setattr(project_changes, "save_project_async", save)

    assert await assistant._delete_script({"script_id": "lights"}) == {"status": "deleted"}

    assert present_at_save == [True]
    assert not (_scripts(engine) / "lights.py").exists()
    assert _what_holds(engine)["records"] == []


# --- the IDE --------------------------------------------------------------------------------------


async def test_a_create_the_ide_could_not_save_leaves_no_file(engine, ide, full_disk):
    before = _what_holds(engine)

    resp = await ide.post("/api/scripts", json={
        "id": "shades", "file": "shades.py", "source": NEW,
    })

    assert resp.status_code >= 500
    assert _what_holds(engine) == before


async def test_a_delete_the_ide_could_not_save_keeps_the_script(engine, ide, full_disk):
    before = _what_holds(engine)

    resp = await ide.delete("/api/scripts/lights")

    assert resp.status_code >= 500
    assert _what_holds(engine) == before
    assert (_scripts(engine) / "lights.py").read_text(encoding="utf-8") == LIGHTS


# --- a backup being read ------------------------------------------------------------------------


@pytest.fixture
async def backing_up(engine, monkeypatch):
    """A backup being taken that has read the project file and not yet the
    files beside it: ``(backup, go_on)``, the running task and what lets it
    finish."""
    reading, go_on = threading.Event(), threading.Event()
    write_beside = backup_manager._write_beside

    def stopped(*args, **kwargs):
        reading.set()
        go_on.wait(10)
        return write_beside(*args, **kwargs)

    monkeypatch.setattr(backup_manager, "_write_beside", stopped)
    backup = asyncio.create_task(engine.read_project_files(
        lambda: backup_manager.capture(engine.project_path, "Asked for", kind=backup_manager.KIND_MANUAL),
    ))
    assert await asyncio.to_thread(reading.wait, 5)
    yield backup, go_on
    go_on.set()
    await asyncio.wait_for(backup, 10)


def _held_by(backup: Path) -> tuple[list[str], list[str]]:
    """The script files a backup's project names, and the ones it carries."""
    with zipfile.ZipFile(backup) as archive:
        named = [s["file"] for s in json.loads(archive.read("project.avc"))["scripts"]]
        carried = [n.removeprefix("scripts/") for n in archive.namelist() if n.startswith("scripts/")]
    return sorted(named), sorted(carried)


def _add_script(client) -> asyncio.Task:
    return asyncio.create_task(client.post("/api/scripts", json={"id": "new", "file": "new.py", "source": NEW}))


async def test_a_script_added_while_a_backup_reads_is_in_neither_half_of_it(engine, ide, backing_up):
    backup, go_on = backing_up

    adding = _add_script(ide)
    await asyncio.wait({adding}, timeout=0.5)
    go_on.set()
    named, carried = _held_by(await asyncio.wait_for(asyncio.shield(backup), 10))
    answer = await asyncio.wait_for(adding, 10)

    assert named == carried == ["lights.py"]
    assert answer.status_code == 200, answer.text
    assert _what_holds(engine)["files"] == ["lights.py", "new.py"]


async def test_a_backup_that_never_finishes_holds_a_change_up_only_so_long(ide, backing_up, monkeypatch, caplog):
    monkeypatch.setattr(project_replace, "FILE_READ_WAIT_SECONDS", 0.05)

    with caplog.at_level(logging.WARNING):
        answer = await asyncio.wait_for(_add_script(ide), 5)

    assert answer.status_code == 200, answer.text
    assert "still being read" in caplog.text


async def test_an_ordinary_save_does_not_wait_for_a_backup(engine, backing_up):
    def rename(project):
        project.project.name = "Renamed"

    await asyncio.wait_for(engine.apply_project_edit(rename), 5)

    assert not backing_up[0].done()
    assert json.loads(engine.project_path.read_text())["project"]["name"] == "Renamed"
