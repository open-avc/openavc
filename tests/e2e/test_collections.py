"""Collections in the Programmer: controls saved in one project work in
another, for the device and the zone they are pointed at there.

Each test ends on a touch panel or on the project's own files, since a control
that came in and does nothing looks the same in the Builder as one that works.
The mixer and the display are invented; the mixer keeps what each of its zones
was last told.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Locator, Page, expect  # noqa: E402

RAIL_TIMEOUT = 20_000

#: An address nothing answers at.
ELSEWHERE = "http://192.0.2.1"

#: Adding a script is adding code, which takes a Programmer password.
PASSWORD = "acme-test-password"
SIGNED_IN = {"OPENAVC_PROGRAMMER_USERNAME": "admin", "OPENAVC_PROGRAMMER_PASSWORD": PASSWORD, "OPENAVC_ALLOW_ANONYMOUS": "false"}
AUTH = {"Authorization": "Basic " + base64.b64encode(f"admin:{PASSWORD}".encode()).decode()}

MIXER = '''
from openavc.drivers.base import BaseDriver

ZONE = {"type": "child_id", "child_type": "zone", "required": True}


class AcmeMixer(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_mixer", "name": "Acme Mixer", "manufacturer": "Acme", "category": "audio", "transport": "tcp",
        "commands": {"set_mute": {"label": "Set mute", "params": {"zone": ZONE, "muted": {"type": "boolean"}}}},
        "state_variables": {}, "config_schema": {"zones": {"type": "integer", "default": 3}},
        "child_entity_types": {"zone": {
            "label": "Zone", "id_format": {"type": "integer", "min": 1, "max": 64, "pad_width": 2}, "label_field": "name",
            "state_variables": {"name": {"type": "string"}, "muted": {"type": "boolean"}},
        }},
    }

    async def connect(self):
        self._connected = True
        self.set_state("connected", True)
        for number, name in enumerate(["Lobby", "Bar", "Patio"], 1):
            self.register_child("zone", number, initial_state={"name": name, "muted": False, "online": True})

    async def disconnect(self):
        self._connected = False

    async def send_command(self, command, params=None):
        self.set_child_state("zone", int(params["zone"]), "muted", params["muted"])
'''

DISPLAY = '''
from openavc.drivers.base import BaseDriver


class AcmeDisplay(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_display", "name": "Acme Display", "manufacturer": "Acme", "category": "display", "transport": "tcp",
        "commands": {"power_on": {"label": "Power on", "params": {}}},
        "state_variables": {"power": {"type": "string", "label": "Power"}}, "config_schema": {},
    }

    async def connect(self):
        self._connected = True
        self.set_state("connected", True)
        self.set_state("power", "off")

    async def disconnect(self):
        self._connected = False

    async def send_command(self, command, params=None):
        self.set_state("power", "on")
'''

RIVAL = DISPLAY.replace("AcmeDisplay", "RivalDisplay").replace("acme_display", "rival_display").replace(
    '"power_on": {"label": "Power on", "params": {}}', '"wake": {"label": "Wake", "params": {}}, "sleep": {"label": "Sleep", "params": {}}',
).replace('"power": {"type": "string", "label": "Power"}', '"power": {"type": "string"}, "sent": {"type": "string"}').replace(
    'self.set_state("power", "on")', 'self.set_state("sent", command)',
)

#: Mutes with a command each way, on outputs, and calls the mute something else.
AMP = '''
from openavc.drivers.base import BaseDriver

OUTPUT = {"type": "child_id", "child_type": "output", "required": True}


class RivalAmp(BaseDriver):
    DRIVER_INFO = {
        "id": "rival_amp", "name": "Rival Amp", "manufacturer": "Rival", "category": "audio", "transport": "tcp",
        "commands": {"silence": {"label": "Silence", "params": {"output": OUTPUT}}, "restore": {"label": "Restore", "params": {"output": OUTPUT}}},
        "state_variables": {}, "config_schema": {},
        "child_entity_types": {"output": {
            "label": "Output", "id_format": {"type": "integer", "min": 1, "max": 8, "pad_width": 1}, "label_field": "name",
            "state_variables": {"name": {"type": "string"}, "quiet": {"type": "boolean"}},
        }},
    }

    async def connect(self):
        self._connected = True
        self.set_state("connected", True)
        for number, name in enumerate(["Stage", "Foyer"], 1):
            self.register_child("output", number, initial_state={"name": name, "quiet": False, "online": True})

    async def disconnect(self):
        self._connected = False

    async def send_command(self, command, params=None):
        self.set_child_state("output", int(params["output"]), "quiet", command == "silence")
'''

DRIVERS = {"acme_mixer.py": MIXER, "acme_display.py": DISPLAY, "rival_display.py": RIVAL, "rival_amp.py": AMP}
SCRIPT = '''from openavc import on_event, state


@on_event("custom.show_started")
async def note(event):
    state.set("var.shows", 1)
'''


def _device(id_: str, driver: str, name: str) -> dict[str, Any]:
    return {"id": id_, "driver": driver, "name": name, "config": {}, "enabled": True}


def _page(id_: str, name: str, *placed: tuple[dict[str, Any], tuple[int, int, int, int]]) -> dict[str, Any]:
    boxes = {element["id"]: dict(zip("xywh", box)) for element, box in placed}
    return {
        "id": id_, "name": name, "page_type": "page", "elements": [element for element, _ in placed],
        "layouts": [{"id": "d", "orientation": "landscape", "primary": True, "placements": boxes}],
    }


def _project(pages: list[dict[str, Any]], devices: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    ui = {"settings": {"theme_id": "dark-default"}, "master_elements": [], "page_groups": [], "pages": pages}
    return {"openavc_version": "0.19.0", "devices": devices, "ui": ui, **more}


def _bar() -> dict[str, Any]:
    """A mute for the Bar, and a button whose macro turns the display on and
    sets off a script."""
    mute = {"id": "mute", "type": "button", "label": "Mute", "bindings": {"do": {"press": [
        {"action": "device.command", "device": "mix", "command": "set_mute", "params": {"zone": 2, "muted": True}}]}}}
    start = {"id": "start", "type": "button", "label": "Start show", "bindings": {"do": {"press": [{"action": "macro", "macro": "show"}]}}}
    return _project(
        [_page("main", "Main", (mute, (5, 5, 20, 15)), (start, (5, 25, 20, 15))), _page("two", "Second")],
        [_device("mix", "acme_mixer", "House Mixer"), _device("tv", "acme_display", "Bar TV")],
        macros=[{"id": "show", "name": "Show", "steps": [
            {"action": "device.command", "device": "tv", "command": "power_on"},
            {"action": "event.emit", "event": "custom.show_started"}]}],
        scripts=[{"id": "notes", "file": "notes.py"}], variables=[{"id": "shows", "type": "number", "default": 0}],
    )


def _hall() -> dict[str, Any]:
    welcome = {"id": "welcome", "type": "label", "text": "Welcome"}
    return _project(
        [_page("home", "Home", (welcome, (5, 2, 30, 8)))],
        [_device("east", "acme_mixer", "East Mixer"), _device("west", "acme_mixer", "West Mixer"), _device("wall", "acme_display", "Wall")],
    )


@pytest.fixture
def bar(server_factory):
    script = {"../scripts/notes.py": SCRIPT.encode()}  # beside the project, which the data folder is in
    return server_factory(project_overrides=_bar(), drivers=DRIVERS, data_files=script, env=SIGNED_IN)


# --- Doing it as a person does ---


def _builder(page: Page, base_url: str, waits_for: str) -> None:
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{base_url}/programmer/", wait_until="domcontentloaded")
    page.get_by_label("Username").fill("admin")
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_role("button", name="Sign In", exact=True).click()
    _collections_tab(page, waits_for)


def _collections_tab(page: Page, waits_for: str) -> None:
    page.locator('nav button[aria-label="UI Builder"]').click(timeout=RAIL_TIMEOUT)
    page.locator(f'[data-canvas-element="{waits_for}"]').wait_for(state="visible")
    page.get_by_text("Collections", exact=True).click()


def _save_both(page: Page, name: str) -> None:
    page.locator('[data-canvas-element="mute"]').click()
    page.locator('[data-canvas-element="start"]').click(modifiers=["Shift"])
    page.get_by_role("button", name="Save selection").click()
    window = page.get_by_role("dialog", name="Save as collection")
    window.get_by_label("Name").fill(name)
    window.get_by_role("button", name="Save", exact=True).click()
    window.wait_for(state="detached")


def _open_saved(page: Page, base_url: str, there: str, file: Path) -> None:
    """Take the one collection kept in one project to another."""
    [kept] = page.request.get(f"{base_url}/api/collections", headers=AUTH).json()["collections"]
    file.write_bytes(page.request.get(f"{base_url}/api/collections/{kept['id']}/file", headers=AUTH).body())
    _builder(page, there, "welcome")
    page.get_by_test_id("collection-file").set_input_files(file)


def _left(page: Page) -> Locator:
    """What is left to do, on the list of what was added, which is opened to see it."""
    page.get_by_role("button", name="Added to this project").click()
    return page.get_by_test_id("left-to-do")


def _connect(page: Page) -> Locator:
    page.get_by_test_id("left-to-do").get_by_role("button", name="Connect…").click()
    return page.get_by_role("dialog", name="Connect Bar controls")


def _add(card: Locator) -> Locator:
    card.get_by_role("button", name="Add", exact=True).click()
    return card.page.get_by_role("dialog", name="Add Bar controls")


def _choose(window: Locator, key: str, option: str) -> None:
    window.get_by_test_id(f"choice-{key}").click()
    window.page.get_by_role("option").filter(has_text=option).first.click()


def _confirm(window: Locator, name: str = "Add") -> None:
    window.get_by_role("button", name=name, exact=True).click()
    window.wait_for(state="detached")


def _drag(page: Page, card: Locator, to: tuple[float, float]) -> dict[str, float]:
    """Drag a collection there, and the box its footprint showed."""
    face = card.locator("[data-drag-face]").bounding_box()
    page.mouse.move(face["x"] + 40, face["y"] + 40)
    page.mouse.down()
    page.mouse.move(face["x"] + 90, face["y"] + 60, steps=3)
    page.mouse.move(*to, steps=8)
    footprint = page.locator("[data-canvas-grid]").get_by_text("Bar controls").bounding_box()
    page.mouse.up()
    page.wait_for_timeout(100)  # the drag library drops a click made within 50 ms of a drop
    return footprint


def _state(page: Page, base_url: str) -> dict[str, Any]:
    return page.request.get(f"{base_url}/api/state", headers=AUTH).json()["state"]


def _expect_state(page: Page, base_url: str, key: str, value: Any) -> None:
    for _ in range(50):
        if _state(page, base_url).get(key) == value:
            return
        page.wait_for_timeout(100)
    assert _state(page, base_url).get(key) == value, key


def _panel(page: Page, base_url: str, query: str = "") -> Page:
    panel = page.context.new_page()
    panel.goto(f"{base_url}/panel/{query}")
    return panel


def _documents(server) -> dict[str, Any]:
    """What a project holds that a collection can bring, as it is on disk."""
    held = json.loads(server.project_path.read_text(encoding="utf-8"))
    return {part: held[part] for part in ("ui", "macros", "scripts", "variables", "added_collections")}


def _scripts(project_path: Path) -> list[str]:
    return sorted(path.name for path in (project_path.parent / "scripts").glob("*.py"))


# --- What it has to do ---


def test_controls_saved_in_one_project_work_in_another(bar, server_factory, page: Page, tmp_path: Path) -> None:
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    page.get_by_role("button", name="More for Bar controls").click()
    with page.expect_download() as download:
        page.get_by_role("button", name="Download").click()
    file = tmp_path / download.value.suggested_filename
    download.value.save_as(file)
    assert file.name == "Bar controls.json"

    hall = server_factory(project_overrides=_hall(), drivers=DRIVERS, env=SIGNED_IN)
    before = _scripts(hall.project_path)
    _builder(page, hall.base_url, "welcome")
    page.get_by_test_id("collection-file").set_input_files(file)
    card = page.get_by_test_id("collection-card")
    footprint = _drag(page, card, (900, 500))

    # A script from a file is shown, with what runs it, before anything runs.
    window = page.get_by_role("dialog", name="Add Bar controls")
    expect(window).to_contain_text("notes.py")
    expect(window).to_contain_text("note runs by itself on the event custom.show_started.")
    window.get_by_role("button", name="Continue", exact=True).click()
    # The one display is found; which of two mixers, and which zone, is asked.
    expect(window.get_by_test_id("choice-device:mix")).to_contain_text("East Mixer")
    expect(window.get_by_test_id("choice-device:tv")).to_contain_text("Wall")
    _choose(window, "device:mix", "West Mixer")
    _choose(window, "child:mix:zone:02", "Patio")
    _confirm(window)

    landed = page.locator('[data-canvas-element="mute"]').bounding_box()
    assert (landed["x"], landed["y"]) == pytest.approx((footprint["x"], footprint["y"]), abs=2)
    panel = _panel(page, hall.base_url)
    panel.get_by_text("Mute").click()
    panel.get_by_text("Start show").click()
    _expect_state(page, hall.base_url, "device.west.zone.03.muted", True)
    _expect_state(page, hall.base_url, "device.wall.power", "on")
    _expect_state(page, hall.base_url, "var.shows", 1)
    assert not [key for key, value in _state(page, hall.base_url).items() if key.endswith(".muted") and value and ".west.zone.03." not in key]

    # One undo takes out all of it, the script's file too, and one redo brings it back.
    page.keyboard.press("Control+KeyZ")
    expect(page.locator('[data-canvas-element="mute"]')).to_have_count(0)
    assert _scripts(hall.project_path) == before
    page.keyboard.press("Control+Shift+KeyZ")
    expect(page.locator('[data-canvas-element="mute"]')).to_have_count(1)
    assert _scripts(hall.project_path) == sorted([*before, "notes.py"])


def test_added_twice_for_two_zones_each_controls_its_own(bar, page: Page) -> None:
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    page.get_by_text("Second", exact=True).first.click()
    card = page.get_by_test_id("collection-card")
    for zone in ("Lobby", "Patio"):
        window = _add(card)
        _choose(window, "child:mix:zone:02", zone)
        _confirm(window)
    page.get_by_role("button", name="Added to this project (2)").click()
    expect(page.get_by_text("Uses House Mixer, Lobby (zone 01), Bar TV.")).to_be_visible()
    expect(page.get_by_text("Uses House Mixer, Patio (zone 03), Bar TV.")).to_be_visible()

    panel = _panel(page, bar.base_url, "?page=two")
    mutes = panel.get_by_text("Mute")
    expect(mutes).to_have_count(2)
    mutes.first.click()
    _expect_state(page, bar.base_url, "device.mix.zone.01.muted", True)
    state = _state(page, bar.base_url)
    assert (state["device.mix.zone.02.muted"], state["device.mix.zone.03.muted"]) == (False, False)
    mutes.last.click()
    _expect_state(page, bar.base_url, "device.mix.zone.03.muted", True)


def test_what_is_left_for_later_is_listed_and_connected(bar, page: Page) -> None:
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    page.get_by_text("Second", exact=True).first.click()
    window = _add(page.get_by_test_id("collection-card"))
    _choose(window, "child:mix:zone:02", "Choose later")
    _confirm(window)

    left = _left(page)
    expect(left.get_by_role("listitem")).to_have_text("Bar (zone 02)")
    window = _connect(page)
    _choose(window, "child:mix:zone:not_connected_02", "Lobby")
    _confirm(window, "Connect")
    expect(left).to_have_count(0)
    panel = _panel(page, bar.base_url, "?page=two")
    panel.get_by_text("Mute").click()
    _expect_state(page, bar.base_url, "device.mix.zone.01.muted", True)


def test_connecting_one_and_removing_one_can_each_be_undone(bar, page: Page) -> None:
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    page.get_by_text("Second", exact=True).first.click()
    window = _add(page.get_by_test_id("collection-card"))
    _choose(window, "child:mix:zone:02", "Choose later")
    _confirm(window)
    added = _left(page)
    window = _connect(page)
    _choose(window, "child:mix:zone:not_connected_02", "Lobby")
    _confirm(window, "Connect")
    expect(added).to_have_count(0)
    connected = _documents(bar)
    page.keyboard.press("ControlOrMeta+z")
    expect(added.get_by_role("listitem")).to_have_text("Bar (zone 02)")
    page.keyboard.press("ControlOrMeta+Shift+z")
    expect(added).to_have_count(0)
    assert _documents(bar) == connected

    page.get_by_role("button", name="Remove", exact=True).click()
    window = page.get_by_role("dialog", name="Remove Bar controls")
    _confirm(window, "Remove")
    expect(page.get_by_role("button", name="Added to this project")).to_have_count(0)
    assert _documents(bar)["added_collections"] == []
    page.keyboard.press("ControlOrMeta+z")
    expect(page.get_by_role("button", name="Added to this project")).to_be_visible()
    assert _documents(bar) == connected
    panel = _panel(page, bar.base_url, "?page=two")
    panel.get_by_text("Mute").click()
    _expect_state(page, bar.base_url, "device.mix.zone.01.muted", True)


@pytest.mark.parametrize("later", [False, True], ids=["when added", "later"])
def test_what_is_picked_is_what_the_buttons_do(bar, server_factory, page: Page, tmp_path: Path, later: bool) -> None:
    """On a project with two mixers and another make of display, answered while
    adding, or left and answered afterwards."""
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")

    other = _hall()
    other["devices"] = [*(d for d in other["devices"] if d["driver"] == "acme_mixer"), _device("screen", "rival_display", "Rival Screen")]
    hall = server_factory(project_overrides=other, drivers=DRIVERS, env=SIGNED_IN)
    _open_saved(page, bar.base_url, hall.base_url, tmp_path / "bar.json")
    window = _add(page.get_by_test_id("collection-card"))
    expect(window).to_contain_text("notes.py")
    window.get_by_role("button", name="Continue", exact=True).click()
    waits = ""
    if later:
        _choose(window, "device:mix", "Choose later")
        expect(window.get_by_test_id("choice-device:tv")).to_contain_text("Rival Screen")
        _choose(window, "device:tv", "Choose later")
        _confirm(window)
        _left(page)
        window, waits = _connect(page), "not_connected_"
    _choose(window, f"device:{waits}mix", "West Mixer")
    _choose(window, f"child:{waits}mix:zone:02", "Patio")
    _choose(window, f"device:{waits}tv", "Rival Screen")
    _choose(window, f"do:{waits}tv:power_on", "Wake")
    _confirm(window, "Connect" if later else "Add")

    panel = _panel(page, hall.base_url)
    panel.get_by_text("Mute").click()
    panel.get_by_text("Start show").click()
    _expect_state(page, hall.base_url, "device.west.zone.03.muted", True)
    _expect_state(page, hall.base_url, "device.screen.sent", "wake")


def test_another_make_does_what_was_picked_and_what_was_not_is_listed_with_its_control(
    bar, server_factory, page: Page, tmp_path: Path,
) -> None:
    """What was picked for a make is there again after the window was closed and
    the page loaded again, and for the next device of that make, which has its
    own outputs to pick. What was not is finished from the list."""
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    other = _hall()
    other["devices"] = [_device("one", "rival_amp", "Amp One"), _device("two", "rival_amp", "Amp Two"), _device("screen", "rival_display", "Rival Screen")]
    hall = server_factory(project_overrides=other, drivers=DRIVERS, env=SIGNED_IN)
    _open_saved(page, bar.base_url, hall.base_url, tmp_path / "bar.json")
    card, mute, output = page.get_by_test_id("collection-card"), "do:mix:set_mute?muted=true&zone=", "child:mix:zone:02"
    window = _add(card)
    window.get_by_role("button", name="Continue", exact=True).click()
    _choose(window, "device:mix", "Amp One")
    row = window.get_by_role("row").filter(has_text="Set mute: On")
    expect(row).to_contain_text("Mute")
    expect(window.get_by_test_id(f"choice-{mute}")).to_contain_text("Choose later")
    _choose(window, mute, "Silence")
    _choose(window, output, "Foyer")
    _choose(window, "device:tv", "Rival Screen")
    window.get_by_role("button", name="Cancel").click()

    page.reload(wait_until="domcontentloaded")
    _collections_tab(page, "welcome")
    window = _add(card)
    window.get_by_role("button", name="Continue", exact=True).click()
    expect(window.get_by_test_id(f"choice-{output}")).to_contain_text("Foyer")
    _confirm(window)
    left = _left(page)
    expect(left).to_contain_text("Choose what Power on does on Rival Screen.")
    left.get_by_role("button", name="Show (step 1)").click()
    expect(page.locator('nav button[aria-label="Macros"]')).to_have_attribute("aria-current", "page")
    expect(page.locator('input[value="Show"]')).to_be_visible()
    panel = _panel(page, hall.base_url)
    panel.get_by_text("Mute").click()
    _expect_state(page, hall.base_url, "device.one.output.2.quiet", True)
    assert not _state(page, hall.base_url).get("device.screen.sent")

    page.bring_to_front()
    page.locator('nav button[aria-label="UI Builder"]').click()
    window = _connect(page)
    _choose(window, "do:screen:power_on", "Wake")
    _confirm(window, "Connect")
    expect(left).to_have_count(0)
    panel.get_by_text("Start show").click()
    _expect_state(page, hall.base_url, "device.screen.sent", "wake")

    page.bring_to_front()
    window = _add(card)
    _choose(window, "device:mix", "Amp Two")
    expect(window.get_by_test_id(f"choice-{mute}")).to_contain_text("Silence")
    # Its own outputs: the first is suggested, and not the one picked on the other.
    expect(window.get_by_test_id(f"choice-{output}")).to_contain_text("Stage")
    expect(window.get_by_role("row").filter(has=page.get_by_test_id(f"choice-{output}"))).to_contain_text("Suggested")


def test_an_unfinished_control_is_marked_and_finished_in_its_properties(bar, page: Page) -> None:
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    page.get_by_text("Second", exact=True).first.click()
    window = _add(page.get_by_test_id("collection-card"))
    _choose(window, "child:mix:zone:02", "Choose later")
    _confirm(window)
    # The message leads to the control that is not finished.
    page.get_by_role("button", name="Show", exact=True).click()
    mute = page.locator('[data-canvas-element="mute_2"]')
    expect(mute).to_contain_text("!")
    left = page.get_by_test_id("left-on-control")
    _choose(left, "child:mix:zone:not_connected_02", "Lobby")
    left.get_by_role("button", name="Connect", exact=True).click()
    expect(left).to_have_count(0)
    expect(mute).not_to_contain_text("!")
    _panel(page, bar.base_url, "?page=two").get_by_text("Mute").click()
    _expect_state(page, bar.base_url, "device.mix.zone.01.muted", True)


def _edit(page: Page) -> Locator:
    page.get_by_role("button", name="More for Bar controls").click()
    page.get_by_role("button", name="Edit", exact=True).click()
    bar = page.get_by_role("region", name="Editing a collection")
    expect(bar).to_contain_text("Editing the collection Bar controls")
    return bar


def _relabel(page: Page, element: str, was: str, label: str) -> None:
    page.locator(f'[data-canvas-element="{element}"]').click()
    page.locator(f'input[value="{was}"]').fill(label)
    page.keyboard.press("Tab")


def test_editing_one_changes_what_is_added_next_and_nothing_added_before(bar, page: Page) -> None:
    """While it is open nothing in it starts by itself, and once it is saved or
    cancelled the project is as it was."""
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    pages, scripts = json.loads(bar.project_path.read_text())["ui"]["pages"], _scripts(bar.project_path)

    open_ = _edit(page)
    panel = _panel(page, bar.base_url)
    panel.get_by_text("Start show").click()
    _expect_state(page, bar.base_url, "var.shows", 1)
    assert _state(page, bar.base_url)["var.shows_2"] == 0
    page.bring_to_front()
    _relabel(page, "mute_2", "Mute", "Quiet")
    open_.get_by_role("button", name="Cancel").click()
    asked = page.get_by_role("alertdialog")
    expect(asked).to_contain_text("Drop your changes to Bar controls?")
    asked.get_by_role("button", name="Keep editing").click()
    open_.get_by_role("button", name="Save collection").click()
    expect(open_).to_have_count(0)
    assert (json.loads(bar.project_path.read_text())["ui"]["pages"], _scripts(bar.project_path)) == (pages, scripts)
    assert "var.shows_2" not in _state(page, bar.base_url)

    page.get_by_text("Second", exact=True).first.click()
    window = _add(page.get_by_test_id("collection-card"))
    _choose(window, "child:mix:zone:02", "Patio")
    _confirm(window)
    expect(panel.get_by_text("Mute")).to_be_visible()
    _panel(page, bar.base_url, "?page=two").get_by_text("Quiet").click()
    _expect_state(page, bar.base_url, "device.mix.zone.03.muted", True)

    page.bring_to_front()
    _edit(page).get_by_role("button", name="Cancel").click()
    expect(open_).to_have_count(0)
    assert _scripts(bar.project_path) == sorted([*scripts, "notes_2.py"])


def _delete(page: Page, element: str) -> None:
    page.locator(f'[data-canvas-element="{element}"]').click()
    page.keyboard.press("Delete")
    expect(page.locator(f'[data-canvas-element="{element}"]')).to_have_count(0)


@pytest.mark.parametrize("button", ["Cancel", "Save collection"])
def test_what_is_changed_on_another_page_while_one_is_edited_can_be_undone_after(bar, page: Page, button: str) -> None:
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    before = _documents(bar)
    open_ = _edit(page)
    page.locator('[title^="Main: "]').click()
    _delete(page, "mute")
    page.get_by_role("button", name="Being edited. Show it").click()
    open_.get_by_role("button", name=button).click()
    expect(open_).to_have_count(0)
    expect(page.locator('[data-canvas-element="start"]')).to_be_visible()
    page.keyboard.press("ControlOrMeta+z")
    expect(page.locator('[data-canvas-element="mute"]')).to_be_visible()
    expect(page.get_by_role("button", name="Undo")).to_be_disabled()
    page.wait_for_function("() => document.body.innerText.includes('Saved')")
    assert _documents(bar) == before


def _change(page: Page, bar, change) -> None:
    """Change the project from somewhere else, as another browser does."""
    read = page.request.get(f"{bar.base_url}/api/project", headers=AUTH)
    project = read.json()
    change(project)
    kept = page.request.put(f"{bar.base_url}/api/project", headers={**AUTH, "If-Match": read.headers["etag"]}, data=project)
    assert kept.ok, kept.text()


def _library(page: Page, bar) -> dict[str, Any]:
    [kept] = page.request.get(f"{bar.base_url}/api/collections", headers=AUTH).json()["collections"]
    return kept


def test_what_is_made_for_one_that_is_open_is_saved_with_it_and_the_rest_is_asked_about(bar, page: Page) -> None:
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    before = json.loads(bar.project_path.read_text())
    open_ = _edit(page)

    def more(project: dict[str, Any]) -> None:
        """A macro its new button runs, and one nothing uses."""
        project["macros"] += [{"id": id_, "name": name, "steps": [{"action": "event.emit", "event": "custom.x"}]}
                              for id_, name in (("extra", "Extra"), ("loose", "Loose"))]
        press = {"do": {"press": [{"action": "macro", "macro": "extra"}]}}
        project["ui"]["pages"][-1]["elements"].append({"id": "more", "type": "button", "label": "More", "bindings": press})

    _change(page, bar, more)
    expect(open_).to_contain_text("Extra")
    expect(open_).not_to_contain_text("Loose")
    open_.get_by_role("button", name="Extra").click()
    expect(open_).to_contain_text("Editing the collection Bar controls")

    open_.get_by_role("button", name="Save collection").click()
    asked = page.get_by_role("dialog", name="Save Bar controls")
    asked.get_by_role("checkbox", name="Loose").check()
    asked.get_by_role("button", name="Save collection").click()
    expect(open_).to_have_count(0)
    after = json.loads(bar.project_path.read_text())
    assert (after["ui"]["pages"], after["macros"], after["scripts"]) == (before["ui"]["pages"], before["macros"], before["scripts"])
    counts = _library(page, bar)["counts"]
    assert (counts["control"], counts["macro"], counts["script"]) == (3, 3, 1)


def test_deleting_the_page_one_is_open_on_closes_it_and_leaves_the_collection_alone(bar, page: Page) -> None:
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    before, kept = json.loads(bar.project_path.read_text()), _library(page, bar)["version"]
    open_ = _edit(page)
    _relabel(page, "mute_2", "Mute", "Quiet")
    tab = page.locator('[title^="Bar controls: "]')
    tab.hover()
    tab.locator('button[title="Delete page"]').click()
    asked = page.get_by_role("alertdialog")
    expect(asked).to_contain_text("Drop your changes to Bar controls?")
    asked.get_by_role("button", name="Drop changes").click()
    expect(open_).to_have_count(0)
    after = json.loads(bar.project_path.read_text())
    assert (after["ui"]["pages"], after["macros"], after["scripts"]) == (before["ui"]["pages"], before["macros"], before["scripts"])
    assert _library(page, bar)["version"] == kept


def test_one_changed_since_it_was_opened_is_never_written_over_unasked(bar, page: Page) -> None:
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    open_ = _edit(page)
    kept = _library(page, bar)["id"]
    file = page.request.get(f"{bar.base_url}/api/collections/{kept}/file", headers=AUTH).json()
    file["collections"][0]["controls"]["elements"][0]["label"] = "Newer"
    imported = page.request.post(f"{bar.base_url}/api/collections/file?clash=replace", headers=AUTH, data=file)
    assert imported.ok, imported.text()

    open_.get_by_role("button", name="Save collection").click()
    asked = page.get_by_role("dialog", name="Save Bar controls")
    expect(asked.get_by_role("alert")).to_contain_text("Bar controls was changed after you opened it here.")
    asked.get_by_role("button", name="Save as a new one").click()
    expect(open_).to_have_count(0)
    listed = page.request.get(f"{bar.base_url}/api/collections", headers=AUTH).json()["collections"]
    assert len(listed) == 2 and kept in {one["id"] for one in listed}


def test_the_picture_of_one_from_a_file_asks_for_no_address_in_it(bar, page: Page, tmp_path: Path) -> None:
    _builder(page, bar.base_url, "mute")
    _save_both(page, "Bar controls")
    [kept] = page.request.get(f"{bar.base_url}/api/collections", headers=AUTH).json()["collections"]
    held = page.request.get(f"{bar.base_url}/api/collections/{kept['id']}/file", headers=AUTH).json()
    [collection] = held["collections"]
    collection["name"] = "From somewhere"
    collection["controls"]["elements"] += [
        {"id": "photo", "type": "image", "src": f"{ELSEWHERE}/photo.png"},
        {"id": "face", "type": "button", "label": "Face", "style": {"background_image": f"{ELSEWHERE}/face.png"}},
        {"id": "site", "type": "web", "url": f"{ELSEWHERE}/page"},
        {"id": "ours", "type": "image", "src": "/api/system/from-the-picture"},
    ]
    placements = collection["controls"]["layouts"][0]["placements"]
    placements |= {id_: {"x": 60, "y": 10 + 20 * n, "w": 15, "h": 15} for n, id_ in enumerate(["photo", "face", "site", "ours"])}
    file = tmp_path / "From somewhere.json"
    file.write_text(json.dumps(held), encoding="utf-8")

    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url))
    page.get_by_test_id("collection-file").set_input_files(file)
    card = page.get_by_test_id("collection-card").filter(has_text="From somewhere")
    drawn = card.frame_locator("iframe")
    expect(drawn.get_by_text("Face")).to_be_visible()
    page.wait_for_timeout(500)
    assert [url for url in asked if url.startswith(ELSEWHERE) or "from-the-picture" in url] == []


@pytest.mark.parametrize("how", ["twice", "held down"])
def test_a_key_pressed_twice_or_held_down_adds_one(bar, page: Page, how: str) -> None:
    _builder(page, bar.base_url, "mute")
    page.locator('[data-canvas-element="start"]').click()
    page.get_by_role("button", name="Save selection").click()
    window = page.get_by_role("dialog", name="Save as collection")
    window.get_by_label("Name").fill("Start show")
    window.get_by_role("button", name="Save", exact=True).click()
    window.wait_for(state="detached")
    page.get_by_text("Second", exact=True).first.click()
    page.get_by_test_id("collection-card").get_by_role("button", name="Add", exact=True).focus()
    if how == "twice":
        page.keyboard.press("Enter")
        page.wait_for_timeout(120)
        page.keyboard.press("Enter")
    else:
        for _ in range(12):
            page.keyboard.down("Enter")  # after the first, as a keyboard repeats it
            page.wait_for_timeout(100)
        page.keyboard.up("Enter")
    expect(page.get_by_role("button", name="Added to this project (1)")).to_be_visible()
    page.wait_for_timeout(500)
    expect(page.get_by_role("button", name="Added to this project (1)")).to_be_visible()


def test_a_macro_alone_is_saved_from_macros_and_goes_there(bar, page: Page) -> None:
    _builder(page, bar.base_url, "mute")
    page.locator('nav button[aria-label="Macros"]').click()
    page.get_by_text("Show", exact=True).first.click()
    page.get_by_role("button", name="Save as Collection").click()
    window = page.get_by_role("dialog", name="Save as collection")
    expect(window.get_by_label("Name")).to_have_value("Show")
    window.get_by_role("button", name="Save", exact=True).click()
    window.wait_for(state="detached")

    page.locator('nav button[aria-label="UI Builder"]').click()
    page.get_by_text("Collections", exact=True).click()
    page.get_by_test_id("collection-card").get_by_role("button", name="Add", exact=True).click()
    expect(page.get_by_text("Show was added to Macros.")).to_be_visible()
    page.get_by_role("button", name="Show", exact=True).click()
    expect(page.get_by_text("Show 2").first).to_be_visible()
    macros = page.request.get(f"{bar.base_url}/api/project", headers=AUTH).json()["macros"]
    assert [step["device"] for macro in macros for step in macro["steps"][:1]] == ["tv", "tv"]
