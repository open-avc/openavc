"""Panel access: who may open this system's panel, decided in one place.

The panel page and its WebSocket used to be open to anything that could reach
the port. This module is the gate. A panel-type connection is admitted when
any of these holds:

1. **Panel access is ``open``** (``panels.access`` in ``system.json``), for a
   panel opened at one of this system's own names (``open_to``).
2. **A credential was presented and accepted**, or the instance allows
   anonymous access (a dev checkout, or an explicit ``allow_anonymous``). This
   covers the Programmer's own preview of a page, an integration with an API
   key, and every test that runs anonymous.
3. **The device's own screen**: loopback peer, not tunnelled, not forwarded
   when a proxy is trusted. Exactly ``is_local_console_request``.
4. **A cloud tunnel**: ``is_tunneled_request``. The cloud decided who may open
   it.
5. **An approved panel cookie**: ``openavc_panel_<instance id>`` holding
   ``<device id>.<secret>``, checked against ``core/panel_devices.py``.

The reason recorded on the socket is the most specific one (``admit`` says
why), so a later switch to approved-only closes exactly the sockets that were
in because the mode was open.

**A name this system does not answer to.** A site can make its own name
resolve to this system's address, and its page then matches the address it
opened, so the open mode admits a panel only at a name the system answers to
(``utils/system_names.py``: an address, its computer name, a certificate's, or
one added in Settings). At any other name the panel is approved as it would be
with Approved panels only: the check-in gives it a code, the claim route takes
the admin password, and an approved cookie lets it in, so a tablet the
integrator opened at their own DNS name keeps working once approved. In
either mode the check-in notes such a name on the pending record
(``system_names.first_name_not_its_own``), and the Programmer shows it beside
the code: which name to add, or a request that stands out at approval.

**A page at another address** (``request_origin.made_by_another_page``) is
asked first. A browser carries the console's loopback address, an approved
panel's cookie, the open mode and a sign-in it remembers for every page it
runs, so a page that is not this system's own gets in only with a credential
it put in its socket's ``auth.`` subprotocol itself, on an instance that has
one, or through a cloud tunnel; anything else is closed with 4015
(``another_page_refused``).

Otherwise the connection is refused: the socket is accepted and then closed
with 4010, and the page shows the waiting screen. The check-in route
(``GET /api/panel/access``) is what a panel page calls first; it answers with
the mode, the device's status and, for a new device, the code the Programmer
will show. It is a GET because a panel-scoped cloud tunnel refuses every other
method, and through a tunnel the answer is always approved and nothing is
created. Cookies are set only here, on the claim route and on the transfer
route, and never for a tunnelled request, so nothing is ever set on the
cloud's origin.

**Transfer.** With HTTPS on and a cloud certificate active, the plain HTTP
port sends a browser to the certificate's name (``openavc/redirects.py``),
another site to the browser, so a tablet approved on the plain address would
arrive there without its cookie and wait to be approved again. The redirect
page asks ``transfer_url`` for a one-time code minted from the approved cookie
its request carried (``core/panel_transfer.py``) and sends the tablet to
``GET /api/panel/access/transfer`` at the certified name, which sets the same
cookie there and moves on to the page the tablet asked for.

The Programmer's side is the protected ``/api/panel/devices`` family (list,
approve, deny, revoke, rename) and one push, ``panel.devices.changed``, which
reaches programmer clients only (its row in ``core.ws_hub.MESSAGE_AUDIENCE``):
a pending request's details are not a panel's to see.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from openavc.api.host_policy import PanelRoute, ProgrammerRoute, require_current_request
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPBasicCredentials
from starlette.requests import HTTPConnection

from openavc.api._engine import _get_engine, get_engine_optional
from openavc.api.auth import (
    _basic,
    _get_username,
    anonymous_access_allowed,
    get_ws_auth_subprotocol,
    is_claimed,
    programmer_auth_satisfied,
)
from openavc.api.models import (
    PanelClaimRequest,
    PanelDeviceApproveRequest,
    PanelDeviceRenameRequest,
)
from openavc.core.panel_devices import (
    ACCESS_OPEN,
    COOKIE_MAX_AGE_SECONDS,
    STATUS_APPROVED,
    STATUS_PENDING,
    CheckIn,
    PanelDevice,
    PanelDeviceStore,
    access_mode,
    cookie_value,
)
from openavc.core.panel_transfer import TRANSFER_QUERY, Transfer
from openavc.utils.logger import get_logger
from openavc.utils.request_origin import (
    client_used_https,
    is_local_console_request,
    is_tunneled_request,
    made_by_another_page,
    peer_address,
)
from openavc.utils.system_names import addressed_by_own_name, first_name_not_its_own

log = get_logger(__name__)

router = APIRouter(route_class=ProgrammerRoute)
open_router = APIRouter(route_class=PanelRoute)

COOKIE_PREFIX = "openavc_panel_"

PUSH_TYPE = "panel.devices.changed"

CLAIM_UNCLAIMED = (
    "This system has not been set up yet. Open the Programmer and create the "
    "admin password first."
)
CLAIM_WRONG_PASSWORD = "That password is not correct."
NO_SUCH_PANEL = "No panel with that id."

TRANSFER_PATH = "/api/panel/access/transfer"
# Where a transfer that carries nothing sends the tablet: the panel, which
# checks in the usual way.
PANEL_PAGE = "/panel/"


@dataclass(frozen=True)
class Admission:
    """How a panel connection got in, or that it did not."""

    admitted: bool
    # Admitted: open | credential | console | tunnel | device.
    # Refused: "" (not approved) | another_page.
    kind: str = ""
    device_id: str | None = None


REFUSED = Admission(False)
ANOTHER_PAGE = Admission(False, "another_page")


def another_page_refused(conn: HTTPConnection, *, authenticated: bool) -> bool:
    """Whether ``conn`` is a page at another address with nothing of its own
    to show: not a cloud tunnel, and not a credential the page presented
    itself (``_presented_by_the_page``). Asked of every panel connection by
    ``admit``, and of every Programmer socket by the socket endpoint."""
    if not made_by_another_page(conn) or is_tunneled_request(conn):
        return False
    return not _presented_by_the_page(conn, authenticated)


def _presented_by_the_page(conn: HTTPConnection, authenticated: bool) -> bool:
    """Whether the credential that signed ``conn`` in is one a page had to
    know: an ``auth.`` subprotocol on its socket, on an instance that has a
    credential. The browser adds what it carries for this system to any
    page's handshake: a sign-in it remembers (``Authorization``, which a page
    cannot set on a socket) and, on an open instance, the sign-in every
    connection gets, so neither counts."""
    if not (authenticated and is_claimed()):
        return False
    if "authorization" in conn.headers:
        return False
    return get_ws_auth_subprotocol(dict(conn.headers)) is not None


def open_to(conn: HTTPConnection) -> bool:
    """Whether the open mode admits ``conn``: Panel access is Anyone on the
    network, and the browser opened the panel at a name this system answers
    to (``system_names.addressed_by_own_name``), or ``conn`` is a socket no
    browser opened (``_opened_by_a_program``). Asked by every door that reads
    the open mode, so the check-in, the claim route and the socket give one
    answer."""
    if access_mode() != ACCESS_OPEN:
        return False
    return _opened_by_a_program(conn) or addressed_by_own_name(conn)


def _opened_by_a_program(conn: HTTPConnection) -> bool:
    """A socket whose handshake carries no ``Origin``. Every browser sends
    one on a socket, so this is a program (Node-RED, a script) connecting at
    whatever name it was given, which no site can make a browser open. A
    request is not judged this way: a browser leaves ``Origin`` off a page's
    own GET."""
    return conn.scope.get("type") == "websocket" and "origin" not in conn.headers


def cookie_name(instance_id: str) -> str:
    """One cookie per instance, because several instances can share a host on
    different ports and browsers scope cookies by host, not port."""
    return COOKIE_PREFIX + "".join(ch for ch in instance_id if ch.isalnum())


def _store(engine: Any) -> PanelDeviceStore | None:
    store = getattr(engine, "panel_devices", None)
    return store if isinstance(store, PanelDeviceStore) else None


def _admitted_without_a_record(conn: HTTPConnection, authenticated: bool) -> Admission | None:
    """Rules 2 to 4: the ways in that need neither the mode nor a record."""
    if authenticated:
        return Admission(True, "credential")
    if is_local_console_request(conn):
        return Admission(True, "console")
    if is_tunneled_request(conn):
        return Admission(True, "tunnel")
    return None


def _approved_device(conn: HTTPConnection, engine: Any) -> PanelDevice | None:
    """Rule 5: the approved device this connection's cookie names, if any."""
    engine = engine if engine is not None else get_engine_optional()
    if engine is None:
        return None
    store = _store(engine)
    if store is None:
        return None
    return store.verify(conn.cookies.get(cookie_name(engine.instance_id)))


