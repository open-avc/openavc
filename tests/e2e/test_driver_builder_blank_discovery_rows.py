"""Playwright test for a fingerprint row added on the Driver Builder's
Discovery tab and left empty.

The discovery reader refuses an empty mDNS service or SSDP device type, so a
save with such a row used to be refused ("discovery.mdns service must be a
non-empty string"). A row with nothing written in it is now left out of the
save, and the driver saves with the rest of its block as it was.

Boots a real ``openavc.main`` subprocess (the ``openavc_server`` fixture in
conftest) and drives a real Chromium. Invented device ("Acme").
"""

from __future__ import annotations

import time

import yaml
from playwright.sync_api import Page, expect

SELECT_TIMEOUT = 15_000
EXPECT_TIMEOUT = 10_000

DRIVER_NAME = "E2E Blank Discovery Rows Driver"
DRIVER_ID = "e2e_blank_discovery_rows"


def _definition() -> dict:
    return {
        "id": DRIVER_ID,
        "name": DRIVER_NAME,
        "manufacturer": "Acme",
        "category": "display",
        "version": "1.0.0",
        "transport": "tcp",
        "delimiter": "\\r",
        "default_config": {"host": "", "port": 23},
        "commands": {"power_on": {"label": "On", "send": "PWR ON\\r"}},
        "discovery": {"mdns": ["_acmewidget._tcp.local."]},
    }


def _stored(handle) -> dict:
    path = handle.data_dir / "driver_repo" / f"{DRIVER_ID}.avcdriver"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _stored_when(handle, done) -> dict:
    deadline = time.monotonic() + 10.0
    stored = _stored(handle)
    while not done(stored) and time.monotonic() < deadline:
        time.sleep(0.1)
        stored = _stored(handle)
    return stored


def test_a_fingerprint_row_left_empty_is_left_out_of_the_save(openavc_server, page: Page):
    handle = openavc_server
    page.set_default_timeout(SELECT_TIMEOUT)
    created = page.request.post(f"{handle.base_url}/api/driver-definitions", data=_definition())
    assert created.ok, created.text()

    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('button[aria-label="Devices"]').wait_for(state="visible", timeout=SELECT_TIMEOUT)
    page.locator('button[aria-label="Devices"]').click()
    page.get_by_role("tab", name="Drivers").click()
    page.get_by_role("button", name="Create", exact=True).click()
    page.locator(f'button:has-text("{DRIVER_NAME}")').first.click()
    expect(page.get_by_role("heading", name=DRIVER_NAME)).to_be_visible(timeout=EXPECT_TIMEOUT)

    # An edit the save must carry, so the file shows the save landed.
    page.get_by_placeholder("e.g., Extron SW4 HD 4K").fill("Renamed Widget")
    page.get_by_role("button", name="Discovery", exact=True).click()
    page.get_by_role("button", name="Add mDNS service").click()
    page.get_by_role("button", name="Add SSDP type").click()
    page.get_by_role("button", name="Save", exact=True).click()

    stored = _stored_when(handle, lambda d: d["name"] == "Renamed Widget")
    assert stored["name"] == "Renamed Widget"
    assert stored["discovery"] == {"mdns": ["_acmewidget._tcp.local."]}
    expect(page.get_by_text("The driver was not saved")).to_have_count(0)
    expect(page.get_by_text("must be a non-empty string")).to_have_count(0)
