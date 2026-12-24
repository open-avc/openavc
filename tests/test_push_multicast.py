"""Tests for the driver push primitive (``push: {type: multicast}``).

Platform-feature tests with an INVENTED device (acme_mixer) and synthetic
frames per the test policy. Socket-level tests drive unicast loopback
datagrams into the shared listener socket — delivery and demux are
source-IP based, so no actual multicast group membership is required in
the test environment (group joins are best-effort there anyway).
"""

import asyncio
import socket

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.driver_loader import validate_driver_definition
from openavc.discovery.multicast import set_shared_port_reuse
from openavc.transport import multicast_listener as ml


def _make_driver(definition: dict, config: dict | None = None, device_id: str = "dev1"):
    cls = create_configurable_driver_class(definition)
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    return cls(device_id, config or {}, state, events)


class _HeldUdpPort:
    """A UDP port held until the listener under test shares it.

    The holder binds the wildcard address with the reuse flags the listener
    binds with, so the listener's bind shares the number instead of colliding.
    The flags go on before the bind: Windows refuses to share a port whose
    first socket did not ask for sharing when it bound, even if it asks later.
    ``release()`` lets go once the listener holds the port and before anything
    is sent to it, so the listener is the only socket receiving there.
    """

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        set_shared_port_reuse(self._sock)
        self._sock.bind(("", 0))
        self.port = self._sock.getsockname()[1]

    def release(self) -> None:
        self._sock.close()


@pytest.fixture
def held_port():
    held = _HeldUdpPort()
    yield held
    held.release()


def _mixer_def(**overrides) -> dict:
    d = {
        "id": "acme_mixer",
        "name": "Acme Mixer",
        "manufacturer": "Acme",
        "category": "audio",
        "version": "1.0.0",
        "author": "Test",
        "description": "Invented push-capable mixer",
        "transport": "tcp",
        "delimiter": "\\r",
        "source_url": "https://example.com",
        "config_schema": {
            "host": {"type": "string", "required": True, "label": "IP"},
            "notify_group": {"type": "string", "default": "239.10.10.10"},
            "notify_port": {"type": "integer", "default": 17000},
        },
        "default_config": {
            "host": "",
            "notify_group": "239.10.10.10",
            "notify_port": 17000,
        },
        "push": {
            "type": "multicast",
            "group": "{notify_group}",
            "port": "{notify_port}",
        },
        "commands": {},
        "state_variables": {
            "mute": {"type": "boolean", "label": "Mute"},
            "level": {"type": "integer", "label": "Level"},
            "meter": {"type": "integer", "label": "Meter"},
        },
        "responses": [
            {"match": r"NOTIFY MUTE (\d)", "set": {"mute": "$1"}},
            {"match": r"NOTIFY LEVEL (\d+)", "set": {"level": "$1"}},
            {"match": r"NOTIFY METER (\d+)", "set": {"meter": "$1"}, "throttle": 60},
        ],
    }
    d.update(overrides)
    return d


@pytest.fixture(autouse=True)
async def _clean_registry():
    yield
    await ml.close_all()


# ===========================================================================
# Loader validation
# ===========================================================================


def test_loader_accepts_valid_push_block():
    assert validate_driver_definition(_mixer_def()) == []


def test_loader_accepts_literal_group_and_port():
    d = _mixer_def()
    d["push"] = {"type": "multicast", "group": "239.0.0.100", "port": 17000}
    assert validate_driver_definition(d) == []


@pytest.mark.parametrize(
    "push, expect",
    [
        # tcp_listener and http_listener are real types now — `group` applies
        # to neither (their own accept/reject matrices live in
        # test_push_tcp_listener.py and test_push_http_listener.py).
        ({"type": "tcp_listener", "group": "239.0.0.1", "port": 1}, "unknown key"),
        ({"type": "http_listener", "group": "239.0.0.1", "port": 1}, "unknown key"),
        # sse is a real type now, but group/port don't apply to it (and it
        # requires the http transport — this invented mixer is tcp).
        ({"type": "sse", "group": "239.0.0.1", "port": 1}, "unknown key"),
        ({"group": "239.0.0.1", "port": 1}, "missing or unknown 'type'"),
        ({"type": "multicast", "group": "239.0.0.1", "port": 1, "bogus": 1}, "unknown key"),
        ({"type": "multicast", "group": "192.168.1.5", "port": 1}, "multicast address"),
        ({"type": "multicast", "group": "not-an-ip", "port": 1}, "multicast address"),
        ({"type": "multicast", "port": 17000}, "missing 'group'"),
        ({"type": "multicast", "group": "239.0.0.1"}, "missing 'port'"),
        ({"type": "multicast", "group": "239.0.0.1", "port": 0}, "port must be"),
        ({"type": "multicast", "group": "239.0.0.1", "port": 65536}, "port must be"),
        ({"type": "multicast", "group": "239.0.0.1", "port": True}, "port must be"),
        (
            {"type": "multicast", "group": "{undeclared_field}", "port": 1},
            "not declared",
        ),
        ({"type": "multicast", "group": "{}", "port": 1}, "no {config_field} token"),
        ("multicast", "must be a mapping"),
    ],
)
def test_loader_rejects_bad_push_blocks(push, expect):
    d = _mixer_def()
    d["push"] = push
    errors = validate_driver_definition(d)
    assert any(expect in e for e in errors), errors


