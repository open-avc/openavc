"""Collections in a driver, in the Programmer: put in on one system, they go
with the driver to another and work there, for a driver of either kind.

The display is invented. The definition's commands arrive at a socket of the
test's own, the Python one's change its state.
"""

from __future__ import annotations

import re
import socket
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Page, expect  # noqa: E402

from tests.e2e.test_collections import (  # noqa: E402
    AUTH, DISPLAY, SIGNED_IN, _builder, _collections_tab, _device, _expect_state, _page, _panel, _project,
)

DEFINITION = '''id: acme_display
name: Acme Display
manufacturer: Acme
category: display
version: 1.0.0
transport: tcp
delimiter: "\\n"
default_config:
  host: 127.0.0.1
  port: 1
commands:
  power_on: {label: Power on, send: "PWR ON"}
state_variables:
  power: {type: string, label: Power}
'''
SOURCES = {"acme_display.avcdriver": DEFINITION, "acme_display.py": DISPLAY}


class Display:
    """What a real display would hear."""

    def __init__(self) -> None:
        self.heard = b""
        self._door = socket.create_server(("127.0.0.1", 0))
        self.port = self._door.getsockname()[1]
        threading.Thread(target=self._answer, daemon=True).start()

    def _answer(self) -> None:
        while True:
            try:
                caller, _ = self._door.accept()
            except OSError:
                return
            threading.Thread(target=self._listen, args=(caller,), daemon=True).start()

    def _listen(self, caller: socket.socket) -> None:
        with caller:
            while data := caller.recv(1024):
                self.heard += data

    def close(self) -> None:
        self._door.close()


@pytest.fixture
def display() -> Iterator[Display]:
    held = Display()
    yield held
    held.close()


def _room(*devices: dict[str, Any], with_control: bool = False) -> dict[str, Any]:
    on = {"id": "on", "type": "button", "label": "Screen on", "bindings": {"do": {"press": [
        {"action": "device.command", "device": "tv", "command": "power_on"}]}}}
    welcome = {"id": "welcome", "type": "label", "text": "Welcome"}
    placed = [(welcome, (5, 2, 30, 8)), *([(on, (5, 25, 20, 15))] if with_control else [])]
    return _project([_page("home", "Home", *placed)], list(devices))


def _installed_drivers(page: Page, name: str) -> None:
    page.locator('nav button[aria-label="Devices"]').click()
    page.get_by_text("Drivers", exact=True).first.click()
    page.get_by_role("button", name="Installed", exact=True).click()
    page.get_by_text(name, exact=True).first.click()


def _import(page: Page, main: str, file: Path) -> None:
    """The ZIP opened where a driver of its kind is opened from a file."""
    if main.endswith(".py"):
        page.locator('nav button[aria-label="Code"]').click()
        with page.expect_file_chooser() as chooser:
            page.get_by_title("Import a driver file (.py) or bundle (.zip)").click()
        chooser.value.set_files(file)
        return
    page.locator('nav button[aria-label="Devices"]').click()
    page.get_by_text("Drivers", exact=True).first.click()
    page.get_by_role("button", name="Create", exact=True).click()
    page.get_by_role("button", name="Import from File").click()
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Choose a .avcdriver or .zip file...").click()
    chooser.value.set_files(file)
    page.get_by_role("alertdialog").get_by_role("button", name="Import", exact=True).click()


