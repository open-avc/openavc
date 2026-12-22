"""The two places a GPIO device's lines live: the computer's own pins, or the
simulator's GPIO server while the device is simulated.

``GPIOTransport`` (``transport/gpio.py``) holds one of these and asks it the
same few things whichever it is: open the chip, claim a line as an input or an
output, write an output, read a line, release a line, close. Each tells the
transport through two callbacks: ``on_edge(line)`` when an input may have
changed (the transport reads the line to know), and ``on_lost(reason)`` when
the chip stopped answering.

The rules worth knowing before changing anything here:

* **The pins are reached through python-periphery, loaded only on Linux.** It
  drives the kernel's GPIO character device (``/dev/gpiochipN``) and reads its
  modules' ``fcntl`` at import, so it is imported when a chip opens, never at
  module load: a Windows or macOS server loads this module and refuses the
  device in words (``gpio_support_refusal``).
* **An input's changes arrive on the line's own file descriptor**, watched by
  the event loop (``add_reader``): no thread and no polling.
* **A chip that cannot report changes is read on a timer instead** (a shift
  register, an expander whose interrupt is not wired). The kernel refuses such
  a line's edges with an errno that reads as a missing chip, so the errno is
  not judged: the line is claimed again without edges, and if that is granted
  the line was fine.
* **An output is requested at the level it starts at**, so a relay never
  flicks to the other level while it is claimed. ``periphery`` takes that
  level as the physical one, so an active-low output asks for the opposite.
* **Every OS refusal is said in words** (``gpio_faults``), typed with the code
  the device card and automation read.
"""

from __future__ import annotations

import asyncio
import errno
import os
import sys
from collections.abc import Callable
from typing import Any

from openavc.core.connection_fault import ConnectionFaultError
from openavc.transport import gpio_faults, gpio_wire
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: How often an input whose chip reports no changes is read: a change shorter
#: than this can be missed.
SAMPLE_SECONDS = 0.05

# Refusals that say why a line cannot be claimed at all, edges or not.
_LINE_REFUSED = (errno.EBUSY, errno.EACCES, errno.EPERM)

EdgeCallback = Callable[[int], None]
LostCallback = Callable[[str], None]


def _on_linux() -> bool:
    return sys.platform.startswith("linux")


def gpio_support_refusal() -> ConnectionFaultError | None:
    """Why this computer cannot use GPIO pins, or None when it can: not Linux,
    or python-periphery is not installed."""
    if not _on_linux():
        return gpio_faults.not_linux()
    try:
        import periphery  # noqa: F401
    except ImportError:
        return gpio_faults.support_missing()
    return None


class PeripheryChip:
    """A GPIO chip on this computer (``/dev/gpiochipN``), one periphery line
    object per claimed line."""

    def __init__(self, path: str, *, label: str, on_edge: EdgeCallback, on_lost: LostCallback):
        self.path = path
        self._label = label
        self._on_edge = on_edge
        self._on_lost = on_lost
        self._lines: dict[int, Any] = {}
        self._watched: set[int] = set()
        self._sampled: dict[int, bool] = {}  # the value each timed line last read
        self._sampler: asyncio.Task[None] | None = None

    async def open(self) -> None:
        refusal = gpio_support_refusal()
        if refusal is not None:
            raise refusal
        try:
            os.close(os.open(self.path, os.O_RDONLY))
        except OSError as err:
            raise gpio_faults.chip_fault(err.errno, self.path) from err

    async def claim_input(self, line: int, *, bias: str, active_low: bool) -> None:
        from periphery import GPIOError

        try:
            gpio = self._open_line(line, "in", edge="both", bias=bias, inverted=active_low)
        except GPIOError as err:
            if err.errno in _LINE_REFUSED:
                raise gpio_faults.line_fault(err.errno, self.path, line) from err
            self._request(line, "in", bias=bias, inverted=active_low)
            self._sample(line)
            return
        asyncio.get_running_loop().add_reader(gpio.fd, self._event, line)
        self._watched.add(line)

    async def claim_output(self, line: int, *, initial: bool, active_low: bool) -> None:
        physical_high = bool(initial) != bool(active_low)
        self._request(line, "high" if physical_high else "low", inverted=active_low)

    def _request(self, line: int, direction: str, **settings: Any) -> Any:
        from periphery import GPIOError

        try:
            return self._open_line(line, direction, **settings)
        except GPIOError as err:
            raise gpio_faults.line_fault(err.errno, self.path, line) from err

    def _open_line(self, line: int, direction: str, **settings: Any) -> Any:
        from periphery import GPIO

        gpio = GPIO(self.path, line, direction, label=self._label, **settings)
        self._lines[line] = gpio
        return gpio

    def _sample(self, line: int) -> None:
        """Read input ``line`` on the timer, its chip reporting no changes."""
        log.info("GPIO line %s on %s reports no changes, so it is read on a timer", line, self.path)
        self._sampled[line] = self.read(line)
        if self._sampler is None:
            self._sampler = asyncio.get_running_loop().create_task(self._sample_lines())

    async def _sample_lines(self) -> None:
        while self._sampled:
            await asyncio.sleep(SAMPLE_SECONDS)
            for line in list(self._sampled):
                if not self._read_sample(line):
                    return
                # An expander's read is a bus transfer: let others run between.
                await asyncio.sleep(0)
        self._sampler = None

    def _read_sample(self, line: int) -> bool:
        """Read one timed line, reporting it when it moved. False when the
        chip is gone."""
        if line not in self._sampled:
            return True  # released since this round began
        try:
            value = self.read(line)
        except OSError as err:
            self._sampled.clear()
            self._sampler = None
            self._on_lost(gpio_faults.lost_sentence(self.path, err))
            return False
        if value != self._sampled[line]:
            self._sampled[line] = value
            self._on_edge(line)
        return True

    def _event(self, line: int) -> None:
        gpio = self._lines.get(line)
        if gpio is None:
            return
        try:
            gpio.read_event()
        except OSError as err:
            self._stop_watching(line, gpio)
            self._on_lost(gpio_faults.lost_sentence(self.path, err))
            return
        self._on_edge(line)

    def read(self, line: int) -> bool:
        return bool(self._lines[line].read())

    async def write(self, line: int, value: bool) -> None:
        self._lines[line].write(bool(value))

    async def release(self, line: int) -> None:
        gpio = self._lines.pop(line, None)
        if gpio is not None:
            self._drop(line, gpio)

    async def close(self) -> None:
        if self._sampler is not None:
            self._sampler.cancel()
            self._sampler = None
        for line, gpio in list(self._lines.items()):
            self._drop(line, gpio)
        self._lines.clear()

    def _stop_watching(self, line: int, gpio: Any) -> None:
        if line in self._watched and gpio.fd is not None:
            asyncio.get_running_loop().remove_reader(gpio.fd)
        self._watched.discard(line)

    def _drop(self, line: int, gpio: Any) -> None:
        self._stop_watching(line, gpio)
        self._sampled.pop(line, None)
        try:
            gpio.close()
        except OSError:
            log.debug("Closing GPIO line %s on %s failed", line, self.path, exc_info=True)


