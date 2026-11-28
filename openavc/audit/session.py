"""One device audit at a time: its target, its lifetime, and how it ends.

An audit points OpenAVC at one device and records what that device does. The
session is the thing every part of it hangs off, and its rules are the ones
that keep an audit from leaving anything behind:

- **One per server.** A second start is refused in words. A Discovery scan and
  an audit never run together either, in both directions: both open the
  multicast listeners and both send probes, so each would read the other's
  traffic as the device's. The manager hands the discovery engine a
  ``scan_blocker`` that says why a scan cannot start, and asks the engine
  before it starts a session.
- **Pauses it owns.** Project devices that use the audited address are paused
  before any traffic goes to it (a device that allows one control connection
  would drop the project's, and the project's traffic would land in the
  audit). The pause has a backstop in the device manager (``PAUSE_TTL``) so a
  lost session cannot strand a device offline; the session keeps it alive by
  re-pausing on a timer, from the server, because the browser that asked may
  be closed. A device that was already paused when the audit started (by the
  Driver Builder's test panel, say) is not the audit's to resume.
- **Every way out is the same teardown.** Finish, Cancel, the idle timeout and
  server shutdown all run ``_teardown``: stop what the session started, then
  resume what it paused. A server crash leaves nothing to tear down in
  process, and the pause backstop brings paused devices back on its own.
- **Idle means nobody asked.** The session ends when no request has touched it
  for ``IDLE_TIMEOUT`` seconds. An open wizard sends nothing while it sits on a
  finished report, so walking away from one ends the session and resumes the
  project's devices.
- **A step that raises fails in its own words.** Every step's background work
  (connect and listen, a command, a setting, a power test, the network check)
  runs as a tracked task, and ``track_task`` is the one place its exception is
  caught: the step that started it is handed the exception and fails with it,
  on its own screen and in the timeline, so nothing is left waiting on work
  that has stopped. A step does not catch its own. ``guard_callback`` does the
  same for a handler the event bus or a state store calls, which would only
  log it; Connect and listen's handlers use it.

Everything else a session holds (the network check, the listeners, the report)
is attached by the modules that build it: ``track_task`` for work to cancel
(and its failure), ``on_teardown`` for things to stop. What the browser sees comes through
``subscribe``, one callback per WebSocket client that asked, never a
broadcast.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Protocol

from openavc.utils.log_redaction import get_secret_registry
from openavc.utils.secret_audience import Exit

log = logging.getLogger("audit.session")

# Thirty minutes without a request ends a session.
IDLE_TIMEOUT = 1800.0
# How often the idle watch looks. Short enough that a timeout lands within a
# minute of its due time, long enough to cost nothing.
_IDLE_CHECK_SECONDS = 30.0
# How often the session re-arms the pauses it owns. Well inside the device
# manager's backstop (600 s), so one missed tick does not resume a device.
KEEPALIVE_SECONDS = 120.0

# Session statuses. "active" until one of the others ends it.
ACTIVE = "active"
FINISHED = "finished"
CANCELLED = "cancelled"
EXPIRED = "expired"
SHUTDOWN = "shutdown"

ENDED_STATUSES = (FINISHED, CANCELLED, EXPIRED, SHUTDOWN)

BUSY_AUDIT = "An audit is already running. Finish it first."
BUSY_SCAN = (
    "A Discovery scan is running. Wait for it to finish, or stop it, "
    "then start the audit."
)
SCAN_BLOCKED = (
    "A device audit is running. Finish the audit before starting a "
    "Discovery scan."
)


class AuditError(Exception):
    """A refusal whose message is the sentence the person reads."""


class AuditBusy(AuditError):
    """Something already holds what the request needs (an audit, a scan)."""


class AuditNotFound(AuditError):
    """No active session has that id."""


class PauseControl(Protocol):
    """The device manager's pause surface, which is all a session touches."""

    async def pause_device(
        self, device_id: str, ttl: float | None = None, purpose: str = ...,
    ) -> None: ...
    async def resume_device(self, device_id: str) -> None: ...
    def is_paused(self, device_id: str) -> bool: ...


class ScanState(Protocol):
    """What a session asks of the discovery engine."""

    scan_blocker: Callable[[], str | None] | None

    def is_scanning(self) -> bool: ...


