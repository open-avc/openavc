"""Connect and listen: the driver brought up as production does, watched closely.

Against a loopback fake device, with the listening window shortened: the
timeline (first bytes, first reply, connected, first reports), the window,
the status table with the rules behind an empty value, contract faults, the
live messages the wizard gets, a connection that fails with its reason, the
front-panel check, and teardown.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from openavc.api.models import (
    AuditConnectionRequest,
    AuditDriverRequest,
    AuditFrontPanelRequest,
    AuditStartRequest,
)
from openavc.api.routes import audit as routes
from openavc.audit.commands import commands_for
from openavc.audit.driver_choice import DriverChoice
from openavc.audit.listen import (
    DONE,
    FAILED,
    LISTENING,
    NOT_CONNECTED,
    next_step,
    start_listen,
)
from openavc.audit.listen import CHANGES_KEPT as LISTEN_CHANGES_KEPT
from openavc.audit.observe import EVENT_DETAIL_KEPT, REPLY_WINDOW_SECONDS
from openavc.audit.passes import DriverRun
from openavc.audit.session import AuditError, AuditOptions, AuditSession, AuditTarget
from openavc.core.device_traffic import get_traffic_recorder
from openavc.drivers.base import BaseDriver
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.registry import _DRIVER_REGISTRY
from openavc.utils.log_redaction import get_secret_registry
from tests.test_audit_api import wired  # noqa: F401  (the fixture)
from tests.helpers import refusing_tcp_port
from tests.listen_helpers import use_bind

DRIVER = {
    "id": "acme_listen",
    "name": "Acme Listen",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "tcp",
    "default_config": {"port": 1, "poll_interval": 0.1},
    "state_variables": {
        "power": {"type": "boolean", "label": "Power"},
        "volume": {"type": "integer", "label": "Volume"},
    },
    "commands": {},
    "polling": {"queries": ["PWR?\\r"]},
    "responses": [
        {"match": r"PWR=(\w+)", "set": {"power": "$1"}},
        {"match": r"VOL=(\d+)", "set": {"volume": "$1"}},
    ],
}

FAST = {"min_seconds": 0.6, "min_cycles": 3, "max_seconds": 5.0, "flush_seconds": 0.05}


@pytest.fixture
def driver():
    _DRIVER_REGISTRY["acme_listen"] = create_configurable_driver_class(DRIVER)
    yield
    _DRIVER_REGISTRY.pop("acme_listen", None)
    get_traffic_recorder().clear()
    get_secret_registry().clear()


async def _fake_web_device(power_gate: asyncio.Event):
    """Answers the connect check at once and its status once let."""

    async def handle(reader, writer):
        try:
            while head := await reader.readuntil(b"\r\n\r\n"):
                body = b""
                if not head.startswith(b"HEAD"):
                    await power_gate.wait()
                    body = b"PWR=on"
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%b" % (len(body), body))
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def _fake_device():
    """Answers each query with its power, and one line nothing understands."""

    async def handle(reader, writer):
        try:
            while True:
                await reader.readuntil(b"\r")
                writer.write(b"PWR=on\rLAMP=450\r")
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


def _session_and_run(port: int) -> tuple[AuditSession, DriverRun, list[dict]]:
    session = AuditSession("lst1", AuditTarget("127.0.0.1", "127.0.0.1"), AuditOptions())
    heard: list[dict] = []
    session.subscribe(heard.append)
    run = DriverRun(index=0, choice=DriverChoice(
        driver_id="acme_listen", identity={"name": "Acme Listen", "version": "1.0.0"},
    ))
    run.config = {"host": "127.0.0.1", "port": port}
    session.runs.append(run)
    return session, run, heard


async def _until(predicate, timeout: float = 8.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


async def test_connect_and_listen_records_the_whole_story(driver):
    server, port = await _fake_device()
    session, run, heard = _session_and_run(port)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == DONE)
        kinds = [e.kind for e in session.timeline]
        for kind in ("listen.connecting", "listen.first_tx", "listen.first_rx",
                     "listen.connected", "listen.reported", "listen.done"):
            assert kind in kinds, kind
        # No sign-in and no start-up steps: nothing is sent until the first poll.
        assert kinds.index("listen.connected") < kinds.index("listen.first_tx")
        assert kinds.index("listen.first_tx") < kinds.index("listen.first_rx")
        assert "contract.unmatched_response" in kinds

        state = listen.to_dict()
        assert state["declared"] == 2 and state["reported"] == 1
        table = {v["name"]: v for v in state["status_table"]["variables"]}
        assert table["power"]["reported"] and table["power"]["value"] is True
        # An empty value comes with the rule that would have set it.
        assert not table["volume"]["reported"]
        assert table["volume"]["sources"] == [r"a reply matching /VOL=(\d+)/"]
        assert state["contract"]["counts"]["unmatched_response"] >= 1
        assert state["traffic"]["sent"] >= 3  # polled at the driver's cadence
        assert state["traffic"]["not_captured"] is False

        # The wizard heard it live, in batches, and nobody else was told.
        traffic = [m for m in heard if m["type"] == "audit.traffic"]
        assert traffic and traffic[0]["entries"][0]["direction"] == "tx"
        assert any(m["type"] == "audit.listen" for m in heard)
        # The driver stays connected after the window, for the next step.
        assert run.active
    finally:
        await run.stop()
        server.close()
    assert not run.active and run.finished_at is not None
    assert run.sandbox.device_state() == {}
    assert run.to_dict()["listen"]["status"] == DONE


async def test_the_wizard_hears_that_the_run_has_started(driver):
    """The Connect reply leaves before the run starts, and the listen's own
    updates do not carry the run, so its start goes out as the whole state."""
    from openavc.audit.passes import open_runs

    server, port = await _fake_device()
    session, run, heard = _session_and_run(port)
    open_runs(session)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.connected_at is not None)
        states = [m["state"] for m in heard if m["type"] == "audit.state"]
        assert states and states[-1]["runs"][0]["started_at"] == run.started_at
        assert run.started_at is not None
    finally:
        await run.stop()
        server.close()


async def test_a_device_that_refuses_is_reported_with_its_reason(driver):
    with refusing_tcp_port() as port:
        session, run, _ = _session_and_run(port)
        try:
            listen = await start_listen(session, run, **FAST)
            # A refusal takes a couple of seconds to arrive on some systems, longer
            # than this shortened window, so the attempt ends as failed.
            await _until(lambda: listen.status == FAILED)
            assert listen.offline["code"] == "connection_refused"
            assert listen.offline["next_step"].startswith("OpenAVC keeps trying")
            assert "listen.failed" in [e.kind for e in session.timeline]
            assert NOT_CONNECTED != FAILED
        finally:
            await run.stop()


def test_a_setting_problem_is_fixed_on_the_connection_step():
    assert next_step("auth_failed").startswith("Change the setting on the Connection step")
    assert next_step("unreachable").startswith("OpenAVC keeps trying")


async def test_keep_listening_and_the_front_panel_check(driver):
    server, port = await _fake_device()
    session, run, _ = _session_and_run(port)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == LISTENING)
        before = listen.ends_at
        listen.extend(1.0)
        assert listen.ends_at > before
        listen.extend(100.0)
        assert listen.ends_at == pytest.approx(listen.started_at + FAST["max_seconds"])
        await _until(lambda: listen.status == DONE)
        with pytest.raises(AuditError, match="at most"):
            listen.extend()

        listen.answer_front_panel("showed", "turned the volume")
        panel = listen.to_dict()["front_panel"]
        assert panel["answer"] == "showed" and panel["note"] == "turned the volume"
        assert any(c["key"] == "power" for c in panel["changes"])
    finally:
        await run.stop()
        server.close()


async def test_past_what_the_report_keeps_the_listen_still_says_what_it_heard(driver):
    """A long, chatty attempt: the report keeps the first events of each kind
    and the first changes, and the status table and the front-panel check
    still read what came after."""
    server, port = await _fake_device()
    session, run, _ = _session_and_run(port)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == DONE)
        sandbox = listen.sandbox
        for i in range(EVENT_DETAIL_KEPT):
            sandbox.observer._on_contract(
                "type_mismatch", {"state": f"meter_{i}", "problem": "a number"},
            )
        sandbox.observer._on_contract("type_mismatch", {"state": "volume", "problem": "a word"})
        rows = {v["name"]: v for v in listen.status_table()["variables"]}
        assert rows["volume"]["problem"] == "a word"
        for i in range(LISTEN_CHANGES_KEPT):
            sandbox.state.set(f"device.{sandbox.device_id}.meter", i)
        sandbox.state.set(f"device.{sandbox.device_id}.volume", 7)
        listen.answer_front_panel("showed", "turned the volume")
        assert any(c["key"] == "volume" for c in listen.front_panel["changes"])
    finally:
        await run.stop()
        server.close()


async def test_nothing_to_listen_with_until_the_connection_is_set(driver):
    session = AuditSession("lst2", AuditTarget("127.0.0.1", "127.0.0.1"), AuditOptions())
    run = DriverRun(index=0, choice=DriverChoice(driver_id="acme_listen"))
    with pytest.raises(AuditError, match="connection settings"):
        await start_listen(session, run)


async def test_a_driver_that_owns_its_connection_is_named_as_such(driver):
    from openavc.drivers.base import BaseDriver

    class AcmeOwnSocket(BaseDriver):
        DRIVER_INFO = {
            "id": "acme_own", "name": "Acme Own", "transport": "tcp",
            "state_variables": {"power": {"type": "boolean"}},
        }

        async def _create_transport(self, transport_type):
            self._alive = True  # its own session, no platform transport

        def _link_alive(self):
            return True

        async def _initial_sync(self):
            self.set_state("power", True)

        async def send_command(self, command, params=None):
            return None

    _DRIVER_REGISTRY["acme_own"] = AcmeOwnSocket
    session = AuditSession("lst3", AuditTarget("127.0.0.1", "127.0.0.1"), AuditOptions())
    run = DriverRun(index=0, choice=DriverChoice(driver_id="acme_own"))
    run.config = {"host": "127.0.0.1", "port": 9}
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == DONE)
        assert listen.to_dict()["traffic"]["not_captured"] is True
    finally:
        await run.stop()
        _DRIVER_REGISTRY.pop("acme_own", None)


async def test_the_routes(wired, driver):  # noqa: F811
    server, port = await _fake_device()
    try:
        started = await routes.start_session(
            AuditStartRequest(address="127.0.0.1", pause=["lobby"]),
        )
        session_id = started["session"]["session_id"]
        await routes.run_network_check(session_id)
        await _until(lambda: wired.manager.current().footprint is not None)
        await routes.set_driver(session_id, AuditDriverRequest(driver_id="acme_listen"))
        with pytest.raises(HTTPException) as exc:
            await routes.front_panel_check(session_id, AuditFrontPanelRequest(answer="showed"))
        assert exc.value.status_code == 409

        # A project device at this address resumed by hand is refused.
        wired.devices.paused.discard("lobby")
        with pytest.raises(HTTPException) as exc:
            await routes.connect_and_listen(session_id)
        assert exc.value.status_code == 409 and "Lobby Display" in exc.value.detail
        wired.engine.state.set("device.lobby.paused", True)

        await routes.set_session_connection(session_id, AuditConnectionRequest(
            config={"host": "127.0.0.1", "port": port},
        ))
        result = await routes.connect_and_listen(session_id)
        assert "listen" in result["session"]["steps"]
        assert result["session"]["runs"][0]["listen"]["status"] in ("connecting", "listening")
        # Connecting again ends the first attempt before the second starts:
        # one driver on the device at a time.
        await routes.connect_and_listen(session_id)
        session = wired.manager.current()
        first, second = session.runs[0].listens
        assert first.status == "stopped" and not first.sandbox.started
        await _until(lambda: second.status == LISTENING)
        await routes.keep_listening(session_id)
        await routes.front_panel_check(session_id, AuditFrontPanelRequest(answer="did_not"))
        assert session.runs[0].listen.front_panel["answer"] == "did_not"
        await routes.end_session(session_id, cancel=True)
        assert not session.runs[0].active
    finally:
        server.close()
        await wired.manager.shutdown()


class _StuckClock:
    """``time`` with a ``time()`` that never moves: Windows' clock, which ticks
    every 15.6 ms, gives a write and the reply right after it one timestamp."""

    def __init__(self) -> None:
        import time

        self._time = time
        self._now = time.time()

    def time(self) -> float:
        return self._now

    def __getattr__(self, name):
        return getattr(self._time, name)


@pytest.mark.parametrize("clock", ["ticking", "coarse"])
async def test_a_value_the_driver_writes_before_the_device_answers_is_not_reported(
    driver, clock, monkeypatch,
):
    """A value from the driver's own config, written before the device said
    anything, is the driver's: "set by the driver", never "reported", and
    the timeline, the listen step and the summary count it the same way.
    The order decides, not the timestamps, which a coarse clock makes equal."""
    from openavc.audit.confidence import suggested_confidence
    from openavc.audit.report import build_report

    if clock == "coarse":
        stuck = _StuckClock()
        monkeypatch.setattr("openavc.audit.sandbox.time", stuck)
        monkeypatch.setattr("openavc.core.device_traffic.time", stuck)

    info = {**DRIVER, "id": "acme_zones", "state_variables": {
        **DRIVER["state_variables"], "zones": {"type": "integer", "label": "Zones"},
    }}
    base = create_configurable_driver_class(info)

    class AcmeZones(base):
        async def connect(self):
            self.set_state("zones", 2)  # from its config, before anything is sent
            await super().connect()

    _DRIVER_REGISTRY["acme_zones"] = AcmeZones
    server, port = await _fake_device()
    session, run, _ = _session_and_run(port)
    run.choice = DriverChoice(driver_id="acme_zones", identity={"name": "Acme", "version": "1"})
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == DONE)
        state = listen.to_dict()
        assert state["declared"] == 3 and state["reported"] == 1
        assert state.get("set_by_driver") == 1
        table = {v["name"]: v for v in state["status_table"]["variables"]}
        assert table["zones"]["value"] == 2
        assert not table["zones"]["reported"] and table["zones"]["set_by_driver"]
        assert table["power"]["reported"] and not table["power"]["set_by_driver"]
        texts = [e.text for e in session.timeline]
        assert not any(t.startswith("Zones reported") for t in texts)
        assert any(t.endswith("1 of 3 status values reported, 1 more set by the driver itself.")
                   for t in texts)
    finally:
        await run.stop()
        server.close()
        _DRIVER_REGISTRY.pop("acme_zones", None)
    section = build_report(session)["drivers"][0]
    reasons = [r["text"] for r in suggested_confidence(section)["reasons"]]
    assert "1 of 3 status values were reported. Never reported: Volume, Zones." in reasons


def test_the_counts_say_what_the_listen_step_says():
    from openavc.audit.confidence import suggested_confidence

    def section(*variables):
        attempt = {"connected_at": 1.0, "traffic": {"received": 5, "sent": 5},
                   "status_table": {"variables": list(variables)}}
        return {"attempts": [attempt]}

    power = {"name": "power", "label": "Power", "reported": True}
    error = {"name": "last_error", "label": "Last error", "reported": False}
    reasons = [r["text"] for r in suggested_confidence(section(power, error))["reasons"]]
    assert ("Every status value was reported (1 of 2, Last error aside: the driver writes it "
            "only when something goes wrong).") in reasons
    reasons = [r["text"] for r in suggested_confidence(
        section(power, {**error, "reported": True}))["reasons"]]
    assert "Every status value was reported (2 of 2)." in reasons


async def test_a_drop_after_listening_is_not_the_listen_attempts(driver):
    writers: list = []

    async def handle(reader, writer):
        writers.append(writer)
        try:
            while True:
                await reader.readuntil(b"\r")
                writer.write(b"PWR=on\r")
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    session, run, _ = _session_and_run(server.sockets[0].getsockname()[1])
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == DONE)
        for w in writers:
            w.close()  # the link drops after the window (a command, a test)
        await _until(lambda: listen.drops + getattr(listen, "later_drops", 0) == 1)
        state = listen.to_dict()
        assert state["drops"] == 0
        assert state.get("later_drops") == 1
    finally:
        await run.stop()
        server.close()


async def test_the_wizard_hears_connected_while_the_drivers_start_up_is_still_running(driver):
    """A driver that connects and then runs long start-up steps is connected
    and listening from the moment it connects: the wizard hears that then,
    not when the start-up steps finish (it read "Connecting." and 0 values
    beside a timeline already saying "Connected")."""
    base = create_configurable_driver_class(DRIVER)
    done = asyncio.Event()

    class AcmeSlowStart(base):
        async def connect(self):
            await super().connect()
            await asyncio.sleep(2.0)  # start-up steps still going
            done.set()

    _DRIVER_REGISTRY["acme_listen"] = AcmeSlowStart
    server, port = await _fake_device()
    session, run, heard = _session_and_run(port)
    try:
        await start_listen(session, run, **FAST)

        def listening_heard() -> bool:
            return any(
                m["type"] == "audit.listen" and m["listen"]["status"] == LISTENING for m in heard
            )

        await _until(listening_heard, timeout=1.8)
        assert not done.is_set()
    finally:
        await run.stop()
        server.close()


async def test_the_front_panel_check_can_be_answered_could_not_try(driver):
    from openavc.audit.report import _render_driver

    assert AuditFrontPanelRequest(answer="could_not_try").answer == "could_not_try"
    server, port = await _fake_device()
    session, run, _ = _session_and_run(port)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.connected_at is not None)
        listen.answer_front_panel("could_not_try")
        assert listen.front_panel["answer"] == "could_not_try"
        assert session.timeline[-1].text == (
            "The person could not change anything on the device to try it."
        )
        page = "".join(_render_driver({"driver": {}, "attempts": [listen.to_dict()]}))
        assert "Front-panel check</th><td>not tried: nothing could be changed on the device" in page
    finally:
        await run.stop()
        server.close()


async def test_events_the_device_has_not_sent_are_said_on_the_listen_step(driver, monkeypatch):
    """The driver asked the device to send its events to OpenAVC and none has
    come: the listen step says so, with the report's reason, rather than
    leaving the tester at a count of status values until the Report step."""

    url = "http://192.168.1.20:8080/api/push/audit-x"
    server, port = await _fake_device()
    session, run, _ = _session_and_run(port)
    try:
        listen = await start_listen(session, run, **FAST)
        monkeypatch.setattr(listen.sandbox, "push_callbacks", lambda: [url])
        # Nothing listens on the callback's address (this computer only, and
        # no listener for device updates there), so none can come: said at once.
        use_bind("127.0.0.1")
        push = listen.to_dict().get("push") or {}
        assert push.get("callbacks") == [url] and push.get("heard") is False
        assert push.get("text", "").startswith(
            f"Acme Listen asked the device to send its events to {url}, and none has arrived"
        )
        assert "OpenAVC is not listening on 192.168.1.20" in push["text"]
        # Reachable, nothing is said until the window ends with none heard.
        use_bind("0.0.0.0")
        if listen.status == LISTENING:
            assert listen.to_dict()["push"]["text"] == ""
        await _until(lambda: listen.status == DONE)
        text = listen.to_dict()["push"]["text"]
        assert text.startswith(
            f"Acme Listen asked the device to send its events to {url}, and none arrived "
            "while the audit ran"
        )
        assert "firewall" in text
    finally:
        await run.stop()
        server.close()


async def test_a_listen_that_raises_after_the_driver_started_fails_with_it(driver, monkeypatch):
    """Something the listen step cannot read once the driver is up (here its
    response rules, made to raise) fails the step with a sentence the wizard
    shows, rather than leaving it on connecting."""
    from openavc.audit import listen as listen_module

    def unreadable(_driver):
        raise ValueError("could not read rule abc")

    monkeypatch.setattr(listen_module, "response_sources", unreadable)
    server, port = await _fake_device()
    session, run, heard = _session_and_run(port)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status != "connecting")
        assert listen.status == FAILED
        assert "abc" in listen.error
        assert [e.text for e in session.timeline if e.kind == "listen.failed"] == [listen.error]
        sent = [m["listen"] for m in heard if m["type"] == "audit.listen"]
        assert sent and sent[-1]["status"] == FAILED and sent[-1]["error"] == listen.error
        # Nothing watches the driver now: it stops, and Keep listening, which
        # nothing would end, is refused.
        await _until(lambda: not listen.sandbox.started)
        assert listen.status == FAILED
        with pytest.raises(AuditError, match="Connect again"):
            listen.extend()
    finally:
        await run.stop()
        server.close()


async def test_a_driver_that_cannot_start_fails_the_listen_in_its_words(driver, monkeypatch):
    """A refusal before the driver starts is said as it is; anything else
    that stops it starting says the driver could not start."""
    from openavc.audit.sandbox import DriverSandbox

    session, run, _ = _session_and_run(1)
    run.choice = DriverChoice(driver_id="acme_missing", identity={"name": "Acme Missing"})
    listen = await start_listen(session, run, **FAST)
    await _until(lambda: listen.status != "connecting")
    assert listen.status == FAILED and "acme_missing" in listen.error
    assert not listen.error.startswith("The driver could not start")

    async def broken(self):
        raise RuntimeError("no room for it")

    monkeypatch.setattr(DriverSandbox, "start", broken)
    session, run, _ = _session_and_run(1)
    listen = await start_listen(session, run, **FAST)
    await _until(lambda: listen.status != "connecting")
    assert listen.error == "The driver could not start: no room for it"
    with pytest.raises(AuditError, match="Connect again"):
        listen.extend()


async def test_a_handler_that_raises_fails_the_listen_instead_of_hanging_it(driver, monkeypatch):
    """The connected handler runs under the event bus, which only logs a
    raise: one that stopped part-way left the window with no end, so the
    wizard said Listening for ever. It fails the step instead."""
    from openavc.audit.listen import ListenPass

    async def broken(self, _event, _payload=None):
        raise ValueError("invalid literal for int() with base 10: 'abc'")

    monkeypatch.setattr(ListenPass, "_on_connected", broken)
    server, port = await _fake_device()
    session, run, _ = _session_and_run(port)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == FAILED)
        assert listen.error.startswith("The audit stopped listening: invalid literal for int()")
        await _until(lambda: not listen.sandbox.started)
        await _until(lambda: listen.task.done())
        assert [e.kind for e in session.timeline].count("listen.failed") == 1
    finally:
        await run.stop()
        server.close()


@pytest.mark.parametrize("name", ["_on_entry", "_on_event"])
async def test_a_raise_while_hearing_the_wire_or_the_driver_fails_the_listen(driver, monkeypatch, name):
    """The traffic recorder and the driver's contract observer log a raise at
    debug and go on, so the step showed a connection it had stopped hearing."""
    from openavc.audit.listen import ListenPass

    def broken(self, _heard):
        raise ValueError("the record broke")

    monkeypatch.setattr(ListenPass, name, broken)
    server, port = await _fake_device()
    session, run, _ = _session_and_run(port)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == FAILED)
        assert listen.error.startswith("The audit stopped listening: the record broke.")
        await _until(lambda: not listen.sandbox.started and listen.task.done())
        assert [e.kind for e in session.timeline].count("listen.failed") == 1
    finally:
        await run.stop()
        server.close()


async def test_the_silence_check_figure_is_the_running_drivers_limit(driver):
    """A declared max_missed_polls of 0 takes the device offline after one
    silent poll, and the listen step says one, not the three a reading of its
    own gave it."""
    _DRIVER_REGISTRY["acme_listen"] = create_configurable_driver_class({
        **DRIVER, "default_config": {**DRIVER["default_config"], "max_missed_polls": 0},
    })
    server, port = await _fake_device()
    session, run, _heard = _session_and_run(port)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == DONE)
        assert listen.silence_polls == 1
        assert listen.to_dict()["silence_polls"] == 1
        assert listen.sandbox.driver.max_missed_polls() == 1
        assert listen.poll_interval == 0.1
    finally:
        await run.stop()
        server.close()


class _AcmeOwnPace(BaseDriver):
    """A Python driver that polls at an interval of its own, with none in its
    config."""

    DRIVER_INFO = {
        "id": "acme_pace", "name": "Acme Pace", "manufacturer": "Acme", "transport": "tcp",
        "default_config": {"port": 1},
        "state_variables": {"power": {"type": "boolean", "label": "Power"}},
        "commands": {"power_on": {"label": "Power On", "sets": {"power": True}}},
    }
    EVERY = 0.4

    async def connect(self) -> None:
        await super().connect()
        await self.start_polling(self.EVERY)

    async def poll(self) -> None:
        await self.transport.send(b"PWR?\r")

    async def on_data_received(self, data: bytes) -> None:
        if b"PWR=on" in data:
            self.set_state("power", True)

    async def send_command(self, command, params=None):
        return None


async def test_a_python_driver_that_polls_at_its_own_interval_is_asked_for_it():
    """The interval is the one the driver's poll loop runs at, not its
    config's (none here): the window holds its polls, and a command that
    declares a value waits for the next poll to read it back."""
    _DRIVER_REGISTRY["acme_pace"] = _AcmeOwnPace
    server, port = await _fake_device()
    session = AuditSession("lst9", AuditTarget("127.0.0.1", "127.0.0.1"), AuditOptions())
    run = DriverRun(index=0, choice=DriverChoice(driver_id="acme_pace"))
    run.config = {"host": "127.0.0.1", "port": port}
    session.runs.append(run)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == DONE)
        assert listen.poll_interval == _AcmeOwnPace.EVERY
        assert listen.to_dict()["poll_interval"] == _AcmeOwnPace.EVERY
        # Three of its polls, longer than the 0.6 s floor.
        assert listen.ends_at - listen.connected_at == pytest.approx(3 * _AcmeOwnPace.EVERY)
        commands = commands_for(session, run)
        trial = SimpleNamespace(declared={"sets": {"power": True}}, connect_attempt=0)
        assert commands._readback_span(trial) == pytest.approx(
            min(_AcmeOwnPace.EVERY + REPLY_WINDOW_SECONDS, commands.max_window_seconds)
        )
    finally:
        await run.stop()
        server.close()
        _DRIVER_REGISTRY.pop("acme_pace", None)
        get_traffic_recorder().clear()
        get_secret_registry().clear()


async def test_a_start_up_longer_than_the_window_still_hears_the_drivers_polls(driver):
    """The window holds three of the driver's polls, and the poll loop starts
    only once the start-up steps are done: a start-up that outlasts the
    shortest window does not end it before the loop's interval is known."""
    base = create_configurable_driver_class({
        **DRIVER, "default_config": {**DRIVER["default_config"], "poll_interval": 0.5},
    })

    class AcmeSlowSync(base):
        async def _initial_sync(self):
            await super()._initial_sync()
            await asyncio.sleep(1.0)  # longer than the 0.6 s shortest window

    _DRIVER_REGISTRY["acme_listen"] = AcmeSlowSync
    server, port = await _fake_device()
    session, run, _heard = _session_and_run(port)
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: listen.status == DONE)
        assert listen.poll_interval == 0.5
        assert listen.ends_at - listen.connected_at == pytest.approx(1.5)
        assert listen.finished_at >= listen.connected_at + 1.5
    finally:
        await run.stop()
        server.close()


