"""A backup restored from the cloud that brought its logins sealed asks for
their passphrase in the Programmer, on whatever page opens.

The server holds a project whose device's password is the "saved on this
system" marker, no login for it, and the restored backup's sealed logins
waiting beside the login file: a replacement system right after a restore
from the portal. Opening the Programmer shows the passphrase prompt; a
wrong passphrase says so and changes nothing; the right one files the
login, connects the device (a small fake on loopback that counts its
connections), keeps the marker in the project, and turns on logins in cloud
backups. Skip forgets them, and the device still needs its login. Later, or
Escape, keeps them on the system, and the next visit asks again.
"""

from __future__ import annotations

import json
import socket
import threading
import time

import pytest
from playwright.sync_api import Page, expect

from openavc.core import login_bundle
from openavc.core.cloud_backup_logins import RESTORED_FILENAME, SETTING_FILENAME
from openavc.core.device_logins import FoundLogin

pytest.importorskip("playwright.sync_api")

EXPECT_TIMEOUT = 15_000
MARKER = "<saved on this system>"
TYPED = "Hunter2-Acme"
PASSPHRASE = "correct horse battery"

DRIVER_FILE = "e2e_restored_widget.avcdriver"
DRIVER_SOURCE = """\
id: e2e_restored_widget
name: Acme Restored Widget
manufacturer: Acme
category: utility
version: 1.0.0
author: OpenAVC
description: A widget that signs in with a password.
transport: tcp
default_config:
  host: ""
  port: 23
  poll_interval: 30
config_schema:
  host:
    type: string
    required: true
    label: IP Address
  port:
    type: integer
    default: 23
    label: Port
  password:
    type: string
    secret: true
    label: Password
delimiter: "\\r"
state_variables:
  power:
    type: boolean
    label: Power
commands:
  power_on:
    label: Power On
    send: "PWR 1\\r"
"""


@pytest.fixture
def widget():
    """A listener standing in for the device: counts the connections it takes."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    sock.settimeout(0.2)
    accepted: list[socket.socket] = []
    stop = threading.Event()

    def accept_loop() -> None:
        while not stop.is_set():
            try:
                conn, _ = sock.accept()
            except OSError:
                continue
            accepted.append(conn)

    thread = threading.Thread(target=accept_loop, daemon=True)
    thread.start()
    try:
        yield sock.getsockname()[1], accepted
    finally:
        stop.set()
        thread.join(timeout=2)
        for conn in accepted:
            conn.close()
        sock.close()


def _restored_system(server_factory, port: int):
    handle = server_factory(
        project_overrides={
            "devices": [{
                "id": "widget", "driver": "e2e_restored_widget", "name": "Rack Widget",
                "config": {"poll_interval": 30},
                "enabled": True, "pending_settings": {}, "child_entities": {},
            }],
            "connections": {"widget": {"host": "127.0.0.1", "port": port, "password": MARKER}},
        },
        drivers={DRIVER_FILE: DRIVER_SOURCE},
    )
    bundle = login_bundle.seal(
        [FoundLogin("widget", "e2e_restored_widget", {"password": TYPED})], PASSPHRASE,
    )
    (handle.data_dir / RESTORED_FILENAME).write_bytes(bundle)
    return handle


def _prompt(page: Page, base_url: str):
    page.goto(f"{base_url}/programmer/", wait_until="domcontentloaded")
    dialog = page.get_by_role("dialog", name="Logins")
    expect(dialog).to_contain_text("This backup includes logins, sealed on", timeout=EXPECT_TIMEOUT)
    return dialog


def test_the_right_passphrase_brings_the_logins_back_and_connects_the_device(
    server_factory, widget, page: Page,
):
    port, accepted = widget
    handle = _restored_system(server_factory, port)
    dialog = _prompt(page, handle.base_url)
    assert accepted == []  # nothing dialed with the marker

    dialog.get_by_label("Passphrase").fill("not the passphrase")
    dialog.get_by_role("button", name="Bring them in").click()
    expect(dialog.get_by_role("alert")).to_contain_text("does not open", timeout=EXPECT_TIMEOUT)
    assert (handle.data_dir / RESTORED_FILENAME).exists()

    dialog.get_by_label("Passphrase").fill(PASSPHRASE)
    dialog.get_by_role("button", name="Bring them in").click()
    expect(dialog).to_have_count(0, timeout=EXPECT_TIMEOUT)
    expect(page.get_by_text("Logins restored.", exact=False)).to_be_visible(timeout=EXPECT_TIMEOUT)

    deadline = time.monotonic() + 10
    while not accepted and time.monotonic() < deadline:
        time.sleep(0.1)
    assert accepted, "the device was not dialed after its login was restored"
    project_text = handle.project_path.read_text(encoding="utf-8")
    assert TYPED not in project_text
    assert json.loads(project_text)["connections"]["widget"]["password"] == MARKER
    assert not (handle.data_dir / RESTORED_FILENAME).exists()
    setting = (handle.data_dir / SETTING_FILENAME).read_text(encoding="utf-8")
    assert PASSPHRASE not in setting and TYPED not in setting


def test_skip_leaves_them_out_and_the_device_still_needs_its_login(
    server_factory, widget, page: Page,
):
    port, accepted = widget
    handle = _restored_system(server_factory, port)
    dialog = _prompt(page, handle.base_url)

    dialog.get_by_role("button", name="Skip").click()
    expect(dialog).to_have_count(0, timeout=EXPECT_TIMEOUT)
    assert not (handle.data_dir / RESTORED_FILENAME).exists()

    page.locator('button[aria-label="Devices"]').click(timeout=EXPECT_TIMEOUT)
    expect(page.locator('button:has-text("Rack Widget")').first).to_contain_text(
        "Needs login", timeout=EXPECT_TIMEOUT)
    assert accepted == []


def test_later_keeps_them_and_the_next_visit_asks_again(
    server_factory, widget, page: Page,
):
    port, accepted = widget
    handle = _restored_system(server_factory, port)
    dialog = _prompt(page, handle.base_url)

    dialog.get_by_role("button", name="Later").click()
    expect(dialog).to_have_count(0, timeout=EXPECT_TIMEOUT)
    assert (handle.data_dir / RESTORED_FILENAME).exists()

    dialog = _prompt(page, handle.base_url)
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0, timeout=EXPECT_TIMEOUT)
    assert (handle.data_dir / RESTORED_FILENAME).exists()
    assert accepted == []
