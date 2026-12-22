"""A device that dials the push listener once and keeps the connection.

What it sends reaches the subscriptions there are when it arrives, so a
driver that reconnects, which subscribes again, goes on hearing the device.
The device is invented and its frames are synthetic.
"""

import asyncio
import socket

import pytest

from openavc.transport import tcp_listener as tl
from openavc.transport.frame_parsers import build_frame_parser
from tests.test_push_tcp_listener import _FRAME_CFG, _wait_for, _wrap


@pytest.fixture(autouse=True)
async def _clean_registry():
    yield
    await tl.close_all()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _hold(port: int, first: bytes) -> asyncio.StreamWriter:
    """Mimic a device that dials once and keeps the connection."""
    _, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(first)
    await writer.drain()
    return writer


@pytest.mark.asyncio
async def test_a_held_connection_feeds_the_subscription_a_reconnect_makes():
    """The only device on the port reconnects: the listener closes with its
    last subscription and another opens, and the device never dials again."""
    port = _free_port()
    before: list[bytes] = []
    after: list[bytes] = []
    sub = await tl.subscribe(port, "127.0.0.1", lambda d, a: before.append(d), "cam")
    held = await _hold(port, b"one")
    await _wait_for(lambda: before == [b"one"])

    await sub.close()
    sub = await tl.subscribe(port, "127.0.0.1", lambda d, a: after.append(d), "cam")
    held.write(b"two")
    await _wait_for(lambda: after == [b"two"])

    assert before == [b"one"]
    held.close()
    await sub.close()


@pytest.mark.asyncio
async def test_a_held_connection_follows_a_reconnect_while_another_device_shares_the_port():
    """The listener stays open for the other device, and each frame reaches
    each current subscription once."""
    got: dict[str, list[bytes]] = {"other": [], "before": [], "after": []}
    other = await tl.subscribe(0, "127.0.0.1", lambda d, a: got["other"].append(d), "other")
    sub = await tl.subscribe(other.port, "127.0.0.1", lambda d, a: got["before"].append(d), "cam")
    held = await _hold(other.port, b"one")
    await _wait_for(lambda: got["other"] == [b"one"] and got["before"] == [b"one"])

    await sub.close()
    sub = await tl.subscribe(other.port, "127.0.0.1", lambda d, a: got["after"].append(d), "cam")
    held.write(b"two")
    await _wait_for(lambda: got["after"] == [b"two"])

    assert got == {"other": [b"one", b"two"], "before": [b"one"], "after": [b"two"]}
    held.close()
    await sub.close()
    await other.close()


@pytest.mark.asyncio
async def test_a_frame_with_no_subscription_is_dropped_and_the_connection_kept():
    """A reconnect takes a moment. What arrives meanwhile has no reader, and
    dropping the connection would lose a device that dials only once."""
    port = _free_port()
    got: list[bytes] = []
    sub = await tl.subscribe(port, "127.0.0.1", lambda d, a: None, "cam")
    held = await _hold(port, b"one")
    await asyncio.sleep(0.05)

    await sub.close()
    held.write(b"nobody")
    await held.drain()
    await asyncio.sleep(0.05)
    sub = await tl.subscribe(port, "127.0.0.1", lambda d, a: got.append(d), "cam")
    held.write(b"two")
    await _wait_for(lambda: got == [b"two"])
    held.close()
    await sub.close()


@pytest.mark.asyncio
async def test_a_held_connection_never_feeds_a_subscription_for_another_device():
    """The source is checked for each subscription, a later one included."""
    port = _free_port()
    got: list[bytes] = []
    sub = await tl.subscribe(port, "127.0.0.1", lambda d, a: None, "cam")
    held = await _hold(port, b"one")
    await asyncio.sleep(0.05)
    await sub.close()

    elsewhere = await tl.subscribe(port, "203.0.113.9", lambda d, a: got.append(d), "other")
    held.write(b"two")
    await held.drain()
    await asyncio.sleep(0.05)
    assert got == []
    held.close()
    await elsewhere.close()


@pytest.mark.asyncio
async def test_a_new_subscription_reads_a_held_connection_with_its_own_parser():
    """Framing belongs to one connection and one subscription: the new
    device's parser starts clean and frames split across reads still join."""
    port = _free_port()
    got: list[bytes] = []

    def parser():
        return build_frame_parser(dict(_FRAME_CFG))

    sub = await tl.subscribe(port, "127.0.0.1", lambda d, a: None, "cam", parser)
    held = await _hold(port, _wrap(b"NOTIFY POWER 1"))
    await asyncio.sleep(0.05)
    await sub.close()

    sub = await tl.subscribe(port, "127.0.0.1", lambda d, a: got.append(d), "cam", parser)
    frame = _wrap(b"NOTIFY POWER 0")
    held.write(frame[:9])
    await held.drain()
    await asyncio.sleep(0.05)
    held.write(frame[9:])
    await _wait_for(lambda: got == [b"NOTIFY POWER 0"])
    held.close()
    await sub.close()
