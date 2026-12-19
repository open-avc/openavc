"""Tests for discovery engine orchestration.

Mocks all individual scanners (network, port, protocol, passive, SNMP)
to test the orchestration logic in isolation.
"""

import asyncio
from unittest.mock import patch, AsyncMock, MagicMock

import pytest

from openavc.discovery.scan_scope import ScanRequest
from openavc.discovery.engine import DiscoveryEngine, ScanStatus
from openavc.discovery.result import DiscoveredDevice
from openavc.discovery.scan_scope import ScanScope
from openavc.discovery.ws_discovery_scanner import WSDiscoveryScanner


def _rematched(engine: DiscoveryEngine, ip: str) -> dict | None:
    """The record a re-match after a driver change sends for ``ip``."""
    return next((d for d in engine.rematch() if d["ip"] == ip), None)


# --- ScanStatus tests ---


class TestScanStatus:
    def test_default_state(self):
        s = ScanStatus()
        assert s.status == "idle"
        assert s.phase == ""
        assert s.phase_number == 0
        assert s.total_phases == 8
        assert s.progress == 0.0
        assert "devices_found" not in s.to_dict()  # the outcome's, not the status's
        assert DiscoveryEngine().get_status()["devices_found"] == 0
        assert s.subnets == []

    def test_to_dict_has_all_fields(self):
        s = ScanStatus()
        s.scan_id = "scan_42"
        s.status = "running"
        s.phase = "ping_sweep"
        s.phase_number = 3
        d = s.to_dict()
        assert d["scan_id"] == "scan_42"
        assert d["status"] == "running"
        assert d["phase"] == "ping_sweep"
        assert d["phase_number"] == 3
        assert d["total_phases"] == 8
        assert isinstance(d["progress"], float)
        assert isinstance(d["duration"], float)

    def test_progress_rounds_to_two_decimals(self):
        s = ScanStatus()
        s.progress = 0.33333333
        d = s.to_dict()
        assert d["progress"] == 0.33

    def test_duration_rounds_to_two_decimals(self):
        s = ScanStatus()
        s.duration = 12.6789
        d = s.to_dict()
        assert d["duration"] == 12.68


# --- DiscoveryEngine basic tests ---


class TestDiscoveryEngineBasic:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    def test_initial_state(self):
        assert self.engine.get_results() == []
        assert self.engine.scan_status.status == "idle"
        assert self.engine.signal_index.driver_count() == 0
        assert self.engine.discovery_hints == []

    def test_get_or_create_new(self):
        device = self.engine._get_or_create("192.168.1.1")
        assert device.ip == "192.168.1.1"
        assert isinstance(device, DiscoveredDevice)

    def test_get_or_create_returns_same_object(self):
        d1 = self.engine._get_or_create("10.0.0.1")
        d2 = self.engine._get_or_create("10.0.0.1")
        assert d1 is d2

    def test_get_or_create_different_ips(self):
        d1 = self.engine._get_or_create("10.0.0.1")
        d2 = self.engine._get_or_create("10.0.0.2")
        assert d1 is not d2

    def test_clear_results(self):
        self.engine.results["192.168.1.1"] = DiscoveredDevice(ip="192.168.1.1")
        self.engine.results["192.168.1.2"] = DiscoveredDevice(ip="192.168.1.2")
        assert len(self.engine.results) == 2
        self.engine.clear_results()
        assert len(self.engine.results) == 0
        assert self.engine.scan_status.status == "idle"

    def test_results_sorted_identified_first(self):
        from openavc.discovery.result import IdentificationMatch

        self.engine.results["a"] = DiscoveredDevice(ip="10.0.0.1")
        self.engine.results["b"] = DiscoveredDevice(
            ip="10.0.0.2",
            identification=IdentificationMatch.identified(
                driver_id="x", source="probe:x",
            ),
        )
        self.engine.results["c"] = DiscoveredDevice(
            ip="10.0.0.3",
            identification=IdentificationMatch.possible(
                candidates=["y"], source="oui:00:11:22",
            ),
        )
        ips = [r["ip"] for r in self.engine.get_results()]
        # Identified first, then possible, then unknown.
        assert ips == ["10.0.0.2", "10.0.0.3", "10.0.0.1"]

    def test_get_status_reflects_state(self):
        self.engine.scan_status.status = "running"
        self.engine.scan_status.phase = "port_scan"
        status = self.engine.get_status()
        assert status["status"] == "running"
        assert status["phase"] == "port_scan"

    def test_config_defaults(self):
        assert self.engine.config["snmp_enabled"] is True
        assert self.engine.config["snmp_community"] == "public"
        assert self.engine.config["gentle_mode"] is False


# --- start_scan tests ---


