"""Accept connections from, for the listeners a plugin opens itself.

A plugin's routes are served by OpenAVC's own listener and follow Settings >
Network > Accept connections from. A listener the plugin opens itself (a media
server's ports) asks ``PluginAPI.listen_address()`` where to bind, and gives
people the same address. The adapters are invented.
"""

from __future__ import annotations

import pytest

from openavc import listen
from openavc.core.event_bus import EventBus
from openavc.core.plugin_api import PluginAPI
from openavc.core.plugin_registry import PluginRegistry
from openavc.core.plugin_test_harness import (
    MockDeviceManager,
    MockMacroEngine,
    PluginTestHarness,
)
from openavc.core.state_store import StateStore
from tests.listen_helpers import ETHERNET, plan_for


class AcmeMediaPlugin:
    PLUGIN_INFO = {
        "id": "acme_media",
        "name": "Acme Media",
        "version": "1.0.0",
        "author": "Test",
        "description": "Opens a listener of its own.",
        "category": "integration",
        "license": "MIT",
        "platforms": ["all"],
        "capabilities": [],
    }

    async def start(self, api):
        self.api = api

    async def stop(self):
        pass


@pytest.fixture
def api():
    yield PluginAPI(
        plugin_id="acme_media",
        capabilities=[],
        config={},
        registry=PluginRegistry("acme_media"),
        state_store=StateStore(),
        event_bus=EventBus(),
        macro_engine=MockMacroEngine(),
        device_manager=MockDeviceManager(),
        platform_id="test",
    )
    listen.reset()


@pytest.mark.parametrize(("mode", "adapters", "expected"), [
    ("any", [ETHERNET], "0.0.0.0"),
    ("adapter", [ETHERNET], "10.20.30.5"),
    ("adapter", [], "127.0.0.1"),  # the chosen adapter is unplugged
    ("this_computer", [ETHERNET], "127.0.0.1"),
])
def test_the_address_follows_accept_connections_from(api, mode, adapters, expected):
    listen.set_current(plan_for(mode, ETHERNET, adapters=adapters))
    assert api.listen_address() == expected


def test_a_failed_lookup_leaves_every_adapter(api, monkeypatch):
    def broken():
        raise RuntimeError("no plan")

    monkeypatch.setattr(listen, "current", broken)
    assert api.listen_address() == "0.0.0.0"


async def test_the_harness_answers_from_the_address_the_test_sets():
    # This computer's own choice never reaches a plugin's tests.
    listen.set_current(plan_for("this_computer", ETHERNET))
    harness = PluginTestHarness()
    plugin = AcmeMediaPlugin()
    api = await harness.start_plugin(plugin)
    assert api.listen_address() == "0.0.0.0"
    harness.accept_connections_address = "10.20.30.5"
    assert api.listen_address() == "10.20.30.5"
    await harness.stop_plugin(plugin)
    listen.reset()
