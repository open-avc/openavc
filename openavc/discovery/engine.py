"""Discovery engine: runs a scan's phases and turns what they observed into
answers.

A scan starts its passive listeners, sweeps for live hosts, reads MAC
addresses and names, port-scans, launches SNMP, collects what the listeners
heard, runs the drivers' own probes, and finally matches every device's
evidence against the drivers (``_scan_pipeline_inner`` lists the phases).
The listeners and SNMP, from opening them (phase 2) and launching SNMP
(phase 6) to collecting both (phase 7), are ``passive_phase.PassiveCollection``;
the sweep (phase 3) is ``sweep_phase.HostSweep``, phase 4 is
``arp_phase.ArpHarvest``, the port scan (phase 5) is ``port_phase.PortScan``
and the driver probes are ``probe_phase.DriverProbes``, mixins this class
inherits; the records each phase adds are built in ``scan_evidence``. What
stays here is the pipeline itself, a scan's status and progress, and the
matcher (phase 8).

The rules worth knowing before changing anything here:

* Every network phase runs under its own budget, set from its own workload
  (``scan_budget``), and keeps what it found when that budget runs out; the
  whole scan has a ceiling only as a backstop.
* The matcher (``_finalize_scan``) runs outside every deadline, so a scan cut
  short still identifies what it observed, and reports itself ``partial``.
* An address only the ARP table named is held back until it answers
  something for itself (``_arp_provisional``; its probation is
  ``arp_phase``'s, from the second look to the verdict as the scan settles):
  a panel cannot un-see a device, so it is announced only once it has earned
  its place.
* A scan ends in one place on every way out, finished, cut short, stopped or
  with its matcher failed (``_end_scan``): the probation ends, the end state
  is settled, and every client is told. What it holds is one answer,
  ``outcome()`` (``scan_outcome``), that every exit reads. The listeners are
  released on every way out too, and that is where a listener that could not
  work becomes a warning (``passive_phase``), so a scan cut short or stopped
  still names it.
* A port a connected project device holds is never connected to
  (``port_guard``); that device is identified from its driver instead.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import time
from pathlib import Path
from collections.abc import Mapping
from typing import Any, Callable, Awaitable, Iterable

from openavc.discovery.arp_phase import ArpHarvest
from openavc.discovery.network_scanner import get_local_subnets
from openavc.discovery.passive_phase import BackgroundScans, PassiveCollection
from openavc.discovery.port_guard import PortGuard, held_ports
from openavc.discovery.port_phase import (  # noqa: F401 -- THOROUGH_EXTRA_PORTS and PortScanSettings: re-exported, imported from here
    THOROUGH_EXTRA_PORTS,
    PortScan,
    PortScanSettings,
)
from openavc.discovery.probe_phase import DriverProbes
from openavc.discovery.scan_outcome import ScanOutcome, ScanStatus
from openavc.discovery.scan_scope import (
    DEFAULT_LIMIT,
    ScanRequest,
    ScanScope,
    scope_for,
    settings_to_store,
    size_limit,
)
from openavc.discovery.sweep_phase import HostSweep
from openavc.discovery.oui_database import OUIDatabase
from openavc.discovery.hints import DiscoveryHint, load_discovery_hints
from openavc.discovery.known_drivers import (
    DriverNames,
    driver_categories,
    driver_copies,
    driver_profiles,
    port_claims,
    signal_index_from,
)
from openavc.discovery.community_index import CommunityIndexCache
from openavc.discovery.companion import (
    CompanionProbe,
    load_discovery_companions,
)
from openavc.discovery.scan_evidence import banner_texts, derived_evidence
from openavc.discovery.tier_matcher import (
    SignalIndex,
    TierMatcher,
    evidence_connected,
)
from openavc.discovery.result import (
    DeviceState,
    DiscoveredDevice,
    Evidence,
    IdentificationMatch,
    merge_device_info,
)
from openavc.discovery import answer_ports
from openavc.discovery import scan_budget as budgeting
from openavc.discovery.scan_budget import DepthPolicy, ScanBudget

log = logging.getLogger("discovery")


# Phase weights per scan depth — proportional to expected wall-clock time.
# Ensures the progress bar allocates more space to slower phases (ping sweep)
# and less to instant ones (subnet detection).  Must sum to 1.0.
PHASE_ORDER: dict[str, list[str]] = {
    "quick": [
        "subnet_detection", "passive_listen", "ping_sweep", "arp_harvest",
        "port_scan", "protocol_probe", "passive_collect", "finalize",
    ],
    "standard": [
        "subnet_detection", "passive_listen", "ping_sweep", "arp_harvest",
        "port_scan", "protocol_probe", "passive_collect", "finalize",
    ],
    "thorough": [
        "subnet_detection", "passive_listen", "ping_sweep", "arp_harvest",
        "port_scan", "protocol_probe", "passive_collect", "finalize",
    ],
}

PHASE_WEIGHTS: dict[str, dict[str, float]] = {
    "quick": {
        "subnet_detection": 0.02, "passive_listen": 0.02, "ping_sweep": 0.35,
        "arp_harvest": 0.10, "port_scan": 0.25, "protocol_probe": 0.18,
        "passive_collect": 0.03, "finalize": 0.05,
    },
    "standard": {
        "subnet_detection": 0.02, "passive_listen": 0.02, "ping_sweep": 0.25,
        "arp_harvest": 0.10, "port_scan": 0.22, "protocol_probe": 0.20,
        "passive_collect": 0.10, "finalize": 0.09,
    },
    "thorough": {
        "subnet_detection": 0.01, "passive_listen": 0.01, "ping_sweep": 0.18,
        "arp_harvest": 0.08, "port_scan": 0.25, "protocol_probe": 0.22,
        "passive_collect": 0.17, "finalize": 0.08,
    },
}

# Minimum spacing between intra-phase progress pushes. The sweep phases tick
# once per host; the bar only needs to look alive, so one message a second is
# plenty and keeps a 1022-host sweep off the WS send queue.
_INTRA_EMIT_INTERVAL: float = 1.0


def _log_reach_choice(control_ip: str, ignore_pin: bool) -> None:
    """Say in the log which adapters this scan reaches devices through."""
    if ignore_pin:
        log.info("Scan requested with the Reach devices through adapter ignored")
    elif control_ip:
        log.info("Reach devices through %s: scanning that adapter's subnets only", control_ip)
    else:
        log.info("Reach devices through every connected adapter: scanning every adapter that has a link")


def _refuse_unusable_reach_choice() -> None:
    """Raise the sentence the person reads when the adapter chosen in Reach
    devices through has no address to scan from."""
    from openavc import reach_devices

    unusable = reach_devices.unusable_choice()
    if unusable is not None:
        raise ValueError(reach_devices.no_address_sentence(unusable))


def _adapter_at(address: str) -> dict[str, Any] | None:
    """The first network adapter on this computer with ``address``, or None."""
    from openavc.discovery.network_scanner import get_network_adapters

    return next((a for a in get_network_adapters() if a["ip"] == address), None)


def _no_targets_sentence(control_ip: str, subnets: list[str] | None) -> str:
    """Why a scan found nothing to scan, in the words the person reads.

    A pinned control interface that no longer exists is the usual culprit
    (the box moved networks since it was set), and the generic message sent
    one integrator hunting a phantom subnet, so a pin is named, with where to
    clear it.
    """
    if not control_ip or subnets:
        return "No subnets to scan. Specify subnets manually."
    pinned = _adapter_at(control_ip)
    if pinned is not None and not pinned.get("link", True):
        return (
            f"{pinned['name']} ({control_ip}), chosen in Settings > "
            "Network > Reach devices through, has no link. Connect "
            "its cable, or choose another adapter (or Every "
            "connected adapter) there."
        )
    from openavc import reach_devices
    try:
        name = reach_devices.current().adapter_name
    except Exception:  # the sentence still names the address
        name = ""
    return (
        f"{name or 'The adapter'} chosen in Settings > Network > "
        f"Reach devices through isn't connected: no adapter on "
        f"this computer has {control_ip}. Choose a current adapter "
        "there (or Every connected adapter), or specify subnets "
        "manually."
    )


async def _recover(merge: Callable[[], Awaitable[int]], kept: str, failed: str) -> None:
    """Run one of the idempotent merges a phase cut short leaves for the end,
    logging how many results it kept (``kept`` takes the count), or its
    failure (``failed``) without stopping the scan's ending."""
    try:
        recovered = await merge()
        if recovered:
            log.info(kept, recovered)
    except Exception:
        log.exception(failed)


