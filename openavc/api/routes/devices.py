"""Device CRUD, commands, settings, and connection REST API endpoints."""

from typing import Any

from openavc.api.host_policy import ProgrammerRoute
from fastapi import APIRouter, HTTPException, Request

from openavc.api._engine import _get_engine, _rate_limit_test
from openavc.api.programmer_reply import programmer_reply
from openavc.api.errors import StructuredApiError, api_error as _api_error, change_failure_error
from openavc.api.error_messages import describe_command_failure, describe_setting_failure
from openavc.drivers.command_files import FileCommandError
from openavc.drivers.command_outcome import INCOMPLETE, CommandOutcomeError
from openavc.api.models import (
    ActionInvokeRequest,
    ChildEntityPatchRequest,
    CommandRequest,
    DeviceSettingRequest,
    DeviceUpdateRequest,
    InstallMissingDriversRequest,
    IREmitRequest,
    IRImportRequest,
    OwnProtocolRowsRequest,
    PendingSettingsRequest,
    RawSendRequest,
)
from openavc.core.device_errors import DeviceNotOrphanedError
from openavc.core.device_manager import DeviceNotFoundError
from openavc.core.pending_settings import SecretSettingNotQueued, shown_settings
from openavc.core.plugin_config import project_config_references
from openavc.reach_devices import AdapterUnavailable
from openavc.core.project_loader import ChildEntityConfig, DeviceConfig
from openavc.core.device_config import split_connection_fields
from openavc.core.own_protocol_edits import device_rows
from openavc.drivers.own_protocol_rows import rows_by_section
from openavc.core.required_config import (
    gaps_an_edit_makes,
    merged_device_config,
    missing_for_driver,
    required_sentence,
)
from openavc.drivers.base import (
    CommandParamError,
    CommandPartialError,
    CommandRefusedError,
    DeviceSettingValueError,
    UnknownCommandError,
    UnknownDeviceSettingError,
    WakeAddressError,
)
from openavc.drivers.child_ids import (
    child_display_name,
    child_id_kind,
    coerce_child_local_id,
)
from openavc.drivers.refused_files import refusal_for
from openavc.drivers.registry import is_driver_registered
from openavc.utils.logger import get_logger

router = APIRouter(route_class=ProgrammerRoute)
log = get_logger(__name__)

_MAX_NAME_LEN = 128


def strip_markup(text: str) -> str:
    """Remove every ``<...>`` run: a ``<`` with at least one character and a
    ``>`` after it goes, through the first such ``>``.

    The same answer as ``re.sub(r"<[^>]+>", "", text)``, in one pass. That
    pattern scans to the end of the text from every ``<`` with no ``>`` after
    it, so a name of 200,000 ``<`` held the event loop for ten seconds. The
    linear pattern that looks like a drop-in, ``<[^<>]+>``, is not one: it
    lets a tag split by another rejoin (``<im<x>g ...>`` leaves ``<img ...>``).
    """
    kept: list[str] = []
    start = 0
    while True:
        lt = text.find("<", start)
        if lt == -1:
            break
        gt = text.find(">", lt + 1)
        if gt == -1:
            # No ">" after this "<", so none after any later "<" either.
            break
        if gt == lt + 1:
            # "<>" encloses nothing and stays; carry on after its "<".
            kept.append(text[start:lt + 1])
            start = lt + 1
            continue
        kept.append(text[start:lt])
        start = gt + 1
    kept.append(text[start:])
    return "".join(kept)


def sanitize_device_name(name: str) -> str:
    """A device name as stored: markup removed, whitespace collapsed, at most
    128 characters. Both doors that take a name from a request use it: a
    rename here and an add from a discovery scan."""
    return " ".join(strip_markup(name).split())[:_MAX_NAME_LEN]


# --- Devices ---


@router.get("/devices")
async def list_devices() -> dict[str, Any]:
    """List all devices with status."""
    return {"devices": _get_engine().devices.list_devices()}


@router.get("/devices/plugin-references")
async def list_plugin_references() -> dict[str, Any]:
    """What each plugin's saved settings name in the project, which the
    Programmer's device delete reads to list the settings that name a device.

    Each is ``{"plugin_id", "plugin_name", "type", "value", "place"}``, plus
    ``field``, its path in the saved config, for a setting the plugin's
    schema types; ``type`` is ``device_ref``, ``state_key``, ``macro_ref`` or
    ``command_ref``. Plugin by plugin in the project's order, a plugin
    switched off included (``plugin_config.project_config_references``). The
    delete's own walk runs on the project on screen, unsaved; a plugin's
    settings are saved as they are edited, and only the platform can read a
    plugin's own layout. Declared before /devices/{device_id} so the literal
    path wins routing.
    """
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")
    return {"references": project_config_references(engine.project.plugins)}


@router.get("/devices/missing-drivers")
async def list_missing_drivers() -> dict[str, Any]:
    """Drivers that orphaned project devices need, annotated with community matches.

    The IDE polls this on project open / reload. Each entry's
    ``community_match`` is populated when the driver exists in the public
    catalog (``raw.githubusercontent.com/open-avc/openavc-drivers``); when
    null, the user must reassign the device or upload a driver manually.
    ``load_error`` is present only when the driver's file is installed but
    did not load, and says why (``drivers/refused_files``).

    The catalog read is this server's one copy (``api/driver_catalog.py``
    ``index_cache``), the one Browse Community lists.

    Declared before /devices/{device_id} so the literal path wins routing.
    """
    from openavc.api.driver_catalog import entries_by_id, index_cache

    engine = _get_engine()
    missing_ids = engine.devices.get_missing_drivers()
    if not missing_ids:
        return {"missing": []}

    devices_per_driver: dict[str, list[str]] = {did: [] for did in missing_ids}
    for dev in engine.devices.list_devices():
        if dev.get("orphaned") and dev.get("driver") in devices_per_driver:
            devices_per_driver[dev["driver"]].append(dev["id"])

    catalog_by_id = entries_by_id(await index_cache().get_drivers())

    result: list[dict[str, Any]] = []
    for driver_id in missing_ids:
        equipment = engine.installed_equipment.describe_missing_reference(driver_id, engine.project)
        entry = {
            "driver_id": driver_id,
            "device_ids": devices_per_driver.get(driver_id, []),
            "community_match": None if equipment else _community_match(catalog_by_id.get(driver_id)),
        }
        entry.update(_why_missing(driver_id, equipment))
        result.append(entry)
    return {"missing": result}


