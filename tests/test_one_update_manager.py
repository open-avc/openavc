"""One update manager per server.

The engine builds it once, at its start, and when that build failed the
supervisor tries it again until it works (core/runtime_services.py,
``UPDATES_RETRY``); a manager built before its automatic checks failed to
start is kept, and only the checks are tried again. The IDE's Updates page
and the cloud both reach that one manager: the Updates routes never build
one of their own, and the cloud agent is handed it through its door, which
also gives it the update policy the cloud last sent.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

import openavc
from openavc.cloud.agent import CloudAgent
from openavc.cloud.command_handler import CommandHandler
from openavc.core import runtime_services
from openavc.core.event_bus import EventBus
from openavc.core.runtime_services import OFF, UPDATES_DID_NOT_START
from openavc.core.state_store import StateStore
from openavc.core.supervision import RUNNING, Schedule
from tests.test_service_records import _did_not_start, _engine, _record, _until

QUICK_RETRY = Schedule(first=0.01)


class _Manager:
    """Stands in for UpdateManager: tells its record its checks run, and
    records the update policies it is given."""

    def __init__(self, state_store=None, *, tell=None):
        self.tell = tell
        self.policies: list[dict] = []
        self.checks_started = 0

    async def start_auto_check(self) -> None:
        self.checks_started += 1
        self.tell(RUNNING, "")

    async def stop_auto_check(self) -> None:
        return None

    async def apply_update_policy(self, policy: dict) -> None:
        self.policies.append(policy)

    def back_up_between_project_changes(self, read_project_files) -> None:
        self.read_project_files = read_project_files


class _PanelSoftware:
    def __init__(self, state, update_manager, **_kwargs):
        self.update_manager = update_manager

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def check(self) -> str:
        return ""


class _Agent:
    """A running cloud agent: what the engine hands it."""

    def __init__(self):
        self.update_managers: list = []
        self.panel_software: list = []

    async def hand_update_manager(self, manager) -> None:
        self.update_managers.append(manager)

    def hand_panel_software(self, panel_software) -> None:
        self.panel_software.append(panel_software)


@pytest.fixture
def builds(monkeypatch):
    """``builds(fail_builds=0, fail_checks=0)``: the update manager's build
    and its checks' start each fail that many times first. Answers the list
    of managers built."""
    from openavc.updater import manager as manager_module

    monkeypatch.setattr(runtime_services, "UPDATES_RETRY", QUICK_RETRY)
    monkeypatch.setattr("openavc.updater.panel_software.PanelSoftwareUpdates", _PanelSoftware)

    def install(fail_builds: int = 0, fail_checks: int = 0) -> list[_Manager]:
        built: list[_Manager] = []
        failures = {"builds": fail_builds, "checks": fail_checks}

        class Flaky(_Manager):
            def __init__(self, *args, **kwargs):
                if failures["builds"]:
                    failures["builds"] -= 1
                    raise RuntimeError("acme data folder could not be read")
                super().__init__(*args, **kwargs)
                built.append(self)

            async def start_auto_check(self) -> None:
                if failures["checks"]:
                    failures["checks"] -= 1
                    raise RuntimeError("acme checks could not start")
                await super().start_auto_check()

        monkeypatch.setattr(manager_module, "UpdateManager", Flaky)
        return built

    return install


async def test_a_build_that_failed_is_tried_again_and_handed_on(tmp_path, builds):
    built = builds(fail_builds=2)
    eng = _engine(tmp_path)
    eng.cloud_agent = agent = _Agent()
    try:
        assert await eng._start_update_manager() is False
        assert eng.update_manager is None
        assert _record(eng.state, "update_checks") == _did_not_start("update_checks")
        # Panel software updates download through the manager: off until it is built.
        assert await eng._start_panel_software() is True
        assert eng.panel_software is None

        await _until(lambda: eng.panel_software is not None)
        assert built == [eng.update_manager]
        assert agent.update_managers == [eng.update_manager]
        assert agent.panel_software == [eng.panel_software]
        assert eng.panel_software.update_manager is eng.update_manager
        assert _record(eng.state, "update_checks") == {"state": RUNNING, "reason": ""}
    finally:
        await eng._stop_update_manager()
        await eng._stop_panel_software()


async def test_a_manager_whose_checks_did_not_start_is_kept_not_built_again(tmp_path, builds):
    built = builds(fail_checks=1)
    eng = _engine(tmp_path)
    eng.cloud_agent = agent = _Agent()
    try:
        assert await eng._start_update_manager() is False
        first = eng.update_manager
        assert built == [first]
        # Built, so it is handed on at once: manual and cloud updates work.
        assert agent.update_managers == [first]
        assert _record(eng.state, "update_checks") == _did_not_start("update_checks")

        await _until(lambda: first.checks_started == 1)
        assert eng.update_manager is first
        assert built == [first]
        assert agent.update_managers == [first]
        assert _record(eng.state, "update_checks") == {"state": RUNNING, "reason": ""}
    finally:
        await eng._stop_update_manager()


async def test_a_stop_ends_a_retry_still_waiting(tmp_path, builds):
    builds(fail_builds=1000)
    eng = _engine(tmp_path)
    assert await eng._start_update_manager() is False
    retry = eng._updates_retry
    assert retry is not None and not retry.done()
    await eng._stop_update_manager()
    assert retry.done()
    assert eng._updates_retry is None
    assert _record(eng.state, "update_checks") == {"state": OFF, "reason": ""}


async def test_the_updates_page_never_builds_a_manager_of_its_own(monkeypatch):
    from openavc.api.routes import updates

    engine = MagicMock(update_manager=None)
    monkeypatch.setattr(updates, "_get_engine", lambda: engine)
    built = []
    monkeypatch.setattr(
        "openavc.updater.manager.UpdateManager", lambda *a, **k: built.append(a) or MagicMock(),
    )
    routes = (
        updates.check_for_updates, updates.apply_update, updates.rollback_update,
        updates.get_update_status, updates.get_update_history,
    )
    for route in routes:
        with pytest.raises(HTTPException) as refused:
            await route()
        assert refused.value.status_code == 503
        assert refused.value.detail == UPDATES_DID_NOT_START
    assert built == []
    assert engine.update_manager is None


def _cloud_agent() -> tuple[CloudAgent, CommandHandler]:
    agent = CloudAgent(StateStore(), EventBus(), MagicMock(), {
        "endpoint": "wss://cloud.example.com/agent/v1", "system_id": "s1",
    })
    handler = CommandHandler(agent, MagicMock(), EventBus())
    agent.set_command_handler(handler)
    return agent, handler


AUTO = {
    "policy": "auto", "maintenance_window_start": "02:00",
    "maintenance_window_end": "04:00", "maintenance_window_tz": "UTC",
}


async def test_a_manager_handed_after_the_session_began_takes_its_update_policy():
    """The agent starts before the update manager is built, so a session
    can begin with no manager to apply its policy to."""
    agent, handler = _cloud_agent()
    await agent._sync_update_policy({"update_policy": AUTO})
    manager = _Manager()
    await agent.hand_update_manager(manager)
    assert handler.update_manager is manager
    assert manager.policies == [AUTO]


async def test_a_policy_changed_mid_session_before_the_manager_is_the_one_applied():
    agent, _handler = _cloud_agent()
    await agent._sync_update_policy({"update_policy": AUTO})
    await agent._handle_config_update({"payload": {"update_policy": {"policy": "manual"}}})
    manager = _Manager()
    await agent.hand_update_manager(manager)
    assert manager.policies == [{"policy": "manual"}]


async def test_a_manager_handed_before_any_session_is_given_no_policy():
    agent, handler = _cloud_agent()
    manager = _Manager()
    await agent.hand_update_manager(manager)
    assert handler.update_manager is manager
    assert manager.policies == []


def test_the_panel_software_is_handed_through_the_agents_door():
    agent, handler = _cloud_agent()
    panel = object()
    agent.hand_panel_software(panel)
    assert handler.panel_software is panel


def test_only_the_command_handler_names_its_updater_fields():
    """Every other module asks its public properties and setters."""
    root = Path(openavc.__file__).parent
    private = re.compile(r"\._(update_manager|panel_software)\b")
    named = sorted(
        str(path.relative_to(root)) for path in root.rglob("*.py")
        if "node_modules" not in path.parts
        and path.name != "command_handler.py"
        and private.search(path.read_text(encoding="utf-8"))
    )
    assert named == []


async def test_an_engine_whose_build_failed_answers_the_cloud_once_it_works(tmp_path, builds):
    """Through a real agent and command handler: the cloud's update is
    refused while the build is failing, and reaches the manager once a
    retry built it."""
    builds(fail_builds=1)
    eng = _engine(tmp_path)
    agent, handler = _cloud_agent()
    eng.cloud_agent = agent
    try:
        assert await eng._start_update_manager() is False
        assert handler.update_manager is None
        await _until(lambda: handler.update_manager is not None)
        assert handler.update_manager is eng.update_manager
    finally:
        eng.cloud_agent = None
        await eng._stop_update_manager()
        await asyncio.sleep(0)
