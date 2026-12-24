"""Explicit interface policy registration and HTTP/WebSocket lifetimes.

The canonical application installs HostPolicyMiddleware once. Hosts configure
their provider through ``openavc.main.configure_host_policy(provider)`` before
starting the application. Replacing it after lifespan starts is refused.

An APIRouter selects a PolicyRoute subclass for its default category and named
early authentication; endpoint_policy declares exceptions. PolicyMount declares
mounted applications. WebSocket authentication stays with the endpoint. Dynamic
plugin routers use include_policy_router, which preserves their public FastAPI
schema/dependencies and binds authority to the platform's registration.

The middleware owns complete response/socket lifetimes. Route guards authenticate
before FastAPI consumes a body. bind_request_authority can retain a successful
canonical credential check for streams and queued work. request_admission returns
the connection's lease; a durable operation must retain its separate commit lease
until its owner knows the outcome. HTTP completion is not a durability receipt.

Slash redirects use the target's declared policy; unknown operational routes are
refused. Disabled interfaces return non-cacheable 403 HTML/JSON or a WebSocket
4013 close. This supplements authentication and never grants it.
"""
from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from contextlib import contextmanager

from fastapi import APIRouter, Request
from fastapi.routing import APIRoute, APIWebSocketRoute
from starlette.requests import HTTPConnection
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Match, Mount, Route, WebSocketRoute
from starlette.types import ASGIApp, Receive, Scope, Send

from openavc.api.auth import authenticate_programmer_request
from openavc.api.open_route_body import OPEN_BODY_MOST, capped
from openavc.core.host_policy import AdmissionLease, HostCategory, HostPolicy, HostPolicyDenied
from openavc.utils.logger import get_logger

try:
    from fastapi.routing import iter_route_contexts
except ImportError:  # Before 0.137, inclusion copied every route into the app's list.
    iter_route_contexts = None


EarlyGuard = Callable[[Request], Awaitable[None]]
CategoryResolver = Callable[[Scope], HostCategory]
_ADMISSION = "openavc.host_admission"
_ENDPOINT_POLICY = "__openavc_endpoint_policy__"
log = get_logger(__name__)


class _PolicyRevoked(asyncio.CancelledError):
    """Terminate admitted ASGI work, including through application error handlers.

    A revoked body read is cancellation, not malformed input. Ordinary endpoint
    ``except Exception`` handlers must not recover from it and start an effect.
    Keep the core's admission refusal separate from this connection teardown.
    """


def _take_back_own_cancel(task: asyncio.Task, cancelled_by_host: bool) -> None:
    """Withdraw the watcher's cancel once the revocation it signalled is handled.

    Left counted on the task, it reads as a cancel someone else asked for, and a
    cancel scope around the connection's task re-raises it at its own exit.
    """
    if cancelled_by_host:
        task.uncancel()


@dataclass(frozen=True)
class EndpointPolicy:
    category: HostCategory | CategoryResolver
    authenticate: EarlyGuard | None = None
    # The most a request may send when no early guard runs (None: the
    # platform's OPEN_BODY_MOST). A guarded route refuses a caller before its
    # body is read, so it takes no cap here.
    most_body_bytes: int | None = None

    def __post_init__(self) -> None:
        if not callable(self.category):
            object.__setattr__(self, "category", HostCategory(self.category))

    def body_limit(self) -> int | None:
        """What a request body is held to before the route reads it, or None for no cap."""
        if self.authenticate is not None:
            return None
        return self.most_body_bytes or OPEN_BODY_MOST

    def resolve(self, scope: Scope) -> HostCategory:
        """Resolve only through a registered adapter's canonical authority check."""
        return HostCategory(self.category(scope) if callable(self.category) else self.category)


def endpoint_policy(policy: EndpointPolicy):
    """Declare an exception to a router's explicit default policy."""
    def decorate(endpoint):
        if hasattr(endpoint, _ENDPOINT_POLICY):
            raise ValueError("Endpoint policy was already declared")
        setattr(endpoint, _ENDPOINT_POLICY, policy)
        return endpoint
    return decorate


