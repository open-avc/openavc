"""Device Audit over HTTP: ``/api/audit``.

On the authenticated router: an audit sends traffic to an address the
programmer chooses and pauses project devices, the same privilege as adding a
device. Writes sit on the control rate tier with the other commissioning
routes. Every rule lives in ``openavc/audit/``; this module parses, calls, and
turns a refusal into its sentence.

- ``GET /audit/conflicts?address=``: the project devices that connect to that
  host (``core.device_config.devices_at_host``), to pause before anything is
  sent.
- ``GET /audit/devices/{device_id}``: what "Audit this device" on a device
  page starts from (``audit/origin.py``): the address and the driver, or why
  that device cannot be audited.
- ``POST /audit/sessions``, ``GET /audit/sessions/current``,
  ``DELETE /audit/sessions/{id}`` (``?cancel=true`` for Cancel).
- ``POST /audit/sessions/{id}/network-check``;
  ``PATCH /audit/sessions/{id}/tester``.
- ``POST /audit/sessions/{id}/driver`` (the driver chosen, or none yet) and
  ``POST /audit/sessions/{id}/next-driver`` ("Test another driver").
- ``GET /audit/sessions/{id}/saved-settings`` (paused project devices whose
  settings the chosen driver can use, secrets withheld) and
  ``POST /audit/sessions/{id}/connection`` (the settings, and what connecting
  will send).
- ``POST /audit/sessions/{id}/connect`` (connect and listen),
  ``POST /audit/sessions/{id}/listen/extend`` ("Keep listening") and
  ``POST /audit/sessions/{id}/front-panel`` (the front-panel check's answer).
- ``POST /audit/sessions/{id}/commands/{name}`` (Send one command, or Try
  again), ``POST /audit/sessions/{id}/queries`` (run every status query),
  ``POST /audit/sessions/{id}/auto`` and ``POST /audit/sessions/{id}/auto/stop``
  (the audit's own pass: it sends the commands it can check and put back,
  each put back; ``audit/auto_pass.py``),
  ``POST /audit/sessions/{id}/watch/extend`` ("Wait longer") and
  ``POST /audit/sessions/{id}/watch/stop`` ("Stop watching") and
  ``POST /audit/sessions/{id}/answers`` ("Did it happen?"), and
  ``GET /audit/sessions/{id}/children/{child_type}`` (the driver's own
  children, for a command's child picker); ``audit/commands.py``.
- ``POST /audit/sessions/{id}/settings/{key}`` (write a device setting, read
  it back, put the old value back) and
  ``POST /audit/sessions/{id}/settings/{key}/restore`` ("Put it back");
  ``audit/settings.py``.
- ``POST /audit/sessions/{id}/power-cycle`` and
  ``POST /audit/sessions/{id}/cable-pull`` (start a test),
  ``POST /audit/sessions/{id}/outage/mark`` (the person's "it is off" and "it
  is back on") and ``POST /audit/sessions/{id}/outage/stop``;
  ``audit/outage.py``.
- ``GET /audit/sessions/{id}/report`` (the zip, also kept in recent reports;
  ``?format=json`` for the record itself).
- ``GET /audit/reports``, ``GET`` and ``DELETE /audit/reports/{name}``.
- ``POST /audit/sessions/{id}/report/send`` (save the report as it stands,
  then send it to OpenAVC) and ``POST /audit/reports/{name}/send`` (send a
  saved one); ``support/report_upload.py``. Each answers ``{name, report_id,
  sent, reference, failure, status, report_url}``, a failure included: the
  send was tried.

Live progress is the WebSocket's ``audit.subscribe`` (``api/ws.py``), sent to
the subscribing client only.
"""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from openavc.api.host_policy import ProgrammerRoute
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

from openavc.api._engine import _get_engine
from openavc.api.models import (
    AuditAnswerRequest,
    AuditCommandRequest,
    AuditConnectionRequest,
    AuditDriverRequest,
    AuditFrontPanelRequest,
    AuditOutageMarkRequest,
    AuditSettingRequest,
    AuditStartRequest,
    AuditTesterRequest,
    CommandFileBeginRequest,
)
from openavc.audit.commands import NOT_CONNECTED_YET, commands_for
from openavc.audit.footprint import open_for_session, resolve_address, start_check
from openavc.audit.listen import start_listen
from openavc.audit.origin import device_target, origin_for
from openavc.audit.outage import CABLE_PULL, POWER_CYCLE, current_outage, start_outage
from openavc.audit.settings import settings_for
from openavc.audit.passes import (
    choose_driver,
    current_run,
    next_driver,
    open_runs,
    saved_settings,
    set_connection,
)
from openavc.audit.sandbox import refuse_while_shared, target_names
from openavc.audit.report import (
    build_report,
    default_store,
    save_session_report,
)
from openavc.audit.report_store import ReportStore
from openavc.audit.session import (
    CANCELLED,
    FINISHED,
    AuditBusy,
    AuditError,
    AuditManager,
    AuditNotFound,
    AuditOptions,
    AuditSession,
    AuditTarget,
)
from openavc.api.routes.problem_reports import send_saved
from openavc.core.device_config import devices_at_host
from openavc.utils.logger import get_logger

