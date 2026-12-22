"""The GPIO transport against the computer's pins, with python-periphery
replaced by a stand-in.

The stand-in's line objects are what periphery's are to the transport: a
constructor taking the chip, line, direction and settings; ``read``,
``write``, ``read_event``, ``close``; and an ``fd`` the event loop watches. The
fd is a pipe, so a byte written to it is an edge the kernel reported, and the
loop's real reader path runs.
"""

from __future__ import annotations

import asyncio
import errno
import os
import re
import sys
import types

import pytest

from openavc.core.connection_fault import ConnectionFaultError
from openavc.transport import gpio_chips
from openavc.transport.gpio import GPIOTransport


class _GPIOError(OSError):
    pass


class _Line:
    """One claimed line, as periphery's GPIO object is to the transport."""

    refuse: int | None = None  # errno the next constructor raises
    no_edges: int | None = None  # errno a claim asking for edges raises
    lines = 64  # how many the chip has; one past them is refused every time
    made: list[_Line] = []

    def __init__(self, path, line, direction, label=None, **settings):
        if line >= _Line.lines:
            raise _GPIOError(errno.EINVAL, os.strerror(errno.EINVAL))
        if _Line.refuse is not None:
            code, _Line.refuse = _Line.refuse, None
            raise _GPIOError(code, os.strerror(code))
        if _Line.no_edges is not None and settings.get("edge"):
            raise _GPIOError(_Line.no_edges, os.strerror(_Line.no_edges))
        self.path, self.line, self.direction = path, line, direction
        self.label, self.settings = label, settings
        self.level = direction == "high"
        self.writes: list[bool] = []
        self.closed = False
        self._read_end, self._write_end = os.pipe() if direction == "in" else (None, None)
        _Line.made.append(self)

    @property
    def fd(self):
        return None if self.closed else self._read_end

    def read(self):
        return self.level

    def write(self, value):
        self.level = value
        self.writes.append(value)

    def read_event(self):
        os.read(self._read_end, 1)

    def edge(self, level):
        """The contact moved to ``level`` and the kernel reported an edge."""
        self.level = level
        os.write(self._write_end, b"e")

    def close(self):
        self.closed = True
        for fd in (self._read_end, self._write_end):
            if fd is not None:
                os.close(fd)


# Watching an input hands the line's fd to the event loop's add_reader, which
# Windows's loop does not have (and select there takes only sockets). The
# chip is Linux's, so the transport never gets that far on Windows.
watches_inputs = pytest.mark.skipif(
    sys.platform == "win32", reason="an input's fd is watched by add_reader, which Windows lacks"
)


@pytest.fixture
def pins(tmp_path, monkeypatch):
    """A Linux computer with periphery installed and a chip at the path
    returned."""
    module = types.ModuleType("periphery")
    module.GPIO = _Line
    module.GPIOError = _GPIOError
    monkeypatch.setitem(sys.modules, "periphery", module)
    monkeypatch.setattr(gpio_chips, "_on_linux", lambda: True)
    _Line.made = []
    _Line.refuse = None
    _Line.no_edges = None
    chip = tmp_path / "gpiochip0"
    chip.write_bytes(b"")
    return str(chip)


def _line(number: int) -> _Line:
    return next(made for made in reversed(_Line.made) if made.line == number)


async def _settle(seconds: float = 0.05) -> None:
    await asyncio.sleep(seconds)


async def _opened(chip: str, **kwargs) -> GPIOTransport:
    return await GPIOTransport.create(chip=chip, name="acme1", **kwargs)


# --- what refuses a device before any line is claimed ------------------------


async def test_a_computer_that_is_not_linux_is_refused_in_words(monkeypatch):
    monkeypatch.setattr(gpio_chips, "_on_linux", lambda: False)
    with pytest.raises(ConnectionFaultError, match="GPIO devices work only when OpenAVC runs on Linux") as caught:
        await GPIOTransport.create(chip="/dev/gpiochip0")
    assert caught.value.fault_code == "invalid_config"


async def test_a_server_without_the_pin_library_says_how_to_install_it(monkeypatch):
    monkeypatch.setattr(gpio_chips, "_on_linux", lambda: True)
    monkeypatch.setitem(sys.modules, "periphery", None)
    with pytest.raises(ConnectionFaultError, match="pip install python-periphery") as caught:
        await GPIOTransport.create(chip="/dev/gpiochip0")
    assert caught.value.fault_code == "client_missing"


async def test_a_chip_that_is_not_there_is_named(pins, tmp_path):
    missing = str(tmp_path / "gpiochip9")
    with pytest.raises(ConnectionFaultError, match=re.escape(f"There's no GPIO chip at {missing}")) as caught:
        await GPIOTransport.create(chip=missing)
    assert caught.value.fault_code == "unreachable"


# --- inputs ---------------------------------------------------------------------


@watches_inputs
async def test_an_input_reports_each_value_it_settles_on(pins):
    transport = await _opened(pins)
    heard: list[tuple[int, bool]] = []
    assert await transport.watch_input(17, lambda line, value: heard.append((line, value))) is False

    _line(17).edge(True)
    await _settle()
    _line(17).edge(True)  # an edge that left the value where it was
    await _settle()
    _line(17).edge(False)
    await _settle()

    assert heard == [(17, True), (17, False)]
    await transport.close()


