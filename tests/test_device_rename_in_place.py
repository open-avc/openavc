"""A device given a new name keeps running as it was.

A driver never reads its device's name: the name is what the Programmer,
panels and messages call the device. So a save that changes only the name of
a running device takes it in place, with no reconnect and every reading
kept, where any other change to a field the device is added with still
re-adds it.

An invented device throughout.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from openavc.core.project_loader import DeviceConfig, ProjectConfig, ProjectMeta
from openavc.drivers import registry
from openavc.drivers.base import BaseDriver

DRIVER = "acme_widget_rename"


class _Acme(BaseDriver):
    DRIVER_INFO: dict[str, Any] = {
        "id": DRIVER,
        "name": "Acme Widget",
        "transport": "tcp",
        "default_config": {"port": 5500},
        "config_schema": {"host": {"type": "string", "label": "IP Address"}},
        "state_variables": {"power": {"type": "string", "label": "Power"}},
        "commands": {},
    }

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


@pytest.fixture(autouse=True)
def _driver(monkeypatch):
    monkeypatch.setattr(registry, "_DRIVER_REGISTRY", dict(registry._DRIVER_REGISTRY))
    registry.register_driver(_Acme)


@pytest.fixture
async def engine(tmp_path, monkeypatch):
    from openavc.core.engine import Engine

    monkeypatch.setenv("OPENAVC_DATA_DIR", str(tmp_path / "data"))
    eng = Engine(str(tmp_path / "project" / "project.avc"))
    eng.project_path.parent.mkdir(parents=True)
    try:
        with patch("openavc.transport.tcp.TCPTransport.create", AsyncMock()) as create:
            eng.dialed = create
            yield eng
    finally:
        await eng.devices.disconnect_all()


def _project(name: str, host: str = "192.0.2.10", enabled: bool = True) -> ProjectConfig:
    return ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"),
        devices=[DeviceConfig(id="proj", driver=DRIVER, name=name, enabled=enabled)],
        connections={"proj": {"host": host}},
    )


async def test_a_new_name_alone_keeps_the_device_running_as_it_was(engine):
    engine.project = _project("Projector")
    await engine._sync_devices()
    driver = engine.devices.get_driver("proj")
    engine.state.set("device.proj.power", "on", source="device.proj")

    engine.project = _project("Main projector")
    await engine._sync_devices()

    assert engine.devices.get_driver("proj") is driver
    assert engine.dialed.call_count == 1
    assert engine.state.get("device.proj.power") == "on"
    assert engine.state.get("device.proj.name") == "Main projector"
    assert engine.devices.get_device_config("proj")["name"] == "Main projector"


async def test_the_next_save_finds_nothing_left_to_change(engine):
    engine.project = _project("Projector")
    await engine._sync_devices()
    engine.project = _project("Main projector")
    await engine._sync_devices()
    driver = engine.devices.get_driver("proj")

    await engine._sync_devices()

    assert engine.devices.get_driver("proj") is driver
    assert engine.dialed.call_count == 1


async def test_a_new_name_with_a_new_address_still_re_adds_it(engine):
    engine.project = _project("Projector")
    await engine._sync_devices()
    driver = engine.devices.get_driver("proj")

    engine.project = _project("Main projector", host="192.0.2.11")
    await engine._sync_devices()

    assert engine.devices.get_driver("proj") is not driver
    assert engine.state.get("device.proj.name") == "Main projector"


async def test_a_switched_off_device_takes_its_new_name_too(engine):
    engine.project = _project("Projector", enabled=False)
    await engine._sync_devices()

    engine.project = _project("Main projector", enabled=False)
    await engine._sync_devices()

    assert engine.state.get("device.proj.name") == "Main projector"
    assert engine.devices.device_record("proj").status == "disabled"
