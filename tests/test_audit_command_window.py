"""A command's window on a device audit, case by case, on a fake connection.

The end-to-end command tests drive a loopback device; these drive the same
commands step through its own doors (Send, Stop, "Wait longer", "Run all
status queries") against a connection whose driver call, traffic and status
values the test writes itself, for the cases a real device cannot be made to
hit on cue: the audit stopped while the driver's call is still running, a
refusal whose bytes are stamped after the call returned, the driver stopping
mid-window, a drop that never ends, a refusal written twice after the
driver's own request.
"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace as NS

import pytest

from openavc.audit.commands import DONE, SENDING, CommandTrial, commands_for
from openavc.audit.driver_choice import DriverChoice
from openavc.audit.command_window import CHANGES_KEPT, WindowListener, WindowRecord
from openavc.audit.observe import EVENT_DETAIL_KEPT, TRAFFIC_CAP_BYTES, AuditObserver
from openavc.audit.passes import DriverRun
from openavc.audit.sandbox import AuditStateStore, DriverSandbox
from openavc.audit.session import AuditError, AuditOptions, AuditSession, AuditTarget
from openavc.core.device_traffic import RX, TX, TrafficEntry
from openavc.core.event_bus import EventBus
from openavc.utils.log_redaction import get_secret_registry

INFO = {
    "name": "Acme Window",
    "state_variables": {
        "power": {"type": "boolean", "label": "Power"},
        "title": {"type": "string", "label": "Title"},
        "last_error": {"type": "string", "label": "Last error"},
    },
    "commands": {
        "power_on": {"label": "Power On", "sets": {"power": True}},
        "query_power": {"label": "Query Power", "query_for": "power"},
        "set_title": {
            "label": "Set Title", "sets": {"title": "{title}"},
            "params": {"title": {"type": "string", "required": True}},
        },
        "reboot": {"label": "Reboot", "restarts_device_for": 5},
        "power_cycle": {"label": "Power Cycle", "sets": {"power": True}, "restarts_device_for": 1},
        "set_code": {
            "label": "Set Code", "params": {"pin": {"type": "string", "secret": True}},
        },
        # A status query that also declares a value.
        "query_title": {"label": "Query Title", "query_for": "title", "sets": {"title": "Lobby"}},
        # Status queries the batch leaves for their own Send.
        "query_input": {
            "label": "Query Input", "query_for": "title",
            "params": {"ch": {"type": "integer", "required": True}},
        },
        "download_log": {"label": "Download Log", "query_for": "title", "returns_file": True},
    },
}


@pytest.fixture(autouse=True)
def _clean_secret_registry():
    """What a run masks includes the process-wide registry's secrets; start
    and end each test with none, whatever ran before it on this worker."""
    get_secret_registry().clear()
    yield
    get_secret_registry().clear()


class _Connection:
    """One connect-and-listen attempt and its sandbox, whose driver call
    (``call``), traffic and status values the test writes."""

    def __init__(self, *, poll_interval: float = 0.0, cap_bytes: int = TRAFFIC_CAP_BYTES) -> None:
        self.device_id = "audit-acme"
        self.state = AuditStateStore()
        self.events = EventBus()
        self.observer = AuditObserver(self.device_id, cap_bytes=cap_bytes)
        self.state.position = lambda: self.observer.heard
        self.started = True
        self.driver = NS(DRIVER_INFO=INFO, config={}, _definition={})
        self.sandbox = self
        self.manager = self
        self.poll_interval = poll_interval
        self.ended: list[str] = []
        self.call = self._answers

    async def _answers(self, command, params):
        self.sent(f"{command}\r")
        return None

    # -- the sandbox ----------------------------------------------------------

    async def send_command(self, device_id, command, params, *, files_allowed=False):
        return await self.call(command, params)

    def device_state(self):
        return self.state.get_namespace(f"device.{self.device_id}.")

    def connected(self):
        return self.started

    def written_after(self, seq):
        return DriverSandbox.written_after(self, seq)

    # -- the listen attempt ---------------------------------------------------

    def end_window_now(self, why):
        self.ended.append(why)

    def status_table(self):
        return {}

    # -- what the device does -------------------------------------------------

    def _wire(self, direction, text, t, meta=None):
        # Handed to the observer as the traffic recorder hands it.
        self.observer._on_traffic(TrafficEntry(
            t=time.time() if t is None else t, device_id=self.device_id,
            direction=direction, channel="tcp", data=text.encode(), meta=meta,
        ))

    def fault(self, kind, detail):
        """The driver reports a contract fault, as to its contract observer."""
        self.observer._on_contract(kind, detail)

    def sent(self, text, t=None):
        self._wire(TX, text, t)

    def heard(self, text, t=None, meta=None):
        self._wire(RX, text, t, meta)

    def report(self, key, value):
        self.state.set(f"device.{self.device_id}.{key}", value)

    def emit(self, event, payload=None):
        return self.events.emit(f"{event}.{self.device_id}", payload)


def _session():
    return AuditSession("win1", AuditTarget("127.0.0.1", "127.0.0.1"), AuditOptions())


def _pass(conn, **timings):
    session = _session()
    run = DriverRun(index=0, choice=DriverChoice(driver_id="acme_window", identity={"name": "Acme"}))
    run.listen = conn
    run.listens = [conn]
    session.runs.append(run)
    return commands_for(session, run, **{"window_seconds": 0.3, "flush_seconds": 0.02, **timings})


async def _until(predicate, timeout: float = 5.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


async def _done(trial, timeout: float = 5.0):
    await _until(lambda: trial.status == DONE, timeout)
    return trial


# A window no stalled machine can outlast, for a test that acts inside it: the
# test ends it itself (``_ended``) once everything it should hear is in.
HELD_OPEN = 30.0


async def _ended(commands, trial):
    commands.end_now()
    return await _done(trial)


# -- the driver's call ---------------------------------------------------------


async def test_the_audit_stopped_while_the_call_runs_says_so():
    conn = _Connection()
    never = asyncio.Event()

    async def hang(command, params):
        await never.wait()

    conn.call = hang
    commands = _pass(conn)
    sending = asyncio.create_task(commands.send("power_on"))
    await _until(lambda: commands.trials)
    await asyncio.sleep(0.02)
    await commands.stop()
    trial = await sending
    assert trial.status == DONE
    assert trial.error == "The audit stopped before the command finished."
    assert trial.error_type == ""
    assert trial.returned_at is not None


async def test_a_refusal_counts_only_the_bytes_sent_before_it_returned():
    conn = _Connection()
    commands = _pass(conn)

    async def late_bytes(command, params):
        # Sent once the call has returned: not a byte sent before the refusal.
        asyncio.get_running_loop().call_soon(conn.sent, "PWR 1\r")
        raise ValueError("refused by the driver")

    conn.call = late_bytes
    late = await _done(await commands.send("power_on"))
    assert late.error == "refused by the driver" and late.error_type == "ValueError"
    assert late.ends_at == late.returned_at

    async def bytes_first(command, params):
        conn.sent("PWR 1\r")
        raise ValueError("refused by the driver")

    conn.call = bytes_first
    watched = await _done(await commands.send("power_on"))
    assert watched.ends_at == watched.returned_at + 0.3


async def test_a_send_heard_before_the_call_returned_counts_whatever_its_stamp():
    """Where a send falls is its place in the traffic, never its clock: a
    send heard before the refusal is a byte that went out, even stamped
    after the call returned."""
    conn = _Connection()
    commands = _pass(conn)

    async def stamped_late(command, params):
        conn.sent("PWR 1\r", t=time.time() + 0.2)
        raise ValueError("refused by the driver")

    conn.call = stamped_late
    watched = await _done(await commands.send("power_on"))
    assert watched.ends_at == watched.returned_at + 0.3


def test_a_file_note_is_not_a_message_sent():
    """The recorder's note naming a file the platform handed the driver is
    not a byte on the wire: alone, nothing went out."""
    conn = _Connection()
    heard = WindowRecord(conn, _session().guard_callback)
    conn.observer._on_traffic(TrafficEntry(
        t=time.time(), device_id=conn.device_id, direction=TX, channel="file", data=b"",
        meta={"file": "fw.bin", "size": 10, "command": "Load Firmware"},
    ))
    heard.call_returned(time.time())
    assert heard.sends == [] and not heard.sent()
    conn.sent("LOAD\r")
    assert heard.sent()


async def test_a_send_just_after_the_call_counts_and_a_later_poll_does_not():
    """A send the driver finishes just after its call returned is the
    command's; a poll that goes out once that moment has passed never makes
    a command that sent nothing read as sent."""
    conn = _Connection()
    commands = _pass(conn, window_seconds=HELD_OPEN)

    async def queued(command, params):
        return None

    conn.call = queued
    trial = await commands.send("power_on")
    conn.sent("PWR 1\r", t=trial.returned_at + 0.1)
    await _ended(commands, trial)
    assert trial.sent_nothing is False

    silent = await commands.send("power_on")
    conn.sent("POLL?\r", t=silent.returned_at + 0.6)
    await _ended(commands, silent)
    assert silent.sent_nothing is True


# -- how long the window stays open ----------------------------------------------


async def test_wait_longer_keeps_a_window_that_waits_for_a_read_back():
    """A declared value already read back ends the window at the usual time,
    unless "Wait longer" was pressed."""
    conn = _Connection(poll_interval=0.1)  # the read-back wait: 0.1 s + the reply window
    commands = _pass(conn, window_seconds=0.1, max_window_seconds=5.0)

    async def takes_it(command, params):
        conn.sent("PWR 1\r")
        conn.report("power", True)

    conn.call = takes_it
    usual = await _done(await commands.send("power_on"))
    assert usual.finished_at - usual.returned_at < 1.0
    # Room for a stalled machine to reach "Wait longer" before the usual end.
    commands.window_seconds = 1.5
    held = await commands.send("power_on")
    commands.extend(0.2)
    await _done(held)
    assert abs(held.extended - 0.2) < 0.001
    assert held.finished_at - held.returned_at > 2.0


async def test_the_window_ends_when_the_driver_stops():
    conn = _Connection()
    commands = _pass(conn, window_seconds=5.0)
    trial = await commands.send("power_on")
    conn.started = False
    await _done(trial, timeout=2.0)
    assert trial.finished_at < trial.ends_at


# -- what the window hears ----------------------------------------------------------


async def test_only_the_devices_own_last_error_is_kept():
    conn = _Connection()
    commands = _pass(conn)

    async def refuses(command, params):
        conn.sent("PWR 1\r")
        conn.report("input.1.last_error", "a child's")
        conn.state.set("device.audit-other.last_error", "another device's")
        conn.report("last_error", "refused")

    conn.call = refuses
    trial = await _done(await commands.send("power_on"))
    assert [(w["error"], w["position"]) for w in trial.error_writes] == [("refused", 1)]


async def test_a_status_query_is_answered_only_by_what_came_after_its_own_message():
    """A poll's reply heard before the query went out answers the poll: a
    device that ignores the query has not answered it, whatever the poll
    reported."""
    conn = _Connection()
    commands = _pass(conn)

    async def behind_a_poll(command, params):
        conn.sent("POLL?\r")
        conn.heard("PWR=1\r")
        conn.report("power", True)
        conn.sent("QPWR?\r")

    conn.call = behind_a_poll
    ignored = await _done(await commands.send("query_power"))
    assert ignored.received() == 1
    assert ignored.query["outcome"] == "no_reply"

    async def answered(command, params):
        conn.sent("QPWR?\r")
        conn.heard("PWR=1\r")
        conn.report("power", True)

    conn.call = answered
    trial = await _done(await commands.send("query_power"))
    assert trial.query["outcome"] == "reported"


async def test_a_status_query_reports_only_a_value_written_after_it_was_sent():
    """A reply coming back is not an answer by itself: the value the query
    asks for has to be written after the query was sent, a write of the value
    it already held included, and one answered by the first of two requests
    the query sends. A reply the driver wrote nothing from, or a value the
    store refused, reported nothing, whatever OpenAVC already showed."""
    conn = _Connection()
    conn.report("power", True)
    commands = _pass(conn)

    async def unread(command, params):
        conn.sent("QPWR?\r")
        conn.heard("PWR=1\r")

    async def refused(command, params):
        conn.sent("QPWR?\r")
        conn.heard("PWR=1\r")
        conn.report("power", {"on": True})

    async def two_requests(command, params):
        conn.sent("QPWR?\r")
        conn.heard("PWR=1\r")
        conn.report("power", True)
        conn.sent("QMODEL?\r")
        conn.heard("MODEL=X1\r")

    async def written_again(command, params):
        conn.sent("QPWR?\r")
        conn.heard("PWR=1\r")
        conn.report("power", True)

    for call in (unread, refused, written_again, two_requests):
        conn.call = call
        await _done(await commands.send("query_power"))
    assert [(t.query["value"], t.query["outcome"]) for t in commands.trials] == [
        (True, "not_reported"), (True, "not_reported"), (True, "reported"), (True, "reported"),
    ]
    summaries = [t["summary"] for t in commands.to_dict()["trials"]]
    assert all("a reply came, but Power was not reported" in s for s in summaries[:2]), summaries
    assert all("it reported Power as Yes" in s for s in summaries[2:]), summaries


async def test_a_restart_window_is_never_cut_short_by_a_read_back():
    """A command that restarts the device and declares a value is watched for
    the whole window, whatever was read back."""
    conn = _Connection(poll_interval=0.1)
    commands = _pass(conn, window_seconds=0.1, max_window_seconds=5.0, restart_margin_seconds=0.5)

    async def takes_it(command, params):
        conn.sent("CYCLE\r")
        conn.report("power", True)

    conn.call = takes_it
    trial = await _done(await commands.send("power_cycle"))
    assert trial.finished_at - trial.returned_at > 1.4


async def test_the_status_queries_are_each_watched_for_the_query_window():
    """Even one that declares a value on a driver that polls: a status
    query's window is never held for a read-back."""
    conn = _Connection(poll_interval=0.1)
    commands = _pass(conn, window_seconds=2.0, query_window_seconds=0.05)
    await commands.run_queries()
    await _until(lambda: commands.batch["status"] == "done")
    assert [(q.command, q.batch) for q in commands.trials] == [
        ("query_power", True), ("query_title", True),
    ]
    for query in commands.trials:
        assert abs((query.ends_at - query.returned_at) - 0.05) < 0.001, query.command


