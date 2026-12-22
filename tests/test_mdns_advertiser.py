"""Tests for the mDNS advertiser TXT pair construction.

Focused on the scheme/port behaviour added for HTTPS support — readers
without the new `scheme` key must still default to plain HTTP, and the
SRV port must point at the TLS listener when TLS is on.
"""

from __future__ import annotations

import os

from openavc.discovery import mdns_advertiser
from openavc.discovery.mdns_advertiser import MDNSAdvertiser


def _make_advertiser(**overrides) -> MDNSAdvertiser:
    kwargs = {
        "instance_name": "Test Room",
        "instance_id": "test-instance-id",
        "http_port": 8080,
        "version": "0.1.0",
    }
    kwargs.update(overrides)
    return MDNSAdvertiser(**kwargs)


def test_txt_pairs_omit_scheme_when_tls_off():
    adv = _make_advertiser()
    pairs = adv._build_txt_pairs()
    assert pairs == {
        "name": "Test Room",
        "id": "test-instance-id",
        "version": "0.1.0",
        "path": "/panel",
    }
    assert "scheme" not in pairs


def test_txt_pairs_include_scheme_https_when_tls_on():
    adv = _make_advertiser(tls_enabled=True, tls_port=8443)
    pairs = adv._build_txt_pairs()
    assert pairs["scheme"] == "https"
    # baseline keys still present
    assert pairs["name"] == "Test Room"
    assert pairs["id"] == "test-instance-id"
    assert pairs["version"] == "0.1.0"
    assert pairs["path"] == "/panel"


def test_service_port_is_http_port_when_tls_off():
    adv = _make_advertiser(http_port=9090)
    assert adv._service_port == 9090


def test_service_port_is_tls_port_when_tls_on():
    """SRV record must point at the TLS listener, not the redirect listener."""
    adv = _make_advertiser(http_port=8080, tls_enabled=True, tls_port=8443)
    assert adv._service_port == 8443


def test_tls_port_zero_default_when_tls_off():
    """Default tls_port stays at 0 when TLS isn't in play — never advertised."""
    adv = _make_advertiser()
    assert adv._tls_port == 0
    assert adv._service_port == 8080


# --- Direct A queries for "<hostname>.local" ---
#
# Hosts with a native mDNS responder (Windows, avahi) answer their own
# hostname; appliance deployments have no other responder, so the advertiser
# must answer or the hostname URL shown on the setup screen / Panel Access
# card never resolves from a phone.

import asyncio  # noqa: E402
import struct  # noqa: E402

from openavc.discovery.mdns_advertiser import SERVICE_TYPE  # noqa: E402
from openavc.discovery.mdns_scanner import (  # noqa: E402
    DNS_TYPE_A,
    DNS_TYPE_AAAA,
    DNS_TYPE_PTR,
    encode_dns_name,
)


def _query_packet(name: str, qtype: int) -> bytes:
    header = struct.pack("!HHHHHH", 0, 0, 1, 0, 0, 0)
    return header + encode_dns_name(name) + struct.pack("!HH", qtype, 1)


async def _announcements_for(adv, packet) -> list:
    sent = []

    async def fake_announce():
        sent.append(True)

    adv._send_announcement = fake_announce
    adv._handle_query(packet, ("192.168.1.9", 5353))
    await asyncio.sleep(0)
    return sent


async def test_answers_a_query_for_own_hostname():
    adv = _make_advertiser()
    adv._hostname = "openavc-box"
    packet = _query_packet("openavc-box.local.", DNS_TYPE_A)
    assert await _announcements_for(adv, packet)


async def test_a_query_matches_case_insensitively():
    adv = _make_advertiser()
    adv._hostname = "OpenAVC-Box"
    packet = _query_packet("openavc-box.LOCAL.", DNS_TYPE_A)
    assert await _announcements_for(adv, packet)


async def test_ignores_a_query_for_other_hosts():
    adv = _make_advertiser()
    adv._hostname = "openavc-box"
    packet = _query_packet("some-other-host.local.", DNS_TYPE_A)
    assert not await _announcements_for(adv, packet)


# --- Shutdown must not race query-triggered announcements ---
#
# A query arriving mid-shutdown makes _handle_query schedule an announcement.
# stop() must cancel/await those tasks before it closes the socket, or the
# send fires against a torn-down socket.


