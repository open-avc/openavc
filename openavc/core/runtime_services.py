"""The services that run beside the project: the ISC mesh, the mDNS
advertiser, the cloud agent, the update manager and panel software updates.
Each slot is declared in ``_init_runtime_services``, started once in a start
and stopped here (core/engine_lifecycle.py names when in each direction), and
the ISC mesh and the advertiser follow a settings change without a restart
(``reconcile_runtime_services``, which ``PATCH /system/config`` calls; a
project edit that touches ISC reloads it through the reconcile).

Every one isolates its own failure: a service that cannot start is logged and
left as ``None``, and the engine runs on without it. Each start answers False
when it failed, so the start can keep it on the run-state record
(core/engine_lifecycle.py); a reconcile, which starts one again later, reads
only the slot. A stop here may raise: the
engine's stop runs each as a stage of its own (core/stop_stages.py), and a
reconcile that stops one wants to know. The two updaters start
after the cloud agent, so a running agent is handed each as it starts, through
its doors (``hand_update_manager``, ``hand_panel_software``); a system paired
while running hands them over when the agent is built. The ISC and advertise
switches are read from the system config live, never an import-time copy, so a
toggle is honored on the next reconcile; the cloud agent's pairing, and the
advertiser's ports and TLS, come from the ``openavc.config`` mirror. ISC runs
behind two switches, the system's and the project's, and ``isc_gates`` is the
one place both are read (``/api/isc/status`` asks it which one is down).

THE record of how a service is (:class:`ServiceRecord`):
``system.service.<name>.state``, ``.reason`` and ``.since``, one per name in
``SERVICES``, kept in ``service_records``. Its states are the supervisor's
three (core/supervision.py: running, retrying, given up), which the service
itself tells it while it runs (the ISC mesh, made from every peer's
supervisor; the announcement; the cloud agent; its certificate; the update
checks; panel software updates), and the two only a start knows, which the
starts and stops here write: off (switched off, nothing to do on this system,
or stopped; ISC's says why when the project asks for it and the whole system
has it switched off, ``ISC_OFF_FOR_THE_SYSTEM``) and failed to start, with the
sentence ``DID_NOT_START`` gives it, the same one the start's record keeps
(core/engine_lifecycle.py). The
cloud agent's and its certificate's are told through the agent they belong
to (``_cloud_told``), so an agent that has been let go says nothing more.

THE one update manager (``update_manager``): built here once, at the start,
and the IDE's Updates page (api/routes/updates.py) and the cloud agent both
use that one; neither builds its own. A build that failed is tried again on
a supervisor (``UPDATES_RETRY``) until it works, its record reading failed to
start meanwhile; a manager built before its automatic checks failed to start
is kept and handed on, and only the checks are tried again. Panel software
updates, which download through the manager, start once a retry built it.
The other build is the automatic rollback's (updater/rollback.py
``settle_before_rollback``), before an engine runs, for what the build
settles. How a start judged the last update (updater/rollback.py, once the
start has run) is that start's own: a later retry does not change it.

Mixed into Engine (core/engine.py). Logs under the engine's name.
"""

from __future__ import annotations

import asyncio
import functools
from datetime import datetime, timezone
from typing import Any, Callable

from openavc import config, listen
from openavc.core.device_logins import saved_isc_key
from openavc.core.supervision import (
    GIVEN_UP, RETRYING, RUNNING, Fault, Schedule, Supervisor, stopped_until_restart,
)
from openavc.utils.background import in_background
from openavc.utils.logger import get_logger
from openavc.version import __version__

log = get_logger("openavc.core.engine")

#: The services beside the project, each by the name the start's record
#: gives it (core/engine_lifecycle.py), and the trusted certificate, which
#: the cloud agent runs.
SERVICES = (
    "isc", "mdns_announcement", "cloud_agent", "cloud_certificate",
    "update_checks", "panel_software",
)

#: A service's start did not finish; its reason says why.
FAILED_TO_START = "failed_to_start"
#: A service that is switched off, or has nothing to do on this system.
OFF = "off"
#: Every state a service's record can hold.
SERVICE_STATES = (RUNNING, RETRYING, GIVEN_UP, FAILED_TO_START, OFF)