class TestStartScan:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    async def test_returns_scan_id(self):
        with patch.object(self.engine, "_run_scan", new_callable=AsyncMock):
            scan_id = await self.engine.start_scan(ScanRequest(subnets=["192.168.1.0/24"]))
            assert scan_id.startswith("scan_")
            assert self.engine.scan_status.scan_id == scan_id

    async def test_sets_status_to_running(self):
        with patch.object(self.engine, "_run_scan", new_callable=AsyncMock):
            await self.engine.start_scan(ScanRequest(subnets=["192.168.1.0/24"]))
            assert self.engine.scan_status.status == "running"

    async def test_records_subnets(self):
        with patch.object(self.engine, "_run_scan", new_callable=AsyncMock):
            await self.engine.start_scan(ScanRequest(subnets=["10.0.0.0/24", "192.168.1.0/24"]))
            assert self.engine.scan_status.subnets == ["10.0.0.0/24", "192.168.1.0/24"]

    async def test_no_subnets_raises(self):
        with patch("openavc.discovery.engine.get_local_subnets", return_value=[]):
            with pytest.raises(ValueError, match="No subnets"):
                await self.engine.start_scan(ScanRequest(subnets=[]))

    async def test_auto_detect_subnets(self):
        with patch("openavc.discovery.engine.get_local_subnets", return_value=["192.168.1.0/24"]):
            with patch.object(self.engine, "_run_scan", new_callable=AsyncMock):
                await self.engine.start_scan()
                assert self.engine.scan_status.subnets == ["192.168.1.0/24"]

    async def test_extra_subnets_appended(self):
        with patch("openavc.discovery.engine.get_local_subnets", return_value=["192.168.1.0/24"]):
            with patch.object(self.engine, "_run_scan", new_callable=AsyncMock):
                await self.engine.start_scan(ScanRequest(extra_subnets=["10.0.0.0/24"]))
                assert "10.0.0.0/24" in self.engine.scan_status.subnets
                assert "192.168.1.0/24" in self.engine.scan_status.subnets

    async def test_extra_subnets_no_duplicates(self):
        with patch("openavc.discovery.engine.get_local_subnets", return_value=["192.168.1.0/24"]):
            with patch.object(self.engine, "_run_scan", new_callable=AsyncMock):
                await self.engine.start_scan(ScanRequest(extra_subnets=["192.168.1.0/24"]))
                assert self.engine.scan_status.subnets.count("192.168.1.0/24") == 1

    async def test_double_start_raises(self):
        never_done = asyncio.Future()
        with patch.object(self.engine, "_run_scan", return_value=never_done):
            await self.engine.start_scan(ScanRequest(subnets=["192.168.1.0/24"]))
            with pytest.raises(RuntimeError, match="already running"):
                await self.engine.start_scan(ScanRequest(subnets=["192.168.1.0/24"]))
            never_done.set_result(None)

    async def test_scan_counter_increments(self):
        with patch.object(self.engine, "_run_scan", new_callable=AsyncMock):
            id1 = await self.engine.start_scan(ScanRequest(subnets=["10.0.0.0/30"]))
            # Wait for the mock scan to finish
            await asyncio.sleep(0.05)
            id2 = await self.engine.start_scan(ScanRequest(subnets=["10.0.0.0/30"]))
            assert id1 != id2

    async def test_marks_existing_devices_as_stale(self):
        self.engine.results["10.0.0.1"] = DiscoveredDevice(ip="10.0.0.1", alive=True)
        with patch.object(self.engine, "_run_scan", new_callable=AsyncMock):
            await self.engine.start_scan(ScanRequest(subnets=["10.0.0.0/24"]))
            assert self.engine.results["10.0.0.1"].alive is False


# --- stop_scan tests ---


class TestStopScan:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    async def test_stop_sets_cancelled(self):
        async def slow_scan(timeout):
            await asyncio.sleep(10)

        with patch.object(self.engine, "_run_scan", side_effect=slow_scan):
            self.engine.scan_status.started_at = 100.0
            await self.engine.start_scan(ScanRequest(subnets=["10.0.0.0/24"]))
            await asyncio.sleep(0.05)
            await self.engine.stop_scan()
            assert self.engine.scan_status.status == "cancelled"

    async def test_stop_when_no_scan_is_noop(self):
        # Should not raise
        await self.engine.stop_scan()


# --- _set_phase tests ---


class TestSetPhase:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    async def test_updates_status_fields(self):
        await self.engine._set_phase(3, "ping_sweep", "Scanning hosts...")
        assert self.engine.scan_status.phase_number == 3
        assert self.engine.scan_status.phase == "ping_sweep"
        assert self.engine.scan_status.message == "Scanning hosts..."

    async def test_calculates_progress(self):
        await self.engine._set_phase(4, "arp_harvest", "ARP harvest...")
        # Weighted progress: sum of preceding phases (standard depth)
        # subnet_detection(0.02) + passive_listen(0.02) + ping_sweep(0.25) = 0.29
        expected = 0.02 + 0.02 + 0.25
        assert self.engine.scan_status.progress == pytest.approx(expected)

    async def test_emits_phase_event(self):
        events = []
        self.engine.on_update = AsyncMock(side_effect=lambda msg: events.append(msg))
        await self.engine._set_phase(2, "passive", "Starting listeners...")
        assert len(events) == 1
        assert events[0]["type"] == "discovery.phase"
        assert events[0]["phase"] == "passive"
        assert events[0]["phase_number"] == 2


# --- _emit tests ---


class TestEmit:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    async def test_emit_calls_callback(self):
        callback = AsyncMock()
        self.engine.on_update = callback
        await self.engine._emit({"type": "test"})
        callback.assert_called_once_with({"type": "test"})

    async def test_emit_no_callback_is_noop(self):
        # Should not raise
        await self.engine._emit({"type": "test"})

    async def test_emit_swallows_callback_errors(self):
        callback = AsyncMock(side_effect=Exception("boom"))
        self.engine.on_update = callback
        # Should not raise
        await self.engine._emit({"type": "test"})


# --- _emit_device_update tests ---


class TestEmitDeviceUpdate:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    async def test_emits_discovery_update(self):
        events = []
        self.engine.on_update = AsyncMock(side_effect=lambda msg: events.append(msg))
        device = DiscoveredDevice(ip="10.0.0.1")
        await self.engine._emit_device_update(device, "ping_sweep")
        assert len(events) == 1
        assert events[0]["type"] == "discovery.update"
        assert events[0]["device"]["ip"] == "10.0.0.1"
        assert events[0]["phase"] == "ping_sweep"


# --- _run_scan lifecycle tests ---


