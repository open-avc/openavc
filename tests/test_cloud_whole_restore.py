"""A whole cloud backup restored, the system's half (cloud/whole_restore.py):
the copy's list read from the cloud's backup door, each file fetched (or
taken from this system when it already holds the same bytes) into one bundle
laid out as an Export, its drivers and plugins brought in as an import's
are, and the project replaced by all of it, its own backup taken first and
its saved values kept, as a restore of the project file alone keeps them.

The engine is real, and so is its variables stage; the rest of the reconcile
is left out (``tests/test_project_replace.py`` does the same)."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from openavc.api.error_messages import not_applied
from openavc.cloud import whole_copy, whole_restore
from openavc.cloud.answer import APPLIED
from openavc.cloud.command_handler import CommandHandler
from openavc.cloud.protocol import CONFIG_PUSH, read_payload
from openavc.cloud.whole_copy import Links, Repos, Signer, WholeCopies
from openavc.cloud.whole_restore import WholeRestores
from openavc.core import backup_manager, project_library, project_replace
from openavc.core.sent_project import read_sent_project

from tests.test_project_replace import LEVEL, MODE, _engine, _saved, _write_files, _write_project


def _bundle(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return path


def _lobby(stamp: str = "lobby-stamp") -> dict:
    from openavc.core.project_migration import CURRENT_VERSION

    return {
        "openavc_version": CURRENT_VERSION,
        "project": {"id": "lobby", "name": "Lobby", "uuid": stamp},
        "variables": [LEVEL, MODE],
        "scripts": [{"id": "s1", "file": "main.py"}],
    }


@pytest.fixture
def hall(tmp_path: Path):
    """The Hall running, two values saved, a script and a logo."""
    _write_project(tmp_path / "project.avc", "Hall", [LEVEL, MODE])
    _write_files(tmp_path, "# the hall's script\n", b"PNG-hall")
    (tmp_path / "state.json").write_text(json.dumps({"var.level": 7, "var.mode": "on"}), encoding="utf-8")
    engine = _engine(tmp_path)
    yield engine
    engine.persister.stop()


# --- the project prepared from a whole copy --------------------------------------------------


async def test_a_whole_copy_replaces_the_project_and_its_files_and_keeps_the_saved_values(hall, tmp_path):
    lobby = _lobby()
    bundle = _bundle(tmp_path / "copy.zip", {
        "project.avc": json.dumps(lobby).encode(),
        "scripts/main.py": b"# the lobby's script\n",
        "assets/logo.png": b"PNG-lobby",
        "ui/dial/index.html": b"<div>dial</div>",
    })
    project, notes = read_sent_project(lobby, repair=True)

    await hall.replace_with(project_replace.from_whole_copy(bundle, project, notes, hall.project_path))

    assert hall.project.project.id == "lobby"
    assert hall.project.project.uuid == "lobby-stamp"
    assert (tmp_path / "scripts" / "main.py").read_bytes() == b"# the lobby's script\n"
    assert (tmp_path / "assets" / "logo.png").read_bytes() == b"PNG-lobby"
    assert (tmp_path / "ui" / "dial" / "index.html").read_bytes() == b"<div>dial</div>"
    assert _saved(tmp_path) == {"var.level": 7, "var.mode": "on"}
    assert hall.state.get("var.level") == 7


async def test_a_whole_copy_carries_the_running_projects_file_at_each_path_it_keeps(hall, tmp_path):
    lobby = _lobby()
    bundle = _bundle(tmp_path / "copy.zip", {
        "project.avc": json.dumps(lobby).encode(),
        "scripts/main.py": b"# the lobby's script\n",
    })
    project, notes = read_sent_project(lobby, repair=True)
    keep = ("assets/logo.png", "scripts/main.py", "assets/none.png")

    prepared = project_replace.from_whole_copy(bundle, project, notes, hall.project_path)

    await hall.replace_with(project_replace.keeping(prepared, tmp_path, keep))

    assert (tmp_path / "assets" / "logo.png").read_bytes() == b"PNG-hall"
    assert (tmp_path / "scripts" / "main.py").read_bytes() == b"# the lobby's script\n"
    assert not (tmp_path / "assets" / "none.png").exists()


async def test_a_whole_copy_backs_up_the_project_it_replaces_first(hall, tmp_path):
    lobby = _lobby()
    bundle = _bundle(tmp_path / "copy.zip", {"project.avc": json.dumps(lobby).encode()})
    project, notes = read_sent_project(lobby, repair=True)

    await hall.replace_with(project_replace.from_whole_copy(bundle, project, notes, hall.project_path))

    taken = backup_manager.list_backups(hall.project_path)
    assert taken and taken[0].project_name == "Hall"
    with zipfile.ZipFile(tmp_path / taken[0].filename) as zf:
        assert zf.read("assets/logo.png") == b"PNG-hall"


async def test_a_whole_copy_with_no_saved_values_here_starts_from_its_defaults(tmp_path):
    _write_project(tmp_path / "project.avc", "Hall", [LEVEL, MODE])
    engine = _engine(tmp_path)
    try:
        lobby = _lobby()
        bundle = _bundle(tmp_path / "copy.zip", {"project.avc": json.dumps(lobby).encode()})
        project, notes = read_sent_project(lobby, repair=True)

        await engine.replace_with(project_replace.from_whole_copy(bundle, project, notes, engine.project_path))

        assert engine.state.get("var.level") == 0
    finally:
        engine.persister.stop()


# --- a bundle's drivers and plugins brought in -----------------------------------------------

_DRIVER = (
    "from openavc.drivers.base import BaseDriver\n\n\n"
    "class AcmeWidget(BaseDriver):\n"
    "    async def send_command(self, command, params=None): ...\n"
    "    DRIVER_INFO = {'id': 'acme_widget', 'name': 'Acme', 'transport': 'tcp'}\n"
)


async def test_a_bundles_drivers_come_in_and_what_follows_a_driver_change_follows(tmp_path, monkeypatch):
    import sys

    from openavc.drivers import registry

    repo = tmp_path / "driver_repo"
    repo.mkdir()
    monkeypatch.setattr(project_library, "_DRIVER_REPO_DIR", repo)
    monkeypatch.setattr(registry, "_DRIVER_REGISTRY",
                        {k: v for k, v in registry._DRIVER_REGISTRY.items() if not k.startswith("acme")})
    monkeypatch.setitem(sys.modules, "openavc_driver_acme_widget", None)  # put back after
    followed: list[tuple[str, ...]] = []

    async def changed(*ids: str) -> None:
        followed.append(ids)

    monkeypatch.setattr("openavc.drivers.driver_change.changed", changed)
    bundle = _bundle(tmp_path / "copy.zip", {
        "project.avc": json.dumps(_lobby()).encode(),
        "drivers/acme_widget.py": _DRIVER.encode(),
    })

    installs = await project_library.bring_bundle(
        bundle, [{"id": "widget", "driver": "acme_widget"}], again="restore the backup again",
    )

    assert installs.installed_drivers == ["acme_widget"]
    assert (repo / "acme_widget.py").read_text(encoding="utf-8") == _DRIVER
    assert followed == [("acme_widget",)]


async def test_a_bundle_with_no_drivers_or_plugins_brings_nothing(tmp_path):
    bundle = _bundle(tmp_path / "copy.zip", {"project.avc": json.dumps(_lobby()).encode()})

    installs = await project_library.bring_bundle(bundle, [], again="restore the backup again")

    assert (installs.installed_drivers, installs.installed_plugins, installs.warnings) == ([], [], [])


# --- the system's half: the copy fetched and restored -----------------------------------------

SYSTEM_ID = "3f6e1c2a-9b8d-4e7f-a1b2-c3d4e5f60718"
KEY = bytes(range(32))
CLOUD = "https://cloud.example.test"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _CutShort(httpx.AsyncByteStream):
    """A body whose connection drops after its first bytes."""

    def __init__(self, first: bytes) -> None:
        self._first = first

    async def __aiter__(self):
        yield self._first
        raise httpx.ReadError("connection dropped")


class _Cloud:
    """The cloud's backup door for one copy: its list, and each file by its
    hash; every request recorded. ``serve`` swaps in other bytes for a hash,
    ``list_status`` answers the list with another status, ``extra`` lists
    more files than are served, ``left_out`` is the list's paths of files the
    copy left out (absent, as a cloud from before it answers, when None), and
    ``cut_after`` drops every file's connection after that many bytes."""

    def __init__(self, files: dict[str, bytes], **door: Any) -> None:
        self.listed = [{"path": path, "size": len(data), "sha256": _sha(data)} for path, data in files.items()]
        self.listed += door.get("extra") or []
        self.bytes = {_sha(data): data for data in files.values()}
        self.bytes.update(door.get("serve") or {})
        self.list_status = door.get("list_status", 200)
        self.cut_after = door.get("cut_after")
        self.left_out = door.get("left_out")
        self.requests: list[httpx.Request] = []

    def fetched(self) -> list[str]:
        return [r.url.path.rsplit("/", 1)[1] for r in self.requests if "/files/" in r.url.path]

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method != "GET":
            return httpx.Response(405)
        path = request.url.path
        if "/files/" in path:
            return self._file(path.rsplit("/", 1)[1])
        if path == f"{whole_copy.DOOR}/copy-9":
            return self._list()
        return httpx.Response(404)

    def _file(self, sha256: str) -> httpx.Response:
        data = self.bytes.get(sha256)
        if data is None:
            return httpx.Response(404)
        if self.cut_after is not None:
            return httpx.Response(200, stream=_CutShort(data[: self.cut_after]))
        return httpx.Response(200, content=data)

    def _list(self) -> httpx.Response:
        if self.list_status != 200:
            return httpx.Response(self.list_status, json={"detail": "no"})
        answer: dict[str, Any] = {"copy_id": "copy-9", "files": self.listed}
        if self.left_out is not None:
            answer["left_out"] = self.left_out
        return httpx.Response(200, json=answer)