def _community_match(match: dict[str, Any] | None) -> dict[str, Any] | None:
    """A missing driver's catalog entry as the missing-drivers answer gives it,
    with the URL to install it from; None when the catalog has no file for it."""
    from openavc.api.driver_catalog import catalog_file_url

    file_url = catalog_file_url(match)
    if match is None or file_url is None:
        return None
    return {
        "id": match["id"],
        "name": match.get("name", match["id"]),
        "manufacturer": match.get("manufacturer", ""),
        "category": match.get("category", ""),
        "file_url": file_url,
        "min_platform_version": match.get("min_platform_version"),
    }


def _why_missing(driver_id: str, equipment: Any) -> dict[str, Any]:
    """What a missing-drivers entry adds about why the driver is missing:
    product hardware from another model, or a driver file that is installed
    but did not load (``load_error``); nothing for one not installed."""
    if equipment:
        return {"built_in_equipment": equipment}
    refusal = refusal_for(driver_id)
    return {"load_error": refusal.detail} if refusal is not None else {}


@router.get("/devices/ssh-key")
async def get_ssh_key() -> dict[str, Any]:
    """OpenAVC's own SSH public key, for a device's account to trust.

    Key sign-in uses it whenever a device's Key Path is blank. The key pair is
    made on the first request (or the first key sign-in); the private half is
    never returned.
    """
    import asyncio

    from openavc.transport import ssh_identity

    try:
        key = await asyncio.to_thread(ssh_identity.ensure_platform_key)
    except Exception as exc:
        log.warning("Could not prepare OpenAVC's SSH key: %s", exc)
        raise HTTPException(
            status_code=500,
            detail=(
                "OpenAVC couldn't create its SSH key. Check that the server can "
                "write to its data folder, then try again."
            ),
        ) from exc
    return {
        "public_key": key.public_key,
        "fingerprint": key.fingerprint,
        "key_type": key.key_type,
        "bits": key.bits,
    }


@router.post("/devices/install-missing")
async def install_missing_drivers(body: InstallMissingDriversRequest) -> dict[str, Any]:
    """Bulk-install community drivers requested by IDs, then activate orphans.

    Each ID is looked up in this server's copy of the community catalog, read
    once for the batch (``driver_catalog.catalog_install_in``: the address and
    floor it lists).
    Failures don't abort the batch; per-driver outcomes are returned so the UI
    can show which succeeded vs. failed.
    """
    from openavc.api.driver_catalog import catalog_install_in, entries_by_id, index_cache
    from openavc.api.routes.drivers import install_community_driver

    if not body.driver_ids:
        return {"installed": [], "failed": [], "activated_devices": []}

    entries = entries_by_id(await index_cache().get_drivers())
    installed: list[str] = []
    failed: list[dict[str, Any]] = []
    activated: list[str] = []

    def _record_activated(device_ids: list[str]) -> None:
        for device_id in device_ids:
            if device_id not in activated:
                activated.append(device_id)

    for driver_id in body.driver_ids:
        install = catalog_install_in(entries, driver_id)
        if install is None:
            failed.append({"driver_id": driver_id, "error": "Not in community catalog"})
            continue
        try:
            result = await install_community_driver(install)
            installed.append(driver_id)
            # What THIS install unblocked. Each call retries the orphans its
            # own driver was holding up, so by the time the sweep below runs
            # there is nothing left for it to find — reporting only the sweep
            # answered "nothing activated" while the device had demonstrably
            # come up, and a follow-up /retry then refused it as not orphaned.
            _record_activated(result.get("activated_devices") or [])
        except HTTPException as e:
            failed.append({"driver_id": driver_id, "error": str(e.detail)})
        except Exception:
            # Every failure the install words for the reader is an
            # HTTPException; anything else was not, so its text stays here.
            log.exception(f"Installing missing driver '{driver_id}' failed")
            failed.append({
                "driver_id": driver_id,
                "error": "Install failed (see server log)",
            })

    # install_community_driver already retries orphans on each call; one
    # final sweep catches any orphan whose driver was registered out of
    # order during the batch. Added to what the installs reported, never
    # instead of it.
    engine = _get_engine()
    _record_activated(await engine.devices.retry_all_orphans())

    return {
        "installed": installed,
        "failed": failed,
        "activated_devices": activated,
    }


@router.get("/devices/{device_id}")
async def get_device(device_id: str) -> dict[str, Any]:
    """Device detail including state and commands."""
    engine = _get_engine()
    try:
        return engine.devices.get_device_info(device_id)
    except DeviceNotFoundError as e:
        raise _api_error(404, f"Device '{device_id}' not found", e)


