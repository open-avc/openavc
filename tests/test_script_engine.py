"""Tests for ScriptEngine and script_api."""

import asyncio
import textwrap
import threading
import types

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.core.device_manager import DeviceManager
from openavc.core import script_api
from openavc.core.script_engine import LoadedScript, ScriptEngine
from tests.helpers import wait_for_condition


@pytest.fixture
def subsystems():
    """Wired StateStore + EventBus + DeviceManager."""
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    devices = DeviceManager(state, events)
    return state, events, devices


@pytest.fixture
def script_dir(tmp_path):
    """Temp directory with a scripts/ subdirectory."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    return tmp_path


@pytest.fixture
def engine(subsystems, script_dir):
    """ScriptEngine instance with script_api installed."""
    state, events, devices = subsystems
    se = ScriptEngine(state, events, devices, script_dir)
    se.install()
    yield se
    se.unload_all()


def _write_script(script_dir, filename, code):
    """Helper to write a script file into the scripts/ subdirectory."""
    path = script_dir / "scripts" / filename
    path.write_text(textwrap.dedent(code), encoding="utf-8")
    return path


# --- Tests ---


async def test_load_state_change_handler(engine, subsystems, script_dir):
    """Script with @on_state_change gets called when state changes."""
    state, events, devices = subsystems

    _write_script(script_dir, "test1.py", """\
        from openavc import on_state_change, state

        @on_state_change("device.proj1.power")
        async def handle(key, old_value, new_value):
            state.set("var.result", f"got:{new_value}")
    """)

    count = engine.load_scripts([{"id": "test1", "file": "test1.py", "enabled": True}])
    assert count == 1

    state.set("device.proj1.power", "on", source="driver")
    # Allow async task to run
    await asyncio.sleep(0.05)

    assert state.get("var.result") == "got:on"


async def test_load_event_handler(engine, subsystems, script_dir):
    """Script with @on_event gets called when event is emitted."""
    state, events, devices = subsystems

    _write_script(script_dir, "test2.py", """\
        from openavc import on_event, state

        @on_event("custom.test")
        async def handle(event):
            state.set("var.event_fired", event.get("msg", ""))
    """)

    engine.load_scripts([{"id": "test2", "file": "test2.py", "enabled": True}])
    await events.emit("custom.test", {"msg": "hello"})
    assert state.get("var.event_fired") == "hello"


async def test_disabled_script_not_loaded(engine, script_dir):
    """Scripts with enabled=False are skipped."""
    _write_script(script_dir, "skip.py", """\
        from openavc import on_event
        @on_event("should.not.register")
        async def handle(event):
            pass
    """)

    count = engine.load_scripts([{"id": "skip", "file": "skip.py", "enabled": False}])
    assert count == 0


async def test_missing_script_file(engine, script_dir):
    """Missing script file is logged, not raised."""
    count = engine.load_scripts([{"id": "missing", "file": "nope.py", "enabled": True}])
    assert count == 0


async def test_handler_error_is_caught(engine, subsystems, script_dir):
    """Handler exceptions are caught and logged, not propagated."""
    state, events, devices = subsystems

    _write_script(script_dir, "bad.py", """\
        from openavc import on_event

        @on_event("boom")
        async def handle(event):
            raise RuntimeError("script error")
    """)

    engine.load_scripts([{"id": "bad", "file": "bad.py", "enabled": True}])
    # Should not raise
    await events.emit("boom")


async def test_state_handler_error_is_caught(engine, subsystems, script_dir):
    """State handler exceptions are caught and logged."""
    state, events, devices = subsystems

    _write_script(script_dir, "bad_state.py", """\
        from openavc import on_state_change

        @on_state_change("var.x")
        def handle(key, old_value, new_value):
            raise ValueError("bad state handler")
    """)

    engine.load_scripts([{"id": "bad_state", "file": "bad_state.py", "enabled": True}])
    # Should not raise
    state.set("var.x", "test")


async def test_unload_removes_handlers(engine, subsystems, script_dir):
    """unload_all removes all registered handlers."""
    state, events, devices = subsystems

    _write_script(script_dir, "unload.py", """\
        from openavc import on_event, on_state_change

        @on_event("test.unload")
        async def h1(event):
            pass

        @on_state_change("var.unload")
        def h2(key, old, new):
            pass
    """)

    engine.load_scripts([{"id": "unload", "file": "unload.py", "enabled": True}])
    loaded = engine._scripts["unload"]
    assert len(loaded.event_handler_ids) == 1
    assert len(loaded.state_sub_ids) == 1

    engine.unload_all()
    assert engine._scripts == {}
    assert engine.handler_count() == 0
    assert loaded.unloaded


async def test_reload_scripts(engine, subsystems, script_dir):
    """reload_scripts unloads old handlers and loads new ones."""
    state, events, devices = subsystems

    _write_script(script_dir, "reload.py", """\
        from openavc import on_state_change, state

        @on_state_change("var.input")
        async def handle(key, old_value, new_value):
            state.set("var.output", f"v1:{new_value}")
    """)

    scripts = [{"id": "reload", "file": "reload.py", "enabled": True}]
    engine.load_scripts(scripts)

    state.set("var.input", "a")
    await asyncio.sleep(0.05)
    assert state.get("var.output") == "v1:a"

    # Rewrite script with different logic
    _write_script(script_dir, "reload.py", """\
        from openavc import on_state_change, state

        @on_state_change("var.input")
        async def handle(key, old_value, new_value):
            state.set("var.output", f"v2:{new_value}")
    """)

    engine.reload_scripts(scripts)
    state.set("var.input", "b")
    await asyncio.sleep(0.05)
    assert state.get("var.output") == "v2:b"


async def test_multiple_handlers_in_one_script(engine, subsystems, script_dir):
    """A script can register multiple handlers."""
    state, events, devices = subsystems

    _write_script(script_dir, "multi.py", """\
        from openavc import on_event, on_state_change, state

        @on_event("custom.a")
        async def h1(event):
            state.set("var.a", "yes")

        @on_state_change("var.trigger")
        async def h2(key, old, new):
            state.set("var.b", "yes")
    """)

    count = engine.load_scripts([{"id": "multi", "file": "multi.py", "enabled": True}])
    assert count == 2


async def test_device_proxy(engine, subsystems, script_dir):
    """devices proxy can list devices (empty in test)."""
    result = script_api.devices.list()
    assert result == []


async def test_state_proxy(engine, subsystems, script_dir):
    """state proxy delegates to real StateStore."""
    state, events, devices = subsystems

    script_api.state.set("var.proxy_test", "hello")
    assert state.get("var.proxy_test") == "hello"
    assert script_api.state.get("var.proxy_test") == "hello"


async def test_openavc_importable(engine):
    """After install(), 'import openavc' works."""
    import openavc
    assert hasattr(openavc, "on_event")
    assert hasattr(openavc, "on_state_change")
    assert hasattr(openavc, "devices")
    assert hasattr(openavc, "state")
    assert hasattr(openavc, "log")
    assert hasattr(openavc, "delay")


# ===== get_callable_functions =====


def test_get_callable_functions(engine, script_dir):
    """Returns callable functions from loaded scripts."""
    _write_script(script_dir, "room.py", """
        def toggle_power():
            \"\"\"Toggle room power.\"\"\"
            pass

        def select_source(name):
            pass

        def _private_helper():
            pass
    """)
    engine.load_scripts([{"id": "room", "file": "room.py", "enabled": True}])

    functions = engine.get_callable_functions()
    names = [f["function"] for f in functions]
    assert "toggle_power" in names
    assert "select_source" in names
    assert "_private_helper" not in names

    # Check doc is included
    toggle = next(f for f in functions if f["function"] == "toggle_power")
    assert toggle["script"] == "room"
    assert "Toggle room power" in toggle["doc"]


def test_get_callable_functions_empty(engine):
    """No scripts loaded returns empty list."""
    assert engine.get_callable_functions() == []


# ===== scripts-dir path containment =====


async def test_script_path_traversal_is_refused(engine, subsystems, script_dir):
    """A scripts[].file that escapes the scripts dir is refused, not exec'd."""
    state, events, devices = subsystems

    # Plant a file OUTSIDE scripts/ that would set state if it were exec'd.
    evil = script_dir / "evil.py"
    evil.write_text(
        "from openavc import state\nstate.set('var.pwned', 'yes')\n", encoding="utf-8"
    )

    count = engine.load_scripts(
        [{"id": "evil", "file": "../evil.py", "enabled": True}]
    )
    assert count == 0
    assert state.get("var.pwned") is None  # never executed
    assert "evil" in engine.get_load_errors()
    assert "escape" in engine.get_load_errors()["evil"].lower()


