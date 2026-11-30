"""The doors to a driver's held connection, and who may use them.

After a device stops answering, the automatic reconnect brings its next
connection up *held*: open, polled and probed, but offline until the device
answers. The hold's marks are the driver's own (drivers/liveness.py). The
device manager reaches it only through the public doors pinned here: it asks
for a held reconnect (``hold_next_connect_if_silent``), reads whether the
connection is held (``held_offline``), waits for the answer (``wait_for_answer``),
disconnects for a Reconnect pressed by hand without losing why the device
went away (``disconnect_keeping_silence``), and reads that reason
(``silence_verdict``). The last test fails any module that reaches into
another object's marks instead.

The device is invented and nothing dials: the driver hands connect a
stand-in transport.
"""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from typing import Any

import pytest

from openavc.core.connection_fault import NO_RESPONSE, ConnectionFault
from openavc.core.device_manager import DeviceManager
from openavc.core.device_reconnect import _ReconnectRun
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver

STOPPED = "The device stopped answering: 3 polls in a row."
OPENAVC_PACKAGE = Path(__file__).resolve().parents[1] / "openavc"

#: The marks behind a held connection, written and read by the driver alone.
HOLD_MARKS = frozenset({
    "_held", "_hold_next_connect", "_dropped_for_silence", "_silence_verdict",
    "_answer_waiter", "_wait_for_answer",
})


class _Link:
    """A transport that is up until closed."""

    def __init__(self) -> None:
        self.connected = True
        self.last_error = ""

    async def close(self) -> None:
        self.connected = False


class _AcmeProbed(BaseDriver):
    """An invented device with a liveness probe, so a reconnect after
    silence can be held (something will hear it answer). The probe is
    answered only once the test says so."""

    DRIVER_INFO: dict[str, Any] = {"id": "acme_probed", "transport": "tcp"}

    def __init__(self) -> None:
        super().__init__(
            "acme1", {"host": "192.0.2.5", "port": 7, "poll_interval": 0},
            StateStore(), EventBus(),
        )
        self.disconnect_error: BaseException | None = None
        self.answered = asyncio.Event()

    async def send_command(self, command: str, params: dict[str, Any] | None = None) -> Any:
        return None

    async def _create_transport(self, transport_type: str) -> None:
        self.transport = _Link()

    async def _liveness_probe(self) -> None:
        await self.answered.wait()

    async def disconnect(self) -> None:
        await super().disconnect()
        if self.disconnect_error is not None:
            raise self.disconnect_error


def _dropped_for_silence(driver: _AcmeProbed) -> ConnectionFault:
    """What a drop for silence leaves (_drop_stopped_answering), set without
    the disconnect handler, which would start a teardown of its own."""
    verdict = ConnectionFault(NO_RESPONSE, STOPPED)
    driver._silence_verdict = verdict
    driver._dropped_for_silence = True
    return verdict


# --- held_offline -----------------------------------------------------------------


async def test_a_reconnect_after_silence_reads_held_until_the_device_answers():
    driver = _AcmeProbed()
    _dropped_for_silence(driver)
    assert driver.held_offline is False

    driver.hold_next_connect_if_silent()
    await driver.connect()
    try:
        assert driver.held_offline is True
        assert driver.get_state("connected") is False
        driver.answered.set()
        assert await driver.wait_for_answer() is True
        assert driver.held_offline is False
        assert driver.get_state("connected") is True
    finally:
        await driver.disconnect()


async def test_held_offline_is_read_only():
    driver = _AcmeProbed()
    with pytest.raises(AttributeError):
        driver.held_offline = True  # type: ignore[misc]
    with pytest.raises(AttributeError):
        driver.silence_verdict = None  # type: ignore[misc]


class _AcmeAnswersThenCloses(_AcmeProbed):
    """Answers its probe and closes the connection in one breath: the link's
    reader takes the reply and the close before the probe's task runs on."""

    async def _liveness_probe(self) -> None:
        await self.answered.wait()
        self.transport.connected = False
        self._handle_transport_disconnect()


async def test_a_held_connection_that_closes_as_the_device_answers_stays_offline():
    """The drop came first, so the reconnect waiting on the hold is told the
    connection closed, and nothing reads connected on a dead link (the device
    manager starts no reconnect for a device that reads connected)."""
    driver = _AcmeAnswersThenCloses()
    _dropped_for_silence(driver)
    driver.hold_next_connect_if_silent()
    await driver.connect()
    try:
        driver.answered.set()
        assert await driver.wait_for_answer() is False
        assert driver.get_state("connected") is False
    finally:
        await driver.disconnect()


async def test_the_device_manager_tries_again_when_a_held_connection_closes_as_the_device_answers():
    """Through the automatic reconnect: the attempt is a failed one, so the
    loop tries again, and the drop's disconnect does not leave the device
    reading connected with nothing retrying it."""
    driver = _AcmeAnswersThenCloses()
    manager = DeviceManager(driver.state, driver.events)
    manager._devices["acme1"] = driver
    manager._device_configs["acme1"] = {
        "id": "acme1", "driver": "acme_probed", "config": driver.config,
    }
    _dropped_for_silence(driver)
    driver.answered.set()
    try:
        finished = await manager._dial_attempt("acme1", driver, _ReconnectRun())
        for _ in range(20):  # the drop's cleanup and its disconnect event
            await asyncio.sleep(0)
        assert finished is False
        assert driver.get_state("connected") is False
    finally:
        await manager.disconnect_all()


