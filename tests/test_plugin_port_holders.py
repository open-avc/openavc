"""A port a plugin asks for that something on this server already uses is refused.

What holds a port: OpenAVC's own web listeners (the HTTP port, the HTTPS port
while HTTPS is on, port 80 while Short URLs are on), a project device that
sends its updates to the port, and a plugin that started earlier. A refused
port is left out of what the host firewall opens for the plugin, the plugin
keeps running, and its page says which port, what uses it, and what to do.

The verdict is reached when the plugin starts and kept until it stops, the way
its short guest address is: the plugin that started first is the one whose
listener has the port. The plugins and devices here are invented.
"""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

from openavc import config
from openavc.core import plugin_ports
from openavc.core.event_bus import EventBus
from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY, PluginLoader, register_plugin_class
from openavc.core.plugin_ports import PluginPorts, web_ports
from openavc.core.state_store import StateStore


def _plugin(plugin_id: str, name: str, ports: list[dict]) -> type:
    class _Acme:
        PLUGIN_INFO = {
            "id": plugin_id,
            "name": name,
            "version": "1.0.0",
            "author": "Acme",
            "description": "A plugin with a listener of its own.",
            "category": "integration",
            "license": "MIT",
            "platforms": ["all"],
            "capabilities": ["network_listen"],
            "network_ports": ports,
        }

        async def start(self, api):
            return None

        async def stop(self):
            return None

    return _Acme


VIDEO = [{"port": 8189, "protocol": "udp", "reason": "Video to panels"}]

HTTP_PORT_TAKEN = (
    "Port 8080 (TCP) is OpenAVC's HTTP port, so this plugin cannot use it. "
    "Change the HTTP port in Settings > Network, or disable this plugin."
)
HTTPS_PORT_TAKEN = (
    "Port 8443 (TCP) is OpenAVC's HTTPS port, so this plugin cannot use it. "
    "Change the HTTPS port in Settings > Security, or disable this plugin."
)
SHORT_URLS_TAKEN = (
    "Port 80 (TCP) is the port Short URLs use, so this plugin cannot use it. "
    "Turn off Short URLs in Settings > Network, or disable this plugin."
)
CAMERA_TAKEN = (
    "Port 31004 (TCP) is where OpenAVC receives updates from Camera 1, so this "
    "plugin cannot use it. To move the port to this plugin, disable Camera 1, "
    "then disable and enable this plugin."
)
FIRST_TAKEN = (
    "Port 8189 (UDP) is already used by the plugin Acme First, so this plugin "
    "cannot use it. To move the port to this plugin, disable Acme First, then "
    "disable and enable this plugin."
)


@pytest.fixture(autouse=True)
def web_listeners(monkeypatch):
    """The web listeners this process serves on: HTTP 8080, HTTPS off, Short
    URLs off, unless a test says otherwise."""
    monkeypatch.setattr(config, "HTTP_PORT", 8080)
    monkeypatch.setattr(config, "TLS_ENABLED", False)
    monkeypatch.setattr(config, "TLS_PORT", 8443)
    monkeypatch.setattr(config, "PORT80_REDIRECT", False)


def _problems(ports: PluginPorts, plugin_id: str) -> dict:
    entry: dict = {}
    ports.add_problems(plugin_id, entry)
    return entry.get("problems", {})


def _opened(ports: PluginPorts) -> list[tuple[int, str, str]]:
    return [(e["port"], e["protocol"], e["plugin"]) for e in ports.entries()]


# ── What the server's web listeners hold ─────────────────────────────────────


def test_a_port_nothing_holds_is_given():
    ports = PluginPorts()
    ports.judge("acme_video", _plugin("acme_video", "Acme Video", VIDEO))
    assert _opened(ports) == [(8189, "udp", "acme_video")]
    assert _problems(ports, "acme_video") == {}