class TestRunScan:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    async def test_completes_with_status(self):
        """_run_scan sets status to complete on success."""
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        with patch.object(self.engine, "_scan_pipeline", new_callable=AsyncMock):
            await self.engine._run_scan(timeout=10.0)

        assert self.engine.scan_status.status == "complete"
        assert self.engine.scan_status.duration >= 0

    async def test_timeout_reports_partial_with_warning(self):
        """A scan cut short by its deadline reports partial, not complete.

        Reporting "complete" made a truncated scan indistinguishable from a
        scan of an empty network.
        """
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        async def slow_pipeline():
            await asyncio.sleep(10)

        with patch.object(self.engine, "_scan_pipeline", side_effect=slow_pipeline):
            await self.engine._run_scan(timeout=0.1)

        assert self.engine.scan_status.status == "partial"
        assert any(
            "stopped at its" in w for w in self.engine.scan_status.warnings
        ), self.engine.scan_status.warnings

    async def test_timeout_still_runs_the_matcher(self):
        """The matcher runs even when the deadline cut the phases feeding it.

        This is the whole point of the split: phase 8 is CPU-only over evidence
        already in memory, so budgeting it meant a slow network produced a scan
        with zero identifications and no indication anything went wrong.
        """
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        async def slow_pipeline():
            await asyncio.sleep(10)

        with patch.object(self.engine, "_scan_pipeline", side_effect=slow_pipeline), \
             patch.object(
                 self.engine, "_finalize_scan", new_callable=AsyncMock
             ) as finalize:
            await self.engine._run_scan(timeout=0.1)

        finalize.assert_awaited_once()

    async def test_timeout_recovers_passive_evidence_before_matching(self):
        """Recovery must run, and must run BEFORE the matcher.

        Merging after the matcher would be pointless — the evidence would land
        in the log with nothing left to read it.
        """
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        calls = []

        async def slow_pipeline():
            await asyncio.sleep(10)

        async def record_merge():
            calls.append("merge")
            return 1

        async def record_finalize():
            calls.append("finalize")

        with patch.object(self.engine, "_scan_pipeline", side_effect=slow_pipeline), \
             patch.object(self.engine, "merge_passive_results", side_effect=record_merge), \
             patch.object(self.engine, "_finalize_scan", side_effect=record_finalize):
            await self.engine._run_scan(timeout=0.1)

        assert calls == ["merge", "finalize"]

    async def test_clean_scan_does_not_re_merge_passive_results(self):
        """Phase 7 already merged on the success path; don't run it twice."""
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        with patch.object(self.engine, "_scan_pipeline", new_callable=AsyncMock), \
             patch.object(
                 self.engine, "merge_passive_results", new_callable=AsyncMock
             ) as merge, \
             patch.object(self.engine, "_finalize_scan", new_callable=AsyncMock):
            await self.engine._run_scan(timeout=10.0)

        merge.assert_not_awaited()

    async def test_passive_recovery_failure_does_not_block_matching(self):
        """A broken recovery must not cost us the matcher too."""
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        async def slow_pipeline():
            await asyncio.sleep(10)

        with patch.object(self.engine, "_scan_pipeline", side_effect=slow_pipeline), \
             patch.object(
                 self.engine, "merge_passive_results",
                 new_callable=AsyncMock, side_effect=RuntimeError("drain boom")
             ), \
             patch.object(
                 self.engine, "_finalize_scan", new_callable=AsyncMock
             ) as finalize:
            await self.engine._run_scan(timeout=0.1)

        finalize.assert_awaited_once()
        assert self.engine.scan_status.status == "partial"

    async def test_cancel_skips_the_matcher(self):
        """An explicit stop means stop — no further work, including matching."""
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        with patch.object(
            self.engine, "_scan_pipeline",
            new_callable=AsyncMock, side_effect=asyncio.CancelledError()
        ), patch.object(
            self.engine, "_finalize_scan", new_callable=AsyncMock
        ) as finalize:
            with pytest.raises(asyncio.CancelledError):
                await self.engine._run_scan(timeout=10.0)

        finalize.assert_not_awaited()

    async def test_exception_in_pipeline_reports_partial(self):
        """If the pipeline raises, the scan is partial — not a clean complete."""
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        with patch.object(
            self.engine, "_scan_pipeline",
            new_callable=AsyncMock, side_effect=RuntimeError("boom")
        ):
            await self.engine._run_scan(timeout=10.0)

        assert self.engine.scan_status.status == "partial"
        assert any(
            "ended early" in w for w in self.engine.scan_status.warnings
        ), self.engine.scan_status.warnings

    async def test_matcher_failure_does_not_sink_the_scan(self):
        """A matcher crash still yields a reported scan with the devices found."""
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        events = []
        self.engine.on_update = AsyncMock(side_effect=lambda msg: events.append(msg))

        with patch.object(self.engine, "_scan_pipeline", new_callable=AsyncMock), \
             patch.object(
                 self.engine, "_finalize_scan",
                 new_callable=AsyncMock, side_effect=RuntimeError("matcher boom")
             ):
            await self.engine._run_scan(timeout=10.0)

        assert any(e["type"] == "discovery.complete" for e in events)
        assert any(
            "Driver matching failed" in w for w in self.engine.scan_status.warnings
        ), self.engine.scan_status.warnings

    async def test_complete_event_carries_status(self):
        """Clients read truncation off the event, not just the status endpoint."""
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        events = []
        self.engine.on_update = AsyncMock(side_effect=lambda msg: events.append(msg))

        async def slow_pipeline():
            await asyncio.sleep(10)

        with patch.object(self.engine, "_scan_pipeline", side_effect=slow_pipeline):
            await self.engine._run_scan(timeout=0.1)

        complete = [e for e in events if e["type"] == "discovery.complete"]
        assert len(complete) == 1
        assert complete[0]["status"] == "partial"

    async def test_emits_discovery_complete(self):
        """_run_scan emits discovery_complete event."""
        import time
        self.engine.scan_status.started_at = time.time()
        self.engine.scan_status.scan_id = "test_scan"

        events = []
        self.engine.on_update = AsyncMock(side_effect=lambda msg: events.append(msg))

        with patch.object(self.engine, "_scan_pipeline", new_callable=AsyncMock):
            await self.engine._run_scan(timeout=10.0)

        complete_events = [e for e in events if e.get("type") == "discovery.complete"]
        assert len(complete_events) == 1
        assert complete_events[0]["scan_id"] == "test_scan"


