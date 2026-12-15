"""Device logins in OpenAVC Cloud's backups of this system.

Logins stay on the system they were entered on, and every copy of the
project, a cloud backup included, holds the marker in their place. A system
can include them in its cloud backups, sealed with a passphrase entered on
it (``core/cloud_backup_logins``); the cloud stores the sealed bundle and
cannot open it. What is pinned here:

- The setting: off until a passphrase is set, sealed on disk with this
  system's login key, never holding the passphrase; a backup's bundle is
  sealed again only when a login changes; one that cannot be read reads as
  off and the backup still goes.
- A backup's get_project carries the bundle and whether the project holds a
  login saved here, only when asked; its size counts the bundle.
- A replacement system: a restore that brings the bundle keeps it while
  anything waits for a login, the right passphrase files each login it lacks
  and brings the device up and turns the setting on, a wrong one changes
  nothing, a skip forgets it, and a system that already has every login is
  asked nothing. Its own logins win over the bundle's.
- Another project arriving forgets a bundle waiting for its passphrase.
- The push answers what it left waiting, and the replaced project's sealed
  logins for the cloud's copy, when asked.
- A push that comes with logins (a template deploy's, typed once in the
  cloud): each one the project marks with nothing saved here is saved and
  its device comes up; a login saved here stays; one the project does not
  mark is not kept; every kind (device, plugin, the mesh key, a saved command
  value) is taken; none is answered back; a failure leaves the push applied.

An invented device throughout.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from openavc.api import rest
from openavc.cloud.command_handler import CommandHandler
from openavc.cloud.protocol import BACKUP_LOGINS_CHANGED, COMMAND_RESULT, PROJECT_DATA
from openavc.core import login_bundle
from openavc.core.cloud_backup_logins import BackupLogins
from openavc.core.device_logins import PLUGIN, SAVED_LOGIN, DeviceLogins, FoundLogin
from openavc.core.project_loader import DeviceConfig, ProjectConfig, ProjectMeta
from openavc.drivers import registry
from openavc.drivers.base import BaseDriver
from openavc.main import app

DRIVER = "acme_backup_login"
PASSWORD = "Hunter2-Acme"
PASSPHRASE = "correct horse battery"


class _AcmeWidget(BaseDriver):
    DRIVER_INFO: dict[str, Any] = {
        "id": DRIVER,
        "name": "Acme Widget",
        "transport": "tcp",
        "default_config": {"port": 5500},
        "config_schema": {
            "host": {"type": "string", "required": True, "label": "IP Address"},
            "password": {"type": "string", "secret": True, "label": "Password"},
        },
        "state_variables": {},
        "commands": {},
    }

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


@pytest.fixture(autouse=True)
def _driver(monkeypatch):
    monkeypatch.setattr(registry, "_DRIVER_REGISTRY", dict(registry._DRIVER_REGISTRY))
    monkeypatch.setattr(registry, "_RESERVED_DRIVERS", set(registry._RESERVED_DRIVERS))
    registry.register_driver(_AcmeWidget)


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setenv("OPENAVC_DATA_DIR", str(folder))
    return folder


@pytest.fixture
async def engine(data, tmp_path):
    from openavc.core.engine import Engine

    eng = Engine(str(tmp_path / "project" / "project.avc"))
    eng.project_path.parent.mkdir(parents=True)
    _write(eng.project_path, _project())
    rest.set_engine(eng)
    try:
        with patch("openavc.transport.tcp.TCPTransport.create", AsyncMock()):
            await eng.reload_project()
            yield eng
    finally:
        rest.set_engine(None)
        await eng.devices.disconnect_all()


@pytest.fixture
async def client(engine):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        yield http


def _project(*device_ids: str) -> ProjectConfig:
    return ProjectConfig(
        project=ProjectMeta(id="hall", name="Hall"),
        devices=[DeviceConfig(id=d, driver=DRIVER, name=d.title()) for d in device_ids],
        connections={d: {"host": "192.0.2.10", "port": 5500, "password": SAVED_LOGIN} for d in device_ids},
    )


def _write(path, project: ProjectConfig) -> None:
    path.write_text(json.dumps(project.model_dump(mode="json"), indent=4), encoding="utf-8")


def _document(*device_ids: str) -> dict[str, Any]:
    return _project(*device_ids).model_dump(mode="json")


def _other_system(tmp_path, logins: dict[str, str]) -> BackupLogins:
    """System A: its own login file, these logins saved, backups including them."""
    folder = tmp_path / "system_a"
    folder.mkdir(exist_ok=True)
    saved = DeviceLogins(folder)
    for device_id, password in logins.items():
        saved.save(device_id, DRIVER, {"password": password})
    backup = BackupLogins(saved)
    backup.turn_on(PASSPHRASE)
    return backup


class _Agent:
    """What the command handler sends, by type; capabilities granted."""

    def __init__(self, granted: tuple[str, ...] = ("sealed_backup_logins",)) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self._granted = set(granted)

    async def send_message(self, msg_type: str, payload: dict[str, Any]) -> bool:
        self.sent.append((msg_type, payload))
        return True

    def has_capability(self, capability: str) -> bool:
        return capability in self._granted

    def last(self, msg_type: str) -> dict[str, Any]:
        return [p for t, p in self.sent if t == msg_type][-1]


def _handler(engine, agent: _Agent) -> CommandHandler:
    handler = CommandHandler(
        agent, engine.devices, engine.events,
        apply_fn=engine.replace_project, read_fn=engine.read_saved_project,
        project_path=engine.project_path,
    )
    handler.logins = engine
    return handler


async def _push(engine, agent: _Agent, document: dict[str, Any], **fields: Any) -> dict[str, Any]:
    await _handler(engine, agent).handle({
        "type": "config_push",
        "payload": {"request_id": "r1", "project_json": document, **fields},
    })
    return agent.last(COMMAND_RESULT)


# --- the setting ------------------------------------------------------------------------


def test_the_setting_is_off_until_a_passphrase_is_set_and_never_holds_it(tmp_path):
    backup = BackupLogins(DeviceLogins(tmp_path))
    assert backup.status() == {"included": False, "set_at": None}
    with pytest.raises(login_bundle.PassphraseTooShort):
        backup.turn_on("short")

    backup.turn_on(PASSPHRASE)

    assert backup.status()["included"] is True
    on_disk = backup.path.read_text(encoding="utf-8")
    assert PASSPHRASE not in on_disk and "scrypt" not in on_disk
    backup.turn_off()
    assert backup.status()["included"] is False


def test_a_backup_carries_the_same_bundle_until_a_login_changes(tmp_path):
    backup = _other_system(tmp_path, {"proj1": PASSWORD})
    document = _document("proj1")

    first = backup.bundle_for(document)
    assert first and PASSWORD not in first
    assert backup.bundle_for(document) == first

    backup._logins.save("proj1", DRIVER, {"password": "Changed-Acme"})
    changed = backup.bundle_for(document)
    assert changed != first
    found = login_bundle.open_bundle(changed.encode(), PASSPHRASE)
    assert [f.fields for f in found] == [{"password": "Changed-Acme"}]


def test_no_bundle_when_backups_leave_logins_out_or_the_project_holds_none(tmp_path):
    backup = _other_system(tmp_path, {"proj1": PASSWORD})
    assert backup.bundle_for(_document()) is None
    backup.turn_off()
    assert backup.bundle_for(_document("proj1")) is None


def test_a_setting_that_cannot_be_read_reads_as_off(tmp_path):
    backup = _other_system(tmp_path, {"proj1": PASSWORD})
    backup.path.write_text("not a sealed setting\n", encoding="utf-8")
    assert backup.status()["included"] is False
    assert backup.bundle_for(_document("proj1")) is None


# --- the backup's get_project -------------------------------------------------------------


async def test_a_backup_asks_for_the_sealed_logins_and_nothing_else_gets_them(engine):
    engine.device_logins.save("proj1", DRIVER, {"password": PASSWORD})
    _write(engine.project_path, _project("proj1"))
    await engine.reload_project()
    engine.backup_logins.turn_on(PASSPHRASE)
    agent = _Agent()
    handler = _handler(engine, agent)

    await handler.handle({"type": "get_project", "payload": {"request_id": "g1"}})
    plain = agent.last(PROJECT_DATA)
    await handler.handle({"type": "get_project",
                          "payload": {"request_id": "g2", "include_sealed_logins": True}})
    backup = agent.last(PROJECT_DATA)

    assert "sealed_logins" not in plain and "holds_logins" not in plain
    assert backup["holds_logins"] is True
    assert login_bundle.read_info(backup["sealed_logins"].encode()).sealed_at
    assert PASSWORD not in json.dumps(agent.sent)


async def test_a_backup_of_a_system_that_leaves_logins_out_says_it_holds_them(engine):
    engine.device_logins.save("proj1", DRIVER, {"password": PASSWORD})
    _write(engine.project_path, _project("proj1"))
    await engine.reload_project()
    agent = _Agent()

    await _handler(engine, agent).handle(
        {"type": "get_project", "payload": {"request_id": "g1", "include_sealed_logins": True}})

    answer = agent.last(PROJECT_DATA)
    assert answer["holds_logins"] is True and "sealed_logins" not in answer


# --- a replacement system -----------------------------------------------------------------


async def test_a_replacement_restored_with_the_passphrase_gets_every_login_back(engine, tmp_path):
    bundle = _other_system(tmp_path, {"proj1": PASSWORD}).bundle_for(_document("proj1"))
    agent = _Agent()

    answer = await _push(engine, agent, _document("proj1"), sealed_logins=bundle,
                         report_logins_needed=True)

    assert answer["success"] is True
    assert answer["result"]["needs_login"]["needs_login"] == [{"id": "proj1", "name": "Proj1"}]
    assert answer["result"]["sealed_logins_waiting"] is True
    assert engine.backup_logins.restored_sealed_at()

    waiting = await engine.open_restored_logins(PASSPHRASE)

    assert waiting["needs_login"] == []
    assert engine.device_logins.login("proj1", DRIVER, "password") == PASSWORD
    assert engine.backup_logins.restored_sealed_at() is None
    assert engine.backup_logins.status()["included"] is True
    # The device is added again with its login.
    assert engine.devices.get_device_info("proj1")["needs_login"] == []


async def test_a_wrong_passphrase_changes_nothing_and_a_skip_forgets_them(engine, tmp_path):
    bundle = _other_system(tmp_path, {"proj1": PASSWORD}).bundle_for(_document("proj1"))
    await _push(engine, _Agent(), _document("proj1"), sealed_logins=bundle)

    with pytest.raises(login_bundle.WrongPassphrase):
        await engine.open_restored_logins("not the passphrase")
    assert engine.device_logins.login("proj1", DRIVER, "password") is None
    assert engine.backup_logins.restored_sealed_at()
    assert engine.backup_logins.status()["included"] is False

    engine.backup_logins.drop_restored()
    assert engine.backup_logins.restored_sealed_at() is None
    assert engine.logins_needed() == [{"id": "proj1", "name": "Proj1"}]


async def test_a_login_for_a_driver_not_installed_here_waits_with_its_passphrase(engine, tmp_path):
    """A replacement system often has no driver for a device yet: the device
    is not running, so it is not named as waiting for its login, but the
    backup's sealed login for it is still kept, and the passphrase files it,
    ready for when the driver is installed."""
    absent = "acme_not_installed_here"
    document = _document("proj1")
    document["devices"][0]["driver"] = absent
    system_a = DeviceLogins(tmp_path / "system_a_absent")
    system_a.save("proj1", absent, {"password": PASSWORD})
    backup = BackupLogins(system_a)
    backup.turn_on(PASSPHRASE)

    answer = await _push(engine, _Agent(), document, sealed_logins=backup.bundle_for(document),
                         report_logins_needed=True)

    assert answer["result"]["needs_login"]["needs_login"] == []
    assert answer["result"]["sealed_logins_waiting"] is True
    assert engine.backup_logins.restored_sealed_at()
    await engine.open_restored_logins(PASSPHRASE)
    assert engine.device_logins.login("proj1", absent, "password") == PASSWORD


async def test_a_login_for_a_plugin_not_installed_here_waits_with_its_passphrase(engine, tmp_path):
    plugin_login = FoundLogin("acme_absent_bridge", "", {"api_key": "acme-key-1"}, PLUGIN)
    document = _document()
    document["plugins"] = {"acme_absent_bridge": {"enabled": True, "config": {"api_key": SAVED_LOGIN}}}
    system_a = DeviceLogins(tmp_path / "system_a_plugin")
    system_a.store([plugin_login], typed=True)
    backup = BackupLogins(system_a)
    backup.turn_on(PASSPHRASE)

    answer = await _push(engine, _Agent(), document, sealed_logins=backup.bundle_for(document),
                         report_logins_needed=True)

    assert answer["result"]["needs_login"]["plugins_need_login"] == []
    assert answer["result"]["sealed_logins_waiting"] is True
    await engine.open_restored_logins(PASSPHRASE)
    assert engine.device_logins.secret(plugin_login.owner, "api_key") == "acme-key-1"


async def test_a_system_that_has_every_login_is_asked_nothing(engine, tmp_path):
    engine.device_logins.save("proj1", DRIVER, {"password": PASSWORD})
    bundle = _other_system(tmp_path, {"proj1": PASSWORD}).bundle_for(_document("proj1"))

    answer = await _push(engine, _Agent(), _document("proj1"), sealed_logins=bundle,
                         report_logins_needed=True)

    assert answer["result"]["sealed_logins_waiting"] is False
    assert engine.backup_logins.restored_sealed_at() is None


async def test_this_systems_own_login_wins_over_the_bundles(engine, tmp_path):
    bundle = _other_system(tmp_path, {"proj1": PASSWORD, "proj2": "Second-Acme"}).bundle_for(
        _document("proj1", "proj2"))
    engine.device_logins.save("proj2", DRIVER, {"password": "Changed-Here"})
    await _push(engine, _Agent(), _document("proj1", "proj2"), sealed_logins=bundle)

    await engine.open_restored_logins(PASSPHRASE)

    assert engine.device_logins.login("proj1", DRIVER, "password") == PASSWORD
    assert engine.device_logins.login("proj2", DRIVER, "password") == "Changed-Here"


async def test_another_project_arriving_forgets_the_waiting_logins(engine, tmp_path, client):
    bundle = _other_system(tmp_path, {"proj1": PASSWORD}).bundle_for(_document("proj1"))
    await _push(engine, _Agent(), _document("proj1"), sealed_logins=bundle)
    assert engine.backup_logins.restored_sealed_at()

    await _push(engine, _Agent(), _document("proj1"))
    assert engine.backup_logins.restored_sealed_at() is None

    await _push(engine, _Agent(), _document("proj1"), sealed_logins=bundle)
    imported = await client.put("/api/project?mode=import", json=_document("proj1"))
    assert imported.status_code == 200, imported.text
    assert engine.backup_logins.restored_sealed_at() is None


async def test_the_push_answers_the_replaced_projects_sealed_logins_when_asked(engine):
    engine.device_logins.save("proj1", DRIVER, {"password": PASSWORD})
    _write(engine.project_path, _project("proj1"))
    await engine.reload_project()
    engine.backup_logins.turn_on(PASSPHRASE)

    plain = await _push(engine, _Agent(), _document("proj1"))
    asked = await _push(engine, _Agent(), _document("proj1"), include_sealed_logins=True)

    assert "previous_sealed_logins" not in plain["result"]
    found = login_bundle.open_bundle(asked["result"]["previous_sealed_logins"].encode(), PASSPHRASE)
    assert [f.fields for f in found] == [{"password": PASSWORD}]


# --- logins that come with a push -----------------------------------------------------------


def _device_logins(*rows: tuple[str, str, dict[str, str]]) -> dict[str, Any]:
    return {"devices": [{"device": d, "driver": driver, "fields": f} for d, driver, f in rows]}


async def test_a_pushs_login_is_saved_and_its_device_comes_up(engine):
    agent = _Agent()

    answer = await _push(engine, agent, _document("proj1"), report_logins_needed=True,
                         logins=_device_logins(("proj1", DRIVER, {"password": PASSWORD})))

    assert answer["success"] is True
    assert answer["result"]["needs_login"]["needs_login"] == []
    assert engine.device_logins.login("proj1", DRIVER, "password") == PASSWORD
    assert engine.devices.get_device_info("proj1")["needs_login"] == []
    assert PASSWORD not in json.dumps(agent.sent)
    assert PASSWORD not in engine.project_path.read_text(encoding="utf-8")


async def test_a_login_saved_here_stays_over_a_pushs(engine):
    engine.device_logins.save("proj2", DRIVER, {"password": "Changed-Here"})

    await _push(engine, _Agent(), _document("proj1", "proj2"), logins=_device_logins(
        ("proj1", DRIVER, {"password": PASSWORD}), ("proj2", DRIVER, {"password": PASSWORD})))

    assert engine.device_logins.login("proj1", DRIVER, "password") == PASSWORD
    assert engine.device_logins.login("proj2", DRIVER, "password") == "Changed-Here"


async def test_a_login_the_project_does_not_mark_is_not_kept(engine):
    await _push(engine, _Agent(), _document("proj1"), logins=_device_logins(
        ("proj1", DRIVER, {"password": PASSWORD, "host": "192.0.2.99"}),
        ("ghost", DRIVER, {"password": PASSWORD}),
        ("proj1", "acme_other_driver", {"password": PASSWORD})))

    assert engine.device_logins.login("proj1", DRIVER, "host") is None
    assert engine.device_logins.login("ghost", DRIVER, "password") is None
    assert engine.device_logins.login("proj1", "acme_other_driver", "password") is None
    assert engine.device_logins.login("proj1", DRIVER, "password") == PASSWORD


async def test_a_push_takes_every_kind_of_login(engine):
    from openavc.core import saved_params
    from openavc.core.device_logins import ISC_FIELD, ISC_OWNER, param_owner

    saved = saved_params.new_name()
    document = _document("proj1")
    document["plugins"] = {"acme_absent_bridge": {"enabled": True, "config": {"api_key": SAVED_LOGIN}}}
    document["isc"] = {"enabled": False, "auth_key": SAVED_LOGIN}
    document["macros"] = [{"id": "start", "name": "Start", "steps": [{
        "action": "device.command", "device": "proj1", "command": "go",
        "params": {"key": saved_params.marker(saved)}}]}]

    await _push(engine, _Agent(), document, logins={
        **_device_logins(("proj1", DRIVER, {"password": PASSWORD})),
        "plugins": [{"plugin": "acme_absent_bridge", "item": "", "fields": {"api_key": "acme-key-1"}}],
        "project": [{"section": "isc", "fields": {"auth_key": "acme-mesh-key"}}],
        "parameters": [{"name": saved, "fields": {"value": "acme-stream-key"}}],
    })

    assert engine.device_logins.secret((PLUGIN, "acme_absent_bridge", ""), "api_key") == "acme-key-1"
    assert engine.device_logins.secret(ISC_OWNER, ISC_FIELD) == "acme-mesh-key"
    assert engine.device_logins.secret(param_owner(saved), saved_params.FIELD) == "acme-stream-key"


async def test_logins_that_cannot_be_saved_leave_the_push_applied(engine, caplog):
    with patch.object(type(engine), "take_pushed_logins", AsyncMock(side_effect=OSError("disk full"))):
        answer = await _push(engine, _Agent(), _document("proj1"), report_logins_needed=True,
                             logins=_device_logins(("proj1", DRIVER, {"password": PASSWORD})))

    assert answer["success"] is True
    assert answer["result"]["needs_login"]["needs_login"] == [{"id": "proj1", "name": "Proj1"}]
    assert "could not be saved on this system" in caplog.text
    assert PASSWORD not in caplog.text


def test_this_release_announces_it_takes_a_pushs_logins():
    from openavc.cloud.agent import DEFAULT_CAPABILITIES

    assert "deploy_logins" in DEFAULT_CAPABILITIES


# --- the routes -------------------------------------------------------------------------------


async def test_the_routes_turn_it_on_and_off_and_tell_a_cloud_that_reads_it(engine, client):
    agent = _Agent()
    engine.cloud_agent = agent

    short = await client.post("/api/cloud/backup-logins", json={"passphrase": "short"})
    on = await client.post("/api/cloud/backup-logins", json={"passphrase": PASSPHRASE})
    off = await client.delete("/api/cloud/backup-logins")

    assert short.status_code == 422
    assert on.status_code == 200 and on.json()["included"] is True
    assert off.json()["included"] is False
    assert [p for t, p in agent.sent if t == BACKUP_LOGINS_CHANGED] == [{"included": True}, {"included": False}]
    assert PASSPHRASE not in on.text

    engine.cloud_agent = _Agent(granted=())
    await client.post("/api/cloud/backup-logins", json={"passphrase": PASSPHRASE})
    assert engine.cloud_agent.sent == []


async def test_the_restored_logins_routes(engine, client, tmp_path):
    bundle = _other_system(tmp_path, {"proj1": PASSWORD}).bundle_for(_document("proj1"))
    await _push(engine, _Agent(), _document("proj1"), sealed_logins=bundle)

    status = await client.get("/api/cloud/backup-logins")
    wrong = await client.post("/api/cloud/restored-logins", json={"passphrase": "not it at all"})
    right = await client.post("/api/cloud/restored-logins", json={"passphrase": PASSPHRASE})
    again = await client.post("/api/cloud/restored-logins", json={"passphrase": PASSPHRASE})

    assert status.json()["restored_sealed_at"]
    assert wrong.status_code == 422
    assert right.status_code == 200 and right.json()["needs_login"] == []
    assert again.status_code == 404
    assert PASSWORD not in right.text
