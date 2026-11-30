"""A parameter declaring ``trim: false`` is checked on the device page with
its spaces, the way the server checks it.

The driver's key parameter keeps its edge spaces and must be eight capitals
or digits. Typed with a leading space, Send Command says it does not match and
will not send; typed without one, it goes out as typed. The device is a small
fake on loopback that records every line it gets.
"""

from __future__ import annotations

import socketserver
import threading
import time

import pytest
from playwright.sync_api import Page, expect

pytest.importorskip("playwright.sync_api")

EXPECT_TIMEOUT = 15_000

DRIVER_FILE = "e2e_trim_widget.avcdriver"
DRIVER_SOURCE = """\
id: e2e_trim_widget
name: Acme Key Widget
manufacturer: Acme
category: utility
version: 1.0.0
author: OpenAVC
description: A widget that takes a key typed exactly.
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
delimiter: "\\r"
commands:
  set_key:
    label: Set Key
    send: "KEY {key}\\r"
    params:
      key:
        type: string
        label: Key
        required: true
        trim: false
        pattern: "[A-Z0-9]{8}"
"""


class _Widget(socketserver.BaseRequestHandler):
    """Records every line it is sent."""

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
                    self.server.heard.append(line.decode("ascii", "replace"))  # type: ignore[attr-defined]
        except OSError:
            return


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


@pytest.fixture
def widget():
    server = _Server(("127.0.0.1", 0), _Widget)
    server.heard = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_a_key_with_a_leading_space_is_refused_on_the_device_page(server_factory, widget, page: Page):
    port = widget.server_address[1]
    handle = server_factory(
        project_overrides={"devices": [{
            "id": "widget", "driver": "e2e_trim_widget", "name": "Bench Widget",
            "config": {"host": "127.0.0.1", "port": port, "poll_interval": 30},
            "enabled": True, "pending_settings": {}, "child_entities": {},
        }]},
        drivers={DRIVER_FILE: DRIVER_SOURCE},
    )

    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('button[aria-label="Devices"]').click(timeout=EXPECT_TIMEOUT)
    page.locator('button:has-text("Bench Widget")').first.click(timeout=EXPECT_TIMEOUT)
    page.locator('[data-testid="command-picker"]').click(timeout=EXPECT_TIMEOUT)
    page.get_by_role("option", name="Set Key").click()
    send = page.get_by_role("button", name="Send", exact=True)
    key = page.get_by_placeholder("Key")

    # The leading space is part of the value, so it does not match.
    key.fill(" ABCD1234")
    expect(page.get_by_text("Value doesn't match the required format.")).to_be_visible(timeout=EXPECT_TIMEOUT)
    expect(send).to_be_disabled()

    # Without it the key matches and goes out as typed.
    key.fill("ABCD1234")
    expect(page.get_by_text("Value doesn't match the required format.")).to_have_count(0)
    send.click(timeout=EXPECT_TIMEOUT)
    deadline = time.monotonic() + 10
    while "KEY ABCD1234" not in widget.heard and time.monotonic() < deadline:
        time.sleep(0.1)
    assert widget.heard == ["KEY ABCD1234"]
