"""What a Discovery scan may contact, whichever door starts it.

The Discovery tab (REST) and the cloud assistant both hand the engine what
they were asked for; the engine decides once which subnets the scan covers.
A subnet larger than the Max subnet size setting is refused when someone
asked for it, and skipped, with a warning naming it, when it is the
computer's own network. The phases after the sweep only ever see what the
scan covers, and they ask the scan's scope itself, never the subnets the scan
reports.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from openavc.api import discovery as discovery_api
from openavc.cloud.tools.system_tools import SystemToolsMixin
from openavc.discovery.engine import DiscoveryEngine
from openavc.discovery.port_phase import PortScanSettings
from openavc.discovery.scan_scope import (
    ScanRequest,
    ScanScope,
    ScopeRefused,
    scope_for,
    size_limit,
)
from openavc.main import app

TOO_LARGE = (
    "10.1.0.0/16 is larger than the limit (/20) and was not scanned. "
    "Enter a smaller range, or raise the limit in Discovery Settings."
)


class _Tools(SystemToolsMixin):
    def __init__(self):
        pass


@pytest.fixture
def engine(monkeypatch):
    engine = DiscoveryEngine()
    monkeypatch.setattr(engine, "_run_scan", AsyncMock())
    monkeypatch.setattr(engine, "_get_control_interface", lambda: "")
    monkeypatch.setattr(discovery_api, "_engine", engine)
    return engine


@pytest.fixture
def detected(monkeypatch):
    """The computer's own subnets, as the engine detects them."""
    subnets: list[str] = []
    monkeypatch.setattr(
        "openavc.discovery.engine.get_local_subnets", lambda interface_ip=None: list(subnets),
    )
    return subnets


# --- The computer's own network, larger than the limit -------------------


async def test_a_detected_subnet_over_the_limit_is_skipped_and_named(engine, detected):
    detected[:] = ["10.1.0.0/16", "192.0.2.0/24"]
    await engine.start_scan()

    assert engine.scan_status.subnets == ["192.0.2.0/24"]
    assert engine.scan_status.warnings == [TOO_LARGE]
    assert engine.get_status()["warnings"] == [TOO_LARGE]


async def test_no_later_phase_reaches_a_skipped_subnet(engine, detected):
    # The ARP second look, the follow-up port scan and the UDP probes ask
    # whether an address is inside the scan's subnets; a skipped one is not.
    detected[:] = ["10.1.0.0/16"]
    await engine.start_scan()

    assert not engine._scope.covers("10.1.2.3")
    assert engine._scope.udp_probe_targets() == []
    assert engine._scope.network_edges() == set()


async def test_a_scan_with_every_detected_subnet_over_the_limit_still_listens(engine, detected):
    # Devices that announce themselves are still listed; the scan says why
    # nothing was swept instead of refusing to run.
    detected[:] = ["10.1.0.0/16"]
    scan_id = await engine.start_scan()

    assert scan_id
    assert engine.scan_status.status == "running"
    assert engine.scan_status.subnets == []
    assert engine.scan_status.warnings == [TOO_LARGE]


async def test_the_limit_is_the_discovery_setting(engine, detected):
    engine.config["max_subnet_size"] = 16
    detected[:] = ["10.1.0.0/16"]
    await engine.start_scan()

    assert engine.scan_status.subnets == ["10.1.0.0/16"]
    assert engine.scan_status.warnings == []


# --- The Discovery tab --------------------------------------------------


@pytest.fixture
def rest(engine):
    return TestClient(app)


def test_the_discovery_tab_is_refused_a_subnet_over_the_limit(rest, engine):
    resp = rest.post("/api/discovery/scan", json={"extra_subnets": ["10.1.0.0/16"]})

    assert resp.status_code == 400
    assert resp.json()["detail"] == TOO_LARGE
    assert engine.scan_status.status == "idle"


