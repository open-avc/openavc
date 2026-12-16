"""
OpenAVC Engine — the main runtime orchestrator.

Wires together StateStore, EventBus, DeviceManager, MacroEngine, and
the WebSocket push system. Manages the full system lifecycle:
start, stop, and hot-reload.

Runtimes it owns but does not implement, each in its own module:
``ws_hub`` (client fan-out + batched state push), ``ui_events`` (what a
panel interaction does), and ``device_config`` (what a device dials). Parts
of Engine itself live in mixins it inherits: ``engine_lifecycle`` (start and
stop, one method per stage), ``project_changes`` (how a project change is
saved, applied and announced, and its revision), ``project_reconcile`` (how
the running system follows it: the reconcile by section, the device and
plugin syncs, the device bring-up), ``project_variables`` (the ``var.*``
runtime), ``project_logins`` (the logins the project holds: who waits for
one, moving them into the login file, a plugin's own config save) and
``runtime_services`` (the ISC mesh, the mDNS advertiser, panel software
updates and the cloud agent). Loading the project, with its recovery, is
``project_recovery``. How the project's devices reach the
device manager is ``device_sync``.
"""

from __future__ import annotations

import asyncio
import functools
import hmac
import socket
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from openavc import listen
from openavc.core import panel_reach, plugin_devices
from openavc.core.panel_reach import LIVE, Interaction, PanelChoice, PanelOrigin, PanelReach
from openavc.core.device_config import resolve_device_config
from openavc.core.device_logins import (
    fill_saved_logins,
    filled_plugin_config,
)
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.help_requests import HelpRequests
from openavc.core.learned_config import LearnedConfig
from openavc.core.macro_engine import _QUEUE_MAX_WAIT_SECONDS, MacroEngine
from openavc.core.panel_code import panel_code
from openavc.core.pending_queue import ProjectQueue
from openavc.core.panel_devices import (
    ACCESS_APPROVED,
    ACCESS_OPEN,
    CLOSE_CODE_NOT_APPROVED,
    CLOSE_REASON_NOT_APPROVED,
    PanelDeviceStore,
    access_mode,
)
from openavc.core.plugin_loader import PluginLoader
from openavc.core.engine_lifecycle import EngineLifecycleMixin
from openavc.core.project_changes import (  # noqa: F401 -- ProjectRevisionConflictError is imported from here
    ProjectChangesMixin,
    ProjectRevisionConflictError,
)
from openavc.core.project_logins import ProjectLoginsMixin
from openavc.core.project_reconcile import ProjectReconcileMixin
from openavc.core.project_variables import ProjectVariablesMixin
from openavc.core.project_loader import (
    ProjectConfig,
)
from openavc.core.runtime_services import RuntimeServicesMixin
from openavc.core.script_engine import ScriptEngine
from openavc.core.state_persister import StatePersister
from openavc.core.state_store import StateStore
from openavc.core.trigger_engine import TriggerEngine
from openavc.core.ui_events import UIEventRuntime
from openavc.core.ws_hub import BUS_PUSHES, WSHub
from openavc.discovery import network_scanner
from openavc.ui.action_devices import annotate_action_devices
from openavc.ui.peer_keys import named_peer_keys
from openavc.ui.matrix_model import resolve_ui
from openavc.utils.logger import get_logger
from openavc.version import __version__

log = get_logger(__name__)


