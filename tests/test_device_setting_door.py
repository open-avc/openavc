"""The one door a device setting is written through (``write_setting``).

Whoever writes it (the device page, the Device Setup dialog, the REST API,
the AI assistant), the door checks the value against the driver's
declaration, sends it when the device takes commands, queues it when the
device is away, and answers which it did. A setting the device cannot take
now is never refused for being offline: it waits in the device's queue. A
refused value is never queued, and neither is a login. Uses an invented
device (Acme).
"""

from __future__ import annotations

import pytest

from openavc.core.device_errors import DeviceNotFoundError
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.pending_settings import SecretSettingNotQueued, SettingWrite
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver, DeviceSettingValueError, UnknownDeviceSettingError
from openavc.drivers.registry import register_driver, unregister_driver


class _AcmePanel(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_panel",
        "name": "Acme Panel",
        "transport": "tcp",
        "state_variables": {},
        "commands": {},
        "device_settings": {
            "gain": {"type": "integer", "label": "Gain", "min": 0, "max": 100},
            "admin_pin": {"type": "string", "secret": True, "label": "Admin PIN"},
        },
    }

    def __init__(self, device_id, config, state, events):
        super().__init__(device_id, config, state, events)
        self.writes: list[tuple[str, object]] = []

    async def connect(self):
        self._connected = True
        self.state.set(f"device.{self.device_id}.connected", True, source="driver")

    async def disconnect(self):
        self._connected = False
        self.state.set(f"device.{self.device_id}.connected", False, source="driver")

    async def send_command(self, command, params=None):
        return True

    async def set_device_setting(self, key, value):
        self.writes.append((key, value))
        return True


@pytest.fixture
def manager():
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    return DeviceManager(state, events), state, events


def _running(manager, device_id: str = "panel1") -> _AcmePanel:
    dm, state, events = manager
    driver = _AcmePanel(device_id, {}, state, events)
    dm._devices[device_id] = driver
    dm._device_configs[device_id] = {"id": device_id, "driver": "acme_panel"}
    return driver


async def test_a_connected_device_is_sent_the_checked_value(manager):
    dm, _state, _events = manager
    driver = _running(manager)
    await driver.connect()

    written = await dm.write_setting("panel1", "gain", "40")

    assert written == SettingWrite(queued=False, value=40)
    assert driver.writes == [("gain", 40)]
    assert dm.queued_settings("panel1") == {}


async def test_a_device_that_is_away_queues_the_checked_value(manager):
    dm, _state, _events = manager
    driver = _running(manager)

    written = await dm.write_setting("panel1", "gain", "40")

    assert written == SettingWrite(queued=True, value=40)
    assert driver.writes == []
    assert dm.queued_settings("panel1") == {"gain": 40}


async def test_a_device_no_driver_runs_queues_it(manager):
    """Disabled, waiting for its driver, or its driver failed: away all the
    same, so the value waits for it rather than being refused as not found."""
    dm, _state, _events = manager
    dm._device_configs["panel2"] = {"id": "panel2", "driver": "acme_absent"}

    written = await dm.write_setting("panel2", "gain", 40)

    assert written == SettingWrite(queued=True, value=40)
    assert dm.queued_settings("panel2") == {"gain": 40}


async def test_a_value_the_driver_refuses_is_neither_sent_nor_queued(manager):
    dm, _state, _events = manager
    away = _running(manager, "panel1")
    up = _running(manager, "panel3")
    await up.connect()

    for device_id in ("panel1", "panel3"):
        with pytest.raises(DeviceSettingValueError, match="at most 100"):
            await dm.write_setting(device_id, "gain", 500)

    assert away.writes == [] and up.writes == []
    assert dm.queued_settings("panel1") == {} and dm.queued_settings("panel3") == {}


async def test_a_login_is_not_queued_for_a_device_that_is_away(manager):
    dm, _state, _events = manager
    _running(manager)

    with pytest.raises(SecretSettingNotQueued):
        await dm.write_setting("panel1", "admin_pin", "4821")

    assert dm.queued_settings("panel1") == {}


async def test_a_login_is_sent_to_a_connected_device(manager):
    dm, _state, _events = manager
    driver = _running(manager)
    await driver.connect()

    written = await dm.write_setting("panel1", "admin_pin", "4821")

    assert written == SettingWrite(queued=False, value="4821")
    assert driver.writes == [("admin_pin", "4821")]


