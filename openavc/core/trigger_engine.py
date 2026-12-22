"""
OpenAVC TriggerEngine — fires macros from schedules, state changes, events, and startup.

Reads trigger definitions from macro configs, registers listeners, manages
execution control (debounce, delay+re-check, cooldown, overlap), and prevents
circular trigger chains.

What of a trigger outlives a rebuild of the triggers (``load_triggers``, on a
project change) is ``core/trigger_records``'s rule, and a change that is
undone puts back what its rebuild dropped (``records`` and ``put_back``). A
rebuild pauses the triggers (``pause``) rather than stopping them: a fire
waiting in a trigger's startup delay, debounce, delay or queue is held, and
``load_triggers`` keeps it for a trigger defined as it was, to run the macro
as now saved, or ends it with ``trigger.skipped`` ``project_changed``. Only
``stop``, the shutdown's, cancels every waiting fire.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, NamedTuple, TYPE_CHECKING

from openavc.core.event_bus import detach_emit_chain
from openavc.core.condition_eval import (
    GUARD,
    STATE_TRIGGER,
    UnreadableCondition,
    judge,
    state_condition,
)
from openavc.core.project_loader import TriggerConfig, reads_as
from openavc.core.macro_engine import (
    _QUEUE_MAX_WAIT_SECONDS,
    _QUEUE_POLL_SECONDS as _QUEUE_POLL_INTERVAL,
    RunEnd,
)
from openavc.core.macro_text import skip_reason
from openavc.core.macro_validation import cron_problem
from openavc.core import trigger_records
from openavc.core.connection_hold import HeldConnections
from openavc.core.trigger_records import TriggerRecords, stamp_key, stamp_of
from openavc.core.trigger_context import (
    CHANGED_VALUE,
    event_context,
    fire_now,
    schedule_context,
    startup_context,
    state_change_context,
)
from openavc.core.value_resolver import read_operand
from openavc.utils.background import failure_logger
from openavc.utils.logger import get_logger
from openavc.utils.secret_audience import Exit
from openavc.utils.secret_exits import text_as

if TYPE_CHECKING:
    from openavc.core.event_bus import EventBus
    from openavc.core.macro_engine import MacroEngine
    from openavc.core.state_store import StateStore

log = get_logger(__name__)

# overlap="allow" intentionally permits concurrent runs of the same trigger,
# but a trigger whose macro re-triggers itself (via a state change / event
# feedback loop) would otherwise spawn fire tasks without bound. This caps the
# number of simultaneously-active fires per trigger as a runaway backstop —
# high enough never to interfere with real concurrent use, low enough to stop
# an accidental infinite self-trigger from pegging the event loop.
_MAX_OVERLAP_ALLOW_DEPTH = 25

# Expected cron poll interval. The loop sleeps this long between checks; a gap
# materially larger than this means the event loop fell behind (load / host
# suspend) and schedules may need catch-up.
_CRON_POLL_INTERVAL = 30

# overlap="queue" wait: _QUEUE_POLL_INTERVAL and _QUEUE_MAX_WAIT_SECONDS,
# imported above, are the macro engine's own, so a queued trigger fire and a
# queued macro start wait alike and both give up at the same ceiling.

# How long stop() waits for cancelled pre-fire tasks to unwind — matches the
# macro engine's cancel grace so the two teardown paths behave alike.
_CANCEL_DRAIN_SECONDS = 2.0

# How long stop() waits for a fire that has said it fired, and is still inside
# its trigger.fired listeners, to reach the macro engine. A fire held longer
# goes on by itself; at a shutdown it finds the macro engine closed.
_FIRE_HANDOVER_SECONDS = 2.0

_log_task_exception = failure_logger(log)

try:
    from croniter import croniter

    HAS_CRONITER = True
except ImportError:
    HAS_CRONITER = False


class LastRun(NamedTuple):
    """THE trigger's last-run record: how its last automatic fire ended, which
    ``list_triggers`` (``/api/triggers``, the AI's tool) and the trigger card
    read, and ``trigger.completed`` announces.

    ``outcome`` is the macro engine's word, or ``error`` for a macro that does
    not exist, with ``error`` its reason. ``reason`` is a skipped run's
    ``macro_text.skip_reason`` (``code`` and ``message``): why it did not go
    ahead. ``at`` is when it was written (wall clock), since ``last_fired``
    moves only when the macro starts and a refused fire does not move it.
    """

    outcome: str
    error: str | None = None
    reason: dict[str, str] | None = None
    at: float = 0.0


class FireNowEnd(NamedTuple):
    """How a Fire now went: how its macro's run ended, and the sentence
    saying what the macro was handed (``trigger_context.fire_now``)."""

    end: RunEnd
    fired_with: str

    def answer(self) -> dict[str, str]:
        """The fields a door's reply carries: the run's (``RunEnd.answer``)
        and ``fired_with``."""
        return {**self.end.answer(), "fired_with": self.fired_with}


def _came_due(occurrence: datetime) -> datetime:
    """When a wall-clock occurrence came due, in absolute time. One in the hour
    the clocks skipped came due as they went forward: read as it stands it is
    a time still to come, due again at every poll until then."""
    at = occurrence.astimezone(timezone.utc)
    if at.astimezone().replace(tzinfo=None) == occurrence.replace(tzinfo=None):
        return at
    before = occurrence.replace(fold=1).astimezone(timezone.utc)
    offset = before.astimezone().utcoffset()
    while at - before > timedelta(seconds=1):
        middle = before + (at - before) / 2
        if middle.astimezone().utcoffset() == offset:
            before = middle
        else:
            at = middle
    return at


class _TriggerState:
    """Runtime state for a single trigger."""

    __slots__ = (
        "trigger",
        "macro_id",
        "macro_name",
        "last_fired",
        "last_run",
        "debounce_task",
        "delay_task",
        "pending_queue",
        "startup_task",
        "scheduled_from",
    )

    def __init__(self, trigger: dict[str, Any], macro_id: str, macro_name: str):
        self.trigger = trigger
        self.macro_id = macro_id
        self.macro_name = macro_name
        # The earliest time a schedule here fires for: a schedule written now,
        # or read at a start, reaches back a minute and no further.
        self.scheduled_from = datetime.now(timezone.utc) - timedelta(seconds=60)
        # When the trigger last started its macro: the cooldown's baseline
        # (_stamp_cooldown).
        self.last_fired: float = 0
        # How the last automatic fire ended (LastRun). `last_fired` never
        # reads back what happened, so on its own a trigger whose macro fails
        # every night shows a FRESH timestamp — which reads as working.
        self.last_run: LastRun | None = None
        self.debounce_task: asyncio.Task | None = None
        self.delay_task: asyncio.Task | None = None
        self.pending_queue: list[asyncio.Task] = []
        self.startup_task: asyncio.Task | None = None

    def fire_tasks(self) -> list[asyncio.Task]:
        """The tasks of this trigger's waiting fires: its startup delay,
        debounce, delay and queue. One that has ended, or got past its wait
        to run its macro, is still here (``TriggerEngine._in_wait``)."""
        tasks = (self.startup_task, self.debounce_task, self.delay_task, *self.pending_queue)
        return [task for task in tasks if task is not None]


def _definitions(macros_data: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str, str]]:
    """Each trigger that has an id, with its macro's id and name, in the
    order the macros hold them."""
    return [
        (trigger, macro.get("id", ""), macro.get("name", macro.get("id", "")))
        for macro in macros_data
        for trigger in macro.get("triggers", [])
        if trigger.get("id", "")
    ]


def _completed_fields(run: LastRun) -> dict[str, Any]:
    """What ``trigger.completed`` says of a fire's end: its outcome, the
    error a missing macro gave, and the ``code`` and ``message`` of a start
    the macro refused or a waiting fire a project change ended."""
    fields: dict[str, Any] = {"outcome": run.outcome}
    if run.error is not None:
        fields["error"] = run.error
    return {**fields, **(run.reason or {})}


def _last_run_fields(run: LastRun | None) -> dict[str, Any]:
    """A last-run record as ``list_triggers`` gives it: every field ``None``
    until the trigger has fired once, since never run is not run and fine."""
    if run is None:
        return {"last_outcome": None, "last_error": None, "last_reason": None, "last_run_at": None}
    return {
        "last_outcome": run.outcome,
        "last_error": run.error,
        "last_reason": run.reason,
        "last_run_at": run.at,
    }


class TriggerEngine(HeldConnections):
    """Manages automatic macro triggers: schedules, state changes, events, startup."""

    def __init__(
        self, state: StateStore, events: EventBus, macros: MacroEngine
    ):
        self.state = state
        self.events = events
        self.macros = macros

        self._triggers: dict[str, _TriggerState] = {}  # trigger_id -> state
        self._event_handler_ids: list[str] = []
        self._state_sub_ids: list[str] = []
        self._cron_task: asyncio.Task | None = None
        # trigger_id -> count of fires currently active for it. A counter (not
        # a membership set) so overlap="allow" can permit bounded concurrent
        # runs while a true self-trigger loop is still capped.
        self._active_trigger_depth: dict[str, int] = {}
        # Strong references to fire-and-forget tasks (macro fires + status
        # emits) so the GC can't collect a still-pending task — asyncio only
        # holds a weak ref. Self-pruning via a done-callback.
        self._bg_tasks: set[asyncio.Task] = set()
        # Fire tasks currently inside MacroEngine.execute(). Once a fire
        # reaches the macro engine, the macro's lifetime belongs to the macro
        # engine's registry (cancel_all, cancel-group preemption) — stop()
        # must not kill it just because listeners are being rebuilt, which
        # happens on ANY device/connection/variable/plugin edit. The engine's
        # reconcile cancels running macros only when macro/group definitions
        # actually changed, and shutdown cancels them via macros.cancel_all().
        self._macro_exec_tasks: set[asyncio.Task] = set()
        # The fires among those still inside their trigger.fired listeners,
        # each with the future set when it reaches the macro engine: stop()
        # waits for them (_FIRE_HANDOVER_SECONDS), so a fire that has said it
        # fired is handed over rather than dropped.
        self._handing: dict[asyncio.Task, asyncio.Future] = {}
        # Cron duplicate-fire guard, instance-scoped so it survives a hot
        # reload (stop -> load_triggers -> start) instead of resetting and
        # double-firing a schedule near its scheduled minute.
        self._cron_last_fires: dict[str, datetime] = {}
        # When the cron loop last looked (absolute time). Kept across a pause,
        # so a schedule that comes due while the project is being saved, or
        # between saves closer together than a poll, fires late instead of
        # never. None after a stop, or with no loop running.
        self._cron_last_check: datetime | None = None
        # Each (trigger id, cron) whose cron croniter refused, said once.
        self._cron_unreadable: set[tuple[str, str]] = set()
        # In-process monotonic baseline per trigger for the cooldown check,
        # immune to wall-clock corrections. Survives a hot reload (same
        # process); absent only after a full restart, where the persisted
        # wall-clock timestamp is the fallback.
        self._last_fired_monotonic: dict[str, float] = {}
        # trigger_id -> the LastRun of its last automatic fire, held here
        # rather than only on the _TriggerState because load_triggers builds
        # a new one for a trigger the change altered, and the reconcile calls
        # it on any device, connection, variable, plugin or macro edit. A
        # record wiped by saving anything is a record nobody debugging a
        # nightly failure can rely on.
        self._last_run: dict[str, LastRun] = {}
        self._running = False
        # Clear while a rebuild has the triggers paused (pause() to start()):
        # a fire whose wait ends then waits for it (_wait_out_a_pause).
        self._unpaused = asyncio.Event()
        self._unpaused.set()

    def _spawn(self, coro: Any) -> asyncio.Task:
        """Launch a fire-and-forget coroutine with a strong ref + error log.

        Holding the task in ``_bg_tasks`` keeps it alive (asyncio only weakly
        references tasks, so an unreferenced one can be GC'd before it runs);
        the done-callback both discards it and logs any unhandled exception.
        """
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        task.add_done_callback(_log_task_exception)
        return task

    def _skipped(self, trigger_id: str, code: str, **values: Any) -> Awaitable[None]:
        """The ``trigger.skipped`` for a fire stopped for ``code``, a reason of
        ``macro_text.SKIP_REASONS``, to await or ``_spawn``. ``reason`` is the
        code too, the name readers before ``code`` match on."""
        return self.events.emit(
            "trigger.skipped",
            {"trigger_id": trigger_id, "reason": code, **skip_reason(code, **values)},
        )

    def load_triggers(self, macros_data: list[dict[str, Any]]) -> None:
        """Load trigger definitions from all macros.

        A trigger defined as it was (``trigger_records.unchanged``) keeps its
        record, and with it any fire waiting in its startup delay, debounce,
        delay or queue, which runs the macro as now saved. A fire waiting on
        a trigger the change altered or deleted is ended (``_end_waits``)."""
        before, self._triggers = self._triggers, {}
        for trigger, macro_id, macro_name in _definitions(macros_data):
            self._triggers[trigger["id"]] = self._record_for(
                before.get(trigger["id"]), trigger, macro_id, macro_name,
            )
        for ts in [ts for ts in before.values() if self._triggers.get(ts.trigger["id"]) is not ts]:
            self._end_waits(ts)
        trigger_records.drop_gone(self.state, self._own_records(), set(self._triggers))
        if self._triggers:
            log.info(f"Loaded {len(self._triggers)} trigger(s)")

    def _record_for(
        self, before: _TriggerState | None, trigger: dict[str, Any],
        macro_id: str, macro_name: str,
    ) -> _TriggerState:
        """The record for one trigger: the one it had, waiting fires and all,
        when it is defined as it was, else a new one starting from what
        core/trigger_records keeps of its id (its cooldown, its last run)."""
        if trigger_records.unchanged(before, trigger, macro_id):
            before.trigger, before.macro_name = trigger, macro_name
            return before
        ts = _TriggerState(trigger, macro_id, macro_name)
        if before is not None and before.trigger.get("cron") == trigger.get("cron"):
            ts.scheduled_from = before.scheduled_from
        ts.last_fired = stamp_of(self.state, trigger["id"])
        ts.last_run = self._last_run.get(trigger["id"])
        return ts

    def _end_waits(self, ts: _TriggerState) -> None:
        """End each fire waiting on a trigger the rebuild did not keep, with
        ``trigger.skipped`` ``project_changed``, and write the reason to the
        trigger's last-run record, which a trigger now holding the id carries
        and ``trigger.completed`` announces. A fire past its wait, running its
        macro, is the macro engine's and goes on."""
        ended = [task for task in ts.fire_tasks() if self._in_wait(task)]
        if not ended:
            return
        trigger_id = ts.trigger["id"]
        for task in ended:
            task.cancel()
            self._spawn(self._skipped(trigger_id, "project_changed"))
        holder = self._triggers.get(trigger_id, ts)
        run = self._record_run(holder, "skipped", reason=skip_reason("project_changed"))
        self._spawn(self._announce_run(ts, run))

    def _in_wait(self, task: asyncio.Task | None) -> bool:
        """A fire still in its wait: not ended, and not yet running its macro."""
        return task is not None and not task.done() and task not in self._macro_exec_tasks

    def _own_records(self) -> TriggerRecords:
        """The engine's own records of each trigger (core/trigger_records)."""
        return TriggerRecords(
            trigger_records.published_stamps(self.state),
            self._last_fired_monotonic, self._last_run, self._cron_last_fires,
        )

    def records(self) -> TriggerRecords:
        """Every per-trigger record as it stands, for a project change to put
        back if it is undone (``put_back``)."""
        return trigger_records.copy_of(self._own_records())

    def put_back(self, records: TriggerRecords) -> None:
        """Each record ``records`` took that is gone now, so a change that is
        undone brings back the triggers it deleted with their cooldowns, last
        runs and last scheduled fires (``trigger_records.put_back``)."""
        trigger_records.put_back(self.state, records, self._own_records())

    async def start(self, fire_startup: bool = True) -> None:
        """Register all trigger listeners and start the cron loop.

        ``fire_startup`` gates the one-shot firing of ``startup`` triggers.
        It belongs to a genuine (re)start of the system — engine boot or a
        whole new project arriving — not to the trigger rebuild an
        incremental save performs, where re-firing would re-run power-on
        automation in a live room on every edit.
        """
        self._running = True

        has_cron = False
        for ts in self._triggers.values():
            t = ts.trigger
            if not t.get("enabled", True):
                continue
            # A type this release does not know reads as none, so it never fires.
            ttype = reads_as(TriggerConfig, "type", t.get("type"))

            if ttype == "state_change":
                state_key = t.get("state_key", "")
                if state_key:
                    sub_id = self.state.subscribe(
                        state_key,
                        lambda key, old, new, src, _ts=ts: self._on_state_change(
                            _ts, key, old, new, src
                        ),
                    )
                    self._state_sub_ids.append(sub_id)

            elif ttype == "event":
                pattern = t.get("event_pattern", "")
                if pattern:
                    handler_id = self.events.on(
                        pattern,
                        lambda evt, payload, _ts=ts: self._on_event(_ts, evt, payload),
                    )
                    self._event_handler_ids.append(handler_id)

            elif ttype == "schedule":
                has_cron = True

            elif ttype == "startup":
                if fire_startup:
                    self._begin_startup_fire(ts)

        self._begin_cron_loop(has_cron)

        # A fire whose wait ended during a pause goes on now (_wait_out_a_pause),
        # and a rebuild that settled during it is judged on the triggers as saved.
        self._resume_held()
        log.info("TriggerEngine started")

    def _begin_startup_fire(self, ts: _TriggerState) -> None:
        """Start a startup trigger's fire, after its delay. One still waiting
        from before a rebuild is this start's, so a whole new project's start
        does not add a second."""
        if self._in_wait(ts.startup_task):
            return
        ts.startup_task = asyncio.create_task(
            self._fire_startup(ts, ts.trigger.get("delay_seconds", 0))
        )
        ts.startup_task.add_done_callback(_log_task_exception)

    async def pause(self) -> None:
        """Stop the triggers for a rebuild (a project change): what ``stop``
        does, except that a fire waiting in a trigger's startup delay,
        debounce, delay or queue is held rather than cancelled, and so is the
        work already under way (a fire on its way to its macro, an
        announcement). ``load_triggers`` then keeps or ends each waiting
        fire; one whose wait ends first waits for ``start``."""
        await self._halt(cancel_waits=False)

    async def stop(self) -> None:
        """Unregister all listeners, cancel every fire still waiting and the
        work still on its way to a macro: the shutdown's stop.

        A fire that has said it fired (its log line, ``last_fired``) is
        handed to the macro engine, never dropped: one still inside its
        ``trigger.fired`` listeners is waited for, up to
        ``_FIRE_HANDOVER_SECONDS``. Fires that have already reached
        ``MacroEngine.execute()`` are deliberately left running: their lifetime belongs to the macro
        engine's registry, and which macros survive an edit must not depend
        on what fired them (the reconcile cancels running macros only on a
        macro/group diff; shutdown cancels them via ``macros.cancel_all()``).
        Everything this method does cancel is awaited with a short drain so
        teardown never proceeds while cancelled fires are still unwinding.
        """
        await self._halt(cancel_waits=True)

    async def _halt(self, *, cancel_waits: bool) -> None:
        """``stop`` with ``cancel_waits``, ``pause`` without."""
        self._running = False
        # A pause holds a fire whose wait ends; after a stop nothing is held,
        # since every waiting fire is cancelled.
        if cancel_waits:
            self._hold_nothing()
            self._cron_last_check = None
        else:
            self._unpaused.clear()
        await self._end_cron_loop()
        cancelled = self._cancel_everything_waiting() if cancel_waits else []
        self._stop_listening()

        # A fire that said it fired and is still in its trigger.fired
        # listeners is not cancelled above: give it the moment it needs to
        # reach the macro engine, so its macro runs as one with no listener
        # does (a System Stopping trigger's, at a stop).
        await self._await_handovers()

        # Drain the cancellations (same grace the macro engine gives
        # preempted macros) so nothing is still mid-unwind when the caller
        # starts deleting state keys or rebuilding trigger definitions.
        if cancelled:
            try:
                await asyncio.wait(cancelled, timeout=_CANCEL_DRAIN_SECONDS)
            except asyncio.CancelledError:
                pass

        self._active_trigger_depth.clear()
        log.info("TriggerEngine stopped")

    async def _end_cron_loop(self) -> None:
        if self._cron_task and not self._cron_task.done():
            self._cron_task.cancel()
            try:
                await self._cron_task
            except asyncio.CancelledError:
                pass
        self._cron_task = None

    def _cancel_everything_waiting(self) -> list[asyncio.Task]:
        """Cancel every fire still waiting (startup delay, debounce, delay,
        queue) and the pre-fire / status-emit tasks, never one already in
        ``MacroEngine.execute()``; the tasks cancelled, to drain. The
        background set is read first: its done-callback mutates it as each
        task settles."""
        tasks = [task for ts in self._triggers.values() for task in ts.fire_tasks()]
        tasks += list(self._bg_tasks)
        for ts in self._triggers.values():
            ts.pending_queue.clear()
        cancelled = [
            task for task in tasks if not task.done() and task not in self._macro_exec_tasks
        ]
        for task in cancelled:
            task.cancel()
        return cancelled

    def _stop_listening(self) -> None:
        """Every state subscription and event handler the triggers hold."""
        for sub_id in self._state_sub_ids:
            self.state.unsubscribe(sub_id)
        self._state_sub_ids.clear()
        for handler_id in self._event_handler_ids:
            self.events.off(handler_id)
        self._event_handler_ids.clear()

    # --- Trigger type handlers ---

    def _on_state_change(
        self,
        ts: _TriggerState,
        key: str,
        old_value: Any,
        new_value: Any,
        source: str,
    ) -> None:
        """Called when a subscribed state key changes."""
        if not self._running or self.connection_hold.holds(key):
            return
        t = ts.trigger

        # The trigger's own condition, judged on the value the change carries,
        # not what the state holds by now. An operator left out, blank or null
        # is "any" (condition_eval.STATE_TRIGGER): every change fires.
        context = state_change_context(key, old_value, new_value)
        own = state_condition(t, CHANGED_VALUE)
        try:
            matched = judge(own, self._reads(context), STATE_TRIGGER)
        except UnreadableCondition as bad:
            self._spawn(self._cannot_judge(ts, bad))
            return
        if not matched:
            # Not a fire, so not a skipped one: the trigger fires when its
            # key matches, and any other change to the key is not that.
            log.debug(
                f"Trigger {t['id']} not fired — state_operator {own['operator']} not met "
                f"(actual={new_value!r}, target={own['value']!r})"
            )
            return

        self._initiate_fire(ts, context)

    async def _on_event(
        self, ts: _TriggerState, event: str, payload: dict[str, Any]
    ) -> None:
        """Called when a subscribed event fires."""
        if not self._running:
            return
        self._initiate_fire(ts, event_context(event, payload))

    async def _fire_startup(self, ts: _TriggerState, delay: float) -> None:
        """Fire a startup trigger after optional delay."""
        if delay > 0:
            await asyncio.sleep(delay)
        await self._wait_out_a_pause()
        if not self._running:
            return
        await self._execute_trigger(ts, startup_context())

    def _begin_cron_loop(self, has_schedules: bool) -> None:
        """Start the cron loop if there is any schedule trigger."""
        if not has_schedules:
            self._cron_last_check = None
        elif not HAS_CRONITER:
            log.warning("Schedule triggers defined but croniter not installed")
        else:
            self._cron_task = asyncio.create_task(self._cron_loop())
            self._cron_task.add_done_callback(_log_task_exception)
            log.info("Trigger cron loop started")

    async def _cron_loop(self) -> None:
        """Check schedule triggers on a fixed interval, with catch-up.

        ``_cron_last_check`` is the time of the previous poll. In steady state a
        schedule fires when its most recent occurrence (``prev``) fell after
        it — so even if the loop falls behind (heavy load, host suspend, a
        project change that had the triggers paused) a schedule that came due in the gap still fires once
        (catch-up), instead of being silently dropped. The cron dedup map is
        instance state (``self._cron_last_fires``) so it survives a hot reload
        and won't double-fire a schedule near its scheduled minute.

        Cron reads the local wall clock; every comparison is in absolute time
        (UTC). The process's time zone can change while this runs
        (core/time_zone.py), and so can the wall clock's offset twice a year:
        compared as wall-clock times, a zone ahead of the old one would fire
        every schedule in the hours it skipped, and the hour the clocks fall
        back would fire its schedules twice.
        """
        try:
            while True:
                await asyncio.sleep(_CRON_POLL_INTERVAL)
                if not self._running:
                    return
                now = datetime.now()
                now_at = now.astimezone(timezone.utc)
                for ts in self._triggers.values():
                    t = ts.trigger
                    if t.get("type") != "schedule" or not t.get("enabled", True):
                        continue
                    try:
                        self._check_schedule(ts, now, self._cron_last_check)
                    except Exception:  # Catch-all: isolates individual trigger evaluation errors
                        log.exception(f"Error checking cron trigger '{t['id']}'")
                self._cron_last_check = now_at
        except asyncio.CancelledError:
            return

    def _check_schedule(
        self, ts: _TriggerState, now: datetime, last_check: datetime | None
    ) -> None:
        """Fire one schedule trigger if an occurrence came due since the
        previous poll (``_schedule_prev_due``)."""
        t = ts.trigger
        cron_expr = t.get("cron", "")
        if not cron_expr:
            return
        try:
            prev, should_fire = self._schedule_prev_due(cron_expr, now, last_check)
        except ValueError as exc:  # croniter's refusal: the cron never comes due
            self._report_unreadable(t["id"], cron_expr, exc)
            return
        if not should_fire:
            return
        now_at = now.astimezone(timezone.utc)
        prev_at = _came_due(prev)
        late = (now_at - prev_at).total_seconds()
        if last_check is not None and late > 60:
            log.warning(
                f"Cron trigger '{t['id']}' caught up a delayed "
                f"schedule ({late:.0f}s late; poll loop fell behind)"
            )
        # Prevent duplicate fires (cross-reload safety net), and a schedule
        # just written from firing for a time before it was.
        if self._already_fired(t["id"], prev_at) or prev_at < ts.scheduled_from:
            return
        self._cron_last_fires[t["id"]] = now_at
        self._initiate_fire(ts, schedule_context(cron_expr))

    def _report_unreadable(self, trigger_id: str, cron_expr: str, exc: ValueError) -> None:
        """Say once, not at every poll, that a schedule's cron cannot run, in
        the sentence Validate gives (``macro_validation.cron_problem``)."""
        said = (trigger_id, cron_expr)
        if said in self._cron_unreadable:
            return
        self._cron_unreadable.add(said)
        sentence = cron_problem(cron_expr) or f"the schedule '{cron_expr}' has no date to run on: {exc}"
        log.warning(f"Schedule trigger '{trigger_id}': {sentence}")

    def _already_fired(self, trigger_id: str, prev_at: datetime) -> bool:
        """True when this schedule already fired for the occurrence at
        ``prev_at`` (absolute time) or a later one."""
        last = self._cron_last_fires.get(trigger_id)
        return last is not None and (last - prev_at).total_seconds() >= 0

    def _schedule_prev_due(
        self, cron_expr: str, now: datetime, last_check: datetime | None
    ) -> tuple[datetime, bool]:
        """Decide whether a schedule's most recent occurrence should fire.

        ``now`` is the local wall clock, which is what cron reads;
        ``last_check`` is the previous poll in absolute time (aware).

        Returns ``(prev_occurrence, should_fire)``. On a cold start
        (``last_check is None``) only a very recent occurrence fires, so a
        schedule due before the engine started isn't replayed. In steady
        state any occurrence that came due since the previous poll fires —
        including one the loop was too late to see within the nominal poll
        window (catch-up after falling behind), which the old fixed 60s
        staleness cutoff would have silently dropped.
        """
        prev = croniter(cron_expr, now).get_prev(datetime)
        prev_at = _came_due(prev)
        if last_check is None:
            return prev, (now.astimezone(timezone.utc) - prev_at).total_seconds() <= 60
        return prev, prev_at > last_check

    # --- Execution pipeline ---

    def _initiate_fire(self, ts: _TriggerState, context: dict[str, Any]) -> None:
        """Start the fire pipeline (debounce -> delay -> execute)."""
        t = ts.trigger
        trigger_id = t["id"]

        # 1. Enabled check
        if not t.get("enabled", True):
            return

        # 2. Cooldown check
        cooldown = t.get("cooldown_seconds", 0)
        if cooldown > 0:
            mono_base = self._last_fired_monotonic.get(trigger_id)
            if mono_base is not None:
                # In-process baseline — immune to wall-clock corrections
                # (NTP step on a Pi/embedded host after boot).
                elapsed = time.monotonic() - mono_base
            else:
                # Only a persisted wall-clock timestamp (prior session).
                # A backward clock correction makes last_fired look like the
                # future (negative elapsed); treat the cooldown as elapsed
                # rather than suppressing the trigger indefinitely.
                elapsed = time.time() - ts.last_fired
                if elapsed < 0:
                    elapsed = cooldown
            if elapsed < cooldown:
                log.debug(f"Trigger {trigger_id} skipped — cooldown ({elapsed:.1f}s < {cooldown}s)")
                self._spawn(self._skipped(trigger_id, "cooldown"))
                return

        # 3. Debounce
        debounce = t.get("debounce_seconds", 0)
        if debounce > 0:
            # Cancel any existing debounce timer
            if ts.debounce_task and not ts.debounce_task.done():
                ts.debounce_task.cancel()
            ts.debounce_task = asyncio.create_task(
                self._debounced_fire(ts, debounce, context)
            )
            self._spawn(self.events.emit(
                "trigger.pending",
                {
                    "trigger_id": trigger_id,
                    "macro_id": ts.macro_id,
                    "reason": "debounce",
                    "wait_seconds": debounce,
                },
            ))
            return

        # No debounce — proceed to delay or direct fire
        self._schedule_fire(ts, context)

    async def _debounced_fire(
        self, ts: _TriggerState, debounce: float, context: dict[str, Any]
    ) -> None:
        """Wait for debounce period, then proceed if no new triggers."""
        try:
            await asyncio.sleep(debounce)
            detach_emit_chain()  # the events that set it off are long over
            await self._wait_out_a_pause()
            if self._running:
                self._schedule_fire(ts, context)
        except asyncio.CancelledError:
            return

    def _schedule_fire(self, ts: _TriggerState, context: dict[str, Any]) -> None:
        """Apply delay+re-check or fire immediately."""
        t = ts.trigger
        delay = t.get("delay_seconds", 0)

        if delay > 0:
            # Cancel any existing delay
            if ts.delay_task and not ts.delay_task.done():
                ts.delay_task.cancel()
            ts.delay_task = asyncio.create_task(
                self._delayed_fire(ts, delay, context)
            )
            self._spawn(self.events.emit(
                "trigger.pending",
                {
                    "trigger_id": t["id"],
                    "macro_id": ts.macro_id,
                    "reason": "delay",
                    "wait_seconds": delay,
                },
            ))
        else:
            self._spawn(self._execute_trigger(ts, context))

    async def _delayed_fire(
        self, ts: _TriggerState, delay: float, context: dict[str, Any]
    ) -> None:
        """Wait, then re-check conditions before firing."""
        try:
            await asyncio.sleep(delay)
            detach_emit_chain()  # the events that set it off are long over
            await self._wait_out_a_pause()
            if not self._running:
                return

            t = ts.trigger

            # Re-check triggering condition for state_change triggers
            if t.get("type") == "state_change":
                # The key that changed, which for a trigger watching a
                # pattern (device.*.power) is one key under it: the pattern
                # itself is no key, and reads as nothing.
                changed_key = context.get("key", t.get("state_key", ""))
                own = state_condition(t, changed_key)
                try:
                    matched = judge(own, self._rechecks(changed_key, context), STATE_TRIGGER)
                except UnreadableCondition as bad:
                    await self._cannot_judge(ts, bad)
                    return
                if not matched:
                    log.info(
                        f"Trigger {t['id']} skipped — state reverted during delay"
                    )
                    await self._skipped(t["id"], "state_reverted")
                    return

            # Re-check guard conditions for all trigger types with delays
            if not await self._guards_hold(ts, context, "guard_not_met"):
                return

            await self._execute_trigger(ts, context)
        except asyncio.CancelledError:
            return

    async def _execute_trigger(
        self, ts: _TriggerState, context: dict[str, Any]
    ) -> None:
        """Final execution: check guards, overlap, circular, then fire."""
        t = ts.trigger
        trigger_id = t["id"]
        macro_id = ts.macro_id

        # 5. Guard conditions
        if not await self._guards_hold(ts, context, "conditions_not_met"):
            return

        # 6. Overlap policy
        overlap = reads_as(TriggerConfig, "overlap", t.get("overlap"))
        if self._busy(ts, overlap):
            if overlap == "skip":
                log.debug(f"Trigger {trigger_id} skipped — macro already running")
                await self._skipped(trigger_id, "macro_running")
                return
            elif overlap == "queue":
                # Wait for running macro to finish, then re-check and fire. The
                # task removes itself from pending_queue when it settles so the
                # queue can't grow without bound and queue_position stays the
                # count of still-pending fires (not an ever-climbing total).
                task = asyncio.create_task(self._queued_fire(ts, context))
                ts.pending_queue.append(task)
                task.add_done_callback(
                    lambda tk, _ts=ts: self._on_queued_done(_ts, tk)
                )
                self._spawn(self.events.emit(
                    "trigger.queued",
                    {
                        "trigger_id": trigger_id,
                        "macro_id": macro_id,
                        "queue_position": len(ts.pending_queue),
                    },
                ))
                return
            # overlap == "allow" falls through

        # 7. Re-entrancy guard. _active_trigger_depth counts the fires
        #    currently active for this trigger (per trigger, not per macro —
        #    two different triggers may legitimately fire the same macro).
        depth = self._active_trigger_depth.get(trigger_id, 0)
        if overlap == "allow":
            # The user opted into concurrent runs; permit re-entry but cap the
            # depth so a macro that re-triggers itself can't recurse forever.
            if depth >= _MAX_OVERLAP_ALLOW_DEPTH:
                log.warning(
                    f"Trigger {trigger_id} blocked — overlap=allow hit the max "
                    f"concurrent depth ({_MAX_OVERLAP_ALLOW_DEPTH}); likely a "
                    f"runaway self-trigger on macro '{ts.macro_name}'"
                )
                await self._skipped(trigger_id, "max_depth", limit=_MAX_OVERLAP_ALLOW_DEPTH)
                return
        elif depth > 0:
            # skip handled the running-macro case above, and queue waits; a
            # non-zero depth here means this trigger re-fired itself (a
            # circular state/event feedback chain).
            log.warning(
                f"Trigger {trigger_id} blocked — circular chain detected "
                f"(trigger already active for macro '{ts.macro_name}')"
            )
            await self._skipped(trigger_id, "circular")
            return

        # 8. Fire
        await self._fire_macro(ts, context)

    def _on_queued_done(self, ts: _TriggerState, task: asyncio.Task) -> None:
        """Remove a settled queued-fire task from the trigger's queue."""
        try:
            ts.pending_queue.remove(task)
        except ValueError:
            pass  # already cleared by stop()
        _log_task_exception(task)

    async def _queued_fire(
        self, ts: _TriggerState, context: dict[str, Any]
    ) -> None:
        """Wait for its turn, re-check conditions, then fire. Its turn is when
        the macro is not running and no other fire of this trigger is on its
        way to it: several that waited together go one after another."""
        # Poll until the macro finishes, giving up after _QUEUE_MAX_WAIT_SECONDS
        # so a wedged macro can't pin the queued fire indefinitely.
        trigger_id = ts.trigger.get("id", "")
        max_polls = max(1, round(_QUEUE_MAX_WAIT_SECONDS / _QUEUE_POLL_INTERVAL))
        for _ in range(max_polls):
            await asyncio.sleep(_QUEUE_POLL_INTERVAL)
            detach_emit_chain()  # the events that set it off are long over
            await self._wait_out_a_pause()
            if not self._running:
                return
            if not ts.trigger.get("enabled", True):
                log.debug(f"Trigger {trigger_id} disabled during queue wait — aborting")
                await self._skipped(trigger_id, "trigger_disabled")
                return
            if self._busy(ts, "queue"):
                continue
            if not await self._guards_hold(ts, context, "guard_not_met"):
                return
            if not self._busy(ts, "queue"):  # else another took the turn meanwhile
                break
        else:
            log.warning(f"Trigger {trigger_id} queue timeout — macro still running")
            await self._skipped(trigger_id, "queue_timeout", seconds=_QUEUE_MAX_WAIT_SECONDS)
            return

        await self._fire_macro(ts, context)

    def _busy(self, ts: _TriggerState, overlap: str) -> bool:
        """Whether a fire has to wait or give way (step 6). Under Queue that
        includes another fire of this trigger still in its ``trigger.fired``
        listeners, whose macro is not running yet."""
        if self.macros.is_macro_running(ts.macro_id):
            return True
        return overlap == "queue" and self._active_trigger_depth.get(ts.trigger["id"], 0) > 0

    async def _wait_out_a_pause(self) -> None:
        """Hold a fire whose wait has ended while a rebuild has the triggers
        paused, until ``start``: its re-checks then read the state the change
        left, and it runs the macro as now saved. A fire on a trigger the
        change altered or deleted is cancelled here by ``load_triggers``."""
        await self._unpaused.wait()

    def _handed_over(self, task: asyncio.Task | None, handed: asyncio.Future | None) -> None:
        """A fire left its trigger.fired listeners: stop() need not wait for it."""
        if task is not None:
            self._handing.pop(task, None)
        if handed is not None and not handed.done():
            handed.set_result(None)

    async def _await_handovers(self) -> None:
        """Wait, up to _FIRE_HANDOVER_SECONDS, for each fire that has said it
        fired to reach the macro engine."""
        waiting = [future for future in self._handing.values() if not future.done()]
        if not waiting:
            return
        try:
            await asyncio.wait(waiting, timeout=_FIRE_HANDOVER_SECONDS)
        except asyncio.CancelledError:
            pass

    async def _fire_macro(
        self, ts: _TriggerState, context: dict[str, Any]
    ) -> None:
        """Actually execute the macro and emit trigger events (_run_macro)."""
        t = ts.trigger
        trigger_id = t["id"]
        macro_id = ts.macro_id
        trigger_type = t.get("type", "unknown")

        self._active_trigger_depth[trigger_id] = (
            self._active_trigger_depth.get(trigger_id, 0) + 1
        )

        log.info(
            f"Trigger {trigger_id} fired macro '{ts.macro_name}' "
            f"(type={trigger_type})"
        )
        # From here, with no await between, the fire has said it fired, so it
        # is a running macro: its lifetime is the macro engine's registry's
        # (see _macro_exec_tasks in __init__), and stop() hands it over
        # rather than cancelling it while its trigger.fired listeners run.
        exec_task = asyncio.current_task()
        handed: asyncio.Future | None = None
        if exec_task is not None:
            self._macro_exec_tasks.add(exec_task)
            handed = asyncio.get_running_loop().create_future()
            self._handing[exec_task] = handed
        # `execute` REPORTS how the run ended rather than raising, so the
        # catch-all below is only reached by a macro that does not exist —
        # a trigger left pointing at a deleted one. Either way the trigger
        # pipeline is isolated from the macro's failure, which is the design;
        # what it stops doing is throwing the answer away.
        outcome, reason = "error", None
        error: str | None = None
        try:
            await self.events.emit(
                "trigger.fired",
                {
                    "trigger_id": trigger_id,
                    "macro_id": macro_id,
                    "macro_name": ts.macro_name,
                    "trigger_type": trigger_type,
                },
            )
            self._handed_over(exec_task, handed)
            # Pass the trigger context (event payload / state-change snapshot)
            # so the macro can resolve $trigger.<field> refs and branch on what
            # fired it. Direct/REST/script runs pass no context (refs -> None).
            outcome, reason = await self._run_macro(ts, context)
        except Exception as e:  # Catch-all: isolates macro execution errors from trigger pipeline
            log.exception(f"Trigger {trigger_id} macro execution failed")
            error = str(e)
        finally:
            self._handed_over(exec_task, handed)
            if exec_task is not None:
                self._macro_exec_tasks.discard(exec_task)
            remaining = self._active_trigger_depth.get(trigger_id, 0) - 1
            if remaining > 0:
                self._active_trigger_depth[trigger_id] = remaining
            else:
                self._active_trigger_depth.pop(trigger_id, None)

        # The LAST run, not a sticky fault: a trigger somebody has fixed has to
        # be able to come back to healthy on its own.
        await self._announce_run(ts, self._record_run(ts, outcome, error=error, reason=reason))

    async def _announce_run(self, ts: _TriggerState, run: LastRun) -> None:
        """``trigger.completed`` for a last-run record just written."""
        await self.events.emit("trigger.completed", {
            "trigger_id": ts.trigger["id"],
            "macro_id": ts.macro_id,
            "macro_name": ts.macro_name,
            "trigger_type": ts.trigger.get("type", "unknown"),
            **_completed_fields(run),
        })

    async def _run_macro(
        self, ts: _TriggerState, context: dict[str, Any],
    ) -> tuple[str, dict[str, str] | None]:
        """Run the trigger's macro and say how it ended: the outcome, and a
        refused start's reason. The trigger's cooldown starts as the run
        starts (_stamp_cooldown, through the macro engine's ``starts``), so a
        fire the macro refuses (its own Cooldown, its Overlap set to Skip, a
        queued run that waited too long) starts none."""
        with self.macros.starts.on_next_start(lambda: self._stamp_cooldown(ts)):
            outcome = await self.macros.execute(ts.macro_id, context=context)
        return outcome, self.macros.starts.take_refusal() if outcome == "skipped" else None

    def _stamp_cooldown(self, ts: _TriggerState) -> None:
        """Start the trigger's cooldown: its macro has just started. Called by
        the macro engine as the run takes its slot, so a fire the macro
        refuses starts none."""
        trigger_id = ts.trigger["id"]
        ts.last_fired = time.time()
        # Monotonic baseline for the cooldown check — immune to wall-clock
        # jumps within this process (incl. across a hot reload). The wall-clock
        # value below is the cross-restart fallback / display value.
        self._last_fired_monotonic[trigger_id] = time.monotonic()
        # Published, and read back by load_triggers on a hot reload
        # (core/trigger_records: kept across a reload, not a restart).
        self.state.set(stamp_key(trigger_id), ts.last_fired, source="system")

    def _record_run(
        self, ts: _TriggerState, outcome: str, *, error: str | None = None,
        reason: dict[str, str] | None = None,
    ) -> LastRun:
        """Write the trigger's last-run record (LastRun), the one place it is
        written: a fire that ends, or one that is ended without running with
        its ``reason`` from macro_text's table. Its error is kept as the
        Programmer may carry it: the trigger list reads it again later, after
        a secret it quoted may have been forgotten."""
        run = LastRun(outcome, text_as(Exit.PROGRAMMER, error), reason, time.time())
        ts.last_run = run
        self._last_run[ts.trigger["id"]] = run
        return run

    # --- Condition evaluation ---

    def _reads(self, context: dict[str, Any]) -> Callable[[str], Any]:
        """What a condition's key reads here (``read_operand``): a ``trigger.``
        key is a field of ``context``, what the trigger fired with, and any
        other key a state key."""
        return lambda key: read_operand(key, state=self.state, context=context)

    def _rechecks(self, changed_key: str, context: dict[str, Any]) -> Callable[[str], Any]:
        """What a State Change trigger's own test reads after its delay: the
        key that changed, in the state as it is now, and a value that names a
        field of what fired it (``$trigger.old_value``) from the change it
        fired on. Any other key a value names reads the state."""
        fired = self._reads(context)
        return lambda key: self.state.get(key) if key == changed_key else fired(key)

    def _check_conditions(
        self, conditions: list[dict[str, Any]], context: dict[str, Any],
    ) -> bool:
        """Check all guard conditions (``condition_eval.judge``). All must pass.

        A guard reads ``context``, the firing context the fire was made with,
        as a macro's Skip If does: a ``trigger.`` key, or a ``$trigger.``
        value, is that context's field, so a guard checked again after a
        delay or a queue wait reads the values from the moment it fired. Any
        other key, and a value that names one (``$var.wanted``), reads the
        state as it is now. One it cannot judge raises ``UnreadableCondition``
        whatever its place among them: every guard is judged, so one that
        can never be read is said even while an earlier one does not hold.
        """
        reads = self._reads(context)
        held = [judge(cond, reads, GUARD) for cond in conditions]
        return all(held)

    async def _guards_hold(
        self, ts: _TriggerState, context: dict[str, Any], not_met: str,
    ) -> bool:
        """Whether every guard on the trigger holds for a fire made with
        ``context``, on any of its paths. A fire whose guards do not hold is
        skipped as ``not_met`` (``conditions_not_met`` at the fire,
        ``guard_not_met`` when its wait ends); one with a guard it cannot
        judge as ``invalid_condition`` (``_cannot_judge``)."""
        try:
            if self._check_conditions(ts.trigger.get("conditions", []), context):
                return True
        except UnreadableCondition as bad:
            await self._cannot_judge(ts, bad)
            return False
        log.debug(f"Trigger {ts.trigger['id']} skipped — {not_met}")
        await self._skipped(ts.trigger["id"], not_met)
        return False

    async def _cannot_judge(self, ts: _TriggerState, bad: UnreadableCondition) -> None:
        """A fire stopped by a condition the trigger cannot judge, a guard or
        its own operator, on whichever path it met it: never acted on. Said
        as ``trigger.skipped`` ``invalid_condition`` and, since the trigger
        cannot fire until the condition is fixed, written to its last-run
        record and announced, so the trigger card says why."""
        trigger_id = ts.trigger["id"]
        log.error(f"Trigger {trigger_id} has a condition it cannot check: {bad}")
        await self._skipped(trigger_id, "invalid_condition", condition=bad)
        reason = skip_reason("invalid_condition", condition=bad)
        await self._announce_run(ts, self._record_run(ts, "skipped", reason=reason))

    # --- Status / API ---

    def list_triggers(self) -> list[dict[str, Any]]:
        """Return info about all loaded triggers for the API."""
        result = []
        for ts in self._triggers.values():
            t = ts.trigger
            result.append({
                "id": t.get("id"),
                "type": t.get("type"),
                "enabled": t.get("enabled", True),
                "macro_id": ts.macro_id,
                "macro_name": ts.macro_name,
                # When it last started its macro (a refused fire does not move it).
                "last_fired": ts.last_fired if ts.last_fired > 0 else None,
                # How the last fire ended (LastRun). `last_fired` alone cannot
                # say: it moves as the macro starts, so a trigger that errors
                # every time carries a fresh timestamp and reads as healthy.
                **_last_run_fields(ts.last_run),
                "has_pending_delay": ts.delay_task is not None and not ts.delay_task.done() if ts.delay_task else False,
                "has_pending_debounce": ts.debounce_task is not None and not ts.debounce_task.done() if ts.debounce_task else False,
            })
        return result

    async def test_trigger(self, trigger_id: str) -> FireNowEnd | None:
        """Fire a trigger's macro immediately, bypassing conditions, with the
        context the trigger can supply (``trigger_context.fire_now``).

        Returns how the run ended, the macro engine's ``RunEnd`` —
        ``completed``, ``failed``, ``cancelled``, ``skipped`` with the reason
        the macro refused it, or ``running`` when it is still going after the
        operator wait — with the sentence saying what the macro was handed,
        and ``None`` when there is nothing to fire, which is what the doors
        answer 404 off. It said ``fired`` for a macro whose every step
        failed, which is the same lie the macro door used to tell.
        """
        ts = self._triggers.get(trigger_id)
        if not ts:
            return None
        fired = fire_now(ts.trigger, self.state)
        # Emit trigger.fired so the Macro editor flashes the trigger card the same
        # as a real fire — this button is the primary "test automation" affordance.
        # The only listener forwards it to WS clients; deliberately no cooldown /
        # last_fired / depth bookkeeping so a manual test stays side-effect-free.
        # The outcome is deliberately not recorded on the trigger either: this
        # is the door somebody presses while debugging, and writing to the
        # record would erase the failure they opened the IDE to look at. They
        # get the answer in the response instead.
        await self.events.emit(
            "trigger.fired",
            {
                "trigger_id": trigger_id,
                "macro_id": ts.macro_id,
                "macro_name": ts.macro_name,
                "trigger_type": "test",
            },
        )
        try:
            # Detached, like the macro run button beside it: this is an
            # OPERATOR door with a socket to lose, and awaiting the run inline
            # meant a `wait_until` with no timeout — the documented shape for
            # "wait for the projector" — held the request until the socket
            # died. The macro keeps running either way.
            end = await self.macros.execute_detached(ts.macro_id, fired.context)
        except ValueError:
            log.warning(f"Trigger {trigger_id} test: macro '{ts.macro_id}' not found")
            return None
        await self.events.emit(
            "trigger.completed",
            {
                "trigger_id": trigger_id,
                "macro_id": ts.macro_id,
                "macro_name": ts.macro_name,
                "trigger_type": "test",
                "outcome": end.outcome,
            },
        )
        return FireNowEnd(end, fired.fired_with)
