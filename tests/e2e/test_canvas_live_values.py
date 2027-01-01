"""The design canvas shows what the devices report, as it is reported.

The canvas is the panel in a frame with no socket, so the values reach it
through the Programmer. A device that answers after the page is drawn, a
reading that moves and a reading that goes away each show on the canvas with
nobody touching the page, and it ends up drawn exactly as the same page opened
fresh.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import FrameLocator, Page, expect  # noqa: E402

RAIL_TIMEOUT = 20_000
XDIST_SPREAD = True
#: A level meter holds its loudest reading for 1.5 seconds; a page just opened has none to hold.
PEAK_FALLS_MS = 1_800

#: It connects at once and says nothing more until it is told to.
AMP = '''
from openavc.drivers.base import BaseDriver


class AcmeAmp(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_amp", "name": "Acme Amp", "manufacturer": "Acme", "category": "audio", "transport": "tcp",
        "commands": {
            "report": {"label": "Report", "params": {"level": {"type": "number"}, "mute": {"type": "boolean"}, "name": {"type": "string"}}},
            "set_level": {"label": "Set level", "params": {"level": {"type": "number", "min": 0, "max": 100}}},
        },
        "state_variables": {
            "level": {"type": "number", "min": 0, "max": 100}, "mute": {"type": "boolean"}, "name": {"type": "string"},
        },
        "config_schema": {},
    }

    async def connect(self):
        self._connected = True
        self.set_state("connected", True)

    async def disconnect(self):
        self._connected = False

    async def send_command(self, command, params=None):
        for key, value in (params or {}).items():
            self.set_state(key, value)
'''

LEVEL = {"source": "state", "key": "device.amp.level"}
SET = {"action": "device.command", "device": "amp", "command": "set_level", "params": {"level": "$value"}}
LIT = {"source": "state", "key": "device.amp.mute", "condition": {"equals": True},
       "style_active": {"bg_color": "#123456"}, "style_inactive": {"bg_color": "#654321"}}
ELEMENTS = [
    {"id": "fader", "type": "fader", "min": 0, "max": 100, "step": 1, "bindings": {"show": {"value": LEVEL}, "do": {"change": [SET]}}},
    {"id": "slider", "type": "slider", "min": 0, "max": 100, "step": 1, "style": {"show_value": True},
     "bindings": {"show": {"value": LEVEL}, "do": {"change": [SET]}}},
    {"id": "gauge", "type": "gauge", "min": 0, "max": 100, "bindings": {"show": {"value": LEVEL}}},
    {"id": "meter", "type": "level_meter", "min": 0, "max": 100, "bindings": {"show": {"value": LEVEL}}},
    {"id": "mute", "type": "button", "label": "Mute", "bindings": {"show": {"look": LIT}}},
    {"id": "name", "type": "label", "text": "Amp", "bindings": {"show": {"label": {"source": "state", "key": "device.amp.name"}}}},
    {"id": "muted", "type": "label", "text": "Muted", "bindings": {"show": {"visible_when": {"key": "device.amp.mute", "operator": "eq", "value": True}}}},
]


def _project() -> dict[str, Any]:
    boxes = {one["id"]: {"x": 2 + 24 * (n % 4), "y": 2 + 48 * (n // 4), "w": 22, "h": 46} for n, one in enumerate(ELEMENTS)}

    def page(id_: str, elements: list[dict[str, Any]], placements: dict[str, Any]) -> dict[str, Any]:
        return {"id": id_, "name": id_.title(), "page_type": "page", "elements": elements,
                "layouts": [{"id": f"{id_}_l", "orientation": "landscape", "primary": True, "placements": placements}]}

    return {
        "openavc_version": "0.19.0",
        "devices": [{"id": "amp", "driver": "acme_amp", "name": "Amp", "config": {}, "enabled": True}],
        "ui": {"settings": {"theme_id": "dark-default"}, "master_elements": [], "page_groups": [],
               "pages": [page("main", ELEMENTS, boxes), page("other", [], {})]},
    }


@pytest.fixture
def server(server_factory):
    return server_factory(project_overrides=_project(), drivers={"acme_amp.py": AMP})


def _report(page: Page, server, **values: Any) -> None:
    said = page.request.post(f"{server.base_url}/api/devices/amp/command", data={"command": "report", "params": values})
    assert said.ok, said.text()


def _open_builder(page: Page, server) -> FrameLocator:
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{server.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('nav button[aria-label="UI Builder"]').click(timeout=RAIL_TIMEOUT)
    canvas = page.frame_locator("iframe").first
    expect(canvas.locator('[data-element-id="name"]')).to_have_text("Amp", timeout=RAIL_TIMEOUT)
    return canvas


def _drawn(canvas: FrameLocator) -> dict[str, str]:
    """Each control as it stands on the canvas."""
    return {one["id"]: canvas.locator(f'[data-element-id="{one["id"]}"]').evaluate("(el) => el.outerHTML") for one in ELEMENTS}


def _is_as_opened_fresh(page: Page, canvas: FrameLocator) -> None:
    """What is on the canvas is what the same page shows when it is left and opened again."""
    page.wait_for_timeout(PEAK_FALLS_MS)
    followed = _drawn(canvas)
    page.get_by_text("Other", exact=True).first.click()
    expect(canvas.locator('[data-element-id="name"]')).to_have_count(0)
    page.get_by_text("Main", exact=True).first.click()
    expect(canvas.locator('[data-element-id="name"]')).to_have_count(1)
    page.wait_for_timeout(500)
    assert followed == _drawn(canvas)


def test_a_device_that_answers_after_the_page_is_drawn_fills_it_in(server, page: Page) -> None:
    canvas = _open_builder(page, server)
    name, mute, muted = (canvas.locator(f'[data-element-id="{one}"]') for one in ("name", "mute", "muted"))
    fader = canvas.locator('[data-element-id="fader"]')
    expect(muted).to_be_hidden()

    _report(page, server, level=80, mute=True, name="Stage left")
    expect(name).to_have_text("Stage left")
    expect(mute).to_have_css("background-color", "rgb(18, 52, 86)")
    expect(muted).to_be_visible()
    expect(fader).to_contain_text("80")
    _is_as_opened_fresh(page, canvas)

    # ...and it keeps following, on the page opened again.
    _report(page, server, level=20, mute=False, name="Stage right")
    expect(name).to_have_text("Stage right")
    expect(mute).to_have_css("background-color", "rgb(101, 67, 33)")
    expect(muted).to_be_hidden()
    expect(fader).to_contain_text("20")
    _is_as_opened_fresh(page, canvas)


def test_a_device_taken_away_leaves_the_canvas_as_a_page_without_it(server, page: Page) -> None:
    canvas = _open_builder(page, server)
    _report(page, server, level=80, mute=True, name="Stage left")
    expect(canvas.locator('[data-element-id="name"]')).to_have_text("Stage left")

    gone = page.request.delete(f"{server.base_url}/api/devices/amp")
    assert gone.ok, gone.text()
    expect(canvas.locator('[data-element-id="muted"]')).to_be_hidden()
    _is_as_opened_fresh(page, canvas)


def test_words_being_typed_on_the_canvas_are_left_alone(server, page: Page) -> None:
    canvas = _open_builder(page, server)
    page.locator('[data-canvas-element="mute"]').dblclick()
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type("Quiet")
    _report(page, server, level=80, mute=True, name="Stage left")
    expect(canvas.locator('[data-element-id="name"]')).to_have_text("Stage left")
    page.keyboard.type(" please")
    page.keyboard.press("Enter")
    expect(canvas.locator('[data-element-id="mute"]')).to_have_text("Quiet please")
    expect(canvas.locator('[data-element-id="mute"]')).to_have_css("background-color", "rgb(18, 52, 86)")
