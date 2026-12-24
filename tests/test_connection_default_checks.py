"""A connection default no device can connect with is refused where a driver
is written.

A driver's ``default_config`` reaches every device added on it, so a timeout
of "abc" there leaves each of them offline: the connect refuses it before
anything is dialed. ``connection_settings.py`` holds which settings each
transport reads and what each reads as, and the checker asks it at the
author's doors. The sweep below puts one corpus of values through both, a
connect and the checker, and holds them to one answer, setting by setting.

An invented device throughout.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from openavc.core.connection_fault import INVALID_CONFIG
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers import transport_ladder
from openavc.drivers.avcdriver_semantic import check_driver_definition
from openavc.drivers.base import BaseDriver, ConnectionFaultError
from openavc.drivers.connection_settings import (
    NUMBER_SETTINGS,
    connection_setting_errors,
)
from openavc.drivers.driver_loader import validate_driver_definition
from openavc.drivers.python_info import (
    UNEVALUATED,
    check_python_driver_info,
    python_driver_info_issues,
    python_driver_reference_skips,
)

INF, NAN = float("inf"), float("nan")

#: What each transport's connect opens with, replaced so nothing is dialed.
DIALS = (
    "openavc.transport.tcp.TCPTransport.create",
    "openavc.transport.serial_transport.SerialTransport.create",
    "openavc.transport.ssh.SSHTransport.create",
    "openavc.transport.mqtt.MQTTTransport.create",
    "openavc.transport.gpio.GPIOTransport.create",
    "openavc.transport.udp.UDPTransport.open",
    "openavc.transport.osc.OSCTransport.open",
    "openavc.transport.http_client.HTTPClientTransport.open",
    "openavc.transport.snmp.SNMPTransport.open",
)

#: A config each transport connects with, before one setting is changed.
GOOD = {"host": "192.0.2.10", "port": 5500, "username": "admin", "ssh_auth_method": "password"}
GOOD_SERIAL = {"port": "/dev/ttyUSB0"}
GOOD_GPIO = {"chip": "/dev/gpiochip0"}

SETTINGS = sorted(
    {key for keys in NUMBER_SETTINGS.values() for key in keys}
    | {"port", "listen_port", "delimiter", "default_headers"}
)
VALUES = [
    "abc", "5", " 5 ", "1e3", "", None, 0, 5, 2.5, -1, 70000, INF, NAN, True, False,
    13, [13, 10], {"X-Widget": "1"}, "\r\n", "\ud800",
]


def _good(transport: str) -> dict[str, Any]:
    return dict({"serial": GOOD_SERIAL, "gpio": GOOD_GPIO}.get(transport, GOOD))


def _yaml(transport: str = "tcp", **over: Any) -> dict[str, Any]:
    return {
        "id": "acme_widget", "name": "Acme Widget", "manufacturer": "Acme",
        "category": "utility", "version": "1.0.0", "author": "Acme",
        "description": "An invented device.", "transport": transport,
        "default_config": _good(transport), "config_schema": {}, "state_variables": {},
        "responses": [], "commands": {}, **over,
    }


def _refused(
    transport: str = "tcp", info: dict[str, Any] | None = None, /, **defaults: Any,
) -> list[str]:
    """What the author's doors refuse in a driver with these defaults."""
    driver = _yaml(transport, **(info or {}))
    driver["default_config"] = {**driver["default_config"], **defaults}
    return validate_driver_definition(driver, strict=True)


# --- the checker and the connect give one answer ----------------------------------


async def _setting_the_connect_refuses(transport: str, config: dict[str, Any]) -> str | None:
    """Build a device's connection from ``config``: the setting refused, ""
    for a refusal that names none, or None when the transport was opened."""

    class _AcmeWidget(BaseDriver):
        DRIVER_INFO = {"id": "acme_widget", "name": "Acme Widget", "transport": transport}

        async def send_command(self, command: str, params: dict | None = None) -> Any:
            return None

        async def _connect_verify(self, attempt: object, transport_type: str) -> None:
            """Nothing was dialed, so there is nothing to check."""

    device = _AcmeWidget("w1", config, StateStore(), EventBus())
    device._connect_attempt = attempt = object()
    try:
        await device._connect_establish(attempt, transport)
    except ConnectionFaultError as refusal:
        assert refusal.fault_code == INVALID_CONFIG
        return getattr(refusal, "setting", None) or ""
    return None


def _checked(transport: str, config: dict[str, Any]) -> list[str]:
    found = connection_setting_errors({"transport": transport, "default_config": config})
    return [key for key, _ in found]


def _port_is_left_alone(transport: str, value: Any) -> bool:
    """A blank port asks the integrator for one, port 0 on HTTP is left to a
    Python driver that owns its session and reads it as "work it out", and a
    serial port is a device path, the transport's own to read."""
    return transport == "serial" or value in (None, "") or (transport, value) == ("http", 0)


