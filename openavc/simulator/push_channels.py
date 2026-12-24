"""Where a generated simulator's notifications go.

A driver's ``push:`` block says how the real device sends what it says
unprompted: to a multicast group, down an event stream (SSE), by dialling out
to the subscribers that registered (``tcp_listener``), by POSTing to the
callback URLs a controller registered (``http_listener``), or as datagrams to a
listener port (``udp_listener``). The ``simulator:`` section's
``notifications:`` templates are what it says. A driver with no push block, or
one whose block resolves to nothing, pushes on the control link: every
connected TCP client, or the last UDP peer that spoke to the device.

The channel is chosen in one place, ``_push_channel``: the first declared
channel that resolved to a target, in the order ``_PUSH_CHANNELS`` lists them,
each row naming the attribute that holds its target and the method that sends.
``_sends_notifications`` (whether the device counts as pushing) and
``_deliver_notification`` (where a notification goes) both ask it, so the two
cannot disagree. What a block's target comes to, with a device's settings
filled in, is ``push_target``: the simulator asks it for its channel and the
simulator validator (``notification_checks``) for whether there is one. The targets are read when a notification goes out, never
cached, so a target set after construction takes effect. The one socket held
for a channel by number is a stream device's listener sender, on its own
number (start_listener_sender), which yaml_auto starts beside the stream
server.

``PushChannels`` is a mixin of ``YAMLAutoSimulator``; the server bases provide
the sends (``push``, ``push_datagram``, ``push_sse_event``,
``post_http_callback``, ``send_to_listener``). It logs as
``openavc.simulator.yaml_auto``: the simulator validator mutes that logger
while it builds a simulator to probe.
"""

from __future__ import annotations

import asyncio
import logging
import re
import socket
from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

from openavc.drivers.command_form import command_form
from openavc.drivers.http_commands import request_target
from openavc.drivers.compiled_protocol import apply_send_frame, map_entry, safe_substitute
from openavc.drivers.spec import is_multicast_group
from openavc.simulator.http_request_line import sent_line
from openavc.simulator.send_templates import as_it_arrives, as_written, placeholder_pattern
from openavc.simulator.template_handler import (
    InWire,
    PutIn,
    as_held,
    fill_state,
    formatted,
    value_as_it_is,
)
from openavc.transport.binary_helpers import encode_escape_sequences, received_text
from openavc.transport.frame_parsers import write_frame

logger = logging.getLogger("openavc.simulator.yaml_auto")


def framed_as_read(frame_parser: Any, payload: bytes, what: str) -> bytes:
    """``payload`` in the frame ``frame_parser`` declares, as the driver's
    parser built from it reads it back (``frame_parsers.write_frame``); as it
    is when the block names no frame. A frame that cannot carry the payload,
    or a block the runtime cannot build a parser from, sends it as it is too,
    with a warning saying why: ``what`` names the message."""
    try:
        return write_frame(frame_parser if isinstance(frame_parser, dict) else None, payload)
    except ValueError as e:
        logger.warning("%s went out unframed: %s", what, e)
        return payload

# A notification's own slots: the changed key's new value and its name, each
# with an optional format spec. Another value it reports is a ``{state.key}``,
# template_handler's token, filled after these.
_NOTIFICATION_SLOT = re.compile(r"\{(value|key)(?::([^{}]*))?\}")

#: Each declared channel: its ``push:`` type, the attribute holding its
#: resolved target and the method that sends on it, in the order a notification
#: picks them; the first whose target is set carries it.
_PUSH_CHANNELS: tuple[tuple[str, str, str], ...] = (
    ("multicast", "_push_multicast", "_send_multicast"),
    ("sse", "sse_paths", "_send_sse"),
    ("tcp_listener", "_push_tcp", "_send_dial_back"),
    ("http_listener", "_push_http", "_send_callbacks"),
    ("udp_listener", "_push_udp_listener", "_send_to_listener_port"),
)

