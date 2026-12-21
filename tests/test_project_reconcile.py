"""Reconciler behavior: an incremental save touches only what changed.

Pins the scoped-reconcile contract of Engine.apply_project:

- a UI-only edit cancels no running macros, stops no triggers, never
  re-fires startup triggers, and never rescans the driver library or
  touches devices — but still broadcasts the new UI definition
- a control the edit removes (deleted or renamed) takes its ui. keys with
  it, with the triggers paused while they go when it held any; a key whose
  id never named a control stays
- a macro or device-group edit broadcasts it too: a control's action_devices
  are worked out through them
- macro edits cancel running macros and rebuild triggers WITHOUT re-firing
  startup triggers; only a whole new project (LOAD) fires them
- variable edits seed/sweep var.* keys and rebuild bindings without a
  device sync
- script edits reload only the scripts that actually changed
- a reconcile failure undoes only the stages the failed pass entered,
  and the file is left as it was: it is written only once the running
  system has taken the change, and a write that fails puts the running
  system back; every stage failing in turn is tests/test_reconcile_stages.py
- the optimistic-concurrency compare-and-set lives inside apply_project
- ProjectDiff classifies section changes and ignores derived fields
"""

import asyncio
import json
from pathlib import Path

import pytest

from openavc.core.engine import Engine, ProjectRevisionConflictError
from openavc.core.project_diff import ProjectDiff
from openavc.core.project_loader import ProjectConfig, load_project
from openavc.core.project_changes import ProjectNotAppliedError
from tests.helpers import wait_for_condition

STARTUP_MACRO = {
    "id": "m_startup",
    "name": "Power On",
    "steps": [{"action": "state.set", "key": "var.fired", "value": True}],
    "triggers": [{
        "id": "trg_startup",
        "type": "startup",
        "enabled": True,
        "delay_seconds": 0,
    }],
}


def _project_dict(*, name="P", variables=None, macros=None, scripts=None,
                  ui_elements=None, devices=None, connections=None, masters=None):
    project = {
        "openavc_version": "0.8.0",
        "project": {"id": "p", "name": name},
        "variables": variables or [],
        "macros": macros or [],
        "devices": devices or [],
        "device_groups": [],
        "connections": connections or {},
        "scripts": scripts or [],
        "plugins": {},
        "ui": {
            "settings": {},
            "pages": [
                # Built at the current version on purpose: this fixture is
                # both written to disk (and so migrated on load) and handed
                # straight to ProjectConfig. An older shape would take the two
                # paths to different UI sections and every edit would look like
                # a UI edit.
                {"id": "main", "name": "Main",
                 "snap": {"enabled": True, "x": 8.3333, "y": 12.5},
                 "elements": ui_elements or [],
                 "layouts": [{"id": "landscape", "orientation": "landscape",
                              "primary": True, "inherits": None,
                              "placements": {}, "hidden": []}]},
            ],
        },
        "isc": {"enabled": False, "shared_state": [], "peers": [], "auth_key": ""},
    }
    if masters is not None:
        project["ui"]["master_elements"] = masters
    return project


def _make_engine(tmp_path, **kwargs) -> Engine:
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(_project_dict(**kwargs)), encoding="utf-8")
    eng = Engine(str(path))
    eng.project = load_project(eng.project_path)
    eng._running = True
    return eng


async def _prime_triggers(eng) -> dict:
    """Load macros + triggers the way Engine.start() would and start them,
    counting macro executions. Returns the counter dict."""
    fire_count = {"n": 0}

    async def counting_execute(macro_id, *a, **k):
        fire_count["n"] += 1

    eng.macros.execute = counting_execute
    macros_data = [m.model_dump() for m in eng.project.macros]
    eng.macros.load_macros(macros_data)
    eng.triggers.load_triggers(macros_data)
    await eng.triggers.start()
    return fire_count


def _spy(counter: dict, key: str, wrapped=None):
    """An async callable that counts, optionally delegating to the original."""
    async def spy(*a, **k):
        counter[key] = counter.get(key, 0) + 1
        if wrapped is not None:
            return await wrapped(*a, **k)
    return spy


# ── ProjectDiff classification ──


def test_diff_identical_projects_marks_nothing_dirty():
    old = ProjectConfig(**_project_dict())
    new = ProjectConfig(**_project_dict())
    diff = ProjectDiff.compute(old, new)
    assert not diff.any_dirty
    assert not diff.requires_trigger_rebuild


