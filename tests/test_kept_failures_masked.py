"""A failure the platform keeps is kept as the Programmer may carry it.

A plugin's start error, a trigger's last run, a script's load and runtime
errors and a file command's run are kept and read again later, over REST,
when a screen is opened again. A device's secrets are forgotten when the
device goes (and an old password when it changes), so a text masked only as
it is read would show a secret it quoted once that secret is no longer known.
Each store masks a text as it keeps it, as a setup run's result already is.
"""

from __future__ import annotations

import textwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from openavc.core import command_runs as command_runs_module
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.plugin_loader import PluginLoader
from openavc.core.script_engine import ScriptEngine
from openavc.core.state_store import StateStore
from openavc.core.trigger_engine import TriggerEngine
from openavc.utils.log_redaction import REDACTED, get_secret_registry

PASSWORD = "Widget-Pass-9931"
SAID = f"Login refused for key {PASSWORD} at rtsp://acme_operator:Stream-Key-4417@10.0.0.9/live"


@pytest.fixture
def registry():
    reg = get_secret_registry()
    reg.clear()
    reg.set_config_secrets("acme_widget", {PASSWORD}, set())
    yield reg
    reg.clear()


def _forget(reg) -> None:
    """The device goes, and its secrets with it."""
    reg.clear()


def _clear(text: str) -> bool:
    return PASSWORD not in text and "Stream-Key-4417" not in text and REDACTED in text


def test_a_plugin_s_start_error_is_kept_masked(registry):
    loader = SimpleNamespace(_errors={}, _unmarked_errors=set())

    PluginLoader._set_error(loader, "acme_bridge", SAID, unmarked=True)
    _forget(registry)

    assert _clear(loader._errors["acme_bridge"])


def test_a_trigger_s_last_run_is_kept_masked(registry):
    triggers = SimpleNamespace(_last_run={})
    ts = SimpleNamespace(trigger={"id": "acme_trigger"}, last_run=None)

    TriggerEngine._record_run(triggers, ts, "failed", error=SAID)
    _forget(registry)

    assert _clear(triggers._last_run["acme_trigger"].error)
    assert TriggerEngine._record_run(triggers, ts, "completed").error is None


def test_a_script_s_runtime_error_is_kept_masked(registry):
    script = SimpleNamespace(unloaded=False, runtime_error=None)

    scripts = SimpleNamespace(_errors_changed=lambda: None)
    ScriptEngine._record_runtime_error(scripts, script, "on_acme", "acme.event", SAID, f"Traceback:\n  {SAID}")
    _forget(registry)

    assert _clear(script.runtime_error["error"]) and _clear(script.runtime_error["traceback"])


def test_a_script_s_load_error_is_kept_masked(registry, tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "acme.py").write_text(
        textwrap.dedent(f'raise RuntimeError("{SAID}")\n'), encoding="utf-8")
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    devices = DeviceManager(state, events)
    devices.send_command = AsyncMock()
    engine = ScriptEngine(state, events, devices, tmp_path)

    engine.load_scripts([{"id": "acme", "file": "acme.py", "enabled": True}])
    _forget(registry)

    assert _clear(engine.get_load_errors()["acme"])


async def test_a_file_command_s_failure_is_kept_masked(registry):
    run = SimpleNamespace(status=None, error=None, error_status=None, error_code=None)

    command_runs_module._failed(run, SAID)
    _forget(registry)

    assert _clear(run.error)