#: The ``push:`` types the simulator sends a notification on.
PUSH_KINDS: tuple[str, ...] = tuple(kind for kind, _target, _sender in _PUSH_CHANNELS)


def _resolved(value: Any, fields: dict) -> Any:
    """A push field with its ``{config_field}`` templates filled in."""
    if isinstance(value, str) and "{" in value:
        return safe_substitute(value, fields)
    return value


def _push_block(driver_def: dict, kind: str) -> dict | None:
    """The driver's ``push:`` block when it is of ``kind``."""
    push = driver_def.get("push")
    if not isinstance(push, dict) or push.get("type") != kind:
        return None
    return push


def _port_number(value: Any, fields: dict) -> int:
    """The port a push block's ``port`` comes to, 0 when it is none."""
    try:
        port = int(str(_resolved(value, fields)).strip())
    except (TypeError, ValueError):
        return 0
    return port if 0 < port < 65536 else 0


def _multicast_target(push: dict, fields: dict) -> dict[str, Any]:
    group = str(_resolved(push.get("group", ""), fields) or "").strip()
    return {
        "group": group if is_multicast_group(group) else None,
        "port": _port_number(push.get("port"), fields),
    }


def _sse_target(push: dict, fields: dict) -> dict[str, Any]:
    raw = push.get("path")
    paths = [raw] if isinstance(raw, str) else list(raw or [])
    resolved = [str(_resolved(p, fields)).strip() for p in paths]
    return {"path": [p for p in resolved if p.startswith("/")]}


def _udp_listener_target(push: dict, fields: dict) -> dict[str, Any]:
    return {"port": _port_number(push.get("port"), fields)}


#: The push types whose block names where the message goes. The other two send
#: to whoever registered, so their blocks name nothing to resolve.
_TARGETS: dict[str, Callable[[dict, dict], dict[str, Any]]] = {
    "multicast": _multicast_target,
    "sse": _sse_target,
    "udp_listener": _udp_listener_target,
}


def push_target(push: dict, fields: dict) -> dict[str, Any]:
    """What each field of a ``push:`` block that says where a message goes
    comes to, its ``{config_field}`` templates filled from ``fields`` as the
    real driver fills them: falsy for one that comes to nothing usable, which
    leaves the device with no channel. Empty for a type that sends to whoever
    registered."""
    resolve = _TARGETS.get(push["type"])
    return resolve(push, fields) if resolve else {}


#: The ``push:`` types whose message is text of its own (an event, a posted
#: body), sent as it is written. On any other channel a message is a line's
#: bytes, which the escapes in its template name.
_TEXT_KINDS = ("sse", "http_listener")


def notices_are_text(driver_def: dict) -> bool:
    """Whether the driver's ``notifications:`` go out as the text they are
    written as, on a channel of ``_TEXT_KINDS``."""
    push = declared_push(driver_def)
    return push is not None and push["type"] in _TEXT_KINDS


def declared_push(driver_def: dict) -> dict | None:
    """The driver's ``push:`` block when the simulator sends on its type."""
    blocks = (_push_block(driver_def, kind) for kind in PUSH_KINDS)
    return next((block for block in blocks if block is not None), None)


