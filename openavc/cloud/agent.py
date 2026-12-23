"""
OpenAVC Cloud — Cloud agent main orchestrator.

The CloudAgent is the entry point for cloud connectivity. It manages
the WebSocket connection, handshake, session, and message pipeline.
All other cloud submodules (heartbeat, state_relay, command_handler)
are wired through the agent.

A refusal that means the cloud no longer accepts the key unpairs the system
through ``cloud/unpair.py``.

The alert monitor keeps what it raises until the cloud acknowledges it
(``cloud/alert_outbox.py``): its messages go through ``send_owned``, which
buffers nothing, and the agent hands it every ack, every ``not_taken`` and the
end of every connection. It runs on while the connection is down.

The receive loop awaits no handler that can take long: each request from the
cloud runs as its own task (``cloud/in_flight.py``), and a tunnel opens in a
task of its own (``cloud/tunnel.py``), so pings, acks and session messages
are read and answered while they run. An alert-rules update and a help
acknowledgement, whose events a script may hear for up to its handler's
timeout, run that way too. The messages it still handles in line (config,
capabilities, throttles, certificates, a tunnel's close) are quick and kept
in the order they came.
"""

from __future__ import annotations

import asyncio
import json
import time as _time
from datetime import datetime, timezone
from typing import Any, Callable, TYPE_CHECKING

import websockets
from websockets.exceptions import ConnectionClosed, InvalidURI, InvalidHandshake

from openavc.cloud.address import endpoint_is_encrypted
from openavc.cloud.alert_outbox import LATER, NEVER, Refused
from openavc.cloud.config import (
    CONNECTING_SENTENCE, KEY_REFUSED, UNPAIRED_WORDS, pairing_lock, stop_sentence,
    system_key_bytes,
)
from openavc.cloud.handshake import Handshake, HandshakeError
from openavc.cloud.alert_monitor import read_alert_forget
from openavc.cloud.answer import STOPPED
from openavc.cloud.in_flight import ANSWER_TYPES, BUSY, InFlight, sendable
from openavc.cloud.message_size import message_fits
from openavc.cloud.protocol import (
    STATE_BATCH,
    PING, ACK, SESSION_ROTATE, SESSION_INVALID,
    CONFIG_UPDATE, CAPABILITIES_UPDATE, THROTTLE, ERROR,
    COMMAND, CONFIG_PUSH, RESTART, DIAGNOSTIC,
    SOFTWARE_UPDATE, PANEL_SOFTWARE_UPDATE, TUNNEL_OPEN, TUNNEL_CLOSE, ALERT_RULES_UPDATE,
    AI_TOOL_CALL, GAP_REPORT, GET_PROJECT, GET_DEVICE_COMMANDS,
    CERT_RESULT, CERT_RENEW_DUE, HELP_ACKNOWLEDGED, NOT_TAKEN, ALERT, ALERT_FORGET,
    TUNNEL_FAILED, HEARTBEAT, PONG,
    UPSTREAM_PAYLOAD_BUILDERS, CAPABILITIES, CAPABILITY_GATED, REQUEST_ANSWERS,
    FATAL_REFUSAL_REASONS, BUILTIN_ALERT_KEYS, RECONNECT_BACKOFF_MAX,
    MAX_MESSAGE_BYTES, SUPPORTED_PROTOCOL_VERSIONS,
    build_pong_payload, build_gap_report_payload,
    build_heartbeat_payload, build_tunnel_failed_payload,
    parse_message, is_handshake_message,
    read_as, read_request, request_id_of, extract_payload, ProtocolError, RequestRefused,
    _now_iso,
)
from openavc.cloud.session import Session, SessionInvalid
from openavc.cloud.unpair import unpair
from openavc.cloud.sequencer import Sequencer
from openavc.core.supervision import (
    GIVEN_UP, RETRYING, Fault, Listener, Schedule, Supervisor, stopped_until_restart,
)
from openavc.utils.background import in_background
from openavc.utils.logger import get_logger
from openavc.utils.outbound import internet_tls_kwargs
from openavc.version import __version__

if TYPE_CHECKING:
    from openavc.core.state_store import StateStore
    from openavc.core.event_bus import EventBus
    from openavc.core.device_manager import DeviceManager

log = get_logger(__name__)

# The wait before each reconnect (core/supervision.py): 5 s, doubling, never
# longer than the wire contract's longest wait between reconnects. Each wait
# moves by up to a fifth either way: a cloud restart drops every paired system
# at once, and the jitter keeps them from all knocking again in the same second.
RECONNECT = Schedule(first=5, factor=2, cap=RECONNECT_BACKOFF_MAX, jitter=0.2)


class InsecureEndpoint(Exception):
    """The address the agent was about to connect to is not encrypted."""


#: Why the connection is not up, by what ended its last try, in words for the
#: integrator (the service record, core/runtime_services.py). A refusal no
#: retry can win says its stop's own words instead (``_trouble_with``).
_UNREACHABLE = "Cannot reach OpenAVC Cloud."
_LOST = "Lost the connection to OpenAVC Cloud."
_CLOCK_OFF = (
    "OpenAVC Cloud refused this system's clock, which is too far from the right "
    "time. Set the clock, or turn on network time."
)
_REFUSED = "OpenAVC Cloud refused the connection."
_FAILED = "The connection to OpenAVC Cloud stopped on an error. The server log has the details."


def _cloud_fault(cause: object) -> Fault:
    """The connection's fault class (core/supervision.py): a refusal no
    retry can win is permanent, and the first one ends the run (the cloud no
    longer accepts this key, the two sides share no protocol version, an
    address that is not encrypted); everything else is waited out."""
    if isinstance(cause, InsecureEndpoint):
        return Fault.PERMANENT
    if isinstance(cause, HandshakeError) and (
        cause.reason in FATAL_REFUSAL_REASONS or cause.reason == "version_mismatch"
    ):
        return Fault.PERMANENT
    return Fault.TRANSIENT


def _version_facts(cause: HandshakeError) -> dict[str, Any]:
    """What the version-mismatch stop's sentence is filled in with."""
    return {
        "supported": SUPPORTED_PROTOCOL_VERSIONS,
        "required": cause.detail_versions or "a newer version",
    }


def _wait_seconds(raw: Any) -> float:
    """A wait the cloud gave (a throttle's, a not_taken's) in seconds. It
    crosses the trust boundary, so it is coerced and clamped: a bad value can
    neither crash the sleep nor pin a message off forever."""
    try:
        wait = float(raw)
    except (TypeError, ValueError):
        wait = 30.0
    if wait != wait:  # NaN
        wait = 30.0
    return max(0.0, min(wait, THROTTLE_MAX_SECONDS))


def _help_request_of(msg: dict[str, Any]) -> str | None:
    """The help request a buffered message carries (an alert ``help:<id>``), or None."""
    if msg.get("type") != ALERT:
        return None
    alert_id = extract_payload(msg).get("alert_id")
    if isinstance(alert_id, str) and alert_id.startswith("help:"):
        return alert_id.removeprefix("help:")
    return None

# How long the agent tolerates total downstream silence before declaring the
# connection dead and reconnecting. Under traffic the cloud acks every ~5s;
# idle, it pings every 60s — so 150s of silence spans two missed ping cycles
# and is decisive, while a single dropped frame can never trigger it. Without
# this deadline a half-open connection (NAT timeout, dropped VPN) is only
# noticed when a heartbeat send fails at the TCP layer, which can take many
# minutes — during which system.cloud.status stays "connected".
DOWNSTREAM_SILENCE_TIMEOUT = 150
_WATCHDOG_CHECK_INTERVAL = 15

# Upper bound on a cloud-supplied throttle retry_after (defense in depth: the
# value crosses the trust boundary, so a hostile/buggy cloud can't pin a
# message type off forever). 1 hour is far beyond any legitimate backpressure.
THROTTLE_MAX_SECONDS = 3600

# How many consecutive downstream signature failures the agent tolerates before
# tearing down the session and reconnecting. A persistent failure is a key
# desync or tamper signal; silently dropping every message forever (no commands,
# no session rotation) is worse than forcing a fresh handshake.
MAX_CONSECUTIVE_SIG_FAILURES = 5

# What this instance says it CAN do: every capability in the wire contract's
# vocabulary (protocol.CAPABILITIES, where each one's meaning is written). The
# cloud answers with the subset it grants (`enabled_capabilities` in
# session_start), so a name here switches nothing on; it makes the capability
# askable. Some gate nothing on this side and exist only so the cloud knows
# what this release reads: `saved_logins` and `saved_command_params` (a pushed
# project's markers are kept, never sent to a device), and
# `panel_software_update` (announced by every system, panel or not; one
# without panel software refuses the message with `no_panel_software`).
# `tunnel_video` is sold per space; local viewing never consults it (see
# PluginAPI.viewer_access).
DEFAULT_CAPABILITIES = list(CAPABILITIES)

