"""The ports a scan hears its answers on (``openavc/discovery/answer_ports.py``).

A host firewall cannot pair an answer with a question sent to a broadcast or
multicast address, so the scan's questions leave from ports the firewall
helper opens ahead, the listeners keep their fixed ports, and a driver's own
answer port is written for the helper. A scan on a firewall that has not
opened one of them yet says so.
"""

from __future__ import annotations

import json
import socket
from contextlib import ExitStack
from dataclasses import dataclass

import pytest

from openavc.discovery import answer_ports
from openavc.discovery.amx_ddp_scanner import DDP_PORT
from openavc.discovery.engine import DiscoveryEngine
from openavc.discovery.mdns_scanner import MDNS_PORT
from openavc.discovery.ssdp_scanner import SSDP_PORT

LOOPBACK = "127.0.0.1"


@dataclass
class _Probe:
    reply_port: int | None


@dataclass
class _Hint:
    driver_id: str
    driver_name: str
    udp_probe: _Probe | None


def _free_run(length: int) -> range:
    """``length`` loopback UDP ports in a row nobody holds right now."""
    for _ in range(50):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind((LOOPBACK, 0))
            first = probe.getsockname()[1]
        if first + length >= 65536:
            continue
        held = []
        try:
            for port in range(first, first + length):
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                held.append(sock)
                sock.bind((LOOPBACK, port))
        except OSError:
            continue
        finally:
            for sock in held:
                sock.close()
        return range(first, first + length)
    pytest.skip("no run of free UDP ports on loopback")


@pytest.fixture
def ports(monkeypatch) -> range:
    run = _free_run(2)
    monkeypatch.setattr(answer_ports, "ANSWER_PORTS", run)
    return run


class TestBind:
    def test_each_question_takes_the_next_free_port(self, ports):
        with ExitStack() as stack:
            socks = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in range(2)]
            bound = [answer_ports.bind(sock, LOOPBACK) for sock in socks]
        assert bound == list(ports)

    def test_a_question_past_the_last_port_leaves_from_another(self, ports):
        with ExitStack() as stack:
            socks = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in range(3)]
            bound = [answer_ports.bind(sock, LOOPBACK) for sock in socks]
        assert bound[:2] == list(ports)
        assert bound[2] not in ports and bound[2] > 0

    def test_a_port_another_program_holds_is_passed_over(self, ports):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ours:
            other.bind((LOOPBACK, ports[0]))
            assert answer_ports.bind(ours, LOOPBACK) == ports[1]


class TestTheQuestionsLeaveFromTheAnswerPorts:
    def test_a_drivers_broadcast_check(self, ports):
        from openavc.discovery.probe_runner import _make_udp_socket

        sock = _make_udp_socket(LOOPBACK, broadcast=True)
        try:
            assert sock is not None and sock.getsockname()[1] in ports
        finally:
            sock.close()

    def test_the_ssdp_search(self, ports):
        from openavc.discovery.ssdp_scanner import _create_search_socket

        with _create_search_socket() as sock:
            assert sock.getsockname()[1] in ports

    def test_the_ws_discovery_probe(self, ports):
        from openavc.discovery.ws_discovery_scanner import _create_probe_socket

        with _create_probe_socket(LOOPBACK) as sock:
            assert sock.getsockname()[1] in ports


def test_the_listener_ports_are_the_listeners_own():
    assert answer_ports.LISTENER_PORTS == tuple(sorted((SSDP_PORT, MDNS_PORT, DDP_PORT)))


