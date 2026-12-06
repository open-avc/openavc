"""Where this server can be reached, as it runs: one record (listen.running).

The listeners bind once, at the start, so a port, HTTPS or a certificate
saved in Settings since then moves nothing until the restart. Every surface
that offers an address or describes the listeners asks the record, never the
saved settings: an address built from a saved value does not open until the
restart. These cases pin the record's own rules, that it does not follow a
saved setting, and that each surface asks it.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from unittest.mock import AsyncMock, patch

import pytest

from openavc import config, listen, runtime_flags, status_folder
from openavc.system_config import get_system_config
from tests.listen_helpers import plan_for, use_plan


def _running(**over) -> listen.Running:
    base = listen.Running(http_port=8080, tls_port=8443, redirect_http=True)
    return replace(base, **over)


# --- The record's own rules ---------------------------------------------------


def test_plain_http_is_the_http_port():
    serving = _running()
    assert (serving.scheme, serving.port, serving.https_port) == ("http", 8080, None)
    assert serving.plain_endpoint() == ("http", 8080)


def test_https_with_the_redirect_keeps_plain_addresses_on_the_http_port():
    serving = _running(tls_enabled=True)
    assert (serving.scheme, serving.port, serving.https_port) == ("https", 8443, 8443)
    assert serving.https_only is False
    assert serving.plain_endpoint() == ("http", 8080)


def test_https_alone_has_no_http_address():
    serving = _running(tls_enabled=True, redirect_http=False)
    assert serving.https_only is True
    assert serving.plain_endpoint() == ("https", 8443)
    assert serving.typed_endpoint() == ("https", 8443)


def test_port_80_drops_the_port_from_a_typed_http_address():
    assert _running(port80=True).typed_endpoint() == ("http", 80)
    assert _running(port80=True, tls_enabled=True).typed_endpoint() == ("http", 80)
    assert _running(port80=False).typed_endpoint() == ("http", 8080)


def test_the_certificate_is_your_own_only_with_both_files():
    assert _running(cert_file="/c.pem", key_file="/k.pem").certificate_mode == "provided"
    assert _running(cert_file="/c.pem").certificate_mode == "auto"
    assert _running().certificate_mode == "auto"


def test_the_record_carries_the_plan_and_the_ports_listened_on():
    use_plan("this_computer")
    served = _running(tls_enabled=True).to_dict()
    assert served["mode"] == "this_computer"
    assert served["local_only"] is True
    assert (served["http_port"], served["https_port"]) == (8080, 8443)
    assert _running().to_dict()["https_port"] is None


def test_the_record_says_when_https_is_served_alone():
    """The Programmer's panel addresses read the status's record alone: with
    HTTPS served alone, no http:// address answers."""
    use_plan("any")
    assert _running(tls_enabled=True, redirect_http=False).to_dict()["https_only"] is True
    assert _running(tls_enabled=True).to_dict()["https_only"] is False
    assert _running(redirect_http=False).to_dict()["https_only"] is False


# --- What it is built from ------------------------------------------------------


def test_it_is_what_the_listeners_bound_not_a_setting_saved_since(monkeypatch):
    monkeypatch.setattr(config, "HTTP_PORT", 8080)
    monkeypatch.setattr(config, "TLS_ENABLED", False)
    cfg = get_system_config()
    monkeypatch.setitem(cfg._data["network"], "http_port", 9090)
    monkeypatch.setitem(cfg._data["tls"], "enabled", True)

    serving = listen.running()

    assert (serving.http_port, serving.tls_enabled) == (8080, False)


def test_it_says_which_listener_holds_port_80(monkeypatch):
    monkeypatch.setattr(runtime_flags, "port80_active", True)
    assert listen.running().port80 is True


def test_the_certificate_loaded_is_kept_until_forgotten(tmp_path):
    cert = tmp_path / "server.crt"
    cert.write_bytes(b"-----BEGIN CERTIFICATE-----")
    listen.note_certificate(cert)
    cert.write_bytes(b"replaced")
    assert listen.running().certificate == b"-----BEGIN CERTIFICATE-----"
    listen.reset()
    assert listen.running().certificate is None


def test_a_certificate_that_cannot_be_read_is_left_to_the_file(tmp_path):
    listen.note_certificate(tmp_path / "missing.crt")
    assert listen.running().certificate is None


