"""Tests for the device discovery module."""

import asyncio
import pytest
from unittest.mock import patch, AsyncMock, MagicMock

from openavc.discovery.scan_scope import ScanRequest
from openavc.discovery.oui_database import OUIDatabase
from openavc.discovery.oui_data import AV_OUI_TABLE
from openavc.discovery.result import (
    DiscoveredDevice,
    merge_device_info,
)
from openavc.discovery.network_scanner import (
    get_local_subnets,
    get_ranked_interface_ips,
    _parse_cidr,
)
from openavc.discovery.port_scanner import BANNER_PORTS, BASELINE_PORTS
from openavc.discovery.engine import DiscoveryEngine, ScanStatus
from openavc.discovery.scan_scope import ScanScope


# ===== OUI Database Tests =====


class TestOUIDatabase:
    """Core ships an empty table; drivers register OUIs at startup via
    ``add_prefix``. These tests validate the runtime registration path."""

    def setup_method(self):
        self.db = OUIDatabase()
        # Simulate the engine populating the table from a driver hint.
        self.db.add_prefix("00:05:a6", "Acme Switcher Co", "switcher")
        self.db.add_prefix("8c:71:f8", "Acme Display Co", "display")

    def test_lookup_registered_prefix(self):
        result = self.db.lookup("00:05:A6:12:34:56")
        assert result is not None
        assert result[0] == "Acme Switcher Co"
        assert result[1] == "switcher"

    def test_lookup_unregistered_returns_none(self):
        result = self.db.lookup("AA:BB:CC:DD:EE:FF")
        assert result is None

    def test_lookup_normalizes_dash_format(self):
        result = self.db.lookup("00-05-A6-12-34-56")
        assert result is not None
        assert result[0] == "Acme Switcher Co"

    def test_lookup_normalizes_no_separator(self):
        result = self.db.lookup("0005A6123456")
        assert result is not None
        assert result[0] == "Acme Switcher Co"

    def test_lookup_case_insensitive(self):
        result = self.db.lookup("00:05:a6:12:34:56")
        assert result is not None
        assert result[0] == "Acme Switcher Co"

    def test_invalid_mac_returns_none(self):
        assert self.db.lookup("invalid") is None
        assert self.db.lookup("") is None
        assert self.db.lookup("00:11") is None

    def test_default_table_is_empty(self):
        # Core ships zero curated entries — the principle-3 contract.
        assert AV_OUI_TABLE == {}

    def test_first_registration_wins_on_collision(self):
        self.db.add_prefix("00:05:a6", "Different Vendor", "audio")
        # Original registration sticks.
        result = self.db.lookup("00:05:A6:11:22:33")
        assert result == ("Acme Switcher Co", "switcher")


# ===== Result Model Tests =====


class TestDiscoveredDevice:
    def test_create_minimal(self):
        d = DiscoveredDevice(ip="192.168.1.1")
        assert d.ip == "192.168.1.1"
        assert d.mac is None
        assert d.identification is None
        assert d.alive is True

    def test_to_dict(self):
        d = DiscoveredDevice(
            ip="192.168.1.50",
            mac="00:05:a6:12:34:56",
            manufacturer="Extron",
            category="switcher",
            open_ports=[23],
        )
        result = d.to_dict()
        assert result["ip"] == "192.168.1.50"
        assert result["mac"] == "00:05:a6:12:34:56"
        assert result["manufacturer"] == "Extron"
        assert result["category"] == "switcher"
        assert 23 in result["open_ports"]
        assert result["identification"] is None
        assert result["evidence_log"] == []


