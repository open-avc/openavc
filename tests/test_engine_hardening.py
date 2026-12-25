"""Regression tests for the engine.py audit hardening pass.

Covers, one finding per test where practical:

- _sync_devices re-adds on enabled / child_entities changes, and takes a
  changed pending_settings queue in place
- chained variable bindings propagate; cycles terminate
- network info detection caches and never leaks the socket FD
- stop() serializes against an in-flight reload (holds _reload_lock)
- reload rollback re-syncs devices and plugins
- periodic backup runs off the event-loop thread
- non-primitive source_map values are coerced to flat primitives
- glob metacharacters in source_key are rejected
- a de-persisted variable reverts to its default on load
- state.json is pruned when a variable is de-persisted
- list `selected` two-way binding is written on select events
- get_status gates host/network identifiers behind include_sensitive
- stop() drains pending state.changed events
- reconcile_runtime_services reconciles ISC/mDNS to live system config
"""

import asyncio
import json
import threading
from unittest.mock import AsyncMock, MagicMock

import pytest

from openavc.core.device_records import RUNNING, DeviceRecord
from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.core.project_changes import ProjectNotAppliedError


def _write_project(tmp_path, *, variables=None, devices=None, ui_pages=None,
                   plugins=None) -> str:
    project = {
        "version": "0.5.0",
        "project": {"id": "p", "name": "P"},
        "variables": variables or [],
        "macros": [],
        "devices": devices or [],
        "device_groups": [],
        "connections": {},
        "scripts": [],
        "plugins": plugins or {},
        "ui": {
            "settings": {},
            "pages": ui_pages or [
                {"id": "main", "name": "Main",
                 "grid": {"columns": 12, "rows": 8}, "elements": []},
            ],
        },
        "isc": {"enabled": False, "shared_state": [], "peers": [], "auth_key": ""},
    }
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(project), encoding="utf-8")
    return str(path)


# ── hot-reload device change detection ──


@pytest.mark.parametrize("field,old,new", [
    ("enabled", True, False),
    ("child_entities", {}, {"encoder": {"001": {"label": "Lobby"}}}),
])
@pytest.mark.asyncio
async def test_sync_devices_reapplies_enabled_child_pending(tmp_path, field, old, new):
    """_sync_devices must re-add a device when enabled / child_entities
    change — not only name / driver / connection."""
    device = {"id": "d1", "driver": "generic_tcp", "name": "D1",
              "config": {"host": "1.2.3.4"}, field: new}
    eng = Engine(_write_project(tmp_path, devices=[device]))
    eng.project = load_project(eng.project_path)

    new_resolved = eng.resolved_device_config(eng.project.devices[0])
    old_resolved = json.loads(json.dumps(new_resolved))  # deep copy
    old_resolved[field] = old

    devices = MagicMock()
    devices.get_device_configs.return_value = {"d1": old_resolved}
    devices.get_device_config.return_value = old_resolved
    devices.update_device = AsyncMock()
    devices.add_device = AsyncMock()
    devices.remove_device = AsyncMock()
    devices.device_records.side_effect = lambda: [
        DeviceRecord(did, RUNNING, cfg) for did, cfg in devices.get_device_configs().items()
    ]
    eng.devices = devices

    await eng._sync_devices()

    devices.update_device.assert_awaited_once()
    assert devices.update_device.await_args.args[0] == "d1"


@pytest.mark.asyncio
async def test_sync_devices_takes_a_changed_queue_in_place(tmp_path):
    """A device whose only change is its queue of pending settings is not
    removed and added again: the running device takes the queue in place."""
    device = {"id": "d1", "driver": "generic_tcp", "name": "D1",
              "config": {"host": "1.2.3.4"}, "pending_settings": {"brightness": 50}}
    eng = Engine(_write_project(tmp_path, devices=[device]))
    eng.project = load_project(eng.project_path)

    new_resolved = eng.resolved_device_config(eng.project.devices[0])
    old_resolved = json.loads(json.dumps(new_resolved))
    old_resolved["pending_settings"] = {}

    devices = MagicMock()
    devices.get_device_configs.return_value = {"d1": old_resolved}
    devices.get_device_config.return_value = old_resolved
    devices.build_failed.return_value = False
    devices.update_device = AsyncMock()
    devices.add_device = AsyncMock()
    devices.remove_device = AsyncMock()
    devices.device_records.side_effect = lambda: [
        DeviceRecord(did, RUNNING, cfg) for did, cfg in devices.get_device_configs().items()
    ]
    eng.devices = devices

    await eng._sync_devices()

    devices.update_device.assert_not_awaited()
    devices.take_project_queue.assert_called_once_with("d1", {"brightness": 50})


