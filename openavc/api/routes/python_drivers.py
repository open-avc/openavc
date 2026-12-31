"""Python driver source management — the Programmer IDE's Code view.

CRUD over the ``.py`` files in ``driver_repo/``: list, read, save, create,
delete, hot-reload, and export as a bundle. Every path resolves through
`_safe_driver_path`, so a driver id can only ever name a file inside
``driver_repo/``, and it names the file that IS that driver
(``driver_loader.python_driver_file``): the one whose source declares the id,
whatever it was called when it was uploaded. An id names a file by the
driver file name rule (``driver_file_name``), which a driver
installed with a hyphen or capitals in its id meets; New Driver holds the id
it gives to the narrower id pattern (``driver_id``), and a save holds a new
id it writes into DRIVER_INFO to it too.

**What follows a change.** The create, the delete and the reload end with
``driver_change.changed`` (the simulation, the devices on the driver,
Discovery, the announcement), as every other door that changes a driver does.
A plain save writes the file and registers nothing, so the running driver is
the one it was and nothing follows it; Save & Reload is the save and then the
reload.

**A Python driver is a file set, not a file.** The main ``<id>.py`` travels
with its conventional siblings — ``<id>_discovery.py`` (discovery probe) and
``<id>_sim.py`` (simulator), and with its collections. Install fetches them
as one unit, so export and delete treat them as one unit too. The sibling
lookup lives in ``drivers.driver_loader.driver_companions``, which the
uninstall and project exports ask too, the ZIP itself is
``drivers.driver_bundle``'s, and where the collections are is
``drivers.collections_beside``'s.

Note the auth posture, which is deliberately *stricter* than its neighbours:
every write here carries `require_claimed_auth` on top of the router's
programmer auth, because saving a driver is arbitrary code that this server
will import and run. The definition-CRUD writes next door do not, and
`tests/test_route_auth_posture.py` pins the difference.

Split out of `routes/drivers.py`, which had grown to hold three unrelated
tenants.
"""

import os
import stat
from pathlib import Path
from typing import Any

from openavc.api.host_policy import EndpointPolicy, endpoint_policy, ProgrammerRoute
from fastapi import APIRouter, Depends, HTTPException, Response

from openavc.core.host_policy import HostCategory
from openavc.api.auth import authenticate_claimed_request, require_claimed_auth
from openavc.api.errors import api_error as _api_error
from openavc.api.models import PythonDriverCreateRequest
from openavc.drivers import collections_beside
from openavc.drivers.driver_bundle import driver_bundle
from openavc.drivers.driver_change import announce, changed, file_revision, holding, revision
from openavc.drivers.driver_id import id_refusal
from openavc.drivers.driver_in_use import project_devices_on
from openavc.core.checked_names import checked_driver_file_stem
from openavc.drivers.driver_file_name import keeps_installed_id
from openavc.drivers.driver_loader import (
    declared_driver_info,
    driver_companions,
    driver_files_for,
    driver_name_refusal,
    is_driver_file,
    python_driver_file,
    read_library_ahead,
    require_mutable_driver_file,
    restore_driver_registration,
    serving_file,
)
from openavc.utils.fileio import atomic_write_bytes, sync_folder
from openavc.utils.logger import get_logger
from openavc.drivers.registry import register_driver, require_mutable_driver

log = get_logger(__name__)

router = APIRouter(route_class=ProgrammerRoute)


def remove_python_companions(main_path: Path) -> list[str]:
    """Delete a Python driver's conventional sibling companions.

    Install / import fetch the trio as one unit, so deleting the driver
    removes it as one unit too, its collections with it — otherwise orphaned
    companions linger in ``driver_repo/``. Returns the names removed.
    """
    companions, collections = driver_companions(main_path), collections_beside.file_beside(main_path)
    for companion in companions:
        if companion != collections:
            companion.unlink(missing_ok=True)
    collections_beside.forget(main_path)
    return [companion.name for companion in companions if not companion.exists()]