class TestMergeDeviceInfo:
    def test_basic_merge(self):
        device = DiscoveredDevice(ip="192.168.1.1")
        merge_device_info(device, {"manufacturer": "Extron"}, "oui")
        assert device.manufacturer == "Extron"

    def test_does_not_overwrite_with_none(self):
        device = DiscoveredDevice(ip="192.168.1.1", manufacturer="Extron")
        merge_device_info(device, {"manufacturer": None}, "probe")
        assert device.manufacturer == "Extron"

    def test_a_more_trusted_source_replaces_a_less_trusted_one(self):
        device = DiscoveredDevice(ip="192.168.1.1")
        merge_device_info(device, {"manufacturer": "NEC Display Solutions"}, "mdns")
        merge_device_info(device, {"manufacturer": "NEC"}, "snmp")
        assert device.manufacturer == "NEC"

    def test_a_less_trusted_source_only_fills(self):
        device = DiscoveredDevice(ip="192.168.1.1")
        merge_device_info(device, {"model": "PA1004UL"}, "snmp")
        merge_device_info(device, {"model": "PA1004UL Projector"}, "probe")
        assert device.model == "PA1004UL"

    def test_merge_open_ports(self):
        device = DiscoveredDevice(ip="192.168.1.1", open_ports=[23])
        merge_device_info(device, {"open_ports": [23, 80]}, "port_scan")
        assert sorted(device.open_ports) == [23, 80]

    def test_merge_banners(self):
        device = DiscoveredDevice(ip="192.168.1.1")
        merge_device_info(device, {"banners": {23: "Extron Banner"}}, "banner")
        assert device.banners[23] == "Extron Banner"


# ===== Network Scanner Tests =====


class TestParseCIDR:
    def test_parse_24(self):
        ips = _parse_cidr("192.168.1.0/24")
        assert len(ips) == 254  # .1 to .254
        assert "192.168.1.1" in ips
        assert "192.168.1.254" in ips
        assert "192.168.1.0" not in ips
        assert "192.168.1.255" not in ips

    def test_parse_30(self):
        ips = _parse_cidr("192.168.1.0/30")
        assert len(ips) == 2  # .1 and .2

    def test_invalid_cidr(self):
        ips = _parse_cidr("not-a-cidr")
        assert len(ips) == 0


# ===== Port Scanner Tests =====


class TestPortConstants:
    def test_baseline_includes_telnet(self):
        # Telnet stays in the universal baseline because the new schema
        # supports banner-style probes (connect + read + match) that
        # any driver can declare against it.
        assert 23 in BASELINE_PORTS

    def test_baseline_includes_web_management(self):
        for p in (80, 443, 8080):
            assert p in BASELINE_PORTS

    def test_banner_ports_are_baseline_subset(self):
        # Banner-friendly ports must be ports we always scan, otherwise
        # we'd never have a banner to grab.
        for p in BANNER_PORTS:
            assert p in BASELINE_PORTS


# ===== Discovery Engine Tests =====


class TestScanStatus:
    def test_initial_state(self):
        s = ScanStatus()
        assert s.status == "idle"
        assert s.progress == 0.0

    def test_to_dict(self):
        s = ScanStatus()
        s.scan_id = "test_1"
        d = s.to_dict()
        assert d["scan_id"] == "test_1"
        assert d["status"] == "idle"