# -- which signs of a refusal are the command's ---------------------------------------


async def test_the_commands_own_message_is_the_last_sent_before_it_returned():
    """A poll already on the way goes out first: a refusal after the command's
    own message, before the driver's next request, is the command's."""
    conn = _Connection()
    commands = _pass(conn, window_seconds=HELD_OPEN)

    async def behind_a_poll(command, params):
        conn.sent("POLL?\r")
        conn.sent("PWR 1\r")
        conn.report("last_error", "refused")

    conn.call = behind_a_poll
    trial = await commands.send("power_on")
    conn.sent("NEXT?\r")
    await _ended(commands, trial)
    assert trial.refusals["last_error"] == "refused"
    assert trial.refusals["last_error_writes"] == 1
    assert trial.refusals["later"] == []


async def test_a_command_sent_after_its_call_returned_still_owns_its_refusal():
    """Nothing went out before the call returned: the first message after it
    is the command's own, and a refusal after that is still the command's."""
    conn = _Connection()
    commands = _pass(conn, window_seconds=HELD_OPEN)

    async def queued(command, params):
        return None

    conn.call = queued
    trial = await commands.send("power_on")
    conn.sent("PWR 1\r")
    conn.report("last_error", "refused")
    await _ended(commands, trial)
    assert trial.refusals["last_error"] == "refused"
    assert trial.refusals["later"] == []


