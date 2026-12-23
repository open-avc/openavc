"""
Simulation manager — launches the device simulator subprocess and
redirects device connections to simulated endpoints.

The simulator (``openavc/simulator/``, started as ``python -m
openavc.simulator``) runs in its own process and serves fake protocol
servers. This module handles:
  - Spawning the simulator process with the right driver/device config
  - Swapping device connection addresses to localhost:sim_port
  - Restoring original connections when simulation stops
  - Preventing duplicate simulator processes
  - Bringing simulation back when the server starts again

**This is the one way a device runs without its equipment, a serial device
included:** its connection is redirected to the simulator's TCP stand-in for
it. A serial port typed as ``SIM:<name>`` is refused rather than simulated
(``transport/serial_transport.serial_port_refusal``).

**An IR device is simulated exactly when the bridge it sends through is**
(``core/simulation_partners.py``, THE rule): every start, comeback and sync
chooses the two together, and the bridge's other IR devices with them. An IR
device has no connection of its own, so it gets no simulator, port or redirect
of its own: its codes go through the bridge, and it counts as simulated while
the bridge does (:meth:`SimulationManager.is_redirected`). A serial device on
a bridge's pass-through port dials the pass-through itself, so it keeps a
simulator of its own and is chosen on its own.

**Simulation that is on stays on across a restart, until somebody stops it.**
A run that starts writes ``simulation.json`` in the data directory (per box,
not per project: a project switch keeps simulating), and only Stop Simulation
removes it. A shutdown leaves it, and so does the simulator exiting on its
own, since nobody turned simulation off. At the next start ``Engine.start`` registers the devices undialed and the bring-up
round calls :meth:`SimulationManager.resume` before the first connect, so no
device reaches its real address on the way back. A comeback that fails, and a
simulator that stops mid-run, leave the devices on their real addresses and
say so in ``system.simulation_error``; the record stays, so the next start
tries again. While simulation runs the IDE, the panel and the cloud portal all
mark it (``system.simulation_active``).

**On the way down nothing goes back to the real equipment.** The server's own
stop ends the simulator (``EndReason.SHUTDOWN``), after the devices are
disconnected. A stop meant for the server reaches it alone: a service manager
signals only the server (the systemd unit's ``KillMode=mixed``), and the
simulator runs in a session of its own on POSIX, so a terminal's Ctrl+C misses
it too. If it is signalled anyway, its exit once the server is stopping
(``Engine.stopping``, true from the moment the signal arrives) is left to that
stop rather than taken for a crash.

**THE rule for how a simulation ends is** :meth:`SimulationManager.end`. Every
way a run ends goes through it with its reason: Stop Simulation, the server
stopping, the simulator exiting while the server runs, and a start or a resume
that does not finish. The reason alone decides what the end does (``_ENDINGS``):
whether the devices go back to their real equipment, whether the record goes,
and what ``system.simulation_error`` says. One run record (``_Run``: idle,
starting, active, ending) orders a start against an end. A start claims it
before its first wait; an end asked while a start runs has the start give up at
its next step, waits for it, and then ends what it left. A Stop pressed just
after Start always ends stopped.

**The simulator's settings never touch the disk.** They carry each simulated
device's config with its saved logins filled in, so they go to the simulator
on its standard input (``--config -``), which it reads to the end before it
starts anything (:func:`_hand_over_settings`). Earlier versions wrote them to
an ``openavc_sim_*.json`` file in the temp folder, which a server that ended
without its own clean-up (an update's restart, a crash, a kill) left behind
with the logins in clear; every start removes any such file
(:func:`_sweep_leftover_launch_files`).
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import tempfile
from collections.abc import Collection
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from openavc.core.connection_fault import (
    SimulatorCause,
    SimulatorGap,
    simulator_error_text,
)
from openavc.core.simulation_partners import choose, simulated_with
from openavc.drivers.spec import CHILD_RESERVED_PROPS, simulator_stand_in
from openavc.drivers.transport_choice import effective_transport
from openavc.drivers import plugin_drivers
from openavc.system_config import APP_DIR, DRIVER_DEFINITIONS_DIR, DRIVER_REPO_DIR
from openavc.utils.background import in_background
from openavc.utils.fileio import atomic_write_text, TempName
from openavc.utils.logger import get_logger
from openavc.utils.spawn import CREATE_NO_WINDOW

log = get_logger(__name__)
# The running simulator's own output, as its simulated devices' lines
# (log_buffer.is_device_source).
_simulator_output = get_logger("openavc.simulator.output")

# Workspace paths (dev-only — openavc-drivers sibling repo)
_WORKSPACE_ROOT = APP_DIR.parent
_DRIVERS_DIR = _WORKSPACE_ROOT / "openavc-drivers"

# Defaults for the two ports the simulator subprocess listens on. These are
# the fallbacks only — read them through ``simulator_ui_port()`` and
# ``simulator_device_port_base()`` below, which go through the layered config
# (system.json / env) like every other port. They stay named because the
# failure messages say which port they mean.
SIMULATOR_UI_PORT = 19500
SIMULATOR_DEVICE_PORT_BASE = 19000


def _browser_ui_path() -> str:
    """Where a BROWSER should go for the simulator UI.

    A path, not a URL, and that is the whole point: the browser is often on a
    different machine than the server, so ``http://localhost:19500`` named the
    user's own laptop and led nowhere. The main server proxies the simulator
    on its own origin, so a relative path is correct over the LAN, on the
    server itself, and through the cloud tunnel alike.
    """
    from openavc.api.simulator_proxy import simulator_ui_path

    return simulator_ui_path()


def simulator_ui_port() -> int:
    """The port the simulator serves its own UI and API on.

    Resolved per call rather than cached at import: the whole point of making
    it configurable is that a second instance on the same machine can move it,
    and someone who changes it in Settings should get the new value on the
    next Start Simulation rather than after a server restart.
    """
    from openavc.system_config import get_system_config

    value = get_system_config().get("simulation", "ui_port")
    try:
        return int(value)
    except (TypeError, ValueError):
        return SIMULATOR_UI_PORT


# The port the RUNNING simulator actually got, which is not always the one
# that was configured — see _choose_ui_port. Process-global because there is
# one simulator per server process, and because the proxy in api/simulator_proxy
# needs it without holding a reference to the engine.
_running_ui_port: int | None = None


def set_running_ui_port(port: int | None) -> None:
    """Record (or clear) the port the live simulator is actually serving on."""
    global _running_ui_port
    _running_ui_port = port


def active_simulator_ui_port() -> int:
    """Where the simulator is reachable *now*.

    The running port when there is one, the configured port otherwise. Anything
    proxying to or polling the simulator must ask this rather than
    ``simulator_ui_port()``: the configured value is a preference, and when it
    is unavailable the simulator is started somewhere else on purpose.
    """
    if _running_ui_port is not None:
        return _running_ui_port
    return simulator_ui_port()


def simulator_device_port_base() -> int:
    """First port of the per-device simulator range.

    Configurable for the same reason as the UI port, and it has to move with
    it: two instances that shared this range would collide on the per-device
    listeners even with distinct UI ports.
    """
    from openavc.system_config import get_system_config

    value = get_system_config().get("simulation", "device_port_base")
    try:
        return int(value)
    except (TypeError, ValueError):
        return SIMULATOR_DEVICE_PORT_BASE

# What a failed bind looks like across platforms. Linux/macOS raise EADDRINUSE
# with the wording below; Windows says "only one usage of each socket address"
# for WSAEADDRINUSE, and neither the errno number (48 on macOS, 98 on Linux)
# nor the phrasing is shared, so match on the parts that are.
_ADDRESS_IN_USE_MARKERS = (
    "address already in use",
    "only one usage of each socket address",
    "errno 48",
    "errno 98",
    "10048",
)

# The OTHER way a bind fails, and the one that cost a working simulator a
# 45-second failure with nothing in it that named the cause. Windows lets
# Hyper-V, WSL and Docker reserve blocks of ports at boot; a reserved port has
# nobody listening on it and still refuses to be bound, with WSAEACCES
# (WinError 10013) rather than "in use". POSIX raises EACCES for the same shape
# of refusal on a privileged port. Kept apart from the in-use table because the
# advice differs: nothing is holding this port, so "stop the other instance"
# is the wrong thing to tell someone.
# How far above the configured port to look for one that will bind. Wide
# enough to clear a reserved block (Windows reserves them in hundreds) without
# wandering somewhere unrecognisable.
_UI_PORT_SEARCH_SPAN = 200

# How long a start waits for the simulator to answer on its UI port. It reads
# every driver folder before it serves, which takes seconds on a small
# computer's first start.
_UI_READY_WAIT_S = 30.0

# How often, and how far apart, a fresh simulator is asked which port each
# device got before the start falls back to guessing them in sequence.
_PORT_QUERY_ATTEMPTS = 10
_PORT_QUERY_RETRY_S = 0.3

# The record of a simulation that is on, in the data directory: present from a
# start until Stop Simulation (see the module docstring).
RECORD_NAME = "simulation.json"

# Why simulation is not running although nobody stopped it, as a sentence the
# IDE shows. Empty when there is nothing to say.
ERROR_KEY = "system.simulation_error"

# Where the redirect points a device: the simulator listens on this computer.
_SIM_HOST = "127.0.0.1"


def _record_path() -> Path:
    from openavc.system_config import get_data_dir

    return get_data_dir() / RECORD_NAME


def _read_record() -> tuple[bool, list[str] | None]:
    """(simulation is on, the devices it was started for or None for all).

    A record that will not parse still means simulation was on, and every
    device is the selection that keeps the most equipment off the wire.
    """
    try:
        raw = _record_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return False, None
    except OSError as e:
        log.warning("Could not read %s: %s", RECORD_NAME, e)
        return False, None
    try:
        data = json.loads(raw)
    except ValueError:
        log.warning("%s is unreadable; simulating every device", RECORD_NAME)
        return True, None
    device_ids = data.get("device_ids") if isinstance(data, dict) else None
    if not (isinstance(device_ids, list) and all(isinstance(d, str) for d in device_ids)):
        device_ids = None
    return True, device_ids


def _write_record(device_ids: list[str] | None) -> None:
    """Record that simulation is on. Never fails the start that called it."""
    path = _record_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, json.dumps({"device_ids": device_ids}), temp=TempName(".simulation-"))
    except OSError as e:
        log.warning("Could not write %s; simulation will not resume after a restart: %s",
                    RECORD_NAME, e)


def _remove_record() -> None:
    try:
        _record_path().unlink(missing_ok=True)
    except OSError as e:
        log.warning("Could not remove %s: %s", RECORD_NAME, e)


# The launch file earlier versions wrote (see the module docstring). Exactly
# this pattern, in that one folder, never below it: the folder is the
# system's, shared with everything else on the machine.
_LEFTOVER_LAUNCH_FILES = "openavc_sim_*.json"

# How long the simulator has to take its settings before the start moves on to
# the readiness wait, which then says what became of it.
_HAND_OVER_TIMEOUT_S = 4.0


def _leftover_launch_folder() -> Path:
    """Where earlier versions wrote the launch file: the system temp folder."""
    return Path(tempfile.gettempdir())


def _sweep_leftover_launch_files() -> None:
    """Remove the launch files an earlier version left. Never fails a start."""
    try:
        leftovers = list(_leftover_launch_folder().glob(_LEFTOVER_LAUNCH_FILES))
    except OSError as e:
        log.warning("Could not look for leftover simulator launch files: %s", e)
        return
    for path in leftovers:
        try:
            if path.is_file() and not path.is_symlink():
                path.unlink()
                log.info("Removed a leftover simulator launch file: %s", path)
        except OSError as e:
            log.warning("Could not remove the leftover simulator launch file %s: %s", path, e)


async def _hand_over_settings(process: asyncio.subprocess.Process, settings: dict) -> None:
    """Write the simulator's settings to its standard input and close it.

    A simulator that exits before reading them, or never reads them, is not
    reported here: the readiness wait that follows sees what it did and says
    why, with what it printed.
    """
    stdin = process.stdin
    try:
        stdin.write(json.dumps(settings).encode("utf-8"))
        await asyncio.wait_for(stdin.drain(), timeout=_HAND_OVER_TIMEOUT_S)
    except (OSError, asyncio.TimeoutError) as e:
        log.warning("The simulator did not take its settings: %r", e)
    finally:
        stdin.close()

_PERMISSION_DENIED_MARKERS = (
    "forbidden by its access permissions",
    "10013",
    "errno 13",
    "permission denied",
)


def _port_is_taken(port: int, host: str = "127.0.0.1") -> bool:
    """True when something is already listening on ``host:port``.

    A connect rather than a trial bind: on loopback it answers instantly, and
    it sidesteps the SO_REUSEADDR / TIME_WAIT differences between platforms
    that make "could I bind this?" a different question from "is anyone
    serving here?" — the second is the one worth asking.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.25)
        try:
            return probe.connect_ex((host, port)) == 0
        except OSError:
            return False


