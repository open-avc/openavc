"""The device setup screen (/setup) and its status endpoint.

Appliance deployments (Pi kiosk, dedicated panels) show /setup on their own
display until the device is programmed. The page must render without auth on
a claimed instance (it is the device's own screen), while the network block
of /api/setup/status — IP, hostname, access URLs — follows the same
disclosure rule as /api/status: loopback and authenticated callers get it,
anonymous remote callers on a claimed instance do not.
"""

import json
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

import openavc.api.auth as auth_mod
from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.core.project_migration import CURRENT_VERSION
from openavc.main import app
from openavc.api import rest
from tests.listen_helpers import use_bind


EMPTY_PROJECT = {
    "project": {"id": "setup_route_test", "name": "Setup Route Test"},
    "devices": [],
    "variables": [],
    "macros": [],
    "ui": {"pages": [{"id": "main", "name": "Main", "elements": []}]},
}

_PASSWORD = "setup-secret-123"


def _make_engine(project: dict) -> tuple[Engine, str]:
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False
    ) as f:
        json.dump(project, f)
        tmp_path = f.name
    engine = Engine(tmp_path)
    engine.project = load_project(tmp_path)
    engine._running = True
    return engine, tmp_path


@pytest.fixture
async def claimed(monkeypatch):
    """Real app + engine with a password configured (the instance is claimed)."""
    engine, tmp_path = _make_engine(EMPTY_PROJECT)
    rest.set_engine(engine)

    monkeypatch.setattr(auth_mod, "_get_password", lambda: _PASSWORD)
    monkeypatch.setattr(auth_mod, "_get_username", lambda: "")
    monkeypatch.setattr(auth_mod, "_get_api_key", lambda: "")

    yield engine

    rest.set_engine(None)
    Path(tmp_path).unlink(missing_ok=True)


@pytest.fixture
def remote_client():
    """Client whose requests arrive from a non-loopback address."""
    return TestClient(app)  # starlette's default client host is "testclient"


async def _loopback_get(path: str) -> dict:
    transport = ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        resp = await c.get(path)
        assert resp.status_code == 200
        return resp.json()


# --- The page itself ---


async def test_setup_page_is_open_without_auth(claimed, remote_client):
    """GET /setup renders for anyone — it is the device's own screen."""
    resp = remote_client.get("/setup")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "www-authenticate" not in {k.lower() for k in resp.headers}
    assert "/api/setup/status" in resp.text  # the page polls the status endpoint


# --- Status endpoint: disclosure rules ---


async def test_status_open_but_redacted_for_anonymous_remote(claimed, remote_client):
    """A remote caller without credentials gets state but no network block."""
    resp = remote_client.get("/api/setup/status")
    assert resp.status_code == 200
    assert "www-authenticate" not in {k.lower() for k in resp.headers}
    body = resp.json()
    assert body["claimed"] is True
    assert body["state"] == "required"
    assert body["network"] is None


async def test_status_full_for_loopback(claimed):
    """The device's own kiosk browser (loopback) sees its network identity."""
    body = await _loopback_get("/api/setup/status")
    assert body["network"] is not None
    net = body["network"]
    assert net["port"] > 0
    assert net["protocol"] in ("http", "https")
    # Online or not, the URL fields exist (null only when truly unreachable).
    assert "programmer_url" in net
    assert "panel_url" in net
    assert "ssh" in net


async def test_status_full_for_authenticated_remote(claimed, remote_client):
    resp = remote_client.get("/api/setup/status", auth=("admin", _PASSWORD))
    assert resp.status_code == 200
    assert resp.json()["network"] is not None


async def test_status_redacted_for_tunneled_caller(claimed):
    """A cloud-tunnel request arrives from loopback but is not the device's own
    screen — the anti-reconnaissance gate has to tell them apart. Full contract
    in tests/test_tunnel_loopback_trust.py."""
    from openavc.utils.request_origin import TUNNEL_HEADER

    transport = ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        resp = await c.get("/api/setup/status", headers={TUNNEL_HEADER: "1"})
    assert resp.status_code == 200
    assert resp.json()["network"] is None


async def test_status_full_for_authenticated_tunneled_caller(claimed):
    """Credentials still buy the disclosure — the tunnel is remote, not blind."""
    from openavc.utils.request_origin import TUNNEL_HEADER

    transport = ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        resp = await c.get(
            "/api/setup/status",
            headers={TUNNEL_HEADER: "1"},
            auth=("admin", _PASSWORD),
        )
    assert resp.status_code == 200
    assert resp.json()["network"] is not None


# --- Status endpoint: multi-homed hosts ---