log = get_logger(__name__)

router = APIRouter(route_class=ProgrammerRoute, prefix="/audit")

_manager: AuditManager | None = None
_discovery: Any = None
_store: ReportStore | None = None


def configure(manager: AuditManager, discovery: Any, store: ReportStore | None = None) -> None:
    """Wire the audit routes to the server's manager and discovery engine.

    Also makes every session save its report when it ends.
    """
    global _manager, _discovery, _store
    _manager = manager
    _discovery = discovery
    _store = store

    async def save_at_end(session: AuditSession) -> None:
        await save_session_report(session, _report_store())

    manager.add_end_hook(save_at_end)


def manager_or_none() -> AuditManager | None:
    return _manager


def _get_manager() -> AuditManager:
    if _manager is None:
        raise HTTPException(
            status_code=503,
            detail="Device audits are not available yet. Wait for OpenAVC to finish starting, "
                   "then try again.",
        )
    return _manager


def _report_store() -> ReportStore:
    global _store
    if _store is None:
        _store = default_store()
    return _store


def _session(session_id: str) -> AuditSession:
    try:
        session = _get_manager().get(session_id)
    except AuditNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    session.touch()
    return session


def _device_rows(engine: Any, names: list[str]) -> list[dict[str, Any]]:
    project = getattr(engine, "project", None)
    if project is None:
        return []
    rows = []
    for conn in devices_at_host(project, names):
        row = conn.to_dict()
        devices = getattr(engine, "devices", None)
        row["connected"] = bool(engine.state.get(f"device.{conn.device_id}.connected"))
        row["paused"] = devices is not None and devices.is_paused(conn.device_id)
        # Not running (disabled, its driver not installed, or its driver or
        # its settings failed): it holds no connection, so there is nothing
        # to pause.
        row["running"] = devices is None or devices.runs(conn.device_id)
        rows.append(row)
    return rows


@router.get("/conflicts")
async def audit_conflicts(address: str) -> dict[str, Any]:
    """The project devices that connect to this address."""
    address = address.strip()
    if not address:
        raise HTTPException(status_code=422, detail="Enter the device's IP address or host name.")
    ip = await resolve_address(address)
    engine = _get_engine()
    names = await target_names(getattr(engine, "project", None), address, ip)
    return {
        "address": address,
        "ip": ip,
        "resolved": bool(ip),
        "devices": _device_rows(engine, names),
    }


@router.get("/devices/{device_id}")
async def audit_device_target(device_id: str) -> dict[str, Any]:
    """What an audit of this project device starts from, or why it cannot."""
    target = device_target(getattr(_get_engine(), "project", None), device_id)
    if target is None:
        raise HTTPException(
            status_code=404, detail="That device is no longer in this project.",
        )
    return target


@router.post("/sessions")
async def start_session(body: AuditStartRequest) -> dict[str, Any]:
    """Start an audit of ``address``, pausing the listed project devices."""
    manager = _get_manager()
    address = body.address.strip()
    ip = await resolve_address(address)
    if not ip:
        raise HTTPException(
            status_code=400,
            detail=(
                f"OpenAVC could not find {address}. Check the spelling, or enter the "
                "device's IP address."
            ),
        )
    engine = _get_engine()
    project = getattr(engine, "project", None)
    names = {d.id: d.name for d in project.devices} if project is not None else {}
    for device_id in [*body.pause, *([body.from_device] if body.from_device else [])]:
        if device_id not in names:
            raise HTTPException(
                status_code=404, detail="That device is no longer in this project.",
            )
    try:
        session = await manager.start(
            AuditTarget(address=address, ip=ip),
            AuditOptions(extended=body.extended, snmp_communities=list(body.snmp_communities)),
            pause=[(device_id, names[device_id]) for device_id in body.pause],
            origin=origin_for(
                project, body.from_device, await target_names(project, address, ip),
            ),
        )
    except AuditBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except AuditError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if body.follows_report is not None and session.origin:
        session.follows_report = body.follows_report.model_dump()
    try:
        await open_for_session(session, _discovery)
        open_runs(session)
    except Exception as exc:
        await manager.finish(session.id, CANCELLED)
        if isinstance(exc, ConnectionError):
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        raise
    return {"session": session.to_dict()}


