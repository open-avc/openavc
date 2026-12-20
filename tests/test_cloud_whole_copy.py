"""A whole cloud backup, the system's half (cloud/whole_copy.py): the list of
files goes to the cloud's backup door, the files it lacks go up one at a time
at a limited pace, each signed from its hash and read from disk in blocks,
and the answer to get_project names the copy. The switch that leaves the
files out, and the route that sets it."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from openavc.cloud import whole_copy
from openavc.cloud.command_handler import CommandHandler
from openavc.cloud.crypto import sign_system_request_digest, sign_system_request_target_digest
from openavc.cloud.protocol import BACKUP_FILES_CHANGED, PROJECT_DATA
from openavc.cloud.whole_copy import CopyFailed, Links, Repos, Signer, WholeCopies, paced

SYSTEM_ID = "3f6e1c2a-9b8d-4e7f-a1b2-c3d4e5f60718"
KEY = bytes(range(32))
CLOUD = "https://cloud.example.test"
DOOR = CLOUD + whole_copy.DOOR


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _Cloud:
    """The cloud's backup door: answers the list with what it lacks, takes
    the files, records every request."""

    def __init__(self, *, held: set[str] = frozenset(), unchanged: bool = False,
                 refuse: set[str] = frozenset(), door_status: int = 200) -> None:
        self.held = set(held)
        self.unchanged = unchanged
        self.refuse = set(refuse)
        self.door_status = door_status
        self.lists: list[dict[str, Any]] = []
        self.files: dict[str, bytes] = {}
        self.put_headers: list[httpx.Headers] = []
        self.done: list[str] = []
        self.list_headers: list[httpx.Headers] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        body = await request.aread()
        door = {"POST": self._list, "PUT": self._file}.get(request.method)
        if request.url.path.endswith("/done"):
            door = self._done
        return door(request, body) if door else httpx.Response(404)

    def _list(self, request: httpx.Request, body: bytes) -> httpx.Response:
        self.list_headers.append(request.headers)
        sent = json.loads(body)
        self.lists.append(sent)
        if self.door_status != 200:
            return httpx.Response(self.door_status, json={"detail": "no"})
        lacking = [] if self.unchanged else sorted({f["sha256"] for f in sent["files"]} - self.held)
        return httpx.Response(200, json={"copy_id": "copy-1", "unchanged": self.unchanged, "send": lacking})

    def _file(self, request: httpx.Request, body: bytes) -> httpx.Response:
        digest = request.url.path.rsplit("/", 1)[1]
        self.put_headers.append(request.headers)
        if digest in self.refuse or _sha(body) != digest:
            return httpx.Response(409, json={"detail": "changed"})
        self.files[digest] = body
        self.held.add(digest)
        return httpx.Response(204)

    def _done(self, request: httpx.Request, body: bytes) -> httpx.Response:
        self.done.append(request.url.path)
        return httpx.Response(200, json={})


def _project_tree(tmp_path: Path) -> tuple[Path, dict[str, Any], dict[str, str]]:
    project_dir = tmp_path / "project"
    (project_dir / "assets").mkdir(parents=True)
    (project_dir / "assets" / "logo.png").write_bytes(b"\x89PNG" + bytes(200_000))
    (project_dir / "ui").mkdir()
    (project_dir / "ui" / "dial.html").write_text("<div>dial</div>", encoding="utf-8")
    data = {"openavc_version": "0.19.0", "project": {"id": "hall", "name": "Hall"},
            "scripts": [{"id": "s1", "file": "main.py"}]}
    return project_dir, data, {"main.py": "print('hello')\n"}


def _copies(tmp_path: Path, cloud: Any, *, pace: int = 10**9) -> WholeCopies:
    """Whole copies of the project ``_project_tree`` made in ``tmp_path``,
    sent to ``cloud`` (an httpx mock transport's handler)."""
    return WholeCopies(
        lambda: tmp_path / "project",
        links=Links(
            signer=lambda: Signer(CLOUD, SYSTEM_ID, KEY),
            client=lambda signer: httpx.AsyncClient(transport=httpx.MockTransport(cloud)),
            pace=pace, retry_wait=0,
        ),
        repos=Repos(tmp_path / "no_drivers", tmp_path / "no_plugins"),
    )


def _read(data: dict[str, Any], scripts: dict[str, str]) -> SimpleNamespace:
    return SimpleNamespace(project_json=data, revision="abc-3", scripts=scripts)


async def _finish(copies: WholeCopies) -> None:
    while copies.uploading:
        await asyncio.sleep(0)


# --- the list, the door and the upload -------------------------------------------------------


async def test_a_whole_copy_lists_what_an_export_holds_and_sends_what_the_cloud_lacks(tmp_path):
    _, data, scripts = _project_tree(tmp_path)
    cloud = _Cloud()
    copies = _copies(tmp_path, cloud)

    copy = await copies.take("req-1", _read(data, scripts), {"holds_logins": False})
    await _finish(copies)

    listed = {f["path"]: f for f in cloud.lists[0]["files"]}
    assert set(listed) == {"project.avc", "scripts/main.py", "assets/logo.png", "ui/dial.html"}
    assert cloud.lists[0]["request_id"] == "req-1" and cloud.lists[0]["revision"] == "abc-3"
    assert cloud.lists[0]["holds_logins"] is False
    logo = (tmp_path / "project" / "assets" / "logo.png").read_bytes()
    assert listed["assets/logo.png"] == {"path": "assets/logo.png", "size": len(logo), "sha256": _sha(logo)}
    assert copy == {"id": "copy-1", "files": 4, "bytes": sum(f["size"] for f in listed.values()),
                    "unchanged": False}
    assert cloud.files[_sha(logo)] == logo
    assert cloud.files[listed["scripts/main.py"]["sha256"]] == b"print('hello')\n"
    assert json.loads(cloud.files[listed["project.avc"]["sha256"]]) == data
    assert cloud.done == [f"{whole_copy.DOOR}/copy-1/done"]


async def test_only_the_files_the_cloud_lacks_go_up_and_an_unchanged_copy_sends_nothing(tmp_path):
    _, data, scripts = _project_tree(tmp_path)
    logo = _sha((tmp_path / "project" / "assets" / "logo.png").read_bytes())
    cloud = _Cloud(held={logo})
    copies = _copies(tmp_path, cloud)

    copy = await copies.take("req-1", _read(data, scripts), {})
    await _finish(copies)
    assert logo not in cloud.files and copy["files"] == 3

    still = _Cloud(unchanged=True)
    copies = _copies(tmp_path, still)
    copy = await copies.take("req-2", _read(data, scripts), {})
    await _finish(copies)
    assert copy["unchanged"] is True and copy["files"] == 0
    assert still.files == {} and still.done == []


async def test_each_upload_is_signed_from_its_hash_with_its_length_and_never_read_whole(tmp_path, monkeypatch):
    _, data, scripts = _project_tree(tmp_path)
    cloud = _Cloud()
    copies = _copies(tmp_path, cloud)
    logo_path = tmp_path / "project" / "assets" / "logo.png"
    reads: list[int] = []
    real_open = Path.open

    def spying_open(self, *args, **kwargs):
        f = real_open(self, *args, **kwargs)
        if self == logo_path and args[:1] == ("rb",):
            real_read = f.read

            class _Spy:
                def read(self, n=-1):
                    reads.append(n)
                    return real_read(n)

                def close(self):
                    f.close()
            return _Spy()
        return f

    await copies.take("req-1", _read(data, scripts), {})
    monkeypatch.setattr(Path, "open", spying_open)
    await _finish(copies)

    logo = logo_path.read_bytes()
    headers = next(h for h in cloud.put_headers if h["content-length"] == str(len(logo)))
    path = f"{whole_copy.DOOR}/copy-1/files/{_sha(logo)}"
    timestamp = headers["x-timestamp"]
    assert headers["x-system-id"] == SYSTEM_ID
    assert headers["x-signature"] == sign_system_request_digest(KEY, SYSTEM_ID, timestamp, _sha(logo))
    assert headers["x-request-signature"] == sign_system_request_target_digest(
        KEY, SYSTEM_ID, timestamp, "PUT", path, "", _sha(logo))
    assert reads and all(n == whole_copy.BLOCK for n in reads)


async def test_a_file_that_changed_is_left_for_the_next_copy_and_the_copy_still_finishes(tmp_path):
    _, data, scripts = _project_tree(tmp_path)
    logo = _sha((tmp_path / "project" / "assets" / "logo.png").read_bytes())
    cloud = _Cloud(refuse={logo})
    copies = _copies(tmp_path, cloud)

    await copies.take("req-1", _read(data, scripts), {})
    await _finish(copies)

    assert logo not in cloud.files and len(cloud.files) == 3
    assert cloud.done == [f"{whole_copy.DOOR}/copy-1/done"]


async def test_a_door_that_refuses_or_cannot_be_reached_fails_the_backup_in_its_words(tmp_path):
    _, data, scripts = _project_tree(tmp_path)
    copies = _copies(tmp_path, _Cloud(door_status=503))
    with pytest.raises(CopyFailed, match=f"^{whole_copy.DOOR_REFUSED}: the cloud answered 503"):
        await copies.take("req-1", _read(data, scripts), {})

    def unreachable(request):
        raise httpx.ConnectError("no route")

    copies = _copies(tmp_path, unreachable)
    with pytest.raises(CopyFailed, match=f"^{whole_copy.DOOR_UNREACHABLE}"):
        await copies.take("req-1", _read(data, scripts), {})
    copies = WholeCopies(lambda: tmp_path / "project", links=Links(signer=lambda: None))
    with pytest.raises(CopyFailed, match="holds no pairing"):
        await copies.take("req-1", _read(data, scripts), {})


async def test_a_daily_copy_of_unchanged_files_reads_none_of_them_again(tmp_path, monkeypatch):
    _, data, scripts = _project_tree(tmp_path)
    copies = _copies(tmp_path, _Cloud(unchanged=True))
    await copies.take("req-1", _read(data, scripts), {})
    hashed: list[str] = []
    real = whole_copy.whole_project.Member.sha256

    def counting(self):
        hashed.append(self.path)
        return real(self)

    monkeypatch.setattr(whole_copy.whole_project.Member, "sha256", counting)
    await copies.take("req-2", _read(data, scripts), {})
    assert "assets/logo.png" not in hashed and "ui/dial.html" not in hashed

    (tmp_path / "project" / "assets" / "logo.png").write_bytes(b"new image")
    await copies.take("req-3", _read(data, scripts), {})
    assert "assets/logo.png" in hashed


async def test_a_new_copy_stops_the_upload_before_it_and_a_stop_stops_one(tmp_path):
    _, data, scripts = _project_tree(tmp_path)
    cloud = _Cloud()
    copies = _copies(tmp_path, cloud, pace=1000)  # the 200 KB image takes minutes at this pace

    await copies.take("req-1", _read(data, scripts), {})
    first = copies._upload
    await asyncio.sleep(0.05)
    await copies.take("req-2", _read(data, scripts), {})
    assert first.cancelled() or first.done()
    assert copies.uploading
    await copies.stop()
    assert not copies.uploading and cloud.done == []


async def test_the_pace_holds_an_upload_to_its_bytes_a_second():
    now = [0.0]
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    sent = b"".join([block async for block in paced(bytes(1_000_000), pace=250_000,
                                                    clock=lambda: now[0], sleep=sleep)])
    assert len(sent) == 1_000_000
    assert sum(slept) == pytest.approx(4.0)


# --- get_project ---------------------------------------------------------------------------------


class _Agent:
    def __init__(self, granted: tuple[str, ...] = ("whole_project_backups",)) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self._granted = set(granted)

    async def send_message(self, msg_type: str, payload: dict[str, Any]) -> bool:
        self.sent.append((msg_type, payload))
        return True

    def has_capability(self, capability: str) -> bool:
        return capability in self._granted

    def last(self, msg_type: str) -> dict[str, Any]:
        return [p for t, p in self.sent if t == msg_type][-1]


class _Taker:
    def __init__(self, fails: str | None = None) -> None:
        self.reads: list[Any] = []
        self.fails = fails

    async def take(self, request_id, read, logins):
        if self.fails:
            raise CopyFailed(self.fails)
        self.reads.append(read)
        return {"id": "copy-9", "files": 2, "bytes": 10, "unchanged": False}

    async def stop(self) -> None:
        pass

    answer = WholeCopies.answer  # the real answer, around this taker's take


def _handler(agent: _Agent, taker: Any, project: dict[str, Any]) -> CommandHandler:
    async def read_fn(*, with_scripts: bool = False):
        return SimpleNamespace(project_json=project, revision="r-7",
                               scripts={"main.py": "x"} if with_scripts else None)

    handler = CommandHandler(agent, None, None, read_fn=read_fn)
    handler.whole_copies = taker
    return handler


async def test_a_backup_that_asks_for_files_is_answered_with_the_copy_not_the_project(monkeypatch):
    monkeypatch.setattr(whole_copy, "files_included", lambda: True)
    agent, taker = _Agent(), _Taker()
    await _handler(agent, taker, {"project": {"id": "hall"}}).handle(
        {"type": "get_project", "payload": {"request_id": "g1", "include_files": True}})

    answer = agent.last(PROJECT_DATA)
    assert answer == {"request_id": "g1", "success": True, "revision": "r-7",
                      "copy": {"id": "copy-9", "files": 2, "bytes": 10, "unchanged": False}}
    assert taker.reads[0].scripts == {"main.py": "x"}


async def test_a_backup_of_a_system_that_leaves_files_out_is_the_project_and_says_so(monkeypatch):
    monkeypatch.setattr(whole_copy, "files_included", lambda: False)
    agent, taker = _Agent(), _Taker()
    handler = _handler(agent, taker, {"project": {"id": "hall"}})

    await handler.handle({"type": "get_project", "payload": {"request_id": "g1", "include_files": True}})
    switched_off = agent.last(PROJECT_DATA)
    await handler.handle({"type": "get_project", "payload": {"request_id": "g2"}})
    plain = agent.last(PROJECT_DATA)

    assert switched_off["project_json"] == {"project": {"id": "hall"}}
    assert switched_off["files_switched_off"] is True and "copy" not in switched_off
    assert "files_switched_off" not in plain and taker.reads == []


async def test_a_whole_copy_that_fails_answers_with_its_reason(monkeypatch):
    monkeypatch.setattr(whole_copy, "files_included", lambda: True)
    agent = _Agent()
    await _handler(agent, _Taker(fails="backup_door_refused: the cloud answered 503"), {"p": 1}).handle(
        {"type": "get_project", "payload": {"request_id": "g1", "include_files": True}})
    assert agent.last(PROJECT_DATA) == {"request_id": "g1", "success": False,
                                        "error": "backup_door_refused: the cloud answered 503"}


# --- the switch ---------------------------------------------------------------------------------


@pytest.fixture
def switch():
    from openavc.system_config import get_system_config

    config = get_system_config()
    before = config.get(*whole_copy.SETTING)
    yield config
    config.set(*whole_copy.SETTING, before)


def test_project_files_are_included_until_someone_turns_them_off(switch):
    from openavc.system_config import DEFAULTS

    assert DEFAULTS["cloud"]["backup_files"] is True
    switch.set(*whole_copy.SETTING, False)
    assert whole_copy.files_included() is False
    switch.set(*whole_copy.SETTING, True)
    assert whole_copy.files_included() is True


async def test_the_route_sets_it_and_tells_a_cloud_that_takes_files(switch, monkeypatch):
    from openavc.api import rest
    from openavc.main import app

    told = _Agent()
    engine = SimpleNamespace(cloud_agent=told)
    monkeypatch.setattr(switch, "save", lambda raise_errors=False: None)
    rest.set_engine(engine)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://127.0.0.1") as client:
            off = await client.put("/api/cloud/backup-files", json={"included": False})
            again = await client.put("/api/cloud/backup-files", json={"included": False})
            on = await client.put("/api/cloud/backup-files", json={"included": True})
            status = await client.get("/api/cloud/backup-files")
            engine.cloud_agent = _Agent(granted=())
            await client.put("/api/cloud/backup-files", json={"included": False})
    finally:
        rest.set_engine(None)

    assert off.json() == {"included": False, "cloud_takes_them": True}
    assert again.status_code == 200 and on.json()["included"] is True
    assert status.json() == {"included": True, "cloud_takes_them": True}
    assert told.sent == [(BACKUP_FILES_CHANGED, {"included": False}),
                         (BACKUP_FILES_CHANGED, {"included": True})]
    assert engine.cloud_agent.sent == []
