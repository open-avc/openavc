"""How the running system follows the project: one table of stages, each
with its undo, run forward after an applied change and backwards when that
fails; the device and plugin syncs the stages use; and the bring-up worker
that puts the devices a sync registered on the wire.

``RECONCILE_STAGES`` is the reconcile, in order, and the order is the
contract: triggers stop before any stage deletes state keys (``var.*``, a
removed control's ``ui.*``, ``device.*``, ``plugin.*``; ``pauses_triggers``),
variables and devices come before the scripts that subscribe to their keys at
import, and macros load before the triggers rebuild. ``core/engine_lifecycle.py``'s start
runs the same steps in the same order, so a change to one is checked against
the other. A stage runs when the change touches what it follows, and is
entered in the change's ``ReconcileRun`` before it runs, so a stage that
raises half-way is undone too.

THE end of a ``ui.<element id>.<property>`` key is here: a control the
change removes (deleted, or renamed, so its old id is gone) takes every key
under its id with it, the overrides a script, a macro or the AI wrote and
the value its own panel input left alike, and a project replacing the
running one (``core/project_replace``) takes every control the running one
had, as the variables stage starts its variables afresh; a reload of the
same file keeps the keys of the controls it still has. The controls are
read before the swap and after it through ``ui/overrides.project_controls``,
masters and sub-pages included, and only a control that held keys pauses
the triggers, so a UI save that removes none does not rebuild them. A
``ui.`` key whose id never named a control (an outside client's own) stays:
a change ends only the keys of a control it took away. ``_rollback_reconcile`` runs the undo of every
stage the run entered, last first, once ``core/project_changes.py`` has put
the previous project back; an undo that fails is logged and the rest still
run. A stage is added with both directions: tests/test_reconcile_stages.py
fails the apply at each one in turn and checks the system is back where it
was.

A stage whose subject is made of parts (the devices, the plugins, the scripts)
also names how to read the ones the change could not run, once every stage
has: each part's own owner says why (the device manager's record, the plugin
loader's status, the script engine's load error), and the run keeps them as
``FailedPart``s for the change's outcome. A part failing never fails the
change, and a run that is rolled back takes its parts with it. The plugins
stage also keeps what it did to each plugin it moved (``plugin_moves``), the
one place a running plugin is handed a new config, which the outcome carries
to the doors that save one.

What an undo cannot give back: a macro run the change cancelled stays
cancelled, a fire waiting on a trigger the change altered or deleted stays
ended, and drivers a load found on disk stay registered. The advertised
name and ``system.project_name`` move only once a change is running (its
announcement, in ``core/project_changes.py``), so a failed one never moved
them. Nothing here saves the project, mints a revision or announces.

A reconcile registers devices and returns: nothing here dials one inside the
request that saved the project. ``_schedule_device_bringup`` asks the one
worker for a round, and ``wait_for_device_bringup`` is for a caller that needs
the fleet up.

Mixed into Engine (core/engine.py). Logs under the engine's name.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

from openavc.core.collection_at_rest import MACRO
from openavc.core.device_sync import (
    add_devices,
    delete_device_keys,
    keep_unresolved_at_sync,
    log_failed_sync_add,
    update_changed_devices,
    work_out_each,
)
from openavc.core.plugin_stop import NOT_IN_PROJECT, SWITCHED_OFF
from openavc.core.project_diff import ProjectDiff, ProjectOrigin
from openavc.ui.live_names import names_typed
from openavc.ui.overrides import OVERRIDE_PREFIX, project_controls
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.core.trigger_records import TriggerRecords

log = get_logger("openavc.core.engine")

DEVICE = "device"
PLUGIN = "plugin"
SCRIPT = "script"
# What the plugins stage did to a plugin (``ReconcileRun.plugin_moves``),
# beside the words ``PluginLoader.restart_or_apply`` answers.
STARTED = "started"
START_FAILED = "start_failed"
STOPPED = "stopped"
# The reason a script that failed to load has; a device's is its record's
# state, a plugin's its status.
LOAD_FAILED = "load_failed"


@dataclass(frozen=True)
class FailedPart:
    """A part of the project a change could not run: what it is (``DEVICE``,
    ``PLUGIN`` or ``SCRIPT``), which one, why as a stable code (a device's
    record state, a plugin's status, ``LOAD_FAILED``), and the sentence its
    own surface shows, which every reader may be told."""

    kind: str
    part_id: str
    reason: str
    detail: str


@dataclass
class ReconcileRun:
    """One change's pass through the stages: what changed and how it
    arrived, the stages entered so far in order, and what the variable
    stages kept for their undo. Made fresh for each apply."""

    diff: ProjectDiff
    origin: ProjectOrigin
    entered: list[Stage] = field(default_factory=list)
    # The var.* values and the persisted key set from before the change.
    variables_before: tuple[dict[str, Any], frozenset[str] | None] | None = None
    # The values of the variables the change binds, before a binding wrote them.
    bound_before: dict[str, Any] = field(default_factory=dict)
    # What the trigger engine kept of each trigger before the change, which
    # the rebuild drops for a trigger the change deleted.
    triggers_before: TriggerRecords | None = None
    # The parts the change could not run, read once every stage has run.
    failed: list[FailedPart] = field(default_factory=list)
    # What the plugins stage did to each plugin it moved, by id
    # (``_sync_plugins``), for the change's outcome.
    plugin_moves: dict[str, str] = field(default_factory=dict)
    # The plugins the project turned on before the change
    # (``plugins_turned_on``): one of them it turns off was switched off.
    plugins_on_before: frozenset[str] = frozenset()
    # The controls the change takes away whose ui. keys the state held then
    # (``controls_leaving``), and each key the control keys stage ended with
    # the value it had, for its undo.
    controls_leaving: frozenset[str] = frozenset()
    control_keys_before: dict[str, Any] = field(default_factory=dict)


def controls_leaving(state, before, after, *, replacing: bool = False) -> frozenset[str]:
    """The ids of the controls the change takes away that hold a
    ``ui.<id>.`` key in ``state``: the controls whose keys it ends. Those
    ``before`` has and ``after`` does not (deleted or renamed), or, for a
    project ``replacing`` the running one (``core/project_replace``), every
    control ``before`` has, since the new project starts its controls as a
    start does. None for no project before."""
    if before is None:
        return frozenset()
    gone = project_controls(before).keys()
    if not replacing:
        gone -= project_controls(after).keys()
    return frozenset(
        element_id for element_id in gone
        if state.get_namespace(f"{OVERRIDE_PREFIX}{element_id}.")
    )


def pauses_triggers(run: ReconcileRun) -> bool:
    """Whether the change pauses the triggers before its stages and rebuilds
    them after: a section whose stage deletes state keys or holds the
    trigger definitions (``ProjectDiff.requires_trigger_rebuild``), or a
    control leaving with keys, so a trigger watching one does not fire as
    the key goes."""
    return run.diff.requires_trigger_rebuild or bool(run.controls_leaving)


def plugins_turned_on(project) -> frozenset[str]:
    """The ids of the plugins ``project`` turns on; none for no project."""
    if project is None:
        return frozenset()
    return frozenset(plugin_id for plugin_id, entry in project.plugins.items() if entry.enabled)


class Stage(NamedTuple):
    """One stage of the reconcile: when a change needs it, and the engine
    methods (each given the run) that take the running system forward and
    back, and, for a stage whose subject is made of parts, the one that
    reads the parts it could not run. Named, not bound, so a method replaced
    on the engine is the one that runs."""

    name: str
    needed: Callable[[ReconcileRun], bool]
    forward: str
    undo: str
    failed: str | None = None


RECONCILE_STAGES: tuple[Stage, ...] = (
    Stage("driver library", lambda run: run.origin is ProjectOrigin.LOAD,
          "_rescan_driver_library", "_keep_found_drivers"),
    Stage("trigger pause", pauses_triggers,
          "_pause_triggers", "_restart_previous_triggers"),
    Stage("macro cancel", lambda run: run.diff.macros or run.diff.device_groups,
          "_cancel_running_macros", "_leave_macros_cancelled"),
    Stage("variables", lambda run: run.diff.variables,
          "_follow_variables", "_restore_variables"),
    Stage("control keys", lambda run: bool(run.controls_leaving),
          "_end_leaving_control_keys", "_restore_control_keys"),
    Stage("devices", lambda run: run.diff.devices_to_sync,
          "_reconcile_devices", "_resync_devices", "_devices_not_running"),
    Stage("plugins", lambda run: run.diff.plugins,
          "_follow_plugins", "_resync_plugins", "_plugins_not_running"),
    Stage("macro definitions", lambda run: run.diff.macros or run.diff.device_groups,
          "_follow_definitions", "_follow_definitions"),
    Stage("trigger restart", pauses_triggers,
          "_start_changed_triggers", "_stop_triggers"),
    Stage("variable bindings", lambda run: run.diff.variables,
          "_follow_bindings", "_restore_bindings"),
    Stage("scripts", lambda run: run.diff.scripts or run.diff.scripts_to_reload,
          "_follow_scripts", "_restore_scripts", "_scripts_not_loaded"),
    Stage("ISC", lambda run: run.diff.isc, "_follow_isc", "_follow_isc"),
)


class ProjectReconcileMixin:
    """The reconcile and its undo, the device and plugin syncs, and the
    device bring-up."""

    def _init_reconcile(self) -> None:
        # Device bring-up after a project change (see
        # _schedule_device_bringup): one worker at a time, with a flag for
        # "another round is wanted" so a save landing mid-bring-up is never
        # lost and never starts a second concurrent pass over the fleet.
        self._bringup_task: asyncio.Task | None = None
        self._bringup_requested = False
        # The drivers the library rescan found that were not registered
        # before, followed once the change lets go of its lock
        # (_follow_found_drivers).
        self._found_drivers: list[str] = []

    async def _reconcile(self, run: ReconcileRun) -> None:
        """Take the running subsystems to ``self.project``: each stage the
        change needs, in order, entered in ``run`` before it runs. Then the
        parts the entered stages could not run, kept in ``run.failed``."""
        for stage in RECONCILE_STAGES:
            if stage.needed(run):
                run.entered.append(stage)
                await getattr(self, stage.forward)(run)
        run.failed.extend(self._parts_not_running(run))

    def _parts_not_running(self, run: ReconcileRun) -> list[FailedPart]:
        """The parts each stage ``run`` entered could not run, in stage
        order, as that stage's own reader says."""
        readers = [getattr(self, stage.failed) for stage in run.entered if stage.failed]
        return [part for read in readers for part in read(run)]

    async def _rollback_reconcile(self, run: ReconcileRun) -> None:
        """Undo every stage ``run`` entered, last first, against the project
        put back. An undo that fails is logged and the ones before it in the
        table still run: a broken ISC reload must not leave the triggers
        stopped or a deleted variable gone."""
        for stage in reversed(run.entered):
            try:
                await getattr(self, stage.undo)(run)
            except Exception:
                log.exception(f"Rollback could not undo the {stage.name} stage")

    # --- The stages, each forward beside its undo. An undo that is its own
    # forward follows the project again, which by then is the previous one.

    async def _rescan_driver_library(self, run: ReconcileRun) -> None:
        # A whole new project only: pick up out-of-band driver files copied
        # straight into driver_repo/. API-driven installs register their
        # driver themselves, so an edit-save never pays for a library rescan.
        # Read off the event loop first: the rescan holds the loop, and with it
        # every press and reply, only for what it does with each reading.
        from openavc.drivers.driver_loader import read_library_ahead

        await read_library_ahead()
        self._found_drivers += self._load_project_drivers() or ()

    @contextlib.asynccontextmanager
    async def _following_found_drivers(self):
        """Around a change's hold on the project lock (``_lock_for_a_change``):
        once it lets go, however the change ended, the drivers its load found
        are followed (``_follow_found_drivers``)."""
        try:
            yield
        finally:
            await self._follow_found_drivers()

    async def _follow_found_drivers(self) -> None:
        """Follow the drivers the library rescan found, as every door that
        writes a driver follows its own (``driver_change.changed``): the
        simulation reads its driver folders again and Discovery matches
        against them. Not its device rebuild: the load has just built every
        device. Run once the change has let go of its lock, however it
        ended, since a failed change leaves a found driver registered."""
        found, self._found_drivers = self._found_drivers, []
        if not found:
            return
        from openavc.drivers import driver_change

        try:
            await driver_change.changed(*dict.fromkeys(found), rebuild=False)
        except Exception:
            log.exception("Could not follow the drivers the project load found")

    async def _keep_found_drivers(self, run: ReconcileRun) -> None:
        """Nothing to undo: a driver found on disk is the library's, and the
        previous project can use it as well."""

    async def _pause_triggers(self, run: ReconcileRun) -> None:
        # Before any stage that deletes state keys (var.*, a removed
        # control's ui.*, device.*, plugin.*), so a state_change trigger cannot fire on a key that is
        # mid-cleanup. Macro changes land here too: the trigger definitions
        # live in the macros. What each trigger has kept is taken first: the
        # rebuild drops a deleted trigger's cooldown and last run, and the
        # undo that brings the trigger back puts them back. A pause, not a
        # stop: a fire waiting in a trigger's delay, debounce or queue is
        # held for the rebuild to keep or end (TriggerEngine.load_triggers).
        run.triggers_before = self.triggers.records()
        await self.triggers.pause()

    async def _restart_previous_triggers(self, run: ReconcileRun) -> None:
        # pause() first: the pause this undoes may have raised half-way, and
        # start() on triggers already started would stack a second set of
        # subscriptions, so every trigger fired twice per change. Never
        # re-fire startup triggers: the previous project was already running.
        await self.triggers.pause()
        if run.triggers_before is not None:
            self.triggers.put_back(run.triggers_before)
        await self._restart_triggers(fire_startup=False)

    async def _stop_triggers(self, run: ReconcileRun) -> None:
        """The undo of the trigger restart; the pause's undo then starts the
        previous project's triggers."""
        await self.triggers.pause()

    async def _cancel_running_macros(self, run: ReconcileRun) -> None:
        # Swapping macro/group definitions under a running macro would
        # half-execute it against the new definition (nested macro and
        # group.command steps re-resolve mid-flight).
        await self.macros.cancel_all()

    async def _leave_macros_cancelled(self, run: ReconcileRun) -> None:
        """Nothing to undo: a cancelled macro run is not resumed."""

    async def _follow_variables(self, run: ReconcileRun) -> None:
        """The variables as the project now holds them. A whole project
        replacing the running one with its files (``core/project_replace``)
        hands in the values its state.json holds (``_values_coming_in``):
        every variable starts from them or its default, as at a start, and
        before the stages after this one (the triggers) run. The running
        project going back to a copy of itself hands in that copy's
        (``_values_coming_back``), for a variable that has no value now."""
        persister = self.persister
        run.variables_before = (
            self.state.get_namespace("var."),
            persister.persistent_keys if persister else None,
        )
        if self._values_coming_in is not None:
            self._init_variable_values(self._values_coming_in)
        if self._values_coming_back is not None:
            self._seed_absent_variables(self._values_coming_back)
        self._reconcile_variables()

    async def _restore_variables(self, run: ReconcileRun) -> None:
        """Every key back on the value it had: a key the change deleted or
        set comes back, and a key it seeded goes; the persister watches the
        keys it watched, and state.json is written now, so a value the change
        pruned from the file is back in it before a restart could read it."""
        if run.variables_before is None:
            return
        before, persisted = run.variables_before
        now = self.state.get_namespace("var.")
        for var_id in now.keys() - before.keys():
            self.state.delete(f"var.{var_id}")
        for var_id, value in before.items():
            if var_id not in now or now[var_id] != value:
                self.state.set(f"var.{var_id}", value, source="system")
        if self.persister and persisted is not None:
            self.persister.restore_keys(persisted)

    async def _end_leaving_control_keys(self, run: ReconcileRun) -> None:
        """Every ``ui.<id>.`` key of each control the change takes away,
        deleted, each kept with its value for the undo first."""
        for element_id in sorted(run.controls_leaving):
            prefix = f"{OVERRIDE_PREFIX}{element_id}."
            for prop, value in self.state.get_namespace(prefix).items():
                run.control_keys_before[f"{prefix}{prop}"] = value
        for key in run.control_keys_before:
            self.state.delete(key)
        if run.control_keys_before:
            log.info(
                f"Cleared {len(run.control_keys_before)} ui. key(s) of "
                f"{len(run.controls_leaving)} removed control(s)"
            )

    async def _restore_control_keys(self, run: ReconcileRun) -> None:
        """Each key the stage ended, back on the value it had."""
        for key, value in run.control_keys_before.items():
            self.state.set(key, value, source="system")

    async def _reconcile_devices(self, run: ReconcileRun) -> None:
        # Always the whole sync, never a per-device diff: a bridge edit
        # changes the resolved host/port of every device bound through
        # it, so cross-row effects only surface when every device's
        # resolved config is re-compared. _sync_devices diffs in memory
        # and is cheap.
        #
        # Nothing here dials a device. Registration is in-memory and
        # instant; connecting is a network wait per device, and a save
        # that holds it is a save a client timeout can report as FAILED
        # though it went through. The bring-up runs after this reconcile
        # answers (it may start while the project file is written) — see
        # _schedule_device_bringup.
        await self._sync_devices(defer_connect=True)

        # Promote any orphans whose driver is now in the registry.
        # Must follow both the driver load and the device sync.
        await self.devices.retry_all_orphans(defer_connect=True)

        # _sync_devices replaces driver instances, so simulator
        # redirects must be re-applied — and they are re-applied BEFORE
        # the deferred connects, which is why the bring-up owns both in
        # that order rather than the redirect chasing a connect that has
        # already failed against the device's real address.
        self._schedule_device_bringup()

    async def follow_driver_change(self) -> None:
        """Work every project device out again once a driver arrived or
        changed (``driver_change.changed``), and bring up each whose resolved
        record moved. A device wired through a bridge is resolved with what
        the bridge's driver said then (whether it was installed, which ports
        it has), so that driver arriving, or a reload that adds or renames a
        port, changes the device too. Panels that show a live name are sent
        what the driver calls its child entities (``ui/live_names.py``). Under
        the change lock, as a change is."""
        async with self._lock_for_a_change():
            await self._sync_devices(defer_connect=True)
            self._schedule_device_bringup()
            if self.project and names_typed(self.project):
                await self._send_panel_definition()

    async def _resync_devices(self, run: ReconcileRun) -> None:
        """The devices back on the previous project's, dialed by the
        bring-up like any other change."""
        await self._sync_devices(defer_connect=True)
        self._schedule_device_bringup()

    def _devices_not_running(self, run: ReconcileRun) -> list[FailedPart]:
        """Each project device the project has not turned off that no driver
        runs after the sync, which tries every one of them again, with why
        (the device manager's record)."""
        return [
            FailedPart(DEVICE, device.id, *why)
            for device in self.project.devices
            if (why := self.devices.why_not_running(device.id)) is not None
        ]

    async def _follow_plugins(self, run: ReconcileRun) -> None:
        # Read before the sync, which stops the running ones: those hear it
        # from their own stop(), and none is told twice.
        switched_off = self._switched_off_while_stopped(run.plugins_on_before)
        run.plugin_moves = await self._sync_plugins()
        for plugin_id in switched_off:
            await self.plugin_loader.switched_off_while_stopped(
                plugin_id, self.project.plugins[plugin_id].config,
            )

    def _switched_off_while_stopped(self, on_before: frozenset[str]) -> list[str]:
        """The plugins this change switches off that are not running to be
        stopped (a start that failed, a plugin stopped after its callbacks
        kept failing): turned on in the project before and turned off now.
        An enable door's record of a failed start is no such change: it is
        saved without a reconcile (``core/plugin_enable.py``). An undo tells
        none: it puts entries back."""
        return [
            plugin_id for plugin_id, entry in self.project.plugins.items()
            if plugin_id in on_before and not entry.enabled
            and not self.plugin_loader.is_running(plugin_id)
        ]

    async def _resync_plugins(self, run: ReconcileRun) -> None:
        """The plugins back on the previous project's entries: a config the
        change handed one is handed back."""
        await self._sync_plugins()

    def _plugins_not_running(self, run: ReconcileRun) -> list[FailedPart]:
        """Each plugin the project turns on that is not running after the
        sync, which starts every one of them that is not, with why (the
        plugin loader's status)."""
        return [
            FailedPart(PLUGIN, plugin_id, *why)
            for plugin_id, entry in self.project.plugins.items()
            if entry.enabled
            and (why := self.plugin_loader.why_not_running(plugin_id)) is not None
        ]

    async def _follow_definitions(self, run: ReconcileRun) -> None:
        self._load_macro_definitions(
            macros=run.diff.macros, groups=run.diff.device_groups,
        )

    async def _start_changed_triggers(self, run: ReconcileRun) -> None:
        # What of each trigger outlives the rebuild is core/trigger_records'
        # rule: a trigger still in the project keeps its cooldown, last run
        # and last scheduled fire, and one defined as it was keeps a fire
        # waiting in it; a fire waiting on a trigger the change altered or
        # deleted is ended, with trigger.skipped project_changed. Startup
        # triggers re-fire only when a whole new project arrives; an
        # edit-save must not re-run power-on automation.
        await self._restart_triggers(fire_startup=run.origin is ProjectOrigin.LOAD)

    async def _follow_bindings(self, run: ReconcileRun) -> None:
        # A binding writes its source's value into the variable at once.
        values = self.state.get_namespace("var.")
        run.bound_before = {
            v.id: values[v.id] for v in self.project.variables
            if v.source_key and v.id in values
        }
        self._rebind_variables()

    async def _restore_bindings(self, run: ReconcileRun) -> None:
        """Each variable the change bound back on the value it had, then the
        previous project's bindings, which write their own sources' values."""
        for var_id, value in run.bound_before.items():
            self.state.set(f"var.{var_id}", value, source="system")
        self._rebind_variables()

    async def _follow_scripts(self, run: ReconcileRun) -> None:
        if not self.scripts:
            return
        if run.origin is ProjectOrigin.LOAD:
            # A new project can replace script FILES while the configs
            # stay identical (library open, backup restore) — only a
            # full reload is safe here.
            self._reload_every_script()
            return
        # Per-script: unchanged scripts keep their handlers and
        # timer phase; a failed re-import keeps the old version.
        for script_id in run.diff.scripts_to_unload:
            self.scripts.unload_script(script_id)
        for cfg in run.diff.scripts_to_reload:
            self._reload_script(cfg)

    async def _restore_scripts(self, run: ReconcileRun) -> None:
        """After a load, every script reloaded from the previous project;
        after an edit, each script it touched back on its previous config,
        or unloaded when the edit added it."""
        if not self.scripts:
            return
        if run.origin is ProjectOrigin.LOAD:
            self._reload_every_script()
            return
        previous = {s.id: s.model_dump() for s in self.project.scripts}
        touched = [*run.diff.scripts_to_unload,
                   *(cfg["id"] for cfg in run.diff.scripts_to_reload)]
        for script_id in touched:
            if script_id in previous:
                self._reload_script(previous[script_id])
            else:
                self.scripts.unload_script(script_id)

    def _scripts_not_loaded(self, run: ReconcileRun) -> list[FailedPart]:
        """Each script the change loaded (every one, for a whole new project)
        that failed to, with the script engine's load error. One that fails
        to load again keeps running its previous version."""
        if not self.scripts:
            return []
        if run.origin is ProjectOrigin.LOAD:
            loaded = [s.id for s in self.project.scripts]
        else:
            loaded = [cfg["id"] for cfg in run.diff.scripts_to_reload]
        errors = self.scripts.get_load_errors()
        return [FailedPart(SCRIPT, sid, LOAD_FAILED, errors[sid]) for sid in loaded if sid in errors]

    def _reload_every_script(self) -> None:
        self.scripts.reload_scripts([s.model_dump() for s in self.project.scripts])

    def _reload_script(self, cfg: dict) -> None:
        result = self.scripts.reload_script(cfg)
        if result.get("status") == "error":
            log.error(
                f"Script '{cfg.get('id')}' failed to reload: "
                f"{result.get('error')}"
            )

    async def _follow_isc(self, run: ReconcileRun) -> None:
        await self._reload_isc()

    # --- Shared with the start ------------------------------------------

    def _load_macro_definitions(self, *, macros: bool, groups: bool) -> None:
        """Hand the macro engine the project's macros, its device groups, or
        both: at a start, and for each one a change or a rollback touched."""
        if macros:
            self.macros.load_macros([m.model_dump() for m in self.project.macros])
        if groups:
            self.macros.load_groups(
                [g.model_dump() for g in self.project.device_groups]
            )

    def _load_triggers(self) -> None:
        """The trigger definitions, which live in the project's macros. Those
        of a collection that is open to be changed do not fire."""
        held = [m.model_dump() for m in self.project.macros]
        resting = self.collections.at_rest()[MACRO]
        for trigger in (t for macro in held if macro["id"] in resting for t in macro["triggers"]):
            trigger["enabled"] = False
        self.triggers.load_triggers(held)

    async def _restart_triggers(self, *, fire_startup: bool) -> None:
        self._load_triggers()
        await self.triggers.start(fire_startup=fire_startup)

    async def _sync_devices(self, *, defer_connect: bool = False) -> None:
        """Sync running devices with project config (add new, remove deleted, update changed).

        ``defer_connect`` registers the added/changed devices without dialing
        them, leaving that to ``DeviceManager.bring_up`` — see
        :meth:`_schedule_device_bringup`.

        Each device is worked out on its own (``core/device_sync.py``): one
        that cannot be is kept by the device manager with why, or, already
        running, keeps the settings it runs with. It is still in the project,
        so it is never removed as one that left. Which devices the system
        has is the device manager's record of each (``device_records``).
        """
        if not self.project:
            return

        self._sweep_device_logins()
        # Build merged configs (device.config + connection table overrides)
        resolved = work_out_each(self.project.devices, self.resolved_device_config)
        project_devices = resolved.configs
        known_ids = {record.device_id for record in self.devices.device_records()}
        project_ids = {d.id for d in self.project.devices}

        for device_id in known_ids - project_ids:
            await self.devices.remove_device(device_id)
            delete_device_keys(self.state, device_id)

        await keep_unresolved_at_sync(self.devices, resolved.failed)
        new_device_ids = [did for did in project_devices if did not in known_ids]
        if new_device_ids:
            await add_devices(
                self.devices, {did: project_devices[did] for did in new_device_ids},
                undialed=set(new_device_ids) if defer_connect else (), on_failure=log_failed_sync_add,
            )

        await update_changed_devices(
            self.devices, known_ids & project_devices.keys(), project_devices,
            defer_connect=defer_connect,
        )

    async def _sync_plugins(self) -> dict[str, str]:
        """Take the running plugins to the project's entries. Returns what it
        did to each plugin it moved, by id: ``stopped``, ``started``,
        ``start_failed``, or how its new config reached it
        (``PluginLoader.restart_or_apply``: ``hot_applied``, ``restarted``,
        ``start_failed``). A plugin it left as it was is not named."""
        if not self.project:
            return {}

        old_plugins = self.plugin_loader.get_known_plugin_ids()
        new_plugins = set(self.project.plugins.keys())

        moves: dict[str, str | None] = {}
        for plugin_id in old_plugins - new_plugins:
            moves[plugin_id] = await self._drop_plugin(plugin_id)
        for plugin_id in new_plugins - old_plugins:
            moves[plugin_id] = await self._add_plugin(plugin_id, self.project.plugins[plugin_id])
        for plugin_id in old_plugins & new_plugins:
            moves[plugin_id] = await self._follow_plugin_entry(
                plugin_id, self.project.plugins[plugin_id],
            )
        return {plugin_id: move for plugin_id, move in moves.items() if move is not None}

    async def _drop_plugin(self, plugin_id: str) -> str | None:
        """A plugin the project no longer has: stopped, and forgotten."""
        stopped = await self.plugin_loader.stop_plugin(plugin_id, NOT_IN_PROJECT)
        return STOPPED if stopped else None

    async def _add_plugin(self, plugin_id: str, entry) -> str | None:
        """A plugin the project gained, taken as a start takes it
        (``PluginLoader.start_plugins``): missing or incompatible whatever its
        entry says, otherwise started if its entry enables it."""
        return await self._start_plugin_entry(plugin_id, entry)

    async def _start_plugin_entry(self, plugin_id: str, entry) -> str | None:
        """``start_plugins`` for one entry: ``started`` or ``start_failed``
        when it tried to start the plugin, None when it did not (turned off,
        missing, incompatible)."""
        tried = await self.plugin_loader.start_plugins({plugin_id: entry})
        if plugin_id not in tried:
            return None
        return STARTED if tried[plugin_id] else START_FAILED

    async def _follow_plugin_entry(self, plugin_id: str, entry) -> str | None:
        """A plugin the project still has: stopped, started, or handed its
        new config, as its entry now says."""
        was_running = self.plugin_loader.is_running(plugin_id)
        if was_running and not entry.enabled:
            await self.plugin_loader.stop_plugin(plugin_id, SWITCHED_OFF)
            return STOPPED
        if not was_running and entry.enabled:
            return await self._start_plugin_entry(plugin_id, entry)
        if was_running and self.plugin_loader.config_differs(plugin_id, entry.config):
            return await self._hand_plugin_config(plugin_id, entry.config)
        return None

    async def start_plugin_left_stopped(self, plugin_id: str) -> str | None:
        """Start a plugin its entry turns on that is not running (a start
        that failed, a plugin stopped after its callbacks kept failing), as
        a change to the plugins starts it: by the plugins stage's own step,
        under the reload lock, with what the plugin saves or edits meanwhile
        waiting behind it (``_lock_for_a_change``). For a door whose change
        to the project had nothing to follow (``core/plugin_enable.py``);
        the project is not changed. Returns ``started`` or ``start_failed``,
        None when there was nothing to start."""
        async with self._lock_for_a_change():
            entry = self.project.plugins.get(plugin_id) if self.project else None
            if entry is None:
                return None
            return await self._follow_plugin_entry(plugin_id, entry)

    async def _hand_plugin_config(self, plugin_id: str, config: dict) -> str:
        # The plugin's on_config_changed hot-apply hook first, else a
        # restart; the one place a running plugin is handed a new config.
        outcome = await self.plugin_loader.restart_or_apply(plugin_id, config)
        if outcome == START_FAILED:
            log.error(
                f"Plugin '{plugin_id}' failed to restart after a "
                f"config change and is stopped"
            )
        return outcome

    def take_device_settings(self, device_id: str, delta: dict) -> None:
        """THE way a device's settings saved without a reconcile (a setup
        action's update, a setting the device fills in) reach the running
        system, once the file holds them: merged into the live driver and
        into the config the device manager compares with the project
        (``merge_live_config``), so the next reconcile reads no edit; then
        what an applied change does for them besides that compare. The
        ports devices push to are recorded again, and a bring-up round is
        asked for, which points a simulated device back at the simulator
        its new address replaced and starts again a simulator whose
        settings drifted."""
        self.devices.merge_live_config(device_id, delta)
        self._record_push_ports()
        self._schedule_device_bringup()

    def _schedule_device_bringup(self) -> None:
        """Ask for a device bring-up round, starting the worker if it is idle.

        The reconcile registers devices and returns; this is what actually
        puts them on the wire, outside the request that saved the project.
        Deliberately fire-and-forget from the caller's point of view — a
        device that will not connect is normal, and is reported through its
        ``offline_reason`` and the reconnect loop like any other.
        """
        self._bringup_requested = True
        if self._bringup_task is None or self._bringup_task.done():
            self._bringup_task = asyncio.ensure_future(self._device_bringup_worker())

    async def _device_bringup_worker(self) -> None:
        """Run bring-up rounds until nothing more is asked for.

        One worker, never two: a second save landing mid-round sets the flag
        instead of starting a concurrent pass, so the fleet is never dialed
        twice at once. The flag is consumed and the loop re-checked with no
        await in between, so a request cannot slip past the exit.
        """
        try:
            while self._bringup_requested:
                self._bringup_requested = False
                try:
                    # The simulator redirect first, so a device registered by
                    # this save dials 127.0.0.1 on its FIRST attempt rather
                    # than failing against its real address and being fixed up
                    # afterwards. At startup the first round brings back the
                    # simulation that was on when the server stopped instead.
                    if self.simulation.resume_pending:
                        await self.simulation.resume()
                    elif self.simulation.active:
                        await self.simulation.sync()
                    if self.stopping:
                        # On the way down nothing is dialed: the stop is about
                        # to disconnect every device, and a comeback the same
                        # signal cut short has left the simulated ones on
                        # their real addresses.
                        return
                    await self.devices.bring_up()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("Device bring-up after a project change failed")
        finally:
            # Cleared synchronously as the coroutine returns, so a
            # _schedule_device_bringup that runs after the loop condition was
            # last read starts a fresh worker instead of setting a flag
            # nothing will ever look at again.
            self._bringup_task = None

    async def _stop_bringup(self) -> None:
        # Stop bringing devices up. Nothing is lost: a device that never got
        # dialed is registered and offline, which is what shutdown makes of
        # every device anyway, and _stop_inner disconnects the rest.
        self._bringup_requested = False
        bringup = self._bringup_task
        if bringup is not None:
            bringup.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await bringup
            # A task cancelled before it ever ran never reaches its own
            # cleanup, so clear the slot here rather than relying on it.
            self._bringup_task = None

    async def wait_for_device_bringup(self) -> None:
        """Block until no bring-up round is pending or running.

        For callers that genuinely need the fleet up before they continue —
        starting simulation, and tests that assert on connection state after
        a save.
        """
        # ``done()`` as well as ``None``: a task cancelled before its first
        # step never runs its own cleanup, so the attribute can outlive it.
        while (task := self._bringup_task) is not None and not task.done():
            await asyncio.wait({task})
