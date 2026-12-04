"""A queued device setting that did not land, as the device's page shows it,
and taking one off the queue.

When a queued value is sent and the device does not take it (it reports
another value, or nothing at all) or the send itself fails, the value stays
queued and the device manager keeps why, beside the queue: the settings read
(``GET /api/devices/{id}/settings``) serves it as ``pending_failures`` for as
long as that same value waits, and no longer once it is sent again, a newer
value is queued, or it leaves the queue. ``DELETE
/api/devices/{id}/settings/pending/{key}`` takes one value off the queue,
unsent, saved to the project first. Uses an invented device (Acme).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from openavc.api import rest, ws
from openavc.core import pending_settings, project_changes
from openavc.core.device_manager import DeviceManager, DeviceNotFoundError
from openavc.core.engine import Engine
from openavc.core.event_bus import EventBus
from openavc.core.project_loader import (
    DeviceConfig,
    ProjectConfig,
    ProjectMeta,
    ProjectSaveError,
    load_project,
    save_project,
)
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver, CommandRefusedError
from openavc.drivers.registry import register_driver, unregister_driver
from openavc.main import app


class _AcmeLamp(BaseDriver):
    """Reports ``brightness`` back when ``echo`` is on; with it off, a write
    goes nowhere and the device keeps reporting what it reported before.
    ``refuse`` makes a write raise instead."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_lamp",
        "name": "Acme Lamp",
        "transport": "tcp",
        "default_config": {"port": 5000},
        "state_variables": {
            "brightness": {"type": "integer"},
            "mode": {"type": "string"},
        },
        "commands": {},
        "device_settings": {
            "brightness": {
                "type": "integer", "label": "Brightness", "state_key": "brightness",
                "min": 0, "max": 100,
            },
            "mode": {
                "type": "enum", "label": "Mode", "state_key": "mode",
                "values": [{"value": "1", "label": "Auto"}, {"value": "2", "label": "Manual"}],
            },
        },
    }

    def __init__(self, device_id, config, state, events):
        super().__init__(device_id, config, state, events)
        self.writes: list[tuple[str, Any]] = []
        self.echo = True
        self.refuse: Exception | None = None

    async def connect(self):
        self._connected = True
        self.set_state("connected", True)

    async def disconnect(self):
        self._connected = False
        self.set_state("connected", False)

    async def send_command(self, command, params=None):
        return True

    async def set_device_setting(self, key, value):
        if self.refuse is not None:
            raise self.refuse
        self.writes.append((key, value))
        if self.echo:
            self.set_state(key, value)
        return True


@pytest.fixture(autouse=True)
def _short_window(monkeypatch):
    """A confirmation window short enough for a test."""
    monkeypatch.setattr(pending_settings, "_CONFIRM_UNPOLLED_WINDOW", 0.05)
    monkeypatch.setattr(pending_settings, "_CONFIRM_POLL_STEP", 0.01)


@pytest.fixture
def dm():
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    return DeviceManager(state, events)


async def _device(dm: DeviceManager, device_id: str = "lamp") -> _AcmeLamp:
    driver = _AcmeLamp(device_id, {}, dm.state, dm.events)
    await driver.connect()
    dm._devices[device_id] = driver
    dm._device_configs[device_id] = {}
    return driver


async def _send_queue(dm: DeviceManager, device_id: str = "lamp") -> None:
    """Send the device its queue as a connect does, and wait for the read-back."""
    await dm._apply_pending_settings(device_id)
    confirm = dm._pending_confirm_tasks.get(device_id)
    if confirm is not None:
        await confirm


def _errors(dm: DeviceManager, device_id: str = "lamp") -> list[dict]:
    received: list[dict] = []
    dm.events.on(f"device.error.{device_id}", lambda _n, payload: received.append(payload))
    return received


# ── Why a queued value did not land ─────────────────────────────────────────


async def test_a_value_the_device_reports_otherwise_is_served_with_what_it_reported(dm):
    driver = await _device(dm)
    driver.echo = False
    driver.set_state("brightness", 50)
    dm.take_pending("lamp", {"brightness": 70})

    await _send_queue(dm)

    assert dm.queued_settings("lamp") == {"brightness": 70}
    assert dm.queued_failures("lamp") == {"brightness": {"reported": 50, "error": None}}


async def test_a_value_a_silent_device_never_reports_is_served_as_reported_nothing(dm):
    driver = await _device(dm)
    driver.echo = False
    dm.take_pending("lamp", {"brightness": 70})

    await _send_queue(dm)

    assert dm.queued_failures("lamp") == {"brightness": {"reported": None, "error": None}}