def _port_is_bindable(port: int, host: str = "127.0.0.1") -> bool:
    """True when this process could actually listen on ``host:port`` now.

    The question ``_port_is_taken`` does not ask. A connect probe answers "is
    anyone serving here?", which is the right question for "did another
    instance leave a simulator running" and the wrong one for "may I have this
    port": a port reserved by Hyper-V/WSL/Docker has nobody listening on it and
    cannot be bound. That gap is exactly how a reserved 19500 passed the
    pre-flight, and the failure only surfaced inside uvicorn a moment later.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((host, port))
        return True
    except OSError:
        return False


def _is_address_in_use(stderr: str) -> bool:
    """True when the subprocess said its port was already occupied."""
    lowered = stderr.lower()
    return any(marker in lowered for marker in _ADDRESS_IN_USE_MARKERS)


def _is_permission_denied(stderr: str) -> bool:
    """True when the subprocess was refused its port rather than out-raced."""
    lowered = stderr.lower()
    return any(marker in lowered for marker in _PERMISSION_DENIED_MARKERS)


def _is_bind_failure(stderr: str) -> bool:
    """True when the subprocess could not get its listening socket, either way."""
    return _is_address_in_use(stderr) or _is_permission_denied(stderr)


def _port_in_use_message(ui_port: int | None = None) -> str:
    """What to tell someone whose Simulator UI port is already occupied."""
    port = simulator_ui_port() if ui_port is None else ui_port
    return (
        f"The simulator could not start: port {port}, which it "
        f"serves the Simulator UI on, is already in use. Usually that is "
        f"another OpenAVC instance simulating on this machine, or a simulator "
        f"left running by a previous instance that exited without stopping "
        f"it. Stop the other instance's simulation (or end the leftover "
        f"process listening on port {port}), or give this instance its own "
        f'ports under "simulation" in system.json, and start simulation '
        f"again."
    )


def _port_unavailable_message(preferred: int, tried: int) -> str:
    """What to tell someone when no port in the search window would bind."""
    return (
        f"The simulator could not start: no port between {preferred} and "
        f"{preferred + tried - 1} could be opened for the Simulator UI. "
        f"Usually that means another OpenAVC instance is simulating on this "
        f"machine, or a simulator left running by a previous instance that "
        f"exited without stopping it. On Windows a range of ports can also be "
        f"reserved by Hyper-V, WSL or Docker — "
        f"`netsh interface ipv4 show excludedportrange protocol=tcp` lists "
        f"them. Stop the other instance's simulation, or give this instance "
        f'its own ports under "simulation" in system.json, and start '
        f"simulation again."
    )


def _choose_ui_port(preferred: int, span: int = _UI_PORT_SEARCH_SPAN) -> int:
    """The port to actually start the Simulator UI on.

    Returns ``preferred`` when it will bind, else the next port above it that
    will. The number is deliberately allowed to move, because nothing
    user-facing depends on it any more: the browser reaches the simulator at
    ``/simulator/`` on this server's own origin (see api/simulator_proxy), so
    the port is an implementation detail between this process and its child.
    Holding out for one fixed number turned a recoverable condition — a port
    reserved by Hyper-V, or a simulator stranded by a previous crash — into a
    dead feature with no way out from inside the app.
    """
    for port in range(preferred, preferred + span):
        if _port_is_bindable(port):
            return port
    raise RuntimeError(_port_unavailable_message(preferred, span))


def _startup_failure_message(returncode: int | None, stderr: str) -> str:
    """Explain why the simulator subprocess died before it was ready.

    The raw form of this was a truncated stderr blob ending in
    ``[Errno 48] error while attempting to bind on address
    ('127.0.0.1', 19500): address already in use`` — which never said that
    19500 is the simulator's own UI port, that something else already holds
    it, or what to do about it. That is the single most common way this fails,
    because the simulator outlives a server that exits without stopping it and
    the port is fixed, so a second instance on the same machine hits it every
    time. The pre-flight check in ``_do_start`` catches it before we spawn
    anything; this stays as the backstop for the narrow window where something
    else claims the port between that check and uvicorn's own bind. Everything
    we cannot name keeps the original blob, which is still the best thing to
    show.
    """
    if _is_address_in_use(stderr):
        return _port_in_use_message()
    if _is_permission_denied(stderr):
        return (
            "The simulator could not start: the operating system refused it "
            "the port it serves the Simulator UI on. On Windows that usually "
            "means the port sits inside a range reserved by Hyper-V, WSL or "
            "Docker — `netsh interface ipv4 show excludedportrange "
            'protocol=tcp` lists them. Set a different "ui_port" under '
            '"simulation" in system.json and start simulation again.'
        )
    return (
        f"Simulator exited with code {returncode}. "
        f"stderr: {stderr[:500]} (stdout in simulator.stdout logs)"
    )


def _not_answering_message() -> str:
    """What to tell someone whose simulator never answered on its UI port."""
    return (
        f"The simulator did not start: the Simulator UI did not answer within "
        f"{_UI_READY_WAIT_S:g} seconds. The server log has what the simulator "
        f"printed while it started. Start simulation again."
    )


# Uvicorn's lines once the app has started; the port is still asked after it.
_READY_MARKERS = ("Uvicorn running", "Application startup complete")


def _says_ready(stderr: str) -> bool:
    return any(marker in stderr for marker in _READY_MARKERS)


async def _raise_if_exited(process: asyncio.subprocess.Process) -> None:
    """Raise the startup failure, with what the process wrote to stderr, when
    it has exited. stdout is drained to the logs by the task ``_do_start``
    started, so it is not read here (the read would race the drainer)."""
    if process.returncode is None:
        return
    stderr = ""
    if process.stderr:
        stderr = (await process.stderr.read()).decode(errors="replace")
    raise RuntimeError(_startup_failure_message(process.returncode, stderr))


async def _stderr_slice(stream: asyncio.StreamReader | None) -> str:
    """What the starting simulator wrote to stderr since the last look, up to
    4 KB, or "" when it wrote nothing in 50 ms."""
    if stream is None:
        return ""
    try:
        chunk = await asyncio.wait_for(stream.read(4096), timeout=0.05)
    except asyncio.TimeoutError:
        return ""
    return chunk.decode(errors="replace") if chunk else ""


def _log_startup_lines(text: str) -> None:
    """Forward each startup line, so a misbehaving simulator's diagnostics are
    not lost: the stderr drain starts only once the start's wait is over."""
    for line in text.splitlines():
        if line.strip():
            log.info("simulator.stderr: %s", line)