def test_a_refused_scan_changes_no_discovery_setting(rest, engine):
    before = dict(engine.config)
    resp = rest.post("/api/discovery/scan", json={
        "subnets": ["10.1.0.0/16"],
        "snmp_enabled": False,
        "snmp_community": "campus-ro",
        "gentle_mode": True,
        "scan_depth": "thorough",
        "max_subnet_size": 22,
    })

    assert resp.status_code == 400
    assert engine.config == before


def test_a_scan_refused_while_one_runs_changes_no_discovery_setting(rest, engine, monkeypatch):
    monkeypatch.setattr(engine, "_refuse_to_start", _already_running)
    before = dict(engine.config)
    resp = rest.post("/api/discovery/scan", json={
        "subnets": ["192.0.2.0/24"], "scan_depth": "thorough", "gentle_mode": True,
    })

    assert resp.status_code == 409
    assert engine.config == before


def _already_running():
    raise RuntimeError("Scan already running")


def test_the_discovery_tab_may_raise_the_limit_for_its_scan(rest, engine):
    resp = rest.post("/api/discovery/scan", json={
        "subnets": ["10.1.0.0/16"], "max_subnet_size": 16,
    })

    assert resp.status_code == 200
    assert resp.json()["subnets"] == ["10.1.0.0/16"]
    assert engine.config["max_subnet_size"] == 16


# --- The assistant -------------------------------------------------------


async def test_the_assistant_is_held_to_the_same_limit(engine):
    result = await _Tools()._start_discovery_scan({"subnets": ["10.1.0.0/16"]})

    assert result == {"error": TOO_LARGE}
    assert engine.scan_status.status == "idle"


async def test_the_assistant_is_told_when_its_scan_skipped_a_subnet(engine, detected):
    detected[:] = ["10.1.0.0/16", "192.0.2.0/24"]
    result = await _Tools()._start_discovery_scan({})

    assert result["subnets"] == ["192.0.2.0/24"]
    assert result["warnings"] == [TOO_LARGE]


async def test_the_assistant_cannot_scan_more_than_ten_subnets(engine):
    result = await _Tools()._start_discovery_scan(
        {"subnets": [f"192.0.2.{i * 4}/30" for i in range(11)]},
    )

    assert "error" in result
    assert engine.scan_status.status == "idle"


async def test_the_assistant_is_refused_a_range_that_is_not_one(engine):
    result = await _Tools()._start_discovery_scan({"subnets": ["192.0.2.0/24", "lobby"]})

    assert result == {"error": "Invalid CIDR: lobby"}
    assert engine.scan_status.status == "idle"


async def test_the_assistant_is_refused_subnets_that_are_not_a_list(engine):
    # A bare string would otherwise be read one character at a time.
    result = await _Tools()._start_discovery_scan({"subnets": "192.0.2.0/24"})

    assert result == {
        "error": 'subnets must be a list of CIDR strings (e.g. ["192.168.1.0/24"])',
    }
    assert engine.scan_status.status == "idle"


# --- The scope itself ------------------------------------------------------


def _never_detects():
    raise AssertionError("a scan asked for its subnets detects none")


def test_ten_subnets_are_allowed_counting_the_extra_ones():
    request = ScanRequest(
        subnets=[f"192.0.2.{i * 4}/30" for i in range(9)], extra_subnets=["198.51.100.0/24"],
    )
    assert len(scope_for(request, 20, _never_detects).subnets) == 10

    too_many = ScanRequest(
        subnets=[f"192.0.2.{i * 4}/30" for i in range(10)], extra_subnets=["198.51.100.0/24"],
    )
    with pytest.raises(ScopeRefused, match="max 10"):
        scope_for(too_many, 20, _never_detects)


def test_a_range_that_is_not_ipv4_is_refused():
    with pytest.raises(ScopeRefused, match="Invalid CIDR: fe80::/64"):
        scope_for(ScanRequest(subnets=["fe80::/64"]), 20, _never_detects)


def test_an_extra_subnet_over_the_limit_is_refused_though_the_rest_are_detected():
    with pytest.raises(ScopeRefused) as refused:
        scope_for(ScanRequest(extra_subnets=["10.1.0.0/16"]), 20, lambda: ["192.0.2.0/24"])
    assert str(refused.value) == TOO_LARGE