async def test_script_absolute_path_is_refused(engine, subsystems, script_dir, tmp_path):
    """An absolute scripts[].file path is refused."""
    state, events, devices = subsystems
    outside = tmp_path / "outside.py"
    outside.write_text(
        "from openavc import state\nstate.set('var.pwned2', 'yes')\n", encoding="utf-8"
    )
    count = engine.load_scripts(
        [{"id": "abs", "file": str(outside), "enabled": True}]
    )
    assert count == 0
    assert state.get("var.pwned2") is None
    assert "abs" in engine.get_load_errors()


# ===== @on_event handlers take a single Event argument =====


async def test_event_handler_receives_event_object(engine, subsystems, script_dir):
    """The handler's one argument is an Event — name plus payload access."""
    state, events, devices = subsystems

    _write_script(script_dir, "evt.py", """\
        from openavc import on_event, state

        @on_event("custom.shape")
        async def handle(event):
            state.set("var.name", event.name)
            state.set("var.attr", event.msg)
            state.set("var.get", event.get("missing", "fallback"))
            state.set("var.payload_key", list(event.payload)[0])
    """)

    engine.load_scripts([{"id": "evt", "file": "evt.py", "enabled": True}])
    await events.emit("custom.shape", {"msg": "hi"})

    assert state.get("var.name") == "custom.shape"
    assert state.get("var.attr") == "hi"
    assert state.get("var.get") == "fallback"
    assert state.get("var.payload_key") == "msg"


async def test_two_param_event_handler_refused_at_load(engine, subsystems, script_dir):
    """The removed (event_name, payload) form fails the load, naming the handler.

    It must not register and then blow up with a TypeError the first time the
    event fires — that surfaces as "my script silently doesn't work".
    """
    state, events, devices = subsystems

    _write_script(script_dir, "legacy.py", """\
        from openavc import on_event, state

        @on_event("custom.legacy")
        async def handle(event, payload):
            state.set("var.legacy_ran", "yes")
    """)

    count = engine.load_scripts(
        [{"id": "legacy", "file": "legacy.py", "enabled": True}]
    )

    assert count == 0
    errors = engine.get_load_errors()
    assert "legacy" in errors
    assert "handle" in errors["legacy"]
    assert "single argument" in errors["legacy"]

    # Nothing registered, so firing the event does nothing.
    await events.emit("custom.legacy", {})
    assert state.get("var.legacy_ran") is None


async def test_flexible_event_handler_signatures_still_load(
    engine, subsystems, script_dir
):
    """Anything that CAN take one positional arg is fine — only arity is checked.

    *args and extra-with-defaults are legitimate handlers; the check must not
    reject them just because the parameter count isn't literally 1.
    """
    state, events, devices = subsystems

    _write_script(script_dir, "flex.py", """\
        from openavc import on_event, state

        @on_event("custom.star")
        async def star(*args):
            state.set("var.star", args[0].name)

        @on_event("custom.default")
        async def with_default(event, extra=None):
            state.set("var.default", event.name)
    """)

    count = engine.load_scripts([{"id": "flex", "file": "flex.py", "enabled": True}])
    assert count == 2
    assert engine.get_load_errors().get("flex") is None

    await events.emit("custom.star", {})
    await events.emit("custom.default", {})
    assert state.get("var.star") == "custom.star"
    assert state.get("var.default") == "custom.default"


async def test_two_param_handler_refusal_keeps_running_version_on_reload(
    engine, subsystems, script_dir
):
    """A bad-signature hot-reload leaves the loaded version registered.

    The arity check runs in import phase 1, so it inherits the existing
    "a failed re-import doesn't disturb the running script" guarantee.
    """
    state, events, devices = subsystems

    _write_script(script_dir, "hot.py", """\
        from openavc import on_event, state

        @on_event("custom.hot")
        async def handle(event):
            state.set("var.version", "v1")
    """)
    engine.load_scripts([{"id": "hot", "file": "hot.py", "enabled": True}])
    await events.emit("custom.hot", {})
    assert state.get("var.version") == "v1"

    # Rewrite with the dead signature and hot-reload.
    _write_script(script_dir, "hot.py", """\
        from openavc import on_event, state

        @on_event("custom.hot")
        async def handle(event, payload):
            state.set("var.version", "v2")
    """)
    result = engine.reload_script({"id": "hot", "file": "hot.py", "enabled": True})
    assert result["status"] == "error"
    assert "single argument" in result["error"]
    assert result["old_script_preserved"] is True

    # v1 is still the one running.
    state.set("var.version", "cleared")
    await events.emit("custom.hot", {})
    assert state.get("var.version") == "v1"


