"""The connection step: the settings the driver gets, and what connecting sends.

The preview runs a declarative driver's own sign-in, start-up and polling code
against transports that record (``drivers/dry_run.py``), so what the person
reads before connecting is what the runtime will put on the wire. Saved
settings come from a paused project device on the server; its secrets are
named to the browser, never sent.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from openavc.api.models import (
    AuditConnectionRequest,
    AuditDriverRequest,
    AuditStartRequest,
)
from openavc.api.routes import audit as routes
from openavc.core.event_bus import EventBus
from openavc.core.project_loader import DeviceConfig
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.dry_run import preview_connect
from openavc.drivers.registry import _DRIVER_REGISTRY
from tests.test_audit_api import wired  # noqa: F401  (the fixture)

TCP_DRIVER = {
    "id": "acme_login_tcp",
    "name": "Acme Login",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "tcp",
    "default_config": {"port": 23, "poll_interval": 10},
    "config_schema": {
        "host": {"type": "string"},
        "port": {"type": "integer"},
        "username": {"type": "string"},
        "password": {"type": "string", "secret": True},
    },
    "auth": {
        "type": "telnet_login",
        "username_prompt": "login: ",
        "password_prompt": "Password: ",
        "line_ending": "\r\n",
    },
    "command_prefix": "#",
    "command_suffix": "\r",
    "state_variables": {"power": {"type": "boolean"}},
    "commands": {"query_power": {"label": "Query Power", "send": "PWR?"}},
    "on_connect": ["VERBOSE 3\\r"],
    "polling": {"queries": ["query_power"]},
    "liveness": {"send": "PING\\r", "interval": 30},
    "responses": [{"match": r"PWR=(\w+)", "set": {"power": "$1"}}],
}

HTTP_DRIVER = {
    "id": "acme_rest",
    "name": "Acme REST",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "http",
    "default_config": {"port": 80, "poll_interval": 5},
    "state_variables": {"power": {"type": "boolean"}},
    "commands": {"status": {"label": "Status", "method": "GET", "path": "/api/status"}},
    "polling": {"queries": ["status", "/api/info"]},
    "responses": [],
}


@pytest.fixture
def drivers():
    for definition in (TCP_DRIVER, HTTP_DRIVER):
        _DRIVER_REGISTRY[definition["id"]] = create_configurable_driver_class(definition)
    yield
    for definition in (TCP_DRIVER, HTTP_DRIVER):
        _DRIVER_REGISTRY.pop(definition["id"], None)


def _build(definition: dict, config: dict):
    cls = create_configurable_driver_class(definition)
    return cls("preview-x", config, StateStore(), EventBus())


async def test_the_preview_is_what_the_runtime_sends_in_order():
    driver = _build(TCP_DRIVER, {
        "host": "10.0.0.5", "port": 23, "username": "admin", "password": "hunter22",
        "poll_interval": 10,
    })
    preview = await preview_connect(driver)
    assert preview.available and preview.poll_interval == 10
    shape = [
        (s["stage"], s["kind"], s.get("pattern") or s.get("data"))
        for s in preview.steps
    ]
    assert shape == [
        ("sign_in", "wait", "login: "),
        ("sign_in", "send", b"admin\r\n"),
        ("sign_in", "wait", "Password: "),
        ("sign_in", "send", b"hunter22\r\n"),
        ("start_up", "send", b"VERBOSE 3\r"),
        # A poll naming a command gets the command's framing.
        ("poll", "send", b"#PWR?\r"),
        ("keep_alive", "send", b"PING\r"),
    ]


async def test_an_http_drivers_preview_is_its_requests():
    """Connecting checks the device answers (HEAD /) before anything else."""
    driver = _build(HTTP_DRIVER, {"host": "10.0.0.5", "port": 80, "poll_interval": 5})
    preview = await preview_connect(driver)
    requests = [(s["stage"], s["method"], s["target"]) for s in preview.steps]
    assert requests == [
        ("connect_check", "HEAD", "/"),
        ("poll", "GET", "/api/status"),
        ("poll", "GET", "/api/info"),
    ]


async def test_an_http_preview_shows_the_headers_the_device_gets():
    driver = _build(HTTP_DRIVER, {
        "host": "10.0.0.5", "port": 8080, "poll_interval": 5,
        "auth_type": "bearer", "token": "tok-9f8e7d6c",
        "default_headers": {"X-Api-Version": "2"},
    })
    preview = await preview_connect(driver)
    for step in preview.steps:
        assert step["headers"]["host"] == "10.0.0.5:8080"
        assert step["headers"]["x-api-version"] == "2"
        assert step["headers"]["authorization"] == "Bearer ***"
    assert "tok-9f8e7d6c" not in str(preview.steps)


async def test_no_connect_check_is_previewed_when_the_device_skips_it():
    driver = _build(HTTP_DRIVER, {
        "host": "10.0.0.5", "port": 80, "poll_interval": 5, "verify_timeout": 0,
    })
    preview = await preview_connect(driver)
    assert [s["stage"] for s in preview.steps] == ["poll", "poll"]


OSC_DRIVER = {
    "id": "acme_console",
    "name": "Acme Console",
    "manufacturer": "Acme",
    "category": "audio",
    "transport": "osc",
    "default_config": {"port": 10023, "poll_interval": 5},
    "state_variables": {"level": {"type": "number"}},
    "commands": {"level": {"label": "Level", "address": "/ch/01/level", "args": []}},
    "on_connect": [{"address": "/xremote", "args": []}],
    "polling": {"queries": ["level"]},
    "responses": [],
}


def _osc_steps(preview) -> list[tuple[str, str]]:
    from openavc.transport.osc_codec import osc_decode_message

    return [(s["stage"], osc_decode_message(s["data"])[0]) for s in preview.steps]


async def test_an_osc_preview_starts_with_the_info_check_a_udp_connect_sends():
    driver = _build(OSC_DRIVER, {"host": "10.0.0.5", "port": 10023, "poll_interval": 5})
    preview = await asyncio.wait_for(preview_connect(driver), 2)
    assert _osc_steps(preview) == [
        ("connect_check", "/info"),
        ("start_up", "/xremote"),
        ("poll", "/ch/01/level"),
    ]


async def test_an_osc_preview_with_a_listen_port_binds_nothing_and_waits_for_nothing():
    driver = _build(OSC_DRIVER, {
        "host": "10.0.0.5", "port": 10023, "listen_port": 9, "poll_interval": 5,
    })
    preview = await asyncio.wait_for(preview_connect(driver), 2)
    assert _osc_steps(preview)[0] == ("connect_check", "/info")


@pytest.mark.parametrize("config", [
    {"transport_mode": "tcp"},
    {"verify_timeout": 0},
])
async def test_an_osc_preview_shows_no_check_where_the_connect_sends_none(config):
    """Over TCP the completed connection is the check, and
    verify_timeout: 0 skips it."""
    driver = _build(OSC_DRIVER, {"host": "10.0.0.5", "port": 10023, "poll_interval": 5, **config})
    preview = await asyncio.wait_for(preview_connect(driver), 2)
    assert _osc_steps(preview) == [("start_up", "/xremote"), ("poll", "/ch/01/level")]


async def test_an_http_preview_closes_what_it_opened():
    driver = _build(HTTP_DRIVER, {"host": "10.0.0.5", "port": 80, "poll_interval": 5})
    await preview_connect(driver)
    assert driver.transport is None or not driver.transport.connected


async def test_an_http_preview_refused_settings_say_why():
    """Settings a connection cannot be built from are the preview's answer:
    connecting would be refused for the same reason."""
    driver = _build(HTTP_DRIVER, {"host": "10.0.0.5", "port": "eighty", "poll_interval": 5})
    with pytest.raises(Exception, match="eighty"):
        await preview_connect(driver)


async def test_a_python_drivers_steps_are_code():
    class AcmeCode(BaseDriver):
        DRIVER_INFO = {"id": "acme_code", "name": "Acme", "transport": "tcp"}

        async def send_command(self, command, params=None):
            return None

    preview = await preview_connect(AcmeCode("preview-y", {}, StateStore(), EventBus()))
    assert preview.available is False
    assert preview.reason == "OpenAVC cannot show what this driver sends before it connects."


async def _session_with_driver(wired, driver_id: str) -> str:  # noqa: F811
    started = await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["lobby"]))
    session_id = started["session"]["session_id"]
    await routes.run_network_check(session_id)
    for _ in range(100):
        if wired.manager.current().footprint is not None:
            break
        await asyncio.sleep(0.01)
    await routes.set_driver(session_id, AuditDriverRequest(driver_id=driver_id))
    return session_id


async def test_the_connection_is_recorded_with_its_secrets_masked(wired, drivers):  # noqa: F811
    session_id = await _session_with_driver(wired, "acme_login_tcp")
    result = await routes.set_session_connection(session_id, AuditConnectionRequest(config={
        "host": "127.0.0.1", "port": 2323, "username": "admin", "password": "hunter22",
    }))
    (run,) = result["session"]["runs"]
    connection = run["connection"]
    assert connection["transport"] == "tcp"
    assert connection["config"]["password"] == "***"
    assert connection["config"]["port"] == 2323
    sent = [s for s in connection["preview"]["steps"] if s["kind"] == "send"]
    assert sent[1]["text"] == "***\r\n"
    assert "hunter22" not in str(result)
    session = wired.manager.current()
    assert session.runs[0].config["password"] == "hunter22"
    assert "hunter22" in session.runs[0].secrets
    assert "connection" in result["session"]["steps"]
    await wired.manager.shutdown()


async def test_an_http_connection_preview_masks_the_sign_in(wired, drivers):  # noqa: F811
    session_id = await _session_with_driver(wired, "acme_rest")
    result = await routes.set_session_connection(session_id, AuditConnectionRequest(config={
        "host": "127.0.0.1", "port": 8080, "auth_type": "api_key",
        "api_key_header": "X-Device-Key", "api_key": "key-5a4b3c2d",
    }))
    (run,) = result["session"]["runs"]
    steps = run["connection"]["preview"]["steps"]
    assert [(s["stage"], s["method"], s["target"]) for s in steps][0] == (
        "connect_check", "HEAD", "/",
    )
    assert all(s["headers"]["x-device-key"] == "***" for s in steps)
    assert "key-5a4b3c2d" not in str(result)
    await wired.manager.shutdown()


async def test_saved_settings_stay_on_the_server(wired, drivers):  # noqa: F811
    wired.engine.project.devices[0] = DeviceConfig(
        id="lobby", driver="acme_login_tcp", name="Lobby Display",
        config={"host": "127.0.0.1", "port": 2323, "username": "admin", "password": "hunter22"},
    )
    session_id = await _session_with_driver(wired, "acme_login_tcp")
    offered = await routes.get_saved_settings(session_id)
    assert offered["devices"] == [{
        "device_id": "lobby", "name": "Lobby Display",
        # The platform counts a username as a credential too.
        "config": {"host": "127.0.0.1", "port": 2323, "poll_interval": 10},
        "secrets_set": ["password", "username"],
    }]
    # The password left empty is taken from the saved device.
    await routes.set_session_connection(session_id, AuditConnectionRequest(
        config={"host": "127.0.0.1", "port": 2323, "password": ""}, use_saved="lobby",
    ))
    run = wired.manager.current().runs[0]
    assert run.config["password"] == "hunter22"
    assert run.connection["saved_from"] == "Lobby Display"

    with pytest.raises(HTTPException) as exc:
        await routes.set_session_connection(session_id, AuditConnectionRequest(
            config={}, use_saved="other",
        ))
    assert exc.value.status_code == 409
    await wired.manager.shutdown()


async def test_a_serial_connection_is_refused_before_connecting(wired):  # noqa: F811
    serial = dict(TCP_DRIVER, id="acme_serial_x", transport="serial", auth=None)
    _DRIVER_REGISTRY["acme_serial_x"] = create_configurable_driver_class(serial)
    try:
        session_id = await _session_with_driver(wired, "acme_serial_x")
        with pytest.raises(HTTPException) as exc:
            await routes.set_session_connection(session_id, AuditConnectionRequest(
                config={"port": "COM3"},
            ))
        assert exc.value.status_code == 409 and "devices on the network" in exc.value.detail
    finally:
        _DRIVER_REGISTRY.pop("acme_serial_x", None)
        await wired.manager.shutdown()


async def test_the_driver_connects_to_the_audited_device_only(wired, drivers, monkeypatch):  # noqa: F811
    """Another host is refused before anything stops or connects; no host is
    the audited address; a name for that address is accepted."""
    from openavc.audit import footprint as fpmod

    real = fpmod.resolve_address

    async def resolve(address):
        return "127.0.0.1" if address == "amp.lab" else await real(address)

    monkeypatch.setattr(fpmod, "resolve_address", resolve)
    session_id = await _session_with_driver(wired, "acme_login_tcp")
    try:
        with pytest.raises(HTTPException) as exc:
            await routes.set_session_connection(session_id, AuditConnectionRequest(
                config={"host": "10.9.9.9", "port": 2323},
            ))
        assert exc.value.status_code == 409
        assert "connects there, not to 10.9.9.9" in exc.value.detail
        result = await routes.set_session_connection(session_id, AuditConnectionRequest(
            config={"port": 2323},
        ))
        assert result["session"]["runs"][-1]["connection"]["config"]["host"] == "127.0.0.1"
        result = await routes.set_session_connection(session_id, AuditConnectionRequest(
            config={"host": "amp.lab", "port": 2323},
        ))
        assert result["session"]["runs"][-1]["connection"]["config"]["host"] == "amp.lab"
    finally:
        await wired.manager.shutdown()


def test_the_request_model_declares_every_field():
    assert set(AuditConnectionRequest.model_fields) == {"config", "use_saved"}
    with pytest.raises(Exception):
        AuditConnectionRequest(config={}, host="x")


def test_nothing_to_offer_without_a_project():
    from openavc.audit.passes import saved_settings

    session = SimpleNamespace(runs=[], paused=[])
    assert saved_settings(session, None) == []
