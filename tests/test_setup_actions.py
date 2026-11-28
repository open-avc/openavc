"""Tests for the setup-action mechanism (provisioning wizards).

Exercises the generic platform machinery — SetupActionRunner, SetupActionContext,
and the BaseDriver run_setup_action / request_config_update / request_reconnect
contract — with an INVENTED provisionable device (Acme), never a real product.
The device starts offline ("remote access" disabled); its setup handler enables
remote, persists a config delta, and reconnects, exactly mirroring the shape a
real provisioning wizard takes.
"""

from __future__ import annotations

import asyncio
from typing import Any
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from openavc.core.device_manager import DeviceManager
from openavc.core.engine import Engine
from openavc.core.event_bus import EventBus
from openavc.core.project_loader import DeviceConfig, ProjectConfig, ProjectMeta
from openavc.core.setup_actions import (
    SetupActionContext,
    SetupActionInProgress,
    SetupActionRunner,
    SetupLease,
)
from openavc.core.state_store import StateStore
from openavc.core.ws_hub import MESSAGE_AUDIENCE, PROGRAMMER
from openavc.drivers.actions import resolve_device_actions
from openavc.drivers.base import BaseDriver

pytestmark = pytest.mark.usefixtures("_patch_save_project")


@pytest.fixture
def _patch_save_project():
    # apply_config_update persists the project; we don't need real file I/O here.
    with patch("openavc.core.project_loader.save_project") as m:
        yield m


# --- Invented provisionable driver -----------------------------------------


class _ProvisionDriver(BaseDriver):
    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_provision",
        "name": "Acme Provisionable Widget",
        "transport": "tcp",
        "state_variables": {},
        "commands": {},
        "actions": [
            {
                "id": "enable_remote",
                "kind": "setup",
                "label": "Enable Remote Access",
                "availability": "offline",
                "params": {"password": {"type": "password", "required": True}},
            }
        ],
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Offline until the setup action "enables remote access" on the device.
        self._remote_enabled = False

    async def connect(self) -> None:
        if not self._remote_enabled:
            self._stash = "connection refused (remote not enabled)"
            raise ConnectionError(self._stash)
        self._connected = True
        self.set_state("connected", True)

    async def disconnect(self) -> None:
        self._connected = False
        self.set_state("connected", False)

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None

    async def run_setup_action(self, action_id, params, progress) -> dict:
        await progress("Connecting over the out-of-band channel", 10)
        await progress("Enabling remote access", 50)
        # Flip the device into a connectable state, persist new settings,
        # then reconnect over them.
        self._remote_enabled = True
        await self.request_config_update({"port": 9999, "provisioned": "yes"})
        await progress("Reconnecting", 90)
        await self.request_reconnect()
        return {"enabled": True, "password_len": len(params.get("password", ""))}


class _FailDriver(_ProvisionDriver):
    async def run_setup_action(self, action_id, params, progress) -> dict:
        await progress("Connecting", 10)
        raise RuntimeError("the switch rejected the change")


class _SoftFailDriver(_ProvisionDriver):
    """Runs to completion and reports that the answer is no — the shape a
    Test Connection takes when the address answers but the credential is
    wrong. No exception, so no traceback; the message is the whole report.
    """

    async def run_setup_action(self, action_id, params, progress) -> dict:
        await progress("Connecting", 10)
        return {
            "success": False,
            "message": "Reached the address, but the password was refused.",
        }


class _QuietFailDriver(_ProvisionDriver):
    """success:false with nothing to say — the platform still has to call it
    a failure and put a sentence on screen.
    """

    async def run_setup_action(self, action_id, params, progress) -> dict:
        return {"success": False}


class _NoHandlerDriver(_ProvisionDriver):
    # Inherits the setup action declaration but not the handler.
    async def run_setup_action(self, action_id, params, progress) -> dict:
        return await BaseDriver.run_setup_action(self, action_id, params, progress)


# --- Fake engine ------------------------------------------------------------


