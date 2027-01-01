"""Project, library, backup, and log REST API endpoints."""

import asyncio
import json
from pathlib import Path
from collections.abc import Callable, Iterable
from typing import Any, Literal

from openavc.api.host_policy import PanelRoute, ProgrammerRoute
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from openavc.api._engine import _get_engine
from openavc.api.error_messages import INVALID_PROJECT, describe_not_running
from openavc.api.errors import (
    api_error as _api_error, change_failure_error, failed_write_answered, validation_failed,
)
from openavc.api.models import (
    LibraryDuplicateRequest,
    LibraryOpenRequest,
    LibraryReplaceRequest,
    LibrarySaveRequest,
    LibraryUpdateRequest,
    LiveNameChoicesRequest,
    LiveNamesRequest,
    LoginsPassphraseRequest,
    PanelUnlockRequest,
)
from openavc.core.client_origin import OPERATION_HEADER, parse_client_id
from openavc.core.command_params import (
    file_command_check,
    missing_params_check,
    required_refusal_check,
    unsaved_value_check,
)
from openavc.core.device_config import resolve_device_config
from openavc.core.engine import ProjectRevisionConflictError
from openavc.core.not_connected import not_chosen
from openavc.core.project_loader import ProjectConfig
from openavc.drivers.child_ids import child_display_name
from openavc.drivers import plugin_drivers
from openavc.drivers.driver_change import announce, holding
from openavc.ui.live_names import beside_key
from openavc.ui.matrix_inference import propose_matrices
from openavc.ui.matrix_model import resolve_matrix_config
from openavc.utils.log_buffer import get_log_buffer
from openavc.drivers.registry import child_types_of, get_driver_class, is_driver_registered

router = APIRouter(route_class=ProgrammerRoute)
open_router = APIRouter(route_class=PanelRoute)


# --- Panel lock ---


@open_router.post("/panel/unlock")
async def panel_unlock(body: PanelUnlockRequest) -> dict[str, Any]:
    """Check a panel lock PIN. Open, because a panel holds no programmer
    credential (it is admitted by the panel gate, never by a password).

    The lock used to be enforced entirely in the browser against a value the
    same server had published to it: ``ui.definition`` carried
    ``settings.lock_code`` to every panel on the LAN, and `panel.js` compared
    the typed attempt against it. Reading the PIN off a panel took a developer
    console, not an exploit, and the Builder labels the field "Lock Code (PIN)"
    with nothing saying it was a courtesy.

    So the PIN stays on the server and only the verdict travels. A wrong PIN is
    `200 {"success": false}` rather than a 4xx — the house shape for a command
    that can fail at 200, and one answer means one thing for a panel to read.
    A project with no PIN set answers the same way, and nothing else is in the
    reply. Strict rate-limit tier: a six-digit PIN is worth guessing at if the
    guessing is free.
    """
    return {"success": _get_engine().panel_lock_accepts(body.code)}


# --- Project ---


@router.get("/project")
async def get_project() -> JSONResponse:
    """Get the full project configuration with ETag for concurrency control."""
    engine = _get_engine()
    if engine.project:
        data = engine.project.model_dump(mode="json")
        return JSONResponse(
            content=data,
            headers={"ETag": f'"{engine._project_revision}"'},
        )
    raise HTTPException(status_code=404, detail="No project loaded")


@router.get("/ui/resolved")
async def get_resolved_ui() -> dict[str, Any]:
    """The saved UI as a panel receives it, with every matrix expanded.

    ``/api/project`` above is the authoring copy and stays terse; this is the
    rendering copy. The panel uses it for its own first paint when it is
    embedded in the Builder and the editor has not pushed a project yet.
    """
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=404, detail="No project loaded")
    return {"ui": engine.panel_ui()}


@router.post("/ui/live-names")
async def live_names(body: LiveNamesRequest) -> dict[str, Any]:
    """What a panel is sent beside the key of each live name, by that key: the
    name typed for it in the project, and the words that are only its type and
    number. A key that is no child entity's name has nothing beside it.

    The Builder's canvas is an iframe of the panel drawing a page that is not
    saved yet, so it asks for what ``/ui/resolved`` adds to a saved one.
    """
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=404, detail="No project loaded")
    devices = {device.id: device for device in engine.project.devices}
    return {"names": {key: beside_key(key, devices, child_types_of) for key in body.keys}}


