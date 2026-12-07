"""Playwright test for a plugin's required settings on its page.

A plugin can't run until its required settings are filled in, one inside a
group included. Its page in the Programmer says which ones are still unset
by the labels its settings form shows, as soon as it opens, and the line
follows each autosave until every one has a value.

Boots a real ``openavc.main`` subprocess (the ``server_factory`` fixture in
conftest) and drives a real Chromium. An invented plugin ("Acme Relay").
"""

from __future__ import annotations

from playwright.sync_api import Page, expect

EXPECT_TIMEOUT = 15_000
PLUGIN_ID = "e2e_acme_relay"

PLUGIN_SOURCE = f'''\
"""An invented plugin with required settings, one inside a group."""


class AcmeRelayPlugin:
    PLUGIN_INFO = {{
        "id": "{PLUGIN_ID}",
        "name": "Acme Relay",
        "version": "1.0.0",
        "author": "OpenAVC",
        "description": "Needs two settings before it can run.",
        "category": "utility",
        "license": "MIT",
        "platforms": ["all"],
        "capabilities": [],
    }}
    CONFIG_SCHEMA = {{
        "site": {{"type": "string", "label": "Site name", "required": True,
                  "placeholder": "site name here"}},
        "connection": {{
            "type": "group",
            "label": "Connection",
            "fields": {{
                "host": {{"type": "string", "label": "Relay host", "required": True,
                          "placeholder": "relay host here"}},
                "port": {{"type": "integer", "label": "Port", "default": 9000}},
            }},
        }},
    }}

    async def start(self, api):
        self.api = api

    async def stop(self):
        pass
'''


def test_the_page_names_each_unset_required_setting_until_it_is_filled_in(
    server_factory, page: Page,
):
    handle = server_factory(
        project_overrides={"plugins": {PLUGIN_ID: {"enabled": True, "config": {}}}},
        plugins={PLUGIN_ID: {f"{PLUGIN_ID}_plugin.py": PLUGIN_SOURCE}},
    )
    page.set_default_timeout(EXPECT_TIMEOUT)
    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('button[aria-label="Plugins"]').click()
    page.locator('button:has-text("Acme Relay")').first.click()

    needs = page.get_by_role("status").filter(has_text="Needs:")
    expect(needs).to_have_text("Needs: Site name, Relay host")

    page.get_by_placeholder("site name here").fill("Main Hall")
    expect(needs).to_have_text("Needs: Relay host")

    page.get_by_placeholder("relay host here").fill("192.0.2.40")
    expect(needs).to_have_count(0)

    # What the page says comes from the saved settings: it says it again.
    page.reload(wait_until="domcontentloaded")
    page.locator('button[aria-label="Plugins"]').click()
    page.locator('button:has-text("Acme Relay")').first.click()
    expect(page.get_by_placeholder("relay host here")).to_have_value("192.0.2.40")
    expect(page.get_by_role("status").filter(has_text="Needs:")).to_have_count(0)
