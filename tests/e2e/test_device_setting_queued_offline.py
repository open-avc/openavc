"""A device setting changed on the device's page while the device is offline.

Edit is offered while the device is away. Saving queues the value: the row
says "Queued: sent when the device reconnects" and the value is marked
pending. When the device comes up and is reconnected, the value goes out and
the mark clears once the device reports it back. The device is a small fake
on loopback that is not listening until the test starts it.
"""

from __future__ import annotations

import socket
import socketserver
import threading
import time

import pytest
from playwright.sync_api import Page, expect

pytest.importorskip("playwright.sync_api")

EXPECT_TIMEOUT = 15_000

DRIVER_FILE = "e2e_level_widget.avcdriver"
DRIVER_SOURCE = """\
id: e2e_level_widget
name: Acme Level Widget
manufacturer: Acme
category: utility
version: 1.0.0
author: OpenAVC
description: A widget with a volume setting it reports back.
transport: tcp
default_config:
  host: ""
  port: 23
  poll_interval: 0
config_schema:
  host:
    type: string
    required: true
    label: IP Address
  port:
    type: integer
    default: 23
    label: Port
delimiter: "\\r"
state_variables:
  volume:
    type: integer
    label: Volume
  room_name:
    type: string
    label: Room Name
commands: {}
device_settings:
  room_name:
    type: string
    label: Room Name
    help: The name the widget shows.
    state_key: room_name
    setup: true
    write:
      send: "NAME {value}\\r"
  volume:
    type: integer
    label: Volume
    help: Output level.
    min: 0
    max: 100
    state_key: volume
    write:
      send: "VOL {value}\\r"
responses:
  - match: "VOL=(\\\\d+)"
    set:
      volume: "$1"
"""


class _Widget(socketserver.BaseRequestHandler):
    """Records every line it is sent and answers a volume with its new level."""

    def handle(self) -> None:
        buf = b""
        try:
            while True:
                data = self.request.recv(1024)
                if not data:
                    return
                buf += data
                while b"\r" in buf:
                    line, buf = buf.split(b"\r", 1)
                    text = line.decode("ascii", "replace")
                    self.server.heard.append(text)  # type: ignore[attr-defined]
                    if text.startswith("VOL "):
                        self.request.sendall(f"VOL={text[4:]}\r".encode("ascii"))
        except OSError:
            return


class _SilentWidget(socketserver.BaseRequestHandler):
    """Records every line it is sent and answers none of them."""

    def handle(self) -> None:
        try:
            while data := self.request.recv(1024):
                self.server.heard.append(data.decode("ascii", "replace"))  # type: ignore[attr-defined]
        except OSError:
            return


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def widget_port():
    """A loopback port nothing listens on until ``_start_widget``."""
    return _free_port()


def _start_widget(port: int, handler: type = _Widget) -> _Server:
    server = _Server(("127.0.0.1", port), handler)
    server.heard = []  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _setting_row(page: Page, label: str):
    return page.locator("div", has=page.get_by_text(label, exact=True)).filter(
        has=page.get_by_title("Edit setting"),
    ).last


def test_a_setting_edited_while_the_device_is_offline_is_queued_and_sent_on_reconnect(
    server_factory, widget_port, page: Page,
):
    handle = server_factory(
        project_overrides={"devices": [{
            "id": "widget", "driver": "e2e_level_widget", "name": "Rack Widget",
            "config": {"host": "127.0.0.1", "port": widget_port, "poll_interval": 0},
            "enabled": True, "pending_settings": {}, "child_entities": {},
        }]},
        drivers={DRIVER_FILE: DRIVER_SOURCE},
    )

    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('button[aria-label="Devices"]').click(timeout=EXPECT_TIMEOUT)
    page.locator('button:has-text("Rack Widget")').first.click(timeout=EXPECT_TIMEOUT)
    expect(page.get_by_text("Device Settings")).to_be_visible(timeout=EXPECT_TIMEOUT)

    # Offline, and Edit is offered all the same.
    row = _setting_row(page, "Volume")
    edit = row.get_by_title("Edit setting")
    expect(edit).to_be_enabled(timeout=EXPECT_TIMEOUT)
    edit.click()
    box = page.get_by_role("spinbutton")
    box.fill("55")
    box.press("Enter")

    queued_line = page.get_by_text("Queued: sent when the device reconnects")
    expect(queued_line).to_be_visible(timeout=EXPECT_TIMEOUT)
    pending = page.get_by_text("pending", exact=True)
    expect(pending).to_be_visible(timeout=EXPECT_TIMEOUT)
    expect(pending).to_have_attribute("title", "Queued: 55, sent when the device reconnects")
    # Still said once the tab has taken the project the queue was saved in
    # and the settings were read again.
    page.wait_for_timeout(2500)
    expect(queued_line).to_be_visible()
    queued = page.request.get(f"{handle.base_url}/api/devices/widget/settings").json()["pending"]
    assert queued == {"volume": 55}

    # The device comes up; Reconnect sends what was queued, and the mark
    # clears once the device reports the value back.
    widget = _start_widget(widget_port)
    try:
        page.get_by_role("button", name="Reconnect").click(timeout=EXPECT_TIMEOUT)
        deadline = time.monotonic() + 15
        while "VOL 55" not in widget.heard and time.monotonic() < deadline:
            time.sleep(0.1)
        assert "VOL 55" in widget.heard
        expect(page.get_by_text("pending", exact=True)).to_have_count(0, timeout=EXPECT_TIMEOUT)
        assert page.request.get(f"{handle.base_url}/api/devices/widget/settings").json()["pending"] == {}
    finally:
        widget.shutdown()
        widget.server_close()


