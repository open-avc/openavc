"""Tests for StatePersister — variable persistence to disk."""

import asyncio
import json

import pytest

from openavc.core.state_persister import StatePersister
from openavc.core.state_store import StateStore


@pytest.fixture
def tmp_state_file(tmp_path):
    """Return a Path for state.json inside a temp directory."""
    return tmp_path / "state.json"


@pytest.fixture
def store():
    return StateStore()


@pytest.fixture
def persister(tmp_state_file, store):
    return StatePersister(tmp_state_file, store)


def test_persist_write_on_change(tmp_state_file, store, persister):
    """Changing a persisted variable writes to state.json."""
    store.set("var.room_mode", "standby", source="system")
    persister.start({"var.room_mode"})

    # Change the value
    store.set("var.room_mode", "presentation", source="ui")

    # Force flush (instead of waiting for debounce)
    persister.flush()

    data = json.loads(tmp_state_file.read_text())
    assert data["var.room_mode"] == "presentation"


@pytest.mark.asyncio
async def test_persist_debounce(tmp_state_file, store, persister):
    """Rapid changes result in one write (debounced), not one per change."""
    store.set("var.counter", 0, source="system")
    persister.start({"var.counter"})

    # Rapidly change value many times
    for i in range(1, 11):
        store.set("var.counter", i, source="ui")

    # The debounced flush hasn't fired yet (1s delay)
    assert not tmp_state_file.exists()

    # Wait for the debounced save itself: it runs in a worker thread after the
    # delay, and a slow disk holds it past any fixed wait.
    await persister._flush_task

    # Now the file should exist with the final value
    data = json.loads(tmp_state_file.read_text())
    assert data["var.counter"] == 10


def test_persist_restore_on_startup(tmp_state_file, store, persister):
    """Persisted values are loaded on startup."""
    # Write a state file as if from a previous run
    tmp_state_file.write_text(json.dumps({
        "var.room_mode": "presentation",
        "var.volume": 75,
    }))

    loaded = persister.load()
    assert loaded == {"var.room_mode": "presentation", "var.volume": 75}


def test_persist_overrides_default(tmp_state_file, store):
    """Persisted value takes priority over default."""
    # Pre-write state file
    tmp_state_file.write_text(json.dumps({"var.mode": "active"}))

    persister = StatePersister(tmp_state_file, store)
    persisted = persister.load()

    # Simulate engine startup logic: use persisted if available, else default
    default_value = "standby"
    key = "var.mode"
    if key in persisted:
        store.set(key, persisted[key], source="system")
    else:
        store.set(key, default_value, source="system")

    assert store.get("var.mode") == "active"


def test_persist_non_persisted_uses_default(tmp_state_file, store):
    """Non-persisted variables still use their default value."""
    # State file has a value, but the variable is not marked as persist
    tmp_state_file.write_text(json.dumps({"var.other": "saved_value"}))

    persister = StatePersister(tmp_state_file, store)
    persisted = persister.load()

    # Simulate: var.temp is NOT persistent, so use default
    key = "var.temp"
    default_value = "default"
    if key in persisted:
        store.set(key, persisted[key], source="system")
    else:
        store.set(key, default_value, source="system")

    assert store.get("var.temp") == "default"


def test_persist_missing_file(tmp_state_file, store, persister):
    """Missing state.json starts fresh without error."""
    assert not tmp_state_file.exists()
    loaded = persister.load()
    assert loaded == {}


def test_persist_flush_on_shutdown(tmp_state_file, store, persister):
    """Pending writes are flushed on stop()."""
    store.set("var.mode", "standby", source="system")
    persister.start({"var.mode"})

    # Change value (makes it dirty)
    store.set("var.mode", "active", source="ui")

    # Stop flushes pending writes
    persister.stop()

    data = json.loads(tmp_state_file.read_text())
    assert data["var.mode"] == "active"


def test_persist_not_in_export(tmp_state_file, store, persister):
    """State.json is separate from project.avc (not in project export)."""
    store.set("var.mode", "standby", source="system")
    persister.start({"var.mode"})

    # Change value to trigger a write
    store.set("var.mode", "active", source="ui")
    persister.flush()

    # The state file lives alongside project.avc but is a separate file
    assert tmp_state_file.name == "state.json"
    assert tmp_state_file.exists()

    # Verify it's not a .avc file — it's instance-specific runtime state
    assert tmp_state_file.suffix == ".json"
    assert "state" in tmp_state_file.stem


def test_persist_explicit_none_survives(tmp_state_file, store, persister):
    """A persistent variable explicitly set to None persists as null (not
    dropped), so it survives a restart instead of reverting to its default —
    and a sibling write doesn't wipe it either."""
    store.set("var.source", "hdmi1", source="system")
    persister.start({"var.source", "var.label"})

    # Clear the selection to None, and write a sibling so a single flush
    # captures both keys together.
    store.set("var.source", None, source="ui")
    store.set("var.label", "Main", source="ui")
    persister.flush()

    data = json.loads(tmp_state_file.read_text())
    assert "var.source" in data         # present...
    assert data["var.source"] is None   # ...and null, not silently dropped
    assert data["var.label"] == "Main"  # the None didn't wipe the sibling

    # And it reloads as None (present key wins over the default fallback).
    assert persister.load()["var.source"] is None


