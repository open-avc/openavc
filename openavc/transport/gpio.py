"""
OpenAVC GPIO Transport — the digital inputs and outputs of the computer
OpenAVC runs on: contact-closure inputs, relay outputs and transistor outputs
wired to its own pins, the way a control processor's relay and IO ports are
used.

A Python driver declares ``"transport": "gpio"`` and is handed one of these
as ``self.transport`` when it connects. The transport opens one GPIO chip
(``/dev/gpiochip0`` unless the device's ``chip`` setting names another); the
driver then claims the lines it uses from its own settings::

    await self.transport.watch_input(17, self._on_input, bias="pull_up", debounce=0.02)
    await self.transport.claim_output(27, initial=False)
    await self.transport.pulse(27, 0.5)

The rules worth knowing before changing anything here:

* **Linux only, decided at connect.** Elsewhere the device is refused in
  words (``gpio_chips.gpio_support_refusal``); nothing here imports the pin
  library at module load.
* **An input reports a value it settled on, not each edge.** Every change the
  chip reports is followed by a read of the line, after ``debounce`` seconds
  when one is set (each new change restarting the wait), and the handler runs
  only when the value read differs from the last one it was given. A bouncing
  contact gives one report, and the same on any kernel.
* **Handlers run one at a time, in order** (``handler_runs``), and a sync
  handler runs inline. A handler that raises is logged; the next change is
  still reported.
* **An output is claimed at the level it starts at** and keeps its level
  until the driver changes it. A ``pulse`` returns once the output has
  changed; the change back runs on its own, and a later ``set`` or ``pulse``
  of that line replaces a pulse still running (the last command wins).
* **In simulation the same driver code runs against the simulator's GPIO
  server** (``gpio_chips.SimulatedChip``): simulation points the device at
  ``host``/``port`` the way it points every device, and a GPIO device that
  has them is talking to the simulator.
* **Closing releases every line.** What a released pin does after that is the
  board's: the platform neither drives it to a level first nor promises one.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from openavc.core.device_traffic import RX, TX, record_traffic
from openavc.drivers.usable_number import usable_number
from openavc.transport import gpio_faults
from openavc.transport.endpoint import DEFAULT_GPIO_CHIP
from openavc.transport.gpio_chips import PeripheryChip, SimulatedChip
from openavc.transport.handler_runs import HandlerRuns
from openavc.transport.pacing import sleep_at_least
from openavc.utils.background import failure_logger
from openavc.utils.logger import get_logger

log = get_logger(__name__)

_log_task_exception = failure_logger(log, "Unhandled exception in a GPIO input handler")

#: The chip a GPIO device opens when its settings name none
#: (``endpoint.gpio_chip``).
DEFAULT_CHIP = DEFAULT_GPIO_CHIP

#: The kernel keeps a line's consumer label to 31 characters.
_LABEL_MAX = 31

InputHandler = Callable[[int, bool], Any]


@dataclass
class _Input:
    on_change: InputHandler
    debounce: float
    value: bool
    timer: asyncio.TimerHandle | None = None


@dataclass
class _Pulse:
    task: asyncio.Task[None]
    back: bool  # the level the line returns to when the pulse ends


class GPIOTransport:
    """One GPIO chip's lines, claimed by one device."""

    def __init__(
        self,
        chip: str = DEFAULT_CHIP,
        *,
        host: str | None = None,
        port: int | None = None,
        on_disconnect: Callable[[], None] | None = None,
        name: str = "",
    ):
        """
        Args:
            chip: The GPIO chip's device path (``/dev/gpiochipN``).
            host: The simulator's GPIO server, set only while the device is
                simulated; with ``port``, the lines are the simulator's.
            port: The simulator's GPIO server port.
            on_disconnect: Called once when the chip is gone
                (BaseDriver compat).
            name: The device id, for logs and the device's traffic view.
        """
        self.chip = str(chip or DEFAULT_CHIP)
        self._name = name
        self._on_disconnect = on_disconnect
        self._chip_link = self._chip_for(host, port)
        self._inputs: dict[int, _Input] = {}
        self._outputs: set[int] = set()
        self._pulses: dict[int, _Pulse] = {}
        self._runs = HandlerRuns(_log_task_exception)
        self._connected = False
        self.last_error = ""

    def _chip_for(self, host: str | None, port: int | None) -> PeripheryChip | SimulatedChip:
        if host and port:
            return SimulatedChip(
                host, int(port), path=self.chip, on_edge=self._edge, on_lost=self._lost,
            )
        label = f"openavc:{self._name}" if self._name else "openavc"
        return PeripheryChip(
            self.chip, label=label[:_LABEL_MAX], on_edge=self._edge, on_lost=self._lost,
        )

    @classmethod
    async def create(cls, **kwargs: Any) -> GPIOTransport:
        """Build the transport and open its chip."""
        transport = cls(**kwargs)
        await transport.open()
        return transport

    # --- lifecycle -----------------------------------------------------

    async def open(self) -> None:
        """Open the chip. Raises ``ConnectionFaultError`` saying why not."""
        await self._chip_link.open()
        self._runs.reopen()
        self._connected = True
        self.last_error = ""

    async def close(self) -> None:
        """Release every line and close the chip. A pulse still running ends
        first, its line set back, so a released output is never left in the
        middle of one."""
        self._connected = False
        for line in list(self._pulses):
            await self._cut_pulse(line)
        for watched in self._inputs.values():
            _stop_timer(watched)
        self._inputs.clear()
        self._outputs.clear()
        self._runs.close()
        await self._chip_link.close()

    @property
    def connected(self) -> bool:
        return self._connected

    # --- lines ---------------------------------------------------------

    async def watch_input(
        self,
        line: object,
        on_change: InputHandler,
        *,
        bias: str = "default",
        active_low: bool = False,
        debounce: object = 0.0,
    ) -> bool:
        """Claim ``line`` as an input and call ``on_change(line, value)``
        each time it settles on a new value. Returns its value now.

        ``bias`` is its pull setting (``gpio_faults.BIASES``); ``active_low``
        reads a low level as on (a contact that closes to ground);
        ``debounce`` is how many seconds a change must hold before it is
        reported.
        """
        number = _line_number(line)
        settle = _seconds(debounce, "debounce time")
        await self._chip_link.claim_input(number, bias=_bias(bias), active_low=bool(active_low))
        value = self._chip_link.read(number)
        self._inputs[number] = _Input(on_change, settle, value)
        self._record(RX, number, value)
        return value

    async def claim_output(self, line: object, *, initial: bool = False, active_low: bool = False) -> None:
        """Claim ``line`` as an output, set to ``initial`` from the moment it
        is claimed. ``active_low`` drives the line low for on (a relay board
        whose inputs switch on at ground)."""
        number = _line_number(line)
        await self._chip_link.claim_output(number, initial=bool(initial), active_low=bool(active_low))
        self._outputs.add(number)
        self._record(TX, number, bool(initial))

    async def set(self, line: object, value: bool) -> None:
        """Set output ``line`` on or off."""
        number = self._output(line)
        self._end_pulse(number)
        await self._write(number, value)

    async def pulse(self, line: object, seconds: object, *, value: bool = True) -> None:
        """Set output ``line`` to ``value`` for ``seconds``, then back."""
        number = self._output(line)
        length = _seconds(seconds, "pulse length")
        self._end_pulse(number)
        await self._write(number, value)
        back = not value
        self._pulses[number] = _Pulse(asyncio.create_task(self._pulse_back(number, length, back)), back)

    def read(self, line: object) -> bool:
        """The value a claimed line reads now: an input's level, or the level
        an output is set to."""
        number = _line_number(line)
        if number not in self._inputs and number not in self._outputs:
            raise ValueError(f"GPIO line {number} is not claimed; claim it with watch_input or claim_output first.")
        return self._chip_link.read(number)

    async def release(self, line: object) -> None:
        """Give up ``line``: an input stops reporting, an output is left to
        the board (after a pulse still running on it is set back)."""
        number = _line_number(line)
        await self._cut_pulse(number)
        watched = self._inputs.pop(number, None)
        if watched is not None:
            _stop_timer(watched)
        self._outputs.discard(number)
        await self._chip_link.release(number)

    # --- internals -----------------------------------------------------

    def _output(self, line: object) -> int:
        number = _line_number(line)
        if number not in self._outputs:
            raise ValueError(f"GPIO line {number} is not claimed as an output; claim it with claim_output first.")
        return number

    async def _write(self, line: int, value: bool) -> None:
        await self._chip_link.write(line, bool(value))
        self._record(TX, line, bool(value))

    def _end_pulse(self, line: int) -> _Pulse | None:
        pulse = self._pulses.pop(line, None)
        if pulse is not None and pulse.task is not asyncio.current_task():
            pulse.task.cancel()
        return pulse

    async def _cut_pulse(self, line: int) -> None:
        """End a pulse running on ``line`` now, setting the line back. A chip
        that is gone takes no write; its line is released all the same."""
        pulse = self._end_pulse(line)
        if pulse is None or line not in self._outputs:
            return
        try:
            await self._write(line, pulse.back)
        except OSError as exc:
            log.debug("[%s] GPIO line %s was not set back: %s", self._name, line, exc)

    async def _pulse_back(self, line: int, seconds: float, value: bool) -> None:
        await sleep_at_least(seconds)
        pulse = self._pulses.get(line)
        if pulse is not None and pulse.task is asyncio.current_task():
            del self._pulses[line]
        if self._connected and line in self._outputs:
            await self._write(line, value)

    def _edge(self, line: int) -> None:
        """The chip says input ``line`` may have changed."""
        watched = self._inputs.get(line)
        if watched is None or not self._connected:
            return
        if watched.debounce <= 0:
            self._settle(line)
            return
        _stop_timer(watched)
        watched.timer = asyncio.get_running_loop().call_later(watched.debounce, self._settle, line)

    def _settle(self, line: int) -> None:
        watched = self._inputs.get(line)
        if watched is None or not self._connected:
            return
        watched.timer = None
        try:
            value = self._chip_link.read(line)
        except OSError as err:
            self._lost(gpio_faults.lost_sentence(self.chip, err))
            return
        if value == watched.value:
            return
        watched.value = value
        self._record(RX, line, value)
        self._runs.run(self._handle(watched.on_change, line, value))

    def _handle(self, on_change: InputHandler, line: int, value: bool) -> Any:
        try:
            return on_change(line, value)
        except Exception:
            log.exception("[%s] GPIO input handler failed for line %s", self._name or self.chip, line)
            return None

    def _lost(self, reason: str) -> None:
        """The chip is gone: log it once and tell the driver."""
        if not self._connected:
            return
        self._connected = False
        self.last_error = reason
        log.warning("[%s] %s", self._name or self.chip, reason)
        if self._on_disconnect is not None:
            self._on_disconnect()

    def _record(self, direction: str, line: int, value: bool) -> None:
        record_traffic(
            self._name, direction, f"line {line} {'on' if value else 'off'}".encode(), channel="gpio",
        )


def _stop_timer(watched: _Input) -> None:
    if watched.timer is not None:
        watched.timer.cancel()
        watched.timer = None


def _line_number(value: object) -> int:
    """A line number as a device's settings may hold it: a whole number from
    0, written as a number or as its digits."""
    number = usable_number(value)
    if number is None or number < 0 or number != int(number):
        raise gpio_faults.bad_line(value)
    return int(number)


def _seconds(value: object, what: str) -> float:
    number = usable_number(value)
    if number is None or number < 0:
        raise gpio_faults.bad_seconds(value, what)
    return number


def _bias(value: object) -> str:
    bias = "default" if value in (None, "") else value
    if bias not in gpio_faults.BIASES:
        raise gpio_faults.bad_bias(value)
    return str(bias)