class _FakeSock:
    def __init__(self):
        self.closed = False

    def fileno(self):
        return 0

    def sendto(self, *a, **k):
        return 0

    def setsockopt(self, *a, **k):
        pass

    def settimeout(self, *a, **k):
        pass

    def close(self):
        self.closed = True


async def test_stop_drains_query_spawned_announcement():
    """stop() cancels in-flight query-triggered announcements before closing
    the socket, so none runs against torn-down state."""
    adv = _make_advertiser()
    adv._running = True
    adv._sock = _FakeSock()

    started = asyncio.Event()
    ran_against_closed = []

    async def slow_announce():
        started.set()
        # Outlast stop() (its goodbye path sleeps ~0.25s) so the send is still
        # pending when the socket is closed — the shutdown race window.
        await asyncio.sleep(0.5)
        if adv._sock is None or adv._sock.closed:
            ran_against_closed.append(True)

    adv._send_announcement = slow_announce

    # A PTR query for our service type schedules an announcement — the exact
    # shutdown race window.
    packet = _query_packet(SERVICE_TYPE.rstrip("."), DNS_TYPE_PTR)
    adv._handle_query(packet, ("192.168.1.9", 5353))
    await started.wait()
    assert len(adv._announce_tasks) == 1

    await adv.stop()

    # Give any *leaked* undrained task the chance to run against the closed sock.
    await asyncio.sleep(0.5)

    assert not ran_against_closed, (
        "announcement ran after socket close — untracked task raced shutdown"
    )
    assert not adv._announce_tasks


def test_txt_name_is_the_project_name_while_the_dns_label_is_sanitised():
    adv = _make_advertiser(instance_name="Lecture Hall 120 (East)")
    assert adv._instance_name == "Lecture-Hall-120-East"
    assert adv._build_txt_pairs()["name"] == "Lecture Hall 120 (East)"
    adv.update_name("Huddle 2B")
    assert adv._instance_name == "Huddle-2B"
    assert adv._build_txt_pairs()["name"] == "Huddle 2B"


# --- One query-triggered answer per adapter per second (RFC 6762 section 6) ---


class _CountingSock(_FakeSock):
    """Records which adapter each record set left through."""

    def __init__(self):
        super().__init__()
        self.adapter = None
        self.sent: list[str] = []

    def setsockopt(self, level, option, value):
        import socket as _socket

        if option == _socket.IP_MULTICAST_IF:
            self.adapter = _socket.inet_ntoa(value)

    def sendto(self, *a, **k):
        self.sent.append(self.adapter)
        return 0


def _stamp_record_sets(adv) -> list[float]:
    """When each record set starts out, on the event loop's clock (the one the
    advertiser holds answers by)."""
    stamps: list[float] = []
    send = adv._send_record_set

    async def stamped(ttl):
        stamps.append(asyncio.get_running_loop().time())
        await send(ttl)

    adv._send_record_set = stamped
    return stamps


# A timer may fire up to one tick of the loop's clock early (about 16 ms on
# Windows), so a held answer is measured against the interval less that.
_EARLY = 0.02


async def test_a_burst_of_queries_gets_one_answer_per_adapter_per_second(monkeypatch):
    import openavc.discovery.mdns_advertiser as advertiser

    monkeypatch.setattr(advertiser, "QUERY_ANSWER_INTERVAL", 0.2)
    adv = _make_advertiser()
    adv._running = True
    adv._hostname = "openavc-box"
    adv._joined_ips = ["192.168.1.5", "10.0.0.5"]
    adv._sock = _CountingSock()
    stamps = _stamp_record_sets(adv)
    packet = _query_packet(SERVICE_TYPE.rstrip("."), DNS_TYPE_PTR)

    async def burst():
        for _ in range(10):
            adv._handle_query(packet, ("192.168.1.9", 5353))
            await asyncio.sleep(0)
        # One answer at most waits for its second, whatever the burst's size.
        assert len(adv._announce_tasks) <= 2
        await asyncio.gather(*list(adv._announce_tasks))

    # The first query is answered at once on each adapter; the other nine
    # share one record set, held until the interval has passed.
    await burst()
    assert adv._sock.sent == ["192.168.1.5", "10.0.0.5"] * 2
    assert len(stamps) == 2
    assert stamps[1] - stamps[0] >= 0.2 - _EARLY

    # A burst inside the interval after that answer waits for it to pass.
    await burst()
    assert adv._sock.sent == ["192.168.1.5", "10.0.0.5"] * 3
    assert len(stamps) == 3
    assert stamps[2] - stamps[1] >= 0.2 - _EARLY

    await adv.stop()