# ===== bounded state-change cascade =====


async def test_state_cascade_depth_is_bounded(engine, subsystems, script_dir):
    """A self-feeding async @on_state_change loop is capped, not unbounded."""
    state, events, devices = subsystems

    _write_script(script_dir, "loop.py", """\
        from openavc import on_state_change, state

        @on_state_change("var.counter")
        async def bump(key, old_value, new_value):
            state.set("var.counter", (new_value or 0) + 1)
    """)
    engine.load_scripts([{"id": "loop", "file": "loop.py", "enabled": True}])

    state.set("var.counter", 0, source="test")
    # Let the cascade run to its bound.
    await asyncio.sleep(0.2)

    capped = state.get("var.counter")
    # Each of the MAX nested hops increments once; the loop then stops.
    assert capped == engine.MAX_STATE_HANDLER_DEPTH

    # Confirm it has truly stopped (not merely slow): value is stable.
    await asyncio.sleep(0.1)
    assert state.get("var.counter") == engine.MAX_STATE_HANDLER_DEPTH


# ===== async state handlers get a timeout + surface errors =====


async def test_async_state_handler_error_surfaces(engine, subsystems, script_dir):
    """An exception inside an async @on_state_change body emits script.error."""
    state, events, devices = subsystems

    seen: list[dict] = []
    events.on("script.error", lambda e, p: seen.append(p))

    _write_script(script_dir, "raiser.py", """\
        from openavc import on_state_change

        @on_state_change("var.trigger")
        async def boom(key, old_value, new_value):
            raise RuntimeError("kaboom")
    """)
    engine.load_scripts([{"id": "raiser", "file": "raiser.py", "enabled": True}])

    state.set("var.trigger", "go")
    await wait_for_condition(
        lambda: any("kaboom" in (p.get("error") or "") for p in seen),
        interval=0.01, message="the handler's error was not reported",
    )
    assert any(p.get("script_id") == "raiser" for p in seen)


async def test_async_state_handler_timeout_surfaces(engine, subsystems, script_dir):
    """An async @on_state_change body that hangs times out and emits script.error."""
    state, events, devices = subsystems
    engine.HANDLER_TIMEOUT = 0.05  # keep the test fast

    seen: list[dict] = []
    events.on("script.error", lambda e, p: seen.append(p))

    _write_script(script_dir, "hang.py", """\
        from openavc import on_state_change, delay

        @on_state_change("var.trigger")
        async def slow(key, old_value, new_value):
            await delay(5)
    """)
    engine.load_scripts([{"id": "hang", "file": "hang.py", "enabled": True}])

    state.set("var.trigger", "go")
    await wait_for_condition(
        lambda: any("timed out" in (p.get("error") or "") for p in seen),
        interval=0.01, message="the handler's timeout was not reported",
    )


# ===== timed-out load thread is a daemon (won't block shutdown) =====


async def test_load_timeout_thread_is_daemon(engine, subsystems, script_dir):
    """A script that blocks at import times out and leaves only a daemon thread."""
    engine.SCRIPT_LOAD_TIMEOUT = 0.1

    _write_script(script_dir, "slow_load.py", """\
        import time
        time.sleep(1)
    """)
    count = engine.load_scripts(
        [{"id": "slow_load", "file": "slow_load.py", "enabled": True}]
    )
    assert count == 0
    assert "slow_load" in engine.get_load_errors()
    assert "timed out" in engine.get_load_errors()["slow_load"]

    # The abandoned load thread must be a daemon so it can't block interpreter
    # shutdown (the bug: ThreadPoolExecutor workers are non-daemon and joined
    # at exit).
    load_threads = [
        t for t in threading.enumerate() if t.name.startswith("script-load-slow_load")
    ]
    assert load_threads, "expected an abandoned load thread"
    assert all(t.daemon for t in load_threads)


# ===== Top-level timers (defer-and-drain): documented pattern works =====


async def test_top_level_timer_materializes(engine, subsystems, script_dir):
    """A top-level after() call (run off-loop during import) still fires."""
    state, events, devices = subsystems

    _write_script(script_dir, "timed.py", """\
        from openavc import after, state

        def fire():
            state.set("var.fired", "yes")

        after(0.05, fire)
    """)
    engine.load_scripts([{"id": "timed", "file": "timed.py", "enabled": True}])
    assert engine.get_load_errors() == {}  # no RuntimeError at load

    await wait_for_condition(
        lambda: state.get("var.fired") == "yes",
        interval=0.01, message="the timer did not fire",
    )


def _ticker_source(version: str, *, then_raise: bool = False) -> str:
    """A script that starts its repeating timer at the top, the way the guide
    and the templates start one, counting its ticks under its own version."""
    tail = '\nraise RuntimeError("broken after its timer")\n' if then_raise else ""
    return (
        "from openavc import every, state\n"
        "\n"
        "def tick():\n"
        f'    state.set("var.ticks_{version}", (state.get("var.ticks_{version}") or 0) + 1)\n'
        "\n"
        "every(0.02, tick)\n"
        f"{tail}"
    )


def _timers_owned_by(script_id: str) -> list[str]:
    return [
        t for t, owner in script_api._timer_owners.items()
        if getattr(owner, "script_id", None) == script_id
    ]


