"""
OpenAVC StateStore — centralized reactive key-value store.

The single source of truth for all system state. Every device property,
user variable, and UI element value lives here.

Keys follow a namespace convention:
    device.<device_id>.<property>    — e.g., "device.projector1.power"
    var.<variable_id>                — e.g., "var.room_active"
    ui.<element_id>.<property>       — e.g., "ui.vol_slider.visible"
    system.<property>                — e.g., "system.version"
    plugin.<plugin_id>.<property>    — e.g., "plugin.streamdeck.connected"
    isc.<instance_id>.<key>          — remote instance state

All values are Python primitives: str, int, float, bool, None.
No nested objects — flat key-value only.

Subscription dispatch uses a prefix-index so wildcard listeners (cloud
relay, ISC, alert monitor) do not pay an fnmatch cost per key. Patterns
are bucketed at subscribe time:

    "*"                  -> universal bucket
    "device.proj1.*"     -> prefix bucket keyed by "device.proj1."
    "var.room_active"    -> exact bucket
    "device.*.power"     -> glob fallback (fnmatch)

High-volume listeners that only need the aggregate delta can register
via ``subscribe_bulk(pattern, callback)``; the callback receives a list
of (key, old_value, new_value, source) tuples once per set/set_batch/
delete transaction, instead of one call per key.

A listener that returns a coroutine (an ``async def``) runs as a task after
the write returns, and so do each transaction's ``state.changed`` events. The
store holds every such task until it ends: ``flush_pending_events`` is THE
wait for the work a write has set off, which the engine's stop runs before
it saves the persistent variables and again as its last stage, bounded by
the stop's deadline (core/stop_stages.py).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import Counter, deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatch
from time import time
from typing import TYPE_CHECKING, Any, Callable

from openavc.utils.log_redaction import REDACTED
from openavc.utils.secret_audience import Exit
from openavc.utils.secret_exits import named_secret_state, state_value_as
from openavc.utils.background import failure_logger
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.core.event_bus import EventBus

log = get_logger(__name__)

_log_callback_failure = failure_logger(log, "State callback error")


def _loggable(key: str, value: Any) -> str:
    """A state value as the debug log shows it: as the log may carry it
    (``secret_exits.state_value_as``), a value under a credential's name as
    ``***`` and a stream address without its password. A username is shown,
    as it is in every other log line."""
    if named_secret_state(key, value):
        return REDACTED
    return repr(state_value_as(Exit.LOG, key, value))


@dataclass
class HistoryEntry:
    """Record of a single state change."""

    key: str
    old_value: Any
    new_value: Any
    source: str
    timestamp: float = field(default_factory=time)


@dataclass
class _Sub:
    """Internal subscription record."""

    sub_id: str
    pattern: str
    callback: Callable
    bulk: bool


def _listener_name(sub: _Sub) -> str:
    """The name an async listener's task carries, which a stop that cuts it
    off logs: whose code it is and the pattern it was subscribed to."""
    whose = getattr(sub.callback, "__qualname__", None) or repr(sub.callback)
    return f"{whose} on {sub.pattern!r}"


# The characters that make a subscription pattern a glob (fnmatch) rather than
# one key or a "prefix.*" namespace. Anything that has to be one concrete key
# (a variable's source_key, a config id that becomes part of a key) is checked
# against this set.
GLOB_CHARS = "*?["


def is_flat_primitive(value: Any) -> bool:
    """True if ``value`` satisfies the store's flat-primitive invariant.

    THE definition of the invariant — every entry door imports this one rather
    than re-typing the isinstance tuple, so a change here reaches all of them.

    The store holds only ``str``/``int``/``float``/``bool``/``None``. A nested
    ``dict``/``list`` (or any other object) breaks every downstream consumer:
    change detection (``old == value and type matches`` passes when the same
    mutable object is mutated in place, silently dropping the notification),
    condition evaluation, persistence, and ISC re-propagation all assume
    scalars. ``bool`` is intentionally accepted (it's an ``int`` subclass).
    """
    return value is None or isinstance(value, (str, int, float, bool))


def coerce_flat_primitive(value: Any) -> tuple[Any, bool]:
    """Coerce a value to the flat-primitive state invariant.

    A few write paths take author- or runtime-supplied values (variable
    ``source_map`` results, static ``state.set`` binding values) that the
    project schema types as ``Any``, so a list/dict could otherwise reach the
    store and break downstream consumers that assume primitives. Primitives
    pass through unchanged; anything else is flattened to a JSON string so it
    stays representable.

    Lives beside ``is_flat_primitive`` because it enforces the same invariant —
    a change to what counts as flat has to reach both.

    Returns ``(coerced_value, was_coerced)`` so callers can log with context.
    """
    if is_flat_primitive(value):
        return value, False
    try:
        return json.dumps(value, ensure_ascii=False), True
    except (TypeError, ValueError):
        return str(value), True


# The namespaces a state key may live under. A key outside them still *works*
# mechanically, but nothing routes it: the panel binds by namespace, the cloud
# relay and ISC filter by it, and persistence only knows about var.*. So an
# off-namespace key is always a typo, and the doors below reject it.
VALID_KEY_PREFIXES = ("device.", "var.", "ui.", "system.", "isc.", "plugin.")

# The subset an *unauthenticated* caller may write. Panel state.set exists for
# plugin iframes and panel-driven user variables. Writes to device/system/isc/ui
# keys (which would let a panel defeat trigger cooldowns, fool skip_if_offline
# guards, or pollute ISC mesh state) are rejected.
PANEL_WRITABLE_PREFIXES = ("var.", "plugin.")

# A namespace no door and no authored writer may write, and why. Something
# else owns every key under these prefixes, so a write lands, reports success,
# and then either disappears at the owner's next update or — worse — never
# does. Telling a caller "OK" for a write that will be discarded is bad; telling
# it "OK" for one that quietly replaces a fact the rest of the system reports is
# worse, because nothing ever puts it back.
#
# ``isc.*`` is the first kind: a mirror of another instance's state, gone at
# that instance's next update. ``system.*`` is the second: the platform sets
# these once (``system.version``, ``system.deployment_type``) or on its own
# schedule (update progress, cloud status, help requests), and the ones set at
# startup have no refresh to correct them — a write stands until the server
# restarts, and every panel label and cloud report bound to that key repeats it.
# The platform reads some of them back, too: a request whose
# ``system.help_state`` was overwritten while it went out never reads
# "unreachable" (``core/help_requests.py``).
#
# Both owners write through ``StateStore.set`` directly (``source="isc"`` /
# ``source="system"``), so refusing these costs the mesh and the platform
# nothing. ``device.*`` has the same owned shape and is deliberately NOT here: a
# driver owns those keys, but poking one by hand is how an integrator tests a
# binding against gear that is not on the bench yet; the script check and the
# macro lint say that the device's next report replaces the value
# (``DEVICE_WRITE_NOTE``).
DOOR_READONLY_PREFIXES = {
    "isc.": (
        "'{key}' mirrors state received from another OpenAVC system, so a "
        "write here would be replaced by that system's next update. To send a "
        "value to peers, set it under 'var.' and cover that key with a Shared "
        "State Pattern on the Inter-System page."
    ),
    "system.": (
        "'{key}' is set by OpenAVC itself: the version, the deployment type, "
        "update and cloud status, help requests. A write here is either "
        "replaced at the platform's next update or, for a key set only at "
        "startup, left standing until the server restarts, with every panel "
        "and report bound to it showing the wrong value meanwhile. Keep your "
        "own values under 'var.'."
    ),
}

#: What the script check and the macro lint say about a write to a device's
#: key, which is taken: the driver owns it and its next report replaces it.
DEVICE_WRITE_NOTE = (
    "'{key}' is reported by the device, so its next report replaces this value. "
    "To change the device, send it a command; to keep a value of your own, use "
    "a 'var.' key."
)

DEVICE_PREFIX = "device."


def platform_key_sentence(key: str) -> str | None:
    """Why ``key`` cannot be written, when OpenAVC owns it; None otherwise."""
    for prefix, reason in DOOR_READONLY_PREFIXES.items():
        if key.startswith(prefix):
            return reason.format(key=key)
    return None


#: The sources OpenAVC tags its own writes with, and what it does differently
#: with each. ``core/isc.py`` never shares a write tagged ``isc`` with other
#: systems (it came from one), ``core/project_variables.py``'s checks pass over
#: a write tagged ``system``, and the AI assistant's preview of a press
#: (``cloud/tools/ui_simulate.py``) leaves every one of them out, as a press
#: never makes one. An authored writer may tag its write with any word but these.
_PREVIEW_LEAVES_IT_OUT = "the AI assistant's preview of a press leaves it out"
PLATFORM_SOURCES = {
    "isc": "it marks a write another OpenAVC system sent, so it is never shared with other systems",
    "system": "it marks OpenAVC's own writes, so a variable's checks pass over it",
    "cloud": _PREVIEW_LEAVES_IT_OUT,
    "ai": _PREVIEW_LEAVES_IT_OUT,
    "heartbeat": _PREVIEW_LEAVES_IT_OUT,
    "discovered": _PREVIEW_LEAVES_IT_OUT,
}


def platform_source_sentence(source: Any) -> str | None:
    """Why an authored write cannot be tagged ``source``, when it is one
    OpenAVC tags its own writes with; None otherwise."""
    reason = PLATFORM_SOURCES.get(source) if isinstance(source, str) else None
    if reason is None:
        return None
    return f"source='{source}' is one OpenAVC tags its own writes with: {reason}. Leave source out, or use a word of your own."


def flat_value_sentence(value: Any) -> str | None:
    """Why ``value`` cannot be stored, when it is not a flat primitive."""
    if is_flat_primitive(value):
        return None
    return (
        f"State values must be a flat primitive (string, number, boolean, "
        f"or null), not a {type(value).__name__}. Store structured data "
        f"under multiple keys, or as a JSON string."
    )


def check_authored_write(key: str, value: Any, source: Any = None) -> str | None:
    """THE rule for an authored writer: a script's ``state.set`` and
    ``state.delete``, a macro's Set Variable step and a control's.

    Any key but the platform's own (``DOOR_READONLY_PREFIXES``), a flat
    value, and for a writer that tags its write (a script), any ``source``
    but one OpenAVC tags its own writes with (``PLATFORM_SOURCES``). Returns the sentence the doors give for the same refusal, or None
    when the write is allowed. The writer reports a refusal where its author
    looks (the script's row, the macro's run) and carries on: a refused write
    halfway through a shutdown macro must not skip the power-offs after it.

    Narrower than the doors in one way, deliberately: a key outside
    ``VALID_KEY_PREFIXES`` is stored, as it always has been for automation,
    with a debug line from ``StateStore.set``.
    """
    return platform_key_sentence(key) or flat_value_sentence(value) or platform_source_sentence(source)


def check_state_write(key: str, value: Any, *, panel: bool = False) -> str | None:
    """One policy for every remote door into the state store.

    Returns a user-facing reason string, or None when the write is allowed.
    REST turns it into a 422, the WebSocket into an error frame, the cloud AI
    tools into an ``{"error": ...}`` result — but they all ask the same
    question here, so the same write can't succeed through one door and fail
    through another (it used to: REST had no prefix gate at all).

    ``panel=True`` marks the one unauthenticated door (panel WebSocket
    clients), which is held to ``PANEL_WRITABLE_PREFIXES``.

    Past the namespace checks it is :func:`check_authored_write`, the rule a
    script and a macro step are held to, so a write a door refuses for its key
    or its value is refused in the same words wherever it was written.

    A ``ui.`` key that changes nothing on a panel is not refused here: the
    doors store it and answer with ``ui/overrides.override_write_note``'s
    warning beside the stored value.

    This is a pre-flight check, not the enforcement point. ``set()`` still
    drops a non-primitive on its own — that backstop covers the platform's own
    writers (drivers, plugins) that have no door to report through. What the
    doors need on top of it is a *reason* to hand back: without one they'd
    answer "success" for a write the store silently discarded.
    """
    if not key:
        return "State key cannot be empty"

    allowed = PANEL_WRITABLE_PREFIXES if panel else VALID_KEY_PREFIXES
    if not key.startswith(allowed):
        names = ", ".join(p + "*" for p in allowed)
        if panel:
            return f"Panel clients can only set keys under: {names}"
        return f"State key '{key}' must start with one of: {names}"

    return check_authored_write(key, value)


class StateStore:
    """Centralized reactive key-value state store with change notification."""

    def __init__(self):
        self._store: dict[str, Any] = {}
        # Subscription indices — populated at subscribe() time.
        self._universal_subs: list[_Sub] = []                 # pattern == "*"
        self._exact_subs: dict[str, list[_Sub]] = {}          # no glob chars
        self._prefix_subs: dict[str, list[_Sub]] = {}         # "<prefix>." -> subs (pattern ends in ".*")
        self._glob_subs: list[_Sub] = []                      # other glob patterns
        self._all_subs: dict[str, _Sub] = {}                  # sub_id -> sub (for unsubscribe)
        self._history: deque[HistoryEntry] = deque(maxlen=1000)
        self._event_bus: EventBus | None = None
        # Every task the store has set off and not yet seen end: each
        # transaction's events and each async listener's run.
        self._pending_tasks: set[asyncio.Task] = set()

    def set_event_bus(self, event_bus: EventBus) -> None:
        """Wire up the EventBus after construction (avoids circular dependency)."""
        self._event_bus = event_bus

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def get(self, key: str, default: Any = None) -> Any:
        """Get a state value."""
        return self._store.get(key, default)

    def has(self, key: str) -> bool:
        """Return True if the key is present — even when its value is None.

        Lets a caller distinguish "key absent" from "key set to None/False" (a
        ``get()`` returning None can't), so a $-reference resolver only warns on
        a genuinely missing key, not on a legitimately falsy one.
        """
        return key in self._store

    def get_namespace(self, prefix: str) -> dict[str, Any]:
        """
        Get all key-value pairs under a namespace prefix.

        Example: get_namespace("device.projector1") returns
                 {"power": "on", "input": "hdmi1", "connected": True}
        """
        prefix_dot = prefix if prefix.endswith(".") else prefix + "."
        result = {}
        for key, value in self._store.items():
            if key.startswith(prefix_dot):
                short_key = key[len(prefix_dot):]
                result[short_key] = value
        return result

    def get_matching(self, pattern: str) -> dict[str, Any]:
        """Get all key-value pairs where the key matches a glob pattern."""
        return {k: v for k, v in self._store.items() if fnmatch(k, pattern)}

    def snapshot(self) -> dict[str, Any]:
        """Return a complete copy of the state store."""
        return dict(self._store)

    def get_history(self, count: int = 50, prefix: str | None = None) -> list[dict]:
        """Return the ``count`` most recent state changes, only those to keys
        starting with ``prefix`` when one is given.

        A count of 0 (or negative) returns an empty list. The naive
        ``[-count:]`` slice turns 0 into "everything" (``[-0:]`` is the whole
        list) and a negative count into a wrong window, so a caller asking
        for none would otherwise get the entire 1000-entry buffer.
        """
        if count <= 0:
            return []
        entries = list(self._history)
        if prefix:
            entries = [e for e in entries if e.key.startswith(prefix)]
        entries = entries[-count:]
        return [
            {
                "key": e.key,
                "old_value": e.old_value,
                "new_value": e.new_value,
                "source": e.source,
                "timestamp": e.timestamp,
            }
            for e in entries
        ]

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def set(self, key: str, value: Any, source: str = "system") -> bool:
        """
        Set a state value, and say whether the store took it (False only for
        a value that is not flat). If the value actually changed:
        1. Update internal store
        2. Record in history
        3. Notify matching listeners
        4. Emit events on the EventBus

        Values must be flat primitives (str, int, float, bool, None). A
        non-primitive is rejected here — the central enforcement point for
        the invariant — so automation write paths (macro/script state.set,
        driver polls) can't smuggle a nested object past the caller-side
        guards and corrupt change detection. It's dropped, not coerced: we
        never persist an arbitrary blob, even stringified.

        "No change" means the key already held this value, which is why the
        presence check comes first. Without it, ``set(key, None)`` on a key that
        does not exist compared ``None == None`` and returned, so the key was
        never created — making the absent/None distinction ``has()`` promises
        unreachable through the front door. A driver declaring a reading nobody
        has taken yet writes exactly that, and its key has to exist for a
        binding picker, the live state list and a ``$device.…`` reference to
        find it.

        A write of the value the key already holds is taken: it changes
        nothing, and a caller counting what a device reported (the Device
        Audit's store) still counts it.
        """
        if not is_flat_primitive(value):
            log.warning(
                "Rejected non-primitive state write to '%s' (%s) from source=%s: "
                "state values must be flat primitives (str, int, float, bool, None)",
                key, type(value).__name__, source,
            )
            return False

        if not key.startswith(VALID_KEY_PREFIXES):
            log.debug("State key '%s' has unknown namespace prefix (source=%s)", key, source)

        old_value = self._store.get(key)
        if key in self._store and old_value == value and type(old_value) is type(value):
            return True  # No change, skip notifications

        self._store[key] = value
        self._history.append(HistoryEntry(key, old_value, value, source))

        if log.isEnabledFor(10):  # DEBUG = 10
            shown, was = _loggable(key, value), _loggable(key, old_value)
            log.debug(f"State: {key} = {shown} (was {was}, source={source})")

        change = (key, old_value, value, source)
        self._notify([change])
        self._emit_events([change])
        return True

    def set_batch(self, updates: dict[str, Any], source: str = "system") -> tuple[str, ...]:
        """
        Atomically set multiple values — all state is updated before any
        notifications fire. Listeners and triggers see the complete batch,
        not partial intermediate states.

        Returns the keys it refused (each value that is not flat), in order;
        it took every other one, as ``set`` does.
        """
        # Phase 1: apply all changes, collect what actually changed.
        changes: list[tuple[str, Any, Any, str]] = []
        refused: tuple[str, ...] = ()
        store = self._store
        history = self._history
        for key, value in updates.items():
            if not is_flat_primitive(value):
                log.warning(
                    "Rejected non-primitive state write to '%s' (%s) from source=%s: "
                    "state values must be flat primitives (str, int, float, bool, None)",
                    key, type(value).__name__, source,
                )
                refused += (key,)
                continue
            old_value = store.get(key)
            if key in store and old_value == value and type(old_value) is type(value):
                continue
            store[key] = value
            history.append(HistoryEntry(key, old_value, value, source))
            changes.append((key, old_value, value, source))

        if not changes:
            return refused

        if log.isEnabledFor(10):
            for key, old_value, new_value, _ in changes:
                shown, was = _loggable(key, new_value), _loggable(key, old_value)
                log.debug(f"State: {key} = {shown} (was {was}, source={source})")

        # Phase 2: notify listeners (state is fully updated at this point).
        self._notify(changes)

        # Phase 3: emit events.
        self._emit_events(changes)
        return refused

    def delete(self, key: str, source: str = "system") -> None:
        """Remove a key from the store entirely (not just set to None).

        Unlike set(key, None), this removes the key from the store so
        get(key) returns the default.  Fires the same listener and EventBus
        notifications as set() so that downstream consumers (state relay,
        triggers, WebSocket broadcast) learn about the removal.
        """
        if key not in self._store:
            return  # Key doesn't exist — nothing to notify

        old_value = self._store.pop(key)
        self._history.append(HistoryEntry(key, old_value, None, source))

        if log.isEnabledFor(10):
            log.debug(f"State: {key} deleted (was {_loggable(key, old_value)}, source={source})")

        # Notify listeners. The key is already removed from _store at this
        # point, which lets consumers distinguish delete from set-to-None
        # by probing whether the key still exists in the store.
        change = (key, old_value, None, source)
        self._notify([change])
        self._emit_events([change])

    # ------------------------------------------------------------------
    # Subscriptions
    # ------------------------------------------------------------------

    def subscribe(self, pattern: str, callback: Callable) -> str:
        """
        Subscribe to state changes matching a glob pattern.

        Examples:
            "device.projector1.*"  — all projector1 changes
            "device.*.power"       — power state of any device
            "var.*"                — all user variables
            "*"                    — everything

        Args:
            pattern: Glob pattern to match state keys against.
            callback: Called with (key, old_value, new_value, source).
                      Can be sync or async.

        Returns:
            Subscription ID (use to unsubscribe).
        """
        sub_id = str(uuid.uuid4())
        self._add_sub(_Sub(sub_id=sub_id, pattern=pattern, callback=callback, bulk=False))
        log.debug(f"State subscription {sub_id[:8]}... on pattern '{pattern}'")
        return sub_id

    def subscribe_bulk(self, pattern: str, callback: Callable) -> str:
        """
        Subscribe for delta-batched notifications.

        The callback is invoked at most once per ``set`` / ``set_batch`` /
        ``delete`` transaction with a ``list[tuple[key, old, new, source]]``
        of every change in that transaction that matched the pattern.

        Prefer this over ``subscribe`` for high-volume wildcard listeners
        (cloud relay, ISC bridge, alert monitor) that only need the
        aggregate delta rather than N individual callbacks. For a 40k-key
        ``set_batch`` with a ``"*"`` bulk subscriber, the callback fires
        once with a 40k-item list instead of 40k times.

        The pattern grammar is identical to ``subscribe``.
        """
        sub_id = str(uuid.uuid4())
        self._add_sub(_Sub(sub_id=sub_id, pattern=pattern, callback=callback, bulk=True))
        log.debug(f"State bulk subscription {sub_id[:8]}... on pattern '{pattern}'")
        return sub_id

    def subscribe_children(
        self, parent_id: str, child_type: str, callback: Callable
    ) -> str:
        """Subscribe to every state change on any child of ``parent_id`` of
        type ``child_type``.

        Equivalent to ``subscribe(f"device.{parent_id}.{child_type}.*", cb)``
        but encodes the platform's child-entity key shape so callers don't
        assemble it themselves. Callback signature is the standard
        per-key form: ``(key, old_value, new_value, source)``.
        """
        return self.subscribe(f"device.{parent_id}.{child_type}.*", callback)

    def unsubscribe(self, sub_id: str) -> None:
        """Remove a subscription by ID."""
        sub = self._all_subs.pop(sub_id, None)
        if sub is None:
            return
        self._remove_sub_from_index(sub)

    @property
    def _listeners(self) -> dict[str, list[tuple[str, Callable]]]:
        """Read-only view of subscriptions grouped by pattern.

        Reconstructed from the internal indices for backward-compatible
        inspection (used by tests that assert a pattern is no longer
        subscribed after cleanup). Don't mutate this; use subscribe /
        unsubscribe.
        """
        out: dict[str, list[tuple[str, Callable]]] = {}
        for sub in self._all_subs.values():
            out.setdefault(sub.pattern, []).append((sub.sub_id, sub.callback))
        return out

    # ------------------------------------------------------------------
    # Async housekeeping
    # ------------------------------------------------------------------

    def _set_off(self, coro: Any, name: str) -> None:
        """Run ``coro`` as a task the store holds until it ends, so
        ``flush_pending_events`` waits for it; a failure is logged. With no
        running loop (a sync caller) it is closed unrun."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            return
        task = loop.create_task(coro, name=name)
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        task.add_done_callback(_log_callback_failure)

    async def flush_pending_events(self) -> None:
        """Wait until every task the store has set off has ended: each
        write's ``state.changed`` events and each async listener, including
        those set off while it waits (a listener that writes another key).

        It has no bound of its own; the stop runs it as a stage, which bounds
        it. Cancelled there, it cancels what is still running and names it."""
        try:
            while pending := self._still_running():
                await asyncio.wait(pending)
        except asyncio.CancelledError:
            self._cancel_what_is_left()
            raise

    def _still_running(self) -> list[asyncio.Task]:
        me = asyncio.current_task()
        return [t for t in self._pending_tasks if t is not me and not t.done()]

    def _cancel_what_is_left(self) -> None:
        left = self._still_running()
        if not left:
            return
        names = Counter(t.get_name() for t in left)
        shown = "; ".join(
            name if count == 1 else f"{name} (x{count})"
            for name, count in names.most_common(5)
        )
        more = len(names) - 5
        log.warning(
            f"{len(left)} state callback(s) still running when the wait for "
            f"them ended, cancelled: {shown}{f'; and {more} more' if more > 0 else ''}"
        )
        for task in left:
            task.cancel()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _classify_pattern(pattern: str) -> tuple[str, str]:
        """Bucket a subscription pattern.

        Returns ``(bucket, key)`` where ``bucket`` is one of:

        - ``"universal"`` — pattern is literally ``"*"``; key is ``""``.
        - ``"exact"``     — pattern has no glob chars; key is the pattern.
        - ``"prefix"``    — pattern is ``"<literal>.*"`` with no other glob
                            chars; key is ``"<literal>."`` (trailing dot
                            retained so candidate-prefix lookup matches it
                            exactly).
        - ``"glob"``      — anything else; falls back to fnmatch.
        """
        if pattern == "*":
            return ("universal", "")
        has_glob = any(c in pattern for c in GLOB_CHARS)
        if not has_glob:
            return ("exact", pattern)
        if pattern.endswith(".*") and not any(c in pattern[:-2] for c in GLOB_CHARS):
            return ("prefix", pattern[:-1])  # keep the trailing dot
        return ("glob", pattern)

    def _add_sub(self, sub: _Sub) -> None:
        bucket, key = self._classify_pattern(sub.pattern)
        if bucket == "universal":
            self._universal_subs.append(sub)
        elif bucket == "exact":
            self._exact_subs.setdefault(key, []).append(sub)
        elif bucket == "prefix":
            self._prefix_subs.setdefault(key, []).append(sub)
        else:
            self._glob_subs.append(sub)
        self._all_subs[sub.sub_id] = sub

    def _remove_sub_from_index(self, sub: _Sub) -> None:
        bucket, key = self._classify_pattern(sub.pattern)
        if bucket == "universal":
            self._universal_subs = [s for s in self._universal_subs if s.sub_id != sub.sub_id]
        elif bucket == "exact":
            lst = self._exact_subs.get(key)
            if lst is not None:
                remaining = [s for s in lst if s.sub_id != sub.sub_id]
                if remaining:
                    self._exact_subs[key] = remaining
                else:
                    del self._exact_subs[key]
        elif bucket == "prefix":
            lst = self._prefix_subs.get(key)
            if lst is not None:
                remaining = [s for s in lst if s.sub_id != sub.sub_id]
                if remaining:
                    self._prefix_subs[key] = remaining
                else:
                    del self._prefix_subs[key]
        else:
            self._glob_subs = [s for s in self._glob_subs if s.sub_id != sub.sub_id]

    def _matching_non_universal_subs(self, key: str) -> Iterator[_Sub]:
        """Yield subs whose pattern matches ``key``, excluding universal subs.

        Universal subs ('*') are dispatched once per transaction outside the
        per-key loop, so they're omitted here.
        """
        # Exact subs are an O(1) dict lookup.
        exact = self._exact_subs.get(key)
        if exact:
            yield from exact

        # Prefix subs: walk every "."-bounded prefix of the key. A pattern
        # "p.*" was registered under "p." so we look up each "p." substring
        # of the key. Cost is O(D) where D is the number of dots in the
        # key (≤ ~6 for OpenAVC keys), not O(P) where P is the number of
        # prefix subscriptions.
        if self._prefix_subs:
            prefix_subs = self._prefix_subs
            for i, ch in enumerate(key):
                if ch == ".":
                    bucket = prefix_subs.get(key[: i + 1])
                    if bucket:
                        yield from bucket

        # Glob fallback: arbitrary-position wildcards still pay fnmatch.
        # Expected to be rare in practice.
        if self._glob_subs:
            for sub in self._glob_subs:
                if fnmatch(key, sub.pattern):
                    yield sub

    def _notify(self, changes: list[tuple[str, Any, Any, str]]) -> None:
        """Deliver a transaction's worth of changes to subscribers.

        Per-key subscribers fire once per matching change. Bulk subscribers
        fire once with a list of every change in this transaction that
        matched their pattern. Universal subs ('*') are handled outside the
        per-change loop so wildcard listeners don't pay an O(N) index walk
        per change.
        """
        if not changes:
            return

        # 1) Universal subs match every change unconditionally. Fire them in
        #    their natural mode and skip them in the per-change loop below.
        for sub in self._universal_subs:
            if sub.bulk:
                self._invoke_bulk(sub, changes)
            else:
                for key, old, new, source in changes:
                    self._invoke_per_key(sub, key, old, new, source)

        # 2) Patterned subs (exact / prefix / glob). Per-key subs fire
        #    immediately; bulk subs accumulate into per-sub buckets, then
        #    fire once with the full list at the end of the transaction.
        bulk_buckets: dict[str, list[tuple[str, Any, Any, str]]] | None = None
        bulk_subs_by_id: dict[str, _Sub] | None = None

        for change in changes:
            key, old, new, source = change
            for sub in self._matching_non_universal_subs(key):
                if sub.bulk:
                    if bulk_buckets is None:
                        bulk_buckets = {}
                        bulk_subs_by_id = {}
                    existing = bulk_buckets.get(sub.sub_id)
                    if existing is None:
                        bulk_buckets[sub.sub_id] = [change]
                        bulk_subs_by_id[sub.sub_id] = sub  # type: ignore[index]
                    else:
                        existing.append(change)
                else:
                    self._invoke_per_key(sub, key, old, new, source)

        if bulk_buckets:
            assert bulk_subs_by_id is not None
            for sub_id, bucket_changes in bulk_buckets.items():
                self._invoke_bulk(bulk_subs_by_id[sub_id], bucket_changes)

    def _invoke_per_key(
        self, sub: _Sub, key: str, old: Any, new: Any, source: str
    ) -> None:
        try:
            result = sub.callback(key, old, new, source)
            if asyncio.iscoroutine(result):
                self._set_off(result, _listener_name(sub))
        except Exception:  # Catch-all: isolates listener callback errors
            log.exception(f"Error in state listener for pattern '{sub.pattern}'")

    def _invoke_bulk(
        self, sub: _Sub, changes: list[tuple[str, Any, Any, str]]
    ) -> None:
        try:
            result = sub.callback(changes)
            if asyncio.iscoroutine(result):
                self._set_off(result, _listener_name(sub))
        except Exception:
            log.exception(f"Error in state bulk listener for pattern '{sub.pattern}'")

    def _emit_events(self, changes: list[tuple[str, Any, Any, str]]) -> None:
        """Emit ``state.changed`` events for a whole transaction.

        Schedules emission as a single asyncio task; if there's no running
        loop (sync tests), the events are silently skipped.

        The whole transaction is dispatched by ONE task that awaits the
        per-key emits in sequence, rather than fanning out two tasks per key.
        A bulk ``set_batch`` (device/child poll, project reload) can carry
        tens of thousands of changes; the old per-key fan-out scheduled 2N
        tasks at once and pinned a strong reference to every one of them in
        ``_pending_tasks`` until they completed — a memory/scheduler
        spike on a common path. Collapsing to one task bounds that to a
        single live reference per transaction. Each ``emit`` still dispatches
        its own matching handlers concurrently, and ordering the emits by
        change order is deterministic (a minor improvement over the old
        racy fan-out).
        """
        if self._event_bus is None or not changes:
            return
        self._set_off(self._dispatch_change_events(changes), "state.changed events")

    async def _dispatch_change_events(
        self, changes: list[tuple[str, Any, Any, str]]
    ) -> None:
        """Emit the generic and per-key ``state.changed`` events for a batch."""
        bus = self._event_bus
        if bus is None:
            return
        for key, old_value, new_value, source in changes:
            payload = {
                "key": key,
                "old_value": old_value,
                "new_value": new_value,
                "source": source,
            }
            await bus.emit("state.changed", payload)
            await bus.emit(f"state.changed.{key}", payload)
