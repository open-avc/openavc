"""The driver sandbox: the chosen driver against the audited device, as production runs it.

**Same code as a project device.** A private ``DeviceManager(StateStore(),
EventBus())`` runs the installed driver class from the same registry, with a
config from the same resolver (``core.device_config.resolve_device_config``)
given an audit-scoped project view, registered with ``add_device`` and dialed
with ``bring_up`` exactly as the engine's reconcile does. So connect, sign-in,
the start-up steps, polling, reconnect with its backoff and the typed offline
reasons are production's own, and so is every gate ``send_command`` applies.
The resolver takes any object with ``connections`` and ``devices``, so no
second resolver was needed: ``AuditProjectView`` is an empty connection table
and no devices (a bridge joins it for a bridged device).

**It reaches nothing else.** The state store and event bus are the sandbox's
own, so no WebSocket client, cloud relay, alert monitor, trigger, script or
plugin hears the device. It is not in the project, so a project save cannot
remove it, and simulation redirects the engine's devices only.

**The globals it does share**, and how each is handled:

- The secret registry and the traffic recorder are keyed by device id
  (``audit-<session>``); removing the device forgets both, after the audit's
  observer has taken what it needs (``AuditObserver.snapshot_secrets``).
- The HTTP push registry is keyed by device id as well, and the push route
  reaches whatever subscribed, not only the engine's devices.
- Shared push listener ports separate subscribers by source address, and the
  audit pauses every project device that uses the audited address before the
  driver starts. A project device at that address that is not paused (added
  or resumed since) is refused in words, before the network check and before
  the driver connects (:func:`refuse_while_shared`).
- Its log lines carry the ``[audit-...]`` prefix; its web-UI probe runs, as
  in production.

**Its state store notes every write it took** (:class:`AuditStateStore`): a
state store tells its listeners only about changes, and a device that reports
the same value again after a reconnect has still reported it. A value the
store refuses (one that is not flat) was never written, so it is not noted.
The store is the sandbox's own, so production's is untouched.

**Nothing is written on connect**: the device carries no pending settings.

**Network devices only**: a connection over a serial port is refused.

**Strict state is left off**, although the plan asked for it. Strict mode
raises on a write to undeclared state before the write happens, so the value
is lost and the reply handler (or a poll) fails, and the audit would report a
fault it caused. The contract observer records every such write instead
(``undeclared_state``), which is the finding strict mode was meant to give.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from openavc.audit.driver_reading import installed
from openavc.audit.observe import AuditObserver, ContractEvent
from openavc.audit.session import AuditError
from openavc.core.device_config import devices_at_host, resolve_device_config
from openavc.core.device_errors import DriverBuildError
from openavc.core.device_manager import DeviceManager
from openavc.core.device_traffic import TrafficEntry
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.registry import get_device_transport
from openavc.utils.logger import get_logger

log = get_logger(__name__)

AUDIT_DEVICE_PREFIX = "audit-"

SERIAL_REFUSED = (
    "The audit tests devices on the network, and this connection is a serial port. "
    "Choose a driver that connects over the network."
)
NOT_INSTALLED = "The driver {driver} is not installed. Install it, then try again."
SHARED_REFUSED = (
    "{name} in this project uses this device and is not paused. Cancel this audit and "
    "start a new one, which pauses it."
)


class AuditStateStore(StateStore):
    """The sandbox's state store: production's, noting when each key was
    last written, a write of the value it already had included, and handing
    every ``last_error`` write to the windows that follow them (a poll that
    is refused again writes the same text, which changes nothing a
    subscriber would hear). Only a write the store took is noted: one it
    refuses (a value that is not flat) wrote nothing."""

    def __init__(self) -> None:
        super().__init__()
        self.written: dict[str, float] = {}
        # Every write numbered in order, and each key's latest number: what
        # came after a moment, exactly, where a clock that ticks every 15.6 ms
        # gives two writes one timestamp.
        self.seq = 0
        self.written_seq: dict[str, int] = {}
        # Each open window's hearing of a ``last_error`` write: (time, key,
        # value, position). ``position`` is how many traffic entries the
        # audit's observer had heard at the write, which places it against
        # the requests sent around it exactly, where a clock that ticks every
        # 15.6 ms cannot.
        self._error_followers: list[Callable[[float, str, Any, int], None]] = []
        self.position: Callable[[], int] = lambda: 0

    def follow_error_writes(self, hear: Callable[[float, str, Any, int], None]) -> None:
        self._error_followers.append(hear)

    def unfollow_error_writes(self, hear: Callable[[float, str, Any, int], None]) -> None:
        if hear in self._error_followers:
            self._error_followers.remove(hear)

    def _note(self, key: str, value: Any, now: float) -> None:
        self.written[key] = now
        self.seq += 1
        self.written_seq[key] = self.seq
        if key.endswith(".last_error"):
            position = self.position()
            for hear in tuple(self._error_followers):
                hear(now, key, value, position)

    def set(self, key: str, value: Any, source: str = "system") -> bool:
        now = time.time()
        took = super().set(key, value, source)
        if took:
            self._note(key, value, now)
        return took

    def set_batch(self, updates: dict[str, Any], source: str = "system") -> tuple[str, ...]:
        now = time.time()
        refused = super().set_batch(updates, source)
        for key, value in updates.items():
            if key not in refused:
                self._note(key, value, now)
        return refused


def audit_device_id(session_id: str) -> str:
    """The temporary device's id: never a project device's (their ids are the
    person's), and the prefix every log line of it carries."""
    return f"{AUDIT_DEVICE_PREFIX}{session_id}"


@dataclass
class AuditProjectView:
    """What ``resolve_device_config`` reads from a project: the connection
    table and the devices a binding can name. Empty for a direct device."""

    connections: dict[str, dict[str, Any]] = field(default_factory=dict)
    devices: list[Any] = field(default_factory=list)


async def target_names(project: Any, address: str, ip: str) -> list[str]:
    """Every way the project names the audited device: what was typed, the
    address it resolved to, and each project device's host name that
    resolves to that address (a device set up as ``amp.local`` is the device
    at the audited IP). Matched by :func:`devices_at_host`.

    Read as the project sets each device, never where a running simulation
    points it: the audit pauses every device set to this equipment, a
    simulated one too, since stopping the simulation sends it back here."""
    import asyncio
    import ipaddress

    from openavc.audit.footprint import resolve_address
    from openavc.core.device_config import device_connections

    names = [address] + ([ip] if ip and ip != address else [])
    if project is None or not ip:
        return names
    known = {n.strip().rstrip(".").lower() for n in names}
    hosts = []
    for conn in device_connections(project):
        host = (conn.host or "").strip()
        if conn.transport == "serial" or not host or host.rstrip(".").lower() in known:
            continue
        try:
            ipaddress.ip_address(host)
            continue  # an address that is not this one
        except ValueError:
            pass
        if host not in hosts:
            hosts.append(host)
    resolved = await asyncio.gather(*(resolve_address(h) for h in hosts))
    return names + [host for host, found in zip(hosts, resolved) if found == ip]


def unpaused_devices_at(project: Any, devices: Any, names: list[str]) -> list[str]:
    """Names of project devices that connect to ``names``, that a driver
    runs, and that are not paused.

    The audit pauses these when it starts; one found running later (added to
    the project, or resumed by hand) would share the device with the audit.
    ``devices`` is the device manager, whose record says whether a driver
    runs each one (``runs``): one disabled, waiting for its driver, or whose
    driver or settings failed holds no connection and cannot be paused.
    """
    if project is None or devices is None:
        return []
    return [
        conn.name for conn in devices_at_host(project, names)
        if devices.runs(conn.device_id) and not devices.is_paused(conn.device_id)
    ]


async def refuse_while_shared(project: Any, devices: Any, address: str, ip: str) -> None:
    """Refuse to reach the audited device while a project device uses it.

    Asked before the network check and before the driver connects: both
    reach the device, and a device that answers one connection at a time
    would drop the project's control or answer the audit as busy. Whether a
    device is paused is the device manager's ``is_paused``; the presence
    word does not say, since a paused device that is asleep or restarting
    keeps that word. Raises ``AuditError`` with the sentence the person
    reads.
    """
    names = await target_names(project, address, ip)
    running = unpaused_devices_at(project, devices, names)
    if running:
        raise AuditError(SHARED_REFUSED.format(name=running[0]))


class DriverSandbox:
    """One driver running against the audited device, and nothing else."""

    def __init__(
        self,
        device_id: str,
        driver_id: str,
        config: dict[str, Any],
        *,
        name: str = "Audited device",
        project_view: AuditProjectView | None = None,
        on_entry: Callable[[TrafficEntry], None] | None = None,
        on_event: Callable[[ContractEvent], None] | None = None,
    ) -> None:
        self.device_id = device_id
        self.driver_id = driver_id
        self.name = name
        self.config = dict(config)
        self.project_view = project_view or AuditProjectView()
        self.state = AuditStateStore()
        self.events = EventBus()
        self.state.set_event_bus(self.events)
        self.manager = DeviceManager(self.state, self.events)
        self.observer = AuditObserver(device_id, on_entry=on_entry, on_event=on_event)
        self.state.position = lambda: self.observer.heard
        # The config the device manager was handed, after the resolver.
        self.resolved: dict[str, Any] = {}
        self.transport = ""
        self.started = False
        # Where the driver asked the device to send its events, kept as the
        # device is removed (which drops the subscriptions).
        self._push_callbacks: list[str] = []

    # -- lifecycle ------------------------------------------------------------

    def prepare(self) -> dict[str, Any]:
        """Resolve the config and refuse what would not be a real test.

        Returns the resolved device record. Raises ``AuditError`` with the
        sentence the person reads.
        """
        if installed(self.driver_id).driver is None:
            raise AuditError(NOT_INSTALLED.format(driver=self.driver_id))
        record = {
            "id": self.device_id,
            "driver": self.driver_id,
            "name": self.name,
            "config": dict(self.config),
        }
        resolved = resolve_device_config(record, self.project_view)
        transport = get_device_transport(self.driver_id, resolved["config"])
        if transport == "serial":
            raise AuditError(SERIAL_REFUSED)
        self.resolved = resolved
        self.transport = transport
        return resolved

    async def start(self) -> None:
        """Register the device (not yet dialed) and start observing it.

        The observer subscribes before the driver exists and is attached as
        the driver's contract observer before it connects, so the first byte
        of the connection and every reply to a start-up step are caught.
        """
        if self.started:
            return
        resolved = self.resolved or self.prepare()
        self.observer.start()
        try:
            await self._add_device(resolved)
        except Exception:
            self.observer.stop()
            raise
        driver = self.manager.get_driver(self.device_id)
        if driver is not None:
            self.observer.attach(driver)
        self.observer.snapshot_secrets()
        self.started = True
        log.info(
            "[%s] Audit sandbox holds driver '%s' for %s",
            self.device_id, self.driver_id, resolved["config"].get("host")
            or resolved["config"].get("port"),
        )

    async def _add_device(self, resolved: dict[str, Any]) -> None:
        """Register the device with the private manager, not yet dialed. A
        driver that cannot set it up raises its own error, and the device the
        manager kept with why is removed: an audit keeps nothing."""
        try:
            await self.manager.add_device(resolved, defer_connect=True)
        except DriverBuildError as error:
            await self.manager.remove_device(self.device_id)
            raise (error.__cause__ or error) from None

    async def connect(self) -> None:
        """Dial the device the way the engine's reconcile does. Never raises
        for a failed connect: that is reported as the offline reason, and the
        reconnect loop carries on, as in production."""
        await self.manager.bring_up()

    async def stop(self) -> None:
        """Remove the device: its connection, its loops, its secrets and its
        recorded ring go, and the observer keeps what the report needs."""
        if not self.started:
            return
        self._push_callbacks = self.push_callbacks()
        self.started = False
        self.observer.snapshot_secrets()
        try:
            await self.manager.remove_device(self.device_id)
        finally:
            self.observer.stop()

    # -- reading ----------------------------------------------------------------

    @property
    def driver(self) -> Any:
        return self.manager.get_driver(self.device_id)

    def device_state(self) -> dict[str, Any]:
        """Every state key the device has, without the ``device.<id>.`` prefix."""
        return self.state.get_namespace(f"device.{self.device_id}.")

    def connected(self) -> bool:
        return bool(self.state.get(f"device.{self.device_id}.connected"))

    def connection_began_at(self) -> float | None:
        """When the driver began the connect attempt behind its current
        connection, on the wall clock the state store's write times use, or
        None when the driver does not say.

        Read it as the connection is announced: the next attempt overwrites
        it. A reconnect held offline after the device stopped answering is
        announced only once the device answers, so its start-up reads (a
        model, a firmware version) are written before the announcement.
        """
        driver = self.driver
        began = getattr(driver, "_connect_began_at", None) if driver is not None else None
        if not isinstance(began, (int, float)) or isinstance(began, bool):
            return None
        return time.time() - (time.monotonic() - float(began))

    def push_callbacks(self) -> list[str]:
        """The URLs the driver asked the device to send its events to (each
        callback it registered with OpenAVC's HTTP listener)."""
        if not self.started:
            return list(self._push_callbacks)
        from openavc.transport import http_listener

        host = str((self.resolved.get("config") or {}).get("host") or "")
        return http_listener.callback_urls_for(self.device_id, host)

    def written_after(self, seq: int) -> set[str]:
        """The device's state keys (without the ``device.<id>.`` prefix)
        written after the store's write number ``seq`` (``state.seq`` taken
        earlier), whether or not the value changed."""
        prefix = f"device.{self.device_id}."
        return {
            key[len(prefix):] for key, n in self.state.written_seq.items()
            if n > seq and key.startswith(prefix)
        }

    def written_since(self, since: float) -> set[str]:
        """The device's state keys (without the ``device.<id>.`` prefix)
        written at or after ``since``, whether or not the value changed."""
        prefix = f"device.{self.device_id}."
        return {
            key[len(prefix):] for key, t in self.state.written.items()
            if t >= since and key.startswith(prefix)
        }