@pytest.fixture
def library(tmp_path: Path, monkeypatch) -> Path:
    lib = tmp_path / "saved_projects"
    monkeypatch.setattr(project_library.config, "SAVED_PROJECTS_DIR", lib)
    return lib


def _restores(engine, tmp_path: Path, cloud: _Cloud) -> WholeRestores:
    links = Links(
        signer=lambda: Signer(CLOUD, SYSTEM_ID, KEY),
        client=lambda signer: httpx.AsyncClient(transport=httpx.MockTransport(cloud)),
        retry_wait=0,
    )
    copies = WholeCopies(lambda: engine.project_path.parent, links=links,
                         repos=Repos(tmp_path / "no_drivers", tmp_path / "no_plugins"))
    return WholeRestores(engine, copies, links=links)


def _push(**fields) -> dict:
    return read_payload(CONFIG_PUSH, {"request_id": "r-1", "mode": "full_replace", "copy": {"id": "copy-9"}, **fields})


def _lobby_files() -> dict[str, bytes]:
    return {
        "project.avc": json.dumps(_lobby()).encode(),
        "scripts/main.py": b"# the lobby's script\n",
        "assets/logo.png": b"PNG-lobby",
        "assets/rooms/floor.png": b"PNG-floor",
    }


async def test_a_whole_copy_is_fetched_and_restored_with_no_copy_sent_back(hall, tmp_path, library):
    cloud = _Cloud(_lobby_files())

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert answer.success, answer.sentence
    assert answer.sentence == APPLIED
    assert "previous_project_json" not in (answer.result if isinstance(answer.result, dict) else {})
    assert hall.project.project.id == "lobby"
    assert (tmp_path / "scripts" / "main.py").read_bytes() == b"# the lobby's script\n"
    assert (tmp_path / "assets" / "rooms" / "floor.png").read_bytes() == b"PNG-floor"
    assert _saved(tmp_path) == {"var.level": 7, "var.mode": "on"}
    assert list((library / ".incoming").iterdir()) == []
    assert not any(p.name != ".incoming" for p in library.iterdir())


