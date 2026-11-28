"""The Theme Studio as an integrator meets it, in a real browser.

The Studio edits a theme and shows it on a gallery of one of every control,
drawn by the real panel in an iframe from the gallery's own demo state. Three
things are only true once the panel has drawn and the Builder has rendered:

* the gallery's matrix lights a route on each destination, in the theme's
  active crosspoint colour, so that colour can be judged;
* the Elements section names each control type as the rest of the Builder
  does (a container is "Container");
* the project's own accent and font, which the panel paints over the theme,
  are named in the banner above the editor, and its Clear takes them off the
  project.

Every theme setting here is invented. This tests a platform capability.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Page, expect  # noqa: E402

RAIL_TIMEOUT = 20_000

# Every test boots its own server on a free port and opens its own page: a
# parallel run spreads them (tests/conftest.py).
XDIST_SPREAD = True

ACCENT = "#ff5722"
FONT = "monospace"


def _project() -> dict[str, Any]:
    return {
        "openavc_version": "0.13.0", "devices": [],
        "ui": {
            "settings": {"theme_id": "dark-default", "accent_color": ACCENT, "font_family": FONT},
            "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": [{"id": "d", "placements": {}}], "elements": [],
            }],
        },
    }


@pytest.fixture
def studio(server_factory, page: Page) -> tuple[Page, str]:
    handle = server_factory(project_overrides=_project())
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    page.evaluate("""() => document.querySelector('nav button[aria-label="UI Builder"]')?.click()""")
    opener = page.get_by_title("Open Theme Studio")
    opener.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    opener.click()
    page.get_by_text("Live preview: element gallery (one of every type)").wait_for(timeout=RAIL_TIMEOUT)
    return page, handle.base_url


def _gallery(page: Page):
    return page.frame_locator('iframe[src*="page=_studio_gallery"]')


def test_the_gallery_matrix_lights_a_route_on_each_destination(studio):
    page, _ = studio
    lit = _gallery(page).locator(".matrix-crosspoint.active")
    expect(lit).to_have_count(3, timeout=RAIL_TIMEOUT)
    labels = sorted(lit.nth(i).get_attribute("aria-label") or "" for i in range(3))
    # Source and destination by number: Main (1) from Cam 1, Conf (2) from PC, Stream (3) from Doc.
    assert labels == ["Active: 1 to 1", "Active: 2 to 2", "Active: 3 to 3"]
    unlit = _gallery(page).locator(".matrix-crosspoint:not(.active)").first
    lit_colour = lit.first.evaluate("el => getComputedStyle(el).backgroundColor")
    assert lit_colour != unlit.evaluate("el => getComputedStyle(el).backgroundColor")


def test_the_gallery_controls_show_their_demo_values(studio):
    page, _ = studio
    gallery = _gallery(page)
    expect(gallery.locator('[data-role="gauge-value"]')).to_have_text("72%", timeout=RAIL_TIMEOUT)
    # Each LED is lit in the theme colour it demonstrates, not its grey for no value.
    lit = gallery.locator(".led-dot").first.evaluate("el => getComputedStyle(el).backgroundColor")
    assert lit not in ("rgb(158, 158, 158)", "", "rgba(0, 0, 0, 0)")


def test_the_elements_section_names_a_container_as_the_builder_does(studio):
    page, _ = studio
    # The sections are drawn once the theme has loaded, after the preview's caption.
    expect(page.locator("details > summary", has_text="Button").first).to_be_visible(timeout=RAIL_TIMEOUT)
    names = page.locator("details > summary").all_inner_texts()
    assert "Container" in names
    assert "Group" not in names


def test_the_banner_names_the_project_accent_and_font_and_clear_takes_them_off(studio):
    page, base_url = studio
    banner = page.get_by_text("applied on top of this theme:").locator("..")
    expect(banner).to_contain_text("2 project overrides", timeout=RAIL_TIMEOUT)
    expect(banner.locator("code")).to_have_text("accent, font_family")
    page.get_by_role("button", name="Clear overrides").click()
    expect(page.get_by_text("applied on top of this theme:")).to_have_count(0)

    def saved_settings() -> dict[str, Any]:
        return page.request.get(f"{base_url}/api/project").json()["ui"]["settings"]

    for _ in range(50):
        settings = saved_settings()
        if settings.get("accent_color") == "":
            break
        page.wait_for_timeout(200)
    assert (settings.get("accent_color"), settings.get("font_family")) == ("", "")
    assert settings.get("theme_id") == "dark-default"


LOOK = {
    "id": "studio-look", "name": "Studio look", "version": "1.0.0",
    "variables": {"panel_bg": "#102030", "accent": "#e91e63"},
}


def test_delete_switches_the_project_off_the_theme_then_deletes_it(server_factory, page: Page):
    """The server keeps a theme the running project draws, and the Studio
    edits the theme the project draws: its Delete moves the project to the
    default theme and saves it before the file goes, so the delete is taken."""
    project = _project()
    project["ui"]["settings"] = {"theme_id": "studio-look"}
    handle = server_factory(project_overrides=project)
    base = handle.base_url
    assert page.request.post(f"{base}/api/themes", data=LOOK).ok
    refused = page.request.delete(f"{base}/api/themes/studio-look")
    assert refused.status == 409
    assert refused.json()["code"] == "theme_in_use"

    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{base}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    page.evaluate("""() => document.querySelector('nav button[aria-label="UI Builder"]')?.click()""")
    page.get_by_title("Open Theme Studio").click(timeout=RAIL_TIMEOUT)
    page.get_by_role("button", name="Delete", exact=True).click(timeout=RAIL_TIMEOUT)
    question = page.get_by_role("alertdialog")
    expect(question).to_contain_text("The project switches to Dark Default.")
    question.get_by_role("button", name="Delete", exact=True).click()

    expect(page.get_by_text('Deleted "Studio look"')).to_be_visible(timeout=RAIL_TIMEOUT)
    assert page.request.get(f"{base}/api/themes/studio-look").status == 404
    assert page.request.get(f"{base}/api/project").json()["ui"]["settings"]["theme_id"] == "dark-default"