async def test_multi_homed_lists_every_leg(claimed, monkeypatch):
    """A controller with a leg on two networks shows both.

    The kiosk display has nobody standing at it to correct a wrong guess, so
    the screen ranks the addresses instead of picking one: the top pick drives
    the headline URL, the rest are listed with their own Programmer URLs.
    """
    # Explicit: the screen only offers a LAN address when the server is bound
    # to one, and the default bind in a test process is loopback. The rule
    # itself is pinned in tests/test_advertised_urls.py.
    use_bind("0.0.0.0")
    monkeypatch.setattr(
        claimed,
        "refresh_network_info",
        lambda: ("192.168.1.20", "avc-1", ["192.168.1.20", "10.50.0.20"]),
    )
    net = (await _loopback_get("/api/setup/status"))["network"]

    assert net["online"] is True
    assert net["ip"] == "192.168.1.20"
    assert net["ips"] == ["192.168.1.20", "10.50.0.20"]
    assert net["programmer_url"].startswith("http://192.168.1.20")
    assert len(net["other_programmer_urls"]) == 1
    assert net["other_programmer_urls"][0].startswith("http://10.50.0.20")
    assert net["other_programmer_urls"][0].endswith("/programmer")


async def test_single_homed_has_no_alternates(claimed, monkeypatch):
    monkeypatch.setattr(
        claimed,
        "refresh_network_info",
        lambda: ("192.168.1.20", "avc-1", ["192.168.1.20"]),
    )
    net = (await _loopback_get("/api/setup/status"))["network"]
    assert net["ips"] == ["192.168.1.20"]
    assert net["other_programmer_urls"] == []


async def test_offline_reports_no_addresses(claimed, monkeypatch):
    """No route: the address list is empty rather than advertising loopback."""
    monkeypatch.setattr(
        claimed,
        "refresh_network_info",
        lambda: ("127.0.0.1", "avc-1", []),
    )
    net = (await _loopback_get("/api/setup/status"))["network"]
    assert net["online"] is False
    assert net["ip"] is None
    assert net["ips"] == []
    assert net["other_programmer_urls"] == []


# --- Status endpoint: content signals ---


async def test_empty_project_has_no_panel_content(claimed, remote_client):
    body = remote_client.get("/api/setup/status").json()
    assert body["panel_has_content"] is False
    assert body["project_name"] == "Setup Route Test"


# --- URL selection for the displayed access URLs ---
#
# The setup screen's URL is typed by hand off a display, so it shows the
# shortest form that lands right: plain http whenever the redirect listener
# can upgrade it (to HTTPS, and to the certified hostname when a trusted
# cert is active), port-less when the port-80 listener is up, and the direct
# https URL only when TLS is on with the redirect listener disabled. Always
# from what the server is listening on: a setting saved since the start
# moves nothing until the restart.

from openavc import config, runtime_flags  # noqa: E402
from openavc.api.routes import setup as setup_mod  # noqa: E402
from openavc.system_config import get_system_config  # noqa: E402

# The settings the listeners bound at the start: config.py's mirror.
_STARTED_WITH = {
    ("network", "http_port"): "HTTP_PORT",
    ("tls", "enabled"): "TLS_ENABLED",
    ("tls", "port"): "TLS_PORT",
    ("tls", "redirect_http"): "TLS_REDIRECT_HTTP",
}
_DEFAULTS = {
    ("network", "http_port"): 8080,
    ("tls", "enabled"): False,
    ("tls", "port"): 8443,
    ("tls", "redirect_http"): True,
}


def _started_with(monkeypatch, values):
    for key, name in _STARTED_WITH.items():
        monkeypatch.setattr(config, name, values.get(key, _DEFAULTS[key]))


def _endpoint(monkeypatch, values, port80=False):
    _started_with(monkeypatch, values)
    monkeypatch.setattr(runtime_flags, "port80_active", port80)
    return setup_mod._effective_endpoint()


def _save_without_restart(monkeypatch, section, key, value):
    """A setting saved in Settings that waits for a restart."""
    cfg = get_system_config()
    monkeypatch.setitem(cfg._data.setdefault(section, {}), key, value)


async def test_a_saved_port_is_not_offered_before_the_restart(claimed, monkeypatch):
    use_bind("0.0.0.0")
    _started_with(monkeypatch, {("network", "http_port"): 8080})
    monkeypatch.setattr(
        claimed, "refresh_network_info", lambda: ("192.168.1.20", "avc-1", ["192.168.1.20"])
    )
    _save_without_restart(monkeypatch, "network", "http_port", 9090)

    net = (await _loopback_get("/api/setup/status"))["network"]

    assert net["port"] == 8080
    assert net["programmer_url"] == "http://192.168.1.20:8080/programmer"


