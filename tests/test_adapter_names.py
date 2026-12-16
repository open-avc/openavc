"""The name a person sees for a network adapter (Settings > Network).

A Mac calls its Wi-Fi ``en0`` and Linux calls a USB adapter
``enx02000000000a``; System Settings says "Wi-Fi". The pickers and every
sentence about the chosen adapter use the name people see, while the choice
keeps storing and matching the OS name and the MAC.

The service lists, the sysfs tree and the adapters are invented here; nothing
reads this machine's adapters.
"""

from __future__ import annotations

import subprocess

import pytest

from openavc import listen, reach_devices
from openavc.discovery import adapter_names, network_scanner
from tests.test_adapter_inventory_macos import MAC_INTERFACES, SERVICES, _fake_mac


def _services(monkeypatch, stdout: str):
    def run(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, stdout, "")

    monkeypatch.setattr(adapter_names.subprocess, "run", run)


class TestMac:
    def test_each_interface_is_named_as_system_settings_lists_it(self, monkeypatch):
        _services(monkeypatch, SERVICES)
        assert adapter_names.macos_services() == {
            "en6": "Acme USB LAN",
            "en0": "Wi-Fi",
            "bridge0": "Thunderbolt Bridge",
        }

    def test_a_renamed_or_disabled_service_keeps_its_own_name(self, monkeypatch):
        _services(monkeypatch, (
            "An asterisk (*) denotes that a network service is disabled.\n"
            "(1) Office LAN\n(Hardware Port: Acme USB LAN, Device: en6)\n\n"
            "(*) Wi-Fi\n(Hardware Port: Wi-Fi, Device: en0)\n\n"
        ))
        assert adapter_names.labels_for(["en6", "en0"], system="Darwin") == {
            "en6": "Office LAN",
            "en0": "Wi-Fi",
        }

    def test_an_interface_no_service_names_keeps_its_os_name(self, monkeypatch):
        _services(monkeypatch, SERVICES)
        assert adapter_names.labels_for(["en0", "en7"], system="Darwin") == {
            "en0": "Wi-Fi",
            "en7": "en7",
        }

    def test_an_unplugged_adapter_is_still_named_by_its_service(self, monkeypatch):
        _services(monkeypatch, SERVICES)
        assert adapter_names.label_for("en6", system="Darwin") == "Acme USB LAN"

    def test_the_inventory_labels_each_adapter_and_reads_the_list_once(self, monkeypatch):
        calls: list = []
        _fake_mac(monkeypatch, MAC_INTERFACES, calls=calls)
        labels = {a["name"]: a["label"] for a in network_scanner.get_adapter_inventory()}
        assert labels == {"en0": "Wi-Fi", "en6": "Acme USB LAN", "bridge0": "Thunderbolt Bridge"}
        assert len(calls) == 1

    def test_an_unreadable_list_leaves_the_os_names(self, monkeypatch):
        _fake_mac(monkeypatch, MAC_INTERFACES, services=OSError("no networksetup"))
        for adapter in network_scanner.get_adapter_inventory():
            assert adapter["label"] == adapter["name"]


def _sysfs(root, name: str, *, link_type: str = "1", wireless: bool = False, device: bool = True):
    base = root / name
    base.mkdir(parents=True)
    (base / "type").write_text(link_type + "\n", encoding="ascii")
    if wireless:
        (base / "wireless").mkdir()
    if device:
        (base / "device").mkdir()


class TestLinux:
    @pytest.fixture
    def sysfs(self, tmp_path, monkeypatch):
        monkeypatch.setattr(adapter_names, "SYSFS_NET", tmp_path)
        return tmp_path

    def test_wifi_and_ethernet_are_named_by_their_kind(self, sysfs):
        _sysfs(sysfs, "wlp3s0", wireless=True)
        _sysfs(sysfs, "enx02000000000a")
        assert adapter_names.labels_for(["wlp3s0", "enx02000000000a"], system="Linux") == {
            "wlp3s0": "Wi-Fi",
            "enx02000000000a": "Ethernet",
        }

    def test_two_of_a_kind_each_carry_the_os_name(self, sysfs):
        _sysfs(sysfs, "eth0")
        _sysfs(sysfs, "eth1")
        _sysfs(sysfs, "wlan0", wireless=True)
        assert adapter_names.labels_for(["eth0", "eth1", "wlan0"], system="Linux") == {
            "eth0": "Ethernet (eth0)",
            "eth1": "Ethernet (eth1)",
            "wlan0": "Wi-Fi",
        }

    def test_one_with_no_hardware_or_another_link_type_keeps_its_name(self, sysfs):
        _sysfs(sysfs, "veth1", device=False)
        _sysfs(sysfs, "can0", link_type="280")
        assert adapter_names.labels_for(["veth1", "can0", "gone0"], system="Linux") == {
            "veth1": "veth1",
            "can0": "can0",
            "gone0": "gone0",
        }


def test_windows_names_are_already_the_ones_people_see():
    assert adapter_names.labels_for(["Ethernet 2", "Wi-Fi"], system="Windows") == {
        "Ethernet 2": "Ethernet 2",
        "Wi-Fi": "Wi-Fi",
    }


WIFI = listen.Adapter("en0", "aa:00:00:00:00:00", (("192.168.1.228", "192.168.1.0/24"),), label="Wi-Fi")
USB_IDENTITY = {"name": "en9", "mac": "aa:00:00:00:00:09"}


def _named(name: str) -> str:
    return {"en9": "Acme USB LAN"}.get(name, name)


class TestSentences:
    def test_accept_connections_from_says_the_label(self):
        plan = listen.resolve(listen.ListenChoice("adapter", WIFI.identity()), [WIFI])
        assert plan.adapter_name == "Wi-Fi"

    def test_an_unplugged_choice_is_named_by_what_the_system_still_calls_it(self):
        plan = listen.resolve(listen.ListenChoice("adapter", USB_IDENTITY), [WIFI], absent=_named)
        assert plan.adapter_name == "Acme USB LAN"
        assert plan.problem.message == (
            "Not accepting connections from the network: the Acme USB LAN adapter isn't connected."
        )

    def test_with_no_reader_an_unplugged_choice_keeps_its_stored_name(self):
        plan = listen.resolve(listen.ListenChoice("adapter", USB_IDENTITY), [WIFI])
        assert plan.adapter_name == "en9"

    def test_reach_devices_through_says_the_label(self):
        assert reach_devices.resolve(WIFI.identity(), [WIFI]).adapter_name == "Wi-Fi"
        missing = reach_devices.resolve(USB_IDENTITY, [WIFI], absent=_named)
        assert missing.adapter_name == "Acme USB LAN"
        assert not missing.connected

    def test_the_choice_still_stores_and_matches_the_os_name(self):
        assert WIFI.identity() == {"name": "en0", "mac": "aa:00:00:00:00:00"}
        assert listen.match_adapter({"name": "Wi-Fi"}, [WIFI]) is None
        assert listen.match_adapter({"name": "en0"}, [WIFI]) is WIFI


def test_an_inventory_entry_carries_its_label_into_the_adapter():
    entry = {
        "name": "en0", "mac": "aa:00:00:00:00:00", "link": True,
        "addresses": [{"ip": "192.168.1.228", "subnet": "192.168.1.0/24"}],
        "label": "Wi-Fi",
    }
    adapter = listen.Adapter.from_inventory(entry)
    assert adapter.shown_name == "Wi-Fi"
    assert listen.Adapter.from_inventory({**entry, "label": ""}).shown_name == "en0"