async def test_each_request_is_signed_as_this_system(hall, tmp_path, library):
    cloud = _Cloud(_lobby_files())

    await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert cloud.requests
    for request in cloud.requests:
        assert request.headers["X-System-ID"] == SYSTEM_ID
        assert request.headers["X-Signature"] and request.headers["X-Request-Signature"]


async def test_a_file_this_system_holds_already_is_taken_from_here_not_fetched(hall, tmp_path, library):
    files = {**_lobby_files(), "assets/logo.png": b"PNG-hall"}
    cloud = _Cloud(files)

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert answer.success, answer.sentence
    assert _sha(b"PNG-hall") not in cloud.fetched()
    assert _sha(b"PNG-floor") in cloud.fetched()
    assert (tmp_path / "assets" / "logo.png").read_bytes() == b"PNG-hall"


async def test_the_same_copy_restores_twice(hall, tmp_path, library):
    cloud = _Cloud(_lobby_files())
    restores = _restores(hall, tmp_path, cloud)

    first = await restores.restore("r-1", _push())
    second = await restores.restore("r-2", _push())

    assert first.success and second.success, (first.sentence, second.sentence)
    assert hall.project.project.id == "lobby"


async def test_a_file_that_is_not_the_one_named_is_refused_with_nothing_changed(hall, tmp_path, library):
    files = _lobby_files()
    cloud = _Cloud(files, serve={_sha(b"PNG-floor"): b"PNG-something-else"})

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert not answer.success
    assert answer.sentence == not_applied(whole_restore.CHANGED)
    assert hall.project.project.id == "hall"
    assert (tmp_path / "assets" / "logo.png").read_bytes() == b"PNG-hall"
    assert list((library / ".incoming").iterdir()) == []