@router.patch("/devices/{device_id}")
async def update_device(device_id: str, body: DeviceUpdateRequest) -> dict[str, Any]:
    """Update a device's name, driver, or config. Hot-swaps the runtime device."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    policy = engine.installed_equipment
    if policy.manifest and body.driver == policy.driver_id and not policy.owns(device_id):
        if body.config or body.child_entities is not None:
            raise HTTPException(status_code=422, detail="Product hardware uses its manufacturer connection. Select it without connection overrides.")
        name = sanitize_device_name(body.name) if body.name is not None else None
        if name is not None and not name:
            raise HTTPException(status_code=422, detail="Device name cannot be blank")
        await engine.reassign_installed_equipment(device_id, name=name, enabled=body.enabled)
        return {"status": "updated", "device_id": device_id}

    # The edit is built inside apply_project_edit's mutate callback: the
    # engine copies the CURRENT project under the reconcile lock, so a
    # commit landing while this request is in flight can't be reverted by
    # a stale copy. All project reads (find-by-id, 404s) live inside it.
    def mutate(project):
        # Find the device in the project config
        device_idx = None
        for i, d in enumerate(project.devices):
            if d.id == device_id:
                device_idx = i
                break
        if device_idx is None:
            raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")

        # Build updated config — split connection fields into connections table
        existing = project.devices[device_idx]
        new_name = sanitize_device_name(body.name) if body.name is not None else existing.name
        if not new_name:
            raise HTTPException(status_code=422, detail="Device name cannot be blank")
        new_driver = body.driver if body.driver is not None else existing.driver

        # Validate driver exists
        if new_driver != existing.driver:
            if not is_driver_registered(new_driver):
                raise HTTPException(status_code=422, detail=f"Driver '{new_driver}' is not installed")

        # What the device ran with before this edit, for the required-field
        # check below: taken before the split, which changes the connections row.
        merged_before = merged_device_config(
            existing.driver, existing.config, dict(project.connections.get(device_id, {})),
        )

        if body.config is not None:
            # Connection fields merge into the connections table; the rest
            # replaces device.config (the IDE sends the whole config).
            new_config, sent_connection = split_connection_fields(body.config)
            conn_overrides = {**project.connections.get(device_id, {}), **sent_connection}
            # Remove None values from connection overrides
            conn_overrides = {k: v for k, v in conn_overrides.items() if v is not None}
            if conn_overrides:
                project.connections[device_id] = conn_overrides
            elif device_id in project.connections:
                del project.connections[device_id]
        else:
            new_config = existing.config

        # A required field left blank is refused, the way the Edit Device
        # dialog refuses it. Only an edit to the settings or the driver asks,
        # and only for a gap the edit makes: renaming, disabling or saving a
        # preset on an older device that already has the gap must still work.
        # See core/required_config.py.
        if body.config is not None or body.driver is not None:
            missing = gaps_an_edit_makes(
                new_driver,
                merged_before if new_driver == existing.driver else None,
                merged_device_config(
                    new_driver, new_config, project.connections.get(device_id, {}),
                ),
            )
            if missing:
                raise HTTPException(
                    status_code=422,
                    detail=required_sentence([label for _key, label in missing]),
                )

        # Rebuild by re-validating the existing record's full dump rather than
        # constructing a fresh DeviceConfig(...) that enumerates only the known
        # fields. The base model is extra='allow', so a from-scratch rebuild drops
        # any forward-compat top-level field a newer platform version wrote
        # (__pydantic_extra__) on every routine edit — defeating the round-trip the
        # base model exists to guarantee. Dumping then re-validating preserves
        # those, and also carries pending_settings (re-connect applies them via
        # _apply_pending_settings()) and child-entity metadata (user labels /
        # per-child config) unless the request explicitly replaces them — a plain
        # name/driver/config edit must wipe neither.
        merged = existing.model_dump()
        merged.update({
            "driver": new_driver,
            "name": new_name,
            "config": new_config,
            "enabled": existing.enabled if body.enabled is None else body.enabled,
        })
        if body.child_entities is not None:
            merged["child_entities"] = body.child_entities
        updated = DeviceConfig.model_validate(merged)

        # Persist and reconcile through the one seam: the device-section diff
        # drives the hot-swap (_sync_devices), and the revision bump means an
        # open IDE's stale full-project PUT gets a 409 instead of silently
        # reverting this edit.
        project.devices[device_idx] = updated

    await engine.apply_project_edit(mutate)
    return {"status": "updated", "device_id": device_id}


@router.post("/devices/{device_id}/own-protocol")
async def read_own_protocol(device_id: str, body: OwnProtocolRowsRequest) -> dict[str, Any]:
    """The rows of a device's own protocol as the server reads them, each
    with every reason the device cannot use it (drivers/own_protocol_rows):
    the device page's editor edits these and writes them back."""
    engine = _get_engine()
    device = _project_device_entry(engine, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")
    config = body.config if body.config is not None else device.config
    return rows_by_section(device_rows(device.driver, config, engine.project.connections.get(device_id)))


@router.delete("/devices/{device_id}")
async def delete_device(device_id: str) -> dict[str, Any]:
    """Remove a device from the project and runtime.

    Reports what still pointed at the device rather than refusing: the same
    rule the AI door already followed, and the IDE's confirm dialog lists the
    references before it ever calls this. See ``core/device_references``.
    """
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    engine.installed_equipment.refuse_removal(device_id)
    references: dict[str, Any] = {}

    def mutate(project):
        nonlocal references
        original_count = len(project.devices)
        project.devices = [d for d in project.devices if d.id != device_id]
        if len(project.devices) == original_count:
            raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")

        # What still names the device, read from the copy this edit is applied
        # to rather than from engine.project before the lock — apply_project_edit
        # says project reads belong in here, and a report describing a project
        # this delete was not applied to would be worse than none.
        from openavc.core.device_references import (
            as_reference_report,
            drop_device_from_groups,
            find_device_references,
            find_script_references,
        )
        references = as_reference_report(
            find_device_references(project, device_id),
            find_script_references(
                project, engine.project_path.parent / "scripts", device_id
            ),
        )

        # Clean up connections table entry
        project.connections.pop(device_id, None)

        # ...and the id itself out of every device group. Read for the report
        # above, then removed here: a group is a list of ids and nothing else,
        # so a dangling one cannot be repaired, only dropped — and left in, the
        # group's fan-out reports it as an offline device forever.
        project.device_groups = drop_device_from_groups(project.device_groups, device_id)

        # ...and anything the project said to watch on it. A monitor whose key
        # can never report again is a tile that reads "—" forever.
        from openavc.core.monitors import drop_monitors_for_device
        project.monitors = drop_monitors_for_device(project.monitors, device_id)

    # The reconcile removes the runtime device AND sweeps its orphaned
    # device.{id}.* state keys (the old direct remove_device left them).
    await engine.apply_project_edit(mutate)
    result: dict[str, Any] = {"status": "deleted", "device_id": device_id}
    if references:
        result["references"] = references
    return result


@router.post("/devices/{device_id}/test")
async def test_device_connection(device_id: str) -> dict[str, Any]:
    """Test network reachability of a device without using the driver.

    Dials where the device manager would (``core/device_reachability``), and
    answers with the address it tried.
    """
    _rate_limit_test(f"test_device:{device_id}")
    from openavc.core.device_reachability import run_connection_test

    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    device = next((d for d in engine.project.devices if d.id == device_id), None)
    if device is None:
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")
    policy = getattr(engine, "installed_equipment", None)
    if policy is not None and policy.owns(device_id):
        return await policy.test_connection()
    return await run_connection_test(device, engine)


@router.post("/devices/{device_id}/reconnect")
async def reconnect_device(device_id: str) -> dict[str, Any]:
    """Force reconnect a device."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")
    # Verify device exists
    if not any(d.id == device_id for d in engine.project.devices):
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")
    await engine.devices.reconnect_device(device_id)
    return {"status": "reconnecting", "device_id": device_id}


@router.post("/devices/{device_id}/pause")
async def pause_device(device_id: str) -> dict[str, Any]:
    """Pause a production device — disconnect cleanly and suppress auto-reconnect.

    Used by the driver test panel before opening a competing TCP session
    against the same host:port on single-session devices (A81). The device
    stays paused until ``/devices/{id}/resume`` is called.
    """
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")
    if not any(d.id == device_id for d in engine.project.devices):
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")
    try:
        await engine.devices.pause_device(device_id)
    except DeviceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    return {"status": "paused", "device_id": device_id}


@router.post("/devices/{device_id}/resume")
async def resume_device(device_id: str) -> dict[str, Any]:
    """Resume a paused device — clear the pause flag and reconnect."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")
    if not any(d.id == device_id for d in engine.project.devices):
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")
    try:
        await engine.devices.resume_device(device_id)
    except DeviceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    return {"status": "resuming", "device_id": device_id}