def test_the_http_port_is_refused():
    ports = PluginPorts()
    ports.judge("acme_web", _plugin("acme_web", "Acme Web", [
        {"port": 8080, "protocol": "tcp", "reason": "Its own web page"},
    ]))
    assert _opened(ports) == []
    assert _problems(ports, "acme_web") == {"network_ports": HTTP_PORT_TAKEN}


def test_the_same_number_on_the_other_protocol_is_given():
    ports = PluginPorts()
    ports.judge("acme_web", _plugin("acme_web", "Acme Web", [
        {"port": 8080, "protocol": "udp", "reason": "Discovery replies"},
    ]))
    assert _opened(ports) == [(8080, "udp", "acme_web")]


def test_the_https_port_is_held_only_while_https_is_on(monkeypatch):
    plugin = _plugin("acme_web", "Acme Web", [
        {"port": 8443, "protocol": "tcp", "reason": "Its own secure page"},
    ])
    ports = PluginPorts()
    ports.judge("acme_web", plugin)
    assert _opened(ports) == [(8443, "tcp", "acme_web")]

    monkeypatch.setattr(config, "TLS_ENABLED", True)
    ports = PluginPorts()
    ports.judge("acme_web", plugin)
    assert _opened(ports) == []
    assert _problems(ports, "acme_web") == {"network_ports": HTTPS_PORT_TAKEN}


def test_the_http_port_stays_held_while_https_is_on(monkeypatch):
    """The Linux helper opens the HTTP port whatever HTTPS says, and HTTPS's
    redirect from it can be turned on with no plugin restarting."""
    monkeypatch.setattr(config, "TLS_ENABLED", True)
    ports = PluginPorts()
    ports.judge("acme_web", _plugin("acme_web", "Acme Web", [
        {"port": 8080, "protocol": "tcp", "reason": "Its own web page"},
    ]))
    assert _problems(ports, "acme_web") == {"network_ports": HTTP_PORT_TAKEN}


def test_port_80_is_held_only_while_short_urls_are_on(monkeypatch):
    plugin = _plugin("acme_web", "Acme Web", [
        {"port": 80, "protocol": "tcp", "reason": "Its own web page"},
    ])
    ports = PluginPorts()
    ports.judge("acme_web", plugin)
    assert _opened(ports) == [(80, "tcp", "acme_web")]

    monkeypatch.setattr(config, "PORT80_REDIRECT", True)
    ports = PluginPorts()
    ports.judge("acme_web", plugin)
    assert _problems(ports, "acme_web") == {"network_ports": SHORT_URLS_TAKEN}


def test_the_web_ports_the_server_listens_on_are_the_ones_it_was_started_with(monkeypatch):
    """A port changed in Settings takes effect at a restart, and the plugins
    start again then; until it does, the server still listens on the old one."""
    assert web_ports(http_port=8080).keys() == {(8080, "tcp")}
    assert web_ports(http_port=8080, https_port=8443, short_urls=True).keys() == {
        (80, "tcp"), (8080, "tcp"), (8443, "tcp"),
    }
    # The HTTP port on 80 is the HTTP port, not Short URLs.
    held = web_ports(http_port=80, short_urls=True)
    assert held[(80, "tcp")].refusal(80, "tcp").startswith("Port 80 (TCP) is OpenAVC's HTTP port")


# ── What a project device holds ──────────────────────────────────────────────


def test_a_port_a_device_sends_its_updates_to_is_refused():
    ports = PluginPorts()
    ports.set_device_ports(lambda: {(31004, "tcp"): ["Camera 1"]})
    ports.judge("acme_cam", _plugin("acme_cam", "Acme Cam", [
        {"port": 31004, "protocol": "tcp", "reason": "Camera callbacks"},
    ]))
    assert _opened(ports) == []
    assert _problems(ports, "acme_cam") == {"network_ports": CAMERA_TAKEN}