class SimulatedChip:
    """The simulator's GPIO server standing in for a chip: each ask a line of
    ``gpio_wire`` over a loopback TCP connection, answered in turn. The
    simulator holds each line's value as the driver reads it (on is active),
    so an active-low line needs no turning over here."""

    def __init__(
        self, host: str, port: int, *, path: str, on_edge: EdgeCallback, on_lost: LostCallback,
    ):
        self.path = path
        self._host = host
        self._port = port
        self._on_edge = on_edge
        self._on_lost = on_lost
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._reading: asyncio.Task[None] | None = None
        self._waiting: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 0
        self._values: dict[int, bool] = {}
        self._closing = False

    async def open(self) -> None:
        try:
            self._reader, self._writer = await asyncio.open_connection(self._host, self._port)
        except OSError as err:
            raise gpio_faults.simulator_unreachable(self._host, self._port, err) from err
        self._reading = asyncio.create_task(self._read_loop())

    async def claim_input(self, line: int, *, bias: str, active_low: bool) -> None:
        reply = await self._ask("claim", line, direction="in", bias=bias)
        self._values[line] = bool(reply.get("value"))

    async def claim_output(self, line: int, *, initial: bool, active_low: bool) -> None:
        await self._ask("claim", line, direction="out", value=bool(initial))
        self._values[line] = bool(initial)

    async def write(self, line: int, value: bool) -> None:
        await self._ask("set", line, value=bool(value))
        self._values[line] = bool(value)

    def read(self, line: int) -> bool:
        return self._values[line]

    async def release(self, line: int) -> None:
        self._values.pop(line, None)
        if self._writer is not None and not self._writer.is_closing():
            await self._ask("release", line)

    async def close(self) -> None:
        self._closing = True
        if self._reading is not None:
            self._reading.cancel()
        if self._writer is not None:
            self._writer.close()
        self._fail_waiting("The GPIO connection closed.")

    async def _ask(self, op: str, line: int, **fields: Any) -> dict[str, Any]:
        if self._writer is None or self._writer.is_closing():
            raise gpio_faults.simulator_gone(self.path)
        self._next_id += 1
        request_id = self._next_id
        waiting = asyncio.get_running_loop().create_future()
        self._waiting[request_id] = waiting
        self._writer.write(gpio_wire.ask(request_id, op, line, **fields))
        await self._writer.drain()
        reply = await waiting
        error = reply.get("error")
        if error is not None:
            raise gpio_faults.simulator_refusal(str(error), self.path, line)
        return reply

    async def _read_loop(self) -> None:
        assert self._reader is not None
        try:
            while line := await self._reader.readline():
                self._take(gpio_wire.decode(line))
        except (OSError, asyncio.IncompleteReadError):
            pass
        if not self._closing:
            self._fail_waiting("The simulator closed the GPIO connection.")
            self._on_lost("The simulator closed the GPIO connection.")

    def _take(self, message: dict[str, Any] | None) -> None:
        if message is None:
            return
        if gpio_wire.is_change(message):
            line = message["line"]
            if line in self._values:
                self._values[line] = bool(message.get("value"))
                self._on_edge(line)
            return
        waiting = self._waiting.pop(message.get("id"), None)
        if waiting is not None and not waiting.done():
            waiting.set_result(message)

    def _fail_waiting(self, reason: str) -> None:
        for waiting in self._waiting.values():
            if not waiting.done():
                waiting.set_exception(gpio_faults.simulator_gone(self.path, reason))
        self._waiting.clear()
