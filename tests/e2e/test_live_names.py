"""A control that shows the name its device has for something, by itself.

The switcher here is invented. It takes a name for each of its sources, and
can be told to drop off for a moment, so a rename made on the equipment and a
cable pulled out are both things a test can do while a panel is open.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Locator, Page, expect  # noqa: E402

RAIL_TIMEOUT = 20_000
XDIST_SPREAD = True

SWITCH = '''
import asyncio

from openavc.drivers.base import BaseDriver

AWAY = 3.0
SOURCE = {"type": "child_id", "child_type": "input", "required": True}


class AcmeSwitch(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_switch", "name": "Acme Switch", "manufacturer": "Acme", "category": "switcher", "transport": "tcp",
        "commands": {
            "route": {"label": "Route", "params": {"input": SOURCE}},
            "rename": {"label": "Rename", "params": {"input": SOURCE, "name": {"type": "string"}}},
            "drop": {"label": "Drop", "params": {}},
        },
        "state_variables": {"source": {"type": "integer"}}, "config_schema": {},
        "child_entity_types": {"input": {
            "label": "Source", "id_format": {"type": "integer", "min": 1, "max": 8, "pad_width": 3}, "label_field": "name",
            "state_variables": {"name": {"type": "string"}},
        }},
    }

    async def connect(self):
        self._connected = True
        self.set_state("connected", True)
        for number in (1, 2, 3):
            self.register_child("input", number, initial_state={"name": f"Source {number:03d}", "online": True})

    async def disconnect(self):
        self._connected = False

    async def send_command(self, command, params=None):
        if command == "rename":
            self.set_child_state("input", int(params["input"]), "name", params["name"])
        elif command == "drop":
            self.set_state("connected", False)
            self._back = asyncio.get_running_loop().call_later(AWAY, self.set_state, "connected", True)
        else:
            self.set_state("source", int(params["input"]))
'''

ONE = "device.switch.input.001.name"
LIVE = {"label": {"source": "state", "key": ONE}}
TYPES = (
    "button", "label", "slider", "fader", "select", "status_led", "gauge", "level_meter", "list", "matrix", "text_input",
    "page_nav", "camera_preset", "keypad", "color_picker", "group",
)


def _route(source: Any) -> dict[str, Any]:
    return {"action": "device.command", "device": "switch", "command": "route", "params": {"input": source}}


def _project(elements: list[dict[str, Any]], across: int = 4) -> dict[str, Any]:
    wide, tall = 96 // across, 96 // (-(-len(elements) // across))
    boxes = {
        one["id"]: {"x": 2 + wide * (n % across), "y": 2 + tall * (n // across), "w": wide - 2, "h": tall - 2}
        for n, one in enumerate(elements)
    }
    return {
        "openavc_version": "0.19.0",
        "devices": [{"id": "switch", "driver": "acme_switch", "name": "Switch", "config": {}, "enabled": True}],
        "ui": {"settings": {"theme_id": "dark-default"}, "master_elements": [], "page_groups": [], "pages": [{
            "id": "main", "name": "Main", "page_type": "page", "elements": elements,
            "layouts": [{"id": "d", "orientation": "landscape", "primary": True, "placements": boxes}],
        }]},
    }


def _tell(page: Page, server, command: str, **params: Any) -> None:
    said = page.request.post(f"{server.base_url}/api/devices/switch/command", data={"command": command, "params": params})
    assert said.ok, said.text()


def _wait_until_connected(page: Page, server, connected: bool) -> None:
    for _ in range(60):
        if page.request.get(f"{server.base_url}/api/state").json()["state"]["device.switch.connected"] is connected:
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"the switch never read connected: {connected}")


@pytest.fixture
def started(server_factory):
    return lambda elements, **how: server_factory(project_overrides=_project(elements, **how), drivers={"acme_switch.py": SWITCH})


def _panel(page: Page, server) -> Page:
    panel = page.context.new_page()
    panel.set_viewport_size({"width": 1280, "height": 800})
    panel.goto(f"{server.base_url}/panel/")
    return panel


def test_every_kind_of_control_follows_the_name_and_keeps_it_while_the_device_is_away(started, page: Page) -> None:
    elements = [
        {"id": type_, "type": type_, "text" if type_ == "label" else "label": "Written", "target_page": "main",
         "options": [{"label": "A", "value": "1"}], "bindings": {"show": LIVE}} for type_ in TYPES
    ]
    server = started(elements)
    panel = _panel(page, server)

    def all_say(words: str) -> None:
        for type_ in TYPES:
            on = panel.locator(f'[data-element-id="{type_}"]')
            expect(on, type_).to_contain_text(words)
            if words != "Written":
                expect(on, type_).not_to_contain_text("Written")

    all_say("Written")  # it has only its type and number yet
    _tell(page, server, "rename", input=1, name="Laptop")
    all_say("Laptop")
    _tell(page, server, "rename", input=1, name="Lectern PC")
    all_say("Lectern PC")
    _tell(page, server, "drop")
    _wait_until_connected(page, server, False)
    panel.wait_for_timeout(300)
    all_say("Lectern PC")
    _wait_until_connected(page, server, True)
    _tell(page, server, "rename", input=1, name="Source 001")
    all_say("Written")


# --- Setting one up ---


def _builder(page: Page, server, pick: str) -> Locator:
    """The Builder with a control picked; the canvas it is drawn on."""
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{server.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('nav button[aria-label="UI Builder"]').click(timeout=RAIL_TIMEOUT)
    page.locator(f'[data-canvas-element="{pick}"]').click(timeout=RAIL_TIMEOUT)
    return page.frame_locator("iframe").first.locator(f'[data-element-id="{pick}"]')


def _offered(page: Page, nth: int = 0) -> list[str]:
    """What is offered, once the platform has said."""
    page.get_by_test_id("live-name").nth(nth).click()
    expect(page.get_by_text("This control", exact=True)).to_be_visible()
    return page.get_by_role("listbox").get_by_role("option").all_inner_texts()


def test_a_button_is_given_the_name_of_what_it_sends(started, page: Page) -> None:
    server = started([{"id": "go", "type": "button", "label": "Source 1", "bindings": {"do": {"press": [_route(1)]}}}], across=2)
    panel = _panel(page, server)
    _tell(page, server, "rename", input=1, name="Laptop")
    canvas = _builder(page, server, "go")
    expect(canvas).to_have_text("Source 1")

    assert _offered(page) == ["Off", "Laptop (Source 001)", "Another value\u2026"]
    page.get_by_role("option", name="Laptop").click()
    expect(page.get_by_text("The name in Switch. The label is shown until it has one.")).to_be_visible()
    expect(canvas).to_have_text("Laptop")
    button = panel.locator('[data-element-id="go"]')
    expect(button).to_have_text("Laptop")  # saved by itself, and on the panel
    _tell(page, server, "rename", input=1, name="Camera")
    expect(button).to_have_text("Camera")
    expect(page.get_by_test_id("live-name")).to_have_text("Camera (Source 001)")

    page.get_by_test_id("live-name").click()
    page.get_by_role("option", name="Off", exact=True).click()
    expect(canvas).to_have_text("Source 1")
    expect(button).to_have_text("Source 1")


def test_a_dropdowns_options_are_all_given_their_names_at_once(started, page: Page) -> None:
    options = [{"label": "First", "value": "1"}, {"label": "Second", "value": "2"}, {"label": "None", "value": "off"}]
    server = started([{"id": "pick", "type": "select", "label": "Source", "options": options,
                       "bindings": {"do": {"change": [_route("$value")]}}}], across=2)
    panel = _panel(page, server)
    _tell(page, server, "rename", input=1, name="Laptop")
    _builder(page, server, "pick")
    page.get_by_role("button", name="Use live names").click()
    expect(page.get_by_text("Live name: Laptop (Source 001)")).to_be_visible()
    expect(page.get_by_role("button", name="Use live names")).to_have_count(0)

    words = panel.locator('[data-element-id="pick"] select option')
    expect(words.filter(has_text="Laptop")).to_have_count(1)
    expect(words.filter(has_text="Second")).to_have_count(1)  # it has no name of its own yet
    panel.locator('[data-element-id="pick"] select').select_option("2")
    _tell(page, server, "rename", input=2, name="Camera")
    expect(words.filter(has_text="Camera")).to_have_count(1)
    expect(panel.locator('[data-element-id="pick"] select')).to_have_value("2")  # still the one picked


def test_a_name_typed_in_the_project_comes_first_on_an_open_panel(started, page: Page) -> None:
    server = started([{"id": "go", "type": "button", "label": "Source 1", "bindings": {"show": LIVE}}], across=2)
    panel = _panel(page, server)
    _tell(page, server, "rename", input=1, name="Laptop")
    button = panel.locator('[data-element-id="go"]')
    expect(button).to_have_text("Laptop")
    held = page.request.get(f"{server.base_url}/api/project")
    project = held.json()
    project["devices"][0]["child_entities"] = {"input": {"001": {"label": "Lectern"}}}
    saved = page.request.put(f"{server.base_url}/api/project", data=project, headers={"If-Match": held.headers.get("etag", "*")})
    assert saved.ok, saved.text()
    expect(button).to_have_text("Lectern")
    _tell(page, server, "rename", input=1, name="Camera")
    panel.wait_for_timeout(300)
    expect(button).to_have_text("Lectern")