def test_diff_ignores_derived_dependency_lists():
    from openavc.core.project_loader import DriverDependency

    old = ProjectConfig(**_project_dict())
    new = ProjectConfig(**_project_dict())
    new.driver_dependencies = [DriverDependency(
        driver_id="acme_widget", driver_name="Acme Widget",
        version="1.0.0", source="community",
    )]
    diff = ProjectDiff.compute(old, new)
    assert not diff.any_dirty


def test_diff_ui_only_change():
    old = ProjectConfig(**_project_dict())
    new = ProjectConfig(**_project_dict(ui_elements=[
        {"id": "btn1", "type": "button", "grid_area": {"col": 1, "row": 1}},
    ]))
    diff = ProjectDiff.compute(old, new)
    assert diff.ui
    assert not diff.requires_trigger_rebuild
    assert not (diff.devices or diff.connections or diff.variables
                or diff.macros or diff.plugins or diff.scripts or diff.isc
                or diff.project_meta or diff.device_groups)


def test_diff_none_old_project_marks_everything_dirty():
    new = ProjectConfig(**_project_dict())
    diff = ProjectDiff.compute(None, new)
    assert diff.any_dirty and diff.ui and diff.devices and diff.scripts


def test_diff_script_granularity():
    old = ProjectConfig(**_project_dict(scripts=[
        {"id": "keep", "file": "keep.py"},
        {"id": "change", "file": "change.py", "enabled": True},
        {"id": "remove", "file": "remove.py"},
    ]))
    new = ProjectConfig(**_project_dict(scripts=[
        {"id": "keep", "file": "keep.py"},
        {"id": "change", "file": "change.py", "enabled": False},
        {"id": "add", "file": "add.py"},
    ]))
    diff = ProjectDiff.compute(old, new)
    assert diff.scripts
    assert diff.scripts_to_unload == ["remove"]
    reload_ids = [c["id"] for c in diff.scripts_to_reload]
    assert sorted(reload_ids) == ["add", "change"]


# ── EDIT: UI-only save leaves the runtime alone ──


@pytest.mark.asyncio
async def test_ui_edit_does_not_disturb_runtime(tmp_path):
    """The most common save in the product — dragging a button — must not
    cancel macros, stop triggers, re-fire startup automation, rescan the
    driver library, or touch devices."""
    eng = _make_engine(tmp_path, macros=[STARTUP_MACRO])
    fire_count = await _prime_triggers(eng)
    await wait_for_condition(lambda: fire_count["n"] == 1,
                             message="startup trigger did not fire on start")

    counters: dict = {}
    real_triggers_stop = eng.triggers.stop
    eng.macros.cancel_all = _spy(counters, "cancel_all")
    eng.triggers.pause = _spy(counters, "triggers_pause")
    eng._sync_devices = _spy(counters, "sync_devices")
    eng._load_project_drivers = lambda: counters.update(
        drivers=counters.get("drivers", 0) + 1
    )

    broadcasts = []

    async def record_broadcast(msg):
        broadcasts.append(msg)

    eng.broadcast_ws = record_broadcast

    new_project = ProjectConfig(**_project_dict(
        macros=[STARTUP_MACRO],
        ui_elements=[{"id": "btn1", "type": "button",
                      "grid_area": {"col": 1, "row": 1}}],
    ))
    before = eng._project_revision
    outcome = await eng.apply_project(new_project)

    assert outcome.revision == eng._project_revision != before
    assert counters == {}, f"UI-only edit touched the runtime: {counters}"
    await asyncio.sleep(0.1)
    assert fire_count["n"] == 1, "startup trigger re-fired on a UI edit"

    types = [m["type"] for m in broadcasts]
    assert types == ["ui.definition", "project.reloaded"]
    assert broadcasts[1]["revision"] == eng._project_revision

    # The bytes landed on disk once the change was running.
    on_disk = json.loads(Path(eng.project_path).read_text(encoding="utf-8"))
    assert on_disk["ui"]["pages"][0]["elements"][0]["id"] == "btn1"

    await real_triggers_stop()