def _window(conn, *, device_errors=(), error_writes=()):
    """Command 1, sent at 100.0 and returned at 100.5, its window already
    over: its own message went out before the return (traffic position 0),
    the driver's next request after it (position 2), a poll later on (4)."""
    heard = WindowRecord(conn, _session().guard_callback)
    for t, direction, text in (
        (100.1, TX, "PWR 1\r"), (100.2, RX, "OK"),
        (101.0, TX, "VOLUME LEVEL QUERY NUMBER ONE?\r"), (101.1, RX, "VOL=3"),
        (101.5, TX, "POLL?\r"),
    ):
        conn._wire(direction, text, t)
        if conn.observer.heard == 2:
            heard.call_returned(100.5)
    heard.close()
    return CommandTrial(
        number=1, command="reboot", label="Reboot", params={}, attempt=1, batch=False,
        connect_attempt=0, sent_at=100.0, returned_at=100.5, status=DONE, heard=heard,
        device_errors=list(device_errors), error_writes=list(error_writes),
    )


def test_which_signs_of_a_refusal_are_the_commands_and_which_came_later():
    conn = _Connection()
    trial = _window(
        conn,
        device_errors=[
            {"t": 100.3, "error": "", "position": 1},
            # Written as the next request went out: still the command's.
            {"t": 100.4, "error": "first", "position": 2},
            # Before the next request, but after the reply could still come.
            {"t": 103.0, "error": "too late", "position": 2},
            {"t": 101.2, "error": "busy", "position": 3},
        ],
        error_writes=[
            {"t": 100.35, "error": "refused", "position": 1},
            {"t": 100.45, "error": "", "position": 2},
            {"t": 100.46, "error": "refused again", "position": 2},
            {"t": 101.3, "error": "busy", "position": 3},
            {"t": 101.4, "error": "", "position": 4},
            # Placed after the poll though its clock reads earlier.
            {"t": 101.06, "error": "other", "position": 5},
        ],
    )
    _pass(conn)._conclude(trial)
    assert trial.refusals == {
        "device_errors": 2,
        "last_error_writes": 2,
        "last_error": "refused again",
        "later": [
            {"error": "too late", "after": 3.0, "count": 1, "request": '"PWR 1\\r"'},
            {"error": "busy", "after": 1.2, "count": 2,
             "request": '"VOLUME LEVEL QUERY NUMBER ONE?\\r"'},
            {"error": "other", "after": 1.1, "count": 1, "request": '"POLL?\\r"'},
        ],
        "unmatched": 0,
        "unmatched_examples": [],
    }