@router.post("/devices/{device_id}/retry")
async def retry_orphaned_device(device_id: str) -> dict[str, Any]:
    """Re-attempt adding an orphaned device after its driver has been installed."""
    engine = _get_engine()
    try:
        success = await engine.devices.retry_orphaned_device(device_id)
    except DeviceNotFoundError as e:
        raise _api_error(404, f"Device '{device_id}' not found", e)
    except DeviceNotOrphanedError as e:
        # The device is there and is not an orphan: nothing to retry. A 404
        # would be a lie about a device the caller can see.
        raise _api_error(409, str(e), e)
    except Exception as e:
        # The retry builds the device, so this is its driver's own failure
        # (a constructor refusing the settings, most often), whatever it
        # raised. Its text was written for the driver's author: logged.
        raise _api_error(
            500,
            f"The driver could not set up device '{device_id}'. "
            "The server log has the driver's error.",
            e,
        )
    if success:
        return {"status": "activated", "device_id": device_id}
    return {"status": "still_orphaned", "device_id": device_id,
            "detail": "Driver is still not installed"}


def setting_failure(device_id: str, key: str, exc: Exception) -> HTTPException:
    """What Change Setting answers for a write that failed, whatever raised.
    The sentence is the one the cloud AI's setting tool answers with
    (``describe_setting_failure``, which also logs what it keeps out of the
    answer); the status is this door's, Send Command's where the two share an
    exception."""
    engine = _get_engine()
    detail = describe_setting_failure(
        exc, device_id, key, state=engine.state, project=engine.project,
        driver=engine.devices.get_driver(device_id),
    )
    # The setting key is a path segment here, so a key the driver does not
    # declare is a 404, but about the setting, which is what is missing.
    refused = setting_refusal(exc, detail, undeclared_status=404)
    if refused is not None:
        return refused
    if isinstance(exc, DeviceNotFoundError):
        return _api_error(404, detail, exc)
    if isinstance(exc, ConnectionError):
        # Not connected, or a running simulation has no simulator for it.
        return _api_error(503, detail, exc)
    if isinstance(exc, NotImplementedError):
        return _api_error(501, detail, exc)
    if isinstance(exc, CommandPartialError):
        # Above the outcome branch: a partly done write answers with the
        # driver's sentence, as Send Command does.
        return _api_error(502, detail, exc)
    if isinstance(exc, CommandOutcomeError):
        return StructuredApiError(
            502 if exc.outcome == "failed" else 409, detail,
            code=INCOMPLETE, outcome=exc.outcome,
        )
    if isinstance(exc, CommandRefusedError) and str(exc).strip():
        return HTTPException(status_code=409, detail=detail)
    return HTTPException(status_code=500, detail=detail)


def setting_refusal(exc: Exception, detail: str, *, undeclared_status: int) -> HTTPException | None:
    """A setting write its declaration refused, nothing written, or None for
    any other failure: a login for a device that is away (400, with the
    refusal's ``code`` the Programmer reads), a key the driver does not
    declare (``undeclared_status``), a value the setting does not accept
    (400: out of range, the wrong type, not a declared option)."""
    if isinstance(exc, SecretSettingNotQueued):
        return StructuredApiError(400, detail, code=exc.code)
    if isinstance(exc, UnknownDeviceSettingError):
        return _api_error(undeclared_status, detail, exc)
    if isinstance(exc, DeviceSettingValueError):
        return _api_error(400, detail, exc)
    return None


def command_failure(device_id: str, command: str, exc: Exception) -> HTTPException:
    """What Send Command and a device action answer for a command that did not
    run, whatever raised. The sentence is the one every door that sends a
    command answers with (``describe_command_failure``, which also logs what
    it keeps out of the answer); the status is this door's. One place, so a
    file command's background run (``core/command_runs.py``) words its failure
    exactly as Send Command does.
    """
    engine = _get_engine()
    detail = describe_command_failure(
        exc, device_id, command, state=engine.state, project=engine.project,
        driver=engine.devices.get_driver(device_id),
    ).programmer
    if isinstance(exc, CommandParamError):
        # A bad parameter value (out of range / wrong type / pattern mismatch) —
        # surface the actionable message, not a misleading "device not found".
        return _api_error(400, detail, exc)
    if isinstance(exc, UnknownCommandError):
        # Still a 404, but naming the thing that is actually missing: the
        # command. (UnknownCommandError subclasses ValueError, so this branch
        # has to sit above the device-not-found one.)
        return _api_error(404, detail, exc)
    if isinstance(exc, DeviceNotFoundError):
        return _api_error(404, detail, exc)
    if isinstance(exc, WakeAddressError):
        # A wake with no usable MAC address: the device's setup is not
        # finished, and the sentence names the setting to fill in.
        return _api_error(409, detail, exc)
    if isinstance(exc, AdapterUnavailable):
        # The adapter chosen in Reach devices through, not the device: a
        # Wake-on-LAN command runs while the device is off.
        return _api_error(503, detail, exc)
    if isinstance(exc, FileCommandError):
        # A command that takes or hands back a file, sent from somewhere that
        # has none to give; the sentence says where it runs from.
        return HTTPException(status_code=409, detail=detail)
    if isinstance(exc, ConnectionError):
        return _api_error(503, detail, exc)
    if isinstance(exc, CommandPartialError):
        # Above the outcome branch below, which it subclasses.
        #
        # The command DID something and could not confirm the rest, so the
        # generic wording below would be actively wrong -- it reads as "nothing
        # happened" to somebody who just watched the device react, and hides
        # that hardware may have been left in a state needing attention.
        #
        # 502 rather than 500 because the driver's sentence IS the answer here
        # (which is the documented line between the two: a 500 reports a
        # sentence of ours, a specific 5xx carries what the upstream said, and
        # the device is the upstream). It also sits right beside the 503 above:
        # 503 could not reach the device, 502 reached it and the exchange came
        # apart partway.
        return _api_error(502, detail, exc)
    if isinstance(exc, CommandOutcomeError):
        return StructuredApiError(
            502 if exc.outcome == "failed" else 409, detail,
            code=INCOMPLETE, outcome=exc.outcome,
        )
    if isinstance(exc, CommandRefusedError) and str(exc).strip():
        # The device saying no, in a sentence written for the reader.
        return HTTPException(status_code=409, detail=detail)
    # Where a driver's own failure lands, whatever it raised. A driver
    # ValueError -- a response its handler could not parse, a helper deep in a
    # protocol -- used to be caught above and reported as a missing device; it
    # belongs here with the driver's other faults. A timeout too: the sentence
    # names the device, and the 500 says it is ours.
    return HTTPException(status_code=500, detail=detail)


@router.post("/devices/{device_id}/command")
@programmer_reply
async def send_command(device_id: str, body: CommandRequest) -> dict[str, Any]:
    """Send a command to a device."""
    engine = _get_engine()
    saved = {"saved": frozenset(body.saved)} if body.saved else {}
    try:
        result = await engine.devices.send_command(
            device_id, body.command, body.params, **saved
        )
        return {"success": True, "result": result}
    except Exception as e:
        raise command_failure(device_id, body.command, e) from e