async def test_a_send_the_device_refused_is_served_with_its_sentence(dm):
    driver = await _device(dm)
    driver.refuse = CommandRefusedError("Brightness is locked on this model")
    dm.take_pending("lamp", {"brightness": 70})

    await _send_queue(dm)

    assert dm.queued_settings("lamp") == {"brightness": 70}
    assert dm.queued_failures("lamp") == {
        "brightness": {"reported": None, "error": "Brightness is locked on this model"},
    }


async def test_a_send_that_failed_otherwise_keeps_the_drivers_text_off_the_page(dm):
    """A driver's own exception text was not written for the person reading
    the page: the reason names the device and the setting, as Change Setting
    does, and the text goes to the log."""
    driver = await _device(dm)
    driver.refuse = RuntimeError("socket.send() raised on fd 7")
    dm.take_pending("lamp", {"brightness": 70})

    await _send_queue(dm)

    error = dm.queued_failures("lamp")["brightness"]["error"]
    assert "fd 7" not in error
    assert error == "lamp couldn't change Brightness. The Device Log on its page has the details."


async def test_a_value_that_lands_has_no_reason(dm):
    await _device(dm)
    dm.take_pending("lamp", {"brightness": 70})

    await _send_queue(dm)

    assert dm.queued_settings("lamp") == {}
    assert dm.queued_failures("lamp") == {}


async def test_a_newer_value_queued_is_not_given_the_older_ones_reason(dm):
    driver = await _device(dm)
    driver.echo = False
    driver.set_state("brightness", 50)
    dm.take_pending("lamp", {"brightness": 70})
    await _send_queue(dm)

    dm.take_pending("lamp", {"brightness": 80})

    assert dm.queued_failures("lamp") == {}


async def test_a_value_sent_again_waits_for_its_read_back_without_the_old_reason(dm):
    """While a re-sent value waits for the device to report it, the reason the
    last send gave no longer says how it stands."""
    driver = await _device(dm)
    driver.echo = False
    driver.set_state("brightness", 50)
    dm.take_pending("lamp", {"brightness": 70})
    await _send_queue(dm)
    assert dm.queued_failures("lamp")

    await dm._apply_pending_settings("lamp")

    assert dm.queued_failures("lamp") == {}
    await dm._pending_confirm_tasks["lamp"]
    assert dm.queued_failures("lamp") == {"brightness": {"reported": 50, "error": None}}


async def test_a_value_that_left_the_queue_and_is_queued_again_has_no_reason(dm):
    """A live write settled the entry; the same value queued again later has
    not been sent since, so the old send's reason says nothing of it."""
    driver = await _device(dm)
    driver.echo = False
    driver.set_state("brightness", 50)
    dm.take_pending("lamp", {"brightness": 70})
    await _send_queue(dm)
    assert dm.queued_failures("lamp")

    await dm._clear_applied_pending("lamp", ["brightness"], {})
    dm.take_pending("lamp", {"brightness": 70})

    assert dm.queued_failures("lamp") == {}


async def test_a_queue_that_comes_in_without_the_value_ends_its_reason(dm):
    driver = await _device(dm)
    driver.echo = False
    driver.set_state("brightness", 50)
    dm.take_pending("lamp", {"brightness": 70})
    await _send_queue(dm)

    dm.take_project_queue("lamp", {})
    dm.take_pending("lamp", {"brightness": 70})

    assert dm.queued_failures("lamp") == {}


async def test_a_device_that_drops_during_the_send_is_away_not_failed(dm):
    """The value is sent again when the device is back, as a write to an
    away device is queued: nothing about it failed."""
    driver = await _device(dm)

    async def drops(key, value):
        await driver.disconnect()
        raise ConnectionError("connection reset by peer")

    driver.set_device_setting = drops
    dm.take_pending("lamp", {"brightness": 70})

    await _send_queue(dm)

    assert dm.queued_settings("lamp") == {"brightness": 70}
    assert dm.queued_failures("lamp") == {}


# ── Taking a value off the queue ────────────────────────────────────────────


async def test_a_removed_value_leaves_the_queue_unsent_and_with_its_reason(dm):
    driver = await _device(dm)
    driver.echo = False
    driver.set_state("brightness", 50)
    driver.set_state("mode", "1")
    dm.take_pending("lamp", {"brightness": 70, "mode": "2"})
    await _send_queue(dm)
    driver.writes.clear()

    assert await dm.remove_pending_setting("lamp", "brightness") is True

    assert dm.queued_settings("lamp") == {"mode": "2"}
    assert dm.queued_failures("lamp") == {"mode": {"reported": "1", "error": None}}
    await _send_queue(dm)
    assert ("brightness", 70) not in driver.writes


