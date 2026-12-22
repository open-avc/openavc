"""A value placed in a line of a device's protocol cannot start another line.

A YAML driver's ``send`` is one line, and what ends a line starts the next
command. So a name carrying a line break, a real one or one typed as an escape
(``\\n``), would send the device a second command of the person's own. A value
that is the whole line (a raw command) and one declared ``trim: false`` are
the driver saying the text goes out as given. Uses an invented mixer.
"""

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import CommandParamError, DeviceSettingValueError
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.one_line_values import adds_a_line

ACME_MIXER = {
    "id": "acme_mixer",
    "name": "Acme Mixer",
    "manufacturer": "Acme",
    "category": "audio",
    "version": "1.0.0",
    "transport": "tcp",
    "delimiter": "\\n",
    "default_config": {"host": "", "port": 4000},
    "config_schema": {"host": {"type": "string", "required": True, "label": "IP Address"}},
    "state_variables": {"unit_name": {"type": "string", "label": "Unit Name"}},
    "commands": {
        "set_name": {
            "label": "Set Name", "send": 'set name "{name}"\\n',
            "params": {"name": {"type": "string", "required": True}},
        },
        "set_source": {
            "label": "Set Source", "send": "set source {source}\\n",
            "params": {"source": {
                "type": "enum", "required": True,
                "values": ["hdmi", {"value": "usb\\r\\nset usb on", "label": "USB"}],
            }},
        },
        "set_bank": {
            "label": "Set Bank", "send": "set bank {bank}\\n",
            "params": {"bank": {
                "type": "string", "required": True, "map": {"A": "1\\nset bank ready"},
            }},
        },
        "send_data": {
            "label": "Send Data", "send": "data {port} {data}\\n",
            "params": {
                "port": {"type": "integer", "required": True},
                "data": {"type": "string", "required": True, "trim": False},
            },
        },
        "sign_on": {
            "label": "Sign On", "send": "login {password}\\n",
            "params": {"password": {"type": "string", "required": True}},
        },
        "raw_command": {
            "label": "Raw Command", "send": "{command}\\r\\n",
            "params": {"command": {"type": "string", "required": True}},
        },
        "extra": {"label": "Extra", "send": "extra {anything}\\n"},
    },
    "device_settings": {
        "unit_name": {
            "type": "string", "label": "Hall Name", "state_key": "unit_name",
            "write": {"send": "set unit {value}\\n"},
        },
    },
}


class FakeTransport:
    connected = True

    def __init__(self) -> None:
        self.sent: list[bytes] = []

    async def send(self, data: bytes) -> None:
        self.sent.append(data)


@pytest.fixture
def mixer():
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    cls = create_configurable_driver_class(ACME_MIXER)
    driver = cls("mix", {"host": "127.0.0.1", "port": 4000}, state, events)
    driver.transport = FakeTransport()
    return driver


LINE_BREAKS = ["a\nset mute off", "a\rset mute off", "a\\nset mute off", "a\\rset mute off", "a\\x0Aset mute off", "a\\x0dset"]


@pytest.mark.parametrize("name", LINE_BREAKS)
async def test_a_name_cannot_carry_a_second_command(mixer, name) -> None:
    with pytest.raises(CommandParamError, match=r"^Set Name: Name must be on one line\. Take out .* counts as one\)\.$"):
        await mixer.send_command("set_name", {"name": name})
    assert mixer.transport.sent == []


@pytest.mark.parametrize("name", ["Lead Vox", "Ünï ☃", "C:\\temp", "tab\\there", "a\\\\nb", "50\\x25", ""])
async def test_any_other_text_still_goes_out(mixer, name) -> None:
    await mixer.send_command("set_name", {"name": name})
    assert len(mixer.transport.sent) == 1
    assert mixer.transport.sent[0].count(b"\n") == 1


async def test_a_line_break_at_the_end_is_trimmed_as_before(mixer) -> None:
    await mixer.send_command("set_name", {"name": "Lead Vox\r\n"})
    assert mixer.transport.sent == [b'set name "Lead Vox"\n']


async def test_a_choice_outside_the_list_cannot_carry_one_either(mixer) -> None:
    with pytest.raises(CommandParamError, match="^Set Source: Source must be on one line"):
        await mixer.send_command("set_source", {"source": "hdmi\nset mute off"})
    assert mixer.transport.sent == []


async def test_a_value_the_driver_wrote_itself_goes_out_as_written(mixer) -> None:
    await mixer.send_command("set_source", {"source": "USB"})
    await mixer.send_command("set_bank", {"bank": "A"})
    assert mixer.transport.sent == [b"set source usb\r\nset usb on\n", b"set bank 1\nset bank ready\n"]


async def test_a_value_declared_as_given_goes_out_as_given(mixer) -> None:
    await mixer.send_command("send_data", {"port": 1, "data": "PWR ON\\r"})
    assert mixer.transport.sent == [b"data 1 PWR ON\r\n"]


async def test_a_raw_command_is_the_whole_line(mixer) -> None:
    await mixer.send_command("raw_command", {"command": "get a\\r\\nget b"})
    assert mixer.transport.sent == [b"get a\r\nget b\r\n"]


async def test_a_value_the_command_does_not_declare_is_held_to_it_too(mixer) -> None:
    with pytest.raises(CommandParamError, match="^Extra: Anything must be on one line"):
        await mixer.send_command("extra", {"anything": "x\ny"})


async def test_a_refused_password_is_not_quoted(mixer) -> None:
    with pytest.raises(CommandParamError) as refused:
        await mixer.send_command("sign_on", {"password": "hunter2\nreboot"})
    assert "hunter2" not in str(refused.value)


@pytest.mark.parametrize("name", LINE_BREAKS)
async def test_a_device_setting_is_held_to_it(mixer, name) -> None:
    with pytest.raises(DeviceSettingValueError, match=r"^Hall Name must be on one line"):
        await mixer.set_device_setting("unit_name", name)
    assert mixer.transport.sent == []


async def test_a_device_setting_on_one_line_is_written(mixer) -> None:
    await mixer.set_device_setting("unit_name", "Hall 2")
    assert mixer.transport.sent == [b"set unit Hall 2\n"]


@pytest.mark.parametrize(
    ("send", "expected"),
    [
        ("set name {name}\\r", True), ("{name}\\r", False), ("\\r{name}\\r", False), (" {name} \\r\\n", False),
        ("{name}", False), ("{name}{other}", True), ("({name})\\r", True),
    ],
)
def test_only_a_value_that_is_the_whole_line_may_hold_lines(send, expected) -> None:
    assert adds_a_line(send, "name", "a\nb") is expected