def still_admits(conn: HTTPConnection, admission: Admission, *, engine: Any = None) -> bool:
    """Whether the way a panel got in still holds, for ``conn``: what a
    credential minted on an admission (a plugin's panel token) asks again on
    every use, so revoking the device, or switching Panel access to approved
    panels only, ends it at once rather than when it expires.

    A device admission holds while that device is still approved; an open one
    while the mode is still open and ``conn`` came at one of the system's own
    names (``open_to``); the console and a cloud tunnel while
    ``conn`` still comes that way. A credential admission is never minted on
    (a signed-in Programmer gets a full plugin token instead), so it holds for
    nothing here.
    """
    if not admission.admitted:
        return False
    if admission.kind == "device":
        engine = engine if engine is not None else get_engine_optional()
        store = _store(engine) if engine is not None else None
        device = store.get(admission.device_id) if store and admission.device_id else None
        return device is not None and device.status == STATUS_APPROVED
    if admission.kind == "open":
        return open_to(conn)
    if admission.kind == "console":
        return is_local_console_request(conn)
    if admission.kind == "tunnel":
        return is_tunneled_request(conn)
    return False


def admit(conn: HTTPConnection, *, authenticated: bool, engine: Any = None) -> Admission:
    """The whole rule, for a ``Request`` or a ``WebSocket``.

    The verdict is "any rule holds". The *kind* recorded is the most specific
    reason, with the open mode last: a socket that a credential, the console,
    a tunnel or an approved cookie would admit anyway is remembered by that
    reason, so switching the mode to approved closes only the sockets that
    were in because the mode was open. The cost of asking the cookie first in
    open mode is one dictionary lookup and one salted SHA-256.

    ``authenticated`` is the caller's own credential check (``check_ws_auth``
    for a socket, ``programmer_auth_satisfied`` for a request), because the
    two doors read a credential differently and this module does not repeat
    either.
    """
    if another_page_refused(conn, authenticated=authenticated):
        return ANOTHER_PAGE
    early = _admitted_without_a_record(conn, authenticated)
    if early is not None:
        return early
    device = _approved_device(conn, engine)
    if device is not None:
        return Admission(True, "device", device.id)
    if open_to(conn):
        return Admission(True, "open")
    return REFUSED


