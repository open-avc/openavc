"""Playwright tests for a plugin's Uninstall on its page in the Programmer.

Whether a plugin may be uninstalled is the server's answer. Its page holds
Uninstall back with the server's own sentence while the project has the
plugin enabled or a device uses one of its drivers, and says it on a click;
once the reason is gone the same button asks "Uninstall this plugin?" and
uninstalls. A plugin that is for another platform cannot run here, and its
page still offers Disable and Uninstall.

Boots a real ``openavc.main`` subprocess (the ``server_factory`` fixture in
conftest) and drives a real Chromium. Invented plugins and an invented
driver throughout.
"""

from __future__ import annotations

import json
import urllib.request

from playwright.sync_api import Page, expect

EXPECT_TIMEOUT = 15_000
PLUGIN_ID = "e2e_acme_widget"
DRIVER_ID = "e2e_acme_widget_display"
MAY_GO = "Removes the plugin files. You can reinstall from Browse."
DISABLE_FIRST = "Disable it before uninstalling."


def _source(platforms: list[str]) -> str:
    return f'''\
"""An invented plugin."""


class AcmeWidgetPlugin:
    PLUGIN_INFO = {{
        "id": "{PLUGIN_ID}",
        "name": "Acme Widget",
        "version": "1.0.0",
        "author": "OpenAVC",
        "description": "An invented plugin.",
        "category": "utility",
        "license": "MIT",
        "platforms": {platforms!r},
        "capabilities": [],
    }}

    async def start(self, api):
        self.api = api

    async def stop(self):
        pass
'''


DRIVER = f"""\
id: {DRIVER_ID}
name: Acme Widget Display
manufacturer: Acme
category: utility
version: 1.0.0
transport: tcp
commands:
  power_on:
    send: "PWR ON\\r"
"""


def _files(platforms: list[str] | None = None, *, driver: bool = False) -> dict[str, dict[str, str]]:
    files = {f"{PLUGIN_ID}_plugin.py": _source(platforms or ["all"])}
    if driver:
        files[f"drivers/{DRIVER_ID}.avcdriver"] = DRIVER
    return {PLUGIN_ID: files}