async def test_a_timer_started_at_the_top_of_a_script_survives_its_reload(
    engine, subsystems, script_dir
):
    """An edit reloads the script: the old version's timer stops and the new
    version's starts, so the interval keeps running across Save & Reload."""
    state, _, _ = subsystems
    cfg = {"id": "ticker", "file": "ticker.py", "enabled": True}
    (script_dir / "scripts" / "ticker.py").write_text(_ticker_source("v1"), encoding="utf-8")
    engine.load_scripts([cfg])
    await asyncio.sleep(0.1)
    assert state.get("var.ticks_v1"), "the timer never ticked before the edit"

    (script_dir / "scripts" / "ticker.py").write_text(_ticker_source("v2"), encoding="utf-8")
    assert engine.reload_script(cfg)["status"] == "reloaded"
    # A v1 tick already on the script's thread at the reload may still land.
    await asyncio.sleep(0.03)
    v1_at_reload = state.get("var.ticks_v1")
    await asyncio.sleep(0.15)

    assert state.get("var.ticks_v2"), "the reloaded script's timer never started"
    assert state.get("var.ticks_v1") == v1_at_reload, "the old version's timer is still ticking"
    assert len(_timers_owned_by("ticker")) == 1
    assert script_api._pending_timers == {}


async def test_a_failed_reload_keeps_the_running_timer_and_starts_none(
    engine, subsystems, script_dir
):
    """A new version that raises after starting its timer is not swapped in:
    the running version's timer keeps ticking and the new one never starts."""
    state, _, _ = subsystems
    cfg = {"id": "ticker", "file": "ticker.py", "enabled": True}
    (script_dir / "scripts" / "ticker.py").write_text(_ticker_source("v1"), encoding="utf-8")
    engine.load_scripts([cfg])
    await asyncio.sleep(0.1)

    (script_dir / "scripts" / "ticker.py").write_text(
        _ticker_source("v2", then_raise=True), encoding="utf-8"
    )
    assert engine.reload_script(cfg)["status"] == "error"
    v1_at_reload = state.get("var.ticks_v1")
    await asyncio.sleep(0.15)

    assert state.get("var.ticks_v1") > v1_at_reload, "the running version's timer stopped"
    assert state.get("var.ticks_v2") is None
    assert len(_timers_owned_by("ticker")) == 1
    assert script_api._pending_timers == {}


async def test_a_reload_does_not_run_a_system_started_handler_again(
    engine, subsystems, script_dir
):
    """`system.started` comes once per server start. A reload re-running it
    would re-send a Startup macro's power-on commands at every edit."""
    state, events, _ = subsystems
    source = textwrap.dedent("""\
        from openavc import on_event, state

        @on_event("system.started")
        async def booted(event):
            state.set("var.boots", (state.get("var.boots") or 0) + 1)
    """)
    _write_script(script_dir, "boot.py", source)
    cfg = {"id": "boot", "file": "boot.py", "enabled": True}
    engine.load_scripts([cfg])
    await events.emit("system.started")
    assert state.get("var.boots") == 1

    _write_script(script_dir, "boot.py", source + "\n# edited\n")
    assert engine.reload_script(cfg)["status"] == "reloaded"
    await asyncio.sleep(0.05)
    assert state.get("var.boots") == 1


# ===== per-script reload isolation + preserve-on-failure =====


async def test_reload_script_leaves_peers_running(engine, subsystems, script_dir):
    """Reloading one script doesn't tear down another script's handlers."""
    state, events, devices = subsystems

    _write_script(script_dir, "a.py", """\
        from openavc import on_state_change, state

        @on_state_change("var.a")
        async def ha(key, old, new):
            state.set("var.a_out", f"v1:{new}")
    """)
    _write_script(script_dir, "b.py", """\
        from openavc import on_state_change, state

        @on_state_change("var.b")
        async def hb(key, old, new):
            state.set("var.b_out", f"b:{new}")
    """)
    cfg_a = {"id": "a", "file": "a.py", "enabled": True}
    cfg_b = {"id": "b", "file": "b.py", "enabled": True}
    engine.load_scripts([cfg_a, cfg_b])

    state.set("var.b", "1")
    await asyncio.sleep(0.05)
    assert state.get("var.b_out") == "b:1"

    # Rewrite + reload ONLY script a.
    _write_script(script_dir, "a.py", """\
        from openavc import on_state_change, state

        @on_state_change("var.a")
        async def ha(key, old, new):
            state.set("var.a_out", f"v2:{new}")
    """)
    result = engine.reload_script(cfg_a)
    assert result["status"] == "reloaded"

    # a's new behavior is live...
    state.set("var.a", "x")
    await asyncio.sleep(0.05)
    assert state.get("var.a_out") == "v2:x"

    # ...and b's handler still fires (it was never torn down).
    state.set("var.b", "2")
    await asyncio.sleep(0.05)
    assert state.get("var.b_out") == "b:2"
    # b kept its single subscription; a was swapped, not duplicated.
    assert len(engine._scripts["b"].state_sub_ids) == 1
    assert len(engine._scripts["a"].state_sub_ids) == 1


async def test_reload_script_preserves_old_on_failure(engine, subsystems, script_dir):
    """If the new version fails to import, the old version stays active."""
    state, events, devices = subsystems

    _write_script(script_dir, "p.py", """\
        from openavc import on_state_change, state

        @on_state_change("var.in")
        async def h(key, old, new):
            state.set("var.out", f"good:{new}")
    """)
    cfg = {"id": "p", "file": "p.py", "enabled": True}
    engine.load_scripts([cfg])

    state.set("var.in", "1")
    await asyncio.sleep(0.05)
    assert state.get("var.out") == "good:1"

    # Break the source and reload — import must fail.
    _write_script(script_dir, "p.py", """\
        from openavc import on_state_change, state
        raise RuntimeError("broken on import")
    """)
    result = engine.reload_script(cfg)
    assert result["status"] == "error"
    assert result["old_script_preserved"] is True
    assert "broken on import" in result["error"]

    # The previously loaded handler is still serving.
    state.set("var.in", "2")
    await asyncio.sleep(0.05)
    assert state.get("var.out") == "good:2"


# ===== per-script timer ownership =====


async def test_cancel_script_timers_is_scoped():
    """cancel_script_timers only cancels the owning script's timers."""
    script_api.stop_all_timers()  # clean slate
    alpha = LoadedScript("alpha", types.ModuleType("alpha"))
    beta = LoadedScript("beta", types.ModuleType("beta"))

    with script_api.current_script_context(alpha):
        t_alpha = script_api.every(100, lambda: None)
    with script_api.current_script_context(beta):
        t_beta = script_api.every(100, lambda: None)

    assert script_api._timer_owners.get(t_alpha) is alpha
    assert script_api._timer_owners.get(t_beta) is beta

    cancelled = script_api.cancel_script_timers(alpha)
    assert cancelled == 1
    assert t_alpha not in script_api._active_timers
    assert t_beta in script_api._active_timers  # beta untouched

    script_api.stop_all_timers()