class TestDiscoveryEngine:
    def setup_method(self):
        self.engine = DiscoveryEngine()

    def test_initial_state(self):
        assert self.engine.get_results() == []
        assert self.engine.scan_status.status == "idle"

    def test_clear_results(self):
        self.engine.results["192.168.1.1"] = DiscoveredDevice(ip="192.168.1.1")
        assert len(self.engine.get_results()) == 1
        self.engine.clear_results()
        assert len(self.engine.get_results()) == 0

    def test_get_or_create(self):
        d = self.engine._get_or_create("192.168.1.1")
        assert d.ip == "192.168.1.1"
        # Second call returns same object
        d2 = self.engine._get_or_create("192.168.1.1")
        assert d is d2

    def test_results_sorted_identified_first(self):
        from openavc.discovery.result import IdentificationMatch

        self.engine.results["192.168.1.1"] = DiscoveredDevice(ip="192.168.1.1")
        self.engine.results["192.168.1.2"] = DiscoveredDevice(
            ip="192.168.1.2",
            identification=IdentificationMatch.identified(
                driver_id="x", source="probe:x",
            ),
        )
        self.engine.results["192.168.1.3"] = DiscoveredDevice(
            ip="192.168.1.3",
            identification=IdentificationMatch.possible(
                candidates=["y"], source="oui:00:11:22",
            ),
        )
        ips = [r["ip"] for r in self.engine.get_results()]
        assert ips == ["192.168.1.2", "192.168.1.3", "192.168.1.1"]

    @pytest.mark.asyncio
    async def test_start_scan_no_subnets_raises(self):
        with patch("openavc.discovery.engine.get_local_subnets", return_value=[]):
            with pytest.raises(ValueError, match="No subnets"):
                await self.engine.start_scan(ScanRequest(subnets=[]))

    @pytest.mark.asyncio
    async def test_start_scan_returns_scan_id(self):
        with patch("openavc.discovery.engine.get_local_subnets", return_value=["192.168.1.0/24"]):
            with patch.object(self.engine, "_run_scan", new_callable=AsyncMock):
                scan_id = await self.engine.start_scan(ScanRequest(subnets=["192.168.1.0/30"]))
                assert scan_id.startswith("scan_")

    @pytest.mark.asyncio
    async def test_double_start_raises(self):
        """Cannot start a scan while one is running."""
        with patch("openavc.discovery.engine.get_local_subnets", return_value=["192.168.1.0/24"]):
            # Create a mock that doesn't complete immediately
            never_done = asyncio.Future()
            with patch.object(self.engine, "_run_scan", return_value=never_done):
                await self.engine.start_scan(ScanRequest(subnets=["192.168.1.0/30"]))
                with pytest.raises(RuntimeError, match="already running"):
                    await self.engine.start_scan(ScanRequest(subnets=["192.168.1.0/30"]))
                # Clean up
                never_done.set_result(None)

    @pytest.mark.asyncio
    async def test_stop_scan(self):
        with patch("openavc.discovery.engine.get_local_subnets", return_value=["192.168.1.0/24"]):
            with patch.object(self.engine, "_run_scan", new_callable=AsyncMock):
                await self.engine.start_scan(ScanRequest(subnets=["192.168.1.0/30"]))
                await self.engine.stop_scan()
                # Status should be cancelled or complete
                assert self.engine.scan_status.status in ("cancelled", "complete")

    def test_config_defaults(self):
        assert self.engine.config["snmp_enabled"] is True
        assert self.engine.config["snmp_community"] == "public"
        assert self.engine.config["gentle_mode"] is False

    @pytest.mark.asyncio
    async def test_scan_pipeline_with_mocked_network(self):
        """Full pipeline test with mocked network calls."""
        with patch("openavc.discovery.sweep_phase.ping_sweep", new_callable=AsyncMock) as mock_ping:
            mock_ping.return_value = ["192.168.1.50", "192.168.1.72"]

            with patch("openavc.discovery.arp_phase.harvest_arp_table", new_callable=AsyncMock) as mock_arp:
                mock_arp.return_value = {
                    "192.168.1.50": "00:05:a6:12:34:56",
                    "192.168.1.72": "04:fe:31:aa:bb:cc",
                }

                with patch("openavc.discovery.port_phase.scan_host_ports", new_callable=AsyncMock) as mock_ports:
                    mock_ports.side_effect = lambda ip, *a, **kw: {
                        "192.168.1.50": [23],
                        "192.168.1.72": [4352, 80],
                    }.get(ip, [])

                    with patch("openavc.discovery.port_phase.grab_banners", new_callable=AsyncMock) as mock_banners:
                        mock_banners.return_value = {}

                        # Mock passive listeners + SNMP. Mock the community
                        # catalog fetch so the signal index is deterministically
                        # empty — otherwise the live GitHub fetch leaks 50+
                        # drivers into the index.
                        with patch("openavc.discovery.passive_phase.MDNSScanner") as mock_mdns_cls, \
                             patch("openavc.discovery.passive_phase.SSDPScanner") as mock_ssdp_cls, \
                             patch("openavc.discovery.passive_phase.AMXDDPScanner") as mock_amx_cls, \
                             patch("openavc.discovery.passive_phase.SNMPScanner") as mock_snmp_cls, \
                             patch.object(self.engine.community_index, "get_drivers", new_callable=AsyncMock, return_value=[]), \
                             patch("openavc.discovery.arp_phase._resolve_hostnames", new_callable=AsyncMock, return_value={}):
                            mock_mdns = MagicMock()
                            mock_mdns.start = AsyncMock(return_value={})
                            mock_mdns_cls.return_value = mock_mdns
                            mock_ssdp = MagicMock()
                            mock_ssdp.scan = AsyncMock(return_value={})
                            mock_ssdp_cls.return_value = mock_ssdp
                            mock_amx = MagicMock()
                            mock_amx.start = AsyncMock(return_value={})
                            mock_amx.stop = AsyncMock()
                            mock_amx_cls.return_value = mock_amx
                            mock_snmp = MagicMock()
                            mock_snmp.scan_devices = AsyncMock(return_value={})
                            mock_snmp_cls.return_value = mock_snmp

                            self.engine._scope = ScanScope(("192.168.1.0/24",))
                            await self.engine._scan_pipeline()
                            # Matching is phase 8, which _run_scan drives
                            # outside the scan deadline.
                            await self.engine._finalize_scan()

        # Should have found both devices
        assert len(self.engine.results) == 2

        # First device — MAC + open ports merged from ARP/port scan;
        # manufacturer / category stay blank because no driver hint
        # registered the OUI prefix in this test (core ships an empty
        # OUI table by design).
        d1 = self.engine.results.get("192.168.1.50")
        assert d1 is not None
        assert d1.mac == "00:05:a6:12:34:56"
        assert 23 in d1.open_ports
        # Empty signal index → unknown identification.
        assert d1.identification is not None
        assert d1.identification.state.value == "unknown"

        # Second device
        d2 = self.engine.results.get("192.168.1.72")
        assert d2 is not None
        assert d2.mac == "04:fe:31:aa:bb:cc"
        assert 4352 in d2.open_ports
        assert 80 in d2.open_ports