async def test_the_connect_checks_answer_is_the_devices_but_reports_nothing(driver):
    """A web device's connect check counts as sent and answered. It asks for
    no status, so a value the driver writes after it, before the device has
    reported any, is still the driver's own."""
    info = {
        **DRIVER, "id": "acme_web", "transport": "http",
        "polling": {"queries": ["GET /power"]},
        "state_variables": {
            **DRIVER["state_variables"], "zones": {"type": "integer", "label": "Zones"},
        },
    }

    class AcmeWeb(create_configurable_driver_class(info)):
        async def _post_connect(self):
            await super()._post_connect()
            self.set_state("zones", 2)  # from its config, once the check is answered

    _DRIVER_REGISTRY["acme_web"] = AcmeWeb
    gate = asyncio.Event()
    server, port = await _fake_web_device(gate)
    session, run, _ = _session_and_run(port)
    run.choice = DriverChoice(driver_id="acme_web", identity={"name": "Acme", "version": "1"})
    try:
        listen = await start_listen(session, run, **FAST)
        await _until(lambda: "zones" in listen.first_reported)
        assert listen.first_rx_at is not None and listen.first_tx_at <= listen.first_rx_at
        state = listen.to_dict()
        assert (state["reported"], state["set_by_driver"]) == (0, 1)
        assert state["traffic"]["received"] == 1

        gate.set()
        await _until(lambda: listen.status == DONE)
        table = {v["name"]: v for v in listen.to_dict()["status_table"]["variables"]}
        assert table["power"]["reported"]
        assert not table["zones"]["reported"] and table["zones"]["set_by_driver"]
        texts = [e.text for e in session.timeline]
        assert any(t.startswith("Zones set by the driver before the device reported anything")
                   for t in texts)
    finally:
        gate.set()
        await run.stop()
        server.close()
        _DRIVER_REGISTRY.pop("acme_web", None)