async def test_a_device_that_drops_during_the_send_queues_it(manager):
    """The send raised because the device went away under it: the value
    waits for the reconnect, as one written a moment later would."""
    dm, _state, _events = manager
    driver = _running(manager)
    await driver.connect()

    async def dropped(key, value):
        await driver.disconnect()
        raise ConnectionError("Connection lost")

    driver.set_device_setting = dropped  # type: ignore[assignment]

    written = await dm.write_setting("panel1", "gain", 40)

    assert written == SettingWrite(queued=True, value=40)
    assert dm.queued_settings("panel1") == {"gain": 40}


async def test_a_failed_send_to_a_device_still_connected_is_raised(manager):
    dm, _state, _events = manager
    driver = _running(manager)
    await driver.connect()

    async def refused(key, value):
        raise ConnectionError("Connection reset")

    driver.set_device_setting = refused  # type: ignore[assignment]

    with pytest.raises(ConnectionError):
        await dm.write_setting("panel1", "gain", 40)
    assert dm.queued_settings("panel1") == {}


async def test_an_unknown_device_is_not_found(manager):
    dm, _state, _events = manager
    with pytest.raises(DeviceNotFoundError):
        await dm.write_setting("ghost", "gain", 40)


class _HeldPanel(_AcmePanel):
    """A connection that is up but held offline until the device answers."""

    held_offline = True


async def test_a_device_held_offline_is_sent_it(manager):
    """Its connection is open but held until it answers a poll, so a write
    goes out to it (accepts_commands), as a command does: the Power On that
    wakes a device quiet in standby must reach it."""
    dm, state, events = manager
    driver = _HeldPanel("panel1", {}, state, events)
    dm._devices["panel1"] = driver
    dm._device_configs["panel1"] = {"id": "panel1", "driver": "acme_panel"}

    written = await dm.write_setting("panel1", "gain", 40)

    assert written == SettingWrite(queued=False, value=40)
    assert driver.writes == [("gain", 40)]


class _AcmeLearner(BaseDriver):
    """Declares no settings until it connects: it learns them from the device."""

    DRIVER_INFO = {
        "id": "acme_learner", "name": "Acme Learner", "transport": "tcp",
        "state_variables": {}, "commands": {},
    }

    async def connect(self):
        return None

    async def disconnect(self):
        return None

    async def send_command(self, command, params=None):
        return True


@pytest.fixture
def installed():
    register_driver(_AcmePanel)
    register_driver(_AcmeLearner)
    yield
    unregister_driver("acme_panel")
    unregister_driver("acme_learner")


async def test_a_device_no_driver_runs_is_checked_against_its_installed_driver(manager, installed):
    """Disabled, or its driver failed: the installed driver's declaration
    refuses a bad value or a key it lacks, as the running driver's would."""
    dm, _state, _events = manager
    dm._device_configs["panel4"] = {"id": "panel4", "driver": "acme_panel"}

    with pytest.raises(DeviceSettingValueError, match="at most 100"):
        await dm.write_setting("panel4", "gain", 500)
    with pytest.raises(UnknownDeviceSettingError):
        await dm.write_setting("panel4", "gian", 40)
    assert dm.queued_settings("panel4") == {}

    assert await dm.write_setting("panel4", "gain", "40") == SettingWrite(queued=True, value=40)
    assert dm.queued_settings("panel4") == {"gain": 40}


async def test_a_driver_that_learns_its_settings_queues_them_as_given(manager, installed):
    """Its installed driver declares none until it connects, so the value
    is checked when it is sent."""
    dm, _state, _events = manager
    dm._device_configs["learn1"] = {"id": "learn1", "driver": "acme_learner"}

    assert await dm.write_setting("learn1", "level", 500) == SettingWrite(queued=True, value=500)
    assert dm.queued_settings("learn1") == {"level": 500}


async def test_the_queue_intake_sends_a_connected_device_its_queue_at_once(manager):
    """Queued for a device that is connected (the REST queue route): sent
    now, as a project that comes in with a queue is, never left waiting for
    a reconnect that may be days away."""
    dm, _state, _events = manager
    driver = _running(manager)
    await driver.connect()

    stored = await dm.store_pending_settings("panel1", {"gain": "40"})

    assert stored == {"gain": 40}
    assert driver.writes == [("gain", 40)]
    assert dm.queued_settings("panel1") == {}
