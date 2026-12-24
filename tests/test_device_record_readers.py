"""Every reader of the project's devices answers from the device manager's one
record per device, so no two of them disagree about the same device.

Five project devices, one in each state a device can be in, each put there
through the real start (``Engine._add_devices_at_start``):

- ``live``: a driver runs it.
- ``off``: the project disables it.
- ``lost``: its driver is not installed.
- ``broken``: its driver raises setting it up.
- ``unset``: its settings cannot be worked out (its driver's defaults are
  written as text).

Then every reader is asked about each device, and the answers are compared
with one table: the listing and a device's details, ``/api/health`` and
``/api/status``, the cloud heartbeat, the AI's device and project tools, the
simulation's device set, where devices connect (``device_connections``), and
what the Device Audit refuses to share the equipment with.

Invented ``acme_record_*`` drivers throughout.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openavc.api import rest
from openavc.api.routes import system as system_routes
from openavc.audit.sandbox import unpaused_devices_at
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.cloud.heartbeat import HeartbeatCollector
from openavc.core.connection_fault import INVALID_CONFIG
from openavc.core.device_config import device_connections
from openavc.core.device_errors import DeviceNotFoundError
from openavc.core.project_loader import DeviceConfig, ProjectConfig, ProjectMeta
from openavc.core.start_stages import StartRun
from openavc.drivers import registry
from openavc.drivers.base import BaseDriver

GOOD = "acme_record_widget"
FAILS = "acme_record_fails"
BAD = "acme_record_bad"
SPLIT = "acme_record_split"
MISSING = "acme_record_missing"

HOSTS = {
    "live": "192.0.2.10", "off": "192.0.2.11", "lost": "192.0.2.12",
    "broken": "192.0.2.13", "unset": "192.0.2.14",
}


def _driver_class(driver_id: str, *, raises: bool = False, **info: Any) -> type[BaseDriver]:
    class _Acme(BaseDriver):
        DRIVER_INFO: dict[str, Any] = {
            "id": driver_id,
            "name": "Acme Record Widget",
            "manufacturer": "Acme",
            "category": "utility",
            "transport": "tcp",
            "default_config": {"port": 5500},
            "config_schema": {"host": {"type": "string", "label": "IP Address"}},
            "state_variables": {},
            "commands": {"power_on": {"label": "Power On"}},
            **info,
        }

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            if raises:
                raise TypeError("responses must be a list")

        async def send_command(self, command: str, params: dict | None = None) -> Any:
            return None

    return _Acme


@pytest.fixture(autouse=True)
def _drivers(monkeypatch):
    monkeypatch.setattr(registry, "_DRIVER_REGISTRY", dict(registry._DRIVER_REGISTRY))
    monkeypatch.setattr(registry, "_RESERVED_DRIVERS", set(registry._RESERVED_DRIVERS))
    registry.register_driver(_driver_class(GOOD))
    registry.register_driver(_driver_class(FAILS, raises=True))
    registry.register_driver(_driver_class(BAD, default_config="port=23"))
    # Its bridge ports written as a map: it cannot say whether it is a bridge.
    registry.register_driver(_driver_class(
        SPLIT, bridge={"ports": {"p1": {"kind": "serial", "passthrough_port": 4999}}},
    ))


def _project() -> ProjectConfig:
    devices = [
        DeviceConfig(id="live", driver=GOOD, name="Projector"),
        DeviceConfig(id="off", driver=GOOD, name="Spare", enabled=False),
        DeviceConfig(id="lost", driver=MISSING, name="Switcher"),
        DeviceConfig(id="broken", driver=FAILS, name="Display"),
        DeviceConfig(id="unset", driver=BAD, name="Amplifier"),
    ]
    return ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), devices=devices,
        connections={did: {"host": host} for did, host in HOSTS.items()},
    )


@pytest.fixture
async def engine(tmp_path, monkeypatch):
    from openavc.core.engine import Engine

    monkeypatch.setenv("OPENAVC_DATA_DIR", str(tmp_path / "data"))
    eng = Engine(str(tmp_path / "project" / "project.avc"))
    eng.project_path.parent.mkdir(parents=True)
    eng.project = _project()
    monkeypatch.setattr(system_routes, "_get_engine", lambda: eng)
    rest.set_engine(eng)
    try:
        with patch("openavc.transport.tcp.TCPTransport.create", AsyncMock()):
            await eng._add_devices_at_start(StartRun())
            yield eng
    finally:
        rest.set_engine(None)
        await eng.devices.disconnect_all()


# What every reader says about a device in each state.
#   status: the listing's and the details' ``status``
#   health: the /api/health bucket it is counted under
#   simulated: in the simulation's device set
#   holds: answered by device_connections (where devices connect)
#   audit: what the Device Audit will not share the equipment with
EXPECTED = {
    "live": {"status": "running", "health": "connected", "simulated": True,
             "holds": True, "audit": True},
    "off": {"status": "disabled", "health": "disabled", "simulated": True,
            "holds": False, "audit": False},
    "lost": {"status": "orphaned", "health": "orphaned", "simulated": True,
             "holds": True, "audit": False},
    "broken": {"status": "driver_failed", "health": "disconnected", "simulated": True,
               "holds": True, "audit": False},
    "unset": {"status": "settings_failed", "health": "disconnected", "simulated": False,
              "holds": False, "audit": False},
}


async def test_every_reader_says_the_same_about_a_device_in_each_state(engine):
    devices = engine.devices

    # The listing, and each device's details: every device, with its state.
    listed = {entry["id"]: entry for entry in devices.list_devices()}
    assert {did: entry["status"] for did, entry in listed.items()} == {
        did: row["status"] for did, row in EXPECTED.items()
    }
    for did, row in EXPECTED.items():
        assert devices.get_device_info(did)["status"] == row["status"], did

    # /api/health and /api/status count the same devices.
    health = (await system_routes.health_check())["devices"]
    buckets = {"connected": 0, "disconnected": 0, "orphaned": 0, "disabled": 0}
    for row in EXPECTED.values():
        buckets[row["health"]] += 1
    assert health == {"total": len(EXPECTED), **buckets}
    assert engine.get_status()["device_count"] == len(EXPECTED)

    # The cloud heartbeat: counted, connected, and offline with a reason.
    heartbeat = HeartbeatCollector(engine.state, devices)
    assert heartbeat._get_device_count() == len(EXPECTED)
    assert heartbeat._get_devices_connected() == buckets["connected"]
    assert heartbeat._get_devices_error() == 2  # broken and unset, each with why

    # The AI's tools: the listing, each device's details, the project summary.
    tools = AIToolHandler(MagicMock(), devices, engine.events)
    assert {e["id"]: e["status"] for e in await tools._list_devices({})} == {
        did: row["status"] for did, row in EXPECTED.items()
    }
    for did, row in EXPECTED.items():
        assert (await tools._get_device_info({"device_id": did}))["status"] == row["status"]
    summary = {d["id"]: d for d in (await tools._get_project_summary({}))["devices"]}
    assert {did: d["status"] for did, d in summary.items()} == {
        did: row["status"] for did, row in EXPECTED.items()
    }

    # The simulation simulates every device whose settings were worked out.
    simulated = set(engine.simulation._project_device_ids())
    assert simulated == {did for did, row in EXPECTED.items() if row["simulated"]}

    # Where devices connect: a disabled device and one with no settings hold
    # nothing; a device waiting for its driver, or for its driver to set it
    # up, is answered as it is set to.
    holds = {c.device_id for c in device_connections(engine.project, devices)}
    assert holds == {did for did, row in EXPECTED.items() if row["holds"]}

    # Every device uses its driver, so none of them is deleted from under it.
    for device in engine.project.devices:
        assert device.id in devices.get_devices_using_driver(device.driver), device.id

    # The Device Audit refuses to share the equipment only with a device a
    # driver runs.
    names = list(HOSTS.values())
    blocking = unpaused_devices_at(engine.project, devices, names)
    assert set(blocking) == {
        d.name for d in engine.project.devices if EXPECTED[d.id]["audit"]
    }


async def test_a_device_whose_settings_cannot_be_worked_out_says_why_on_its_card(engine):
    keys = engine.state.get_namespace("device.unset.")
    assert keys["offline_reason"] == INVALID_CONFIG
    assert "could not work out this device's settings" in keys["offline_detail"]
    assert BAD in keys["offline_detail"]
    assert keys["connected"] is False
    assert keys["reconnect_failed"] is True
    assert keys["name"] == "Amplifier"

    info = engine.devices.get_device_info("unset")
    assert info["commands"] == {} and info["driver_info"] == {}
    assert engine.devices.get_driver("unset") is None
    # A door that needs a running driver answers as it does for a disabled one.
    with pytest.raises(DeviceNotFoundError):
        await engine.devices.pause_device("unset")
    with pytest.raises(DeviceNotFoundError):
        engine.devices.get_device_settings("unset")


async def _turn_off(engine, device_id: str, *, enabled: bool = False) -> None:
    next(d for d in engine.project.devices if d.id == device_id).enabled = enabled
    await engine._sync_devices()


async def _says_it_is_only_disabled(engine, device_id: str) -> None:
    """Every reader says of the device what it says of any disabled one."""
    entry = {e["id"]: e for e in engine.devices.list_devices()}[device_id]
    assert entry["status"] == "disabled" and entry["enabled"] is False
    assert entry["connected"] is False and entry["connection"] is None
    assert engine.devices.get_driver(device_id) is None
    assert engine.devices.why_not_running(device_id) is None

    keys = engine.state.get_namespace(f"device.{device_id}.")
    assert keys["presence"] == "disabled"
    assert keys["enabled"] is False and keys["connected"] is False
    assert not [k for k in ("offline_reason", "offline_detail", "reconnect_failed") if keys.get(k)]
    assert "driver_at_fault" not in engine.devices.get_device_info(device_id)
    # Nothing worked its settings out, so there is nothing to simulate.
    assert device_id not in engine.simulation._project_device_ids()


async def test_a_disabled_device_whose_settings_cannot_be_worked_out_is_only_disabled(engine):
    await _turn_off(engine, "unset")
    await _says_it_is_only_disabled(engine, "unset")
    health = (await system_routes.health_check())["devices"]
    assert health["disabled"] == 2 and health["disconnected"] == 1  # "off" and "unset"; "broken"
    assert HeartbeatCollector(engine.state, engine.devices)._get_devices_error() == 1  # "broken"

    # A save after it leaves it as it is.
    await engine._sync_devices()
    await _says_it_is_only_disabled(engine, "unset")


async def test_enabled_again_it_says_why(engine):
    await _turn_off(engine, "unset")
    await _turn_off(engine, "unset", enabled=True)
    assert engine.devices.status_of("unset") == "settings_failed"
    assert engine.state.get("device.unset.offline_reason") == INVALID_CONFIG
    assert engine.state.get("device.unset.presence") == "offline"


async def test_a_start_does_not_name_a_disabled_device_it_could_not_work_out(engine, caplog):
    import logging

    for device_id in ("unset", "broken", "lost"):
        await engine.devices.remove_device(device_id)
    engine.project.devices = [
        DeviceConfig(id="unset", driver=BAD, name="Amplifier", enabled=False),
        DeviceConfig(id="split", driver=SPLIT, name="Bridge", enabled=False),
    ]
    run = StartRun()
    with caplog.at_level(logging.INFO):
        await engine._add_devices_at_start(run)
    assert run.named == []
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING
                and ("'unset'" in r.getMessage() or "'split'" in r.getMessage())]
    # The log still holds why, for whoever looks before turning it on.
    assert [r for r in caplog.records
            if "'unset'" in r.getMessage() and "could not be worked out" in r.getMessage()]
    for device_id in ("unset", "split"):
        await _says_it_is_only_disabled(engine, device_id)


async def test_a_running_device_turned_off_stops_though_its_settings_can_no_longer_be_worked_out(engine):
    driver = engine.devices.get_driver("live")
    registry.register_driver(_driver_class(GOOD, default_config="port=23"))
    await _turn_off(engine, "live")
    await _says_it_is_only_disabled(engine, "live")
    assert not driver.get_state("connected")


async def test_its_driver_put_right_works_out_a_disabled_device_too(engine):
    await _turn_off(engine, "unset")
    registry.register_driver(_driver_class(BAD, default_config={"port": 23}))
    assert await engine.devices.reload_driver(BAD) == []
    assert engine.devices.status_of("unset") == "disabled"
    assert engine.devices.device_record("unset").resolved
    assert "unset" in engine.simulation._project_device_ids()


# --- whose mistake it is ------------------------------------------------------


async def test_a_mistake_in_the_driver_is_said_to_be_the_driver_s(engine):
    """Its defaults written as text, or its bridge ports as a map: no device
    on it can be worked out, so its page offers Report a problem and its card
    does not send the integrator to Edit."""
    engine.project.devices.append(DeviceConfig(id="split", driver=SPLIT, name="Bridge"))
    await engine._sync_devices()
    for device_id, driver_id in (("unset", BAD), ("split", SPLIT)):
        assert engine.devices.get_device_info(device_id)["driver_at_fault"] is True, device_id
        detail = engine.state.get(f"device.{device_id}.offline_detail")
        assert f"The cause is in the driver '{driver_id}'" in detail
        assert "Check them under Edit" not in detail
        assert "driver_at_fault" not in engine.state.get_namespace(f"device.{device_id}.")


async def test_a_mistake_in_its_bridge_s_driver_is_not_said_to_be_its_own_driver_s(engine):
    engine.project.devices += [
        DeviceConfig(id="split", driver=SPLIT, name="Bridge"),
        DeviceConfig(id="behind", driver=GOOD, name="Screen"),
    ]
    engine.project.connections["behind"] = {"bridge": "split", "bridge_port": "p1"}
    await engine._sync_devices()
    assert engine.devices.status_of("behind") == "settings_failed"
    assert "driver_at_fault" not in engine.devices.get_device_info("behind")
    detail = engine.state.get("device.behind.offline_detail")
    assert GOOD not in detail
    assert "check the bridge's device page" in detail


async def test_the_driver_s_mistake_is_forgotten_once_the_driver_is_put_right(engine):
    assert engine.devices.get_device_info("unset")["driver_at_fault"] is True
    registry.register_driver(_driver_class(BAD, default_config={"port": 23}))
    await engine.devices.reconnect_device("unset")
    await engine.wait_for_device_bringup()
    assert engine.state.get("device.unset.connected") is True
    assert "driver_at_fault" not in engine.devices.get_device_info("unset")


# --- a device whose settings cannot be worked out, over time ----------------


async def test_once_its_settings_can_be_worked_out_a_save_brings_it_up(engine):
    registry.register_driver(_driver_class(BAD, default_config={"port": 23}))
    await engine._sync_devices()
    assert engine.devices.device_record("unset").status == "running"
    assert engine.devices.get_driver("unset") is not None
    assert engine.state.get("device.unset.offline_reason") is None


async def test_deleted_from_the_project_it_is_gone_from_every_reader(engine):
    engine.project.devices = [d for d in engine.project.devices if d.id != "unset"]
    await engine._sync_devices()
    assert "unset" not in {e["id"] for e in engine.devices.list_devices()}
    assert engine.devices.device_record("unset") is None
    assert engine.state.get_namespace("device.unset.") == {}
    with pytest.raises(DeviceNotFoundError):
        engine.devices.get_device_info("unset")


async def test_reconnect_works_its_settings_out_again(engine):
    await engine.devices.reconnect_device("unset")
    assert engine.devices.device_record("unset").status == "settings_failed"

    registry.register_driver(_driver_class(BAD, default_config={"port": 23}))
    await engine.devices.reconnect_device("unset")
    assert engine.devices.device_record("unset").status == "running"
    await engine.wait_for_device_bringup()
    assert engine.state.get("device.unset.connected") is True


async def test_reloading_its_driver_works_its_settings_out_again(engine):
    registry.register_driver(_driver_class(BAD, default_config={"port": 23}))
    reconnected = await engine.devices.reload_driver(BAD)
    assert reconnected == ["unset"]
    assert engine.devices.device_record("unset").status == "running"


async def test_a_device_waiting_for_its_driver_moved_onto_one_it_cannot_work_out_says_so(engine):
    engine.project.devices[2].driver = BAD
    await engine._sync_devices()
    assert engine.devices.device_record("lost").status == "settings_failed"
    assert engine.state.get("device.lost.orphaned") is None


async def test_reload_reaches_only_the_devices_a_driver_runs_or_could_not_set_up(engine):
    assert await engine.devices.reload_driver(GOOD) == ["live"]
    assert engine.devices.device_record("off").status == "disabled"


async def test_a_device_whose_driver_cannot_say_whether_it_is_a_bridge_stays_kept_at_each_save(engine):
    engine.project.devices.append(DeviceConfig(id="split", driver=SPLIT, name="Bridge"))
    engine.project.connections["split"] = {"host": "192.0.2.15"}
    await engine._sync_devices()
    assert engine.devices.status_of("split") == "settings_failed"
    assert engine.state.get("device.split.offline_reason") == INVALID_CONFIG
    assert SPLIT in engine.state.get("device.split.offline_detail")

    await engine._sync_devices()
    assert engine.devices.status_of("split") == "settings_failed"
    assert engine.devices.get_driver("split") is None


async def test_a_save_leaves_a_device_kept_for_the_same_reason_as_it_is(engine, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="openavc.core.device_manager"):
        await engine._sync_devices()
    assert not [r for r in caplog.records if "Removed device 'unset'" in r.getMessage()]
    assert engine.devices.status_of("unset") == "settings_failed"


async def test_one_device_that_cannot_be_tried_again_does_not_stop_a_driver_reload(engine, monkeypatch):
    engine.project.devices.append(DeviceConfig(id="unset2", driver=BAD, name="Amplifier 2"))
    await engine._sync_devices()
    registry.register_driver(_driver_class(BAD, default_config={"port": 23}))
    work_out = engine.devices.work_out

    def flaky(device_id: str) -> dict:
        if device_id == "unset":
            raise RuntimeError("the project is being replaced")
        return work_out(device_id)

    monkeypatch.setattr(engine.devices, "work_out", flaky)
    assert await engine.devices.reload_driver(BAD) == ["unset2"]
    assert engine.devices.status_of("unset") == "settings_failed"