@pytest.mark.asyncio
async def test_sync_devices_no_change_does_not_reapply(tmp_path):
    """An unchanged device must not be torn down and re-added."""
    device = {"id": "d1", "driver": "generic_tcp", "name": "D1",
              "config": {"host": "1.2.3.4"}, "enabled": True}
    eng = Engine(_write_project(tmp_path, devices=[device]))
    eng.project = load_project(eng.project_path)
    resolved = eng.resolved_device_config(eng.project.devices[0])

    devices = MagicMock()
    devices.get_device_configs.return_value = {"d1": json.loads(json.dumps(resolved))}
    devices.get_device_config.return_value = json.loads(json.dumps(resolved))
    devices.build_failed.return_value = False
    devices.update_device = AsyncMock()
    devices.add_device = AsyncMock()
    devices.remove_device = AsyncMock()
    devices.device_records.side_effect = lambda: [
        DeviceRecord(did, RUNNING, cfg) for did, cfg in devices.get_device_configs().items()
    ]
    eng.devices = devices

    await eng._sync_devices()
    devices.update_device.assert_not_awaited()


# ── chained variable bindings ──


@pytest.mark.asyncio
async def test_chained_variable_bindings_propagate(tmp_path):
    """var B bound to var A's key updates when A's source changes."""
    eng = Engine(_write_project(tmp_path, variables=[
        {"id": "a", "type": "string", "default": "", "source_key": "device.x.power"},
        {"id": "b", "type": "string", "default": "", "source_key": "var.a"},
    ]))
    eng.project = load_project(eng.project_path)
    eng._bind_variable_sources()

    eng.state.set("device.x.power", "on", source="device")

    assert eng.state.get("var.a") == "on"
    assert eng.state.get("var.b") == "on"  # the chain — frozen before the fix


@pytest.mark.asyncio
async def test_cyclic_variable_bindings_terminate(tmp_path):
    """A<->B binding cycle must not loop forever."""
    eng = Engine(_write_project(tmp_path, variables=[
        {"id": "c", "type": "string", "default": "", "source_key": "var.d"},
        {"id": "d", "type": "string", "default": "", "source_key": "var.c"},
    ]))
    eng.project = load_project(eng.project_path)
    eng._bind_variable_sources()

    # Would hang without the re-entrancy guard.
    eng.state.set("var.c", "hello", source="ui")

    assert eng.state.get("var.c") == "hello"
    assert eng.state.get("var.d") == "hello"
    assert eng._var_binding_active == set()  # cleaned up after the cascade


# ── source_map flat-primitive coercion ──


@pytest.mark.asyncio
async def test_source_map_nonprimitive_is_coerced(tmp_path):
    eng = Engine(_write_project(tmp_path, variables=[
        {"id": "a", "type": "string", "default": "", "source_key": "device.x.mode",
         "source_map": {"on": ["a", "b"]}},
    ]))
    eng.project = load_project(eng.project_path)
    eng._bind_variable_sources()

    eng.state.set("device.x.mode", "on", source="device")

    val = eng.state.get("var.a")
    assert isinstance(val, str)
    assert val == json.dumps(["a", "b"])


# ── glob source_key rejected ──


@pytest.mark.asyncio
async def test_glob_source_key_is_rejected(tmp_path):
    eng = Engine(_write_project(tmp_path, variables=[
        {"id": "a", "type": "string", "default": "x", "source_key": "device.*.power"},
    ]))
    eng.project = load_project(eng.project_path)
    eng._init_variable_values({})  # seed var.a default ("x")
    eng._bind_variable_sources()

    assert eng._var_binding_subs == []  # no subscription registered
    eng.state.set("device.y.power", "on", source="device")
    assert eng.state.get("var.a") == "x"  # no spurious fan-in write


# ── de-persist load filter + disk prune ──


