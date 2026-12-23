"""THE line that says what a command put on the wire, in the words the Driver
Builder's test panel uses.

Read from the device traffic recorder (``core/device_traffic.py``), which
every transport reports each send to as it hands the bytes over, so the line
is what the device was sent: values mapped, scaled and defaulted, the line
framed, the OSC packet encoded. Nothing is rendered a second time from the
command's templates.

:class:`SentLine` listens while one command is sent and keeps what the task
that opened it sends. What the driver sends from a task of its own at the same
time (the command's read-back, a keep-alive) is not the command's.

How each kind of send reads:

* a line of the device's protocol: its text, or hex when it is not text
  (``dry_run.display_text``), the frames of one command run together, as the
  preview shows them;
* an HTTP request: ``METHOD target body``, once when the client sent it again
  with the sign-in the device asked for;
* an OSC message: ``OSC /address [tag=value]``, read back out of the packet;
* a ``udp:`` side-send: ``UDP host:port payload``, each address once (a wake
  goes to the broadcast address and to the device).

The device's credentials are masked: the line is a reply to the Programmer,
which may not carry one (``utils/secret_audience.py``).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from types import TracebackType
from typing import Any

from openavc.core.device_traffic import (
    TX,
    TrafficEntry,
    TrafficRedactor,
    TrafficSubscription,
    get_traffic_recorder,
)
from openavc.drivers.dry_run import describe_frame, display_text
from openavc.utils.log_redaction import get_secret_registry
from openavc.utils.secret_audience import Exit

# An OSC message starts with "/", so a packet that starts with SLIP's END byte
# is one framed for a TCP connection.
_SLIP_END = b"\xc0"


class SentLine:
    """What one command sends, heard while the ``with`` block runs.

    ``form`` is the form the command is sent in (``command_form``), which
    tells a ``udp:`` side-send from a line on a device's own UDP connection.
    """

    def __init__(self, device_id: str, form: str | None) -> None:
        self._device_id = device_id
        self._form = form
        self._entries: list[TrafficEntry] = []
        self._task: asyncio.Task[Any] | None = None
        self._sub: TrafficSubscription | None = None

    def __enter__(self) -> SentLine:
        self._task = asyncio.current_task()
        self._sub = get_traffic_recorder().subscribe(self._device_id, callback=self._hear)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._sub is not None:
            get_traffic_recorder().unsubscribe(self._sub)

    def _hear(self, entry: TrafficEntry) -> None:
        if entry.direction != TX or entry.signed_again:
            return
        if asyncio.current_task() is self._task:
            self._entries.append(entry)

    def text(self) -> str | None:
        """The line, or None when the command sent nothing."""
        if not self._entries:
            return None
        masked = TrafficRedactor(
            get_secret_registry().to_mask(Exit.PROGRAMMER, self._device_id))
        return str(masked.value(self._line(masked)))

    def _line(self, masked: TrafficRedactor) -> str:
        channel = self._entries[0].channel
        if channel in _MESSAGES:
            return "\n".join(_MESSAGES[channel](entry) for entry in self._entries)
        if self._form == "udp":
            return _side_send(self._entries, masked)
        # Masked as bytes first: a credential in a frame shown in hex has no
        # text left to match.
        return display_text(masked.data(b"".join(entry.data for entry in self._entries)))


def _request(entry: TrafficEntry) -> str:
    """An HTTP request as its method, target and body."""
    meta = entry.meta or {}
    line = f"{meta.get('method', '')} {meta.get('target', '')}"
    return f"{line} {display_text(entry.data)}" if entry.data else line


def _osc_message(entry: TrafficEntry) -> str:
    """An OSC packet's address and arguments, out of its framing on TCP."""
    from openavc.transport.frame_parsers import SlipFrameParser

    packet = entry.data
    if packet.startswith(_SLIP_END):
        packet = next(iter(SlipFrameParser().feed(packet)), b"")
    return f"OSC {describe_frame('osc', packet)}"


def _side_send(entries: list[TrafficEntry], masked: TrafficRedactor) -> str:
    """A ``udp:`` command's datagram and each address it went to."""
    peers = dict.fromkeys(str((entry.meta or {}).get("peer", "")) for entry in entries)
    return f"UDP {', '.join(peers)} {display_text(masked.data(entries[0].data))}".rstrip(" ")


# A channel whose sends are whole messages, each shown on its own.
_MESSAGES: dict[str, Callable[[TrafficEntry], str]] = {"http": _request, "osc": _osc_message}
