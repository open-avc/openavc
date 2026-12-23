"""A plugin's state callback slower than the value it watches, and one still
running when the plugin stops."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from openavc.core import handler_changes
from openavc.core.event_bus import EventBus
from openavc.core.plugin_loader import PluginLoader, get_plugin_registry, register_plugin_class
from openavc.core.plugin_stop import SWITCHED_OFF
from openavc.core.state_store import StateStore


class SlowWatcher:
    """Holds each state callback until ``release``, then writes what it got."""

    PLUGIN_INFO = {
        "id": "slow_watcher",
        "name": "Slow Watcher",
        "version": "1.0.0",
        "author": "Test",
        "description": "Watches a meter slowly.",
        "category": "utility",
        "license": "MIT",
        "platforms": ["all"],
        "capabilities": ["state_read", "state_write", "event_subscribe", "variable_write"],
    }

    async def start(self, api):
        type(self).running = self
        self.api = api
        self.release = asyncio.Event()
        self.seen = []
        await api.state_set("status", "up")
        await api.state_subscribe("var.meter", self.on_meter)
        await api.event_subscribe("custom.meter", self.on_event)

    async def stop(self):
        pass

    async def on_meter(self, key, value, old_value):
        self.seen.append(value)
        try:
            await self.release.wait()
        finally:
            await self.api.state_set("last", value)

    async def on_event(self, event, payload):
        await self.release.wait()
        await self.api.state_set("heard", event)
        await self.api.variable_set("heard", event)


@pytest.fixture
def state():
    return StateStore()


@pytest.fixture
def events(state):
    bus = EventBus()
    state.set_event_bus(bus)
    return bus


@pytest.fixture
async def loader(state, events):
    register_plugin_class(SlowWatcher)
    loader = PluginLoader(state, events, MagicMock(), AsyncMock())
    assert await loader.start_plugin("slow_watcher", {})
    yield loader
    await loader.stop_all()
    get_plugin_registry().pop("slow_watcher")


async def _turns():
    for _ in range(10):
        await asyncio.sleep(0)


async def test_a_slow_callback_ends_on_the_newest_value_and_its_page_says_so(
    loader, state, monkeypatch
):
    # Below 0: every change is late at once, however coarse the clock.
    monkeypatch.setattr(handler_changes, "GRACE_SECONDS", -1.0)
    monkeypatch.setattr(handler_changes, "REPORT_AFTER_SECONDS", 0.0)
    monkeypatch.setattr(handler_changes, "RUNS_AT_ONCE", 3)
    plugin = SlowWatcher.running
    for level in range(1, 101):
        state.set("var.meter", level)
        await asyncio.sleep(0.001)
    assert plugin.seen == [1, 2, 3]
    waiting = [t for t in state._pending_tasks if "slow_watcher" in t.get_name()]
    assert len(waiting) == 4, "the three going and the one waiting"

    plugin.release.set()
    await state.flush_pending_events()
    assert plugin.seen == [1, 2, 3, 100]
    assert state.get("plugin.slow_watcher.last") == 100

    said = loader.get_plugin_info("slow_watcher")["problems"]["state_callbacks"]
    assert said.startswith("This plugin can't keep up with 'var.meter'")
    [listed] = [p for p in loader.list_plugins() if p["plugin_id"] == "slow_watcher"]
    assert listed["problems"] == {"state_callbacks": said}
    await loader.stop_plugin("slow_watcher", SWITCHED_OFF)
    assert "problems" not in loader.get_plugin_info("slow_watcher")


async def test_a_plugin_stopped_mid_callback_leaves_no_key_behind(loader, state):
    """The callback writes a key as it is cancelled, and it goes with the rest."""
    state.set("var.meter", 1)
    await _turns()
    assert SlowWatcher.running.seen == [1]
    await loader.stop_plugin("slow_watcher", SWITCHED_OFF)
    assert not [t for t in state._pending_tasks if "slow_watcher" in t.get_name()]
    await _turns()
    assert state.get_matching("plugin.slow_watcher.*") == {}


async def test_a_change_just_before_the_stop_starts_no_callback(loader, state):
    state.set("var.meter", 1)  # its callback has not begun
    await loader.stop_plugin("slow_watcher", SWITCHED_OFF)
    await _turns()
    assert SlowWatcher.running.seen == []
    assert state.get_matching("plugin.slow_watcher.*") == {}


async def test_what_an_event_callback_writes_after_the_stop_is_not_kept(loader, state, events):
    """The emit is the sender's and is not cut short; the write is dropped."""
    emit = asyncio.create_task(events.emit("custom.meter", {}))
    await _turns()
    await loader.stop_plugin("slow_watcher", SWITCHED_OFF)
    SlowWatcher.running.release.set()
    await emit
    assert state.get_matching("plugin.slow_watcher.*") == {}
    assert not state.has("var.heard")
