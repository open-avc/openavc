"""The device audit's HTTP and WebSocket doors.

Routes are called as functions against a real ``AuditManager`` and a stub
engine whose project holds real device models; the network check is replaced
with a stand-in so no listener opens. The route table's auth and rate tier
are pinned in ``test_route_auth_posture.py`` and ``test_rate_limit_tiers.py``.
"""

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from openavc.api.models import AuditStartRequest, AuditTesterRequest
from openavc.api.routes import audit as routes
from openavc.audit import footprint as fpmod
from openavc.audit.report import ReportStore
from openavc.audit.session import AuditManager
from openavc.core.event_bus import EventBus
from openavc.core.project_loader import DeviceConfig
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import _DRIVER_REGISTRY


class _AcmeAuditDriver(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_audit_api", "name": "Acme", "manufacturer": "Acme",
        "category": "utility", "transport": "tcp", "default_config": {"port": 7000},
        "commands": {}, "state_variables": {}, "config_schema": {},
    }


_DRIVER_REGISTRY["acme_audit_api"] = _AcmeAuditDriver


class FakeDevices:
    """The device manager's pause surface, recording what it was asked. A
    device paused by hand reads paused from its state flag, as the real
    manager reads it."""

    def __init__(self, running: set[str], state: StateStore | None = None):
        self.running = running
        self.state = state
        self.paused: set[str] = set()
        self.calls: list[tuple[str, str]] = []

    async def pause_device(self, device_id, ttl=None, purpose=None):
        from openavc.core.device_manager import DeviceNotFoundError

        if device_id not in self.running:
            raise DeviceNotFoundError(device_id)
        self.paused.add(device_id)
        self.calls.append(("pause", device_id))

    async def resume_device(self, device_id):
        self.paused.discard(device_id)
        self.calls.append(("resume", device_id))

    def is_paused(self, device_id):
        flagged = self.state is not None and bool(self.state.get(f"device.{device_id}.paused"))
        return device_id in self.paused or flagged

    def runs(self, device_id):
        return device_id in self.running


class FakeCheck:
    """Stands in for the network check: no listener, a finished footprint."""

    def __init__(self, session):
        from openavc.audit.footprint import Footprint

        self.session = session
        self.status = "idle"
        self.error = ""
        self.activities = {key: fpmod.Activity(key) for key in fpmod.ACTIVITIES}
        self.footprint = Footprint(address=session.target.address, ip=session.target.ip)
        self.footprint.verdict = {"state": "unknown", "sentence": "OpenAVC can see this device "
                                  "but does not recognize it.", "catalog": {"used": "none"}}

    async def run(self):
        self.footprint.finished_at = self.footprint.started_at + 1
        return self.footprint


@pytest.fixture
def wired(monkeypatch, tmp_path):
    state = StateStore()
    state.set_event_bus(EventBus())
    project = SimpleNamespace(
        devices=[
            DeviceConfig(id="lobby", driver="acme_audit_api", name="Lobby Display",
                         config={"host": "127.0.0.1"}),
            DeviceConfig(id="spare", driver="acme_audit_api", name="Spare",
                         config={"host": "127.0.0.1"}, enabled=False),
            DeviceConfig(id="other", driver="acme_audit_api", name="Hall",
                         config={"host": "10.9.9.9"}),
        ],
        connections={},
    )
    devices = FakeDevices(running={"lobby", "other"}, state=state)
    engine = SimpleNamespace(project=project, state=state, devices=devices)
    manager = AuditManager(devices)
    store = ReportStore(tmp_path / "audit_reports")

    async def fake_open(session, _discovery):
        check = FakeCheck(session)
        session.check = check
        session.add_state_provider(lambda: fpmod.check_state(session))
        return check

    monkeypatch.setattr(routes, "_get_engine", lambda: engine)
    monkeypatch.setattr(routes, "open_for_session", fake_open)
    for name in ("_manager", "_discovery", "_store"):
        monkeypatch.setattr(routes, name, None)
    routes.configure(manager, discovery=None, store=store)
    yield SimpleNamespace(engine=engine, devices=devices, manager=manager, store=store)