class PushChannels:
    """The push targets a driver declares and the notifications sent on them."""

    # Host attributes (YAMLAutoSimulator and its server bases). Also asked of
    # the host: _instance_config, _get_delimiter, _to_wire and capacity_kind
    # (YAMLAutoSimulator); _silenced, log_protocol and send_to_listener
    # (BaseSimulator); push (TCPSimulator); push_datagram (the datagram
    # server); push_sse_event and post_http_callback (HTTPServerMixin).
    _driver_def: dict
    _send_frame: dict | None
    _reply_frame: Any
    name: str
    _is_udp: bool
    _is_osc: bool
    _is_http: bool
    _clients: dict
    _last_peer_ip: str
    _last_client_addr: tuple[str, int] | None
    _udp_transport: Any
    _state: dict
    _port: int

    # Before __init__ reaches its assignment (set_state can fire during
    # construction).
    _notification_map: dict[str, dict[str, str]] = {}

    def _set_up_push(self) -> None:
        """Resolve the driver's push block to its target, one per kind; at
        most one holds a target, because a block has one type."""
        # Multicast: notifications go to the resolved group:port only. The
        # sender socket is opened in start() and closed in stop().
        self._push_multicast = self._resolve_push_multicast()
        self._mcast_sock: socket.socket | None = None
        # SSE: a GET on one of these paths with Accept: text/event-stream is
        # held open and each notification is an event (data: <msg>\n\n).
        # `sse_paths` is the HTTP server's own name for the paths it holds.
        self.sse_paths = self._resolve_push_sse()
        # A session block makes the served stream name a session the way the
        # device does (header / opening event); the driver's register
        # commands then address it, and the simulator: section's handlers
        # answer them like any other request.
        sse = _push_block(self._driver_def, "sse")
        self.sse_session = (
            dict(sse["session"]) if sse and isinstance(sse.get("session"), dict) else None
        )
        # Dial-out: the driver's register/unregister commands are watched for
        # (recognized by their {listener_port} templates) and each
        # notification dials every registered subscriber once, wrapped in the
        # declared frame container.
        self._push_tcp = self._resolve_push_tcp_listener()
        # (host, port) -> consecutive delivery failures. Real devices prune
        # subscribers they can't reach; the simulator drops one after 3
        # straight failures so a departed platform doesn't get dialed forever.
        self._push_tcp_subscribers: dict[tuple[str, int], int] = {}
        self._push_tcp_tasks: set[asyncio.Task] = set()
        # HTTP callback: script handlers record the URL the controller
        # registers (register_callback() in the handler namespace), and each
        # notification is POSTed to every registered URL.
        self._push_http = _push_block(self._driver_def, "http_listener") is not None
        self._http_push_callbacks: list[str] = []
        # Listener port: each notification is one datagram to the port the
        # config names, on this computer (where the platform is), from this
        # device's own port number (BaseSimulator.send_to_listener), and NOT
        # to the control link: a device set to send its changes to an address
        # sends them only there.
        self._push_udp_listener = self._resolve_push_udp_listener()
        # The socket a stream device sends them from, held on its own number
        # while it runs (start_listener_sender).
        self._listener_sock: socket.socket | None = None

    # ── Resolving the push block ──

    def _resolved_push(self, kind: str) -> tuple[dict, dict[str, Any]] | None:
        """The driver's ``kind`` block and where it sends (``push_target``,
        with this device's settings), or None when it has none."""
        push = _push_block(self._driver_def, kind)
        return None if push is None else (push, push_target(push, self._instance_config()))

    def _resolve_push_multicast(self) -> tuple[str, int] | None:
        """The (group, port) a ``multicast`` block resolves to, or None."""
        resolved = self._resolved_push("multicast")
        if resolved is None:
            return None
        push, target = resolved
        if all(target.values()):
            return (target["group"], target["port"])
        logger.warning(
            "push block did not resolve to a multicast group/port "
            "(group=%r port=%r), so the simulator will not send notifications",
            push.get("group", ""), push.get("port"),
        )
        return None

    def _resolve_push_sse(self) -> list[str]:
        """The event-stream paths an ``sse`` block resolves to."""
        resolved = self._resolved_push("sse")
        if resolved is None:
            return []
        push, target = resolved
        if not target["path"]:
            logger.warning(
                "push block did not resolve to event-stream path(s) "
                "(path=%r), so the simulator will not send notifications",
                push.get("path"),
            )
        return target["path"]

    def _resolve_push_udp_listener(self) -> int | None:
        """The port a ``udp_listener`` block sends its packets to, or None."""
        resolved = self._resolved_push("udp_listener")
        if resolved is None:
            return None
        push, target = resolved
        if not target["port"]:
            logger.warning(
                "push block did not resolve to a UDP listener port "
                "(port=%r), so the simulator will not send notifications",
                push.get("port"),
            )
            return None
        return target["port"]

    def _resolve_push_tcp_listener(self) -> dict | None:
        """A ``tcp_listener`` block for dial-out emission.

        Returns ``{"frame": <frame_parser cfg or None>, "register": <compiled
        regex or None>, "unregister": ...}``. The register/unregister matchers
        are built from the named commands' own path/send templates, with the
        ``{listener_port}`` token becoming a port capture group — so the
        simulator recognizes the registration exactly as the driver sends it.
        """
        push = _push_block(self._driver_def, "tcp_listener")
        if push is None:
            return None
        commands = self._driver_def.get("commands") or {}
        return {
            "frame": push.get("frame_parser")
            if isinstance(push.get("frame_parser"), dict)
            else None,
            "register": _registration_matcher(commands, push.get("register")),
            "unregister": _registration_matcher(commands, push.get("unregister")),
        }

    # ── Dial-back subscribers (tcp_listener) ──

    def _watch_push_registration(self, text: str) -> bool:
        """Track dial-back subscribers from register/unregister commands.

        Observe-only bookkeeping run before normal dispatch; returns True
        when ``text`` was a registration command (callers use that to give
        an empty-success default response if no handler answers it).
        """
        if not self._push_tcp:
            return False
        for key, add in (("register", True), ("unregister", False)):
            matcher = self._push_tcp.get(key)
            m = matcher.match(text) if matcher else None
            if not m:
                continue
            try:
                port = int(m.group("lport"))
            except (IndexError, ValueError):
                # Template carried no {listener_port}; nothing to track.
                return True
            target = (self._last_peer_ip or "127.0.0.1", port)
            if add:
                self._push_tcp_subscribers[target] = 0
                self.log_protocol(
                    "in", f"(push subscriber registered: {target[0]}:{port})"
                )
            else:
                self._push_tcp_subscribers.pop(target, None)
                self.log_protocol(
                    "in", f"(push subscriber removed: {target[0]}:{port})"
                )
            return True
        return False

    def _wrap_push_tcp_frame(self, payload: bytes) -> bytes:
        """Wrap a notification payload in the frame the listener's own
        ``frame_parser`` reads, whatever its type (``framed_as_read``).
        Without one the payload goes out raw."""
        frame = (self._push_tcp or {}).get("frame")
        return framed_as_read(frame, payload, "A dial-back notification")

    def _emit_push_tcp(self, payload: bytes) -> None:
        """Dial each registered subscriber and push one framed notification."""
        if self._silenced:
            return
        framed = self._wrap_push_tcp_frame(payload)
        for target in list(self._push_tcp_subscribers):
            task = asyncio.ensure_future(self._dial_push_tcp(target, framed))
            self._push_tcp_tasks.add(task)
            task.add_done_callback(self._push_tcp_tasks.discard)

    async def _dial_push_tcp(self, target: tuple[str, int], framed: bytes) -> None:
        """One outbound notification connection: connect, send, close.

        Mirrors real dial-back devices, which prune subscribers they cannot
        reach — three consecutive failed deliveries drop the registration.
        """
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(target[0], target[1]), timeout=2.0
            )
            writer.write(framed)
            await writer.drain()
            writer.close()
            if target in self._push_tcp_subscribers:
                self._push_tcp_subscribers[target] = 0
            self.log_protocol("out", framed)
        except (OSError, asyncio.TimeoutError):
            failures = self._push_tcp_subscribers.get(target)
            if failures is None:
                return
            if failures + 1 >= 3:
                del self._push_tcp_subscribers[target]
                logger.info(
                    "%s: push subscriber %s:%d unreachable 3 times, removed",
                    self.name, target[0], target[1],
                )
            else:
                self._push_tcp_subscribers[target] = failures + 1

    # ── Webhook callbacks (http_listener) ──

    def register_callback(self, url: Any) -> None:
        """Record a notification callback URL (script-handler namespace).

        A handler matching the device's registration command calls this with
        the URL the controller supplied; subsequent state-change
        notifications POST there. Registering an already-known URL is a
        no-op, matching re-registration on reconnect.
        """
        url = str(url or "").strip()
        if url and url not in self._http_push_callbacks:
            self._http_push_callbacks.append(url)
            self.log_protocol("in", f"(callback registered: {url})")

    def unregister_callback(self, url: Any) -> None:
        """Drop a previously registered callback URL (script-handler
        namespace — for handlers matching the device's deregistration
        command)."""
        url = str(url or "").strip()
        if url in self._http_push_callbacks:
            self._http_push_callbacks.remove(url)
            self.log_protocol("in", f"(callback unregistered: {url})")

    @staticmethod
    def _callback_content_type(msg: str) -> str:
        """Content type for a rendered notification, from the payload's shape.

        Purely for protocol-log realism — the platform's dispatch reads only
        the body.
        """
        stripped = msg.lstrip()
        if stripped.startswith("<"):
            return "text/xml"
        if stripped.startswith(("{", "[")):
            return "application/json"
        return "text/plain"

    # ── Opening and closing what the channels hold ──

    def _open_multicast_sender(self) -> None:
        """Open the multicast emission socket (TTL 1, loopback enabled so a
        same-host platform listener receives the frames)."""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
            sock.setblocking(False)
            self._mcast_sock = sock
            logger.info(
                "%s multicast notifications to %s:%d",
                self.name, self._push_multicast[0], self._push_multicast[1],
            )
        except OSError as e:
            self._mcast_sock = None
            logger.warning("Could not open multicast sender: %s", e)

    def _open_push_channels(self) -> None:
        """Open what a channel holds while the device runs: the multicast
        sender."""
        if self._push_multicast:
            self._open_multicast_sender()

    def _close_push_channels(self) -> None:
        """Abandon in-flight dial-out notifications and close the multicast
        and listener senders."""
        for task in list(self._push_tcp_tasks):
            task.cancel()
        self._push_tcp_tasks.clear()
        if self._mcast_sock is not None:
            try:
                self._mcast_sock.close()
            except OSError:
                pass
            self._mcast_sock = None
        self._close_listener_sender()

    async def start_listener_sender(self, port: int) -> None:
        """Hold a UDP socket on ``port`` (0 = pick one) for a stream device's
        listener packets to leave from, and take its number as this device's.

        yaml_auto starts it as the UDP side of the device's one number
        (side_receiver.start_on_one_port), because each packet must leave from
        the number the stream server answers on, and Windows keeps blocks of
        numbers for itself on UDP that are free on TCP: held from the start, a
        refused number is traded for another before the device runs, where a
        socket opened for each send would have every send refused."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            sock.close()
            raise
        self._listener_sock = sock
        self._port = sock.getsockname()[1]

    async def stop_listener_sender(self) -> None:
        self._close_listener_sender()

    def _close_listener_sender(self) -> None:
        if self._listener_sock is not None:
            self._listener_sock.close()
            self._listener_sock = None

    # ── Notifications ──

    def _read_notifications(self, notifications: Any) -> None:
        """The ``notifications:`` templates: ``{state_key: {value: template}}``
        or ``{state_key: template}`` for any value (filed under ``*``).
        ``{key}`` is the state key, ``{value}`` the new value. A value's key
        is kept as YAML read it, for the lookup to read (an unquoted ``true:``
        arrives as a boolean)."""
        self._notification_map = {}
        for key, value_map in notifications.items():
            if isinstance(value_map, dict):
                self._notification_map[key] = {
                    k: str(v) for k, v in value_map.items()
                }
            elif isinstance(value_map, str):
                self._notification_map[key] = {"*": value_map}

    def _notification_template(self, key: str, value: Any) -> str | None:
        """The `notifications:` template for ``key`` taking ``value``: the
        one written for that value (picked as every value map picks,
        ``map_entry``), else the key's ``*`` template, else None."""
        value_map = self._notification_map.get(key) if self._notification_map else None
        if not value_map:
            return None
        found, template = map_entry(value_map, value)
        return (template if found else None) or value_map.get("*") or None

    def _push_channel(self) -> str | None:
        """The sender of the declared channel a notification goes out on: the
        first in ``_PUSH_CHANNELS`` holding a target, else None (the control
        link)."""
        for _kind, target, sender in _PUSH_CHANNELS:
            if getattr(self, target):
                return sender
        return None

    def _sends_notifications(self) -> bool:
        """Whether a ``notifications:`` template can reach the driver: the map
        has one and the device has a channel for it. An HTTP device with no
        push block of its own has none, and neither has an OSC one, which
        pushes only with ``push_state``, as OSC messages."""
        if not self._notification_map:
            return False
        return self._push_channel() is not None or not (self._is_http or self._is_osc)

    def _send_notification(self, template: str, key: str, value: Any) -> None:
        """Render a ``notifications:`` template for ``key``'s new value and
        deliver it. Values go in as the device's own numbers; the escapes its
        author typed are the bytes they name, but on a channel that carries
        text (``notices_are_text``)."""
        text_only = notices_are_text(self._driver_def)
        msg = render_notice(
            Notice(template, key, self._to_wire(key, value)),
            InWire(self._state, self._to_wire),
            str if text_only else value_as_it_is,
        )
        self._deliver_notification(msg if text_only else encode_escape_sequences(msg))

    def _deliver_notification(self, msg: str | bytes) -> None:
        """Send one unsolicited message the way this device pushes.

        The one door for every notification a simulator emits: a rendered
        ``notifications:`` template on a state change, or a script handler's
        ``notify(text)``, sent as the code says it. A driver with a declared
        channel gets its notifications on that channel ONLY — real devices
        with a dedicated notice feed never send those frames on the control
        connection.
        """
        payload = msg if isinstance(msg, bytes) else msg.encode()
        data = payload + self._get_delimiter()
        sender = self._push_channel()
        if sender is None:
            self._send_on_control_link(data)
        else:
            getattr(self, sender)(received_text(payload), data)

    def _peer_heard(self) -> bool:
        """Whether a datagram peer has spoken to the device: the only one a
        connectionless device can push to."""
        return bool(self._last_client_addr and self._udp_transport)

    def _control_link_open(self) -> bool:
        """Whether anyone is on the control link to push to: a UDP peer that
        spoke to the device, or a connected stream client."""
        return self._peer_heard() if self._is_udp else bool(self._clients)

    def _framed_for_link(self, data: bytes) -> bytes:
        """One message as it goes out on the control link, a reply or one the
        device sends unprompted, framed as the driver reads it: in the
        send_frame header when the driver declares one (it carries the
        device's own constant bytes, where a frame parser's writer has only
        zero bytes to put), else, on a byte stream, in the frame its
        ``frame_parser`` reads (``framed_as_read``). An empty message is no
        frame."""
        if self._send_frame:
            return apply_send_frame(self._send_frame, data)
        if not data or self.capacity_kind != "stream":
            return data
        return framed_as_read(self._reply_frame, data, "A reply")

    def _send_on_control_link(self, data: bytes) -> None:
        """Send on the control link: the last UDP peer that spoke to the
        device (the peer a real UDP server answers, and the only one it
        knows), else every connected stream client. Framed as a reply is
        (``_framed_for_link``), so the driver reads it the same way."""
        data = self._framed_for_link(data)
        if self._is_udp and not self._is_osc:
            self.push_datagram(data)
        elif self._clients:
            asyncio.ensure_future(self.push(data))

    def _send_multicast(self, _msg: str, data: bytes) -> None:
        if self._mcast_sock is not None and not self._silenced:
            try:
                self._mcast_sock.sendto(data, self._push_multicast)
                self.log_protocol("out", data)
            except OSError:
                logger.debug("Multicast notification send failed", exc_info=True)

    def _send_sse(self, msg: str, _data: bytes) -> None:
        # SSE events are self-framed — no delimiter appended.
        self.push_sse_event(msg)

    def _send_dial_back(self, _msg: str, data: bytes) -> None:
        # One outbound connection per registered subscriber, each carrying
        # one framed notification.
        if self._push_tcp_subscribers:
            self._emit_push_tcp(data)

    def _send_callbacks(self, msg: str, _data: bytes) -> None:
        # HTTP-callback bodies are self-framed — no delimiter appended. No
        # registered callback (the controller never sent its registration
        # command) means no delivery, matching a real device.
        for url in list(self._http_push_callbacks):
            asyncio.ensure_future(self.post_http_callback(
                url, msg,
                headers={"Content-Type": self._callback_content_type(msg)},
            ))

    def _send_to_listener_port(self, _msg: str, data: bytes) -> None:
        # One datagram per notification to the port the device is set to
        # send to; nobody registers, so it goes whether or not the platform
        # is listening, as on the device.
        self.send_to_listener(data, self._push_udp_listener)


