"""What is written where something of a collection is not connected, or not set
yet: a name nothing has, which is refused before anything is sent."""

import pytest

from openavc.api.error_messages import describe_command_failure
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.macro_validation import macro_issues
from openavc.core.not_connected import closed_name, is_open, open_name
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver, CommandParamError


def test_a_name_is_opened_once_and_closed_to_what_it_was():
    assert open_name(open_name("amp")) == open_name("amp") != "amp"
    assert closed_name(open_name("amp")) == closed_name("amp") == "amp"
    assert [is_open(one) for one in (open_name("amp"), "amp", 2, None)] == [True, False, False, False]


@pytest.mark.parametrize("step, said", [
    ({"device": "amp", "command": open_name("mute")}, "Its command is not chosen yet."),
    ({"device": "amp", "command": "mute", "params": {"zone": open_name("02")}}, "One of its command's values is not chosen yet."),
    ({"device": open_name("amp"), "command": "mute", "params": {}}, None),
])
def test_a_step_with_something_still_to_choose_is_marked(step, said):
    found = macro_issues([{"action": "device.command", **step}], [])
    assert [one["message"] for one in found if one.get("refused") == "not_chosen"] == ([said] if said else [])


class _Widget(BaseDriver):
    """Takes any command name, as a driver that declares none does."""

    DRIVER_INFO = {"id": "acme_widget", "name": "Acme Widget", "transport": "tcp", "state_variables": {}, "commands": {}}

    async def connect(self):
        self._connected = True

    async def disconnect(self):
        self._connected = False

    async def send_command(self, command, params=None):
        self.sent = [*getattr(self, "sent", []), (command, params)]
        return True


@pytest.mark.asyncio
@pytest.mark.parametrize("device, command, params", [
    ("widget", open_name("mute"), {"state": "1"}), ("widget", "mute", {"zone": open_name("02")}), (open_name("widget"), "mute", None),
])
async def test_a_command_not_set_yet_is_refused_and_says_where_to_finish_it(device, command, params):
    manager = DeviceManager(StateStore(), EventBus())
    driver = _Widget("widget", {}, manager.state, manager.events)
    await driver.connect()
    manager._devices["widget"] = driver
    with pytest.raises(CommandParamError) as refused:
        await manager.send_command(device, command, params)
    said = describe_command_failure(refused.value, device, command, state=manager.state)
    assert said.programmer == "This is not set up yet. Finish it on the Collections tab of the UI Builder."
    assert said.panel == "This is not set up yet. Contact support."
    assert not hasattr(driver, "sent")