# --- Macro call chain survives the script boundary ---


async def test_macro_chain_survives_script_boundary(subsystems):
    """A macro that drives a handler which re-enters the same macro via the
    script proxy must hit the engine's circular guard, not restart the chain."""
    from openavc.core.macro_engine import MacroEngine

    state, events, devices = subsystems
    macro_engine = MacroEngine(state, events, devices)
    macro_engine.load_macros([{
        "id": "loop_macro",
        "name": "Loop",
        "steps": [{"action": "event.emit", "event": "loop.go"}],
    }])

    proxy = script_api._MacroProxy()
    proxy._bind(macro_engine)

    runs: list[int] = []
    reentry_errors: list[str] = []

    async def handler(event, payload):
        runs.append(1)
        if len(runs) > 15:
            return  # safety brake against pre-fix runaway re-entry
        try:
            await proxy.execute("loop_macro")
        except ValueError as e:
            reentry_errors.append(str(e))

    events.on("loop.go", handler)
    await macro_engine.execute("loop_macro")
    await asyncio.sleep(0.05)

    assert len(runs) == 1, f"macro re-entered {len(runs)} times across the script boundary"
    assert reentry_errors and "circular" in reentry_errors[0]


async def test_macro_proxy_outside_macro_context_unaffected(subsystems):
    """macros.execute from a plain handler (no active macro) still works."""
    from openavc.core.macro_engine import MacroEngine

    state, events, devices = subsystems
    macro_engine = MacroEngine(state, events, devices)
    macro_engine.load_macros([{
        "id": "plain",
        "name": "Plain",
        "steps": [{"action": "state.set", "key": "var.ran", "value": True}],
    }])
    proxy = script_api._MacroProxy()
    proxy._bind(macro_engine)

    await proxy.execute("plain")
    assert state.get("var.ran") is True


# --- Timer callback protections (script.error parity with event handlers) ---


class _EmitRecorder:
    def __init__(self):
        self.emitted = []

    async def emit(self, name, payload=None):
        self.emitted.append((name, payload))


async def test_after_async_callback_error_emits_script_error(monkeypatch):
    recorder = _EmitRecorder()
    monkeypatch.setattr(script_api, "events", recorder)

    async def boom():
        raise RuntimeError("kaput")

    script_api.after(0.01, boom)
    await asyncio.sleep(0.15)

    errors = [p for n, p in recorder.emitted if n == "script.error"]
    assert len(errors) == 1
    assert errors[0]["handler"] == "boom"
    assert "kaput" in errors[0]["error"]
    assert "RuntimeError" in errors[0]["traceback"]


async def test_after_async_callback_timeout_emits_script_error(monkeypatch):
    """A never-finishing async timer body is bounded by the handler timeout."""
    recorder = _EmitRecorder()
    monkeypatch.setattr(script_api, "events", recorder)
    monkeypatch.setattr(ScriptEngine, "HANDLER_TIMEOUT", 0.05)

    async def hang():
        await asyncio.Event().wait()

    def errors():
        return [p for n, p in recorder.emitted if n == "script.error"]

    script_api.after(0.01, hang)
    await wait_for_condition(errors, interval=0.01, message="the timer's timeout was not reported")

    assert len(errors()) == 1
    assert "timed out" in errors()[0]["error"]


async def test_after_callback_timeout_error_is_its_own_failure(monkeypatch):
    """A TimeoutError the timer body raised is not the handler limit."""
    recorder = _EmitRecorder()
    monkeypatch.setattr(script_api, "events", recorder)

    async def ask():
        raise TimeoutError("the device did not answer")

    script_api.after(0.01, ask)
    await asyncio.sleep(0.15)

    errors = [p for n, p in recorder.emitted if n == "script.error"]
    assert len(errors) == 1
    assert errors[0]["error"] == "the device did not answer"
    assert "TimeoutError" in errors[0]["traceback"]


async def test_every_sync_callback_error_emits_and_keeps_ticking(monkeypatch):
    """A sync callback that raises surfaces script.error each tick and never
    kills the interval loop."""
    recorder = _EmitRecorder()
    monkeypatch.setattr(script_api, "events", recorder)

    count = 0

    def tick():
        nonlocal count
        count += 1
        raise ValueError("tick failed")

    timer_id = script_api.every(0.02, tick)
    try:
        await asyncio.sleep(0.15)
    finally:
        script_api.cancel_timer(timer_id)

    assert count >= 2, "interval loop died after a callback error"
    errors = [p for n, p in recorder.emitted if n == "script.error"]
    assert len(errors) >= 2
    assert errors[0]["timer_id"] == timer_id
    assert "tick failed" in errors[0]["error"]


# ===== an abandoned load thread is put on a leash, and reported =====
#
# Abandoning a load thread is not stopping it. A `while True:` at top level that
# touches the platform kept writing state forever, every retry added another
# writer racing the same key, the process pegged a core, and the damage showed
# up as DEVICE faults -- a real device's poll timing out -- so it was diagnosed
# nowhere near the script that caused it.


def _abandoned_load_threads(script_id: str) -> list[threading.Thread]:
    return [
        t for t in threading.enumerate()
        if t.name.startswith(f"script-load-{script_id}") and t.is_alive()
    ]


async def test_an_abandoned_load_stops_writing_state(engine, subsystems, script_dir):
    """The measured shape: top-level code counting into a variable forever. Once
    the load is abandoned, the next platform call it makes must unwind it."""
    state, _, _ = subsystems
    engine.SCRIPT_LOAD_TIMEOUT = 0.2

    _write_script(script_dir, "runaway.py", """\
        import time
        from openavc import state

        n = 0
        while True:
            n += 1
            state.set("var.loop_count", n)
            time.sleep(0.005)
    """)
    assert engine.load_scripts(
        [{"id": "runaway", "file": "runaway.py", "enabled": True}]
    ) == 0

    # Give the thread every chance to notice: it only unwinds on its next call.
    await asyncio.sleep(0.3)
    settled = state.get("var.loop_count")
    await asyncio.sleep(0.3)

    assert state.get("var.loop_count") == settled, (
        "the abandoned load thread is still writing state"
    )
    assert not _abandoned_load_threads("runaway"), (
        "the abandoned load thread never unwound"
    )