# --- Full pipeline test with mocked scanners ---


class TestScanPipeline:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    @pytest.fixture(autouse=True)
    def _no_ws_discovery_on_the_real_network(self):
        """The pipeline's WS-Discovery question goes out on this computer's
        own network, and a camera or printer there that answers is a result
        no test asked for. A test that checks the question patches its own."""
        asking = MagicMock()
        asking.asks = False
        asking.results = {}
        asking.scan = AsyncMock(return_value={})
        asking.stop = AsyncMock()
        with patch("openavc.discovery.passive_phase.WSDiscoveryScanner", MagicMock(return_value=asking)):
            yield

    def _mock_passive_scanners(self):
        """Helper to create mocked passive scanners."""
        mock_mdns_cls = MagicMock()
        mock_mdns = MagicMock()
        mock_mdns.start = AsyncMock(return_value={})
        mock_mdns._running = True
        mock_mdns_cls.return_value = mock_mdns

        mock_ssdp_cls = MagicMock()
        mock_ssdp = MagicMock()
        mock_ssdp.scan = AsyncMock(return_value={})
        mock_ssdp._running = True
        mock_ssdp_cls.return_value = mock_ssdp

        mock_amx_cls = MagicMock()
        mock_amx = MagicMock()
        mock_amx.start = AsyncMock(return_value={})
        mock_amx.stop = AsyncMock()
        mock_amx_cls.return_value = mock_amx

        mock_snmp_cls = MagicMock()
        mock_snmp = MagicMock()
        mock_snmp.scan_devices = AsyncMock(return_value={})
        mock_snmp_cls.return_value = mock_snmp

        return mock_mdns_cls, mock_ssdp_cls, mock_amx_cls, mock_snmp_cls

    async def test_pipeline_with_no_live_hosts(self):
        """Pipeline completes when no hosts respond to ping."""
        mock_mdns_cls, mock_ssdp_cls, mock_amx_cls, mock_snmp_cls = self._mock_passive_scanners()

        with patch("openavc.discovery.sweep_phase.ping_sweep", new_callable=AsyncMock, return_value=[]), \
             patch("openavc.discovery.passive_phase.MDNSScanner", mock_mdns_cls), \
             patch("openavc.discovery.passive_phase.SSDPScanner", mock_ssdp_cls), \
             patch("openavc.discovery.passive_phase.AMXDDPScanner", mock_amx_cls), \
             patch("openavc.discovery.passive_phase.SNMPScanner", mock_snmp_cls), \
             patch("openavc.discovery.arp_phase._resolve_hostnames", new_callable=AsyncMock, return_value={}):
            self.engine._scope = ScanScope(("192.168.1.0/30",))
            await self.engine._scan_pipeline()

        # Should complete without error, even with no devices
        assert self.engine.get_status()["devices_found"] == 0

    async def test_pipeline_finds_devices(self):
        """Pipeline discovers devices through ping + port + ARP."""
        mock_mdns_cls, mock_ssdp_cls, mock_amx_cls, mock_snmp_cls = self._mock_passive_scanners()

        with patch("openavc.discovery.sweep_phase.ping_sweep", new_callable=AsyncMock) as mock_ping, \
             patch("openavc.discovery.arp_phase.harvest_arp_table", new_callable=AsyncMock) as mock_arp, \
             patch("openavc.discovery.port_phase.scan_host_ports", new_callable=AsyncMock) as mock_ports, \
             patch("openavc.discovery.port_phase.grab_banners", new_callable=AsyncMock, return_value={}), \
             patch("openavc.discovery.passive_phase.MDNSScanner", mock_mdns_cls), \
             patch("openavc.discovery.passive_phase.SSDPScanner", mock_ssdp_cls), \
             patch("openavc.discovery.passive_phase.AMXDDPScanner", mock_amx_cls), \
             patch("openavc.discovery.passive_phase.SNMPScanner", mock_snmp_cls), \
             patch("openavc.discovery.arp_phase._resolve_hostnames", new_callable=AsyncMock, return_value={}):

            mock_ping.return_value = ["192.168.1.10", "192.168.1.20"]
            mock_arp.return_value = {"192.168.1.10": "00:05:A6:11:22:33"}
            mock_ports.side_effect = lambda ip, *a, **kw: {
                "192.168.1.10": [23],
                "192.168.1.20": [4352],
            }.get(ip, [])

            self.engine._scope = ScanScope(("192.168.1.0/24",))
            await self.engine._scan_pipeline()

        assert len(self.engine.results) == 2
        d1 = self.engine.results["192.168.1.10"]
        assert d1.mac == "00:05:A6:11:22:33"
        assert 23 in d1.open_ports
        assert d1.alive is True

        d2 = self.engine.results["192.168.1.20"]
        assert 4352 in d2.open_ports

    async def test_stale_devices_removed_after_scan(self):
        """Devices not re-discovered in a new scan are removed."""
        # Pre-populate a device that won't be found
        self.engine.results["192.168.1.99"] = DiscoveredDevice(
            ip="192.168.1.99", alive=False
        )

        mock_mdns_cls, mock_ssdp_cls, mock_amx_cls, mock_snmp_cls = self._mock_passive_scanners()

        with patch("openavc.discovery.sweep_phase.ping_sweep", new_callable=AsyncMock, return_value=[]), \
             patch("openavc.discovery.passive_phase.MDNSScanner", mock_mdns_cls), \
             patch("openavc.discovery.passive_phase.SSDPScanner", mock_ssdp_cls), \
             patch("openavc.discovery.passive_phase.AMXDDPScanner", mock_amx_cls), \
             patch("openavc.discovery.passive_phase.SNMPScanner", mock_snmp_cls), \
             patch("openavc.discovery.arp_phase._resolve_hostnames", new_callable=AsyncMock, return_value={}):
            self.engine._scope = ScanScope(("192.168.1.0/24",))
            await self.engine._scan_pipeline()
            # Stale removal is part of phase 8, which _run_scan drives
            # separately so it survives a deadline overrun.
            await self.engine._finalize_scan()

        # Stale device should have been removed
        assert "192.168.1.99" not in self.engine.results

    async def test_pipeline_cancellation_cleans_up(self):
        """Cancelling during pipeline cleans up background tasks."""
        mock_mdns_cls, mock_ssdp_cls, mock_amx_cls, mock_snmp_cls = self._mock_passive_scanners()

        async def cancel_during_ping(*args, **kwargs):
            raise asyncio.CancelledError()

        with patch("openavc.discovery.sweep_phase.ping_sweep", side_effect=cancel_during_ping), \
             patch("openavc.discovery.passive_phase.MDNSScanner", mock_mdns_cls), \
             patch("openavc.discovery.passive_phase.SSDPScanner", mock_ssdp_cls), \
             patch("openavc.discovery.passive_phase.AMXDDPScanner", mock_amx_cls), \
             patch("openavc.discovery.passive_phase.SNMPScanner", mock_snmp_cls):
            self.engine._scope = ScanScope(("192.168.1.0/24",))
            with pytest.raises(asyncio.CancelledError):
                await self.engine._scan_pipeline()

    async def test_passive_scanners_bound_to_control_interface(self):
        """The passive scanners (mDNS, SSDP, AMX DDP) and the WS-Discovery
        scanner must be bound to control_ip on multi-homed hosts.

        Regression for A8: previously MDNSScanner and SSDPScanner were
        constructed without control_ip while only AMXDDPScanner had it,
        causing under-discovery / wrong-NIC delivery on hosts with multiple
        interfaces (corporate + AV NICs, VPN, Docker bridges).
        """
        mock_mdns_cls, mock_ssdp_cls, mock_amx_cls, mock_snmp_cls = self._mock_passive_scanners()
        ws_discovery_cls = MagicMock(wraps=WSDiscoveryScanner)

        with patch.object(self.engine, "_get_control_interface", return_value="10.20.30.40"), \
             patch("openavc.discovery.sweep_phase.ping_sweep", new_callable=AsyncMock, return_value=[]), \
             patch("openavc.discovery.passive_phase.MDNSScanner", mock_mdns_cls), \
             patch("openavc.discovery.passive_phase.SSDPScanner", mock_ssdp_cls), \
             patch("openavc.discovery.passive_phase.AMXDDPScanner", mock_amx_cls), \
             patch("openavc.discovery.passive_phase.SNMPScanner", mock_snmp_cls), \
             patch("openavc.discovery.passive_phase.WSDiscoveryScanner", ws_discovery_cls), \
             patch("openavc.discovery.arp_phase._resolve_hostnames", new_callable=AsyncMock, return_value={}):
            self.engine._scope = ScanScope(("192.168.1.0/30",))
            await self.engine._scan_pipeline()

        assert ws_discovery_cls.call_args.kwargs.get("control_ip") == "10.20.30.40"
        # All three constructors should have received the control_ip.
        mdns_kwargs = mock_mdns_cls.call_args.kwargs
        ssdp_kwargs = mock_ssdp_cls.call_args.kwargs
        amx_kwargs = mock_amx_cls.call_args.kwargs
        assert mdns_kwargs.get("control_ip") == "10.20.30.40", mdns_kwargs
        assert ssdp_kwargs.get("control_ip") == "10.20.30.40", ssdp_kwargs
        assert amx_kwargs.get("control_ip") == "10.20.30.40", amx_kwargs