async def _reports_of_a_bouncing_contact(chip, move, gap, debounce):
    """What the driver hears of a contact ``move`` bounces to on, before and
    after it has held for ``debounce``."""
    transport = await _opened(chip)
    heard: list[bool] = []
    await transport.watch_input(17, lambda line, value: heard.append(value), debounce=debounce)
    for level in (True, False, True, False, True):
        move(_line(17), level)
        await asyncio.sleep(gap)
    before = list(heard)
    await _settle(debounce * 3)
    await transport.close()
    return before, heard


@watches_inputs
async def test_a_bouncing_contact_is_reported_once_after_it_holds(pins):
    reports = await _reports_of_a_bouncing_contact(pins, _Line.edge, gap=0.005, debounce=0.05)
    assert reports == ([], [True])


@watches_inputs
async def test_an_input_is_claimed_with_its_pull_and_level(pins):
    transport = await _opened(pins)
    await transport.watch_input("17", lambda line, value: None, bias="pull_up", active_low=True)

    line = _line(17)
    assert (line.direction, line.label) == ("in", "openavc:acme1")
    assert line.settings == {"edge": "both", "bias": "pull_up", "inverted": True}
    await transport.close()


@watches_inputs
async def test_an_async_handler_runs_once_per_change_in_order(pins):
    transport = await _opened(pins)
    heard: list[bool] = []

    async def on_change(line, value):
        await asyncio.sleep(0.01)
        heard.append(value)

    await transport.watch_input(17, on_change)
    _line(17).edge(True)
    await asyncio.sleep(0.002)
    _line(17).edge(False)
    await _settle(0.1)

    assert heard == [True, False]
    await transport.close()


@watches_inputs
async def test_a_handler_that_raises_does_not_stop_the_next_report(pins):
    transport = await _opened(pins)
    heard: list[bool] = []

    def on_change(line, value):
        heard.append(value)
        raise RuntimeError("handler bug")

    await transport.watch_input(17, on_change)
    _line(17).edge(True)
    await _settle()
    _line(17).edge(False)
    await _settle()

    assert heard == [True, False]
    await transport.close()


@pytest.fixture
def pins_without_edges(pins, monkeypatch):
    """A chip that cannot report an input's changes: the kernel refuses a
    claim that asks for them the way it refuses a chip that is not there."""
    monkeypatch.setattr(gpio_chips, "SAMPLE_SECONDS", 0.01)
    _Line.no_edges = errno.ENXIO
    return pins


async def test_an_input_whose_chip_reports_no_changes_is_read_on_a_timer(pins_without_edges):
    transport = await _opened(pins_without_edges)
    heard: list[tuple[int, bool]] = []
    first = await transport.watch_input(
        17, lambda line, value: heard.append((line, value)), bias="pull_up", active_low=True,
    )
    assert first is False
    assert _line(17).settings == {"bias": "pull_up", "inverted": True}

    _line(17).level = True
    await _settle()
    _line(17).level = False
    await _settle()

    assert heard == [(17, True), (17, False)]
    await transport.close()
    assert _line(17).closed


async def test_a_timed_input_still_waits_out_a_bouncing_contact(pins_without_edges):
    def move(line, level):
        line.level = level

    reports = await _reports_of_a_bouncing_contact(pins_without_edges, move, gap=0.03, debounce=0.1)
    assert reports == ([], [True])


async def test_a_released_timed_input_is_read_no_more(pins_without_edges):
    transport = await _opened(pins_without_edges)
    heard: list[int] = []
    await transport.watch_input(17, lambda line, value: heard.append(line))
    await transport.watch_input(18, lambda line, value: heard.append(line))
    await transport.release(17)

    _line(17).level = _line(18).level = True
    await _settle()

    assert heard == [18]
    await transport.close()


async def test_a_timed_input_whose_chip_goes_tells_the_driver_once(pins_without_edges):
    dropped: list[str] = []
    transport = await _opened(pins_without_edges, on_disconnect=lambda: dropped.append("lost"))
    await transport.watch_input(17, lambda line, value: None)
    await transport.watch_input(18, lambda line, value: None)

    def gone():
        raise _GPIOError(errno.ENODEV, os.strerror(errno.ENODEV))

    _line(17).read = _line(18).read = gone
    await _settle()

    assert dropped == ["lost"]
    assert "is no longer available" in transport.last_error
    await transport.close()


@pytest.mark.parametrize("code", [errno.EBUSY, errno.EACCES])
async def test_a_refusal_that_is_not_about_changes_is_not_tried_again(pins, code):
    transport = await _opened(pins)
    _Line.refuse = code
    with pytest.raises(ConnectionFaultError) as caught:
        await transport.watch_input(17, lambda line, value: None)
    assert caught.value.fault_code == "unreachable"
    assert _Line.made == []
    await transport.close()