def test_the_https_start_keeps_the_certificate_it_loads(tmp_path, monkeypatch):
    import openavc.main as main
    from openavc import tls as tls_module

    cert = tmp_path / "server.crt"
    cert.write_bytes(b"the served certificate")
    monkeypatch.setattr(tls_module, "load_or_generate", lambda *_: (cert, tmp_path / "server.key"))

    main._certificate_files()
    cert.write_bytes(b"uploaded over it")

    assert listen.running().certificate == b"the served certificate"


# --- Every surface asks it ------------------------------------------------------


@pytest.fixture
def served(monkeypatch):
    """A record no saved setting and no mirror value could produce."""
    use_plan("any")
    serving = _running(http_port=8181, tls_enabled=True, tls_port=8553, redirect_http=False)
    monkeypatch.setattr(listen, "running", lambda: serving)
    return serving


def test_the_status_folder_asks_it(served, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAVC_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(get_system_config(), "_data_dir", tmp_path)
    status_folder.write_server_address()
    assert status_folder.read_server_address() == {
        "http_port": 8181, "tls_enabled": True, "tls_port": 8553,
    }


def test_the_status_asks_it(served, tmp_path):
    from openavc.core.engine import Engine

    status = Engine(str(tmp_path / "project.avc")).get_status(include_sensitive=True)

    assert status["http_port"] == 8181
    assert status["listen"]["https_port"] == 8553
    # What the Programmer's panel addresses read (views/panelAccessUrls.ts),
    # by these names: a renamed key would offer http:// on this server again.
    assert status["listen"]["http_port"] == 8181
    assert status["listen"]["https_only"] is True
    assert status["port80_active"] is False


def test_the_setup_screen_asks_it(served):
    from openavc.api.routes import setup

    assert setup._effective_endpoint() == ("https", 8553)


def test_the_banner_asks_it(served, caplog):
    import openavc.main as main

    with caplog.at_level(logging.INFO, logger="openavc.main"), \
            patch.object(main.engine, "get_status", return_value={"local_ip": "192.168.1.20"}):
        main._log_banner(listen.current())

    lines = [r.getMessage() for r in caplog.records]
    assert any("Programmer:  https://localhost:8553/programmer" in ln for ln in lines)
    assert any("LAN access:  https://192.168.1.20:8553/panel" in ln for ln in lines)


def test_the_mdns_announcement_asks_it(served, tmp_path, monkeypatch):
    from openavc.core.engine import Engine
    from openavc.core.project_loader import load_project
    from openavc.discovery import mdns_advertiser

    built: list[dict] = []

    class FakeAdvertiser:
        def __init__(self, **kwargs):
            built.append(kwargs)
            self.stop = AsyncMock()

        async def start(self):
            pass

    monkeypatch.setattr(mdns_advertiser, "MDNSAdvertiser", FakeAdvertiser)
    project = tmp_path / "project.avc"
    project.write_text('{"project": {"id": "p", "name": "Hall"}}')
    eng = Engine(str(project))
    eng.project = load_project(str(project))

    assert asyncio.run(eng._start_mdns_advertiser()) is True

    assert (built[0]["http_port"], built[0]["tls_enabled"], built[0]["tls_port"]) == (8181, True, 8553)


def test_a_plan_without_network_announces_nothing(monkeypatch):
    use_plan("this_computer")
    from openavc.core.engine import Engine

    assert Engine.__new__(Engine)._mdns_wanted() is False
    listen.set_current(plan_for("any"))
    assert Engine.__new__(Engine)._mdns_wanted() is True


def test_a_device_callback_asks_it(served):
    from openavc.transport import http_listener

    assert http_listener.callback_url("127.0.0.1", "/push/x").startswith("https://127.0.0.1:8553/")


def test_the_push_listener_asks_it(served):
    from openavc.listen_sockets import PushListeners

    assert PushListeners()._port() == (8553, True)


def test_the_ports_a_plugin_may_not_take_ask_it(served):
    from openavc.core import plugin_ports

    held = plugin_ports._serving_web_ports()

    assert (8181, "tcp") in held and (8553, "tcp") in held


def test_an_isc_beacon_asks_it(served):
    import json

    from openavc.core.isc import DISCOVERY_MAGIC, ISCManager

    mesh = ISCManager.__new__(ISCManager)
    mesh.instance_id, mesh.instance_name, mesh.http_port = "id", "Hall", 8181
    body = json.loads(mesh._build_beacon()[len(DISCOVERY_MAGIC):])

    assert (body["scheme"], body["tls_port"]) == ("https", 8553)


def test_settings_listen_block_asks_it(served):
    from openavc.api.routes.system import _listen_block

    block = _listen_block(get_system_config())

    assert (block["http_port"], block["https_port"]) == (8181, 8553)
