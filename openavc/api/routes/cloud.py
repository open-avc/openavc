"""Cloud pairing and connection-status REST endpoints.

Pair this instance with the OpenAVC Cloud platform, unpair it, and report
what the agent is doing. The agent itself lives in ``openavc/cloud/``; these
routes own the pairing handshake and telling the cloud, and let a pairing go
only through the one unpair (``cloud/unpair.unpair``), each under
``pairing_lock()``.

``/api/cloud/status`` is open (the Programmer's connection badge polls it
before auth on a dev instance); pair and unpair are protected.
"""

from typing import Any

from openavc.api.host_policy import ProgrammerRoute, PublicProgrammerRoute
from fastapi import APIRouter, HTTPException

from openavc.api._engine import _get_engine
from openavc.api.errors import api_error as _api_error
from openavc.api.models import CloudPairRequest
from openavc.cloud.address import (
    DEFAULT_CLOUD_API_URL,
    endpoint_is_encrypted,
    pairing_refusal,
    repaired_endpoint,
)
from openavc.cloud.protocol import ROOM_NAME_MAX_CHARS
from openavc.utils.log_redaction import register_system_secrets
from openavc.utils.logger import get_logger
from openavc.utils.outbound import internet_client

router = APIRouter(route_class=ProgrammerRoute)
log = get_logger(__name__)
open_router = APIRouter(route_class=PublicProgrammerRoute)


@open_router.get("/cloud/status")
async def cloud_status() -> dict[str, Any]:
    """Get cloud connection status: cloud/config's pairing state, with the
    label and sentence the Cloud Connection page and the Dashboard show."""
    engine = _get_engine()
    from openavc.cloud.config import CONNECTED, NOT_PAIRED, STOPPED, pairing_state

    agent = engine.cloud_agent
    pairing = pairing_state(agent)
    stopped = pairing.state == STOPPED
    answer: dict[str, Any] = {
        "enabled": pairing.paired,
        "connected": pairing.state == CONNECTED,
        "state": pairing.state,
        "state_label": pairing.label,
        "state_sentence": pairing.sentence,
        "system_id": pairing.system_id,
        "endpoint": pairing.endpoint,
        # Set only when nothing is trying to connect: the agent gave up on
        # something retrying can't fix, or never started.
        "stop_reason": pairing.reason if stopped else "",
        "stop_detail": pairing.sentence if stopped else "",
        # Why the last pairing was let go, while not paired (cloud/config's
        # UNPAIR_REASONS), "" before any.
        "unpaired_reason": pairing.reason if pairing.state == NOT_PAIRED else "",
        # What the pair form's cloud address starts as.
        "default_cloud_api_url": DEFAULT_CLOUD_API_URL,
    }
    if agent is not None:
        status = agent.get_status()
        answer.update(
            session_id=status.get("session_id", ""),
            last_heartbeat=status.get("last_heartbeat", ""),
            uptime=status.get("uptime", 0),
        )
    return answer


def _address_refusal(ip: Any, allow_loopback: bool) -> str:
    """Why the pair route will not contact this resolved address, or "".

    Loopback is decided on its own, first. `::1` is loopback AND reserved (it
    sits inside ::/8), so folding it into the test below refused `localhost`
    even on a dev checkout where loopback is meant to be allowed -- and a
    dual-stack machine resolves `localhost` to ::1 before 127.0.0.1, so
    pairing a local instance to a local cloud never worked.
    """
    if ip.is_loopback:
        if allow_loopback:
            return ""
        return (
            f"Cloud API URL points back at this machine ({ip}). "
            "Use the address other machines reach the cloud on."
        )
    if any((ip.is_link_local, ip.is_multicast, ip.is_reserved, ip.is_unspecified)):
        return f"Cloud API URL resolves to a disallowed address ({ip})."
    return ""


async def _resolved_addresses(host: str, port: int) -> list[Any]:
    """Every IP address a host name resolves to; a name that does not resolve
    is a 400 naming it."""
    import asyncio
    import ipaddress
    import socket

    try:
        infos = await asyncio.get_event_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )
    except (OSError, socket.gaierror) as e:
        raise _api_error(
            400,
            f"Could not resolve cloud API host '{host}'. Check the Cloud API URL, and the "
            "DNS settings on this system's network.",
            e,
        )
    addresses = []
    for info in infos:
        try:
            addresses.append(ipaddress.ip_address(info[4][0]))
        except ValueError:
            continue
    return addresses