async def test_a_line_another_program_holds_is_said_so(pins):
    transport = await _opened(pins)
    _Line.refuse = errno.EBUSY
    with pytest.raises(ConnectionFaultError, match=r"GPIO line 17 on .* is in use by another program") as caught:
        await transport.watch_input(17, lambda line, value: None)
    assert caught.value.fault_code == "unreachable"
    await transport.close()


async def test_a_line_the_chip_does_not_have_or_uses_itself_is_a_setting_to_change(pins):
    transport = await _opened(pins)
    with pytest.raises(ConnectionFaultError, match="has no line 99, or this computer uses it") as caught:
        await transport.watch_input(99, lambda line, value: None)
    assert caught.value.fault_code == "invalid_config"
    await transport.close()


@pytest.mark.parametrize("line", ["seventeen", -1, 1.5, True, None])
async def test_a_line_number_that_is_not_one_is_refused_in_words(pins, line):
    transport = await _opened(pins)
    with pytest.raises(ConnectionFaultError, match="isn't a line number") as caught:
        await transport.watch_input(line, lambda line, value: None)
    assert caught.value.fault_code == "invalid_config"
    await transport.close()


async def test_a_pull_setting_gpio_does_not_take_is_refused(pins):
    transport = await _opened(pins)
    with pytest.raises(ConnectionFaultError, match="isn't a pull setting"):
        await transport.watch_input(17, lambda line, value: None, bias="up")
    await transport.close()


# --- outputs --------------------------------------------------------------------


@pytest.mark.parametrize(
    "initial, active_low, physical",
    [(False, False, "low"), (True, False, "high"), (False, True, "high"), (True, True, "low")],
)
async def test_an_output_is_claimed_at_the_level_it_starts_at(pins, initial, active_low, physical):
    transport = await _opened(pins)
    await transport.claim_output(27, initial=initial, active_low=active_low)

    line = _line(27)
    assert line.direction == physical
    assert line.settings == {"inverted": active_low}
    assert line.writes == []
    await transport.close()


async def test_an_output_is_set_and_read_back(pins):
    transport = await _opened(pins)
    await transport.claim_output(27)
    await transport.set(27, True)

    assert _line(27).writes == [True]
    assert transport.read(27) is True
    await transport.close()


async def test_a_pulse_sets_the_output_then_puts_it_back(pins):
    transport = await _opened(pins)
    await transport.claim_output(27)
    await transport.pulse(27, 0.03)

    assert _line(27).writes == [True]
    await _settle(0.1)
    assert _line(27).writes == [True, False]
    await transport.close()


async def test_a_set_during_a_pulse_wins(pins):
    transport = await _opened(pins)
    await transport.claim_output(27)
    await transport.pulse(27, 0.05)
    await transport.set(27, True)
    await _settle(0.12)

    assert _line(27).writes == [True, True]
    await transport.close()


async def test_a_pulse_cut_short_by_close_sets_its_line_back_first(pins):
    transport = await _opened(pins)
    await transport.claim_output(27)
    await transport.pulse(27, 5)
    await transport.close()

    assert _line(27).writes == [True, False]
    assert _line(27).closed


async def test_a_pulse_cut_short_by_release_sets_its_line_back_first(pins):
    transport = await _opened(pins)
    await transport.claim_output(27, active_low=True)
    await transport.pulse(27, 5, value=False)
    await transport.release(27)
    await _settle(0.05)

    assert _line(27).writes == [False, True]
    assert _line(27).closed
    await transport.close()


async def test_a_pulse_on_a_chip_that_is_gone_still_lets_the_line_go(pins):
    transport = await _opened(pins)
    await transport.claim_output(27)
    await transport.pulse(27, 5)

    def gone(value):
        raise _GPIOError(errno.ENODEV, os.strerror(errno.ENODEV))

    _line(27).write = gone
    await transport.close()
    assert _line(27).closed


@watches_inputs
async def test_a_line_that_was_not_claimed_as_an_output_cannot_be_set(pins):
    transport = await _opened(pins)
    await transport.watch_input(17, lambda line, value: None)
    with pytest.raises(ValueError, match="not claimed as an output"):
        await transport.set(17, True)
    with pytest.raises(ValueError, match="not claimed"):
        transport.read(5)
    await transport.close()


# --- the chip as a whole -----------------------------------------------------


@watches_inputs
async def test_closing_releases_every_line(pins):
    transport = await _opened(pins)
    await transport.watch_input(17, lambda line, value: None)
    await transport.claim_output(27)
    await transport.close()

    assert all(line.closed for line in _Line.made)
    assert transport.connected is False


@watches_inputs
async def test_a_chip_that_stops_answering_tells_the_driver_once(pins):
    dropped: list[str] = []
    transport = await _opened(pins, on_disconnect=lambda: dropped.append("lost"))
    await transport.watch_input(17, lambda line, value: None)

    def unplugged():
        raise _GPIOError(errno.ENODEV, os.strerror(errno.ENODEV))

    _line(17).read_event = unplugged
    _line(17).edge(True)
    await _settle()

    assert dropped == ["lost"]
    assert transport.connected is False
    assert "is no longer available" in transport.last_error
    await transport.close()