@pytest.mark.asyncio
async def test_non_ui_edit_does_not_broadcast_ui_definition(tmp_path):
    eng = _make_engine(tmp_path)
    broadcasts = []

    async def record_broadcast(msg):
        broadcasts.append(msg)

    eng.broadcast_ws = record_broadcast

    new_project = ProjectConfig(**_project_dict(name="Renamed"))
    await eng.apply_project(new_project)

    types = [m["type"] for m in broadcasts]
    assert types == ["project.reloaded"]
    assert eng.state.get("system.project_name") == "Renamed"


@pytest.mark.parametrize("edit", ["macro", "group"])
@pytest.mark.asyncio
async def test_a_macro_or_group_edit_resends_the_panel_definition(tmp_path, edit):
    """A panel marks a button whose press cannot land from the devices the
    server works out it reaches, through macros and groups. A macro or group
    edit changes that answer with no UI change, so the definition is sent
    again with the new answer."""
    button = {"id": "btn_on", "type": "button", "bindings": {"do": {"press": [
        {"action": "macro", "macro": "m_on"} if edit == "macro"
        else {"action": "group.command", "group": "g_displays", "command": "on"},
    ]}}}
    macro = {"id": "m_on", "name": "On", "steps": [], "triggers": []}
    group = {"id": "g_displays", "name": "Displays", "device_ids": []}
    base = _project_dict(macros=[macro], ui_elements=[button])
    base["device_groups"] = [group]
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(base), encoding="utf-8")
    eng = Engine(str(path))
    eng.project = load_project(eng.project_path)
    eng._running = True

    broadcasts = []

    async def record_broadcast(msg):
        broadcasts.append(msg)

    eng.broadcast_ws = record_broadcast

    edited = json.loads(json.dumps(base))
    if edit == "macro":
        edited["macros"][0]["steps"] = [
            {"action": "device.command", "device": "lobby_display", "command": "on"},
        ]
    else:
        edited["device_groups"][0]["device_ids"] = ["lobby_display"]
    await eng.apply_project(ProjectConfig(**edited))

    assert [m["type"] for m in broadcasts] == ["ui.definition", "project.reloaded"]
    element = broadcasts[0]["ui"]["pages"][0]["elements"][0]
    assert element["action_devices"] == ["lobby_display"]


# ── EDIT vs LOAD: macros, triggers, startup firing ──


@pytest.mark.asyncio
async def test_macro_edit_cancels_macros_and_rebuilds_triggers_without_startup(tmp_path):
    eng = _make_engine(tmp_path, macros=[STARTUP_MACRO])
    fire_count = await _prime_triggers(eng)
    await wait_for_condition(lambda: fire_count["n"] == 1,
                             message="startup trigger did not fire on start")

    counters: dict = {}
    eng.macros.cancel_all = _spy(counters, "cancel_all")

    second_macro = {
        "id": "m_other", "name": "Other",
        "steps": [{"action": "delay", "duration": 0.01}],
        "triggers": [],
    }
    await eng.apply_project(ProjectConfig(**_project_dict(
        macros=[STARTUP_MACRO, second_macro],
    )))

    assert counters.get("cancel_all") == 1
    # The new macro's definition is live.
    assert "m_other" in eng.macros._macros
    # The trigger rebuild kept the startup trigger loaded but did NOT re-fire.
    assert "trg_startup" in eng.triggers._triggers
    await asyncio.sleep(0.1)
    assert fire_count["n"] == 1, "startup trigger re-fired on a macro edit"

    await eng.triggers.stop()


@pytest.mark.asyncio
async def test_load_origin_fires_startup_triggers(tmp_path):
    """A whole new project arriving (reload from disk) IS a startup."""
    eng = _make_engine(tmp_path, macros=[STARTUP_MACRO])
    fire_count = await _prime_triggers(eng)
    await wait_for_condition(lambda: fire_count["n"] == 1,
                             message="startup trigger did not fire on start")

    drivers = {"n": 0}
    real_load = eng._load_project_drivers

    def counting_load():
        drivers["n"] += 1
        real_load()

    eng._load_project_drivers = counting_load

    await eng.reload_project()

    assert drivers["n"] == 1, "LOAD must rescan the driver library"
    await wait_for_condition(lambda: fire_count["n"] == 2,
                             message="startup trigger did not fire on LOAD")

    await eng.triggers.stop()


# ── EDIT: variables ──