def test_every_device_on_the_port_is_named():
    ports = PluginPorts()
    ports.set_device_ports(lambda: {(17000, "udp"): ["Mixer 1", "Mixer 2", "Mixer 3"]})
    ports.judge("acme_meter", _plugin("acme_meter", "Acme Meter", [
        {"port": 17000, "protocol": "udp", "reason": "Meters"},
    ]))
    assert _problems(ports, "acme_meter")["network_ports"].startswith(
        "Port 17000 (UDP) is where OpenAVC receives updates from Mixer 1, Mixer 2 "
        "and Mixer 3, so this plugin cannot use it. To move the port to this plugin, "
        "disable Mixer 1, Mixer 2 and Mixer 3, then"
    )


def test_a_device_list_that_cannot_be_read_holds_nothing(caplog):
    def broken():
        raise RuntimeError("no project")

    ports = PluginPorts()
    ports.set_device_ports(broken)
    with caplog.at_level(logging.ERROR, logger="openavc.core.plugin_loader"):
        ports.judge("acme_video", _plugin("acme_video", "Acme Video", VIDEO))
    assert _opened(ports) == [(8189, "udp", "acme_video")]
    assert any("devices" in r.getMessage() for r in caplog.records)


# ── What another plugin holds ────────────────────────────────────────────────


def test_the_plugin_that_started_first_holds_the_port():
    """Started first, not first by name: acme_first's id sorts after acme_aaa."""
    ports = PluginPorts()
    ports.judge("acme_first", _plugin("acme_first", "Acme First", VIDEO))
    ports.judge("acme_aaa", _plugin("acme_aaa", "Acme Second", VIDEO))
    assert _opened(ports) == [(8189, "udp", "acme_first")]
    assert _problems(ports, "acme_first") == {}
    assert _problems(ports, "acme_aaa") == {"network_ports": FIRST_TAKEN}


def test_the_verdict_holds_until_the_refused_plugin_stops_and_the_remedy_works():
    """Disabling the holder frees the port, but the refused plugin's listener
    already failed to get it, so its page still says so until it starts again."""
    first = _plugin("acme_first", "Acme First", VIDEO)
    second = _plugin("acme_second", "Acme Second", VIDEO)
    ports = PluginPorts()
    ports.judge("acme_first", first)
    ports.judge("acme_second", second)

    ports.release("acme_first")
    assert _opened(ports) == []
    assert _problems(ports, "acme_second") == {"network_ports": FIRST_TAKEN}

    ports.release("acme_second")
    assert _problems(ports, "acme_second") == {}
    ports.judge("acme_second", second)
    assert _opened(ports) == [(8189, "udp", "acme_second")]
    assert _problems(ports, "acme_second") == {}


def test_only_the_port_that_is_held_is_left_out():
    ports = PluginPorts()
    ports.judge("acme_first", _plugin("acme_first", "Acme First", VIDEO))
    ports.judge("acme_both", _plugin("acme_both", "Acme Both", [
        {"port": 8189, "protocol": "udp", "reason": "Video to panels"},
        {"port": 8554, "protocol": "tcp", "reason": "RTSP to recorders"},
    ]))
    assert _opened(ports) == [(8189, "udp", "acme_first"), (8554, "tcp", "acme_both")]
    assert _problems(ports, "acme_both") == {"network_ports": FIRST_TAKEN}


def test_every_refused_port_is_said():
    ports = PluginPorts()
    ports.judge("acme_first", _plugin("acme_first", "Acme First", VIDEO))
    ports.judge("acme_both", _plugin("acme_both", "Acme Both", [
        {"port": 8080, "protocol": "tcp", "reason": "Its own web page"},
        {"port": 8189, "protocol": "udp", "reason": "Video to panels"},
    ]))
    assert _problems(ports, "acme_both") == {"network_ports": f"{HTTP_PORT_TAKEN} {FIRST_TAKEN}"}


def test_what_is_opened_is_written_with_its_reason():
    ports = PluginPorts()
    ports.judge("acme_video", _plugin("acme_video", "Acme Video", [
        {"port": 8189, "protocol": "udp", "reason": "  Video to panels "},
    ]))
    assert ports.entries() == [
        {"port": 8189, "protocol": "udp", "plugin": "acme_video", "reason": "Video to panels"},
    ]


