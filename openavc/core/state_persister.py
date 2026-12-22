"""
StatePersister — saves persistent variable values to disk.

Watches for changes to variables marked with persist=True and writes
their current values to <project_dir>/state.json. On startup, loads
saved values so they survive server restarts.

The file is written on a debounced 1-second interval to avoid disk
thrashing when multiple variables change rapidly, off the event loop, and
on disk before the write counts as done (utils/fileio), so a power cut
moments after a change cannot bring the file back empty.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from pathlib import Path
from typing import Any

from openavc.core.state_store import is_flat_primitive
from openavc.utils.background import failure_logger
from openavc.utils.fileio import atomic_write_bytes, TempName
from openavc.utils.logger import get_logger

log = get_logger(__name__)

# Sentinel distinguishing "key absent from the store" from "key present and
# holding None". A persistent variable can legitimately hold None (a cleared
# selection, "no source") — that must survive a restart, not revert to its
# default — so _write() persists a present None but skips a key that was
# never set.
_MISSING = object()




class StatePersister:
    """Persists selected state keys to a JSON file with debounced writes."""

    #: How long a write the disk refused waits before it is tried again.
    RETRY_SECONDS = 30.0

    def __init__(self, state_file: Path, state_store: Any) -> None:
        self._state_file = state_file
        self._state_store = state_store
        self._persistent_keys: set[str] = set()
        self._dirty = False
        self._sub_ids: list[str] = []
        self._flush_task: asyncio.Task | None = None
        self._stopped = False
        # Writes go one at a time and in the order their values were read
        # (``_prepare`` numbers them, ``_commit`` drops an older one).
        self._commit_lock = threading.Lock()
        self._prepared = 0
        self._committed = 0
        # A run of refused writes is logged once, at its first.
        self._failing = False

    def load(self) -> dict[str, Any]:
        """Load persisted values from disk. Returns dict of key -> value.

        Non-primitive values are dropped and logged — the store holds flat
        primitives only, and the load path must not be a back door for nested
        objects. A corrupt or non-dict file is quarantined (moved to
        ``state.json.corrupt``) rather than silently overwritten, so it can be
        inspected/recovered instead of becoming silent total data loss.
        """
        if not self._state_file.exists():
            log.debug("No state.json found, starting fresh")
            return {}
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            log.warning(f"state.json is corrupt, quarantining: {e}")
            self._quarantine("corrupt")
            return {}
        except OSError as e:
            # Transient I/O error (locked/permission) — leave the possibly-fine
            # file in place rather than quarantining it.
            log.warning(f"Failed to read state.json: {e}")
            return {}
        if not isinstance(data, dict):
            log.warning("state.json is not a dict, quarantining")
            self._quarantine("malformed")
            return {}
        clean: dict[str, Any] = {}
        for key, value in data.items():
            if is_flat_primitive(value):
                clean[key] = value
            else:
                log.warning(
                    "Dropping non-primitive persisted value for %r (%s)",
                    key,
                    type(value).__name__,
                )
        log.info(f"Loaded {len(clean)} persisted value(s) from state.json")
        return clean

    def _quarantine(self, reason: str) -> None:
        """Move an unusable state.json aside so it isn't silently overwritten."""
        quarantine = self._state_file.parent / (self._state_file.name + ".corrupt")
        try:
            os.replace(str(self._state_file), str(quarantine))
            log.warning("Moved %s state.json to %s", reason, quarantine.name)
        except OSError as e:
            log.warning("Could not quarantine state.json: %s", e)

    def start(self, persistent_keys: set[str]) -> None:
        """Subscribe to changes on the given state keys, in place of any it
        held (a key-set update made while stopped subscribes too)."""
        for sub_id in self._sub_ids:
            self._state_store.unsubscribe(sub_id)
        self._sub_ids.clear()
        self._persistent_keys = persistent_keys
        self._stopped = False
        for key in persistent_keys:
            sub_id = self._state_store.subscribe(
                key, self._on_state_change
            )
            self._sub_ids.append(sub_id)
        if persistent_keys:
            log.info(f"Watching {len(persistent_keys)} persistent variable(s)")

    def resume(self, persistent_keys: set[str]) -> None:
        """Start again after a ``stop`` (a project replace, which seeded the
        store from the state.json it put in place, or put the previous one
        back): watching ``persistent_keys``, and the values the store holds
        written now, since one changed while stopped was not."""
        self.start(persistent_keys)
        self._write()

    def update_keys(self, persistent_keys: set[str]) -> None:
        """Update the set of watched keys (called on reload).

        Flush any pending write against the *current* key set before swapping,
        so an in-flight debounced flush can't fire against the new set and lose
        or mis-write a value when a reload races a recent change.

        When variables are de-persisted (their keys drop out of the set),
        rewrite state.json immediately so their stale values don't survive to
        the next restart — ``_write()`` only emits the *current* persistent
        keys, which prunes the removed ones from disk.
        """
        # Commit the pending change under the OLD key set, then stop the
        # debounce so a queued flush can't land against the swapped set.
        self.flush()
        if self._flush_task and not self._flush_task.done():
            self._flush_task.cancel()
        removed = self._persistent_keys - persistent_keys
        # Unsubscribe old
        for sub_id in self._sub_ids:
            self._state_store.unsubscribe(sub_id)
        self._sub_ids.clear()
        # Re-subscribe
        self._persistent_keys = persistent_keys
        for key in persistent_keys:
            sub_id = self._state_store.subscribe(
                key, self._on_state_change
            )
            self._sub_ids.append(sub_id)
        # Prune de-persisted keys from disk so they aren't restored next start.
        if removed and self._state_file.exists():
            self._write()
        self._try_a_refused_write_again()

    @property
    def persistent_keys(self) -> frozenset[str]:
        """The keys watched and saved now."""
        return frozenset(self._persistent_keys)

    def restore_keys(self, persistent_keys: set[str] | frozenset[str]) -> None:
        """Put back the key set a failed project change replaced: watched
        again, and state.json written from the store now. ``update_keys``
        writes only when keys leave, so on its own a value the change pruned
        from the file would stay out of it until the next change."""
        self.update_keys(set(persistent_keys))
        self._write()

    def _on_state_change(self, key: str, old_value: Any, new_value: Any, source: str) -> None:
        """Called when a persistent variable changes."""
        self._dirty = True
        self._schedule_flush()

    def _try_a_refused_write_again(self) -> None:
        """After a key-set update, which ends the task that was to do it."""
        if self._dirty and not self._stopped:
            self._flush_task = None
            self._schedule_flush()

    def _schedule_flush(self) -> None:
        """Set off the debounced write, unless one is on its way."""
        if self._flush_task is None or self._flush_task.done():
            try:
                loop = asyncio.get_running_loop()
                self._flush_task = loop.create_task(self._debounced_flush())
                self._flush_task.add_done_callback(self._on_flush_done)
            except RuntimeError:
                pass  # No event loop (sync context)

    # A failure in the fire-and-forget debounced flush task, logged: an
    # exception raised inside ``_debounced_flush`` (other than the OSError
    # ``_write`` already swallows) would otherwise be lost, and persistence
    # would stop with nothing said.
    _on_flush_done = staticmethod(failure_logger(log, "State persister flush task failed"))

    async def _debounced_flush(self) -> None:
        """Wait 1 second, then write while anything is unwritten. The write
        and its flush to disk run off the event loop (``_commit``), so a
        slow disk never holds a press; a change made while one is being
        written is written next, by this same task, and a write the disk
        refused is tried again every ``RETRY_SECONDS`` until it lands or the
        persister stops."""
        await asyncio.sleep(1.0)
        while self._dirty and not self._stopped:
            prepared = self._prepare()
            if prepared is None:
                return
            if not await asyncio.to_thread(self._commit, *prepared):
                await asyncio.sleep(self.RETRY_SECONDS)

    def flush(self) -> None:
        """Immediately write any pending changes to disk, a write still
        running off the event loop included: on disk before this returns."""
        if self._dirty or self._prepared > self._committed:
            self._write()

    def stop(self) -> None:
        """Flush pending writes and unsubscribe. From then until ``start``
        nothing is written, whatever is asked of it (a key-set update or its
        undo, run by a reload while the project's files are being replaced),
        so a stopped persister cannot write the store's values over a
        state.json put in place meanwhile."""
        self.flush()
        with self._commit_lock:
            self._stopped = True
        if self._flush_task and not self._flush_task.done():
            self._flush_task.cancel()
        for sub_id in self._sub_ids:
            self._state_store.unsubscribe(sub_id)
        self._sub_ids.clear()

    def _values(self) -> dict[str, Any]:
        """The persistent keys' current values; a key never set is left out,
        and None is a first-class, persisted value."""
        values = {key: self._state_store.get(key, _MISSING) for key in self._persistent_keys}
        return {key: value for key, value in values.items() if value is not _MISSING}

    def _write(self) -> None:
        """Write current persistent values to state.json now, on disk before
        this returns; nothing while stopped (``stop``)."""
        prepared = self._prepare()
        if prepared is not None:
            self._commit(*prepared)

    def _prepare(self) -> tuple[int, bytes] | None:
        """The values to write and their place in line, read on the event
        loop where the store is changed; None while stopped, or when they
        cannot be written as JSON (logged). Clears the dirty mark, so a change
        after this is written by the next write."""
        if self._stopped:
            return None
        data = self._values()
        try:
            content = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError):
            log.exception("Failed to write state.json")
            return None
        self._dirty = False
        self._prepared += 1
        return self._prepared, content

    def _commit(self, number: int, content: bytes) -> bool:
        """Write ``content``, the ``number``-th values prepared, to
        state.json (utils/fileio: a power cut leaves the old file or the new
        one, whole). One write at a time, from any thread; values prepared
        before others already written are dropped, and nothing is written
        once stopped, so a write still running when a project replace stops
        the persister never lands over the state.json put in place. False,
        with the dirty mark set again, when the file could not be written."""
        with self._commit_lock:
            if self._stopped or number <= self._committed:
                return True
            try:
                self._state_file.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_bytes(self._state_file, content, temp=TempName(".state_"))
            except OSError:
                if not self._failing:
                    log.exception("Failed to write state.json; tried again every %.0f seconds", self.RETRY_SECONDS)
                self._failing = True
                self._dirty = True
                return False
            if self._failing:
                log.info("state.json written again")
            self._failing = False
            self._committed = number
        log.debug("Persisted variables to state.json")
        return True