@router.get("/sessions/current")
async def current_session() -> dict[str, Any]:
    """The running audit, if there is one, as the wizard draws it."""
    session = _get_manager().current()
    if session is not None:
        session.touch()
    return {"session": session.to_dict() if session is not None else None}


# A page closing asks with ``when_alone``: the audit is cancelled after this
# long only if no other page follows it (a second tab, or this one reloaded:
# the wizard reopens on the audit the tab followed). Long enough for a slow
# host to serve the reloaded page.
CLOSE_GRACE_SECONDS = 10.0
CHECK_RUNNING = "Wait for the network check to finish."


@router.delete("/sessions/{session_id}")
async def end_session(
    session_id: str, cancel: bool = False, when_alone: bool = False,
) -> dict[str, Any]:
    """Finish (or cancel) the audit: stop it, reconnect what it paused.

    ``when_alone`` (a page closing): cancel it a moment later, and only when
    no page follows it any more."""
    session = _session(session_id)
    if when_alone:
        session.track_task(asyncio.create_task(_cancel_when_alone(session.id)))
        return {"session": session.to_dict()}
    await _get_manager().finish(session.id, CANCELLED if cancel else FINISHED)
    return {"session": session.to_dict()}


async def _cancel_when_alone(session_id: str) -> None:
    await asyncio.sleep(CLOSE_GRACE_SECONDS)
    manager = _get_manager()
    session = manager.current()
    if session is not None and session.id == session_id and session.followers() == 0:
        await manager.finish(session_id, CANCELLED)


async def _refuse_while_shared(session: AuditSession) -> None:
    engine = _get_engine()
    await refuse_while_shared(
        getattr(engine, "project", None), getattr(engine, "devices", None),
        session.target.address, session.target.ip,
    )


@router.post("/sessions/{session_id}/network-check")
async def run_network_check(session_id: str) -> dict[str, Any]:
    """Start the network check; progress arrives over ``audit.subscribe``."""
    session = _session(session_id)
    try:
        await _refuse_while_shared(session)
        start_check(session)
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


async def _catalog() -> list[dict[str, Any]] | None:
    """The community catalog as last fetched (the network check refreshed it)."""
    index = getattr(_discovery, "community_index", None)
    if index is None:
        return None
    try:
        return await index.get_drivers()
    except Exception:
        log.warning("Could not read the driver catalog for an audit", exc_info=True)
        return None


@router.post("/sessions/{session_id}/driver")
async def set_driver(session_id: str, body: AuditDriverRequest) -> dict[str, Any]:
    """Record the driver chosen for the test, or that there is none yet."""
    session = _session(session_id)
    if session.check is None or session.check.status == "idle":
        raise HTTPException(status_code=409, detail="Run the network check first.")
    if session.check.status == "running":
        raise HTTPException(status_code=409, detail=CHECK_RUNNING)
    try:
        await choose_driver(
            session, body.driver_id,
            manufacturer=body.manufacturer, model=body.model, firmware=body.firmware,
            catalog=await _catalog() if body.driver_id else None,
        )
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


@router.post("/sessions/{session_id}/next-driver")
async def test_another_driver(session_id: str) -> dict[str, Any]:
    """Finish with the current driver (its results stay) to choose another."""
    session = _session(session_id)
    await next_driver(session)
    session.publish_state()
    return {"session": session.to_dict()}


@router.get("/sessions/{session_id}/saved-settings")
async def get_saved_settings(session_id: str) -> dict[str, Any]:
    """Paused project devices on the chosen driver, their settings without
    the secrets (which are named, never sent)."""
    session = _session(session_id)
    return {"devices": saved_settings(session, getattr(_get_engine(), "project", None))}


@router.post("/sessions/{session_id}/connection")
async def set_session_connection(session_id: str, body: AuditConnectionRequest) -> dict[str, Any]:
    """The connection settings for the chosen driver, and what connecting sends."""
    session = _session(session_id)
    try:
        await set_connection(
            session, dict(body.config), use_saved=body.use_saved,
            project=getattr(_get_engine(), "project", None),
        )
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


