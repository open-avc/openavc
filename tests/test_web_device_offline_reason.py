"""What a device card says when a web request to the device fails.

httpx's timeouts carry no text, so their type is all there is to read: an
address nobody answers at is a device that cannot be reached, and one that
takes the connection and says nothing is a device that did not respond. Both
read as "the connection dropped" from a driver holding its own client, and an
unanswered address read as "didn't respond as expected" from the platform's.
A name with two addresses keeps its reasons in a group, which read the same
way.

The failures are httpx's own: the network under it is patched, never the
exception it raises.
"""

from __future__ import annotations

import asyncio
import errno
import logging

import anyio
import httpx
import pytest

from openavc.core.connection_fault import (
    CONNECTION_REFUSED,
    NO_RESPONSE,
    TRANSPORT_DISCONNECTED,
    UNREACHABLE,
    classify_connection_fault,
)
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import _DRIVER_REGISTRY

HOST = "192.0.2.10"
PORT = 8080
CANT_REACH = f"Can't reach {HOST}:{PORT}. Check the IP address and network."


def _driver_info(driver_id: str) -> dict:
    return {
        "id": driver_id, "name": "Acme Web Widget", "manufacturer": "Acme",
        "category": "utility", "transport": "http",
        "default_config": {"host": "", "port": PORT},
        "commands": {}, "state_variables": {}, "config_schema": {},
    }


class AcmeOwnClientDriver(BaseDriver):
    """An invented device whose driver makes its own web connection."""

    DRIVER_INFO = _driver_info("acme_own_web_client_test")

    async def connect(self):
        async with httpx.AsyncClient(timeout=0.05) as client:
            await client.get(f"http://{self.config['host']}:{self.config['port']}/")

    async def disconnect(self):
        self._connected = False

    async def send_command(self, command, params=None):
        return None


class AcmePlatformClientDriver(BaseDriver):
    """The same device on the platform's web client."""

    DRIVER_INFO = _driver_info("acme_platform_web_client_test")

    async def send_command(self, command, params=None):
        return None


BOTH_CLIENTS = pytest.mark.parametrize(
    "driver", [AcmeOwnClientDriver, AcmePlatformClientDriver], ids=["its own", "the platform's"],
)


class _SilentStream:
    """A connection the device took and never says anything on."""

    async def send(self, item):
        return None

    async def receive(self, max_bytes=65536):
        await asyncio.sleep(30)

    async def aclose(self):
        return None

    def extra(self, *args, **kwargs):
        return None


async def _nobody(*args, **kwargs):
    await asyncio.sleep(30)


async def _accepts_and_says_nothing(*args, **kwargs):
    return _SilentStream()


async def _refused_at_both_addresses(*args, **kwargs):
    """As anyio reports a name whose IPv6 and IPv4 addresses both refuse."""
    refusals = [
        ConnectionRefusedError(errno.ECONNREFUSED, "Connect call failed") for _ in range(2)
    ]
    raise OSError("All connection attempts failed") from ExceptionGroup(
        "multiple connection attempts failed", refusals,
    )


@pytest.fixture
async def card(monkeypatch):
    """Connect ``driver`` over ``network``; (offline_reason, offline_detail)."""
    managers = []

    async def read(driver, network):
        monkeypatch.setattr(anyio, "connect_tcp", network)
        monkeypatch.setitem(_DRIVER_REGISTRY, driver.DRIVER_INFO["id"], driver)
        state, events = StateStore(), EventBus()
        state.set_event_bus(events)
        manager = DeviceManager(state, events)
        managers.append(manager)
        await manager.add_device({
            "id": "widget", "driver": driver.DRIVER_INFO["id"], "name": "Widget",
            "config": {
                "host": HOST, "port": PORT, "poll_interval": 0, "verify_timeout": 0.05,
            },
        })
        return state.get("device.widget.offline_reason"), state.get("device.widget.offline_detail")

    yield read
    for manager in managers:
        await manager.disconnect_all()


@BOTH_CLIENTS
async def test_an_address_nobody_answers_at_reads_unreachable(card, driver):
    assert await card(driver, _nobody) == (UNREACHABLE, CANT_REACH)


@BOTH_CLIENTS
async def test_a_device_that_takes_the_connection_and_says_nothing_reads_no_response(card, driver):
    reason, detail = await card(driver, _accepts_and_says_nothing)

    assert reason == NO_RESPONSE
    assert detail.startswith("The device didn't respond as expected.")


@BOTH_CLIENTS
async def test_a_name_refused_at_both_its_addresses_reads_refused(card, driver):
    reason, detail = await card(driver, _refused_at_both_addresses)

    assert reason == CONNECTION_REFUSED
    assert detail.startswith(f"Connection refused on {HOST}:{PORT}.")


async def test_the_log_names_the_address_and_never_the_error_class(card, caplog):
    with caplog.at_level(logging.WARNING):
        await card(AcmePlatformClientDriver, _nobody)

    said = [r.getMessage() for r in caplog.records if "Failed to connect" in r.getMessage()]
    assert said
    assert all(f"{HOST}:{PORT}" in line and "ConnectTimeout" not in line for line in said)


def _raised_while_handling(earlier: BaseException, later: BaseException) -> BaseException:
    try:
        try:
            raise earlier
        except BaseException:
            raise later
    except BaseException as exc:
        return exc


def test_a_timeout_the_driver_moved_on_from_is_not_the_reason():
    """A driver that tries https, times out, and is then answered on http was
    reached: the later answer is how it ended."""
    request = httpx.Request("GET", f"http://{HOST}/")
    answered = httpx.HTTPStatusError(
        "Server error '500 Internal Server Error'", request=request,
        response=httpx.Response(500, request=request),
    )
    exc = _raised_while_handling(httpx.ConnectTimeout(""), answered)

    fault = classify_connection_fault(last_error=None, exc=exc, host=HOST, port=80)

    assert fault.code == TRANSPORT_DISCONNECTED


@pytest.mark.parametrize("exc", [
    httpx.WriteTimeout(""), httpx.PoolTimeout(""), TimeoutError(),
], ids=["sending", "waiting for a free connection", "a bare timeout"])
def test_a_timeout_that_names_neither_wait_stays_generic(exc):
    fault = classify_connection_fault(last_error=None, exc=exc, host=HOST, port=80)

    assert fault.code == TRANSPORT_DISCONNECTED