class _FakeEngine:
    def __init__(self, dm: DeviceManager) -> None:
        self.devices = dm
        self.project_path = "unused.avc"
        self.project = ProjectConfig(
            project=ProjectMeta(id="t", name="Test"),
            devices=[
                DeviceConfig(
                    id="dev1", driver="acme_provision", name="Dev 1",
                    config={"host": "h", "port": 23},
                )
            ],
            connections={},
        )
        self._project_revision = 0
        self.events = EventBus()
        self.ws_messages: list[dict[str, Any]] = []
        # Who each message was for: None = every client, as Engine.broadcast_ws.

    async def persist_bookkeeping_change(self, mutate, *, on_error=None, runtime_write=None) -> int:
        # Mirror the door's contract: the change made to a copy of the
        # project current now, swapped in under a new revision, and only
        # then the runtime's own half. The real door is pinned by
        # tests/test_setup_action_saves.py.
        proposed = self.project.model_copy(deep=True)
        mutate(proposed)
        self.project = proposed
        self._project_revision += 1
        if runtime_write is not None:
            runtime_write()
        return self._project_revision

    def take_device_settings(self, device_id: str, delta: dict[str, Any]) -> None:
        # The live merge the engine makes; the push ports and the bring-up
        # round it asks for are pinned by tests/test_setup_action_saves.py.
        self.devices.merge_live_config(device_id, delta)

    async def broadcast_ws(self, message: dict[str, Any]) -> None:
        self.ws_messages.append(message)


def _make_env(driver_cls=_ProvisionDriver):
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    dm = DeviceManager(state, events)
    driver = driver_cls("dev1", {"host": "h", "port": 23}, state, events)
    driver.set_state("connected", False)
    dm._devices["dev1"] = driver
    dm._device_configs["dev1"] = {
        "id": "dev1", "driver": "acme_provision", "name": "Dev 1",
        "config": {"host": "h", "port": 23}, "enabled": True,
    }
    engine = _FakeEngine(dm)
    runner = SetupActionRunner(engine)
    return runner, engine, dm, driver


def _setup_action(driver) -> dict:
    return next(
        a for a in resolve_device_actions(driver.DRIVER_INFO) if a["kind"] == "setup"
    )


async def _drain(runner: SetupActionRunner) -> None:
    """Await all in-flight setup tasks."""
    tasks = list(runner._tasks)
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


# --- Happy path -------------------------------------------------------------


async def test_setup_action_streams_progress_updates_config_and_reconnects():
    runner, engine, dm, driver = _make_env()
    action = _setup_action(driver)

    started = await runner.start("dev1", action, {"password": "secret"})
    assert started["status"] == "started"
    run_id = started["run_id"]
    await _drain(runner)

    events = [m for m in engine.ws_messages if m["type"] == "action.progress"]
    assert events, "expected action.progress events"
    assert all(e["run_id"] == run_id for e in events)
    assert all(e["device_id"] == "dev1" and e["action_id"] == "enable_remote" for e in events)

    statuses = [e["status"] for e in events]
    assert "running" in statuses
    assert statuses[-1] == "done"

    done = events[-1]
    assert done["result"] == {"enabled": True, "password_len": 6}

    # The device came back online over the new settings.
    assert driver.get_state("connected") is True

    # Config delta persisted: connection field -> connections table,
    # non-connection field -> device protocol config, live driver updated.
    assert engine.project.connections["dev1"]["port"] == 9999
    dev = engine.project.devices[0]
    assert dev.config["provisioned"] == "yes"
    assert driver.config["port"] == 9999
    assert driver.config["provisioned"] == "yes"

    # The delta went through the change door — revision advanced, so
    # a stale IDE PUT 409s instead of silently reverting the wizard's write.
    assert engine._project_revision == 1

    # Auto-reconnect suppression was lifted at the end.
    assert "dev1" not in dm._intentional_disconnect