def _listening_run(session: AuditSession):
    run = current_run(session)
    if run is None or run.listen is None:
        raise HTTPException(status_code=409, detail=NOT_CONNECTED_YET)
    return run


@router.post("/sessions/{session_id}/connect")
async def connect_and_listen(session_id: str) -> dict[str, Any]:
    """Connect the chosen driver and listen; progress arrives over
    ``audit.subscribe``."""
    session = _session(session_id)
    if session.check is not None and session.check.status == "running":
        raise HTTPException(status_code=409, detail=CHECK_RUNNING)
    run = current_run(session)
    if run is None:
        raise HTTPException(status_code=409, detail="Choose the driver to test first.")
    try:
        await _refuse_while_shared(session)
        await start_listen(session, run)
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


@router.post("/sessions/{session_id}/listen/extend")
async def keep_listening(session_id: str) -> dict[str, Any]:
    """Listen for another minute (five minutes at most in all)."""
    session = _session(session_id)
    run = _listening_run(session)
    try:
        run.listen.extend()
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


@router.post("/sessions/{session_id}/front-panel")
async def front_panel_check(session_id: str, body: AuditFrontPanelRequest) -> dict[str, Any]:
    """Record whether OpenAVC showed a change made on the device itself."""
    session = _session(session_id)
    run = _listening_run(session)
    run.listen.answer_front_panel(body.answer, body.note.strip())
    session.publish_state()
    return {"session": session.to_dict()}


def _audit_owner(session_id: str) -> str:
    """The staging owner of a Device Audit's uploads and returned files."""
    return f"audit:{session_id}"


@router.post("/sessions/{session_id}/command-files")
async def begin_upload(
    session_id: str, body: CommandFileBeginRequest, request: Request,
) -> dict[str, Any]:
    """Open an upload for one file param of the audited driver's command.
    The chunks go to ``PUT /api/command-files/{id}``, as on a device page."""
    from openavc.api.routes.command_files import file_param_def, staging_refusal, upload_answer
    from openavc.core.file_staging import StagingError

    session = _session(session_id)
    run = _listening_run(session)
    driver = run.listen.sandbox.driver
    commands = (getattr(driver, "DRIVER_INFO", {}) or {}).get("commands")
    pdef = file_param_def(commands, body.command, body.param)
    try:
        upload = _get_engine().file_staging.begin(
            owner=_audit_owner(session_id), command=body.command, param=body.param,
            pdef=pdef, name=body.name, size=body.size,
        )
    except StagingError as exc:
        raise staging_refusal(exc) from None
    return upload_answer(upload, request)


@router.post("/sessions/{session_id}/commands/{name}")
async def send_command(session_id: str, name: str, body: AuditCommandRequest) -> dict[str, Any]:
    """Send one of the driver's commands and watch what it does; progress
    arrives over ``audit.subscribe``."""
    session = _session(session_id)
    run = _listening_run(session)
    commands = commands_for(session, run)
    try:
        entry = commands.catalog_entry(name) or {}
        if body.again is not None:
            await commands.send_again(body.again, name)
        elif body.files or entry.get("takes_file") or entry.get("returns_file"):
            await _send_with_files(session_id, commands, name, body)
        else:
            await commands.send(name, dict(body.params))
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


async def _send_with_files(
    session_id: str, commands: Any, name: str, body: AuditCommandRequest,
) -> None:
    """A command that takes or hands back a file: the staged uploads go in
    as the files the driver reads and are deleted once its call returns; a
    file it hands back is kept for the wizard's download."""
    from openavc.api.routes.command_files import staging_refusal
    from openavc.core.file_staging import StagingError

    staging = _get_engine().file_staging
    owner = _audit_owner(session_id)
    taken: dict[str, Any] = {}
    try:
        for param, upload_id in body.files.items():
            taken[param] = staging.take(upload_id, owner=owner, command=name, param=param)
    except StagingError as exc:
        for param in taken:
            staging.untake(body.files[param])
        raise staging_refusal(exc) from None

    def keep(device_file: Any) -> dict[str, Any]:
        held = staging.hold(owner, device_file)
        return {"id": held.id, "name": held.name, "size": held.size}

    await commands.send(
        name, dict(body.params), files=taken,
        on_finished=lambda: staging.discard_all(body.files.values()),
        keep_file=keep,
    )


