"""A navigation tap in Programmer Preview completes one server round trip.

The panel used to navigate locally and then repeat the move when its WebSocket
reply arrived. Overlay counts and Back history expose what ordinary page changes
hide. This runs against the actual server, not a socket stub that discards replies.
"""

from playwright.sync_api import expect


def _page(page_id, elements, page_type="page"):
    return {
        "id": page_id, "name": page_id.title(), "page_type": page_type,
        "elements": elements,
        "layouts": [{
            "id": "landscape", "orientation": "landscape", "primary": True,
            "placements": {
                element["id"]: {"x": 10, "y": 10 + index * 25, "w": 60, "h": 20}
                for index, element in enumerate(elements)
            }, "hidden": [],
        }],
        "overlay": {"width": 60, "height": 60, "dismiss_on_backdrop": True},
    }


def _nav(element_id, label, target):
    return {"id": element_id, "type": "page_nav", "label": label, "target_page": target}


def test_preview_navigation_opens_and_dismisses_once(server_factory, page):
    handle = server_factory(project_overrides={
        "openavc_version": "0.13.0",
        "ui": {"settings": {}, "master_elements": [], "pages": [
            _page("main", [_nav("details_nav", "Details", "details")]),
            _page("details", [
                _nav("help_nav", "Help", "help"),
                _nav("previous_nav", "Previous", "$back"),
            ]),
            _page("help", [_nav("close_nav", "Close", "$back")], "overlay"),
        ]},
    })
    page.goto(f"{handle.base_url}/programmer/#ui-builder")
    page.get_by_role("button", name="Preview", exact=True).click()
    panel = page.frame_locator("iframe")
    panel.get_by_role("button", name="Navigate to Details", exact=True).click()
    panel.get_by_role("button", name="Navigate to Help", exact=True).click()
    expect(panel.locator(".panel-overlay")).to_have_count(1)
    panel.get_by_role("button", name="Navigate to Close", exact=True).click()
    expect(panel.locator(".panel-overlay")).to_have_count(0)
    expect(panel.get_by_role("button", name="Navigate to Help", exact=True)).to_be_visible()
    panel.get_by_role("button", name="Navigate to Previous", exact=True).click()
    expect(panel.get_by_role("button", name="Navigate to Details", exact=True)).to_be_visible()


def test_a_page_change_the_builder_follows_moves_the_preview_without_loading_it_again(server_factory, page):
    """A press whose action moves every panel moves the Builder's page too.
    The panel in Preview moves as a panel on the wall does; loading it again
    at the new page would drop a dialog open on it or a control being held."""
    go = {"id": "go", "type": "button", "label": "Go",
          "bindings": {"do": {"press": [{"action": "ui.navigate", "page": "other"}]}}}
    back = {"id": "back", "type": "button", "label": "Back", "bindings": {}}
    handle = server_factory(project_overrides={
        "openavc_version": "0.19.0",
        "ui": {"settings": {"theme_id": "dark-default"}, "master_elements": [], "page_groups": [], "pages": [
            {"id": "main", "name": "Main", "page_type": "page", "elements": [go],
             "layouts": [{"id": "d", "placements": {"go": {"x": 5, "y": 10, "w": 30, "h": 20}}}]},
            {"id": "other", "name": "Other", "page_type": "page", "elements": [back],
             "layouts": [{"id": "d", "placements": {"back": {"x": 5, "y": 10, "w": 30, "h": 20}}}]},
        ]},
    })
    page.goto(f"{handle.base_url}/programmer/#ui-builder")
    page.get_by_role("button", name="Preview", exact=True).click()
    preview = page.frame_locator("iframe")
    expect(preview.locator('[data-element-id="go"]')).to_be_visible()
    page.locator("iframe").element_handle().content_frame().evaluate("() => { window.__loadedOnce = true; }")

    preview.locator('[data-element-id="go"]').click()
    expect(preview.locator('[data-element-id="back"]')).to_be_visible()
    # The Builder followed the page change...
    expect(page.locator("iframe")).to_have_attribute("title", "Panel page other")
    # ...and the panel in Preview is still the one that was loaded.
    assert page.locator("iframe").element_handle().content_frame().evaluate("() => window.__loadedOnce === true")