class RunPhase(Enum):
    """Where the simulation run is. Moved only by a start and by
    :meth:`SimulationManager.end`."""

    IDLE = "idle"
    STARTING = "starting"
    ACTIVE = "active"
    ENDING = "ending"


class EndReason(Enum):
    """Why a simulation ends. It alone decides what the end does (``_ENDINGS``)."""

    STOP = "stop"  # somebody pressed Stop Simulation
    SHUTDOWN = "shutdown"  # the server is stopping or restarting
    EXITED = "exited"  # the simulator exited on its own while the server runs
    LAUNCH_FAILED = "launch_failed"  # a start or a resume that did not finish


@dataclass(frozen=True)
class _Ending:
    hands_back: bool  # the devices go back to their real equipment
    forgets: bool  # the record goes, so simulation does not come back at the next start
    error: str | None  # system.simulation_error afterwards: "" clears it, None leaves it


_ENDINGS: dict[EndReason, _Ending] = {
    # Somebody turned it off: the devices go back, and it stays off.
    EndReason.STOP: _Ending(hands_back=True, forgets=True, error=""),
    # Nothing goes back on the way down (that would dial the real equipment on
    # every restart of a box left simulating), and it comes back with the
    # server.
    EndReason.SHUTDOWN: _Ending(hands_back=False, forgets=False, error=None),
    # Nobody turned it off, so the next start brings it back. Until then the
    # devices are on the real equipment, and the IDE says why.
    EndReason.EXITED: _Ending(
        hands_back=True, forgets=False,
        error="The simulator stopped, so the devices are connecting to the real equipment.",
    ),
    # What the start had moved goes back. The record is as it was (a resume
    # that fails keeps it, so the next start tries again), and the caller
    # says what went wrong.
    EndReason.LAUNCH_FAILED: _Ending(hands_back=True, forgets=False, error=None),
}


class SimulationStopped(RuntimeError):
    """A start given up because an end was asked while it ran."""


@dataclass
class _Run:
    """The one record of the simulation run. See :meth:`SimulationManager.end`."""

    phase: RunPhase = RunPhase.IDLE
    # The devices point at the simulator: from just before a start moves them
    # until the run ends. ``active``, the guard on a device the run has no
    # simulator for, and sync() read this.
    redirected: bool = False
    # An end was asked while a start ran: the start gives up at its next step
    # and the end that asked does the ending.
    give_up: bool = False
    # The task running the start, so the start's own failure is never ordered
    # against itself.
    starter: asyncio.Task | None = None
    # Set whenever no start is running. An end asked during one waits on it.
    settled: asyncio.Event = field(default_factory=asyncio.Event)
    # Ends asked and not yet done. A start is refused while one waits, so no
    # start slips in between an end and the start it waited out.
    ends_waiting: int = 0

    def __post_init__(self) -> None:
        self.settled.set()


async def _refusal_in(resp: Any) -> tuple[str, str] | None:
    """The simulator's own refusal of a device in a start answer (422 with
    ``{"cause", "detail"}``), or None for any other answer, a request the
    simulator could not read included (also 422, with a list)."""
    if resp.status != 422:
        return None
    try:
        detail = (await resp.json()).get("detail")
    except Exception:
        return None
    if not isinstance(detail, dict) or not detail.get("cause"):
        return None
    return str(detail["cause"]), str(detail.get("detail") or "")


