"""The engine runs each scan phase under its own workload-derived budget.

Companion to test_discovery_scan_budget.py, which covers the projections and
narrowing ladders in isolation. These cover the wiring: that the plans reach
the scanners, that a phase which overruns takes only itself down, and that a
scan covering less than was asked for says so.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openavc.discovery.scan_scope import ScanRequest
from openavc.discovery import scan_budget as budgeting
from openavc.discovery.engine import DiscoveryEngine
from openavc.discovery.probe_runner import ProbeObservation
from openavc.discovery.scan_budget import ScanBudget, resolve_policy
from openavc.discovery.tier_matcher import SignalTier, evidence_active_probe
from openavc.discovery.scan_scope import ScanScope


def _mock_passive_scanners():
    """Passive listener + SNMP classes that resolve instantly."""
    mdns_cls = MagicMock()
    mdns = MagicMock()
    mdns.start = AsyncMock(return_value={})
    mdns.results = {}
    mdns._running = True
    mdns.env_error = None
    mdns_cls.return_value = mdns

    ssdp_cls = MagicMock()
    ssdp = MagicMock()
    ssdp.scan = AsyncMock(return_value={})
    ssdp.results = {}
    ssdp._running = True
    ssdp.env_error = None
    ssdp_cls.return_value = ssdp

    amx_cls = MagicMock()
    amx = MagicMock()
    amx.start = AsyncMock(return_value={})
    amx.stop = AsyncMock()
    amx.results = {}
    amx.env_error = None
    amx_cls.return_value = amx

    snmp_cls = MagicMock()
    snmp = MagicMock()
    snmp.scan_devices = AsyncMock(return_value={})
    snmp.results = {}
    snmp_cls.return_value = snmp

    return mdns_cls, ssdp_cls, amx_cls, snmp_cls


class _Pipeline:
    """Runs `_scan_pipeline_inner` with every network call stubbed out."""

    def __init__(self, engine: DiscoveryEngine) -> None:
        self.engine = engine
        self.ping_calls: list[dict] = []
        self.port_scan_hosts: list[str] = []
        self.inflight = 0
        self.max_inflight = 0
        self.probe_calls: list[dict] = []
        self.ping_delay = 0.0
        self.port_delay = 0.0
        self.alive: list[str] = []

    async def _fake_ping(self, subnets, **kwargs):
        self.ping_calls.append(kwargs)
        # Report hosts as they respond, like the real sweep — that is what
        # makes them recoverable when the phase is cut short.
        for ip in self.alive:
            await kwargs["on_found"](ip)
        if self.ping_delay:
            await asyncio.sleep(self.ping_delay)
        return list(self.alive)

    async def _fake_scan_host_ports(self, ip, ports, timeout=1.0, source_ip="", guard=None):
        self.port_scan_hosts.append(ip)
        self.inflight += 1
        self.max_inflight = max(self.max_inflight, self.inflight)
        try:
            await asyncio.sleep(self.port_delay or 0.01)
        finally:
            self.inflight -= 1
        return []

    async def _fake_probes(self, scope, control_ip, tcp_seconds=None):
        self.probe_calls.append({"scope": scope, "tcp_seconds": tcp_seconds})

    async def run(self, subnets=("10.77.0.0/24",)):
        mdns_cls, ssdp_cls, amx_cls, snmp_cls = _mock_passive_scanners()
        engine = self.engine
        with patch("openavc.discovery.sweep_phase.ping_sweep", side_effect=self._fake_ping), \
             patch("openavc.discovery.port_phase.scan_host_ports",
                   side_effect=self._fake_scan_host_ports), \
             patch("openavc.discovery.port_phase.grab_banners",
                   new_callable=AsyncMock, return_value={}), \
             patch("openavc.discovery.arp_phase.harvest_arp_table",
                   new_callable=AsyncMock, return_value={}), \
             patch("openavc.discovery.arp_phase.netbios_sweep",
                   new_callable=AsyncMock, return_value={}), \
             patch("openavc.discovery.arp_phase._resolve_hostnames",
                   new_callable=AsyncMock, return_value={}), \
             patch.object(engine, "_run_custom_probes", side_effect=self._fake_probes), \
             patch.object(engine.community_index, "get_drivers",
                          new_callable=AsyncMock, return_value=[]), \
             patch("openavc.discovery.passive_phase.MDNSScanner", mdns_cls), \
             patch("openavc.discovery.passive_phase.SSDPScanner", ssdp_cls), \
             patch("openavc.discovery.passive_phase.AMXDDPScanner", amx_cls), \
             patch("openavc.discovery.passive_phase.SNMPScanner", snmp_cls):
            engine._scope = ScanScope(tuple(subnets))
            await engine._scan_pipeline_inner()


def _answer_every_check(host, port, specs, on_observation):
    """What ``observe_port_probes`` reports when every check on the port matched."""
    out = []
    for i, spec in enumerate(specs):
        obs = ProbeObservation(
            probe_id=spec.probe_id, kind="tcp", port=port, target=host, matched=True,
            evidence=evidence_active_probe(spec.probe_id, response={"banner": "Acme"}, port=port),
        )
        if on_observation is not None:
            on_observation(i, obs)
        out.append(obs)
    return out


def _engine(total_seconds: float = 300.0, depth: str = "standard") -> DiscoveryEngine:
    engine = DiscoveryEngine()
    engine.config["scan_depth"] = depth
    engine._budget = ScanBudget(resolve_policy(depth), total_seconds)
    engine._narrowed = False
    return engine


class TestBudgetRidesTheStatus:
    async def test_phase_budgets_are_reported(self):
        engine = _engine()
        pipeline = _Pipeline(engine)
        pipeline.alive = ["10.77.0.5"]
        await pipeline.run()

        budgets = engine.scan_status.phase_budgets
        # Every phase that ran has a recorded deadline, so a support case can
        # see where the time was allowed to go, not just where it went.
        for key in (budgeting.PHASE_PING, budgeting.PHASE_ARP,
                    budgeting.PHASE_PORT, budgeting.PHASE_PASSIVE,
                    budgeting.PHASE_PROBE):
            assert budgets.get(key, 0) > 0, key
        assert sum(budgets.values()) <= engine._budget.total_seconds

    async def test_status_dict_carries_budget_fields(self):
        engine = _engine()
        engine.scan_status.budget_seconds = 300.0
        status = engine.get_status()
        assert status["budget_seconds"] == 300.0
        assert status["phase_budgets"] == {}


class TestDepthSetsTheCeiling:
    async def test_no_explicit_timeout_takes_the_depth_policy(self):
        engine = DiscoveryEngine()
        engine.config["scan_depth"] = "thorough"
        with patch.object(engine, "_run_scan", new_callable=AsyncMock):
            await engine.start_scan(ScanRequest(subnets=["10.77.0.0/30"]))
        assert engine.scan_status.budget_seconds == resolve_policy("thorough").total_seconds

    async def test_explicit_timeout_still_caps_the_scan(self):
        engine = DiscoveryEngine()
        with patch.object(engine, "_run_scan", new_callable=AsyncMock):
            await engine.start_scan(ScanRequest(subnets=["10.77.0.0/30"], timeout=45.0))
        assert engine.scan_status.budget_seconds == 45.0
        # ... and the phases divide it rather than the early ones spending it
        # all: every share is measured against the override.
        assert engine._budget.total_seconds == 45.0

    async def test_gentle_mode_reaches_the_budget_policy(self):
        engine = DiscoveryEngine()
        engine.config["gentle_mode"] = True
        with patch.object(engine, "_run_scan", new_callable=AsyncMock):
            await engine.start_scan(ScanRequest(subnets=["10.77.0.0/30"]))
        assert (
            engine._budget.policy.ping_concurrency
            == budgeting.GENTLE_PING_CONCURRENCY
        )


class TestPlansReachTheScanners:
    async def test_a_sweep_that_fits_is_not_capped(self):
        engine = _engine()
        pipeline = _Pipeline(engine)
        await pipeline.run(subnets=["10.77.0.0/24"])
        assert pipeline.ping_calls[0]["max_hosts"] is None

    async def test_an_oversized_sweep_is_capped_and_the_scan_says_so(self):
        # A /16 with a deliberately small ceiling: the sweep cannot cover it,
        # so it covers what it can and names what it skipped.
        engine = _engine(total_seconds=30.0)
        engine.config["gentle_mode"] = True
        engine._budget = ScanBudget(resolve_policy("standard", gentle=True), 30.0)
        pipeline = _Pipeline(engine)
        await pipeline.run(subnets=["10.60.0.0/16"])

        assert pipeline.ping_calls[0]["max_hosts"] is not None
        assert engine._narrowed is True
        assert any("skipped" in w for w in engine.scan_status.warnings)

    async def test_port_scan_overlaps_hosts_instead_of_running_them_serially(self):
        engine = _engine()
        pipeline = _Pipeline(engine)
        pipeline.alive = [f"10.77.0.{i}" for i in range(1, 21)]
        pipeline.port_delay = 0.05
        await pipeline.run()

        # The budget formula's effective_concurrency term was silently 1
        # before: hosts were scanned strictly one after another, so there was
        # no parallelism to trade for time.
        assert pipeline.max_inflight > 1
        assert pipeline.max_inflight <= engine._budget.policy.port_host_concurrency

    async def test_probe_phase_is_planned_with_a_stage_deadline(self):
        engine = _engine()
        pipeline = _Pipeline(engine)
        pipeline.alive = ["10.77.0.5"]
        await pipeline.run()
        assert len(pipeline.probe_calls) == 1
        # No hints loaded, so there is no TCP stage to hold to a deadline.
        assert pipeline.probe_calls[0]["tcp_seconds"] is None


class TestOverrunIsContained:
    async def test_a_phase_that_overruns_does_not_stop_the_later_phases(self):
        """The whole point of budgeting per phase.

        Under the old flat stopwatch, a sweep that ran long consumed the
        entire scan and the probe phase never executed. Now the sweep is cut
        at its own deadline and everything downstream still runs.
        """
        engine = _engine(total_seconds=12.0)
        pipeline = _Pipeline(engine)
        pipeline.ping_delay = 30.0  # far past the sweep's share of 12s
        await pipeline.run()

        assert pipeline.probe_calls, "the probe phase must still run"
        assert engine._narrowed is True
        assert any("host sweep" in w.lower() for w in engine.scan_status.warnings)

    async def test_hosts_found_before_the_cut_are_kept(self):
        engine = _engine(total_seconds=12.0)
        pipeline = _Pipeline(engine)
        pipeline.alive = ["10.77.0.5", "10.77.0.6"]
        pipeline.ping_delay = 30.0
        await pipeline.run()

        # on_found already recorded them, so the identification phases run on
        # what the sweep reached rather than the phase being lost whole.
        assert set(pipeline.port_scan_hosts) == {"10.77.0.5", "10.77.0.6"}


class TestTheProbeWaitsAreCounted:
    """The probe phase is planned from the waits of the probes that will run,
    not only from how many there are: the longest UDP listen window, and the
    longest one port's TCP checks can take, one after another (the greeting
    read, then each check's connect and reply, then its ``then:`` step)."""

    def _engine(self) -> DiscoveryEngine:
        engine = _engine()
        engine.load_driver_hints_from_registry([
            {"id": "acme_ctl", "name": "Acme Controller", "manufacturer": "Acme",
             "category": "audio", "transport": "tcp",
             "discovery": {"tcp_probe": {
                 "port": 4321, "send_ascii": "id\r\n", "expect": "Acme",
                 "timeout_ms": 500,
                 "then": {"send_ascii": "model\r\n", "expect": "Widget",
                          "timeout_ms": 2000},
             }}},
            # Declares a longer probe, on a port no host has open.
            {"id": "acme_slow", "name": "Acme Slow", "manufacturer": "Acme",
             "category": "audio", "transport": "tcp",
             "discovery": {"tcp_probe": {
                 "port": 4999, "send_ascii": "id\r\n", "expect": "Acme",
                 "timeout_ms": 9000,
             }}},
            {"id": "acme_beacon", "name": "Acme Beacon", "manufacturer": "Acme",
             "category": "audio", "transport": "udp",
             "discovery": {"udp_probe": {
                 "port": 4400, "send_ascii": "who\r\n", "expect": "Acme",
                 "timeout_ms": 1500,
             }}},
            {"id": "acme_panel", "name": "Acme Panel", "manufacturer": "Acme",
             "category": "audio", "transport": "udp",
             "discovery": {"udp_probe": {
                 "port": 4401, "send_ascii": "who\r\n", "expect": "Acme",
             }}},
        ])
        for ip in ("10.77.0.5", "10.77.0.6"):
            device = engine._get_or_create(ip)
            device.alive = True
            device.open_ports = [4321]
        return engine

    def test_the_waits_come_from_the_probes_that_will_run(self):
        engine = self._engine()
        tcp_jobs, udp_sends, companions, udp_listen, tcp_stage = (
            engine._count_probe_jobs(ScanScope(("10.77.0.0/24",)))
        )
        assert (tcp_jobs, udp_sends, companions) == (2, 2, 0)
        # The UDP probe with no timeout_ms takes the 2s default.
        assert udp_listen == 2.0
        # The port's connect allowance (2 s) and greeting read (1.5 s), then
        # the probe: 500 ms for the reply, 2000 ms for the then: step.
        # acme_slow's 9s is not counted: no host has its port open. The
        # second host's port starts 20 ms after the first.
        assert tcp_stage == pytest.approx(6.02)

    def test_checks_on_one_port_add_up_and_hosts_do_not(self):
        engine = self._engine()
        one_port = engine._count_probe_jobs(ScanScope(("10.77.0.0/24",)))[4]
        # A second driver probing the same port: its check runs after the
        # first on each host, so the slowest port takes both.
        engine.load_driver_hints_from_registry([
            {"id": "acme_ctl", "name": "Acme Controller", "manufacturer": "Acme",
             "category": "audio", "transport": "tcp",
             "discovery": {"tcp_probe": {
                 "port": 4321, "send_ascii": "id\r\n", "expect": "Acme",
                 "timeout_ms": 500,
                 "then": {"send_ascii": "model\r\n", "expect": "Widget",
                          "timeout_ms": 2000},
             }}},
            {"id": "acme_dsp", "name": "Acme DSP", "manufacturer": "Acme",
             "category": "audio", "transport": "tcp",
             "discovery": {"tcp_probe": {
                 "port": 4321, "send_ascii": "ver\r\n", "expect": "DSP",
                 "timeout_ms": 1000,
             }}},
        ])
        tcp_jobs, _, _, _, tcp_stage = engine._count_probe_jobs(ScanScope(("10.77.0.0/24",)))
        assert tcp_jobs == 4
        # Two hosts run side by side; on each, acme_dsp's 1 s follows the rest.
        assert tcp_stage == pytest.approx(one_port + 1.0)

    def test_no_probes_to_run_means_no_waits(self):
        engine = _engine()
        assert engine._count_probe_jobs(ScanScope(("10.77.0.0/24",))) == (0, 0, 0, 0.0, 0.0)


