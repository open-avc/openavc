"""GPIOSimulator — a simulated GPIO chip for a GPIO driver's device.

A GPIO device in simulation reaches this server instead of the computer's
pins (``transport/gpio_chips.SimulatedChip``), one ``transport/gpio_wire``
message a line over a loopback TCP connection. Each line the driver claims
appears on the device's card as it is claimed: an input as a switch the
integrator flips (the driver is told at once, as a real contact closing
would), an output as a light that follows what the driver sets. A line's
value is held as the driver reads it, on for active, under the state key
``line_<number>``.

A GPIO driver's ``<id>_sim.py`` subclasses this and names itself; nothing
else is needed::

    class AcmeIOSimulator(GPIOSimulator):
        SIMULATOR_INFO = {"driver_id": "acme_io", "name": "Acme IO", "transport": "gpio"}

``LINE_LABELS`` (line number to label) names lines on the card.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from openavc.simulator.tcp_simulator import TCPSimulator
from openavc.transport import gpio_wire

logger = logging.getLogger(__name__)

_KEY_PREFIX = "line_"

# An output's dot on the card, lit while the line is on; off shows no dot.
_LIT = "#22c55e"


def line_key(line: int) -> str:
    """THE state key a simulated line's value is held under."""
    return f"{_KEY_PREFIX}{line}"


def line_of_key(key: str) -> int | None:
    """The line a state key holds, or None for a key that is not a line's."""
    digits = key[len(_KEY_PREFIX):] if key.startswith(_KEY_PREFIX) else ""
    return int(digits) if digits.isdigit() else None


class GPIOSimulator(TCPSimulator):
    """A simulated GPIO chip: lines claimed over ``gpio_wire``, shown on the
    card as they are claimed."""

    SIMULATOR_INFO: dict[str, Any] = {
        "driver_id": "",
        "name": "GPIO device",
        "category": "utility",
        "transport": "gpio",
        "delimiter": "\n",
    }

    #: Labels for lines on the device's card, by line number.
    LINE_LABELS: dict[int, str] = {}

    #: A chip takes in no byte stream, so the card offers no Capacity or
    #: Connections setting (the loopback link is the platform's own).
    CAPACITY_KIND = None

    def __init__(self, device_id: str, config: dict | None = None):
        super().__init__(device_id, config)
        self._delimiter = b"\n"
        self._line_mode = True
        self._claims: dict[int, str] = {}
        self._pushes: set[asyncio.Task[None]] = set()

    def handle_command(self, data: bytes) -> bytes | None:
        message = gpio_wire.decode(data)
        if message is None:
            return gpio_wire.answer(None, error="bad_request")
        request_id = message.get("id")
        line = message.get("line")
        if isinstance(line, bool) or not isinstance(line, int) or not 0 <= line < gpio_wire.LINES:
            return gpio_wire.answer(request_id, error="no_line")
        op = message.get("op")
        if op == "claim":
            return self._claim(request_id, line, message.get("direction"), message.get("value"))
        if op == "set":
            return self._set(request_id, line, message.get("value"))
        if op == "release":
            return self._release(request_id, line)
        return gpio_wire.answer(request_id, error="bad_request")

    def _claim(self, request_id: object, line: int, direction: object, value: object) -> bytes:
        if line in self._claims:
            return gpio_wire.answer(request_id, error="busy")
        if direction not in gpio_wire.DIRECTIONS:
            return gpio_wire.answer(request_id, error="bad_request")
        self._claims[line] = str(direction)
        key = line_key(line)
        if direction == "out":
            self.set_state(key, bool(value))
        elif key not in self.state:
            self.set_state(key, False)
        self._controls_changed()
        return gpio_wire.answer(request_id, bool(self.get_state(key)))

    def _set(self, request_id: object, line: int, value: object) -> bytes:
        if self._claims.get(line) != "out":
            return gpio_wire.answer(request_id, error="bad_request")
        self.set_state(line_key(line), bool(value))
        return gpio_wire.answer(request_id, bool(value))

    def _release(self, request_id: object, line: int) -> bytes:
        if self._claims.pop(line, None) is not None:
            self._controls_changed()
        return gpio_wire.answer(request_id, False)

    async def on_client_connected(self, client_id: str) -> bytes | None:
        # A driver connecting again claims its lines again; the values stay.
        self._claims.clear()
        self._controls_changed()
        return None

    def set_state(self, key: str, value: Any) -> None:
        """Hold ``value``; a claimed input that changed tells the driver."""
        line = line_of_key(key)
        before = self.get_state(key)
        super().set_state(key, value)
        if line is None or self._claims.get(line) != "in" or bool(before) == bool(value):
            return
        task = asyncio.ensure_future(self.push(gpio_wire.changed(line, bool(value))))
        self._pushes.add(task)
        task.add_done_callback(self._pushes.discard)

    def line_controls(self) -> list[dict[str, Any]]:
        """The card's controls: each claimed line, in line order."""
        return [self._control(line, direction) for line, direction in sorted(self._claims.items())]

    def _control(self, line: int, direction: str) -> dict[str, Any]:
        name = self.LINE_LABELS.get(line) or f"Line {line}"
        if direction == "in":
            return {"type": "toggle", "key": line_key(line), "label": f"{name} (input)"}
        return {
            "type": "indicator", "key": line_key(line), "label": f"{name} (output)",
            "color_map": {"true": _LIT},
        }

    def to_info_dict(self) -> dict:
        info = super().to_info_dict()
        info["controls"] = self.line_controls()
        # An input's change reaches the driver at once, as a contact does.
        info["push_state"] = True
        return info

    def _controls_changed(self) -> None:
        self._notify_change("controls", {"device_id": self.device_id, "controls": self.line_controls()})