def test_init_variable_values_ignores_stale_depersisted_value(tmp_path):
    """A variable whose persist flag is off reverts to default even if
    state.json still holds an old value."""
    eng = Engine(_write_project(tmp_path, variables=[
        {"id": "vol", "type": "number", "default": 10, "persist": False},
    ]))
    eng.project = load_project(eng.project_path)

    keys = eng._init_variable_values({"var.vol": 99})  # stale persisted value

    assert eng.state.get("var.vol") == 10  # default, not the stale 99
    assert keys == set()  # not persistent → not watched


def test_init_variable_values_restores_persistent_value(tmp_path):
    eng = Engine(_write_project(tmp_path, variables=[
        {"id": "vol", "type": "number", "default": 10, "persist": True},
    ]))
    eng.project = load_project(eng.project_path)

    keys = eng._init_variable_values({"var.vol": 42})

    assert eng.state.get("var.vol") == 42
    assert keys == {"var.vol"}


def test_update_keys_prunes_depersisted_from_disk(tmp_path):
    from openavc.core.state_persister import StatePersister
    from openavc.core.state_store import StateStore

    store = StateStore()
    store.set("var.a", "aval", source="system")
    store.set("var.b", "bval", source="system")
    state_file = tmp_path / "state.json"
    persister = StatePersister(state_file, store)
    persister.start({"var.a", "var.b"})
    persister._write()  # seed state.json with both keys

    assert json.loads(state_file.read_text()) == {"var.a": "aval", "var.b": "bval"}

    persister.update_keys({"var.a"})  # de-persist var.b

    assert json.loads(state_file.read_text()) == {"var.a": "aval"}
    persister.stop()


# ── list selected two-way binding ──


@pytest.mark.asyncio
async def test_select_event_writes_selected_binding(tmp_path):
    eng = Engine(_write_project(
        tmp_path,
        variables=[{"id": "source", "type": "string", "default": ""}],
        ui_pages=[{
            "id": "main", "name": "Main", "grid": {"columns": 12, "rows": 8},
            "elements": [{
                "id": "src_list", "type": "list", "list_style": "selectable",
                "bindings": {"selected": {"key": "var.source"}},
            }],
        }],
    ))
    eng.project = load_project(eng.project_path)

    await eng.handle_ui_event("select", "src_list", {"value": "hdmi2"})

    assert eng.state.get("var.source") == "hdmi2"


@pytest.mark.asyncio
@pytest.mark.parametrize(("event", "kind", "value"), [("change", "slider", 5), ("select", "list", "lecture")])
async def test_a_two_way_value_on_a_key_openavc_sets_is_not_written(tmp_path, event, kind, value):
    """A hand-edited control whose two-way value names a system. key sets
    nothing, as its Set Variable action would not; a variable still takes it."""
    eng = Engine(_write_project(
        tmp_path,
        variables=[{"id": "mode", "type": "string", "default": ""}],
        ui_pages=[{"id": "main", "name": "Main", "grid": {"columns": 12, "rows": 8}, "elements": [
            {"id": "help_ctl", "type": kind}, {"id": "mode_ctl", "type": kind},
        ]}],
    ))
    eng.project = load_project(eng.project_path)
    help_ctl, mode_ctl = eng.project.ui.pages[0].elements
    help_ctl.bindings = {"show": {"value": {"key": "system.help_state", "write_back": True}}}
    mode_ctl.bindings = {"show": {"value": {"key": "var.mode", "write_back": True}}}
    eng.state.set("system.help_state", "idle", source="system")

    await eng.handle_ui_event(event, "help_ctl", {"value": value})
    await eng.handle_ui_event(event, "mode_ctl", {"value": value})

    assert eng.state.get("system.help_state") == "idle"
    assert eng.state.get("var.mode") == value


