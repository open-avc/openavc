"""A secret of more than one line reaches the device as it was pasted.

A driver may ask for a multi-line secret (a client key, a certificate). A
password input drops the line breaks of what is pasted, so the driver signed
in with a different value. The run pastes a two-line key with the keyboard
into Add Device, Edit Device and the "Needs login" banner, and reads it off the
wire: the driver sends the key to a fake device on loopback when it connects.
The box hides what it holds and gives nothing to a copy, and a saved key is
never shown again.
"""

from __future__ import annotations

import contextlib
import json
import socket
import threading
import time

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Locator, Page, expect  # noqa: E402

EXPECT_TIMEOUT = 15_000
MARKER = "<saved on this system>"
DRIVER_ID = "e2e_client_key_widget"
DRIVER_NAME = "Acme Client Key Widget"
FIRST_KEY = "-----BEGIN ACME KEY-----\nTulip7391\n\n  Fern2040\n-----END ACME KEY-----"
SECOND_KEY = "line one of the new key\nline two of the new key"
KEEPS_IT = "Leave blank to keep the saved one"

DRIVER_SOURCE = f"""\
id: {DRIVER_ID}
name: {DRIVER_NAME}
manufacturer: Acme
category: utility
version: 1.0.0
author: OpenAVC
description: A widget that signs in with a client key.
transport: tcp
default_config:
  host: ""
  port: 23
config_schema:
  host:
    type: string
    required: true
    label: IP Address
  port:
    type: integer
    default: 23
    label: Port
  client_key:
    type: text
    secret: true
    label: Client Key
delimiter: "\\r"
on_connect:
  - send_key
commands:
  send_key:
    label: Send Key
    send: "KEY {{client_key}}\\r"
"""


def _to_each_return(sent):
    """What arrives, a carriage return at a time, until the caller hangs up."""
    held = b""
    while byte := sent.read(1):
        if byte == b"\r":
            yield held
            held = b""
        else:
            held += byte


@pytest.fixture
def widget():
    """The fake device: the port it listens on, and the keys it was sent."""
    sock = socket.create_server(("127.0.0.1", 0))
    sock.settimeout(0.2)
    keys: list[str] = []
    stop = threading.Event()

    def read(conn: socket.socket) -> None:
        with contextlib.suppress(OSError), conn, conn.makefile("rb") as sent:
            for line in _to_each_return(sent):
                keys.append(line.decode().removeprefix("KEY "))

    def accept() -> None:
        while not stop.is_set():
            try:
                conn, _ = sock.accept()
            except OSError:
                continue
            threading.Thread(target=read, args=(conn,), daemon=True).start()

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield sock.getsockname()[1], keys
    stop.set()
    thread.join(timeout=2)
    sock.close()


def _wait_sent(keys: list[str], key: str) -> None:
    deadline = time.monotonic() + 15
    while key not in keys and time.monotonic() < deadline:
        time.sleep(0.1)
    assert key in keys, f"the device was sent {keys!r}"


def _paste(page: Page, box: Locator, text: str) -> None:
    page.evaluate("text => navigator.clipboard.writeText(text)", text)
    box.click()
    page.keyboard.press("ControlOrMeta+V")
    expect(box).to_have_value(text)


def _assert_hidden(page: Page, box: Locator) -> None:
    """Drawn as dots, and a copy of the whole box takes nothing."""
    assert box.evaluate("el => getComputedStyle(el).webkitTextSecurity") == "disc"
    page.evaluate("() => navigator.clipboard.writeText('untouched')")
    box.click()
    for chord in ("ControlOrMeta+A", "ControlOrMeta+C", "ControlOrMeta+X"):
        page.keyboard.press(chord)
    assert page.evaluate("() => navigator.clipboard.readText()") == "untouched"
    expect(box).not_to_have_value("")