# --- Driver matching tests ---


class TestDriverMatching:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    def test_load_driver_hints_builds_signal_index(self):
        """Loading driver hints from registry populates the SignalIndex."""
        registry = [
            {
                "id": "pjlink_class1",
                "name": "PJLink Class 1",
                "category": "projector",
                "manufacturer": "Generic",
                "transport": "tcp",
                "discovery": {
                    # Discovery is hosted by a sibling _discovery.py
                    # companion. The python: block auto-registers two
                    # synthetic SignalRules.
                    "python": {
                        "file": "./pjlink_class1_discovery.py",
                        "cross_vendor": True,
                    },
                    "port_open": [4352],
                },
            }
        ]
        self.engine.load_driver_hints_from_registry(registry)
        assert self.engine.signal_index.driver_count() == 1

    async def test_a_rematch_with_nothing_found_sends_nothing(self):
        assert self.engine.rematch() == []

    async def test_a_rematch_identifies_each_device_again(self):
        """A re-match re-runs TierMatcher.match on every device."""
        self.engine.results["10.0.0.1"] = DiscoveredDevice(
            ip="10.0.0.1",
            open_ports=[4352],
        )
        result = _rematched(self.engine, "10.0.0.1")
        assert result is not None
        assert result["ip"] == "10.0.0.1"
        # No driver hints loaded → unknown state.
        assert result["identification"]["state"] == "unknown"