def configure_policy(app, policy: HostPolicy) -> None:
    """Select a provider before application startup."""
    if getattr(app.state, "host_policy_started", False):
        raise RuntimeError("Host policy cannot change after application startup")
    if not isinstance(policy, HostPolicy):
        raise TypeError("Expected a HostPolicy provider")
    app.state.host_policy = policy


def application_policy(scope: Scope) -> HostPolicy:
    app = scope["app"]
    # Standalone routers and ordinary hosting retain permissive host settings.
    # Authentication remains mandatory wherever the route's guard requires it.
    if not hasattr(app.state, "host_policy"):
        app.state.host_policy = HostPolicy()
    policy = app.state.host_policy
    if not isinstance(policy, HostPolicy):
        raise TypeError("Invalid application host policy")
    return policy


def request_admission(request: Request) -> AdmissionLease:
    lease = request.scope.get(_ADMISSION)
    if not isinstance(lease, AdmissionLease):
        raise RuntimeError("This request has no registered host admission")
    return lease


def admitted_category(scope: Scope) -> HostCategory | None:
    """Return the original category; retained authority checks own its lifetime.

    Dynamic adapters must still check their registration identity on every call.
    Re-authenticating to choose a category would renew idle credentials, repeat
    password hashing and allow a request to switch grants after admission.
    """
    lease = scope.get(_ADMISSION)
    return lease.category if isinstance(lease, AdmissionLease) else None


def bind_request_authority(request: HTTPConnection, check: Callable[[], bool]) -> None:
    """Keep authenticated authority current through response/commit admission.

    Standalone router consumers without the host middleware still perform their
    ordinary authentication; only the canonical host owns connection accounting.
    """
    lease = request.scope.get(_ADMISSION)
    if isinstance(lease, AdmissionLease):
        lease.require_current(check)


def require_current_request(request: Request) -> None:
    """Revalidate admitted work immediately after an adapter's awaited gate."""
    lease = request.scope.get(_ADMISSION)
    if isinstance(lease, AdmissionLease) and not lease.revalidate():
        raise _PolicyRevoked("Request authority changed before the operation could start")


@contextmanager
def synchronous_response_commit(request: Request):
    """Own a synchronous save and retain only its completed acknowledgement.

    Use only around a block with no await: validation happens immediately before
    mutation and completion follows the checked settings save. A caller may then finish
    post-save notifications and send its result, even if it changed its own
    credential. This is not an owner for asynchronous/project transactions.
    """
    lease = request.scope.get(_ADMISSION)
    commit = lease.begin_commit() if isinstance(lease, AdmissionLease) else None
    try:
        yield
    except BaseException:
        if commit is not None:
            commit.finish("save failed")
        raise
    else:
        if commit is not None:
            commit.finish("saved")
            lease.complete_response(commit)


def interface_disabled_response(scope: Scope):
    """Return the product-settings refusal suitable for a browser or API client."""
    message = "This interface is disabled in product management."
    headers = {"Cache-Control": "no-store"}
    if "text/html" in HTTPConnection(scope).headers.get("accept", ""):
        return HTMLResponse(
            '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>OpenAVC interface disabled</title><style>body{font:18px system-ui;background:#f4f6f5;'
            'color:#192d28;max-width:640px;margin:12vh auto;padding:24px}p{line-height:1.6}</style>'
            '<h1>OpenAVC interface disabled</h1><p>' + message + '</p>'
            '<p>Use this product’s management interface to change access settings.</p></html>',
            status_code=403, headers=headers,
        )
    return JSONResponse({"detail": message, "code": "interface_disabled"}, status_code=403, headers=headers)


async def _denied(scope: Scope, receive: Receive, send: Send) -> None:
    lease = scope.get(_ADMISSION)
    if isinstance(lease, AdmissionLease) and lease.authority_revoked:
        await JSONResponse(
            {"detail": "Authentication is no longer valid. Sign in again.",
             "code": "authentication_required"},
            status_code=401, headers={"Cache-Control": "no-store"},
        )(scope, receive, send)
    else:
        await interface_disabled_response(scope)(scope, receive, send)