class SimulationManager:
    """Manages the simulator subprocess and device connection redirection."""

    def __init__(self, engine: Any):
        self.engine = engine
        self._process: asyncio.subprocess.Process | None = None
        self._original_configs: dict[str, dict] = {}  # device_id → {host, port, transport}
        # device_id → the transport of its simulator connection, while Stop
        # Simulation reconnects it to its own address (is_redirected).
        self._handing_back: dict[str, Any] = {}
        self._sim_ports: dict[str, int] = {}  # device_id → sim port
        # IR device id -> the bridge it is simulated with, for the IR devices
        # this run simulates (core/simulation_partners.py). They have no port
        # and no redirect of their own: they count as simulated exactly while
        # their bridge does (is_redirected).
        self._partners: dict[str, str] = {}
        # device_id → whether that simulator terminates TLS. Decides whether an
        # https device keeps its scheme while redirected (see
        # _apply_sim_redirect).
        self._sim_tls: dict[str, bool] = {}
        # device_id → the payload its simulator was started with. sync()
        # compares the device's current payload against it: a device whose
        # config changed (a declared-module table, a channel count, a
        # credential) gets its simulator restarted with the new one, so the
        # simulated device is the one the project now describes.
        self._sim_payloads: dict[str, dict] = {}
        # Simulated devices whose driver changed since their simulator was
        # started (drivers_changed): the next sync() starts each again, from
        # the file there now, as it does a device whose config changed.
        self._driver_restarts: set[str] = set()
        # device_id -> why the simulator is not running it: (cause, detail),
        # as the simulator said or as this side heard it. Kept until the
        # device gets a port, leaves the run, or the run ends.
        self._refusals: dict[str, tuple[str, str]] = {}
        self._run = _Run()
        # One end at a time: a second waits for the first, then does its own.
        self._ending = asyncio.Lock()
        self._sim_ui_url: str | None = None
        self._monitor_task: asyncio.Task | None = None
        # Background tasks that drain the subprocess's stdout/stderr so its
        # OS pipe buffers don't fill up and block uvicorn writes inside the
        # simulator (which would deadlock and kill the simulator).
        self._drain_tasks: list[asyncio.Task] = []
        # What the running simulation was started for: None for every device.
        # An explicit selection survives project edits, including removing
        # and re-adding a device. Only the all-devices mode includes new ids.
        self._selection: list[str] | None = None
        # Set by load_resume() at startup when the record says simulation was
        # on; resume() consumes it in the first bring-up round.
        self._resume_pending = False
        self._resume_ids: list[str] | None = None

    @property
    def active(self) -> bool:
        """True while the devices point at the simulator: from the redirect
        of a start until the run ends."""
        return self._run.redirected

    @property
    def resume_pending(self) -> bool:
        return self._resume_pending

    def load_resume(self) -> bool:
        """Read the record at startup. True when simulation was on, in which
        case the caller registers its devices undialed and runs a bring-up
        round, whose first step is :meth:`resume`. Also removes the launch
        files an earlier version left in the temp folder."""
        _sweep_leftover_launch_files()
        on, device_ids = _read_record()
        self._resume_pending = on
        self._resume_ids = device_ids
        return on

    async def resume(self) -> None:
        """Bring back the simulation that was on when the server stopped.

        Runs inside the bring-up round, before the devices are dialed, so it
        must not wait for that round the way :meth:`start` does. The simulator
        starts even for a project with no devices: that is what was running,
        and sync() adds the devices a later save brings. A failure leaves every
        device on its real address and says so; the record stays, so the next
        start tries again.
        """
        if not self._resume_pending:
            return
        self._resume_pending = False
        try:
            self._claim_start()
            await self._launch(self._resume_ids, allow_empty=True)
            log.info("Simulation resumed after the restart")
        except SimulationStopped:
            log.info("Simulation was stopped before it resumed")
        except Exception as e:
            log.warning("Simulation did not resume after the restart: %s", e)
            self._set_error(
                "Simulation did not resume after the restart, so the devices "
                f"are connecting to the real equipment. {e}"
            )

    def _set_error(self, text: str) -> None:
        self.engine.state.set(ERROR_KEY, text, source="simulation")

    @property
    def simulator_ui_url(self) -> str | None:
        return self._sim_ui_url

    @property
    def simulated_devices(self) -> list[str]:
        return list(self._sim_ports.keys())

    def is_redirected(self, device_id: str) -> bool:
        """True while this device's connection points at the simulator rather
        than at its own address. Whatever it reports then is the simulator's,
        not the equipment's (a learned config value is never saved from it).
        When simulation stops it lasts until the simulator connection closes,
        so what the equipment reports on its first connection counts.

        An IR device the run simulates with its bridge is redirected exactly
        while that bridge is: its codes go where the bridge's connection goes."""
        bridge = self._partners.get(device_id)
        if bridge is not None:
            return self.is_redirected(bridge)
        if device_id in self._original_configs:
            return True
        transport = self._handing_back.get(device_id)
        if transport is None:
            return False
        driver = self.engine.devices._devices.get(device_id)
        return driver is not None and getattr(driver, "transport", None) is transport

    def redirect_of(self, device_id: str) -> dict[str, Any] | None:
        """Where a redirected device connects now (the connection settings
        the redirect wrote into its live config), or None when it is not
        redirected. The device manager lays this over the record of the same
        driver (``DeviceManager.dialled_record``), which every reader of where
        a device connects now asks: the connection test, the Driver Builder's
        conflict check, a Discovery scan's held ports.

        A driver a save replaced carries its own address until the redirect
        is applied to it again, before it dials (:meth:`sync`); until then
        nothing is answered for it, so its record is never named at the
        simulator it has not been pointed at.
        """
        if device_id not in self._original_configs:
            return None
        driver = self.engine.devices._devices.get(device_id)
        if driver is None or driver.config.get("host") != _SIM_HOST:
            return None
        return {
            key: driver.config[key]
            for key in ("host", "port", "transport", "ssl", "verify_ssl")
            if key in driver.config
        }

    def real_connection_of(self, device_id: str) -> dict[str, Any] | None:
        """The connection settings the redirect replaced (the device's own
        address, as its live config had them), or None when it is not
        redirected. A None value is a key that was absent. An Open Web UI
        link is built from these, so it opens the equipment's page rather
        than the simulator on this computer."""
        original = self._original_configs.get(device_id)
        return dict(original) if original is not None else None

    async def start(self, device_ids: list[str] | None = None) -> dict:
        """Start simulation for the specified devices (or all devices).

        Returns dict with device_id → sim_port mappings and the UI URL.
        Raises :class:`SimulationStopped` when an end was asked before it
        finished.
        """
        self._claim_start()
        # A project save answers before its devices are on the wire. Let that
        # bring-up finish before redirecting anything: the two would otherwise
        # be opening and closing the same transports at the same time.
        result = await self._launch(device_ids, after_bringup=True)
        # A save made while it started brought its devices up at their own
        # addresses, the simulation not being on yet: this round's sync takes
        # in whatever changed since the start chose its devices.
        self.engine._schedule_device_bringup()
        return result

    def _claim_start(self) -> None:
        """Claim the run for a start, before the start's first wait: that is
        what orders a second start, and an end, against this one."""
        run = self._run
        if run.phase is RunPhase.STARTING:
            raise RuntimeError("Simulation is already starting")
        if run.phase is RunPhase.ACTIVE:
            raise RuntimeError("Simulation is already active")
        if run.phase is RunPhase.ENDING or run.ends_waiting:
            raise RuntimeError("Simulation is still stopping. Start it again in a moment.")
        run.phase = RunPhase.STARTING
        run.give_up = False
        run.starter = asyncio.current_task()
        run.settled.clear()

    def _carry_on(self) -> None:
        """Between a start's steps: give up when an end was asked meanwhile.
        The end that asked ends what the start left."""
        if self._run.give_up:
            raise SimulationStopped("Simulation was stopped before it finished starting.")

    async def _launch(
        self,
        device_ids: list[str] | None,
        *,
        allow_empty: bool = False,
        after_bringup: bool = False,
    ) -> dict:
        """Run a claimed start to the end: the simulator up, the devices on
        it, the record written. A start that does not get there is ended
        (see :meth:`end`). Shared by :meth:`start` and :meth:`resume`."""
        run = self._run
        try:
            if after_bringup:
                await self.engine.wait_for_device_bringup()
            # Clean up any zombie process from a previous failed start
            await self._cleanup_process()
            self._carry_on()
            choice = choose(device_ids, self.engine.devices.get_device_configs())
            self._partners = choice.partners
            result = await self._do_start(choice.own, allow_empty=allow_empty)
        except BaseException as exc:
            try:
                if not run.give_up:
                    await self.end(self._failed_start_reason(exc))
            finally:
                run.starter = None
                run.settled.set()
            raise
        # Nothing awaited since the start's last step, so no end can have
        # been asked in between: the run is on.
        run.phase = RunPhase.ACTIVE
        run.starter = None
        run.settled.set()
        # An explicit selection is kept as chosen, each IR device with its
        # bridge, so what was simulated stays simulated through later saves,
        # and an id with no device now still joins when one comes.
        self._selection = choice.recorded
        _write_record(choice.recorded)
        self._set_error("")
        log.info(
            "Simulation started: %d devices, UI at %s",
            len(self._sim_ports), self._sim_ui_url,
        )
        # Update system state. The published URL is the browser-facing one: a
        # path on this server, not the loopback address we poll ourselves on.
        self.engine.state.set("system.simulation_active", True, source="simulation")
        self.engine.state.set("system.simulation_ui_url", _browser_ui_path(), source="simulation")
        # Start monitoring the subprocess: if it dies externally, the run ends.
        self._monitor_task = in_background(
            self._monitor_process(), log, "Simulator: watching its process stopped",
        )
        return result

    def _failed_start_reason(self, exc: BaseException) -> EndReason:
        """How a start that failed by itself ends. Cancelled while the server
        stops (the device bring-up a resume runs in is cancelled by
        Engine.stop), it is the server stopping: nothing goes back. Any other
        failure, a cancel included, puts back what the start had moved."""
        if isinstance(exc, asyncio.CancelledError) and self._server_stopping():
            return EndReason.SHUTDOWN
        return EndReason.LAUNCH_FAILED

    def _server_stopping(self) -> bool:
        """Whether the server is on its way down (``Engine.stopping``): then
        an end is the server's to do, and nothing goes back to the real
        equipment."""
        return bool(getattr(self.engine, "stopping", False))

    def _project_device_ids(self) -> list[str]:
        """The devices a simulation simulates: every device the device manager
        has a worked-out record of (``get_device_configs``), disabled and
        waiting ones too, so enabling one or installing its driver needs no
        restart. One whose settings could not be worked out has none, so it
        is not simulated."""
        return list(self.engine.devices.get_device_configs())


    def _device_sim_payload(self, device_id: str, cfg: dict) -> dict:
        """Build the launch/sync payload for one device.

        Used by BOTH the initial launch and the incremental ``sync()`` add
        path so the two can't diverge — the sync path historically sent only
        ``{driver_id, port}``, leaving an added device with no friendly name,
        no real host/port, an empty config, and (since v0.5.0) no
        ``child_entities``, so its children were silently absent from the
        simulator. ``child_entities`` lives at the top level of the device
        config (not under ``config``), alongside the connection fields.

        It also carries the ranges the device's driver declares
        (``declared_ranges.driver_ranges``), which a hand-written simulator
        holds a number to, so a driver whose ranges changed is a payload that
        changed.
        """
        from openavc.drivers import registry
        from openavc.simulator.declared_ranges import driver_ranges

        device_cfg = cfg.get("config", {}) or {}
        driver_id = cfg.get("driver", "")
        return {
            "device_id": device_id,
            "driver_id": driver_id,
            "device_name": cfg.get("name", device_id),
            "real_host": device_cfg.get("host", ""),
            "real_port": device_cfg.get("port", 0),
            "port": 0,  # auto-allocate
            "config": {k: v for k, v in device_cfg.items()
                       if k not in ("host", "port")},
            "child_entities": cfg.get("child_entities") or {},
            **driver_ranges(getattr(registry.get_driver_class(driver_id), "DRIVER_INFO", None)),
        }

    async def _do_start(
        self, device_ids: list[str], *, allow_empty: bool = False
    ) -> dict:
        dm = self.engine.devices
        project = self.engine.project
        if not project:
            raise RuntimeError("No project loaded")

        # Check simulator is available
        try:
            import openavc.simulator  # noqa: F401
        except ImportError:
            raise RuntimeError(
                "Simulator module not found. Make sure the simulator "
                "package is installed (it should be included with OpenAVC)."
            )

        if not device_ids and not allow_empty:
            raise RuntimeError("No devices in project to simulate")

        # Build simulator config: the devices with a simulator of their own
        # (an IR device is simulated with its bridge, simulation_partners).
        devices_config = []
        for device_id in device_ids:
            cfg = dm.get_device_config(device_id)
            if not cfg:
                log.warning("Device %s not found, skipping simulation", device_id)
                continue
            payload = self._device_sim_payload(device_id, cfg)
            devices_config.append(payload)
            self._sim_payloads[device_id] = payload

        if not devices_config and not allow_empty:
            raise RuntimeError("No devices to simulate")

        # Build driver paths. The simulator scans these in order with
        # last-write-wins on duplicate ids, so list them lowest-precedence
        # first: the user's driver_repo goes last to mirror the runtime
        # loader, where a user copy overrides a same-id built-in. The
        # plugins' own driver folders go first: a plugin's driver never
        # takes an id the library serves (drivers/plugin_drivers.py).
        driver_paths = list(map(str, plugin_drivers.folders()))
        if _DRIVERS_DIR.exists():
            driver_paths.append(str(_DRIVERS_DIR))
        if DRIVER_DEFINITIONS_DIR.exists():
            driver_paths.append(str(DRIVER_DEFINITIONS_DIR))
        if DRIVER_REPO_DIR.exists():
            driver_paths.append(str(DRIVER_REPO_DIR))

        if not driver_paths:
            raise RuntimeError("No driver paths found")

        # Pick a port we have just proved we can bind, rather than asserting
        # the configured one and finding out inside the child process.
        ui_port = _choose_ui_port(simulator_ui_port())
        if ui_port != simulator_ui_port():
            log.warning(
                "Simulator UI port %d is unavailable; using %d instead",
                simulator_ui_port(), ui_port,
            )
        sim_config = {
            "driver_paths": driver_paths,
            "devices": devices_config,
            "ui_port": ui_port,
            "device_port_base": simulator_device_port_base(),
            # Who to follow. The simulator exits when this process is gone.
            # Needed because the paths that strand a simulator are exactly the
            # ones where no shutdown code of ours runs: SIGKILL, an OOM kill,
            # a hard crash, and our own os._exit(0) restart watchdog. The
            # graceful path already stops it from this side.
            "parent_pid": os.getpid(),
        }

        # _choose_ui_port has already proved this port binds, which is the
        # pre-flight that used to live here. It replaced a connect probe that
        # asked "is anyone listening?" — the wrong question, and the reason a
        # port reserved by Hyper-V sailed through it. The check matters at all
        # because uvicorn reports a failed bind on stderr *after* "Application
        # startup complete", sometimes in the same read: the readiness loop saw
        # the marker, declared success, and went on to query the UI port, which
        # another instance's simulator answered. That instance then believed it
        # was simulating while its devices pointed at a simulator it did not
        # own. _await_simulator_ready now confirms the port answers *us* before
        # returning, so neither half rests on guessing uvicorn's wording.
        log.info("Starting simulator with %d devices...", len(devices_config))
        log.info("Driver paths: %s", driver_paths)

        # Spawn the simulator process. Its settings follow on its standard
        # input (``--config -``), never in a file: see the module docstring.
        # In frozen (PyInstaller) builds, sys.executable is the .exe itself,
        # so we use --simulator flag which openavc/main.py dispatches to the
        # simulator entry point. In normal Python, use -m openavc.simulator.
        #
        # --no-auto-shutdown: when launched standalone the simulator stops
        # itself 5s after the last UI tab closes (nice CLI UX). When openavc
        # is the launcher, drivers depend on the simulator staying up
        # regardless of whether the Simulator UI tab is open.
        if getattr(sys, 'frozen', False):
            cmd = [sys.executable, "--simulator", "--config", "-", "--no-auto-shutdown"]
        else:
            cmd = [sys.executable, "-m", "openavc.simulator", "--config", "-", "--no-auto-shutdown"]

        # A session of its own on POSIX, so a stop meant for the server (a
        # terminal's Ctrl+C goes to the whole foreground group) does not end
        # the simulator first: see the module docstring. Windows already gives
        # it a console of its own (CREATE_NO_WINDOW), which a console Ctrl+C
        # does not reach.
        own_session = {} if sys.platform == "win32" else {"start_new_session": True}
        try:
            self._process = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW,
                **own_session,
            )
        except Exception as e:
            raise RuntimeError(f"Failed to start simulator process: {e}")

        # Drain stdout NOW, before the readiness wait. The readiness loop reads
        # only stderr (for uvicorn's ready marker); if nothing reads stdout, a
        # _sim.py that prints a large blob at import time fills the ~64 KB OS
        # pipe buffer and blocks the simulator until this loop times out (~4s).
        # stderr is drained after readiness (the loop owns it until then).
        self._drain_tasks = [
            in_background(
                self._drain_stream(self._process.stdout, "simulator.stdout"), log,
                "Simulator: reading its output stopped",
            ),
        ]
        await _hand_over_settings(self._process, sim_config)
        self._carry_on()

        # Wait for the simulator to start up
        try:
            await self._await_simulator_ready(self._process, ui_port)
        except RuntimeError:
            raise
        except Exception as e:
            raise RuntimeError(f"Error waiting for simulator startup: {e}")
        self._carry_on()

        # Now drain stderr too. Once the readiness loop exits, nothing else
        # reads stderr, so uvicorn would eventually block when its pipe buffer
        # fills, freezing the simulator and dropping client connections.
        self._drain_tasks.append(
            in_background(
                self._drain_stream(self._process.stderr, "simulator.stderr"), log,
                "Simulator: reading its output stopped",
            ),
        )

        # Two different addresses, deliberately. The server talks to its own
        # subprocess over loopback; the BROWSER is told a path on this origin,
        # because it may be on another machine entirely (see api/simulator_proxy).
        self._sim_ui_url = f"http://127.0.0.1:{ui_port}"
        # The proxy and anything else reaching the simulator must follow it to
        # the port it actually got, not the one that was asked for.
        set_running_ui_port(ui_port)

        # Query the simulator API for actual port assignments instead of
        # assuming sequential allocation (ports may differ if some are busy).
        # The list holds only the devices the simulator runs: one whose driver
        # has no simulator is left out, and an answer can be empty when no
        # device in the project has one. That is still an answer, and every
        # device it leaves out takes the no-simulator path below.
        answered = False
        try:
            import aiohttp
            async with aiohttp.ClientSession() as session:
                for attempt in range(_PORT_QUERY_ATTEMPTS):
                    if attempt:
                        await asyncio.sleep(_PORT_QUERY_RETRY_S)
                    try:
                        resp = await session.get(
                            f"{self._sim_ui_url}/api/devices", timeout=aiohttp.ClientTimeout(total=2)
                        )
                        if resp.status == 200:
                            data = await resp.json()
                            for dev in data.get("devices", []):
                                did = dev.get("device_id")
                                port = dev.get("port")
                                if did and port:
                                    self._sim_ports[did] = port
                                    self._sim_tls[did] = bool(dev.get("tls"))
                            self._note_refusals(data.get("refused"))
                            answered = True
                            break
                    except Exception:
                        pass
        except Exception as e:
            log.warning("Could not query simulator for port assignments: %s", e)

        # Fallback: if the simulator never answered, use sequential assignment
        if not answered:
            import socket
            log.warning("Falling back to sequential port assignment")
            port = simulator_device_port_base()
            for dev_cfg in devices_config:
                device_id = dev_cfg["device_id"]
                while port < ui_port:
                    try:
                        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                            s.bind(("127.0.0.1", port))
                        break
                    except OSError:
                        port += 1
                self._sim_ports[device_id] = port
                port += 1
        self._carry_on()

        self._run.redirected = True
        # Let the device manager explain a device this run could not simulate,
        # instead of it reporting a refused socket at the device's real address.
        self.engine.devices.simulation_gap = self.simulation_gap

        # Redirect device connections
        await self._redirect_connections()
        self._carry_on()

        # Say it started only if it is still running. The redirect loop above
        # takes a couple of seconds per device, which is ample time for a child
        # that failed its bind to exit — and this line used to be printed
        # anyway, immediately above "Simulator process exited (code 1)".
        if self._process is not None and self._process.returncode is not None:
            raise RuntimeError(
                _startup_failure_message(self._process.returncode, "")
            )

        return {
            "devices": dict(self._sim_ports),
            "ui_url": _browser_ui_path(),
        }

    async def _await_simulator_ready(
        self,
        process: asyncio.subprocess.Process,
        ui_port: int,
    ) -> None:
        """Block until the simulator subprocess answers on its UI port.

        The Programmer moves the tab it opened to the Simulator UI the moment
        the start answers, so the start is held to the simulator serving: one
        that answered on a timer, while the simulator was still reading its
        drivers, sent that tab to the proxy's not-running page. stderr is read
        meanwhile and each line logged (the stderr drain task only starts AFTER
        this returns; stdout is already being drained).

        Ready is uvicorn's ready marker and then the port answering. Raises
        RuntimeError if the process exits, reports a failed bind, or has not
        answered within ``_UI_READY_WAIT_S``. A port that answers when the wait
        ends with no marker seen is taken as ready, with a warning: uvicorn's
        wording can change.

        A failed bind is checked *before* the port, and the marker is waited
        for, and that ordering is the whole point. Uvicorn emits ``Application
        startup complete`` and then the bind error, and both routinely land in
        the same 4 KB read; a simulator another instance left on this port
        answers it all the while. Taking the marker, or the port, alone, this
        returned success and the caller queried ``localhost:19500``, which the
        *other* instance's simulator answered. That instance then believed it
        was simulating while its devices pointed at a simulator it did not own,
        and the only trace was a ``Simulator process exited (code 1)`` line
        logged after the fact.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _UI_READY_WAIT_S
        said_ready = False
        while True:
            await _raise_if_exited(process)
            text = await _stderr_slice(process.stderr)
            if text:
                _log_startup_lines(text)
                if _is_bind_failure(text):
                    raise RuntimeError(_startup_failure_message(None, text))
                said_ready = said_ready or _says_ready(text)
            if said_ready and _port_is_taken(ui_port):
                return
            if loop.time() >= deadline:
                if _port_is_taken(ui_port):
                    log.warning("Simulator started but readiness not confirmed; proceeding")
                    return
                raise RuntimeError(_not_answering_message())
            await asyncio.sleep(0.1)

    async def _drain_stream(self, stream: asyncio.StreamReader | None, label: str) -> None:
        """Read a subprocess pipe forever, forwarding lines to our logger.

        Stops silently when the stream closes (subprocess exit) or the task
        is cancelled.
        """
        if stream is None:
            return
        try:
            while True:
                line = await stream.readline()
                if not line:
                    return
                text = line.decode(errors="replace").rstrip()
                if text:
                    _simulator_output.debug("[%s] %s", label, text)
        except asyncio.CancelledError:
            return
        except Exception as e:
            log.warning("Stream drain (%s) ended: %s", label, e)

    def simulation_gap(self, device_id: str) -> SimulatorGap | None:
        """Why this run has no simulator for a device it selected, else None.

        THE answer the device card, a refused command and a problem report
        read (``no_simulator_fault`` words it). Whether the device is
        unsimulated is derived, not recorded: exactly when a run selected it
        and it never got a port. That covers the start path and every later
        sync from one place, so no refusal is missed by a call site that
        forgot to note it. Why is the recorded part (:meth:`_note_refusal`),
        and a device nothing was heard about has no cause rather than a
        guessed one.
        """
        if not self._run.redirected or device_id in self._sim_ports or device_id not in self._sim_payloads:
            return None
        config = self.engine.devices.get_device_config(device_id)
        if config is None:
            return None
        cause, detail = self._refusals.get(device_id, (SimulatorCause.UNKNOWN, ""))
        return SimulatorGap(config.get("driver") or "", cause, detail)

    def _note_refusal(self, device_id: str, cause: str, detail: str = "") -> None:
        """Record why the simulator is not running ``device_id``."""
        self._refusals[device_id] = (cause or SimulatorCause.UNKNOWN, detail or "")
        log.warning("Simulation: %s is not simulated (%s): %s", device_id, cause, detail or "no detail")

    def _note_refusals(self, refused: Any) -> None:
        """Record the simulator's own list of devices it could not run."""
        for entry in refused if isinstance(refused, list) else []:
            if isinstance(entry, dict) and entry.get("device_id"):
                self._note_refusal(
                    str(entry["device_id"]), str(entry.get("cause") or ""), str(entry.get("detail") or ""),
                )

    async def stop(self) -> None:
        """Stop Simulation: the devices go back to their real equipment.

        Also the way to turn simulation off when it is not running: the record
        goes, so it does not come back at the next start, and so does the
        sentence saying it could not run. Asked during a start, it answers
        once the start has given up and everything is off."""
        await self.end(EndReason.STOP)

    async def shutdown(self) -> None:
        """End the simulator as the server shuts down, after the devices are
        disconnected. Nothing is handed back, and the record stays, so
        simulation comes back with the server."""
        await self.end(EndReason.SHUTDOWN)

    async def end(self, reason: EndReason) -> None:
        """End the simulation run for ``reason``; ``_ENDINGS`` says what each
        reason does. Every door ends a run here: :meth:`stop`,
        :meth:`shutdown`, the monitor seeing the simulator exit, and a start
        or a resume that does not finish.

        An end asked while a start runs does not race it: the start gives up
        at its next step, and this waits for it before ending what it left.
        Ends run one at a time, each doing its own, so a Stop that waits
        behind another end still forgets the record. The one end that is cut
        short is the monitor's: a simulator that crashed just before the
        server was told to stop has its hand-back under way when the engine's
        stop gets here, and the engine does not wait for every device to reach
        its real address. A simulator that exits once the server is stopping
        is not the monitor's to end (:meth:`_monitor_process`)."""
        run = self._run
        run.ends_waiting += 1
        try:
            if reason is EndReason.STOP and run.phase is not RunPhase.IDLE:
                # Same reason as start(): don't restore addresses out from
                # under a bring-up that is still opening transports.
                await self.engine.wait_for_device_bringup()
            if run.phase is RunPhase.STARTING and run.starter is not asyncio.current_task():
                run.give_up = True
                await run.settled.wait()
            await self._stop_monitor()
            async with self._ending:
                await self._finish(reason)
        finally:
            run.ends_waiting -= 1

    async def _finish(self, reason: EndReason) -> None:
        """Do what ``reason`` says to whatever the run holds, in any phase.
        The caller holds the ending lock, and no start is running."""
        ending = _ENDINGS[reason]
        run = self._run
        was_running = run.phase is not RunPhase.IDLE
        run.phase = RunPhase.ENDING
        if ending.forgets:
            _remove_record()
            self._selection = None
        if ending.error is not None:
            self._set_error(ending.error)
        if was_running:
            log.info("Ending simulation (%s)", reason.value)

        # Devices point back at their real addresses from here on, so a refused
        # socket means what it usually means again.
        self.engine.devices.simulation_gap = None
        await self._stop_monitor()
        await self._let_a_late_round_finish(reason, was_running)
        if ending.hands_back and run.redirected:
            await self._restore_connections()
        # Kill the simulator process (or forget it, when it already exited).
        await self._cleanup_process()

        self._sim_ports.clear()
        self._partners.clear()
        self._sim_payloads.clear()
        self._driver_restarts.clear()
        self._refusals.clear()
        self._sim_tls.clear()
        self._original_configs.clear()
        self._handing_back.clear()
        self._sim_ui_url = None
        set_running_ui_port(None)
        run.redirected = False
        run.phase = RunPhase.IDLE
        # A Stop always says it is off, in case an earlier run left it set.
        if was_running or reason is EndReason.STOP:
            self.engine.state.set("system.simulation_active", False, source="simulation")
            self.engine.state.set("system.simulation_ui_url", None, source="simulation")

    async def _let_a_late_round_finish(self, reason: EndReason, was_running: bool) -> None:
        """A bring-up round a save asked for since ``end`` waited began before
        the phase said ENDING, and may still be pointing devices at the
        simulator. One begun after it does not (``_syncs``)."""
        if reason is EndReason.STOP and was_running:
            await self.engine.wait_for_device_bringup()

    async def _stop_monitor(self) -> None:
        """Stop watching the simulator, ending its own end if one is under
        way. The watcher calling this keeps its place, so an end asked from
        outside can still cut its end short."""
        task = self._monitor_task
        if task is None or task is asyncio.current_task():
            return
        self._monitor_task = None
        if task.done():
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _monitor_process(self) -> None:
        """Watch the simulator subprocess. If it exits while the run is on and
        the server running, end the run (``EndReason.EXITED``: the devices go
        back to their real equipment).

        An exit once the server is stopping is that stop's to end: a signal
        that reached the simulator as well as the server ends it first, while
        the server is still draining its connections, and handing the devices
        back then would dial every real address on the way down. The engine's
        stop ends the run with ``EndReason.SHUTDOWN`` after the devices are
        disconnected."""
        try:
            while self._run.phase is RunPhase.ACTIVE and self._process:
                if self._process.returncode is not None:
                    await self._simulator_exited(self._process.returncode)
                    return
                await asyncio.sleep(1.0)
        except asyncio.CancelledError:
            pass

    async def _simulator_exited(self, exit_code: int) -> None:
        if self._server_stopping():
            log.info(
                "Simulator process exited (code %s) as the server stops; "
                "the stop ends the simulation", exit_code,
            )
            return
        log.info("Simulator process exited (code %s)", exit_code)
        await self.end(EndReason.EXITED)
        event = "simulation.stopped" if exit_code == 0 else "simulation.crashed"
        await self.engine.events.emit(event, {
            "exit_code": exit_code,
        })

    async def _cleanup_process(self) -> None:
        """Terminate the simulator process if running."""
        if self._process and self._process.returncode is None:
            try:
                self._process.terminate()
                await asyncio.wait_for(self._process.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                self._process.kill()
                try:
                    await self._process.wait()
                except Exception:
                    pass
            except Exception:
                pass
            log.info("Simulator process stopped")
        self._process = None
        # Stop draining now-closed pipes
        for t in self._drain_tasks:
            if not t.done():
                t.cancel()
        self._drain_tasks = []

    @staticmethod
    def _simulator_stand_in(driver: Any) -> str | None:
        """The transport the driver is pointed at while simulated in place
        of its own, or None to keep its own: the device's effective transport
        (transport_choice, the one BaseDriver.connect opens) has no simulator
        server, being a raw byte pipe (serial, ssh), so the simulator serves it
        over TCP, as the transport table's ``simulator`` column says. The same
        substitution the serial-over-IP bridge passthrough makes in
        Engine.resolved_device_config."""
        transport = effective_transport(
            getattr(driver, "config", None), getattr(driver, "DRIVER_INFO", None)
        )
        return simulator_stand_in(transport)

    def _apply_sim_redirect(
        self, driver: Any, device_id: str, sim_port: int
    ) -> None:
        """Point one live driver at the simulator on 127.0.0.1:sim_port and
        record its original connection so _restore_original_config can undo it.
        The driver's UDP side-sends (``BaseDriver.send_udp``) are pointed at
        the same place through ``udp_redirect``, and restored with the rest.

        A driver whose transport has no simulator server (serial, ssh) is
        flipped to TCP for the duration: the simulator serves TCP, so the
        driver must speak TCP to reach it. Every other transport
        (tcp/udp/osc/http/mqtt) is served by the sim directly and keeps its
        declared settings.

        An HTTPS device (``ssl: true``) keeps its scheme when its simulator
        terminates TLS, which is what an HTTPS-only device's simulator does —
        the driver then reaches the simulator exactly the way it reaches the
        hardware. Certificate verification is what gets turned off instead:
        the simulator's cert is a throwaway self-signed one. A simulator that
        serves plain HTTP still gets the old flip, so a device whose driver
        speaks https to a simulator that doesn't isn't left dialing TLS into a
        plaintext socket.
        """
        self._original_configs[device_id] = {
            "host": driver.config.get("host", ""),
            "port": driver.config.get("port", 0),
            # Preserve absence as None so restore can delete the override and
            # let the DRIVER_INFO transport apply again (a serial driver has no
            # explicit transport in config until we add one here).
            "transport": driver.config.get("transport"),
            "ssl": driver.config.get("ssl"),
            "verify_ssl": driver.config.get("verify_ssl"),
        }
        driver.config["host"] = _SIM_HOST
        driver.config["port"] = sim_port
        # A datagram the driver sends beside its transport (a wake-on-LAN
        # packet, a message to a presentation's UDP receiver) follows the
        # redirect too: the simulator listens for it on the same port number,
        # so it shows in the protocol log instead of leaving the box.
        driver.udp_redirect = (_SIM_HOST, sim_port)
        stand_in = self._simulator_stand_in(driver)
        if stand_in is not None:
            driver.config["transport"] = stand_in
        if driver.config.get("ssl"):
            if self._sim_tls.get(device_id):
                driver.config["verify_ssl"] = False
            else:
                driver.config["ssl"] = False

    @staticmethod
    def _restore_original_config(driver: Any, orig: dict) -> None:
        """Restore a driver's saved connection (host, port, transport, ssl)."""
        driver.config["host"] = orig.get("host", "")
        driver.config["port"] = orig.get("port", 0)
        driver.udp_redirect = None
        # Only touch a key we actually recorded. A None value means there was
        # no explicit setting before the redirect — remove the one we added so
        # the driver's own default applies again (its DRIVER_INFO transport,
        # or verification back on for a device that never turned it off).
        for key in ("transport", "ssl", "verify_ssl"):
            if key not in orig:
                continue
            if orig[key] is None:
                driver.config.pop(key, None)
            else:
                driver.config[key] = orig[key]

    async def _redirect_connections(self) -> None:
        """Swap device host/port (and serial→tcp) to point at the simulator.

        The reconnects run concurrently. Each one cancels a running reconnect
        loop (which can be mid-sleep) before it cycles the transport, so
        sequential awaits cost roughly a second per device — a 106-device
        project spent 104 seconds inside POST /api/simulation/start.
        """
        dm = self.engine.devices

        redirected: list[str] = []
        for device_id, sim_port in self._sim_ports.items():
            driver = dm._devices.get(device_id)
            if not driver:
                continue

            # Save original config + redirect to simulator (flips serial→tcp)
            self._apply_sim_redirect(driver, device_id, sim_port)

            log.info(
                "Redirected %s: %s:%s -> 127.0.0.1:%d",
                device_id,
                self._original_configs[device_id]["host"],
                self._original_configs[device_id]["port"],
                sim_port,
            )
            redirected.append(device_id)

        # A selected driver without a simulator is disconnected too. The
        # manager's active simulation guard prevents its physical reconnect,
        # including commands declared available while offline.
        redirected.extend(
            did for did in self._sim_payloads
            if did not in self._sim_ports and did in dm._devices
        )
        await self._reconnect_all(redirected, "to simulator")

    def _left_undialed(self, device_id: str) -> bool:
        """A device the simulation points without dialing it, at both doors
        that dial (:meth:`_reconnect_all`, :meth:`_reconnect_quietly`).

        One registered but not yet dialed: the bring-up round that follows
        dials it once, on whatever address it now has. One paused on purpose
        (a device audit, Live Test): reconnecting would end the pause and put
        its driver back on the equipment beside the test, so it keeps the
        address it now has for its resume to dial.
        """
        dm = self.engine.devices
        return dm.is_connect_deferred(device_id) or dm.is_paused(device_id)

    async def _reconnect_all(self, device_ids: list[str], what: str) -> None:
        """Reconnect every named device concurrently, logging failures, but
        none :meth:`_left_undialed`."""
        dm = self.engine.devices
        device_ids = [did for did in device_ids if not self._left_undialed(did)]
        if not device_ids:
            return
        results = await asyncio.gather(
            *(dm.reconnect_device(did) for did in device_ids),
            return_exceptions=True,
        )
        for did, result in zip(device_ids, results):
            if isinstance(result, Exception):
                log.warning("Failed to reconnect %s %s: %s", did, what, result)

    @staticmethod
    def _forget_simulated_readings(driver: Any) -> None:
        """Set every reading the simulator gave a device back to None, the
        value a device holds before it has reported anything.

        The same driver goes on to the equipment, and whatever the equipment
        does not report on its first connection (a unit in standby holding
        its queries, a value only a command reply sets) would otherwise keep
        the simulator's value as if the equipment had reported it. Children
        stay registered, so what is bound to them stays put, and keep the
        platform's own keys (presence, fault, label).
        """
        info = getattr(driver, "DRIVER_INFO", None) or {}
        readings = {
            name: None for name in info.get("state_variables", {})
            if name != "connected"
        }
        if readings:
            driver.set_states(readings)
        children = []
        for child_type in info.get("child_entity_types", {}):
            for local_id in driver.list_children(child_type):
                props = {
                    prop: None
                    for prop in driver.get_child_schema(child_type, local_id)
                    if prop not in CHILD_RESERVED_PROPS
                }
                if props:
                    children.append((child_type, local_id, props))
        if children:
            driver.set_children_state_batch(children)

    async def _restore_connections(self) -> None:
        """Restore original device host/port and reconnect (concurrently —
        stopping simulation on a large project paid the same per-device wait
        as starting it)."""
        dm = self.engine.devices
        dm.simulation_gap = None

        restored: list[str] = []
        for device_id, orig in self._original_configs.items():
            driver = dm._devices.get(device_id)
            if not driver:
                continue

            self._restore_original_config(driver, orig)
            self._handing_back[device_id] = getattr(driver, "transport", None)
            try:
                self._forget_simulated_readings(driver)
                dm.drop_unlisted(device_id)
            except Exception:
                # Never at the cost of handing the device back.
                log.exception("Could not clear %s's simulated readings", device_id)

            log.info("Restored %s to %s:%s", device_id, orig["host"], orig["port"])
            restored.append(device_id)

        restored.extend(
            did for did in self._sim_payloads
            if did not in self._original_configs and did in dm._devices
        )
        # Cleared before the reconnects, not after them: a setting the device
        # fills in is saved from what the equipment reports on its first
        # connection, which comes up inside them.
        self._original_configs.clear()
        try:
            await self._reconnect_all(restored, "to real device")
        finally:
            self._handing_back.clear()

    def _syncs(self) -> bool:
        """Whether a run is on with its simulator up. Not once it is ending:
        the devices are going back to their real equipment, and pointed at the
        simulator again they would stay on it once it is gone."""
        if not self.active or self._run.phase is RunPhase.ENDING:
            return False
        return self._process is not None and self._process.returncode is None

    async def sync(self) -> None:
        """Sync simulated devices with the current project.

        Called from the engine's device bring-up after a project change, and
        deliberately BEFORE the deferred connects: a device this save added
        gets its redirect applied while it is still registered-but-not-dialed,
        so its first connection attempt goes to the simulator instead of
        failing against the real address and being fixed up afterwards.

        Every per-device step here — the stop, the start, the reconnect —
        runs concurrently with its peers and over one HTTP session. Serially
        they cost about a second each, which is what made adding 102 devices
        to a simulated project a 113-second save.
        """
        if not self._syncs():
            return

        dm = self.engine.devices
        # The devices given a simulator of their own: an IR device, chosen
        # with its bridge, is simulated through it (simulation_partners).
        choice = choose(self._selection, dm.get_device_configs())
        self._partners = choice.partners
        current_device_ids = set(choice.own)
        simulated_ids = set(self._sim_ports.keys())

        # New devices that need simulators
        added = current_device_ids - simulated_ids
        # Removed devices that need cleanup
        removed = simulated_ids - current_device_ids

        # A continuing device whose config changed since its simulator was
        # started (a declared-module table, a channel count, a credential)
        # needs that simulator restarted with the new payload, or the
        # simulated device keeps answering for the design the project no
        # longer describes. So does one whose driver changed
        # (drivers_changed). It goes through the remove and add paths below,
        # so it is left out of the redirect-and-reconnect pass here (the add
        # path reconnects it once, on its new port).
        changed = {
            device_id for device_id in simulated_ids & current_device_ids
            if self._needs_restart(device_id)
        }

        # Re-apply redirects to existing simulated devices whose driver
        # instances may have been replaced by _sync_devices() during reload
        continuing = (simulated_ids & current_device_ids) - changed
        to_reconnect: list[str] = []
        for device_id in continuing:
            driver = dm._devices.get(device_id)
            if not driver:
                continue
            sim_port = self._sim_ports[device_id]
            if driver.config.get("host") != _SIM_HOST or driver.config.get("port") != sim_port:
                self._apply_sim_redirect(driver, device_id, sim_port)
                log.info("Re-applied simulation redirect for %s to port %d", device_id, sim_port)
                to_reconnect.append(device_id)
        await self._reconnect_all(to_reconnect, "to simulator after reload")

        if not added and not removed and not changed:
            return

        import aiohttp

        sim_api = self._sim_ui_url  # e.g., http://localhost:19500

        async with aiohttp.ClientSession() as session:
            # Stops before starts: a changed device's old instance must be
            # gone before its new one asks the simulator for the id.
            await asyncio.gather(
                *(self._sync_remove_device(session, sim_api, device_id)
                  for device_id in removed | changed),
                return_exceptions=True,
            )
            await asyncio.gather(
                *(self._sync_add_device(session, sim_api, device_id)
                  for device_id in added | changed),
                return_exceptions=True,
            )

        log.info(
            "Simulation sync complete: +%d -%d ~%d devices",
            len(added), len(removed), len(changed),
        )

    async def drivers_changed(self, driver_ids: Collection[str]) -> bool:
        """The driver files changed, and with them the drivers serving
        ``driver_ids``: the simulator reads its driver folders again (a
        renamed driver file, a new or changed ``_sim.py``), and each simulated
        device on one of those ids is started again from the file there now,
        at the next sync. True when a device on one of them waits for that
        sync (a simulated one, or one refused a simulator, which every sync
        tries again), so the caller asks for a bring-up round; False while no
        simulation runs.

        A simulator that does not answer is logged, and the devices are
        started again all the same: an edited YAML driver is read at every
        start."""
        if not self.active:
            return False
        import aiohttp

        try:
            async with aiohttp.ClientSession() as session:
                resp = await session.post(
                    f"{self._sim_ui_url}/api/drivers/rescan",
                    timeout=aiohttp.ClientTimeout(total=10),
                )
                if resp.status != 200:
                    log.warning("The simulator did not read its drivers again: it answered %s", resp.status)
        except Exception as e:
            log.warning("The simulator could not be asked to read its drivers again: %s", e)
        dm = self.engine.devices
        on_them = {
            device_id for device_id in self._project_device_ids()
            if (dm.get_device_config(device_id) or {}).get("driver") in driver_ids
        }
        self._driver_restarts |= on_them & set(self._sim_ports)
        return bool(on_them)

    def _needs_restart(self, device_id: str) -> bool:
        """Must this simulated device's simulator be started again? When its
        driver changed since it started (``drivers_changed``), or its launch
        payload drifted from the project's current config. A payload drift is
        False when nothing was recorded (a simulator adopted from an earlier
        run has no baseline to compare against, and restarting it would only
        lose its state)."""
        if device_id in self._driver_restarts:
            return True
        recorded = self._sim_payloads.get(device_id)
        if recorded is None:
            return False
        cfg = self.engine.devices.get_device_config(device_id)
        if not cfg:
            return False
        return self._device_sim_payload(device_id, cfg) != recorded

    async def _sync_remove_device(
        self, session: Any, sim_api: str, device_id: str
    ) -> None:
        """Stop one removed device's simulator and restore its connection."""
        dm = self.engine.devices
        log.info("Simulation sync: removing %s", device_id)
        # Restore the original connection if we still have the device.
        orig = self._original_configs.get(device_id)
        if orig:
            driver = dm._devices.get(device_id)
            if driver:
                self._restore_original_config(driver, orig)
        # Only forget the port slot when the stop actually succeeds (200)
        # or the instance is already gone (404). On any other outcome the
        # subprocess instance keeps running — dropping the slot would leak
        # its port; leaving it tracked lets the next sync retry the stop.
        import aiohttp

        stopped = False
        try:
            resp = await session.post(
                f"{sim_api}/api/devices/{device_id}/stop",
                timeout=aiohttp.ClientTimeout(total=5),
            )
            if resp.status in (200, 404):
                stopped = True
            else:
                body = await resp.text()
                log.warning(
                    "Simulator stop for removed device %s returned %s: %s",
                    device_id, resp.status, body[:200],
                )
        except Exception as e:
            log.warning("Failed to stop simulator for removed device %s: %s", device_id, e)
        if stopped:
            self._original_configs.pop(device_id, None)
            self._sim_ports.pop(device_id, None)
            self._sim_payloads.pop(device_id, None)
            self._driver_restarts.discard(device_id)
            self._refusals.pop(device_id, None)

    async def _sync_add_device(
        self, session: Any, sim_api: str, device_id: str
    ) -> None:
        """Start one added device's simulator and point the driver at it.

        Sends the SAME full payload as the initial launch (name, real
        host/port, config, child_entities) so an added device isn't a
        degraded simulation missing its children.
        """
        import aiohttp

        dm = self.engine.devices
        cfg = dm.get_device_config(device_id)
        if not cfg:
            return
        recorded = self._device_sim_payload(device_id, cfg)
        # Selection precedes startup: a refused or unreachable simulator must
        # not leave a newly added device eligible for a physical connection.
        self._sim_payloads[device_id] = recorded
        payload = dict(recorded)
        payload.pop("device_id", None)  # carried in the URL path
        log.info("Simulation sync: adding %s (driver=%s)", device_id, payload["driver_id"])
        started_ok = False
        try:
            resp = await session.post(
                f"{sim_api}/api/devices/{device_id}/start",
                json=payload,
                timeout=aiohttp.ClientTimeout(total=10),
            )
            started_ok = resp.status == 200
            await self._take_start_answer(resp, sim_api, device_id)
        except Exception as e:
            log.warning("Failed to start simulator for new device %s: %s", device_id, e)
            heard = "its answer could not be read" if started_ok else "it did not answer"
            self._note_refusal(device_id, SimulatorCause.REFUSED, f"{heard}: {simulator_error_text(e)}")
            # If /start committed an instance server-side but our handling
            # then failed (e.g. response parse), roll it back so we don't
            # leak the instance + one of only 500 sim ports.
            if started_ok and device_id not in self._sim_ports:
                await self._best_effort_stop(sim_api, device_id)
        finally:
            if device_id not in self._sim_ports:
                # The manager disconnects existing hardware and publishes the
                # missing-simulator reason; the active guard refuses a redial.
                await self._reconnect_quietly(device_id)

    async def _take_start_answer(self, resp: Any, sim_api: str, device_id: str) -> None:
        """Point an added device at the port the simulator started it on, or
        record why it is not running: the simulator's own refusal (422, with
        its cause), else what this side heard."""
        if resp.status == 200:
            data = await resp.json()
            sim_port = data.get("port", 0)
            if not sim_port:
                self._note_refusal(device_id, SimulatorCause.REFUSED, "it reported no port")
                return
            self._redirect_device_to_sim(device_id, sim_port, bool(data.get("tls")))
            # Already on the wire, it has to be moved; one this save registered
            # is opened by the bring-up right after (_left_undialed).
            await self._reconnect_quietly(device_id)
            log.info("Simulation sync: %s on port %d", device_id, sim_port)
            return
        if resp.status == 400 and await self._adopt_existing_sim(sim_api, device_id):
            # A prior leak may have left an orphaned instance the simulator
            # now reports as "already simulated": its running port is adopted
            # instead of leaving the device pointed at its real address.
            return
        refusal = await _refusal_in(resp)
        if refusal is not None:
            self._note_refusal(device_id, *refusal)
            return
        body = await resp.text()
        self._note_refusal(device_id, SimulatorCause.REFUSED, f"it answered {resp.status}: {body[:200]}")

    def _redirect_device_to_sim(
        self, device_id: str, sim_port: int, sim_tls: bool = False
    ) -> None:
        """Record the original config and point one device at the simulator.

        ``sim_tls`` is what the simulator reported about itself, and decides
        whether an https device keeps its scheme (see _apply_sim_redirect).
        """
        dm = self.engine.devices
        self._sim_ports[device_id] = sim_port
        self._sim_tls[device_id] = sim_tls
        self._refusals.pop(device_id, None)
        driver = dm._devices.get(device_id)
        if driver:
            self._apply_sim_redirect(driver, device_id, sim_port)

    async def _reconnect_quietly(self, device_id: str) -> None:
        """Reconnect one device, logging a failure, unless it is
        :meth:`_left_undialed`."""
        if self._left_undialed(device_id):
            return
        try:
            await self.engine.devices.reconnect_device(device_id)
        except Exception as e:
            log.warning("Failed to reconnect %s to simulator: %s", device_id, e)

    async def _adopt_existing_sim(self, sim_api: str, device_id: str) -> bool:
        """Adopt an already-running instance's port after a 400 'already
        simulated' (a prior leak left it). Returns True on success."""
        import aiohttp
        try:
            async with aiohttp.ClientSession() as session:
                resp = await session.get(
                    f"{sim_api}/api/devices", timeout=aiohttp.ClientTimeout(total=5)
                )
                if resp.status != 200:
                    return False
                data = await resp.json()
            for dev in data.get("devices", []):
                if dev.get("device_id") == device_id and dev.get("port"):
                    self._redirect_device_to_sim(
                        device_id, dev["port"], bool(dev.get("tls"))
                    )
                    await self._reconnect_quietly(device_id)
                    log.info(
                        "Adopted orphaned simulator instance for %s on port %d",
                        device_id, dev["port"],
                    )
                    return True
        except Exception as e:
            log.warning("Failed to adopt existing simulator instance for %s: %s", device_id, e)
        return False

    async def _best_effort_stop(self, sim_api: str, device_id: str) -> None:
        """POST /stop to roll back a leaked instance; swallow errors."""
        import aiohttp
        try:
            async with aiohttp.ClientSession() as session:
                await session.post(
                    f"{sim_api}/api/devices/{device_id}/stop",
                    timeout=aiohttp.ClientTimeout(total=5),
                )
            log.info("Rolled back leaked simulator instance for %s", device_id)
        except Exception as e:
            log.warning("Failed to roll back simulator instance for %s: %s", device_id, e)

    def status(self) -> dict:
        """Get simulation status for the API.

        ``ui_url`` is browser-facing here, exactly as in the start response --
        this endpoint feeds the same button. Handing back the loopback address
        we poll ourselves on would send a remote browser to its own machine.
        """
        return {
            "active": self.active,
            "starting": self._run.phase is RunPhase.STARTING,
            "ui_url": _browser_ui_path() if self.active else None,
            "devices": dict(self._sim_ports),
            # Each IR device in the project, with the bridge it is simulated
            # with: the start dialog chooses them together.
            "simulated_with": simulated_with(self.engine.devices.get_device_configs()),
            "process_alive": (
                self._process is not None
                and self._process.returncode is None
            ),
        }