def _check_driver_id(driver_id: str) -> str:
    """The driver ID, refused 400 when it could not be a file name in
    driver_repo/; a door builds its path from what this answers
    (core/checked_names)."""
    checked = checked_driver_file_stem(driver_id)
    if checked is None:
        raise HTTPException(status_code=400, detail="Invalid driver ID: only alphanumeric, underscore, and hyphen allowed")
    return checked


def _safe_driver_path(driver_id: str) -> Path:
    """Resolve a driver ID to a safe file path in driver_repo/. An id that
    names a companion or a helper names no driver: 404."""
    from openavc.system_config import DRIVER_REPO_DIR

    driver_id = _check_driver_id(driver_id)
    filepath = python_driver_file(DRIVER_REPO_DIR, driver_id)

    # Ensure path stays within driver_repo/
    try:
        filepath.resolve().relative_to(DRIVER_REPO_DIR.resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid driver ID")

    if not is_driver_file(filepath):
        raise HTTPException(status_code=404, detail=f"Python driver '{driver_id}' not found")
    return filepath


@router.get("/python-drivers")
async def list_python_drivers() -> dict:
    """List all Python driver files in driver_repo/."""
    from openavc.drivers.driver_loader import list_python_drivers as _list
    from openavc.system_config import DRIVER_REPO_DIR

    await read_library_ahead()
    drivers = _list([DRIVER_REPO_DIR])

    # The project devices on each driver, as its delete is refused for
    for driver in drivers:
        devices = project_devices_on({driver["id"]})
        driver["devices_using"] = [device.id for device in devices]

    return {"drivers": drivers}


@router.get("/python-drivers/{driver_id}/source")
async def get_python_driver_source(driver_id: str) -> dict:
    """Read the source code of a Python driver file, with the revision of
    the bytes it was read from (``driver_change.revision``), which a save
    names."""
    await read_library_ahead()
    filepath = _safe_driver_path(driver_id)

    if not filepath.exists():
        raise HTTPException(status_code=404, detail=f"Python driver '{driver_id}' not found")

    from openavc.drivers.python_source import SourceDecodeError, decode_python_source

    try:
        data = filepath.read_bytes()
        source = decode_python_source(data, filepath.name)
    except SourceDecodeError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except OSError as e:
        raise _api_error(500, f"Could not read driver '{driver_id}'.", e)

    return {
        "driver_id": driver_id,
        "filename": filepath.name,
        "source": source,
        "revision": revision(data),
    }


@router.get("/python-drivers/{driver_id}/bundle")
async def export_python_driver_bundle(driver_id: str, collections: bool = True):
    """Export a Python driver, its companions and its collections as a .zip
    bundle (``driver_bundle``). ``collections`` off leaves those out."""
    await read_library_ahead()
    main_path = _safe_driver_path(driver_id)
    if not main_path.exists():
        raise HTTPException(status_code=404, detail=f"Python driver '{driver_id}' not found")
    return bundle_answer(main_path, driver_id, collections)


def bundle_answer(main_path: Path, driver_id: str, collections: bool) -> Response:
    return Response(
        content=driver_bundle(main_path, driver_id, collections),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{driver_id}.zip"'},
    )


@router.put("/python-drivers/{driver_id}/source", dependencies=[Depends(require_claimed_auth)])
@endpoint_policy(EndpointPolicy(HostCategory.PROGRAMMER, authenticate_claimed_request))
async def save_python_driver_source(driver_id: str, body: dict) -> dict:
    """Save the source code of a Python driver file.

    ``require_valid_syntax`` decides what happens to source that will not
    parse, or that the driver check refuses (``python_driver_refusals``, what
    ``python -m openavc.drivers.check`` says about the same file), and the two
    answers belong to the two buttons in the Code view:

    * **Save** (default, flag absent) writes it and *says so* —
      ``{"status": "saved", "syntax_error": ..., "line": N}``, or
      ``"issues": [...]`` for what the check refuses. Half-finished code is
      the normal state of an editor and refusing to keep it would lose work;
      what the author must not do is walk away believing the file is fine.
    * **Save & Reload** (flag set) refuses: ``{"status": "error", ...}`` and
      **nothing is written**. That button means "make this the live driver",
      and a file that cannot parse cannot load on any future startup — so
      persisting it swaps a working driver on disk for one that drops its
      devices at the next restart, while the still-running process hides it.
      A file the check refuses would load, so the refusal is the author's
      door holding it to the rules the catalog and the checker hold it to.

    A refusal is reported at HTTP 200 in the body, matching the reload route
    next door (documented behaviour), because the editor needs the structured
    ``line`` to mark the offending row and an HTTPException detail is prose.

    ``revision`` names the copy the source was read at (the read's
    ``revision``): a save from a copy another session has saved over since
    is refused before anything about the source is judged (409, ``code``
    ``driver_changed``, the revision on disk beside it), by either button. A
    body with no ``revision`` is not held. A write answers the revision it
    stored.
    """
    from openavc.api.routes.driver_definitions import revision_or_answer

    async with holding(driver_id):
        require_mutable_driver(driver_id)
        filepath = _safe_driver_path(driver_id)
        source = body.get("source")
        if source is None:
            raise HTTPException(status_code=422, detail="Missing 'source' field")

        if not filepath.exists():
            raise HTTPException(status_code=404, detail=f"Python driver '{driver_id}' not found")
        revision_or_answer(body.get("revision"), file_revision(filepath))

        data = _source_bytes(source)
        require_mutable_driver_file(filepath.name, data)
        problems = await _source_problems(source, filepath.name)
        if problems and body.get("require_valid_syntax"):
            return {"status": "error", "driver_id": driver_id, "saved": False, **problems}

        try:
            # Through a link to where it leads, as a write in place did:
            # the link is kept.
            real = Path(os.path.realpath(filepath))
            atomic_write_bytes(real, data, stat.S_IMODE(real.stat().st_mode))
        except OSError as e:
            raise _api_error(500, f"Could not save driver '{driver_id}'.", e)

        return {
            "status": "saved",
            "driver_id": driver_id,
            "revision": revision(data),
            **_kept(problems),
        }


def _source_bytes(source: str) -> bytes:
    """The bytes the Code view writes for ``source``: what the import reads
    back as that text. Text they cannot hold is refused (422) whichever
    button sent it, since no bytes would keep it as written."""
    from openavc.drivers.python_source import SourceEncodeError, encode_python_source

    try:
        return encode_python_source(source)
    except SourceEncodeError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


async def _source_problems(source: str, filename: str) -> dict[str, Any]:
    """What is wrong with the source, as the save answers it: why it will not
    parse (``error`` and ``line``), else what the driver check refuses
    (``error`` and ``issues``), else nothing."""
    from openavc.drivers.driver_loader import python_source_syntax_error

    syntax = python_source_syntax_error(source, filename)
    if syntax:
        return syntax
    issues = await _source_refusals(source, filename)
    return {"error": _issues_sentence(issues), "issues": issues} if issues else {}


def _kept(problems: dict[str, Any]) -> dict[str, Any]:
    """How a plain Save, which writes the source anyway, says what is wrong
    with it: the check's issues, or the syntax error and its line."""
    if "issues" in problems:
        return {"issues": problems["issues"]}
    if problems:
        return {"syntax_error": problems["error"], "line": problems["line"]}
    return {}


async def _source_refusals(source: str, filename: str) -> list[str]:
    """What the driver check refuses in source that parses: the file's
    DRIVER_INFO read without importing it, as ``drivers.check`` reads it.
    Source with no DRIVER_INFO written as a literal class attribute has
    nothing the check can read; whether it loads is the reload's answer."""
    from openavc.drivers.python_info import (
        ExtractError,
        extract_python_driver_info_from_source,
        python_driver_refusals,
    )

    from openavc.system_config import DRIVER_REPO_DIR

    try:
        info, _ = extract_python_driver_info_from_source(source, filename)
    except ExtractError:
        return []
    kept = await keeps_installed_id([DRIVER_REPO_DIR], info.get("id"))
    return python_driver_refusals(info, keeps_id=kept)


def _issues_sentence(issues: list[str]) -> str:
    """The refusal's one line: how many problems the driver check found."""
    count = len(issues)
    return f"The driver check found {count} problem{'s' if count != 1 else ''} to fix first"


@router.post("/python-drivers", dependencies=[Depends(require_claimed_auth)])
@endpoint_policy(EndpointPolicy(HostCategory.PROGRAMMER, authenticate_claimed_request))
async def create_python_driver(body: PythonDriverCreateRequest) -> dict:
    """Create a new Python driver file."""
    async with holding(body.id):
        return await _create_python_driver(body)


async def _create_python_driver(body: PythonDriverCreateRequest) -> dict:
    """The Code view's create, from its first check to its announcement."""
    from openavc.system_config import DRIVER_REPO_DIR

    data = _source_bytes(body.source)
    declared_id = declared_driver_info(f"{body.id}.py", data).get("id")
    _refuse_a_new_id(body.id, declared_id)
    require_mutable_driver(body.id)
    filepath = _safe_driver_path(body.id)
    require_mutable_driver_file(filepath.name, data)
    _refuse_an_id_already_served(body.id, declared_id)

    # Ensure driver_repo/ exists
    DRIVER_REPO_DIR.mkdir(parents=True, exist_ok=True)

    # 'x' mode fails if the file already exists. The source is on disk before
    # this answers (a power cut cannot bring it back empty), and a file this
    # create could not finish is removed, so trying again is not answered
    # "already exists".
    try:
        with open(filepath, "xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        raise HTTPException(status_code=409, detail=f"Python driver '{body.id}' already exists")
    except OSError as e:
        filepath.unlink(missing_ok=True)
        raise _api_error(500, f"Could not create driver '{body.id}'.", e)
    sync_folder(filepath.parent)

    # Try to load and register immediately; why it did not load is kept for
    # its row in the list.
    from openavc.drivers.driver_loader import read_library_python_driver

    driver_class = read_library_python_driver(filepath).driver_class
    if driver_class:
        registered = driver_class.DRIVER_INFO["id"]
        _register_created(driver_class, filepath)
        await changed(registered)
    else:
        # A file that does not load serves nothing yet: only the lists change.
        await announce(body.id)
    return {"status": "created", "driver_id": body.id}


def _refuse_a_new_id(file_id: str, declared_id: Any) -> None:
    """New Driver gives a driver its id twice, the file's name and the id its
    DRIVER_INFO declares (the one it registers under), so both are held to
    the id pattern; an id the source computes is not judged. The file's name
    is held to one the loader reads as a driver's too."""
    refused = id_refusal(file_id) or id_refusal(declared_id)
    if refused:
        raise HTTPException(status_code=400, detail=f"Invalid driver ID: {refused}")
    unsavable = driver_name_refusal(f"{file_id}.py")
    if unsavable:
        raise HTTPException(status_code=400, detail=unsavable)


def _refuse_an_id_already_served(*driver_ids: Any) -> None:
    """New Driver never takes an id another driver file serves, a definition
    or a Python driver under another name: the new file would serve it from
    then on, with the devices on it. The Driver Builder's create refuses it in
    the same words."""
    from openavc.system_config import DRIVER_DEFINITIONS_DIR, DRIVER_REPO_DIR

    for driver_id in filter(None, driver_ids):
        if serving_file([DRIVER_DEFINITIONS_DIR, DRIVER_REPO_DIR], driver_id) is not None:
            raise HTTPException(
                status_code=409,
                detail=f'Another driver named "{driver_id}" already exists. Choose a different ID.',
            )


def _register_created(driver_class: type, filepath: Path) -> None:
    """The class a created file loaded, registered under the id it turned out
    to declare, once that id is made this change's. While another change to
    that driver is under way, or when the registry refuses the class (an id
    the source works out to a reserved one), the file just created goes
    again, so nothing is left half made and the same create can be tried
    later."""
    from openavc.api.routes.drivers import claim_or_answer
    from openavc.drivers.python_modules import forget_module

    try:
        claim_or_answer(driver_class.DRIVER_INFO["id"])
        register_driver(driver_class)
    except BaseException:
        forget_module(filepath)
        filepath.unlink(missing_ok=True)
        raise


@router.delete("/python-drivers/{driver_id}", dependencies=[Depends(require_claimed_auth)])
@endpoint_policy(EndpointPolicy(HostCategory.PROGRAMMER, authenticate_claimed_request))
async def delete_python_driver(driver_id: str) -> dict:
    """Delete a Python driver: every file that is that driver, with each
    one's companions, so a renamed copy cannot come back at the next start."""
    async with holding(driver_id):
        return await _delete_python_driver(driver_id)


async def _delete_python_driver(driver_id: str) -> dict:
    """The Code view's delete, from its first check to its announcement."""
    from openavc.system_config import DRIVER_REPO_DIR

    require_mutable_driver(driver_id)
    driver_id = _check_driver_id(driver_id)  # several copies are no bar to deleting them all
    files = driver_files_for(DRIVER_REPO_DIR, driver_id, ".py")

    if not files:
        raise HTTPException(status_code=404, detail=f"Python driver '{driver_id}' not found")
    from openavc.api.routes.drivers import in_use_or_answer

    in_use_or_answer(driver_id, files)

    # Remove each file + its sibling companions (discovery / sim), so deleting
    # a driver that was imported or installed as a bundle doesn't leave orphans.
    from openavc.drivers.python_modules import forget_module

    removed_companions: list[str] = []
    for filepath in files:
        filepath.unlink()
        removed_companions.extend(remove_python_companions(filepath))
        forget_module(filepath)

    # Whatever still serves the id (a definition beside it, a built-in)
    # serves it now; when nothing does, the id is dropped.
    from openavc.system_config import DRIVER_DEFINITIONS_DIR

    restored = restore_driver_registration(driver_id, [DRIVER_DEFINITIONS_DIR, DRIVER_REPO_DIR])

    log.info(f"Deleted Python driver: {driver_id}")
    if restored:
        await changed(driver_id)
    else:
        # Discovery stops suggesting it, and stops running its discovery check.
        await changed(gone=[driver_id])
    return {"status": "deleted", "driver_id": driver_id, "removed_companions": removed_companions}


@router.post("/python-drivers/{driver_id}/reload", dependencies=[Depends(require_claimed_auth)])
@endpoint_policy(EndpointPolicy(HostCategory.PROGRAMMER, authenticate_claimed_request))
async def reload_python_driver_endpoint(driver_id: str) -> dict:
    """Hot-reload a Python driver and reconnect affected devices."""
    async with holding(driver_id):
        return await _reload_python_driver(driver_id)


async def _reload_python_driver(driver_id: str) -> dict:
    """The Code view's reload, from its first check to its announcement. The
    id the file declares now, and the one it declared, are this change's
    before either is registered or dropped."""
    from openavc.api.routes.drivers import claim_or_answer

    require_mutable_driver(driver_id)
    filepath = _safe_driver_path(driver_id)

    if not filepath.exists():
        raise HTTPException(status_code=404, detail=f"Python driver '{driver_id}' not found")

    from openavc.drivers.driver_loader import reload_python_driver

    require_mutable_driver_file(filepath.name, filepath.read_bytes())
    result = reload_python_driver(filepath, claim=claim_or_answer)

    if result["status"] == "error":
        return result

    # What follows every driver change: the simulation reads the file again,
    # the devices on it are built again (on the id it declared too, when the
    # reload renamed it, so they are left waiting rather than running the old
    # class), Discovery matches against it, and every Programmer is told.
    new_driver_id = result["driver_id"]
    old_driver_id = result.get("old_driver_id")
    renamed = [old_driver_id] if old_driver_id and old_driver_id != new_driver_id else []
    outcome = await changed(new_driver_id, *renamed)

    result["devices_reconnected"] = outcome.reconnected
    return result