@router.post("/devices/{device_id}/send-raw")
async def send_raw(device_id: str, body: RawSendRequest) -> dict[str, Any]:
    """Send a raw command string to a device immediately (one-off / diagnostics).

    Backs the device page's "Send raw" box. The driver encodes escape sequences
    and appends the device's line terminator, so the user types the command as
    they would in a saved row.
    """
    engine = _get_engine()
    driver = engine.devices.get_driver(device_id)
    if driver is None:
        raise _api_error(
            404,
            f"Device '{device_id}' not found or has no live driver "
            f"(orphaned or disabled)",
            ValueError(device_id),
        )
    try:
        await driver.send_raw(body.data)
        return {"status": "sent", "device_id": device_id}
    except ConnectionError as e:
        raise _api_error(503, f"Device '{device_id}' is not connected", e)
    except NotImplementedError as e:
        raise _api_error(
            422, f"Device '{device_id}' does not support raw send", e
        )
    except Exception as e:
        raise _api_error(
            500, f"Failed to send raw data to device '{device_id}'", e
        )


@router.post("/devices/{bridge_id}/ir-emit")
@programmer_reply
async def ir_emit(bridge_id: str, body: IREmitRequest) -> dict[str, Any]:
    """Emit an arbitrary Pronto code out one of a bridge's IR ports (diagnostic).

    Backs the bridge card's raw IR-emit test — it fires a code without a
    downstream IR device, e.g. to verify an emitter or test a just-learned code
    before saving it. Routes through the same vendor-neutral bridge_emit path a
    device command uses; the bridge driver converts the Pronto to its wire form.
    """
    engine = _get_engine()
    bridge = engine.devices.get_driver(bridge_id)
    if bridge is None or not getattr(bridge, "is_bridge", False):
        raise _api_error(
            404, f"Bridge '{bridge_id}' not found or is not a bridge",
            ValueError(bridge_id),
        )
    if not getattr(bridge, "_connected", False):
        raise _api_error(
            503, f"Bridge '{bridge_id}' is offline", ConnectionError(bridge_id)
        )
    try:
        result = await bridge.bridge_emit(
            body.port, "ir", {"pronto": body.pronto, "repeat": body.repeat}
        )
        return {"success": True, "result": result}
    except NotImplementedError as e:
        raise _api_error(422, f"Bridge '{bridge_id}' does not emit IR", e)
    except ConnectionError as e:
        raise _api_error(503, f"Bridge '{bridge_id}' is offline", e)
    except ValueError as e:
        raise _api_error(400, str(e), e)
    except Exception as e:
        raise _api_error(500, f"Failed to emit IR through '{bridge_id}'", e)


@router.post("/devices/{bridge_id}/ir-import")
async def ir_import(bridge_id: str, body: IRImportRequest) -> dict[str, Any]:
    """Convert a bridge-native IR code (e.g. a typed sendir string) to Pronto.

    Backs the IR Codes editor's "type a raw code" path: the bridge driver owns
    its wire format, so it does the parse; the platform stores only Pronto.
    """
    engine = _get_engine()
    bridge = engine.devices.get_driver(bridge_id)
    if bridge is None or not getattr(bridge, "is_bridge", False):
        raise _api_error(
            404, f"Bridge '{bridge_id}' not found or is not a bridge",
            ValueError(bridge_id),
        )
    try:
        pronto = await bridge.bridge_import_code(body.wire)
        return {"pronto": pronto}
    except NotImplementedError as e:
        raise _api_error(422, f"Bridge '{bridge_id}' cannot import IR codes", e)
    except ValueError as e:
        raise _api_error(400, f"Could not parse that IR code: {e}", e)
    except Exception as e:
        raise _api_error(500, f"Failed to import IR code via '{bridge_id}'", e)


# --- Device Actions (Quick Action strip) ---


@router.post("/devices/{device_id}/actions/{action_id}")
@programmer_reply
async def invoke_device_action(
    device_id: str, action_id: str, body: ActionInvokeRequest
) -> dict[str, Any]:
    """Invoke a driver-declared action by id.

    ``kind:"command"`` actions route to the device's command path (which
    requires the device to be connected). ``kind:"setup"`` actions are the
    offline-capable provisioning wizards — they start a background run via
    ``engine.setup_actions`` and return a run_id (progress streams over the
    WS ``action.progress`` channel). The action's *meaning* lives entirely
    in the driver; this endpoint only dispatches by kind.
    """
    from openavc.drivers.actions import resolve_device_actions

    engine = _get_engine()
    driver = engine.devices.get_driver(device_id)
    if driver is None:
        raise HTTPException(
            status_code=404,
            detail=f"Device '{device_id}' not found or has no live driver "
                   f"(orphaned or disabled)",
        )

    action = next(
        (a for a in resolve_device_actions(driver.DRIVER_INFO) if a["id"] == action_id),
        None,
    )
    if action is None:
        raise HTTPException(
            status_code=404,
            detail=f"Action '{action_id}' not found on device '{device_id}'",
        )

    if action["kind"] == "command":
        try:
            result = await engine.devices.send_command(
                device_id, action["command"], body.params
            )
            return {"success": True, "result": result, "action_id": action_id}
        except UnknownCommandError as e:
            # The action resolved, but the command it names does not exist.
            # Name both: the author is looking at a button, and the broken
            # declaration is the action's `command` field.
            raise _api_error(
                404,
                f"Action '{action_id}' on device '{device_id}' names "
                f"command '{action['command']}', which this driver does "
                f"not declare",
                e,
            )
        except Exception as e:
            # Everything else is answered as Send Command answers it.
            raise command_failure(device_id, action["command"], e) from e

    if action["kind"] == "link":
        # A link action opens the URL client-side; there's nothing to invoke.
        raise HTTPException(
            status_code=400,
            detail=f"Action '{action_id}' is a link — open its URL in the browser, "
                   f"not via the invoke endpoint",
        )

    # kind == "setup": offline-capable provisioning wizard. Kicks off a
    # background run and returns a run_id; progress streams over the WS
    # `action.progress` channel until status "done" or "error".
    from openavc.core.setup_actions import SetupActionInProgress
    from openavc.core.file_staging import StagingError

    try:
        return await engine.setup_actions.start(device_id, action, body.params, body.files)
    except SetupActionInProgress as e:
        raise HTTPException(
            status_code=409,
            detail=f"A setup action is already running on device '{device_id}'",
        ) from e
    except (DeviceNotFoundError, StagingError) as e:
        # The pre-check above already answered the ordinary case; this is the
        # device going away between the two, so it says what the runner found.
        raise _api_error(getattr(e, "status", 404), str(e), e)