def test_with_no_last_error_the_refusal_is_the_last_error_published_with_words():
    conn = _Connection()
    trial = _window(conn, device_errors=[
        {"t": 100.3, "error": "no input", "position": 1},
        {"t": 100.31, "error": "no signal", "position": 1},
        {"t": 100.32, "error": "", "position": 1},
    ])
    _pass(conn)._conclude(trial)
    assert (trial.refusals["device_errors"], trial.refusals["last_error"]) == (3, "no signal")
    assert trial.refusals["later"] == []


async def test_what_the_window_hears_while_it_is_open():
    conn = _Connection()
    commands = _pass(conn, window_seconds=HELD_OPEN)

    async def busy(command, params):
        conn.sent("PWR 1\r")
        for i in range(510):
            conn.report("meter", i)

    conn.call = busy
    trial = await commands.send("power_on")
    await conn.emit("device.error", {"error": "lamp out"})
    await conn.emit("device.error", "plain words")
    await conn.emit("device.error")
    await conn.emit("device.disconnected")
    first_drop = trial.went_away_at
    await conn.emit("device.disconnected")  # still away: the same drop
    await conn.emit("device.connected")
    first_back, first_drop_back = trial.back_at, trial.gone_and_back[0][1]
    # Longer than a clock tick, so a stamp taken again would differ: Windows
    # before Python 3.13 stamps time.time() to 15.6 ms.
    await asyncio.sleep(0.1)
    await conn.emit("device.connected")  # back with no drop between: nothing new
    await conn.emit("device.disconnected")
    await _ended(commands, trial)
    assert len(trial.changes) == 500
    assert {k: trial.changes[0][k] for k in ("key", "old", "new")} == {"key": "meter", "old": None, "new": 0}
    assert [(e["error"], e["position"]) for e in trial.device_errors] == [
        ("lamp out", 1), ("plain words", 1), ("", 1),
    ]
    assert trial.went_away_at == first_drop
    [(went, back), (again, still_away)] = trial.gone_and_back
    assert went == first_drop and back == first_drop_back and still_away is None
    assert back <= trial.back_at == first_back < again
    assert trial.drops[1]["back_after"] is None


async def test_nothing_is_heard_once_the_window_has_closed():
    """Stopping the audit can close a window before its watch unwinds."""
    conn = _Connection()
    commands = _pass(conn, window_seconds=5.0)
    trial = await commands.send("power_on")
    await conn.emit("device.disconnected")
    [[went, _]] = trial.gone_and_back
    commands._finish(trial)
    conn.report("meter", 1)
    await conn.emit("device.error", {"error": "late"})
    await conn.emit("device.connected")
    await conn.emit("device.disconnected")
    assert (trial.changes, trial.device_errors, trial.gone_and_back, trial.back_at) == (
        [], [], [[went, None]], None,
    )
    await commands.stop()
    quiet = await commands.send("power_on")
    commands._finish(quiet)
    await conn.emit("device.disconnected")
    assert (quiet.went_away_at, quiet.gone_and_back) == (None, [])
    await commands.stop()


