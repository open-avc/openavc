"""A running project on disk with the server's own doors open to it, for the tests
of saving, adding and changing collections. A test module takes the fixtures by
name: ``folder, engine, client = running.folder, running.engine, running.client``."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openavc.api import rest
from openavc.core.collection.library import Library
from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import register_driver
from openavc.main import app
from tests.collection_helpers import DISPLAY, MIXER, control, device, page, press, project, send, shows

PNG = b"\x89PNG\r\n\x1a\n one"
SCRIPT = 'from openavc import devices, on_event\n\n\n@on_event("custom.ready")\nasync def hear(event):\n    await devices.send("display", "power_on")\n'
ADD = "add-0001"


def _driver(id_: str, info: dict) -> type[BaseDriver]:
    async def send_command(self, command, params=None):
        return None

    return type(id_, (BaseDriver,), {"DRIVER_INFO": {"id": id_, "transport": "tcp", **info}, "send_command": send_command})


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A page whose button starts a macro of its own, which sets off a script; a fader on a zone."""
    room = tmp_path / "room"
    go = control("go", icon="assets://go.png", bindings=press({"action": "macro", "macro": "start"}))
    level = control("level", "fader", bindings={
        "do": {"change": [send("mixer", "set_level", zone=2, level="$value")]}, "show": {"value": {"key": "device.mixer.zone.02.level"}}})
    held = project(
        page("main", go, level), page("other", control("lamp", "label", bindings=shows("device.display.power"))),
        devices=(device("display", "acme_display"), device("mixer", "acme_mixer", zones=4)),
        macros=[{"id": "start", "name": "Start", "steps": [send("display", "power_on"), {"action": "event.emit", "event": "custom.ready"}]}],
        scripts=[{"id": "room", "file": "room.py"}],
    )
    for path, data in {"project.avc": json.dumps(held.model_dump(mode="json")).encode(), "scripts/room.py": SCRIPT.encode(),
                       "assets/go.png": PNG}.items():
        (room / path).parent.mkdir(parents=True, exist_ok=True)
        (room / path).write_bytes(data)
    return room


@pytest.fixture
def engine(folder: Path, tmp_path: Path):
    register_driver(_driver("acme_display", DISPLAY))
    register_driver(_driver("acme_mixer", MIXER))
    running = Engine(str(folder / "project.avc"))
    running.project = load_project(running.project_path)
    running._start_variables()
    running.collections._library = Library(tmp_path)
    rest.set_engine(running)
    yield running
    rest.set_engine(None)
    running.persister.stop()


@pytest.fixture
def client(engine: Engine, isolated_auth_config) -> TestClient:
    isolated_auth_config.set("auth", "programmer_password", "commission123")
    login = base64.b64encode(b"admin:commission123").decode()
    return TestClient(app, headers={"Authorization": f"Basic {login}"})


def ok(answer):
    assert answer.status_code == 200, answer.text
    return answer.json()


def save(client, *controls: str, name: str = "Piece", **more) -> dict:
    picked = {"page": "main", "controls": list(controls) or None}
    return ok(client.post("/api/collections", json={"picked": picked, "name": name, **more}))


def add(client, collection: dict, id_: str = ADD, **more):
    """``more`` is what else is sent with it, and ``headers``."""
    headers = more.pop("headers", {})
    return client.post(f"/api/collections/{collection['id']}/add", json={"id": id_, "page": "other", **more}, headers=headers)


def on_disk(folder: Path) -> dict:
    """The project and every file beside it, as they are on disk."""
    return {
        "project": json.loads((folder / "project.avc").read_text(encoding="utf-8")),
        "files": {p.relative_to(folder).as_posix(): p.read_bytes() for d in ("scripts", "assets", "themes") for p in (folder / d).glob("*") if p.is_file()},
    }


def put(client, folder: Path, change) -> dict:
    """The project saved again, as the Programmer does, with ``change`` made to it."""
    document = on_disk(folder)["project"]
    change(document)
    ok(client.put("/api/project", json=document))
    return document


def page_in(document: dict, id_: str) -> dict:
    return next(page for page in document["ui"]["pages"] if page["id"] == id_)
