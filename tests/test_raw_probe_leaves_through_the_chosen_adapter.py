"""The Driver Builder's raw Send leaves through the adapter chosen in Reach
devices through, as the driver's own connection does.

On a computer on two networks, a probe that left through the other adapter
timed out where a defined command on the same panel reached the device. The
AI assistant's raw command is the same TCP probe. The devices and addresses
are invented; nothing is dialled.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from openavc import reach_devices
from openavc.api.models import TestCommandRequest
from openavc.api.routes.driver_test import _test_raw
from openavc.reach_devices import Resolved

DEVICE = "10.20.30.80"
ADAPTER = "10.20.30.5"
CHOSEN = Resolved(identity={"name": "Ethernet"}, address=ADAPTER, adapter_name="Ethernet")
NO_ADDRESS = Resolved(identity={"name": "Ethernet"}, adapter_name="Ethernet", connected=False)
RAW = ("tcp", "udp", "osc", "http")


@pytest.fixture
def choose(monkeypatch):
    def set_to(resolved: Resolved) -> None:
        monkeypatch.setattr(reach_devices, "choice", lambda cfg=None: resolved.identity)
        monkeypatch.setattr(reach_devices, "current", lambda *args, **kwargs: resolved)

    set_to(Resolved(identity={}))
    return set_to


@pytest.fixture
def left_from(monkeypatch) -> list[Any]:
    """The local address of each connection the probe opens (None: the
    operating system's choice), each failing once it is known."""
    from openavc.transport import tcp, udp

    seen: list[Any] = []

    async def create_tcp(**kwargs: Any):
        local = kwargs.get("local_addr")
        seen.append(local and local[0])
        raise ConnectionError("not dialled in this test")

    async def open_udp(self, allow_broadcast=True, local_addr=None) -> None:
        seen.append(local_addr)
        raise OSError("not opened in this test")

    class _Wire(httpx.AsyncHTTPTransport):
        def __init__(self, **kwargs: Any) -> None:
            seen.append(kwargs.get("local_address"))
            super().__init__(**kwargs)

        async def handle_async_request(self, request):
            raise httpx.ConnectError("not dialled in this test")

    monkeypatch.setattr(tcp.TCPTransport, "create", staticmethod(create_tcp))
    monkeypatch.setattr(udp.UDPTransport, "open", open_udp)
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", _Wire)
    return seen


def _probe(transport: str, host: str = DEVICE, port: int | str = 4000) -> TestCommandRequest:
    return TestCommandRequest(
        host=host, port=port, transport=transport, command_string="/status", timeout=1,
    )


@pytest.mark.parametrize("transport", RAW)
async def test_it_leaves_from_the_chosen_adapters_address(choose, left_from, transport):
    choose(CHOSEN)
    await _test_raw(_probe(transport))
    assert left_from == [ADAPTER]


@pytest.mark.parametrize("transport", RAW)
async def test_with_every_adapter_the_operating_system_picks(choose, left_from, transport):
    await _test_raw(_probe(transport))
    assert left_from == [None]


@pytest.mark.parametrize("transport", RAW)
async def test_a_device_on_this_computer_is_never_bound(choose, left_from, transport):
    choose(CHOSEN)
    await _test_raw(_probe(transport, host="127.0.0.1"))
    assert left_from == [None]


@pytest.mark.parametrize("transport", RAW)
async def test_an_adapter_with_no_address_refuses_it_by_name(choose, left_from, transport):
    choose(NO_ADDRESS)
    answer = await _test_raw(_probe(transport))
    assert left_from == []
    assert answer["success"] is False
    assert answer["error"] == (
        f"Can't reach {DEVICE}. Ethernet, chosen in Settings > Network > Reach devices through, "
        "has no address. Connect it, or choose another adapter (or Every connected adapter) there."
    )


async def test_an_osc_probe_reads_its_port_as_a_udp_probe_does(choose, left_from):
    """A port sent as text is a port; one that is no number is refused,
    where it was sent nowhere and reported as a device that did not answer."""
    from fastapi import HTTPException

    await _test_raw(_probe("osc", port="8000"))
    assert left_from == [None]
    with pytest.raises(HTTPException) as refused:
        await _test_raw(_probe("osc", port="mixer"))
    assert (refused.value.status_code, refused.value.detail) == (422, "Invalid OSC port: 'mixer'")