@dataclass
class AuditTarget:
    """The device under audit.

    ``address`` is what the person typed (an IP address or a host name) and
    ``ip`` what it resolved to; both are kept, because a report has to say
    which name was used and which address answered.
    """

    address: str
    ip: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"address": self.address, "ip": self.ip}


@dataclass
class AuditOptions:
    """The choices made on the first step.

    ``extended``: the slower check (ports 1 to 1024 on top of the standard
    list, and a bounded walk of every SNMP value). ``snmp_communities``: read
    communities to try after ``public``. Kept as typed, since a report records
    which one answered and redaction covers them.
    """

    extended: bool = False
    snmp_communities: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "extended": self.extended,
            "snmp_communities": len(self.snmp_communities),
        }


@dataclass
class PausedDevice:
    """A project device the session holds paused, and whether it owns the pause."""

    device_id: str
    name: str
    owned: bool

    def to_dict(self) -> dict[str, Any]:
        return {"device_id": self.device_id, "name": self.name, "owned": self.owned}


@dataclass
class TimelineEntry:
    """One thing that happened, in order. ``t`` is epoch seconds."""

    t: float
    kind: str
    text: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"t": self.t, "kind": self.kind, "text": self.text}
        if self.data:
            out["data"] = self.data
        return out


Subscriber = Callable[[dict[str, Any]], None]
# What a step does when its background work raised: fail with the exception.
StepFailure = Callable[[BaseException], None]


def error_sentence(exc: BaseException) -> str:
    """What the person reads when something an audit step did raised: a
    Send, a setting's write, or the step's own background work.

    The platform's own refusals (a parameter out of range, a command the
    driver does not have) are already sentences. A connection failure is put
    in the words a panel uses. Anything else is its own message, or its type
    when it has none.
    """
    from openavc.api.error_messages import friendly_error

    if isinstance(exc, (ConnectionError, TimeoutError)):
        return friendly_error(exc, device="The device")
    return str(exc).strip() or type(exc).__name__


# The most log lines one audit keeps for its report's log.txt.
LOG_LINES_KEPT = 5000


class SessionLog(logging.Handler):
    """OpenAVC's own log lines about one audit, for the report's ``log.txt``.

    Kept: every line from the audit's own loggers, and every line naming the
    audit's device (``[audit-<session>]``, the prefix the driver, the device
    manager and the transports put on theirs) or the address under audit (a
    transport's "connection lost to <ip>:<port>" carries no device id).
    INFO and up only: the DEBUG lines are the traffic, which the report
    already holds byte for byte. Each line passes the log redaction the log
    files use; the report redacts again before writing.
    """

    def __init__(self, device_id: str, addresses: list[str], keep: int = LOG_LINES_KEPT) -> None:
        super().__init__(level=logging.INFO)
        names = [device_id] + [a for a in addresses if a]
        # Whole names only: 192.168.1.1 must not match inside 192.168.1.10.
        self._pattern = re.compile("|".join(
            r"(?<![0-9A-Za-z.-])" + re.escape(name) + r"(?![0-9A-Za-z-]|\.[0-9A-Za-z])"
            for name in dict.fromkeys(names)
        ))
        self.keep = keep
        self.lines: list[str] = []
        self.dropped = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            ours = record.name.startswith(("openavc.audit", "audit."))
            if not ours and not self._pattern.search(message):
                return
            if len(self.lines) >= self.keep:
                self.dropped += 1
                return
            if record.exc_info:
                message += "\n" + logging.Formatter().formatException(record.exc_info)
            stamp = time.strftime("%H:%M:%S", time.localtime(record.created))
            line = (
                f"{stamp}.{int(record.msecs):03d} {record.levelname:<7} "
                f"[{record.name}] {message}"
            )
            self.lines.append(get_secret_registry().masked(Exit.REPORT, line))
        except Exception:
            self.handleError(record)

    def text(self) -> str:
        return "\n".join(self.lines) + ("\n" if self.lines else "")