async def test_a_write_the_store_refuses_is_nothing_the_window_heard():
    """A value that is not flat never reached the store, alone or in a batch:
    the window heard no change, no report and no refusal from it, and a
    command waiting for the value it declares keeps waiting. A write of the
    value already held did reach the store, and ends that wait."""
    conn = _Connection(poll_interval=0.1)
    conn.report("power", False)
    # The read-back wait: 0.1 s + the reply window, within the 1.2 s ceiling.
    commands = _pass(conn, window_seconds=0.1, max_window_seconds=1.2)
    prefix = f"device.{conn.device_id}."

    async def sends(command, params):
        conn.sent("PWR 1\r")

    conn.call = sends
    refused = await commands.send("power_on")
    conn.report("power", {"on": True})
    conn.report("last_error", ["no signal"])
    conn.state.set_batch({
        f"{prefix}power": ["on"], f"{prefix}last_error": {"code": 4}, f"{prefix}title": "Lobby",
    })
    assert refused.heard.reported() == {"title"}
    await _done(refused)
    assert refused.finished_at - refused.returned_at > 1.1
    assert [c["key"] for c in refused.changes] == ["title"] and list(refused.moves) == ["title"]
    assert refused.error_writes == []
    assert (refused.refusals["last_error"], refused.refusals["last_error_writes"]) == (None, 0)
    [power] = refused.effects
    assert (power["value"], power["outcome"]) == (False, "unchanged")

    taken = await commands.send("power_on")
    conn.report("power", False)
    assert taken.heard.reported() == {"power"}
    await _done(taken)
    assert taken.finished_at - taken.returned_at < 0.9
    assert taken.changes == [] and taken.effects[0]["outcome"] == "unchanged"


async def test_a_restart_window_ends_soon_after_the_driver_is_back():
    conn = _Connection()
    commands = _pass(conn, restart_margin_seconds=10.0, after_reconnect_seconds=0.1)
    restart = await commands.send("reboot")
    assert restart.ends_at - restart.returned_at == 15.0
    await conn.emit("device.disconnected")
    await conn.emit("device.connected")
    assert abs(restart.ends_at - (restart.back_at + 0.1)) < 0.001
    await _done(restart, timeout=2.0)
    # A command that declares no restart keeps its window when the link comes back.
    blip = await commands.send("power_on")
    ends = blip.ends_at
    await conn.emit("device.disconnected")
    await conn.emit("device.connected")
    assert blip.ends_at == ends
    await _done(blip)


async def test_the_window_hears_no_return_before_a_drop():
    conn = _Connection()
    commands = _pass(conn)
    trial = await commands.send("power_on")
    await conn.emit("device.connected")
    assert (trial.back_at, trial.gone_and_back) == (None, [])
    await _done(trial)


# -- what the wizard is shown ------------------------------------------------------


async def test_a_known_secret_is_masked_wherever_the_live_view_shows_it():
    conn = _Connection()
    conn.observer.add_secrets({"tulip-7391"})
    commands = _pass(conn)

    async def leaks(command, params):
        conn.sent("TITLE tulip-7391\r")
        conn.report("title", "tulip-7391")
        await conn.emit("device.error", {"error": "bad tulip-7391"})
        conn.report("last_error", "no tulip-7391")

    conn.call = leaks
    trial = await _done(await commands.send("set_title", {"title": "tulip-7391"}))
    view = commands.to_dict()["trials"][0]
    assert view["params"] == {"title": "***"}
    assert [c["new"] for c in view["changes"] if c["key"] == "title"] == ["***"]
    assert [e["error"] for e in view["device_errors"]] == ["bad ***"]
    assert view["refusals"]["last_error"] == "no ***"
    # The value the command declares it sets, and the sentence and timeline line made from it.
    assert "tulip-7391" not in json.dumps(view["effects"]) and "***" in json.dumps(view["effects"])
    assert "tulip-7391" not in view["summary"] and "***" in view["summary"]
    (done,) = [e.text for e in commands.session.timeline if e.kind == "command.done"]
    assert "tulip-7391" not in done and "***" in done
    # The record keeps what the device did; only what is shown is masked.
    assert trial.refusals["last_error"] == "no tulip-7391"


async def test_a_known_secret_in_a_status_answer_is_masked():
    conn = _Connection()
    conn.observer.add_secrets({"tulip-7391"})
    commands = _pass(conn)

    async def answers(command, params):
        conn.sent("TITLE?\r")
        conn.report("title", "tulip-7391")

    conn.call = answers
    await _done(await commands.send("query_title"))
    view = commands.to_dict()["trials"][0]
    assert view["query"] is not None
    assert "tulip-7391" not in json.dumps(view["query"]) and "***" in json.dumps(view["query"])
    assert "tulip-7391" not in view["summary"]


async def test_the_live_view_keeps_the_newest_and_the_report_keeps_every_one():
    conn = _Connection()
    commands = _pass(conn, window_seconds=5.0)

    async def chatty(command, params):
        conn.sent("PWR 1\r")
        for i in range(25):
            conn.report("meter", i)
            await conn.emit("device.error", {"error": f"e{i}"})

    conn.call = chatty
    trial = await commands.send("power_on")
    watching = commands.to_dict()["trials"][0]
    assert watching["summary"] == ""
    assert [c["new"] for c in watching["changes"]] == list(range(5, 25))
    assert [e["error"] for e in watching["device_errors"]] == [f"e{i}" for i in range(5, 25)]
    commands.end_now()
    await _done(trial)
    assert commands.to_dict()["trials"][0]["summary"]
    kept = commands.report_record()["trials"][0]
    assert len(kept["changes"]) == 25 and len(kept["device_errors"]) == 25