async def test_an_answer_held_past_stop_is_never_sent(monkeypatch):
    import openavc.discovery.mdns_advertiser as advertiser

    monkeypatch.setattr(advertiser, "QUERY_ANSWER_INTERVAL", 0.2)
    adv = _make_advertiser()
    adv._running = True
    adv._hostname = "openavc-box"
    adv._joined_ips = ["192.168.1.5"]
    adv._sock = _CountingSock()
    await adv._send_announcement()
    packet = _query_packet(SERVICE_TYPE.rstrip("."), DNS_TYPE_PTR)
    adv._handle_query(packet, ("192.168.1.9", 5353))
    await asyncio.sleep(0)

    sock = adv._sock
    await adv.stop()
    await asyncio.sleep(0.3)
    # The announcement, then the two goodbyes; the held answer never went out.
    assert len(sock.sent) == 3


# --- A computer moved to another network -------------------------------------
#
# The group is joined on each adapter's address at start, and each record set
# goes out through those addresses with them in its A record. A laptop carried
# to another network has other addresses there: announcing through the old
# ones fails, so the panel app stopped finding the system until OpenAVC
# restarted. The advertiser looks at the addresses again and joins the new.


def _moved(monkeypatch, now_ips, opened):
    import openavc.discovery.mdns_advertiser as advertiser

    def open_socket(interface_ips):
        sock = _CountingSock()
        opened.append((interface_ips, sock))
        return sock, list(now_ips)

    monkeypatch.setattr(advertiser, "_create_advertiser_socket", open_socket)
    monkeypatch.setattr(advertiser, "get_interface_ips", lambda: list(now_ips))


def _started_on(adv, ips):
    adv._running = True
    adv._hostname = "openavc-box"
    adv._sock = _CountingSock()
    adv._joined_ips = list(ips)
    adv._seen_ips = list(ips)


async def test_a_moved_computer_announces_from_its_new_address(monkeypatch):
    opened: list = []
    _moved(monkeypatch, ["192.168.1.76"], opened)
    adv = _make_advertiser()
    _started_on(adv, ["192.168.4.108"])
    old = adv._sock

    await adv._follow_address_change()

    assert old.closed
    assert [interface_ips for interface_ips, _ in opened] == [None]
    assert adv._joined_ips == ["192.168.1.76"]
    assert opened[0][1].sent == ["192.168.1.76"], "the new address is announced at once"
    await adv.stop()


async def test_the_same_addresses_change_nothing(monkeypatch):
    opened: list = []
    _moved(monkeypatch, ["10.0.0.5", "192.168.1.5"], opened)
    adv = _make_advertiser()
    _started_on(adv, ["192.168.1.5", "10.0.0.5"])
    old = adv._sock

    await adv._follow_address_change()

    assert opened == [] and not old.closed
    await adv.stop()


async def test_a_chosen_adapter_is_left_to_its_own_settings(monkeypatch):
    """Accept connections from names one adapter: its addresses are the ones
    the server was started with, and no other network is told."""
    opened: list = []
    _moved(monkeypatch, ["192.168.1.76"], opened)
    adv = _make_advertiser(interface_ips=["192.168.4.108"])
    _started_on(adv, ["192.168.4.108"])

    await adv._follow_address_change()

    assert opened == []
    await adv.stop()


async def test_a_new_address_that_cannot_be_joined_keeps_the_old_socket_and_tries_again(monkeypatch):
    import openavc.discovery.mdns_advertiser as advertiser

    def no_network(_interface_ips):
        raise OSError("could not join on any interface")

    monkeypatch.setattr(advertiser, "_create_advertiser_socket", no_network)
    monkeypatch.setattr(advertiser, "get_interface_ips", lambda: ["192.168.1.76"])
    adv = _make_advertiser()
    _started_on(adv, ["192.168.4.108"])
    old = adv._sock

    await adv._follow_address_change()

    assert adv._sock is old and not old.closed
    assert adv._seen_ips == ["192.168.4.108"], "the next look tries again"
    await adv.stop()