@pytest.mark.parametrize("throttle", ["fast", -1, 0, True])
def test_loader_rejects_bad_throttle(throttle):
    d = _mixer_def()
    d["responses"][0]["throttle"] = throttle
    errors = validate_driver_definition(d)
    assert any("throttle must be a positive number" in e for e in errors), errors


def test_factory_copies_push_into_driver_info():
    drv = _make_driver(_mixer_def(), {"host": "10.0.0.5"})
    assert drv.DRIVER_INFO["push"]["type"] == "multicast"


# ===========================================================================
# Listener registry — sharing, refcounting, demux
# ===========================================================================


@pytest.mark.asyncio
async def test_registry_shares_socket_and_refcounts(held_port):
    port = held_port.port
    got_a: list[bytes] = []
    got_b: list[bytes] = []
    sub_a = await ml.subscribe("239.10.10.10", port, "10.0.0.1", lambda d, a: got_a.append(d), "a")
    sub_b = await ml.subscribe("239.10.10.11", port, "10.0.0.2", lambda d, a: got_b.append(d), "b")

    assert len(ml._registry._listeners) == 1
    listener = ml._registry._listeners[port]
    assert set(listener.groups) == {"239.10.10.10", "239.10.10.11"}

    await sub_a.close()
    assert port in ml._registry._listeners  # b still holds it
    assert "239.10.10.10" not in listener.groups

    await sub_b.close()
    assert port not in ml._registry._listeners


@pytest.mark.asyncio
async def test_registry_demuxes_by_source_ip(held_port):
    port = held_port.port
    got_a: list[bytes] = []
    got_b: list[bytes] = []
    sub_a = await ml.subscribe("239.10.10.10", port, "10.0.0.1", lambda d, a: got_a.append(d), "a")
    sub_b = await ml.subscribe("239.10.10.10", port, "10.0.0.2", lambda d, a: got_b.append(d), "b")
    listener = ml._registry._listeners[port]

    listener.deliver(b"for-a", ("10.0.0.1", 5000))
    listener.deliver(b"for-b", ("10.0.0.2", 5000))
    listener.deliver(b"for-nobody", ("10.0.0.3", 5000))

    assert got_a == [b"for-a"]
    assert got_b == [b"for-b"]
    await sub_a.close()
    await sub_b.close()


@pytest.mark.asyncio
async def test_loopback_subscription_matches_local_sources(held_port):
    """A simulated device (host rewritten to 127.0.0.1) accepts frames from
    any local address — the simulator's sender socket uses a real interface."""
    port = held_port.port
    got: list[bytes] = []
    sub = await ml.subscribe("239.10.10.10", port, "127.0.0.1", lambda d, a: got.append(d), "sim")
    listener = ml._registry._listeners[port]

    listener.deliver(b"loop", ("127.0.0.9", 5000))
    listener.deliver(b"remote", ("203.0.113.7", 5000))

    assert got == [b"loop"]
    await sub.close()


# ---------------------------------------------------------------------------
# Source-set resolution — the fail-closed contract every push listener shares
# ---------------------------------------------------------------------------


def _break_interface_enumeration(monkeypatch, default_route=None):
    """Make this host's own addresses undiscoverable, as on a frozen build
    whose bundle dropped the enumeration dependency."""
    import openavc.discovery.network_scanner as ns

    def _boom():
        raise RuntimeError("interface enumeration unavailable")

    monkeypatch.setattr(ns, "get_interface_ips", _boom)
    monkeypatch.setattr(ns, "get_default_route_ip", lambda: default_route)