# ---------------------------------------------------------------------------
# Request models declare every field
# ---------------------------------------------------------------------------


def test_the_request_models_declare_every_field_and_refuse_others():
    assert set(AuditStartRequest.model_fields) == {
        "address", "pause", "extended", "snmp_communities", "from_device", "follows_report",
    }
    assert set(AuditTesterRequest.model_fields) == {
        "name", "company", "email", "notes", "leave_out_serial",
    }
    with pytest.raises(ValidationError):
        AuditStartRequest(address="10.0.0.5", port_range="extended")
    with pytest.raises(ValidationError):
        AuditTesterRequest(phone="555")
    with pytest.raises(ValidationError):
        AuditStartRequest(address="")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


async def test_conflicts_lists_running_project_devices_at_the_address(wired):
    wired.engine.state.set("device.lobby.connected", True)
    result = await routes.audit_conflicts(address="127.0.0.1")
    assert result["ip"] == "127.0.0.1" and result["resolved"] is True
    assert [(d["device_id"], d["device_name"], d["connected"]) for d in result["devices"]] == [
        ("lobby", "Lobby Display", True),
    ]
    assert result["devices"][0]["port"] == 7000


async def test_a_device_set_up_by_host_name_is_the_device_at_its_address(wired, monkeypatch):
    """A project device whose host is a name that resolves to the audited
    address is listed to pause, and connecting is refused while it runs."""
    real = fpmod.resolve_address

    async def resolve(address):
        return "127.0.0.1" if address == "amp.lab" else await real(address)

    monkeypatch.setattr(fpmod, "resolve_address", resolve)
    wired.engine.project.devices.append(
        DeviceConfig(id="named", driver="acme_audit_api", name="Amp by name",
                     config={"host": "amp.lab"}),
    )
    wired.devices.running.add("named")
    result = await routes.audit_conflicts(address="127.0.0.1")
    assert [d["device_id"] for d in result["devices"]] == ["lobby", "named"]

    from openavc.audit.sandbox import target_names, unpaused_devices_at

    names = await target_names(wired.engine.project, "127.0.0.1", "127.0.0.1")
    assert names == ["127.0.0.1", "amp.lab"]
    # What connecting checks: both run, so the audit would share the device.
    assert unpaused_devices_at(wired.engine.project, wired.devices, names) == [
        "Lobby Display", "Amp by name",
    ]


async def test_a_simulated_device_is_still_paused_for_the_audit(wired):
    """A running simulation points Hall at the simulator on this computer,
    but stopping it sends Hall straight back to the equipment beside the
    audit: the audit reads each device as the project sets it."""
    from openavc.audit.sandbox import target_names, unpaused_devices_at
    from openavc.core.device_config import connection_of, dialled_record

    hall = {"id": "other", "name": "Hall", "driver": "acme_audit_api",
            "config": {"host": "10.9.9.9"}}
    at_simulator = connection_of(dialled_record(hall, {"host": "127.0.0.1", "port": 19400}))
    assert at_simulator.simulated
    wired.devices.connections_now = lambda: [at_simulator]

    rows = (await routes.audit_conflicts("10.9.9.9"))["devices"]
    assert [r["device_id"] for r in rows] == ["other"]
    names = await target_names(wired.engine.project, "10.9.9.9", "10.9.9.9")
    assert unpaused_devices_at(wired.engine.project, wired.devices, names) == ["Hall"]