async def test_removing_a_value_that_is_not_queued_changes_nothing(dm):
    await _device(dm)
    dm.take_pending("lamp", {"mode": "2"})

    assert await dm.remove_pending_setting("lamp", "brightness") is False
    assert dm.queued_settings("lamp") == {"mode": "2"}


async def test_removing_from_a_device_the_manager_does_not_hold_is_refused(dm):
    with pytest.raises(DeviceNotFoundError):
        await dm.remove_pending_setting("nope", "brightness")


async def test_a_value_removed_while_its_read_back_waits_is_not_judged(dm):
    """Removed after it was sent and before the window closed: the device
    never reports it, but nothing says it stays queued, no reason is kept,
    and the next connect sends nothing."""
    driver = await _device(dm)
    driver.echo = False
    driver.set_state("brightness", 50)
    errors = _errors(dm)
    dm.take_pending("lamp", {"brightness": 70})

    await dm._apply_pending_settings("lamp")
    assert await dm.remove_pending_setting("lamp", "brightness") is True
    await dm._pending_confirm_tasks["lamp"]

    assert errors == []
    assert dm.queued_settings("lamp") == {}
    assert dm.queued_failures("lamp") == {}
    driver.writes.clear()
    await _send_queue(dm)
    assert driver.writes == []


# ── The routes ──────────────────────────────────────────────────────────────


@pytest.fixture
async def served(tmp_path):
    register_driver(_AcmeLamp)
    project_path = str(tmp_path / "project.avc")
    engine = Engine(project_path)
    engine.project = ProjectConfig(
        project=ProjectMeta(id="p", name="P"),
        devices=[DeviceConfig(id="lamp1", driver="acme_lamp", name="Stage Lamp", config={})],
        connections={"lamp1": {"host": "192.0.2.30", "port": 5000}},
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
        unregister_driver("acme_lamp")


def _saved_queue(engine: Engine) -> dict[str, Any]:
    return load_project(engine.project_path).devices[0].pending_settings or {}


async def test_the_settings_read_serves_why_a_queued_value_did_not_land(served):
    client, engine = served
    driver = engine.devices._devices["lamp1"]
    driver.echo = False
    driver.set_state("brightness", 50)

    # Sent on this loop, so the read-back is judged here.
    await engine.devices.store_pending_settings("lamp1", {"brightness": 70})
    await engine.devices._pending_confirm_tasks["lamp1"]

    answer = client.get("/api/devices/lamp1/settings").json()
    assert answer["pending"] == {"brightness": 70}
    assert answer["pending_failures"] == {"brightness": {"reported": 50, "error": None}}


async def test_the_settings_read_serves_no_reasons_when_nothing_failed(served):
    client, _engine = served

    assert client.get("/api/devices/lamp1/settings").json()["pending_failures"] == {}


async def test_removing_a_queued_value_saves_the_project_without_it(served):
    client, engine = served
    await engine.devices.disconnect_all()
    client.post("/api/devices/lamp1/settings/pending", json={"settings": {"brightness": 70, "mode": "2"}})
    before = engine._project_revision

    resp = client.delete("/api/devices/lamp1/settings/pending/brightness")

    assert resp.status_code == 200
    assert resp.json() == {
        "device_id": "lamp1", "key": "brightness", "removed": True, "pending": {"mode": "2"},
    }
    assert engine._project_revision != before
    assert _saved_queue(engine) == {"mode": "2"}
    assert engine.devices.queued_settings("lamp1") == {"mode": "2"}


async def test_removing_a_value_that_is_not_queued_saves_nothing(served):
    client, engine = served
    before = engine._project_revision

    resp = client.delete("/api/devices/lamp1/settings/pending/brightness")

    assert resp.status_code == 200
    assert resp.json() == {"device_id": "lamp1", "key": "brightness", "removed": False, "pending": {}}
    assert engine._project_revision == before


async def test_removing_from_a_device_not_in_the_project_is_404(served):
    client, _engine = served

    resp = client.delete("/api/devices/nope/settings/pending/brightness")

    assert resp.status_code == 404
    assert resp.json()["detail"] == "Device 'nope' not found"


async def test_a_removal_whose_save_fails_leaves_the_value_queued(served, monkeypatch):
    client, engine = served
    await engine.devices.disconnect_all()
    client.post("/api/devices/lamp1/settings/pending", json={"settings": {"brightness": 70}})

    async def full_disk(*_args, **_kwargs):
        raise ProjectSaveError(OSError("No space left on device"))

    monkeypatch.setattr(project_changes, "save_project_async", full_disk)
    resp = client.delete("/api/devices/lamp1/settings/pending/brightness")

    assert resp.status_code == 500
    assert resp.json()["code"] == "not_applied"
    assert engine.devices.queued_settings("lamp1") == {"brightness": 70}
    assert _saved_queue(engine) == {"brightness": 70}