def _check_goes_ahead(value: Any) -> bool:
    """The connect check's timeout goes ahead on true, false and an infinity,
    numbers to Python, as it always has (false turned the check off), and an
    author is asked for a number."""
    return isinstance(value, bool) or (isinstance(value, float) and not math.isfinite(value))


def _parts_on_purpose(transport: str, setting: str, value: Any) -> bool:
    """Whether the checker and the connect give two answers for a reason."""
    if setting == "port":
        return _port_is_left_alone(transport, value)
    return setting == "verify_timeout" and _check_goes_ahead(value)


@pytest.fixture
def nothing_is_dialed(monkeypatch, tmp_path):
    monkeypatch.setattr("openavc.system_config.get_data_dir", lambda: tmp_path)
    for dial in DIALS:
        monkeypatch.setattr(dial, AsyncMock())


@pytest.mark.parametrize("transport", sorted(NUMBER_SETTINGS))
@pytest.mark.parametrize("setting", SETTINGS)
async def test_the_checker_refuses_what_the_connect_refuses(transport, setting, nothing_is_dialed):
    for value in VALUES:
        if _parts_on_purpose(transport, setting, value):
            continue
        config = {**_good(transport), setting: value}
        by_connect = await _setting_the_connect_refuses(transport, config)
        assert _checked(transport, config) == ([] if by_connect is None else [by_connect]), value


@pytest.mark.usefixtures("nothing_is_dialed")
@pytest.mark.parametrize(
    "transport, setting, value, answers",
    [
        ("tcp", "port", "", ([], "")),
        ("http", "port", 0, ([], "port")),
        ("serial", "port", "COM3", ([], None)),
        ("osc", "verify_timeout", False, (["verify_timeout"], None)),
        ("osc", "verify_timeout", INF, (["verify_timeout"], None)),
    ],
)
async def test_where_the_two_part_on_purpose(transport, setting, value, answers):
    assert _parts_on_purpose(transport, setting, value)
    config = {**_good(transport), setting: value}
    by_connect = await _setting_the_connect_refuses(transport, config)
    assert (_checked(transport, config), by_connect) == answers


def test_the_corpus_is_refused_and_taken_on_every_transport():
    """A sweep over values nothing refuses passes for free."""
    for transport, settings in NUMBER_SETTINGS.items():
        for setting in settings:
            answers = {
                bool(connection_setting_errors(
                    {"transport": transport, "default_config": {**_good(transport), setting: value}}
                ))
                for value in VALUES
            }
            assert answers == {True, False}, (transport, setting)


def test_every_transport_a_connect_builds_has_its_settings_listed():
    assert set(NUMBER_SETTINGS) == set(transport_ladder._BUILDERS)


def test_every_number_a_connect_reads_is_listed():
    """A builder that starts reading a number the table does not name would
    leave the checker silent on it."""
    drivers = Path(transport_ladder.__file__).parent
    read = {
        key
        for name in ("transport_ladder.py", "setting_refusals.py")
        for key in re.findall(
            r'number_setting\(\s*\w+,\s*"(\w+)"', (drivers / name).read_text(encoding="utf-8"),
        )
    }
    assert read == {key for keys in NUMBER_SETTINGS.values() for key in keys}


# --- what an author is told ---------------------------------------------------------


@pytest.mark.parametrize(
    "transport, setting, value, said",
    [
        ("tcp", "timeout", "abc", "'abc' is not a number; write the seconds as a number, such as 5"),
        ("http", "timeout", "abc", "'abc' is not a number; write the seconds as a number, such as 5"),
        ("tcp", "inter_command_delay", "x", "'x' is not a number; write the seconds as a number, such as 0.1"),
        ("ssh", "connect_timeout", True, "True is not a number; write the seconds as a number, such as 15"),
        ("mqtt", "keepalive", "often", "'often' is not a number; write the seconds as a number, such as 60"),
        ("snmp", "retries", "two", "'two' is not a number; write a whole number, such as 1"),
        ("osc", "verify_timeout", "abc", "'abc' is not a number; write the seconds as a number, such as 3, or 0 to skip the check"),
        ("tcp", "port", "telnet", "'telnet' is not a port number; write a number from 1 to 65535"),
        ("osc", "listen_port", "zz", "'zz' is not a port number; write a number from 1 to 65535, or 0 for the port it sends from"),
        ("tcp", "delimiter", 13, "13 is not text; write the line ending as text, such as \"\\r\" or \"\\r\\n\""),
        ("http", "default_headers", "abc", "'abc' is not a set of headers; write each header as a name and a value"),
        ("tcp", "transport", "pigeon", "'pigeon' is not a transport; write tcp, serial, udp, osc, http, ssh, mqtt, snmp or gpio"),
    ],
)
def test_the_refusal_names_the_setting_and_what_to_write(transport, setting, value, said):
    found = connection_setting_errors(
        {"transport": transport, "default_config": {**_good(transport), setting: value}}
    )
    assert found == [(setting, f"default_config.{setting}: {said}")]