class TestProbesThatMatchedSurviveACut:
    """A probe phase that runs out of time keeps every probe that already
    matched. The merge used to run only once every probe had returned, so one
    probe still waiting at the deadline threw away all the others, and a busy
    subnet came back with nothing identified by a probe."""

    _ACME = {
        "id": "acme_ctl", "name": "Acme Controller", "manufacturer": "Acme",
        "category": "audio", "transport": "tcp",
        "discovery": {"tcp_probe": {
            "port": 4321, "send_ascii": "id\r\n", "expect": "Acme", "timeout_ms": 500,
        }},
    }

    def _engine(self) -> DiscoveryEngine:
        engine = _engine()
        engine.load_driver_hints_from_registry([dict(self._ACME)])
        for ip in ("10.77.0.5", "10.77.0.6"):
            device = engine._get_or_create(ip)
            device.alive = True
            device.open_ports = [4321]
        return engine

    async def _scan_with_a_probe_that_never_answers(self, engine: DiscoveryEngine) -> None:
        async def fake_port_probes(host, port, specs, *, on_observation=None, **kwargs):
            if host == "10.77.0.6":
                await asyncio.sleep(30)  # still waiting when the phase ends
            return _answer_every_check(host, port, specs, on_observation)

        async def fake_pipeline():
            await engine._run_budgeted(
                budgeting.PHASE_PROBE, 0.2,
                engine._run_custom_probes(ScanScope(("10.77.0.0/24",)), ""),
                "Driver probes ran out of their share of the scan time.",
            )

        engine.scan_status.started_at = 0.0
        with patch("openavc.discovery.probe_phase.observe_port_probes", fake_port_probes), \
             patch.object(engine, "_scan_pipeline", side_effect=fake_pipeline):
            await engine._run_scan(timeout=60.0)

    async def test_the_probe_that_matched_still_identifies_its_device(self):
        engine = self._engine()
        await self._scan_with_a_probe_that_never_answers(engine)

        match = engine.results["10.77.0.5"].identification
        assert match is not None
        assert (match.state, match.driver_id) == ("identified", "acme_ctl")
        # The one cut short has only what it had before the probes ran.
        assert engine.results["10.77.0.6"].identification.state != "identified"
        assert engine.scan_status.status == "partial"

    async def test_its_evidence_is_merged_once(self):
        engine = self._engine()
        await self._scan_with_a_probe_that_never_answers(engine)

        probes = [
            ev for ev in engine.results["10.77.0.5"].evidence_log
            if ev.tier == SignalTier.ACTIVE_PROBE
        ]
        assert len(probes) == 1
        assert await engine.merge_probe_results() == 0

    async def test_a_phase_that_finishes_merges_before_returning(self):
        engine = self._engine()

        async def fake_port_probes(host, port, specs, *, on_observation=None, **kwargs):
            return _answer_every_check(host, port, specs, on_observation)

        with patch("openavc.discovery.probe_phase.observe_port_probes", fake_port_probes):
            await engine._run_custom_probes(ScanScope(("10.77.0.0/24",)), "")

        # Nothing left for the recovery pass: the normal path merged it all.
        for ip in ("10.77.0.5", "10.77.0.6"):
            assert any(ev.tier == SignalTier.ACTIVE_PROBE for ev in engine.results[ip].evidence_log)
        assert await engine.merge_probe_results() == 0


class TestNarrowedScansAreNotComplete:
    async def test_a_narrowed_scan_reports_partial(self):
        engine = _engine(total_seconds=12.0)
        pipeline = _Pipeline(engine)
        pipeline.ping_delay = 30.0

        async def fake_pipeline():
            await pipeline.run()

        engine.scan_status.started_at = 0.0
        engine._budget = ScanBudget(resolve_policy("standard"), 12.0)
        with patch.object(engine, "_scan_pipeline", side_effect=fake_pipeline):
            await engine._run_scan(timeout=60.0)

        # Results that cover less of the network than was asked for are not a
        # complete scan, even though nothing errored and the outer deadline
        # was never reached.
        assert engine.scan_status.status == "partial"
        assert engine.scan_status.warnings

    async def test_an_unnarrowed_scan_still_reports_complete(self):
        engine = _engine()
        pipeline = _Pipeline(engine)
        pipeline.alive = ["10.77.0.5"]

        async def fake_pipeline():
            await pipeline.run()

        engine.scan_status.started_at = 0.0
        with patch.object(engine, "_scan_pipeline", side_effect=fake_pipeline):
            await engine._run_scan(timeout=60.0)

        assert engine.scan_status.status == "complete"