class Engine(
    EngineLifecycleMixin, ProjectChangesMixin, ProjectReconcileMixin, ProjectVariablesMixin,
    ProjectLoginsMixin, RuntimeServicesMixin,
):
    """
    Main runtime engine. Singleton per OpenAVC instance.
    Coordinates all subsystems and manages the lifecycle.
    """

    def __init__(self, project_path: str):
        from openavc.core.host_policy import HostPolicy
        self.host_policy = HostPolicy()
        self.project_path = Path(project_path)
        self.project: ProjectConfig | None = None
        # The peer keys the UI a panel receives names, and the project they
        # were worked out for (panel_peer_keys).
        self._peer_keys: frozenset[str] = frozenset()
        self._peer_keys_of: ProjectConfig | None = None
        # Resolved lazily and then held: get_or_create_instance_id() falls back
        # to a fresh ephemeral UUID when it cannot write .instance_id (a
        # read-only data dir), so calling it per request would hand out a
        # DIFFERENT id every time. Panels pin their cert trust under this id.
        self._instance_id: str | None = None

        # Core subsystems
        self.state = StateStore()
        self.events = EventBus()
        # WebSocket fan-out + batched state push (see ws_hub); broadcast_ws
        # below is the engine-wide door to it. The project names the devices
        # a panel's copy of a device error mentions.
        self.ws = WSHub(self.state, project=lambda: self.project)
        # The panels approved to run this system (core/panel_devices). Loaded
        # here, not in start(): the socket gate asks it from the first
        # handshake, and a test-built engine that never starts still has it.
        from openavc.system_config import get_data_dir
        self.panel_devices = PanelDeviceStore(get_data_dir() / "panel_devices.json")
        self.panel_devices.load()
        # The device logins saved on this system, and the start's backup flag.
        self._init_logins()
        self._panel_sweep_task: asyncio.Task | None = None
        self._os_programs_task: asyncio.Task | None = None
        # Panel interaction runtime (peer of the macro engine, see ui_events)
        self.ui_events = UIEventRuntime(self)
        from openavc.core.installed_equipment import InstalledEquipment
        self.installed_equipment = InstalledEquipment.from_environment()
        self.installed_equipment.project_provider = lambda: self.project
        self.installed_equipment.register()
        self.devices = DeviceManager(self.state, self.events)
        self.devices.installed_equipment = self.installed_equipment
        # Each device's queue of settings waiting for it is kept in the
        # project, through the change door (core/pending_queue.py).
        self.devices.keep_queue_with(ProjectQueue(self))
        # A driver reload re-adds its devices undialed and asks for a bring-up
        # round, so the simulation redirect lands before the first connect.
        self.devices.request_bringup = self._schedule_device_bringup
        self.devices.on_driver_reloaded = self._record_push_ports
        # Reconnect, or a reload of its driver, works a device whose settings
        # could not be worked out again, as the start and a save do.
        self.devices.work_out = self._work_out_device
        # "Ask for help" — raised by a macro step, never a stock control.
        self.help = HelpRequests(self)
        self.macros = MacroEngine(
            self.state, self.events, self.devices,
            broadcast_ws=self.broadcast_ws, help_requests=self.help,
            move_panels=self.move_panels,
            project_provider=lambda: self.project,
            # None before a project is loaded, so the group fan-out's
            # does-this-device-exist check stays quiet rather than calling
            # every member missing.
            project_device_ids=lambda: (
                {d.id for d in self.project.devices} if self.project else None
            ),
        )
        self.triggers = TriggerEngine(self.state, self.events, self.macros)
        self.scripts: ScriptEngine | None = None
        self.plugin_loader = self._make_plugin_loader()
        self.persister: StatePersister | None = None
        # ISC, the cloud agent, mDNS and the two updaters, all made in a start.
        self._init_runtime_services()

        # Setup-action runner (driver-declared provisioning wizards)
        from openavc.core.setup_actions import SetupActionRunner
        self.setup_actions = SetupActionRunner(self)
        # A device's instance going (removed, replaced, the stop) ends the
        # setup run holding it first (DeviceManager._retire).
        self.devices.end_setup_run = self.setup_actions.end_run
        # Commands that take or hand back a file: the files waiting on disk,
        # and Send Command's background runs of them.
        from openavc.core.command_runs import CommandRuns
        from openavc.core.file_staging import STAGING_DIRNAME, FileStaging
        self.file_staging = FileStaging(get_data_dir() / STAGING_DIRNAME)
        self.command_runs = CommandRuns(self, self.file_staging)
        # Settings the device fills in (config fields with learned_from).
        self.learned_config = LearnedConfig(self)

        self._init_simulation()

        # Wire StateStore -> EventBus
        self.state.set_event_bus(self.events)

        self._init_variable_runtime()
        # The revision, the reload lock and the bookkeeping queue.
        self._init_project_changes()

        # Event/state subscription IDs (for cleanup on stop/reload)
        self._state_sub_ids: list[str] = []
        self._event_sub_ids: list[str] = []

        # The device bring-up worker's slot and its "another round" flag.
        self._init_reconcile()

        # Tracking. The start is read from time.monotonic(), never the wall
        # clock: a computer with no battery-backed clock is set by network
        # time after boot, sometimes days away, and uptime would jump with it.
        self._start_time: float = 0
        self._running = False

        # Periodic backup
        self._periodic_backup_task: asyncio.Task | None = None
        self._dirty_since_backup: bool = False
        self._last_backup_time: float = 0

        # Cached (local_ip, hostname, all_ips) for get_status. Detection does
        # blocking adapter-enumeration / gethostname syscalls; they rarely
        # change, so compute once. Stays None until a detection finds an
        # address -- see _detect_network_info.
        self._network_info: tuple[str, str, list[str]] | None = None

    def _make_plugin_loader(self) -> PluginLoader:
        """The plugin loader, with what it asks the engine for."""
        loader = PluginLoader(
            self.state, self.events, self.macros, self.devices,
            cloud_agent_provider=lambda: self.cloud_agent,
        )
        # A plugin is handed its config with the logins saved on this system
        # filled in, and "" for one this system does not have, never the marker.
        loader.set_config_filler(
            lambda plugin_id, plugin_config: filled_plugin_config(
                plugin_id, plugin_config, self.device_logins,
            )
        )
        # A plugin's own device is a project change (core/plugin_devices.py).
        loader.set_add_device_fn(functools.partial(plugin_devices.add, self))
        # A port a device sends its updates to is not given to a plugin
        # (core/plugin_ports.py).
        loader.set_device_ports_fn(self._device_push_ports)
        return loader

    def _device_push_ports(self) -> dict[tuple[int, str], list[str]]:
        """Each port this project's devices send updates to, with the names of
        the devices on it (``core/push_ports.py``)."""
        from openavc.core import push_ports

        if self.project is None:
            return {}
        return push_ports.holders(self.project.devices, self.resolved_device_config)

    def _init_simulation(self) -> None:
        """The simulation, and what the device manager asks it: whether a
        device is connected to the simulator, the redirect on its driver, and
        the address that redirect replaced. Callables, so the device manager
        goes on knowing nothing about simulation."""
        from openavc.core.simulation import SimulationManager
        self.simulation = SimulationManager(self)
        self.devices.redirected_to_simulator = self.simulation.is_redirected
        self.devices.simulation_redirect = self.simulation.redirect_of
        self.devices.real_connection = self.simulation.real_connection_of

    def monitors(self) -> list[dict]:
        """The readings this project says matter, as plain dicts.

        One list, read by everything that needs it: the alert monitor compiles
        the ones carrying limits into rules, and the cloud manifest carries the
        whole set so the health card can draw a tile. Handed out as dicts rather
        than models so a consumer never holds a live reference into the project
        that is about to be replaced.
        """
        if not self.project:
            return []
        return [m.model_dump(mode="json") for m in self.project.monitors]

    def _apply_project_settings(self) -> None:
        """Push the project's `settings` block onto the runtime that reads it,
        and its own secrets (the mesh key) onto the log redaction.

        Called wherever `self.project` is replaced -- load, apply, and the
        rollback -- so a save or a cloud push takes effect without a restart,
        and a rollback puts the previous value back with everything else.
        """
        self._register_project_secrets()
        try:
            settings = getattr(self.project, "settings", None)
            devices = getattr(settings, "devices", None)
            self.devices.project_reconnect_interval = getattr(
                devices, "reconnect_interval_seconds", None
            )
        except Exception:
            # A project this malformed has bigger problems than its retry
            # interval; falling back to system.json is the pre-existing
            # behaviour and is always safe.
            self.devices.project_reconnect_interval = None

    def _record_push_ports(self) -> None:
        """Write the ports this project's devices push to, for the Linux host
        firewall helper (``core/push_ports.py``). Never fatal: a port left
        shut costs a device its pushes, not its connection."""
        from openavc.core import push_ports
        from openavc.system_config import get_data_dir

        if self.project is None:
            return
        try:
            push_ports.record(
                get_data_dir(),
                push_ports.collect(self.project.devices, self.resolved_device_config),
            )
        except Exception:
            log.exception("Could not record the ports devices push to")

    def resolved_device_config(self, device) -> dict:
        """The config this device actually dials — driver defaults, project
        config, and the connection table layered, with bridge/USB bindings
        resolved (``core.device_config``), and each setting the project marks
        as saved on this system filled from the login file
        (``core.device_logins``). What is handed to the device manager, and
        so to the driver; a reader that shows or sends a device's settings
        uses ``resolve_device_config``, which keeps the marker."""
        installed = self.installed_equipment.resolve(device)
        if installed is not None:
            return installed
        return fill_saved_logins(resolve_device_config(device, self.project), self.device_logins)

    def _work_out_device(self, device_id: str) -> dict:
        """One project device worked out again by its id, as the start and a
        save work each one out (``core.device_sync.work_out``): its resolved
        record, or ``UnresolvedDevice`` with why it still cannot be."""
        from openavc.core.device_errors import DeviceNotFoundError
        from openavc.core.device_sync import work_out

        devices = self.project.devices if self.project else []
        device = next((d for d in devices if d.id == device_id), None)
        if device is None:
            raise DeviceNotFoundError(f"Device '{device_id}' not found")
        return work_out(device, self.resolved_device_config)

    # --- UI Event Handling ---

    async def handle_ui_event(
        self, event_type: str, element_id: str, data: dict[str, Any] | None = None,
        run: Interaction = LIVE,
    ) -> list[dict[str, Any]]:
        """Handle a UI event from a connected panel — the door every panel
        interaction comes through (WS handler, cloud UI tools). The binding
        runtime itself lives in ``core.ui_events``.

        Returns what the interaction dispatched, which the panel path ignores
        and ``simulate_ui_action`` reports. ``run`` says whether it is a dry
        run, which resolves the same actions and reports them without any of
        the effects — for a caller checking a control rather than operating
        one — and the panel it came from (``pressed_panel``), for an action
        or a macro that moves the panel that was pressed."""
        return await self.ui_events.handle(event_type, element_id, data, run)

    def pressed_panel(self, connection: Any) -> PanelOrigin:
        """The panel on this WebSocket, as a step that moves the panel that was
        pressed finds it again (``core/panel_reach``): read when it presses,
        so a tablet that reconnects before the move is still the one."""
        return panel_reach.origin_of(self.ws, connection)

    def panel_definition_frame(self) -> dict[str, Any]:
        """THE ``ui.definition`` frame, sent to a client as it connects and to
        every panel when what it carries changes: the UI as a renderer receives
        it (``panel_ui``), the longest a macro start queued behind a running
        run waits before it is dropped, and which panel code this server
        serves. A panel holds a press as its own until the press's run starts
        and ends, and lets a start that never comes go after that wait, read
        from here rather than kept as its own number. A panel that reconnects
        to other panel code than it runs loads its page again
        (``core/panel_code.py``)."""
        return {
            "type": "ui.definition",
            "ui": self.panel_ui(),
            "macro_queue_max_wait_seconds": _QUEUE_MAX_WAIT_SECONDS,
            "panel_code": panel_code(),
        }

    def panel_ui(self) -> dict[str, Any]:
        """The UI definition as a RENDERER must receive it, not as it is stored.

        The one difference is the matrix: a matrix's sources and destinations are
        authored as a terse generator and drawn as two lists, and that expansion
        happens here rather than in the renderer (matrix plan D6). The panel and
        the Builder canvas are the same renderer in two places, so a copy each
        would be two copies of the same translation, drifting.

        ``/api/project`` deliberately does NOT go through this: it is what the
        Builder edits and saves back, and resolving there would materialise
        somebody's `count: 128` into 128 rows on their next save.

        Two resolutions now, on the same reasoning. The second stamps each
        element with the devices its ``do`` actions can reach
        (``ui/action_devices.py``), which is how the panel marks a control that
        will be refused on press. It needs the project's macros and groups —
        a press runs a macro, which commands a group — so the renderer could
        not work it out from the page it is given even if we wanted it to.

        **The panel lock PIN is not in what comes back.** A panel client holds
        no programmer credential (the panel gate admits it, and in open mode
        that is anyone on the LAN), so everything this returns reaches every
        panel the gate admits — and this is the payload the lock screen used to
        be handed the code it was checking in. It leaves as ``lock_enabled``,
        and the attempt goes to ``POST /api/panel/unlock``.
        """
        if not self.project:
            return {}
        ui = resolve_ui(self.project.ui.model_dump(mode="json"))
        settings = ui.get("settings")
        if isinstance(settings, dict):
            settings["lock_enabled"] = bool(settings.pop("lock_code", ""))
        return annotate_action_devices(
            ui,
            [m.model_dump(mode="json") for m in self.project.macros],
            [g.model_dump(mode="json") for g in self.project.device_groups],
            # Which commands go out with the device offline (the press marks);
            # without a device manager every command needs a connection.
            works_offline=(
                self.devices.command_works_offline
                if getattr(self, "devices", None) is not None else None
            ),
        )

    def panel_peer_keys(self) -> frozenset[str]:
        """The linked systems' keys (``isc.``) the UI a panel receives names
        (``ui/peer_keys.py``): all of a peer's state a room panel is sent.
        Worked out once for each project the engine runs, so the hub can ask
        it for every change it sends."""
        if self._peer_keys_of is not self.project:
            self._peer_keys = named_peer_keys(self.panel_ui()) if self.project else frozenset()
            self._peer_keys_of = self.project
        return self._peer_keys

    def forget_panel_peer_keys(self) -> None:
        """Work ``panel_peer_keys`` out again at its next ask: the UI a panel
        receives changed."""
        self._peer_keys = frozenset()
        self._peer_keys_of = None

    def panel_lock_accepts(self, code: str) -> bool:
        """Whether ``code`` is this project's panel lock PIN.

        The server checks it because the server is the only side that can:
        a panel holds no programmer credential, so handing it the PIN to
        compare against published the PIN to every admitted panel, and the
        "lock" was a
        courtesy the same server had already given away. Constant-time, which
        costs nothing on a six-digit string and means a wrong PIN takes the
        same time whatever it got right.

        A project with no PIN set accepts nothing rather than everything — the
        panel never puts the screen up in that case, so an attempt arriving
        anyway is not a person who left the field blank.

        Both sides are encoded before the comparison, for the reason
        ``api/auth.py``'s username check is: ``compare_digest`` raises on two
        ``str`` arguments that are not both ASCII. The schema holds a PIN to
        the digits 0 to 9 and the unlock route an attempt the same way
        (``project_loader.PanelPin``), but this is a method anything can call,
        and an attempt with an accent in it would answer with a 500.
        """
        if not self.project:
            return False
        expected = self.project.ui.settings.lock_code or ""
        if not expected:
            return False
        return hmac.compare_digest(
            str(code or "").encode("utf-8"), expected.encode("utf-8")
        )

    def _load_project_safe(self) -> ProjectConfig:
        """project.avc, or what stands in for it when a replace was cut off
        or the file is missing or cannot be read, in the order
        ``project_recovery.load_or_recover`` keeps, with the record a
        recovery leaves."""
        from openavc.core import project_recovery

        return project_recovery.load_or_recover(self.project_path)

    def _load_project_drivers(self) -> None:
        """Reload drivers from the global driver_repo/ directory.

        Called after project load to pick up any drivers installed after
        the initial startup load.
        """
        from openavc.drivers.driver_loader import load_all_drivers
        from openavc.system_config import DRIVER_REPO_DIR

        driver_repo = DRIVER_REPO_DIR
        if driver_repo.exists():
            loaded = load_all_drivers([driver_repo])
            if loaded:
                log.info(f"Loaded {loaded} driver(s) from {driver_repo}")

    # --- WebSocket Management ---

    async def broadcast_ws(self, message: dict[str, Any]) -> None:
        """Send a message to the connected WS clients its type reaches.

        The engine-wide broadcast door — macros, triggers, discovery, and the
        REST routes all send through here. Delivery, per-client
        queues, and namespace filtering live in ``core.ws_hub``, and so does
        who receives each message type (``MESSAGE_AUDIENCE``).
        """
        await self.ws.broadcast(message)

    async def move_panels(
        self, message: dict[str, Any], choice: PanelChoice, origin: PanelOrigin | None,
    ) -> int | None:
        """Send a page move or a sub-page switch to the panels a step or a
        control's action names (``core/panel_reach``): every one, the panel
        that was pressed (``origin``), or the panels named. How many it
        reached, or None for every one."""
        reach = PanelReach(self.ws, getattr(self, "panel_devices", None))
        return await reach.move(message, choice, origin)

    # --- Panel access ---

    async def panel_access_changed(self) -> None:
        """Apply a saved ``panels.access``, or a saved list of the system's
        own names (``network.host_names``), to the live sockets.

        Every panel socket that was admitted only because the mode was open,
        and that the open mode no longer covers, is closed (with 4010, so the
        page shows the waiting screen and checks in): all of them on a switch
        to approved, and those opened at a name taken off the list while the
        mode stays open (``api/panel_access.open_to``). A socket admitted by a
        credential, the box's own screen, a tunnel or an approved cookie
        stays up. Switching to open changes nothing for connected clients.
        With the mode open, a waiting request opened at a name that is now one
        of the system's own is ended, since that panel is let in at its next
        check-in. Programmer clients are told either way, so the Panels card
        and the request notice can redraw.
        """
        from openavc.api.panel_access import open_to
        from openavc.system_config import get_system_config

        config = get_system_config()
        mode = access_mode()
        closed = await self.ws.close_clients(
            admitted_by="open",
            keep=open_to,
            code=CLOSE_CODE_NOT_APPROVED,
            reason=CLOSE_REASON_NOT_APPROVED,
        )
        if closed:
            log.info(f"{closed} panel socket(s) the open mode no longer covers sent to the waiting screen")
        if mode == ACCESS_OPEN:
            await self._end_requests_at_own_names()
        if mode == ACCESS_APPROVED:
            # The one-time notice that a system updated with its panels
            # connected is still open has nothing left to say.
            if config.get("panels", "upgrade_notice", False):
                config.set("panels", "upgrade_notice", False)
                config.save()
        await self.ws.broadcast({
            "type": "panel.devices.changed",
            "reason": "access_changed",
            "access": mode,
            "upgrade_notice": bool(config.get("panels", "upgrade_notice", False)),
        })

    async def _end_requests_at_own_names(self) -> None:
        """End each waiting panel request opened at a name that is now one of
        the system's own (``PanelDeviceStore.drop_opened_at``): with the mode
        open that panel is let in at its next check-in. Programmer clients are
        told each one expired, so the notice and the Panels card drop it."""
        from openavc.utils.system_names import is_own_name

        for device in self.panel_devices.drop_opened_at(is_own_name):
            await self.ws.broadcast(
                {"type": "panel.devices.changed", "reason": "expired", "device": device.public()},
            )

    async def _retry_client_missing_devices(self) -> None:
        """Reconnect every device that stopped retrying because a program it
        needs was missing, now that the program is installed."""
        for item in self.devices.list_devices():
            device_id = item["id"]
            if self.state.get(f"device.{device_id}.offline_reason") != "client_missing":
                continue
            try:
                await self.devices.reconnect_device(device_id)
            except Exception:
                log.exception("[%s] Reconnect after installing the SSH client failed", device_id)

    async def _panel_devices_sweep_loop(self) -> None:
        """Drop pending and denied panel records past their time, and tell
        the Programmer, so the list stays honest without a check-in."""
        try:
            while True:
                await asyncio.sleep(60)
                for device in self.panel_devices.expire():
                    await self.ws.broadcast(
                        {"type": "panel.devices.changed", "reason": "expired",
                         "device": device.public()},
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Panel device sweep stopped")

    def _bridge_events_to_ws(self) -> None:
        """Subscribe a forwarder to each engine event the WebSocket clients
        are pushed (``core.ws_hub.BUS_PUSHES``: the bus pattern and the type
        it is pushed as). Once, at a start, after everything that raises them
        exists. Who each reaches is its type's row in ``MESSAGE_AUDIENCE``."""
        for pattern, msg_type in BUS_PUSHES.items():
            self._event_sub_ids.append(self.events.on(pattern, self._pusher(msg_type)))

    def _pusher(self, msg_type: str) -> Callable[[str, Any], Awaitable[None]]:
        """The bus handler that pushes an event as a ``msg_type`` message,
        its payload the message's fields."""
        async def push(event: str, payload: dict[str, Any] | None) -> None:
            await self.broadcast_ws({"type": msg_type, **(payload or {})})
        return push

    # --- Periodic backup ---

    _PERIODIC_BACKUP_INTERVAL = 1800  # 30 minutes

    async def _periodic_backup_loop(self) -> None:
        """Create an auto-backup every 30 minutes if the project has changed."""
        try:
            while True:
                await asyncio.sleep(60)  # Check every 60 seconds
                if not self._dirty_since_backup:
                    continue
                if self._last_backup_time and (time.time() - self._last_backup_time < self._PERIODIC_BACKUP_INTERVAL):
                    continue
                await self._take_periodic_backup()
        except asyncio.CancelledError:
            pass

    async def _take_periodic_backup(self) -> None:
        """The auto-backup, read as one project (``read_project_files``). A
        failed one waits the interval like a taken one, and the project stays
        due for the next."""
        from openavc.core.backup_manager import KIND_AUTO, capture

        self._last_backup_time = time.time()
        try:
            await self.read_project_files(lambda: capture(self.project_path, "Auto-backup", kind=KIND_AUTO))
            self._dirty_since_backup = False
        except Exception:
            log.debug("Periodic backup failed", exc_info=True)

    # --- Status ---

    def _detect_network_info(self) -> tuple[str, str, list[str]]:
        """Return ``(local_ip, hostname, all_ips)``, cached after the first call.

        ``all_ips`` is every reachable IPv4 leg of this host, best guess first,
        and ``local_ip`` is that top pick — a multi-homed controller has no
        single right answer, so the setup screen shows the whole list. Both
        syscall paths block the event loop and the values rarely change over a
        process's lifetime, hence the cache.

        A detection that found nothing is NOT cached. Finding nothing means
        the host had no address at the moment we looked, which is what a
        server started before its adapter comes up sees — at boot, or ahead
        of DHCP. Caching that answer pinned ``local_ip`` to 127.0.0.1 for the
        life of the process, and the Dashboard then published loopback as the
        address to type at a panel. Re-detecting costs one adapter
        enumeration and a routeless UDP connect, and only on a host that
        still has no address.
        """
        if self._network_info is not None:
            return self._network_info
        all_ips = network_scanner.get_ranked_interface_ips()
        local_ip = all_ips[0] if all_ips else "127.0.0.1"
        try:
            hostname = socket.gethostname()
        except OSError:
            hostname = ""
        info = (local_ip, hostname, all_ips)
        if all_ips:
            self._network_info = info
        return info

    def refresh_network_info(self) -> tuple[str, str, list[str]]:
        """Re-detect (and re-cache) the local addresses and hostname.

        Blocking — call off-loop. The setup screen polls through this so a
        device that boots before its network is up shows its address as soon
        as the cable goes in, instead of serving the stale startup cache.
        """
        self._network_info = None
        return self._detect_network_info()

    @property
    def instance_id(self) -> str:
        """This instance's persistent UUID, resolved once per process.

        The same id the mDNS advertiser puts in its ``id`` TXT field and ISC
        identifies this peer by, so a panel that found us by QR or manual IP
        gets the identifier a panel that found us by mDNS already had.
        """
        if self._instance_id is None:
            from openavc.core.isc import get_or_create_instance_id

            self._instance_id = get_or_create_instance_id(self.project_path)
        return self._instance_id

    def get_status(self, include_sensitive: bool = True) -> dict[str, Any]:
        """Return system status info.

        ``include_sensitive`` gates host/network identifiers (hostname, local
        IP, bind address). The open, unauthenticated ``/api/status`` route
        passes ``False`` for anonymous callers so a claimed instance doesn't
        disclose LAN reconnaissance details; authenticated callers (the IDE,
        which needs them to build panel access URLs) get the full set.
        """
        uptime = time.monotonic() - self._start_time if self._start_time else 0
        # Where this server is listening; a setting saved since the start
        # moves it at the restart.
        serving = listen.running()

        status = {
            "status": "running" if self._running else "stopped",
            "version": __version__,
            "uptime_seconds": round(uptime, 1),
            "project_name": (
                self.project.project.name if self.project else "No project"
            ),
            "device_count": len(self.devices.list_devices()),
            "macro_count": len(self.macros._macros),
            "script_handlers": (
                self.scripts.handler_count() if self.scripts else 0
            ),
            "ws_clients": self.ws.client_count,
            "isc_enabled": self.isc is not None,
            "cloud_enabled": self.cloud_agent is not None,
            "http_port": serving.http_port,
            "port80_active": serving.port80,
            # Not gated with the host/network identifiers below: this is not a
            # LAN-reconnaissance detail, it is already broadcast to the whole
            # LAN in the mDNS TXT record, and a panel paired by QR or manual IP
            # has no other way to learn it. The panel app keys its pinned
            # server cert on it so the pin survives a DHCP address change.
            "instance_id": self.instance_id,
        }
        if include_sensitive:
            local_ip, hostname, all_ips = self._detect_network_info()
            # Who can connect (openavc/listen.py). With one adapter chosen,
            # only its addresses are offered as somewhere to open the panel,
            # and none while it is missing.
            plan = serving.plan
            if plan.mode == listen.MODE_ADAPTER:
                all_ips = listen.adapter_addresses(plan, all_ips)
                local_ip = all_ips[0] if all_ips else listen.LOOPBACK
            status["hostname"] = hostname
            status["local_ip"] = local_ip
            status["local_ips"] = all_ips
            status["bind_address"] = plan.legacy_bind
            status["listen"] = serving.to_dict()
        if self.isc:
            status["isc_peers"] = sum(
                1 for p in self.isc._peers.values() if p.connected
            )
        if self.cloud_agent:
            status["cloud_connected"] = self.cloud_agent._connected
        return status