async def test_progress_goes_to_the_programmer_never_a_panel():
    # The run's result message is the Programmer's business; a panel shows
    # nothing of a setup action, so it is never sent one.
    runner, engine, _dm, driver = _make_env()
    await runner.start("dev1", _setup_action(driver), {"password": "secret"})
    await _drain(runner)
    assert any(msg["type"] == "action.progress" for msg in engine.ws_messages)
    assert MESSAGE_AUDIENCE["action.progress"] == {PROGRAMMER}


async def test_the_engine_door_hands_the_message_to_the_hub_as_is():
    hub = SimpleNamespace(broadcast=AsyncMock())
    await Engine.broadcast_ws(SimpleNamespace(ws=hub), {"type": "action.progress"})
    hub.broadcast.assert_awaited_once_with({"type": "action.progress"})


async def test_none_connection_field_in_delta_is_ignored():
    """A None-valued connection field in a delta is dropped before it touches
    anything: honoring it would remove the key from the persisted connections
    table while the live driver kept key=None — a skew the device reconcile
    reads as a config change, bouncing the device mid-action.
    """
    _runner, engine, _dm, driver = _make_env()
    ctx = SetupActionContext(engine, SetupLease("dev1", engine.devices.get_driver("dev1")))

    await ctx.apply_config_update({"port": None, "provisioned": "yes"})

    # The protocol field applied; the None connection field changed nothing.
    assert engine.project.devices[0].config["provisioned"] == "yes"
    assert engine.project.devices[0].config["port"] == 23
    assert "port" not in engine.project.connections.get("dev1", {})
    assert driver.config["port"] == 23
    assert driver.config["provisioned"] == "yes"
    assert engine._project_revision == 1


async def test_delta_of_only_none_connection_fields_is_a_no_op():
    _runner, engine, _dm, driver = _make_env()
    ctx = SetupActionContext(engine, SetupLease("dev1", engine.devices.get_driver("dev1")))

    await ctx.apply_config_update({"host": None, "port": None})

    assert engine._project_revision == 0
    assert driver.config == {"host": "h", "port": 23}


async def test_apply_config_update_bumps_revision_without_bounce(tmp_path):
    """Regression (data loss), real seam: a setup action's config delta must
    advance the project revision — the old path saved without bumping, so a
    stale IDE PUT silently reverted what the wizard just wrote. And it must
    NOT tear down the device mid-action: it is saved without a reconcile and
    the live config is merged once the file holds it, so the running
    handler's ``self`` stays valid.
    """
    from openavc.drivers.registry import register_driver, unregister_driver
    from openavc.core.engine import Engine

    register_driver(_ProvisionDriver)
    engine = Engine(str(tmp_path / "p.avc"))
    try:
        engine.project = ProjectConfig(
            project=ProjectMeta(id="t", name="Test"),
            devices=[
                DeviceConfig(
                    id="dev1", driver="acme_provision", name="Dev 1", config={},
                )
            ],
            connections={"dev1": {"host": "h", "port": 23}},
        )
        await engine.devices.add_device(
            engine.resolved_device_config(engine.project.devices[0])
        )
        driver_before = engine.devices.get_driver("dev1")
        assert driver_before is not None
        revision_before = engine._project_revision

        ctx = SetupActionContext(engine, SetupLease("dev1", engine.devices.get_driver("dev1")))
        await ctx.apply_config_update({"port": 9999, "provisioned": "yes"})

        assert engine._project_revision > revision_before
        # Same driver instance — the save did not bounce the device.
        assert engine.devices.get_driver("dev1") is driver_before
        assert engine.project.connections["dev1"]["port"] == 9999
        assert engine.project.devices[0].config["provisioned"] == "yes"
        assert driver_before.config["port"] == 9999
    finally:
        await engine.devices._cancel_reconnect("dev1")
        await engine.devices.disconnect_all()
        unregister_driver("acme_provision")