class ScanBlocked(RuntimeError):
    """A scan cannot start because something else holds the network.

    Its message is the sentence the person reads. A ``RuntimeError`` so a
    caller that only knows "a scan could not start" still catches it.
    """


class DiscoveryEngine(DriverProbes, PassiveCollection, PortScan, ArpHarvest, HostSweep):
    """Orchestrates device discovery across all scanning methods."""

    def __init__(self, community_index: CommunityIndexCache | None = None) -> None:
        """``community_index`` is the copy of the community index the scan
        reads: the server's one copy (``main.py`` hands it
        ``api/driver_catalog.index_cache()``), else one of its own."""
        self.oui_db = OUIDatabase()
        self.discovery_hints: list[DiscoveryHint] = []
        self.signal_index: SignalIndex = SignalIndex()
        self.tier_matcher: TierMatcher = TierMatcher(self.signal_index)
        self._installed_registry: list[dict[str, Any]] = []
        # driver_id -> the category that driver declares (installed or
        # catalog copy, whichever the signal index uses). An identified device
        # with no category takes its driver's; see _fill_category_from_match.
        self._driver_categories: dict[str, str] = {}
        # What each of those drivers calls an identified device.
        self._driver_names = DriverNames({})
        # The drivers that declare each port, handed to every device this
        # engine makes or identifies, which its ports are named from.
        self._port_claims = port_claims([], [])
        # Driver-supplied Python discovery companions
        # ({driver_id: async probe}). Populated by
        # load_discovery_companions_from_dirs().
        self._discovery_companions: dict[str, CompanionProbe] = {}
        self.community_index = community_index if community_index is not None else CommunityIndexCache()
        self.results: dict[str, DiscoveredDevice] = {}
        # Passive-source flood guard (see _get_or_create_passive).
        self._passive_sources_created = 0
        self._passive_cap_warned = False
        # Live passive listeners for the current scan, so their evidence can be
        # merged after a truncation as well as in phase 7 (see
        # merge_passive_results), plus the (source, ip) pairs already merged.
        self._passive_scanners: tuple[Any, Any, Any] | None = None
        # The scan's WS-Discovery scanner, beside the listeners and merged with
        # them, and its task while it asks (see passive_phase).
        self._ws_discovery: Any = None
        self._ws_discovery_task: Any = None
        self._passive_merged: set[tuple[str, str]] = set()
        # Driver probes that have matched in the current scan, keyed by the
        # position each was started in, so their evidence survives a probe
        # phase cut short (see merge_probe_results), plus the positions merged.
        self._probe_finished: dict[int, list[tuple[str, Evidence, str]]] = {}
        self._probe_merged: set[int] = set()
        # Per-phase budget for the current scan, and whether any phase
        # covered less than the user asked for (a narrowed scan reports
        # ``partial``, never ``complete``). Replaced on every start_scan.
        self._budget: ScanBudget = ScanBudget(
            budgeting.resolve_policy("standard"), budgeting.depth_total_seconds("standard"),
        )
        self._narrowed = False
        self.scan_status = ScanStatus()
        self._scan_task: asyncio.Task | None = None
        self._scan_lock = asyncio.Lock()
        # Where every scan's live updates go (``discovery.phase``,
        # ``discovery.update``, ``discovery.complete``), whoever starts the
        # scan: the Discovery tab or the cloud AI. Set once at startup
        # (``api.discovery.set_discovery_engine``). Unset: a scan sends nothing.
        self.on_update: Callable[[dict[str, Any]], Awaitable[None]] | None = None
        # Last time intra-phase progress was pushed. The sweep phases update
        # progress per host, which is far too often to put on the wire, so
        # the push is throttled and the timestamp lives here.
        self._last_intra_emit: float = 0.0
        # Ping method + source this scan settled on, kept so the ARP phase
        # can re-ping a short list without re-running the selection probe.
        self._ping_method: str = ""
        self._scan_source_ip: str = ""
        # What the running scan may contact (discovery/scan_scope.py), set as
        # it starts: every phase asks it. None until a scan starts, so a phase
        # run without one fails rather than contacting nothing or everything.
        self._scope: ScanScope | None = None
        # Hosts the ARP table vouched for that answered no ping. They are
        # scanned like any other host but must EARN their place; anything
        # still mute at the end is dropped as the scan settles
        # (arp_phase's _end_probation).
        self._arp_provisional: set[str] = set()
        # Hosts this scan has port-scanned, whatever the result. Phase 7's
        # follow-up decides which passive-only hosts still need a scan from
        # this, not from open_ports: an mDNS SRV record puts its port into
        # open_ports without anything having been scanned.
        self._port_scanned: set[str] = set()
        self._scan_counter = 0
        # Asked before a scan starts; returns why it cannot, or None. A device
        # audit sets it: the two never run together (both open the multicast
        # listeners and both send probes).
        self.scan_blocker: Callable[[], str | None] | None = None
        # Asked when a scan starts: where each connected project device's
        # driver is connected now, as objects with ``host``, ``port`` and
        # ``name`` (``DeviceManager.network_connections``: a device connected
        # to the simulator holds nothing at its own address). The scan connects
        # to none of those ports (see port_guard). Unset: nothing is held.
        self.held_connections: Callable[[], Iterable[Any]] | None = None
        # This scan's port guard: the ports it leaves alone, one connection
        # per port at a time, and what each port received. Replaced on every
        # start_scan, and filled with the held ports when the scan starts.
        self._guard: PortGuard = PortGuard()
        # The connections behind those held ports, (address, port) ->
        # held_connections' object: a device the scan left alone is
        # identified from the driver connected to it (_finalize_scan).
        self._held: dict[tuple[str, int], Any] = {}
        # Discovery settings (persisted in project)
        self.config: dict[str, Any] = {
            "snmp_enabled": True,
            "snmp_community": "public",
            "gentle_mode": False,
            "scan_depth": "standard",
            "max_subnet_size": DEFAULT_LIMIT,  # the largest subnet swept, as a prefix
        }

    def _get_control_interface(self) -> str:
        """The address of the adapter chosen in Reach devices through, or ""
        for every connected adapter (``openavc/reach_devices.py``)."""
        from openavc import reach_devices
        return reach_devices.address()

    def load_discovery_companions_from_dirs(
        self, directories: list[Path | str],
    ) -> None:
        """Scan directories for ``*_discovery.py`` companions.

        Replaces any previously-loaded companions. The engine invokes
        each loaded companion's ``probe()`` once per scan, alongside
        the declarative ``tcp_probe:`` / ``udp_probe:`` specs.
        """
        self._discovery_companions = load_discovery_companions(directories)
        log.info(
            "Loaded %d Python discovery companion(s)",
            len(self._discovery_companions),
        )

    @property
    def discovery_companions(self) -> dict[str, CompanionProbe]:
        """The loaded Python discovery companions, by driver id (a copy)."""
        return dict(self._discovery_companions)

    def load_driver_hints_from_registry(self, registry: list[dict[str, Any]]) -> None:
        """Parse new-schema discovery hints + build the SignalIndex.

        Also enriches the OUI database with each driver's oui_prefixes
        so the ARP/OUI scan phase can attach a friendly vendor name
        before the matcher runs.
        """
        self._installed_registry = list(registry)
        self._rebuild_signal_index(community_drivers=[])

    async def refresh_signal_index_with_catalog(self, force_catalog: bool = False) -> None:
        """Re-fold the community catalog into the SignalIndex.

        Discovery's job is to suggest what driver to install, so the
        catalog (un-installed drivers) must contribute rules just like
        the installed registry does. For a driver both installed and in
        the catalog, the newer copy is read, unless this release does not
        read the newer copy's discovery block (``known_drivers.driver_copies``);
        where two drivers claim the same signal, the installed driver's
        claim registers first and wins.

        Called at scan start so a freshly-fetched catalog takes effect
        without a server restart. ``force_catalog`` fetches the catalog now
        instead of taking a cached copy (a device audit records which
        catalog it checked against, so it wants the current one).
        """
        try:
            community = await self.community_index.get_drivers(force=force_catalog)
        except Exception:
            log.warning("Could not fetch community catalog for SignalIndex; using installed only", exc_info=True)
            community = []
        self._rebuild_signal_index(community_drivers=community)

    def refold_cached_catalog(self) -> None:
        """Rebuild the SignalIndex from the installed drivers and the
        community catalog already fetched, fetching nothing: a driver change
        changes what is installed, not the catalog, which the next scan
        fetches again."""
        self._rebuild_signal_index(community_drivers=self.community_index.cached())

    def _rebuild_signal_index(
        self, community_drivers: list[dict[str, Any]],
    ) -> None:
        """Rebuild the SignalIndex from installed registry + community catalog.

        One copy of each driver is read (``known_drivers.driver_copies``: the
        newer one, an installed copy on a tie or where this release does not
        read the newer copy's discovery block). Catalog drivers with no installed
        counterpart fill in coverage for devices not yet installed -- that's
        how discovery surfaces "Install & Add" candidates. The matcher gets
        each driver's profile for breaking ties, an identification its
        driver's category, and the OUI database each hint's ``oui:`` prefixes.
        """
        installed, catalog = driver_copies(self._installed_registry, community_drivers)
        installed_hints = load_discovery_hints(installed)
        community_hints = load_discovery_hints(catalog)

        # Every driver that can identify a device, with or without a
        # discovery: block (a companion identifies without one).
        drivers = installed + catalog
        self._driver_categories = driver_categories(drivers)
        profiles = driver_profiles(drivers)
        self._driver_names = DriverNames.of(drivers)

        all_hints = installed_hints + community_hints
        self.discovery_hints = all_hints
        self._port_claims = port_claims(all_hints, community_drivers)
        self.signal_index = signal_index_from(all_hints, installed_hints)
        self.tier_matcher = TierMatcher(self.signal_index, profiles=profiles)
        added = self._add_oui_prefixes(all_hints)

        log.info(
            "Discovery loaded %d hint(s) (%d installed + %d catalog); "
            "signal index covers %d driver(s); %d new OUI prefixes",
            len(all_hints), len(installed_hints), len(community_hints),
            self.signal_index.driver_count(), added,
        )

    def _add_oui_prefixes(self, hints: list[DiscoveryHint]) -> int:
        """Teach the OUI database each hint's ``oui:`` prefixes, so phase 4
        names a network card's maker before the matcher runs; how many were
        new (an earlier registration of a prefix wins)."""
        return sum(
            self.oui_db.add_prefix(prefix, hint.manufacturer, hint.category)
            for hint in hints
            for prefix in hint.oui
        )

    def outcome(self) -> ScanOutcome:
        """What the scan holds now: the one answer every exit reads
        (``scan_outcome``), a host still on the ARP probation left out."""
        return ScanOutcome.read(self.scan_status, self.results, self._arp_provisional)

    def get_results(self) -> list[dict[str, Any]]:
        """The outcome's devices, identified, then possible, then unknown."""
        return self.outcome().device_records()

    def get_status(self) -> dict[str, Any]:
        """The scan's progress and end state, with the outcome's count."""
        return {**self.scan_status.to_dict(), "devices_found": self.outcome().count}

    def rematch(self) -> list[dict[str, Any]]:
        """Identify every device again from the evidence it already holds,
        after a driver change, and return the outcome's records to send: a
        host on probation is matched too, and sent when it earns its place.

        The evidence is kept from the scan, so only an identification moves,
        when a driver installed since claims one of the signals; the cards
        update without a rescan.
        """
        for device in self.results.values():
            self.identify(device)
        return self.get_results()

    def is_scanning(self) -> bool:
        """True while a scan is running."""
        return self._scan_task is not None and not self._scan_task.done()

    def get_subnets(self) -> list[str]:
        """Auto-detect local subnets (filtered to the Reach devices through
        adapter when one is chosen)."""
        control_ip = self._get_control_interface()
        return get_local_subnets(interface_ip=control_ip or None)

    def clear_results(self) -> None:
        """Clear all discovery results."""
        self.results.clear()
        self.scan_status = ScanStatus()

    def identify(self, device: DiscoveredDevice) -> IdentificationMatch:
        """THE door a found device is identified through: its identification
        from its evidence, the driver it names (which the device's identity
        is resolved from, ``result.identity_of``), and that driver's category.
        The scan's match, the re-match after a driver change and the Device
        Audit's network check all ask it. The device also takes the drivers
        that declare each port as read now, which its ports are named from,
        and a manufacturer a driver's probe supplied takes that driver's name,
        so its line says which driver named it."""
        match = self.tier_matcher.match(device.evidence_log)
        device.identification = match
        device.identified_by = self._driver_names.identifying(match)
        self._driver_names.name_suppliers(device.evidence_log)
        device.port_claims = self._port_claims
        self._fill_category_from_match(device)
        return match

    def _fill_category_from_match(self, device: DiscoveredDevice) -> None:
        """An identified device takes its driver's category.

        The category is what the driver declares about itself, the same data
        an ``oui:`` hint's category comes from, so core learns nothing about
        any product here. It replaces the one the MAC lookup gave (the
        category of whichever driver registered the network card's prefix)
        and a probe's, read before or after it (``result.SOURCE_TRUST``). Only
        an outright identification counts (a "possible" names several
        drivers).
        """
        match = device.identification
        if match is None or match.state != DeviceState.IDENTIFIED or not match.driver_id:
            return
        category = self._driver_categories.get(match.driver_id)
        if category:
            merge_device_info(device, {"category": category}, "driver_category")

    async def start_scan(self, request: ScanRequest | None = None) -> str:
        """Start a discovery scan. Returns scan_id.

        ``request`` is what the door was asked, unchecked
        (``scan_scope.ScanRequest``; none: this computer's own subnets with the
        stored settings). The scan's ``ScanScope`` is built from it first, and
        a request the scope refuses (``ScopeRefused``, a ``ValueError`` whose
        message is the sentence to show) starts nothing and stores none of its
        settings.

        ``request.ignore_control_interface`` runs THIS scan as if no control
        interface were pinned. The pin is both a subnet filter and the source
        address the scanners bind, so when its adapter is gone every probe
        fails at the socket even with explicit subnets. This is the one-off
        escape hatch the Discovery tab offers for a stale pin; the setting
        itself is untouched.

        ``request.timeout`` is a ceiling on the whole scan, in seconds.
        ``None`` takes the ceiling from the ``scan_depth`` policy: the normal
        path, since each phase is separately budgeted from its own workload and
        the ceiling is a backstop rather than a target. An explicit value still
        caps the scan, and the phases divide it by share instead of the early
        ones spending it all.
        """
        request = request or ScanRequest()
        ignore_pin = request.ignore_control_interface
        async with self._scan_lock:
            self._refuse_to_start()

            control_ip = "" if ignore_pin else self._get_control_interface()
            scope = self._scan_scope(request, control_ip)
            self.apply_settings(request.settings)

            self._scan_counter += 1
            scan_id = f"scan_{self._scan_counter}_{int(time.time())}"
            policy, total_seconds = self._scan_policy(request.timeout)

            self._scan_ignores_pin = ignore_pin
            self._scope = scope
            self._begin_status(scan_id, scope, total_seconds, control_ip)
            self._reset_for_scan(policy, total_seconds)
            await self._emit(self.scan_status.started_event())

            self._scan_task = asyncio.create_task(self._run_scan(total_seconds))
            return scan_id

    def apply_settings(self, settings: Mapping[str, Any]) -> None:
        """Store the Discovery settings a door sends
        (``scan_scope.settings_to_store``)."""
        self.config.update(settings_to_store(self.config, settings))

    def _refuse_to_start(self) -> None:
        """Raise when a scan is already running, or when something else holds
        the network (``scan_blocker``: a device audit)."""
        if self._scan_task and not self._scan_task.done():
            raise RuntimeError("Scan already running")
        blocked = self.scan_blocker() if self.scan_blocker is not None else None
        if blocked:
            raise ScanBlocked(blocked)

    def _scan_scope(self, request: ScanRequest, control_ip: str) -> ScanScope:
        """What this scan covers (``scan_scope.scope_for``), from the
        subnets of the Reach devices through adapter (every connected adapter
        when none is chosen) when none were asked for. Raises
        ``ScopeRefused`` for a request the scope refuses, and ``ValueError``
        with the sentence the person reads when the chosen adapter has no
        address or there is nothing to scan. A scan whose own subnets were all
        too large still starts, to list what announces itself.
        """
        _log_reach_choice(control_ip, request.ignore_control_interface)
        if not control_ip and not request.ignore_control_interface:
            _refuse_unusable_reach_choice()
        limit = size_limit(
            request.settings.get("max_subnet_size", self.config["max_subnet_size"])
        )
        scope = scope_for(
            request, limit, lambda: get_local_subnets(interface_ip=control_ip or None),
        )

        log.info("Discovery target subnets: %s", list(scope.subnets))
        for warning in scope.warnings:
            log.warning(warning)

        if not scope.subnets and not scope.skipped:
            raise ValueError(_no_targets_sentence(control_ip, request.subnets))
        return scope

    def _scan_policy(self, timeout: float | None) -> tuple[DepthPolicy, float]:
        """The depth policy this scan runs under (gentle mode applied) and its
        ceiling in seconds: ``timeout`` when given, else the policy's."""
        depth = self.config.get("scan_depth", "standard")
        gentle = bool(self.config.get("gentle_mode", False))
        policy = budgeting.resolve_policy(depth, gentle)
        total_seconds = (
            float(timeout) if timeout is not None else policy.total_seconds
        )
        return policy, total_seconds

    def _begin_status(
        self, scan_id: str, scope: ScanScope, total_seconds: float, control_ip: str,
    ) -> None:
        """A fresh, running ``scan_status`` for this scan: the subnets it
        covers, a warning for each it skipped, and the adapter it scans
        through for the UI when one is chosen. The subnets are reported from
        the scope; no phase reads them."""
        self.scan_status = ScanStatus()
        self.scan_status.scan_id = scan_id
        self.scan_status.status = "running"
        self.scan_status.started_at = time.time()
        self.scan_status.subnets = list(scope.subnets)
        self.scan_status.warnings = scope.warnings
        self.scan_status.budget_seconds = total_seconds

        adapter = _adapter_at(control_ip) if control_ip else None
        if adapter is not None:
            self.scan_status.active_adapter = {
                "name": adapter["name"],
                "ip": adapter["ip"],
                "subnet": adapter["subnet"],
            }

    def _reset_for_scan(self, policy: DepthPolicy, total_seconds: float) -> None:
        """Clear what the last scan left behind before this one starts.

        Previously found devices are marked stale: they are removed at the
        end of the scan if not re-discovered, which gives the full pipeline
        (ping, port scan, probes, SSDP, mDNS) a chance to re-find them first.
        Their per-scan observations are cleared too. The evidence_log, open
        ports and banners are re-derived from scratch every scan; kept, the
        evidence_log grows without bound (memory, plus a match() cost that
        climbs every scan) and finalize re-appends an identical open-port
        record per scan, piling up duplicate rows in the "Why?" reveal.
        Identity fields stay (they're re-merged from the fresh evidence) so
        the card doesn't blank mid-scan.
        """
        for device in self.results.values():
            device.alive = False
            device.evidence_log.clear()
            device.open_ports.clear()
            device.banners.clear()
            device.port_probes.clear()

        self._passive_sources_created = 0
        self._passive_cap_warned = False
        self._passive_scanners = None
        self._ws_discovery = None
        self._ws_discovery_task = None
        self._passive_merged.clear()
        self._probe_finished.clear()
        self._probe_merged.clear()
        self._budget = ScanBudget(policy, total_seconds)
        self._arp_provisional = set()
        self._port_scanned = set()
        self._narrowed = False
        self._guard = PortGuard()
        self._held = {}

    async def stop_scan(self) -> None:
        """Cancel a running scan, which ends as every scan does
        (``_end_scan``), cancelled. One stopped before it began never ran its
        own ending, so it is ended here."""
        if self._scan_task and not self._scan_task.done():
            self._scan_task.cancel()
            try:
                await self._scan_task
            except asyncio.CancelledError:
                pass
            if self.scan_status.status == "running":
                await self._end_scan(truncated=False, cancelled=True)

    async def _run_scan(self, timeout: float) -> None:
        """Execute the full scan pipeline over the scan's scope (``_scope``).

        The deadline covers the network-bound phases (1-7) only. Phase 8 — the
        matcher — runs afterwards, unbudgeted, because it is CPU-only over
        evidence already in memory and is what turns a scan into answers. A
        truncated scan therefore still identifies everything it managed to
        observe, and reports itself ``partial`` rather than ``complete`` so a
        client can tell "we ran out of time" from "the network was empty".

        This outer deadline is a backstop, not the mechanism. Each phase runs
        under its own budget derived from its own workload (see
        ``discovery.scan_budget``), and the phase budgets are capped so their
        sum stays inside this one. Reaching here means the per-phase model
        under-estimated the network badly enough that even the reserve ran
        out.

        A cancel (Stop) ends the scan where it is, the matcher included, and
        the scan settles as ``cancelled``. Every way out ends the scan the same
        way (``_end_scan``), so a Programmer that did not press Stop sees the
        scan end too.
        """
        truncated = False
        cancelled = False
        try:
            truncated = not await self._run_phases(timeout)
            await self._match_what_was_observed(truncated)
        except asyncio.CancelledError:
            cancelled = True
            log.info("Scan cancelled")
            raise
        finally:
            await self._end_scan(truncated, cancelled)

    async def _run_phases(self, timeout: float) -> bool:
        """Phases 1-7 under the scan's ceiling: True when they ran to the end,
        False when the ceiling or an unexpected error cut them short, with the
        warning that says which. A cancel propagates."""
        try:
            await asyncio.wait_for(self._scan_pipeline(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            phase = self.scan_status.phase or "startup"
            log.warning("Scan timed out after %.0fs during phase %s", timeout, phase)
            self.scan_status.warnings.append(
                f"Scan stopped at its {timeout:.0f}s limit during "
                f"\"{self.scan_status.message or phase}\". Devices found after that "
                "point are missing. Scan a smaller subnet, or raise the time limit, "
                "for complete results."
            )
            return False
        except Exception:  # Catch-all: isolates any scan pipeline error to ensure cleanup runs
            log.exception("Scan failed")
            self.scan_status.warnings.append(
                "Scan ended early after an unexpected error. Results are incomplete "
                "— see the server log for details."
            )
            return False

    async def _match_what_was_observed(self, truncated: bool) -> None:
        """Match drivers against whatever evidence was collected, even when the
        phases were cut short.

        On a truncated scan the passive listeners' evidence is recovered
        first: phase 7 never collected them and the pipeline's finally has
        since cancelled their tasks, so this is the only chance to merge
        announcements that were already received and parsed, and it must
        happen before matching, or the matcher runs without them. The driver
        probes' evidence is recovered on every scan, not only after the outer
        deadline: the probe phase runs under its own, which ends it without
        truncating the scan. Both merges are idempotent, so a phase that
        finished (and merged) leaves nothing to do here.
        """
        if truncated:
            await _recover(
                self.merge_passive_results,
                "Recovered %d passive result(s) from a truncated scan",
                "Passive result recovery failed",
            )
        await _recover(
            self.merge_probe_results,
            "Kept %d driver probe result(s) from a probe phase that ran out of time",
            "Probe result recovery failed",
        )
        try:
            await self._finalize_scan()
        except Exception:
            log.exception("Driver matching failed")
            self.scan_status.warnings.append(
                "Driver matching failed — devices were found but could not "
                "be identified. See the server log for details."
            )

    async def _end_scan(self, truncated: bool, cancelled: bool) -> None:
        """End the scan, on every way out: settle what it holds, announce the
        ARP-named hosts that earned their place, then tell every client the
        scan is over, with the outcome's status, count and warnings."""
        earned = self._settle_status(truncated, cancelled)
        for device in earned:
            await self._emit_device_update(device, "finalize")
        await self._emit(self.outcome().complete_event())

    def _settle_status(self, truncated: bool, cancelled: bool = False) -> list[DiscoveredDevice]:
        """Settle what the scan holds, once: the end state and duration, then
        the end of the ARP probation. The count is the outcome's, read when
        asked.

        Returns the ARP-named hosts that earned their place, which no client
        has heard of yet. The settling itself awaits nothing, so a scan whose
        announcements are cut short still holds its settled outcome.

        A narrowed scan is partial too: the budget dropped work before running
        it, so the results cover less of the network than was asked for.
        Reporting that as "complete" is the silent-cap failure the warnings
        exist to prevent. A cancelled scan says so, whatever it got through.
        """
        self.scan_status.status = (
            "cancelled" if cancelled or self.scan_status.status == "cancelled"
            else "partial" if (truncated or self._narrowed)
            else "complete"
        )
        self.scan_status.duration = time.time() - self.scan_status.started_at
        return self._end_probation(self._connected_evidence())

    async def _scan_pipeline(self) -> None:
        # Refresh the SignalIndex with the latest community catalog so
        # un-installed drivers contribute deterministic rules — that's
        # how discovery proposes what to install.
        await self.refresh_signal_index_with_catalog()
        self._note_answer_ports()
        self._held = await self._held_ports()
        self._guard = PortGuard({key: conn.name for key, conn in self._held.items()})
        return await self._scan_pipeline_inner()

    def _note_answer_ports(self) -> None:
        """Record the drivers' reply ports for the Linux host firewall helper,
        and warn when its firewall has not opened a port this scan hears on
        (``answer_ports``). Never fatal: the scan runs either way."""
        from openavc.system_config import get_data_dir

        try:
            data_dir = get_data_dir()
            answer_ports.record(data_dir, self.discovery_hints)
            shut = answer_ports.closed(data_dir, self.discovery_hints)
        except Exception:
            log.exception("Could not check the scan's answer ports")
            return
        if shut:
            self.scan_status.warnings.append(answer_ports.closed_warning(shut))

    async def _held_ports(self) -> dict[tuple[str, int], Any]:
        """``(address, port)`` -> the connection, for every connected project
        device, read once as the scan starts.

        A device set up by host name is looked up here, since a scan knows
        devices by address. One whose name does not resolve cannot be
        recognized, and the scan's warnings say so.
        """
        if self.held_connections is None:
            return {}
        try:
            connections = list(self.held_connections())
        except Exception:
            log.exception("Could not read the project's connected devices")
            return {}
        held, unresolved = await held_ports(connections)
        for conn in unresolved:
            log.warning("Could not look up %s (%s) to keep the scan off its port", conn.host, conn.name)
            self.scan_status.warnings.append(
                f"Could not look up {conn.host}, the address of {conn.name}, so this "
                f"scan may have connected to it on port {conn.port}."
            )
        if held:
            log.info(
                "Scan leaves alone %d port(s) connected project devices hold: %s",
                len(held), ", ".join(f"{h}:{p}" for h, p in sorted(held)),
            )
        return held

    async def _scan_pipeline_inner(self) -> None:
        """The core scan phases, each asking the scan's scope (``_scope``)
        what it may contact.

        Phase layout:
          1: Subnet detection (already done)
          2: Start passive listeners (mDNS + SSDP + AMX DDP) (``passive_phase``)
          3: Ping sweep (``sweep_phase``)
          4: ARP harvest + OUI lookup + hostname resolution (``arp_phase``)
          5: Port scan + banner grab (``port_phase``)
          6: Launch SNMP scan in the background (``passive_phase``)
          7: Collect passive listener results + SNMP results, port-scan
             passive-only hosts (``passive_phase``), then run driver-declared
             probes (UDP broadcasts, TCP probes, Python companions;
             ``probe_phase``)
          8: Run the deterministic matcher per device + finalize —
             NOT part of this coroutine. It lives in _finalize_scan and is
             driven by _run_scan outside the scan deadline, so a scan that
             runs out of time still identifies what it observed.

        Every signal-producing phase appends ``Evidence`` records to the
        device's ``evidence_log``. The matcher runs once at finalize and
        produces an ``IdentificationMatch`` — identified, possible, or
        unknown — based purely on those records.
        """
        gentle = bool(self.config.get("gentle_mode", False))
        policy = self._budget.policy
        control_ip = "" if getattr(self, "_scan_ignores_pin", False) else self._get_control_interface()
        snmp = self._snmp_launch_settings(control_ip, gentle)
        # Every probe this scan sends binds to the control interface, so
        # replies come back on a multi-homed host (spec: discovery binds
        # to the control interface).
        self._scan_source_ip = control_ip

        await self._set_phase(1, "subnet_detection", "Detecting network interfaces...")
        listeners = await self._open_listeners(control_ip)

        # The listeners run through every active phase and are stopped in
        # phase 7, when the scan is ready to collect them. Their tasks are
        # created inside the try so the finally cleans them up on EVERY exit
        # path — see _cancel_background_tasks for why that matters.
        background = BackgroundScans()
        try:
            self._start_listeners(listeners, background)
            alive_ips = await self._sweep_phase(gentle)
            await self._arp_harvest_phase(alive_ips, policy)
            followup = await self._port_phase(alive_ips, policy, gentle)
            await self._launch_snmp(background, alive_ips, snmp)
            await self._passive_collect_phase(background, alive_ips, followup)
            await self._driver_probe_phase(control_ip)
            # Phase 8 (the matcher) deliberately does NOT run here — it runs
            # in _run_scan, outside the scan deadline. See _finalize_scan.
        finally:
            # Release the passive listeners (each holds a bound UDP socket on
            # 5353/1900/9131 plus a blocked recvfrom executor thread) and the
            # SNMP scanner on EVERY exit path, and name each listener that
            # could not work. On the success path phase 7 already collected
            # them (done -> no-op); on a timeout, a cancel, or ANY pipeline
            # error this finally is the only thing that stops their 600s
            # loops, so the sockets/threads don't leak into the next scan that
            # binds the same SO_REUSEADDR ports.
            await self._release_listeners(listeners, background)

    def _alive_ips(self) -> list[str]:
        """Hosts marked alive so far this scan, in address order.

        The ping sweep's return value is lost when its budget cuts it off, but
        every host it reached was already recorded through ``on_ping_found``.
        Reading them back here is what lets the identification phases run on a
        narrowed sweep instead of the whole scan collapsing with it.
        """
        def _key(ip: str) -> tuple:
            try:
                return (0, ipaddress.IPv4Address(ip))
            except ValueError:
                return (1, ip)

        return sorted(
            (ip for ip, dev in self.results.items() if dev.alive), key=_key,
        )

    def _apply_plan(self, key: str, warnings: list[str]) -> None:
        """Record a phase plan: its granted deadline, and any narrowing.

        A narrowing warning is the contract here — work
        dropped before a phase starts must be named, never silently omitted —
        and it also flips the scan to ``partial``, because results that cover
        less than the request asked for are not a complete scan.
        """
        granted = self._budget.grants.get(key)
        if granted is not None:
            self.scan_status.phase_budgets[key] = round(granted, 2)
        for warning in warnings:
            self._narrowed = True
            log.info("Scan budget narrowed %s: %s", key, warning)
            self.scan_status.warnings.append(warning)

    async def _run_budgeted(
        self, key: str, budget_seconds: float, coro: Awaitable[Any], overrun: str,
    ) -> bool:
        """Run one phase under its own deadline. False if it overran.

        Overrunning is the fallback, not the mechanism: each phase's work was
        already narrowed to fit before it started, so reaching the deadline
        means the network was slower than the per-item costs model it. The
        phase keeps whatever it merged before the cut (every scanner writes
        into ``self.results`` as it goes), the warning says the coverage is
        short, and — crucially — the phases after this one still get their own
        budgets instead of inheriting a dead scan.
        """
        try:
            await asyncio.wait_for(coro, timeout=max(0.1, budget_seconds))
            return True
        except asyncio.TimeoutError:
            log.warning(
                "Discovery phase %s exceeded its %.1fs budget", key, budget_seconds,
            )
            self._narrowed = True
            self.scan_status.warnings.append(overrun)
            return False

    async def _finalize_scan(self) -> None:
        """Phase 8: run the deterministic matcher per device, then finalize.

        Runs OUTSIDE the scan deadline (see _run_scan). This phase is pure CPU
        over evidence already collected in memory — it makes no network calls —
        and it is the entire point of the scan: without it every device carries
        ``identification: None``. Budgeting it meant a slow network spent the
        whole allowance on phases 3-5 and then threw away the evidence it had
        just paid for, reporting a "complete" scan with zero identifications.
        """
        await self._set_phase(8, "finalize", "Matching drivers...")
        await self._match_each_device(self._connected_evidence())
        self._drop_stale_devices()

    async def _match_each_device(self, connected: dict[str, list[Evidence]]) -> None:
        """Identify every device from its evidence, sending each as it is
        identified and moving the bar with it. ``connected``: the records of
        the project devices whose drivers hold a port at each address."""
        total = len(self.results)
        for i, device in enumerate(self.results.values()):
            # Open-port records for ports a driver's port_open: hint names,
            # and manufacturer strings mined from probe replies (so a reply
            # carrying ``manufacturer=<vendor>`` surfaces a driver that
            # claims that alias without an OUI hit).
            device.evidence_log.extend(derived_evidence(
                device.evidence_log, device.open_ports, self.signal_index,
                banner_texts(device.banners),
            ))
            # A project device's driver connected to this one: the identification
            # when no fingerprint answered (the scan left that port alone).
            device.evidence_log.extend(connected.get(device.ip, []))
            self.identify(device)
            device.port_probes = self._guard.record(device.ip)
            await self._emit_device_update(device, "driver_match")
            await self._update_intra_progress((i + 1) / total)

    def _drop_stale_devices(self) -> None:
        """Remove the devices an earlier scan found that this one did not."""
        stale_ips = [ip for ip, dev in self.results.items() if not dev.alive]
        for ip in stale_ips:
            del self.results[ip]
        if stale_ips:
            log.info(
                "Removed %d stale devices not found in this scan", len(stale_ips)
            )

    async def _cancel_background_tasks(
        self, *tasks: asyncio.Task | None,
    ) -> None:
        """Cancel and await any still-running background scan tasks.

        Idempotent and safe on every exit path: a ``None`` or already-finished
        task is skipped, so this is a cheap no-op on the success path (phase 7
        already collected the passive listeners + SNMP scanner) and the
        guaranteed cleanup on timeout / cancellation / pipeline error —
        releasing each listener's bound UDP socket and blocked recvfrom
        executor thread instead of leaking them into the next scan.

        ``gather(return_exceptions=True)`` swallows each child's own
        CancelledError but still propagates a cancellation aimed at the
        awaiting coroutine, so calling this from a ``finally`` preserves
        cooperative cancellation.
        """
        pending = [t for t in tasks if t is not None and not t.done()]
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    def _connected_evidence(self) -> dict[str, list[Evidence]]:
        """Address -> one ``connected`` record per project device whose driver
        held a port there when the scan started.

        A serial device reached through a bridge's pass-through port is left
        out: the address is the bridge's, and the bridge device's own
        connection (a port of its own) is the one that names it.
        """
        out: dict[str, list[Evidence]] = {}
        for (address, port), conn in sorted(self._held.items()):
            driver_id = getattr(conn, "driver", "")
            if not driver_id or getattr(conn, "bridge", ""):
                continue
            out.setdefault(address, []).append(
                evidence_connected(driver_id, getattr(conn, "name", "") or driver_id, port),
            )
        return out

    def _get_or_create(self, ip: str) -> DiscoveredDevice:
        """Get existing device record or create a new one."""
        if ip not in self.results:
            self.results[ip] = DiscoveredDevice(ip=ip, port_claims=self._port_claims)
        return self.results[ip]

    def _phase_base_progress(self, phase: str) -> float:
        """Cumulative progress at the START of a phase (sum of preceding weights)."""
        depth = self.config.get("scan_depth", "standard")
        order = PHASE_ORDER.get(depth, PHASE_ORDER["standard"])
        weights = PHASE_WEIGHTS.get(depth, PHASE_WEIGHTS["standard"])
        idx = order.index(phase) if phase in order else 0
        return sum(weights.get(p, 0.0) for p in order[:idx])

    def _phase_weight(self, phase: str) -> float:
        """Weight (fraction of bar) allocated to the current phase."""
        depth = self.config.get("scan_depth", "standard")
        weights = PHASE_WEIGHTS.get(depth, PHASE_WEIGHTS["standard"])
        return weights.get(phase, 0.05)

    async def _set_phase(self, number: int, phase: str, message: str) -> None:
        """Update scan phase and emit progress event."""
        self.scan_status.phase_number = number
        self.scan_status.phase = phase
        self.scan_status.message = message
        self.scan_status.progress = self._phase_base_progress(phase)
        log.info("Discovery phase %d: %s", number, message)
        await self._emit_progress(phase, message)

    async def _update_intra_progress(self, fraction: float) -> None:
        """Update progress within the current phase, and push it.

        The push is what makes the bar move while a phase is still running.
        Without it the only progress the client sees inside a phase rides on
        ``discovery.update`` — so the bar advances when a host is FOUND and
        stalls across dead address space, which is backwards: it goes quiet
        exactly when a scan is finding nothing and the user most needs to
        know the sweep is still alive.

        Throttled to _INTRA_EMIT_INTERVAL because the callers tick per host
        (1022 of them on a /22), and one WS message each would flood a
        client's send queue for no extra information.
        """
        phase = self.scan_status.phase
        base = self._phase_base_progress(phase)
        weight = self._phase_weight(phase)
        self.scan_status.progress = base + weight * min(fraction, 1.0)

        if time.monotonic() - self._last_intra_emit < _INTRA_EMIT_INTERVAL:
            return
        await self._emit_progress(phase, self.scan_status.message)

    async def _emit_progress(self, phase: str, message: str) -> None:
        """Emit a discovery_phase event with current progress.

        Restarts the intra-phase throttle: any progress push counts, so a
        phase change or a caller with a better message (the passive-collect
        countdown) suppresses the next generic tick instead of doubling it.
        """
        self._last_intra_emit = time.monotonic()
        await self._emit({
            "type": "discovery.phase",
            "phase": phase,
            "phase_number": self.scan_status.phase_number,
            "total_phases": self.scan_status.total_phases,
            "message": message,
            "progress": self.scan_status.progress,
            "warnings": list(self.scan_status.warnings),
        })

    async def _emit_device_update(self, device: DiscoveredDevice, phase: str) -> None:
        """Emit a device update event.

        A host the ARP table merely NAMED is held back until it has earned
        its place. A panel has no way to un-see a device -- results arrive
        over the wire and are never reconciled against a final list -- so
        announcing one that may be dropped at the end would leave it on
        screen for good. The ones that survive are announced as the scan
        ends (``_end_scan``).
        """
        if device.ip in self._arp_provisional:
            return
        await self._emit({
            "type": "discovery.update",
            "device": device.to_dict(),
            "phase": phase,
            "progress": self.scan_status.progress,
        })

    async def _emit(self, message: dict[str, Any]) -> None:
        """Send one update to ``on_update`` (the WebSocket broadcast)."""
        if self.on_update:
            try:
                await self.on_update(message)
            except Exception:  # Catch-all: callback may be a WebSocket broadcast; don't crash scan
                log.debug("Failed to emit discovery event", exc_info=True)