@router.get("/devices/{device_id}/setup-runs/{run_id}")
@programmer_reply
async def get_setup_run(device_id: str, run_id: str) -> dict[str, Any]:
    """How a setup run stands, for a wizard whose connection dropped: the
    run's last ``action.progress`` message (running, done or error). Needs
    no live driver, so a removed device's run still answers how it ended,
    and a run of an earlier process answers that it was interrupted."""
    from openavc.core.setup_actions import NOT_KEPT

    run = _get_engine().setup_actions.outcome(device_id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=NOT_KEPT)
    return {"run": run}


# --- Device Settings ---


@router.get("/devices/{device_id}/settings")
async def get_device_settings(device_id: str) -> dict[str, Any]:
    """Get device settings with current values for a device, the values
    queued for it (``pending``, key -> value) that have not landed yet, a
    secret one as ``***``, and why each queued value that was sent did not
    land (``pending_failures``)."""
    engine = _get_engine()
    try:
        settings = engine.devices.get_device_settings(device_id)
        return {
            "device_id": device_id,
            "settings": settings,
            "pending": engine.devices.queued_settings_shown(device_id),
            "pending_failures": engine.devices.queued_failures(device_id),
        }
    except DeviceNotFoundError as e:
        raise _api_error(404, f"Device '{device_id}' not found", e)


@router.put("/devices/{device_id}/settings/{setting_key}")
async def set_device_setting(
    device_id: str, setting_key: str, body: DeviceSettingRequest
) -> dict[str, Any]:
    """Write a device setting through the setting door: sent to the device
    when it takes commands, queued for its next connect when it is away
    (``queued``), and the project saved with the queue. The answer gives the
    value as the setting reads it, a secret one as ``***``."""
    engine = _get_engine()
    try:
        written = await engine.devices.write_setting(device_id, setting_key, body.value)
    except Exception as e:
        # A queue whose project save failed is answered as every project
        # change that did not run is.
        raise (change_failure_error(e) or setting_failure(device_id, setting_key, e)) from e
    shown = shown_settings(engine.devices.declaring_driver(device_id), {setting_key: written.value})
    return {
        "success": True, "device_id": device_id, "key": setting_key,
        "value": shown[setting_key], "queued": written.queued,
    }