async def test_a_copy_with_no_project_file_is_refused(hall, tmp_path, library):
    files = {k: v for k, v in _lobby_files().items() if k != "project.avc"}

    answer = await _restores(hall, tmp_path, _Cloud(files)).restore("r-1", _push())

    assert answer.sentence == not_applied(whole_restore.NO_PROJECT)
    assert hall.project.project.id == "hall"


async def test_a_list_the_cloud_will_not_give_is_refused_in_words(hall, tmp_path, library):
    answer = await _restores(hall, tmp_path, _Cloud(_lobby_files(), list_status=404)).restore("r-1", _push())

    assert answer.sentence == not_applied(whole_restore.REFUSED)
    assert hall.project.project.id == "hall"


async def test_a_disk_with_no_room_refuses_before_anything_is_fetched(hall, tmp_path, library, monkeypatch):
    cloud = _Cloud(_lobby_files())
    monkeypatch.setattr(whole_restore.shutil, "disk_usage", lambda path: SimpleNamespace(free=1024))

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert not answer.success
    assert "does not have room for the backup" in answer.sentence
    assert cloud.fetched() == []
    assert hall.project.project.id == "hall"


async def test_a_path_no_project_holds_is_left_out(hall, tmp_path, library):
    stray = b"not a project file"
    cloud = _Cloud(_lobby_files(), extra=[
        {"path": "../outside.txt", "size": len(stray), "sha256": _sha(stray)},
        {"path": "state.json", "size": len(stray), "sha256": _sha(stray)},
    ], serve={_sha(stray): stray})

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert answer.success, answer.sentence
    assert _sha(stray) not in cloud.fetched()
    assert not (tmp_path.parent / "outside.txt").exists()
    assert _saved(tmp_path) == {"var.level": 7, "var.mode": "on"}


def _without_logo() -> dict[str, bytes]:
    return {k: v for k, v in _lobby_files().items() if k != "assets/logo.png"}