async def _validate_cloud_api_url(url: str) -> str:
    """Validate a caller-supplied cloud API base URL before the server makes an
    outbound request to it, closing the SSRF vector on an open instance.

    Rejects non-http(s) schemes and hosts that resolve into cloud-metadata
    (link-local), multicast, reserved, unspecified, or — outside a dev
    checkout — loopback address space. Private LAN ranges stay allowed so a
    self-hosted cloud on the local network can still be paired. Returns the
    URL with any trailing slash stripped.
    """
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(
            status_code=400, detail="Cloud API URL must start with http:// or https://."
        )
    host = parsed.hostname
    if not host:
        raise HTTPException(status_code=400, detail="Cloud API URL is missing a host.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    from openavc.api.auth import _deployment_is_dev
    allow_loopback = _deployment_is_dev()
    for ip in await _resolved_addresses(host, port):
        refusal = _address_refusal(ip, allow_loopback)
        if refusal:
            raise HTTPException(status_code=400, detail=refusal)
    return url.rstrip("/")


def _pair_body(engine: Any, token: str) -> dict[str, Any]:
    """What the pairing posts to the cloud: the token, and what this room is
    called, so it arrives in the portal named rather than as one more
    "Unnamed System" in a list of them. The project name is the only name
    this instance has, and it is the one the person pairing has just been
    looking at. It seeds the cloud's name and nothing more: renaming the
    project later does not reach back, because the cloud name is the
    customer's word for the room and may not be ours."""
    room = str(engine.project.project.name or "").strip() if engine.project else ""
    body: dict[str, Any] = {"token": token}
    if room:
        # Capped to what the cloud's own rename field accepts, so a long
        # project name seeds a shorter name instead of failing the pairing.
        body["name"] = room[:ROOM_NAME_MAX_CHARS]
    return body


def _refusal_detail(resp: Any) -> str:
    """The cloud's own words for a refused pairing, else its body's text."""
    try:
        return resp.json().get("detail", "Pairing failed")
    except Exception:
        return resp.text or "Pairing failed"


async def _post_token(cloud_api_url: str, cloud_name: str, body: dict[str, Any]) -> Any:
    """Post the pairing token to the cloud and return its JSON answer. A
    cloud that cannot be reached, refuses, or answers something other than
    JSON is an HTTPException naming the cloud."""
    import httpx
    try:
        async with internet_client(timeout=30.0) as client:
            resp = await client.post(f"{cloud_api_url}/api/v1/systems/pair", json=body)
    except httpx.HTTPError as e:
        raise _api_error(
            502,
            f"Could not reach {cloud_name} to pair with it. Check this system's internet "
            f"connection, and that the network's firewall or proxy allows connections to {cloud_name}.",
            e,
        )
    if resp.status_code != 200:
        raise HTTPException(
            status_code=resp.status_code,
            detail=f"{cloud_name} refused the pairing: {_refusal_detail(resp)}",
        )
    try:
        return resp.json()
    except ValueError as e:
        raise _api_error(502, "Cloud returned a non-JSON pairing response.", e)


def _checked_answer(pair_data: Any) -> dict[str, Any]:
    """The cloud's pairing answer, holding the endpoint, the system key and
    the system id. Guards the cross-service contract: a 200 with a partial or
    renamed body surfaces as a clean 502, not an opaque KeyError 500."""
    if not isinstance(pair_data, dict):
        raise _api_error(502, "Cloud returned an unexpected pairing response.")
    missing = [k for k in ("endpoint", "system_key", "system_id") if not pair_data.get(k)]
    if missing:
        raise _api_error(
            502, "Cloud pairing response is missing required field(s): " + ", ".join(missing)
        )
    return pair_data


async def _endpoint_to_store(cloud_api_url: str, cloud_name: str, pair_data: dict[str, Any]) -> str:
    """The endpoint this pairing saves: the cloud's answer after the one
    repair (an https address answered with ws:// on the same host), judged by
    the agent's rule. One that still fails is handed back, so the portal is
    not left a system that never connects."""
    endpoint = repaired_endpoint(cloud_api_url, pair_data["endpoint"])
    if not endpoint_is_encrypted(endpoint):
        await _refuse_unencrypted_answer(cloud_api_url, cloud_name, endpoint, pair_data)
    return endpoint


def _held_pairing(engine: Any) -> tuple[str, str, bytes]:
    """The pairing this system holds, as (cloud API address, system id, key
    bytes): the running agent's own, else cloud/config's ``held_pairing``
    (empty when it holds none)."""
    from openavc.cloud.address import api_url
    from openavc.cloud.config import held_pairing

    agent = engine.cloud_agent
    if agent is not None:
        status = agent.get_status()
        return api_url(status.get("endpoint") or ""), status.get("system_id") or "", agent._system_key
    held = held_pairing()
    if held is None:
        return "", "", b""
    return api_url(held.endpoint), held.system_id, held.key_bytes


async def _let_go_of_the_held_pairing(engine: Any, new_system_id: str) -> None:
    """A pairing made over one this system holds: hand the old one back to
    its cloud, then let it go through the agent's unpair. A reconnect token
    pairs the same system again with a new key, so its cloud is not told:
    an unpair of that id would hand back the system just paired."""
    from openavc.cloud.unpair import unpair
    from openavc.cloud.config import REPAIRED, pairing_state

    if not pairing_state(engine.cloud_agent).paired:
        return
    old_api, old_id, old_key = _held_pairing(engine)
    if old_id and old_id != new_system_id:
        await _remove_from_the_portal(old_api, old_id, old_key)
    await unpair(REPAIRED, engine.cloud_agent)
    engine.cloud_agent = None


@router.post("/cloud/pair")
async def cloud_pair(data: CloudPairRequest) -> dict[str, Any]:
    """Pair this instance with the OpenAVC Cloud platform, in place of any
    pairing it holds (handed back to its cloud once the new one is made)."""
    from openavc.cloud.config import pairing_lock

    engine = _get_engine()

    cloud_api_url = await _validate_cloud_api_url(data.cloud_api_url)
    # An address this system would never connect to is refused here, before
    # the token is sent: once the cloud has it, the token is spent and a
    # system exists in the portal.
    refusal = pairing_refusal(cloud_api_url)
    if refusal:
        raise HTTPException(status_code=400, detail=refusal)
    # Which cloud this went to, in every sentence that comes back. The URL
    # defaults to the vendor's SaaS, so a person pairing to their own cloud can
    # be refused by somebody else's and have no way to tell from the refusal --
    # "Invalid or already used pairing token" reads as a bad token whoever said
    # it. The scheme is dropped: the host (and port, when there is one) is the
    # part that identifies the cloud.
    from urllib.parse import urlparse
    cloud_name = urlparse(cloud_api_url).netloc or cloud_api_url

    async with pairing_lock():
        return await _pair_with(engine, data.token, cloud_api_url, cloud_name)


async def _pair_with(engine: Any, token: str, cloud_api_url: str, cloud_name: str) -> dict[str, Any]:
    """The pairing itself, under ``pairing_lock()``: the token exchanged, the
    answer judged, any pairing held let go, the new one saved and started.
    A refused token or answer leaves the pairing held as it was."""
    pair_data = _checked_answer(
        await _post_token(cloud_api_url, cloud_name, _pair_body(engine, token))
    )
    endpoint = await _endpoint_to_store(cloud_api_url, cloud_name, pair_data)
    try:
        await _let_go_of_the_held_pairing(engine, pair_data["system_id"])
    except OSError as e:
        raise _api_error(500, _NOT_SAVED_AFTER_PAIRING, e)

    # Save cloud config locally. The cloud has already registered this system,
    # so if persistence fails we must not claim success — surface the split
    # brain clearly and leave the runtime/agent untouched instead of a generic
    # 500 over a half-paired state.
    from openavc.cloud.config import save_cloud_config
    cloud_cfg = {
        "enabled": True,
        "endpoint": endpoint,
        "system_key": pair_data["system_key"],
        "system_id": pair_data["system_id"],
    }
    try:
        save_cloud_config(cloud_cfg)
    except OSError as e:
        raise _api_error(500, _NOT_SAVED_AFTER_PAIRING, e)

    # Saved is held: the agent, the masking and every other reader take the
    # pairing from cloud.json (cloud/config.held_pairing).
    register_system_secrets()

    await engine._start_cloud_agent()

    # _start_cloud_agent isolates its own failures and leaves cloud_agent None;
    # reflect that so the UI doesn't report "enabled" over an agent that never
    # started.
    agent_started = engine.cloud_agent is not None

    result: dict[str, Any] = {
        "status": "paired",
        "system_id": pair_data["system_id"],
        "endpoint": endpoint,
        "cloud": cloud_name,
        "agent_started": agent_started,
        "next_step": _next_step() if agent_started else None,
    }
    if not agent_started:
        result["warning"] = (
            "Pairing saved, but the cloud connection did not start. "
            "Check the server logs and reconnect."
        )
    return result


def _next_step() -> str | None:
    """What the Cloud Connection page points at once a pairing has started:
    the trusted certificate, unless its setting is already on, in which case
    the new pairing asks the cloud for one without anyone asking (an unpair
    leaves the setting as it was)."""
    from openavc.system_config import get_system_config

    if get_system_config().get("tls", "cloud_cert", False):
        return None
    return "trusted_certificate"


async def _refuse_unencrypted_answer(
    cloud_api_url: str, cloud_name: str, endpoint: str, pair_data: dict[str, Any],
) -> None:
    """Refuse a pairing whose cloud answered an endpoint this system would not
    connect to. Nothing is saved; the new system is handed back to the cloud
    with the key it was just issued."""
    from openavc.cloud.config import system_key_bytes

    handed_back = await _remove_from_the_portal(
        cloud_api_url, pair_data["system_id"], system_key_bytes(pair_data["system_key"]),
    )
    detail = (
        f"{cloud_name} answered with a connection address that is not encrypted "
        f"({endpoint}), so this system was not paired. Ask the cloud's operator "
        "to serve it over https, then pair again with a new token."
    )
    if not handed_back:
        detail += " The cloud portal may list this system as offline until it is removed there."
    raise HTTPException(status_code=502, detail=detail)


_NOT_SAVED_AFTER_PAIRING = (
    "Paired with the cloud but could not save credentials locally; "
    "resolve the disk/permission issue and pair again."
)
_NOT_SAVED_AFTER_UNPAIR = (
    "The cloud connection is stopped, but this system could not save the "
    "unpair. Resolve the disk or permission problem, then unpair again."
)

# How long Unpair waits for the cloud to confirm before unpairing locally anyway.
UNPAIR_CLOUD_TIMEOUT_SEC = 10.0


async def _remove_from_the_portal(api_url: str, system_id: str, key: bytes) -> bool:
    """Tell the cloud at ``api_url`` this system is handing itself back,
    signed with its key while it still has one. True when the cloud confirmed
    the unpair.

    Without this the system cleared its keys and stopped its agent while the
    portal kept it paired: listed as offline, raising its offline alerts and
    counting on the bill. Sent while the agent is still connected, so the cloud
    records the unpair before it closes the socket and writes no outage for a
    system somebody removed. Any answer but 204 (a cloud from before this
    door, a refused signature, no connection) is False, and the local unpair
    goes ahead all the same.
    """
    import httpx

    from openavc.api.ai_proxy import SystemSignature

    if not all((system_id, key, api_url)):
        return False
    try:
        async with internet_client(timeout=UNPAIR_CLOUD_TIMEOUT_SEC) as client:
            resp = await client.post(
                f"{api_url}/api/v1/systems/unpair",
                content=b"",
                auth=SystemSignature(system_id, key),
            )
    except httpx.HTTPError as e:
        log.warning(f"Unpair: {api_url} could not be reached ({e!r}), so it was not told")
        return False
    if resp.status_code != 204:
        log.warning(f"Unpair: {api_url} answered HTTP {resp.status_code}, not the unpair")
        return False
    return True


@router.post("/cloud/unpair")
async def cloud_unpair() -> dict[str, Any]:
    """Unpair this instance from the cloud platform.

    The cloud is told first (``_remove_from_the_portal``); ``portal_removed``
    says whether it confirmed. The local unpair (``cloud/unpair.unpair``)
    happens either way, with or without an agent running.
    """
    from openavc.cloud.unpair import unpair
    from openavc.cloud.config import UNPAIRED_HERE, pairing_lock

    engine = _get_engine()
    async with pairing_lock():
        portal_removed = await _remove_from_the_portal(*_held_pairing(engine))
        try:
            await unpair(UNPAIRED_HERE, engine.cloud_agent)
        except OSError as e:
            raise _api_error(500, _NOT_SAVED_AFTER_UNPAIR, e)
        finally:
            engine.cloud_agent = None
    return {"status": "unpaired", "portal_removed": portal_removed}