async def test_a_device_that_is_not_running_does_not_block_the_audit(wired):
    """A project device at the address whose driver is not installed (or that
    is disabled) holds no connection: the audit starts without pausing it,
    says so, and connecting is not refused because of it."""
    from openavc.audit.sandbox import unpaused_devices_at

    wired.engine.state.set("device.spare.orphaned", True)
    started = await routes.start_session(
        AuditStartRequest(address="127.0.0.1", pause=["lobby", "spare"]),
    )
    session = wired.manager.current()
    assert [p.device_id for p in session.paused] == ["lobby"]
    assert any(
        e.kind == "device.not_running" and e.text == "Spare is not running, so the audit had "
        "nothing to pause." for e in session.timeline
    )
    wired.engine.project.devices[1].enabled = True  # enabled, its driver missing
    # The first step says it is not running, not that it will be paused.
    rows = (await routes.audit_conflicts("127.0.0.1"))["devices"]
    assert {r["device_id"]: r["running"] for r in rows if r["device_id"] in ("lobby", "spare")} == {
        "lobby": True, "spare": False,
    }
    wired.devices.paused.add("lobby")
    assert unpaused_devices_at(wired.engine.project, wired.devices, ["127.0.0.1"]) == []
    await routes.end_session(started["session"]["session_id"])


@pytest.mark.parametrize("held_by", ["its driver could not set it up", "it is disabled"])
async def test_connecting_is_not_refused_for_a_device_no_driver_runs(wired, monkeypatch, held_by):
    """A project device at the address that no driver runs holds no
    connection and cannot be paused, so connecting goes ahead: one its driver
    could not set up (enabled, with no driver), and one that is disabled."""
    wired.engine.project.devices.append(
        DeviceConfig(id="broken", driver="acme_audit_api", name="Broken Amp",
                     config={"host": "127.0.0.1"},
                     enabled=held_by != "it is disabled"),
    )
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["lobby"]))
    session_id = started["session"]["session_id"]
    wired.engine.state.set("device.lobby.paused", True)  # as the real pause writes it
    wired.manager.current().runs.append(SimpleNamespace(driver_id="acme_audit_api"))
    listened: list[str] = []

    async def fake_listen(session, run):
        listened.append(run.driver_id)

    monkeypatch.setattr(routes, "start_listen", fake_listen)
    await routes.connect_and_listen(session_id)
    assert listened == ["acme_audit_api"]
    await routes.end_session(session_id)


SHARED_SENTENCE = (
    "Lobby Display in this project uses this device and is not paused. Pause it on its "
    "device page, or finish this audit and start a new one, which pauses it."
)


@pytest.mark.parametrize("door", ["network check", "connect"])
async def test_neither_door_reaches_the_device_while_a_project_device_uses_it(
    wired, monkeypatch, door,
):
    """The network check and the driver both reach the audited device, so
    each refuses, in the same words, while a project device at the address
    runs and is not paused (resumed by hand, or not listed to pause when the
    audit started). Refused, the check has not run and runs once the device
    is paused, a paused device that is asleep included: it reads asleep, and
    is still paused."""
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1"))
    session_id = started["session"]["session_id"]
    session = wired.manager.current()
    session.runs.append(SimpleNamespace(driver_id="acme_audit_api"))
    listened: list[str] = []

    async def fake_listen(session, run):
        listened.append(run.driver_id)

    monkeypatch.setattr(routes, "start_listen", fake_listen)
    call = routes.run_network_check if door == "network check" else routes.connect_and_listen

    with pytest.raises(HTTPException) as exc:
        await call(session_id)
    assert (exc.value.status_code, exc.value.detail) == (409, SHARED_SENTENCE)
    assert session.check.status == "idle" and listened == []

    wired.engine.state.set_batch({
        "device.lobby.paused": True,  # as a Live Test pause writes it
        "device.lobby.asleep": True,
        "device.lobby.presence": "asleep",
    })
    await call(session_id)
    assert session.check.status != "idle" if door == "network check" else listened
    await wired.manager.shutdown()


async def test_the_conflicts_list_says_paused_as_the_device_manager_answers(wired):
    await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["lobby"]))
    rows = (await routes.audit_conflicts("127.0.0.1"))["devices"]
    assert {r["device_id"]: r["paused"] for r in rows} == {"lobby": True}
    await wired.manager.shutdown()