#: What a service whose start failed says, by its name: its record's reason,
#: and the sentence the start's record keeps for it (core/engine_lifecycle.py).
DID_NOT_START = {
    "isc": (
        "Inter-System Communication did not start, so this system is not sharing "
        "state or commands with other OpenAVC systems. Check the server log for "
        "the reason."
    ),
    "mdns_announcement": (
        "This server is not announcing itself on the network, so panels and the "
        "panel app cannot find it by searching. Check the server log for the reason."
    ),
    "cloud_agent": (
        "The connection to OpenAVC Cloud did not start, so this system cannot be "
        "reached or managed from the cloud. Check the server log for the reason."
    ),
    "update_checks": (
        "The update checks did not start, so this server does not look for "
        "updates. Check the server log for the reason."
    ),
    "panel_software": "Panel software updates did not start. Check the server log for the reason.",
}

#: What the Updates page is answered while there is no update manager: its
#: build failed, and is being tried again.
UPDATES_DID_NOT_START = (
    "Updates did not start on this system, so it cannot check for, install or "
    "roll back an update. It keeps trying to start them; check the server log "
    "for the reason."
)

#: The wait before the engine tries again to start the update manager when
#: it could not: a minute, doubling to an hour, then hourly for as long as it
#: fails, since what fails it (a file in the data folder it cannot read, a
#: setting it cannot use) waits on a person. No jitter: nothing but this
#: computer waits on it.
UPDATES_RETRY = Schedule(first=60, factor=2, cap=3600)