def test_write_does_not_raise_on_non_serializable(tmp_state_file, store, persister):
    """A non-serializable value in the store is caught and logged inside
    _write(), not raised out into shutdown or the debounced flush task.

    StateStore.set() now rejects non-primitives, so the bad value is injected
    straight into the backing dict — this still exercises the persister's own
    json.dumps try/except (defense-in-depth for any value that reaches the
    store by another path)."""
    store.set("var.ok", "fine", source="system")
    store._store["var.bad"] = {1, 2, 3}  # bypass the flat-primitive guard; a set is not JSON-serializable
    persister.start({"var.ok", "var.bad"})

    persister._write()  # must not raise (json.dumps is now inside the try)

    # The dump of the whole dict failed, so nothing was committed.
    assert not tmp_state_file.exists()


@pytest.mark.asyncio
async def test_flush_task_failure_is_surfaced(persister, caplog):
    """A failure inside the fire-and-forget flush task is logged via the done
    callback, not silently swallowed."""
    import logging

    async def boom():
        raise RuntimeError("kaboom")

    task = asyncio.create_task(boom())
    try:
        await task
    except RuntimeError:
        pass

    with caplog.at_level(logging.ERROR):
        persister._on_flush_done(task)  # retrieves + logs the exception

    assert "flush task failed" in caplog.text.lower()


@pytest.mark.asyncio
async def test_update_keys_flushes_pending_before_swap(tmp_state_file, store):
    """A reload (update_keys) that races a recent change flushes the pending
    write under the OLD key set before swapping, so the change isn't lost to a
    debounce that would otherwise fire against the new set."""
    persister = StatePersister(tmp_state_file, store)
    store.set("var.a", "old", source="system")
    persister.start({"var.a"})

    # A change schedules a 1s debounced flush that hasn't fired yet.
    store.set("var.a", "new", source="ui")
    assert persister._dirty
    assert not tmp_state_file.exists()

    # Reload swaps the watched set within the debounce window.
    persister.update_keys({"var.a"})

    # The pending change is already on disk, flushed before the swap.
    data = json.loads(tmp_state_file.read_text())
    assert data["var.a"] == "new"
    persister.stop()


def test_load_drops_non_primitive_values(tmp_state_file, store, persister):
    """load() keeps only flat primitives; nested objects/arrays are dropped so
    they can't violate the store's primitives-only invariant on the load path."""
    tmp_state_file.write_text(json.dumps({
        "var.ok": "x",
        "var.num": 7,
        "var.flag": True,
        "var.nothing": None,
        "var.obj": {"nested": 1},
        "var.list": [1, 2, 3],
    }))

    loaded = persister.load()

    assert loaded == {
        "var.ok": "x",
        "var.num": 7,
        "var.flag": True,
        "var.nothing": None,
    }
    assert "var.obj" not in loaded
    assert "var.list" not in loaded


def test_load_quarantines_corrupt_file(tmp_state_file, store, persister):
    """A corrupt state.json is moved aside (not silently overwritten) so it can
    be recovered, and load() starts fresh."""
    tmp_state_file.write_text("{ this is not valid json")

    assert persister.load() == {}

    quarantine = tmp_state_file.parent / "state.json.corrupt"
    assert quarantine.exists()
    assert not tmp_state_file.exists()


def test_load_quarantines_non_dict_file(tmp_state_file, store, persister):
    """A valid-JSON-but-non-dict state.json is also quarantined."""
    tmp_state_file.write_text(json.dumps([1, 2, 3]))

    assert persister.load() == {}

    quarantine = tmp_state_file.parent / "state.json.corrupt"
    assert quarantine.exists()


def test_a_stopped_persister_writes_nothing_until_it_starts_again(tmp_state_file, store):
    """A project replace stops the persister and puts another state.json in
    place; the reload's key-set update, and its undo when the reload fails,
    used to write the running values over that file."""
    persister = StatePersister(tmp_state_file, store)
    store.set("var.a", "running", source="system")
    store.set("var.b", "running", source="system")
    persister.start({"var.a", "var.b"})
    persister.stop()
    tmp_state_file.write_text(json.dumps({"var.a": "restored"}))

    persister.update_keys({"var.a"})
    persister.restore_keys({"var.a", "var.b"})
    persister.flush()

    assert json.loads(tmp_state_file.read_text()) == {"var.a": "restored"}

    persister.resume({"var.a", "var.b"})

    assert json.loads(tmp_state_file.read_text()) == {"var.a": "running", "var.b": "running"}
    persister.stop()


# --- Writes off the event loop, in order -------------------------------------
#
# The debounced write and its flush to disk run in a worker thread, so a slow
# disk never holds a press. Values are read on the loop and numbered there;
# a write of older values never lands over newer ones, and none lands once
# the persister is stopped (a project replace puts another state.json in
# place then).