@pytest.mark.parametrize("main", SOURCES)
def test_one_put_in_a_driver_goes_with_it_to_another_system_and_works(
    server_factory, page: Page, tmp_path: Path, display: Display, main: str,
) -> None:
    here = server_factory(
        project_overrides=_room(_device("tv", "acme_display", "Bar TV"), with_control=True), drivers={main: SOURCES[main]}, env=SIGNED_IN,
    )
    _builder(page, here.base_url, "on")
    page.locator('[data-canvas-element="on"]').click()
    page.get_by_role("button", name="Save selection").click()
    window = page.get_by_role("dialog", name="Save as collection")
    window.get_by_label("Name").fill("Screen power")
    window.get_by_role("button", name="Save", exact=True).click()
    window.wait_for(state="detached")

    # The driver it was made with is chosen already.
    page.get_by_role("button", name="More for Screen power").click()
    page.get_by_role("button", name="Add to a driver").click()
    window = page.get_by_role("dialog", name="Add Screen power to a driver")
    expect(window.get_by_role("combobox")).to_have_value("acme_display")
    window.get_by_role("button", name="Add", exact=True).click()
    window.wait_for(state="detached")
    expect(page.get_by_role("region", name="Acme Display")).to_contain_text("For Bar TV")

    _installed_drivers(page, "Acme Display")
    page.get_by_role("button", name="Export", exact=True).click()
    asked = page.get_by_role("alertdialog")
    expect(asked).to_contain_text("Its collections: Screen power.")
    with page.expect_download() as download:
        asked.get_by_role("button", name="With its collections").click()
    file = tmp_path / download.value.suggested_filename
    download.value.save_as(file)
    assert file.name == "acme_display.zip"

    wall = _device("wall", "acme_display", "Wall") | {"config": {"host": "127.0.0.1", "port": display.port}}
    there = server_factory(project_overrides=_room(wall), env=SIGNED_IN)
    # The project there has the device, and its driver only once it is imported.
    page.add_locator_handler(page.get_by_text("Missing drivers", exact=True), lambda: page.get_by_role("button", name="Skip").click())
    _builder(page, there.base_url, "welcome")
    _import(page, main, file)
    page.get_by_text(re.compile(r'Imported driver ".+" with the collection Screen power')).wait_for()

    _collections_tab(page, "welcome")
    page.get_by_role("region", name="Acme Display").get_by_role("button", name="Add", exact=True).click()
    page.locator('[data-canvas-element="on"]').wait_for()
    panel = _panel(page, there.base_url)
    _expect_state(page, there.base_url, "device.wall.connected", True)
    panel.get_by_text("Screen on").click()
    if main.endswith(".py"):
        _expect_state(page, there.base_url, "device.wall.power", "on")
    else:
        for _ in range(50):
            if display.heard:
                break
            page.wait_for_timeout(100)
        assert display.heard == b"PWR ON"


def test_the_device_and_the_driver_say_what_the_driver_has(server_factory, page: Page) -> None:
    here = server_factory(
        project_overrides=_room(_device("aux", "acme_display", "Aux TV"), _device("tv", "acme_display", "Bar TV"), with_control=True),
        drivers={"acme_display.py": DISPLAY}, env=SIGNED_IN,
    )
    picked = {"page": "home", "controls": ["on"]}
    [mine] = [page.request.post(f"{here.base_url}/api/collections", headers=AUTH, data={"picked": picked, "name": "Screen power"}).json()]
    _builder(page, here.base_url, "on")

    _installed_drivers(page, "Acme Display")
    page.get_by_role("button", name="Add a collection to this driver").click()
    window = page.get_by_role("dialog", name="Add a collection to Acme Display")
    expect(window.get_by_role("combobox")).to_have_value(mine["id"])
    window.get_by_role("button", name="Add", exact=True).click()
    window.wait_for(state="detached")
    expect(page.get_by_role("button", name="More for Screen power")).to_be_visible()

    # The device's page leads to them, that device picked, until it is put away.
    page.get_by_text("Devices", exact=True).last.click()
    page.get_by_text("Bar TV").first.click()
    page.get_by_role("button", name="Show in the UI Builder").click()
    expect(page.get_by_role("region", name="Acme Display")).to_contain_text("Screen power")
    page.get_by_role("region", name="Acme Display").get_by_role("button", name="Add", exact=True).click()
    window = page.get_by_role("dialog", name="Add Screen power")
    expect(window).to_contain_text("Bar TV")
    window.get_by_role("button", name="Cancel").click()
    page.locator('nav button[aria-label="Devices"]').click()
    page.get_by_text("Bar TV").first.click()
    page.get_by_role("button", name="Do not show this again").click()
    expect(page.get_by_text("of ready-made controls")).to_have_count(0)