@pytest.mark.asyncio
async def test_variable_edit_seeds_and_sweeps_without_device_sync(tmp_path):
    eng = _make_engine(tmp_path, variables=[
        {"id": "old_var", "type": "number", "default": 1},
    ])
    eng.state.set("var.old_var", 1, source="system")

    counters: dict = {}
    eng._sync_devices = _spy(counters, "sync_devices")

    await eng.apply_project(ProjectConfig(**_project_dict(variables=[
        {"id": "new_var", "type": "number", "default": 42},
    ])))

    assert eng.state.get("var.new_var") == 42, "new variable not seeded"
    assert eng.state.get("var.old_var") is None, "orphaned var key not swept"
    assert "sync_devices" not in counters, "variable edit synced devices"

    await eng.triggers.stop()


# ── A control removed: its ui. keys go with it ──


def _button(element_id: str) -> dict:
    return {"id": element_id, "type": "button", "grid_area": {"col": 1, "row": 1}}


def _label_master(element_id: str) -> dict:
    return {"id": element_id, "type": "label", "text": "Room",
            "placements": {"landscape": {"x": 0, "y": 0, "w": 10, "h": 5}}}


@pytest.mark.asyncio
async def test_a_deleted_controls_ui_keys_go_and_the_rest_stay(tmp_path):
    """The keys of a control the edit deletes go, every property of it; a
    control still in the project keeps its, and a key whose id never named a
    control (an outside client's own) is kept."""
    eng = _make_engine(tmp_path, ui_elements=[_button("power_btn"), _button("status_btn")])
    eng.state.set("ui.power_btn.visible", False, source="test")
    eng.state.set("ui.power_btn.label", "Off", source="test")
    eng.state.set("ui.status_btn.label", "Ready", source="test")
    eng.state.set("ui.flow_status.text", "kept", source="test")

    await eng.apply_project(ProjectConfig(**_project_dict(ui_elements=[_button("status_btn")])))

    assert eng.state.get_namespace("ui.power_btn.") == {}
    assert eng.state.get("ui.status_btn.label") == "Ready"
    assert eng.state.get("ui.flow_status.text") == "kept"
    await eng.triggers.stop()


@pytest.mark.asyncio
async def test_a_renamed_controls_ui_keys_go(tmp_path):
    eng = _make_engine(tmp_path, ui_elements=[_button("btn1")])
    eng.state.set("ui.btn1.visible", False, source="test")

    await eng.apply_project(ProjectConfig(**_project_dict(ui_elements=[_button("power_btn")])))

    assert eng.state.get_namespace("ui.btn1.") == {}
    assert eng.state.get_namespace("ui.power_btn.") == {}
    await eng.triggers.stop()


@pytest.mark.asyncio
async def test_a_deleted_masters_ui_keys_go(tmp_path):
    eng = _make_engine(tmp_path, masters=[_label_master("room_name")])
    eng.state.set("ui.room_name.label", "Board Room", source="test")

    await eng.apply_project(ProjectConfig(**_project_dict(masters=[])))

    assert eng.state.get("ui.room_name.label") is None
    await eng.triggers.stop()


@pytest.mark.asyncio
async def test_a_trigger_on_a_deleted_controls_key_does_not_fire(tmp_path):
    """Deleting the control is not a change of its value: a trigger watching
    one of its keys stays quiet while the key goes."""
    watcher = {
        "id": "m_watch", "name": "Watch",
        "steps": [{"action": "delay", "duration": 0.01}],
        "triggers": [{"id": "trg_watch", "type": "state_change",
                      "state_key": "ui.power_btn.label", "state_operator": "any"}],
    }
    eng = _make_engine(tmp_path, macros=[watcher], ui_elements=[_button("power_btn")])
    fire_count = await _prime_triggers(eng)
    eng.state.set("ui.power_btn.label", "Off", source="test")
    await wait_for_condition(lambda: fire_count["n"] == 1,
                             message="the trigger did not fire on a write")

    await eng.apply_project(ProjectConfig(**_project_dict(macros=[watcher])))
    await asyncio.sleep(0.1)

    assert eng.state.get("ui.power_btn.label") is None
    assert fire_count["n"] == 1, "deleting the control fired the trigger on its key"
    await eng.triggers.stop()


