"""An address set from another computer, walked in a real browser: Settings
says the device goes back unless the Programmer is opened, says where to go
while the change is made, and keeps the address once this page is heard again.

The host's network is a stand-in loaded through ``network.backend_module``, as
in ``test_setup_screen_network.py``; it takes a few seconds over a change, the
way a real one does. The page is opened at this computer's network address,
since at the device's own screen going back is not offered.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from tests import gates
from tests.e2e.test_panel_approval import _lan_address

EXPECT_TIMEOUT = 15_000

_BACKEND = '''
import asyncio

from openavc.system.network import NetworkBackend

_CONFIG = {"method": "manual", "addresses": ["192.168.1.20/24"], "gateway": "192.168.1.1", "dns": []}


class _Backend(NetworkBackend):
    name = "stand-in"
    can_restore_ipv4 = True

    def __init__(self):
        self.config = dict(_CONFIG)

    async def get_status(self):
        return {
            "backend": self.name, "hostname": "acme-room",
            "capabilities": {"ipv4": True, "wifi": False, "hostname": False, "ipv4_apply": "live"},
            "interfaces": [{
                "device": "eth0", "type": "ethernet", "state": "connected",
                "connection": "Wired connection 1", "mac": None,
                "ip4": {"addresses": self.config["addresses"], "gateway": "192.168.1.1", "dns": []},
                "config": self.config,
            }],
        }

    async def ipv4_config(self, connection):
        return dict(self.config)

    async def set_ipv4(self, connection, method, address=None, gateway=None, dns=None):
        await asyncio.sleep(4)
        self.config = {"method": method, "addresses": [address], "gateway": gateway, "dns": dns}
        return {"ok": True, "rolled_back": False}


def create_backend():
    return _Backend()
'''


@pytest.fixture
def server(server_factory, tmp_path: Path):
    address = _lan_address()
    if address is None:
        gates.skip_or_fail(gates.E2E, "this host has no network address to bind")
    folder = tmp_path / "host-net"
    folder.mkdir()
    (folder / "address_goes_back_net.py").write_text(_BACKEND, encoding="utf-8")
    return server_factory(
        bind=address,
        system_json={"network": {"backend_module": "address_goes_back_net"}},
        env={"PYTHONPATH": str(folder), "OPENAVC_ALLOW_ANONYMOUS": "true"},
    )


def _wait_for_file(page: Page, path: Path) -> None:
    """The page says the address is changing as it asks for the change; the
    server writes the file once it has heard."""
    deadline = time.monotonic() + EXPECT_TIMEOUT / 1000
    while not path.exists() and time.monotonic() < deadline:
        page.wait_for_timeout(50)


def test_an_address_is_kept_once_the_programmer_is_heard_after_the_change(server, page: Page) -> None:
    marker = server.data_dir / "network-safety-net.json"
    page.goto(f"{server.base_url}/programmer/#settings")
    address = page.get_by_placeholder("192.168.1.50/24")
    expect(address).to_have_value("192.168.1.20/24", timeout=EXPECT_TIMEOUT)
    address.fill("192.168.1.60/24")
    page.get_by_role("button", name="Apply to eth0").click()

    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_contain_text(
        "If nobody opens the Programmer at the new address within 10 minutes, "
        "the device goes back to its current settings."
    )
    expect(dialog.get_by_role("checkbox")).not_to_be_checked()
    dialog.get_by_role("button", name="Apply", exact=True).click()

    moving = page.get_by_test_id("address-moving")
    expect(moving).to_contain_text("eth0 is changing to 192.168.1.60.")
    expect(moving.get_by_role("link", name="Open the Programmer at 192.168.1.60")).to_be_visible()
    _wait_for_file(page, marker)
    assert json.loads(marker.read_text(encoding="utf-8"))["previous"]["addresses"] == ["192.168.1.20/24"]

    expect(page.get_by_test_id("address-notice")).to_contain_text(
        "Kept: this device's address is 192.168.1.60.", timeout=EXPECT_TIMEOUT
    )
    expect(moving).to_have_count(0)
    assert not marker.exists()