@pytest.mark.asyncio
async def test_loopback_resolution_never_widens_to_any_source(monkeypatch):
    """Failing to enumerate this host's addresses narrows the accepted set to
    loopback. It must never resolve to "match anything" — that would turn the
    gate every push listener leans on into a no-op for the one host shape
    (a simulator-redirected device) that is easiest to reach."""
    _break_interface_enumeration(monkeypatch)

    ips = await ml.resolve_source_ips("127.0.0.1", "sim")

    assert ips == {"127.0.0.1"}


@pytest.mark.asyncio
async def test_loopback_resolution_falls_back_to_default_route(monkeypatch):
    """The routing table still names one of our own addresses when interface
    enumeration is unavailable, so a simulator sending from the host's LAN
    interface keeps working instead of being silently dropped."""
    _break_interface_enumeration(monkeypatch, default_route="192.0.2.50")

    ips = await ml.resolve_source_ips("127.0.0.1", "sim")

    assert ips == {"127.0.0.1", "192.0.2.50"}


@pytest.mark.asyncio
async def test_resolution_of_a_hostless_device_stays_deny_all(monkeypatch):
    """A device with no host matches nothing — unchanged, and the reason the
    empty set has to keep meaning "deny", not "unknown so allow"."""
    ips = await ml.resolve_source_ips("", "sim")

    assert ips == set()


@pytest.mark.asyncio
async def test_unknown_source_set_denies_every_frame(held_port):
    """Defensive: a subscription carrying no accepted source set drops frames
    rather than accepting the whole segment."""
    port = held_port.port
    got: list[bytes] = []
    sub = await ml.subscribe(
        "239.10.10.11", port, "127.0.0.1", lambda d, a: got.append(d), "sim"
    )
    sub._source_ips = None  # the sentinel that used to mean "match anything"
    listener = ml._registry._listeners[port]

    listener.deliver(b"spoof", ("203.0.113.7", 5000))

    assert got == []
    await sub.close()


@pytest.mark.asyncio
async def test_same_source_feeds_all_matching_subscriptions(held_port):
    """Two device entries for one host (e.g. two ports on one chassis) both
    receive the host's frames."""
    port = held_port.port
    got_a: list[bytes] = []
    got_b: list[bytes] = []
    sub_a = await ml.subscribe("239.10.10.10", port, "10.0.0.1", lambda d, a: got_a.append(d), "a")
    sub_b = await ml.subscribe("239.10.10.10", port, "10.0.0.1", lambda d, a: got_b.append(d), "b")
    ml._registry._listeners[port].deliver(b"frame", ("10.0.0.1", 5000))
    assert got_a == [b"frame"] and got_b == [b"frame"]
    await sub_a.close()
    await sub_b.close()


# ===========================================================================
# Driver lifecycle + dispatch (end to end over a real loopback datagram)
# ===========================================================================


async def _wait_for(predicate, timeout: float = 2.0) -> None:
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not met within timeout")


@pytest.mark.asyncio
async def test_push_datagram_reaches_driver_state(held_port):
    port = held_port.port
    drv = _make_driver(
        _mixer_def(),
        {"host": "127.0.0.1", "notify_group": "239.10.10.10", "notify_port": port},
    )
    await drv._start_push()
    assert drv._push_subscription is not None
    held_port.release()
    try:
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx.sendto(b"NOTIFY MUTE 1 \r", ("127.0.0.1", port))
        tx.close()
        await _wait_for(lambda: drv.state.get("device.dev1.mute") is True)
    finally:
        await drv._stop_push()
    assert drv._push_subscription is None
    assert port not in ml._registry._listeners


@pytest.mark.asyncio
async def test_push_datagram_splits_on_delimiter(held_port):
    port = held_port.port
    drv = _make_driver(
        _mixer_def(),
        {"host": "127.0.0.1", "notify_group": "239.10.10.10", "notify_port": port},
    )
    await drv._start_push()
    held_port.release()
    try:
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        tx.sendto(b"NOTIFY MUTE 1 \rNOTIFY LEVEL 42 \r", ("127.0.0.1", port))
        tx.close()
        await _wait_for(
            lambda: drv.state.get("device.dev1.mute") is True
            and drv.state.get("device.dev1.level") == 42
        )
    finally:
        await drv._stop_push()


