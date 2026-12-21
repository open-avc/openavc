"""A template deployed from the cloud with its files, the system's half
(cloud/template_deploy.py): the deploy's list read from the cloud's template
door, each file fetched (or taken from this system when it already holds the
same bytes) into one bundle with the pushed project, and the project replaced
by it: the files it brings written in place of this system's own, every other
file of this system's kept, its saved values and its stamp kept, and the
push's backup taken first and named in the answer, which a rollback puts back.

The engine is real, and so is its variables stage; the rest of the reconcile
is left out, as in ``tests/test_cloud_whole_restore.py``, whose fake cloud
and fixtures these share."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from openavc.api.error_messages import not_applied
from openavc.cloud import template_deploy
from openavc.cloud.answer import APPLIED
from openavc.cloud.command_handler import CommandHandler
from openavc.cloud.protocol import CONFIG_PUSH, read_payload
from openavc.cloud.template_deploy import TemplateDeploys
from openavc.cloud.whole_copy import Links, Repos, Signer, WholeCopies
from openavc.core import backup_manager, project_replace

from tests import test_cloud_whole_restore as restores
from tests.test_cloud_whole_restore import _DRIVER, CLOUD, KEY, SYSTEM_ID, _lobby, _nothing, _record, _sha
from tests.test_project_replace import _saved

DEPLOY = "deploy-7"

# The restore tests' fixtures: the Hall running, and the library its bundles wait in.
hall = restores.hall
library = restores.library


class _Door:
    """The cloud's template door for one deploy: its list, and each file by
    its hash; every request recorded. ``serve`` swaps in other bytes for a
    hash, and ``list_status`` answers the list with another status."""

    def __init__(self, files: dict[str, bytes], **door: Any) -> None:
        self.listed = [{"path": path, "size": len(data), "sha256": _sha(data)} for path, data in files.items()]
        self.bytes = {_sha(data): data for data in files.values()}
        self.bytes.update(door.get("serve") or {})
        self.list_status = door.get("list_status", 200)
        self.requests: list[httpx.Request] = []

    def fetched(self) -> list[str]:
        return [r.url.path.rsplit("/", 1)[1] for r in self.requests if "/files/" in r.url.path]

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method != "GET":
            return httpx.Response(405)
        if path.startswith(f"{template_deploy.DOOR}/{DEPLOY}/files/"):
            data = self.bytes.get(path.rsplit("/", 1)[1])
            return httpx.Response(200, content=data) if data is not None else httpx.Response(404)
        if path == f"{template_deploy.DOOR}/{DEPLOY}":
            if self.list_status != 200:
                return httpx.Response(self.list_status, json={"detail": "no"})
            return httpx.Response(200, json={"files": self.listed})
        return httpx.Response(404)


def _deploys(engine, tmp_path: Path, door: _Door) -> TemplateDeploys:
    links = Links(
        signer=lambda: Signer(CLOUD, SYSTEM_ID, KEY),
        client=lambda signer: httpx.AsyncClient(transport=httpx.MockTransport(door)),
        retry_wait=0,
    )
    copies = WholeCopies(lambda: engine.project_path.parent, links=links,
                         repos=Repos(tmp_path / "no_drivers", tmp_path / "no_plugins"))
    return TemplateDeploys(engine, copies, links=links)


def _push(project: dict | None = None, **fields) -> dict:
    return read_payload(CONFIG_PUSH, {
        "request_id": "r-1", "mode": "full_replace", "project_json": project or _lobby(),
        "template_files": {"id": DEPLOY}, **fields,
    })


def _template_files() -> dict[str, bytes]:
    return {
        "scripts/main.py": b"# the template's script\n",
        "assets/rooms/floor.png": b"PNG-floor",
        "ui/dial/index.html": b"<div>dial</div>",
    }


async def _deployed(hall, tmp_path, door=None, **push):
    door = door or _Door(_template_files())
    return await _deploys(hall, tmp_path, door).deploy("r-1", _push(**push)), door


async def test_a_deploy_brings_its_files_and_keeps_the_rest_of_this_systems(hall, tmp_path, library):
    stamp = hall.project.project.uuid
    assert stamp and stamp != _lobby()["project"]["uuid"]
    answer, _ = await _deployed(hall, tmp_path)

    assert answer.success, answer.sentence
    assert answer.sentence == APPLIED
    assert hall.project.project.id == "lobby"
    # The files the deploy brings, in place of this system's own at that path.
    assert (tmp_path / "scripts" / "main.py").read_bytes() == b"# the template's script\n"
    assert (tmp_path / "assets" / "rooms" / "floor.png").read_bytes() == b"PNG-floor"
    assert (tmp_path / "ui" / "dial" / "index.html").read_bytes() == b"<div>dial</div>"
    # Every other file of this system's kept, and its saved values, and its stamp.
    assert (tmp_path / "assets" / "logo.png").read_bytes() == b"PNG-hall"
    assert _saved(tmp_path) == {"var.level": 7, "var.mode": "on"}
    assert hall.project.project.uuid == stamp
    assert list((library / ".incoming").iterdir()) == []


async def test_the_answer_names_the_backup_taken_first_and_carries_no_copy(hall, tmp_path, library):
    answer, _ = await _deployed(hall, tmp_path)

    assert "previous_project_json" not in answer.result
    name = answer.result["previous_backup"]
    backup = backup_manager.named_backup(tmp_path, name)
    [info] = [b for b in backup_manager.list_backups(hall.project_path) if b.filename == name]
    assert info.reason == project_replace.PUSH_BACKUP
    assert json.loads(backup_manager.archived_project(backup))["project"]["id"] == "hall"


async def test_a_file_this_system_holds_already_is_taken_from_here_not_fetched(hall, tmp_path, library):
    files = {"assets/logo-copy.png": b"PNG-hall", "scripts/extra.py": b"# extra\n"}
    answer, door = await _deployed(hall, tmp_path, _Door(files))

    assert answer.success, answer.sentence
    assert door.fetched() == [_sha(b"# extra\n")]
    assert (tmp_path / "assets" / "logo-copy.png").read_bytes() == b"PNG-hall"


async def test_a_file_that_is_not_the_one_named_is_refused_with_nothing_changed(hall, tmp_path, library):
    files = _template_files()
    door = _Door(files, serve={_sha(files["scripts/main.py"]): b"something else"})
    answer, _ = await _deployed(hall, tmp_path, door)

    assert not answer.success
    assert answer.sentence == not_applied(template_deploy.CHANGED)
    assert hall.project.project.id == "hall"
    assert (tmp_path / "scripts" / "main.py").read_bytes() == b"# the hall's script\n"
    assert list((library / ".incoming").iterdir()) == []


async def test_a_list_the_cloud_will_not_give_is_refused_in_the_templates_words(hall, tmp_path, library):
    answer, _ = await _deployed(hall, tmp_path, _Door({}, list_status=403))

    assert not answer.success
    assert answer.sentence == not_applied(template_deploy.REFUSED)
    assert hall.project.project.id == "hall"


async def test_a_project_file_or_a_path_no_project_holds_is_left_out_of_the_list(hall, tmp_path, library):
    files = {"project.avc": b'{"not": "this"}', "../escape.txt": b"no", "assets/ok.png": b"PNG-ok"}
    answer, _ = await _deployed(hall, tmp_path, _Door(files))

    assert answer.success, answer.sentence
    assert hall.project.project.id == "lobby"
    assert (tmp_path / "assets" / "ok.png").read_bytes() == b"PNG-ok"
    assert not (tmp_path.parent / "escape.txt").exists()


async def test_a_project_that_is_not_one_is_refused_before_anything_is_fetched(hall, tmp_path, library):
    answer, door = await _deployed(hall, tmp_path, project={"devices": "not a list"})

    assert not answer.success
    assert door.requests == []
    assert hall.project.project.id == "hall"


async def test_a_project_saved_on_the_system_since_the_push_was_built_is_not_replaced(hall, tmp_path, library):
    answer, _ = await _deployed(hall, tmp_path, expected_revision="an-older-revision")

    assert not answer.success
    assert hall.project.project.id == "hall"
    assert (tmp_path / "scripts" / "main.py").read_bytes() == b"# the hall's script\n"


async def test_a_project_built_on_the_running_revision_is_applied(hall, tmp_path, library):
    answer, _ = await _deployed(hall, tmp_path, expected_revision=hall._project_revision)

    assert answer.success, answer.sentence
    assert hall.project.project.id == "lobby"


async def test_the_drivers_a_deploy_brings_are_installed_and_said(hall, tmp_path, library, monkeypatch):
    import sys

    from openavc.core import project_library
    from openavc.drivers import registry

    repo = tmp_path / "driver_repo"
    repo.mkdir()
    monkeypatch.setattr(project_library, "_DRIVER_REPO_DIR", repo)
    monkeypatch.setattr(registry, "_DRIVER_REGISTRY",
                        {k: v for k, v in registry._DRIVER_REGISTRY.items() if not k.startswith("acme")})
    monkeypatch.setitem(sys.modules, "openavc_driver_acme_widget", None)  # put back after
    door = _Door({**_template_files(), "drivers/acme_widget.py": _DRIVER.encode()})

    answer, _ = await _deployed(hall, tmp_path, door)

    assert answer.success, answer.sentence
    assert answer.sentence == f"{APPLIED} Installed from the template: 1 driver."
    assert answer.result["installed_drivers"] == ["acme_widget"]
    assert (repo / "acme_widget.py").is_file()


def test_lists_past_the_bound_leave_the_answer_and_the_backups_name_stays():
    from openavc.cloud.answer import Answer, answer_value
    from openavc.cloud.whole_restore import installed_result, said_installed

    many = [f"acme_widget_{n:05d}" for n in range(20000)]
    installs = SimpleNamespace(installed_drivers=many, installed_plugins=[], warnings=[])
    result = installed_result({"previous_backup": "backups/b.zip"}, installs)

    assert result == {"previous_backup": "backups/b.zip"}
    assert answer_value(result)[1]
    assert said_installed(Answer(True, APPLIED), installs, "the template").sentence == (
        f"{APPLIED} Installed from the template: 20000 drivers.")
    one = SimpleNamespace(installed_drivers=["acme_widget"], installed_plugins=[], warnings=[])
    assert installed_result({"previous_backup": "backups/b.zip"}, one)["installed_drivers"] == ["acme_widget"]


async def test_a_disk_with_no_room_refuses_before_anything_is_fetched(hall, tmp_path, library, monkeypatch):
    monkeypatch.setattr(template_deploy.shutil, "disk_usage", lambda path: SimpleNamespace(free=1024))
    answer, door = await _deployed(hall, tmp_path)

    assert not answer.success
    assert "does not have room for the template's files" in answer.sentence
    assert door.fetched() == []


# --- the rollback --------------------------------------------------------------------------


async def test_a_rollback_puts_back_the_backup_the_deploy_took_files_and_all(hall, tmp_path, library):
    deploys = _deploys(hall, tmp_path, _Door(_template_files()))
    answer = await deploys.deploy("r-1", _push())
    name = answer.result["previous_backup"]

    undone = await deploys.put_back("r-2", read_payload(CONFIG_PUSH, {"request_id": "r-2", "restore_backup": name}))

    assert undone.success, undone.sentence
    assert hall.project.project.id == "hall"
    assert (tmp_path / "scripts" / "main.py").read_bytes() == b"# the hall's script\n"
    assert not (tmp_path / "assets" / "rooms" / "floor.png").exists()
    assert (tmp_path / "assets" / "logo.png").read_bytes() == b"PNG-hall"
    # The rollback names the backup it took in turn, so it can be rolled back too.
    again = undone.result["previous_backup"]
    assert again != name
    redone = await deploys.put_back("r-3", read_payload(CONFIG_PUSH, {"request_id": "r-3", "restore_backup": again}))
    assert redone.success, redone.sentence
    assert hall.project.project.id == "lobby"
    assert (tmp_path / "assets" / "rooms" / "floor.png").read_bytes() == b"PNG-floor"


@pytest.mark.parametrize("name", ["backups/never_taken.zip", "../outside.zip", "project.avc"])
async def test_a_rollback_naming_no_backup_of_this_systems_puts_nothing_back(hall, tmp_path, library, name):
    deploys = _deploys(hall, tmp_path, _Door({}))
    undone = await deploys.put_back("r-2", read_payload(CONFIG_PUSH, {"request_id": "r-2", "restore_backup": name}))

    assert not undone.success
    assert undone.sentence == not_applied(template_deploy.NO_BACKUP)
    assert hall.project.project.id == "hall"


# --- through the handler -------------------------------------------------------------------


def _handler(hall, tmp_path, door: _Door, sent: list[dict]) -> CommandHandler:
    handler = CommandHandler(SimpleNamespace(send_message=_record(sent)), SimpleNamespace(),
                             SimpleNamespace(emit=_nothing))
    handler.template_deploys = _deploys(hall, tmp_path, door)
    return handler


async def test_a_push_naming_a_deploy_and_then_a_backup_goes_through_the_handler(hall, tmp_path, library):
    sent: list[dict] = []
    handler = _handler(hall, tmp_path, _Door(_template_files()), sent)

    await handler.handle({"type": CONFIG_PUSH, "payload": {
        "request_id": "r-1", "mode": "full_replace", "project_json": _lobby(),
        "template_files": {"id": DEPLOY}, "user_id": "u", "user_name": "Ann"}})
    assert sent[-1]["success"] is True, sent[-1]
    assert hall.project.project.id == "lobby"
    name = sent[-1]["result"]["previous_backup"]

    await handler.handle({"type": CONFIG_PUSH, "payload": {
        "request_id": "r-2", "mode": "full_replace", "restore_backup": name, "user_id": "u", "user_name": "Ann"}})
    assert sent[-1]["success"] is True, sent[-1]
    assert hall.project.project.id == "hall"


async def test_a_deploy_to_a_system_that_takes_no_files_applies_its_project_alone(hall, tmp_path, library):
    sent: list[dict] = []
    handler = CommandHandler(SimpleNamespace(send_message=_record(sent)), SimpleNamespace(),
                             SimpleNamespace(emit=_nothing))
    handler._apply_fn = hall.replace_project
    handler._project_path = str(hall.project_path)

    await handler.handle({"type": CONFIG_PUSH, "payload": {
        "request_id": "r-1", "mode": "full_replace", "project_json": _lobby(),
        "template_files": {"id": DEPLOY}, "user_id": "u", "user_name": "Ann"}})

    assert sent[-1]["success"] is True, sent[-1]
    assert hall.project.project.id == "lobby"
    assert (tmp_path / "scripts" / "main.py").read_bytes() == b"# the hall's script\n"
