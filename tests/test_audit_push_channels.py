"""The audit says when a device sent none of its own updates, however the
driver takes them.

Each push shape is opened by an invented driver through the audit's sandbox
and delivered to over a real socket, so what the driver says it opened is held
to the traffic channel its deliveries are really recorded under.
"""

from __future__ import annotations

import asyncio
import socket
from types import SimpleNamespace

import pytest
from aiohttp import web

from openavc.audit.driver_choice import DriverChoice
from openavc.audit.limits import driver_limits
from openavc.audit.listen import start_listen
from openavc.audit.passes import DriverRun
from openavc.audit.sandbox import DriverSandbox, audit_device_id
from openavc.audit.session import AuditOptions, AuditSession, AuditTarget
from openavc.core.device_traffic import get_traffic_recorder
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.registry import _DRIVER_REGISTRY
from openavc.transport import http_listener, multicast_listener, tcp_listener, udp_listener
from openavc.utils.log_redaction import get_secret_registry
from tests.helpers import wait_for_condition

DRIVER_ID = "acme_pusher"
GROUP = "239.10.10.10"
EVENT = b"PWR=on"


def _definition(push: dict, **extra) -> dict:
    return {
        "id": DRIVER_ID,
        "name": "Acme Pusher",
        "manufacturer": "Acme",
        "category": "utility",
        "transport": "tcp",
        "default_config": {"port": 1, "poll_interval": 0},
        "config_schema": {"host": {"type": "string"}, "port": {"type": "integer"}},
        "state_variables": {"power": {"type": "boolean", "label": "Power"}},
        "commands": {},
        "responses": [{"match": r"PWR=(\w+)", "set": {"power": "$1"}}],
        "push": push,
        **extra,
    }


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _send_udp(port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.sendto(EVENT, ("127.0.0.1", port))


class _Device:
    """A device that says nothing on its control port, and one event when
    told to, the way its shape sends one."""

    def __init__(self, shape: str) -> None:
        self.shape = shape
        self.push_port = 0 if shape == "tcp_listener" else _free_udp_port()
        self.port = 0
        self._events: list[asyncio.Queue] = []

    def definition(self) -> dict:
        if self.shape == "sse":
            return _definition({"type": "sse", "path": "/events"}, transport="http")
        push = {"type": self.shape}
        if self.shape != "http_listener":
            push["port"] = self.push_port
        if self.shape == "multicast":
            push["group"] = GROUP
        return _definition(push)

    async def start(self) -> None:
        if self.shape == "sse":
            app = web.Application()
            app.router.add_get("/events", self._stream)
            self._web = web.AppRunner(app, handler_cancellation=True)
            await self._web.setup()
            site = web.TCPSite(self._web, "127.0.0.1", 0)
            await site.start()
            self.port = site._server.sockets[0].getsockname()[1]
            return

        async def quiet(reader, writer):
            await reader.read()
            writer.close()

        self._control = await asyncio.start_server(quiet, "127.0.0.1", 0)
        self.port = self._control.sockets[0].getsockname()[1]

    async def _stream(self, request):
        answer = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await answer.prepare(request)
        events: asyncio.Queue = asyncio.Queue()
        self._events.append(events)
        while True:
            await answer.write(await events.get())

    async def send_event(self, device_id: str, opened) -> None:
        if self.shape == "sse":
            await wait_for_condition(lambda: self._events)
            self._events[-1].put_nowait(b"data: " + EVENT + b"\n\n")
        elif self.shape == "http_listener":
            request = http_listener.HTTPPushRequest(body=EVENT, source_ip="127.0.0.1")
            assert await http_listener.dispatch(device_id, "", request) == 200
        elif self.shape == "tcp_listener":
            port = int(opened.where.rsplit(" ", 1)[1])
            _, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(EVENT)
            await writer.drain()
            writer.close()
        else:
            _send_udp(self.push_port)

    async def stop(self) -> None:
        if self.shape == "sse":
            await self._web.cleanup()
        else:
            self._control.close()


@pytest.fixture
async def device(request):
    device = _Device(request.param)
    await device.start()
    _DRIVER_REGISTRY[DRIVER_ID] = create_configurable_driver_class(device.definition())
    yield device
    _DRIVER_REGISTRY.pop(DRIVER_ID, None)
    await device.stop()
    http_listener.close_all()
    for listener in (multicast_listener, tcp_listener, udp_listener):
        await listener.close_all()
    get_traffic_recorder().clear()
    get_secret_registry().clear()


def _limits(sandbox) -> list[dict]:
    attempt = SimpleNamespace(
        to_dict=lambda: {"traffic": {"not_captured": False}}, sandbox=sandbox,
    )
    run = SimpleNamespace(
        index=0, choice=SimpleNamespace(identity={"name": "Acme Pusher"}, driver_id=DRIVER_ID),
        listens=[attempt],
    )
    return driver_limits(SimpleNamespace(runs=[run], no_driver=False))


NONE_ARRIVED = (
    ", and none arrived while the audit ran, so the driver saw only what it asked for itself. "
)
IF_CHANGED = "If something on the device has changed, "
SAID = {
    "http_listener": (
        "Acme Pusher asked the device to send its events to {where}" + NONE_ARRIVED
        + "A firewall on this computer, or between it and the device, may be blocking "
        "the device's connection."
    ),
    "tcp_listener": (
        "Acme Pusher listens for the device's events on TCP port {port}" + NONE_ARRIVED
        + IF_CHANGED + "a firewall on this computer, or between it and the device, may be "
        "blocking the device's connection."
    ),
    "udp_listener": (
        "Acme Pusher listens for the device's events on UDP port {port}" + NONE_ARRIVED
        + IF_CHANGED + "check that it is set to send to this computer, and that no firewall "
        "is blocking the port."
    ),
    "multicast": (
        "Acme Pusher listens for the device's events on multicast group 239.10.10.10, "
        "port {port}" + NONE_ARRIVED
        + IF_CHANGED + "check that its notifications are turned on, and that the network "
        "carries multicast from it to this computer."
    ),
    "sse": (
        "Acme Pusher listens for the device's events on its event stream /events" + NONE_ARRIVED
        + IF_CHANGED + "check OpenAVC's log for whether the device opened the stream."
    ),
}


@pytest.mark.parametrize("device", list(SAID), indirect=True)
async def test_a_device_that_sends_none_of_its_events_is_a_limit_until_one_arrives(device):
    device_id = audit_device_id("push")
    sandbox = DriverSandbox(device_id, DRIVER_ID, {"host": "127.0.0.1", "port": device.port})
    try:
        await sandbox.start()
        assert sandbox.push_channels() == []
        await sandbox.connect()
        [opened] = sandbox.push_channels()
        assert opened.channel == device.shape

        [limit] = _limits(sandbox)
        assert limit["id"] == "push_never_arrived"
        assert limit["channels"] == [{"channel": device.shape, "where": opened.where}]
        port = opened.where.rsplit(" ", 1)[-1]
        assert limit["text"] == SAID[device.shape].format(where=opened.where, port=port)

        await device.send_event(device_id, opened)
        await wait_for_condition(lambda: sandbox.device_state().get("power") is True)
        assert _limits(sandbox) == []
    finally:
        await sandbox.stop()
    # The report is built after the driver has stopped and closed its channel.
    assert sandbox.push_channels() == [opened]


@pytest.mark.parametrize("device", ["udp_listener"], indirect=True)
async def test_the_listen_step_waits_for_a_change_before_saying_no_event_came(device):
    """A device that sends only when something changes is quiet while nothing
    does: the step says so once the person has changed something on it."""
    session = AuditSession("psh1", AuditTarget("127.0.0.1", "127.0.0.1"), AuditOptions())
    run = DriverRun(index=0, choice=DriverChoice(
        driver_id=DRIVER_ID, identity={"name": "Acme Pusher", "version": "1.0.0"},
    ))
    run.config = {"host": "127.0.0.1", "port": device.port}
    session.runs.append(run)
    listen = await start_listen(
        session, run, min_seconds=0.1, min_cycles=1, max_seconds=5.0, flush_seconds=0.02,
    )
    try:
        await wait_for_condition(lambda: listen.status == "done")
        [channel] = listen.to_dict()["push"]["channels"]
        assert channel == {
            "channel": "udp_listener", "where": f"UDP port {device.push_port}", "heard": False,
        }
        assert listen.to_dict()["push"]["text"] == ""
        listen.answer_front_panel("could_not_try")
        assert listen.to_dict()["push"]["text"] == ""

        listen.answer_front_panel("did_not")
        said = listen.to_dict()["push"]["text"]
        assert said.startswith(
            f"Acme Pusher listens for the device's events on UDP port {device.push_port}"
        )

        _send_udp(device.push_port)
        await wait_for_condition(lambda: listen.to_dict()["push"]["channels"][0]["heard"])
        assert listen.to_dict()["push"]["text"] == ""
        assert listen.report_record()["push_channels"] == [{**channel, "heard": True}]
    finally:
        await run.stop()