def _opened_at_another_name(opened_at: str) -> str:
    """What the waiting-panel log line adds when Panel access is Anyone on
    the network: the panel waits only because of the name it was opened at
    (``opened_at``, from ``system_names.first_name_not_its_own``), which the
    integrator can add in Settings. Only a name is written; a Host that is
    not one is left out of the log."""
    if access_mode() != ACCESS_OPEN:
        return ""
    shown = f" {opened_at}" if opened_at else " a name"
    return (
        f", opened at{shown}, which is not one of this system's names "
        "(add it under Settings, Panel access, Names for this system)"
    )


def _set_cookie(
    response: Response, engine: Any, value: str, max_age: int, *, secure: bool
) -> None:
    response.set_cookie(
        cookie_name(engine.instance_id),
        value,
        max_age=max_age,
        path="/",
        httponly=True,
        samesite="lax",
        secure=secure,
    )


async def push_change(engine: Any, reason: str, device: PanelDevice | None = None) -> None:
    """Tell every Programmer client, and no panel, that the list changed."""
    message: dict[str, Any] = {"type": PUSH_TYPE, "reason": reason}
    if device is not None:
        message["device"] = device.public()
    await engine.ws.broadcast(message)


async def _sweep(engine: Any, store: PanelDeviceStore) -> None:
    for device in store.expire():
        await push_change(engine, "expired", device)