class _QueuedSettingDriver(_ProvisionDriver):
    """Declares one device setting and keeps what it is sent."""

    DRIVER_INFO: dict[str, Any] = {
        **_ProvisionDriver.DRIVER_INFO,
        "device_settings": {
            "label_text": {"type": "string", "label": "Label", "setup": False},
        },
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.settings_written: list[tuple[str, Any]] = []

    async def set_device_setting(self, key: str, value: Any) -> Any:
        self.settings_written.append((key, value))
        return True


async def test_a_setup_runs_reconnect_sends_the_settings_queued_while_it_was_down():
    """A setting changed while the device was offline goes out when the
    wizard brings the device up, as at a Reconnect or a resume, rather than
    waiting for some later connect nobody asks for."""
    runner, _engine, dm, driver = _make_env(_QueuedSettingDriver)
    await dm.store_pending_settings("dev1", {"label_text": "Lobby"})

    await runner.start("dev1", _setup_action(driver), {"password": "secret"})
    await _drain(runner)

    assert driver.get_state("connected") is True
    assert driver.settings_written == [("label_text", "Lobby")]
    assert "label_text" not in dm.get_device_config("dev1").get("pending_settings", {})


async def test_a_setup_runs_failed_reconnect_keeps_the_queue_for_the_next_connect():
    runner, _engine, dm, driver = _make_env(_QueuedSettingDriver)
    await dm.store_pending_settings("dev1", {"label_text": "Lobby"})
    await dm.begin_setup("dev1", driver)
    try:
        with pytest.raises(ConnectionError):
            await dm.reconnect_in_place("dev1", driver)
    finally:
        await dm.end_setup("dev1", driver)
        await dm._cancel_reconnect("dev1")

    assert driver.settings_written == []
    assert dm.get_device_config("dev1")["pending_settings"] == {"label_text": "Lobby"}


# --- Error path -------------------------------------------------------------


async def test_setup_action_error_emits_error_event():
    runner, engine, dm, driver = _make_env(driver_cls=_FailDriver)
    action = _setup_action(driver)

    await runner.start("dev1", action, {"password": "x"})
    await _drain(runner)

    events = [m for m in engine.ws_messages if m["type"] == "action.progress"]
    assert events[-1]["status"] == "error"
    assert "rejected" in events[-1]["error"]
    assert driver.get_state("connected") is False
    assert "dev1" not in dm._intentional_disconnect

    # end_setup resumed auto-reconnect for the still-offline device; cancel it
    # so the loop doesn't dangle past the test.
    await dm._cancel_reconnect("dev1")


async def test_a_setting_the_running_system_cannot_take_is_said_as_every_door_says_it():
    """The handler saved a setting and the project change was not applied:
    the Programmer is told in the words every door that changes the project
    uses, never the exception's own text."""
    import errno

    from openavc.core.project_loader import ProjectSaveError

    runner, engine, dm, driver = _make_env()

    async def persist_bookkeeping_change(mutate, **kwargs):
        raise ProjectSaveError(OSError(errno.ENOSPC, "No space left on device", "/srv/acme/project.avc"))

    engine.persist_bookkeeping_change = persist_bookkeeping_change
    await runner.start("dev1", _setup_action(driver), {"password": "x"})
    await _drain(runner)

    said = (
        "Not applied: the project file could not be written. The disk is full. "
        "Free up disk space and try again. The previous project is still running."
    )
    last = [m for m in engine.ws_messages if m["type"] == "action.progress"][-1]
    assert (last["status"], last["step"], last["error"]) == ("error", said, said)
    await dm._cancel_reconnect("dev1")


async def test_setup_action_success_false_terminates_as_error():
    # A handler that returns success:false FAILED. `status` is the outcome
    # every client branches on, so it has to say so — a run that reported a
    # refused password must never reach the wizard as a green check.
    runner, engine, dm, driver = _make_env(driver_cls=_SoftFailDriver)
    action = _setup_action(driver)

    await runner.start("dev1", action, {"password": "wrong"})
    await _drain(runner)

    last = [m for m in engine.ws_messages if m["type"] == "action.progress"][-1]
    assert last["status"] == "error"
    assert last["error"] == "Reached the address, but the password was refused."
    # The step line carries it too, so the log reads as the failure it is.
    assert last["step"] == "Reached the address, but the password was refused."
    # The handler's own result still rides along for anything that wants it.
    assert last["result"] == {
        "success": False,
        "message": "Reached the address, but the password was refused.",
    }
    await dm._cancel_reconnect("dev1")


async def test_setup_action_success_false_without_a_message_still_says_something():
    runner, engine, dm, driver = _make_env(driver_cls=_QuietFailDriver)
    action = _setup_action(driver)

    await runner.start("dev1", action, {"password": "x"})
    await _drain(runner)

    last = [m for m in engine.ws_messages if m["type"] == "action.progress"][-1]
    assert last["status"] == "error"
    assert last["error"] == "Setup action reported failure"
    await dm._cancel_reconnect("dev1")


async def test_setup_action_success_true_still_completes_with_its_result():
    # The other half of the branch: a truthy success is untouched, result and
    # all, so the wizard has a message to show.
    runner, engine, dm, driver = _make_env()
    action = _setup_action(driver)

    async def ok_handler(action_id, params, progress):
        return {"success": True, "message": "Found 5 endpoints."}

    driver.run_setup_action = ok_handler  # type: ignore[assignment]
    await runner.start("dev1", action, {"password": "x"})
    await _drain(runner)

    last = [m for m in engine.ws_messages if m["type"] == "action.progress"][-1]
    assert last["status"] == "done"
    assert last["result"] == {"success": True, "message": "Found 5 endpoints."}
    await dm._cancel_reconnect("dev1")


async def test_setup_action_unimplemented_handler_reports_error():
    runner, engine, dm, driver = _make_env(driver_cls=_NoHandlerDriver)
    action = _setup_action(driver)

    await runner.start("dev1", action, {"password": "x"})
    await _drain(runner)

    last = [m for m in engine.ws_messages if m["type"] == "action.progress"][-1]
    assert last["status"] == "error"
    assert last["error"] == "not_implemented"
    await dm._cancel_reconnect("dev1")


# --- Concurrency + guards ---------------------------------------------------


async def test_second_setup_action_while_running_is_rejected():
    runner, engine, dm, driver = _make_env()
    gate = asyncio.Event()

    async def slow_handler(action_id, params, progress):
        await progress("waiting", 10)
        await gate.wait()
        return {"ok": True}

    driver.run_setup_action = slow_handler  # type: ignore[assignment]
    action = _setup_action(driver)

    await runner.start("dev1", action, {})
    await asyncio.sleep(0)  # let the task reach the gate
    assert runner.is_running("dev1")

    with pytest.raises(SetupActionInProgress):
        await runner.start("dev1", action, {})

    gate.set()
    await _drain(runner)
    assert not runner.is_running("dev1")


async def test_start_unknown_device_raises_value_error():
    runner, engine, dm, driver = _make_env()
    action = _setup_action(driver)
    with pytest.raises(ValueError):
        await runner.start("ghost", action, {})


# --- BaseDriver contract guards ---------------------------------------------


async def test_request_helpers_raise_outside_a_setup_run():
    _runner, _engine, _dm, driver = _make_env()
    with pytest.raises(RuntimeError):
        await driver.request_config_update({"port": 1})
    with pytest.raises(RuntimeError):
        await driver.request_reconnect()


async def test_default_run_setup_action_raises_not_implemented():
    _runner, _engine, _dm, driver = _make_env(driver_cls=_NoHandlerDriver)

    async def _noop(step, pct=None):
        return None

    with pytest.raises(NotImplementedError):
        await BaseDriver.run_setup_action(driver, "enable_remote", {}, _noop)


# --- DeviceManager begin/end_setup ------------------------------------------


async def test_begin_setup_suppresses_and_end_setup_resumes_reconnect():
    _runner, _engine, dm, driver = _make_env()

    await dm.begin_setup("dev1", driver)
    assert "dev1" in dm._intentional_disconnect

    # Device still offline -> end_setup resumes the auto-reconnect loop.
    await dm.end_setup("dev1", driver)
    assert "dev1" not in dm._intentional_disconnect
    assert "dev1" in dm._reconnect_tasks
    await dm._cancel_reconnect("dev1")
