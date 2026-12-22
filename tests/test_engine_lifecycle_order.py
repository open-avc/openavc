"""What a start and a stop do, and in what order, pinned on a real engine.

The order is the contract: macros load before triggers, devices and
variables before scripts, the listeners that bridge events to the
WebSocket after everything that can raise them, ``system.started`` before
the triggers start (so startup triggers fire), and on the way down
everything that can fire a macro stops before macros are cancelled, which
happens before the devices they command disconnect.

Also pinned: how a failing part of the start is named, what the start keeps
of a whole stage it went on past and how it names the stage that stopped
it (core/start_stages.py), how the update manager is handed to a cloud agent, and that a stop waits for a
bookkeeping save that is still running.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from openavc.core.engine import Engine
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import register_driver, unregister_driver

ENGINE_LOG = "openavc.core.engine"


class _AcmeWidget(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_widget_lifecycle",
        "name": "Acme Widget",
        "manufacturer": "Acme",
        "category": "utility",
        "transport": "tcp",
        "config_schema": {"host": {"type": "string", "label": "Host"}},
        "state_variables": {},
        "commands": {},
    }

    async def connect(self) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    async def send_command(self, command, params=None):
        return None


@pytest.fixture
def acme_driver():
    register_driver(_AcmeWidget)
    yield
    unregister_driver("acme_widget_lifecycle")


def _project(tmp_path, *, devices=(), plugins=None, scripts=(), variables=None, macros=None) -> str:
    project = {
        "version": "0.16.0",
        "project": {"id": "p", "name": "Lifecycle"},
        "variables": variables or [{"id": "v", "type": "string", "default": ""}],
        "macros": macros or [{"id": "m", "name": "M", "steps": []}],
        "devices": [
            {"id": d, "driver": "acme_widget_lifecycle", "name": d, "config": {"host": "10.0.0.1"}}
            for d in devices
        ],
        "device_groups": [],
        "connections": {},
        "scripts": list(scripts),
        "plugins": plugins or {},
        "ui": {"settings": {}, "pages": [
            {"id": "main", "name": "Main", "grid": {"columns": 12, "rows": 8}, "elements": []},
        ]},
        "isc": {"enabled": False, "shared_state": [], "peers": [], "auth_key": ""},
    }
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(project), encoding="utf-8")
    return str(path)


def _spy(order, obj, name, label, *, replace=None):
    """Record ``label`` when ``obj.name`` is called, then run it (or ``replace``)."""
    real = replace if replace is not None else getattr(obj, name)
    if asyncio.iscoroutinefunction(real):
        async def wrapper(*a, **k):
            order.append(label)
            return await real(*a, **k)
    else:
        def wrapper(*a, **k):
            order.append(label)
            return real(*a, **k)
    setattr(obj, name, wrapper)


async def _nothing(*_a, **_k):
    return None


def _quiet_services(eng, order):
    """Network services recorded but never started: no advertiser, no cloud."""
    _spy(order, eng, "_start_isc", "isc")
    _spy(order, eng, "_start_mdns_advertiser", "mdns", replace=_nothing)
    _spy(order, eng, "_start_cloud_agent", "cloud", replace=_nothing)


@pytest.fixture
def no_update_checks(monkeypatch):
    from openavc.updater.manager import UpdateManager
    monkeypatch.setattr(UpdateManager, "start_auto_check", _nothing)
    monkeypatch.setattr(UpdateManager, "stop_auto_check", _nothing)


@pytest.mark.asyncio
async def test_start_runs_its_stages_in_order(tmp_path, monkeypatch, acme_driver, no_update_checks):
    from openavc.core.script_engine import ScriptEngine
    from openavc.core.state_persister import StatePersister

    eng = Engine(_project(tmp_path, devices=["d1"]))
    order: list[str] = []
    _spy(order, eng.help, "declare_keys", "system keys")
    _spy(order, eng, "_load_project_safe", "load project")
    _spy(order, eng, "_bind_variable_sources", "bind variables")
    _spy(order, eng, "_register_variable_validation", "validate variables")
    _spy(order, eng.macros, "load_macros", "macros")
    _spy(order, eng.macros, "load_groups", "groups")
    _spy(order, eng.devices, "add_device", "add device")
    _spy(order, eng, "_record_push_ports", "push ports")
    _spy(order, eng.plugin_loader, "scan_plugins", "scan plugins")
    _spy(order, eng, "_move_logins_at_start", "plugin logins")
    _spy(order, eng.triggers, "load_triggers", "load triggers")
    _spy(order, eng.learned_config, "start", "learned config")
    _quiet_services(eng, order)
    _spy(order, eng.file_staging, "start", "file staging")
    _spy(order, eng.triggers, "start", "triggers start")
    _spy(order, eng, "_start_panel_software", "panel software")
    real_emit = eng.events.emit

    async def emit(event, *a, **k):
        if event == "system.started":
            order.append("system.started")
        return await real_emit(event, *a, **k)

    eng.events.emit = emit
    real_load_scripts = ScriptEngine.load_scripts
    real_persister_start = StatePersister.start

    def load_scripts(self, *a, **k):
        order.append("scripts")
        return real_load_scripts(self, *a, **k)

    def persister_start(self, *a, **k):
        order.append("persister")
        return real_persister_start(self, *a, **k)

    monkeypatch.setattr(ScriptEngine, "load_scripts", load_scripts)
    monkeypatch.setattr(StatePersister, "start", persister_start)
    try:
        await eng.start()
        assert order == [
            "system keys", "load project", "persister", "bind variables",
            "validate variables", "macros", "groups", "add device", "push ports",
            "scan plugins", "plugin logins", "scripts", "load triggers",
            "learned config", "isc", "mdns", "cloud", "file staging",
            "system.started", "triggers start", "panel software",
        ]
        assert eng.state.get("system.started") is True
        assert eng.state.get("system.project_name") == "Lifecycle"
        from openavc.core import project_recovery, time_zone
        assert eng.state.get(project_recovery.KEY_STATE) == project_recovery.NONE
        assert eng.state.get("system.time_zone") == time_zone.current_name()
        assert {k: eng.state.get(f"system.{k}") for k in (
            "update_available", "update_channel", "update_status", "update_progress", "update_error",
        )} == {"update_available": "", "update_channel": "stable", "update_status": "idle",
               "update_progress": 0, "update_error": ""}
        assert eng.state.get("system.version") and eng.state.get("system.deployment_type")
        assert eng._running is True
        # The listeners that carry engine events to the WebSocket.
        assert len(eng._event_sub_ids) >= 17
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_start_publishes_a_recovery_left_on_record(tmp_path, no_update_checks):
    from openavc.core import project_recovery

    eng = Engine(_project(tmp_path))
    project_recovery.record(
        tmp_path, outcome=project_recovery.RESET, reason=project_recovery.UNREADABLE,
    )
    _quiet_services(eng, [])
    try:
        await eng.start()
        assert eng.state.get(project_recovery.KEY_STATE) == project_recovery.RESET
        assert eng.state.get(project_recovery.KEY_REASON) == project_recovery.UNREADABLE
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_start_names_each_part_that_failed_and_keeps_the_whole_stages(
        tmp_path, monkeypatch, caplog, acme_driver, no_update_checks):
    from openavc.core.script_engine import ScriptEngine
    from openavc.core.start_stages import StartRun

    eng = Engine(_project(tmp_path, devices=["good", "bad"]))
    order: list[str] = []
    _quiet_services(eng, order)
    real_add = eng.devices.add_device

    async def add_device(config, **kwargs):
        if config["id"] == "bad":
            raise RuntimeError("no such port")
        return await real_add(config, **kwargs)

    def scan_plugins():
        raise RuntimeError("plugin folder unreadable")

    def load_scripts(self, *_a, **_k):
        raise RuntimeError("script folder unreadable")

    def load_builtin_drivers():
        raise RuntimeError("driver folder unreadable")

    eng.devices.add_device = add_device
    eng.plugin_loader.scan_plugins = scan_plugins
    monkeypatch.setattr(ScriptEngine, "load_scripts", load_scripts)
    monkeypatch.setattr(
        "openavc.drivers.driver_loader.load_builtin_drivers", load_builtin_drivers,
    )
    run = StartRun()
    try:
        with caplog.at_level(logging.INFO, logger=ENGINE_LOG):
            await eng.start(run)
            # Named by whoever made the run, once its own stages after the
            # engine's have run (openavc.main's start).
            run.report()
        # A device says so on its own card; a whole stage the start went on
        # past is kept for the run-state record, in words, by its stage.
        assert eng.state.get("system.startup_errors") is None
        assert [p.stage for p in run.problems] == ["drivers", "plugins", "scripts"]
        details = " ".join(p.detail for p in run.problems)
        assert "unreadable" not in details
        assert details.count("Check the server log for the reason.") == 3
        engine_lines = [
            (r.levelno, r.getMessage()) for r in caplog.records if r.name == ENGINE_LOG
        ]
        assert (logging.ERROR, "Failed to add device 'bad': no such port") in engine_lines
        assert (logging.ERROR, "Loading the driver library failed") in engine_lines
        assert (logging.ERROR, "Starting the plugins failed") in engine_lines
        assert (logging.ERROR, "Loading the scripts failed") in engine_lines
        assert (
            logging.WARNING,
            "Engine started with 4 error(s): Drivers: driver folder unreadable; "
            "Device 'bad': no such port; "
            "Plugins: plugin folder unreadable; Scripts: script folder unreadable",
        ) in engine_lines
        # A failed part does not stop the rest of the start.
        assert eng.state.get("system.started") is True
        assert "good" in {d["id"] for d in eng.devices.list_devices()}
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_a_stage_that_stops_the_start_is_named_by_its_stage(
        tmp_path, acme_driver, no_update_checks):
    from openavc.core.start_stages import StartRun

    eng = Engine(_project(tmp_path, devices=["good"]))
    _quiet_services(eng, [])

    def load_triggers():
        raise RuntimeError("trigger table unreadable")

    eng._load_triggers = load_triggers
    run = StartRun()
    try:
        with pytest.raises(RuntimeError) as raised:
            await eng.start(run)
        assert run.stopped_by(raised.value) == (
            "Loading the triggers failed: trigger table unreadable"
        )
        assert run.problems == []
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_start_starts_the_project_plugins_with_their_entries(tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path, plugins={"acme_thing": {"enabled": True, "config": {"a": 1}}}))
    _quiet_services(eng, [])
    seen = []

    async def start_plugins(plugins):
        seen.append(plugins)

    eng.plugin_loader.start_plugins = start_plugins
    try:
        await eng.start()
        assert seen == [{"acme_thing": {"enabled": True, "config": {"a": 1}}}]
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_start_without_project_plugins_starts_none(tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    seen = []

    async def start_plugins(plugins):
        seen.append(plugins)

    eng.plugin_loader.start_plugins = start_plugins
    try:
        await eng.start()
        assert seen == []
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_start_hands_the_update_manager_to_the_cloud_agent(tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    handed = []

    async def hand_update_manager(manager):
        handed.append(manager)

    async def start_cloud():
        eng.cloud_agent = SimpleNamespace(
            hand_update_manager=hand_update_manager, hand_panel_software=lambda _p: None,
            stop=_nothing, _connected=False,
        )

    eng._start_cloud_agent = start_cloud
    try:
        await eng.start()
        assert eng.update_manager is not None
        assert handed == [eng.update_manager]
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_update_checks_that_cannot_start_keep_their_manager_and_try_again(
    tmp_path, monkeypatch, caplog,
):
    from openavc.updater.manager import UpdateManager

    async def boom(self):
        raise RuntimeError("no network")

    monkeypatch.setattr(UpdateManager, "start_auto_check", boom)
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    try:
        with caplog.at_level(logging.ERROR, logger=ENGINE_LOG):
            await eng.start()
        assert eng.update_manager is not None
        assert eng._updates_retry is not None and not eng._updates_retry.done()
        assert "Update manager failed to start — will try again" in [
            r.getMessage() for r in caplog.records if r.name == ENGINE_LOG
        ]
        assert eng.state.get("system.started") is True
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_stop_tears_down_in_order(tmp_path, acme_driver, no_update_checks):
    eng = Engine(_project(tmp_path, devices=["d1"]))
    _quiet_services(eng, [])
    await eng.start()
    order: list[str] = []

    def fake(label):
        async def stop():
            order.append(label)
        return SimpleNamespace(stop=stop, stop_auto_check=stop, _connected=False, _peers={})

    eng.update_manager = fake("update manager")
    eng.cloud_agent = fake("cloud")
    eng.mdns_advertiser = fake("mdns")
    eng.isc = fake("isc")
    _spy(order, eng, "_stop_panel_software", "panel software")
    _spy(order, eng.learned_config, "stop", "learned config")
    _spy(order, eng, "_flush_persister", "persister flush")
    _spy(order, eng.persister, "stop", "persister")
    _spy(order, eng.triggers, "stop", "triggers")
    _spy(order, eng.scripts, "unload_all", "scripts")
    _spy(order, eng.plugin_loader, "stop_all", "plugins")
    _spy(order, eng.ws, "stop_state_flush", "state flush")
    _spy(order, eng.macros, "cancel_all", "macros")
    _spy(order, eng.command_runs, "stop", "command runs")
    _spy(order, eng.file_staging, "stop", "file staging")
    _spy(order, eng.devices, "disconnect_all", "devices")
    _spy(order, eng.simulation, "shutdown", "simulation")
    _spy(order, eng.state, "flush_pending_events", "pending events")
    real_emit = eng.events.emit

    async def emit(event, *a, **k):
        if event == "system.stopping":
            order.append("system.stopping")
        return await real_emit(event, *a, **k)

    eng.events.emit = emit
    subscribed = len(eng._event_sub_ids) + len(eng._state_sub_ids)
    await eng.stop()
    assert subscribed > 0
    assert eng._event_sub_ids == [] and eng._state_sub_ids == []
    assert order == [
        "update manager", "panel software", "learned config", "persister flush",
        "system.stopping", "triggers", "cloud", "mdns", "isc", "scripts",
        "plugins", "state flush", "pending events", "macros", "persister",
        "command runs", "file staging", "devices", "simulation", "pending events",
    ]
    assert eng.cloud_agent is None and eng.mdns_advertiser is None and eng.isc is None
    assert eng.state.get("system.started") is False
    assert eng._running is False


@pytest.mark.asyncio
async def test_stop_ends_the_background_tasks(tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    await eng.start()

    async def forever():
        await asyncio.Event().wait()

    eng._os_programs_task = asyncio.create_task(forever())
    backup, sweep, programs = (
        eng._periodic_backup_task, eng._panel_sweep_task, eng._os_programs_task,
    )
    await asyncio.sleep(0)
    await eng.stop()
    # The backup loop ends itself on the cancel; the other two end cancelled.
    assert backup.done() and not backup.cancelled()
    assert sweep.cancelled() and programs.cancelled()
    # The sweep and the programs slots are emptied; the backup slot keeps its task.
    assert eng._panel_sweep_task is None
    assert eng._os_programs_task is None
    assert eng._periodic_backup_task is backup


@pytest.mark.asyncio
async def test_stop_waits_for_a_bookkeeping_save_before_tearing_down(tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    await eng.start()
    order: list[str] = []

    async def save():
        await asyncio.sleep(0.01)
        order.append("bookkeeping saved")

    eng._bookkeeping_task = asyncio.create_task(save())
    _spy(order, eng.triggers, "stop", "triggers")
    await eng.stop()
    assert order == ["bookkeeping saved", "triggers"]


@pytest.mark.asyncio
async def test_a_bookkeeping_save_that_does_not_finish_is_reported(
        tmp_path, monkeypatch, caplog, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    await eng.start()

    async def never():
        await asyncio.Event().wait()

    task = asyncio.create_task(never())
    eng._bookkeeping_task = task
    real_wait_for = asyncio.wait_for

    async def wait_for(aw, timeout):
        if aw is task:
            raise asyncio.TimeoutError()
        return await real_wait_for(aw, timeout)

    monkeypatch.setattr(asyncio, "wait_for", wait_for)
    with caplog.at_level(logging.WARNING, logger=ENGINE_LOG):
        await eng.stop()
    lines = [r.getMessage() for r in caplog.records if r.name == ENGINE_LOG]
    assert "Bookkeeping persist did not finish before shutdown" in lines
    assert "Bookkeeping persist did not finish after shutdown" in lines
    assert eng.state.get("system.started") is False
    task.cancel()


# ── before the project loads ──

_HOST_STEPS = (
    ("openavc.core.panel_devices", "settle_access_default", "panel access"),
    ("openavc.listen", "current", "who can connect"),
    ("openavc.listen", "save_settled", "save who can connect"),
    ("openavc.system_config.SystemConfig", "ensure_file", "system.json"),
    ("openavc.api.auth", "apply_reset_request", "login reset"),
    ("openavc.system_config.SystemConfig", "migrate_admin_password", "hash password"),
    ("openavc.system_config.SystemConfig", "migrate_api_key", "hash api key"),
    ("openavc.api.auth", "warn_if_api_key_is_sole_credential", "api key warning"),
    ("openavc.system_config", "migrate_legacy_repos", "legacy repos"),
    ("openavc.system_config", "migrate_legacy_project_dir", "legacy project dir"),
    ("openavc.drivers.driver_loader", "load_builtin_drivers", "drivers"),
)


def _record_host_steps(monkeypatch, order, *, failing=None, calls=None):
    import importlib

    for where, name, label in _HOST_STEPS:
        module_name, _, cls = where.partition(".SystemConfig")
        target = importlib.import_module(module_name)
        if cls or where.endswith("SystemConfig"):
            target = target.SystemConfig
        real = getattr(target, name)

        def make(real, label, is_method):
            def step(*args, **kwargs):
                order.append(label)
                if calls is not None:
                    calls[label] = args[1:] if is_method else args
                if label == failing:
                    raise RuntimeError(f"{label} broke")
                return real(*args, **kwargs)
            return step

        monkeypatch.setattr(target, name, make(real, label, target.__name__ == "SystemConfig"))


@pytest.mark.asyncio
async def test_the_host_is_settled_in_order_before_the_project_loads(tmp_path, monkeypatch, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    order, calls = [], {}
    _record_host_steps(monkeypatch, order, calls=calls)
    _spy(order, eng, "_load_project_safe", "load project")
    try:
        await eng.start()
        assert order == [label for _, _, label in _HOST_STEPS] + ["load project"]
        assert calls["panel access"][1] == tmp_path / ".instance_id"
    finally:
        await eng.stop()


@pytest.mark.parametrize("failing,line", [
    ("panel access", "Could not settle the Panel access default"),
    ("who can connect", "Could not settle who can connect"),
    ("save who can connect", "Could not save who can connect"),
    ("login reset", "Could not apply the Programmer login reset"),
    ("hash password", "Could not convert the stored admin password to a hash"),
    ("hash api key", "Could not convert the stored API key to a hash"),
    ("api key warning", "Could not check the admin credential posture"),
    ("legacy repos", "migrate_legacy_repos failed"),
    ("legacy project dir", "migrate_legacy_project_dir failed"),
])
@pytest.mark.asyncio
async def test_a_host_step_that_fails_is_logged_and_the_start_goes_on(
        tmp_path, monkeypatch, caplog, no_update_checks, failing, line):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    order = []
    _record_host_steps(monkeypatch, order, failing=failing)
    try:
        with caplog.at_level(logging.ERROR, logger=ENGINE_LOG):
            await eng.start()
        assert order == [label for _, _, label in _HOST_STEPS]
        errors = [r for r in caplog.records if r.name == ENGINE_LOG and r.levelno == logging.ERROR]
        assert [r.getMessage() for r in errors] == [line]
        assert errors[0].exc_info is not None
        assert eng.state.get("system.started") is True
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_system_json_is_not_optional(tmp_path, monkeypatch, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    _record_host_steps(monkeypatch, [], failing="system.json")
    with pytest.raises(RuntimeError, match="system.json broke"):
        await eng.start()
    await eng.stop()


@pytest.mark.asyncio
async def test_a_driver_load_that_fails_is_named_and_the_start_goes_on(
        tmp_path, monkeypatch, caplog, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    order = []
    _record_host_steps(monkeypatch, order, failing="drivers")
    try:
        with caplog.at_level(logging.WARNING, logger=ENGINE_LOG):
            await eng.start()
        assert order == [label for _, _, label in _HOST_STEPS]
        assert eng.state.get("system.started") is True
        lines = [r.getMessage() for r in caplog.records if r.name == ENGINE_LOG]
        assert "Loading the driver library failed" in lines
        assert "Engine started with 1 error(s): Drivers: drivers broke" in lines
    finally:
        await eng.stop()


# ── the rest of the start ──


@pytest.mark.asyncio
async def test_start_prewarms_the_network_info_off_the_loop(tmp_path, no_update_checks):
    import threading

    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    threads = []

    def detect():
        threads.append(threading.current_thread() is threading.main_thread())
        return ("127.0.0.1", "h", [])

    eng._detect_network_info = detect
    try:
        await eng.start()
        for _ in range(100):
            if threads:
                break
            await asyncio.sleep(0.01)
        assert threads == [False]
    finally:
        await eng.stop()


class _Socket:
    def __init__(self) -> None:
        self.received: list[dict] = []

    async def send_text(self, text: str) -> None:
        self.received.append(json.loads(text))

    @property
    def events(self) -> list[dict]:
        """What was received, without the state pushes: the start's own go out
        on a timer, before or after a client joins."""
        return [m for m in self.received if m["type"] not in ("state.update", "state.delete")]


_PROGRAMMERS = "step 1/1, acme.flash: Traceback (most recent call last): /home/acme/secret.py"
_ROOM = "Lobby Widget is not connected."


@pytest.mark.asyncio
async def test_start_carries_engine_events_to_the_websocket(tmp_path, no_update_checks):
    """What a panel and the Programmer each receive of every bus event the
    started engine pushes: the Programmer all of it as emitted, a panel the
    macro runs only, a failure as the room's sentence."""
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    try:
        await eng.start()
        panel, programmer = _Socket(), _Socket()
        eng.ws.add_client(panel, client_type="panel")
        eng.ws.add_client(programmer, client_type="programmer")
        failure = {"macro_id": "m", "error": _PROGRAMMERS, "message": _ROOM}
        events = {
            "macro.started.m": {"macro_id": "m"}, "macro.progress.m": {"macro_id": "m"},
            "macro.completed.m": {"macro_id": "m"}, "macro.cancelled.m": {"macro_id": "m"},
            "macro.error.m": failure, "macro.step_error.m": failure,
            "macro.skipped.m": {"macro_id": "m"},
            "trigger.fired": {}, "trigger.skipped": {}, "trigger.pending": {},
            "trigger.queued": {}, "trigger.completed": {}, "script.error": {},
            "plugin.started": {}, "plugin.stopped": {}, "plugin.error": {"error": _PROGRAMMERS},
            "plugin.missing": {},
        }
        for event, payload in events.items():
            await eng.events.emit(event, payload)
        # Saying a queue was cleared reaches no client and saves nothing: the
        # clear was saved before it is said (core/pending_queue.py).
        await eng.events.emit("device.pending_settings_applied", {"device_id": "d1"})
        await eng.ws.flush_sends()

        def pushed(event: str, payload: dict) -> dict:
            return {"type": event.removesuffix(".m"), **payload}

        assert programmer.events == [pushed(e, p) for e, p in events.items()]
        room = {**failure, "error": _ROOM}
        assert panel.events == [
            pushed(e, room if e in ("macro.error.m", "macro.step_error.m") else p)
            for e, p in events.items() if e.startswith("macro.")
        ]
        assert eng._bookkeeping_queue == []
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_a_start_that_moved_device_logins_remembers_it_backed_up(tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    backups = []

    async def back_up():
        backups.append("backup")
        return True

    eng._back_up_before_moving_logins = back_up
    real_move = eng._move_logins
    calls = {"n": 0}

    def move_logins(project, *, typed):
        calls["n"] += 1
        if calls["n"] == 1:
            return project.model_copy(deep=True)
        return real_move(project, typed=typed)

    eng._move_logins = move_logins
    try:
        await eng.start()
        assert backups == ["backup"]
        assert eng._logins_backed_up_at_start is True
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_a_start_seals_its_login_backup_after_the_plugins_even_when_their_scan_fails(
    tmp_path, no_update_checks,
):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    order = []

    def scan():
        order.append("scan")
        raise RuntimeError("plugin folder unreadable")

    async def seal():
        order.append("seal")

    eng.plugin_loader.scan_plugins = scan
    eng._seal_the_start_backup = seal
    try:
        await eng.start()
        assert order == ["scan", "seal"]
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_start_publishes_the_asset_catalog(tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    try:
        await eng.start()
        assert json.loads(eng.state.get("project.assets")) == []
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_stop_forgets_a_bring_up_nobody_has_started(tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    await eng.start()
    eng._bringup_requested = True
    await eng.stop()
    assert eng._bringup_requested is False


@pytest.mark.asyncio
async def test_after_a_stop_state_changes_no_longer_reach_the_websocket_hub(tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    pushed = []
    real = eng.ws.on_state_change

    def on_state_change(*args, **kwargs):
        pushed.append(args[0])
        return real(*args, **kwargs)

    eng.ws.on_state_change = on_state_change
    await eng.start()
    eng.state.set("var.v", "while running", source="ui")
    assert "var.v" in pushed
    await eng.stop()
    pushed.clear()
    eng.state.set("var.v", "after", source="ui")
    assert pushed == []


# ===========================================================================
# persistent variables: what the stop saves
# ===========================================================================


_SAVED_VARIABLE = [{"id": "v", "type": "string", "default": "", "persist": True}]


def _saved(tmp_path) -> dict:
    path = tmp_path / "state.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _sets_v_on(event_pattern: str, value: str) -> list[dict]:
    """A macro that sets var.v, fired by an event trigger on ``event_pattern``."""
    return [{
        "id": "m", "name": "M",
        "steps": [{"action": "state.set", "key": "var.v", "value": value}],
        "triggers": [{"id": "t", "type": "event", "event_pattern": event_pattern}],
    }]


@pytest.mark.asyncio
async def test_a_variable_a_system_stopping_trigger_sets_is_saved_by_the_stop(
        tmp_path, no_update_checks):
    eng = Engine(_project(
        tmp_path, variables=_SAVED_VARIABLE,
        macros=_sets_v_on("system.stopping", "set at the stop"),
    ))
    _quiet_services(eng, [])
    await eng.start()
    await eng.stop()
    # The trigger ran its macro, and the stop saved what it set.
    assert eng.state.get("var.v") == "set at the stop"
    assert _saved(tmp_path).get("var.v") == "set at the stop"


@pytest.mark.asyncio
async def test_a_system_stopping_trigger_runs_its_macro_when_something_listens_for_its_fire(
        tmp_path, no_update_checks):
    """A trigger that has said it fired is never dropped by the stop: a plugin
    that takes a moment over trigger.fired used to leave the fire inside its
    listeners when the triggers stopped, and the macro never ran."""
    eng = Engine(_project(
        tmp_path, variables=_SAVED_VARIABLE,
        macros=_sets_v_on("system.stopping", "set at the stop"),
    ))
    _quiet_services(eng, [])
    await eng.start()

    async def slow_listener(_event, _payload):
        await asyncio.sleep(0.05)

    eng.events.on("trigger.fired", slow_listener)
    await eng.stop()
    assert eng.state.get("var.v") == "set at the stop"
    assert _saved(tmp_path).get("var.v") == "set at the stop"


@pytest.mark.asyncio
async def test_a_fire_held_past_the_macros_cancel_starts_nothing(
        tmp_path, no_update_checks, monkeypatch):
    """The stop waits only so long for a fire to reach the macro engine; one
    held longer (a listener that hangs) must not start its macro once the
    stop has cancelled the macros and the devices are letting go."""
    import openavc.core.trigger_engine as trigger_engine

    monkeypatch.setattr(trigger_engine, "_FIRE_HANDOVER_SECONDS", 0.01)
    eng = Engine(_project(tmp_path, macros=_sets_v_on("system.stopping", "set after the stop")))
    _quiet_services(eng, [])
    await eng.start()
    release = asyncio.Event()

    async def hanging_listener(_event, _payload):
        await release.wait()

    eng.events.on("trigger.fired", hanging_listener)
    await eng.stop()
    release.set()
    for _ in range(20):
        await asyncio.sleep(0)
    await asyncio.sleep(0.05)
    assert eng.state.get("var.v") != "set after the stop"


@pytest.mark.asyncio
async def test_a_variable_a_script_sets_at_system_stopping_is_saved_by_the_stop(
        tmp_path, no_update_checks):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "on_stop.py").write_text(
        "from openavc import on_event, state\n"
        "\n"
        "@on_event(\"system.stopping\")\n"
        "def remember(event):\n"
        "    state.set(\"var.v\", \"set by a script\")\n",
        encoding="utf-8",
    )
    eng = Engine(_project(
        tmp_path, variables=_SAVED_VARIABLE,
        scripts=[{"id": "on_stop", "file": "on_stop.py"}],
    ))
    _quiet_services(eng, [])
    await eng.start()
    await eng.stop()
    assert eng.state.get("var.v") == "set by a script"
    assert _saved(tmp_path).get("var.v") == "set by a script"


@pytest.mark.asyncio
async def test_what_was_set_before_the_stop_is_written_before_any_stage_can_hang(
        tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path, variables=_SAVED_VARIABLE))
    _quiet_services(eng, [])
    await eng.start()
    # Set inside the persister's one-second wait, so only the stop writes it.
    eng.state.set("var.v", "set before the stop", source="ui")
    on_disk: list = []
    real_stop = eng.triggers.stop

    async def triggers_stop():
        on_disk.append(_saved(tmp_path).get("var.v"))
        await real_stop()

    eng.triggers.stop = triggers_stop
    await eng.stop()
    assert on_disk == ["set before the stop"]


_ASYNC_HANDLER = (
    "from openavc import delay, on_state_change, state\n"
    "\n"
    "@on_state_change(\"var.go\")\n"
    "async def follow(key, old, new):\n"
    "    await delay(0.3)\n"
    "    state.set(\"var.v\", \"set by a handler\")\n"
)
_PLAIN_HANDLER = (
    "import time\n"
    "from openavc import on_state_change, state\n"
    "\n"
    "@on_state_change(\"var.go\")\n"
    "def follow(key, old, new):\n"
    "    time.sleep(0.3)\n"
    "    state.set(\"var.v\", \"set by a handler\")\n"
)


@pytest.mark.asyncio
@pytest.mark.parametrize("script", [_ASYNC_HANDLER, _PLAIN_HANDLER], ids=["async", "plain"])
async def test_a_variable_a_script_state_handler_sets_on_its_way_out_is_saved_by_the_stop(
        tmp_path, no_update_checks, script):
    # The handler is still running when the stop begins: unloading the script
    # lets it finish, and the stop waits for it before it saves.
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "follow.py").write_text(script, encoding="utf-8")
    eng = Engine(_project(
        tmp_path, variables=[*_SAVED_VARIABLE, {"id": "go", "type": "number", "default": 0}],
        scripts=[{"id": "follow", "file": "follow.py"}],
    ))
    _quiet_services(eng, [])
    await eng.start()
    eng.state.set("var.go", 1, source="ui")
    await eng.stop()
    assert eng.state.get("var.v") == "set by a handler"
    assert _saved(tmp_path).get("var.v") == "set by a handler"


@pytest.mark.asyncio
async def test_the_stop_waits_for_what_its_own_last_write_sets_off(tmp_path, no_update_checks):
    eng = Engine(_project(tmp_path))
    _quiet_services(eng, [])
    await eng.start()
    await eng.state.flush_pending_events()
    heard = []

    async def system_started(event, payload):
        await asyncio.sleep(0.05)
        heard.append(payload["new_value"])

    eng.events.on("state.changed.system.started", system_started)
    await eng.stop()
    assert heard == [False]


# ===========================================================================
# a stage that raises or hangs: the stages after it still run
# ===========================================================================


def _recorded_end(eng, order):
    """Record the stages that let go of the equipment as they run."""
    _spy(order, eng.macros, "cancel_all", "macros")
    _spy(order, eng.devices, "disconnect_all", "devices")
    _spy(order, eng.simulation, "shutdown", "simulation")


@pytest.mark.asyncio
async def test_a_stage_that_raises_is_named_and_the_devices_and_simulator_still_end(
        tmp_path, acme_driver, no_update_checks, caplog):
    eng = Engine(_project(tmp_path, devices=["d1"]))
    _quiet_services(eng, [])
    await eng.start()
    driver = eng.devices._devices["d1"]
    assert driver._connected
    order: list[str] = []

    async def refuses():
        raise RuntimeError("plugin stop refused")

    async def fails_on_its_way_out():
        try:
            await asyncio.Event().wait()
        finally:
            raise RuntimeError("sweep broke on cancel")

    eng.plugin_loader.stop_all = refuses
    eng.cloud_agent = SimpleNamespace(stop=refuses, _connected=False)
    eng._panel_sweep_task = asyncio.create_task(fails_on_its_way_out())
    await asyncio.sleep(0)
    _recorded_end(eng, order)

    with caplog.at_level(logging.WARNING, logger=ENGINE_LOG):
        problems = await eng.stop()

    assert order == ["macros", "devices", "simulation"]
    assert not driver._connected
    assert eng.state.get("system.started") is False
    assert problems == [
        "the cloud agent: plugin stop refused",
        "the plugins: plugin stop refused",
        "the panel sweep: sweep broke on cancel",
    ]
    assert (
        "Engine stopped with 3 problem(s): the cloud agent: plugin stop refused; "
        "the plugins: plugin stop refused; the panel sweep: sweep broke on cancel"
    ) in [r.getMessage() for r in caplog.records]
    # The background tasks after the one that broke were still ended.
    assert eng._os_programs_task is None


@pytest.mark.asyncio
async def test_a_stage_that_hangs_is_left_at_its_bound_and_the_equipment_still_lets_go(
        tmp_path, monkeypatch, acme_driver, no_update_checks):
    import time

    from openavc.core import stop_stages

    eng = Engine(_project(tmp_path, devices=["d1"]))
    _quiet_services(eng, [])
    await eng.start()
    driver = eng.devices._devices["d1"]
    order: list[str] = []
    release = asyncio.Event()

    async def hangs_through_every_cancel():
        # Swallows the cancel the way a careless stop does, and goes on waiting.
        while not release.is_set():
            try:
                await release.wait()
            except asyncio.CancelledError:
                continue

    eng.triggers.stop = hangs_through_every_cancel
    _recorded_end(eng, order)
    monkeypatch.setattr(stop_stages, "EQUIPMENT_SECONDS", 1.0)
    try:
        problems = await eng.stop(deadline=time.monotonic() + 2.0)
    finally:
        release.set()

    # The run-up ends at its bound and leaves the triggers (a wait that did
    # not would never return); the equipment still gets its own time.
    assert problems[0] == "the triggers: did not finish in time and was left"
    assert "the plugins: not started, the stop ran out of time" in problems
    assert order == ["macros", "devices", "simulation"]
    assert not driver._connected
    assert eng.state.get("system.started") is False


@pytest.mark.asyncio
async def test_a_project_change_that_hangs_does_not_keep_the_devices_up(
        tmp_path, monkeypatch, acme_driver, no_update_checks):
    import time

    from openavc.core import stop_stages

    eng = Engine(_project(tmp_path, devices=["d1"]))
    _quiet_services(eng, [])
    await eng.start()
    driver = eng.devices._devices["d1"]
    order: list[str] = []
    _recorded_end(eng, order)
    monkeypatch.setattr(stop_stages, "EQUIPMENT_SECONDS", 1.0)
    await eng._reload_lock.acquire()  # a reload that never finishes
    try:
        problems = await eng.stop(deadline=time.monotonic() + 2.0)
    finally:
        eng._reload_lock.release()

    assert problems[0] == "the project change still running: did not finish in time and was left"
    assert order == ["macros", "devices", "simulation"]
    assert not driver._connected


@pytest.mark.asyncio
async def test_a_state_callback_that_never_ends_is_cancelled_and_the_equipment_still_lets_go(
        tmp_path, monkeypatch, acme_driver, no_update_checks):
    import time

    from openavc.core import stop_stages

    eng = Engine(_project(tmp_path, devices=["d1"]))
    _quiet_services(eng, [])
    await eng.start()
    driver = eng.devices._devices["d1"]
    order: list[str] = []
    ended = []

    async def never_ends(key, old, new, source):
        try:
            await asyncio.Event().wait()
        finally:
            ended.append(key)

    eng.state.subscribe("var.v", never_ends)
    eng.state.set("var.v", "go", source="ui")
    _recorded_end(eng, order)
    monkeypatch.setattr(stop_stages, "EQUIPMENT_SECONDS", 1.0)
    problems = await eng.stop(deadline=time.monotonic() + 2.0)

    # The wait for it ends at the run-up's bound and cancels it (a wait that
    # did not would never return); the equipment still gets its own time.
    assert problems == ["the state callbacks: did not finish in time and was left"]
    assert ended == ["var.v"]
    assert order == ["macros", "devices", "simulation"]
    assert not driver._connected
    assert eng.state.get("system.started") is False


@pytest.mark.asyncio
async def test_a_device_whose_disconnect_hangs_is_named_in_the_stop(
        tmp_path, monkeypatch, acme_driver, no_update_checks):
    import time

    from openavc.core import stop_stages

    path = tmp_path / "project.avc"
    project = json.loads(Path(_project(tmp_path, devices=["d1", "d2"])).read_text(encoding="utf-8"))
    project["devices"][0]["name"] = "Hall Display"
    path.write_text(json.dumps(project), encoding="utf-8")
    eng = Engine(str(path))
    _quiet_services(eng, [])
    await eng.start()

    async def hangs():
        await asyncio.Event().wait()

    eng.devices._devices["d1"].disconnect = hangs
    monkeypatch.setattr(stop_stages, "EQUIPMENT_SECONDS", 1.0)
    problems = await eng.stop(deadline=time.monotonic() + 2.0)

    assert problems[0] == (
        "the devices: did not finish in time and was left: "
        "Hall Display (d1) was still disconnecting"
    )


@pytest.mark.asyncio
async def test_a_stop_ends_a_reconnect_waiting_on_an_mdns_lookup_at_once(
        tmp_path, monkeypatch, acme_driver, no_update_checks):
    # A reconnect that resolves its port through mDNS, window after window,
    # as a driver's lookup does: the stop's cancel ends it in the window it is
    # in, so the devices stage finishes well inside its bound.
    import time
    from unittest.mock import AsyncMock, MagicMock

    from openavc.core import stop_stages
    from openavc.discovery import mdns_scanner
    from openavc.discovery.mdns_scanner import MDNSScanner

    monkeypatch.setattr(mdns_scanner, "_create_mdns_socket", lambda control_ip="": (MagicMock(), []))
    monkeypatch.setattr(MDNSScanner, "_send_queries", AsyncMock())

    async def listens(self, duration):
        await asyncio.sleep(duration)

    monkeypatch.setattr(MDNSScanner, "_listen", listens)
    eng = Engine(_project(tmp_path, devices=["d1"]))
    _quiet_services(eng, [])
    await eng.start()
    windows: list[float] = []

    async def resolving():
        for window in (2.5, 4.0):
            windows.append(window)
            await MDNSScanner(service_types=["_acme._tcp.local."]).start(duration=window)

    eng.devices._reconnect_tasks["d1"] = asyncio.create_task(resolving())
    await asyncio.sleep(0)
    monkeypatch.setattr(stop_stages, "EQUIPMENT_SECONDS", 1.0)
    problems = await eng.stop(deadline=time.monotonic() + 2.0)

    # Ended inside the first window: a cancel that waited for it would have
    # outlasted the devices stage's 1 s and been named as left.
    assert windows == [2.5]
    assert not [p for p in problems if p.startswith("the devices")]

