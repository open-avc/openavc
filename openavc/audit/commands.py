"""Commands: what each of the driver's commands does to the device.

The person sends the driver's commands one at a time, each through the
sandbox's ``DeviceManager.send_command``: the door a panel press, a macro step
and the REST API all go through, so every gate they meet applies here too.
The command must be one the driver declares, child ids are coerced, the
parameters are checked against the driver's own schema, a device that is not
connected is refused (a command that declares ``available_offline`` passes),
and so is one inside a commanded restart. Nothing reaches the device that the
person did not press Send for, except the status queries they ask to run
together, the commands the audit's own pass sends once they start it
(``audit/auto_pass.py``, each put back), and, as a setting is written, the
status query that reads its value first (``audit/settings.py``).

**The command list** is the live driver's own declaration, read by
``audit/command_catalog.py`` (which commands are status queries, which are
suggested, the confirmation each asks for).

A command refused before anything was sent (its parameters, the driver's own
check) closes its window at once: there is nothing on the device to watch
for. One that fails after sending is watched like any other.

**One command at a time.** A second Send while a command is still being
watched is refused in words, so every reply and every status change in a
command's window belongs to that command and to nothing the audit sent after
it.

**Status queries run as one batch**: each in turn, then a short wait for its
reply before the next. A query that needs a value nobody has given (a
required parameter) is left for its own Send.

Sending a command ends the connect-and-listen window first if it is still
open, because that window promises to send none of the driver's commands.

**What a command did** is read from its **window**: from the moment it is
sent until ``WINDOW_SECONDS`` after it returns ("Wait longer" adds more, up to
``MAX_WINDOW_SECONDS``; "Stop watching" ends it). A command that declares what
it sets is watched until the driver's next poll has had time to report it (a
device that reports a value only when polled), and ends at the usual time once
every declared value has come back. In the window the audit keeps
every byte both ways, every status value that changed, and every sign that
the device refused it: an error the driver raised or published
(``device.error``), a ``last_error`` it wrote, a reply no response rule
matched. Once the window closes, the command's declared effect and a status
query's answer are judged against what the device reports then
(``audit/effects.py``). A command the driver said succeeded while no byte left
for the device is flagged (``sent_nothing``, the window record's
:meth:`~openavc.audit.command_window.WindowRecord.sent`): the gate nothing
else catches.

**A command that restarts the device** (``restarts_device_for``) is watched
for its declared window and ``RESTART_MARGIN_SECONDS`` more, ending
``AFTER_RECONNECT_SECONDS`` after the driver is back. The record says when
OpenAVC noticed the device go, when the driver reconnected, and whether that
was inside the declared window: the measurement a driver's figure is set from.

**Try again** sends the same command with the same values (held on the
server, so a secret one never goes back to the browser). Every command
records how long after the previous one it was sent, which is how a device
that refuses a command for a few seconds after a related one shows up.

A command that asks for a confirmation is sent either way: asking is the
wizard's, as on the device page.

**"Did it happen?"** Then the person says what they saw on the device
itself (``yes``, ``no``, ``partly``, ``cant_tell``) with an optional note. It
is their answer, kept beside what the device reported, never merged into it:
a display that said "input hdmi2" while the screen stayed black is exactly
the disagreement a report exists to show.

**What changed**, per command and over the run, is ``audit/changes.py``; what
a command did, in words, is ``audit/command_text.py``.

Every command sent is kept for the report (:meth:`CommandPass.report_record`):
what was asked, what the driver's ``send_command`` returned or raised, the
traffic from the moment it was sent to the end of its window, and what the
window showed.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from openavc.audit.auto_pass import LABEL as AUTO_LABEL, AutoPass
from openavc.audit.changes import changed_values, current_values, moved_from
from openavc.audit.command_catalog import command_catalog, secret_params
from openavc.audit.command_text import ANSWERS, params_line, params_text, trial_sentence
from openavc.audit.command_window import (
    DONE, SENDING, WATCHING, WindowListener, WindowRecord, drops_seen, restart_seen,
)
from openavc.audit.driver_reading import AuditedDriver, model_for
from openavc.audit.effects import (
    Readout,
    declared_effects,
    effect_holds,
    judged_effects,
    query_answer,
)
from openavc.audit.exchange import frames_in, own_send, refusals, unmatched_replies
from openavc.audit.observe import REPLY_WINDOW_SECONDS, recorded
from openavc.audit.session import AuditError, error_sentence
from openavc.audit.setting_reading import (
    secret_status_values, settings_by_variable, shown_status_records,
)
from openavc.core.device_traffic import serialize_entry
from openavc.drivers.command_files import CommandFile, DeviceFile

if TYPE_CHECKING:
    from openavc.audit.passes import DriverRun
    from openavc.audit.session import AuditSession

# How long a command is watched after it returns.
WINDOW_SECONDS = 10.0
# A status query sent with the others waits only for its reply.
QUERY_WINDOW_SECONDS = REPLY_WINDOW_SECONDS
# What "Wait longer" adds, and the most a window can be held, from the return.
EXTEND_SECONDS = 10.0
MAX_WINDOW_SECONDS = 120.0
# A command that restarts the device: watched for its declared window and
# this much more, and ended this long after the driver is back.
RESTART_MARGIN_SECONDS = 60.0
AFTER_RECONNECT_SECONDS = 10.0
# How often the wizard hears about a command being watched.
FLUSH_SECONDS = 0.5
# Traffic entries and state changes each command shows live (the report
# keeps them all). The traffic keeps LIVE_HEAD entries from the command's own
# message on, and the newest: a poll that lands in the window would otherwise
# push what the command sent, and what came straight back, out of view.
LIVE_ENTRIES = 40
LIVE_HEAD = 20
LIVE_CHANGES = 20
# A value that changed, with nothing being watched, this long before a
# command was sent was already moving (a meter, a clock): its changes in the
# command's window are shown apart from what the command moved.
ALREADY_MOVING_SECONDS = 60.0

NOT_CONNECTED_YET = "Connect the driver first, on the Connect and listen step."
BUSY = "Wait for {label} to finish before sending another command."
# What the status queries are called while they run, in every step's refusal.
QUERIES_LABEL = "the status queries"
NO_QUERIES = (
    "{driver} has no status queries that can run together: each one needs a value or a file, "
    "or has a warning to read before it is sent. Send them one at a time."
)
NOT_WATCHING = "No command is being watched."
WATCH_CAP = "A command is watched for {span} at most."
NO_SUCH_TRIAL = "There is no command number {number} to send again."
# A file is used once and deleted, so a command that takes one is sent again
# from the list, with the file chosen again.
FILE_NOT_AGAIN = "Choose the file again and send {label} from the list."
NO_TRIAL_TO_ANSWER = "There is no command number {number} to answer for."
NOT_SENT_YET = "Wait for {label} to be sent before saying what the device did."


@dataclass
class CommandTrial:
    """One command sent, and what came of it."""

    number: int
    command: str
    label: str
    params: dict[str, Any]
    # The how-manyth time this command was sent in this run (1 = first).
    attempt: int
    # Sent by "Run all status queries" rather than its own Send.
    batch: bool
    # Which connect-and-listen attempt's connection carried it.
    connect_attempt: int
    sent_at: float
    returned_at: float | None = None
    ends_at: float | None = None
    finished_at: float | None = None
    status: str = SENDING
    result: Any = None
    error: str = ""
    error_type: str = ""
    # The audit's own failure while it sent or watched the command (its
    # window closed early), as a sentence; the driver's call is ``error``.
    watch_error: str = ""
    # Parameters the driver marks secret: shown as *** wherever the trial is.
    secret_params: set[str] = field(default_factory=set)
    # What the driver declares about the command, as the catalog said.
    declared: dict[str, Any] = field(default_factory=dict)
    # Its parameters as the catalog declared them when it was sent, which
    # name each value in its parameter line.
    param_defs: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)
    # The previous command sent in this run: {"number", "command", "label", "seconds"}.
    since_previous: dict[str, Any] | None = None
    # The device's state when it was sent, and what changed in its window:
    # the first CHANGES_KEPT changes as they came, and every change folded
    # per value (``changes.fold_change``), however many.
    before: dict[str, Any] = field(default_factory=dict)
    changes: list[dict[str, Any]] = field(default_factory=list)
    moves: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The status values already changing on their own when it was sent.
    already_moving: list[str] = field(default_factory=list)
    # Errors the driver published for the device while it was watched.
    device_errors: list[dict[str, Any]] = field(default_factory=list)
    # Every last_error the driver wrote while it was watched: {"t", "error"}.
    error_writes: list[dict[str, Any]] = field(default_factory=list)
    # When OpenAVC saw the device go and the driver come back (a restart).
    went_away_at: float | None = None
    back_at: float | None = None
    # "Wait longer" seconds added; "Stop watching" pressed.
    extended: float = 0.0
    stopped_early: bool = False
    # Filled in when the window closes (see ``CommandPass._conclude``).
    effects: list[dict[str, Any]] = field(default_factory=list)
    query: dict[str, Any] | None = None
    refusals: dict[str, Any] = field(default_factory=dict)
    sent_nothing: bool | None = None
    restart: dict[str, Any] | None = None
    # Every drop inside the window, in order, with when the driver was back:
    # [went, back or None]. A device rebooting can reset the first connection
    # back too, so there can be more than one.
    gone_and_back: list[list[float | None]] = field(default_factory=list)
    # The drops inside the window of a command that does not declare a
    # restart: [{"after", "back_after"}], seconds after the send and after
    # the drop.
    drops: list[dict[str, Any]] = field(default_factory=list)
    # The person's answer to "Did it happen?": {"answer", "note", "at"}.
    answer: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    # What the observer heard while the window was open (the window's
    # listener opens it), placed by the observer's numbers, not by clock:
    # ``time.time()`` ticks every 15.6 ms on Windows before Python 3.13, so a
    # reply that landed just before the send can carry the send's own
    # timestamp. None for a trial never sent.
    heard: WindowRecord | None = field(default=None, repr=False, compare=False)
    # Set once the driver's call has returned (or failed): what ``send``
    # waits for before answering, so its answer already holds a refusal.
    returned: asyncio.Event = field(default_factory=asyncio.Event, repr=False, compare=False)
    # A command that takes or hands back a file (its params hold CommandFile
    # objects, shown as name and size): sent with files allowed, answered as
    # soon as it starts, never sent again by "Try again".
    file_command: bool = False
    # Run once the driver's call has returned: the staged uploads go.
    on_finished: Any = field(default=None, repr=False, compare=False)
    # Keeps a file the command handed back, for the wizard's download:
    # (DeviceFile) -> {"id", "name", "size"}.
    keep_file: Any = field(default=None, repr=False, compare=False)
    # The file it handed back: {"id", "name", "size"} (the id is the download's).
    returned_file: dict[str, Any] | None = None
    # What the audit's own pass expects a route it sent to read, as
    # ``effects.declared_effects`` words it: a route declares no ``sets``.
    expects: list[dict[str, Any]] | None = field(default=None, repr=False, compare=False)


    def sent_count(self) -> int:
        """How many messages were sent in the window, kept for the report or not."""
        return len(self.heard.sends) if self.heard is not None else 0

    def received(self) -> int:
        """How many messages came back in the window."""
        return self.heard.received if self.heard is not None else 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "command": self.command,
            "label": self.label,
            "params": {
                k: "***" if k in self.secret_params else recorded(v)
                for k, v in self.params.items()
            },
            "attempt": self.attempt,
            "batch": self.batch,
            "connect_attempt": self.connect_attempt,
            "sent_at": self.sent_at,
            "returned_at": self.returned_at,
            "ends_at": self.ends_at,
            "finished_at": self.finished_at,
            "status": self.status,
            "result": self.result,
            "error": self.error,
            "error_type": self.error_type,
            "watch_error": self.watch_error,
            "since_previous": self.since_previous,
            "extended": self.extended,
            "stopped_early": self.stopped_early,
            "changes": list(self.changes),
            "already_moving": list(self.already_moving),
            "device_errors": list(self.device_errors),
            "error_writes": list(self.error_writes),
            "effects": list(self.effects),
            "query": self.query,
            "refusals": dict(self.refusals),
            "sent_nothing": self.sent_nothing,
            "restart": self.restart,
            "drops": list(self.drops),
            "answer": dict(self.answer) if self.answer else None,
            "file_command": self.file_command,
            "returned_file": (
                {"name": self.returned_file["name"], "size": self.returned_file["size"]}
                if self.returned_file else None
            ),
            **self.extra,
        }


class CommandPass:
    """The commands step for one driver run."""

    def __init__(self, session: "AuditSession", run: "DriverRun") -> None:
        self.session = session
        self.run = run
        # How long a window is held and how often the wizard hears of it
        # (``commands_for`` lets a test set its own).
        self.window_seconds = WINDOW_SECONDS
        self.query_window_seconds = QUERY_WINDOW_SECONDS
        self.max_window_seconds = MAX_WINDOW_SECONDS
        self.restart_margin_seconds = RESTART_MARGIN_SECONDS
        self.after_reconnect_seconds = AFTER_RECONNECT_SECONDS
        self.flush_seconds = FLUSH_SECONDS
        self.trials: list[CommandTrial] = []
        # "Run all status queries": {"status", "total", "sent", "skipped"}.
        self.batch: dict[str, Any] | None = None
        self._task: asyncio.Task | None = None
        # The command list as it stood when the driver stopped, for the report.
        self._final_catalog: list[dict[str, Any]] | None = None
        # The command list, the picker values and "what changed", as the
        # wizard last heard them.
        self._catalog_sent: list[dict[str, Any]] | None = None
        self._pickers_sent: dict[str, Any] | None = None
        self._changed_sent: list[dict[str, Any]] | None = None
        self._auto_sent: dict[str, Any] | None = None
        # The audit's own pass (``audit/auto_pass.py``).
        self.auto = AutoPass(self)

    # -- where it runs --------------------------------------------------------

    def _connected(self) -> bool:
        """Is the current attempt's driver connected to the device?"""
        listen = self.run.listen
        return listen is not None and listen.sandbox.started

    def _live(self):
        """The current attempt, while its driver is connected to the device."""
        if not self._connected():
            raise AuditError(NOT_CONNECTED_YET)
        return self.run.listen

    def _attempt(self, trial: CommandTrial) -> Any:
        """The connect-and-listen attempt whose connection carried ``trial``."""
        return self.run.listens[trial.connect_attempt] if self.run.listens else None

    def _observer(self, trial: CommandTrial) -> Any:
        """The traffic observer of the connection that carried ``trial``; None
        before any connection did."""
        attempt = self._attempt(trial)
        return attempt.sandbox.observer if attempt is not None else None

    def _reading(self) -> AuditedDriver:
        return model_for(self.run)

    def catalog(self) -> list[dict[str, Any]]:
        if self._final_catalog is not None and not self._connected():
            return self._final_catalog
        return command_catalog(self._reading())

    def catalog_entry(self, name: str) -> dict[str, Any] | None:
        """The command list's entry for ``name``; None for a name the driver
        does not declare."""
        return next((c for c in self.catalog() if c["name"] == name), None)

    def picker_state(self) -> dict[str, Any]:
        """The status values the command list's parameter pickers read
        (``options_state``), from the device as it reports them now."""
        keys = {
            pdef["options_state"]
            for entry in self.catalog()
            for pdef in (entry.get("params") or {}).values()
            if isinstance(pdef, dict) and isinstance(pdef.get("options_state"), str)
        }
        state = self.run.listen.sandbox.device_state() if self._connected() else {}
        return {key: recorded(state.get(key)) for key in sorted(keys)}

    def _driver_name(self) -> str:
        return self.run.choice.identity.get("name") or self.run.choice.driver_id

    def current(self) -> CommandTrial | None:
        """The command being sent or watched, if any."""
        if self.trials and self.trials[-1].status != DONE:
            return self.trials[-1]
        return None

    def _batch_running(self) -> bool:
        return self.batch is not None and self.batch.get("status") == "running"

    def busy_with(self) -> str | None:
        """What this step is sending or watching, as a refusal elsewhere names
        it: the status queries while they run, else the command; None when
        nothing is. Each step that waits for it says so in its own words."""
        if self._batch_running():
            return QUERIES_LABEL
        if self.auto.running:
            return AUTO_LABEL
        busy = self.current()
        return busy.label if busy is not None else None

    def _refuse_if_busy(self) -> None:
        label = self.busy_with()
        if label is None and self.run.settings is not None:
            setting = self.run.settings.current()
            label = setting.label if setting is not None else None
        if label is not None:
            raise AuditError(BUSY.format(label=label))

    # -- sending ----------------------------------------------------------------

    async def send(
        self,
        name: str,
        params: dict[str, Any] | None = None,
        *,
        files: dict[str, CommandFile] | None = None,
        on_finished: Any = None,
        keep_file: Any = None,
    ) -> CommandTrial:
        """Send one command and watch what it does (in the background).

        ``files`` fills a command's file params; ``on_finished`` runs once
        the driver's call has returned (the door's staged uploads go), and
        ``keep_file`` keeps a file the command hands back for the wizard's
        download.
        """
        listen = self._ready(on_finished)
        # A name the driver does not declare is still sent: the manager's own
        # refusal is part of what the audit records about the driver.
        entry = self.catalog_entry(name) or {"name": name, "label": name}
        listen.end_window_now("A command was sent")
        self.session.enter_step("commands")
        trial = self._open_trial(entry, {**(params or {}), **(files or {})}, batch=False)
        trial.file_command = _moves_a_file(entry) or bool(files)
        trial.on_finished = on_finished
        trial.keep_file = keep_file
        task = self._task = self.session.track_task(
            asyncio.create_task(self._send_and_watch(trial)), fails=self._failed,
        )
        # A file can take minutes to reach a device, longer than a request
        # may wait (30 s through the cloud tunnel): answered as soon as it
        # starts, and followed over audit.subscribe like every send.
        if not trial.file_command:
            await _until_returned(trial, task)
        return trial

    def _ready(self, on_finished: Any) -> Any:
        """The connection a Send goes out on, or the refusal; a refused Send
        still lets the door's staged uploads go."""
        try:
            self._refuse_if_busy()
            return self._live()
        except AuditError:
            if on_finished is not None:
                on_finished()
            raise

    async def send_again(self, number: int, name: str | None = None) -> CommandTrial:
        """"Try again": the same command with the same values as command
        ``number`` (secret ones included, which never left the server).
        ``name``, when given, must be that command's."""
        earlier = next((t for t in self.trials if t.number == number), None)
        if earlier is None or (name is not None and earlier.command != name):
            raise AuditError(NO_SUCH_TRIAL.format(number=number))
        if earlier.file_command:
            raise AuditError(FILE_NOT_AGAIN.format(label=earlier.label))
        return await self.send(earlier.command, dict(earlier.params))

    def answer(self, number: int, answer: str, note: str = "") -> CommandTrial:
        """Record what the person saw the device do for command ``number``.
        Answering again replaces the answer (the timeline keeps both)."""
        trial = next((t for t in self.trials if t.number == number), None)
        if trial is None:
            raise AuditError(NO_TRIAL_TO_ANSWER.format(number=number))
        if trial.status == SENDING:
            raise AuditError(NOT_SENT_YET.format(label=trial.label))
        trial.answer = {"answer": answer, "note": note, "at": time.time()}
        self.session.add_timeline(
            "command.answer",
            f"{trial.label}: {ANSWERS[answer]}{' Note: ' + note if note else ''}",
            run=self.run.index, trial=trial.number, command=trial.command, answer=answer,
        )
        self._publish(trial)
        return trial

    def _watched(self) -> CommandTrial:
        """The command whose window is open, or the refusal."""
        trial = self.current()
        if trial is None or trial.status != WATCHING:
            raise AuditError(NOT_WATCHING)
        return trial

    def extend(self, seconds: float = EXTEND_SECONDS) -> None:
        """"Wait longer": keep watching the current command, up to the most a
        window can be held from its return (a declared restart's, when longer)."""
        trial = self._watched()
        if trial.ends_at is None:
            raise AuditError(NOT_WATCHING)
        start = trial.returned_at or trial.sent_at
        cap = start + max(self.max_window_seconds, self._restart_span(trial))
        if trial.ends_at >= cap - 0.001:
            raise AuditError(WATCH_CAP.format(span=_duration(cap - start)))
        new_end = min(trial.ends_at + seconds, cap)
        trial.extended += new_end - trial.ends_at
        trial.ends_at = new_end
        self._publish(trial)

    def end_now(self) -> None:
        """"Stop watching": close the current command's window now."""
        trial = self._watched()
        trial.stopped_early = True
        trial.ends_at = time.time()
        self._publish(trial)

    async def run_queries(self) -> None:
        """Send every status query that needs no value, one after another."""
        self._refuse_if_busy()
        listen = self._live()
        queries, skipped = _status_queries(self.catalog())
        if not queries:
            raise AuditError(NO_QUERIES.format(driver=self._driver_name()))
        listen.end_window_now("The status queries were sent")
        self.session.enter_step("commands")
        self.batch = {"status": "running", "total": len(queries), "sent": 0, "skipped": skipped}
        self.session.add_timeline(
            "commands.queries",
            f"Running {len(queries)} status "
            f"{'query' if len(queries) == 1 else 'queries'} one after another.",
            run=self.run.index,
        )
        self._task = self.session.track_task(
            asyncio.create_task(self._run_batch(queries)), fails=self._failed,
        )

    async def _run_batch(self, queries: list[dict[str, Any]]) -> None:
        try:
            for entry in queries:
                if not self._connected():
                    break
                trial = self._open_trial(entry, {}, batch=True)
                await self._send_and_watch(trial, window=self.query_window_seconds)
                self.batch["sent"] += 1
        finally:
            if self.batch is not None:
                self.batch["status"] = "done"
            self._publish()

    def open_audit_trial(self, send: Any, *, role: str, of: int | None = None) -> CommandTrial:
        """A trial the audit's own pass sends (``audit/auto_pass.py``): marked
        as the audit's, and a route's expected values riding on it."""
        entry = self.catalog_entry(send.command) or {"name": send.command, "label": send.label}
        trial = self._open_trial(entry, dict(send.params), batch=False, audit_pass={"role": role, "of": of})
        if send.route:
            trial.expects = [dict(e) for e in send.expects]
        return trial

    def _open_trial(
        self, entry: dict[str, Any], params: dict[str, Any], *, batch: bool,
        audit_pass: dict[str, Any] | None = None,
    ) -> CommandTrial:
        name = entry["name"]
        secret_names = secret_params(entry)
        self._keep_secrets(secret_names, params)
        previous = self.trials[-1] if self.trials else None
        now = time.time()
        # Read before the trial is added: from then on something is watched.
        moving = self.run.moving_since(now - ALREADY_MOVING_SECONDS)
        trial = CommandTrial(
            number=len(self.trials) + 1,
            command=name,
            label=str(entry.get("label") or name),
            params=params,
            attempt=1 + sum(1 for t in self.trials if t.command == name),
            batch=batch,
            connect_attempt=max(0, len(self.run.listens) - 1),
            sent_at=now,
            secret_params=secret_names,
            declared=_declared(entry),
            param_defs=entry.get("params") if isinstance(entry.get("params"), dict) else {},
            since_previous=_since(previous, now),
            before=dict(self.run.listen.sandbox.device_state()),
            already_moving=moving,
        )
        if audit_pass:
            trial.extra["audit_pass"] = audit_pass
        self.trials.append(trial)
        self.session.add_timeline(
            "command.sent",
            _sent_text(trial, params_text(trial.to_dict()['params'], trial.param_defs)),
            run=self.run.index, trial=trial.number, command=name,
        )
        self._publish(trial)
        return trial

    def _keep_secrets(self, names: set[str], params: dict[str, Any]) -> None:
        """A value typed into a secret parameter (a password a command sets,
        or one named like a credential) is masked in every record, the
        traffic included."""
        secret = {str(params[k]) for k in names if params.get(k) not in (None, "")}
        if secret:
            self.run.secrets |= secret
            self.run.listen.sandbox.observer.add_secrets(secret)

    def _readback_span(self, trial: CommandTrial) -> float:
        """How long a command that declares what it sets may be watched for
        the device to report it: until the driver's next poll has had time to
        answer (the poll interval and ``REPLY_WINDOW_SECONDS``), within the
        ceiling. 0 for a command that declares nothing, or a driver that does
        not poll. A device that reports a value only when polled, more slowly
        than the window, otherwise reads as never having taken a command that
        worked."""
        if not trial.declared.get("sets") and not trial.expects:
            return 0.0
        attempt = self._attempt(trial)
        poll = float(getattr(attempt, "poll_interval", 0.0) or 0.0)
        if poll <= 0:
            return 0.0
        return min(poll + REPLY_WINDOW_SECONDS, self.max_window_seconds)

    def _read_back(self, trial: CommandTrial, sandbox: Any) -> bool:
        """Has the device reported each value the command declares since the
        call returned, or does it already read what it should? (A reply on
        its way when the command was sent can still answer with the old
        value.)"""
        state = sandbox.device_state()
        fresh = trial.heard.reported() if trial.heard is not None else set()
        settings = settings_by_variable(self._reading().info)
        for effect in self._effects_of(trial):
            if not effect["has_value"]:
                continue
            key = effect["state_key"]
            holds = effect_holds(effect["expected"], state.get(key), settings.get(key))
            if key not in fresh and not holds:
                return False
        return True

    def _effects_of(self, trial: CommandTrial) -> list[dict[str, Any]]:
        """What ``trial`` should read once sent: what the audit's own pass
        expects of a route, else what the command declares."""
        if trial.expects is not None:
            return list(trial.expects)
        return declared_effects(self._declaration(trial), trial.params, self._reading())

    def _restart_span(self, trial: CommandTrial) -> float:
        declared = trial.declared.get("restarts_device_for") or 0
        return float(declared) + self.restart_margin_seconds if declared else 0.0

    async def _send_and_watch(self, trial: CommandTrial, *, window: float | None = None) -> None:
        """Send ``trial`` and hold its window open. ``window``: the batch's
        query window, which is never held for a read-back. A raise leaves the
        trial open for :meth:`_failed`, which closes it with the failure."""
        sandbox = self.run.listen.sandbox
        listener = WindowListener(
            trial, sandbox, guard=self.session.guard_callback,
            after_reconnect_seconds=self.after_reconnect_seconds,
        )
        finished = False
        try:
            await self._call(trial, sandbox, window)
            await self._hold_open(trial, sandbox, window)
            finished = True
        except asyncio.CancelledError:
            # Stopped by the audit: what the window saw so far stands.
            finished = True
            raise
        finally:
            listener.close()
            if finished:
                self._end_window(trial)

    async def _call(self, trial: CommandTrial, sandbox: Any, window: float | None) -> None:
        """The driver's call through the production door: what it returned
        or raised, and then the window opens."""
        try:
            result = await sandbox.manager.send_command(
                sandbox.device_id, trial.command, trial.params or None,
                files_allowed=trial.file_command,
            )
            trial.result = recorded(result)
            if isinstance(result, DeviceFile) and trial.keep_file is not None:
                trial.returned_file = trial.keep_file(result)
        except asyncio.CancelledError:
            trial.error = "The audit stopped before the command finished."
            raise
        except Exception as exc:
            trial.error = error_sentence(exc)
            trial.error_type = type(exc).__name__
        finally:
            self._returned(trial, sandbox, window)

    def _returned(self, trial: CommandTrial, sandbox: Any, window: float | None) -> None:
        """The call is over: the door's staged uploads go, where the traffic
        and the store stood is noted, the window opens for as long as it
        will be watched, and ``send`` and the wizard hear of it."""
        if trial.on_finished is not None:
            trial.on_finished()
            trial.on_finished = None
        trial.returned_at = time.time()
        if trial.heard is not None:
            trial.heard.call_returned(trial.returned_at)
        trial.ends_at = trial.returned_at + self._window_span(trial, sandbox, window)
        trial.status = WATCHING
        trial.returned.set()
        self._publish(trial)

    def _window_span(self, trial: CommandTrial, sandbox: Any, window: float | None) -> float:
        """How long after the call returned the window stays open: the usual
        window (or the batch's), a declared restart's and, for a command of
        its own, the read-back wait, whichever is longest. A command refused
        before a byte left for the device has nothing to watch."""
        span = self.window_seconds if window is None else window
        if trial.error:
            return 0.0 if _refused_unsent(trial) else span
        if window is None:
            return max(span, self._restart_span(trial), self._readback_span(trial))
        return max(span, self._restart_span(trial))

    async def _hold_open(self, trial: CommandTrial, sandbox: Any, window: float | None) -> None:
        """Keep the window open until it ends, the driver stops or the
        window's own record breaks, telling the wizard as it goes. A window held past the usual time only to hear the
        device report what the command declares ends as usual once it has
        (or when nothing was sent, so nothing can come back)."""
        waiting_for_readback = self._waits_for_readback(trial, window)
        usual_end = (trial.returned_at or 0) + self.window_seconds
        while _still_watching(trial, sandbox):
            await asyncio.sleep(
                min(self.flush_seconds, max(0.0, (trial.ends_at or 0) - time.time()))
            )
            if waiting_for_readback and self._read_back_settled(trial, sandbox, usual_end):
                trial.ends_at = time.time()
                waiting_for_readback = False
            self._publish(trial)

    def _waits_for_readback(self, trial: CommandTrial, window: float | None) -> bool:
        """Is the window held past the usual time only for a read-back? Never
        for the batch's queries, a refusal or a restart."""
        if window is not None or trial.error or self._restart_span(trial):
            return False
        return self._readback_span(trial) > self.window_seconds

    def _read_back_settled(self, trial: CommandTrial, sandbox: Any, usual_end: float) -> bool:
        """Past the usual end with no "Wait longer": has the device reported
        what the command declares, or did nothing go out?"""
        if trial.extended or time.time() < usual_end:
            return False
        return self._read_back(trial, sandbox) or not _sent(trial)

    def _end_window(self, trial: CommandTrial) -> None:
        """The window is over: close it with what it showed or, when its own
        record broke part-way, with why it could not be watched. Only that
        command is lost; whatever is sending goes on."""
        failure = _record_failure(trial)
        if failure is not None and trial.status != DONE:
            self._break_off(trial, error_sentence(failure))
        else:
            self._finish(trial)

    def _finish(self, trial: CommandTrial) -> None:
        if trial.status == DONE:
            return
        trial.finished_at = time.time()
        if trial.heard is not None:
            trial.heard.close()
        # Concluded before it is done: a conclusion that raises leaves the
        # trial open for the step's failure.
        self._conclude(trial)
        trial.status = DONE
        self.session.add_timeline(
            "command.done",
            f"{trial.label}: {trial_sentence(self._trial_view(trial, every_entry=False))}",
            run=self.run.index, trial=trial.number, command=trial.command,
        )
        if trial.sent_nothing:
            self.session.add_timeline(
                "contract.command_sent_nothing",
                f"{trial.label}: the driver said it succeeded, but nothing was sent to the device.",
                run=self.run.index, trial=trial.number, command=trial.command,
            )
        self._publish(trial)

    def _failed(self, exc: BaseException) -> None:
        """A Send or the status queries raised: the command it was on closes
        with the failure as its outcome, and the next Send is not refused as
        busy. Called by the session with the tracked task's exception."""
        why = error_sentence(exc)
        trial = self.current()
        if trial is None:
            self.session.add_timeline(
                "commands.failed", f"The audit stopped sending commands: {why}",
                run=self.run.index,
            )
            self._publish()
            return
        self._break_off(trial, why)

    def _break_off(self, trial: CommandTrial, why: str) -> None:
        """Close ``trial`` with the audit's own failure as its outcome."""
        trial.watch_error = why
        if trial.on_finished is not None:
            trial.on_finished()
            trial.on_finished = None
        trial.returned.set()
        trial.finished_at = time.time()
        trial.status = DONE
        self.session.add_timeline(
            "command.failed", f"{trial.label}: {trial_sentence(trial.to_dict())}",
            run=self.run.index, trial=trial.number, command=trial.command,
        )
        self._publish(trial)

    def _conclude(self, trial: CommandTrial) -> None:
        """What the window showed: the declared effect against what the
        device reports now, a status query's answer, the signs of a refusal,
        whether anything was sent, and how a drop or a restart went."""
        attempt = self._attempt(trial)
        observer = attempt.sandbox.observer if attempt is not None else None
        if not trial.error:
            self._judge(trial, attempt)
        trial.refusals.update(refusals(trial, observer))
        trial.refusals.update(unmatched_replies(trial))
        if not trial.error and attempt is not None:
            trial.sent_nothing = _sent_nothing(trial, attempt)
        restarts = trial.declared.get("restarts_device_for")
        if trial.went_away_at and not restarts:
            # The connection dropped while it was watched: say so, every time,
            # rather than letting the values a reconnect rewrites read as the
            # command's.
            trial.drops = drops_seen(trial)
        if restarts and not trial.error:
            trial.restart = restart_seen(trial)

    def _judge(self, trial: CommandTrial, attempt: Any) -> None:
        """The declared effect against what the device reports now, and a
        status query's answer."""
        readout = Readout(
            state=current_values(attempt) if attempt is not None else {},
            changed=set(trial.moves),
            reading=self._reading(),
        )
        entry = self._declaration(trial)
        trial.effects.extend(judged_effects(entry, trial, readout, trial.expects))
        if trial.declared.get("query_for"):
            trial.query = query_answer(entry, trial, readout)

    def _declaration(self, trial: CommandTrial) -> dict[str, Any]:
        """What the command declares, with its parameters, as the effect
        check reads it."""
        return {**trial.declared, "params": self._params_of(trial.command)}

    def _params_of(self, command: str) -> dict[str, Any]:
        return dict((self.catalog_entry(command) or {}).get("params") or {})

    async def stop(self) -> None:
        """End what is being sent or watched, the audit's own pass putting
        back what it changed first; keep every record."""
        await self.auto.stop()
        await self._cancel_task()
        busy = self.current()
        if busy is not None:
            if busy.returned_at is None:
                busy.returned_at = time.time()
            self._end_window(busy)
        if self._batch_running():
            self.batch["status"] = "done"
            self._publish()
        if self._connected():
            self._final_catalog = command_catalog(self._reading())

    async def _cancel_task(self) -> None:
        """Cancel what is being sent or watched and wait for it to unwind
        (never the task that is asking)."""
        task = self._task
        if task is None or task.done() or task is asyncio.current_task():
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    # -- reading -----------------------------------------------------------------

    def _trial_view(self, trial: CommandTrial, *, every_entry: bool) -> dict[str, Any]:
        """``trial`` as the wizard shows it (with ``every_entry``, as the
        report keeps it): its traffic, secrets masked, what it moved and,
        once its window has closed, what it did in words. The live view
        keeps the newest ``LIVE_CHANGES`` changes and errors, and carries
        the parameter line the wizard draws (``params_line``, from the
        masked values); the report words its rows from ``params`` itself."""
        observer = self._observer(trial)
        redactor = observer.redactor() if observer is not None else None
        out = trial.to_dict()
        out["traffic"] = _traffic_view(trial, observer, redactor, every_entry=every_entry)
        moves = trial.moves
        if redactor is not None:
            for key in _MASKED:
                out[key] = redactor.value(out[key])
            moves = redactor.value(moves)
        info = self._reading().info
        out["moved"] = moved_from(moves, trial.already_moving, info)
        secret = secret_status_values(info)
        for key in _STATUS_RECORDS:
            out[key] = shown_status_records(secret, out[key])
        out["summary"] = trial_sentence(out) if trial.status == DONE else ""
        if not every_entry:
            out["params_line"] = params_line(out["params"], trial.param_defs)
            out["changes"] = out["changes"][-LIVE_CHANGES:]
            out["device_errors"] = out["device_errors"][-LIVE_CHANGES:]
        return out

    def to_dict(self) -> dict[str, Any]:
        current = self.current()
        return {
            "catalog": self.catalog(),
            "picker_state": self.picker_state(),
            "batch": dict(self.batch) if self.batch else None,
            "auto": self.auto.to_dict(),
            "current": current.number if current is not None else None,
            "trials": [self._trial_view(t, every_entry=False) for t in self.trials],
            "changed": changed_values(self.run),
        }

    def report_record(self) -> dict[str, Any]:
        """The commands as the report keeps them: the list the driver
        declared, every command sent with all of its window's traffic, and
        what changed."""
        return {
            "catalog": self.catalog(),
            "batch": dict(self.batch) if self.batch else None,
            "auto": self.auto.to_dict(),
            "trials": [self._trial_view(t, every_entry=True) for t in self.trials],
            "changed": changed_values(self.run),
        }

    def publish_update(self) -> None:
        """Tell the wizard the batch, what is current and what changed (a
        setting written elsewhere moves "what changed" too)."""
        self._publish()

    def refresh(self) -> None:
        """Tell the wizard whatever the device's own reports have moved since
        it last heard: the command list (a Python driver can add commands
        once connected), the picker values, "what changed". Called as the
        connection's state moves; sends nothing when none of them did."""
        update = self._lists_update()
        changed = changed_values(self.run)
        if changed != self._changed_sent:
            update["changed"] = changed
            self._changed_sent = changed
        if update:
            self.session.publish({"type": "audit.commands", "run": self.run.index, "commands": update})

    def _lists_update(self) -> dict[str, Any]:
        """The command list, the picker values and the automatic commands,
        each only if it changed since the wizard last heard it."""
        update: dict[str, Any] = {}
        auto = self.auto.to_dict()
        if auto != self._auto_sent:
            update["auto"] = auto
            self._auto_sent = auto
        catalog = self.catalog()
        if catalog != self._catalog_sent:
            update["catalog"] = catalog
            self._catalog_sent = catalog
        pickers = self.picker_state()
        if pickers != self._pickers_sent:
            update["picker_state"] = pickers
            self._pickers_sent = pickers
        return update

    def _publish(self, trial: CommandTrial | None = None) -> None:
        """Tell the wizard what moved: the trial that changed (merged by its
        number), the batch, and the command list and picker values only when
        they changed."""
        current = self.current()
        changed = changed_values(self.run)
        self._changed_sent = changed
        update: dict[str, Any] = {
            "batch": dict(self.batch) if self.batch else None,
            "current": current.number if current is not None else None,
            "trials": [self._trial_view(trial, every_entry=False)] if trial is not None else [],
            "changed": changed,
            **self._lists_update(),
        }
        self.session.publish({"type": "audit.commands", "run": self.run.index, "commands": update})