# ── On the plugin's page, and in what the firewall is told ───────────────────


@pytest.fixture
def loader(tmp_path, monkeypatch):
    """A loader whose firewall writes go to a scratch data directory, with the
    Windows firewall stubbed: the real one changes the host when elevated."""
    from openavc.system import firewall

    monkeypatch.setenv("OPENAVC_DATA_DIR", str(tmp_path))
    synced: list[list[dict]] = []
    monkeypatch.setattr(firewall, "sync", lambda entries: synced.append(list(entries)) or {})
    saved = dict(_PLUGIN_CLASS_REGISTRY)
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    macros = MagicMock()
    macros.execute = AsyncMock()
    made = PluginLoader(state, events, macros, MagicMock())
    made.synced = synced
    yield made
    _PLUGIN_CLASS_REGISTRY.clear()
    _PLUGIN_CLASS_REGISTRY.update(saved)


def _card(loader, plugin_id):
    listed = next(p for p in loader.list_plugins() if p["plugin_id"] == plugin_id)
    return listed, loader.get_plugin_info(plugin_id)


async def test_a_refused_port_shows_on_the_page_and_is_not_opened(loader, tmp_path):
    register_plugin_class(_plugin("acme_first", "Acme First", VIDEO))
    register_plugin_class(_plugin("acme_second", "Acme Second", VIDEO))
    try:
        assert await loader.start_plugin("acme_first", {}) is True
        assert await loader.start_plugin("acme_second", {}) is True

        listed, detail = _card(loader, "acme_second")
        assert listed["status"] == "running"
        assert listed["problems"] == {"network_ports": FIRST_TAKEN}
        assert detail["problems"] == {"network_ports": FIRST_TAKEN}
        cloud = next(p for p in loader.list_plugins(for_cloud=True)
                     if p["plugin_id"] == "acme_second")
        assert cloud["problems"] == {"network_ports": FIRST_TAKEN}
        assert "problems" not in _card(loader, "acme_first")[0]

        written = plugin_ports.read(tmp_path)
        assert [(e["port"], e["protocol"], e["plugin"]) for e in written] == [
            (8189, "udp", "acme_first"),
        ]
        assert loader.synced[-1] == written
    finally:
        await loader.stop_all()


async def test_stopping_the_refused_plugin_clears_its_page(loader):
    register_plugin_class(_plugin("acme_web", "Acme Web", [
        {"port": 8080, "protocol": "tcp", "reason": "Its own web page"},
    ]))
    try:
        await loader.start_plugin("acme_web", {})
        assert _card(loader, "acme_web")[0]["problems"] == {"network_ports": HTTP_PORT_TAKEN}
        await loader.stop_plugin("acme_web", "switched_off")
        listed, detail = _card(loader, "acme_web")
        assert "problems" not in listed
        assert "problems" not in detail
    finally:
        await loader.stop_all()


async def test_the_loader_asks_the_engine_which_ports_its_devices_use(loader):
    loader.set_device_ports_fn(lambda: {(31004, "tcp"): ["Camera 1"]})
    register_plugin_class(_plugin("acme_cam", "Acme Cam", [
        {"port": 31004, "protocol": "tcp", "reason": "Camera callbacks"},
    ]))
    try:
        await loader.start_plugin("acme_cam", {})
        assert _card(loader, "acme_cam")[0]["problems"] == {"network_ports": CAMERA_TAKEN}
    finally:
        await loader.stop_all()


def test_web_ports_that_cannot_be_read_hold_nothing(monkeypatch, caplog):
    def broken():
        raise RuntimeError("no settings")

    monkeypatch.setattr(plugin_ports, "_serving_web_ports", broken)
    ports = PluginPorts()
    with caplog.at_level(logging.ERROR, logger="openavc.core.plugin_loader"):
        ports.judge("acme_video", _plugin("acme_video", "Acme Video", VIDEO))
    assert _opened(ports) == [(8189, "udp", "acme_video")]
    assert any("web listeners" in r.getMessage() for r in caplog.records)