def test_a_value_queued_while_the_device_is_offline_can_be_taken_off_the_queue(
    server_factory, widget_port, page: Page,
):
    """Remove queued value takes the value off the queue and out of the
    project, and the device is never sent it."""
    handle = server_factory(
        project_overrides={"devices": [{
            "id": "widget", "driver": "e2e_level_widget", "name": "Rack Widget",
            "config": {"host": "127.0.0.1", "port": widget_port, "poll_interval": 0},
            "enabled": True, "pending_settings": {"volume": 55}, "child_entities": {},
        }]},
        drivers={DRIVER_FILE: DRIVER_SOURCE},
    )

    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('button[aria-label="Devices"]').click(timeout=EXPECT_TIMEOUT)
    page.locator('button:has-text("Rack Widget")').first.click(timeout=EXPECT_TIMEOUT)
    expect(page.get_by_text("pending", exact=True)).to_be_visible(timeout=EXPECT_TIMEOUT)

    _setting_row(page, "Volume").get_by_role("button", name="Remove queued value").click()

    expect(page.get_by_text("pending", exact=True)).to_have_count(0, timeout=EXPECT_TIMEOUT)
    assert page.request.get(f"{handle.base_url}/api/devices/widget/settings").json()["pending"] == {}
    widget = _start_widget(widget_port)
    try:
        page.get_by_role("button", name="Reconnect").click(timeout=EXPECT_TIMEOUT)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not page.request.get(
            f"{handle.base_url}/api/devices/widget",
        ).json().get("connected"):
            time.sleep(0.1)
        page.wait_for_timeout(1000)
        assert not any(line.startswith("VOL ") for line in widget.heard)
    finally:
        widget.shutdown()
        widget.server_close()


def test_a_queued_value_the_device_never_reports_back_says_so_on_its_row(
    server_factory, widget_port, page: Page,
):
    """Sent on reconnect to a widget that answers nothing: once the device
    has had its chance to report it, the row says why it is still pending."""
    handle = server_factory(
        project_overrides={"devices": [{
            "id": "widget", "driver": "e2e_level_widget", "name": "Rack Widget",
            "config": {"host": "127.0.0.1", "port": widget_port, "poll_interval": 0},
            "enabled": True, "pending_settings": {"volume": 55}, "child_entities": {},
        }]},
        drivers={DRIVER_FILE: DRIVER_SOURCE},
    )

    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('button[aria-label="Devices"]').click(timeout=EXPECT_TIMEOUT)
    page.locator('button:has-text("Rack Widget")').first.click(timeout=EXPECT_TIMEOUT)
    expect(page.get_by_text("pending", exact=True)).to_be_visible(timeout=EXPECT_TIMEOUT)

    widget = _start_widget(widget_port, _SilentWidget)
    try:
        page.get_by_role("button", name="Reconnect").click(timeout=EXPECT_TIMEOUT)
        expect(page.get_by_text(
            "Sent 55, but the device reported nothing back. It will be sent again on the next connection.",
        )).to_be_visible(timeout=EXPECT_TIMEOUT)
        assert any("VOL 55" in line for line in widget.heard)
    finally:
        widget.shutdown()
        widget.server_close()


def test_the_device_setup_dialog_queues_a_setting_for_a_device_that_is_offline(
    server_factory, widget_port, page: Page,
):
    """Adding the widget opens Device Setup for its setup setting; the
    widget is offline, so Apply Settings queues the value and says so."""
    handle = server_factory(drivers={DRIVER_FILE: DRIVER_SOURCE})

    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('button[aria-label="Devices"]').click(timeout=EXPECT_TIMEOUT)
    page.get_by_role("button", name="Add Device").first.click(timeout=EXPECT_TIMEOUT)
    adding = page.locator('h3:has-text("Add Device")').locator("xpath=..")
    adding.get_by_placeholder("Search drivers...").fill("Acme Level Widget")
    adding.locator('text="Acme Level Widget"').first.click(timeout=EXPECT_TIMEOUT)
    _type(adding.get_by_label("Device ID"), "rack_widget")
    _type(adding.get_by_placeholder("192.168.1.100"), "127.0.0.1")
    _type(adding.get_by_label("Port"), str(widget_port))
    adding.get_by_role("button", name="Add Device").click()

    setup = page.get_by_role("dialog", name="Device Setup")
    expect(setup).to_be_visible(timeout=EXPECT_TIMEOUT)
    _type(setup.get_by_role("textbox"), "Lecture Hall")
    setup.get_by_role("button", name="Apply Settings").click()

    expect(setup.get_by_text("Queued: sent when the device reconnects")).to_be_visible(timeout=EXPECT_TIMEOUT)
    expect(setup).to_have_count(0, timeout=EXPECT_TIMEOUT)
    queued = page.request.get(f"{handle.base_url}/api/devices/rack_widget/settings").json()["pending"]
    assert queued == {"room_name": "Lecture Hall"}


def _type(field, text: str) -> None:
    """React's controlled inputs take keystrokes; fill() can skip onChange."""
    field.click(click_count=3)
    field.press_sequentially(text, delay=20)