@router.get("/sessions/{session_id}/commands/{number}/file")
async def download_returned_file(session_id: str, number: int) -> StreamingResponse:
    """The file a command handed back during the audit. Streamed, then
    deleted once it has gone out in full; it is never in the report."""
    from openavc.api.routes.command_files import content_disposition, file_stream

    session = _session(session_id)
    staging = _get_engine().file_staging
    held = None
    # The newest run first: the wizard shows the current driver's commands,
    # and each run numbers its own from 1.
    for run in reversed(session.runs):
        trial = next(
            (t for t in (run.commands.trials if run.commands is not None else [])
             if t.number == number and t.returned_file),
            None,
        )
        if trial is not None:
            held = staging.held(trial.returned_file.get("id"))
            if held is not None and held.owner != _audit_owner(session_id):
                held = None
            break
    if held is None:
        raise HTTPException(
            status_code=404,
            detail="That file is no longer kept. Send the command again to get a new copy.",
        )

    async def done() -> None:
        staging.release_held(held.id)

    return StreamingResponse(
        file_stream(held.path, done),
        media_type=held.content_type or "application/octet-stream",
        headers={
            "Content-Disposition": content_disposition(held.name),
            "Cache-Control": "no-store",
        },
    )


@router.post("/sessions/{session_id}/watch/extend")
async def wait_longer(session_id: str) -> dict[str, Any]:
    """Keep watching the command just sent (up to two minutes)."""
    session = _session(session_id)
    run = _listening_run(session)
    try:
        commands_for(session, run).extend()
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


@router.post("/sessions/{session_id}/watch/stop")
async def stop_watching(session_id: str) -> dict[str, Any]:
    """Close the command's window now."""
    session = _session(session_id)
    run = _listening_run(session)
    try:
        commands_for(session, run).end_now()
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


@router.get("/sessions/{session_id}/children/{child_type}")
async def list_audit_children(session_id: str, child_type: str) -> dict[str, Any]:
    """The children the audited driver has registered, of one type, as a
    project device lists its own: what a command's child picker offers."""
    from openavc.api.routes.devices import build_child_entry

    session = _session(session_id)
    run = _listening_run(session)
    driver = run.listen.sandbox.driver if run.listen.sandbox.started else None
    if driver is None:
        raise HTTPException(status_code=409, detail=NOT_CONNECTED_YET)
    types = driver.get_child_entity_types()
    if child_type not in types:
        raise HTTPException(
            status_code=404,
            detail=f"{run.choice.identity.get('name') or run.choice.driver_id} has no "
                   f"'{child_type}' children.",
        )
    return {
        "child_type": child_type,
        "children": [
            build_child_entry(driver, None, child_type, local_id)
            for local_id in driver.list_children(child_type)
        ],
    }


@router.post("/sessions/{session_id}/settings/{key}")
async def write_setting(session_id: str, key: str, body: AuditSettingRequest) -> dict[str, Any]:
    """Write a device setting, read it back, put the old value back and read
    that back; progress arrives over ``audit.subscribe``."""
    session = _session(session_id)
    run = _listening_run(session)
    try:
        await settings_for(session, run).write(key, body.value)
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


@router.post("/sessions/{session_id}/settings/{key}/restore")
async def put_setting_back(session_id: str, key: str) -> dict[str, Any]:
    """Put back a setting whose original value did not read back."""
    session = _session(session_id)
    run = _listening_run(session)
    try:
        await settings_for(session, run).put_back(key)
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


async def _start_outage(session_id: str, kind: str) -> dict[str, Any]:
    session = _session(session_id)
    run = _listening_run(session)
    try:
        start_outage(session, run, kind)
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


@router.post("/sessions/{session_id}/power-cycle")
async def start_power_cycle(session_id: str) -> dict[str, Any]:
    """Start the power cycle test; progress arrives over ``audit.subscribe``."""
    return await _start_outage(session_id, POWER_CYCLE)


@router.post("/sessions/{session_id}/cable-pull")
async def start_cable_pull(session_id: str) -> dict[str, Any]:
    """Start the cable pull test; progress arrives over ``audit.subscribe``."""
    return await _start_outage(session_id, CABLE_PULL)


@router.post("/sessions/{session_id}/outage/mark")
async def mark_outage(session_id: str, body: AuditOutageMarkRequest) -> dict[str, Any]:
    """The person says the device is off, or back on."""
    session = _session(session_id)
    test = current_outage(_listening_run(session))
    if test is None:
        raise HTTPException(status_code=409, detail="No power or cable test is running.")
    try:
        test.mark(body.mark)
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