class TestCategoryFromIdentifyingDriver:
    """An identified device with no category takes its driver's own."""

    _ACME = {
        "id": "acme_dsp",
        "name": "Acme DSP",
        "category": "audio",
        "manufacturer": "Acme",
        "transport": "tcp",
        "discovery": {"mdns": ["_acme-dsp._tcp"]},
    }

    def _device(self, **info) -> DiscoveredDevice:
        from openavc.discovery.tier_matcher import evidence_mdns

        device = DiscoveredDevice(ip="10.0.0.5", **info)
        device.evidence_log.append(evidence_mdns("_acme-dsp._tcp"))
        return device

    async def test_identified_device_takes_the_driver_category(self):
        engine = DiscoveryEngine()
        engine.load_driver_hints_from_registry([dict(self._ACME)])
        engine.results["10.0.0.5"] = self._device()
        result = _rematched(engine, "10.0.0.5")
        assert result["identification"]["state"] == "identified"
        assert result["category"] == "audio"

    async def test_a_category_already_on_the_device_stays(self):
        engine = DiscoveryEngine()
        engine.load_driver_hints_from_registry([dict(self._ACME)])
        engine.results["10.0.0.5"] = self._device(category="display")
        result = _rematched(engine, "10.0.0.5")
        assert result["category"] == "display"

    async def test_the_catalog_copy_supplies_it_when_the_driver_is_not_installed(self):
        engine = DiscoveryEngine()
        engine.load_driver_hints_from_registry([])
        engine._rebuild_signal_index(community_drivers=[dict(self._ACME)])
        engine.results["10.0.0.5"] = self._device()
        result = _rematched(engine, "10.0.0.5")
        assert result["identification"]["driver_id"] == "acme_dsp"
        assert result["category"] == "audio"

    async def test_an_unidentified_device_gets_none(self):
        engine = DiscoveryEngine()
        engine.load_driver_hints_from_registry([dict(self._ACME)])
        engine.results["10.0.0.5"] = DiscoveredDevice(ip="10.0.0.5")
        result = _rematched(engine, "10.0.0.5")
        assert result["category"] is None

    # Another maker's driver that registered the prefix of the device's
    # network card: the MAC lookup names its category, not the device's.
    _BOLT = {
        "id": "bolt_fixture",
        "name": "Bolt Fixture",
        "category": "lighting",
        "manufacturer": "Bolt",
        "transport": "tcp",
        "discovery": {"oui": ["02:11:22"]},
    }
    _MAC = "02:11:22:33:44:55"

    def _engine_with_both(self) -> DiscoveryEngine:
        engine = DiscoveryEngine()
        engine.load_driver_hints_from_registry([dict(self._ACME), dict(self._BOLT)])
        engine.results["10.0.0.5"] = self._device()
        return engine

    def _read_the_mac(self, engine: DiscoveryEngine) -> None:
        from openavc.discovery.scan_evidence import names_and_mac

        names_and_mac(None, None, self._MAC, engine).merge_into(engine.results["10.0.0.5"])

    @pytest.mark.parametrize("mac_first", [True, False])
    async def test_the_drivers_category_is_shown_over_the_mac_prefixs(self, mac_first):
        engine = self._engine_with_both()
        device = engine.results["10.0.0.5"]
        if mac_first:
            self._read_the_mac(engine)
        engine.identify(device)
        if not mac_first:
            self._read_the_mac(engine)
        assert device.identification.driver_id == "acme_dsp"
        assert device.to_dict()["category"] == "audio"

    async def test_a_rescan_reading_the_mac_again_keeps_it(self):
        engine = self._engine_with_both()
        device = engine.results["10.0.0.5"]
        self._read_the_mac(engine)
        engine.identify(device)
        engine._reset_for_scan(*engine._scan_policy(None))
        self._read_the_mac(engine)
        assert device.to_dict()["category"] == "audio"

    async def test_the_late_arp_harvest_keeps_it(self):
        engine = self._engine_with_both()
        device = engine.results["10.0.0.5"]
        engine.identify(device)
        with patch(
            "openavc.discovery.arp_phase.harvest_arp_table",
            AsyncMock(return_value={"10.0.0.5": self._MAC}),
        ):
            await engine._late_arp_harvest()
        assert device.mac == self._MAC
        assert device.to_dict()["category"] == "audio"

    async def test_a_rematch_to_another_driver_takes_that_drivers_category(self):
        engine = DiscoveryEngine()
        engine.load_driver_hints_from_registry([dict(self._ACME)])
        engine.results["10.0.0.5"] = self._device()
        assert _rematched(engine, "10.0.0.5")["category"] == "audio"
        engine.load_driver_hints_from_registry(
            [{**self._ACME, "id": "acme_amp", "name": "Acme Amp", "category": "power"}],
        )
        result = _rematched(engine, "10.0.0.5")
        assert result["identification"]["driver_id"] == "acme_amp"
        assert result["category"] == "power"


# --- collect passive results tests ---


class TestCollectPassiveResults:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    async def test_handles_cancelled_tasks(self):
        """Cancelled mDNS/SSDP tasks don't crash the collector."""
        mdns_task = asyncio.create_task(asyncio.sleep(100))
        ssdp_task = asyncio.create_task(asyncio.sleep(100))
        mdns_task.cancel()
        ssdp_task.cancel()
        try:
            await mdns_task
        except asyncio.CancelledError:
            pass
        try:
            await ssdp_task
        except asyncio.CancelledError:
            pass

        amx_task = asyncio.create_task(asyncio.sleep(0))
        await self.engine._collect_passive_results(mdns_task, ssdp_task, amx_task)

    async def test_handles_failed_tasks(self):
        """Failed mDNS/SSDP tasks don't crash the collector."""
        async def failing():
            raise RuntimeError("network error")

        mdns_task = asyncio.create_task(failing())
        ssdp_task = asyncio.create_task(failing())
        await asyncio.sleep(0.05)  # let tasks fail

        amx_task = asyncio.create_task(asyncio.sleep(0))
        await self.engine._collect_passive_results(mdns_task, ssdp_task, amx_task)


class TestCollectSnmpResults:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    async def test_none_task_is_noop(self):
        """If SNMP was disabled, snmp_task is None."""
        await self.engine._collect_snmp_results(None)

    async def test_handles_cancelled_snmp(self):
        """Cancelled SNMP task doesn't crash."""
        task = asyncio.create_task(asyncio.sleep(100))
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await self.engine._collect_snmp_results(task)


