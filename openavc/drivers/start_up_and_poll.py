"""A YAML driver's start-up steps (``on_connect``) and its poll
(``polling.queries``).

The rules worth knowing before changing anything here:

* **One way to read a line, on every transport.** A line that names a
  declared command runs as that command, so send-side framing applies and
  the reply goes through the reply rules. Anything else is the transport's
  own raw form: on HTTP a text line read as a request (``METHOD /path
  body``, a bare path a GET: ``transport/http_line``, the one reading a
  command's ``send:`` gets too), its answer read the same way; an OSC
  address on OSC; the protocol bytes on TCP, serial and UDP (TCP and serial
  ones inside the ``send_frame`` header, a no-op unless declared).
  ``_dispatch_query`` is that rule for every transport but OSC; a response
  rule's ``then_query`` sends through it too, and a command's ``read_back``
  builds its raw queries with the same two halves (``_raw_bytes``, which is
  ``send_framing``'s, and ``_ask_http``). Every answer ``_dispatch_query`` gets on HTTP is weighed
  against the credential (``http_credential``); a read-back's is not.
* **Spacing** is ``_pace_line``'s, for every line the driver sends on its
  own: start-up, the poll, a rule's follow-ups and a command's read-backs
  (``rereads``), and the liveness probe, each through ``_line_verdict``
  (``query_entries``), which judges the line's gates once its wait is over.
  It spaces TCP and serial lines by ``DEFAULT_LINE_GAP_S`` (``spec.py`` says
  why that value) when no ``inter_command_delay`` is set; with one, the
  transport waits that long after every write instead. A connection preview
  turns it off (``_pace_lines``): it records what would be sent and must not
  sit out the gaps.
* **The first poll skips what start-up just asked.** Every start-up line
  that went out is noted in ``_start_up_lines``; a connect that polls hands
  them to the first poll, which follows at once, as lines not to send again.
  A line whose send failed is not noted, so the first poll asks it again.
* **What a failure ends.** A failed start-up line is logged and the next one
  sent, except a refused credential (a typed ``auth_failed``), which ends
  start-up and fails the connect. A poll line that fails on the transport
  ends the poll and is raised, so ``BaseDriver``'s poll loop counts a missed
  poll (or, on ``auth_failed``, drops the connection at once): swallowing it
  is how an unreachable HTTP, OSC or UDP device once stayed "connected". Any
  other failure (a template, an encoding, a parse) is reported as
  ``device.error`` and the poll goes on.
* **OSC start-up then asks every reply address** with no arguments, OSC's
  way to read a value, so state fills in at once. A pattern with wildcards
  is a match, not an address, and is skipped; the ask is held back by
  ``polling.when_state`` as the poll is (any message wakes a unit in
  standby), and is spaced ``OSC_ASK_GAP_S`` apart unless an
  ``inter_command_delay`` spaces it; the first poll line keeps that gap from
  the last ask.

``StartUpAndPoll`` is a mixin ``ConfigurableDriver`` inherits, so every name
stays on the driver object; it answers ``BaseDriver``'s ``poll``. The device
audit and the Driver Builder's dry run run ``_run_on_connect`` against a
transport that records (``drivers/dry_run.py``).
"""

from __future__ import annotations

from typing import Any, Callable

from openavc.core.device_errors import device_error_text
from openavc.drivers.base import ConnectionFaultError
from openavc.drivers.driver_model import runs_as_command
from openavc.drivers.pattern_fill import literal_address
from openavc.drivers.query_entry import EACH_CHILD, LINE, read_query_entry
from openavc.drivers.spec import DEFAULT_LINE_GAP_S, LINE_GAP_TRANSPORTS
from openavc.transport.http_line import HttpLine, read_http_line
from openavc.transport.pacing import pacing_clock, sleep_at_least
from openavc.utils.logger import get_logger

# These lines have always logged under the YAML driver runtime's name, which
# the IDE's log view shows as their source.
log = get_logger("openavc.drivers.configurable")

# httpx's transport, timeout and status errors fail a poll line the way a
# socket error does (BaseDriver._poll_loop counts them as a missed poll).
try:
    import httpx as _httpx

    _HTTP_TRANSPORT_ERRORS: tuple[type[BaseException], ...] = (_httpx.HTTPError,)
except ImportError:  # pragma: no cover - httpx is a hard dependency in practice
    _HTTP_TRANSPORT_ERRORS = ()

# A poll line that fails on the transport (HTTP connect errors arrive as the
# builtin ConnectionError: http_client translates httpx.ConnectError).
_TRANSPORT_FAILURES = (ConnectionError, TimeoutError, OSError)