def test_no_audit_module_reads_the_pause_flag_itself():
    """Whether a project device is paused is the device manager's answer
    (``is_paused``): an audit module or its route reading the state key
    could disagree with it."""
    import re
    from pathlib import Path

    import openavc

    root = Path(openavc.__file__).parent
    reads = re.compile(r"\}\.paused\b|\+\s*[\"']paused[\"']")
    found = [
        f"{path.relative_to(root)}:{n}"
        for path in [*sorted((root / "audit").glob("*.py")), root / "api" / "routes" / "audit.py"]
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if reads.search(line)
    ]
    assert found == []


async def test_a_closing_page_cancels_only_when_no_other_page_follows(wired, monkeypatch):
    monkeypatch.setattr(routes, "CLOSE_GRACE_SECONDS", 0.05)
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1"))
    session_id = started["session"]["session_id"]
    session = wired.manager.current()
    unsubscribe = session.subscribe(lambda _m: None)  # another tab
    await routes.end_session(session_id, cancel=True, when_alone=True)
    await asyncio.sleep(0.2)
    assert wired.manager.current() is session
    unsubscribe()
    await routes.end_session(session_id, cancel=True, when_alone=True)
    await asyncio.sleep(0.2)
    assert wired.manager.current() is None and session.status == "cancelled"


async def test_the_driver_waits_for_the_network_check(wired):
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1"))
    session_id = started["session"]["session_id"]
    session = wired.manager.current()
    session.check = SimpleNamespace(status="running")
    with pytest.raises(HTTPException) as exc:
        await routes.set_driver(session_id, routes.AuditDriverRequest(driver_id="acme_audit_api"))
    assert exc.value.status_code == 409 and exc.value.detail == routes.CHECK_RUNNING
    with pytest.raises(HTTPException) as exc:
        await routes.connect_and_listen(session_id)
    assert exc.value.detail == routes.CHECK_RUNNING
    session.check = None
    await routes.end_session(session_id)


async def test_start_pauses_then_finish_resumes(wired):
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["lobby"]))
    session_id = started["session"]["session_id"]
    assert started["session"]["paused"] == [
        {"device_id": "lobby", "name": "Lobby Display", "owned": True},
    ]
    assert wired.devices.paused == {"lobby"}
    current = await routes.current_session()
    assert current["session"]["session_id"] == session_id
    assert current["session"]["check"]["status"] == "idle"

    ended = await routes.end_session(session_id)
    assert ended["session"]["status"] == "finished"
    assert wired.devices.paused == set()
    assert (await routes.current_session())["session"] is None


async def test_a_shutdown_ends_the_audit_without_reconnecting_what_it_paused(wired):
    """The server is stopping: the engine's stop disconnects every device next,
    and a reconnect on the way down would dial the real equipment and send it
    the settings waiting for it. A pause is not kept, so the next start
    connects the device as usual."""
    await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["lobby"]))
    session = wired.manager.current()
    assert wired.devices.paused == {"lobby"}

    await wired.manager.shutdown()

    assert session.status == "shutdown"
    assert ("resume", "lobby") not in wired.devices.calls
    assert not any(e.kind == "device.resumed" for e in session.timeline)


async def test_start_refusals_say_why(wired):
    with pytest.raises(HTTPException) as exc:
        await routes.start_session(AuditStartRequest(address="no-such-device.invalid"))
    assert exc.value.status_code == 400 and "could not find" in exc.value.detail

    with pytest.raises(HTTPException) as exc:
        await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["ghost"]))
    assert exc.value.status_code == 404

    await routes.start_session(AuditStartRequest(address="127.0.0.1"))
    with pytest.raises(HTTPException) as exc:
        await routes.start_session(AuditStartRequest(address="127.0.0.1"))
    assert exc.value.status_code == 409
    assert exc.value.detail == "An audit is already running. Finish it first."
    await wired.manager.shutdown()


