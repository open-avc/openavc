"""A discovered peer that turns up somewhere else is dialed where it is now.

A peer is dialed at the address, port and scheme of the first beacon heard
from it. Its reconnect loop kept dialing that endpoint for as long as the
peer kept beaconing, and a fresh beacon only refreshed ``last_seen``, which
also kept the peer from ever being pruned and rediscovered. So a peer that
came back on a new address (a DHCP lease, a different adapter), a new port,
or with HTTPS turned on was never reached again. When that peer has the
larger instance id the pair stays apart for good: its own dial is turned away
as a duplicate, because the other side's loop is still running.

Platform test: no real peer, the outbound connect is stubbed.
"""

import asyncio
import json

import pytest

from openavc.core.isc import DISCOVERY_MAGIC, PeerInfo

PEER_ID = "ffff-2222"


def _beacon(port: int = 8080, **extra) -> bytes:
    body = {"instance_id": PEER_ID, "name": "Room B", "port": port,
            "version": "0.37.0", "protocol": "1", **extra}
    return DISCOVERY_MAGIC + json.dumps(body).encode()


class _UnreachablePeer:
    """Refuses every dial, and records where each one went."""

    def __init__(self, isc, during_first_dial=None):
        self.dials: list[tuple[str, int, str]] = []
        self.dialed = asyncio.Event()
        self._during_first_dial = during_first_dial
        isc._outbound_connect = self._connect

    async def _connect(self, peer_id, host, port, scheme):
        self.dials.append((host, port, scheme))
        if len(self.dials) == 1 and self._during_first_dial:
            self._during_first_dial()
        self.dialed.set()
        raise ConnectionRefusedError("connection refused")

    async def next_dial(self, timeout: float = 2.0) -> None:
        """Well inside the first backoff (5 s): a dial this soon was asked for."""
        self.dialed.clear()
        await asyncio.wait_for(self.dialed.wait(), timeout=timeout)