async def test_https_saved_on_is_not_offered_before_the_restart(claimed, monkeypatch):
    use_bind("0.0.0.0")
    _started_with(monkeypatch, {})
    monkeypatch.setattr(
        claimed, "refresh_network_info", lambda: ("192.168.1.20", "avc-1", ["192.168.1.20"])
    )
    _save_without_restart(monkeypatch, "tls", "enabled", True)
    _save_without_restart(monkeypatch, "tls", "redirect_http", False)

    net = (await _loopback_get("/api/setup/status"))["network"]

    assert (net["protocol"], net["port"]) == ("http", 8080)
    assert net["programmer_url"] == "http://192.168.1.20:8080/programmer"


async def test_https_saved_off_is_still_offered_until_the_restart(claimed, monkeypatch):
    use_bind("0.0.0.0")
    _started_with(monkeypatch, {("tls", "enabled"): True, ("tls", "redirect_http"): False})
    monkeypatch.setattr(
        claimed, "refresh_network_info", lambda: ("192.168.1.20", "avc-1", ["192.168.1.20"])
    )
    _save_without_restart(monkeypatch, "tls", "enabled", False)

    net = (await _loopback_get("/api/setup/status"))["network"]

    assert net["programmer_url"] == "https://192.168.1.20:8443/programmer"


def test_endpoint_plain_http(monkeypatch):
    assert _endpoint(monkeypatch, {}) == ("http", 8080)


def test_endpoint_honors_custom_http_port(monkeypatch):
    values = {("network", "http_port"): 9090}
    assert _endpoint(monkeypatch, values) == ("http", 9090)


def test_endpoint_portless_when_port80_listener_up(monkeypatch):
    assert _endpoint(monkeypatch, {}, port80=True) == ("http", 80)


def test_endpoint_tls_with_redirect_shows_short_http(monkeypatch):
    """With TLS on and the redirect listener up, the http form is shorter to
    type and lands on HTTPS (certified when a cloud cert is active)."""
    values = {("tls", "enabled"): True, ("tls", "port"): 8443}
    assert _endpoint(monkeypatch, values) == ("http", 8080)


def test_endpoint_tls_with_redirect_and_port80(monkeypatch):
    values = {("tls", "enabled"): True}
    assert _endpoint(monkeypatch, values, port80=True) == ("http", 80)


def test_endpoint_tls_without_redirect_shows_https(monkeypatch):
    """No redirect listener -> the http form is dead; show the real URL."""
    values = {
        ("tls", "enabled"): True,
        ("tls", "redirect_http"): False,
        ("tls", "port"): 9443,
    }
    assert _endpoint(monkeypatch, values) == ("https", 9443)


def test_base_url_elides_default_ports():
    assert setup_mod._base_url("http", "192.168.1.20", 80) == "http://192.168.1.20"
    assert setup_mod._base_url("https", "192.168.1.20", 443) == "https://192.168.1.20"
    assert setup_mod._base_url("http", "192.168.1.20", 8080) == "http://192.168.1.20:8080"


async def test_api_status_reports_port80_flag(claimed):
    """Display surfaces offer port-less URLs only when a listener really owns
    port 80 — /api/status must always carry the flag (False here: no listener)."""
    body = await _loopback_get("/api/status")
    assert body["port80_active"] is False


async def test_page_element_counts_as_panel_content(claimed, remote_client):
    project = dict(EMPTY_PROJECT)
    project["ui"] = {
        "pages": [
            {
                "id": "main",
                "name": "Main",
                "elements": [{"id": "b1", "type": "button", "label": "On"}],
            }
        ]
    }
    engine, tmp_path = _make_engine(project)
    rest.set_engine(engine)
    try:
        body = remote_client.get("/api/setup/status").json()
        assert body["panel_has_content"] is True
    finally:
        rest.set_engine(claimed)
        Path(tmp_path).unlink(missing_ok=True)


async def test_master_element_counts_as_panel_content(claimed, remote_client):
    project = dict(EMPTY_PROJECT)
    project["ui"] = {
        "pages": [{"id": "main", "name": "Main", "elements": []}],
        "master_elements": [{"id": "m1", "type": "clock"}],
    }
    engine, tmp_path = _make_engine(project)
    rest.set_engine(engine)
    try:
        body = remote_client.get("/api/setup/status").json()
        assert body["panel_has_content"] is True
    finally:
        rest.set_engine(claimed)
        Path(tmp_path).unlink(missing_ok=True)