# Downstream messages this agent acts on only when the session was granted a
# capability (protocol.CAPABILITY_GATED, from each row's `requires`). The agent
# is a defense-in-depth gate: a cloud-side authorization bug that sends a
# tunnel_open, command, config_push or restart to a plan without the grant
# drives nothing here. `software_update` on `fleet_update` lets a cloud that
# lists the feature in `features_disabled` switch updates off; `cert_renew_due`
# on `trusted_certs` keeps a renewal nudge inert where the plan has none. Reads
# (`get_project`, `get_device_commands`), AI tool calls and `cert_result` stay
# ungated: they mutate nothing, or answer a request this agent chose to send.
_CAPABILITY_GATED: dict[str, str] = CAPABILITY_GATED

# Typed failure replies for request messages the agent refuses to dispatch
# (capability not negotiated, or the owning subsystem isn't wired). The cloud
# resolves each pending operation from the request's own result type -- it has
# no generic-error path into those futures -- so a refusal must answer in kind
# or the portal burns the full request timeout on a message the agent already
# dropped. Types absent here (cert_renew_due, tunnel_close, config/alert
# updates) have no cloud-side future waiting; dropping them stays silent.
_DROP_NACK_TYPES: dict[str, str] = REQUEST_ANSWERS

# Messages a subsystem handles whole: the agent's attribute that holds it, the
# method that takes the message, and its name for the log line when it is not
# running.
_SUBSYSTEM_HANDLERS: dict[str, tuple[str, str, str]] = {
    TUNNEL_CLOSE: ("_tunnel_handler", "handle_tunnel_close", "tunnel handler"),
    CERT_RESULT: ("_cert_manager", "handle_cert_result", "certificate manager"),
    CERT_RENEW_DUE: ("_cert_manager", "handle_renew_due", "certificate manager"),
}


async def _cancel_and_wait(task: asyncio.Task | None) -> None:
    """Cancel a task still running and wait for it to end."""
    if task is None or task.done():
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