# Seconds between OSC start-up's asks of every reply address when no
# inter_command_delay spaces them: a desk may declare hundreds, and every ask
# draws an answer.
OSC_ASK_GAP_S = 0.005


def _osc_message(address: str, args: list[Any] | None = None) -> bytes:
    from openavc.transport.osc_codec import osc_encode_message

    return osc_encode_message(address, args)



def _entries(value: Any) -> list[Any]:
    """A start-up's or a poll's entries: a list as written, anything else none.
    One query written as a string is not sent a character at a time; the
    checker names it (``shape_checks``)."""
    return value if isinstance(value, list) else []

class StartUpAndPoll:
    """Start-up and poll lines, for ``ConfigurableDriver``."""

    # Supplied by BaseDriver / ConfigurableDriver / the other mixins; declared
    # here for the methods.
    device_id: str
    config: dict[str, Any]
    transport: Any
    events: Any
    _definition: dict[str, Any]
    _effective_transport: Callable[[], str]
    _osc_responses: list[Any]
    _expand_query: Callable[[Any], list[str]]
    _query_enabled: Callable[[dict[str, Any]], bool]
    _line_verdict: Callable[..., Any]
    _poll_gate_shut: Callable[[dict[str, Any]], bool]
    _send_command: Callable[..., Any]
    _process_http_response: Callable[..., Any]
    _judge_http_answer: Callable[[str, Any], None]
    _open_http_cycle: Callable[[bool], None]
    _drop_http_cycle: Callable[[], None]
    _close_http_cycle: Callable[[], None]
    _substitute_for_wire: Callable[[str, str, dict[str, Any]], str]
    _safe_substitute: Callable[[str, dict[str, Any]], str]
    _build_osc_args: Callable[[list[Any], dict[str, Any]], list[Any]]
    _raw_bytes: Callable[[Any, str], bytes]

    def _init_start_up_and_poll(self) -> None:
        # When the next of the driver's own lines may go, and whether to pace
        # them at all (_pace_line).
        self._next_line_at: float = 0.0
        self._pace_lines: bool = True
        # The on_connect lines the latest start-up sent, and those the first
        # poll after a connect skips because start-up has just sent them.
        self._start_up_lines: set[str] = set()
        self._first_poll_skips: set[str] | None = None

    def _skip_on_first_poll(self, polls: bool) -> None:
        """At connect: the first poll follows straight on, so what start-up
        just asked for is not asked again (none when the device polls
        nothing)."""
        self._first_poll_skips = set(self._start_up_lines) if polls else None

    def _osc_address(self, template: str) -> str:
        """An OSC address the driver sends on its own, its {config}
        placeholders filled."""
        return self._safe_substitute(template, self.config) if "{" in template else template

    # --- spacing ---

    def _line_gap(self, floor: float = 0.0) -> float:
        """Seconds _pace_line() keeps after a line, 0 for no pacing.

        A tcp or serial link with no ``inter_command_delay`` is spaced
        ``DEFAULT_LINE_GAP_S``, any other link with none by ``floor`` (OSC
        start-up's asks pass ``OSC_ASK_GAP_S``; every other line none). With
        a delay set, the transport already waits that long after every
        write, and a connection preview waits for nothing.
        """
        if not self._pace_lines:
            return 0.0
        try:
            if float(self.config.get("inter_command_delay") or 0) > 0:
                return 0.0
        except (TypeError, ValueError):
            pass
        if self._effective_transport() in LINE_GAP_TRANSPORTS:
            return DEFAULT_LINE_GAP_S
        return floor

    async def _pace_line(self, floor: float = 0.0) -> None:
        """Wait until the next line the driver sends on its own may go.

        The wait sits here, between sends, never inside the transport's send
        lock: a command somebody presses meanwhile goes straight out, behind
        at most the one line being written, never behind the rest of a poll.
        The spacing runs from the previous line whichever sender sent it, so
        the last start-up line and the first poll line are spaced as well,
        and so are the last OSC ask and the first poll line, which keeps no
        gap of its own. A response rule's follow-up queries can go out while
        a poll is under way; each sender waits again after its sleep until
        the slot is its own, so the two never share one.

        Only ``_line_verdict`` calls this, which judges the line's gates once
        the wait is over.
        """
        if not self._pace_lines:
            return
        wait = self._next_line_at - pacing_clock()
        while wait > 0:
            await sleep_at_least(wait)
            wait = self._next_line_at - pacing_clock()
        gap = self._line_gap(floor)
        if gap > 0:
            self._next_line_at = pacing_clock() + gap

    # --- start-up ---

    async def _run_on_connect(self) -> None:
        """Send the declared start-up steps (``on_connect``).

        ``inter_command_delay`` is applied by the transport after every write
        (tcp, serial, udp, osc, which writes through one of those, and http,
        after each response), so nothing waits for it here.
        """
        self._start_up_lines = set()
        on_connect = _entries(self._definition.get("on_connect"))
        if not on_connect or not self._link_open():
            return
        if self._effective_transport() == "osc":
            await self._run_osc_on_connect(on_connect)
        else:
            await self._run_line_on_connect(on_connect)

    def _link_open(self) -> bool:
        return bool(self.transport and self.transport.connected)

    async def _run_line_on_connect(self, on_connect: list[Any]) -> None:
        for raw in on_connect:
            for query in self._expand_query(raw):
                await self._send_start_up_line(raw, query)

    async def _run_osc_on_connect(self, on_connect: list[Any]) -> None:
        for item in on_connect:
            await self._send_osc_start_up_item(item)
        await self._ask_osc_reply_addresses()

    async def _send_start_up_line(self, raw: Any, query: str) -> None:
        """One start-up line of a byte-stream or HTTP driver."""
        try:
            # Start-up judges only the entry's own gate: a shut one skips
            # this line, and start-up goes on.
            if await self._line_verdict(None, raw):
                return
            await self._dispatch_query(query)
            self._start_up_lines.add(query)
        except Exception as e:
            if isinstance(e, ConnectionFaultError) and e.fault_code == "auth_failed":
                raise
            log.warning(f"[{self.device_id}] on_connect command failed: {device_error_text(e)}")

    async def _send_osc_start_up_item(self, item: Any) -> None:
        """One OSC start-up entry: a bare address (a string, or ``send``), an
        ``{address, args}`` message, or an ``each_child`` expansion."""
        try:
            if read_query_entry(item, osc_form=True).form == EACH_CHILD:
                for expanded in self._expand_query(item):
                    # As on any other link: a shut entry gate skips the line.
                    if await self._line_verdict(None, item):
                        continue
                    await self.transport.send(_osc_message(self._osc_address(expanded)))
                    self._start_up_lines.add(expanded)
                return
            built = self._osc_start_up_message(item)
            if built is None or await self._line_verdict(None, item):
                return
            data, line = built
            await self.transport.send(data)
            if line:
                self._start_up_lines.add(line)
        except Exception as e:
            log.warning(f"[{self.device_id}] on_connect OSC command failed: {device_error_text(e)}")

    def _osc_start_up_message(self, item: Any) -> tuple[bytes, str | None] | None:
        """An OSC start-up entry's message, and the line it notes (none for a
        message with args: that writes a value rather than reading one).
        None for an entry that is not sent."""
        entry = read_query_entry(item, osc_form=True)
        if entry.form == LINE:
            return _osc_message(self._osc_address(item)), item
        if not isinstance(item, dict) or not self._query_enabled(item):
            return None
        # Keyed "address" (the {address, args} form) or "send" (a plain
        # gated entry), so a gated subscription is never an empty address.
        address = entry.address or entry.send or ""
        line = None if item.get("args") else address
        address = self._osc_address(address)
        args = self._build_osc_args(item.get("args", []), self.config)
        return _osc_message(address, args), line

    async def _ask_osc_reply_addresses(self) -> None:
        """Ask every OSC reply address once, with no arguments."""
        polling = self._definition.get("polling") or {}
        for addr_pattern, *_rest in self._osc_responses:
            address = literal_address(addr_pattern)
            if address is None:  # a wildcard names no one address to ask
                continue
            # Held by the poll's gate as the poll is, and said in its log:
            # the asks stop.
            if await self._line_verdict(polling, None, floor=OSC_ASK_GAP_S) == "poll":
                break
            try:
                await self.transport.send(_osc_message(self._osc_address(address)))
                self._start_up_lines.add(address)
            except Exception as e:
                log.warning(f"[{self.device_id}] OSC initial query failed: {device_error_text(e)}")

    # --- one line, any transport but OSC ---

    async def _dispatch_query(self, query: str) -> None:
        """Send one start-up, poll or follow-up line on a transport that is
        not OSC: a declared command by name, else the transport's raw form."""
        transport_type = self._effective_transport()
        if runs_as_command(self._definition.get("commands"), query):
            response = await self._send_command(query)
        else:
            response = await self._send_raw_line(transport_type, self._line_text(query))
        if transport_type == "http":
            # Both forms are weighed: a raw path is the most common HTTP
            # polling form, a command name the other.
            self._judge_http_answer(query, response)

    def _line_text(self, query: str) -> str:
        if "{" not in query:
            return query
        return self._substitute_for_wire("polling query", query, self.config)

    async def _send_raw_line(self, transport_type: Any, text: str) -> Any:
        """A line that names no command, as the transport takes it; on HTTP,
        the line read as a request (``read_http_line``) and its answer (read
        by the reply rules, as a command's is)."""
        if transport_type == "http":
            return await self._ask_http(read_http_line(text))
        await self.transport.send(self._raw_bytes(transport_type, text))
        return None

    async def _ask_http(self, line: HttpLine) -> Any:
        """Send one request and read its answer with the reply rules, as a
        command's is; the answer."""
        response = await self.transport.send_request(line)
        await self._process_http_response(f"{line.method} {line.path}", response)
        return response

    # --- the poll ---

    async def poll(self) -> None:
        """Send the poll's lines (``polling.queries``), in order."""
        if not self._link_open():
            return
        polling = self._definition.get("polling")
        polling = polling if isinstance(polling, dict) else {}
        queries = _entries(polling.get("queries"))
        # The whole poll waits while the device's own state says so
        # (polling.when_state). A cycle that sends nothing is neither silent
        # nor unread to BaseDriver._poll_loop, so the connection stays up.
        if self._poll_gate_shut(polling):
            self._first_poll_skips = None
            return
        transport_type = self._effective_transport()
        self._open_http_cycle(transport_type == "http")
        skips = self._first_poll_skips
        self._first_poll_skips = None
        is_osc = transport_type == "osc"
        for raw_query in queries:
            if await self._poll_entry(polling, raw_query, skips, is_osc):
                break
        # Every request this cycle refused is the credentials themselves.
        self._close_http_cycle()

    async def _poll_entry(
        self, polling: dict[str, Any], raw_query: Any, skips: set[str] | None, is_osc: bool,
    ) -> bool:
        """One poll entry's lines; True when the poll's gate shut and the
        rest of the poll is held."""
        for query in self._expand_query(raw_query):
            if skips and query in skips:
                continue
            if await self._poll_line(polling, raw_query, query, is_osc) == "poll":
                return True
        return False

    async def _poll_line(
        self, polling: dict[str, Any], raw_query: Any, query: str, is_osc: bool,
    ) -> str | None:
        """One poll line, and what its failure does to the poll: the gate
        that held it, else None."""
        try:
            return await self._send_poll_line(polling, raw_query, query, is_osc)
        except _TRANSPORT_FAILURES as exc:
            # A refused credential ends the cycle the same way, and drops the
            # connection at once.
            if getattr(exc, "fault_code", None) != "auth_failed":
                log.warning(f"[{self.device_id}] Poll query failed (transport)")
            self._drop_http_cycle()
            raise
        except _HTTP_TRANSPORT_ERRORS as exc:
            log.warning(f"[{self.device_id}] Poll query failed (HTTP): {device_error_text(exc)}")
            self._drop_http_cycle()
            raise
        except Exception as exc:
            log.exception(f"[{self.device_id}] Poll query error")
            await self._report_poll_error(exc)
        return None

    async def _send_poll_line(
        self, polling: dict[str, Any], raw_query: Any, query: str, is_osc: bool,
    ) -> str | None:
        """Send one poll line, unless a gate shut since the cycle began (a
        reply to an earlier line, Enter Standby's answer say, and every line
        sent after it would undo it): the gate that shut, else None."""
        # A shut entry gate skips this line; the poll's ends the cycle
        # (_poll_entry).
        gate = await self._line_verdict(polling, raw_query)
        if gate:
            return gate
        if is_osc:
            await self._send_osc_poll_line(query)
        else:
            await self._dispatch_query(query)
        return None

    async def _send_osc_poll_line(self, query: str) -> None:
        if runs_as_command(self._definition.get("commands"), query):
            await self._send_command(query)
        else:
            await self.transport.send(_osc_message(self._osc_address(query)))

    async def _report_poll_error(self, exc: Exception) -> None:
        """A poll line the device answered but that could not be built or
        read: ``device.error``, and the watchdog is not told."""
        try:
            await self.events.emit(
                f"device.error.{self.device_id}",
                {"device_id": self.device_id, "error": device_error_text(exc)},
            )
        except Exception:
            log.exception(f"[{self.device_id}] Failed to emit device.error")