def _space_name(engine: Any) -> str:
    project = getattr(engine, "project", None)
    try:
        return str(project.project.name) if project is not None else ""
    except AttributeError:
        return ""


def _approver(request: Request, credentials: HTTPBasicCredentials | None) -> str:
    if is_tunneled_request(request):
        return "cloud"
    if credentials is not None and credentials.username.strip():
        return credentials.username.strip()
    return _get_username() or "admin"


def _require_store(engine: Any) -> PanelDeviceStore:
    store = _store(engine)
    if store is None:
        raise HTTPException(status_code=503, detail="Panel devices are not available yet")
    return store


def _take_screen_time_zone(engine: Any, name: str) -> None:
    from openavc.core import time_zone as site_time_zone

    try:
        if site_time_zone.adopt_from_local_screen(name) and engine is not None:
            engine.state.set("system.time_zone", site_time_zone.current_name(), source="system")
    except Exception:  # Catch-all: a clock problem never refuses a panel
        log.exception("Could not take the time zone %r from this computer's screen", name)


# --- The panel's own doors (open router) ---


@open_router.get("/panel/access")
async def panel_access_check_in(
    request: Request,
    response: Response,
    credentials: HTTPBasicCredentials | None = Depends(_basic),
    time_zone: str | None = None,
) -> dict[str, Any]:
    """A panel page's first request: may this device connect, and if not, why.

    Answers ``{"access": "open"}`` when anyone may connect at the name the
    panel was opened at (``open_to``); otherwise the device's status. A
    device seen for the first time gets a pending record, a code and a
    pending cookie; an approved device gets its cookie re-issued
    when it is a day old; a device the programmer just approved collects its
    real cookie here. Open tier: a waiting panel polls this every 3 seconds.

    ``time_zone`` is the zone the panel's browser runs in. From this
    computer's own screen it sets this server's clock when the two disagree
    (core/time_zone.py); from anywhere else it is ignored.
    """
    engine = _get_engine()
    if time_zone and is_local_console_request(request):
        _take_screen_time_zone(engine, time_zone)
    if open_to(request):
        return {"access": "open"}
    authenticated = programmer_auth_satisfied(request, credentials)
    if _admitted_without_a_record(request, authenticated) is not None:
        return {"access": "approved", "status": STATUS_APPROVED, "name": ""}

    store = _require_store(engine)
    await _sweep(engine, store)
    opened_at = first_name_not_its_own(request)
    result: CheckIn = store.check_in(
        request.cookies.get(cookie_name(engine.instance_id)),
        address=peer_address(request),
        user_agent=request.headers.get("user-agent", ""),
        opened_at=opened_at,
    )
    if result.set_cookie and result.device is not None:
        _set_cookie(
            response, engine, result.set_cookie, result.cookie_max_age,
            secure=client_used_https(request),
        )
    if result.created and result.device is not None:
        log.info(
            "Panel waiting for approval: code %s, %s at %s%s",
            result.device.code, result.device.platform, result.device.address,
            _opened_at_another_name(opened_at),
        )
        await push_change(engine, "pending", result.device)

    body: dict[str, Any] = {"access": "approved", "status": result.status}
    if result.status == STATUS_APPROVED and result.device is not None:
        body["name"] = result.device.name
    elif result.status == STATUS_PENDING and result.device is not None:
        body["code"] = result.device.code
        body["space"] = _space_name(engine)
    return body


