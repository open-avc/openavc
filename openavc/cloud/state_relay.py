"""
OpenAVC Cloud — State change relay to the cloud.

Subscribes to the StateStore for state changes, batches them over a
configurable window, and sends state_batch messages to the cloud via
the CloudAgent.

State updates are bucketed into three priority tiers so a controller that
owns thousands of child entities (encoders, decoders, presets, ...) does
not drown the cloud bandwidth budget:

* ``top`` — top-level device state (``device.<id>.<prop>``) plus var /
  system / ui / plugin state. Flushed at ``state_batch_interval`` (default
  2 s). A driver can opt a child property into this tier by tagging it
  ``cloud_priority: "high"`` so latency-sensitive state (video routing,
  mute) keeps the snappy cadence.
* ``child`` — child-entity properties without an explicit priority tag.
  Flushed at ``state_batch_interval_child`` (default 5 s). The bulk of
  per-child telemetry lives here.
* ``low`` — child-entity properties the driver tagged
  ``cloud_priority: "low"``. Flushed at ``state_batch_interval_low``
  (default 30 s). Verbose per-IO voltages, per-pin states, etc.

Large flushes (above ``state_batch_pace_threshold`` keys, default 2000)
sleep ``state_batch_pace_delay`` seconds (default 50 ms) between chunks so
a 40k-key snapshot does not dump 80+ WebSocket frames into a single
event-loop tick.

Every value leaves through :func:`cloud_state_value`, the snapshot and each
change alike, so an address that carries a login reaches the cloud with its
password shown as ``***``. The state on this system keeps the whole address.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections import deque
from typing import Any, TYPE_CHECKING

from openavc.cloud.message_size import payload_fits
from openavc.cloud.protocol import STATE_BATCH, build_state_batch_payload
from openavc.drivers.child_ids import coerce_child_local_id
from openavc.utils.secret_audience import Exit
from openavc.utils.secret_exits import state_value_as
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.cloud.agent import CloudAgent
    from openavc.core.state_store import StateStore

log = get_logger(__name__)

# Sentinel for detecting deleted keys vs keys set to None
_MISSING = object()

# Default cadence per tier (seconds). Each is overridable via the agent
# config: state_batch_interval / state_batch_interval_child /
# state_batch_interval_low.
_DEFAULT_INTERVAL_TOP = 2
_DEFAULT_INTERVAL_CHILD = 5
_DEFAULT_INTERVAL_LOW = 30

# Above this number of keys in one flush or snapshot, pace between chunks
# so we do not burst dozens of WebSocket frames in one event-loop tick.
_DEFAULT_PACE_THRESHOLD = 2000
_DEFAULT_PACE_DELAY = 0.05

# How far back a throttle's refusal reaches. The cloud says that it refused a
# message, not which: the changes sent in this long before are sent again.
_REFUSED_WITHIN = 5.0

_TIER_TOP = "top"
_TIER_CHILD = "child"
_TIER_LOW = "low"

# Reserved child keys that ride the fast tier when the driver has not
# declared a cloud_priority of its own. `label` is deliberately NOT here:
# a friendly name changes when somebody types one, and nothing is waiting
# on it.
_RESERVED_FAST_CHILD_PROPS = frozenset({
    "online", "offline_reason", "offline_detail",
})


def is_cloud_excluded_key(key: str) -> bool:
    """True for state keys that must never be sent to the cloud.

    ``system.cloud.*`` is agent-internal (connection status, session id) and
    ``isc.*`` is remote peer state (relaying it would echo it back through
    the mesh and expose peer internals). THE rule for which keys the cloud
    never gets: the relay, the AI read tools, the AI's simulated UI action
    and the alert monitor (on every path it judges a reading, the sweep on
    connect included) all ask it, so the exclusion cannot drift between them.
    """
    return key.startswith("system.cloud.") or key.startswith("isc.")


def cloud_state_value(key: str, value: Any) -> Any:
    """The state value under ``key`` as it may leave this system for the
    cloud: ``secret_exits.state_value_as`` for the cloud, so a value under a
    credential's name, the password of a stream address and every registered
    secret go masked. The relay, the alert monitor and the AI read tools all
    send state through this.

    A camera driver's "Login in Stream Address" writes such an address into
    state so a panel on this system can play the stream: driver state on this
    system may carry a secret and the cloud may not
    (``utils/secret_audience``).
    """
    return state_value_as(Exit.CLOUD, key, value)


class StateRelay:
    """
    Batches state changes by priority tier and forwards them to the cloud.

    Three tiers (see module docstring): top, child, low — each with its
    own flush task and cadence.
    """

    def __init__(self, agent: CloudAgent, state: StateStore):
        """
        Args:
            agent: The CloudAgent to send messages through.
            state: The StateStore to subscribe to.
        """
        self._agent = agent
        self._state = state

        # One batch per tier so the per-tier flush loops can drain
        # independently without locking each other out.
        self._batches: dict[str, list[dict[str, Any]]] = {
            _TIER_TOP: [],
            _TIER_CHILD: [],
            _TIER_LOW: [],
        }
        self._batch_lock = threading.Lock()

        # Cache of key -> tier so we do not walk DRIVER_INFO on every state
        # change. Cleared on each start() — connection lifecycle is a
        # natural invalidation point and at-most-one-cache-miss-per-key
        # amortizes the cost flatly. A key's entry is evicted when the key is
        # deleted (see _on_state_change) so the cache tracks only live keys
        # and can't grow without bound under high child-entity churn.
        self._tier_cache: dict[str, str] = {}

        # The keys sent lately, with when, for a refusal (refused).
        self._sent_lately: deque[tuple[float, list[str]]] = deque()
        # The cloud has not taken this connection's snapshot from its start,
        # which is what clears what it held before.
        self._snapshot_owed = False

        self._flush_tasks: dict[str, asyncio.Task] = {}
        self._sub_id: str | None = None
        self._running = False

    async def start(self) -> None:
        """Start listening for state changes and batching them."""
        if self._running:
            return

        self._running = True

        # Discard any batch entries left over from a previous connection.
        # They are stale — the snapshot we are about to send is
        # authoritative. Without this, old value-update entries could
        # re-insert keys for devices that were deleted while the agent
        # was disconnected.
        with self._batch_lock:
            for tier in self._batches:
                self._batches[tier].clear()
        # Drop any cached tier classifications too — DRIVER_INFO may have
        # changed across the disconnect (driver hot-reload, device removed,
        # cloud_priority retagged in a driver update).
        self._tier_cache.clear()
        self._sent_lately.clear()
        self._snapshot_owed = False

        # Subscribe BEFORE sending the snapshot. The snapshot send contains
        # awaits and paced sleeps, so a state change that lands during that
        # window (e.g. a driver poll loop setting device.*.connected) would be
        # lost if it fell between a snapshot taken-before-subscribe and a
        # subscription registered-after: not in the already-captured snapshot,
        # and not yet caught by the subscription. Subscribing first buffers
        # those changes into the batches; the flush loops (started below, after
        # the snapshot ships) then deliver them. A change captured in both the
        # snapshot and a batch is harmless — the cloud applies the same (or a
        # newer) value idempotently.
        sub_id = self._sub_id = self._state.subscribe("*", self._on_state_change)

        # Send full state snapshot so the cloud has current values for keys
        # that were set before the relay started (e.g. device.*.connected).
        # The snapshot includes a flag so the cloud clears stale state from
        # a previous session before applying the fresh values.
        await self._send_initial_snapshot()
        if self._sub_id != sub_id:
            return  # stopped meanwhile, and perhaps started again

        self._flush_tasks = {
            _TIER_TOP: asyncio.create_task(
                self._flush_bucket_loop(
                    _TIER_TOP, "state_batch_interval", _DEFAULT_INTERVAL_TOP
                )
            ),
            _TIER_CHILD: asyncio.create_task(
                self._flush_bucket_loop(
                    _TIER_CHILD,
                    "state_batch_interval_child",
                    _DEFAULT_INTERVAL_CHILD,
                )
            ),
            _TIER_LOW: asyncio.create_task(
                self._flush_bucket_loop(
                    _TIER_LOW, "state_batch_interval_low", _DEFAULT_INTERVAL_LOW
                )
            ),
        }
        log.info("State relay: started")

    async def stop(self) -> None:
        """Stop the state relay."""
        self._running = False

        if self._sub_id:
            self._state.unsubscribe(self._sub_id)
            self._sub_id = None

        tasks = list(self._flush_tasks.values())
        self._flush_tasks = {}
        for task in tasks:
            if not task.done():
                task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass

        log.info("State relay: stopped")

    async def _send_initial_snapshot(self) -> None:
        """Send all current state values to the cloud as the first batch.

        Ensures the cloud has device.*.connected and other state keys that
        were set before the relay started listening for changes.

        The first chunk includes ``"snapshot": true`` so the cloud clears
        any stale state left over from a previous session before ingesting.
        This handles the case where devices were deleted while the agent
        was disconnected — the cloud will not have those keys in the
        snapshot, so the clear removes them.

        Snapshots ignore per-tier cadence: they ship as one paced burst so
        the cloud sees an up-to-date world view as quickly as possible
        without waiting up to 30 s for the low-priority tier to drain.
        """
        snapshot = self._state.snapshot()

        now = time.time()
        changes = []
        for key, value in snapshot.items():
            if is_cloud_excluded_key(key):
                continue
            changes.append({
                "key": key,
                "value": cloud_state_value(key, value),
                "ts": self._format_ts(now),
            })

        # Always send the first message with the snapshot flag, even when
        # there are no state keys, so the cloud clears stale data.
        unsent = await self._send_changes_chunked(changes, snapshot=True)
        self._snapshot_owed = unsent is not None and len(unsent) == len(changes)
        if unsent and not self._snapshot_owed:
            self._put_back([change["key"] for change in unsent])

        log.info("State relay: sent initial snapshot (%d keys)", len(changes))

    def _on_state_change(
        self, key: str, old_value: Any, new_value: Any, source: str
    ) -> None:
        """
        Callback for state changes. Adds to the priority-bucketed batch.

        Called synchronously from StateStore._notify_listeners, so we do
        not await anything here.

        When a key is deleted (rather than set to None), the key will no
        longer exist in the store at callback time. We detect this by
        probing the store and flag the entry so the cloud removes the key.
        """
        if is_cloud_excluded_key(key):
            return

        entry: dict[str, Any] = {
            "key": key,
            "value": cloud_state_value(key, new_value),
            "ts": time.time(),
        }

        # Detect deletion: StateStore.delete() removes the key from the
        # store *before* firing notifications, so if the key is absent the
        # change was a delete rather than a set-to-None.
        if new_value is None and self._state.get(key, _MISSING) is _MISSING:
            entry["deleted"] = True

        tier = self._key_tier(key)
        with self._batch_lock:
            self._batches[tier].append(entry)

        # A deleted key will never be seen again, so drop its tier-cache entry
        # (the classification above may have just re-added it). Without this,
        # every key ever observed accumulates in _tier_cache for the life of
        # the connection — under high child-entity churn (register/deregister
        # of presets, routes, dynamic IO) that grows without bound until the
        # next reconnect clears it.
        if entry.get("deleted"):
            self._tier_cache.pop(key, None)

    def refused(self) -> None:
        """The cloud refused a message it does not name: send again, once its
        wait is over, what went out just before."""
        since = time.monotonic() - _REFUSED_WITHIN
        keys = [key for sent_at, sent in self._sent_lately if sent_at >= since for key in sent]
        self._sent_lately.clear()
        self._put_back(keys)

    def _put_back(self, keys: list[str]) -> None:
        """Queue these keys again, as each reads now."""
        for key in dict.fromkeys(keys):
            self._on_state_change(key, None, self._state.get(key), "cloud")

    def _key_tier(self, key: str) -> str:
        """Return the relay tier (``"top"``, ``"child"``, or ``"low"``)
        for a state key.

        Anything we cannot classify rides the fast tier so the cloud does
        not lag behind real device state. Flat ``device.<id>.<prop>`` keys
        consult the driver's top-level ``state_variables`` for a declared
        ``cloud_priority`` (``var.*`` / ``system.*`` / ``ui.*`` /
        ``plugin.*`` are always fast). Child keys
        ``device.<id>.<type>.<local_id>.<prop>`` consult the parent
        device's child schema — the property segment may itself contain
        dots (e.g. Q-SYS control names like ``input.1.gain``), so the key
        is split at most four times and everything after the local id is
        the property.
        """
        cached = self._tier_cache.get(key)
        if cached is not None:
            return cached

        tier = _TIER_TOP
        if key.startswith("device."):
            parts = key.split(".", 4)
            # device.<id>.<child_type>.<local_id>.<prop...>
            if len(parts) == 5:
                device_id, child_type, local_id, prop = (
                    parts[1], parts[2], parts[3], parts[4]
                )
                tier = self._lookup_child_tier(
                    device_id, child_type, local_id, prop
                )
            elif len(parts) == 3:
                tier = self._lookup_flat_tier(parts[1], parts[2])

        self._tier_cache[key] = tier
        return tier

    def _driver_for(self, device_id: str) -> Any:
        devices = getattr(self._agent, "devices", None)
        if devices is None or not hasattr(devices, "get_driver"):
            return None
        return devices.get_driver(device_id)

    def _lookup_flat_tier(self, device_id: str, prop: str) -> str:
        """Tier for a flat ``device.<id>.<prop>`` key.

        A driver may declare ``cloud_priority: low`` on a top-level state
        variable to slow-walk verbose flat telemetry (meter levels, CPU
        gauges). Everything else — including platform-managed keys like
        ``connected`` and ``offline_reason`` — stays on the fast tier.
        """
        driver = self._driver_for(device_id)
        if driver is None:
            return _TIER_TOP
        state_vars = driver.DRIVER_INFO.get("state_variables", {})
        var_def = state_vars.get(prop) if isinstance(state_vars, dict) else None
        if isinstance(var_def, dict) and var_def.get("cloud_priority") == "low":
            return _TIER_LOW
        return _TIER_TOP

    def _lookup_child_tier(
        self, device_id: str, child_type: str, local_id: str, prop: str
    ) -> str:
        """Resolve the priority tier for a candidate child-entity key by
        consulting the parent device's driver.

        Returns ``"top"`` if the device or schema does not claim the key
        as a child property — unknown keys default to fast cadence rather
        than being silently slow-walked to the cloud. For a
        ``dynamic: true`` type the static declaration carries only summary
        props, so the per-child schema supplied at
        ``register_child(schema=...)`` is consulted too.

        Driver-declared ``cloud_priority`` values:
            ``"low"``  -> ``"low"`` tier (30 s cadence)
            ``"high"`` -> ``"top"`` tier (2 s cadence, snappier than
                          the default child cadence for routing / mute
                          state)
            anything else (incl. unset) -> ``"child"`` tier (5 s cadence)
        """
        driver = self._driver_for(device_id)
        if driver is None:
            return _TIER_TOP
        types = driver.DRIVER_INFO.get("child_entity_types", {})
        if not isinstance(types, dict):
            return _TIER_TOP
        type_def = types.get(child_type)
        if not isinstance(type_def, dict):
            return _TIER_TOP
        var_def = type_def.get("state_variables", {}).get(prop)
        if not isinstance(var_def, dict) and type_def.get("dynamic"):
            var_def = self._dynamic_child_var(
                driver, child_type, coerce_child_local_id(type_def, local_id), prop,
            )
        if not isinstance(var_def, dict):
            # The reserved presence/fault keys ride the FAST tier rather than
            # the default child cadence, matching the device's own connected /
            # offline_reason. They are rare (a child changes shape when
            # something happens to it, not every poll) and they are precisely
            # what an alert is waiting on. wyrestorm_networkhd -- the one
            # driver whose author picked a tier for child presence by hand --
            # already declares cloud_priority "high" on its `online`, so this
            # makes the platform default what the considered case chose.
            #
            # Reached only when the driver did NOT declare the key: a driver
            # that declares one keeps its own cloud_priority, handled below.
            if prop in _RESERVED_FAST_CHILD_PROPS:
                return _TIER_TOP
            return _TIER_CHILD
        priority = var_def.get("cloud_priority")
        if priority == "low":
            return _TIER_LOW
        if priority == "high":
            return _TIER_TOP
        return _TIER_CHILD

    @staticmethod
    def _dynamic_child_var(
        driver: Any, child_type: str, lid: int | str | None, prop: str
    ) -> dict[str, Any] | None:
        """What the driver declares of ``prop`` for one child, or None. The
        platform's own entry for a presence key the driver says nothing of is
        None too, so that key keeps the platform's fast tier.

        The state key carries the padded/string form of the local id; the
        driver is asked by the id the type reads it as (``lid``, through
        ``child_ids.coerce_child_local_id``: an integer type's ``"01"`` is
        1, a text type's ``"001"`` stays ``"001"``). An id the type cannot
        read (``None``), or any lookup error (unknown child, race with
        deregistration), means "not claimed" — the caller falls back to the
        default child tier.
        """
        get_declared = getattr(driver, "get_declared_child_variables", None)
        if not callable(get_declared) or lid is None:
            return None
        try:
            declared = get_declared(child_type, lid) or {}
        except Exception:
            return None
        var_def = declared.get(prop)
        return var_def if isinstance(var_def, dict) else None

    async def _flush_bucket_loop(
        self, bucket: str, config_key: str, default_interval: float
    ) -> None:
        """Per-tier flush loop. Reads the cadence on every iteration so a
        cloud-pushed ``config_update`` is picked up without a restart."""
        try:
            while self._running:
                interval = self._agent._config.get(config_key, default_interval)
                await asyncio.sleep(interval)
                try:
                    await self._flush_bucket(bucket)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # One failed flush (serialization surprise, transient send
                    # error) must not silently end this tier's relay for the
                    # rest of the session — cloud state would go quietly stale
                    # until the next reconnect. Log and keep the loop alive,
                    # matching alert_monitor's periodic check.
                    log.exception(
                        "State relay: flush failed on '%s' bucket — continuing",
                        bucket,
                    )
        except asyncio.CancelledError:
            return

    async def _flush_bucket(self, bucket: str) -> None:
        """Drain one priority bucket, dedupe by key, send paced chunks. What
        the cloud's throttle holds back waits here for a later flush."""
        if self._snapshot_owed:
            await self._send_initial_snapshot()
        with self._batch_lock:
            entries = self._batches[bucket]
            self._batches[bucket] = []

        if not entries:
            return

        # Deduplicate: keep only the last value per key (the cloud cares
        # about current state, not intermediate transitions).
        deduped: dict[str, dict[str, Any]] = {}
        for entry in entries:
            deduped[entry["key"]] = entry
        deduped_entries = list(deduped.values())

        # Format timestamps as ISO strings
        changes = []
        for entry in deduped_entries:
            change: dict[str, Any] = {
                "key": entry["key"],
                "value": entry["value"],
                "ts": self._format_ts(entry["ts"]),
            }
            if entry.get("deleted"):
                change["deleted"] = True
            changes.append(change)

        unsent = await self._send_changes_chunked(changes)
        self._put_back([change["key"] for change in unsent or ()])
        log.debug(
            "State relay: flushed %d change(s) on '%s' bucket",
            len(changes), bucket,
        )

    async def _send_changes_chunked(
        self, changes: list[dict[str, Any]], snapshot: bool = False
    ) -> list[dict[str, Any]] | None:
        """Send ``changes`` over the agent in ``state_batch_max_size`` chunks.

        When ``snapshot=True``, the first chunk carries ``"snapshot": true``
        so the cloud clears stale state from the previous session.

        When the total exceeds ``state_batch_pace_threshold``, sleeps
        ``state_batch_pace_delay`` between chunks so a 40k-key burst does
        not push 80+ WebSocket frames out in a single event-loop tick.

        Returns None once all are sent, or the changes the cloud's throttle
        held back: the first one held and everything after it.
        """
        max_size = self._agent._config.get("state_batch_max_size", 500)
        if len(changes) > max_size:
            log.warning(
                f"State relay: batch overflow — {len(changes)} keys, "
                f"sending in chunks of {max_size}"
            )

        for i in range(0, len(changes) or 1, max_size):
            if i:
                await self._pace(len(changes))
            if not await self._send_chunk(changes[i:i + max_size], snapshot and i == 0):
                return changes[i:]
        return None

    @classmethod
    def _messages(cls, chunk: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
        """The chunk as the messages that carry it: one, or its halves' when
        it is larger than a message. A change no message can carry is left out,
        its message going out empty, so a snapshot still says it is one."""
        if payload_fits(build_state_batch_payload(chunk, snapshot=True)):
            return [chunk]
        if len(chunk) == 1:
            log.error(f"State relay: the value of '{chunk[0]['key']}' is too large to send to the cloud")
            return [[]]
        half = len(chunk) // 2
        return cls._messages(chunk[:half]) + cls._messages(chunk[half:])

    async def _pace(self, changes: int) -> None:
        """The wait between two batches of a large send; none for a small one."""
        config = self._agent._config
        delay = config.get("state_batch_pace_delay", _DEFAULT_PACE_DELAY)
        if delay > 0 and changes > config.get("state_batch_pace_threshold", _DEFAULT_PACE_THRESHOLD):
            await asyncio.sleep(delay)

    async def _send_chunk(self, chunk: list[dict[str, Any]], snapshot: bool) -> bool:
        """Send one batch, in smaller ones when one message cannot carry it
        (``_messages``). False when the cloud's throttle holds it back."""
        for changes in self._messages(chunk):
            sent = await self._agent.send_message(
                STATE_BATCH, build_state_batch_payload(changes, snapshot=snapshot)
            )
            if sent is False and self._agent.held_back(STATE_BATCH):
                return False
            self._note_sent(changes)
            snapshot = False
        return True

    def _note_sent(self, changes: list[dict[str, Any]]) -> None:
        """Keep the keys just sent for as long as a refusal can reach them."""
        now = time.monotonic()
        while self._sent_lately and self._sent_lately[0][0] < now - _REFUSED_WITHIN:
            self._sent_lately.popleft()
        self._sent_lately.append((now, [change["key"] for change in changes]))

    @staticmethod
    def _format_ts(epoch: float) -> str:
        """Format an epoch timestamp as ISO 8601."""
        from datetime import datetime, timezone
        dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
