"""The Dashboard's Services section reads each service's record.

A project that asks for Inter-System and dials a peer nobody answers: its
line reads Retrying, with the reason, never the green dot the Dashboard drew
whenever the project enabled it. On a system with Inter-System switched off
for the whole system, the same project's line reads Off, its record naming
that switch.
"""

from __future__ import annotations

from playwright.sync_api import Page, expect

SELECT_TIMEOUT = 15_000
# The first dial of a peer that refuses is the line's first change.
RETRY_TIMEOUT = 30_000

ISC_ASKED_FOR = {
    "isc": {
        "enabled": True,
        "shared_state": ["var.*"],
        "auth_key": "",
        # Nothing listens on the discard port here, so the dial is refused.
        "peers": ["127.0.0.1:9"],
        "allowed_remote_commands": [],
    },
}


def _isc_line(page: Page):
    return page.locator('[data-service="isc"]')


def test_inter_system_reads_retrying_with_its_reason(server_factory, page: Page):
    server = server_factory(project_overrides=ISC_ASKED_FOR)
    page.goto(f"{server.base_url}/programmer/", wait_until="domcontentloaded")
    line = _isc_line(page)
    line.wait_for(state="visible", timeout=SELECT_TIMEOUT)

    expect(line).to_contain_text("Retrying", timeout=RETRY_TIMEOUT)
    expect(line).to_contain_text("127.0.0.1:9")
    expect(line).to_contain_text("1 manual peer · 1 shared pattern")
    expect(line).not_to_contain_text("Running")


def test_inter_system_reads_off_when_the_whole_system_has_it_switched_off(server_factory, page: Page):
    server = server_factory(project_overrides=ISC_ASKED_FOR, system_json={"isc": {"enabled": False}})
    page.goto(f"{server.base_url}/programmer/", wait_until="domcontentloaded")
    line = _isc_line(page)
    line.wait_for(state="visible", timeout=SELECT_TIMEOUT)

    expect(line).to_contain_text("Off")
    expect(line).to_contain_text("switched off for this whole system in system.json")