@pytest.mark.asyncio
async def test_start_push_unresolved_template_is_nonfatal():
    """A device whose config lacks the referenced field connects without push
    (subscription skipped with a warning) instead of erroring."""
    drv = _make_driver(_mixer_def(), {"host": "10.0.0.5", "notify_group": ""})
    drv.config.pop("notify_group", None)
    drv.config.pop("notify_port", None)
    # Simulate a stripped config: the template can't resolve.
    drv.DRIVER_INFO = dict(drv.DRIVER_INFO)
    drv.DRIVER_INFO["push"] = {
        "type": "multicast",
        "group": "{missing_field}",
        "port": "{missing_port}",
    }
    await drv._start_push()
    assert drv._push_subscription is None


@pytest.mark.asyncio
async def test_stop_push_is_idempotent(held_port):
    port = held_port.port
    drv = _make_driver(
        _mixer_def(),
        {"host": "127.0.0.1", "notify_group": "239.10.10.10", "notify_port": port},
    )
    await drv._start_push()
    await drv._stop_push()
    await drv._stop_push()
    assert drv._push_subscription is None


# ===========================================================================
# Response throttle
# ===========================================================================


@pytest.mark.asyncio
async def test_throttle_drops_repeat_matches_inside_window():
    drv = _make_driver(_mixer_def(), {"host": "10.0.0.5"})
    await drv.on_data_received(b"NOTIFY METER 10 \r")
    await drv.on_data_received(b"NOTIFY METER 99 \r")
    assert drv.state.get("device.dev1.meter") == 10  # second frame dropped


@pytest.mark.asyncio
async def test_throttle_allows_after_window_elapses():
    d = _mixer_def()
    d["responses"][2]["throttle"] = 0.02
    drv = _make_driver(d, {"host": "10.0.0.5"})
    await drv.on_data_received(b"NOTIFY METER 10 \r")
    await asyncio.sleep(0.05)
    await drv.on_data_received(b"NOTIFY METER 99 \r")
    assert drv.state.get("device.dev1.meter") == 99


@pytest.mark.asyncio
async def test_throttle_does_not_affect_unthrottled_rules():
    drv = _make_driver(_mixer_def(), {"host": "10.0.0.5"})
    await drv.on_data_received(b"NOTIFY LEVEL 1 \r")
    await drv.on_data_received(b"NOTIFY LEVEL 2 \r")
    assert drv.state.get("device.dev1.level") == 2


@pytest.mark.asyncio
async def test_throttle_on_json_rule():
    d = _mixer_def()
    d["responses"] = [
        {"json": True, "set": {"level": "vol"}, "throttle": 60},
    ]
    drv = _make_driver(d, {"host": "10.0.0.5"})
    await drv.on_data_received(b'{"vol": 10}')
    await drv.on_data_received(b'{"vol": 99}')
    assert drv.state.get("device.dev1.level") == 10


@pytest.mark.asyncio
async def test_throttle_on_osc_rule():
    from openavc.transport.osc_codec import osc_encode_message

    d = _mixer_def()
    d["transport"] = "osc"
    d["responses"] = [
        {
            "address": "/acme/meter",
            "mappings": [{"arg": 0, "state": "meter", "type": "integer"}],
            "throttle": 60,
        },
    ]
    drv = _make_driver(d, {"host": "10.0.0.5"})
    await drv.on_data_received(osc_encode_message("/acme/meter", [("i", 10)]))
    await drv.on_data_received(osc_encode_message("/acme/meter", [("i", 99)]))
    assert drv.state.get("device.dev1.meter") == 10


# A frame inside the window is held, not lost: the newest one is written when
# the window lapses. A value that stops changing inside a window (a talker's
# final position) still lands.


def _short_window_def(window=0.05):
    d = _mixer_def()
    d["responses"] = [
        {"match": r"^READ METER (\d+)", "set": {"meter": "$1"}},
        {"match": r"^NOTIFY METER (\d+)", "set": {"meter": "$1"}, "throttle": window},
    ]
    return d


@pytest.mark.asyncio
async def test_throttle_writes_the_newest_held_value_when_the_window_lapses():
    drv = _make_driver(_short_window_def(), {"host": "10.0.0.5"})
    for value in (10, 20, 30, 99):
        await drv.on_data_received(f"NOTIFY METER {value} \r".encode())
    assert drv.state.get("device.dev1.meter") == 10  # held, not yet written
    await asyncio.sleep(0.12)
    assert drv.state.get("device.dev1.meter") == 99


