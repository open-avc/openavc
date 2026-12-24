"""Connect and listen: what adding the device to a space does, watched closely.

The pass brings the chosen driver up through the sandbox (``audit/sandbox.py``)
exactly as a project device is brought up: connect, sign in, the start-up
steps, then status polling at the driver's own cadence. It sends none of the
driver's commands. What it records:

- **A timeline**: starting, the first byte sent, the first reply, connected
  (each timed from the start), every declared status value's first value,
  each offline reason the manager classifies, every drop and reconnect, and
  the first contract fault of each kind. A value counts as **reported** only
  when the device said it: written at or after the device's first reply
  (:meth:`ListenPass.from_device`). One the driver wrote before that (a value
  from its config, its own bookkeeping) is **set by the driver**. Drops and
  reconnects after the listening window are counted apart from the window's.
- **A listening window** of at least ``MIN_SECONDS`` and ``MIN_CYCLES`` poll
  cycles from the moment the device connected; the person can extend it, up
  to ``MAX_SECONDS`` from the start. The cycles are the driver's poll loop's,
  asked of the running driver once the loop starts (it starts after the
  start-up steps, so the window does not close while they run), never read
  from its config. A device that does not connect is watched for the minimum
  window, because the manager keeps retrying as it would for a device in a
  space.
- **The status table**: every state variable the driver declares with its
  value or "not reported", the rules that would have set it, any type
  problem; the children the driver registered and their values; each device
  setting's read-back value.
- **The front-panel check**: the person changes something on the device and
  says whether OpenAVC showed it; the state changes seen are kept beside the
  answer.

Everything the driver moved is in the run's observer for the report
(:meth:`ListenPass.report_record`). The wizard gets it live: ``audit.traffic``
batches and ``audit.listen`` updates, each throttled, to the subscribing
client only. The same update keeps the Commands step current: the device
settings and the command pickers read the device's state too, and a device
reports most of it after the driver has connected, so each is re-sent
whenever what the device reported has moved it.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from openavc.audit.observe import (
    REPLY_WINDOW_SECONDS,
    ContractEvent,
    beyond_setup,
    contract_labels,
    contract_sentence,
    is_platform_key,
    recorded,
    replies_to_nobody,
)
from openavc.audit.driver_reading import model_for
from openavc.audit.sandbox import DriverSandbox, audit_device_id
from openavc.audit.session import AuditError, error_sentence
from openavc.core.connection_fault import is_permanent_fault
from openavc.core.device_traffic import RX, TX, TrafficEntry, serialize_entry
from openavc.core.setting_readback import readback_state_key
from openavc.utils.boolean_words import value_text
from openavc.audit.setting_reading import (
    secret_status_values, shown_child_values, shown_status_records, shown_status_value,
)
from openavc.drivers.pattern_fill import named_address
from openavc.drivers.push_open import OpenPush
from openavc.drivers.secret_params import reported_secret_values
from openavc.utils.log_redaction import REDACTED
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.audit.passes import DriverRun
    from openavc.audit.session import AuditSession

log = get_logger(__name__)

MIN_SECONDS = 45.0
MIN_CYCLES = 3
MAX_SECONDS = 300.0
EXTEND_SECONDS = 60.0
# How often the wizard hears about progress while listening.
FLUSH_SECONDS = 0.5
# Traffic entries sent to the wizard per update (the report keeps them all).
LIVE_BATCH = 200
# State changes kept: the report keeps the first as many, and the
# front-panel check reads the newest as many, however many came between.
CHANGES_KEPT = 2000

CONNECTING = "connecting"
LISTENING = "listening"
NOT_CONNECTED = "not_connected"
DONE = "done"
FAILED = "failed"
STOPPED = "stopped"
# Keep listening reopens a window that ended: listened to the end, or ended
# before the driver connected.
_REOPENS = {DONE: LISTENING, FAILED: NOT_CONNECTED}

NO_CONNECTION_SET = "Enter the connection settings first."
# Keep listening on an attempt whose pass has ended (it failed, or the run
# stopped): nothing would end the window.
ATTEMPT_ENDED = "This connection has ended. Connect again to listen."

# The front-panel check's answers, as the timeline says them.
FRONT_PANEL_TEXT = {
    "showed": "The person changed something on the device, and OpenAVC showed it.",
    "did_not": "The person changed something on the device, and OpenAVC did not show it.",
    "could_not_try": "The person could not change anything on the device to try it.",
}


def next_step(code: str) -> str:
    """What to try after an offline reason, in the audit's terms."""
    if is_permanent_fault(code):
        return "Change the setting on the Connection step, then connect again."
    return (
        "OpenAVC keeps trying to connect, as it would for a device in a space. "
        "The report records every attempt."
    )