@router.post("/sessions/{session_id}/outage/stop")
async def stop_outage(session_id: str) -> dict[str, Any]:
    """End the running power or cable test; what it measured stays."""
    session = _session(session_id)
    test = current_outage(_listening_run(session))
    if test is None:
        raise HTTPException(status_code=409, detail="No power or cable test is running.")
    await test.stop()
    session.publish_state()
    return {"session": session.to_dict()}


@router.post("/sessions/{session_id}/answers")
async def answer_command(session_id: str, body: AuditAnswerRequest) -> dict[str, Any]:
    """Record what the person saw the device do for one command."""
    session = _session(session_id)
    run = current_run(session)
    if run is None or run.commands is None:
        raise HTTPException(status_code=409, detail="Send a command first.")
    try:
        run.commands.answer(body.trial, body.answer, body.note.strip())
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


async def _on_commands(session_id: str, act: Any) -> dict[str, Any]:
    """Run ``act`` on the connected driver's commands step; a refusal is a 409 in its own words."""
    session = _session(session_id)
    run = _listening_run(session)
    try:
        await act(commands_for(session, run))
    except AuditError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    session.publish_state()
    return {"session": session.to_dict()}


@router.post("/sessions/{session_id}/queries")
async def run_status_queries(session_id: str) -> dict[str, Any]:
    """Send every status query the driver declares, one after another."""
    return await _on_commands(session_id, lambda commands: commands.run_queries())


@router.post("/sessions/{session_id}/auto")
async def start_audit_pass(session_id: str) -> dict[str, Any]:
    """Start the automatic commands: each command that can be checked and put
    back is sent, one at a time, and put back."""
    return await _on_commands(session_id, lambda commands: commands.auto.start())


@router.post("/sessions/{session_id}/auto/stop")
async def stop_audit_pass(session_id: str) -> dict[str, Any]:
    """Stop the automatic commands; a command already sent and not put back
    goes back first."""
    return await _on_commands(session_id, lambda commands: commands.auto.stop())


@router.patch("/sessions/{session_id}/tester")
async def set_tester(session_id: str, body: AuditTesterRequest) -> dict[str, Any]:
    """Record who ran the audit, for the report. Every field is optional."""
    session = _session(session_id)
    session.tester = {
        key: value.strip() if isinstance(value, str) else value
        for key, value in body.model_dump().items()
        if value not in ("", None)
    }
    session.enter_step("report")
    session.publish_state()
    return {"session": session.to_dict()}


@router.get("/sessions/{session_id}/report", response_model=None)
async def session_report(
    session_id: str, format: Literal["zip", "json"] = "zip",
) -> Any:
    """The report as it stands: the zip (also kept), or the record as JSON."""
    session = _session(session_id)
    if session.check is None or session.check.status == "idle":
        raise HTTPException(status_code=409, detail="Run the network check first.")
    session.enter_step("report")
    if format == "json":
        return build_report(session)
    store = _report_store()
    name = await save_session_report(session, store)
    path = store.path(name) if name else None
    if path is None:
        raise HTTPException(status_code=409, detail="There is nothing to report yet.")
    return FileResponse(
        path, media_type="application/zip", filename=name,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/sessions/{session_id}/report/send")
async def send_session_report(session_id: str) -> dict[str, Any]:
    """Save the report as it stands and send that file to OpenAVC."""
    session = _session(session_id)
    if session.check is None or session.check.status == "idle":
        raise HTTPException(status_code=409, detail="Run the network check first.")
    store = _report_store()
    name = await save_session_report(session, store)
    if name is None:
        raise HTTPException(status_code=409, detail="There is nothing to report yet.")
    return await send_saved(store, name)


@router.post("/reports/{name}/send")
async def send_report(name: str) -> dict[str, Any]:
    """Send a saved report to OpenAVC (the ended notice's Send)."""
    return await send_saved(_report_store(), name)


@router.get("/reports")
async def list_reports() -> dict[str, Any]:
    """The recent reports kept on this server, newest first."""
    return {"reports": _report_store().list()}


@router.get("/reports/{name}", response_model=None)
async def get_report(name: str) -> FileResponse:
    path = _report_store().path(name)
    if path is None:
        raise HTTPException(status_code=404, detail="That report is not on this server.")
    return FileResponse(
        path, media_type="application/zip", filename=name,
        headers={"Cache-Control": "no-store"},
    )


@router.delete("/reports/{name}")
async def delete_report(name: str) -> dict[str, Any]:
    if not _report_store().delete(name):
        raise HTTPException(status_code=404, detail="That report is not on this server.")
    return {"deleted": name}