class TestRecord:
    HINTS = [
        _Hint("acme_pdu", "Acme PDU", _Probe(62386)),
        _Hint("acme_pdu_pro", "Acme PDU Pro", _Probe(62386)),
        _Hint("acme_widget", "Acme Widget", _Probe(None)),
        _Hint("acme_camera", "Acme Camera", None),
    ]

    def test_a_drivers_answer_port_is_written_for_the_helper(self, tmp_path):
        answer_ports.record(tmp_path, self.HINTS)
        written = json.loads((tmp_path / answer_ports.PORTS_FILENAME).read_text())
        assert written["ports"] == [{
            "port": 62386, "protocol": "udp",
            "reason": "Discovery answers for Acme PDU, Acme PDU Pro",
        }]

    def test_an_unchanged_set_is_not_written_again(self, tmp_path):
        answer_ports.record(tmp_path, self.HINTS)
        path = tmp_path / answer_ports.PORTS_FILENAME
        path.write_text(path.read_text().replace("Written by OpenAVC", "Kept"))
        answer_ports.record(tmp_path, self.HINTS)
        assert "Kept" in path.read_text()

    def test_no_driver_with_one_writes_an_empty_list(self, tmp_path):
        answer_ports.record(tmp_path, [])
        assert json.loads((tmp_path / answer_ports.PORTS_FILENAME).read_text())["ports"] == []


def _firewall(tmp_path, backend: str, opened: list[str]) -> None:
    """What the helper leaves: the firewall it found and the ports it opened."""
    (tmp_path / answer_ports.FIREWALL_BACKEND).write_text(backend + "\n")
    (tmp_path / answer_ports.FIREWALL_RECORD).write_text(" ".join(opened) + "\n")


class TestClosed:
    HINTS = TestRecord.HINTS

    def test_no_firewall_record_means_nothing_to_say(self, tmp_path):
        assert answer_ports.closed(tmp_path, self.HINTS) == []

    def test_a_firewall_turned_off_since_says_nothing(self, tmp_path):
        """Its record of the ports it opened stays, for when it is on again."""
        _firewall(tmp_path, "none", ["8080/tcp"])
        assert answer_ports.closed(tmp_path, self.HINTS) == []

    def test_a_helper_from_before_this_check_says_nothing(self, tmp_path):
        (tmp_path / answer_ports.FIREWALL_RECORD).write_text("8080/tcp")
        assert answer_ports.closed(tmp_path, self.HINTS) == []

    def test_a_record_with_every_port_says_nothing(self, tmp_path):
        _firewall(tmp_path, "ufw", ["8080/tcp", *answer_ports.fixed_tokens(), "62386/udp"])
        assert answer_ports.closed(tmp_path, self.HINTS) == []

    def test_a_port_the_last_start_did_not_open_is_named(self, tmp_path):
        _firewall(tmp_path, "firewalld", ["8080/tcp", *answer_ports.fixed_tokens()])
        assert answer_ports.closed(tmp_path, self.HINTS) == ["62386/udp"]

    def test_the_warning_names_the_ports_and_what_to_do(self):
        assert answer_ports.closed_warning(["62386/udp"]) == (
            "This computer's firewall is not yet open on UDP port 62386, so devices "
            "that answer there may be missing. Restart OpenAVC to open it."
        )
        assert answer_ports.closed_warning(["9131/udp", "28400-28463/udp", "62386/udp"]) == (
            "This computer's firewall is not yet open on UDP ports 9131, 28400-28463 and "
            "62386, so devices that answer there may be missing. Restart OpenAVC to open them."
        )


class TestTheScanSaysWhenAPortIsShut:
    def _engine(self, hints) -> DiscoveryEngine:
        engine = DiscoveryEngine()
        engine.discovery_hints = list(hints)
        return engine

    def test_a_scan_on_a_firewall_not_yet_open_warns(self, tmp_path, monkeypatch):
        monkeypatch.setenv("OPENAVC_DATA_DIR", str(tmp_path))
        _firewall(tmp_path, "ufw", ["8080/tcp"])
        engine = self._engine(TestRecord.HINTS)
        engine._note_answer_ports()
        [warning] = engine.scan_status.warnings
        assert "UDP ports 1900, 5353, 9131, 28400-28463 and 62386" in warning
        assert (tmp_path / answer_ports.PORTS_FILENAME).exists()

    def test_a_scan_with_no_firewall_record_is_quiet(self, tmp_path, monkeypatch):
        monkeypatch.setenv("OPENAVC_DATA_DIR", str(tmp_path))
        engine = self._engine(TestRecord.HINTS)
        engine._note_answer_ports()
        assert engine.scan_status.warnings == []