@router.post("/devices/{device_id}/settings/pending")
async def store_pending_settings(
    device_id: str, body: PendingSettingsRequest
) -> dict[str, Any]:
    """Store device settings to be applied when the device connects, and
    answer them as queued. Change Setting (the setting door) queues a
    setting for a device that is away by itself; this queues whatever the
    device's state."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    # Checked, saved to the project and then taken by the running queue
    # (core/pending_queue.py); a refused or failed save queues nothing.
    try:
        stored = await engine.devices.store_pending_settings(device_id, body.settings)
    except DeviceSettingValueError as e:
        # Both halves of a refused write — an undeclared key and a bad value —
        # arrive in the body here, so both are a 400 naming what was wrong.
        raise setting_refusal(e, str(e), undeclared_status=400) from e
    except DeviceNotFoundError as e:
        raise _api_error(404, f"Device '{device_id}' not found", e)
    shown = shown_settings(engine.devices.declaring_driver(device_id), stored)
    return {"status": "pending", "device_id": device_id, "settings": shown}


@router.delete("/devices/{device_id}/settings/pending/{setting_key}")
async def remove_pending_setting(device_id: str, setting_key: str) -> dict[str, Any]:
    """Take one setting's value off the device's queue, unsent, and answer
    whether one was queued and the queue left. Saved to the project first;
    a save that fails leaves the value queued."""
    engine = _get_engine()
    try:
        removed = await engine.devices.remove_pending_setting(device_id, setting_key)
    except DeviceNotFoundError as e:
        raise _api_error(404, f"Device '{device_id}' not found", e)
    except Exception as e:
        raise (change_failure_error(e) or e) from e
    return {
        "device_id": device_id, "key": setting_key, "removed": removed,
        "pending": engine.devices.queued_settings_shown(device_id),
    }


# --- Child Entities ---
#
# A "child entity" is a sub-unit owned by a device (an encoder/decoder on
# an AV-over-IP controller, a zone on a DSP, a video wall slot on a
# presentation switcher). Drivers declare types in
# DRIVER_INFO["child_entity_types"] and register live instances via
# BaseDriver.register_child(). The platform owns the state-key shape:
#   device.<parent_id>.<child_type>.<local_id_padded>.<property>
# These endpoints expose registered children + project-side label/config
# to the IDE and integrators without the IDE needing to assemble the
# state-key namespace itself.


def _project_device_entry(engine: Any, device_id: str):
    """Return the project-side DeviceConfig for ``device_id``, or None."""
    if not getattr(engine, "project", None):
        return None
    for d in engine.project.devices:
        if d.id == device_id:
            return d
    return None


def _project_child_entry(
    project_device: Any, child_type: str, padded_id: str,
) -> dict[str, Any]:
    """Return ``{"label", "config"}`` for one project-side child entry.

    Falls back to defaults when the project doesn't have an entry, so
    callers can always read ``label`` / ``config`` from the dict without
    a None check.
    """
    if project_device is None:
        return {"label": "", "config": {}}
    type_map = project_device.child_entities.get(child_type, {})
    entry = type_map.get(padded_id)
    if entry is None:
        return {"label": "", "config": {}}
    return {
        "label": entry.label,
        "config": dict(entry.config),
    }


def build_child_entry(
    driver: Any, project_device: Any, child_type: str, local_id: int | str,
) -> dict[str, Any]:
    """Build the response shape for one registered child.

    Public because the device audit lists its own driver's children through
    it (``project_device`` None: a device outside the project has no labels
    or config of its own), so a child picker there reads what one here does.

    Combines the driver-padded id, the driver-owned live state, and the
    project-owned label + config. ``label`` in the top-level response is
    the project-canonical value; the same key inside ``state`` is the
    runtime mirror (synced on register_child / PATCH).

    For a ``dynamic: true`` child type, each child's control set is
    discovered at runtime and differs between siblings, so the per-child
    ``schema`` is included alongside ``state`` for the IDE to render typed
    rows. Static types omit it (the per-type schema in ``child_entity_types``
    already covers every child of that type).
    """
    padded = driver.format_child_id(child_type, local_id)
    project_entry = _project_child_entry(project_device, child_type, padded)
    state = driver.get_child_state(child_type, local_id)
    entry: dict[str, Any] = {
        "local_id": local_id,
        "local_id_padded": padded,
        "label": project_entry["label"],
        "config": project_entry["config"],
        "registered": True,
        "state": state,
        # What to CALL this child: the project label, else the name the device
        # reports under the type's label_field. Resolved here rather than in
        # each picker so every surface agrees (drivers/child_ids). "" means
        # neither source has a name and the caller picks its own wording.
        "display_name": child_display_name(
            project_entry["label"],
            state,
            driver.get_child_entity_types().get(child_type),
        ),
    }
    if driver.is_child_type_dynamic(child_type):
        entry["schema"] = driver.get_child_schema(child_type, local_id)
    return entry


def _coerce_local_id(
    types: dict[str, Any], child_type: str, raw: str,
) -> int | str:
    """Coerce a path-component ``local_id`` to the kind the child type
    declares, per the shared rule in ``drivers/child_ids``.

    A value that can't be that kind reads as 404 — the same 'not found'
    semantics as an out-of-range id, since neither can name a real child.
    """
    coerced = coerce_child_local_id(types.get(child_type), raw)
    if coerced is None:
        raise HTTPException(
            status_code=404,
            detail=f"Invalid {child_id_kind(types.get(child_type))} local_id "
                   f"{raw!r} for child type '{child_type}'",
        )
    return coerced


def _ensure_driver_for_children(engine: Any, device_id: str):
    """Return the live driver for child-entity routes, or raise 404 / 503.

    GET endpoints tolerate orphan/disabled devices by returning empty
    payloads; this helper is only used by routes that need to introspect
    or mutate the driver's child registry.
    """
    project_device = _project_device_entry(engine, device_id)
    if project_device is None:
        raise HTTPException(
            status_code=404, detail=f"Device '{device_id}' not found",
        )
    driver = engine.devices.get_driver(device_id)
    if driver is None:
        raise HTTPException(
            status_code=503,
            detail=f"Device '{device_id}' has no live driver "
                   f"(orphaned or disabled)",
        )
    return driver, project_device


@router.get("/devices/{device_id}/children")
async def list_child_entities(device_id: str) -> dict[str, Any]:
    """List every child entity grouped by type, with the per-type schema
    and current registered children.

    Returns an empty payload (200, no children) when the device exists in
    the project but has no live driver (orphan/disabled) or the driver
    didn't declare ``child_entity_types``. Returns 404 only when
    ``device_id`` itself isn't in the project.
    """
    engine = _get_engine()
    project_device = _project_device_entry(engine, device_id)
    if project_device is None:
        raise HTTPException(
            status_code=404, detail=f"Device '{device_id}' not found",
        )

    driver = engine.devices.get_driver(device_id)
    if driver is None:
        return {
            "device_id": device_id,
            "child_entity_types": {},
            "children": {},
        }

    types = driver.get_child_entity_types()
    children: dict[str, list[dict[str, Any]]] = {}
    for ctype in types:
        ids = driver.list_children(ctype)
        children[ctype] = [
            build_child_entry(driver, project_device, ctype, lid)
            for lid in ids
        ]
    return {
        "device_id": device_id,
        "child_entity_types": types,
        "children": children,
    }


@router.get("/devices/{device_id}/children/{child_type}")
async def list_child_entities_by_type(
    device_id: str, child_type: str,
) -> dict[str, Any]:
    """List registered children of one type."""
    driver, project_device = _ensure_driver_for_children(
        _get_engine(), device_id,
    )
    types = driver.get_child_entity_types()
    if child_type not in types:
        raise HTTPException(
            status_code=404,
            detail=f"Driver '{driver.DRIVER_INFO.get('id', '?')}' does not "
                   f"declare child type '{child_type}'",
        )
    ids = driver.list_children(child_type)
    entries = [
        build_child_entry(driver, project_device, child_type, lid)
        for lid in ids
    ]
    return {
        "device_id": device_id,
        "child_type": child_type,
        "schema": types[child_type],
        "children": entries,
    }


@router.get("/devices/{device_id}/children/{child_type}/{local_id}")
async def get_child_entity(
    device_id: str, child_type: str, local_id: str,
) -> dict[str, Any]:
    """Return one registered child's full state + project metadata."""
    driver, project_device = _ensure_driver_for_children(
        _get_engine(), device_id,
    )
    types = driver.get_child_entity_types()
    if child_type not in types:
        raise HTTPException(
            status_code=404,
            detail=f"Driver '{driver.DRIVER_INFO.get('id', '?')}' does not "
                   f"declare child type '{child_type}'",
        )
    local_id = _coerce_local_id(types, child_type, local_id)
    try:
        # Validate range up-front so an out-of-range path component reads
        # as 404 instead of falling through to "not registered".
        driver.format_child_id(child_type, local_id)
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=404, detail=str(e)) from None
    if not driver.is_child_registered(child_type, local_id):
        raise HTTPException(
            status_code=404,
            detail=f"Child {child_type} {local_id} is not currently "
                   f"registered on device '{device_id}'",
        )
    entry = build_child_entry(driver, project_device, child_type, local_id)
    return {"device_id": device_id, "child_type": child_type, **entry}


@router.patch("/devices/{device_id}/children/{child_type}/{local_id}")
async def update_child_entity(
    device_id: str,
    child_type: str,
    local_id: str,
    body: ChildEntityPatchRequest,
) -> dict[str, Any]:
    """Update a child's user label and/or freeform config.

    Persists to the project file (so the label survives reload even if
    the child isn't currently registered) and, when the child is live,
    mirrors the label into its ``label`` state key so subscribers see
    the change without waiting for the next reload.
    """
    if body.label is None and body.config is None:
        raise HTTPException(
            status_code=422,
            detail="At least one of 'label' or 'config' must be provided",
        )

    engine = _get_engine()
    driver, project_device = _ensure_driver_for_children(engine, device_id)

    types = driver.get_child_entity_types()
    if child_type not in types:
        raise HTTPException(
            status_code=404,
            detail=f"Driver '{driver.DRIVER_INFO.get('id', '?')}' does not "
                   f"declare child type '{child_type}'",
        )
    local_id = _coerce_local_id(types, child_type, local_id)
    try:
        padded = driver.format_child_id(child_type, local_id)
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from None

    # Merge — don't overwrite the whole entry — so a label-only PATCH
    # doesn't wipe an existing config dict, and vice versa.
    result_device = None

    def mutate(project):
        nonlocal result_device
        device_copy = next(
            (d for d in project.devices if d.id == project_device.id), None
        )
        if device_copy is None:
            raise HTTPException(
                status_code=404, detail=f"Device '{device_id}' not found"
            )
        type_map = device_copy.child_entities.setdefault(child_type, {})
        existing = type_map.get(padded)
        new_label = (
            body.label if body.label is not None
            else (existing.label if existing else "")
        )
        new_config = (
            dict(body.config) if body.config is not None
            else (dict(existing.config) if existing else {})
        )
        type_map[padded] = ChildEntityConfig(label=new_label, config=new_config)

        # Apply the change to the live runtime FIRST, so the seam's device
        # reconcile sees runtime == project and does not tear down / re-add a
        # connected device for an edit this route already applied in place:
        #
        # 1. The driver's project-metadata view, so future register_child calls
        #    (re-registration after deregister, etc.) seed the latest label.
        driver.set_project_child_entities({
            ctype: {pid: {"label": cfg.label, "config": dict(cfg.config)}
                    for pid, cfg in pid_map.items()}
            for ctype, pid_map in device_copy.child_entities.items()
        })
        # 2. The device manager's stored config (the dict _sync_devices compares
        #    against the project's resolved config).
        runtime_cfg = engine.devices.get_device_config(device_id)
        if runtime_cfg is not None:
            runtime_cfg["child_entities"] = device_copy.model_dump()["child_entities"]
        # 3. Live state mirror — only if the child is currently registered.
        #    An unregistered project entry still gets persisted below; the live
        #    state key is created on the next register_child.
        if body.label is not None and driver.is_child_registered(child_type, local_id):
            driver.set_child_state(child_type, local_id, "label", new_label)
        result_device = device_copy

    await engine.apply_project_edit(mutate)

    entry = build_child_entry(driver, result_device, child_type, local_id)
    return {"device_id": device_id, "child_type": child_type, **entry}