async def test_a_retry_does_not_leave_two_writers_racing(engine, subsystems, script_dir):
    """The obvious integrator move -- fix the typo and reload -- used to leave the
    old load running: two counters interleaved on one key, ~2.5M apart."""
    state, _, _ = subsystems
    engine.SCRIPT_LOAD_TIMEOUT = 0.2

    _write_script(script_dir, "runaway2.py", """\
        import time
        from openavc import state

        n = 0
        while True:
            n += 1
            state.set("var.loop_count", n)
            time.sleep(0.005)
    """)
    cfg = [{"id": "runaway2", "file": "runaway2.py", "enabled": True}]
    engine.load_scripts(cfg)
    engine.reload_scripts(cfg)

    await asyncio.sleep(0.4)
    settled = state.get("var.loop_count")
    await asyncio.sleep(0.3)

    assert state.get("var.loop_count") == settled, "two loads are racing one key"
    assert not _abandoned_load_threads("runaway2")


async def test_an_abandoned_load_is_reported(engine, subsystems, script_dir):
    """Nothing in the IDE, /api/status or the scripts view said a runaway
    existed; only a restart cleared it. The engine has to keep the record."""
    engine.SCRIPT_LOAD_TIMEOUT = 0.2

    _write_script(script_dir, "stuck.py", """\
        import time
        time.sleep(30)
    """)
    engine.load_scripts([{"id": "stuck", "file": "stuck.py", "enabled": True}])

    reported = engine.get_abandoned_loads()
    assert "stuck" in reported, reported
    entry = reported["stuck"]
    # A load that never touches the platform cannot be unwound, so this one is
    # still running -- which is exactly the case that has to be visible.
    assert entry["running"] is True
    assert entry["attempts"] == 1


async def test_a_load_that_unwinds_stops_being_reported_as_running(
    engine, subsystems, script_dir
):
    """The record is not a tombstone: once the leash unwinds the thread, the
    scripts view must stop claiming something is still running."""
    engine.SCRIPT_LOAD_TIMEOUT = 0.2

    _write_script(script_dir, "unwinds.py", """\
        import time
        from openavc import state

        while True:
            state.set("var.x", 1)
            time.sleep(0.005)
    """)
    engine.load_scripts([{"id": "unwinds", "file": "unwinds.py", "enabled": True}])
    await asyncio.sleep(0.4)

    assert engine.get_abandoned_loads()["unwinds"]["running"] is False


async def test_a_healthy_script_is_untouched_by_a_neighbours_runaway(
    engine, subsystems, script_dir
):
    """Guard the guard: the leash is per load thread, not a global stop. A
    script that loads cleanly beside a runaway keeps working, and nothing is
    reported against it."""
    state, _, _ = subsystems
    engine.SCRIPT_LOAD_TIMEOUT = 0.2

    _write_script(script_dir, "runaway3.py", """\
        import time
        from openavc import state

        while True:
            state.set("var.spin", 1)
            time.sleep(0.005)
    """)
    _write_script(script_dir, "healthy.py", """\
        from openavc import on_state_change, state

        @on_state_change("var.trigger")
        async def bump(key, old_value, new_value):
            state.set("var.healthy_saw", new_value)
    """)
    engine.load_scripts([
        {"id": "runaway3", "file": "runaway3.py", "enabled": True},
        {"id": "healthy", "file": "healthy.py", "enabled": True},
    ])
    await asyncio.sleep(0.4)

    state.set("var.trigger", "go")
    await asyncio.sleep(0.1)
    assert state.get("var.healthy_saw") == "go"
    assert "healthy" not in engine.get_abandoned_loads()


async def test_a_clean_load_reports_nothing(engine, subsystems, script_dir):
    _write_script(script_dir, "fine.py", """\
        from openavc import state
        state.set("var.fine", 1)
    """)
    engine.load_scripts([{"id": "fine", "file": "fine.py", "enabled": True}])

    assert engine.get_abandoned_loads() == {}


async def test_a_running_runaway_is_visible_outside_the_scripts_view(
    engine, subsystems, script_dir
):
    """Deleting the script takes its row -- and its warning -- off the scripts
    view while the thread keeps going. A state key outlives that."""
    state, _, _ = subsystems
    engine.SCRIPT_LOAD_TIMEOUT = 0.2

    _write_script(script_dir, "unstoppable.py", """\
        import time
        time.sleep(30)
    """)
    engine.load_scripts(
        [{"id": "unstoppable", "file": "unstoppable.py", "enabled": True}]
    )

    assert state.get("system.abandoned_script_loads") == 1


async def test_the_count_goes_back_down_when_a_load_unwinds(
    engine, subsystems, script_dir
):
    state, _, _ = subsystems
    engine.SCRIPT_LOAD_TIMEOUT = 0.2

    # The count is 1 only between the timeout and the abandoned thread's NEXT
    # platform call, which is where it unwinds. Any window timed on a clock
    # was a race: 5 ms lost to the Windows runner's scheduler (CI 2026-09-05),
    # 0.3 s to the macOS runner's (2026-10-05), and 1 s to a starved Windows
    # runner (2026-11-02). So the thread makes its next call only when the
    # test opens a gate, after the count has been read; waiting on a file is
    # no platform call, so the thread is not stopped while it waits.
    gate = script_dir / "gate"
    _write_script(script_dir, "unwinds2.py", f"""\
        import os
        import time
        from openavc import state

        state.set("var.y", 1)
        while not os.path.exists({str(gate)!r}):
            time.sleep(0.01)
        state.set("var.y", 2)
    """)
    engine.load_scripts([{"id": "unwinds2", "file": "unwinds2.py", "enabled": True}])
    assert state.get("system.abandoned_script_loads") == 1

    gate.write_text("open")
    for _ in range(500):
        if state.get("system.abandoned_script_loads") == 0:
            break
        await asyncio.sleep(0.01)
    assert state.get("system.abandoned_script_loads") == 0
    assert state.get("var.y") == 1  # the call that unwound it was refused


# ===== A loaded script that fails while running is recorded, not just logged =====
#
# The engine kept load errors and nothing else. A handler that threw was
# `log.exception`-ed and emitted on the bus, so an integrator whose button
# handler blew up saw a dead button and a scripts view with nothing wrong on
# it -- the failure existed only in the raw log, and only until the ring
# buffer rolled over.