def _open_devices(page: Page, base_url: str) -> None:
    page.set_default_timeout(EXPECT_TIMEOUT)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base_url)
    page.goto(f"{base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('button[aria-label="Devices"]').click(timeout=EXPECT_TIMEOUT)


def _edit(page: Page) -> Locator:
    page.get_by_role("button", name="Edit", exact=True).click(timeout=EXPECT_TIMEOUT)
    dialog = page.get_by_role("dialog", name="Edit Device")
    expect(dialog).to_be_visible(timeout=EXPECT_TIMEOUT)
    return dialog


def _save(dialog: Locator) -> None:
    dialog.get_by_role("button", name="Save Changes").click()
    expect(dialog).to_have_count(0, timeout=EXPECT_TIMEOUT)


def test_a_two_line_key_is_added_changed_and_kept_as_pasted(server_factory, widget, page: Page) -> None:
    port, keys = widget
    handle = server_factory(drivers={f"{DRIVER_ID}.avcdriver": DRIVER_SOURCE})
    _open_devices(page, handle.base_url)

    page.get_by_role("button", name="Add Device").first.click(timeout=EXPECT_TIMEOUT)
    dialog = page.get_by_role("dialog", name="Add Device")
    dialog.get_by_placeholder("Search drivers...").fill(DRIVER_NAME)
    dialog.locator(f'text="{DRIVER_NAME}"').first.click()
    dialog.get_by_label("Device ID").fill("widget")
    dialog.get_by_label("Display Name").fill("Rack Widget")
    dialog.get_by_label("IP Address").fill("127.0.0.1")
    dialog.get_by_label("Port", exact=True).fill(str(port))
    box = dialog.get_by_label("Client Key")
    _paste(page, box, FIRST_KEY)
    _assert_hidden(page, box)
    dialog.get_by_role("button", name="Add Device").click()
    expect(dialog).to_have_count(0, timeout=EXPECT_TIMEOUT)
    _wait_sent(keys, FIRST_KEY)

    # Opened again, the saved key is named and never shown; Change starts empty.
    page.locator('button:has-text("Rack Widget")').first.click(timeout=EXPECT_TIMEOUT)
    dialog = _edit(page)
    expect(dialog.get_by_text("Saved on this system")).to_have_count(1, timeout=EXPECT_TIMEOUT)
    assert "Tulip7391" not in page.content()
    dialog.get_by_role("button", name="Change Client Key").click()
    box = dialog.get_by_label("Client Key", exact=True)
    expect(box).to_be_focused()
    expect(box).to_have_value("")
    expect(box).to_have_attribute("placeholder", KEEPS_IT)
    assert box.evaluate("el => getComputedStyle(el).webkitTextSecurity") == "none", "the placeholder is hidden"
    _paste(page, box, SECOND_KEY)
    _save(dialog)
    _wait_sent(keys, SECOND_KEY)

    # Change left empty keeps it, and the next connection signs in with it.
    dialog = _edit(page)
    dialog.get_by_role("button", name="Change Client Key").click()
    dialog.get_by_label("Display Name").fill("Rack Widget 2")
    keys.clear()
    _save(dialog)
    page.request.post(f"{handle.base_url}/api/devices/widget/reconnect")
    _wait_sent(keys, SECOND_KEY)
    assert set(keys) == {SECOND_KEY}

    text = handle.project_path.read_text(encoding="utf-8")
    assert "Tulip7391" not in text and "line one" not in text
    assert next(d for d in json.loads(text)["devices"] if d["id"] == "widget")["config"]["client_key"] == MARKER


def test_a_key_this_system_waits_for_is_taken_as_pasted(server_factory, widget, page: Page) -> None:
    port, keys = widget
    handle = server_factory(
        project_overrides={
            "devices": [{
                "id": "widget", "driver": DRIVER_ID, "name": "Rack Widget",
                "config": {"client_key": MARKER},
                "enabled": True, "pending_settings": {}, "child_entities": {},
            }],
            "connections": {"widget": {"host": "127.0.0.1", "port": port}},
        },
        drivers={f"{DRIVER_ID}.avcdriver": DRIVER_SOURCE},
    )
    _open_devices(page, handle.base_url)
    page.locator('button:has-text("Rack Widget")').first.click(timeout=EXPECT_TIMEOUT)

    banner = page.get_by_test_id("needs-login-banner")
    box = banner.get_by_label("Client Key")
    expect(box).to_have_value("", timeout=EXPECT_TIMEOUT)
    _paste(page, box, FIRST_KEY)
    _assert_hidden(page, box)
    banner.get_by_role("button", name="Save login").click()
    expect(banner).to_have_count(0, timeout=EXPECT_TIMEOUT)
    _wait_sent(keys, FIRST_KEY)