# -- sending -----------------------------------------------------------------------


async def test_a_refused_send_still_lets_its_staged_files_go():
    conn = _Connection()
    commands = _pass(conn)
    released = []
    conn.started = False
    try:
        await commands.send("power_on", on_finished=lambda: released.append("gone"))
    except Exception as exc:
        assert "Connect the driver first" in str(exc)
    assert released == ["gone"] and commands.trials == []


async def test_a_name_the_driver_does_not_declare_is_sent_under_that_name():
    conn = _Connection()
    commands = _pass(conn)
    trial = await _done(await commands.send("warp_drive"))
    assert (trial.command, trial.label, trial.declared) == ("warp_drive", "warp_drive", {})


async def test_a_file_command_is_answered_as_soon_as_it_starts():
    conn = _Connection()
    never = asyncio.Event()
    calling = asyncio.Event()
    unwound = []

    async def hang(command, params):
        calling.set()
        try:
            await never.wait()
        except asyncio.CancelledError:
            unwound.append(command)
            raise

    conn.call = hang
    # A window no test outlasts: a stop that waited for it would never return.
    commands = _pass(conn, window_seconds=3600.0)
    trial = await commands.send("power_on", files={"image": "fw.bin"})
    assert trial.file_command and trial.status == SENDING
    await calling.wait()
    await commands.stop()
    assert unwound == ["power_on"], "the stop left the command running"
    assert trial.error == "The audit stopped before the command finished."
    assert trial.status == DONE
    assert trial.returned_at is not None and trial.finished_at >= trial.returned_at


async def test_stopping_ends_the_status_queries_and_keeps_the_command_list():
    conn = _Connection()
    never = asyncio.Event()

    async def hang(command, params):
        await never.wait()

    conn.call = hang
    commands = _pass(conn)
    await commands.run_queries()
    await _until(lambda: commands.trials)
    await commands.stop()
    assert commands.batch["status"] == "done"
    names = [c["name"] for c in commands.catalog()]
    conn.started = False
    conn.driver = NS(DRIVER_INFO={"commands": {}}, config={}, _definition={})
    assert [c["name"] for c in commands.catalog()] == names


async def test_what_a_send_records_as_it_goes_out():
    conn = _Connection()
    commands = _pass(conn)
    blank = await _done(await commands.send("set_code", {"pin": ""}))
    assert commands.run.secrets == set() and conn.observer.secrets == set()
    assert blank.secret_params == {"pin"}
    typed = await _done(await commands.send("set_code", {"pin": "tulip-7391"}))
    assert commands.run.secrets == {"tulip-7391"} and conn.observer.secrets == {"tulip-7391"}
    power = await _done(await commands.send("power_on"))
    assert power.declared == {"sets": {"power": True}}
    assert typed.since_previous == {
        "number": 1, "command": "set_code", "label": "Set Code",
        "seconds": round(typed.sent_at - blank.sent_at, 3),
    }
    assert (blank.attempt, typed.attempt, power.attempt) == (1, 2, 1)
    # A second connect-and-listen attempt carries the commands sent after it.
    again = _Connection()
    commands.run.listens.append(again)
    commands.run.listen = again
    later = await _done(await commands.send("power_on"))
    assert (power.connect_attempt, later.connect_attempt) == (0, 1)


async def test_the_status_queries_skip_what_needs_a_value_or_a_file():
    conn = _Connection()
    commands = _pass(conn, query_window_seconds=0.05)
    await commands.run_queries()
    await _until(lambda: commands.batch["status"] == "done")
    assert commands.batch == {
        "status": "done", "total": 2, "sent": 2, "skipped": ["query_input", "download_log"],
    }
    assert [e.text for e in commands.session.timeline if e.kind == "commands.queries"] == [
        "Running 2 status queries one after another.",
    ]
    assert conn.ended == ["The status queries were sent"]


async def test_one_status_query_and_none():
    def driver(commands):
        return NS(DRIVER_INFO={"commands": commands}, config={}, _definition={})

    one = _Connection()
    one.driver = driver({"query_power": {"label": "Query Power", "query_for": "power"}})
    single = _pass(one, query_window_seconds=0.05)
    await single.run_queries()
    await _until(lambda: single.batch["status"] == "done")
    assert [e.text for e in single.session.timeline if e.kind == "commands.queries"] == [
        "Running 1 status query one after another.",
    ]
    none = _Connection()
    none.driver = driver({"power_on": {"label": "Power On"}})
    with pytest.raises(AuditError, match="^Acme has no status queries that can run together: "):
        await _pass(none).run_queries()


async def test_a_response_rule_failing_on_the_reply_is_not_the_device_refusing():
    """The driver's own rule failing on the reply is the run's contract event,
    never a refusal on the command's record."""
    conn = _Connection()
    commands = _pass(conn, window_seconds=HELD_OPEN)
    trial = await commands.send("power_on")
    await conn.emit("device.error", {
        "error": 'Response rule "match: PWR(\\w+)" failed on a reply and was skipped: '
                 "KeyError. Check this rule in the driver.",
        "source": "response_rule",
    })
    await conn.emit("device.error", {"error": "lamp out", "source": "pending_settings"})
    await _ended(commands, trial)
    assert [e["error"] for e in trial.device_errors] == ["lamp out"]