@pytest.mark.asyncio
async def test_deleting_a_control_with_no_keys_leaves_the_triggers_running(tmp_path):
    """A delete in the UI Builder is a UI save like a drag: unless the control
    leaves keys behind, the triggers are not paused and rebuilt for it."""
    eng = _make_engine(tmp_path, macros=[STARTUP_MACRO], ui_elements=[_button("power_btn")])
    await _prime_triggers(eng)
    counters: dict = {}
    real_stop = eng.triggers.stop
    eng.triggers.pause = _spy(counters, "triggers_pause")

    await eng.apply_project(ProjectConfig(**_project_dict(macros=[STARTUP_MACRO])))

    assert counters == {}
    await real_stop()


@pytest.mark.asyncio
async def test_a_whole_project_coming_in_ends_the_keys_of_controls_it_lacks(tmp_path):
    """A project that replaces the running one keeps the keys of the controls
    it still has (a reload of the same file keeps every one) and ends the rest."""
    from openavc.core.project_diff import ProjectOrigin

    eng = _make_engine(tmp_path, ui_elements=[_button("power_btn"), _button("status_btn")])
    eng.state.set("ui.power_btn.visible", False, source="test")
    eng.state.set("ui.status_btn.label", "Ready", source="test")

    await eng.reload_project()
    assert eng.state.get("ui.power_btn.visible") is False
    assert eng.state.get("ui.status_btn.label") == "Ready"

    await eng.apply_project(
        ProjectConfig(**_project_dict(ui_elements=[_button("status_btn")])),
        origin=ProjectOrigin.LOAD,
    )
    assert eng.state.get("ui.power_btn.visible") is None
    assert eng.state.get("ui.status_btn.label") == "Ready"
    await eng.triggers.stop()


@pytest.mark.asyncio
async def test_a_project_replacing_the_running_one_ends_every_control_key(tmp_path):
    """A replace (a restore, a library open, a blank project, an import) starts
    the controls as a start does: every key of the running project's controls
    ends, one the new project also has included. A key whose id never named a
    control stays."""
    from openavc.core.project_diff import ProjectOrigin

    eng = _make_engine(tmp_path, ui_elements=[_button("power_btn")])
    eng.state.set("ui.power_btn.visible", False, source="test")
    eng.state.set("ui.flow_status.text", "kept", source="test")

    # What core/project_replace hands in while it applies the project it swapped in.
    eng._values_coming_in = {}
    try:
        await eng.apply_project(
            ProjectConfig(**_project_dict(name="Other", ui_elements=[_button("power_btn")])),
            origin=ProjectOrigin.LOAD,
        )
    finally:
        eng._values_coming_in = None

    assert eng.state.get("ui.power_btn.visible") is None
    assert eng.state.get("ui.flow_status.text") == "kept"
    await eng.triggers.stop()


# ── EDIT: per-script reload ──


@pytest.mark.asyncio
async def test_script_edit_reloads_only_changed_scripts(tmp_path):
    from unittest.mock import MagicMock

    eng = _make_engine(tmp_path, scripts=[
        {"id": "keep", "file": "keep.py"},
        {"id": "change", "file": "change.py", "enabled": True},
        {"id": "remove", "file": "remove.py"},
    ])
    eng.scripts = MagicMock()
    eng.scripts.reload_script.return_value = {"status": "reloaded", "handlers": 1}

    await eng.apply_project(ProjectConfig(**_project_dict(scripts=[
        {"id": "keep", "file": "keep.py"},
        {"id": "change", "file": "change.py", "enabled": False},
        {"id": "add", "file": "add.py"},
    ])))

    eng.scripts.reload_scripts.assert_not_called()
    eng.scripts.unload_script.assert_called_once_with("remove")
    reloaded = [c.args[0]["id"] for c in eng.scripts.reload_script.call_args_list]
    assert sorted(reloaded) == ["add", "change"], (
        "only the changed and added scripts may reload"
    )


@pytest.mark.asyncio
async def test_load_origin_uses_full_script_reload(tmp_path):
    """LOAD can replace script files while configs stay identical (library
    open, backup restore) — only a full script reload is safe."""
    from unittest.mock import MagicMock

    eng = _make_engine(tmp_path, scripts=[{"id": "keep", "file": "keep.py"}])
    eng.scripts = MagicMock()

    await eng.reload_project()

    eng.scripts.reload_scripts.assert_called_once()
    eng.scripts.reload_script.assert_not_called()

    await eng.triggers.stop()