# ===== Subnet Detection Tests =====


class TestGetLocalSubnets:
    def test_returns_list(self):
        """Should always return a list (may be empty if ifaddr not installed)."""
        result = get_local_subnets()
        assert isinstance(result, list)

    def test_excludes_loopback(self):
        result = get_local_subnets()
        for subnet in result:
            assert not subnet.startswith("127.")


class TestAdaptersWithNoLink:
    """An unplugged port keeps its static address, and ifaddr cannot tell.

    A laptop with Wi-Fi up and two unplugged Ethernet ports, one on another
    subnet and one duplicating the Wi-Fi's: the scan covers only the Wi-Fi's
    subnet and joins multicast only on its address, while the control-interface
    picker still lists every adapter, saying which have no link. ifaddr names
    the adapters by description and psutil by connection name (as on Windows),
    so only the address can join the two.
    """

    @staticmethod
    def _fake_modules(monkeypatch, *, psutil_fails: bool = False):
        import socket as _socket
        import sys
        import types

        def ifaddr_adapter(name, ip, prefix):
            return types.SimpleNamespace(
                nice_name=name,
                ips=[types.SimpleNamespace(ip=ip, network_prefix=prefix)],
            )

        ifaddr = types.ModuleType("ifaddr")
        ifaddr.get_adapters = lambda: [
            ifaddr_adapter("Acme 2.5GbE Controller", "10.20.0.5", 24),
            ifaddr_adapter("Acme USB Ethernet Adapter", "192.168.1.123", 24),
            ifaddr_adapter("Acme Wireless AX", "192.168.1.78", 24),
        ]
        monkeypatch.setitem(sys.modules, "ifaddr", ifaddr)

        psutil = types.ModuleType("psutil")
        psutil.AF_LINK = -1

        def addr(family, address):
            return types.SimpleNamespace(family=family, address=address)

        def net_if_addrs():
            return {
                "Ethernet": [addr(-1, "AA-00-00-00-00-01"), addr(_socket.AF_INET, "10.20.0.5")],
                "Ethernet 2": [addr(-1, "AA-00-00-00-00-02"), addr(_socket.AF_INET, "192.168.1.123")],
                "Wi-Fi": [addr(-1, "AA-00-00-00-00-03"), addr(_socket.AF_INET, "192.168.1.78")],
            }

        def net_if_stats():
            if psutil_fails:
                raise OSError("no access")
            return {
                "Ethernet": types.SimpleNamespace(isup=False),
                "Ethernet 2": types.SimpleNamespace(isup=False),
                "Wi-Fi": types.SimpleNamespace(isup=True),
            }

        psutil.net_if_addrs = net_if_addrs
        psutil.net_if_stats = net_if_stats
        monkeypatch.setitem(sys.modules, "psutil", psutil)

    def test_the_scan_covers_only_connected_adapters(self, monkeypatch):
        from openavc.discovery.network_scanner import get_interface_ips

        self._fake_modules(monkeypatch)
        assert get_local_subnets() == ["192.168.1.0/24"]
        assert get_interface_ips() == ["192.168.1.78"]

    def test_a_pin_on_an_unplugged_adapter_scans_nothing(self, monkeypatch):
        self._fake_modules(monkeypatch)
        assert get_local_subnets(interface_ip="10.20.0.5") == []

    def test_the_picker_lists_every_adapter_with_its_link_and_mac(self, monkeypatch):
        from openavc.discovery.network_scanner import get_network_adapters

        self._fake_modules(monkeypatch)
        listed = {a["ip"]: (a["link"], a["mac"]) for a in get_network_adapters()}
        assert listed == {
            "10.20.0.5": (False, "AA-00-00-00-00-01"),
            "192.168.1.123": (False, "AA-00-00-00-00-02"),
            "192.168.1.78": (True, "AA-00-00-00-00-03"),
        }

    def test_the_picker_names_each_adapter_the_way_the_os_does(self, monkeypatch):
        from openavc.discovery.network_scanner import get_network_adapters

        self._fake_modules(monkeypatch)
        names = {a["ip"]: a["name"] for a in get_network_adapters()}
        assert names == {
            "10.20.0.5": "Ethernet",
            "192.168.1.123": "Ethernet 2",
            "192.168.1.78": "Wi-Fi",
        }

    def test_an_adapter_keeps_its_description_when_psutil_cannot_name_it(self, monkeypatch):
        import sys

        from openavc.discovery.network_scanner import get_network_adapters

        self._fake_modules(monkeypatch)

        def no_access():
            raise OSError("no access")

        monkeypatch.setattr(sys.modules["psutil"], "net_if_addrs", no_access)
        names = [a["name"] for a in get_network_adapters()]
        assert names == [
            "Acme 2.5GbE Controller", "Acme USB Ethernet Adapter", "Acme Wireless AX",
        ]

    def test_nothing_is_hidden_when_link_state_is_unknown(self, monkeypatch):
        self._fake_modules(monkeypatch, psutil_fails=True)
        assert get_local_subnets() == ["10.20.0.0/24", "192.168.1.0/24"]