@open_router.post("/panel/access/claim")
async def panel_access_claim(
    request: Request,
    response: Response,
    body: PanelClaimRequest | None = None,
    credentials: HTTPBasicCredentials | None = Depends(_basic),
) -> dict[str, Any]:
    """Approve this device from the panel itself, with the admin password.

    The password travels once, as HTTP Basic. A wrong one is a 401 with no
    ``WWW-Authenticate`` header, so a browser shows the page's own message and
    never its sign-in dialog; the 401 feeds the brute-force counter and the
    route sits on the strict rate tier. The approved cookie is set on this
    very response, so the page connects at once.
    """
    engine = _get_engine()
    if not programmer_auth_satisfied(request, credentials):
        if not is_claimed() and not anonymous_access_allowed():
            raise HTTPException(status_code=409, detail=CLAIM_UNCLAIMED)
        raise HTTPException(status_code=401, detail=CLAIM_WRONG_PASSWORD)
    if open_to(request):
        return {"access": "open"}

    store = _require_store(engine)
    await _sweep(engine, store)
    require_current_request(request)
    name = body.name if body is not None else None
    presented = request.cookies.get(cookie_name(engine.instance_id))
    result = store.check_in(
        presented,
        address=peer_address(request),
        user_agent=request.headers.get("user-agent", ""),
    )
    if result.status == "unavailable":
        return {"access": "approved", "status": "unavailable"}
    device = result.device
    assert device is not None
    if device.status != STATUS_APPROVED:
        device, secret = store.approve(device.id, name, "admin password on the panel")
        store.mark_delivered(device.id)
        value = cookie_value(device.id, secret)
        log.info(
            "Panel approved with the admin password: %s (%s at %s)",
            device.name, device.platform, device.address,
        )
        await push_change(engine, "approved", device)
    elif result.set_cookie:
        value = result.set_cookie
    else:
        value = presented or ""
    if value:
        _set_cookie(
            response, engine, value, COOKIE_MAX_AGE_SECONDS,
            secure=client_used_https(request),
        )
    return {"access": "approved", "status": STATUS_APPROVED, "name": device.name}


def _engine_and_store() -> tuple[Any, PanelDeviceStore | None]:
    engine = get_engine_optional()
    return engine, (_store(engine) if engine is not None else None)


def transfer_url(
    request: Request, certified_host: str, certified_origin: str, target: str
) -> str | None:
    """The address at the certified name that carries this request's panel
    approval there, or None when the request carries no approved cookie.

    Asked by the plain HTTP port's redirect page (``openavc/redirects.py``),
    which sends the tablet to ``target`` at ``certified_origin`` either way.
    """
    engine, store = _engine_and_store()
    if store is None:
        return None
    value = request.cookies.get(cookie_name(engine.instance_id))
    device = store.verify(value)
    if device is None or value is None:
        return None
    code = store.transfers.mint(value, device.id, certified_host, target)
    return f"{certified_origin}{TRANSFER_PATH}?{TRANSFER_QUERY}={code}"


def _may_set_a_cookie_here(request: Request) -> bool:
    """A transfer sets its cookie over HTTPS only, and never through a
    tunnel, so nothing is ever set on the cloud's origin."""
    return client_used_https(request) and not is_tunneled_request(request)


def _redeemed(request: Request, store: PanelDeviceStore) -> Transfer | None:
    """The transfer this request's code carries, when the code is live, was
    minted for the name the request came to, and its device is still the
    approved device it was."""
    transfer = store.transfers.redeem(
        request.query_params.get(TRANSFER_QUERY, ""), request.url.hostname or ""
    )
    if transfer is None:
        return None
    device = store.verify(transfer.cookie)
    if device is None:
        return None
    return transfer if device.id == transfer.device_id else None


def _no_store_redirect(location: str) -> RedirectResponse:
    return RedirectResponse(location, status_code=302, headers={"Cache-Control": "no-store"})


