"""
REST API + WebSocket for the simulator.

Endpoints:
  GET  /api/status              — overall status
  GET  /api/available           — discovered simulators
  POST /api/drivers/rescan      — read the driver folders again (a driver changed)
  GET  /api/devices             — running simulator instances
  GET  /api/devices/{id}        — single device state
  POST /api/devices/{id}/start  — start simulating a device
  POST /api/devices/{id}/stop   — stop simulating a device
  POST /api/devices/{id}/state  — change device state (from UI)
  POST /api/devices/{id}/errors/{mode}  — inject/clear error
  POST /api/devices/{id}/capacity       — switch the capacity model, set its numbers
  POST /api/devices/{id}/single-client  — what the device does with a second connection
  GET  /api/devices/{id}/log    — protocol log
  GET  /api/network             — get network conditions
  POST /api/network             — set network conditions
  POST /api/network/preset      — apply a named preset
  WS   /ws                      — real-time state/protocol stream
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, HTTPException
from pydantic import BaseModel

from openavc.simulator.engine import SimulatorManager, SimulatorRefusal
from openavc.simulator.network_conditions import NetworkConditions

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


# ── Request/Response Models ──

class StartRequest(BaseModel):
    driver_id: str
    port: int = 0
    config: dict[str, Any] | None = None
    device_name: str = ""
    real_host: str = ""
    real_port: int = 0
    child_entities: dict[str, Any] | None = None
    # What the server's driver declares: a hand-written simulator holds a
    # number to it.
    state_variables: dict[str, Any] | None = None
    child_entity_types: dict[str, Any] | None = None


class StateUpdate(BaseModel):
    key: str
    value: Any


class ErrorAction(BaseModel):
    active: bool = True


class CapacityUpdate(BaseModel):
    """A change to a device's capacity model; a field left out keeps its value."""
    enabled: bool | None = None
    rx_buffer: int | None = None
    process_ms: float | None = None
    on_overflow: str | None = None


class SingleClientUpdate(BaseModel):
    """newest, oldest or reject: the device serves one connection at a time;
    null: it answers every connection."""
    mode: str | None


# ── Dependency: manager is set by server.py at startup ──

_manager: SimulatorManager | None = None
_ws_clients: list[WebSocket] = []
_shutdown_task: asyncio.Task | None = None
_auto_shutdown: bool = True  # Set to False when launched as openavc subprocess


def set_manager(manager: SimulatorManager) -> None:
    global _manager
    _manager = manager
    manager.add_change_listener(_broadcast_change)


def set_auto_shutdown(enabled: bool) -> None:
    """Enable or disable auto-shutdown when the last UI WS client disconnects.

    Enabled by default for standalone CLI use (close the tab → simulator stops).
    Disabled when openavc launches the simulator as a subprocess, since drivers
    rely on the simulator staying up regardless of whether a browser is open.
    """
    global _auto_shutdown
    _auto_shutdown = enabled


def _get_manager() -> SimulatorManager:
    if not _manager:
        raise HTTPException(503, "Simulator engine not initialized")
    return _manager


# ── Endpoints ──

@router.get("/status")
async def get_status():
    mgr = _get_manager()
    instances = mgr.list_instances()
    return {
        "running": True,
        "version": "0.1.0",
        "device_count": len(instances),
        "available_count": len(mgr.list_available()),
        "devices": [inst.to_info_dict() for inst in instances],
    }


def _request_process_exit() -> None:
    """Ask the process to exit, gracefully and cross-platform.

    Prefer flipping uvicorn's ``should_exit`` on the running Server (set by
    ``__main__``), which unwinds the serve loop and runs the lifespan shutdown
    hooks on every OS. Only if that handle is missing (an unusual launch) fall
    back to a self-SIGTERM — graceful on POSIX, but a hard TerminateProcess on
    Windows that skips uvicorn's own hooks, which is exactly what we avoid when
    the handle is present.
    """
    from openavc.simulator import _runtime

    server = getattr(_runtime, "uvicorn_server", None)
    if server is not None:
        server.should_exit = True
    else:
        os.kill(os.getpid(), signal.SIGTERM)


@router.post("/shutdown")
async def shutdown():
    """Shut down the simulator process. Called from the simulator UI or OpenAVC."""
    mgr = _get_manager()
    await mgr.stop_all()
    # Schedule the exit just after this response is flushed.
    asyncio.get_event_loop().call_later(0.5, _request_process_exit)
    return {"status": "shutting_down"}


@router.get("/available")
async def get_available():
    mgr = _get_manager()
    available = mgr.list_available()
    return {
        "simulators": [
            {
                "driver_id": info.driver_id,
                "name": info.name,
                "category": info.category,
                "transport": info.transport,
                "default_port": info.default_port,
                "source": info.source,
            }
            for info in available.values()
        ]
    }


@router.post("/drivers/rescan")
async def rescan_drivers():
    """Read the driver folders again: OpenAVC asks after a driver changed, so
    the next start of a device builds it from the file there now."""
    return {"simulators": len(_get_manager().rescan())}


@router.get("/devices")
async def list_devices():
    """The running devices, and beside them each device the simulator was
    asked to run and could not, with why (``refused``)."""
    mgr = _get_manager()
    return {
        "devices": [inst.to_info_dict() for inst in mgr.list_instances()],
        "refused": [refusal.as_dict() for refusal in mgr.list_refusals()],
    }


@router.get("/devices/{device_id}")
async def get_device(device_id: str):
    mgr = _get_manager()
    inst = mgr.get_instance(device_id)
    if not inst:
        raise HTTPException(404, f"Device '{device_id}' not found")
    return inst.to_info_dict()