@pytest.mark.asyncio
async def test_a_brightness_bar_writes_its_own_variable_and_not_the_color(tmp_path):
    """A Color Picker holds two values, and moving one leaves the other's variable alone."""
    eng = Engine(_write_project(
        tmp_path,
        variables=[{"id": "tone", "type": "string", "default": "#FF0000"},
                   {"id": "level", "type": "number", "default": 0}],
        ui_pages=[{"id": "main", "name": "Main", "grid": {"columns": 12, "rows": 8}, "elements": [
            {"id": "wall", "type": "color_picker"},
        ]}],
    ))
    eng.project = load_project(eng.project_path)
    eng.project.ui.pages[0].elements[0].bindings = {"show": {
        "value": {"key": "var.tone", "write_back": True},
        "brightness": {"key": "var.level", "write_back": True},
    }}
    eng.state.set("var.tone", "#FF0000", source="system")

    await eng.handle_ui_event("brightness", "wall", {"value": 40})
    assert (eng.state.get("var.tone"), eng.state.get("var.level")) == ("#FF0000", 40)

    await eng.handle_ui_event("change", "wall", {"value": "#00FF00"})
    assert (eng.state.get("var.tone"), eng.state.get("var.level")) == ("#00FF00", 40)


# ── status disclosure gating ──


def test_get_status_gates_sensitive_fields(tmp_path):
    eng = Engine(_write_project(tmp_path))
    eng.project = load_project(eng.project_path)
    # Prime the cache so detection never touches real adapters.
    eng._network_info.read = lambda: ("10.0.0.5", "host1", ["10.0.0.5", "192.168.9.5"])

    full = eng.get_status(include_sensitive=True)
    assert full["hostname"] == "host1"
    assert full["local_ip"] == "10.0.0.5"
    assert full["local_ips"] == ["10.0.0.5", "192.168.9.5"]
    assert "bind_address" in full

    redacted = eng.get_status(include_sensitive=False)
    assert "hostname" not in redacted
    assert "local_ip" not in redacted
    assert "local_ips" not in redacted
    assert "bind_address" not in redacted
    # Non-sensitive fields still present.
    assert redacted["status"] in ("running", "stopped")
    assert "version" in redacted


# ── network info caching + no FD leak ──


def test_detect_network_info_caches(tmp_path, monkeypatch):
    eng = Engine(_write_project(tmp_path))
    count = {"enum": 0, "host": 0}

    def fake_enum():
        count["enum"] += 1
        return ["192.168.1.50", "10.50.0.50"]

    monkeypatch.setattr("openavc.core.host_addresses.network_scanner.get_ranked_interface_ips",
                        fake_enum)
    monkeypatch.setattr("openavc.core.host_addresses.socket.gethostname",
                        lambda: count.__setitem__("host", count["host"] + 1) or "myhost")

    first = eng._detect_network_info()
    second = eng._detect_network_info()

    # local_ip is the top-ranked leg; the rest ride along for the setup screen.
    assert first == ("192.168.1.50", "myhost", ["192.168.1.50", "10.50.0.50"])
    assert second == first
    assert count["enum"] == 1  # second call served from cache
    assert count["host"] == 1


def test_detect_network_info_closes_socket_on_connect_failure(tmp_path, monkeypatch):
    """No route at all: the fallback socket is closed and the engine reports
    loopback rather than leaking a descriptor on an isolated control network."""
    eng = Engine(_write_project(tmp_path))
    closed = {"v": False}

    class FakeSock:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            closed["v"] = True
            return False

        def settimeout(self, t):
            pass

        def connect(self, addr):
            raise OSError("no route to host")

        def getsockname(self):  # pragma: no cover - never reached
            return ("x", 0)

    # The route lookup lives with the rest of the adapter enumeration now.
    monkeypatch.setattr("openavc.discovery.network_scanner.socket.socket",
                        lambda *a, **k: FakeSock())
    monkeypatch.setattr("openavc.discovery.network_scanner.get_interface_ips",
                        lambda: [])
    monkeypatch.setattr("openavc.core.host_addresses.socket.gethostname", lambda: "h")

    ip, host, ips = eng._detect_network_info()

    assert ip == "127.0.0.1"  # fell back
    assert ips == []
    assert closed["v"], "socket must be closed even when connect() fails"


# ── stop serializes against reload ──


@pytest.mark.asyncio
async def test_stop_waits_for_inflight_reload(tmp_path):
    eng = Engine(_write_project(tmp_path))
    eng.project = load_project(eng.project_path)
    eng._running = True

    await eng._reload_lock.acquire()  # simulate an in-flight reload
    done = {"v": False}

    async def do_stop():
        await eng.stop()
        done["v"] = True

    task = asyncio.create_task(do_stop())
    await asyncio.sleep(0.05)
    assert not done["v"], "stop() ran while a reload held the lock"

    eng._reload_lock.release()
    await asyncio.wait_for(task, timeout=2)
    assert done["v"]