@open_router.get("/panel/access/transfer")
async def panel_access_transfer(request: Request) -> Response:
    """Redeem a transfer code at the certified name (module docstring).

    A live code minted for this name, over HTTPS and not through a tunnel,
    for a device that is still approved, sets that device's approved cookie
    here and sends the tablet on to the page it asked for. Anything else sets
    nothing and sends it to the panel, which checks in the usual way: a
    reload of a spent code lands there, already holding its cookie.
    """
    engine, store = _engine_and_store()
    may = store is not None and _may_set_a_cookie_here(request)
    transfer = _redeemed(request, store) if may else None
    if transfer is None:
        return _no_store_redirect(PANEL_PAGE)
    response = _no_store_redirect(transfer.target)
    _set_cookie(response, engine, transfer.cookie, COOKIE_MAX_AGE_SECONDS, secure=True)
    log.info("Panel approval carried to %s: %s", transfer.host, transfer.device_id)
    return response


# --- The Programmer's doors (protected router) ---


@router.get("/panel/devices")
async def list_panel_devices() -> dict[str, Any]:
    """Every panel this system knows: waiting, approved and denied, plus the
    access mode and whether the one-time notice (a system updated with its
    panels connected is still open) is due."""
    from openavc.system_config import get_system_config

    engine = _get_engine()
    store = _require_store(engine)
    await _sweep(engine, store)
    return {
        "access": access_mode(),
        "upgrade_notice": bool(get_system_config().get("panels", "upgrade_notice", False)),
        **store.list_devices(),
    }


@router.post("/panel/devices/{device_id}/approve")
async def approve_panel_device(
    device_id: str,
    request: Request,
    body: PanelDeviceApproveRequest | None = None,
    credentials: HTTPBasicCredentials | None = Depends(_basic),
) -> dict[str, Any]:
    engine = _get_engine()
    store = _require_store(engine)
    name = body.name if body is not None else None
    try:
        device, _secret = store.approve(device_id, name, _approver(request, credentials))
    except KeyError:
        raise HTTPException(status_code=404, detail=NO_SUCH_PANEL)
    log.info(
        "Panel approved: %s (%s at %s) by %s",
        device.name, device.platform, device.address, device.approved_by,
    )
    await push_change(engine, "approved", device)
    return device.public()


@router.post("/panel/devices/{device_id}/deny")
async def deny_panel_device(device_id: str) -> dict[str, Any]:
    engine = _get_engine()
    store = _require_store(engine)
    try:
        device = store.deny(device_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=NO_SUCH_PANEL)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    log.info("Panel denied: code %s (%s at %s)", device.code, device.platform, device.address)
    await push_change(engine, "denied", device)
    return device.public()


@router.delete("/panel/devices/{device_id}")
async def revoke_panel_device(device_id: str) -> dict[str, Any]:
    """Revoke: the record is gone and its live sockets close with 4010. The
    device's next check-in makes a fresh pending record with a new code."""
    engine = _get_engine()
    store = _require_store(engine)
    try:
        device = store.revoke(device_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=NO_SUCH_PANEL)
    closed = await engine.ws.close_panel_device(device.id)
    log.info(
        "Panel revoked: %s (%s at %s), %d socket(s) closed",
        device.name or device.code, device.platform, device.address, closed,
    )
    await push_change(engine, "revoked", device)
    return {"status": "revoked", "panel_id": device.id}


@router.patch("/panel/devices/{device_id}")
async def rename_panel_device(device_id: str, body: PanelDeviceRenameRequest) -> dict[str, Any]:
    engine = _get_engine()
    store = _require_store(engine)
    try:
        device = store.rename(device_id, body.name)
    except KeyError:
        raise HTTPException(status_code=404, detail=NO_SUCH_PANEL)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    log.info("Panel renamed: %s (%s at %s)", device.name, device.platform, device.address)
    await push_change(engine, "renamed", device)
    return device.public()