async def test_a_reply_word_that_is_neither_true_nor_false_is_not_the_device_refusing():
    """A boolean variable given a word on neither true/false list is the
    driver's reading, said on device.error, never a refusal on the record."""
    conn = _Connection()
    commands = _pass(conn, window_seconds=HELD_OPEN)
    trial = await commands.send("power_on")
    await conn.emit("device.error", {
        "error": 'The device sent "standby" for power, which is neither true nor false, '
                 'so power has no value. Map "standby" in the driver\'s response rule.',
        "source": "response_value",
    })
    await _ended(commands, trial)
    assert trial.device_errors == []


# -- past what the report keeps ------------------------------------------------------
#
# The report keeps the first part of a long or chatty audit: a cap on traffic,
# a number of events of each kind, a number of status changes per window. A
# window judges from everything it heard, however much the report kept.


def _past_the_traffic_cap(conn):
    """A device that has already sent more than the report keeps: here one
    reply fills a cap of 8 bytes, and the next is only counted."""
    conn.heard("LEVEL=1\r")
    conn.heard("LEVEL=2\r")
    assert conn.observer.truncated_at is not None


async def test_past_the_traffic_cap_a_command_that_sent_still_reads_as_sent():
    conn = _Connection(cap_bytes=8)
    _past_the_traffic_cap(conn)
    commands = _pass(conn)

    async def answered(command, params):
        conn.sent("PWR 1\r")
        conn.heard("PWR=1\r")

    conn.call = answered
    trial = await _done(await commands.send("power_on"))
    assert trial.sent_nothing is False
    view = commands.report_record()["trials"][0]
    assert (view["traffic"]["sent"], view["traffic"]["received"]) == (1, 1)
    assert "nothing was sent" not in view["summary"]


async def test_past_the_traffic_cap_a_refusal_after_bytes_went_out_is_still_watched():
    conn = _Connection(cap_bytes=8)
    _past_the_traffic_cap(conn)
    commands = _pass(conn)

    async def bytes_first(command, params):
        conn.sent("PWR 1\r")
        raise ValueError("refused by the driver")

    conn.call = bytes_first
    watched = await _done(await commands.send("power_on"))
    assert watched.ends_at == watched.returned_at + 0.3


async def test_past_the_traffic_cap_a_window_still_waits_for_its_read_back():
    """The read-back wait ends early only when nothing went out."""
    conn = _Connection(poll_interval=0.1, cap_bytes=8)
    _past_the_traffic_cap(conn)
    commands = _pass(conn, window_seconds=0.1, max_window_seconds=0.6)

    async def never_reported(command, params):
        conn.sent("PWR 1\r")

    conn.call = never_reported
    trial = await _done(await commands.send("power_on"))
    assert trial.finished_at - trial.returned_at > 0.5


async def test_past_the_traffic_cap_a_refusal_of_the_drivers_next_request_stays_later():
    conn = _Connection(cap_bytes=8)
    _past_the_traffic_cap(conn)
    commands = _pass(conn, window_seconds=HELD_OPEN)

    async def sends(command, params):
        conn.sent("PWR 1\r")

    conn.call = sends
    trial = await commands.send("power_on")
    conn.sent("NEXT?\r")
    conn.report("last_error", "busy")
    await _ended(commands, trial)
    assert trial.refusals["last_error"] is None
    assert [(r["error"], r["count"]) for r in trial.refusals["later"]] == [("busy", 1)]


async def test_past_the_event_count_kept_a_window_counts_its_own_unmatched_replies():
    conn = _Connection()
    for i in range(EVENT_DETAIL_KEPT):
        conn.fault("unmatched_response", {"text": f"NOISE {i}"})
    commands = _pass(conn)

    async def misread(command, params):
        conn.sent("PWR 1\r")
        conn.fault("unmatched_response", {"text": "ERR 1"})
        conn.fault("unmatched_response", {"text": "ERR 2"})

    conn.call = misread
    trial = await _done(await commands.send("power_on"))
    assert trial.refusals["unmatched"] == 2
    assert trial.refusals["unmatched_examples"] == ["ERR 1", "ERR 2"]


async def test_after_a_long_run_of_last_error_writes_a_window_still_hears_its_refusal():
    conn = _Connection()
    for i in range(5001):
        conn.report("last_error", f"OLD {i}")
    commands = _pass(conn)

    async def refuses(command, params):
        conn.sent("PWR 1\r")
        conn.report("last_error", "refused")

    conn.call = refuses
    trial = await _done(await commands.send("power_on"))
    assert [w["error"] for w in trial.error_writes] == ["refused"]
    assert trial.refusals["last_error"] == "refused"


async def test_past_the_changes_kept_a_window_still_sees_a_value_it_moved():
    conn = _Connection()
    conn.report("power", True)
    commands = _pass(conn, window_seconds=0.5)

    async def busy(command, params):
        conn.sent("PWR 1\r")
        for i in range(CHANGES_KEPT):
            conn.report("meter", i)
        conn.report("power", False)
        conn.report("power", True)

    conn.call = busy
    trial = await _done(await commands.send("power_on"))
    assert len(trial.changes) == CHANGES_KEPT
    assert trial.effects[0]["outcome"] == "confirmed"
    view = commands.report_record()["trials"][0]
    [power] = [m for m in view["moved"] if m["key"] == "power"]
    assert (power["first"], power["last"], power["times"], power["went_back"]) == (True, True, 2, True)


# -- a handler of the window's own that raises ----------------------------------