def response_sources(driver: Any) -> dict[str, list[str]]:
    """For a YAML driver, the response rules that set each status value."""
    out: dict[str, list[str]] = {}

    def add(state: Any, text: str) -> None:
        if isinstance(state, str) and state:
            out.setdefault(state, [])
            if text not in out[state]:
                out[state].append(text)

    for rule in getattr(driver, "_compiled_responses", None) or []:
        pattern, mappings = rule[0], rule[1]
        for mapping in mappings or []:
            add(mapping.get("state"), f"a reply matching /{pattern.pattern}/")
    for rule in getattr(driver, "_osc_responses", None) or []:
        address, mappings = named_address(rule[0]), rule[1]
        for mapping in mappings or []:
            add(mapping.get("state"), f"an OSC message {address}")
    for rule in getattr(driver, "_json_responses", None) or []:
        for mapping in rule[0] or []:
            add(mapping.get("state"), f"the JSON key {mapping.get('key')}")
    return out


# A transport id as a sentence names it.
TRANSPORT_NAMES = {
    "tcp": "TCP", "udp": "UDP", "http": "HTTP", "osc": "OSC", "ssh": "SSH", "mqtt": "MQTT",
    "snmp": "SNMP", "websocket": "WebSocket", "serial": "serial",
}


def push_heard(sandbox: Any, channel: OpenPush) -> bool:
    """Whether the device sent anything on a push channel the driver opened,
    in this attempt, kept for the report or not."""
    return sandbox.observer.heard_on(channel.channel, RX)


def quiet_push(sandbox: Any) -> list[OpenPush]:
    """The push channels the driver opened and the device sent nothing on."""
    return [c for c in sandbox.push_channels() if not push_heard(sandbox, c)]


def unreachable_push_hosts(urls: list[str]) -> list[str]:
    """The callback addresses in ``urls`` nothing on this computer listens on.

    Settings > Network > Accept connections from can leave out the address a
    device reaches OpenAVC on; ``listen_sockets.push_listeners`` then listens
    there for device updates alone, and this is empty unless that failed."""
    from urllib.parse import urlsplit

    from openavc.listen_sockets import push_listeners

    hosts: list[str] = []
    for url in urls:
        host = urlsplit(url).hostname or ""
        if host and host not in hosts and not push_listeners.serves(host):
            hosts.append(host)
    return hosts


def push_unheard_text(name: str, quiet: list[OpenPush], *, listening: bool = False) -> str:
    """What to say when a driver opened a channel for the device's own events
    and none came (``quiet``, never empty): where it listens, and what to
    check. The report says it of the whole audit; the listen step says it
    while still listening, when none can come or the person has changed
    something on the device."""
    first = quiet[0]
    more = sum(1 for c in quiet if c.channel == first.channel) - 1
    where = f"{first.where} and {more} more" if more else first.where
    if listening:
        text = (
            f"{name} {first.asked} {where}, and none has arrived, "
            "so the driver sees only what it asks for itself."
        )
    else:
        text = (
            f"{name} {first.asked} {where}, and none arrived while "
            "the audit ran, so the driver saw only what it asked for itself."
        )
    unreachable = unreachable_push_hosts([c.url for c in quiet if c.url])
    if unreachable:
        return text + (
            f" OpenAVC is not listening on {unreachable[0]}, so the device cannot "
            "deliver them. Check that no other program uses that port, restart "
            "OpenAVC, and run the audit again."
        )
    return f"{text} {first.check}"


def transport_name(transport: str) -> str:
    return TRANSPORT_NAMES.get(transport, transport.upper())


