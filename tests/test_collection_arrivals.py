"""A driver's whole page in a running system: added before its device has said
what it has, and put on those the moment the equipment has listed them, in one
save, with a simulator's left alone. The hub is invented."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from openavc.core.collection import arrivals
from openavc.core.collection.place import Spot
from openavc.core.collection.project import Adding
from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import register_driver, unregister_driver
from tests.collection_helpers import page, project
from tests.collection_hub import hub, hub_driver, on, says
from tests.helpers import wait_for_condition
from tests.test_collection_examples import example, four


class _Hub(BaseDriver):
    """Lists its senders and receivers one at a time, the way a device's answer is read."""

    DRIVER_INFO: dict[str, Any] = {"id": "acme_hub", "transport": "tcp", "default_config": {"port": 5000}, **hub_driver()}
    LISTS: list[tuple[str, str]] = []

    async def connect(self) -> None:
        self._connected = True
        self.set_state("connected", True)
        await self.events.emit(f"device.connected.{self.device_id}")
        self.list_all()

    def list_all(self) -> None:
        for child_type, id_ in type(self).LISTS:
            self.register_child(child_type, id_, {"name": f"Room {id_}"})

    async def disconnect(self) -> None:
        self._connected = False
        self.set_state("connected", False)

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


def _lists(senders: str, receivers: str) -> list[tuple[str, str]]:
    return [*(("sender", id_) for id_ in senders.split()), *(("receiver", id_) for id_ in receivers.split())]


@pytest.fixture
async def engine(tmp_path, monkeypatch):
    """A system with the hub in its project, not connected yet, and its page added."""
    register_driver(_Hub)
    monkeypatch.setattr(arrivals, "TOGETHER_S", 0.1)
    monkeypatch.setattr(arrivals, "AGAIN_S", 0.1)
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(project(page("main"), devices=(hub(enabled=False),)).model_dump(mode="json")), encoding="utf-8")
    running = Engine(str(path))
    running.project = load_project(running.project_path)
    running._running = True
    running.collections.arrivals.start()
    await running.collections.add(example(), Adding("add-0001", Spot("main"), {}), None)
    yield running
    running.collections.arrivals.stop()
    await running.devices.remove_device("hub")
    unregister_driver("acme_hub")


def _on(engine: Engine):
    return [says(element) for element in engine.project.ui.pages[-1].elements]


async def _connect(engine: Engine, senders: str, receivers: str) -> None:
    _Hub.LISTS = _lists(senders, receivers)
    new = engine.project.model_copy(deep=True)
    new.devices[0].enabled = True
    await asyncio.wait_for(engine.apply_project(new), timeout=10)
    await wait_for_condition(lambda: engine.state.get("device.hub.connected") is True, message="the hub never connected")


async def test_it_is_put_on_what_the_device_lists_in_one_save(engine):
    before = engine._revision_counter
    await _connect(engine, "s1 s2 s3", "r1 r2")
    driver = engine.devices.get_driver("hub")
    # Nothing is watched for once the file holds the change, a moment after the page is on them.
    await wait_for_condition(lambda: not engine.collections.arrivals._watched, message="the page was never settled")
    assert _on(engine) == four(("s1", "s2"), ("r1", "r2"))
    assert engine._revision_counter == before + 2  # the device turned on, and this
    on_disk = load_project(engine.project_path)
    assert [says(element) for element in on_disk.ui.pages[-1].elements] == _on(engine) and on_disk.devices[0].examples == {}
    # The device runs on: nothing of it was set up again.
    assert engine.devices.get_driver("hub") is driver and driver.list_children("sender") == ["s1", "s2", "s3"]


async def test_what_is_still_missing_is_waited_for(engine):
    await _connect(engine, "s1", "r1 r2")
    await wait_for_condition(lambda: _on(engine)[0] == on("s1", "r1"))
    assert _on(engine)[1] == on("aa2", "r1")
    engine.devices.get_driver("hub").register_child("sender", "s0", {"name": "Lectern"})
    await wait_for_condition(lambda: _on(engine)[1] == on("s0", "r1"), message="the one that came later was never used")


async def test_a_simulators_are_used_as_they_are_and_the_equipments_take_their_place(engine):
    simulated = True
    engine.devices.redirected_to_simulator = lambda _device: simulated
    await _connect(engine, "aa1 aa2", "bb1 bb2")
    await asyncio.sleep(0.25)
    assert _on(engine) == four(("aa1", "aa2"), ("bb1", "bb2")) and engine.project.devices[0].examples
    driver = engine.devices.get_driver("hub")
    driver.forget_child_readings()
    simulated, _Hub.LISTS = False, _lists("s1 s2", "r1 r2")
    driver.list_all()
    await wait_for_condition(lambda: _on(engine) == four(("s1", "s2"), ("r1", "r2")), message="the simulator's were kept")


async def test_a_save_that_fails_is_tried_again(engine, monkeypatch):
    edit, tried = engine.apply_project_edit, []

    async def once_refused(*args, **kwargs):
        tried.append(1)
        if len(tried) == 1:
            raise OSError("The disk is full")
        return await edit(*args, **kwargs)

    monkeypatch.setattr(engine, "apply_project_edit", once_refused)
    await _connect(engine, "s1 s2", "r1 r2")
    await wait_for_condition(lambda: _on(engine) == four(("s1", "s2"), ("r1", "r2")), message="it was not tried again")
    assert len(tried) == 2


async def test_nothing_is_watched_for_once_it_stops(engine):
    engine.collections.arrivals.stop()
    await _connect(engine, "s1 s2", "r1 r2")
    await asyncio.sleep(0.25)
    assert _on(engine) == four(("aa1", "aa2"), ("bb1", "bb2"))
