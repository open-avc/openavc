"""Change Setting (``PUT /api/devices/{id}/settings/{key}``) on a device that
is away: the value is queued, saved to the project with a new revision, and
the answer says it was queued. A login is refused with a code the Programmer
reads, and nothing is queued. Uses an invented device (Acme).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from openavc.api import rest, ws
from openavc.core.engine import Engine
from openavc.core.project_loader import DeviceConfig, ProjectConfig, ProjectMeta, load_project, save_project
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import register_driver, unregister_driver
from openavc.main import app


class _AcmeDimmer(BaseDriver):
    """Never connects: the device stays away."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_dimmer",
        "name": "Acme Dimmer",
        "transport": "tcp",
        "default_config": {"port": 5000},
        "state_variables": {},
        "commands": {},
        "device_settings": {
            "level": {"type": "integer", "label": "Level", "min": 0, "max": 100},
            "admin_pin": {"type": "string", "secret": True, "label": "Admin PIN"},
        },
    }

    async def connect(self) -> None:
        return None

    async def disconnect(self) -> None:
        return None

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


@pytest.fixture
async def away(tmp_path):
    register_driver(_AcmeDimmer)
    project_path = str(tmp_path / "project.avc")
    engine = Engine(project_path)
    engine.project = ProjectConfig(
        project=ProjectMeta(id="p", name="P"),
        devices=[DeviceConfig(id="dim1", driver="acme_dimmer", name="Dimmer", config={})],
        connections={"dim1": {"host": "192.0.2.20", "port": 5000}},
    )
    save_project(project_path, engine.project)
    for device in engine.project.devices:
        await engine.devices.add_device(engine.resolved_device_config(device))
    rest.set_engine(engine)
    ws.set_engine(engine)
    try:
        yield TestClient(app), engine
    finally:
        await engine.devices.disconnect_all()
        rest.set_engine(None)
        ws.set_engine(None)
        unregister_driver("acme_dimmer")


async def test_a_setting_for_a_device_that_is_away_is_queued_and_saved(away):
    client, engine = away
    before = engine._project_revision

    resp = client.put("/api/devices/dim1/settings/level", json={"value": "60"})

    assert resp.status_code == 200
    assert resp.json() == {
        "success": True, "device_id": "dim1", "key": "level", "value": 60, "queued": True,
    }
    assert engine._project_revision != before
    assert load_project(engine.project_path).devices[0].pending_settings == {"level": 60}
    assert client.get("/api/devices/dim1/settings").json()["pending"] == {"level": 60}


async def test_a_login_for_a_device_that_is_away_is_refused_with_its_code(away):
    client, engine = away
    before = engine._project_revision

    resp = client.put("/api/devices/dim1/settings/admin_pin", json={"value": "4821"})

    assert resp.status_code == 400
    assert resp.json() == {
        "detail": "Admin PIN is a login. Enter it on the device's page while the device is online",
        "code": "login_not_queued",
    }
    assert engine._project_revision == before
    assert engine.devices.queued_settings("dim1") == {}


async def test_a_value_refused_for_a_device_that_is_away_queues_nothing(away):
    client, engine = away

    resp = client.put("/api/devices/dim1/settings/level", json={"value": 500})

    assert resp.status_code == 400
    assert engine.devices.queued_settings("dim1") == {}


async def test_the_queue_route_answers_the_values_as_queued(away):
    client, _engine = away

    resp = client.post("/api/devices/dim1/settings/pending", json={"settings": {"level": "60"}})

    assert resp.status_code == 200
    assert resp.json() == {"status": "pending", "device_id": "dim1", "settings": {"level": 60}}


async def test_the_queue_route_refuses_a_login_with_its_code(away):
    client, engine = away

    resp = client.post("/api/devices/dim1/settings/pending", json={"settings": {"admin_pin": "4821"}})

    assert resp.status_code == 400
    assert resp.json()["code"] == "login_not_queued"
    assert engine.devices.queued_settings("dim1") == {}


async def test_a_queue_whose_save_fails_is_answered_as_not_applied(away, monkeypatch):
    """A full disk while queuing: the answer says the change was not
    applied, as every project change that did not run says it, and nothing
    is queued."""
    from openavc.core import project_changes
    from openavc.core.project_loader import ProjectSaveError

    client, engine = away

    async def full_disk(*_args, **_kwargs):
        raise ProjectSaveError(OSError("No space left on device"))

    monkeypatch.setattr(project_changes, "save_project_async", full_disk)
    resp = client.put("/api/devices/dim1/settings/level", json={"value": 60})

    assert resp.status_code == 500
    assert resp.json()["code"] == "not_applied"
    assert resp.json()["detail"].startswith("Not applied: the project file could not be written.")
    assert engine.devices.queued_settings("dim1") == {}


async def test_the_saved_queue_names_the_tab_that_wrote_it(away):
    """So that tab takes the new revision as its own echo, and every other
    tab learns its copy is stale."""
    from openavc.core.client_origin import CLIENT_HEADER

    client, engine = away
    sent: list[dict] = []

    async def record(msg, namespaces=None):
        sent.append(msg)

    engine.broadcast_ws = record
    resp = client.put(
        "/api/devices/dim1/settings/level", json={"value": 60}, headers={CLIENT_HEADER: "tab-7"},
    )

    assert resp.status_code == 200
    reloads = [msg for msg in sent if msg.get("type") == "project.reloaded"]
    assert [msg.get("origin_client") for msg in reloads] == ["tab-7"]
    assert reloads[0]["revision"] == engine._project_revision