def _open_page(page: Page, base_url: str) -> None:
    page.set_default_timeout(EXPECT_TIMEOUT)
    page.goto(f"{base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('button[aria-label="Plugins"]').click()
    page.locator('button:has-text("Acme Widget")').first.click()


def _installed(base_url: str) -> list[str]:
    with urllib.request.urlopen(f"{base_url}/api/plugins", timeout=10) as reply:
        return [plugin["plugin_id"] for plugin in json.load(reply)["plugins"]]


def _uninstall_from_the_confirm(page: Page, base_url: str) -> None:
    uninstall = page.get_by_role("button", name="Uninstall", exact=True)
    expect(uninstall).to_have_attribute("title", MAY_GO)
    uninstall.click()
    expect(page.get_by_text("Uninstall this plugin?")).to_be_visible()
    assert PLUGIN_ID in _installed(base_url)
    page.get_by_role("button", name="Yes, Uninstall").click()
    expect(page.locator('button:has-text("Acme Widget")')).to_have_count(0)
    assert PLUGIN_ID not in _installed(base_url)


def test_uninstall_is_held_back_until_the_plugin_is_disabled(server_factory, page: Page):
    handle = server_factory(
        project_overrides={"plugins": {PLUGIN_ID: {"enabled": True, "config": {}}}},
        plugins=_files(),
    )
    _open_page(page, handle.base_url)
    uninstall = page.get_by_role("button", name="Uninstall", exact=True)
    expect(uninstall).to_have_attribute("title", f"Plugin '{PLUGIN_ID}' is currently enabled in the project. {DISABLE_FIRST}")

    uninstall.click()

    expect(page.get_by_role("alert")).to_contain_text(DISABLE_FIRST)
    expect(page.get_by_text("Uninstall this plugin?")).to_have_count(0)
    assert PLUGIN_ID in _installed(handle.base_url)

    page.get_by_role("button", name="Disable", exact=True).click()

    # What it said was about the plugin while it was enabled.
    expect(page.get_by_role("alert")).to_have_count(0)
    _uninstall_from_the_confirm(page, handle.base_url)


def test_a_plugin_whose_driver_a_device_uses_names_the_device(server_factory, page: Page):
    handle = server_factory(
        project_overrides={
            "devices": [{
                "id": "hall", "driver": DRIVER_ID, "name": "Hall Display", "config": {},
                "enabled": False, "pending_settings": {}, "child_entities": {},
            }],
        },
        plugins=_files(driver=True),
    )
    _open_page(page, handle.base_url)
    sentence = (
        "Hall Display uses a driver that is part of this plugin. "
        "Open the device and choose another driver, or delete it, first."
    )
    uninstall = page.get_by_role("button", name="Uninstall", exact=True)
    expect(uninstall).to_have_attribute("title", sentence)

    uninstall.click()

    expect(page.get_by_role("alert")).to_contain_text(sentence)
    expect(page.get_by_text("Uninstall this plugin?")).to_have_count(0)
    assert PLUGIN_ID in _installed(handle.base_url)


def test_a_plugin_for_another_platform_is_disabled_and_uninstalled_from_its_page(server_factory, page: Page):
    handle = server_factory(
        project_overrides={"plugins": {PLUGIN_ID: {"enabled": True, "config": {}}}},
        plugins=_files(["no_such_platform"]),
    )
    _open_page(page, handle.base_url)
    expect(page.get_by_text("Platform Incompatible")).to_be_visible()
    expect(page.get_by_role("button", name="Enable", exact=True)).to_have_count(0)

    page.get_by_role("button", name="Uninstall", exact=True).click()
    expect(page.get_by_role("alert")).to_contain_text(DISABLE_FIRST)

    page.get_by_role("button", name="Disable", exact=True).click()

    expect(page.get_by_role("button", name="Disable", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Enable", exact=True)).to_have_count(0)
    _uninstall_from_the_confirm(page, handle.base_url)


def _list_it_in_the_catalog(page: Page) -> None:
    """Browse's cards come from the plugin catalogs, which the server
    fetches from the internet: answer those requests here, the catalog that
    lists the invented plugin and the updates read from it (none). Everything
    about the installed plugin (the installed list, the uninstall) is still
    the real server's."""
    listing = {
        "plugins": [{
            "id": PLUGIN_ID, "name": "Acme Widget", "catalog": "community", "catalog_name": "Community",
            "file": f"utility/{PLUGIN_ID}", "file_url": f"https://example.invalid/utility/{PLUGIN_ID}",
            "format": "directory", "category": "utility", "version": "1.0.0", "author": "OpenAVC",
            "license": "MIT", "platforms": ["all"], "capabilities": [], "verified": False,
            "description": "An invented plugin.",
        }],
        "catalogs": [{"id": "community", "name": "Community", "description": "", "error": None}],
        "error": None,
    }
    page.route("**/api/plugins/browse*", lambda route: route.fulfill(json=listing))
    page.route("**/api/plugins/updates*", lambda route: route.fulfill(json={"updates": [], "error": None}))


def test_a_browse_card_holds_uninstall_back_and_asks_before_it_uninstalls(server_factory, page: Page):
    handle = server_factory(
        project_overrides={"plugins": {PLUGIN_ID: {"enabled": True, "config": {}}}},
        plugins=_files(),
    )
    _list_it_in_the_catalog(page)
    _open_page(page, handle.base_url)
    page.get_by_role("button", name="Browse", exact=True).click()
    expect(page.locator("span").filter(has_text="Installed")).to_be_visible()
    uninstall = page.get_by_role("button", name="Uninstall", exact=True)
    sentence = f"Plugin '{PLUGIN_ID}' is currently enabled in the project. {DISABLE_FIRST}"
    expect(uninstall).to_have_attribute("title", sentence)

    uninstall.click()

    expect(page.get_by_text(sentence)).to_be_visible()
    expect(page.get_by_text("Uninstall this plugin?")).to_have_count(0)
    assert PLUGIN_ID in _installed(handle.base_url)

    page.get_by_role("button", name="Installed", exact=True).click()
    page.get_by_role("button", name="Disable", exact=True).click()
    expect(page.get_by_role("button", name="Enable", exact=True)).to_be_visible()
    page.get_by_role("button", name="Browse", exact=True).click()

    uninstall = page.get_by_role("button", name="Uninstall", exact=True)
    expect(uninstall).to_have_attribute("title", "Uninstall")
    uninstall.click()
    expect(page.get_by_text("Uninstall this plugin?")).to_be_visible()
    assert PLUGIN_ID in _installed(handle.base_url)
    page.get_by_role("button", name="Yes, Uninstall").click()

    expect(page.get_by_role("button", name="Install", exact=True)).to_be_visible()
    assert PLUGIN_ID not in _installed(handle.base_url)