# ── Optimistic concurrency ──


@pytest.mark.asyncio
async def test_apply_project_occ_conflict(tmp_path):
    eng = _make_engine(tmp_path)
    current = eng._project_revision

    with pytest.raises(ProjectRevisionConflictError):
        await eng.apply_project(
            ProjectConfig(**_project_dict(name="Stale")),
            expected_revision="a-token-from-another-run",
        )

    assert eng._project_revision == current
    assert eng.project.project.name == "P"

    outcome = await eng.apply_project(
        ProjectConfig(**_project_dict(name="Fresh")),
        expected_revision=current,
    )
    assert outcome.revision == eng._project_revision != current
    assert eng.project.project.name == "Fresh"


# ── Scoped rollback ──


@pytest.mark.asyncio
async def test_failed_variable_edit_rolls_back_scoped(tmp_path):
    """A reconcile failure on a variables-only edit restores the runtime
    (project, revision, trigger listeners) without re-syncing devices, and
    the file still holds the project that runs."""
    eng = _make_engine(
        tmp_path,
        variables=[{"id": "v1", "type": "number", "default": 1}],
        macros=[{
            "id": "m1", "name": "M1",
            "steps": [{"action": "state.set", "key": "var.x", "value": 1}],
            "triggers": [{
                "id": "trg_state", "type": "state_change", "enabled": True,
                "state_key": "var.v1", "state_operator": "any",
            }],
        }],
    )
    fire_count = await _prime_triggers(eng)
    baseline_subs = len(eng.triggers._state_sub_ids)
    assert baseline_subs == 1

    counters: dict = {}
    eng._sync_devices = _spy(counters, "sync_devices")

    def boom():
        raise RuntimeError("validation rebuild failed")

    eng._register_variable_validation = boom

    before = eng._project_revision
    with pytest.raises(ProjectNotAppliedError, match="validation rebuild failed"):
        await eng.apply_project(ProjectConfig(**_project_dict(
            variables=[{"id": "v1", "type": "number", "default": 2}],
            macros=eng.project.model_dump(mode="json")["macros"],
        )))

    # Runtime rolled back: revision and project restored, no device sync,
    # trigger listeners intact (not stacked, not lost).
    assert eng._project_revision == before
    assert eng._revision_counter == 0
    assert eng.project.variables[0].default == 1
    assert "sync_devices" not in counters, "scoped rollback synced devices"
    assert len(eng.triggers._state_sub_ids) == baseline_subs

    # Nothing was written: the file is what runs.
    on_disk = json.loads(Path(eng.project_path).read_text(encoding="utf-8"))
    assert on_disk["variables"][0]["default"] == 1
    assert fire_count["n"] == 0, "no macro may fire during a rollback"

    await eng.triggers.stop()


def _crash_copy(eng) -> Path:
    return Path(eng.project_path).with_suffix(".avc.bak")


@pytest.mark.asyncio
async def test_the_file_is_written_once_the_running_system_has_taken_the_change(tmp_path):
    """While the reconcile runs, the file still holds the project before it;
    once the change runs, the file holds it."""
    eng = _make_engine(tmp_path, variables=[{"id": "v1", "type": "number", "default": 1}])
    seen_during: list = []
    follow = eng._follow_variables

    async def look_at_the_file(run):
        await follow(run)
        seen_during.append(json.loads(Path(eng.project_path).read_text())["variables"][0]["default"])

    eng._follow_variables = look_at_the_file

    await eng.apply_project(ProjectConfig(**_project_dict(
        variables=[{"id": "v1", "type": "number", "default": 2}],
    )))

    assert seen_during == [1]
    on_disk = json.loads(Path(eng.project_path).read_text(encoding="utf-8"))
    assert on_disk["variables"][0]["default"] == 2


@pytest.mark.asyncio
async def test_a_change_that_fails_leaves_the_crash_copy_as_it_was(tmp_path):
    eng = _make_engine(tmp_path, variables=[{"id": "v1", "type": "number", "default": 1}])
    _crash_copy(eng).write_text("the copy from the last save", encoding="utf-8")

    def boom():
        raise RuntimeError("validation rebuild failed")

    eng._register_variable_validation = boom
    with pytest.raises(ProjectNotAppliedError, match="validation rebuild failed"):
        await eng.apply_project(ProjectConfig(**_project_dict(
            variables=[{"id": "v1", "type": "number", "default": 2}],
        )))

    assert _crash_copy(eng).read_text(encoding="utf-8") == "the copy from the last save"