class CloudAgent:
    """
    Main cloud agent — manages the connection to the cloud platform.

    Lifecycle:
    1. connect() — establish WSS, perform handshake, enter steady state
    2. Steady state: heartbeat loop, message processing, state relay
    3. On disconnect: reconnect with exponential backoff
    4. stop() — graceful shutdown
    """

    # Who hears how the connection is (set_service_record); none until set.
    _tell: Listener | None = None
    # The update policy the cloud last sent (session_start, config_update),
    # applied to an update manager handed over after it came; None before
    # the first session.
    _update_policy: dict[str, Any] | None = None

    def __init__(
        self,
        state: StateStore,
        events: EventBus,
        devices: DeviceManager,
        cloud_config: dict[str, Any],
    ):
        self.state = state
        self.events = events
        self.devices = devices

        # Cloud configuration
        self._endpoint: str = cloud_config.get("endpoint", "")
        self._system_key: bytes = self._load_system_key(cloud_config.get("system_key", ""))
        self._system_id: str = cloud_config.get("system_id", "")

        # Server-driven config (defaults, overridden by session_start)
        self._config: dict[str, Any] = {
            "heartbeat_interval": cloud_config.get("heartbeat_interval", 30),
            "state_batch_interval": cloud_config.get("state_batch_interval", 2),
            "state_batch_max_size": cloud_config.get("state_batch_max_size", 500),
            "max_alerts_per_minute": 10,
            "max_messages_per_minute": 300,
            "buffer_size": cloud_config.get("buffer_size", 1000),
            "ack_interval": 10,
            "compression": "none",
            # Feature switchboard for the agent-initiated push subsystems.
            # Keys mirror the cloud's DEFAULT_AGENT_CONFIG["features"]
            # (openavc-cloud/api/ws/handler.py) — downstream request/response
            # features are gated by capabilities, not listed here.
            "features": {
                "state_forwarding": True,
                "alerts": True,
            },
        }

        # Connection state
        self._ws: Any = None  # websockets.WebSocketClientProtocol
        self._session: Session | None = None
        self._sequencer = Sequencer(self._config["buffer_size"])
        self._enabled_capabilities: list[str] = []

        # Subsystems (set after engine wiring)
        self._heartbeat_collector: Any = None  # HeartbeatCollector
        self._state_relay: Any = None  # StateRelay
        self._command_handler: Any = None  # CommandHandler
        self._ai_tool_handler: Any = None  # AIToolHandler
        self._alert_monitor: Any = None  # AlertMonitor
        self._tunnel_handler: Any = None  # TunnelHandler
        self._cert_manager: Any = None  # CertificateManager
        # HelpRequests. The agent only needs it to deliver an acknowledgement
        # back down; raising goes the other way, straight from the macro step.
        self._help_requests: Any = None
        # Told when this agent's pairing is let go (unpair), so the engine
        # stops handing it out: a refused key unpairs from inside the agent.
        self._unpaired_hook: Callable[[CloudAgent], None] | None = None

        # The requests from the cloud running now, and the answers held while
        # there is no connection.
        self._in_flight = InFlight(self.send_message)

        # Tasks
        self._recv_task: asyncio.Task | None = None
        self._heartbeat_task: asyncio.Task | None = None
        self._watchdog_task: asyncio.Task | None = None
        self._connection_loop_task: asyncio.Task | None = None
        self._running = False
        self._stopping = False
        self._connected = False

        # Consecutive downstream signature-verification failures (reset on any
        # successful verify). A persistent run forces a session teardown.
        self._sig_failure_count = 0

        # Monotonic time of the last downstream frame; the liveness watchdog
        # reconnects when it goes stale past DOWNSTREAM_SILENCE_TIMEOUT.
        self._last_downstream_at: float = 0.0

        # Reconnection: the run's supervisor (its schedule, fault class and
        # give-up); each run of the connection loop starts its own.
        self._reconnect = Supervisor(RECONNECT, fault_class=_cloud_fault, tell=self._tell)
        self._disconnect_time: str | None = None
        self._reconnect_count = 0

        # Why the agent gave up, when it did. Set only on the conditions that
        # retrying cannot fix (revoked key, no shared protocol version) so the
        # UI can show a cause instead of a bare "Offline" that looks like a
        # network blip the operator should wait out.
        self._stop_reason: str = ""
        self._stop_detail: str = ""

        # Tracking
        self._connected_at: float = 0  # time.time() when connected
        self._last_heartbeat_at: float = 0  # time.time() of last heartbeat sent

        # Throttle tracking: msg_type -> asyncio.Event (cleared when throttled).
        # The release tasks and their deadlines are tracked so shutdown/reconnect
        # can cancel them (no GC of pending tasks, no stale task from a prior
        # connection releasing a throttle the cloud set on the new one) and so
        # overlapping throttles release on the LATEST deadline, not the first.
        self._throttles: dict[str, asyncio.Event] = {}
        self._throttle_tasks: dict[str, asyncio.Task] = {}
        self._throttle_deadlines: dict[str, float] = {}

        # Application version
        self._version = __version__

    @staticmethod
    def _load_system_key(key_input: str | bytes) -> bytes:
        """Load system key from config (hex string or raw bytes)."""
        return system_key_bytes(key_input)

    @staticmethod
    def _normalize_capabilities(value: Any) -> list[str] | None:
        """Validate a capabilities payload into a clean ``list[str]``.

        Capabilities cross the cloud trust boundary at both the handshake and
        the mid-session ``capabilities_update``. A malformed payload (not a list,
        or non-string entries) must not be stored unvalidated — the gate consults
        this list to decide whether to dispatch high-risk messages. Returns the
        filtered string list, or ``None`` if the payload isn't a list at all.
        """
        if not isinstance(value, list):
            return None
        return [c for c in value if isinstance(c, str)]

    # --- Lifecycle ---

    async def connect(self) -> None:
        """
        Start the cloud agent connection loop.

        Connects to the cloud endpoint, performs the handshake, and enters
        steady state. Automatically reconnects on failure.
        """
        if not self._endpoint or not self._system_key:
            log.warning("Cloud agent: no endpoint or system key configured, not starting")
            return

        # Fail closed on a cleartext endpoint: never start the loop (and so never
        # send the auth proof) over an unencrypted transport.
        if not endpoint_is_encrypted(self._endpoint):
            log.error(
                "Cloud agent: refusing to connect to non-encrypted endpoint %r — "
                "wss:// is required (ws:// is allowed only for loopback dev).",
                self._endpoint,
            )
            self._give_up("insecure_endpoint", endpoint=self._endpoint)
            return

        self._running = True
        self._stopping = False
        self._say(RETRYING, CONNECTING_SENTENCE)
        log.info(f"Cloud agent: connecting to {self._endpoint}")

        # Start the connection loop as a background task. Keep the handle so
        # stop() can cancel a loop that's mid-reconnect or sleeping in backoff,
        # otherwise the detached task can resurrect the connection/subsystems
        # after a graceful shutdown.
        self._connection_loop_task = in_background(
            self._connection_loop(), log, "Cloud agent: the connection loop failed",
            then=stopped_until_restart(self._say),
        )

    async def stop(self) -> None:
        """Gracefully stop the cloud agent."""
        log.info("Cloud agent: stopping")
        self._stopping = True
        self._running = False

        # The requests still running end first, while the connection can
        # still carry their answers.
        await self._in_flight.stop()

        # Then the connection loop. If it's mid-reconnect this lands a
        # CancelledError on its current await (running _connect_and_run's finally,
        # which closes the WS and stops the relay/alert subsystems), and if it's
        # asleep in backoff this wakes it immediately instead of blocking
        # shutdown for up to RECONNECT.cap seconds. Without this the detached loop
        # can re-establish the connection and restart subsystems we tear down
        # below.
        # The loop stops itself when the cloud refuses the key (unpair), and
        # a task cannot wait on itself.
        loop_task, self._connection_loop_task = self._connection_loop_task, None
        if loop_task is not asyncio.current_task():
            await _cancel_and_wait(loop_task)

        for task in [self._recv_task, self._heartbeat_task, self._watchdog_task]:
            await _cancel_and_wait(task)

        # Cancel any pending throttle-release tasks so they don't outlive the
        # agent (a large retry_after can leave one sleeping for an hour).
        for task in list(self._throttle_tasks.values()):
            await _cancel_and_wait(task)
        self._throttle_tasks.clear()
        self._throttle_deadlines.clear()

        # Stop subsystems, the command handler's own work (a whole backup's upload) among them
        subsystems = (self._command_handler, self._tunnel_handler, self._state_relay,
                      self._alert_monitor, self._cert_manager)
        for stop in filter(asyncio.iscoroutinefunction, (getattr(s, "stop", None) for s in subsystems)):
            await stop()

        # Close WebSocket
        if self._ws:
            try:
                await self._ws.close()
            except (ConnectionClosed, OSError):
                pass  # Best-effort close during shutdown
            self._ws = None

        if self._session:
            self._session.invalidate()
            self._session = None

        self._connected = False
        # A stopped agent (unpaired, or cloud switched off) has no cloud whose
        # notice still applies, so the Programmer stops showing it.
        self._apply_upgrade_notice(None)
        log.info("Cloud agent: stopped")

    def _apply_upgrade_notice(self, notice: dict[str, Any] | None) -> None:
        """Take in session_start's upgrade notice, or clear it with None.

        Sets `system.cloud_upgrade_required` and `system.cloud_min_version`,
        which the Programmer's Cloud Connection page and Dashboard show as
        "Cloud features need OpenAVC vX or later. Update this system.", and
        switches off the capabilities the notice lists in `features_disabled`.
        The cloud still grants them in `enabled_capabilities`, so only this
        side turns them off; everything else keeps working.
        """
        if not notice:
            self.state.set("system.cloud_upgrade_required", False, source="cloud")
            self.state.set("system.cloud_min_version", "", source="cloud")
            return
        min_ver = notice.get("min_version", "")
        self.state.set("system.cloud_upgrade_required", True, source="cloud")
        self.state.set(
            "system.cloud_min_version", min_ver if isinstance(min_ver, str) else "",
            source="cloud",
        )
        log.warning("Cloud requires core v%s or later: %s", min_ver, notice.get("message", ""))
        features_disabled = notice.get("features_disabled") or []
        removed = [c for c in self._enabled_capabilities if c in features_disabled]
        if removed:
            self._enabled_capabilities = [
                c for c in self._enabled_capabilities if c not in features_disabled
            ]
            log.warning("Cloud agent: disabled capabilities due to outdated core: %s", removed)

    # --- Connection Loop ---

    def _give_up(self, reason: str, **facts: Any) -> None:
        """Stop retrying for a refusal no retry can win, and say why on screen.

        ``reason`` is one of cloud/config's STOP_REASONS, whose sentence
        ``facts`` fill in: the words every screen shows for it.

        No cloud session applies after this, so the last upgrade notice goes
        with it rather than standing beside the stop reason.
        """
        detail = stop_sentence(reason, **facts)
        self._running = False
        self._stop_reason = reason
        self._stop_detail = detail
        self.state.set("system.cloud.status", reason, source="cloud")
        self.state.set("system.cloud.status_detail", detail, source="cloud")
        self._say(GIVEN_UP, detail)
        self._apply_upgrade_notice(None)

    async def _unpair_refused_key(self) -> None:
        """Let this pairing go on the cloud's refusal of its key, in turn with
        any other change to the pairing. One that went first (an Unpair, a
        re-pair) has already stopped this agent, and this does nothing."""
        async with pairing_lock():
            if self._stopping:
                return
            try:
                await unpair(KEY_REFUSED, self)
            except OSError:
                log.exception("Cloud agent: stopped, but the unpair could not be saved")

    async def _connection_loop(self) -> None:
        """Connect, and connect again on the run's supervisor
        (core/supervision.py) until a refusal no retry can win ends it
        (``_cloud_fault``)."""
        self._reconnect = Supervisor(RECONNECT, fault_class=_cloud_fault, tell=self._tell)
        while self._running and not self._stopping:
            try:
                cause = await self._one_connection()
            except asyncio.CancelledError:
                return

            if not self._running or self._stopping:
                return

            wait = self._reconnect.failed(cause, self._trouble_with(cause))
            if wait is None:
                await self._stop_for(cause)
                return

            # Record disconnect time
            if self._connected:
                self._disconnect_time = _now_iso()
                self._connected = False
                self.state.set("system.cloud.status", "disconnected", source="cloud")

            log.info(f"Cloud agent: reconnecting in {wait:.0f}s")
            await asyncio.sleep(wait)
            self._reconnect_count += 1

    async def _one_connection(self) -> object:
        """One connection, from the dial until it ends: what ended it, for
        the fault class (``Fault.TRANSIENT`` when it simply closed)."""
        try:
            await self._connect_and_run()
        except HandshakeError as e:
            log.error(f"Cloud agent: handshake failed — {e} (reason: {e.reason})")
            return e
        except InsecureEndpoint as e:
            return e
        except (ConnectionClosed, OSError, InvalidURI, InvalidHandshake) as e:
            log.warning(f"Cloud agent: connection error — {e}")
            return e
        except SessionInvalid as e:
            log.warning(f"Cloud agent: session invalidated — {e}")
            return e
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # Catch-all: prevents unknown errors from killing the reconnect loop
            log.exception("Cloud agent: unexpected error in connection loop")
            return e
        return Fault.TRANSIENT

    async def _stop_for(self, cause: object) -> None:
        """The run gave up on ``cause``, a permanent fault: let the pairing go
        when the cloud no longer accepts this key, else stop and say why."""
        if isinstance(cause, InsecureEndpoint):
            # Defense in depth: never send the system-key-derived auth proof
            # or signed payloads over a cleartext transport, so a reconfigured
            # endpoint cannot downgrade us.
            log.error("Cloud agent: refusing insecure endpoint %r — wss:// required.", self._endpoint)
            self._give_up("insecure_endpoint", endpoint=self._endpoint)
        elif cause.reason in FATAL_REFUSAL_REASONS:
            # The cloud no longer accepts this key (removed, or replaced by a
            # newer pairing of the space), so every retry earns the same
            # refusal. The pairing is over: let it go.
            log.error("Cloud agent: the cloud no longer accepts this system's key. Unpairing.")
            await self._unpair_refused_key()
        else:
            # A version mismatch: the two sides share no wire protocol
            # version, so every retry earns the identical rejection. Left
            # retrying, that is a whole fleet knocking on the door every five
            # minutes forever with nothing to show the operator. Stop, and
            # name the fix: updating this instance is a person's action, not
            # something to wait out.
            self._give_up("version_mismatch", **_version_facts(cause))
            log.error(f"Cloud agent: {self._stop_detail} Stopping.")

    def _trouble_with(self, cause: object) -> str:
        """Why the connection is not up after ``cause``, in words for the
        integrator: a refusal no retry can win in the words its stop shows,
        anything else as what went wrong."""
        if isinstance(cause, InsecureEndpoint):
            return stop_sentence("insecure_endpoint", endpoint=self._endpoint)
        if isinstance(cause, HandshakeError):
            if cause.reason in FATAL_REFUSAL_REASONS:
                return UNPAIRED_WORDS[KEY_REFUSED].sentence
            if cause.reason == "version_mismatch":
                return stop_sentence("version_mismatch", **_version_facts(cause))
            return _CLOCK_OFF if cause.reason == "timestamp_expired" else _REFUSED
        if cause is Fault.TRANSIENT or isinstance(cause, (ConnectionClosed, SessionInvalid)):
            return _LOST
        if isinstance(cause, (OSError, InvalidURI, InvalidHandshake)):
            return _UNREACHABLE
        return _FAILED

    def _say(self, state: str, reason: str) -> None:
        """Tell the service record how the connection is (set_service_record)."""
        if self._tell is not None:
            self._tell(state, reason)

    async def _connect_and_run(self) -> None:
        """Single connection attempt: connect, handshake, run."""
        # connect() already refuses an address that is not encrypted;
        # re-assert it at the point of connection, which ends the run
        # (_stop_for) rather than reconnecting.
        if not endpoint_is_encrypted(self._endpoint):
            raise InsecureEndpoint(self._endpoint)

        self.state.set("system.cloud.status", "connecting", source="cloud")

        # Clear stale throttles from the previous connection, cancelling any
        # in-flight release task so it can't fire against the new connection.
        for task in list(self._throttle_tasks.values()):
            if not task.done():
                task.cancel()
        self._throttle_tasks.clear()
        self._throttle_deadlines.clear()
        for event in self._throttles.values():
            event.set()
        self._throttles.clear()

        # Connect WebSocket. wss:// verifies the way every other internet
        # request does (utils/outbound.py: the OS certificate store, then
        # certifi), so the cloud and the downloads trust the same certificates;
        # the proxy comes from the environment.
        self._ws = await websockets.connect(
            self._endpoint,
            ping_interval=None,  # We handle our own ping/pong
            ping_timeout=None,
            close_timeout=10,
            max_size=MAX_MESSAGE_BYTES,  # 1 MB — the shared wire cap
            **internet_tls_kwargs(self._endpoint),
        )

        try:
            # Perform handshake
            handshake = Handshake(
                system_id=self._system_id,
                system_key=self._system_key,
                version=self._version,
                capabilities=DEFAULT_CAPABILITIES,
            )

            result = await handshake.perform(
                send=self._send_raw,
                recv=self._recv_raw,
            )

            # Create session
            self._session = Session(
                session_id=result.session_id,
                session_token=result.session_token,
                signing_key=result.signing_key,
                session_expires=result.session_expires,
                system_key=self._system_key,
            )

            # Apply server config
            self._apply_config(result.config)
            self._enabled_capabilities = self._normalize_capabilities(
                result.enabled_capabilities
            ) or []

            self._apply_upgrade_notice(result.upgrade_required)

            # Apply the cloud update policy to the UpdateManager. Always apply,
            # even when update_policy is absent: session_start carries the full
            # authoritative config, so a missing policy means the documented
            # default 'manual' (apply_update_policy treats {} as manual and tears
            # down any auto loop), not "keep whatever loop was running before".
            await self._sync_update_policy(result.config)

            # Capture the prior session's last-acked seq before the reset
            # clears it: reset_for_new_session zeroes it so the new session's
            # acks (which restart from seq 1) are accounted for. The value is
            # sent in the resume message as a diagnostic — the cloud logs it
            # but always replies "replay everything" (replay_from_seq=1),
            # since the buffer holds only unacked messages anyway.
            prior_last_ack = self._sequencer.last_ack_seq

            # Reset sequencer for new session: what it holds is renumbered
            # from 1, a message dropped unacknowledged leaving its number out.
            self._sequencer.reset_for_new_session()

            # Handle reconnection resume. Resume failure (e.g. cloud restarted
            # and lost the prior session) must not tear down the fresh session
            # we just established — drop the buffered messages and continue.
            # Buffered payloads are heartbeats and state batches; losing them
            # is acceptable, looping the connection forever is not. Their
            # numbers stay used, so the next message shows the cloud the gap.
            # What the cloud sent before its resume_from (the session's alert
            # rules) is kept, and the receive loop handles it first, either way.
            is_reconnect = self._disconnect_time is not None
            if is_reconnect and self._sequencer.buffer_count > 0:
                buffered = self._sequencer.buffer_count
                try:
                    replay_from = await handshake.send_resume(
                        send=self._send_raw,
                        recv=self._recv_raw,
                        last_ack_seq=prior_last_ack,
                        buffered_count=buffered,
                        disconnected_at=self._disconnect_time or "",
                    )
                    await self._replay_buffered(replay_from)
                except HandshakeError as e:
                    log.warning(
                        "Cloud agent: resume rejected by cloud (%s); "
                        "dropping %d buffered message(s) and continuing on the fresh session.",
                        e.reason, buffered,
                    )
                    self._sequencer.clear_buffer()

            # A stop() may have landed during the handshake/resume awaits. Bail
            # before spinning up steady-state tasks and subsystems so we don't
            # resurrect what stop() is tearing down.
            if self._stopping or not self._running:
                return

            # Connected!
            self._connected = True
            self._connected_at = _time.time()
            self._reconnect.succeeded()
            self._disconnect_time = None
            self._sig_failure_count = 0
            # Any earlier give-up cause is history now — clear it so a stale
            # "needs an update" can't outlive the update that fixed it.
            self._stop_reason = ""
            self._stop_detail = ""
            self.state.set("system.cloud.status", "connected", source="cloud")
            self.state.set("system.cloud.status_detail", "", source="cloud")
            self.state.set("system.cloud.session_id", result.session_id, source="cloud")
            log.info("Cloud agent: connected and authenticated")

            # What the requests answered while there was no connection.
            await self._send_held_answers()

            # Start steady-state tasks
            self._last_downstream_at = _time.monotonic()
            self._recv_task = asyncio.create_task(self._receive_loop(handshake.early))
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())
            self._watchdog_task = asyncio.create_task(self._liveness_watchdog())

            # Start the push subsystems the feature switchboard enables
            # (state relay / alert monitor) — same sync used mid-session
            # when a config_update flips a flag.
            await self._sync_feature_subsystems(new_connection=True)

            # Trusted-certificate connect-time self-check (renews certs for
            # instances that were offline through their renewal window), and
            # the tunnels that ended while the cloud could not hear.
            for subsystem in filter(None, (self._cert_manager, self._tunnel_handler)):
                await subsystem.start()

            # Run until either steady-state task finishes (a clean disconnect
            # returns from the receive loop; an error raises), then re-raise the
            # first real error to drive reconnect.
            await self._await_steady_state(
                self._recv_task, self._heartbeat_task, self._watchdog_task
            )

        finally:
            await self._connection_over()

    async def _connection_over(self) -> None:
        """Clean up after a connection: stop the subsystems that start again
        (and re-send their initial state) on the next one, and end every
        tunnel, its secret with it. The alert monitor runs on, judging what
        happens while there is no connection; what it sent on this one and
        the cloud never acknowledged waits for the next. Its receive,
        heartbeat and watchdog loops end first: one left behind by a
        connection that dropped while it was starting would run on beside the
        next one's."""
        await self._end_loops()
        for subsystem in filter(None, (self._tunnel_handler, self._state_relay, self._cert_manager)):
            await subsystem.stop()
        if self._alert_monitor:
            self._alert_monitor.outbox.connection_ended()
        if self._ws:
            try:
                await self._ws.close()
            except (ConnectionClosed, OSError):
                pass  # Best-effort close during disconnect cleanup
            self._ws = None

    async def _end_loops(self) -> None:
        """End this connection's receive, heartbeat and watchdog loops."""
        loops = [
            task for task in (self._recv_task, self._heartbeat_task, self._watchdog_task)
            if task is not None and not task.done()
        ]
        for task in loops:
            task.cancel()
        await asyncio.gather(*loops, return_exceptions=True)

    @staticmethod
    async def _await_steady_state(*tasks: asyncio.Task) -> None:
        """Wait for the first steady-state task to finish, then tear down.

        ``asyncio.gather`` would leave the surviving siblings running against
        the closing socket (and their exceptions unretrieved) if one task
        raised. Instead wait for FIRST_COMPLETED, cancel + await the
        still-pending siblings, then re-raise the first real exception so
        reconnect is driven by the original error (a clean return from the
        receive loop raises nothing and the caller reconnects normally).
        """
        done, pending = await asyncio.wait(
            set(tasks),
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        for task in done:
            exc = task.exception()
            if exc is not None:
                raise exc

    # --- Message Pipeline ---

    async def send_message(self, msg_type: str, payload: dict[str, Any]) -> bool:
        """
        Send a signed, sequenced message to the cloud.

        This is the primary send interface for subsystems (heartbeat,
        state_relay, command_handler).

        Args:
            msg_type: Message type constant.
            payload: Message payload dict.

        Returns:
            True when the message went onto the wire path: sequenced, and
            buffered for replay until the cloud acks it. False when it was
            dropped here (not connected, throttled, or too large), so a
            caller that tells a person it was sent can ask.

        A request's answer is never dropped for want of a connection, nor
        for a throttle: it is held for the next connection, or until the
        throttle lifts (``cloud/in_flight.py``), and True. One whose send
        found the connection closed was sequenced first, so the next
        connection replays it; that is True as well.
        """
        if msg_type in ANSWER_TYPES:
            return await self._send_answer(msg_type, payload)
        if not self._can_send() or self.held_back(msg_type):
            return False
        return await self._send_signed(msg_type, payload)

    async def send_owned(self, msg_type: str, payload: dict[str, Any]) -> int | Refused:
        """Send a message its owner keeps until the cloud acknowledges it
        (the alert monitor's, ``cloud/alert_outbox.py``): numbered and signed,
        buffered nowhere here, so it is never held twice.

        Answers the sequence it went under; ``LATER`` when there is no
        connection, the cloud has the type backing off, or the connection
        closed under the send; ``NEVER`` when it is too large for the wire.
        """
        if not self._can_send() or self.held_back(msg_type):
            return LATER
        msg = self._envelope(msg_type, payload)
        if msg is None:
            return NEVER
        seq = self._sequencer.number(msg)
        self._session.sign_outgoing(msg)
        try:
            await self._send_raw_str(json.dumps(msg))
        except ConnectionClosed:
            return LATER
        return seq

    async def _send_answer(self, msg_type: str, payload: dict[str, Any]) -> bool:
        """A request's answer (``send_message``): held for the next connection
        when there is none, and while the cloud's throttle holds its type
        (sent when the throttle lifts, ``_unthrottle``), since the cloud waits
        for it and nothing asks again; True once sequenced, the send's own
        close included. One larger than a message says so instead."""
        self._in_flight.answered(payload)
        payload = sendable(msg_type, payload)
        if not self._can_send() or self.held_back(msg_type):
            return self._in_flight.hold(msg_type, payload)
        try:
            return await self._send_signed(msg_type, payload)
        except ConnectionClosed:
            return True

    def _can_send(self) -> bool:
        """Whether there is a connection and a session to send on."""
        return bool(self._connected and self._session and self._ws)

    def held_back(self, msg_type: str) -> bool:
        """Whether the cloud's throttle drops this message now.

        A heartbeat rides through the GLOBAL gate. It is not something the
        room wants to say — it is how the cloud knows the room is there, and
        the cloud marks a system offline after two minutes without one. So
        dropping heartbeats for the backoff tells the portal a working room
        is offline, which is the one thing it exists to be right about; a
        chatty room throttled repeatedly reaches that in three misses. Same
        reasoning as the pong and gap_report bypass in _send_signed. The
        per-type heartbeat limit still applies (the cloud allows 10 a minute
        against an interval of one every 30 seconds), so this is a bypass of
        the ceiling, not of the bound.
        """
        global_throttle = self._throttles.get("global")
        if global_throttle and not global_throttle.is_set() and msg_type != HEARTBEAT:
            log.debug("Cloud agent: global throttle active, dropping message")
            return True
        throttle_event = self._throttles.get(msg_type)
        if throttle_event and not throttle_event.is_set():
            log.debug(f"Cloud agent: message type {msg_type} is throttled, dropping")
            return True
        return False

    async def _send_held_answers(self) -> None:
        """Send the answers held while there was no connection or a throttle
        held them, oldest first; one a throttle still holds is held again."""
        for msg_type, payload in self._in_flight.take_held():
            await self.send_message(msg_type, payload)

    async def _send_signed(self, msg_type: str, payload: dict[str, Any]) -> bool:
        """Envelope, sequence, sign, and send — the one live wire path for
        steady-state upstream messages (build_signed_message is the same
        envelope in pure-function form for tests; here the seq comes from
        the sequencer, which also buffers the message for replay).

        Unlike send_message this skips the connected/throttle gates, so
        pong and gap_report replies still flow while the agent is throttled
        — the cloud's liveness check reaps a connection whose ping gets no
        nonce-matched pong and no other inbound traffic.

        Returns True once the message is sequenced and buffered, False when
        it was refused before that.
        """
        if not self._session:
            return False
        msg = self._envelope(msg_type, payload)
        if msg is None:
            return False

        # Assign sequence number and buffer
        self._sequencer.assign_seq(msg)

        # Sign and serialize immediately (before any await) to prevent
        # shared payload data from being mutated by concurrent tasks
        # between signing and sending.
        self._session.sign_outgoing(msg)
        raw = json.dumps(msg)

        # Send pre-serialized string
        await self._send_raw_str(raw)
        return True

    @staticmethod
    def _envelope(msg_type: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        """The message around a payload, or None when it is too large to send.

        The size backstop comes BEFORE the sequencer touches the message: an
        oversize frame would be rejected by the cloud's 1 MB inbound cap, but
        once buffered it replays and is re-rejected on every reconnect forever
        (high-priority types are near-immune to eviction). Callers that can
        legitimately produce big payloads (project embeds) pre-check against
        MAX_EMBED_BYTES and reply with a typed error instead; this guard is
        the last resort for everything else, so it drops rather than raises.
        """
        msg = {"type": msg_type, "ts": _now_iso(), "payload": payload}
        if not message_fits(msg):
            log.error(
                "Cloud agent: refusing to send oversize %s message "
                "(payload exceeds the %d-byte wire limit)",
                msg_type, MAX_MESSAGE_BYTES,
            )
            return None
        return msg

    async def _send_raw(self, msg: dict[str, Any]) -> None:
        """Send a raw message dict over the WebSocket."""
        await self._send_raw_str(json.dumps(msg))

    async def _send_raw_str(self, raw: str) -> None:
        """Send a pre-serialized JSON string over the WebSocket."""
        ws = self._ws  # Capture local reference to avoid race
        if not ws:
            return
        try:
            await ws.send(raw)
        except ConnectionClosed:
            raise
        except OSError:
            log.exception("Cloud agent: error sending message")

    async def _recv_raw(self) -> str:
        """Receive a raw message string from the WebSocket."""
        if not self._ws:
            raise ConnectionClosed(None, None)
        return await self._ws.recv()

    async def _receive_loop(self, early: list[str] | None = None) -> None:
        """Main receive loop — process incoming messages, starting with
        ``early``: the frames that came while a resume waited for its answer,
        in the order they came."""
        try:
            for raw in early or ():
                await self._take_frame(raw)
            while self._running and self._ws:
                await self._take_frame(await self._recv_raw())
        except ConnectionClosed:
            log.info("Cloud agent: connection closed")
        except asyncio.CancelledError:
            return

    async def _take_frame(self, raw: str) -> None:
        """Handle one downstream frame; only a session the cloud ended escapes."""
        self._last_downstream_at = _time.monotonic()
        try:
            msg = parse_message(raw)
            await self._handle_message(msg)
        except ProtocolError as e:
            log.warning(f"Cloud agent: protocol error — {e}")
        except SessionInvalid:
            raise
        except Exception:
            # Catch-all: isolates per-message handling errors from the receive loop
            log.exception("Cloud agent: error handling message")

    async def _handle_message(self, msg: dict[str, Any]) -> None:
        """Dispatch an incoming message to the appropriate handler."""
        msg_type = msg.get("type", "")

        # Handshake messages shouldn't arrive during steady state
        if is_handshake_message(msg):
            log.warning(f"Cloud agent: unexpected handshake message '{msg_type}' during steady state")
            return

        # Verify signature on steady-state messages. A signature mismatch is a
        # tamper or key-desync signal: dropping the message is right, but a
        # *persistent* run means every downstream command/rotation is silently
        # lost forever, so after a threshold we tear down the session and
        # reconnect (a fresh handshake re-derives the signing key).
        if self._session and not self._session.verify_incoming(msg):
            self._sig_failure_count += 1
            log.warning(
                f"Cloud agent: invalid signature on '{msg_type}' message, rejecting "
                f"({self._sig_failure_count}/{MAX_CONSECUTIVE_SIG_FAILURES})"
            )
            if self._sig_failure_count >= MAX_CONSECUTIVE_SIG_FAILURES:
                log.error(
                    "Cloud agent: %d consecutive signature failures — tearing down "
                    "session to re-handshake.",
                    self._sig_failure_count,
                )
                raise SessionInvalid("persistent downstream signature failure")
            return

        # A message verified (or there's no session yet): reset the failure run.
        self._sig_failure_count = 0

        # Validate downstream sequence
        seq = msg.get("seq")
        if seq is not None and not self._sequencer.validate_downstream_seq(seq):
            return  # Duplicate or out-of-order

        # Report any detected sequence gaps to the cloud (via _send_signed
        # so the report still flows while the agent is throttled)
        if seq is not None:
            gap = self._sequencer.pop_gap()
            if gap:
                gap_start, gap_end = gap
                log.info(f"Cloud agent: reporting gap — missing seqs {gap_start}–{gap_end}")
                await self._send_signed(
                    GAP_REPORT, build_gap_report_payload(gap_start, gap_end)
                )

        # Check for session rotation trigger
        if self._session and seq is not None:
            self._session.check_rotation(seq)

        # Capability gating: refuse messages the cloud sent for features this
        # session didn't negotiate. The protocol's rule: "If `tunnel` is not
        # enabled, the agent does not listen for `tunnel_open` messages." Then
        # a request is checked against its contract row. Each refusal answers
        # with the request's typed failure result, naming what was wrong, so
        # the cloud fails fast instead of burning its request timeout.
        required = _CAPABILITY_GATED.get(msg_type)
        if required and required not in self._enabled_capabilities:
            log.warning(
                f"Cloud agent: dropping {msg_type} — '{required}' capability "
                f"not enabled for this session (enabled: {self._enabled_capabilities})"
            )
            await self._nack_undispatched(
                msg,
                f"capability_disabled: the '{required}' capability is not "
                f"enabled for this system",
            )
            return
        if msg_type in REQUEST_ANSWERS:
            try:
                read_request(msg)
            except RequestRefused as refused:
                # One with no request_id is only logged: nothing can match an answer.
                log.warning(f"Cloud agent: not running {msg_type}: {refused.reason}")
                await self._nack_undispatched(msg, refused.reason)
                return

        # Dispatch by type
        if msg_type == PING:
            await self._handle_ping(msg)
        elif msg_type in (ACK, NOT_TAKEN):
            # In line, never handed off: the cumulative ack that follows a
            # not_taken must find its message already waiting again.
            self._take_delivery_news(msg)
        elif msg_type == SESSION_ROTATE:
            if self._session:
                self._session.handle_session_rotate(msg)
        elif msg_type == SESSION_INVALID:
            if self._session:
                self._session.handle_session_invalid(msg)  # Raises SessionInvalid
        elif msg_type == CONFIG_UPDATE:
            await self._handle_config_update(msg)
        elif msg_type == CAPABILITIES_UPDATE:
            self._handle_capabilities_update(msg)
        elif msg_type == THROTTLE:
            self._handle_throttle(msg)
        elif msg_type == ERROR:
            self._handle_error(msg)
        elif msg_type in (COMMAND, CONFIG_PUSH, RESTART, DIAGNOSTIC, GET_PROJECT,
                          GET_DEVICE_COMMANDS, SOFTWARE_UPDATE, PANEL_SOFTWARE_UPDATE):
            if self._command_handler:
                await self._hand_off(msg, self._command_handler.handle)
            else:
                log.info(f"Cloud agent: received {msg_type} but no command handler")
                await self._nack_undispatched(msg, "subsystem_unavailable: command handler not running")
        elif msg_type == AI_TOOL_CALL:
            if self._ai_tool_handler:
                await self._hand_off(msg, self._ai_tool_handler.handle)
            else:
                log.info("Cloud agent: received ai_tool_call but no AI tool handler")
                await self._nack_undispatched(msg, "subsystem_unavailable: AI tool handler not running")
        elif msg_type == ALERT_RULES_UPDATE:
            await self._hand_off(msg, self._handle_alert_rules_update)
        elif msg_type == ALERT_FORGET:
            self._forget_alerts(msg)
        elif msg_type == TUNNEL_OPEN:
            if self._tunnel_handler:
                self._tunnel_handler.start_open(msg)
            else:
                log.info("Cloud agent: received tunnel_open but no tunnel handler")
                await self._nack_undispatched(msg, "subsystem_unavailable: tunnel handler not running")
        elif msg_type in _SUBSYSTEM_HANDLERS:
            await self._hand_to_subsystem(msg_type, msg)
        elif msg_type == HELP_ACKNOWLEDGED:
            # Deliberately ungated: it writes a state key the panel reads and
            # drives nothing, so refusing it would only leave a room believing
            # nobody answered.
            if self._help_requests is not None:
                await self._hand_off(msg, self._acknowledge_help)
            else:
                log.info("Cloud agent: received help_acknowledged but no help subsystem")
        else:
            log.warning(f"Cloud agent: unknown message type '{msg_type}'")

    # --- Message Handlers ---

    async def _hand_off(self, msg: dict[str, Any], handler: Callable) -> None:
        """Handle a message in a task of its own (``cloud/in_flight.py``): a
        request, or one whose event a script or plugin hears. One that comes
        while the agent stops, or past the limit, is refused: a request in
        kind, anything else with the log line alone."""
        if self._stopping:
            await self._nack_undispatched(msg, STOPPED)
        elif not self._in_flight.start(msg, handler):
            log.warning(f"Cloud agent: not running {msg.get('type')}: too many requests running")
            await self._nack_undispatched(msg, BUSY)

    async def _hand_to_subsystem(self, msg_type: str, msg: dict[str, Any]) -> None:
        """Hand a message to the subsystem that owns it (``_SUBSYSTEM_HANDLERS``);
        one that comes while that subsystem is not running is logged."""
        attr, method, name = _SUBSYSTEM_HANDLERS[msg_type]
        subsystem = getattr(self, attr)
        if subsystem:
            await getattr(subsystem, method)(msg)
        else:
            log.info(f"Cloud agent: received {msg_type} but no {name}")

    async def _nack_undispatched(self, msg: dict[str, Any], error: str) -> None:
        """Answer a request the agent refuses to dispatch with its typed
        failure result, so the cloud resolves the pending operation right away
        instead of waiting out its request timeout. Message types with no
        cloud-side future (and requests without a request_id) send nothing.
        """
        msg_type = msg.get("type", "")
        if msg_type == TUNNEL_OPEN:
            payload = extract_payload(msg)
            tunnel_id = payload.get("tunnel_id") if isinstance(payload, dict) else None
            if tunnel_id and isinstance(tunnel_id, str):
                await self.send_message(
                    TUNNEL_FAILED, build_tunnel_failed_payload(tunnel_id, error)
                )
            return
        result_type = _DROP_NACK_TYPES.get(msg_type)
        request_id = request_id_of(msg)
        if not result_type or not request_id:
            return
        # Every result-shaped payload builder accepts these keywords, so the
        # NACK is built by the request's own typed-result builder.
        build_payload = UPSTREAM_PAYLOAD_BUILDERS[result_type]
        await self.send_message(
            result_type,
            build_payload(request_id=request_id, success=False, error=error),
        )

    async def _handle_ping(self, msg: dict[str, Any]) -> None:
        """Respond to a ping with a signed pong (via _send_signed so the
        liveness reply still flows while the agent is throttled)."""
        nonce = read_as(PING, msg)["nonce"]
        await self._send_signed(PONG, build_pong_payload(nonce))

    async def _handle_config_update(self, msg: dict[str, Any]) -> None:
        """Apply a mid-session config update from the server."""
        payload = read_as(CONFIG_UPDATE, msg)
        self._apply_config(payload)
        log.info(f"Cloud agent: config updated — {list(payload.keys()) if isinstance(payload, dict) else payload}")

        # A config_update is a partial merge, so only re-apply the update policy
        # when this message actually carries one — but when it does, push it
        # through to the UpdateManager immediately. Otherwise an operator
        # reverting a room to 'manual' (or narrowing its maintenance window)
        # would be ignored until the next reconnect, with the auto loop still
        # firing updates against the just-revoked intent.
        if isinstance(payload, dict) and "update_policy" in payload:
            await self._take_update_policy(payload.get("update_policy"))

        # Same immediacy rule for the feature switchboard: when the update
        # carries a `features` block, reconcile the push subsystems now —
        # otherwise a cloud-side "disable alerts" would keep firing until the
        # next reconnect (the agent adjusts behavior immediately).
        if isinstance(payload, dict) and isinstance(payload.get("features"), dict):
            await self._sync_feature_subsystems()

    async def _sync_feature_subsystems(self, *, new_connection: bool = False) -> None:
        """Start/stop the push subsystems to match the feature switchboard.

        `features.state_forwarding` owns the state relay and `features.alerts`
        the alert monitor — the two agent-initiated push flows. Start/stop are
        idempotent, so re-syncing on a no-change update is harmless. Re-enabling
        the relay re-sends a full state snapshot (its normal start behavior),
        which is what the cloud needs after a forwarding gap.

        The alert monitor runs across connections, so its per-connection work
        (``connected``: the manifest, the sweep, the active set) runs on each
        new connection and when alerts turn on, never on a config push that
        leaves them on.
        """
        if not self._connected:
            return
        features = self._config.get("features") or {}
        connecting = await self._listen_for_alerts(features) or new_connection
        if self._state_relay:
            if features.get("state_forwarding"):
                await self._state_relay.start()
            else:
                await self._state_relay.stop()
        if self._alert_monitor:
            await self._settle_alert_monitor(features, connecting)

    async def _settle_alert_monitor(self, features: dict[str, Any], connecting: bool) -> None:
        """Stop the alert monitor when alerts are off; otherwise, when alerts
        turned on or this connection is new, do the connection's work."""
        if not features.get("alerts"):
            await self._alert_monitor.stop()
        elif connecting:
            self._alert_monitor.connected()

    async def _listen_for_alerts(self, features: dict[str, Any]) -> bool:
        """Start the alert monitor when alerts are on, and say whether that
        turned it on. Before the relay's snapshot goes out: the cloud sends
        the alert rules as the session starts, and they arrive during it."""
        monitor = self._alert_monitor
        if not monitor or not features.get("alerts"):
            return False
        was_running = monitor.running
        await monitor.start()
        return not was_running

    def _handle_capabilities_update(self, msg: dict[str, Any]) -> None:
        """Update enabled capabilities mid-session (e.g. plan change)."""
        payload = read_as(CAPABILITIES_UPDATE, msg)
        new_caps = self._normalize_capabilities(payload["enabled_capabilities"])
        if new_caps is None:
            log.warning(
                "Cloud agent: ignoring malformed capabilities_update "
                "(enabled_capabilities is not a list) — keeping current capabilities"
            )
            return
        old_caps = set(self._enabled_capabilities)
        self._enabled_capabilities = new_caps

        added = set(new_caps) - old_caps
        removed = old_caps - set(new_caps)
        if added:
            log.info(f"Cloud agent: capabilities added — {added}")
        if removed:
            log.info(f"Cloud agent: capabilities removed — {removed}")

    def _handle_throttle(self, msg: dict[str, Any]) -> None:
        """Handle a throttle directive from the server."""
        payload = read_as(THROTTLE, msg)
        limit_type = payload["limit"]
        retry_after = _wait_seconds(payload["retry_after_seconds"])
        log.warning(
            f"Cloud agent: throttled on '{limit_type}' — "
            f"backing off for {retry_after}s"
        )

        if self._state_relay and limit_type in (STATE_BATCH, "global"):
            self._state_relay.refused()

        # Create or get the throttle event for this message type
        if limit_type not in self._throttles:
            self._throttles[limit_type] = asyncio.Event()
        event = self._throttles[limit_type]
        event.clear()

        # Release on the LATEST of any existing and the new deadline, so a
        # second (shorter) throttle for the same type can't release early while
        # a longer one is in effect. Cancel the prior timer and schedule one for
        # the merged deadline. The task is tracked so shutdown/reconnect can
        # cancel it (no GC of a pending task, no stale task leaking across
        # connections).
        loop = asyncio.get_running_loop()
        deadline = max(self._throttle_deadlines.get(limit_type, 0.0), loop.time() + retry_after)
        self._throttle_deadlines[limit_type] = deadline

        old = self._throttle_tasks.pop(limit_type, None)
        if old and not old.done():
            old.cancel()
        task = in_background(
            self._unthrottle(limit_type, deadline - loop.time()), log,
            "Cloud agent: a throttle timer failed",
        )
        self._throttle_tasks[limit_type] = task

    def _take_delivery_news(self, msg: dict[str, Any]) -> None:
        """What the cloud says of what this agent sent: an ack, which reaches
        the alert monitor's outbox every time, even one the sequencer has
        already seen (cloud/alert_outbox.py), and confirms each help request
        it covers; or a not_taken."""
        if msg.get("type") == NOT_TAKEN:
            self._handle_not_taken(msg)
            return
        taken = self._sequencer.handle_ack(msg)
        if self._help_requests is not None:
            for help_id in filter(None, map(_help_request_of, taken)):
                self._help_requests.confirmed(help_id)
        if self._alert_monitor:
            self._alert_monitor.outbox.acknowledged(read_as(ACK, msg)["last_seq"])

    def _handle_not_taken(self, msg: dict[str, Any]) -> None:
        """The cloud did not take the alert message sent under a sequence.

        The alert monitor's goes back to waiting in its outbox, to go again
        after the wait. Anything else under that sequence is in the
        sequencer's buffer, which drops it, as the cumulative ack that follows
        would; a help request among them is told to the help subsystem, which
        says so on the panel, since nothing is queued for a help request.
        """
        payload = read_as(NOT_TAKEN, msg)
        seq, wait = payload["seq"], _wait_seconds(payload["retry_after_seconds"])
        if self._alert_monitor and self._alert_monitor.outbox.not_taken(seq, wait):
            log.info(f"Cloud agent: the cloud did not take alert message {seq}; it goes again in {wait:g}s")
            return
        dropped = self._sequencer.take(seq) if isinstance(seq, int) else None
        if dropped is None:
            log.debug(f"Cloud agent: not_taken for message {seq}, which is no longer held")
            return
        help_id = _help_request_of(dropped)
        log.warning(f"Cloud agent: the cloud did not take {dropped.get('type')} message {seq}")
        if help_id and self._help_requests is not None:
            self._help_requests.not_taken(help_id)

    def withdraw_help_request(self, help_id: str) -> None:
        """Send a help request the cloud never confirmed no more: the panel
        has told the person nobody has it, so it must not arrive with the
        next connection."""
        for msg in self._sequencer.get_unacked_messages():
            if _help_request_of(msg) == help_id:
                self._sequencer.withdraw(msg["seq"])

    async def _unthrottle(self, limit_type: str, delay: float) -> None:
        """Release a throttle after the specified delay, then clean up."""
        try:
            if delay > 0:
                await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        event = self._throttles.pop(limit_type, None)
        self._throttle_deadlines.pop(limit_type, None)
        self._throttle_tasks.pop(limit_type, None)
        if event:
            event.set()
            log.info(f"Cloud agent: throttle on '{limit_type}' released")
        if self._can_send():
            await self._send_held_answers()

    def _forget_alerts(self, msg: dict[str, Any]) -> None:
        """Somebody in the cloud marked alerts this system raised resolved:
        the alert monitor forgets them and judges their rules again."""
        if self._alert_monitor is None or not self._alert_monitor.running:
            log.info("Cloud agent: received alert_forget but no alert monitor running")
            return
        self._alert_monitor.forget(read_alert_forget(msg))

    def _handle_error(self, msg: dict[str, Any]) -> None:
        """Log a server error response."""
        payload = read_as(ERROR, msg)
        code = payload["code"]
        ref_type = payload["ref_type"]
        message = payload["message"]
        log.warning(f"Cloud agent: server error — {code}: {message} (ref: {ref_type})")

    async def _acknowledge_help(self, msg: dict[str, Any]) -> None:
        """Hand the cloud's acknowledgement of a help request to the help
        subsystem, which writes it and announces it to scripts."""
        await self._help_requests.handle_acknowledged(read_as(HELP_ACKNOWLEDGED, msg))

    async def _handle_alert_rules_update(self, msg: dict[str, Any]) -> None:
        """Announce the cloud's alert rules: the alert monitor takes them,
        and a script may hear them."""
        rules = read_as(ALERT_RULES_UPDATE, msg)["rules"]
        log.info(f"Cloud agent: received {len(rules)} alert rule(s)")
        await self.events.emit("cloud.alert_rules_update", {"rules": rules})

    # --- Config ---

    def _apply_config(self, config: dict[str, Any]) -> None:
        """Merge server config into local config.

        ``config`` crosses the cloud trust boundary (session_start / config_update).
        A non-dict value (protocol drift, or an attacker past the handshake) would
        otherwise raise in ``.items()`` and, on the session_start path, trap the
        agent in a permanent reconnect loop — so reject it and keep prior config.
        """
        if not isinstance(config, dict):
            log.warning("Cloud agent: ignoring non-dict config payload (%s)", type(config).__name__)
            return
        for key, value in config.items():
            if key == "features" and isinstance(value, dict):
                self._config.setdefault("features", {}).update(value)
            else:
                self._config[key] = value

    async def _sync_update_policy(self, config: dict[str, Any]) -> None:
        """Push the session_start update policy through to the UpdateManager.

        Session_start carries the full authoritative config, so this always
        applies — an absent ``update_policy`` resolves to the documented
        ``manual`` default (``apply_update_policy({})`` tears down any auto loop)
        rather than leaving a previously-started auto loop running.
        """
        policy = config.get("update_policy") if isinstance(config, dict) else None
        await self._take_update_policy(policy)

    async def _take_update_policy(self, policy: Any) -> None:
        """Keep ``policy`` as the one the cloud last sent (none is manual)
        and apply it to the update manager, when there is one yet."""
        self._update_policy = policy or {}
        mgr = getattr(self._command_handler, "update_manager", None)
        if mgr:
            await mgr.apply_update_policy(self._update_policy)

    async def hand_update_manager(self, manager: Any) -> None:
        """Take the engine's update manager, built after this agent started
        (core/runtime_services.py): the command handler runs the cloud's
        software updates through it, and the update policy the cloud last
        sent applies to it now, since a session that began before it was
        built had nothing to apply it to."""
        self._command_handler.set_update_manager(manager)
        if self._update_policy is not None:
            try:
                await manager.apply_update_policy(self._update_policy)
            except Exception:
                log.exception("Cloud agent: the update policy could not be applied")

    def hand_panel_software(self, panel_software: Any) -> None:
        """Take panel software updates, started after this agent."""
        self._command_handler.set_panel_software(panel_software)

    # --- Heartbeat ---

    async def _liveness_watchdog(self) -> None:
        """Reconnect when the cloud has been silent past the deadline.

        Detects half-open connections where the socket looks connected but
        nothing arrives (the cloud acks every ~5s under traffic and pings
        every 60s idle, so real sessions are never silent for long). Closing
        the socket makes the receive loop exit, which drives the normal
        reconnect path. A separate task rather than a heartbeat-loop check on
        purpose: on a dead connection the heartbeat send itself can block at
        the TCP layer, which would stall any check living in that loop.
        """
        try:
            while self._running and self._connected:
                await asyncio.sleep(_WATCHDOG_CHECK_INTERVAL)
                if not self._connected:
                    return
                silence = _time.monotonic() - self._last_downstream_at
                if silence < DOWNSTREAM_SILENCE_TIMEOUT:
                    continue
                log.warning(
                    f"Cloud agent: no downstream traffic for {silence:.0f}s "
                    f"(deadline {DOWNSTREAM_SILENCE_TIMEOUT}s) — closing dead "
                    f"connection to force a reconnect"
                )
                ws = self._ws
                if ws:
                    try:
                        await asyncio.wait_for(ws.close(), timeout=10)
                    except Exception:
                        pass
                return
        except asyncio.CancelledError:
            return

    async def _heartbeat_loop(self) -> None:
        """Send periodic heartbeats at the server-configured interval."""
        try:
            while self._running and self._connected:
                interval = self._config.get("heartbeat_interval", 30)
                await asyncio.sleep(interval)

                if not self._connected or not self._session:
                    break

                if self._heartbeat_collector:
                    metrics = await self._heartbeat_collector.collect()
                    # Store metrics in StateStore for AlertMonitor evaluation
                    for state_key in BUILTIN_ALERT_KEYS:
                        metric_key = state_key.removeprefix("system.")
                        if metric_key in metrics:
                            self.state.set(
                                state_key, metrics[metric_key],
                                source="heartbeat",
                            )
                    await self.send_message(HEARTBEAT, metrics)
                    self._last_heartbeat_at = _time.time()
                else:
                    # Minimal heartbeat without collector — get device count from state
                    device_count = self.state.get("system.device_count", 0) if self.state else 0
                    await self.send_message(HEARTBEAT, build_heartbeat_payload(
                        uptime_seconds=0,
                        cpu_percent=0,
                        memory_percent=0,
                        disk_percent=0,
                        device_count=device_count,
                        devices_connected=0,
                        devices_error=0,
                        active_ws_clients=0,
                    ))
                    self._last_heartbeat_at = _time.time()
        except asyncio.CancelledError:
            return

    # --- Replay ---

    async def _replay_buffered(self, replay_from_seq: int) -> None:
        """Replay buffered messages after reconnection, under the numbers
        ``reset_for_new_session`` gave them in the new session (a message
        dropped unacknowledged left its number out, so the cloud sees the
        gap), signed again for it. They stay buffered until the cloud acks
        them, so a second reconnect before that ack replays them again.
        Nothing takes a number before the last of them is sent: send_message
        and send_owned wait for the connected flag, set after the replay, and
        the receive loop (pong, gap_report) starts after it too."""
        messages = self._sequencer.get_replay_messages(replay_from_seq)
        if not messages:
            log.info("Cloud agent: no messages to replay")
            return

        log.info(f"Cloud agent: replaying {len(messages)} buffered message(s)")
        for msg in messages:
            msg.pop("sig", None)
            msg.pop("session", None)
            if self._session:
                self._session.sign_outgoing(msg)
            await self._send_raw(msg)

    # --- Subsystem Wiring ---

    def set_heartbeat_collector(self, collector: Any) -> None:
        """Wire the heartbeat collector subsystem."""
        self._heartbeat_collector = collector

    def set_state_relay(self, relay: Any) -> None:
        """Wire the state relay subsystem."""
        self._state_relay = relay

    def set_command_handler(self, handler: Any) -> None:
        """Wire the command handler subsystem."""
        self._command_handler = handler

    def set_ai_tool_handler(self, handler: Any) -> None:
        """Wire the AI tool handler subsystem."""
        self._ai_tool_handler = handler

    def set_alert_monitor(self, monitor: Any) -> None:
        """Wire the alert monitor subsystem."""
        self._alert_monitor = monitor

    def set_tunnel_handler(self, handler: Any) -> None:
        """Wire the tunnel handler subsystem."""
        self._tunnel_handler = handler

    def set_cert_manager(self, manager: Any) -> None:
        """Wire the trusted-certificate manager subsystem."""
        self._cert_manager = manager

    def set_help_requests(self, help_requests: Any) -> None:
        """Wire the help-request subsystem, so an acknowledgement reaches the room."""
        self._help_requests = help_requests

    def set_service_record(self, tell: Listener) -> None:
        """Who hears how the connection is: running, retrying (with why), or
        given up (with its stop's words)."""
        self._tell = tell
        self._reconnect = Supervisor(RECONNECT, fault_class=_cloud_fault, tell=tell)

    def set_unpaired_hook(self, hook: Callable[[CloudAgent], None]) -> None:
        """Called with this agent when its pairing is let go (unpair)."""
        self._unpaired_hook = hook

    @property
    def cert_manager(self) -> Any:
        """The trusted-certificate manager (None when not wired)."""
        return self._cert_manager

    # --- Status ---

    @property
    def connected(self) -> bool:
        """True while a session is established and steady state is running."""
        return self._connected

    def has_capability(self, capability: str) -> bool:
        """True if the current session negotiated the given capability."""
        return capability in self._enabled_capabilities

    def get_status(self) -> dict[str, Any]:
        """Return cloud agent status info."""
        uptime = 0
        if self._connected and self._connected_at > 0:
            uptime = int(_time.time() - self._connected_at)
        last_hb = ""
        if self._last_heartbeat_at > 0:
            last_hb = datetime.fromtimestamp(
                self._last_heartbeat_at, tz=timezone.utc
            ).isoformat()
        return {
            "connected": self._connected,
            "stop_reason": self._stop_reason,
            "stop_detail": self._stop_detail,
            "endpoint": self._endpoint,
            "system_id": self._system_id,
            "session_id": self._session.session_id if self._session else None,
            "enabled_capabilities": self._enabled_capabilities,
            "buffer_count": self._sequencer.buffer_count,
            "reconnect_count": self._reconnect_count,
            "last_heartbeat": last_hb,
            "uptime": uptime,
            "config": {
                "heartbeat_interval": self._config.get("heartbeat_interval"),
                "state_batch_interval": self._config.get("state_batch_interval"),
            },
        }