class HTTPPolicy:
    """Own admission through the complete ASGI response, including streams."""

    def __init__(self, app: ASGIApp, policy: EndpointPolicy):
        self.app = app
        self.endpoint_policy = policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        policy = application_policy(scope)
        try:
            category = self.endpoint_policy.resolve(scope)
            lease = policy.admit(category, is_current=lambda: self.endpoint_policy.resolve(scope) == category)
        except HostPolicyDenied:
            await _denied(scope, receive, send)
            return
        except Exception:
            log.exception("Reading the host interface policy failed")
            await JSONResponse(
                {"detail": "Product access settings are unavailable. Try again."},
                status_code=503, headers={"Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        scope[_ADMISSION] = lease
        started, complete, cancelled_by_host = False, False, False
        task = asyncio.current_task()
        assert task is not None

        def check() -> None:
            try:
                lease.refresh()
            except Exception as error:
                log.exception("Reading the host interface policy failed")
                lease.revoked.set()
                raise _PolicyRevoked("Host permission is unavailable") from error
            if lease.revoked.is_set():
                raise _PolicyRevoked("Host permission changed during the request")

        async def guarded_receive():
            if lease.response_only:
                raise _PolicyRevoked("The completed operation cannot consume more input")
            check()
            message = await receive()
            check()
            return message

        async def guarded_send(message):
            nonlocal started, complete
            check()
            if message["type"] == "http.response.start":
                started = True
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                complete = True

        async def watch():
            nonlocal cancelled_by_host
            while not lease.revoked.is_set():
                try:
                    await asyncio.wait_for(lease.revoked.wait(), 0.1)
                except TimeoutError:
                    try:
                        check()
                    except _PolicyRevoked:
                        break
            cancelled_by_host = True
            task.cancel()

        watcher = asyncio.create_task(watch())
        revoked = False
        try:
            try:
                await self.app(scope, guarded_receive, guarded_send)
            except (HostPolicyDenied, _PolicyRevoked):
                revoked = True
            except asyncio.CancelledError:
                if not cancelled_by_host:
                    raise
                revoked = True
            finally:
                watcher.cancel()
                try:
                    await watcher
                except asyncio.CancelledError:
                    pass
                _take_back_own_cancel(task, cancelled_by_host)
            if revoked:
                if not started:
                    await _denied(scope, receive, send)
                elif not complete:
                    # A fixed-length response cannot be replaced after its headers;
                    # the server's short-body handling closes that transport.
                    await send({"type": "http.response.body", "body": b"", "more_body": False})
        finally:
            lease.close()
            scope.pop(_ADMISSION, None)


class WebSocketPolicy:
    """Enforce a registered WebSocket category through handshake and cleanup.

    The wrapped endpoint retains its canonical credential and panel checks.
    Interface refusal is accepted then closed so browser clients receive the
    existing product-settings close code, including when a subprotocol is used.
    """

    def __init__(self, app: ASGIApp, policy: EndpointPolicy):
        if policy.authenticate is not None:
            raise ValueError("WebSocket authentication belongs to its canonical adapter")
        self.app = app
        self.endpoint_policy = policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        policy = application_policy(scope)
        accepted, closed, disconnected, connected = False, False, False, False

        async def close():
            if closed or disconnected:
                return
            if not accepted:
                if not connected:
                    message = await receive()
                    if message["type"] == "websocket.disconnect":
                        return
                # Use the same offered credential subprotocol as the normal
                # endpoint. Never invent an unoffered protocol on refusal.
                from openavc.api.auth import get_ws_auth_subprotocol
                subprotocol = get_ws_auth_subprotocol(dict(HTTPConnection(scope).headers))
                await send({"type": "websocket.accept", "subprotocol": subprotocol})
            lease = scope.get(_ADMISSION)
            if isinstance(lease, AdmissionLease) and lease.authority_revoked:
                code = {HostCategory.PREVIEW: 4014, HostCategory.PANEL: 4010}.get(lease.category, 4001)
                reason = "Authentication is no longer valid. Reconnect to authenticate again."
            else:
                code, reason = 4013, "This interface is disabled by the product settings."
            await send({"type": "websocket.close", "code": code, "reason": reason})

        try:
            category = self.endpoint_policy.resolve(scope)
            lease = policy.admit(category, is_current=lambda: self.endpoint_policy.resolve(scope) == category)
        except HostPolicyDenied:
            await close()
            return
        except Exception:
            log.exception("Reading the host WebSocket policy failed")
            await close()
            return
        scope[_ADMISSION] = lease
        task = asyncio.current_task()
        assert task is not None
        cancelled_by_host = False

        def check():
            try:
                lease.refresh()
            except Exception as error:
                log.exception("Reading the host WebSocket policy failed")
                lease.revoked.set()
                raise _PolicyRevoked("Host permission is unavailable") from error
            if lease.revoked.is_set():
                raise _PolicyRevoked("Host permission changed during the connection")

        async def guarded_receive():
            nonlocal disconnected, connected
            check()
            message = await receive()
            if message["type"] == "websocket.connect":
                connected = True
            if message["type"] == "websocket.disconnect":
                disconnected = True
                return message
            check()
            return message

        async def guarded_send(message):
            nonlocal accepted, closed
            # Permit the endpoint's canonical cleanup close after revocation.
            if message["type"] != "websocket.close":
                check()
            if message["type"] == "websocket.accept":
                accepted = True
            await send(message)
            if message["type"] == "websocket.close":
                closed = True

        async def watch():
            nonlocal cancelled_by_host
            while not lease.revoked.is_set():
                try:
                    await asyncio.wait_for(lease.revoked.wait(), 0.1)
                except TimeoutError:
                    try:
                        check()
                    except _PolicyRevoked:
                        break
            cancelled_by_host = True
            task.cancel()

        watcher = asyncio.create_task(watch())
        revoked = False
        try:
            try:
                await self.app(scope, guarded_receive, guarded_send)
            except (HostPolicyDenied, _PolicyRevoked):
                revoked = True
            except asyncio.CancelledError:
                if not cancelled_by_host:
                    raise
                revoked = True
            finally:
                watcher.cancel()
                try:
                    await watcher
                except asyncio.CancelledError:
                    pass
                _take_back_own_cancel(task, cancelled_by_host)
            if revoked:
                await close()
        finally:
            lease.close()
            scope.pop(_ADMISSION, None)


class PolicyRoute(APIRoute):
    endpoint_policy: EndpointPolicy | None = None
    allow_endpoint_override = True

    def __init__(self, path, endpoint, **kwargs):
        declared = (getattr(endpoint, _ENDPOINT_POLICY, self.endpoint_policy)
                    if self.allow_endpoint_override else self.endpoint_policy)
        if not isinstance(declared, EndpointPolicy):
            raise ValueError("An HTTP route needs an explicit endpoint policy")
        self.endpoint_policy = declared
        super().__init__(path, endpoint, **kwargs)

    def get_route_handler(self):
        original = super().get_route_handler()
        declared = self.endpoint_policy
        assert declared is not None

        async def guarded(request: Request):
            if declared.authenticate is not None:
                await declared.authenticate(request)
            return await original(request)
        return guarded


def policy_route(policy: EndpointPolicy) -> type[PolicyRoute]:
    """Create a router default preserved when FastAPI includes that router."""
    class RegisteredPolicyRoute(PolicyRoute):
        endpoint_policy = policy
    return RegisteredPolicyRoute


class ProgrammerRoute(PolicyRoute):
    endpoint_policy = EndpointPolicy(HostCategory.PROGRAMMER, authenticate_programmer_request)


class PublicProgrammerRoute(PolicyRoute):
    """Programmer shell/bootstrap routes keep their existing in-handler guards."""
    endpoint_policy = EndpointPolicy(HostCategory.PROGRAMMER)


class PanelRoute(PolicyRoute):
    endpoint_policy = EndpointPolicy(HostCategory.PANEL)


class RenderRoute(PolicyRoute):
    endpoint_policy = EndpointPolicy(HostCategory.RENDER)


class RuntimeRoute(PolicyRoute):
    endpoint_policy = EndpointPolicy(HostCategory.RUNTIME)


def reachable_routes(routes) -> Iterator[tuple]:
    """Every route a request can reach, lazily, in the order the router tries them.

    Each entry pairs the registered route, which carries its policy, with its
    view in the application, which has the full path and matches a scope. From
    FastAPI 0.137 an included router stays one entry in ``app.routes``, and
    FastAPI's ``iter_route_contexts`` walks into it.
    """
    if iter_route_contexts is None:
        return ((route, route) for route in routes)
    return ((context.original_route, context) for context in iter_route_contexts(routes))


# What add_api_route takes, each stored on a route under the same name, with
# its default.
_ROUTE_OPTIONS = {
    name: parameter.default
    for name, parameter in inspect.signature(APIRouter.add_api_route).parameters.items()
    if name not in {"self", "path", "endpoint", "route_class_override"}
}


def _route_options(route, view) -> dict:
    # The view holds what an enclosing inclusion added (prefix, dependencies,
    # tags); a setting it does not hold is the route's own. A setting left
    # empty where the default is None is left out, as add_api_route itself
    # does, so a route class older than that setting still builds.
    options = {}
    for name, default in _ROUTE_OPTIONS.items():
        value = getattr(view, name) if hasattr(view, name) else getattr(route, name)
        if default is None and not value:
            continue
        options[name] = value
    return options


def _classified_route_class(original: type, policy: EndpointPolicy) -> type:
    """The supplied route class, with the registration's guard outermost.

    The guard is the registration's own, never read from the route, so nothing
    the supplied class sets on itself can change it or run before it.
    """
    if issubclass(original, PolicyRoute):
        raise ValueError("A registered router cannot use a platform route class")

    class ClassifiedRoute(original):
        def get_route_handler(self):
            handler = super().get_route_handler()
            if policy.authenticate is None:
                return handler

            async def guarded(request: Request):
                await policy.authenticate(request)
                return await handler(request)
            return guarded

    ClassifiedRoute.endpoint_policy = policy
    return ClassifiedRoute


def _register_copy(staged: APIRouter, route, view, policy: EndpointPolicy) -> None:
    if isinstance(route, APIRoute):
        staged.add_api_route(
            view.path, view.endpoint,
            route_class_override=_classified_route_class(type(route), policy),
            **_route_options(route, view),
        )
        # Set after the supplied class's own __init__ has run.
        staged.routes[-1].endpoint_policy = policy
        return
    if isinstance(route, APIWebSocketRoute):
        staged.add_api_websocket_route(
            view.path, view.endpoint, name=view.name, dependencies=view.dependencies,
        )
    elif isinstance(route, WebSocketRoute):
        staged.routes.append(WebSocketRoute(staged.prefix + view.path, view.endpoint, name=view.name))
    elif isinstance(route, Route):
        copied = Route(
            staged.prefix + view.path, view.endpoint,
            methods=list(view.methods) if view.methods else None,
            name=view.name, include_in_schema=view.include_in_schema,
        )
        copied.endpoint_policy = policy
        if policy.authenticate is not None:
            copied.app = _EarlyAuthApp(copied.app, policy.authenticate)
        staged.routes.append(copied)
        return
    else:
        raise ValueError(f"Only HTTP and WebSocket routes can be registered, not {type(route).__name__}")
    # WebSocket dependencies remain with FastAPI; HTTP pre-body guards are
    # not WebSocket authentication functions.
    staged.routes[-1].endpoint_policy = EndpointPolicy(policy.category)


def include_policy_router(app, router: APIRouter, policy: EndpointPolicy, **inclusion) -> None:
    """Register externally supplied routes with the platform's policy.

    Each route is registered again, as the platform's own object, straight
    into the application's route list: never through ``include_router``, which
    from FastAPI 0.137 keeps the supplied route objects themselves. The copy
    keeps the route's schema, dependencies and custom route class; its class
    authenticates before FastAPI reads the body, so custom handlers still run
    after the guard. A plugin cannot choose another host category through
    endpoint metadata or its own route class.
    """
    # What include_router took (prefix, dependencies, tags ...) are APIRouter's
    # own settings, applied to each route as it is added.
    staged = APIRouter(**inclusion, dependency_overrides_provider=app)
    for route, view in reachable_routes(router.routes):
        _register_copy(staged, route, view, policy)
    app.router.routes.extend(staged.routes)
    app.openapi_schema = None  # rebuilt with these routes on its next read


class _EarlyAuthApp:
    """Pre-body authentication for explicitly registered plain ASGI routes."""

    def __init__(self, app: ASGIApp, authenticate: EarlyGuard):
        self.app, self.authenticate = app, authenticate

    async def __call__(self, scope, receive, send):
        await self.authenticate(Request(scope, receive))
        await self.app(scope, receive, send)


class PolicyMount(Mount):
    """A mounted ASGI application with an explicit host interface contract."""

    def __init__(self, path, app, policy: EndpointPolicy, **kwargs):
        self.endpoint_policy = policy
        super().__init__(path, app=app, **kwargs)


def match_first(app, mount: PolicyMount) -> None:
    """Put the mount holding a page's files ahead of every route already registered.

    A request is matched against each route in order, once for its host policy
    and again to reach it, and a page asks for its files by the dozen. Behind
    the API's three hundred routes, matching was a third of what each of the
    panel's files cost a Raspberry Pi. A mount takes every path under its own,
    so no route may be registered there (``tests/test_panel_files.py``).
    """
    app.router.routes.insert(0, mount)


def registered_policy(route) -> EndpointPolicy:
    declared = getattr(route, "endpoint_policy", None)
    if declared is None:
        declared = getattr(getattr(route, "endpoint", None), _ENDPOINT_POLICY, None)
    if not isinstance(declared, EndpointPolicy):
        where = getattr(route, "path", type(route).__name__)
        raise ValueError(f"Route {where!r} has no explicit host policy")
    return declared


def validate_policies(app) -> None:
    """Refuse startup with an unclassified operational route or mount."""
    for route, _view in reachable_routes(app.routes):
        registered_policy(route)


def _first_match(scope: Scope, routes):
    """The first full match, else the first method-only match, as Starlette dispatches."""
    partial = None
    for route, view in routes:
        match, child = view.matches(scope)
        if match is Match.FULL:
            return route, child
        if match is Match.PARTIAL and partial is None:
            partial = (route, child)
    return partial


def _redirects_slashes(scope: Scope) -> bool:
    return scope["type"] == "http" and scope["app"].router.redirect_slashes and scope["path"] != "/"


def _redirect_target(scope: Scope):
    # Starlette only redirects after all full and method-only matches fail.
    # The redirect receives the target's registered policy without dispatching
    # that target or changing the scope the real router will see.
    path = scope["path"]
    redirected = {"path": path.rstrip("/") if path.endswith("/") else path + "/"}
    for route, view in reachable_routes(scope["app"].router.routes):
        match, child = view.matches({**scope, **redirected})
        if match is not Match.NONE:
            return route, child, redirected
    return None


def _registered_match(scope: Scope):
    """The registered route a request reaches: (route, its child scope, the
    slash redirect's path or None), or None when nothing matches."""
    found = _first_match(scope, reachable_routes(scope["app"].routes))
    if found is not None:
        return (*found, None)
    return _redirect_target(scope) if _redirects_slashes(scope) else None


def resolve_endpoint_policy(scope: Scope) -> EndpointPolicy:
    """Resolve declared authority for dispatch, method refusal or slash redirect."""
    found = _registered_match(scope)
    if found is None:
        return EndpointPolicy(HostCategory.PROGRAMMER)
    route, child, redirected = found
    declared = registered_policy(route)
    return EndpointPolicy(
        lambda original: declared.resolve({**original, **(redirected or {}), **child}),
        declared.authenticate,
        declared.most_body_bytes,
    )


class HostPolicyMiddleware:
    """Own connection lifetime outside response/startup middleware.

    Route matching uses Starlette's public interface and the same declaration
    order. Authority comes solely from explicit registration metadata, never
    endpoint names, URL conventions or FastAPI's dependency internals. Ordinary
    redirects use their target's policy; unmatched responses use Programmer.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    def resolve(self, scope: Scope) -> EndpointPolicy:
        return resolve_endpoint_policy(scope)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        try:
            declared = self.resolve(scope)
        except ValueError:
            log.exception("An interface route has no registered host policy")
            if scope["type"] == "http":
                await JSONResponse(
                    {"detail": "This interface is unavailable."}, status_code=503,
                    headers={"Cache-Control": "no-store"},
                )(scope, receive, send)
            else:
                await send({"type": "websocket.close", "code": 1011})
            return
        if scope["type"] == "http":
            await HTTPPolicy(capped(self.app, declared.body_limit()), declared)(scope, receive, send)
        else:
            await WebSocketPolicy(self.app, declared)(scope, receive, send)