async def test_the_check_runs_once_and_its_result_reaches_the_state(wired):
    import asyncio

    started = await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["lobby"]))
    session_id = started["session"]["session_id"]
    got: list[dict] = []
    wired.manager.current().subscribe(got.append)
    await routes.run_network_check(session_id)
    with pytest.raises(HTTPException) as exc:
        await routes.run_network_check(session_id)
    assert exc.value.status_code == 409
    for _ in range(50):
        if wired.manager.current().footprint is not None:
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.01)
    state = (await routes.current_session())["session"]
    assert state["check"]["status"] == "done"
    assert state["check"]["result"]["verdict"]["state"] == "unknown"
    assert "network_check" in state["steps"]
    assert got[-1]["type"] == "audit.state"
    assert got[-1]["state"]["check"]["status"] == "done"
    await wired.manager.shutdown()


class BrokenCheck(FakeCheck):
    """A network check that raises part-way."""

    async def run(self):
        raise OSError("the adapter went away")


async def test_a_check_that_raises_fails_with_its_reason(wired, monkeypatch):
    async def broken_open(session, _discovery):
        check = BrokenCheck(session)
        session.check = check
        session.add_state_provider(lambda: fpmod.check_state(session))
        return check

    monkeypatch.setattr(routes, "open_for_session", broken_open)
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["lobby"]))
    session_id = started["session"]["session_id"]
    got: list[dict] = []
    wired.manager.current().subscribe(got.append)
    await routes.run_network_check(session_id)
    for _ in range(50):
        if wired.manager.current().check.status == "failed":
            break
        await asyncio.sleep(0.01)
    error = (
        "The network check stopped: the adapter went away. Start a new audit to run it again."
    )
    assert got[-1]["state"]["check"]["status"] == "failed"
    assert got[-1]["state"]["check"]["error"] == error
    assert [e.text for e in wired.manager.current().timeline if e.kind == "check.failed"] == [error]
    await wired.manager.shutdown()


class HangingCheck(FakeCheck):
    """A network check still running when the audit is cancelled."""

    async def run(self):
        await asyncio.Event().wait()


async def test_cancelling_during_the_check_sends_one_ended_state_naming_the_report(
    wired, monkeypatch,
):
    async def hanging_open(session, _discovery):
        check = HangingCheck(session)
        session.check = check
        session.add_state_provider(lambda: fpmod.check_state(session))
        return check

    monkeypatch.setattr(routes, "open_for_session", hanging_open)
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["lobby"]))
    session_id = started["session"]["session_id"]
    heard: list[dict] = []
    wired.manager.current().subscribe(heard.append)
    await routes.run_network_check(session_id)
    await asyncio.sleep(0.01)

    reply = await routes.end_session(session_id, cancel=True)

    ended = [
        m["state"] for m in heard
        if m["type"] == "audit.state" and m["state"]["status"] != "active"
    ]
    assert [s["status"] for s in ended] == ["cancelled"], (
        "an ending sends its state once, when the report is saved"
    )
    assert ended[0]["report_name"]
    assert ended[0]["check"]["status"] == "cancelled"
    assert wired.store.path(ended[0]["report_name"]) is not None
    assert reply["session"]["report_name"] == ended[0]["report_name"]
    # What happened during the ending still reaches the page.
    kinds = [m["entry"]["kind"] for m in heard if m["type"] == "audit.timeline"]
    assert "session.ended" in kinds


async def test_tester_report_and_recent_reports(wired):
    import asyncio

    started = await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["lobby"]))
    session_id = started["session"]["session_id"]
    with pytest.raises(HTTPException) as exc:
        await routes.session_report(session_id)
    assert exc.value.status_code == 409

    session = wired.manager.current()
    session.check = FakeCheck(session)
    await routes.run_network_check(session_id)
    await asyncio.sleep(0.05)

    tester = await routes.set_tester(
        session_id, AuditTesterRequest(name=" Pat ", company="", notes="Bench unit"),
    )
    assert tester["session"]["tester"] == {
        "name": "Pat", "notes": "Bench unit", "leave_out_serial": False,
    }

    record = await routes.session_report(session_id, format="json")
    assert record["report_version"] == 2
    assert record["session"]["tester"] == {"name": "Pat", "notes": "Bench unit"}

    response = await routes.session_report(session_id)
    assert response.media_type == "application/zip"
    name = response.filename
    assert name.startswith("openavc-device-audit-")
    with zipfile.ZipFile(io.BytesIO(wired.store.path(name).read_bytes())) as zf:
        assert set(zf.namelist()) == {"summary.html", "report.json", "timeline.txt", "log.txt", "README.txt"}

    listed = await routes.list_reports()
    assert [r["name"] for r in listed["reports"]] == [name]
    assert (await routes.get_report(name)).filename == name
    with pytest.raises(HTTPException):
        await routes.get_report("../../system.json")

    # Finishing saves the whole story over the same file.
    await routes.end_session(session_id)
    assert [r["name"] for r in (await routes.list_reports())["reports"]] == [name]
    with zipfile.ZipFile(io.BytesIO(wired.store.path(name).read_bytes())) as zf:
        report = json.loads(zf.read("report.json"))
    assert report["session"]["status"] == "finished"

    assert await routes.delete_report(name) == {"deleted": name}
    with pytest.raises(HTTPException) as exc:
        await routes.delete_report(name)
    assert exc.value.status_code == 404