# ── stop drains pending events ──


@pytest.mark.asyncio
async def test_stop_drains_pending_events(tmp_path):
    eng = Engine(_write_project(tmp_path))
    eng.project = load_project(eng.project_path)
    eng._running = True

    calls = {"n": 0}
    real_flush = eng.state.flush_pending_events

    async def counting_flush():
        calls["n"] += 1
        await real_flush()

    eng.state.flush_pending_events = counting_flush
    await eng.stop()
    assert calls["n"] >= 1


# ── Shutdown cancels in-flight macros before device teardown ──


@pytest.mark.asyncio
async def test_stop_cancels_inflight_macros(tmp_path):
    """A macro mid-run at shutdown is cancelled, not left racing device
    teardown."""
    eng = Engine(_write_project(tmp_path))
    eng.project = load_project(eng.project_path)
    eng._running = True

    eng.macros.load_macros([{
        "id": "long_running",
        "name": "Long Running",
        "steps": [{"action": "delay", "seconds": 60}],
    }])
    macro_task = asyncio.create_task(eng.macros.execute("long_running"))
    for _ in range(20):
        await asyncio.sleep(0.01)
        if eng.macros.is_macro_running("long_running"):
            break
    assert eng.macros.is_macro_running("long_running")

    await asyncio.wait_for(eng.stop(), timeout=5)

    assert macro_task.done(), "stop() returned with the macro still running"
    assert not eng.macros.is_macro_running("long_running")


@pytest.mark.asyncio
async def test_reload_rollback_resyncs_devices_and_plugins(tmp_path):
    eng = Engine(_write_project(tmp_path))
    eng.project = load_project(eng.project_path)
    eng._running = True

    sync = {"devices": 0, "plugins": 0}

    async def count_devices(**kwargs):
        sync["devices"] += 1

    async def count_plugins():
        sync["plugins"] += 1

    eng._sync_devices = count_devices
    eng._sync_plugins = count_plugins

    async def boom():
        raise RuntimeError("late reload failure")

    eng._reload_isc = boom  # fails after the normal-path syncs

    with pytest.raises(ProjectNotAppliedError, match="late reload failure"):
        await eng.reload_project()

    # One sync in the normal path, one in the rollback path.
    assert sync["devices"] == 2
    assert sync["plugins"] == 2

    await eng.triggers.stop()


# ── periodic backup runs off the event loop ──


@pytest.mark.asyncio
async def test_periodic_backup_runs_off_event_loop(tmp_path, monkeypatch):
    eng = Engine(_write_project(tmp_path))
    main_thread = threading.current_thread()
    seen = {}

    def fake_create_backup(parent, reason, **kwargs):
        seen["thread"] = threading.current_thread()
        seen["reason"] = reason

    monkeypatch.setattr("openavc.core.backup_manager.create_backup", fake_create_backup)

    real_sleep = asyncio.sleep
    n = {"v": 0}

    async def fake_sleep(_secs):
        n["v"] += 1
        if n["v"] >= 2:
            raise asyncio.CancelledError()  # break out after one backup
        await real_sleep(0)

    monkeypatch.setattr("openavc.core.engine.asyncio.sleep", fake_sleep)

    eng._dirty_since_backup = True
    eng._last_backup_time = 0

    await eng._periodic_backup_loop()  # CancelledError is caught inside

    assert seen.get("reason") == "Auto-backup"
    assert seen["thread"] is not main_thread


# ── reconcile ISC/mDNS to live config ──


@pytest.mark.asyncio
async def test_reconcile_runtime_services_stops_mdns_when_disabled(tmp_path):
    from openavc.system_config import get_system_config

    eng = Engine(_write_project(tmp_path))
    eng.project = load_project(eng.project_path)

    class FakeAdvertiser:
        def __init__(self):
            self.stopped = False

        async def stop(self):
            self.stopped = True

    adv = FakeAdvertiser()
    eng.mdns_advertiser = adv

    cfg = get_system_config()
    original = cfg.get("discovery", "advertise", True)
    cfg.set("discovery", "advertise", False)
    try:
        await eng.reconcile_runtime_services()
    finally:
        cfg.set("discovery", "advertise", original)

    assert adv.stopped
    assert eng.mdns_advertiser is None