@pytest.mark.asyncio
async def test_a_write_that_fails_puts_the_running_system_back(tmp_path, monkeypatch):
    """A full disk after the system took the change: the runtime goes back
    to the project before it, the save's own error is raised, the revision
    does not move and nothing is announced."""
    import errno

    from openavc.core.project_loader import ProjectSaveError

    eng = _make_engine(tmp_path, variables=[{"id": "v1", "type": "number", "default": 1}])
    eng._start_variables()
    before_bytes = Path(eng.project_path).read_bytes()
    broadcasts = []

    async def record_broadcast(msg):
        broadcasts.append(msg)

    async def no_room(path, project):
        raise ProjectSaveError(OSError(errno.ENOSPC, "No space left on device"))

    eng.broadcast_ws = record_broadcast
    monkeypatch.setattr("openavc.core.project_changes.save_project_async", no_room)
    before = eng._project_revision

    with pytest.raises(ProjectNotAppliedError, match="disk is full"):
        await eng.apply_project(ProjectConfig(**_project_dict(
            variables=[{"id": "v1", "type": "number", "default": 1},
                       {"id": "v2", "type": "number", "default": 7}],
        )))

    assert [v.id for v in eng.project.variables] == ["v1"]
    assert not eng.state.has("var.v2")
    assert eng._project_revision == before
    assert eng._revision_counter == 0
    assert broadcasts == []
    assert Path(eng.project_path).read_bytes() == before_bytes


# ── LOAD: a driver file copied into the driver folder by hand ──

FOUND_DRIVER = (
    "id: acme_found\n"
    "name: Acme Found\n"
    "manufacturer: Acme\n"
    "category: utility\n"
    "version: 1.0.0\n"
    "transport: tcp\n"
    "commands:\n"
    "  power_on: {label: On, send: \"P\\r\", params: {}}\n"
)


@pytest.fixture
def driver_folder(tmp_path, monkeypatch):
    """An empty driver folder, the found driver's registration removed
    afterwards, and what the driver change's follow-up was asked."""
    from openavc import system_config
    from openavc.drivers import driver_change
    from openavc.drivers.registry import unregister_driver

    repo = tmp_path / "driver_repo"
    repo.mkdir()
    monkeypatch.setattr(system_config, "DRIVER_REPO_DIR", repo)
    followed: list[tuple[tuple[str, ...], bool, bool]] = []
    holder: dict = {}

    async def follow(*driver_ids, gone=(), rebuild=True):
        followed.append((driver_ids, rebuild, holder["engine"]._reload_lock.locked()))

    monkeypatch.setattr(driver_change, "changed", follow)
    yield repo, followed, holder
    unregister_driver("acme_found")


@pytest.mark.asyncio
async def test_a_driver_a_reload_finds_is_followed_once_the_change_is_done(tmp_path, driver_folder):
    """Discovery and the simulation learn of it, the devices are not built
    again (the load has just built them), and only once the change has
    let go of its lock."""
    repo, followed, holder = driver_folder
    eng = holder["engine"] = _make_engine(tmp_path)
    (repo / "acme_found.avcdriver").write_text(FOUND_DRIVER, encoding="utf-8")

    await eng.reload_project()
    assert followed == [(("acme_found",), False, False)]

    await eng.reload_project()
    assert len(followed) == 1, "a driver already registered is not found again"


@pytest.mark.asyncio
async def test_a_driver_found_by_a_reload_that_fails_is_still_followed(tmp_path, driver_folder):
    """The undo of a failed change leaves a driver found on disk registered,
    so it is followed all the same."""
    repo, followed, holder = driver_folder
    eng = holder["engine"] = _make_engine(tmp_path)
    (repo / "acme_found.avcdriver").write_text(FOUND_DRIVER, encoding="utf-8")

    async def broken(run):
        raise RuntimeError("validation rebuild failed")

    eng._follow_variables = broken
    with pytest.raises(ProjectNotAppliedError):
        await eng.reload_project()
    assert followed == [(("acme_found",), False, False)]