#: Why Inter-System is off when the project asks for it and the whole system
#: has it switched off: its record's reason, and /api/isc/status's
#: (api/routes/isc.py).
ISC_OFF_FOR_THE_SYSTEM = (
    "Inter-System Communication is switched off for this whole system in "
    "system.json (isc.enabled), so it will not start whatever a project asks "
    "for. Turn it back on there."
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ServiceRecord:
    """How one service beside the project is, as state keys:
    ``system.service.<name>.state`` (one of ``SERVICE_STATES``), ``.reason``
    (why it is not running, for whoever reads it; empty while it runs) and
    ``.since`` (when the state last changed, ISO 8601 UTC; a new reason in
    the same state keeps it). Its ``mark`` fits a supervisor's ``tell``."""

    def __init__(self, state: Any, name: str) -> None:
        if name not in SERVICES:
            raise ValueError(f"no service is named {name!r}")
        self._state = state
        self.name = name
        self.prefix = f"system.service.{name}"

    def mark(self, state: str, reason: str = "") -> None:
        """Write ``state`` and ``reason``; ``since`` moves only when the
        state does."""
        if state not in SERVICE_STATES:
            raise ValueError(f"{state!r} is not a service state")
        if self._state.get(f"{self.prefix}.state") != state:
            self._state.set(f"{self.prefix}.since", _now_iso(), source="services")
        self._state.set(f"{self.prefix}.reason", reason, source="services")
        self._state.set(f"{self.prefix}.state", state, source="services")


def _plug_in_isc(manager) -> None:
    """Hand ``manager`` (or ``None``) to the two places that reach the mesh:
    the ISC WebSocket endpoint and the script API's ``isc`` proxy."""
    from openavc.api.isc_ws import set_isc_manager
    from openavc.core.script_api import isc as isc_proxy

    set_isc_manager(manager)
    isc_proxy._bind(manager)


class RuntimeServicesMixin:
    """Starting, reconciling and stopping the services beside the project."""

    def _init_runtime_services(self) -> None:
        self.isc = None  # ISCManager, when both switches are on
        self.cloud_agent = None  # CloudAgent, when the system is paired
        self.mdns_advertiser = None  # MDNSAdvertiser, when advertise is on
        # UpdateManager and PanelSoftwareUpdates, both made in a start.
        self.update_manager = self.panel_software = None
        # The update manager's start tried again, while it has not worked.
        self._updates_retry: asyncio.Task | None = None
        # THE record of how each service is, by its name (ServiceRecord).
        self.service_records = {name: ServiceRecord(self.state, name) for name in SERVICES}

    def _mark(self, name: str, state: str, reason: str = "") -> None:
        self.service_records[name].mark(state, reason)

    def _isc_off(self) -> None:
        """ISC's record reads off, saying why when the project asks for it and
        the whole system has it switched off (ISC_OFF_FOR_THE_SYSTEM)."""
        system_enabled, project_enabled = self.isc_gates()
        asked_for = project_enabled and not system_enabled
        self._mark("isc", OFF, ISC_OFF_FOR_THE_SYSTEM if asked_for else "")

    def _did_not_start(self, name: str) -> bool:
        """``name``'s start failed: its record says so in DID_NOT_START's
        words, and the start is answered False."""
        self._mark(name, FAILED_TO_START, DID_NOT_START[name])
        return False

    async def _start_network_services(self) -> tuple[str, ...]:
        """Inter-System Communication, the mDNS advertisement, then the cloud
        agent. Answers which of them failed to start: ``isc``,
        ``mdns_announcement``, ``cloud_agent``."""
        failed = []
        if await self._start_isc() is False:
            failed.append("isc")
        if await self._start_mdns_advertiser() is False:
            failed.append("mdns_announcement")
        from openavc.utils.log_redaction import register_system_secrets
        # The masking learns this system's own secrets, the pairing's key
        # among them, before the agent that presents it starts.
        register_system_secrets()
        if await self._start_cloud_agent() is False:
            failed.append("cloud_agent")
        return tuple(failed)

    def isc_gates(self) -> tuple[bool, bool]:
        """The two switches ISC runs behind: (system config, this project).

        Two gates for one feature is an afternoon lost unless something can say
        WHICH one is down — `/api/isc/status` asks here for exactly that. The
        system-config value is read live rather than from an import-time
        constant, so a `PATCH /system/config` toggle is honored on a reconcile
        without a restart.
        """
        from openavc.system_config import get_system_config
        system_enabled = bool(get_system_config().get("isc", "enabled", True))
        project_enabled = bool(self.project and self.project.isc.enabled)
        return system_enabled, project_enabled

    async def _start_isc(self) -> bool:
        """Initialize ISC if enabled in both system config and project.
        False when it failed to start."""
        system_enabled, project_enabled = self.isc_gates()
        # project_enabled is False with no project loaded (isc_gates).
        if not (system_enabled and project_enabled):
            self._isc_off()
            return True
        try:
            from openavc.core.isc import ISCManager
            instance_id = self.instance_id
            instance_name = self.project.project.name
            self.isc = ISCManager(
                state=self.state,
                events=self.events,
                devices=self.devices,
                shared_state_patterns=self.project.isc.shared_state,
                auth_key=saved_isc_key(self.project, self.device_logins),
                instance_id=instance_id,
                instance_name=instance_name,
                http_port=listen.running().http_port,
                manual_peers=self.project.isc.peers,
                allowed_remote_commands=self.project.isc.allowed_remote_commands,
                tell=self.service_records["isc"].mark,
            )
            await self.isc.start()
            _plug_in_isc(self.isc)
        except Exception:  # Catch-all: isolates ISC subsystem errors from core startup
            log.exception("ISC: Failed to start — continuing without ISC")
            await self._drop_isc_part_started()
            return self._did_not_start("isc")
        return True

    async def _drop_isc_part_started(self) -> None:
        """An ISC whose start failed part way: what it did start (its beacon,
        its port, its subscriptions) is stopped, so the one a corrected
        project starts is the only one."""
        isc, self.isc = self.isc, None
        if isc is None:
            return
        try:
            await isc.stop()
        except Exception:
            log.exception("ISC: what had started could not be stopped")

    async def _reload_isc(self) -> None:
        """Reload ISC configuration after project change."""
        if not self.project:
            return
        system_enabled, project_enabled = self.isc_gates()
        isc_should_run = system_enabled and project_enabled
        if self.isc and isc_should_run:
            await self._hand_isc_settings()
        elif self.isc:
            # ISC was running but project disabled it
            await self._stop_isc()
        elif isc_should_run:
            # ISC was off but project enabled it
            await self._start_isc()
        else:
            # Still off; whether the project asks for it may have changed.
            self._isc_off()

    async def _hand_isc_settings(self) -> None:
        """The running mesh, handed the project's edited settings."""
        await self.isc.reload(
            shared_state_patterns=self.project.isc.shared_state,
            auth_key=saved_isc_key(self.project, self.device_logins),
            manual_peers=self.project.isc.peers,
            allowed_remote_commands=self.project.isc.allowed_remote_commands,
        )

    async def _stop_isc(self) -> None:
        await self.isc.stop()
        self.isc = None
        self._isc_off()
        # The script API's proxy is unplugged too. Otherwise scripts calling
        # isc.send_to() / isc.broadcast() reach the stopped manager and
        # surface a misleading ConnectionError instead of the intended
        # "ISC not enabled" RuntimeError.
        _plug_in_isc(None)

    async def _start_mdns_advertiser(self) -> bool:
        """Start mDNS service advertisement if enabled in system config.
        False when it failed to start."""
        # Live system-config read (not an import-time constant) so a PATCH
        # /system/config toggle is honored on reconcile.
        if not self._mdns_wanted():
            self._mark("mdns_announcement", OFF)
            return True
        try:
            from openavc.discovery.mdns_advertiser import MDNSAdvertiser

            # Announce where this server is listening, and only where
            # panels can connect: on the chosen adapter alone, or every
            # adapter for any network.
            serving = listen.running()
            plan = serving.plan
            instance_id = self.instance_id
            self.mdns_advertiser = MDNSAdvertiser(
                instance_name=self.project.project.name,
                instance_id=instance_id,
                http_port=serving.http_port,
                version=__version__,
                tls_enabled=serving.tls_enabled,
                tls_port=serving.tls_port,
                interface_ips=(
                    listen.adapter_addresses(plan)
                    if plan.mode == listen.MODE_ADAPTER
                    else None
                ),
                tell=self.service_records["mdns_announcement"].mark,
            )
            await self.mdns_advertiser.start()
        except Exception:
            log.exception("mDNS advertiser: failed to start — continuing without advertisement")
            self.mdns_advertiser = None
            return self._did_not_start("mdns_announcement")
        return True

    def _mdns_wanted(self) -> bool:
        """Advertise is on, and something on the network can connect: with
        this computer only (or a chosen adapter that is missing) there is
        nothing to announce."""
        from openavc.system_config import get_system_config

        if not get_system_config().get("discovery", "advertise", True):
            return False
        return not listen.running().plan.local_only

    async def _reconcile_mdns(self) -> None:
        """Start or stop the mDNS advertiser to match the live system config."""
        should_run = self._mdns_wanted()
        if should_run and not self.mdns_advertiser:
            await self._start_mdns_advertiser()
        elif not should_run:
            await self._stop_mdns_advertiser()

    async def _stop_mdns_advertiser(self) -> None:
        if self.mdns_advertiser:
            await self.mdns_advertiser.stop()
            self.mdns_advertiser = None
        self._mark("mdns_announcement", OFF)

    async def reconcile_runtime_services(self) -> None:
        """Re-evaluate ISC and mDNS advertisement against the live system
        config so a ``PATCH /system/config`` toggle takes effect without a
        restart. Safe to call when nothing changed (each branch is a no-op if
        the subsystem already matches the desired state)."""
        await self._reload_isc()
        await self._reconcile_mdns()

    async def _start_panel_software(self) -> bool:
        """Panel software updates on appliance hardware, once the update
        manager is up: they download through it. Says and does nothing on a
        system whose device supervisor has not declared itself. False when
        it failed to start."""
        if self.update_manager is None:
            self._mark("panel_software", OFF)
            return True
        try:
            from openavc.updater.panel_software import PanelSoftwareUpdates
            self.panel_software = PanelSoftwareUpdates(
                self.state, self.update_manager,
                display_settings=lambda: getattr(
                    getattr(self.project, "settings", None), "display", None
                ),
                tell=self.service_records["panel_software"].mark,
            )
            await self.panel_software.start()
            self.update_manager.check_panel_software = self.panel_software.check
            if self.cloud_agent is not None:
                self.cloud_agent.hand_panel_software(self.panel_software)
        except Exception:
            log.exception("Panel software updates failed to start — continuing without them")
            self.panel_software = None
            return self._did_not_start("panel_software")
        return True

    async def _stop_panel_software(self) -> None:
        if self.panel_software:
            await self.panel_software.stop()
        self._mark("panel_software", OFF)

    async def _start_update_manager(self) -> bool:
        """Build THE update manager, hand it to a running cloud agent and
        start its automatic checks. False when that failed: its record says
        failed to start, and the supervisor tries again until it works
        (``_retry_update_manager``)."""
        if await self._try_update_manager():
            return True
        self._updates_retry = in_background(
            self._retry_update_manager(), log, "Trying the update manager's start again failed",
            then=stopped_until_restart(self.service_records["update_checks"].mark),
        )
        return self._did_not_start("update_checks")

    async def _try_update_manager(self) -> bool:
        """One try: build the manager when there is none yet and hand it to
        a running cloud agent, then start its automatic checks. False when
        either raised; a manager built before its checks failed is kept."""
        try:
            if self.update_manager is None:
                from openavc.updater.manager import UpdateManager
                self.update_manager = UpdateManager(
                    state_store=self.state, tell=self.service_records["update_checks"].mark,
                )
                self.update_manager.back_up_between_project_changes(self.read_project_files)
                if self.cloud_agent is not None:
                    await self.cloud_agent.hand_update_manager(self.update_manager)
            await self.update_manager.start_auto_check()
        except Exception:
            log.exception("Update manager failed to start — will try again")
            return False
        return True

    async def _retry_update_manager(self) -> None:
        """Try the update manager's start again on a supervisor until it
        works: every failure is waited out, never given up on. Nobody is told
        while it waits, so the record keeps saying failed to start; once the
        manager is built, panel software updates start, which waited on it."""
        supervisor = Supervisor(UPDATES_RETRY)
        while True:
            # The try before this one (the start's, or the last here) failed.
            await asyncio.sleep(supervisor.failed(Fault.TRANSIENT))
            had_one = self.update_manager is not None
            if await self._try_update_manager():
                supervisor.succeeded()
                if not had_one:
                    await self._start_panel_software()
                return

    async def _stop_update_manager(self) -> None:
        retry, self._updates_retry = self._updates_retry, None
        if retry is not None and not retry.done():
            retry.cancel()
            try:
                await retry
            except asyncio.CancelledError:
                pass
        if self.update_manager:
            await self.update_manager.stop_auto_check()
        self._mark("update_checks", OFF)

    def _cloud_command_handler(self):
        """The cloud agent's command handler, with the engine for the logins
        a backup or push carries and whole backups of the project. At startup
        both updaters are still None here and are handed over when they
        start; a system paired while running has them already."""
        from openavc.cloud.command_handler import CommandHandler
        from openavc.cloud.whole_copy import WholeCopies
        from openavc.cloud.template_deploy import TemplateDeploys
        from openavc.cloud.whole_restore import WholeRestores

        handler = CommandHandler(
            self.cloud_agent, self.devices, self.events,
            apply_fn=self.replace_project,
            read_fn=self.read_saved_project,
            update_manager=self.update_manager,
            project_path=self.project_path,
            panel_software=self.panel_software,
        )
        handler.logins = self
        handler.whole_copies = WholeCopies(lambda: self.project_path.parent)
        handler.whole_restores = WholeRestores(self, handler.whole_copies)
        handler.template_deploys = TemplateDeploys(self, handler.whole_copies)
        return handler

    async def _start_cloud_agent(self) -> bool:
        """Start the cloud agent from the pairing this system holds
        (cloud/config's ``pairing_to_start``), when it holds one. False when
        it failed to start."""
        from openavc.cloud.config import pairing_to_start

        pairing = pairing_to_start()
        if pairing is None:
            self._no_cloud()
            return True
        try:
            from openavc.cloud.agent import CloudAgent
            from openavc.cloud.heartbeat import HeartbeatCollector
            from openavc.cloud.state_relay import StateRelay
            from openavc.cloud.alert_monitor import AlertMonitor
            from openavc.cloud.tunnel import TunnelHandler

            cloud_config = {
                "endpoint": pairing.endpoint,
                "system_key": pairing.system_key,
                "system_id": pairing.system_id,
                "heartbeat_interval": config.CLOUD_HEARTBEAT_INTERVAL,
                "state_batch_interval": config.CLOUD_STATE_BATCH_INTERVAL,
            }

            self.cloud_agent = agent = CloudAgent(self.state, self.events, self.devices, cloud_config)
            agent.set_service_record(self._cloud_told(agent))

            # Wire subsystems
            heartbeat = HeartbeatCollector(
                self.state, self.devices,
                ws_client_count_fn=lambda: self.ws.client_count,
                # The same clock `/api/status` reports uptime from, so the
                # portal and the instance cannot disagree about how long this
                # room has been up.
                start_time=self._start_time,
            )
            self.cloud_agent.set_heartbeat_collector(heartbeat)

            relay = StateRelay(self.cloud_agent, self.state)
            self.cloud_agent.set_state_relay(relay)

            self.cloud_agent.set_command_handler(self._cloud_command_handler())

            from openavc.cloud.ai_tool_handler import AIToolHandler
            ai_tool_handler = AIToolHandler(
                self.cloud_agent, self.devices, self.events,
                project_path=self.project_path,
            )
            self.cloud_agent.set_ai_tool_handler(ai_tool_handler)

            alert_monitor = AlertMonitor(
                self.cloud_agent, self.state, self.events,
                monitors_provider=self.monitors,
            )
            alert_monitor.read_pauses_from(self.devices.pause_held)
            alert_monitor.read_reports_from(self.devices.last_report)
            self.cloud_agent.set_alert_monitor(alert_monitor)

            tunnel_handler = TunnelHandler(self.cloud_agent)
            self.cloud_agent.set_tunnel_handler(tunnel_handler)

            self._hand_certificate_manager(agent)

            # So an acknowledgement lands on the panel that asked.
            self.cloud_agent.set_help_requests(self.help)
            # A refused key unpairs from inside the agent (cloud/unpair.unpair).
            self.cloud_agent.set_unpaired_hook(self._cloud_agent_unpaired)

            # Connect (runs in background)
            await self.cloud_agent.connect()
            log.info("Cloud agent: initialized and connecting")
        except Exception:  # Catch-all: isolates cloud subsystem errors from core startup
            log.exception("Cloud agent: failed to start — continuing without cloud")
            self.cloud_agent = None
            self._mark("cloud_certificate", OFF)
            return self._did_not_start("cloud_agent")
        return True

    def _hand_certificate_manager(self, agent: Any) -> None:
        """Give ``agent`` the trusted certificate's manager, which tells the
        certificate's record through the agent, starting with how it is
        before the cloud connects."""
        from openavc.cloud.cert_manager import CertificateManager
        from openavc.system_config import get_system_config

        cert_manager = CertificateManager(
            agent, get_system_config(), tell=self._cloud_told(agent, "cloud_certificate"),
        )
        cert_manager.tell_how_it_is()
        agent.set_cert_manager(cert_manager)

    def _cloud_told(self, agent: Any, name: str = "cloud_agent") -> Callable[[str, str], None]:
        """What ``agent`` (or its certificate, ``name``) tells its record
        with: written while it is this engine's agent, and nothing once it
        has been let go or replaced."""
        return functools.partial(self._cloud_said, agent, name)

    def _cloud_said(self, agent: Any, name: str, state: str, reason: str) -> None:
        if self.cloud_agent is agent:
            self._mark(name, state, reason)

    def _no_cloud(self) -> None:
        """No agent runs: the cloud and its certificate read off."""
        self._mark("cloud_agent", OFF)
        self._mark("cloud_certificate", OFF)

    def _cloud_agent_unpaired(self, agent: Any) -> None:
        """An agent's pairing was let go: nothing is handed it after, and the
        cloud reads off. A newer agent, one that replaced it, stays."""
        if self.cloud_agent is agent:
            self.cloud_agent = None
            self._no_cloud()

    async def _stop_cloud_agent(self) -> None:
        if self.cloud_agent:
            await self.cloud_agent.stop()
            self.cloud_agent = None
        self._no_cloud()