class AuditSession:
    """One audit: what it is looking at, what it holds, and what happened."""

    def __init__(
        self,
        session_id: str,
        target: AuditTarget,
        options: AuditOptions,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.id = session_id
        self.target = target
        self.options = options
        self.started_at = time.time()
        self.ended_at: float | None = None
        self.status = ACTIVE
        # The steps the person has been through, in order, for the report.
        self.steps: list[str] = []
        self.paused: list[PausedDevice] = []
        # The project device whose page the audit was started from
        # (``audit/origin.py``): ``{"device_id", "name", "driver"}``, or None.
        self.origin: dict[str, str] | None = None
        # The problem report this audit follows (Run a Device Audit on its
        # Sent screen): ``{"report_id", "reference"}``, or None.
        self.follows_report: dict[str, str] | None = None
        self.timeline: list[TimelineEntry] = []
        # Set by the network check (``footprint.open_for_session``) and the
        # report builder.
        self.check: Any = None
        self.footprint: Any = None
        self.report_name: str | None = None
        # "About you" on the report step: name, company, email, notes, and
        # whether to leave the serial number out. All optional.
        self.tester: dict[str, Any] = {}
        # The driver test (``passes.py``): what the person says the device is,
        # whether they said no driver exists yet, and one run per driver.
        self.device_entered: dict[str, str] = {}
        self.no_driver = False
        self.runs: list[Any] = []
        self._clock = clock
        self._last_activity = clock()
        self._subscribers: dict[int, Subscriber] = {}
        self._next_subscriber = 0
        # Every message to the browser is numbered, and the state carries the
        # last number. A reply to a request can reach the browser after a
        # message sent later; the wizard keeps the newer of the two.
        self.seq = 0
        # True while the session ends (``AuditManager._teardown``). The tasks
        # it cancels publish their state as they stop, but the report is not
        # saved until they have, so the state goes out once, at the end.
        self.ending = False
        self._tasks: set[asyncio.Task] = set()
        self._teardown_hooks: list[Callable[[], Awaitable[None]]] = []
        self._state_providers: list[Callable[[], dict[str, Any]]] = []
        # OpenAVC's log lines about this audit, attached to the root logger
        # while the session lives (``AuditManager``).
        self.log = SessionLog(f"audit-{session_id}", [target.address, target.ip or ""])

    # -- activity -----------------------------------------------------------

    def touch(self) -> None:
        """A request arrived for this session; the idle clock restarts."""
        self._last_activity = self._clock()

    def idle_seconds(self) -> float:
        return self._clock() - self._last_activity

    @property
    def active(self) -> bool:
        return self.status == ACTIVE

    def enter_step(self, step: str) -> None:
        """Record that the person reached ``step`` (the first time only)."""
        if step not in self.steps:
            self.steps.append(step)

    # -- what the browser sees ----------------------------------------------

    def subscribe(self, callback: Subscriber) -> Callable[[], None]:
        """Deliver this session's messages to ``callback`` until unsubscribed.

        The callback must not block: it is called inline, and the WebSocket
        hub's per-client queue is what absorbs a slow client.
        """
        key = self._next_subscriber
        self._next_subscriber += 1
        self._subscribers[key] = callback
        self.touch()

        def unsubscribe() -> None:
            self._subscribers.pop(key, None)

        return unsubscribe

    def followers(self) -> int:
        """How many pages follow this session right now."""
        return len(self._subscribers)

    def publish(self, message: dict[str, Any]) -> None:
        """Send ``message`` to every subscriber, tagged with this session."""
        self.seq += 1
        message = {**message, "session_id": self.id, "seq": self.seq}
        for callback in list(self._subscribers.values()):
            try:
                callback(message)
            except Exception:  # a subscriber's failure is its own
                log.debug("Audit subscriber failed", exc_info=True)

    def add_timeline(self, kind: str, text: str, **data: Any) -> TimelineEntry:
        """Append one entry to the timeline and send it to subscribers."""
        entry = TimelineEntry(t=time.time(), kind=kind, text=text, data=data)
        self.timeline.append(entry)
        self.publish({"type": "audit.timeline", "entry": entry.to_dict()})
        return entry

    def publish_state(self) -> None:
        if self.ending:
            return
        self.publish({"type": "audit.state", "state": self.to_dict()})

    # -- things to stop -----------------------------------------------------

    def track_task(
        self, task: asyncio.Task, *, fails: StepFailure | None = None,
    ) -> asyncio.Task:
        """Cancel ``task`` at teardown if it is still running, and hand
        whatever it raises to ``fails``.

        ``fails`` is the step that started the task: it fails with the
        exception, in the words its own screen shows. This is the one place a
        raise in an audit's background work is caught; a step does not catch
        its own. Work no step owns passes none, and only the log hears of it.
        """
        self._tasks.add(task)
        task.add_done_callback(lambda done: self._task_done(done, fails))
        return task

    def guard_callback(self, callback: Callable[..., Any], *, fails: StepFailure) -> Callable[..., Any]:
        """``callback`` as the event bus or a state store calls it, with
        whatever it raises handed to ``fails`` as a tracked task's is: the bus
        and the store only log a raise, and a step whose handler stopped
        part-way would wait on it for ever."""
        if asyncio.iscoroutinefunction(callback):
            async def guarded_async(*args: Any) -> None:
                try:
                    await callback(*args)
                except Exception as exc:
                    self._step_raised(callback, exc, fails)

            return guarded_async

        def guarded(*args: Any) -> None:
            try:
                callback(*args)
            except Exception as exc:
                self._step_raised(callback, exc, fails)

        return guarded

    def _task_done(self, task: asyncio.Task, fails: StepFailure | None) -> None:
        self._tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            self._step_raised(task.get_coro(), exc, fails)

    def _step_raised(self, where: Any, exc: BaseException, fails: StepFailure | None) -> None:
        """Log what a step's work raised, then hand it to the step."""
        log.error(
            "Device audit %s: %s raised", self.id,
            getattr(where, "__qualname__", None) or repr(where),
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        if fails is None:
            return
        try:
            fails(exc)
        except Exception:
            log.exception("Device audit %s could not record a step's failure", self.id)

    def on_teardown(self, hook: Callable[[], Awaitable[None]]) -> None:
        """Await ``hook`` at teardown, after tracked tasks are cancelled."""
        self._teardown_hooks.append(hook)

    async def stop_everything(self, *, spare: asyncio.Task | None = None) -> None:
        """Cancel tracked tasks (all but ``spare``), then run teardown hooks."""
        tasks = [t for t in self._tasks if not t.done() and t is not spare]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for hook in reversed(self._teardown_hooks):
            try:
                await hook()
            except Exception:
                log.warning("Audit teardown step failed", exc_info=True)
        self._teardown_hooks.clear()

    # -- the record ---------------------------------------------------------

    def add_state_provider(self, provider: Callable[[], dict[str, Any]]) -> None:
        """Merge ``provider()`` into ``to_dict`` (the network check adds its own)."""
        self._state_providers.append(provider)

    def to_dict(self) -> dict[str, Any]:
        """The session's state, as the wizard needs it to (re)draw."""
        out = {
            "session_id": self.id,
            "status": self.status,
            "target": self.target.to_dict(),
            "options": self.options.to_dict(),
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "steps": list(self.steps),
            "paused": [p.to_dict() for p in self.paused],
            "origin": dict(self.origin) if self.origin else None,
            "report_name": self.report_name,
            "tester": {k: v for k, v in self.tester.items()},
            "seq": self.seq,
        }
        for provider in self._state_providers:
            try:
                out.update(provider())
            except Exception:
                log.debug("Audit state provider failed", exc_info=True)
        return out


def footprint_of(session: AuditSession) -> Any:
    """The finished footprint, or the one in progress, or None before the
    check has started (its listeners run from the session's start, but there
    is nothing to report until the check does)."""
    if session.footprint is not None:
        return session.footprint
    check = getattr(session, "check", None)
    if check is None or getattr(check, "status", "idle") == "idle":
        return None
    return check.footprint


class AuditManager:
    """Owns the one audit session a server may have."""

    def __init__(
        self,
        devices: PauseControl | None,
        discovery: ScanState | None = None,
        *,
        idle_timeout: float = IDLE_TIMEOUT,
        idle_check_seconds: float = _IDLE_CHECK_SECONDS,
        keepalive_seconds: float = KEEPALIVE_SECONDS,
        pause_ttl: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """``pause_ttl`` is the backstop each held pause gets (None: the
        device manager's own); the keepalive re-arms it well before it runs
        out."""
        self._devices = devices
        self._pause_ttl = pause_ttl
        self._discovery = discovery
        self._idle_timeout = idle_timeout
        self._idle_check = idle_check_seconds
        self._keepalive = keepalive_seconds
        self._clock = clock
        self._current: AuditSession | None = None
        # True while a session is starting (its pauses being taken): a
        # Discovery scan is refused then too.
        self._starting = False
        self._lock = asyncio.Lock()
        # Called with a session as it ends, after its pauses are released and
        # the end is in its timeline (so a report saved then is the whole story).
        self._end_hooks: list[Callable[[AuditSession], Awaitable[None]]] = []
        if discovery is not None:
            discovery.scan_blocker = self.scan_blocked_reason

    # -- queries ------------------------------------------------------------

    def current(self) -> AuditSession | None:
        """The active session, if there is one."""
        if self._current is not None and self._current.active:
            return self._current
        return None

    def latest(self) -> AuditSession | None:
        """The last session started, running or ended (None after a restart)."""
        return self._current

    def get(self, session_id: str) -> AuditSession:
        """The active session with this id, or AuditNotFound."""
        session = self.current()
        if session is None or session.id != session_id:
            raise AuditNotFound("That audit has ended. Start a new one.")
        return session

    def scan_blocked_reason(self) -> str | None:
        """Why a Discovery scan cannot start now, or None when it can."""
        return SCAN_BLOCKED if self._starting or self.current() is not None else None

    def add_end_hook(self, hook: Callable[[AuditSession], Awaitable[None]]) -> None:
        """Await ``hook(session)`` whenever a session ends, however it ends."""
        self._end_hooks.append(hook)

    # -- lifecycle ----------------------------------------------------------

    async def start(
        self,
        target: AuditTarget,
        options: AuditOptions | None = None,
        pause: list[tuple[str, str]] | None = None,
        origin: dict[str, str] | None = None,
    ) -> AuditSession:
        """Open a session on ``target``, pausing the ``(device_id, name)`` pairs.

        ``origin`` is the project device whose page started the audit, if any.

        Refused while another session is active or a Discovery scan runs. A
        pause that fails undoes the ones before it, so a refused start holds
        nothing.
        """
        async with self._lock:
            if self.current() is not None:
                raise AuditBusy(BUSY_AUDIT)
            if self._discovery is not None and self._discovery.is_scanning():
                raise AuditBusy(BUSY_SCAN)
            session = AuditSession(
                secrets.token_hex(6), target, options or AuditOptions(),
                clock=self._clock,
            )
            session.origin = dict(origin) if origin else None
            self._starting = True
            try:
                await self._pause_all(session, pause or [])
            except Exception:
                await self._resume_owned(session)
                raise
            finally:
                self._starting = False
            self._current = session
            logging.getLogger().addHandler(session.log)
            session.enter_step("target")
            started = f"Audit started on {target.address}"
            if session.origin:
                started += f", from {session.origin['name']}'s device page"
            session.add_timeline(
                "session.started", started + ".",
                address=target.address, ip=target.ip,
            )
            session.track_task(
                asyncio.create_task(self._watch(session)),
                fails=lambda exc: _watch_failed(session, exc),
            )
            log.info("Device audit %s started on %s", session.id, target.address)
            return session

    async def finish(self, session_id: str, status: str = FINISHED) -> AuditSession:
        """End the session: stop everything it started, resume what it paused."""
        session = self.get(session_id)
        await self._teardown(session, status)
        return session

    async def shutdown(self) -> None:
        """End the active session, if any, because the server is stopping. The
        devices it paused stay paused until the engine's stop disconnects
        them."""
        session = self.current()
        if session is not None:
            await self._teardown(session, SHUTDOWN)

    async def _teardown(self, session: AuditSession, status: str) -> None:
        if not session.active:
            return
        session.status = status
        session.ended_at = time.time()
        session.ending = True
        try:
            # The session's own watch task is among the tracked tasks;
            # teardown can run from inside it (the idle timeout), so it is not
            # cancelled from under itself.
            await session.stop_everything(spare=asyncio.current_task())
            # At a shutdown the engine's stop disconnects every device next: a
            # reconnect here would dial the real equipment and send it the
            # settings waiting for it on the way down. A pause is not kept, so
            # the next start connects the device as usual.
            if status != SHUTDOWN:
                await self._resume_owned(session)
            session.add_timeline("session.ended", self._end_text(status), status=status)
            log.info("Device audit %s ended (%s)", session.id, status)
            for hook in self._end_hooks:
                try:
                    await hook(session)
                except Exception:
                    log.warning("Audit end hook failed", exc_info=True)
            logging.getLogger().removeHandler(session.log)
        finally:
            session.ending = False
        session.publish_state()

    def _end_text(self, status: str) -> str:
        if status == EXPIRED:
            minutes = max(1, round(self._idle_timeout / 60))
            return f"Audit ended after {minutes} minutes without activity."
        return _END_TEXT.get(status, "Audit ended.")

    # -- pauses -------------------------------------------------------------

    async def _pause_all(
        self, session: AuditSession, pause: list[tuple[str, str]],
    ) -> None:
        if not pause:
            return
        if self._devices is None:
            raise AuditError("Project devices cannot be paused right now.")
        from openavc.core.device_manager import PAUSED_FOR_AUDIT, DeviceNotFoundError

        for device_id, name in pause:
            if any(p.device_id == device_id for p in session.paused):
                continue
            owned = not self._devices.is_paused(device_id)
            try:
                await self._devices.pause_device(
                    device_id, ttl=self._pause_ttl, purpose=PAUSED_FOR_AUDIT,
                )
            except DeviceNotFoundError:
                # In the project but not running (its driver is not installed,
                # or it is disabled): it holds no connection to the device.
                session.add_timeline(
                    "device.not_running",
                    f"{name} is not running, so the audit had nothing to pause.",
                    device_id=device_id,
                )
                continue
            session.paused.append(PausedDevice(device_id, name, owned))
            session.add_timeline(
                "device.paused", f"Paused {name} for the audit.", device_id=device_id,
            )

    async def _rearm_pauses(self, session: AuditSession) -> None:
        """Reset each held pause's backstop. A removed device is let go, and
        so is one the person resumed by hand (the network check and Connect
        then refuse while it runs: ``sandbox.refuse_while_shared``)."""
        if self._devices is None:
            return
        from openavc.core.device_manager import PAUSED_FOR_AUDIT

        for held in list(session.paused):
            if not self._devices.is_paused(held.device_id):
                session.paused.remove(held)
                session.add_timeline(
                    "device.resumed",
                    f"{held.name} was resumed by hand, so the audit no longer pauses it.",
                    device_id=held.device_id,
                )
                continue
            try:
                await self._devices.pause_device(
                    held.device_id, ttl=self._pause_ttl, purpose=PAUSED_FOR_AUDIT,
                )
            except Exception as exc:
                log.info(
                    "Audit %s let go of %s: %s", session.id, held.device_id, exc,
                )
                session.paused.remove(held)
                session.add_timeline(
                    "device.released",
                    f"{held.name} was removed from the project, so the audit no longer "
                    "pauses it.",
                    device_id=held.device_id,
                )

    async def _resume_owned(self, session: AuditSession) -> None:
        if self._devices is None:
            return
        for held in session.paused:
            if not held.owned:
                continue
            try:
                await self._devices.resume_device(held.device_id)
            except Exception as exc:
                log.info("Audit %s could not resume %s: %s", session.id, held.device_id, exc)
                continue
            session.add_timeline(
                "device.resumed", f"Reconnected {held.name}.", device_id=held.device_id,
            )

    # -- the watch ----------------------------------------------------------

    async def _watch(self, session: AuditSession) -> None:
        """Keep the pauses alive and end the session when it goes idle."""
        tick = max(0.01, min(self._idle_check, self._keepalive))
        loop = asyncio.get_running_loop()
        next_rearm = loop.time() + self._keepalive
        while session.active:
            await asyncio.sleep(tick)
            if not session.active:
                return
            if session.idle_seconds() >= self._idle_timeout:
                log.info("Device audit %s idle; ending it", session.id)
                await self._teardown(session, EXPIRED)
                return
            if loop.time() >= next_rearm:
                next_rearm = loop.time() + self._keepalive
                await self._rearm_pauses(session)


def _watch_failed(session: AuditSession, exc: BaseException) -> None:
    """The session's own watch raised: the project devices the audit paused
    are no longer kept paused, and leaving the audit open will not end it."""
    session.add_timeline(
        "session.watch_failed",
        "The audit can no longer keep the project devices it paused from "
        f"reconnecting, or end itself when left open: {error_sentence(exc).rstrip('.')}. "
        "Finish the audit.",
    )


_END_TEXT = {
    FINISHED: "Audit finished.",
    CANCELLED: "Audit cancelled.",
    SHUTDOWN: "Audit ended because OpenAVC stopped.",
}