async def test_a_file_the_copy_left_out_stays_as_this_system_has_it(hall, tmp_path, library):
    cloud = _Cloud(_without_logo(), left_out=["assets/logo.png"])

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert answer.success, answer.sentence
    assert hall.project.project.id == "lobby"
    assert (tmp_path / "assets" / "logo.png").read_bytes() == b"PNG-hall"
    assert (tmp_path / "assets" / "rooms" / "floor.png").read_bytes() == b"PNG-floor"
    assert _sha(b"PNG-hall") not in cloud.fetched()


async def test_a_file_the_copy_left_out_that_this_system_lacks_does_not_come_back(hall, tmp_path, library):
    cloud = _Cloud(_lobby_files(), left_out=["assets/walk-in.wav", "scripts/gone.py"])

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert answer.success, answer.sentence
    assert not (tmp_path / "assets" / "walk-in.wav").exists()
    assert not (tmp_path / "scripts" / "gone.py").exists()


async def test_a_list_with_no_left_out_files_restores_the_copy_alone(hall, tmp_path, library):
    """A cloud from before the list, or a copy that left nothing out: a file
    the copy does not hold is the restore's to take away, as before."""
    answer = await _restores(hall, tmp_path, _Cloud(_without_logo())).restore("r-1", _push())

    assert answer.success, answer.sentence
    assert not (tmp_path / "assets" / "logo.png").exists()


async def test_only_a_project_folders_files_are_kept_and_only_at_paths_a_copy_holds(hall, tmp_path, library):
    (tmp_path / "outside.txt").write_bytes(b"not the project's")
    left_out = ["../outside.txt", "state.json", "drivers/acme_widget.avcdriver", "assets\\logo.png", 7, None]
    cloud = _Cloud(_without_logo(), left_out=left_out)

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert answer.success, answer.sentence
    assert whole_restore.read_left_out({"left_out": left_out}, []) == []
    assert whole_restore.read_left_out({"left_out": "assets/logo.png"}, []) == []
    assert whole_restore.read_left_out({}, []) == []
    assert not (tmp_path / "assets" / "logo.png").exists()
    assert _saved(tmp_path) == {"var.level": 7, "var.mode": "on"}


async def test_the_files_kept_count_toward_the_room_a_restore_needs(hall, tmp_path, library, monkeypatch):
    asked: list[tuple[int, int]] = []
    real = whole_restore._check_room

    def check(folder, entries, running, kept=0):
        asked.append((running, kept))
        real(folder, entries, running, kept)

    monkeypatch.setattr(whole_restore, "_check_room", check)
    cloud = _Cloud(_without_logo(), left_out=["assets/logo.png", "assets/walk-in.wav"])

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert answer.success, answer.sentence
    assert [kept for _, kept in asked] == [len(b"PNG-hall")]


async def test_a_restored_backups_sealed_logins_are_kept_after_the_replace(hall, tmp_path, library, monkeypatch):
    order: list[str] = []
    monkeypatch.setattr(hall.backup_logins, "drop_restored", lambda: order.append("dropped"))
    monkeypatch.setattr(hall.backup_logins, "keep_restored", lambda sealed: order.append(f"kept {sealed}"))
    monkeypatch.setattr(hall.backup_logins, "lacks_logins", lambda project: True)

    answer = await _restores(hall, tmp_path, _Cloud(_lobby_files())).restore(
        "r-1", _push(sealed_logins="sealed-text", report_logins_needed=True),
    )

    assert answer.success, answer.sentence
    assert order[-1] == "kept sealed-text"
    assert answer.result["sealed_logins_waiting"] is True


async def test_a_config_push_naming_a_copy_is_restored_through_the_handler(hall, tmp_path, library):
    sent: list[dict] = []
    agent = SimpleNamespace(send_message=_record(sent))
    handler = CommandHandler(agent, SimpleNamespace(), SimpleNamespace(emit=_nothing))
    handler.whole_restores = _restores(hall, tmp_path, _Cloud(_lobby_files()))

    await handler.handle({"type": CONFIG_PUSH, "payload": {
        "request_id": "r-1", "mode": "full_replace", "copy": {"id": "copy-9"},
        "user_id": "u", "user_name": "Ann"}})

    assert sent[-1]["success"] is True, sent[-1]
    assert hall.project.project.id == "lobby"