# What the window hears with (its class and method), and what makes it hear.
HEARS = {
    "a status value changed": (WindowListener, "_on_state", lambda conn: conn.report("power", True)),
    "the driver wrote an error": (
        WindowListener, "_on_error_write", lambda conn: conn.report("last_error", "busy")),
    "the driver published an error": (
        WindowListener, "_on_error", lambda conn: conn.emit("device.error", {"error": "busy"})),
    "the connection dropped": (WindowListener, "_on_gone", lambda conn: conn.emit("device.disconnected")),
    "the driver came back": (WindowListener, "_on_back", lambda conn: conn.emit("device.connected")),
    "a message came back": (WindowRecord, "_hear_entry", lambda conn: conn.heard("OK")),
    "a contract event": (
        WindowRecord, "_hear_event", lambda conn: conn.fault("unmatched_response", {"text": "?"})),
}


def _raises(monkeypatch, owner, name, *texts):
    """``owner.name`` raises each of ``texts`` in turn, then the last again."""
    left = list(texts)

    def broken(self, *_args):
        raise RuntimeError(left.pop(0) if len(left) > 1 else left[0])

    monkeypatch.setattr(owner, name, broken)


async def _happens(conn, what):
    done = HEARS[what][2](conn)
    if done is not None:
        await done


@pytest.mark.parametrize("what", sorted(HEARS))
async def test_a_handler_that_raises_closes_its_command_with_why(monkeypatch, what):
    """The event bus, the state store and the traffic recorder only log a
    raise, so a command whose record stopped part-way read as watched to the
    end. It says the audit could not finish watching it instead, at once and
    once, and the next command is watched as usual."""
    owner, name, _ = HEARS[what]
    conn = _Connection()
    conn.call = lambda _command, _params: asyncio.sleep(0)
    commands = _pass(conn, window_seconds=HELD_OPEN)
    with monkeypatch.context() as broken:
        _raises(broken, owner, name, "the record broke", "and again")
        trial = await commands.send("power_on")
        await _happens(conn, what)
        await _happens(conn, what)
        await _done(trial)
    assert trial.watch_error == "the record broke"
    kinds = [e.kind for e in commands.session.timeline]
    assert kinds.count("command.failed") == 1 and "command.done" not in kinds
    assert commands.to_dict()["trials"][0]["summary"] == (
        "the audit could not finish watching it: the record broke."
    )
    again = await _ended(commands, await commands.send("power_on"))
    assert again.watch_error == ""


async def test_a_handler_that_raises_during_the_call_waits_for_the_call(monkeypatch):
    """The driver is still working on the command: it is closed when the
    call returns, not under the driver, and nothing else is sent meanwhile."""
    conn = _Connection()
    commands = _pass(conn, window_seconds=HELD_OPEN)
    answer = asyncio.Event()

    async def slow(_command, _params):
        conn.report("power", True)
        await answer.wait()

    conn.call = slow
    _raises(monkeypatch, WindowListener, "_on_state", "the record broke")
    sending = asyncio.create_task(commands.send("power_on"))
    await _until(lambda: commands.trials and commands.trials[0].heard and commands.trials[0].heard.failure)
    assert commands.current() is commands.trials[0]
    with pytest.raises(AuditError, match="Wait for Power On"):
        await commands.send("query_power")
    answer.set()
    trial = await _done(await sending)
    assert trial.error == "" and trial.watch_error == "the record broke"


async def test_a_raise_in_the_drivers_own_write_never_reaches_the_driver(monkeypatch):
    """The store hands each last_error write over inside the write, so a
    raise there came out of the driver's own call and read as its refusal."""
    conn = _Connection()
    commands = _pass(conn)

    async def writes(_command, _params):
        conn.report("last_error", "busy")

    conn.call = writes
    _raises(monkeypatch, WindowListener, "_on_error_write", "the record broke")
    trial = await _done(await commands.send("power_on"))
    assert trial.error == "" and trial.watch_error == "the record broke"


async def test_the_audit_stopped_after_a_handler_raised_still_says_so():
    conn = _Connection()
    commands = _pass(conn, window_seconds=HELD_OPEN, flush_seconds=HELD_OPEN)
    trial = await commands.send("power_on")
    trial.heard.fail(RuntimeError("the record broke"))
    await commands.stop()
    assert trial.status == DONE and trial.watch_error == "the record broke"


async def test_status_queries_go_on_past_one_whose_record_broke(monkeypatch):
    """The failure is that query's own: the rest are still asked."""
    conn = _Connection()
    commands = _pass(conn, query_window_seconds=0.05)
    broken = {"left": 1}
    real = WindowRecord._hear_entry

    def once(self, *args):
        if broken["left"]:
            broken["left"] = 0
            raise RuntimeError("the record broke")
        real(self, *args)

    monkeypatch.setattr(WindowRecord, "_hear_entry", once)
    await commands.run_queries()
    await _until(lambda: commands.batch["status"] == "done")
    assert [bool(t.watch_error) for t in commands.trials] == [True] + [False] * (len(commands.trials) - 1)
    assert commands.batch["sent"] == commands.batch["total"] >= 2


async def test_a_query_whose_request_failed_got_no_reply():
    """The note that a request failed is not the device answering."""
    conn = _Connection()
    commands = _pass(conn)

    async def times_out(command, params):
        conn.sent("GET /power")
        conn.heard("", meta={"method": "GET", "target": "/power", "error": "timed out"})

    conn.call = times_out
    trial = await _done(await commands.send("query_power"))
    assert trial.received() == 0
    assert trial.query["outcome"] == "no_reply"