# ===== Ranked Address Tests =====


class TestGetRankedInterfaceIps:
    """A multi-homed host has no single right answer for "my address", so the
    ranking decides which leg leads and callers that show one address take the
    first. Patched at the module's own names, so no real adapters involved."""

    def _ranked(self, ips, default_ip):
        with patch(
            "openavc.discovery.network_scanner.get_interface_ips", return_value=ips
        ), patch(
            "openavc.discovery.network_scanner.get_default_route_ip",
            return_value=default_ip,
        ):
            return get_ranked_interface_ips()

    def test_default_route_leg_leads(self):
        """The leg that reaches the internet is the one a laptop most likely
        shares, so it wins even when enumeration lists it last."""
        assert self._ranked(
            ["10.50.0.20", "192.168.1.20"], "192.168.1.20"
        ) == ["192.168.1.20", "10.50.0.20"]

    def test_private_beats_public(self):
        """A LAN address is the one a laptop in the room can reach."""
        assert self._ranked(["72.14.192.5", "192.168.1.20"], None) == [
            "192.168.1.20",
            "72.14.192.5",
        ]

    def test_ties_keep_adapter_order(self):
        """Two private legs and no default route: stable, not reshuffled."""
        ips = ["192.168.1.20", "10.50.0.20", "172.16.0.20"]
        assert self._ranked(ips, None) == ips

    def test_falls_back_to_route_lookup_when_enumeration_empty(self):
        """ifaddr missing -- the socket path still yields an address."""
        assert self._ranked([], "192.168.1.20") == ["192.168.1.20"]

    def test_empty_when_host_has_no_network(self):
        assert self._ranked([], None) == []

    def test_default_route_on_excluded_adapter_is_not_added(self):
        """A VPN leg is filtered out of enumeration on purpose; the route
        lookup must not smuggle it back in as the top pick."""
        assert self._ranked(["192.168.1.20"], "10.8.0.6") == ["192.168.1.20"]