class Notice(NamedTuple):
    """A ``notifications:`` template with the state key that changed and its
    new value, already the device's own number."""

    template: str
    key: str
    value: Any


def render_notice(
    notice: Notice, state: Mapping[str, Any] | None = None, put_in: PutIn = str,
) -> str:
    """Render a notification template. ``{value}`` / ``{key}`` substitute
    as before; an optional format spec (``{value:d}``, ``{value:04X}``)
    formats the value, as ``template_handler.formatted`` formats one, so
    ``{value:d}`` renders a boolean as a protocol's 0/1 instead of
    'True'/'False'. Then each ``{state.<key>}`` (template_handler's token)
    puts in another value ``state`` holds (the device's own numbers: the
    simulator passes its state as ``InWire`` reads it), with the same format
    specs, for a notice that reports several fields at once; a key ``state``
    does not hold is left as written. ``put_in`` is ``fill_state``'s."""

    def slot(m: re.Match) -> str:
        return put_in(formatted(notice.value if m.group(1) == "value" else notice.key, m.group(2)))

    return fill_state(_NOTIFICATION_SLOT.sub(slot, notice.template), state or {}, as_held, put_in)


def _registration_matcher(commands: dict, cmd_name: Any) -> re.Pattern | None:
    """The pattern a register/unregister command arrives as: its request's
    line (``http_request_line``, its query included) or its send template as
    its bytes arrive (``send_templates.as_it_arrives``), ``{listener_port}``
    a port capture, any other token one run of non-separators, an HTTP body
    or trailing whitespace allowed."""
    cmd = commands.get(cmd_name) if isinstance(cmd_name, str) else None
    form = command_form(cmd)
    if form == "http":
        template, reads = sent_line(*request_target(cmd), cmd.get("query_params")), as_written
        if template is None:
            return None
    elif form == "raw":
        template, reads = str(cmd["send"]), as_it_arrives
    else:
        return None
    pattern = placeholder_pattern(template, _registration_token, reads)
    return re.compile(r"^" + pattern + r"\s*(?:\|.*)?$")


def _registration_token(m: re.Match) -> str:
    """What a registration command's placeholder arrives as: the listener
    port a capture of its digits, any other token one run of non-separators."""
    return r"(?P<lport>\d+)" if m.group(1) == "listener_port" else r"[^&\s|]+"