def test_a_yaml_driver_is_refused_and_a_good_one_is_not():
    assert _refused() == []
    assert _refused(timeout="abc") == [
        "default_config.timeout: 'abc' is not a number; write the seconds as a number, such as 5"
    ]


def test_each_bad_setting_is_named():
    found = _refused(timeout="abc", port="telnet", delimiter=13)
    assert [line.split(":")[0] for line in found] == [
        "default_config.timeout", "default_config.port", "default_config.delimiter",
    ]


def test_the_builder_is_told_which_field_it_is():
    """The Builder's save sorts a refusal onto its tab by the place."""
    driver = _yaml()
    driver["default_config"]["timeout"] = "abc"
    verdict = check_driver_definition(driver)
    assert verdict.notices.tags == ["default_config.timeout"]


def test_a_driver_already_installed_still_loads_and_is_named():
    driver = _yaml()
    driver["default_config"]["timeout"] = "abc"
    assert validate_driver_definition(driver, strict=False) == []
    verdict = check_driver_definition(driver)
    assert list(verdict.errors) == []
    assert len(verdict.notices) == 1


# --- only what a device of this driver reads ----------------------------------------


def test_a_setting_the_transport_does_not_read_is_the_driver_s_own():
    """A driver may keep a setting of its own under the name another
    transport reads: a keepalive switch on a UDP driver is not MQTT's."""
    assert _refused("udp", keepalive=True, timeout="slow", retries="many") == []
    assert _refused("tcp", listen_port="zz", default_headers="abc") == []


def test_every_transport_a_device_can_be_set_to_is_read():
    both = {"transports": ["udp", "tcp"]}
    assert len(_refused("udp", both, timeout="abc")) == 1
    picked = {"config_schema": {"transport": {
        "type": "enum", "label": "Connection", "values": ["udp", "tcp"],
    }}}
    assert len(_refused("udp", picked, timeout="abc")) == 1
    assert len(_refused("udp", transport="TCP", timeout="abc")) == 1


def test_a_driver_offered_over_serial_may_hold_a_device_path():
    both = {"transports": ["tcp", "serial"]}
    assert _refused("tcp", both, port="COM3") == []
    assert _refused("serial", port="COM3") == []


def test_a_blank_default_asks_the_integrator():
    assert _refused(port="", timeout="", delimiter=None) == []


def test_the_driver_s_own_line_ending_is_the_one_read():
    """Its ``delimiter`` wins over default_config's, which nothing reads."""
    assert _refused("tcp", {"delimiter": "\r"}, delimiter=13) == []


def test_defaults_that_are_no_mapping_are_another_check_s():
    for defaults in (None, [], "abc", 5):
        assert connection_setting_errors({"transport": "tcp", "default_config": defaults}) == []
    assert connection_setting_errors({"transport": "tcp"}) == []


# --- a Python driver's DRIVER_INFO ---------------------------------------------------


def _info(**over: Any) -> dict[str, Any]:
    return {
        "id": "acme_widget", "name": "Acme Widget", "manufacturer": "Acme",
        "category": "utility", "version": "1.0.0", "author": "Acme",
        "description": "An invented device.", "transport": "tcp",
        "default_config": {"host": "", "port": 5500}, "config_schema": {},
        "state_variables": {}, "commands": {}, **over,
    }


def test_a_python_driver_is_refused_where_written_and_named_where_loaded():
    driver = _info(default_config={"host": "", "port": 5500, "timeout": "abc"})
    said = ["default_config.timeout: 'abc' is not a number; write the seconds as a number, such as 5"]
    assert python_driver_info_issues(driver) == said
    assert check_python_driver_info(driver).errors == []
    assert check_python_driver_info(driver).notices == said


def test_a_default_worked_out_in_code_is_not_judged():
    driver = _info(default_config={"host": "", "port": 5500, "timeout": UNEVALUATED})
    assert python_driver_info_issues(driver) == []
    assert python_driver_reference_skips(driver) == [
        "default_config.timeout (holds a value that could not be read from the source)"
    ]


def test_transports_worked_out_in_code_leave_the_defaults_alone():
    """One of them may be serial, whose port is a device path."""
    driver = _info(transports=UNEVALUATED, default_config={"host": "", "port": "COM3"})
    assert python_driver_info_issues(driver) == []
    assert any("transports" in line for line in python_driver_reference_skips(driver))


def test_a_python_driver_s_port_0_is_its_own_to_read():
    assert python_driver_info_issues(_info(transport="http", default_config={"port": 0})) == []