async def test_a_push_naming_a_copy_to_a_system_that_takes_none_carries_no_project(hall, tmp_path):
    sent: list[dict] = []
    handler = CommandHandler(SimpleNamespace(send_message=_record(sent)), SimpleNamespace(),
                             SimpleNamespace(emit=_nothing))

    await handler.handle({"type": CONFIG_PUSH, "payload": {
        "request_id": "r-1", "mode": "full_replace", "copy": {"id": "copy-9"}}})

    assert sent[-1]["success"] is False
    assert "carried no project" in sent[-1]["error"]


def _record(sent: list[dict]):
    async def send(_type: str, payload: dict) -> None:
        sent.append(payload)
    return send


async def _nothing(*_args, **_kwargs) -> None:
    return None


async def test_a_backups_upload_under_way_is_stopped_before_the_restore(hall, tmp_path, library, monkeypatch):
    restores = _restores(hall, tmp_path, _Cloud(_lobby_files()))
    stopped: list[bool] = []

    async def stop() -> None:
        stopped.append(hall.project.project.id == "hall")

    monkeypatch.setattr(restores._copies, "stop", stop)

    await restores.restore("r-1", _push())

    assert stopped == [True, True]  # before the fetch, and again just before the replace


async def test_a_disk_with_no_room_for_the_backup_of_the_running_project_refuses_too(
    hall, tmp_path, library, monkeypatch,
):
    files = _lobby_files()
    cloud = _Cloud(files)
    copy = sum(len(d) for d in files.values())
    monkeypatch.setattr(whole_restore.shutil, "disk_usage",
                        lambda path: SimpleNamespace(free=2 * copy + whole_restore.MARGIN))

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert "does not have room for the backup" in answer.sentence
    assert cloud.fetched() == []


async def test_what_the_backups_drivers_came_to_is_said_and_listed(hall, tmp_path, library, monkeypatch):
    import sys

    from openavc.drivers import registry

    repo = tmp_path / "driver_repo"
    repo.mkdir()
    monkeypatch.setattr(project_library, "_DRIVER_REPO_DIR", repo)
    monkeypatch.setattr(registry, "_DRIVER_REGISTRY",
                        {k: v for k, v in registry._DRIVER_REGISTRY.items() if not k.startswith("acme")})
    monkeypatch.setitem(sys.modules, "openavc_driver_acme_widget", None)  # put back after
    files = {**_lobby_files(), "drivers/acme_widget.py": _DRIVER.encode()}

    answer = await _restores(hall, tmp_path, _Cloud(files)).restore("r-1", _push())

    assert answer.success, answer.sentence
    assert answer.sentence == f"{APPLIED} Installed from the backup: 1 driver."
    assert answer.result["installed_drivers"] == ["acme_widget"]


def test_what_was_installed_leaves_as_the_cloud_may_carry_it(monkeypatch):
    from openavc.utils import secret_exits

    seen = []
    monkeypatch.setattr(secret_exits, "message_as", lambda where, message: seen.append(message) or {"masked": True})
    installs = SimpleNamespace(installed_drivers=["a"], installed_plugins=["b", "c"], warnings=["w"])

    answer = whole_restore.restored_answer("r-1", [], {}, installs)

    assert seen[0] == {"installed_drivers": ["a"], "installed_plugins": ["b", "c"], "warnings": ["w"]}
    assert answer.result == {"masked": True}
    assert answer.sentence == f"{APPLIED} Installed from the backup: 1 driver and 2 plugins."


async def test_a_file_that_stops_arriving_fails_the_restore_and_says_why_in_the_log(
    hall, tmp_path, library, caplog,
):
    files = _lobby_files()
    cloud = _Cloud(files, cut_after=10)

    answer = await _restores(hall, tmp_path, cloud).restore("r-1", _push())

    assert answer.sentence.startswith("Not applied: this system could not fetch the backup's files")
    assert "stopped arriving before its end: ReadError('connection dropped')" in caplog.text