async def test_the_responder_looks_at_the_addresses_more_often_than_it_announces():
    adv = _make_advertiser()
    calls: list[str] = []

    async def follow():
        calls.append("look")

    async def announce():
        calls.append("announce")

    adv._follow_address_change = follow
    adv._send_announcement = announce
    loop = asyncio.get_running_loop()
    adv._next_address_check = loop.time() - 1
    adv._next_announce = loop.time() + 30
    await adv._timed_work(loop)
    assert calls == ["look"]
    await adv._timed_work(loop)
    assert calls == ["look"], "the next look waits its interval"
    adv._next_announce = loop.time() - 1
    await adv._timed_work(loop)
    assert calls == ["look", "announce"]


# --- Asked for an IPv6 address, the advertiser says there is none ---
#
# A computer that looks a name up asks for both kinds of address, and one told
# nothing about the second waits out its timeout before it uses the first: a
# browser on a Mac opened http://<name>.local five seconds late, every time.


class _PacketSock(_FakeSock):
    def __init__(self):
        super().__init__()
        self.packets: list[bytes] = []

    def sendto(self, packet, *_a):
        self.packets.append(packet)
        return len(packet)


def _udp_table(tmp_path, monkeypatch, *inodes) -> None:
    """Linux's list of UDP sockets: these on the mDNS port, one on another."""
    rows = ["  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode"]
    for port, inode in [*(("14E9", inode) for inode in inodes), ("0035", 7)]:
        rows.append(f" 1: 00000000:{port} 00000000:0000 07 00000000:00000000 00:00000000 00000000 0 0 {inode} 2 0 0")
    table = tmp_path / "udp"
    table.write_text("\n".join(rows) + "\n", encoding="ascii")
    monkeypatch.setattr(mdns_advertiser, "_UDP_TABLES", (table, tmp_path / "udp6"))


def _ours() -> int:
    return os.fstat(_FakeSock().fileno()).st_ino


async def _record_set(adv) -> bytes:
    adv._sock = _PacketSock()
    adv._joined_ips = ["10.0.0.5"]
    await adv._send_announcement()
    (packet,) = adv._sock.packets
    return packet


def _named(name: str, made: bool = False) -> MDNSAdvertiser:
    adv = _make_advertiser()
    adv._hostname, adv._name_is_made, adv._sock = name, made, _FakeSock()
    return adv


NO_IPV6 = (
    encode_dns_name("openavc-box.local.") + struct.pack("!HHI", 47, 1, 120)
    + struct.pack("!H", len(encode_dns_name("openavc-box.local.")) + 3)
    + encode_dns_name("openavc-box.local.") + b"\x00\x01\x40"
)
IPV6_QUESTION = _query_packet("openavc-box.local.", DNS_TYPE_AAAA)


async def test_the_only_responder_on_a_computer_says_it_has_no_ipv6_address(tmp_path, monkeypatch):
    _udp_table(tmp_path, monkeypatch, _ours())
    assert (await _record_set(_named("openavc-box"))).endswith(NO_IPV6)
    assert await _announcements_for(_named("openavc-box"), IPV6_QUESTION)


async def test_a_name_made_from_the_id_is_nobody_elses_to_answer(tmp_path, monkeypatch):
    _udp_table(tmp_path, monkeypatch, _ours(), 4242)
    assert (await _record_set(_named("openavc-box", made=True))).endswith(NO_IPV6)
    assert await _announcements_for(_named("openavc-box", made=True), IPV6_QUESTION)


async def test_beside_another_responder_it_leaves_ipv6_to_that_one(tmp_path, monkeypatch):
    _udp_table(tmp_path, monkeypatch, _ours(), 4242)
    assert not await _announcements_for(_named("openavc-box"), IPV6_QUESTION)
    assert await _announcements_for(_named("openavc-box"), _query_packet("openavc-box.local.", DNS_TYPE_A))
    assert NO_IPV6 not in await _record_set(_named("openavc-box"))


async def test_where_the_system_answers_for_itself_it_leaves_ipv6_alone(tmp_path, monkeypatch):
    """Windows and macOS keep no such list, and always answer their own name."""
    monkeypatch.setattr(mdns_advertiser, "_UDP_TABLES", (tmp_path / "none", tmp_path / "none6"))
    assert not await _announcements_for(_named("openavc-box"), IPV6_QUESTION)
    assert NO_IPV6 not in await _record_set(_named("openavc-box"))