async def test_a_session_that_ended_is_not_found(wired):
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1"))
    session_id = started["session"]["session_id"]
    await routes.end_session(session_id, cancel=True)
    for call in (routes.run_network_check, routes.end_session):
        with pytest.raises(HTTPException) as exc:
            await call(session_id)
        assert exc.value.status_code == 404


# ---------------------------------------------------------------------------
# The WebSocket subscription
# ---------------------------------------------------------------------------


class _Hub:
    def __init__(self):
        self.sent: list[tuple[object, dict]] = []

    def send(self, ws, message):
        self.sent.append((ws, message))

    def client_type_of(self, ws):
        return "programmer"


async def test_a_programmer_subscribes_and_only_it_hears(wired):
    from openavc.api import ws as wsmod
    from tests.test_websocket_protocol import FakeWS, _make_engine

    engine = _make_engine()
    engine.ws = _Hub()
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1"))
    session_id = started["session"]["session_id"]
    first, second = FakeWS(), FakeWS()
    with patch("openavc.api._engine._engine", engine):
        await wsmod._handle_message(first, {"type": "audit.subscribe", "session_id": session_id},
                                    "programmer")
        assert first.sent[0]["type"] == "audit.state"
        assert first.sent[0]["state"]["session_id"] == session_id

        wired.manager.current().add_timeline("check.ports", "Open: 23.")
        assert [(ws, m["type"]) for ws, m in engine.ws.sent] == [(first, "audit.timeline")]

        await wsmod._handle_message(first, {"type": "audit.unsubscribe"}, "programmer")
        wired.manager.current().add_timeline("check.ports", "Not delivered.")
        assert len(engine.ws.sent) == 1

        # A stale session id is an error, not a silent subscription.
        await wsmod._handle_message(second, {"type": "audit.subscribe", "session_id": "gone"},
                                    "programmer")
        assert second.sent[0]["type"] == "error"
        assert "ended" in second.sent[0]["message"]

        # A panel cannot listen in.
        panel = FakeWS()
        await wsmod._handle_message(panel, {"type": "audit.subscribe", "session_id": session_id},
                                    "panel")
        assert panel.sent[0]["type"] == "error"

        # A page that comes back after the audit ended (its socket reconnected
        # past the idle timeout) is told how it ended, and hears nothing more.
        await wired.manager.finish(session_id, "expired")
        late = FakeWS()
        await wsmod._handle_message(late, {"type": "audit.subscribe", "session_id": session_id},
                                    "programmer")
        assert late.sent[0]["type"] == "audit.state"
        assert late.sent[0]["state"]["status"] == "expired"
        assert id(late) not in wsmod._audit_subscriptions
    wsmod._cleanup_audit_subscription(id(first))
    await wired.manager.shutdown()