@router.post("/devices/{device_id}/start")
async def start_device(device_id: str, req: StartRequest):
    mgr = _get_manager()
    try:
        sim = await mgr.start_device(
            driver_id=req.driver_id,
            device_id=device_id,
            port=req.port,
            config=req.config,
            device_name=req.device_name,
            real_host=req.real_host,
            real_port=req.real_port,
            child_entities=req.child_entities,
            state_variables=req.state_variables,
            child_entity_types=req.child_entity_types,
        )
        return sim.to_info_dict()
    except SimulatorRefusal as refusal:
        # Not the request's fault: the device cannot be run, and why.
        raise HTTPException(422, refusal.as_dict())
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        # The traceback is already in the simulator log; the caller gets a
        # sentence rather than a fragment of it.
        logger.exception("Failed to start simulator for %s", device_id)
        raise HTTPException(500, f"Could not start the simulator for '{device_id}'.")


@router.post("/devices/{device_id}/stop")
async def stop_device(device_id: str):
    mgr = _get_manager()
    try:
        await mgr.stop_device(device_id)
        return {"status": "stopped", "device_id": device_id}
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.post("/devices/{device_id}/state")
async def update_state(device_id: str, req: StateUpdate):
    mgr = _get_manager()
    inst = mgr.get_instance(device_id)
    if not inst:
        raise HTTPException(404, f"Device '{device_id}' not found")
    inst.set_state(req.key, req.value)
    return {"status": "ok", "key": req.key, "value": req.value}


@router.post("/devices/{device_id}/errors/{mode}")
async def toggle_error(device_id: str, mode: str, req: ErrorAction):
    mgr = _get_manager()
    inst = mgr.get_instance(device_id)
    if not inst:
        raise HTTPException(404, f"Device '{device_id}' not found")
    if req.active:
        inst.inject_error(mode)
    else:
        inst.clear_error(mode)
    return {
        "status": "ok",
        "mode": mode,
        "active": mode in inst.active_errors,
    }


@router.post("/devices/{device_id}/capacity")
async def set_capacity(device_id: str, req: CapacityUpdate):
    mgr = _get_manager()
    inst = mgr.get_instance(device_id)
    if not inst:
        raise HTTPException(404, f"Device '{device_id}' not found")
    try:
        capacity = inst.set_capacity(**req.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"status": "ok", "capacity": capacity}


@router.post("/devices/{device_id}/single-client")
async def set_single_client(device_id: str, req: SingleClientUpdate):
    mgr = _get_manager()
    inst = mgr.get_instance(device_id)
    if not inst:
        raise HTTPException(404, f"Device '{device_id}' not found")
    try:
        single_client = inst.set_single_client(req.mode)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"status": "ok", "single_client": single_client}


@router.get("/devices/{device_id}/log")
async def get_log(device_id: str, limit: int = 100):
    mgr = _get_manager()
    inst = mgr.get_instance(device_id)
    if not inst:
        raise HTTPException(404, f"Device '{device_id}' not found")
    return {"log": inst.get_protocol_log(limit)}


# ── Network Conditions ──

class NetworkUpdate(BaseModel):
    latency_ms: float = 0.0
    jitter_pct: float = 0.0
    drop_rate_pct: float = 0.0
    instability: str = "off"


class PresetRequest(BaseModel):
    preset: str


@router.get("/network")
async def get_network():
    mgr = _get_manager()
    return mgr.network.to_dict()


@router.post("/network")
async def set_network(req: NetworkUpdate):
    mgr = _get_manager()
    conditions = NetworkConditions(
        latency_ms=req.latency_ms,
        jitter_pct=req.jitter_pct,
        drop_rate_pct=req.drop_rate_pct,
        instability=req.instability,
    )
    mgr.network.set_global(conditions)
    return mgr.network.to_dict()


@router.post("/network/preset")
async def set_network_preset(req: PresetRequest):
    mgr = _get_manager()
    try:
        mgr.network.set_global_preset(req.preset)
        return mgr.network.to_dict()
    except ValueError as e:
        raise HTTPException(400, str(e))


# ── WebSocket ──

async def ws_endpoint(websocket: WebSocket):
    """WebSocket for real-time state updates and protocol log streaming."""
    global _shutdown_task
    await websocket.accept()
    _ws_clients.append(websocket)
    if _shutdown_task is not None:
        _shutdown_task.cancel()
        _shutdown_task = None
        logger.info("Client reconnected, cancelled auto-shutdown")
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        _ws_clients.remove(websocket)
        if not _ws_clients and _auto_shutdown:
            logger.info("Last UI client disconnected, shutting down in 5s")
            _shutdown_task = asyncio.create_task(_delayed_shutdown())


async def _delayed_shutdown() -> None:
    """Wait a grace period, then shut down the simulator process."""
    try:
        await asyncio.sleep(5)
        logger.info("No clients reconnected, shutting down simulator")
        if _manager:
            await _manager.stop_all()
        await asyncio.sleep(0.5)
        _request_process_exit()
    except asyncio.CancelledError:
        pass


def _broadcast_change(change_type: str, data: dict) -> None:
    """Broadcast a change event to all WebSocket clients."""
    if not _ws_clients:
        return
    message = json.dumps({
        "type": change_type,
        "timestamp": time.time(),
        **data,
    })
    # Fire-and-forget broadcast
    for ws in list(_ws_clients):
        try:
            asyncio.ensure_future(ws.send_text(message))
        except Exception:
            pass