class TestEmptySubnetErrors:
    """The no-subnets refusal must name a stale control-interface pin.

    A pinned control interface whose adapter is gone (the box moved networks
    since it was set) yields zero subnets; the old generic message sent the
    user hunting a phantom subnet instead of the pin in Settings.
    """

    def setup_method(self):
        self.engine = DiscoveryEngine()

    @pytest.mark.asyncio
    async def test_stale_control_interface_named_in_error(self):
        with patch.object(self.engine, "_get_control_interface", return_value="192.0.2.77"), \
             patch("openavc.discovery.engine.get_local_subnets", return_value=[]):
            with pytest.raises(ValueError) as exc:
                await self.engine.start_scan()
        assert "192.0.2.77" in str(exc.value)
        assert "Settings > Network > Reach devices through" in str(exc.value)

    @pytest.mark.asyncio
    async def test_pin_on_an_adapter_with_no_link_says_so(self):
        """The adapter is on the machine, just unplugged: "no adapter has that
        address" would send the user looking for the wrong fault."""
        adapters = [{"name": "Ethernet", "ip": "192.0.2.77",
                     "subnet": "192.0.2.0/24", "mac": "", "link": False}]
        with patch.object(self.engine, "_get_control_interface", return_value="192.0.2.77"), \
             patch("openavc.discovery.engine.get_local_subnets", return_value=[]), \
             patch("openavc.discovery.network_scanner.get_network_adapters", return_value=adapters):
            with pytest.raises(ValueError) as exc:
                await self.engine.start_scan()
        assert str(exc.value) == (
            "Ethernet (192.0.2.77), chosen in Settings > Network > Reach devices "
            "through, has no link. Connect its cable, or choose another adapter "
            "(or Every connected adapter) there."
        )

    @pytest.mark.asyncio
    async def test_no_pin_keeps_generic_message(self):
        with patch.object(self.engine, "_get_control_interface", return_value=""), \
             patch("openavc.discovery.engine.get_local_subnets", return_value=[]):
            with pytest.raises(ValueError) as exc:
                await self.engine.start_scan()
        assert str(exc.value) == "No subnets to scan. Specify subnets manually."

    @pytest.mark.asyncio
    async def test_ignore_control_interface_bypasses_stale_pin(self):
        """The escape hatch must bypass the pin for BOTH subnet selection and
        the scanners' source binding — an explicit subnet list alone still
        failed every probe by binding sockets to the missing address."""
        seen: dict = {}

        def fake_subnets(interface_ip=None):
            seen["interface_ip"] = interface_ip
            return ["192.0.2.0/24"]

        with patch.object(self.engine, "_get_control_interface", return_value="192.0.2.77"), \
             patch("openavc.discovery.engine.get_local_subnets", side_effect=fake_subnets), \
             patch.object(self.engine, "_run_scan", new=AsyncMock()):
            scan_id = await self.engine.start_scan(ScanRequest(ignore_control_interface=True))
        assert scan_id
        assert seen["interface_ip"] is None
        assert self.engine._scan_ignores_pin is True


class TestStartScanEdges:
    """What a started scan reports and what a refused one says, at the edges
    the other tests leave alone."""

    def setup_method(self):
        self.engine = DiscoveryEngine()

    async def _start(self, control_ip, adapters, subnets=("192.0.2.0/24",), **kwargs):
        with patch.object(self.engine, "_get_control_interface", return_value=control_ip), \
             patch("openavc.discovery.engine.get_local_subnets", return_value=list(subnets)), \
             patch("openavc.discovery.network_scanner.get_network_adapters",
                   return_value=adapters) as listed, \
             patch.object(self.engine, "_run_scan", new=AsyncMock()):
            await self.engine.start_scan(ScanRequest(**kwargs))
        return listed

    @pytest.mark.asyncio
    async def test_the_adapter_a_pinned_scan_runs_through_is_reported(self):
        adapters = [
            {"name": "Wi-Fi", "ip": "192.0.2.50", "subnet": "192.0.2.0/24", "mac": "", "link": True},
            {"name": "Ethernet", "ip": "192.0.2.77", "subnet": "192.0.2.0/24", "mac": "aa", "link": True},
            {"name": "Ethernet 2", "ip": "192.0.2.77", "subnet": "192.0.2.0/25", "mac": "", "link": True},
        ]
        await self._start("192.0.2.77", adapters)
        assert self.engine.scan_status.active_adapter == {
            "name": "Ethernet", "ip": "192.0.2.77", "subnet": "192.0.2.0/24",
        }

    @pytest.mark.asyncio
    async def test_no_adapter_is_reported_without_a_pin_or_for_a_missing_one(self):
        listed = await self._start("", [{"name": "Ethernet", "ip": "192.0.2.77",
                                          "subnet": "192.0.2.0/24", "link": True}])
        assert self.engine.scan_status.active_adapter is None
        listed.assert_not_called()
        self.engine._scan_task = None
        await self._start("192.0.2.77", [{"name": "Wi-Fi", "ip": "192.0.2.50",
                                          "subnet": "192.0.2.0/24", "link": True}])
        assert self.engine.scan_status.active_adapter is None

    @pytest.mark.asyncio
    async def test_extra_subnets_join_the_asked_ones_once(self):
        asked = ["192.0.2.0/24"]
        with patch.object(self.engine, "_get_control_interface", return_value=""), \
             patch.object(self.engine, "_run_scan", new=AsyncMock()):
            await self.engine.start_scan(ScanRequest(
                subnets=asked, extra_subnets=["192.0.2.0/24", "198.51.100.0/24"],
            ))
        assert self.engine.scan_status.subnets == ["192.0.2.0/24", "198.51.100.0/24"]
        assert self.engine._scope.subnets == ("192.0.2.0/24", "198.51.100.0/24")
        assert asked == ["192.0.2.0/24"]  # the door's own list is left as it sent it

    @pytest.mark.asyncio
    async def test_an_explicit_time_limit_is_the_scans_ceiling(self):
        await self._start("", [], timeout=42)
        assert self.engine.scan_status.budget_seconds == 42.0
        assert self.engine._budget.total_seconds == 42.0

    @pytest.mark.asyncio
    async def test_a_pin_names_its_adapter_and_says_the_address_when_it_cannot(self):
        tail = (" chosen in Settings > Network > Reach devices through isn't "
                "connected: no adapter on this computer has 192.0.2.77. Choose a "
                "current adapter there (or Every connected adapter), or specify "
                "subnets manually.")
        for current, name in (
            (MagicMock(return_value=MagicMock(adapter_name="Ethernet")), "Ethernet"),
            (MagicMock(side_effect=RuntimeError("gone")), "The adapter"),
        ):
            with patch.object(self.engine, "_get_control_interface", return_value="192.0.2.77"), \
                 patch("openavc.discovery.engine.get_local_subnets", return_value=[]), \
                 patch("openavc.discovery.network_scanner.get_network_adapters",
                       return_value=[]), \
                 patch("openavc.reach_devices.current", current):
                with pytest.raises(ValueError) as exc:
                    await self.engine.start_scan()
            assert str(exc.value) == name + tail