def setting_rows(info: Mapping[str, Any], state: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The status table's device settings, each read through the status value
    it reads back through (``readback_state_key``), as the device page reads
    it: a setting with none (None, which names no status value) is never
    read back."""
    declared = info.get("state_variables") or {}
    rows = []
    for key, spec in (info.get("device_settings") or {}).items():
        spec = spec if isinstance(spec, dict) else {}
        state_key = readback_state_key(key, spec, declared)
        value = state.get(state_key)
        rows.append({
            "key": key,
            "label": spec.get("label") or key,
            "state_key": state_key,
            "value": recorded(value),
            "populated": value is not None,
        })
    return rows


class ListenPass:
    """One connect-and-listen for one driver run."""

    def __init__(
        self,
        session: "AuditSession",
        run: "DriverRun",
        *,
        min_seconds: float = MIN_SECONDS,
        min_cycles: int = MIN_CYCLES,
        max_seconds: float = MAX_SECONDS,
        flush_seconds: float = FLUSH_SECONDS,
    ) -> None:
        self.session = session
        self.run = run
        self.min_seconds = min_seconds
        self.min_cycles = min_cycles
        self.max_seconds = max_seconds
        self._flush = flush_seconds
        self.status = CONNECTING
        self.error = ""
        self.started_at = time.time()
        self.connected_at: float | None = None
        self.first_tx_at: float | None = None
        self.first_rx_at: float | None = None
        # The sandbox's write number when the first reply that can report a
        # value arrived (not the connect check's answer): a write numbered
        # after it came after the reply, where two timestamps from a clock
        # that ticks every 15.6 ms can be equal.
        self.first_rx_seq: int | None = None
        self.ends_at: float | None = None
        self.finished_at: float | None = None
        # How often the driver polls, and, when the poll loop's silence check
        # watches it, how many polls in a row with no reply take the device
        # offline: both asked of the running driver once its poll loop runs
        # (_ask_poll_loop), and kept.
        self.poll_interval = 0.0
        self.liveness_every = 0.0
        self.silence_polls = 0
        self.failed_polls = 0
        # Drops and reconnects while listening, and after the window closed
        # (in a command's window or a power test, which each say their own).
        self.reconnects = 0
        self.drops = 0
        self.later_reconnects = 0
        self.later_drops = 0
        self.offline: dict[str, str] | None = None
        self.first_reported: dict[str, float] = {}
        self.changes: list[dict[str, Any]] = []
        self._latest_changes: deque[dict[str, Any]] = deque(maxlen=CHANGES_KEPT)
        self.front_panel: dict[str, Any] | None = None
        self.sources: dict[str, list[str]] = {}
        self._events_seen: set[str] = set()
        self._pending: list[TrafficEntry] = []
        self._dirty = True
        # Set while the audit itself takes the driver down: its disconnect
        # is not a drop, and its state being removed is not a change.
        self._stopping = False
        # The status table as it stood when the driver stopped (its state
        # goes with it), for the report and the wizard afterwards.
        self._final_table: dict[str, Any] | None = None
        self.task: asyncio.Task | None = None
        # True while the driver's own connect runs (its start-up steps): its
        # poll loop starts after them, so the window waits (_window_over).
        self._dialing = False
        # The traffic recorder and the driver's contract observer log a raise
        # and go on, so the observer is given guarded handlers too.
        guard = session.guard_callback
        self.sandbox = DriverSandbox(
            audit_device_id(session.id), run.choice.driver_id, dict(run.config or {}),
            name=run.choice.identity.get("name") or run.choice.driver_id,
            on_entry=guard(self._on_entry, fails=self.failed),
            on_event=guard(self._on_event, fails=self.failed),
        )
        self.sandbox.observer.add_secrets(run.secrets)

    # -- the pass -------------------------------------------------------------

    async def execute(self) -> None:
        """The pass, run as the session's tracked task: whatever it raises
        reaches :meth:`failed`."""
        sb = self.sandbox
        device_id = sb.device_id
        sb.prepare()
        await sb.start()
        self.sources = response_sources(sb.driver)
        # The driver's liveness check, if it has one: how often it asks the
        # device whether it is still there, apart from the polls.
        probe = sb.driver.probe_timing() if sb.driver is not None else None
        if probe is not None:
            self.liveness_every = probe.every
        guard = self.session.guard_callback
        sb.events.on(f"device.connected.{device_id}", guard(self._on_connected, fails=self.failed))
        sb.events.on(
            f"device.disconnected.{device_id}", guard(self._on_disconnected, fails=self.failed),
        )
        sb.state.subscribe(f"device.{device_id}.*", guard(self._on_state, fails=self.failed))
        where = sb.resolved["config"].get("host") or sb.resolved["config"].get("port") or ""
        port = sb.resolved["config"].get("port") if sb.resolved["config"].get("host") else ""
        self._timeline(
            "listen.connecting",
            f"Connecting to {where}{':' + str(port) if port else ''} with "
            f"{self.run.choice.identity.get('name')}"
            f"{' over ' + transport_name(sb.transport) if sb.transport else ''}.",
        )
        self.run.started_at = self.started_at
        # Sent as the whole state: the listen's own updates do not carry the
        # run, and once it has started a different driver needs Test another
        # driver rather than a new choice.
        self.session.publish_state()
        # Watched from the start: a driver is connected (and listening) the
        # moment it connects, while its connect() may still be running its
        # start-up steps, and the wizard hears that then.
        watch = asyncio.create_task(self._watch())
        try:
            self._dialing = True
            try:
                await sb.connect()
            finally:
                self._dialing = False
            self._ask_poll_loop()
            if self.connected_at is None:
                self.status = NOT_CONNECTED
                self.ends_at = self.started_at + self.min_seconds
                self._note_offline()
            self._dirty = True
            await watch
        finally:
            if not watch.done():
                watch.cancel()
                await asyncio.gather(watch, return_exceptions=True)
            self._flush_now()

    async def _watch(self) -> None:
        """Hold the listening window, then keep the wizard's view current
        while the driver stays connected (the next step uses it)."""
        while self.sandbox.started:
            self._ask_poll_loop()
            now = time.time()
            if self._window_over(now):
                self._end_window()
            self._flush_now()
            await asyncio.sleep(self._flush)

    def _end_window(self) -> None:
        self.finished_at = time.time()
        declared = self._declared()
        reported, by_driver = self._reported_count()
        if self.status == LISTENING:
            self.status = DONE
            listened = self.finished_at - (self.connected_at or self.started_at)
            self._timeline(
                "listen.done",
                f"Listened for {round(listened)} seconds: {reported} of "
                f"{len(declared)} status values reported"
                + (f", {by_driver} more set by the driver itself" if by_driver else "") + ".",
                reported=reported, declared=len(declared),
            )
        else:
            self.status = FAILED
            self._timeline(
                "listen.failed",
                "The driver did not connect while the audit was listening.",
            )
        hints = replies_to_nobody(self.sandbox.observer.frames())
        if hints:
            self._timeline(
                "listen.unprompted",
                f"{len(hints)} {'reply' if len(hints) == 1 else 'replies'} arrived with no "
                "request in the 2 seconds before (the device may announce changes on "
                "its own).",
                count=len(hints),
            )
        self._dirty = True

    def _window_end(self) -> float:
        base = self.connected_at or self.started_at
        span = max(self.min_seconds, self.min_cycles * self.poll_interval)
        return min(base + span, self.started_at + self.max_seconds)

    def _window_over(self, now: float) -> bool:
        """Whether the listening window has ended: its end has passed, and the
        driver's connect has returned, since the poll loop whose polls size
        the window starts only after the start-up steps; never past
        ``max_seconds`` from the start."""
        if self.status not in (LISTENING, NOT_CONNECTED) or not self.ends_at:
            return False
        if now >= self.started_at + self.max_seconds:
            return True
        return now >= self.ends_at and not self._dialing

    def _ask_poll_loop(self) -> None:
        """Ask the running driver how often it polls and how many polls in a
        row with no reply, or failing unanswered, take the device offline
        (PollLoop's running_poll_interval and drop_notice), once its poll
        loop runs.

        The loop starts after the device is reported connected, and a driver
        that fails its first connect starts it on a reconnect, so this is
        asked on every tick until it answers. A figure once heard is kept:
        a drop stops the loop, and the report and the later steps still say
        how the driver polled. The listening window grows to hold
        ``min_cycles`` of its polls, and never shrinks ("Keep listening"
        stays)."""
        driver = self.sandbox.driver
        if driver is None:
            return
        every = driver.running_poll_interval()
        if every <= 0 or every == self.poll_interval:
            return
        self.poll_interval = every
        notice = driver.drop_notice(every)
        self.silence_polls = notice.silence_polls
        self.failed_polls = notice.failed_polls
        if self.status == LISTENING and self.ends_at is not None:
            self.ends_at = max(self.ends_at, self._window_end())
        self._dirty = True

    def extend(self, seconds: float = EXTEND_SECONDS) -> None:
        """Keep listening longer, never past ``max_seconds`` from the start."""
        now = time.time()
        cap = self._extend_cap(now)
        self.ends_at = min(max(self.ends_at or now, now) + seconds, cap)
        if self.status in _REOPENS:
            self.status = _REOPENS[self.status]
            self.finished_at = None
        self._timeline(
            "listen.extended",
            f"Listening until {time.strftime('%H:%M:%S', time.localtime(self.ends_at))}.",
        )
        self._dirty = True

    def _extend_cap(self, now: float) -> float:
        """When the window may be held to, or the refusal: an attempt that
        has ended has nothing to listen with, and five minutes is the most."""
        if self.task is None or self.task.done():
            raise AuditError(ATTEMPT_ENDED)
        cap = self.started_at + self.max_seconds
        if now >= cap:
            raise AuditError(
                f"The audit listens for {round(self.max_seconds / 60)} minutes at most."
            )
        return cap

    def end_window_now(self, why: str) -> None:
        """End the listening window early, because the audit is about to send
        something the window promised not to (a command). ``why`` starts the
        timeline's sentence."""
        if self.status not in (LISTENING, NOT_CONNECTED):
            return
        self._timeline("listen.ended_early", f"{why}, so listening ended early.")
        self._end_window()

    def answer_front_panel(self, answer: str, note: str = "") -> None:
        """The person changed something on the device: did OpenAVC show it?"""
        since = self.connected_at or self.started_at
        declared = set(self._declared())
        seen = [c for c in self._latest_changes if c["t"] >= since and c["key"] in declared]
        self.front_panel = {"answer": answer, "note": note, "at": time.time(), "changes": seen}
        self._timeline(
            "listen.front_panel",
            FRONT_PANEL_TEXT.get(answer, FRONT_PANEL_TEXT["did_not"]),
            answer=answer,
        )
        self._dirty = True

    async def stop(self) -> None:
        """End this attempt: its connection closes, what it recorded stays."""
        task = self.task
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if self.sandbox.started:
            self._final_table = self.status_table()
            self._stopping = True
            await self.sandbox.stop()
        if self.status in (CONNECTING, LISTENING, NOT_CONNECTED):
            self.status = STOPPED
            self.finished_at = time.time()
        self._dirty = True
        self._flush_now()

    def failed(self, exc: BaseException) -> None:
        """The pass, or one of its handlers, raised: it fails with what it
        raised, and the attempt ends as Connect again ends it (a test or a
        command stops and every setting the audit changed goes back while the
        connection is up, then the driver stops), since nothing watches it any
        more. Called by the session with the exception; a later raise, while
        it stops, is only logged."""
        if self.status == FAILED and self.error:
            return
        self._fail(self._failure_sentence(exc))
        if self.sandbox.started:
            ending = self.run.end_attempt() if self.run.listen is self else self.stop()
            self.session.track_task(asyncio.create_task(ending))

    def _failure_sentence(self, exc: BaseException) -> str:
        """A refusal before the driver started as it is; anything else by
        whether the driver had started."""
        if isinstance(exc, AuditError):
            return str(exc)
        if not self.sandbox.started:
            return f"The driver could not start: {error_sentence(exc)}"
        return (
            f"The audit stopped listening: {error_sentence(exc).rstrip('.')}. "
            "Change the connection settings or connect again."
        )

    def _fail(self, message: str) -> None:
        self.status = FAILED
        self.error = message
        # A window that had already ended keeps when it did.
        self.finished_at = self.finished_at or time.time()
        self._timeline("listen.failed", message)
        self._flush_now()

    # -- what arrives -----------------------------------------------------------

    def _on_entry(self, entry: TrafficEntry) -> None:
        if not entry.chunk:
            if entry.direction == TX and self.first_tx_at is None:
                self.first_tx_at = entry.t
                self._timeline(
                    "listen.first_tx",
                    f"Sent the first bytes, {self._since(entry.t)} after starting.",
                )
            if entry.reports and self.first_rx_seq is None:
                # Recorded inline, before the driver is handed the reply, so
                # every write the reply causes is numbered after this.
                self.first_rx_seq = self.sandbox.state.seq
            if entry.answers and self.first_rx_at is None:
                self.first_rx_at = entry.t
                self._timeline(
                    "listen.first_rx",
                    f"The device answered, {self._since(entry.t)} after starting.",
                )
        self._pending.append(entry)

    def _on_event(self, event: ContractEvent) -> None:
        if event.kind not in self._events_seen:
            self._events_seen.add(event.kind)
            self._timeline(
                f"contract.{event.kind}",
                contract_sentence(event.kind, event.detail, limit=120),
            )
        self._dirty = True

    async def _on_connected(self, _event: str, _payload: Any = None) -> None:
        now = time.time()
        if self.connected_at is None:
            self.connected_at = now
            self.status = LISTENING
            self.offline = None
            # A held reconnect is announced once its poll loop runs.
            self._ask_poll_loop()
            self.ends_at = self._window_end()
            self._timeline("listen.connected", f"Connected, {self._since(now)} after starting.")
        else:
            if self._listening():
                self.reconnects += 1
            else:
                self.later_reconnects += 1
            if self.status == NOT_CONNECTED:
                self.status = LISTENING
            self._timeline("listen.reconnected", "Reconnected.")
        self._dirty = True

    async def _on_disconnected(self, _event: str, _payload: Any = None) -> None:
        if self.connected_at is not None and not self._stopping:
            if self._listening():
                self.drops += 1
            else:
                self.later_drops += 1
            self._timeline("listen.dropped", "The connection dropped.")
        self._dirty = True

    def _listening(self) -> bool:
        """The listening window is still open."""
        return self.status in (CONNECTING, LISTENING, NOT_CONNECTED)

    def _on_state(self, key: str, old: Any, new: Any, _source: str = "") -> None:
        if self._stopping:
            return
        prefix = f"device.{self.sandbox.device_id}."
        prop = key[len(prefix):] if key.startswith(prefix) else key
        now = time.time()
        change = {"t": now, "key": prop, "old": recorded(old), "new": recorded(new)}
        if len(self.changes) < CHANGES_KEPT:
            self.changes.append(change)
        self._latest_changes.append(change)
        if (
            old is not None and new is not None and not is_platform_key(prop)
            and self.run.listen is self and not self.run.watching()
        ):
            self.run.note_unwatched(prop, now)
        if prop == "offline_reason" and new:
            self._note_offline()
        secret = self._learn_secret(prop, new)
        if (
            new is not None and "." not in prop and not is_platform_key(prop)
            and prop not in self.first_reported
        ):
            self.first_reported[prop] = now
            if prop in self._declared():
                self._note_reported(prop, self._reported_text(prop, new, secret), now)
        self._dirty = True

    @staticmethod
    def _reported_text(prop: str, new: Any, secret: bool) -> str:
        """A first report's value as the timeline says it: ``***`` for a
        secret setting's value or text under a credential's name
        (``setting_reading.shown_status_value``)."""
        if secret or shown_status_value(frozenset(), prop, new) == REDACTED:
            return REDACTED
        return value_text(new)[:80]

    def _learn_secret(self, prop: str, new: Any) -> bool:
        """Whether ``prop`` holds a setting the driver marks secret; if so,
        its value is masked from now on, in the live traffic as in the
        report."""
        if prop not in self._secret_state_keys():
            return False
        self.sandbox.observer.add_secrets(reported_secret_values(
            self._driver_info().get("device_settings"), [(prop, new)], floor=1,
        ))
        return True

    def _note_reported(self, prop: str, shown: str, now: float) -> None:
        """The timeline's line for a declared value's first report."""
        shown = shown or "an empty value"
        if self.first_rx_seq is not None:
            text = f"{self._label(prop)} reported: {shown}"
        elif self.first_tx_at is not None:
            text = f"{self._label(prop)} set by the driver before the device reported anything: {shown}"
        else:
            text = f"{self._label(prop)}: {shown}"
        self._timeline(
            "listen.reported", f"{text}, {self._since(now)} after starting.", state=prop,
        )

    def _note_offline(self) -> None:
        state = self.sandbox.device_state()
        code = str(state.get("offline_reason") or "")
        if not code:
            return
        detail = str(state.get("offline_detail") or "")
        offline = {"code": code, "detail": detail, "next_step": next_step(code)}
        if offline != self.offline:
            self.offline = offline
            self._timeline(
                "listen.offline", f"Not connected: {detail or code}", code=code,
            )

    # -- publishing ---------------------------------------------------------------

    def _timeline(self, kind: str, text: str, **data: Any) -> None:
        self.session.add_timeline(kind, text, run=self.run.index, **data)

    def _since(self, t: float) -> str:
        return f"{max(0.0, t - self.started_at):.1f} s"

    def _flush_now(self) -> None:
        if self._pending:
            batch, self._pending = self._pending, []
            redactor = self.sandbox.observer.redactor()
            shown = batch[-LIVE_BATCH:]
            self.session.publish({
                "type": "audit.traffic",
                "run": self.run.index,
                "entries": [serialize_entry(e, redactor) for e in shown],
                "skipped": len(batch) - len(shown),
            })
        if self._dirty:
            self._dirty = False
            self.session.publish({
                "type": "audit.listen", "run": self.run.index, "listen": self.to_dict(),
            })
            if self.run.listen is self:
                for step in (self.run.commands, self.run.settings):
                    if step is not None:
                        step.refresh()

    # -- reading ------------------------------------------------------------------

    def _driver_info(self) -> Mapping[str, Any]:
        """The driver this attempt's connection runs, else the installed one."""
        return model_for(self.run, self).info

    def _declared(self) -> list[str]:
        return list((self._driver_info().get("state_variables") or {}).keys())

    def _secret_state_keys(self) -> frozenset[str]:
        """The status values that hold a setting the driver marks secret."""
        return secret_status_values(self._driver_info())

    def push_status(self) -> dict[str, Any]:
        """The channels the driver opened for the device's own events, whether
        any came on each, and what the step says when none has
        (:meth:`_say_push_quiet`)."""
        quiet = quiet_push(self.sandbox)
        listening = self.status in (CONNECTING, LISTENING, NOT_CONNECTED)
        text = ""
        if quiet and self._say_push_quiet(quiet, listening):
            name = self.run.choice.identity.get("name") or self.run.choice.driver_id
            text = push_unheard_text(name, quiet, listening=listening)
        return {"channels": self._push_records(), "text": text}

    def _push_records(self) -> list[dict[str, Any]]:
        """Each push channel the driver opened, and whether any event came on it."""
        return [
            {"channel": c.channel, "where": c.where, "heard": push_heard(self.sandbox, c)}
            for c in self.sandbox.push_channels()
        ]

    def _say_push_quiet(self, quiet: list[OpenPush], listening: bool) -> bool:
        """Whether the step says yet that no event came: at once when nothing
        listens on the address the device calls (none can come); for a device
        that sends only when something changes, once the person has changed
        something on it; otherwise when the window has ended, as the report
        does."""
        if unreachable_push_hosts([c.url for c in quiet if c.url]):
            return True
        if quiet[0].on_change:
            return (self.front_panel or {}).get("answer") in ("showed", "did_not")
        return not listening

    def from_device(self, prop: str) -> bool:
        """The device reported ``prop``: its latest value was written after the
        device's first reply (the connect check's answer reports nothing, so
        it is not one). A value the driver wrote before any reply (its own
        bookkeeping, a value from its config) is the driver's, not the
        device's. With no traffic captured at all (a driver that keeps its
        own connection) there is no reply to time it by, so a value counts."""
        if prop not in self.first_reported:
            return False
        if not self.sandbox.observer.frames():
            return True
        if self.first_rx_seq is None:
            return False
        written = self.sandbox.state.written_seq.get(f"device.{self.sandbox.device_id}.{prop}")
        return written is not None and written > self.first_rx_seq

    def _reported_count(self) -> tuple[int, int]:
        """(reported by the device, set by the driver) among the declared values."""
        declared = [v for v in self._declared() if v in self.first_reported]
        device = sum(1 for v in declared if self.from_device(v))
        return device, len(declared) - device

    def _label(self, prop: str) -> str:
        spec = (self._driver_info().get("state_variables") or {}).get(prop)
        return str(spec.get("label") or prop) if isinstance(spec, dict) else prop

    def shown_status_table(self) -> dict[str, Any]:
        """The status table as the wizard and the report show it: a setting
        the driver marks secret reads ``***``, as its row and as the status
        value it reports through, and so does text under a credential's name
        (``setting_reading.shown_status_value``). :meth:`status_table` keeps
        the values, for what changed."""
        table = self.status_table()
        secret = self._secret_state_keys()
        return {
            **table,
            "variables": shown_status_records(secret, table["variables"]),
            "settings": shown_status_records(secret, table["settings"]),
            "children": shown_child_values(table["children"]),
        }

    def status_table(self) -> dict[str, Any]:
        if self._final_table is not None and not self.sandbox.started:
            return self._final_table
        info = self._driver_info()
        state = self.sandbox.device_state()
        mismatches = self.sandbox.observer.mismatches
        variables = []
        for name, spec in (info.get("state_variables") or {}).items():
            spec = spec if isinstance(spec, dict) else {}
            value = state.get(name)
            variables.append({
                "name": name,
                "label": spec.get("label") or name,
                "type": spec.get("type", "string"),
                "value": recorded(value),
                "reported": self.from_device(name),
                "set_by_driver": name in self.first_reported and not self.from_device(name),
                "first_reported_at": self.first_reported.get(name),
                "problem": mismatches.get(name, ""),
                "sources": self.sources.get(name, []),
            })
        children: dict[str, dict[str, dict[str, Any]]] = {}
        child_labels: dict[str, dict[str, str]] = {}
        for ctype, cdef in (info.get("child_entity_types") or {}).items():
            cdef = cdef if isinstance(cdef, dict) else {}
            one = str(cdef.get("label") or ctype)
            child_labels[ctype] = {"one": one, "many": str(cdef.get("label_plural") or one)}
            prefix = f"{ctype}."
            for key, value in state.items():
                if not key.startswith(prefix):
                    continue
                rest = key[len(prefix):]
                local_id, _, prop = rest.partition(".")
                if prop:
                    children.setdefault(ctype, {}).setdefault(local_id, {})[prop] = recorded(value)
        return {
            "variables": variables, "children": children, "child_labels": child_labels,
            "settings": setting_rows(info, state),
        }

    def to_dict(self) -> dict[str, Any]:
        observer = self.sandbox.observer
        declared = self._declared()
        frames = observer.frames()
        own_session = (
            not frames and any(v in self.first_reported for v in declared)
        )
        reported, by_driver = self._reported_count()
        return {
            "status": self.status,
            # The driver is running against the device (the next step can send),
            # and whether it is connected to it right now.
            "active": self.sandbox.started,
            "connected": self.sandbox.started and self.sandbox.connected(),
            "error": self.error,
            "started_at": self.started_at,
            "connected_at": self.connected_at,
            "first_tx_at": self.first_tx_at,
            "first_rx_at": self.first_rx_at,
            "ends_at": self.ends_at,
            "finished_at": self.finished_at,
            "max_ends_at": self.started_at + self.max_seconds,
            "poll_interval": self.poll_interval,
            "liveness_every": self.liveness_every,
            "silence_polls": self.silence_polls,
            "failed_polls": self.failed_polls,
            "reconnects": self.reconnects,
            "drops": self.drops,
            "later_reconnects": self.later_reconnects,
            "later_drops": self.later_drops,
            "offline": self.offline,
            "declared": len(declared),
            "reported": reported,
            "set_by_driver": by_driver,
            "traffic": {
                "entries": len(frames),
                "sent": sum(1 for e in frames if e.direction == TX),
                "received": sum(1 for e in frames if e.answers),
                "bytes": sum(len(e.data) for e in frames),
                "truncated": observer.truncated_at is not None,
                "not_captured": own_session,
            },
            "contract": {
                "counts": dict(observer.event_counts),
                "labels": contract_labels(observer.event_counts),
                "beyond_setup": beyond_setup(observer.event_counts),
                "recent": shown_status_records(
                    self._secret_state_keys(), [e.to_dict() for e in observer.events[-10:]],
                ),
            },
            "status_table": self.shown_status_table(),
            "front_panel": shown_status_records(self._secret_state_keys(), self.front_panel),
            "push": self.push_status(),
        }


    def report_record(self) -> dict[str, Any]:
        """This attempt as the report keeps it: the live view's fields, plus
        every contract event kept, every state change, the replies that came
        with no request before them, and every traffic entry (raw receive
        chunks included) with its bytes as hex and text, secrets masked."""
        observer = self.sandbox.observer
        redactor = observer.redactor()
        live = self.to_dict()
        frames = observer.frames()
        unprompted = replies_to_nobody(frames)
        return {
            # ``push`` carries the step's live sentence; the report keeps the
            # channels below and says it as a limit.
            **{k: v for k, v in live.items() if k not in ("contract", "traffic", "push")},
            "contract": {
                "counts": dict(observer.event_counts),
                "beyond_setup": beyond_setup(observer.event_counts),
                "events": shown_status_records(self._secret_state_keys(), [
                    {**e.to_dict(), "detail": redactor.value(dict(e.detail))}
                    for e in observer.events
                ]),
            },
            "unprompted_replies": {
                "count": len(unprompted),
                "window_seconds": REPLY_WINDOW_SECONDS,
                "seq": [e.seq for e in unprompted],
            },
            "state_changes": shown_status_records(
                self._secret_state_keys(), [redactor.value(dict(c)) for c in self.changes],
            ),
            "push_channels": self._push_records(),
            "traffic": {
                "count": len(frames),
                "sent": live["traffic"]["sent"],
                "received": live["traffic"]["received"],
                "bytes": live["traffic"]["bytes"],
                "truncated_at": observer.truncated_at,
                "dropped_entries": observer.dropped_entries,
                "not_captured": live["traffic"]["not_captured"],
                "entries": [serialize_entry(e, redactor) for e in observer.traffic],
            },
        }


async def start_listen(
    session: "AuditSession", run: "DriverRun", **timings: Any,
) -> ListenPass:
    """Start connect-and-listen for ``run`` in the background.

    Connecting again (after changing a setting, say) ends the previous
    attempt first; every attempt stays in the run for the report.
    """
    if run.config is None:
        raise AuditError(NO_CONNECTION_SET)
    await run.end_attempt()
    from openavc.audit.commands import commands_for
    from openavc.audit.settings import settings_for

    listen = ListenPass(session, run, **timings)
    run.sandbox = listen.sandbox
    run.listen = listen
    run.listens.append(listen)
    run.extra["listen"] = listen.to_dict
    commands_for(session, run)  # the next step's command list, from the live driver
    settings_for(session, run)
    session.enter_step("listen")
    listen.task = session.track_task(asyncio.create_task(listen.execute()), fails=listen.failed)
    return listen
