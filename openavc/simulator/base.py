"""
BaseSimulator — abstract base for all device simulators.

Provides state management, error injection, state machine support,
and change notification. Subclasses (TCPSimulator, HTTPSimulator)
add transport-specific server lifecycle.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import time
from abc import ABC, abstractmethod
from typing import Any, Callable

from openavc.drivers.spec import without_null_settings
from openavc.drivers.transport_choice import declared_transport
from openavc.drivers.usable_number import number_value
from openavc.simulator.capacity import DeviceCapacity, capacity_problems
from openavc.simulator.declared_ranges import declared_variable, held
from openavc.simulator.self_signed_tls import wants_tls
from openavc.simulator.single_client import SingleClient, single_client_problems

logger = logging.getLogger(__name__)


#: The error mode every simulator offers whether or not its driver declares
#: one: the device stops responding. A driver that declares its own mode with
#: this name, or any mode with the ``no_response`` behaviour, keeps its own
#: instead, so a device never lists the same failure twice.
BUILTIN_ERROR_MODES: dict[str, dict] = {
    "communication_timeout": {
        "behavior": "no_response",
        "description": "Device stops responding",
    },
}


class BaseSimulator(ABC):
    """Abstract base for device simulators."""

    # Subclasses must set this
    SIMULATOR_INFO: dict = {}

    #: Which capacity model this simulator runs (capacity.py): "stream" for a
    #: TCP server, "datagram" for a UDP one, None where there is none (HTTP,
    #: MQTT, WebSocket).
    CAPACITY_KIND: str | None = None

    def __init__(self, device_id: str, config: dict | None = None):
        self.device_id = device_id
        self.config = config or {}

        self._state: dict[str, Any] = {}
        self._error_modes: dict[str, dict] = {}
        self._active_errors: set[str] = set()
        self._delays: dict[str, float] = {}
        self._state_machines: dict[str, StateMachine] = {}
        self._change_listeners: list[Callable] = []
        self._protocol_log: list[dict] = []
        self._port: int = 0
        self._running = False
        self._network_layer = None  # Set by SimulatorManager
        # How much the device can take in (capacity.py); off until switched on.
        self._capacity = DeviceCapacity(device_id, notify=self._notify_change)
        # Whether the device serves one connection at a time (single_client.py);
        # a declared mode is in force from the start.
        self._single_client = SingleClient(device_id, notify=self._notify_single_client)
        # v0.5.0 child entities from the project, keyed
        # {child_type: {padded_local_id: {label, config}}}. Set by the manager
        # via set_child_entities after construction; Python simulators read
        # self.child_entities to model per-child state and responses.
        self._child_entities: dict[str, dict[str, dict]] = {}

        # A key written as a null reads as absent, here and wherever the
        # device's info is read after this.
        self.SIMULATOR_INFO = without_null_settings(self.SIMULATOR_INFO)
        self._read_device_settings(self.SIMULATOR_INFO)

    def _read_device_settings(self, settings: dict) -> None:
        """The device's settings, the one reader for both kinds of simulator:
        a Python simulator's ``SIMULATOR_INFO`` (read here at construction) and
        a YAML driver's ``simulator:`` section (read over what the definition
        gave, once its handlers are built). A new setting is read here.

        Its state, error modes and delays are taken key by key over what the
        device already holds; its capacity and connection mode are declared
        when given; each state machine is built and its state seeded with its
        initial value, last, so it wins over a seeded key of the same name. A
        malformed machine is skipped (``_skip_malformed_machine``) rather than
        aborting the device's construction. A setting written as a null reads
        as absent (``spec.without_null_settings``).
        """
        settings = without_null_settings(settings)
        self._state.update(settings.get("initial_state", {}))
        self._error_modes.update(settings.get("error_modes", {}))
        self._delays.update(settings.get("delays", {}))
        if settings.get("capacity") is not None:
            self._capacity.declare(settings["capacity"])
        if settings.get("single_client") is not None:
            self._single_client.declare(settings["single_client"])
        for name, sm_def in settings.get("state_machines", {}).items():
            machine = StateMachine.from_definition(
                name, sm_def, lambda key, val: self.set_state(key, val)
            )
            if machine is None:
                self._skip_malformed_machine(name)
                continue
            self._state_machines[name] = machine
            self._state[name] = sm_def["initial"]

    def _skip_malformed_machine(self, name: str) -> None:
        """Say why a declared state machine was left out (it needs states,
        initial and transitions)."""
        logger.warning(
            "Skipping malformed state_machine '%s' on %s "
            "(needs states, initial, transitions)", name, self.device_id,
        )

    # ── Properties ──

    @property
    def child_entities(self) -> dict[str, dict[str, dict]]:
        """Project child entities, ``{child_type: {padded_id: {label, config}}}``.

        Empty unless the device declares child entities. Python simulators use
        this to model per-child state and answer child-addressed queries; the
        YAML auto-generator currently surfaces the children for display but
        does not auto-model their wire protocol (use a Python ``_sim.py``).
        """
        return self._child_entities

    def set_child_entities(self, child_entities: dict[str, dict[str, dict]]) -> None:
        """Set the project child entities (called by the manager at start)."""
        self._child_entities = child_entities or {}

    @property
    def driver_id(self) -> str:
        return self.SIMULATOR_INFO.get("driver_id", "unknown")

    @property
    def name(self) -> str:
        return self.SIMULATOR_INFO.get("name", self.driver_id)

    @property
    def category(self) -> str:
        return self.SIMULATOR_INFO.get("category", "generic")

    @property
    def transport(self) -> str:
        return declared_transport(self.SIMULATOR_INFO)

    @property
    def default_port(self) -> int:
        return self.SIMULATOR_INFO.get("default_port", 0)

    @property
    def port(self) -> int:
        return self._port

    @property
    def running(self) -> bool:
        return self._running

    # ── State Management ──

    @property
    def state(self) -> dict[str, Any]:
        """Current simulator state (read-only copy)."""
        return dict(self._state)

    #: The driver's declared state variables and child entity types, which
    #: set_state holds a number to (declare_driver_state). Empty until
    #: declared; read at class level by a write made during construction.
    _declared_variables: dict = {}
    _declared_child_types: dict = {}

    def declare_driver_state(self, state_variables: Any, child_entity_types: Any = None) -> None:
        """The driver's ``state_variables`` and ``child_entity_types``, as its
        ``DRIVER_INFO`` or definition writes them: a generated simulator
        declares its definition's, and the simulator manager a hand-written
        one's, from what the server's driver declares. One that is not a
        mapping declares nothing."""
        self._declared_variables = state_variables if isinstance(state_variables, dict) else {}
        self._declared_child_types = (
            child_entity_types if isinstance(child_entity_types, dict) else {}
        )

    def _var_def_for_key(self, state_key: str) -> dict:
        """The declared variable a key holds (``declared_ranges.declared_variable``)."""
        return declared_variable(self._declared_variables, self._declared_child_types, state_key)

    def _within_bounds(self, key: str, value: Any) -> Any:
        """A number held to its variable's declared range, every other value
        as it came (``declared_ranges.held``)."""
        return held(value, self._var_def_for_key(key))

    def set_state(self, key: str, value: Any) -> None:
        """Update a state value, a number held to its declared range
        (``_within_bounds``). Notifies listeners (UI, protocol log) when the
        held value changed."""
        value = self._within_bounds(key, value)
        old = self._state.get(key)
        if old == value:
            return
        self._state[key] = value
        self._notify_change("state", {
            "device_id": self.device_id,
            "key": key,
            "value": value,
            "old_value": old,
        })

    def get_state(self, key: str, default: Any = None) -> Any:
        """Get a state value."""
        return self._state.get(key, default)

    # ── State Machines ──

    def transition(self, machine_name: str, trigger: str) -> bool:
        """Trigger a state machine transition. Returns True if transition occurred."""
        sm = self._state_machines.get(machine_name)
        if not sm:
            logger.warning("No state machine '%s' on %s", machine_name, self.device_id)
            return False
        return sm.trigger(trigger)

    def _cancel_state_machine_timers(self) -> None:
        """Cancel pending auto-transition timers so a stopped simulator doesn't
        fire a transition into a dead instance. Idempotent; safe to call from
        every stop() path."""
        for sm in self._state_machines.values():
            sm.cancel_timers()

    # ── Error Injection ──

    @property
    def active_errors(self) -> set[str]:
        """Currently active error mode names."""
        return set(self._active_errors)

    @property
    def available_errors(self) -> dict[str, dict]:
        """Every error mode this device offers: the declared ones, then the
        built-in ones the declared set does not already cover."""
        return self._offered_error_modes()

    def _offered_error_modes(self) -> dict[str, dict]:
        # Worked out on every read rather than at construction: the YAML
        # auto-generator merges a driver's declared modes in after __init__.
        modes = dict(self._error_modes)
        if any(
            isinstance(m, dict) and m.get("behavior") == "no_response"
            for m in modes.values()
        ):
            return modes
        for name, mode in BUILTIN_ERROR_MODES.items():
            modes.setdefault(name, {**mode, "builtin": True})
        return modes

    def inject_error(self, mode: str) -> None:
        """Activate an error mode."""
        modes = self._offered_error_modes()
        if mode not in modes:
            logger.warning("Unknown error mode '%s' on %s", mode, self.device_id)
            return
        self._active_errors.add(mode)
        # Apply state changes defined by the error mode
        state_changes = modes[mode].get("set_state", {})
        for key, value in state_changes.items():
            self.set_state(key, value)
        self._notify_change("error", {
            "device_id": self.device_id,
            "mode": mode,
            "active": True,
        })
        logger.info("Injected error '%s' on %s", mode, self.device_id)

    def clear_error(self, mode: str) -> None:
        """Deactivate an error mode."""
        self._active_errors.discard(mode)
        self._notify_change("error", {
            "device_id": self.device_id,
            "mode": mode,
            "active": False,
        })
        logger.info("Cleared error '%s' on %s", mode, self.device_id)

    def clear_all_errors(self) -> None:
        """Clear all active error modes."""
        for mode in list(self._active_errors):
            self.clear_error(mode)

    def has_error_behavior(self, behavior: str) -> bool:
        """Check if any active error has the given behavior (e.g., 'no_response')."""
        modes = self._offered_error_modes()
        for mode in self._active_errors:
            if modes.get(mode, {}).get("behavior") == behavior:
                return True
        return False

    @property
    def _silenced(self) -> bool:
        """True while a ``no_response`` mode is active. The device then sends
        nothing at all, unsolicited messages included: a controller that
        counts any byte as proof of life would otherwise read it as alive."""
        return self.has_error_behavior("no_response")

    # ── Capacity ──

    @property
    def capacity_kind(self) -> str | None:
        """The capacity model this device runs, or None when it has none."""
        return self.CAPACITY_KIND

    def set_capacity(self, **changes) -> dict:
        """Switch the capacity model and/or change its numbers.

        ``changes`` takes ``enabled``, ``rx_buffer``, ``process_ms`` and
        ``on_overflow``; the ones left out keep their value. Raises
        ValueError, saying why, for a device with no capacity model or a
        number out of range. Returns the device's capacity as the API shows it.
        """
        if self.capacity_kind is None:
            raise ValueError(
                f"{self.name} has no capacity setting: each request to it is its own exchange"
            )
        changes = {k: v for k, v in changes.items() if v is not None}
        merged = {**self._capacity.settings.to_dict(), **{
            k: v for k, v in changes.items() if k != "enabled"
        }}
        problems = capacity_problems(merged)
        if problems:
            raise ValueError("; ".join(problems))
        self._capacity.update(**changes)
        return self._capacity.to_info()

    # ── One connection at a time ──

    @property
    def single_client_supported(self) -> bool:
        """True for a device with connections to choose between: a TCP one.
        A serial device simulated over TCP still has one cable."""
        return self.capacity_kind == "stream" and self.transport != "serial"

    @property
    def single_client_mode(self) -> str | None:
        """newest, oldest or reject while the device serves one connection
        at a time; None while it answers every connection."""
        return self._single_client.mode if self.single_client_supported else None

    def set_single_client(self, mode: str | None) -> dict:
        """Change what the device does with a second connection (None:
        answer every connection). The connections already open are judged at
        once. Raises ValueError, saying why, for a device that has no
        connections to choose between or a mode that does not exist. Returns
        the setting as the API shows it.
        """
        if not self.single_client_supported:
            raise ValueError(
                f"{self.name} has no connection setting: only a TCP device has "
                f"connections to choose between"
            )
        if mode is not None:
            problems = single_client_problems(mode)
            if problems:
                raise ValueError("; ".join(problems))
        self._single_client.set_mode(mode)
        self._judge_open_connections()
        return self.single_client_info()

    def single_client_info(self) -> dict | None:
        """The setting and the connections open now, or None for a device
        that has no connections to choose between."""
        if not self.single_client_supported:
            return None
        sc = self._single_client
        open_count, ignored = self._connection_counts()
        return {
            "mode": sc.mode,
            "declared": sc.declared,
            "source": sc.source,
            "open": open_count,
            "ignored": ignored,
            "refused": sc.refused,
        }

    def _judge_open_connections(self) -> None:
        """Apply the mode to the connections already open (TCP servers)."""

    def _connection_counts(self) -> tuple[int, int]:
        """Connections open now, and how many of them are not answered."""
        return 0, 0

    def _notify_single_client(self) -> None:
        info = self.single_client_info()
        if info is not None:
            self._notify_change("single_client", {"device_id": self.device_id, **info})

    # ── Protocol Log ──

    def log_protocol(self, direction: str, data: bytes | str, client_id: str = "") -> None:
        """Log a protocol message. direction: 'in' (from driver) or 'out' (to driver)."""
        entry = {
            "timestamp": time.time(),
            "device_id": self.device_id,
            "direction": direction,
            "data": data if isinstance(data, str) else data.hex(),
            "data_text": data if isinstance(data, str) else _safe_ascii(data),
            "client_id": client_id,
        }
        self._protocol_log.append(entry)
        # Keep log bounded
        if len(self._protocol_log) > 5000:
            self._protocol_log = self._protocol_log[-2500:]
        self._notify_change("protocol", entry)

    def get_protocol_log(self, limit: int = 100) -> list[dict]:
        """Get recent protocol log entries."""
        return self._protocol_log[-limit:]

    def clear_protocol_log(self) -> None:
        self._protocol_log.clear()

    # ── Packets to the platform's UDP listener ──

    def send_to_listener(self, data: bytes, port: int) -> bool:
        """Send one packet to the platform's UDP listener port.

        For a device whose driver declares ``push: {type: udp_listener}``: on
        site it is set to send each change to the controller's address and a
        port. In simulation the platform runs on this computer, so the packet
        goes to 127.0.0.1 on ``port`` (the driver's listener port setting).

        It leaves from this device's own port number, because that is how the
        platform tells simulated devices apart (all of them send from
        127.0.0.1). A datagram simulator sends from its own socket, and a
        generated stream device from the one it holds on its number
        (push_channels.start_listener_sender); any other opens a UDP socket on
        the same number for the one send (UDP and TCP numbers are separate).
        Nothing is sent while the device is not responding, or before it has
        started. Returns whether it was sent.
        """
        if self._silenced or not self.port:
            return False
        try:
            target_port = int(port)
        except (TypeError, ValueError):
            target_port = 0
        if not (0 < target_port < 65536):
            logger.warning(
                "%s: UDP listener port %r is not a port; nothing sent",
                self.name, port,
            )
            return False
        target = ("127.0.0.1", target_port)
        try:
            self._send_from_own_number(data, target)
        except OSError as e:
            logger.warning(
                "%s: could not send to the UDP listener on port %d from "
                "port %d: %s", self.name, target_port, self.port, e,
            )
            return False
        self.log_protocol("out", data)
        return True

    def _send_from_own_number(self, data: bytes, target: tuple[str, int]) -> None:
        """One datagram from this device's own port number: the datagram
        server's socket, else the one held for listener packets, else a UDP
        socket opened on the number for this send."""
        sender = getattr(self, "_udp_transport", None)
        if sender is None:
            sender = getattr(self, "_listener_sock", None)
        if sender is not None:
            sender.sendto(data, target)
            return
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("127.0.0.1", self.port))
            sock.sendto(data, target)

    # ── Change Listeners ──

    def add_change_listener(self, listener: Callable) -> None:
        """Register a callback for state/error/protocol changes."""
        self._change_listeners.append(listener)

    def remove_change_listener(self, listener: Callable) -> None:
        self._change_listeners = [fn for fn in self._change_listeners if fn is not listener]

    def _notify_change(self, change_type: str, data: dict) -> None:
        for listener in self._change_listeners:
            try:
                listener(change_type, data)
            except Exception:
                logger.exception("Change listener error")

    # ── Lifecycle ──

    @abstractmethod
    async def start(self, port: int) -> None:
        """Start the simulator server on the given port."""

    @abstractmethod
    async def stop(self) -> None:
        """Stop the simulator server."""

    def to_info_dict(self) -> dict:
        """Serialize simulator info for the API."""
        info = {
            "device_id": self.device_id,
            "device_name": getattr(self, "_device_name", self.device_id),
            "real_host": getattr(self, "_real_host", ""),
            "real_port": getattr(self, "_real_port", 0),
            "driver_id": self.driver_id,
            "name": self.name,
            "category": self.category,
            "transport": self.transport,
            "port": self._port,
            "running": self._running,
            "state": self.state,
            "active_errors": list(self._active_errors),
            "available_errors": {
                k: {
                    "description": v.get("description", ""),
                    **({"builtin": True} if v.get("builtin") else {}),
                }
                for k, v in self._offered_error_modes().items()
            },
        }
        # Whether this simulator terminates TLS. The platform reads it when it
        # redirects a device at its simulator: an HTTPS-only device keeps its
        # https:// connection when the simulator can answer it, and is flipped
        # to plain HTTP only when it can't.
        info["tls"] = wants_tls(self.SIMULATOR_INFO, self.config)
        controls = self.SIMULATOR_INFO.get("controls")
        if controls:
            info["controls"] = controls
        # A YAML simulator works this out from its simulator: section; a
        # Python one pushes in its own code and declares it.
        info["push_state"] = bool(
            getattr(self, "_push_state", False) or self.SIMULATOR_INFO.get("push_state")
        )
        kind = self.capacity_kind
        info["capacity"] = (
            {**self._capacity.to_info(), "kind": kind} if kind is not None else None
        )
        info["single_client"] = self.single_client_info()
        if self._child_entities:
            info["child_entities"] = self._child_entities
        return info


class StateMachine:
    """Simple state machine with timed auto-transitions."""

    def __init__(
        self,
        name: str,
        states: list[str],
        initial: str,
        transitions: list[dict],
        on_change: Callable[[str, Any], None],
    ):
        self.name = name
        self.states = states
        self.current = initial
        self.transitions = transitions
        self._on_change = on_change
        self._timer_tasks: list[asyncio.Task] = []

    @classmethod
    def from_definition(
        cls, name: str, sm_def: Any, on_change: Callable[[str, Any], None],
    ) -> StateMachine | None:
        """The machine a ``state_machines:`` entry declares, or None when it
        is malformed: not a mapping, or missing ``states``, ``initial`` or
        ``transitions``. The caller says so in its own log, and seeds the
        machine's state."""
        if not (isinstance(sm_def, dict)
                and {"states", "initial", "transitions"} <= sm_def.keys()):
            return None
        return cls(
            name=name,
            states=sm_def["states"],
            initial=sm_def["initial"],
            transitions=sm_def["transitions"],
            on_change=on_change,
        )

    def _match(self, trigger_name: str) -> dict | None:
        """Resolve which transition entry wins for this trigger.

        A transition naming the trigger exactly beats a ``"*"`` wildcard no
        matter where each appears in the list, so a catch-all (e.g.
        ``{from: cooling, trigger: "*", reject: true}``) can't shadow a
        specific transition for the same state and the list order in the
        driver file doesn't change behavior. Within the same specificity the
        first listed entry wins.
        """
        wildcard = None
        for t in self.transitions:
            if t.get("from") != self.current:
                continue
            t_trigger = t.get("trigger")
            if t_trigger == trigger_name:
                return t
            if t_trigger == "*" and wildcard is None:
                wildcard = t
        return wildcard

    def trigger(self, trigger_name: str) -> bool:
        """Process a trigger. Returns True if a transition occurred."""
        t = self._match(trigger_name)
        if t is None or t.get("reject"):
            return False
        self._enter_state(t["to"])
        return True

    def is_rejected(self, trigger_name: str) -> bool:
        """True if the current state rejects this trigger.

        Lets command dispatch suppress the response for commands a device
        ignores in its current state (e.g. anything during projector cooldown,
        declared as ``{from: cooling, trigger: "*", reject: true}``). Resolved
        with the same specificity rules as :meth:`trigger`, so a specific
        allowed transition is not reported rejected by a ``"*"`` reject.
        """
        t = self._match(trigger_name)
        return bool(t and t.get("reject"))

    def _enter_state(self, new_state: str) -> None:
        """Transition to a new state and schedule auto-transitions."""
        self.current = new_state
        self._on_change(self.name, new_state)

        # Cancel pending auto-transitions from the previous state
        self.cancel_timers()

        # Arm every auto-transition (after_seconds) declared for this state —
        # e.g. a fast path plus a fallback timeout. The first to fire enters
        # its target state, which cancels the rest.
        for t in self.transitions:
            if t.get("from") == new_state and "after_seconds" in t:
                self._arm(t["after_seconds"], t["to"])

    def _arm(self, after_seconds: Any, target: str) -> None:
        """Start one auto-transition's timer. A delay that is not a usable
        number is left out: nothing can wait an infinity or ``true`` seconds."""
        delay = number_value(after_seconds)
        if delay is None:
            logger.warning(
                "state_machine '%s' stays in '%s': its after_seconds is not a number (%.60r)",
                self.name, self.current, after_seconds,
            )
            return
        self._timer_tasks.append(asyncio.ensure_future(self._auto_transition(delay, target)))

    async def _auto_transition(self, delay: float, target: str) -> None:
        """Wait and then auto-transition."""
        await asyncio.sleep(delay)
        self._enter_state(target)

    def cancel_timers(self) -> None:
        """Cancel pending auto-transition timers (also called on simulator stop)."""
        for task in self._timer_tasks:
            if not task.done():
                task.cancel()
        self._timer_tasks = []


def _safe_ascii(data: bytes) -> str:
    """Convert bytes to printable ASCII representation."""
    chars = []
    for b in data:
        if 32 <= b < 127:
            chars.append(chr(b))
        elif b == 10:
            chars.append("\\n")
        elif b == 13:
            chars.append("\\r")
        else:
            chars.append(f"\\x{b:02x}")
    return "".join(chars)