@pytest.mark.asyncio
async def test_throttle_caps_a_continuous_stream_at_one_write_per_window():
    window = 0.05
    drv = _make_driver(_short_window_def(window), {"host": "10.0.0.5"})
    writes: list[int] = []
    drv.state.subscribe("device.dev1.meter", lambda key, old, new, source: writes.append(new))
    loop = asyncio.get_running_loop()
    start = loop.time()
    value = 0
    while loop.time() - start < 0.3:
        value += 1
        await drv.on_data_received(f"NOTIFY METER {value} \r".encode())
        await asyncio.sleep(0.005)
    elapsed = loop.time() - start
    await asyncio.sleep(window * 2)
    assert writes[-1] == value  # the last frame of the stream landed
    assert len(writes) <= elapsed / window + 2  # and the rate held
    assert len(writes) < value


@pytest.mark.asyncio
async def test_a_held_value_does_not_overwrite_a_newer_write():
    drv = _make_driver(_short_window_def(), {"host": "10.0.0.5"})
    await drv.on_data_received(b"NOTIFY METER 10 \r")
    await drv.on_data_received(b"NOTIFY METER 20 \r")  # held
    await drv.on_data_received(b"READ METER 50 \r")  # a newer reading
    await asyncio.sleep(0.12)
    assert drv.state.get("device.dev1.meter") == 50


@pytest.mark.asyncio
async def test_a_value_held_after_a_newer_write_still_lands():
    drv = _make_driver(_short_window_def(), {"host": "10.0.0.5"})
    await drv.on_data_received(b"NOTIFY METER 10 \r")
    await drv.on_data_received(b"NOTIFY METER 20 \r")
    await drv.on_data_received(b"READ METER 50 \r")
    await drv.on_data_received(b"NOTIFY METER 30 \r")  # newer than the read
    await asyncio.sleep(0.12)
    assert drv.state.get("device.dev1.meter") == 30


@pytest.mark.asyncio
async def test_held_writes_are_dropped_when_the_session_closes():
    drv = _make_driver(_short_window_def(), {"host": "10.0.0.5"})
    await drv.on_data_received(b"NOTIFY METER 10 \r")
    await drv.on_data_received(b"NOTIFY METER 20 \r")
    await drv._close_session()
    await asyncio.sleep(0.12)
    assert drv.state.get("device.dev1.meter") == 10


@pytest.mark.asyncio
async def test_a_frame_after_the_window_is_written_at_once():
    drv = _make_driver(_short_window_def(), {"host": "10.0.0.5"})
    await drv.on_data_received(b"NOTIFY METER 10 \r")
    await asyncio.sleep(0.07)
    await drv.on_data_received(b"NOTIFY METER 99 \r")
    assert drv.state.get("device.dev1.meter") == 99


@pytest.mark.asyncio
async def test_throttled_json_rule_writes_the_held_value():
    d = _mixer_def()
    d["responses"] = [
        {"json": True, "set": {"level": "vol"}, "throttle": 0.05},
    ]
    drv = _make_driver(d, {"host": "10.0.0.5"})
    await drv.on_data_received(b'{"vol": 10}')
    await drv.on_data_received(b'{"vol": 99}')
    assert drv.state.get("device.dev1.level") == 10
    await asyncio.sleep(0.12)
    assert drv.state.get("device.dev1.level") == 99


@pytest.mark.asyncio
async def test_throttled_osc_rule_writes_the_held_value():
    from openavc.transport.osc_codec import osc_encode_message

    d = _mixer_def()
    d["transport"] = "osc"
    d["responses"] = [
        {
            "address": "/acme/meter",
            "mappings": [{"arg": 0, "state": "meter", "type": "integer"}],
            "throttle": 0.05,
        },
    ]
    drv = _make_driver(d, {"host": "10.0.0.5"})
    await drv.on_data_received(osc_encode_message("/acme/meter", [("i", 10)]))
    await drv.on_data_received(osc_encode_message("/acme/meter", [("i", 99)]))
    assert drv.state.get("device.dev1.meter") == 10
    await asyncio.sleep(0.12)
    assert drv.state.get("device.dev1.meter") == 99


