"""Host network configuration REST endpoints.

Backed by ``openavc/system/network.py``. Every route 404s when no backend is
available (Windows, Docker, generic servers), which is also the signal the
UI surfaces use to hide themselves.

Auth is ``require_local_or_programmer_auth``: the device's own screen
(loopback — the /setup page or a kiosk maintenance view) may configure the
network without credentials so an appliance can be bootstrapped onto a
network it isn't on yet; remote callers need programmer credentials.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from openavc.api.auth import authenticate_local_or_programmer_request, require_local_or_programmer_auth
from openavc.api.host_policy import EndpointPolicy, policy_route
from openavc.core.host_policy import HostCategory
from openavc.api.errors import api_error, failed_write_answered
from openavc.api.models import (
    HostnameRequest,
    NetworkIPv4Request,
    WifiConnectRequest,
    WifiRadioRequest,
)
from openavc.system import address_safety_net
from openavc.system import network as host_network
from openavc.utils.request_origin import is_local_console_request

router = APIRouter(
    route_class=policy_route(EndpointPolicy(HostCategory.PROGRAMMER, authenticate_local_or_programmer_request)),
    prefix="/api/system/network",
    dependencies=[Depends(require_local_or_programmer_auth)],
)


async def _backend() -> host_network.NetworkBackend:
    backend = await asyncio.to_thread(host_network.get_backend)
    if backend is None:
        raise HTTPException(
            status_code=404,
            detail="Host network configuration is not available on this deployment.",
        )
    return backend


def _data_dir() -> Path:
    from openavc.system_config import get_system_config

    return get_system_config().data_dir


def _result(payload: dict[str, Any]) -> dict[str, Any]:
    """Translate a backend result to the API's command-result shape.

    ``openavc/system/network.py`` speaks ``ok`` internally (it mirrors the
    privileged helper's own protocol); the REST surface says ``success`` for
    calls that can fail without being an HTTP error. Everything else on the
    backend result rides along untouched (``error``, ``rolled_back``, ``reboot``).
    """
    out = dict(payload)
    if "ok" in out:
        out["success"] = bool(out.pop("ok"))
    return out


@router.get("")
async def network_status() -> dict[str, Any]:
    """Interfaces, active connections, addresses, hostname, capabilities."""
    backend = await _backend()
    try:
        return await backend.get_status()
    except RuntimeError as e:
        raise api_error(500, "Could not read the host network configuration.", e)


def _checked_ipv4(body: NetworkIPv4Request) -> tuple[dict[str, Any], list[str]]:
    """The settings asked for, as the backend takes them, and what to warn of.
    400 for settings no device could use."""
    if body.method not in ("auto", "manual"):
        raise HTTPException(status_code=400, detail="method must be 'auto' or 'manual'.")
    if body.method == "auto":
        return {"method": "auto", "address": None, "gateway": None, "dns": []}, []
    try:
        address, gateway, dns, warnings = host_network.validate_static_ipv4(
            body.address or "", body.gateway, body.dns
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"method": "manual", "address": address, "gateway": gateway, "dns": dns}, warnings


@router.post("/ipv4")
async def network_set_ipv4(body: NetworkIPv4Request, request: Request) -> dict[str, Any]:
    """Switch a connection between DHCP and static IPv4.

    ``confirmed: false`` validates only and returns warnings for the UI's
    confirmation step. ``confirmed: true`` applies, with automatic rollback
    if the connection fails to activate. ``goes_back_after_minutes`` is how
    long the Programmer then has to be opened for the change to stay when
    ``go_back_unless_opened`` is sent, or null when the change stays anyway.
    """
    backend = await _backend()
    settings, warnings = _checked_ipv4(body)
    minutes = address_safety_net.minutes_offered(
        backend, body.method, at_the_device=is_local_console_request(request)
    )
    if not body.confirmed:
        return {
            "success": True, "applied": False, "warnings": warnings,
            "goes_back_after_minutes": minutes,
        }

    # Whoever asks can reach this device, so an earlier change stays.
    address_safety_net.disarm(_data_dir())
    if minutes and body.go_back_unless_opened:
        with failed_write_answered("The network was not changed."):
            result = await address_safety_net.apply_watched(
                _data_dir(), backend, body.connection, settings
            )
    else:
        minutes = None
        result = await backend.set_ipv4(body.connection, **settings)
    result["warnings"] = warnings
    result["applied"] = True
    result["goes_back_after_minutes"] = minutes if result.get("ok") else None
    return _result(result)


@router.post("/wifi/scan")
async def network_wifi_scan() -> dict[str, Any]:
    backend = await _backend()
    try:
        return {"networks": await backend.wifi_scan()}
    except RuntimeError as e:
        raise api_error(500, "Could not scan for WiFi networks.", e)


@router.post("/wifi/connect")
async def network_wifi_connect(body: WifiConnectRequest) -> dict[str, Any]:
    backend = await _backend()
    ssid = body.ssid.strip()
    if not ssid:
        raise HTTPException(status_code=400, detail="ssid is required.")
    # Going back to an earlier change's settings would drop this network.
    address_safety_net.disarm(_data_dir())
    return _result(await backend.wifi_connect(ssid, body.psk or None))


@router.post("/wifi/radio")
async def network_wifi_set_radio(body: WifiRadioRequest) -> dict[str, Any]:
    """Turn the WiFi radio on or off."""
    backend = await _backend()
    return _result(await backend.wifi_set_enabled(body.enabled))


@router.post("/hostname")
async def network_set_hostname(body: HostnameRequest) -> dict[str, Any]:
    backend = await _backend()
    try:
        name = host_network.validate_hostname(body.hostname)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _result(await backend.set_hostname(name))
