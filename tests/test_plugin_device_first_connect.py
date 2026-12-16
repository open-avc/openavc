"""A device a plugin answers on the same system connects on its first try.

The plugins start after the devices are added, so a device whose driver came
with a plugin (the plugin answering it from this computer) would be dialed
before anything listened, and every start would log a failed connect and a
reconnect a second later. Such a device is added undialed and dialed once the
plugins have started; every other device still connects as it is added.

Invented devices and an invented plugin throughout.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from openavc.core.project_loader import DeviceConfig, ProjectConfig, ProjectMeta
from openavc.core.start_stages import StartRun
from openavc.drivers import registry
from openavc.drivers.base import BaseDriver

PLAIN = "acme_widget_plain"
SERVED = "acme_widget_served"
PLUGIN = "acme_bridge"
PLAIN_HOST = "192.0.2.10"
SERVED_HOST = "127.0.0.1"


def _driver_class(driver_id: str) -> type[BaseDriver]:
    class _Acme(BaseDriver):
        DRIVER_INFO: dict[str, Any] = {
            "id": driver_id,
            "name": "Acme Widget",
            "transport": "tcp",
            "default_config": {"port": 5500},
            "config_schema": {"host": {"type": "string", "label": "IP Address"}},
            "state_variables": {},
            "commands": {},
        }

        async def send_command(self, command: str, params: dict | None = None) -> Any:
            return None

    return _Acme


@pytest.fixture(autouse=True)
def _drivers(monkeypatch):
    monkeypatch.setattr(registry, "_DRIVER_REGISTRY", dict(registry._DRIVER_REGISTRY))
    monkeypatch.setattr(registry, "_PLUGIN_DRIVERS", dict(registry._PLUGIN_DRIVERS))
    registry.register_driver(_driver_class(PLAIN))
    registry.register_plugin_driver(_driver_class(SERVED), PLUGIN)


@pytest.fixture
async def engine(tmp_path, monkeypatch):
    from openavc.core.engine import Engine

    monkeypatch.setenv("OPENAVC_DATA_DIR", str(tmp_path / "data"))
    eng = Engine(str(tmp_path / "project" / "project.avc"))
    eng.project_path.parent.mkdir(parents=True)
    eng.project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"),
        devices=[
            DeviceConfig(id="plain", driver=PLAIN, name="Projector"),
            DeviceConfig(id="served", driver=SERVED, name="Room processor"),
        ],
        connections={"plain": {"host": PLAIN_HOST}, "served": {"host": SERVED_HOST}},
    )
    try:
        yield eng
    finally:
        await eng.devices.disconnect_all()


def _dialed(create: AsyncMock) -> list[str]:
    return [call.args[0] if call.args else call.kwargs.get("host") for call in create.call_args_list]


async def test_a_device_a_plugin_answers_is_not_dialed_while_the_devices_are_added(engine):
    with patch("openavc.transport.tcp.TCPTransport.create", AsyncMock()) as create:
        await engine._add_devices_at_start(StartRun())

    assert _dialed(create) == [PLAIN_HOST]
    assert engine.state.get("device.plain.connected") is True
    assert engine.state.get("device.served.connected") is False
    assert engine.devices.is_connect_deferred("served")


async def test_it_is_dialed_once_the_plugins_have_started(engine):
    with patch("openavc.transport.tcp.TCPTransport.create", AsyncMock()) as create:
        await engine._add_devices_at_start(StartRun())
        await engine._connect_plugin_devices_at_start()

    assert _dialed(create) == [PLAIN_HOST, SERVED_HOST]
    assert engine.state.get("device.served.connected") is True
    assert not engine.devices.is_connect_deferred("served")