@router.post("/ui/live-names/choices")
async def live_name_choices(body: LiveNameChoicesRequest) -> dict[str, Any]:
    """The names a control being edited can show as its live name (``choices``):
    those of the child entities its own actions and values name, the likeliest
    first. ``rows`` has the one each of its options or items stands for, in
    their order, None for a row that is no child entity. ``every`` has each one
    in the project, where the control or its rows name none yet. ``chosen`` says
    whose each key it was given is, None for a key that is no such name."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=404, detail="No project loaded")
    return engine.collections.name_choices(body.element, body.chosen).as_sent()


@router.post("/ui/resolve-matrix")
async def resolve_matrix_configs(request: Request) -> dict[str, Any]:
    """Expand matrix configs the Builder is still editing.

    The Builder holds unsaved edits, so it cannot ask for the saved project's
    resolution -- and it must not resolve locally, because its canvas is an
    iframe of the real panel and the panel reads resolved lists only (D6). So it
    posts the configs it is about to draw and gets them back expanded, keyed by
    element id.

    Configs rather than the whole project: this is called while somebody types,
    and a matrix config is the only part of a page that has anything to expand.
    """
    body = await request.body()
    if len(body) > 1024 * 1024:
        raise HTTPException(status_code=413, detail="Too many matrix configs (max 1 MB)")
    try:
        payload = json.loads(body or b"{}")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON: {e}") from e
    configs = payload.get("configs") if isinstance(payload, dict) else None
    if not isinstance(configs, dict):
        raise HTTPException(status_code=400, detail="Expected {\"configs\": {id: config}}")
    return {
        "configs": {
            str(element_id): resolve_matrix_config(config)
            for element_id, config in configs.items()
        }
    }


def _first_said(checks: Iterable[Callable[[dict[str, Any]], str | None]], action: dict[str, Any]) -> str | None:
    """What the first of these checks that has something to say of an action says."""
    return next((said for check in checks if (said := check(action))), None)


@router.post("/ui/validate-actions")
async def validate_ui_actions(request: Request) -> dict[str, Any]:
    """Which of these bindings name a command the device would refuse.

    The Builder's Validate is the check somebody runs before handing a room
    over, and until now it could not ask this question at all: it holds the
    project, not the drivers, so a control bound to a real command with its
    required parameters left empty passed as "No Issues" while every press was
    refused with "Set Fader: Channel is required."

    The rules are not sent to the browser to run, for the reason the macro
    lint already records: only this side knows what each installed driver
    declares, and a second copy of the rule in TypeScript is what drifts. So
    the Builder posts the actions it is holding -- unsaved, keyed by whatever
    it wants them back under, exactly like ``/ui/resolve-matrix`` above -- and
    gets sentences.

    A key with nothing wrong is simply absent, and so is one whose device has
    no driver loaded: a page is very often built before the hardware is on the
    bench, and a gate that complained then would stop being read.
    """
    body = await request.body()
    if len(body) > 1024 * 1024:
        raise HTTPException(status_code=413, detail="Too many actions (max 1 MB)")
    try:
        payload = json.loads(body or b"{}")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON: {e}") from e
    actions = payload.get("actions") if isinstance(payload, dict) else None
    if not isinstance(actions, dict):
        raise HTTPException(status_code=400, detail='Expected {"actions": {key: action}}')

    engine = _get_engine()
    check = missing_params_check(
        getattr(engine, "devices", None), getattr(engine, "project", None),
    )
    file_check = file_command_check(
        getattr(engine, "devices", None), getattr(engine, "project", None),
    )
    unsaved = unsaved_value_check(
        getattr(engine, "devices", None), getattr(engine, "project", None),
    )
    required = required_refusal_check(
        getattr(engine, "devices", None), getattr(engine, "project", None),
    )
    issues: dict[str, list[str]] = {}
    for key, action in actions.items():
        if not isinstance(action, dict):
            continue
        # The runtime's own sentence, so the warning here and the refusal on
        # the panel are word for word the same thing. A command that takes or
        # hands back a file cannot run from a panel at all, so that is the
        # one thing said about it.
        # A value saved on another system that this one does not have is
        # refused at the press in its own sentence too (core/saved_params.py).
        # So is what an added collection left to be chosen (core/not_connected.py).
        refused = _first_said((not_chosen, file_check, unsaved), action)
        if refused:
            issues[str(key)] = [refused]
            continue
        missing = check(action) or ()
        if missing:
            issues[str(key)] = [required(action, name) for name in missing]
    return {"issues": issues}


@router.get("/ui/matrix-proposals/{device_id}")
async def get_matrix_proposals(device_id: str) -> dict[str, Any]:
    """What this device says about its own routing, as matrices somebody could apply.

    The Builder's "Set up from a device" picker. Everything a matrix needs is
    already in the driver -- which child type holds the destinations, which
    property on it holds the routed source, which command routes -- and typing
    it again by hand is how an 8x8 shipped as a dead 4x4.

    Read from the LIVE driver rather than from its file, for two reasons that
    both bite: ``atlona_ome_ms``, ``biamp_tesira_ttp`` and ``symetrix_composer``
    build their DRIVER_INFO programmatically, so a file reader sees an empty
    driver; and a running instance knows which ports actually registered, which
    is the difference between "a 16x16 frame" and "the eight outputs this unit
    has". A device with no live driver falls back to its registered class, which
    still answers for every driver that declares its shape in the file.

    A proposal is a proposal (matrix plan D3): the caller ticks, renames and
    reorders, and what lands in the project is an explicit list.
    """
    engine = _get_engine()
    if not engine.project or not any(d.id == device_id for d in engine.project.devices):
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")

    driver = engine.devices.get_driver(device_id)
    children: dict[str, list[dict[str, Any]]] = {}
    if driver is not None:
        driver_info = getattr(driver, "DRIVER_INFO", {}) or {}
        # The device's own settings, because a declarative driver covering a
        # family of frames sizes its roster from one of them -- an SIS frame
        # with Output Count 4 has four outputs before it is ever plugged in.
        config = dict(getattr(driver, "config", None) or {})
        for child_type in driver.get_child_entity_types():
            children[child_type] = [
                {
                    "local_id": local_id,
                    "local_id_padded": driver.format_child_id(child_type, local_id),
                    "label": child_label(
                        engine,
                        device_id,
                        child_type,
                        driver.format_child_id(child_type, local_id),
                        driver,
                        local_id,
                    ),
                    # `online` is platform-reserved on every registered child, so
                    # this asks the same question of every driver. It is here
                    # because a roster can list a port the device cannot reach --
                    # an MXNet CBOX keeps an endpoint after it leaves the rack --
                    # and the picker offered that one looking exactly like the
                    # ones that are plugged in.
                    "online": (driver.get_child_state(child_type, local_id) or {}).get(
                        "online", True,
                    ),
                }
                for local_id in driver.list_children(child_type)
            ]
    else:
        # Orphaned, disabled, or simply not started. The class still declares
        # its child types and commands, so a panel can be drawn against a device
        # that is not powered on -- which is most of them, at the point somebody
        # is drawing the panel.
        device = next(d for d in engine.project.devices if d.id == device_id)
        driver_class = get_driver_class(device.driver)
        driver_info = getattr(driver_class, "DRIVER_INFO", {}) or {}
        # Resolved the same way the device manager would have, so an orphan and
        # a running device size their rosters from the same numbers.
        config = resolve_device_config(device, engine.project).get("config", {})

    return {
        # "live" is whether any port actually REGISTERED, not whether a driver
        # object exists. A configured-but-unconnected switcher has a driver and
        # an empty roster, and answering "live" for that one is how a 4x4 on the
        # bench offers a perfectly convincing sixteen outputs.
        "device_id": device_id,
        "live": any(children.values()),
        "proposals": propose_matrices(device_id, driver_info, children, config),
    }


def child_label(
    engine: Any,
    device_id: str,
    child_type: str,
    padded: str,
    driver: Any = None,
    local_id: Any = None,
) -> str:
    """What to call one child, or "" to let the picker name it.

    The project label first, then the name the device reports under the type's
    ``label_field`` — the shared precedence in ``drivers/child_ids``, which is
    also what every param picker in the IDE renders.

    Reading only the project label (which this did until 2026-08-16) is wrong
    for exactly the rosters this picker exists to serve: a device-enumerated
    one, where the names live on the device and nobody has typed them into the
    project. An MXNet CBOX offered "Encoder 1 / Encoder 2" here while the param
    picker beside it showed the real endpoint names off the same children.
    """
    stored = ""
    for device in engine.project.devices:
        if device.id == device_id:
            entry = device.child_entities.get(child_type, {}).get(padded)
            stored = entry.label if entry else ""
            break
    if driver is None:
        return stored
    return child_display_name(
        stored,
        driver.get_child_state(child_type, local_id),
        driver.get_child_entity_types().get(child_type),
    )


@router.post("/project/reload")
async def reload_project() -> dict[str, Any]:
    """Reload project.avc from disk. A file that is not a valid project is
    refused by field (``ProjectInvalidError``); one that is not JSON, by
    where it stops being JSON."""
    engine = _get_engine()
    try:
        await engine.reload_project()
    except json.JSONDecodeError as e:
        raise HTTPException(
            status_code=422,
            detail=f"The project file is not valid JSON (line {e.lineno}, column {e.colno}). Correct it and reload again.",
        ) from e
    return {"status": "reloaded"}


@router.post("/project/recovery/dismiss")
async def dismiss_recovery_notice() -> dict[str, Any]:
    """Clear the notice left by a project recovery at startup.

    The record stays through restarts until this is called, so dismissing is
    the acknowledgement that somebody has read it.
    """
    from openavc.core import project_recovery

    engine = _get_engine()
    cleared = project_recovery.dismiss(engine.state, engine.project_path.parent)
    return {"status": "dismissed", "cleared": cleared}


@router.get("/project/update-notice")
async def get_update_notice() -> dict[str, Any]:
    """What loading the running project changed in it, and found, when it
    came from an earlier release; ``notes`` is empty when there is nothing to
    say. Stays until dismissed."""
    from openavc.core import project_update

    engine = _get_engine()
    record = project_update.read(engine.project_path.parent) or {}
    return {"at": record.get("at", ""), "notes": record.get("notes", [])}


@router.post("/project/update-notice/dismiss")
async def dismiss_update_notice() -> dict[str, Any]:
    """Clear the notice of what loading the running project changed."""
    from openavc.core import project_update

    engine = _get_engine()
    cleared = project_update.dismiss(engine.state, engine.project_path.parent)
    return {"status": "dismissed", "cleared": cleared}


def _migrated_body(body: dict[str, Any], mode: str) -> tuple[ProjectConfig, Any]:
    """A whole project document as this release reads it, and what its
    migration changed (``core/sent_project.py``, which a cloud push reads
    one with too), refused in this route's words. An import is repaired as a
    load is (core/saved_values.py), where a save refuses a value past a
    bound."""
    from openavc.core import sent_project

    try:
        return sent_project.read_sent_project(body, repair=mode == "import")
    except sent_project.ProjectVersionMissingError:
        # Every legitimate producer (the IDE, exports, the library, the
        # seed) includes the field, so its absence is a caller bug.
        raise HTTPException(
            status_code=422,
            detail="Project body is missing 'openavc_version'. Send the whole "
                   "document from GET /api/project, version field included.",
        )
    except ValidationError as e:
        # The field list is the whole repair story for whoever sent this --
        # a person, an integration, or the AI writing a project section.
        raise validation_failed(422, INVALID_PROJECT, e)
    except Exception as e:
        raise _api_error(422, "Invalid project configuration", e)


@router.put("/project")
async def save_project_config(request: Request, mode: Literal["edit", "import"] = "edit") -> dict[str, Any]:
    """Save a full project configuration, then reload.

    Supports optimistic concurrency via If-Match header containing the
    ETag from a previous GET.  A mismatch means another client saved
    since this client last loaded — returns 409 Conflict. The Import action
    passes mode=import to load a replacement project; ordinary saves retain
    active built-in reference protections. Both paths validate before writing.
    A change the running system could not take is a 500 that says so
    (``code`` ``not_applied``); one that runs with a part it could not start
    lists each under ``not_running``.
    """
    max_body = 10 * 1024 * 1024
    content_length = request.headers.get("content-length")
    try:
        if content_length and int(content_length) > max_body:
            raise HTTPException(status_code=413, detail="Project file too large (max 10 MB)")
    except (ValueError, TypeError):
        pass
    raw = await request.body()
    if len(raw) > max_body:
        raise HTTPException(status_code=413, detail="Project file too large (max 10 MB)")
    import json as _json
    try:
        body = _json.loads(raw)
    except _json.JSONDecodeError:
        raise HTTPException(status_code=422, detail="Invalid JSON")
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="Project must be a JSON object")
    engine = _get_engine()

    # Optimistic concurrency: the If-Match header carrying the ETag from the
    # last GET. A `_revision` body field used to mean the same thing; it is
    # refused rather than ignored, because the project model allows extra
    # fields (it would otherwise be persisted into the saved project) and
    # because a caller sending it believes it is protected from concurrent
    # saves — dropping it silently is how one session's edit disappears.
    if "_revision" in body:
        raise HTTPException(
            status_code=400,
            detail="The '_revision' body field is no longer supported. "
                   "Send the ETag from your last GET /api/project in an If-Match header.",
        )

    # The ETag is an opaque token — compared for equality and nothing else, so
    # there is no shape to reject here. A value this server never issued is a
    # 409 (it does not match the current revision), which is also the right
    # answer for one issued by an earlier run of the process.
    if_match = request.headers.get("if-match")
    expected_rev: str | None = None
    if if_match is not None:
        expected_rev = if_match.strip('"')

    project, update_notes = _migrated_body(body, mode)
    # Compare-and-set runs inside the engine, under the same lock that
    # increments the revision — checked here, two concurrent saves could
    # both pass and one edit would be silently lost.
    try:
        if mode == "import":
            prepared = _prepared_import(engine, project, update_notes)
            # Import replaces the running project, as opening one from the
            # library does: under the project lock, the revision checked
            # first, the project it replaces backed up (with no backup it is
            # refused, BackupFailed, answered by the server's handler for a
            # change that did not run), the files beside it kept when it is
            # the same project and set aside in that backup when it is not.
            outcome = await engine.replace_with(prepared, expected_revision=expected_rev)
        else:
            operation = parse_client_id(request.headers.get(OPERATION_HEADER))
            outcome = await engine.apply_named_save(project, expected_rev, operation)
            # An earlier release's document saved over this one: what its
            # migration changed joins the notice for the running project.
            engine.keep_update_notes(update_notes, replace=False)
    except ProjectRevisionConflictError as e:
        # The engine's own sentence: it is the half that knows whether another
        # writer landed a save or the caller's token is simply from an earlier
        # run of the server. A change that was not applied reaches the
        # server's own handler (main.py) in the same wording.
        raise change_failure_error(e) from e
    if mode == "import":
        return _saved_answer(engine, outcome, imported=prepared)
    return _saved_answer(engine, outcome)


def _prepared_import(engine: Any, project: ProjectConfig, update_notes: Any) -> Any:
    """An imported project file prepared to replace the running one
    (``core/project_replace.imported``), the installed equipment composed
    in. One this server's equipment refuses is a 422, before anything is
    written or backed up."""
    from openavc.core import project_replace
    from openavc.core.installed_equipment import InstalledEquipmentError

    try:
        composed = engine.installed_equipment.compose(project, for_load=True)
    except InstalledEquipmentError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return project_replace.imported(composed, update_notes)


#: What an import did with the files beside the project it replaced, by
#: ``previous_files``.
_PREVIOUS_FILES = {
    "kept": "It is the same project, so its scripts, images, custom controls, "
            "themes and saved values were kept.",
    "set_aside": "The previous project's scripts, images, custom controls, themes "
                 "and saved values were set aside in the backup taken before the "
                 "import ({backup}).",
}


def _saved_answer(engine: Any, outcome: Any, *, imported: Any = None) -> JSONResponse:
    """What a save that was applied answers: its revision as the ETag; each
    part it could not start, in the words that part's own surface shows; and
    for an import (``imported``, the project it prepared), a project from
    somewhere else, what waits for a login or a saved value this system does
    not have (``Engine.logins_waiting``), and what became of the files beside the project it replaced
    (``previous_files``, ``kept`` or ``set_aside``, and its ``notice``)."""
    content: dict[str, Any] = {"status": "saved"}
    not_running = describe_not_running(outcome.failed)
    if not_running:
        content["not_running"] = not_running
    if imported is not None:
        content.update(engine.logins_waiting())
        previous = "kept" if imported.kept_files else "set_aside"
        content["previous_files"] = previous
        content["notice"] = _PREVIOUS_FILES[previous].format(backup=imported.backup_reason)
    return JSONResponse(content=content, headers={"ETag": f'"{outcome.revision}"'})


@router.get("/project/validate-drivers")
async def validate_drivers() -> dict[str, Any]:
    """Check which drivers required by the project are available or missing."""

    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    available = []
    missing = []
    seen: set[str] = set()
    for device in engine.project.devices:
        driver_id = device.driver
        if driver_id in seen:
            continue
        seen.add(driver_id)
        if is_driver_registered(driver_id):
            available.append(driver_id)
        else:
            affected = [d.id for d in engine.project.devices if d.driver == driver_id]
            missing.append({"driver_id": driver_id, "affected_devices": affected})

    return {"available": available, "missing": missing}


@router.get("/project/export")
async def export_current_project():
    """Download the running project as a .zip bundle.

    The same bundle a library export produces: project.avc plus the scripts,
    drivers, plugins, assets and custom controls the room needs to come up on
    another machine. Built from what is on disk, so an IDE with unsaved
    changes saves before it asks for this.
    """
    from openavc.core.project_library import export_active_project_to

    engine = _get_engine()
    try:
        return await _sent_export(
            lambda folder: engine.read_project_files(
                lambda: asyncio.to_thread(export_active_project_to, folder, engine.project_path)
            )
        )
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="No project file to export")


async def _sent_export(build: Any) -> Any:
    """An export built in a file in the library's outgoing folder, off the
    event loop (``build`` of that folder, awaited, answers the file and the
    name to send it as), sent from there and removed once it is sent or the
    download is cancelled. A project of gigabytes is never held in memory."""
    from openavc.api import upload_to_disk
    from openavc.core.project_library import outgoing_folder

    folder = outgoing_folder()
    upload_to_disk.remove_left_behind(folder)
    with failed_write_answered("The project was not exported."):
        path, filename = await build(folder)
    return upload_to_disk.SentFileResponse(path, media_type="application/zip", filename=filename)


@router.post("/project/export")
async def export_current_project_with_logins(data: LoginsPassphraseRequest):
    """The running project's .zip bundle with its saved device logins sealed
    with the passphrase (core/login_bundle.py). Without logins, GET."""
    from openavc.core.login_bundle import PassphraseTooShort
    from openavc.core.project_library import NoLoginsToInclude, export_active_project_to

    engine = _get_engine()
    try:
        return await _sent_export(
            lambda folder: engine.read_project_files(
                lambda: asyncio.to_thread(export_active_project_to, folder, engine.project_path, data.passphrase)
            )
        )
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="No project file to export")
    except (PassphraseTooShort, NoLoginsToInclude) as e:
        raise HTTPException(status_code=422, detail=str(e))


# --- Project Library ---


@router.get("/library")
async def list_library() -> dict[str, Any]:
    """List all saved projects in the library."""
    from openavc.core.project_library import list_projects
    return {"projects": list_projects()}


@router.get("/library/{project_id}")
async def get_library_project(project_id: str) -> dict[str, Any]:
    """Get a saved project with script contents."""
    from openavc.core.project_library import get_project
    try:
        data, scripts = get_project(project_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found in library")
    return {"project_id": project_id, "project": data, "scripts": scripts}


def _running_project_trees(engine) -> dict[str, Path]:
    """The folders beside the running project that a library save copies
    with it (``core/project_unit``'s names), keyed as the library takes them."""
    from openavc.core import project_unit

    folder = engine.project_path.parent
    return {
        "scripts_dir": folder / project_unit.SCRIPTS_DIR,
        "assets_dir": folder / project_unit.ASSETS_DIR,
        "ui_dir": folder / project_unit.UI_DIR,
        "themes_dir": folder / project_unit.THEMES_DIR,
    }


@router.post("/library")
async def save_to_library(data: LibrarySaveRequest) -> dict[str, Any]:
    """Save the current project to the library."""
    from openavc.core.project_library import save_to_library as _save

    engine = _get_engine()
    # The running project and the files beside it read together, never
    # between a replace's swap and its load (Engine.holding_project_files).
    async with engine.holding_project_files():
        if not engine.project:
            raise HTTPException(status_code=503, detail="No project loaded")
        try:
            with failed_write_answered("The project was not saved to the library."):
                _save(data.id, engine.project, name=data.name, description=data.description,
                      **_running_project_trees(engine))
        except ValueError as e:
            raise _api_error(409, f"Library project '{data.id}' already exists", e)

    return {"status": "created", "project_id": data.id}


@router.put("/library/{project_id}")
async def replace_library_project(project_id: str, data: LibraryReplaceRequest) -> dict[str, Any]:
    """Replace a saved project with the running one, keeping its id."""
    from openavc.core.project_library import replace_in_library

    engine = _get_engine()
    async with engine.holding_project_files():
        if not engine.project:
            raise HTTPException(status_code=503, detail="No project loaded")
        try:
            with failed_write_answered("The library copy was not replaced."):
                # Off the event loop: the copy's files are written and flushed to disk.
                await asyncio.to_thread(
                    replace_in_library, project_id, engine.project, name=data.name, description=data.description,
                    **_running_project_trees(engine),
                )
        except FileNotFoundError:
            raise HTTPException(
                status_code=404, detail=f"Project '{project_id}' not found in library",
            ) from None

    return {"status": "replaced", "project_id": project_id}


@router.delete("/library/{project_id}")
async def delete_library_project(project_id: str) -> dict[str, Any]:
    """Delete a project from the library."""
    from openavc.core.project_library import delete_project

    with failed_write_answered("The project was not deleted from the library."):
        deleted = delete_project(project_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found in library")
    return {"status": "deleted", "project_id": project_id}


@router.patch("/library/{project_id}")
async def update_library_project(
    project_id: str, data: LibraryUpdateRequest
) -> dict[str, Any]:
    """Update a saved project's name and/or description."""
    from openavc.core.project_library import update_project_meta

    try:
        with failed_write_answered("The name and description were not saved."):
            update_project_meta(project_id, data.name, data.description)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found in library")

    return {"status": "updated", "project_id": project_id}


@router.post("/library/{project_id}/duplicate")
async def duplicate_library_project(
    project_id: str, data: LibraryDuplicateRequest
) -> dict[str, Any]:
    """Duplicate a saved project."""
    from openavc.core.project_library import duplicate_project

    try:
        with failed_write_answered("The project was not duplicated."):
            duplicate_project(project_id, data.new_id, data.new_name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found in library")
    except ValueError as e:
        raise _api_error(409, f"Library project '{data.new_id}' already exists", e)

    return {"status": "duplicated", "project_id": data.new_id}


@router.get("/library/{project_id}/export")
async def export_library_project(project_id: str):
    """Download a saved project as a .zip bundle."""
    from openavc.core.project_library import export_project_to

    try:
        return await _sent_export(lambda folder: asyncio.to_thread(export_project_to, folder, project_id))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found in library")


@router.post("/library/{project_id}/export")
async def export_library_project_with_logins(project_id: str, data: LoginsPassphraseRequest):
    """A saved project's .zip bundle with the device logins it would get if
    opened here, sealed with the passphrase. Without logins, GET."""
    from openavc.core.login_bundle import PassphraseTooShort
    from openavc.core.project_library import NoLoginsToInclude, export_project_to

    try:
        return await _sent_export(
            lambda folder: asyncio.to_thread(export_project_to, folder, project_id, data.passphrase)
        )
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found in library")
    except (PassphraseTooShort, NoLoginsToInclude) as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post("/library/{project_id}/logins")
async def add_imported_logins(project_id: str, data: LoginsPassphraseRequest) -> dict[str, Any]:
    """Open the sealed device logins an import of this library copy brought
    (its answer's ``sealed_logins``) and file them as the copy's own.
    Opening the copy then gives each device this system's login where it has
    one, and these for the rest."""
    import asyncio

    from openavc.core.device_logins import LoginFileUnreadable
    from openavc.core.login_bundle import WrongPassphrase
    from openavc.core.project_library import add_imported_logins as _add

    try:
        added = await asyncio.to_thread(_add, project_id, data.passphrase)
    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail="No logins from an import are waiting for this project. "
                   "Import the file again to enter its passphrase.",
        )
    except WrongPassphrase as e:
        raise HTTPException(status_code=422, detail=str(e))
    except LoginFileUnreadable as e:
        raise _api_error(
            500, "The logins could not be saved on this system. Check the server log.", e,
        )
    return {"status": "added", "devices": added}


@router.delete("/library/{project_id}/logins")
async def skip_imported_logins(project_id: str) -> dict[str, Any]:
    """Leave out the sealed device logins an import of this library copy
    brought: they are forgotten, and its devices ask for their login."""
    from openavc.core.project_library import skip_imported_logins as _skip

    _skip(project_id)
    return {"status": "skipped"}


@router.post("/library/import")
async def import_library_project(request: Request) -> dict[str, Any]:
    """Upload a .avc or .zip file to the project library.

    A .zip's drivers come in through the driver-change module, the ids they
    declare held (``driver_change.holding``) from the install to the
    announcement, and what follows any driver change follows the ones it
    installed (``driver_change.changed``: the simulation, the running
    project's devices waiting for them, Discovery), as at every other door
    that brings a driver in, whatever came of the rest of the import."""
    from openavc.core.project_library import (
        BundleInstalls,
        bring_imported_plugins,
        bundled_driver_ids,
        follow_bundle,
    )

    staged = await _received_import(request)
    try:
        filename = staged.filename or "unknown.avc"
        if not filename.endswith((".avc", ".zip")):
            raise HTTPException(status_code=422, detail="File must be .avc or .zip")
        override_id = staged.fields.get("id")

        installs = BundleInstalls()
        async with holding(*await asyncio.to_thread(bundled_driver_ids, staged.path)):
            try:
                result = await _import_into_library(staged.path, filename, override_id, installs)
            finally:
                await follow_bundle(installs)
            # Its plugins once the project is in the library: each through the
            # install transaction, which waits on pip.
            plugins = await bring_imported_plugins(staged.path, filename)
            await plugin_drivers.follow_plugins(plugins.installed)
    finally:
        staged.remove()

    return {
        "status": "imported",
        "project_id": result["id"],
        "installed_drivers": result.get("installed_drivers", []),
        "missing_drivers": result.get("missing_drivers", []),
        "installed_plugins": plugins.installed,
        "missing_plugins": result.get("missing_plugins", []),
        "warnings": result.get("warnings", []) + plugins.warnings,
        **({"sealed_logins": result["sealed_logins"]} if result.get("sealed_logins") else {}),
    }


async def _received_import(request: Request) -> Any:
    """The uploaded file, written into the library's incoming folder as it
    arrives (``api/upload_to_disk``): never held in memory or in the system's
    temporary folder, and refused before it is read when it is larger than a
    whole project can be or the disk has no room for it."""
    from openavc.api import upload_to_disk
    from openavc.core import project_library

    try:
        with failed_write_answered("The project was not imported."):
            return await upload_to_disk.receive(
                request,
                project_library.incoming_folder(),
                upload_to_disk.UploadRules(
                    file_field="file",
                    most_bytes=project_library._MAX_DECOMPRESSED_SIZE,
                    too_large=project_library.larger_than_a_project,
                    no_file="No file provided. Use 'file' field in multipart form.",
                ),
            )
    except upload_to_disk.UploadRefused as refused:
        raise HTTPException(status_code=refused.status, detail=str(refused)) from None


async def _import_into_library(
    source: Path, filename: str, override_id: Any, installs: Any,
) -> dict[str, Any]:
    """``project_library.import_into_library``, its refusals as this API answers them."""
    from openavc.core.project_library import import_into_library

    try:
        with failed_write_answered("The project was not imported."):
            return await import_into_library(source, filename, override_id, installs)
    except ValueError as e:
        raise _import_refusal(filename, e)



def _import_refusal(filename: str, e: ValueError) -> Exception:
    """An import's refusal as this API answers it. Each kind here is a
    ``ValueError``, so the order is the rule: a protected driver as it was
    raised, a file no project could be read from in the library's own words, a
    file with no openavc_version saying so, a disk with no room for
    it as a 507, a project the library has already as a 409, a file that does
    not validate with the fields at fault, and any other as a bad file."""
    from openavc.core.installed_equipment import InstalledEquipmentError
    from openavc.core.project_library import NoRoomForImport, ProjectExistsError, UnusableImport
    from openavc.core.sent_project import ProjectVersionMissingError

    if isinstance(e, UnusableImport):
        return _api_error(422, f"'{filename}' was not imported. {e}", e)
    if isinstance(e, InstalledEquipmentError):
        return e
    if isinstance(e, ProjectVersionMissingError):
        return _api_error(
            422,
            f"'{filename}' has no openavc_version, so the format it was written in is not known. "
            "Export the project again from OpenAVC, or add the openavc_version it was written for.",
            e,
        )
    if isinstance(e, NoRoomForImport):
        return _api_error(507, str(e), e)
    if isinstance(e, ProjectExistsError):
        return _api_error(
            409,
            f"The project library already has '{e.project_id}'. Delete that one from the "
            f"Project Library first, then import again.",
            e,
        )
    if isinstance(e, ValidationError):
        return validation_failed(422, f"Invalid project file '{filename}'", e)
    return _api_error(422, f"Invalid project file '{filename}'", e)


# --- Project Creation ---


@router.post("/project/open-from-library")
async def open_from_library(data: LibraryOpenRequest) -> dict[str, Any]:
    """Replace the current project with a saved project from the library.

    A copy saved with a bundle (a starter) installs the drivers it carries as
    it opens, the ids they declare held (``driver_change.holding``) from the
    first step to the announcement; the answer names the drivers and plugins
    it installed, and why each it left out was refused (``warnings``)."""
    from openavc.core.project_library import Opened, bundled_driver_ids, library_bundle

    opened = Opened()
    async with holding(*await asyncio.to_thread(bundled_driver_ids, library_bundle(data.library_id))):
        engine = await _open_library_copy(data, opened)
    return {
        "status": "created",
        "project_name": data.project_name,
        **engine.logins_waiting(),
        "installed_drivers": opened.installs.installed_drivers,
        "installed_plugins": opened.installs.installed_plugins,
        "warnings": opened.installs.warnings,
    }


async def _open_library_copy(data: LibraryOpenRequest, opened: Any) -> Any:
    """The open, from the prepare to the announcement; the engine it
    replaced the project of."""
    from openavc.core.project_library import bring_library_plugins, prepare_open
    from openavc.utils.paths import sanitize_id

    engine = _get_engine()
    project_id = sanitize_id(data.project_id or data.project_name)
    try:
        prepared = prepare_open(data.library_id, project_id, data.project_name, opened=opened)
        # Its bundle's plugins before it runs: each through the install
        # transaction, which waits on pip.
        opened.installs.add_plugins(await bring_library_plugins(data.library_id))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project '{data.library_id}' not found in library")
    except ValidationError as e:
        # A stored project that no longer validates even after migration —
        # surface a friendly 422 instead of a raw 500, nothing changed.
        raise validation_failed(
            422,
            f"Saved project '{data.library_id}' is not a valid project file",
            e,
        )
    finally:
        await _follow_bundled_drivers(opened)

    # Backed up first, under the project lock; with no backup the open is
    # refused, nothing changed (core/project_replace). Open tabs hear it as
    # project.reloaded, as every replace announces.
    await engine.replace_with(prepared)
    # Told again once the opened project runs, so the devices the driver
    # lists name on each driver are the opened project's.
    await announce()
    return engine


async def _follow_bundled_drivers(opened: Any) -> None:
    """What follows a driver change, for the drivers and plugins an open
    installed (``project_library.follow_bundle``), at once, whatever came of
    the rest of the open, and before the project reload."""
    from openavc.core.project_library import follow_bundle

    await follow_bundle(opened.installs)


@router.post("/project/create-blank")
async def create_blank(request: Request) -> dict[str, Any]:
    """Reset to an empty project."""
    from openavc.core import project_replace
    from openavc.core.project_library import create_blank_project
    from openavc.utils.paths import sanitize_id

    engine = _get_engine()
    body = await request.json()

    project_name = body.get("project_name", "New Room")
    project_id = sanitize_id(body.get("project_id") or project_name)

    # A blank project starts with nothing of the old one's: its scripts, its
    # uploaded assets, custom controls and themes, its saved values. The
    # backup the replace takes first keeps them; with no backup it is
    # refused, nothing cleared.
    project = create_blank_project(project_id, project_name)
    await engine.replace_with(project_replace.blank(project))
    return {"status": "created", "project_name": project_name}


# --- Logs ---


@router.get("/logs/recent")
async def get_recent_logs(
    count: int = 100, category: str = "", device: str = "",
) -> dict[str, Any]:
    """Get recent log entries, optionally filtered by category, or to the
    lines about one device (a device page's Device Log)."""
    return {"logs": get_log_buffer().get_recent(count, category=category, device=device)}


# --- Backups ---


@router.get("/backups")
async def list_backups_endpoint() -> dict[str, Any]:
    """List available project backups (ZIP + legacy .avc.bak)."""
    from openavc.core.backup_manager import list_backups

    engine = _get_engine()
    backups = list_backups(engine.project_path)
    return {"backups": [
        {
            "filename": b.filename,
            "reason": b.reason,
            "timestamp": b.timestamp,
            "project_name": b.project_name,
            "size": b.size_bytes,
            "format": b.format,
        }
        for b in backups
    ]}


@router.post("/backups/create")
async def create_backup_endpoint(request: Request) -> dict[str, Any]:
    """Create a manual backup of the current project."""
    from openavc.api.error_messages import backup_failure_why
    from openavc.core.backup_manager import KIND_MANUAL, BackupFailed, backup_id, capture

    engine = _get_engine()
    project_dir = engine.project_path.parent
    body = await request.json() if request.headers.get("content-length", "0") != "0" else {}
    reason = body.get("reason", "Manual backup")

    try:
        path = await engine.read_project_files(lambda: capture(engine.project_path, reason, kind=KIND_MANUAL))
    except BackupFailed as e:
        raise _api_error(500, f"The backup could not be saved. {backup_failure_why(e.cause)}", e) from e
    if not path:
        raise HTTPException(status_code=404, detail="No project to back up")
    # The same name GET /backups lists and POST /backups/{filename}/restore
    # takes, so this answer can be fed straight back in (backup_manager.backup_id).
    return {"status": "created", "filename": backup_id(project_dir, path)}


def _backup_to_restore(project_dir: Path, filename: str) -> Path:
    """The backup ``filename`` names (``backup_manager.named_backup``), or its refusal."""
    from openavc.core.backup_manager import NotABackup, named_backup

    try:
        return named_backup(project_dir, filename)
    except NotABackup as refused:
        raise HTTPException(status_code=refused.status, detail=str(refused)) from None


@router.post("/backups/{filename:path}/restore")
async def restore_backup(filename: str) -> dict[str, Any]:
    """Restore a project from a backup file (ZIP or legacy .avc.bak).

    Read and checked as a load reads it before anything is written, so a
    backup this system will not run is refused with nothing changed. The
    replace backs the project up first (its rotation spares the one chosen,
    which is the oldest when somebody goes back the furthest); with no
    backup it is refused too."""
    from openavc.core import project_replace
    from openavc.core.backup_manager import BackupUnreadable

    engine = _get_engine()
    backup_path = _backup_to_restore(engine.project_path.parent, filename)
    try:
        prepared = project_replace.from_backup(backup_path)
    except BackupUnreadable as e:
        raise _api_error(
            422, f"Backup '{filename}' could not be read, so nothing was restored. Choose another backup.", e,
        ) from e
    await engine.replace_with(prepared)
    return {
        "status": "restored",
        "filename": filename,
        **engine.logins_waiting(),
    }