async def _until(condition, timeout: float = 2.0) -> None:
    """Well inside the first backoff (5 s), like ``next_dial``."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("not reached in time")
        await asyncio.sleep(0.01)


async def _stop(isc):
    isc._running = False
    isc._wake_reconnects()
    tasks = list(isc._connect_tasks.values())
    if tasks:
        await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=2.0)


async def test_a_beacon_from_a_new_address_is_dialed_there_now(isc):
    peer = _UnreachablePeer(isc)
    try:
        isc._handle_beacon(_beacon(), ("192.0.2.10", 51000))
        await asyncio.wait_for(peer.dialed.wait(), timeout=2.0)

        isc._handle_beacon(_beacon(), ("192.0.2.20", 51000))
        await peer.next_dial()

        assert peer.dials == [("192.0.2.10", 8080, "http"), ("192.0.2.20", 8080, "http")]
        assert isc._peers[PEER_ID].host == "192.0.2.20"
    finally:
        await _stop(isc)


async def test_a_new_port_is_dialed_too(isc):
    peer = _UnreachablePeer(isc)
    try:
        isc._handle_beacon(_beacon(port=8080), ("192.0.2.10", 51000))
        await asyncio.wait_for(peer.dialed.wait(), timeout=2.0)

        isc._beacon_rate.clear()  # the same address again, inside its 5 s limit
        isc._handle_beacon(_beacon(port=8090), ("192.0.2.10", 51000))
        await peer.next_dial()

        assert peer.dials[-1] == ("192.0.2.10", 8090, "http")
    finally:
        await _stop(isc)


async def test_https_turned_on_is_dialed_over_its_tls_port(isc):
    peer = _UnreachablePeer(isc)
    try:
        isc._handle_beacon(_beacon(), ("192.0.2.10", 51000))
        await asyncio.wait_for(peer.dialed.wait(), timeout=2.0)

        isc._beacon_rate.clear()
        isc._handle_beacon(_beacon(scheme="https", tls_port=8443), ("192.0.2.10", 51000))
        await peer.next_dial()

        assert peer.dials[-1] == ("192.0.2.10", 8443, "https")
        assert isc._peers[PEER_ID].scheme == "https"
    finally:
        await _stop(isc)


async def test_a_move_heard_during_a_dial_is_not_missed(isc):
    """The beacon lands while the loop is dialing, not while it waits: the
    retry still goes to the new address without sitting out the backoff."""
    peer = _UnreachablePeer(
        isc, during_first_dial=lambda: isc._handle_beacon(_beacon(), ("192.0.2.20", 51000)),
    )
    try:
        isc._handle_beacon(_beacon(), ("192.0.2.10", 51000))
        await _until(lambda: len(peer.dials) >= 2)

        assert peer.dials == [("192.0.2.10", 8080, "http"), ("192.0.2.20", 8080, "http")]
    finally:
        await _stop(isc)


async def test_a_connected_peer_heard_from_another_address_is_left_alone(isc):
    """A peer with two adapters beacons from both; the working connection
    stays where it is."""
    isc._peers[PEER_ID] = PeerInfo(
        instance_id=PEER_ID, name="Room B", host="192.0.2.10", port=8080, connected=True,
    )

    isc._handle_beacon(_beacon(port=8090, scheme="https", tls_port=8443), ("192.0.2.20", 51000))

    peer = isc._peers[PEER_ID]
    assert (peer.host, peer.port, peer.scheme) == ("192.0.2.10", 8080, "http")
    assert isc._connect_tasks == {}


async def test_a_manual_peer_keeps_its_own_address(isc):
    """A manual peer's entry moves to its real id once it answers, and the
    loop keeps dialing the address that was typed in."""
    peer = _UnreachablePeer(isc)
    isc._running = True
    key = "manual:192.0.2.30:8080"
    isc._peers[key] = PeerInfo(instance_id=key, name="192.0.2.30:8080",
                               host="192.0.2.30", port=8080, source="manual")
    isc._schedule_connect(key, "192.0.2.30", 8080)
    try:
        await asyncio.wait_for(peer.dialed.wait(), timeout=2.0)
        del isc._peers[key]
        isc._wake_reconnects()
        await peer.next_dial()

        assert peer.dials == [("192.0.2.30", 8080, "http")] * 2
    finally:
        await _stop(isc)


@pytest.fixture
def isc(state, events):
    """A manager with no peers of its own, running, and with nothing behind
    the UDP or WebSocket sides."""
    from openavc.core.isc import ISCManager

    class _Devices:
        async def send_command(self, *a, **k):
            return None

        def list_devices(self):
            return []

    state.set_event_bus(events)
    manager = ISCManager(
        state=state,
        events=events,
        devices=_Devices(),
        shared_state_patterns=["var.*"],
        auth_key="testkey",
        instance_id="aaaa-1111",
        instance_name="Test Room A",
        http_port=8080,
        manual_peers=[],
    )
    manager._running = True
    return manager


class _Socket:
    """An inbound socket that answers the challenge as the peer would."""

    def __init__(self):
        self.sent = []

    async def send_text(self, text):
        self.sent.append(json.loads(text))

    async def receive_text(self):
        from openavc.core.isc import _client_proof
        return json.dumps({"type": "isc.auth", "response": _client_proof("testkey", self.sent[-1]["nonce"])})

    async def close(self):
        pass


async def test_a_peer_only_it_can_dial_is_taken(isc):
    """A firewall on the peer's side: our dial never gets there, and its own
    was turned away as a duplicate of ours for as long as ours went on."""
    peer = _UnreachablePeer(isc)
    try:
        isc._handle_beacon(_beacon(), ("192.0.2.10", 51000))
        await _until(lambda: PEER_ID in isc._unreached)

        taken = await isc.accept_inbound(_Socket(), {
            "type": "isc.hello", "instance_id": PEER_ID, "name": "Room B"})

        assert taken == PEER_ID
        assert isc._connections[PEER_ID].direction == "inbound"
        assert PEER_ID not in isc._connect_tasks
        assert len(peer.dials) == 1
    finally:
        await _stop(isc)


async def test_a_peer_whose_dial_ended_is_dialed_again_at_its_next_beacon(isc):
    """Turned away once as a duplicate, it was never dialed again."""
    dials = []

    async def turned_away(*args):
        dials.append(args)
        raise ConnectionRefusedError("duplicate")

    isc._outbound_connect = turned_away
    try:
        isc._handle_beacon(_beacon(), ("192.0.2.10", 51000))
        await _until(lambda: dials and PEER_ID not in isc._connect_tasks)
        isc._beacon_rate.clear()
        isc._handle_beacon(_beacon(), ("192.0.2.10", 51000))
        await _until(lambda: len(dials) == 2)
    finally:
        await _stop(isc)


async def test_a_script_can_ask_the_peer_whose_event_it_is_answering(isc):
    """The answer comes in on the loop that was waiting for the script."""
    from openavc.core.isc import PeerConnection

    asked, answers = [], []

    class _Peer:
        async def send_text(self, text):
            asked.append(json.loads(text))

    async def answer_with_a_command(_event, _payload):
        answers.append(await isc.send_command(PEER_ID, "projector", "power_on"))

    isc._running = True
    isc._peers[PEER_ID] = PeerInfo(instance_id=PEER_ID, name="Room B", host="", port=0, connected=True)
    isc._connections[PEER_ID] = PeerConnection(_Peer(), "inbound")
    isc.events.on(f"isc.{PEER_ID}.call", answer_with_a_command)
    try:
        await isc.take_message(PEER_ID, {"type": "isc.event", "event": "call", "payload": {}})
        await _until(lambda: asked)
        await isc.take_message(PEER_ID, {
            "type": "isc.command_result", "id": asked[0]["id"], "success": True, "result": "on"})
        await _until(lambda: answers)
    finally:
        await _stop(isc)

    assert answers == ["on"]
    await _until(isc._lines.idle)


async def test_a_dial_under_way_after_a_failed_one_still_counts(isc):
    """The peer was restarting; now both dial at once. Giving way here while
    the peer gives way there would end both connections."""
    under_way, ends = asyncio.Event(), asyncio.Event()
    dials = []

    async def second_gets_through(*args):
        dials.append(args)
        if len(dials) == 1:
            raise OSError("host is down")
        under_way.set()
        await ends.wait()

    isc._outbound_connect = second_gets_through
    try:
        isc._handle_beacon(_beacon(), ("192.0.2.10", 51000))
        await _until(lambda: PEER_ID in isc._unreached)
        isc._reconnect_wakeups[PEER_ID].set()
        await asyncio.wait_for(under_way.wait(), 2)

        taken = await isc.accept_inbound(_Socket(), {
            "type": "isc.hello", "instance_id": PEER_ID, "name": "Room B"})

        assert taken is None
        assert PEER_ID in isc._connect_tasks
    finally:
        isc._running = False
        ends.set()
        await _stop(isc)


@pytest.mark.parametrize("extra", [
    {"instance_id": {"a": 1}}, {"instance_id": ""}, {"port": "80 80"}, {"port": 0}, {"port": True},
    {"scheme": "https", "tls_port": [1]},
])
def test_an_announcement_that_is_not_one_is_ignored(isc, extra):
    isc._handle_beacon(_beacon(**extra), ("192.0.2.10", 51000))
    isc._handle_beacon(DISCOVERY_MAGIC + b"[1]", ("192.0.2.11", 51000))
    assert isc._peers == {}


def test_made_up_systems_are_listed_only_to_a_limit(isc, monkeypatch):
    """Each listed system is dialed for as long as it is listed, before it has
    proved anything."""
    monkeypatch.setattr("openavc.core.isc_strangers.MAX_DISCOVERED_PEERS", 3)
    dialed = []
    monkeypatch.setattr(isc, "_schedule_connect", lambda peer_id, *where: dialed.append(peer_id))
    for n in range(6):
        isc._handle_beacon(_beacon(instance_id=f"made-up-{n}"), (f"192.0.2.{n + 1}", 51000))
    assert len(isc._peers) == len(dialed) == 3