@pytest.mark.parametrize(
    "master",
    [
        {"id": "m1", "type": "clock", "pages": "*", "hidden": True},
        {"id": "m1", "type": "clock", "pages": []},
        {"id": "m1", "type": "clock", "pages": ["gone"]},
        {"id": "m1", "type": "hologram", "pages": "*"},
    ],
    ids=["hidden", "shown on no page", "shown only on a page that is gone", "a type the panel does not draw"],
)
async def test_a_master_that_draws_nowhere_is_not_panel_content(claimed, remote_client, master):
    """The panel draws a master on a page it names, unless it is hidden, and
    only when it is a type the panel draws. One that draws on no page leaves
    the display on the setup screen, which shows the address to program it at,
    rather than a panel showing only the empty-page notice."""
    # Written at today's format, so the load keeps the master as written.
    project = {**EMPTY_PROJECT, "openavc_version": CURRENT_VERSION}
    project["ui"] = {
        "pages": [{"id": "main", "name": "Main", "elements": []}],
        "master_elements": [master],
    }
    engine, tmp_path = _make_engine(project)
    rest.set_engine(engine)
    try:
        loaded = engine.project.ui.master_elements[0].model_dump()
        assert {key: loaded[key] for key in master} == master
        body = remote_client.get("/api/setup/status").json()
        assert body["panel_has_content"] is False
    finally:
        rest.set_engine(claimed)
        Path(tmp_path).unlink(missing_ok=True)


async def test_a_master_listed_on_a_page_that_exists_is_panel_content(claimed, remote_client):
    project = dict(EMPTY_PROJECT)
    project["ui"] = {
        "pages": [{"id": "main", "name": "Main", "elements": []}],
        "master_elements": [{"id": "m1", "type": "clock", "pages": ["gone", "main"]}],
    }
    engine, tmp_path = _make_engine(project)
    rest.set_engine(engine)
    try:
        body = remote_client.get("/api/setup/status").json()
        assert body["panel_has_content"] is True
    finally:
        rest.set_engine(claimed)
        Path(tmp_path).unlink(missing_ok=True)


async def test_custom_page_counts_as_panel_content(claimed, remote_client):
    """A custom page fills the screen from the author's own file and carries
    no elements, so counting elements alone left an integrator who builds the
    room entirely out of their own pages with a finished panel that no
    appliance display would ever switch to."""
    project = dict(EMPTY_PROJECT)
    project["ui"] = {
        "pages": [
            {
                "id": "main",
                "name": "Main",
                "elements": [],
                "render_mode": "custom",
                "custom_file": "room/index.html",
            }
        ]
    }
    engine, tmp_path = _make_engine(project)
    rest.set_engine(engine)
    try:
        body = remote_client.get("/api/setup/status").json()
        assert body["panel_has_content"] is True
    finally:
        rest.set_engine(claimed)
        Path(tmp_path).unlink(missing_ok=True)


async def test_custom_page_with_no_file_is_still_empty(claimed, remote_client):
    """Guards the guard. `render_mode: custom` with nothing to load draws
    nothing, the same as the panel's `isCustomPage`, so it must not take an
    appliance off the setup screen. Without this a fix that read only
    `render_mode` would pass."""
    project = dict(EMPTY_PROJECT)
    project["ui"] = {
        "pages": [
            {"id": "main", "name": "Main", "elements": [], "render_mode": "custom"}
        ]
    }
    engine, tmp_path = _make_engine(project)
    rest.set_engine(engine)
    try:
        body = remote_client.get("/api/setup/status").json()
        assert body["panel_has_content"] is False
    finally:
        rest.set_engine(claimed)
        Path(tmp_path).unlink(missing_ok=True)


# --- Unclaimed instance ---


async def test_unclaimed_reports_setup_state(monkeypatch):
    """A shipped, unclaimed box tells the setup screen to show claim steps."""
    engine, tmp_path = _make_engine(EMPTY_PROJECT)
    rest.set_engine(engine)

    monkeypatch.setattr(auth_mod, "_get_password", lambda: "")
    monkeypatch.setattr(auth_mod, "_get_username", lambda: "")
    monkeypatch.setattr(auth_mod, "_get_api_key", lambda: "")
    monkeypatch.setattr(auth_mod, "anonymous_access_allowed", lambda: False)

    try:
        body = await _loopback_get("/api/setup/status")
        assert body["state"] == "setup"
        assert body["claimed"] is False
        # The device's own screen still shows network info pre-claim — that
        # is the whole point of the setup screen.
        assert body["network"] is not None
    finally:
        rest.set_engine(None)
        Path(tmp_path).unlink(missing_ok=True)


# --- Panel software (appliance hardware only) ---


async def test_status_has_no_panel_software_where_there_is_none(claimed, remote_client):
    assert remote_client.get("/api/setup/status").json()["panel_software"] is None


async def test_status_names_the_panel_software_and_an_update_waiting(claimed, remote_client):
    claimed.state.set("system.panel_software.version", "0.3.27")
    assert remote_client.get("/api/setup/status").json()["panel_software"] == {
        "version": "0.3.27", "pending_version": "",
    }
    claimed.state.set("system.panel_software.pending_version", "0.3.28")
    assert remote_client.get("/api/setup/status").json()["panel_software"] == {
        "version": "0.3.27", "pending_version": "0.3.28",
    }