# --- hold_next_connect_if_silent ----------------------------------------------


async def test_a_device_never_dropped_for_silence_connects_announced():
    driver = _AcmeProbed()

    driver.hold_next_connect_if_silent()
    await driver.connect()
    try:
        assert driver.held_offline is False
        assert driver.get_state("connected") is True
    finally:
        await driver.disconnect()


async def test_the_ask_lasts_one_connect():
    driver = _AcmeProbed()
    _dropped_for_silence(driver)
    driver.hold_next_connect_if_silent()
    await driver.connect()
    await driver.disconnect()

    await driver.connect()
    try:
        assert driver.held_offline is False
        assert driver.get_state("connected") is True
    finally:
        await driver.disconnect()


# --- wait_for_answer ----------------------------------------------------------


async def test_waiting_on_a_held_connection_nothing_asks_announces_it():
    driver = _AcmeProbed()
    _dropped_for_silence(driver)
    driver.hold_next_connect_if_silent()
    await driver.connect()
    try:
        driver._stop_health_loop()  # nothing asks the device anything now
        assert await driver.wait_for_answer() is True
        assert driver.held_offline is False
        assert driver.get_state("connected") is True
    finally:
        await driver.disconnect()


async def test_waiting_with_no_hold_reads_whether_the_device_is_connected():
    driver = _AcmeProbed()
    assert await driver.wait_for_answer() is False
    await driver.connect()
    try:
        assert await driver.wait_for_answer() is True
    finally:
        await driver.disconnect()


# --- disconnect_keeping_silence and silence_verdict ---------------------------


async def test_a_reconnect_by_hand_keeps_why_the_device_went_away():
    driver = _AcmeProbed()
    await driver.connect()
    verdict = _dropped_for_silence(driver)
    assert driver.silence_verdict is verdict

    await driver.disconnect_keeping_silence()

    assert driver.silence_verdict is verdict
    assert driver.get_state("connected") is False
    # Only the sentence is kept: the attempt it makes is a fresh one,
    # announced as soon as it is up.
    driver.hold_next_connect_if_silent()
    await driver.connect()
    try:
        assert driver.held_offline is False
        assert driver.get_state("connected") is True
        assert driver.silence_verdict is None
    finally:
        await driver.disconnect()


async def test_the_sentence_is_kept_when_the_disconnect_fails():
    driver = _AcmeProbed()
    await driver.connect()
    verdict = _dropped_for_silence(driver)
    driver.disconnect_error = OSError("the link would not close")

    with pytest.raises(OSError):
        await driver.disconnect_keeping_silence()

    assert driver.silence_verdict is verdict


async def test_a_plain_disconnect_forgets_it():
    driver = _AcmeProbed()
    await driver.connect()
    _dropped_for_silence(driver)

    await driver.disconnect()

    assert driver.silence_verdict is None


# --- who may touch the marks --------------------------------------------------


_ATTRIBUTE_CALLS = frozenset({"getattr", "setattr", "hasattr"})


def _mark_on_another_object(node: ast.AST) -> str | None:
    """``x._held`` and the like, on anything but ``self``."""
    if not isinstance(node, ast.Attribute) or node.attr not in HOLD_MARKS:
        return None
    if isinstance(node.value, ast.Name) and node.value.id == "self":
        return None
    return f".{node.attr}"


def _mark_named_in_a_call(node: ast.AST) -> str | None:
    """``getattr(x, "_held", ...)`` and the like."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        return None
    if node.func.id not in _ATTRIBUTE_CALLS or len(node.args) < 2:
        return None
    name = node.args[1]
    if isinstance(name, ast.Constant) and name.value in HOLD_MARKS:
        return f"{node.func.id}(..., {name.value!r})"
    return None


def _reaches_into_another_objects_marks(tree: ast.AST) -> list[str]:
    """Each place ``tree`` reads or writes a hold mark on anything but
    ``self``."""
    found: list[str] = []
    for node in ast.walk(tree):
        hit = _mark_on_another_object(node) or _mark_named_in_a_call(node)
        if hit:
            found.append(f"line {node.lineno}: {hit}")
    return found


def test_no_module_reaches_into_another_objects_hold_marks():
    reaching = {}
    for path in sorted(OPENAVC_PACKAGE.rglob("*.py")):
        if "node_modules" in path.parts:
            continue
        found = _reaches_into_another_objects_marks(ast.parse(path.read_text(encoding="utf-8")))
        if found:
            reaching[path.relative_to(OPENAVC_PACKAGE).as_posix()] = found
    assert reaching == {}, (
        "A held connection's marks are the driver's own (drivers/liveness.py): "
        "ask held_offline, silence_verdict, hold_next_connect_if_silent(), "
        "wait_for_answer() or disconnect_keeping_silence() instead"
    )