async def test_every_message_is_numbered_and_a_reply_says_the_last_number(wired):
    """A reply can reach the browser after a message sent later, so the state
    says the number of the last message sent before it was taken."""
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1"))
    session_id = started["session"]["session_id"]
    session = wired.manager.current()
    heard: list[dict] = []
    session.subscribe(heard.append)
    base = session.seq  # the start has already sent its own

    session.add_timeline("check.ports", "Open: 23.")
    reply = await routes.set_tester(session_id, AuditTesterRequest(name="Pat"))
    session.add_timeline("check.ports", "Open: 80.")

    assert [m["seq"] for m in heard] == [base + 1, base + 2, base + 3]
    assert heard[1]["type"] == "audit.state"
    assert reply["session"]["seq"] == base + 2
    assert reply["session"]["tester"] == heard[1]["state"]["tester"] | {"name": "Pat"}


def test_every_action_sends_its_state_before_it_replies():
    """The wizard ignores a reply older than a message it has applied. That
    loses nothing only if the reply's state also went out as a message."""
    import inspect

    missing = []
    for route in routes.router.routes:
        if not ({"POST", "PATCH"} & set(getattr(route, "methods", ()) or ())):
            continue
        source = inspect.getsource(route.endpoint)
        if 'return {"session": session.to_dict()}' not in source:
            continue
        if route.endpoint is routes.start_session:
            continue  # a new session: nothing is subscribed to it yet
        if "session.publish_state()" not in source:
            missing.append(route.endpoint.__name__)
    assert missing == []


async def test_a_disconnect_drops_the_subscription(wired):
    from openavc.api import ws as wsmod
    from tests.test_websocket_protocol import FakeWS, _make_engine

    engine = _make_engine()
    engine.ws = _Hub()
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1"))
    client = FakeWS()
    with patch("openavc.api._engine._engine", engine):
        await wsmod._handle_message(
            client, {"type": "audit.subscribe", "session_id": started["session"]["session_id"]},
            "programmer",
        )
    assert id(client) in wsmod._audit_subscriptions
    wsmod._cleanup_audit_subscription(id(client))
    wired.manager.current().add_timeline("check.ports", "Nobody to hear it.")
    assert engine.ws.sent == []
    await wired.manager.shutdown()


async def test_send_saves_the_report_and_sends_that_file(wired, monkeypatch):
    """Send on the report step saves the report, then sends that file; the
    ended notice's Send sends the saved file as it is. Each file built has
    its own report_id, and an audit started from a problem report's Sent
    screen names that report."""
    import asyncio
    import uuid

    from openavc.support import report_upload

    sent = []

    async def fake_upload(path, kind, report_id, **_):
        sent.append((path.name, kind, report_id))
        return report_upload.UploadResult(True, reference="R-CCCCCC", status=200)

    monkeypatch.setattr(report_upload, "upload_report", fake_upload)
    follows = {"report_id": str(uuid.uuid4()), "reference": "R-7K3QXM"}
    started = await routes.start_session(AuditStartRequest(
        address="127.0.0.1", pause=["lobby"], from_device="lobby", follows_report=follows,
    ))
    session_id = started["session"]["session_id"]
    session = wired.manager.current()
    session.check = FakeCheck(session)
    await routes.run_network_check(session_id)
    await asyncio.sleep(0.05)

    answer = await routes.send_session_report(session_id)
    assert (answer["sent"], answer["reference"]) == (True, "R-CCCCCC")
    assert answer["report_url"] == report_upload.report_url()
    name = answer["name"]
    with zipfile.ZipFile(wired.store.path(name)) as zf:
        report = json.loads(zf.read("report.json"))
    uuid.UUID(report["report_id"])
    assert report["report_kind"] == "device_audit"
    assert report["session"]["follows_report"] == follows
    assert sent == [(name, "device_audit", report["report_id"])]

    await routes.send_report(name)
    assert sent[-1] == (name, "device_audit", report["report_id"])

    await routes.session_report(session_id)  # Download builds the file again
    with zipfile.ZipFile(wired.store.path(name)) as zf:
        assert json.loads(zf.read("report.json"))["report_id"] != report["report_id"]
    with pytest.raises(HTTPException) as exc:
        await routes.send_report("openavc-device-audit-gone-20260101-0000.zip")
    assert exc.value.status_code == 404
    await routes.end_session(session_id)