def test_throttle_without_a_running_loop_drops_the_frame():
    d = _mixer_def()
    d["responses"] = [
        {"json": True, "set": {"level": "vol"}, "throttle": 60},
    ]
    drv = _make_driver(d, {"host": "10.0.0.5"})
    assert drv._apply_json_responses('{"vol": 10}')
    assert drv._apply_json_responses('{"vol": 99}')  # consumed, nothing to flush on
    assert drv.state.get("device.dev1.level") == 10


# ===========================================================================
# Simulator emission
# ===========================================================================


class _FakeSock:
    def __init__(self):
        self.sent: list[tuple[bytes, tuple[str, int]]] = []

    def sendto(self, data: bytes, dest: tuple[str, int]) -> None:
        self.sent.append((data, dest))

    def close(self) -> None:
        pass


def _sim_def() -> dict:
    d = _mixer_def()
    d["simulator"] = {
        "initial_state": {"mute": False, "level": 100},
        "notifications": {
            "mute": {"*": "NOTIFY MUTE {value:d} "},
            "level": {"*": "NOTIFY LEVEL {value} "},
        },
    }
    return d


def test_sim_resolves_push_block_from_config_templates():
    from openavc.simulator.yaml_auto import YAMLAutoSimulator

    sim = YAMLAutoSimulator(device_id="acme1", config={}, driver_def=_sim_def())
    assert sim._push_multicast == ("239.10.10.10", 17000)

    sim2 = YAMLAutoSimulator(
        device_id="acme2",
        config={"notify_group": "239.20.20.20", "notify_port": 18000},
        driver_def=_sim_def(),
    )
    assert sim2._push_multicast == ("239.20.20.20", 18000)


def test_sim_render_notification_specs():
    from openavc.simulator.push_channels import Notice, render_notice

    def render(template, key, value, state=None):
        return render_notice(Notice(template, key, value), state)

    assert render("V {value}", "k", 42) == "V 42"
    assert render("M {value:d}", "k", True) == "M 1"
    assert render("M {value:d}", "k", False) == "M 0"
    assert render("H {value:04X}", "k", 255) == "H 00FF"
    assert render("K {key} {value}", "vol", 7) == "K vol 7"
    assert render("bad {value:zz}", "k", 7) == "bad 7"
    # Another value's current setting, for a notice carrying several fields.
    state = {"level": 300, "mute": True, "in.1.gain": 12}
    assert render("C {state.level},{value:d}", "mute", True, state=state) == "C 300,1"
    assert render("C {state.mute:d}", "level", 1, state=state) == "C 1"
    assert render("C {state.in.1.gain:03d}", "x", 0, state=state) == "C 012"
    assert render("C {state.absent}", "x", 0, state=state) == "C {state.absent}"
    assert render("C {state.level}", "x", 0) == "C {state.level}"


def test_sim_notification_carries_the_other_fields_from_state():
    # One notice reports gain, level and mute together; changing any one of
    # them sends the line with the other two as they are now.
    from openavc.simulator.yaml_auto import YAMLAutoSimulator

    d = _sim_def()
    d["simulator"]["initial_state"]["gain"] = 20
    d["simulator"]["notifications"] = {
        "mute": {"*": "NOTIFY CH {state.gain},{state.level},{value:d} "},
        "level": {"*": "NOTIFY CH {state.gain},{value},{state.mute:d} "},
    }
    sim = YAMLAutoSimulator(device_id="acme1", config={}, driver_def=d)
    fake = _FakeSock()
    sim._mcast_sock = fake

    sim.set_state("mute", True)
    sim.set_state("level", 250)
    assert [data for data, _dest in fake.sent] == [
        b"NOTIFY CH 20,100,1 \r",
        b"NOTIFY CH 20,250,1 \r",
    ]


def test_sim_emits_notification_via_multicast_not_tcp():
    from openavc.simulator.yaml_auto import YAMLAutoSimulator

    sim = YAMLAutoSimulator(device_id="acme1", config={}, driver_def=_sim_def())
    fake = _FakeSock()
    sim._mcast_sock = fake

    sim.set_state("mute", True)
    assert fake.sent, "expected a multicast notification frame"
    data, dest = fake.sent[0]
    assert data == b"NOTIFY MUTE 1 \r"
    assert dest == ("239.10.10.10", 17000)


def test_sim_without_push_block_keeps_tcp_notifications():
    from openavc.simulator.yaml_auto import YAMLAutoSimulator

    d = _sim_def()
    d.pop("push")
    sim = YAMLAutoSimulator(device_id="acme1", config={}, driver_def=d)
    assert sim._push_multicast is None