@router.post("/devices/{device_id}/children/refresh")
@programmer_reply
async def refresh_child_entities(device_id: str) -> dict[str, Any]:
    """Ask the driver to re-discover its child entities from the device.

    Returns 501 if the driver doesn't implement ``refresh_children``,
    503 if the device isn't currently connected, or 404 if the device
    isn't in the project. Drivers that implement ``refresh_children``
    are expected to reconcile their child set via ``register_child`` /
    ``deregister_child`` so subscribers see the diff atomically.
    """
    engine = _get_engine()
    driver, _ = _ensure_driver_for_children(engine, device_id)
    if not driver.get_state("connected"):
        raise HTTPException(
            status_code=503,
            detail=f"Device '{device_id}' is not connected",
        )
    try:
        result = await driver.refresh_children()
    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e)) from None
    except Exception as e:
        raise _api_error(
            500, f"Failed to refresh children on device '{device_id}'", e,
        )
    return {"status": "refreshed", "device_id": device_id, "result": result}


# --- Connections (Site Config) ---


def _split_known_connection_ids(
    project, table: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """Partition a connection table into entries for devices that exist in the
    project and a list of unknown ids.

    The single-device ``PUT /connections/{id}`` 404s on an unknown id. The
    bulk replace + import paths instead keep the known entries and report the
    unknown ones, so importing a partial site config still works without
    persisting orphaned/garbage connection rows that no device will ever read.
    """
    known = {d.id for d in project.devices}
    kept = {did: conn for did, conn in table.items() if did in known}
    skipped = [did for did in table if did not in known]
    return kept, skipped


@router.get("/connections")
async def get_connections() -> dict[str, Any]:
    """Get the full connection table (site-specific device connection overrides)."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")
    return {"connections": dict(engine.project.connections)}


@router.put("/connections/{device_id}")
async def update_connection(device_id: str, request: Request) -> dict[str, Any]:
    """Update connection overrides for a single device."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    overrides = await request.json()
    if not isinstance(overrides, dict):
        raise HTTPException(status_code=422, detail="Connection overrides must be a JSON object")

    def mutate(project):
        device = next((d for d in project.devices if d.id == device_id), None)
        if device is None:
            raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")
        # One device's connection is refused blank the way PATCH refuses it.
        # The bulk replace and the import below are whole-table operations,
        # like a project save, and never refuse. See core/required_config.py.
        missing = missing_for_driver(
            device.driver, merged_device_config(device.driver, device.config, overrides),
        )
        if missing:
            raise HTTPException(
                status_code=422,
                detail=required_sentence([label for _key, label in missing]),
            )
        project.connections[device_id] = overrides

    # The connections-section diff hot-swaps the device — and, if this is a
    # bridge, re-resolves every device bound through it (the old per-device
    # update missed those).
    await engine.apply_project_edit(mutate)
    return {"status": "updated", "device_id": device_id}


@router.put("/connections")
async def update_connections_bulk(request: Request) -> dict[str, Any]:
    """Bulk-update the entire connection table."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    table = await request.json()
    if not isinstance(table, dict) or not all(isinstance(v, dict) for v in table.values()):
        raise HTTPException(status_code=422, detail="Connection table must be a JSON object of objects")

    result: dict[str, Any] = {}

    def mutate(project):
        kept, skipped = _split_known_connection_ids(project, table)
        project.connections = kept
        result["kept"], result["skipped"] = kept, skipped

    # An incremental edit, not a whole new project: the connections diff
    # re-syncs the affected devices without the full-reload side effects
    # (startup triggers re-firing, running macros cancelled).
    await engine.apply_project_edit(mutate)
    return {"status": "updated", "count": len(result["kept"]), "skipped": result["skipped"]}


@router.delete("/connections/{device_id}")
async def delete_connection(device_id: str) -> dict[str, Any]:
    """Remove connection overrides for a device (reverts to config defaults)."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    def mutate(project):
        if device_id not in project.connections:
            raise HTTPException(status_code=404, detail=f"No connection overrides for '{device_id}'")
        project.connections.pop(device_id, None)

    # The connections diff re-syncs the device with config defaults only.
    await engine.apply_project_edit(mutate)
    return {"status": "deleted", "device_id": device_id}


@router.get("/connections/export")
async def export_connections() -> dict[str, dict[str, Any]]:
    """Export the connection table as a site config JSON."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    # Enrich with device names for readability
    table = {}
    for device_id, conn in engine.project.connections.items():
        entry = dict(conn)
        for d in engine.project.devices:
            if d.id == device_id:
                entry["_device_name"] = d.name
                entry["_driver"] = d.driver
                break
        table[device_id] = entry
    return table


@router.post("/connections/import")
async def import_connections(request: Request) -> dict[str, Any]:
    """Import a site config JSON into the connection table."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    table = await request.json()
    if not isinstance(table, dict) or not all(isinstance(v, dict) for v in table.values()):
        raise HTTPException(status_code=422, detail="Import data must be a JSON object of objects")

    # Strip metadata fields (start with _) and apply
    cleaned: dict[str, dict[str, Any]] = {}
    for device_id, conn in table.items():
        cleaned[device_id] = {k: v for k, v in conn.items() if not k.startswith("_")}

    result: dict[str, Any] = {}

    def mutate(project):
        kept, skipped = _split_known_connection_ids(project, cleaned)
        project.connections = kept
        result["kept"], result["skipped"] = kept, skipped

    # Incremental edit (see the bulk-update route above).
    await engine.apply_project_edit(mutate)
    return {"status": "imported", "count": len(result["kept"]), "skipped": result["skipped"]}