async def test_a_thrown_event_handler_is_recorded(engine, subsystems, script_dir):
    """The reported case: the handler runs, throws, and nothing above the log
    can say which script is broken or what it said."""
    _, events, _ = subsystems

    _write_script(script_dir, "thrower.py", """\
        from openavc import on_event

        @on_event("custom.boom")
        async def handle(event):
            raise ValueError("kaboom")
    """)
    engine.load_scripts([{"id": "thrower", "file": "thrower.py", "enabled": True}])
    await events.emit("custom.boom", {})

    reported = engine.get_runtime_errors()
    assert "thrower" in reported, reported
    entry = reported["thrower"]
    assert entry["count"] == 1
    assert entry["error"] == "kaboom"
    assert entry["handler"] == "handle"
    assert entry["event"] == "custom.boom"
    assert "ValueError" in entry["traceback"]
    # The script loaded fine -- the two stores must not be confused for each
    # other, because they mean opposite things about whether it is running.
    assert engine.get_load_errors() == {}


async def test_every_failure_is_counted_and_the_last_one_kept(
    engine, subsystems, script_dir
):
    """A handler that throws throws every time it fires. The count is what
    separates a dead button from a flaky one."""
    _, events, _ = subsystems

    _write_script(script_dir, "counter.py", """\
        from openavc import on_event

        @on_event("custom.again")
        async def handle(event):
            raise RuntimeError(event.get("which", "?"))
    """)
    engine.load_scripts([{"id": "counter", "file": "counter.py", "enabled": True}])
    await events.emit("custom.again", {"which": "first"})
    await events.emit("custom.again", {"which": "second"})
    await events.emit("custom.again", {"which": "third"})

    entry = engine.get_runtime_errors()["counter"]
    assert entry["count"] == 3
    assert entry["error"] == "third"


async def test_a_thrown_state_handler_is_recorded(engine, subsystems, script_dir):
    """The other half of the handler surface. Its event is written so the view
    can say what the handler was reacting to."""
    state, _, _ = subsystems

    _write_script(script_dir, "state_thrower.py", """\
        from openavc import on_state_change

        @on_state_change("var.trip")
        def handle(key, old_value, new_value):
            raise KeyError("no such thing")
    """)
    engine.load_scripts(
        [{"id": "state_thrower", "file": "state_thrower.py", "enabled": True}]
    )
    state.set("var.trip", "go")
    await asyncio.sleep(0.05)

    entry = engine.get_runtime_errors()["state_thrower"]
    assert entry["count"] == 1
    assert entry["event"] == "state_change:var.trip"
    assert entry["handler"] == "handle"


async def test_a_thrown_async_state_handler_is_recorded(
    engine, subsystems, script_dir
):
    """An async state handler fails inside a fire-and-forget task, which is the
    path furthest from anything a person is watching."""
    state, _, _ = subsystems

    _write_script(script_dir, "async_thrower.py", """\
        from openavc import on_state_change

        @on_state_change("var.trip2")
        async def handle(key, old_value, new_value):
            raise ValueError("async kaboom")
    """)
    engine.load_scripts(
        [{"id": "async_thrower", "file": "async_thrower.py", "enabled": True}]
    )
    state.set("var.trip2", "go")
    await asyncio.sleep(0.05)

    entry = engine.get_runtime_errors()["async_thrower"]
    assert entry["error"] == "async kaboom"
    assert entry["event"] == "state_change:var.trip2"


async def test_a_state_handler_that_fails_off_the_loop_is_still_recorded(
    engine, subsystems, script_dir
):
    """State listeners run on whichever thread called `state.set`, so there may
    be no loop to emit the error on. That is precisely when the record is the
    only thing that will ever report it, so it must not be conditional on one."""
    state, _, _ = subsystems

    _write_script(script_dir, "off_loop.py", """\
        from openavc import on_state_change

        @on_state_change("var.offloop")
        def handle(key, old_value, new_value):
            raise ValueError("thrown off the loop")
    """)
    engine.load_scripts([{"id": "off_loop", "file": "off_loop.py", "enabled": True}])

    done = threading.Event()

    def writer():
        state.set("var.offloop", "go")
        done.set()

    threading.Thread(target=writer, daemon=True).start()
    await asyncio.get_running_loop().run_in_executor(None, done.wait, 5)

    entry = engine.get_runtime_errors()["off_loop"]
    assert entry["error"] == "thrown off the loop"
    assert entry["event"] == "state_change:var.offloop"


async def test_a_function_a_control_called_is_recorded(
    engine, subsystems, script_dir
):
    """A button calling a script function is the third way in, and the one the
    person pressing it is standing in front of."""
    from openavc.core.script_engine import ScriptCallError

    _write_script(script_dir, "presser.py", """\
        from openavc import state

        def do_the_thing():
            raise ZeroDivisionError("nope")
    """)
    engine.load_scripts([{"id": "presser", "file": "presser.py", "enabled": True}])

    with pytest.raises(ScriptCallError):
        await engine.call_function("do_the_thing")

    entry = engine.get_runtime_errors()["presser"]
    assert entry["error"] == "nope"
    assert entry["handler"] == "do_the_thing"
    assert entry["event"] == "script.call.do_the_thing"


async def test_a_handler_that_times_out_is_recorded(engine, subsystems, script_dir):
    """A handler that never returns fails as surely as one that throws, and the
    message is the only thing that says which."""
    _, events, _ = subsystems
    engine.HANDLER_TIMEOUT = 0.1

    _write_script(script_dir, "slow.py", """\
        import asyncio
        from openavc import on_event

        @on_event("custom.slow")
        async def handle(event):
            await asyncio.sleep(30)
    """)
    engine.load_scripts([{"id": "slow", "file": "slow.py", "enabled": True}])
    await events.emit("custom.slow", {})

    entry = engine.get_runtime_errors()["slow"]
    assert entry["count"] == 1
    assert "timed out" in entry["error"]
    assert entry["traceback"] == ""