# What a trial view masks: everything in it a person typed or a device said,
# the declared effects filled from typed values and a status query's answer
# among them. Masked before the sentence is written, so it masks that too.
_MASKED = ("params", "changes", "device_errors", "refusals", "effects", "query")
# What a trial view keeps about status values, each record naming the value
# it holds: a status value under a credential's name reads *** there.
_STATUS_RECORDS = ("changes", "effects", "query", "moved")
# What a trial keeps of what the command declares, each only when set.
_DECLARED = ("sets", "query_for", "restarts_device_for", "available_offline", "confirm")


def _sent_text(trial: CommandTrial, params: str) -> str:
    """The timeline's line for a command sent: by the person, or by the
    audit's own pass, to try it or to put another back."""
    by_audit = trial.extra.get("audit_pass") or {}
    if by_audit.get("role") == "put_back":
        return f"Sent {trial.label}{params} automatically, to put command {by_audit.get('of')} back."
    if by_audit:
        return f"Sent {trial.label}{params} automatically."
    return f"Sent {trial.label}{params}."


def _moves_a_file(entry: dict[str, Any]) -> bool:
    """Does the command take a file or hand one back?"""
    return bool(entry.get("takes_file") or entry.get("returns_file"))


def _status_queries(catalog: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """The status queries that run together (each one the command list says
    is sendable without asking), and the names of those left for their own
    Send."""
    queries = [c for c in catalog if c["query"]]
    return (
        [c for c in queries if c["sendable_without_asking"]],
        [c["name"] for c in queries if not c["sendable_without_asking"]],
    )


def _declared(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: entry.get(k) for k in _DECLARED if entry.get(k)}


def _since(previous: CommandTrial | None, now: float) -> dict[str, Any] | None:
    """The command sent before this one, and how long before."""
    if previous is None:
        return None
    return {
        "number": previous.number, "command": previous.command,
        "label": previous.label, "seconds": round(now - previous.sent_at, 3),
    }


async def _until_returned(trial: CommandTrial, task: asyncio.Task) -> None:
    """Wait until the driver's call has returned, not just been queued: a
    command refused at once is then already recorded, and the caller's copy
    of the state is not older than what was published."""
    returned = asyncio.ensure_future(trial.returned.wait())
    try:
        await asyncio.wait({task, returned}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        returned.cancel()


def _traffic_view(trial: CommandTrial, observer: Any, redactor: Any, *, every_entry: bool) -> dict[str, Any]:
    """A command's traffic as shown: how many messages went each way, all of
    them, and the entries the report kept (for the live view from its own
    message, ``LIVE_ENTRIES`` at most, with where the rest would go)."""
    traffic = frames_in(trial, observer)
    if every_entry:
        shown, gaps = traffic, []
    else:
        shown, gaps = live_traffic(traffic, own_send(trial, observer, traffic))
    view = {
        "sent": trial.sent_count(),
        "received": trial.received(),
        "entries": [serialize_entry(e, redactor) for e in shown] if redactor else [],
    }
    if gaps:
        # What only the report carries: how many, and where each run of
        # them would go among the entries shown.
        view["left_out"] = sum(g["count"] for g in gaps)
        view["gaps"] = gaps
    return view


def _sent(trial: CommandTrial) -> bool:
    """Did the command's own message go out (the window record's answer)?"""
    return trial.heard is not None and trial.heard.sent()


def _record_failure(trial: CommandTrial) -> BaseException | None:
    """What broke the window's own record, or None while it is whole."""
    return trial.heard.failure if trial.heard is not None else None


def _still_watching(trial: CommandTrial, sandbox: Any) -> bool:
    """Is the window open, its driver running and its record whole?"""
    if _record_failure(trial) is not None:
        return False
    return time.time() < (trial.ends_at or 0) and sandbox.started


def _refused_unsent(trial: CommandTrial) -> bool:
    """Did a refused command fail before a byte left for the device? Asked
    as the call returns, so only what was sent before it counts."""
    return not _sent(trial)


def _sent_nothing(trial: CommandTrial, attempt: Any) -> bool | None:
    """Did no byte leave for the device for the driver's call? None when the
    driver's traffic is not captured at all."""
    observer = attempt.sandbox.observer
    if not observer.frames():
        return None
    return not _sent(trial)


def live_traffic(traffic: list[Any], own: int) -> tuple[list[Any], list[dict[str, int]]]:
    """A command's traffic cut to ``LIVE_ENTRIES`` for the live view: from its
    own message (at ``own``) for ``LIVE_HEAD`` entries, then the newest. Each
    run left out is ``{"before", "count"}``, ``before`` the index among the
    entries shown that it would come before."""
    if len(traffic) <= LIVE_ENTRIES:
        return traffic, []
    own = max(0, min(own, len(traffic) - LIVE_ENTRIES))
    head_end = own + LIVE_HEAD
    tail_start = len(traffic) - (LIVE_ENTRIES - LIVE_HEAD)
    shown = traffic[own:head_end] + traffic[tail_start:]
    gaps = []
    if own > 0:
        gaps.append({"before": 0, "count": own})
    if tail_start > head_end:
        gaps.append({"before": LIVE_HEAD, "count": tail_start - head_end})
    return shown, gaps


def _duration(seconds: float) -> str:
    """"2 minutes", "40 seconds", "1 minute"."""
    if seconds >= 60 and seconds % 60 == 0:
        minutes = int(seconds // 60)
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    whole = round(seconds)
    return f"{whole} second{'' if whole == 1 else 's'}"


def commands_for(session: "AuditSession", run: "DriverRun", **timings: Any) -> CommandPass:
    """The run's command pass, made the first time it is needed (when the
    driver first connects, so the wizard has the command list before the
    first Send). ``timings`` (``window_seconds``, ``flush_seconds``) are for
    tests."""
    if run.commands is None:
        run.commands = CommandPass(session, run)
        run.extra["commands"] = run.commands.to_dict
    for name, value in timings.items():
        setattr(run.commands, name, value)
    return run.commands