class TestBackgroundScansStartAsAsked:
    """What the listeners and the SNMP scan are started with, read off the
    scanners a whole pipeline run constructs."""

    async def _run(self, alive, gentle=False, snmp_enabled=True):
        from openavc.discovery.hints import parse_driver_discovery
        from openavc.discovery.mdns_scanner import BASELINE_SERVICE_TYPES

        engine = DiscoveryEngine()
        engine.config.update({
            "gentle_mode": gentle, "snmp_enabled": snmp_enabled,
            "snmp_community": "acme-community",
        })
        engine.discovery_hints = [parse_driver_discovery({
            "id": "acme_widget", "name": "Acme Widget", "manufacturer": "Acme",
            "category": "utility", "transport": "tcp",
            "discovery": {"mdns": ["_acme-widget._tcp"]},
        })]
        classes = TestScanPipeline()._mock_passive_scanners()
        mdns_cls, ssdp_cls, amx_cls, snmp_cls = classes
        with patch.object(engine, "_get_control_interface", return_value=""), \
             patch("openavc.discovery.sweep_phase.ping_sweep", new_callable=AsyncMock, return_value=alive), \
             patch("openavc.discovery.arp_phase.harvest_arp_table", new_callable=AsyncMock, return_value={}), \
             patch("openavc.discovery.arp_phase.netbios_sweep", new_callable=AsyncMock, return_value={}), \
             patch("openavc.discovery.port_phase.scan_host_ports", new_callable=AsyncMock, return_value=[]), \
             patch("openavc.discovery.port_phase.grab_banners", new_callable=AsyncMock, return_value={}), \
             patch("openavc.discovery.arp_phase._resolve_hostnames", new_callable=AsyncMock, return_value={}), \
             patch.object(engine.community_index, "get_drivers", new_callable=AsyncMock, return_value=[]), \
             patch("openavc.discovery.passive_phase.MDNSScanner", mdns_cls), \
             patch("openavc.discovery.passive_phase.SSDPScanner", ssdp_cls), \
             patch("openavc.discovery.passive_phase.AMXDDPScanner", amx_cls), \
             patch("openavc.discovery.passive_phase.SNMPScanner", snmp_cls):
            engine._scope = ScanScope(("192.0.2.0/24",))
            await engine._scan_pipeline_inner()
        return classes, list(BASELINE_SERVICE_TYPES)

    async def test_listeners_ask_for_the_drivers_services_and_fetch_in_scope(self):
        (mdns_cls, ssdp_cls, _, _), baseline = await self._run(["192.0.2.10"])
        services = mdns_cls.call_args.kwargs["service_types"]
        assert services == baseline + ["_acme-widget._tcp."]
        ssdp_cls.return_value.scan.assert_called_once_with(
            timeout=600.0, fetch_descriptions=True,
        )
        scope = ssdp_cls.call_args.kwargs["fetch_scope"]
        assert scope("192.0.2.77") is True
        assert scope("198.51.100.1") is False

    async def test_snmp_scans_the_live_hosts_with_the_scans_settings(self):
        for gentle, concurrency in ((False, 20), (True, 10)):
            (_, _, _, snmp_cls), _ = await self._run(["192.0.2.10"], gentle=gentle)
            snmp_cls.return_value.scan_devices.assert_called_once_with(
                ["192.0.2.10"], community="acme-community", timeout=2.0,
                concurrency=concurrency, entity_mib=True,
            )

    async def test_a_host_with_a_held_port_is_not_asked(self):
        """A connected project device's host gets no SNMP question
        (``PortGuard.leaves_host_alone``)."""
        from openavc.discovery.port_guard import PortGuard

        held = PortGuard({("192.0.2.10", 4321): "Lobby Widget"})
        with patch("openavc.discovery.engine.PortGuard", return_value=held):
            (_, _, _, snmp_cls), _ = await self._run(["192.0.2.10", "192.0.2.11"])
        assert snmp_cls.return_value.scan_devices.call_args.args[0] == ["192.0.2.11"]

    async def test_no_snmp_without_live_hosts_or_when_it_is_off(self):
        (_, _, _, snmp_cls), _ = await self._run([])
        snmp_cls.assert_not_called()
        (_, _, _, snmp_cls), _ = await self._run(["192.0.2.10"], snmp_enabled=False)
        snmp_cls.assert_not_called()
