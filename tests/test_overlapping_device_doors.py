"""Two doors to one device's connection at once: the later one has the last word.

Reconnect, a pause, a resume, a setup run, a save, the retry and the clean-up
of a drop each take time, and any two can overlap. Whatever the order, a
device that was removed or paused stays off the wire, one that is connected
keeps the connection it has, and one that reads online is being watched. An
invented device whose session opens no socket.
"""

from __future__ import annotations

import asyncio

import pytest

from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import _DRIVER_REGISTRY

DRIVER = "acme_overlap_widget"


class _Widget(BaseDriver):
    DRIVER_INFO = {
        "id": DRIVER, "name": "Acme Overlap Widget", "manufacturer": "Acme",
        "transport": "tcp", "default_config": {}, "commands": {},
        "state_variables": {}, "config_schema": {},
    }
    dial = login = sync = 0.0  # how long each takes
    closes: list[float] = []  # how long each close takes, in turn
    dials = 0
    refuses = False
    open: list["_Widget"] = []

    async def _create_transport(self, transport_type):
        type(self).dials += 1
        await asyncio.sleep(self.dial)
        if self.refuses:
            raise ConnectionRefusedError("refused")
        type(self).open.append(self)

    async def _post_connect(self):
        await asyncio.sleep(self.login)

    async def _initial_sync(self):
        await asyncio.sleep(self.sync)
        self.spawn_task(asyncio.sleep(3600))

    async def _close_session(self):
        await asyncio.sleep(self.closes.pop(0) if self.closes else 0)
        type(self).open = [one for one in self.open if one is not self]

    async def send_command(self, command, params=None):
        return None


CONFIG = {"id": "dev", "driver": DRIVER, "name": "Dev", "config": {"host": "192.0.2.40", "port": 4200}}


@pytest.fixture
async def dm():
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    manager = DeviceManager(state, events)
    manager._reconnect_delay = lambda device_id, attempt: 0.02

    async def reachable(*_):
        return None

    manager._probe_failure = reachable
    _DRIVER_REGISTRY[DRIVER] = _Widget
    yield manager
    _Widget.dial = _Widget.login = _Widget.sync = 0.0
    _Widget.closes = []
    _Widget.dials, _Widget.refuses = 0, False
    await manager.disconnect_all()
    _DRIVER_REGISTRY.pop(DRIVER, None)
    _Widget.open = []


async def _until(condition, timeout=2.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "not reached in time"
        await asyncio.sleep(0.002)


async def _retrying(dm) -> _Widget:
    """The device away, its retry waiting to try again."""
    _Widget.refuses = True
    await dm.add_device(CONFIG)
    _Widget.refuses = False
    return dm._devices["dev"]


async def _overtake_a_reconnect(dm, door) -> int:
    """Take ``door`` while a Reconnect is still signing in; the dials made by
    the time both have ended."""
    await dm.add_device(CONFIG)
    _Widget.login = 0.05
    _Widget.closes = [0.01] * 8
    reconnect = asyncio.ensure_future(dm.reconnect_device("dev"))
    await asyncio.sleep(0.02)
    await door("dev")
    await reconnect
    dialed = _Widget.dials
    await asyncio.sleep(0.2)
    return dialed


async def test_a_reconnect_overtaken_by_a_delete_leaves_no_connection(dm):
    await dm.add_device(CONFIG)
    _Widget.closes = [0.05]
    reconnect = asyncio.ensure_future(dm.reconnect_device("dev"))
    await asyncio.sleep(0.01)

    await dm.remove_device("dev")
    await reconnect

    assert _Widget.open == []
    assert dm.state.get("device.dev.connected") is None


async def test_a_pause_during_a_reconnect_keeps_the_device_off(dm):
    await _overtake_a_reconnect(dm, dm.pause_device)

    assert dm.is_paused("dev")
    assert "dev" not in dm._reconnect_tasks
    assert _Widget.open == []


async def test_a_second_reconnect_leaves_one_connection_and_no_retry(dm):
    dialed = await _overtake_a_reconnect(dm, dm.reconnect_device)

    assert dm.state.get("device.dev.connected") is True
    assert "dev" not in dm._reconnect_tasks
    assert _Widget.dials == dialed


async def test_a_setup_run_begun_while_the_retry_brings_the_device_up_hands_back_a_watched_one(dm):
    _Widget.sync = 0.1
    driver = await _retrying(dm)
    await _until(lambda: driver.get_state("connected"))

    await dm.begin_setup("dev", driver)
    await dm.end_setup("dev", driver)
    await _until(lambda: driver.get_state("connected"))
    await _until(lambda: driver._session_tasks)

    assert dm.state.get("device.dev.offline_reason") is None


async def test_commands_closer_together_than_a_connect_let_it_finish(dm):
    _Widget.dial = 0.1
    await _retrying(dm)

    for _ in range(12):
        dm.kick_reconnect("dev")
        await asyncio.sleep(0.03)

    assert dm.state.get("device.dev.connected") is True


async def test_a_device_paused_before_its_bring_up_is_not_dialed(dm):
    await dm.add_device(CONFIG, defer_connect=True)
    await dm.pause_device("dev")

    await dm.bring_up()

    assert dm.is_paused("dev")
    assert _Widget.dials == 0


async def test_a_resume_ends_the_retry_it_overtakes(dm):
    await _retrying(dm)

    await dm.resume_device("dev")
    dialed = _Widget.dials
    await asyncio.sleep(0.2)

    assert dm.state.get("device.dev.connected") is True
    assert _Widget.dials == dialed


async def test_the_clean_up_of_a_drop_leaves_the_next_connection_alone(dm):
    await dm.add_device(CONFIG)
    driver = dm._devices["dev"]
    heard = []
    dm.events.on("device.*connected.dev", lambda event, _payload: heard.append(event.split(".")[1]))
    _Widget.closes = [0.1]
    driver._handle_transport_disconnect()
    await asyncio.sleep(0.01)

    await dm.reconnect_device("dev")
    await asyncio.sleep(0.2)

    assert driver.get_state("connected") is True
    assert driver._session_tasks
    assert heard[-1] == "connected"
    assert _Widget.open == [driver]


async def test_a_stop_gives_every_device_its_time_at_once(dm):
    """One after another, a few slow devices used up the stop's bound and the
    rest were never signed out."""
    for i in range(6):
        await dm.add_device({**CONFIG, "id": f"dev{i}"})
    _Widget.closes = [0.1] * 6

    await asyncio.wait_for(dm.disconnect_all(), 0.35)

    assert _Widget.open == []