@pytest.mark.asyncio
async def test_the_debounced_write_runs_off_the_event_loop(tmp_state_file, store, monkeypatch):
    import threading

    persister = StatePersister(tmp_state_file, store)
    store.set("var.a", 1, source="system")
    persister.start({"var.a"})
    loop_thread = threading.get_ident()
    threads = []
    commit = persister._commit

    def watched(number, content):
        threads.append(threading.get_ident())
        return commit(number, content)

    monkeypatch.setattr(persister, "_commit", watched)

    store.set("var.a", 2, source="ui")
    await persister._flush_task

    assert threads and all(t != loop_thread for t in threads)
    assert json.loads(tmp_state_file.read_text()) == {"var.a": 2}
    persister.stop()


def test_older_values_never_land_over_newer_ones(tmp_state_file, store):
    persister = StatePersister(tmp_state_file, store)
    store.set("var.a", "first", source="system")
    persister.start({"var.a"})
    older = persister._prepare()
    store.set("var.a", "second", source="ui")
    newer = persister._prepare()

    persister._commit(*newer)
    persister._commit(*older)

    assert json.loads(tmp_state_file.read_text()) == {"var.a": "second"}
    persister.stop()


def test_a_write_prepared_before_a_stop_is_on_disk_when_the_stop_returns(tmp_state_file, store):
    """The debounced task has read the values but its thread has not written
    them yet when the stop comes: the stop writes them itself, and the
    thread's write, arriving after, writes nothing."""
    persister = StatePersister(tmp_state_file, store)
    store.set("var.a", "before", source="system")
    persister.start({"var.a"})
    store.set("var.a", "pressed", source="ui")
    in_flight = persister._prepare()

    persister.stop()
    assert json.loads(tmp_state_file.read_text()) == {"var.a": "pressed"}

    tmp_state_file.write_text(json.dumps({"var.a": "put in place by a replace"}))
    persister._commit(*in_flight)
    assert json.loads(tmp_state_file.read_text()) == {"var.a": "put in place by a replace"}


@pytest.mark.asyncio
async def test_a_change_made_while_a_write_runs_is_written_next(tmp_state_file, store, monkeypatch):
    import threading

    persister = StatePersister(tmp_state_file, store)
    store.set("var.a", 0, source="system")
    persister.start({"var.a"})
    commit = persister._commit
    loop = asyncio.get_running_loop()
    changed_during = []

    def slow(number, content):
        # The first write is still running when a press changes the value
        # again, on the event loop as every change is.
        if not changed_during:
            changed_during.append(True)
            done = threading.Event()
            loop.call_soon_threadsafe(lambda: (store.set("var.a", 2, source="ui"), done.set()))
            done.wait(5)
        return commit(number, content)

    monkeypatch.setattr(persister, "_commit", slow)

    store.set("var.a", 1, source="ui")
    await persister._flush_task

    assert json.loads(tmp_state_file.read_text()) == {"var.a": 2}
    persister.stop()


def test_a_write_that_fails_is_tried_again_by_the_next_flush(tmp_state_file, store, monkeypatch):
    persister = StatePersister(tmp_state_file, store)
    store.set("var.a", "kept", source="system")
    persister.start({"var.a"})
    store.set("var.a", "pressed", source="ui")

    def full(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("openavc.core.state_persister.atomic_write_bytes", full)
    persister.flush()
    assert not tmp_state_file.exists()
    assert persister._dirty

    monkeypatch.undo()
    persister.flush()
    assert json.loads(tmp_state_file.read_text()) == {"var.a": "pressed"}
    persister.stop()


async def test_a_debounced_write_that_fails_is_tried_again_without_another_change(tmp_state_file, store, monkeypatch):
    """A value set once while the disk refused the write would otherwise wait
    for the next change to a saved variable, and a power cut before it would
    lose the value though the disk had room again."""
    import errno

    from openavc.core import state_persister

    monkeypatch.setattr(StatePersister, "RETRY_SECONDS", 0.01)
    writes = {"n": 0}
    real = state_persister.atomic_write_bytes

    def refused_once(*args, **kwargs):
        writes["n"] += 1
        if writes["n"] == 1:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(*args, **kwargs)

    monkeypatch.setattr(state_persister, "atomic_write_bytes", refused_once)
    persister = StatePersister(tmp_state_file, store)
    store.set("var.a", "kept", source="system")
    persister.start({"var.a"})
    store.set("var.a", "pressed", source="ui")

    await persister._flush_task

    assert json.loads(tmp_state_file.read_text()) == {"var.a": "pressed"}
    persister.stop()


@pytest.mark.asyncio
async def test_a_save_the_disk_refused_is_tried_again_after_a_project_change(
    tmp_state_file, store, persister, monkeypatch,
):
    """The project change ended the retry, and the value waited in memory for
    the next change to any saved variable."""
    persister.start({"var.level"})
    from openavc.core import state_persister

    def full_disk(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(state_persister, "atomic_write_bytes", full_disk)
    store.set("var.level", 7, source="ui")
    persister.update_keys({"var.level", "var.source"})
    monkeypatch.undo()

    # The retry itself, not a fixed wait: a slow disk holds it past any.
    await persister._flush_task

    assert json.loads(tmp_state_file.read_text())["var.level"] == 7
    persister.stop()