async def test_a_timeout_the_script_met_is_its_own_failure_not_the_limit(
    engine, subsystems, script_dir
):
    """Only the engine's limit reads "timed out after". A TimeoutError the
    script met itself (a device command that got no answer) is recorded with
    its own text and traceback, by every way a script is run."""
    from openavc.core.script_engine import ScriptCallError

    state, events, _ = subsystems
    _write_script(script_dir, "waits.py", """\
        from openavc import on_event, on_state_change

        def _no_answer():
            raise TimeoutError("the device did not answer")

        async def quick():
            _no_answer()

        @on_event("custom.ask")
        async def on_ask(event):
            _no_answer()

        @on_state_change("var.ask")
        async def on_var(key, old_value, new_value):
            _no_answer()
    """)
    engine.load_scripts([{"id": "waits", "file": "waits.py", "enabled": True}])
    seen: list[dict] = []
    events.on("script.error", lambda _e, p: seen.append(p))

    with pytest.raises(ScriptCallError):
        await engine.call_function("quick")
    await events.emit("custom.ask", {})
    state.set("var.ask", "go")
    await asyncio.sleep(0.1)

    assert sorted(p["handler"] for p in seen) == ["on_ask", "on_var", "quick"]
    for payload in seen:
        assert payload["error"] == "the device did not answer"
        assert "TimeoutError" in payload["traceback"]


async def test_a_working_script_is_reported_against_for_nothing(
    engine, subsystems, script_dir
):
    """Guard the guard: a handler that runs is not a handler that failed, and a
    view that cries wolf is worth less than the one that said nothing."""
    state, events, _ = subsystems

    _write_script(script_dir, "fine_handler.py", """\
        from openavc import on_event, state

        @on_event("custom.fine")
        async def handle(event):
            state.set("var.fine_ran", 1)
    """)
    engine.load_scripts(
        [{"id": "fine_handler", "file": "fine_handler.py", "enabled": True}]
    )
    await events.emit("custom.fine", {})

    assert state.get("var.fine_ran") == 1
    assert engine.get_runtime_errors() == {}


async def test_one_scripts_failure_is_not_reported_against_another(
    engine, subsystems, script_dir
):
    """Both handlers hear the same event. Only the one that threw is marked."""
    _, events, _ = subsystems

    _write_script(script_dir, "bad_listener.py", """\
        from openavc import on_event

        @on_event("custom.shared")
        async def handle(event):
            raise ValueError("mine")
    """)
    _write_script(script_dir, "good_listener.py", """\
        from openavc import on_event, state

        @on_event("custom.shared")
        async def handle(event):
            state.set("var.good_saw", 1)
    """)
    engine.load_scripts([
        {"id": "bad_listener", "file": "bad_listener.py", "enabled": True},
        {"id": "good_listener", "file": "good_listener.py", "enabled": True},
    ])
    await events.emit("custom.shared", {})

    reported = engine.get_runtime_errors()
    assert "bad_listener" in reported
    assert "good_listener" not in reported


async def test_reloading_a_script_clears_its_record(engine, subsystems, script_dir):
    """The record is about the code that is running. Once the author has
    replaced it, a stale count would send them hunting for a fixed bug."""
    _, events, _ = subsystems

    path = _write_script(script_dir, "fixable.py", """\
        from openavc import on_event

        @on_event("custom.fixme")
        async def handle(event):
            raise ValueError("broken")
    """)
    cfg = {"id": "fixable", "file": "fixable.py", "enabled": True}
    engine.load_scripts([cfg])
    await events.emit("custom.fixme", {})
    assert engine.get_runtime_errors()["fixable"]["count"] == 1

    path.write_text(
        "from openavc import on_event\n\n"
        "@on_event('custom.fixme')\n"
        "async def handle(event):\n"
        "    pass\n",
        encoding="utf-8",
    )
    assert engine.reload_script(cfg)["status"] == "reloaded"

    assert engine.get_runtime_errors() == {}


async def test_a_failed_reload_keeps_the_record_of_what_is_still_running(
    engine, subsystems, script_dir
):
    """A reload that does not import leaves the old version registered and
    still failing, so clearing its record would erase a live fault."""
    _, events, _ = subsystems

    path = _write_script(script_dir, "half_fixed.py", """\
        from openavc import on_event

        @on_event("custom.halffix")
        async def handle(event):
            raise ValueError("still broken")
    """)
    cfg = {"id": "half_fixed", "file": "half_fixed.py", "enabled": True}
    engine.load_scripts([cfg])
    await events.emit("custom.halffix", {})

    path.write_text("this is not python(", encoding="utf-8")
    result = engine.reload_script(cfg)
    assert result["status"] == "error"
    assert result["old_script_preserved"] is True

    assert engine.get_runtime_errors()["half_fixed"]["error"] == "still broken"


async def test_unloading_a_script_clears_its_record(engine, subsystems, script_dir):
    """Deleting or disabling a script unregisters the handlers that were
    failing. Nothing is left that can fail, so nothing is left to report."""
    _, events, _ = subsystems

    _write_script(script_dir, "goner.py", """\
        from openavc import on_event

        @on_event("custom.gone")
        async def handle(event):
            raise ValueError("bye")
    """)
    engine.load_scripts([{"id": "goner", "file": "goner.py", "enabled": True}])
    await events.emit("custom.gone", {})
    assert "goner" in engine.get_runtime_errors()

    engine.unload_script("goner")

    assert engine.get_runtime_errors() == {}


async def test_the_record_survives_until_something_replaces_the_code(
    engine, subsystems, script_dir
):
    """Nothing times it out or clears it on read: a failure that happened at
    3am must still be there when the integrator opens the view at 9."""
    _, events, _ = subsystems

    _write_script(script_dir, "overnight.py", """\
        from openavc import on_event

        @on_event("custom.overnight")
        async def handle(event):
            raise ValueError("at 3am")
    """)
    engine.load_scripts([{"id": "overnight", "file": "overnight.py", "enabled": True}])
    await events.emit("custom.overnight", {})

    assert engine.get_runtime_errors()["overnight"]["error"] == "at 3am"
    assert engine.get_runtime_errors()["overnight"]["error"] == "at 3am"


async def test_the_report_is_a_copy(engine, subsystems, script_dir):
    """A caller holding the engine's own record could edit the count it is
    being told about."""
    _, events, _ = subsystems

    _write_script(script_dir, "copied.py", """\
        from openavc import on_event

        @on_event("custom.copy")
        async def handle(event):
            raise ValueError("x")
    """)
    engine.load_scripts([{"id": "copied", "file": "copied.py", "enabled": True}])
    await events.emit("custom.copy", {})

    engine.get_runtime_errors()["copied"]["count"] = 999

    assert engine.get_runtime_errors()["copied"]["count"] == 1