def test_an_extra_subnet_already_detected_is_scanned_once():
    scope = scope_for(
        ScanRequest(extra_subnets=["192.0.2.0/24", "198.51.100.0/24"]),
        20, lambda: ["192.0.2.0/24", "10.1.0.0/16"],
    )
    assert scope.subnets == ("192.0.2.0/24", "198.51.100.0/24")
    assert scope.skipped == ("10.1.0.0/16",)
    assert scope.warnings == [TOO_LARGE]


@pytest.mark.parametrize("asked, held", [(4, 8), (8, 8), (20, 20), (24, 24), (30, 24)])
def test_max_subnet_size_is_held_to_slash_8_through_slash_24(asked, held):
    assert size_limit(asked) == held
    engine = DiscoveryEngine()
    engine.apply_settings({"max_subnet_size": asked})
    assert engine.config["max_subnet_size"] == held


def test_a_setting_sent_without_a_community_keeps_the_stored_one():
    engine = DiscoveryEngine()
    engine.config["snmp_community"] = "campus-ro"
    engine.apply_settings({"snmp_community": None, "scan_depth": "quick", "not_a_setting": 1})
    assert engine.config["snmp_community"] == "campus-ro"
    assert engine.config["scan_depth"] == "quick"
    assert "not_a_setting" not in engine.config


def test_an_extra_subnet_sent_twice_is_scanned_once():
    scope = scope_for(
        ScanRequest(subnets=["192.0.2.0/24"], extra_subnets=["198.51.100.0/24", "198.51.100.0/24"]),
        20, _never_detects,
    )
    assert scope.subnets == ("192.0.2.0/24", "198.51.100.0/24")


# --- Every phase asks the scope -------------------------------------------
# The subnets a scan reports are the scope's, for the person reading them; a
# phase asks the scope itself. Here the report lists one subnet more than the
# scope covers, and each phase follows the scope.

SCOPED = "10.20.0.0/24"
REPORTED_ONLY = "10.30.0.0/24"


def _engine_reporting_more_than_its_scope() -> DiscoveryEngine:
    engine = DiscoveryEngine()
    engine._scope = ScanScope((SCOPED,))
    engine.scan_status.subnets = [SCOPED, REPORTED_ONLY]
    return engine


def test_the_arp_second_look_asks_the_scope():
    engine = _engine_reporting_more_than_its_scope()
    table = {"10.20.0.9": "02:ac:3e:00:00:09", "10.30.0.9": "02:ac:3e:00:00:0a"}

    assert engine._arp_only_addresses(table) == ["10.20.0.9"]


async def test_the_follow_up_port_scan_asks_the_scope(monkeypatch):
    # A device heard announcing itself is port-scanned only inside the scope.
    engine = _engine_reporting_more_than_its_scope()
    for ip in ("10.20.0.7", "10.30.0.7"):
        engine._get_or_create(ip).alive = True
    scanned: list[str] = []

    async def port_scan_hosts(hosts, settings, **kwargs):
        scanned.extend(hosts)

    monkeypatch.setattr(engine, "_port_scan_hosts", port_scan_hosts)
    await engine._port_scan_passive_only([], PortScanSettings(ports=[80], concurrency=1, gentle=False))

    assert scanned == ["10.20.0.7"]


def test_a_phase_run_with_no_scan_started_fails_rather_than_guess():
    engine = DiscoveryEngine()

    with pytest.raises(AttributeError):
        engine._arp_only_addresses({"10.20.0.9": "02:ac:3e:00:00:09"})


def test_the_scope_says_where_a_udp_probe_goes_and_which_addresses_are_not_hosts():
    scope = ScanScope(("10.77.0.0/24", "10.77.1.8/31", "10.77.2.5/32"))

    assert scope.udp_probe_targets() == ["10.77.0.255", "10.77.1.8", "10.77.1.9", "10.77.2.5"]
    assert scope.network_edges() == {"10.77.0.0", "10.77.0.255"}
