"""
OpenAVC Cloud — Agent-side alert rule evaluation.

Subscribes to the StateStore for state changes, evaluates alert rules
(pushed from the cloud), and sends alert/alert_resolved messages when
conditions are met or cleared. System resource alerts (disk, memory, CPU)
are managed as cloud-configurable rules, not hardcoded thresholds.

What a reading does to a threshold or pattern rule's alert is the monitor
rule's answer (``core/monitors.alert_answer``), which asks the comparison
rule's equality itself (``core/condition_eval``); this module owns when a
rule is judged, its hold, and what is sent.

It runs across connections, judging while the connection is down, and holds
what it raises in its outbox (``cloud/alert_outbox.py``) until the cloud
acknowledges it; ``connected`` is each connection's work. A host reading the
heartbeat writes stops with the connection, so its armed hold waits for it.
An alert somebody marked resolved in the cloud (``alert_forget``) is
forgotten and its rule judged again at once (``forget``). A key the cloud
never gets (``state_relay.is_cloud_excluded_key``) is judged on no path: a
change, the sweep on connect, or a judgement again. An absence rule is judged
on the tick, on when each device was last heard from (``alert_absence.py``).
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Callable
from fnmatch import fnmatch
from typing import Any, TYPE_CHECKING

from openavc.cloud.alert_absence import PRESENCE_PROPS, LastHeard, Reports
from openavc.cloud.alert_outbox import AlertOutbox
from openavc.cloud.alert_quiet import QuietDevices
from openavc.cloud.alert_rule_shapes import (
    CONDITION_RULES, condition_problem, duration_of, matches_key_prefix, prefix_of,
    swept_key, timeout_of,
)
from openavc.cloud.protocol import (
    ALERT, ALERT_FORGET, ALERT_RESOLVED, BUILTIN_ALERT_KEYS, MONITORS, RESOLVED_READING_REMOVED,
    RESOLVED_RECOVERED, RESOLVED_RULE_REMOVED, ProtocolError, build_active_alerts_payload,
    build_alert_payload, build_alert_resolved_payload, build_monitors_payload, read_as,
)
from openavc.cloud.state_relay import cloud_state_value, is_cloud_excluded_key
from openavc.core.device_presence import DISABLED
from openavc.core.monitors import (
    RAISE, CLEAR, alert_answer, alert_operator, compile_alert_rules, monitor_reading, value_words,
)
from openavc.utils.background import in_background
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.cloud.agent import CloudAgent
    from openavc.core.device_pause import HeldPause
    from openavc.core.state_store import StateStore
    from openavc.core.event_bus import EventBus

log = get_logger(__name__)


class AlertMonitor:
    """
    Evaluates alert rules against local state and fires alerts upstream.

    All rules (including system resource alerts) are received from the cloud
    via the ``cloud.alert_rules_update`` event and are fully configurable
    from the cloud portal.
    """

    def __init__(
        self,
        agent: CloudAgent,
        state: StateStore,
        events: EventBus,
        monitors_provider: Callable[[], list[dict[str, Any]]] | None = None,
    ):
        self._agent = agent
        self._state = state
        self._events = events
        # The devices left alone: away on purpose (cloud/alert_quiet.py).
        self._quiet = QuietDevices(state)
        # Reads the project's monitor list. A callable rather than the project
        # itself because the project is replaced wholesale on every save, and
        # this must always see the one that is running.
        self._monitors_provider = monitors_provider

        # Custom rules from cloud (list of dicts, keyed by "id")
        self._rules: list[dict[str, Any]] = []

        # Rules compiled from the project's monitor list. Kept SEPARATE from
        # the cloud's on purpose: a cloud push replaces its own set wholesale,
        # and folding these in would mean every push silently deleted what the
        # project declared. Two sources, one evaluator, neither editing the
        # other's rows.
        self._project_rules: list[dict[str, Any]] = []
        self._project_handler_id: Any = None

        # Active alerts: alert_key -> agent_alert_id
        # Tracks what's currently firing to avoid re-firing and to auto-resolve.
        #
        # In memory, and deliberately: what is firing is a fact about the
        # readings this instance can see right now, and after a restart it can
        # see them again within a poll. Persisting it would preserve a claim
        # about a room from before the process that made it — a projector
        # swapped overnight would come back "still failing".
        #
        # But the CLOUD's copy outlives the restart, and it has no way to learn
        # that this dict is empty: a resolve is only ever sent for a key found
        # here, so an alert raised before a restart could never be cleared by
        # anybody. That is what _send_active_alert_set closes, on every connect.
        self._active_alerts: dict[str, str] = {}

        # Pattern rule timers: alert_key -> when it first matched (monotonic, like
        # every wait here: a clock put right after a start is no time passing)
        self._pattern_timers: dict[str, float] = {}

        # When each device was last heard from, for absence rules
        self._heard = LastHeard()

        # What it raised and the cloud has not acknowledged (the one holder);
        # the set of open alerts is read as it goes.
        self._outbox = AlertOutbox(
            lambda: build_active_alerts_payload(sorted(self._active_alerts.values())))

        # Subsystem state
        self._sub_id: str | None = None
        self._rules_handler_id: Any = None
        self._check_task: asyncio.Task | None = None
        self._send_task: asyncio.Task | None = None
        self._running = False

    @property
    def running(self) -> bool:
        """Whether it is judging readings (alerts are on)."""
        return self._running

    @property
    def outbox(self) -> AlertOutbox:
        """What it holds; the agent hands it every ack, not_taken and connection end."""
        return self._outbox

    async def start(self) -> None:
        """Start judging readings, once while alerts are on, across connections."""
        if self._running:
            return

        self._running = True
        self._sub_id = self._state.subscribe("*", self._on_state_change)
        self._rules_handler_id = self._events.on(
            "cloud.alert_rules_update", self._on_rules_update_sync
        )
        # A monitor is declared in the project, so it changes when the project
        # does -- not on the daily snapshot, which is up to 24 hours stale and
        # would make "tag it and see it" a lie.
        self._project_handler_id = self._events.on(
            "system.project.reloaded", self._on_project_applied_sync
        )
        self._check_task = in_background(
            self._periodic_check_loop(), log, "Alert monitor: the periodic check stopped",
        )
        self._send_task = in_background(self._send_loop(), log, "Alert monitor: sending stopped")
        self._reload_project_rules()
        if not self._rules and not self._project_rules:
            log.info("Alert monitor: started (no rules loaded, waiting for cloud push)")
        else:
            log.info(
                "Alert monitor: started with %d cloud rule(s) and %d from the project",
                len(self._rules), len(self._project_rules),
            )

    def connected(self) -> None:
        """A connection's work: the manifest, the sweep of both rule sets, what
        was held, and the set of open alerts last. The sweep comes BEFORE the
        set, or the cloud resolves a fault that is still happening."""
        self._queue_send(MONITORS, build_monitors_payload(self._read_monitors()))
        self._restart_host_holds(time.monotonic())
        self._reload_project_rules()
        self._raise_what_is_already_wrong(self._rules)
        self._send_active_alert_set()

    def _restart_host_holds(self, now: float) -> None:
        """A hold armed on a host reading measures from the reconnect: the
        reading is the one from before the outage until a heartbeat writes it."""
        for alert_key in self._pattern_timers:
            if alert_key.split(":", 2)[-1] in BUILTIN_ALERT_KEYS:
                self._pattern_timers[alert_key] = now

    async def stop(self) -> None:
        """Stop (alerts off, or the agent stops): drop what is held, forgetting
        an alert the cloud never had so it is raised again once they are on."""
        self._running = False
        self._forget(self._outbox.clear())

        if self._sub_id:
            self._state.unsubscribe(self._sub_id)
            self._sub_id = None

        if self._rules_handler_id is not None:
            self._events.off(self._rules_handler_id)
            self._rules_handler_id = None

        if self._project_handler_id is not None:
            self._events.off(self._project_handler_id)
            self._project_handler_id = None

        for task in [self._check_task, self._send_task]:
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        self._check_task = None
        self._send_task = None
        log.info("Alert monitor: stopped")

    # --- Reconciliation on connect ---

    def _raise_what_is_already_wrong(self, rules: list[dict[str, Any]]) -> None:
        """Evaluate these rules against the state as it stands, now.

        Everything else here is edge-triggered: a rule is evaluated when its key
        CHANGES, and ``StateStore.set`` notifies nobody when the value it is
        handed is the one already stored. A reading that is wrong and stays
        wrong therefore produces exactly one evaluation, at the moment it went
        wrong — and a process that was not running for that moment never sees
        it.

        Two things need this and one of them is new. A rule authored (or pushed)
        while a reading is already outside it used to sit there doing nothing
        until the value happened to move. And a restart now clears the room's
        open alerts from the cloud (`_send_active_alert_set`), so without this
        a fault that survives a reboot would be resolved and never raised
        again — a room reading fine while the projector is still cooking. That
        would be a worse bug than the one the reconciliation fixes, which is why
        the two land together.

        Absence rules are deliberately not swept: "nothing has been heard from
        this device" is measured from when this process started hearing things,
        and the periodic loop already owns that clock. A presence key of a
        device away on purpose is not judged here either, as when it changes.
        """
        for rule in rules:
            pattern = swept_key(rule)
            if pattern is None:
                continue
            for key, value in self._state.get_matching(pattern).items():
                if not self._quiet_presence_key(key):
                    self._evaluate_rule(rule, key, value)

    def _send_active_alert_set(self) -> None:
        """Tell the cloud everything this instance has firing, right now.

        Sent on every connect, because that is every point at which the two
        sides can have drifted apart. The drift that matters is a restart: this
        instance's record of what is firing is in memory, a resolve is only ever
        sent for something in it, so an alert raised before a restart has
        nothing left in the world that could clear it. It sits in the portal
        amber forever, and the next reboot adds another one beside it.

        The list is what is firing, not what changed — the cloud resolves what
        it still holds open and this does not name. So the empty list a restarted
        instance sends is the whole point of the message, not a degenerate case
        of it: it says "nothing is wrong in this room".

        What makes that safe is `_raise_what_is_already_wrong` having run first:
        anything still outside its limits has been re-raised by then and IS
        named here, so a room whose fault survived the reboot comes back with
        one alert rather than none.
        """
        self._outbox.active_set()

    # --- State Change Handler (synchronous) ---

    def _on_state_change(
        self, key: str, old_value: Any, new_value: Any, source: str
    ) -> None:
        """Synchronous callback from StateStore. Evaluates threshold/pattern rules."""
        if is_cloud_excluded_key(key):
            return

        if key.startswith("device."):
            self._follow_device(key, old_value, new_value)

        self._evaluate(key, new_value)

    def _follow_device(self, key: str, old_value: Any, new_value: Any) -> None:
        """What a change to a device's key says about the device itself: that
        it was heard from, that its quiet ended, or that it is gone."""
        parts = key.split(".")
        # The device's quiet just ended (it woke, a restart window ended,
        # a pause was lifted and the dial has its answer): its presence
        # keys are judged again with the values they hold, so a wake that
        # fails alerts on the real fault though `connected` did not change.
        quiet_ended = self._quiet.quiet_ended(parts, old_value, new_value)
        if quiet_ended:
            self._judge_when_settled(parts[1])
        if new_value is not None or self._state.has(key):
            self._heard.changed(
                parts, new_value, excused=quiet_ended or self._quiet_presence_key(key),
            )
        elif parts[2:] == ["connected"]:
            self._device_gone(parts[1])

    def _device_gone(self, device_id: str) -> None:
        """The device was deleted, or taken down to be set up again: it is not
        one that went quiet, so its absence alerts close."""
        self._heard.forget(device_id)
        for rule in self._all_rules():
            if rule.get("rule_type") == "absence":
                self._close(f"rule:{rule['id']}:{device_id}", RESOLVED_READING_REMOVED)

    def _close(self, alert_key: str, reason: str) -> None:
        """Close an alert, if it is open, saying why."""
        resolved_id = self._active_alerts.pop(alert_key, None)
        if resolved_id is not None:
            self._queue_send(ALERT_RESOLVED, build_alert_resolved_payload(resolved_id, reason=reason))

    def _evaluate(self, key: str, value: Any) -> None:
        """Evaluate threshold and pattern rules for one key. Two sources (the
        cloud's fleet-wide rules and the project's own monitors), one
        evaluator. A presence key of a quiet device disarms instead."""
        quiet = self._quiet_presence_key(key)
        for rule in self._all_rules():
            if not rule.get("enabled", True):
                continue
            if quiet:
                self._pattern_timers.pop(f"rule:{rule.get('id')}:{key}", None)
                continue
            self._evaluate_rule(rule, key, value)

    def _evaluate_rule(self, rule: dict[str, Any], key: str, value: Any) -> None:
        """One threshold or pattern rule against one key, as the monitor rule answers
        (``core/monitors.alert_answer``): a reading that holds the condition raises the alert,
        or arms its hold; one that is back, or that the rule cannot judge, closes an open alert
        (as reading_removed, not a repair, once the store holds no such key: a device deleted or
        edited); one inside a threshold's resolve band keeps it open. Anything but a raise
        starts an armed hold again. A key the cloud never gets
        (``state_relay.is_cloud_excluded_key``) is never judged, on any path."""
        if rule.get("rule_type", "") not in CONDITION_RULES or is_cloud_excluded_key(key):
            return
        if not fnmatch(key, rule.get("condition", {}).get("key", "")):
            return
        alert_key = f"rule:{rule['id']}:{key}"
        answer = alert_answer(rule, value)
        if answer == RAISE:
            self._raise(rule, key, value, alert_key)
            return
        self._pattern_timers.pop(alert_key, None)
        if answer == CLEAR:
            self._close(alert_key, RESOLVED_RECOVERED if self._state.has(key) else RESOLVED_READING_REMOVED)

    def _raise(self, rule: dict[str, Any], key: str, value: Any, alert_key: str) -> None:
        """Raise a rule's alert on ``key``, or arm its hold.

        An optional ``duration_seconds`` means the reading has to stay wrong
        that long before anybody is told: a projector that is off is correct
        at 3am and a problem ten minutes into a lecture, and the difference is
        time, not the value. The periodic loop fires a hold once it has held.
        No duration means immediately, and immediately must not mean "within
        the next 30 seconds, when the loop next ticks".
        """
        if alert_key in self._active_alerts:
            return
        if duration_of(rule) > 0:
            self._pattern_timers.setdefault(alert_key, time.monotonic())
            return
        self._pattern_timers.pop(alert_key, None)
        self._queue_send(ALERT, self._condition_alert(rule, key, value, 0))

    # --- Quiet devices ---

    def read_pauses_from(self, pauses: Callable[[str], HeldPause | None]) -> None:
        """Ask ``pauses`` (the device manager's ``pause_held``) how long a
        device has been paused: a pause is away on purpose for an hour, and
        an alert past it names it."""
        self._quiet.read_pauses_from(pauses)

    def read_reports_from(self, reports: Reports) -> None:
        """Ask ``reports`` (the device manager's ``last_report``) when a
        device's driver last wrote a reading, one that did not change included."""
        self._heard.read_reports_from(reports)

    def _quiet_device(self, device_id: str) -> bool:
        """True while the device is away on purpose, as its presence word
        says (core/device_presence.py ``on_purpose``): asleep after a command
        declaring sleeps_device, inside a commanded restart (or the wake that
        follows a sleep), or paused by Live Test or a device audit, for an
        hour; and while the dial that ends one has no answer yet
        (cloud/alert_quiet.py). Nothing is wrong, so nobody is told. The word
        is written in the same batch as ``connected``, so a drop is judged
        with the word that goes with it."""
        return self._quiet.quiet(device_id)

    def _quiet_presence_key(self, key: str) -> bool:
        """True for a presence key (the device's or a child's) of a quiet device."""
        parts = key.split(".")
        if len(parts) < 3 or parts[0] != "device" or parts[-1] not in PRESENCE_PROPS:
            return False
        return self._quiet_device(parts[1])

    def _judge_when_settled(self, device_id: str) -> None:
        """Judge the device's presence keys again once the write that ended
        its quiet has settled: a driver writes its children's ``online``
        right after its own ``connected`` (drivers/child_entities.py
        ``_children_follow_parent``), so a device back from a pause is judged
        with its children back too. Outside a running loop, at once."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._evaluate_presence(device_id)
            return
        loop.call_soon(self._evaluate_presence, device_id)

    def _judge_what_is_due(self, now: float) -> None:
        """Judge again the devices whose quiet ended with no write to say so
        (cloud/alert_quiet.py ``due``)."""
        for device_id in self._quiet.due(now):
            self._evaluate_presence(device_id)

    def _evaluate_presence(self, device_id: str) -> None:
        """Judge every presence key of one device again, with its current value."""
        try:
            current = self._state.get_matching(f"device.{device_id}.*")
        except Exception:  # noqa: BLE001 - a monitor must never break a state write
            log.debug("Could not read %s's presence keys", device_id, exc_info=True)
            return
        for key, value in current.items():
            if key.split(".")[-1] in PRESENCE_PROPS:
                self._evaluate(key, value)

    # --- Rule Evaluation ---

    def _all_rules(self) -> list[dict[str, Any]]:
        """Every rule this instance evaluates, from both sources."""
        return self._rules + self._project_rules

    def _condition_alert(
        self, rule: dict, key: str, value: Any, duration: float,
    ) -> dict[str, Any]:
        """Register a threshold or pattern rule's alert as active and build
        its payload."""
        if rule.get("rule_type") == "threshold":
            return self._threshold_alert(rule, key, value)
        return self._pattern_alert(rule, key, value, duration)

    def _threshold_alert(self, rule: dict, key: str, value: Any) -> dict[str, Any]:
        """Register a threshold alert as active and build its payload."""
        operator = alert_operator(rule)
        threshold = rule.get("condition", {}).get("value")
        # A list (an "is one of") is named as the portal's form writes it.
        named = ", ".join(map(value_words, threshold)) if isinstance(threshold, list) else value_words(threshold)
        alert_key = f"rule:{rule['id']}:{key}"
        alert_id = str(uuid.uuid4())
        self._active_alerts[alert_key] = alert_id
        value = cloud_state_value(key, value)
        device_id = _extract_device_id(key)
        message, detail = self._quiet.naming_the_pause(
            device_id,
            f"{rule['name']}: {key} {operator} {named} (current: {_reads_as(rule, value)})",
            {"rule_id": rule["id"], "key": key, "value": value, "threshold": threshold},
        )
        return build_alert_payload(
            alert_id=alert_id,
            rule_id=rule["id"],
            severity=rule.get("severity", "warning"),
            category=rule.get("category", "device"),
            device_id=device_id,
            message=_clip_message(message),
            detail=detail,
        )

    def _pattern_alert(
        self, rule: dict, key: str, value: Any, duration: float
    ) -> dict[str, Any]:
        """Register a pattern alert as active and build its payload."""
        alert_key = f"rule:{rule['id']}:{key}"
        alert_id = str(uuid.uuid4())
        self._active_alerts[alert_key] = alert_id
        value = cloud_state_value(key, value)
        held = f" for {duration:g}s" if duration else ""
        device_id = _extract_device_id(key)
        message, detail = self._quiet.naming_the_pause(
            device_id,
            f"{rule['name']}: {key} is {_reads_as(rule, value)}{held}",
            {"rule_id": rule["id"], "key": key, "value": value, "duration_seconds": duration},
        )
        return build_alert_payload(
            alert_id=alert_id,
            rule_id=rule["id"],
            severity=rule.get("severity", "warning"),
            category=rule.get("category", "device"),
            device_id=device_id,
            message=_clip_message(message),
            detail=detail,
        )

    # --- Periodic Check Loop ---

    async def _periodic_check_loop(self) -> None:
        """Runs every 30 seconds. Checks pattern durations and absence rules."""
        while self._running:
            try:
                await asyncio.sleep(30)
                await self._run_periodic_checks(time.monotonic())
            except asyncio.CancelledError:
                return
            except Exception:
                # A send failure (e.g. ConnectionClosed) or any other error
                # during a tick must not kill the loop — that would silently
                # stop ALL pattern-duration and device-absence evaluation for
                # the rest of this connection's life. Log and keep ticking.
                log.exception("Alert monitor: periodic check iteration failed")

    async def _run_periodic_checks(self, now: float) -> None:
        """Run one iteration of the periodic checks.

        Split out from `_periodic_check_loop` so tests can drive a single
        evaluation without waiting on the 30-second sleep.
        """
        self._judge_what_is_due(now)
        self._fire_what_has_held(now)

        heard = self._heard.times()
        for rule in self._all_rules():
            if rule.get("rule_type") == "absence" and rule.get("enabled", True):
                self._check_absence(rule, heard, now)

    def _fire_what_has_held(self, now: float) -> None:
        """Raise each armed hold once it has held long enough."""
        for alert_key, start_time in list(self._pattern_timers.items()):
            if alert_key in self._active_alerts:
                continue  # Already fired

            rule = self._find_rule_from_key(alert_key)
            if not rule:
                self._pattern_timers.pop(alert_key, None)
                continue

            duration = duration_of(rule)
            if now - start_time < duration:
                continue

            # The value is read LIVE rather than remembered from arming time,
            # so the alert states what is true when it is sent.
            key = alert_key.split(":", 2)[-1]
            if self._quiet_presence_key(key):
                self._pattern_timers.pop(alert_key, None)
                continue
            if key in BUILTIN_ALERT_KEYS and not self._agent.connected:
                continue  # the heartbeat writes it: stale until the connection is back
            value = self._state.get(key)
            self._queue_send(ALERT, self._condition_alert(rule, key, value, duration))

    def _check_absence(self, rule: dict[str, Any], heard: dict[str, float], now: float) -> None:
        """Raise or resolve one absence rule's alert for each device it watches."""
        threshold_secs = timeout_of(rule)
        if threshold_secs is None:
            return
        key_prefix = prefix_of(rule)
        for device_id, last_time in heard.items():
            if self._watches(key_prefix, device_id):
                self._judge_absence(rule, device_id, now - last_time, threshold_secs)

    def _watches(self, key_prefix: str, device_id: str) -> bool:
        """Whether an absence rule on ``key_prefix`` watches this device: one it
        matches (``matches_key_prefix``) that is neither away on purpose nor
        turned off in the project."""
        if self._state.get(f"device.{device_id}.presence") == DISABLED or self._quiet_device(device_id):
            return False
        return matches_key_prefix(f"device.{device_id}", key_prefix)

    def _judge_absence(
        self, rule: dict[str, Any], device_id: str, quiet_for: float, threshold_secs: float,
    ) -> None:
        """Raise a device's alert past the timeout, or resolve it once back in time."""
        alert_key = f"rule:{rule['id']}:{device_id}"
        if quiet_for <= threshold_secs:
            self._close(alert_key, RESOLVED_RECOVERED)
        elif alert_key not in self._active_alerts:
            self._queue_send(ALERT, self._absence_alert(
                rule, device_id, int(quiet_for), threshold_secs,
            ))

    def _absence_alert(
        self, rule: dict, device_id: str, elapsed: int, threshold_secs: Any,
    ) -> dict[str, Any]:
        """Register an absence alert as active and build its payload."""
        alert_id = str(uuid.uuid4())
        self._active_alerts[f"rule:{rule['id']}:{device_id}"] = alert_id
        message, detail = self._quiet.naming_the_pause(
            device_id,
            f"{rule['name']}: {device_id} not reporting for {elapsed}s",
            {"rule_id": rule["id"], "threshold_seconds": threshold_secs},
        )
        return build_alert_payload(
            alert_id=alert_id,
            rule_id=rule["id"],
            severity=rule.get("severity", "warning"),
            category="device",
            device_id=device_id,
            message=_clip_message(message),
            detail=detail,
        )

    # --- Send Loop (sends what the outbox has due) ---

    async def _send_loop(self) -> None:
        """Every second, send what the outbox has due."""
        try:
            while self._running:
                await asyncio.sleep(1)
                await self._drain()
        except asyncio.CancelledError:
            return

    async def _drain(self) -> None:
        """Send what is due; forget an alert dropped as too large to send."""
        self._forget(await self._outbox.send(self._agent.send_owned))

    def _forget(self, alert_ids: list[str]) -> None:
        """Forget that these alerts are open, so their readings raise them again."""
        for alert_key, open_id in list(self._active_alerts.items()):
            if open_id in alert_ids:
                del self._active_alerts[alert_key]

    # --- A person's resolve (alert_forget) ---

    def forget(self, alert_ids: list[str]) -> None:
        """Somebody in the cloud marked these alerts resolved.

        Each one still open here is forgotten, with its armed hold and what
        the outbox holds of it (the cloud has it already), and its rule is
        judged again at once against the reading as it stands: a reading
        still outside the rule raises a new alert, under a new id, and a hold
        starts again. Judged now because the state store tells the monitor
        only of a change, so a reading that stays wrong would never be judged
        again. An absence rule is judged at the next periodic check. An id
        not open here (already cleared, or never this monitor's) changes
        nothing."""
        named = set(alert_ids)
        for alert_key, open_id in list(self._active_alerts.items()):
            if open_id not in named:
                continue
            del self._active_alerts[alert_key]
            self._pattern_timers.pop(alert_key, None)
            self._outbox.drop(open_id)
            log.info("Alert monitor: alert %s was marked resolved in OpenAVC Cloud; judging it again", open_id)
            self._judge_again(alert_key)

    def _judge_again(self, alert_key: str) -> None:
        """Judge a threshold or pattern rule's key again with its current value,
        through the same guards as a change (the rule enabled, a quiet device
        left alone)."""
        rule = self._find_rule_from_key(alert_key)
        if rule is None or rule.get("rule_type", "") not in CONDITION_RULES:
            return
        key = alert_key.split(":", 2)[-1]
        self._evaluate(key, self._state.get(key))

    # --- Rules Update ---

    def _on_rules_update_sync(self, event: str, data: Any) -> None:
        """Handle rules pushed from cloud (may be called sync or async)."""
        if isinstance(data, dict):
            raw_rules = data.get("rules", [])
        else:
            raw_rules = []

        self._rules = self._swap_rules(self._rules, raw_rules)
        # The push lands milliseconds after connect, so a rule that arrives here
        # missed the sweep in start(). Nothing else would evaluate it until its
        # key next changed.
        self._raise_what_is_already_wrong(self._rules)
        log.info("Alert monitor: updated to %d cloud rule(s)", len(self._rules))

    def _swap_rules(
        self, old: list[dict[str, Any]], raw_new: Any
    ) -> list[dict[str, Any]]:
        """Replace one source's rule set, clearing what its removed rules left.

        Both sources go through here — the cloud's push and the project's
        monitor list — so a rule that goes away resolves its firing alert and
        drops its armed timer the same way whichever door removed it. A rule
        deleted while its alert was still open would otherwise sit in the
        portal forever with nothing left that could ever resolve it.

        The resolve says ``rule_removed`` rather than the default, and that is
        the whole point of the reason field: nothing happened in the room. The
        cloud counts a recovery's span as the time a fault took to fix, on a
        report an integrator hands a client, so a tidied rule used to read as a
        repair of however long the rule had been sitting there.
        """
        rules = self._sanitize_rules(raw_new)

        # Safe now that _sanitize_rules guarantees every stored/incoming rule
        # is a dict with a string "id": a malformed rule used to raise KeyError
        # here, BEFORE self._rules was reassigned, and the event bus swallowed
        # it — silently dropping the whole update and keeping the stale rule set.
        deleted_ids = {r["id"] for r in old} - {r["id"] for r in rules}

        for alert_key in list(self._active_alerts.keys()):
            parts = alert_key.split(":")
            if len(parts) >= 2 and parts[0] == "rule" and parts[1] in deleted_ids:
                resolved_id = self._active_alerts.pop(alert_key)
                self._queue_send(ALERT_RESOLVED, build_alert_resolved_payload(
                    resolved_id, reason=RESOLVED_RULE_REMOVED,
                ))

        for alert_key in list(self._pattern_timers.keys()):
            parts = alert_key.split(":")
            if len(parts) >= 2 and parts[0] == "rule" and parts[1] in deleted_ids:
                self._pattern_timers.pop(alert_key, None)

        return rules

    # --- Project monitors ---

    def _read_monitors(self) -> list[dict[str, Any]]:
        """The project's monitor list, or nothing if there is no provider."""
        if self._monitors_provider is None:
            return []
        try:
            monitors = self._monitors_provider()
        except Exception:
            log.exception("Alert monitor: could not read the project's monitors")
            return []
        return [m for m in monitors if isinstance(m, dict)]

    def _reload_project_rules(self) -> None:
        """Recompile what the project declares, and swap it in."""
        compiled = compile_alert_rules(self._read_monitors())
        self._project_rules = self._swap_rules(self._project_rules, compiled)
        # Tagging a reading whose value is already outside the limits just typed
        # is the commonest way to author one, and it fired nothing until the
        # value next moved. This is also what covers the project half on
        # connect, since start() calls straight through here.
        self._raise_what_is_already_wrong(self._project_rules)

    def _on_project_applied_sync(self, event: str, data: Any) -> None:
        """The project changed: recompile its limits and re-send the manifest.

        The manifest is what lets the cloud card draw a tile at all, so it must
        ride the project change rather than the daily snapshot — "tag it and see
        it" is the whole experience, and a 24-hour wait is not that.
        """
        if not self._running:
            return
        self._reload_project_rules()
        self._queue_send(MONITORS, build_monitors_payload(self._read_monitors()))

    # --- Helpers ---

    def _sanitize_rules(self, rules: Any) -> list[dict[str, Any]]:
        """Filter cloud-pushed rules down to a safe, well-formed set.

        Drops anything that isn't a dict or is missing a usable string ``id``
        (the evaluation paths index ``rule['id']`` / ``rule['name']`` directly,
        so a malformed rule would otherwise crash rule processing). Also drops
        a ``matches`` rule whose regex is invalid or prone to catastrophic
        backtracking — that regex runs synchronously on the event loop on every
        state change, so a ReDoS pattern pushed as a rule value would stall
        device control, the receive loop, and heartbeats; and a threshold or
        pattern rule holding an operator the monitor rule does not know
        (``core/monitors.ALERT_OPERATORS``), which could never fire. A missing
        ``name`` falls back to the id. Dropped rules are logged, not silently
        ignored.
        """
        valid: list[dict[str, Any]] = []
        for rule in rules if isinstance(rules, list) else []:
            if not isinstance(rule, dict):
                log.warning("Alert monitor: dropping non-dict rule: %r", rule)
                continue
            rule_id = rule.get("id")
            if not isinstance(rule_id, str) or not rule_id:
                log.warning(
                    "Alert monitor: dropping rule with missing/invalid id: %r", rule
                )
                continue
            err = condition_problem(rule_id, rule)
            if err:
                log.warning("Alert monitor: dropping rule %s — %s", rule_id, err)
                continue
            if not rule.get("name"):
                rule = {**rule, "name": rule_id}
            valid.append(rule)
        return valid

    def _queue_send(self, msg_type: str, payload: dict[str, Any]) -> None:
        """Hand a built message to the outbox, which holds it until the cloud
        acknowledges it (safe from sync code).

        **The payload is BUILT by the caller, here, at the moment it observed
        the thing — never later by the send loop.** That is what makes the
        ``fired_at`` / ``resolved_at`` stamps on an alert mean anything: the
        outbox holds a message for at least a second, and across a whole
        outage, so a payload assembled at send time would carry the delay as
        part of the fault. Pass a built payload, not the ingredients for one.
        """
        self._forget(self._outbox.hold(msg_type, payload))

    def _find_rule_from_key(self, alert_key: str) -> dict | None:
        """Extract rule ID from alert_key and look up the rule."""
        parts = alert_key.split(":")
        if len(parts) < 2 or parts[0] != "rule":
            return None
        rule_id = parts[1]
        for r in self._all_rules():
            if r.get("id") == rule_id:
                return r
        return None


# --- Module-level helpers ---

# The cloud stores alert messages in a String(2000) column. An over-length
# message (e.g. a device reporting a long string state into a matched key)
# makes PostgreSQL reject the insert (error 22001) and silently drops the
# alert — it passes on SQLite but fails in production. Clip before sending.
_MAX_MESSAGE_LEN = 2000


def _reads_as(rule: dict, value: Any) -> str:
    """The value as a person reads it, for a rule that carries a declaration.

    A project monitor compiles with a ``display`` block (unit, decimals, the
    author's words), so the sentence on somebody's phone quotes the same string
    the Dashboard tile and the cloud health card show. One declaration stands
    behind all three surfaces, and it has to hold in the words as well as in
    the verdict.

    A rule pushed from the portal has no declaration behind it and renders
    exactly as it always did. ``detail["value"]`` stays the reading unformatted
    either way: that is data for the cloud, not a sentence for a person. Both
    carry the value as the cloud may see it (``cloud_state_value``): an address
    holding a login has its password shown as ``***``.
    """
    display = rule.get("display")
    if not isinstance(display, dict):
        return str(value)
    return monitor_reading(display, value)


def _clip_message(message: str) -> str:
    """Truncate an alert message to the cloud's column limit."""
    if len(message) <= _MAX_MESSAGE_LEN:
        return message
    return message[: _MAX_MESSAGE_LEN - 1] + "…"


def read_alert_forget(msg: dict[str, Any]) -> list[str]:
    """The alert ids an ``alert_forget`` names: its strings, in order.
    Raises ProtocolError for one whose ``alert_ids`` is not a list."""
    named = read_as(ALERT_FORGET, msg)["alert_ids"]
    if not isinstance(named, list):
        raise ProtocolError(f"alert_forget's alert_ids is {type(named).__name__}, not a list")
    return [a for a in named if isinstance(a, str) and a]


def _extract_device_id(key: str) -> str | None:
    """Extract device ID from a state key like 'device.projector1.power'."""
    parts = key.split(".")
    if len(parts) >= 2 and parts[0] == "device":
        return parts[1]
    return None
