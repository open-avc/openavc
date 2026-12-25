"""Why a plugin's own connection to a device failed, in the device card's words.

``PluginAPI.describe_connection_failure(host, port, exc)`` reads a connection
that never opened the way the device card and the connection test do: the
classifier's code and sentence, and, for a device at a 169.254 address that
the adapter chosen in Settings > Network > Reach devices through cannot reach,
the sentence that names the adapter. It answers None when nothing is known
beyond the error itself, so the plugin keeps its own words.

The exceptions are built as httpx raises them; an invented plugin and the
documentation range of addresses throughout.
"""

from __future__ import annotations

import httpx
import pytest

from openavc import reach_devices
from openavc.core.failed_connect import link_local_fault
from openavc.core.event_bus import EventBus
from openavc.core.plugin_api import PluginAPI
from openavc.core.plugin_registry import PluginRegistry
from openavc.core.plugin_test_harness import MockDeviceManager, MockMacroEngine
from openavc.core.state_store import StateStore

LINK_LOCAL = "169.254.10.1"
ROUTED = "192.0.2.10"


def _cant_reach(host: str) -> str:
    return f"Can't reach {host}:8080. Check the IP address and network."


def _api() -> PluginAPI:
    """A real PluginAPI for a plugin that declares no capabilities."""
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    return PluginAPI(
        plugin_id="acme_encoder",
        capabilities=[],
        config={},
        registry=PluginRegistry("acme_encoder"),
        state_store=state,
        event_bus=events,
        macro_engine=MockMacroEngine(),
        device_manager=MockDeviceManager(),
        platform_id="test",
    )


def _raised_from(cause: BaseException, message: str = "All connection attempts failed"):
    """A ConnectError as httpx raises one, with ``cause`` down its chain."""
    try:
        try:
            raise cause
        except BaseException as inner:
            raise httpx.ConnectError(message) from inner
    except httpx.ConnectError as exc:
        return exc


@pytest.fixture
def no_link_local_on_the_adapter(monkeypatch):
    """Wi-Fi chosen in Reach devices through, holding no 169.254 address."""
    choice = reach_devices.Resolved(
        identity={"name": "Wi-Fi"}, address="192.168.1.78", adapter_name="Wi-Fi",
        connected=True,
    )
    monkeypatch.setattr(
        reach_devices, "missing_link_local",
        lambda host: choice if str(host).startswith("169.254.") else None,
    )


@pytest.mark.parametrize("exc", [
    httpx.ConnectTimeout(""),
    _raised_from(OSError(65, "No route to host")),
], ids=["no answer", "no route"])
def test_a_169_254_device_the_chosen_adapter_cannot_reach_gets_the_adapter_sentence(
    no_link_local_on_the_adapter, exc,
):
    said = _api().describe_connection_failure(LINK_LOCAL, 8080, exc)

    assert said == {"code": "unreachable", "message": link_local_fault(LINK_LOCAL, 8080).message}
    assert "Wi-Fi, chosen in Settings > Network > Reach devices through" in said["message"]


def test_a_refused_connection_is_read_as_the_device_card_reads_it():
    said = _api().describe_connection_failure(
        ROUTED, 8080, _raised_from(ConnectionRefusedError(61, "Connect call failed")),
    )

    assert said["code"] == "connection_refused"
    assert said["message"].startswith(f"Connection refused on {ROUTED}:8080.")


def test_a_connection_that_went_unanswered_is_read_as_the_device_card_reads_it(
    no_link_local_on_the_adapter,
):
    said = _api().describe_connection_failure(ROUTED, 8080, httpx.ConnectTimeout(""))

    assert said == {"code": "unreachable", "message": _cant_reach(ROUTED)}


def test_a_failure_with_nothing_known_beyond_the_error_is_none(no_link_local_on_the_adapter):
    dropped = httpx.RemoteProtocolError("Server disconnected without sending a response.")

    assert _api().describe_connection_failure(ROUTED, 8080, dropped) is None


async def test_the_test_harness_answers_from_what_the_test_set_not_this_computer():
    from openavc.core.plugin_test_harness import PluginTestHarness

    class AcmeEncoderPlugin:
        PLUGIN_INFO = {
            "id": "acme_encoder", "name": "Acme Encoder", "version": "0.1.0",
            "author": "Test", "description": "Pulls an Acme encoder's preview.",
            "category": "integration", "license": "MIT", "capabilities": [],
        }

        async def start(self, api):
            self.api = api

        async def stop(self):
            pass

    harness = PluginTestHarness()
    api = await harness.start_plugin(AcmeEncoderPlugin())
    timeout = httpx.ConnectTimeout("")
    plain = {"code": "unreachable", "message": _cant_reach(LINK_LOCAL)}
    assert api.describe_connection_failure(LINK_LOCAL, 8080, timeout) == plain

    harness.reach_devices_address = "192.168.1.78"
    said = api.describe_connection_failure(LINK_LOCAL, 8080, timeout)
    assert said["code"] == "unreachable"
    assert said["message"].startswith(
        f"Can't reach {LINK_LOCAL}:8080. The adapter chosen in Settings > Network > "
        "Reach devices through has no 169.254 address to reach it from.")

    harness.reach_devices_link_local_address = "169.254.7.7"
    assert api.describe_connection_failure(LINK_LOCAL, 8080, timeout) == plain
