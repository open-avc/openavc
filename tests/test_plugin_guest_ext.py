"""Tests for plugin-registered guest HTTP routers (open, plugin-gated).

Covers:
1. mount_plugin_guest_router / unmount_plugin_guest_router add/remove routes
   (idempotent, per-plugin isolation, independent of the authed /ext mount).
2. Guest routes carry NO platform auth: reachable without credentials even on
   a claimed instance, while the same plugin's /ext routes still 401.
3. PluginAPI.register_guest_router capability gating (guest_endpoints) +
   type check + registry storage.
4. Loader integration: a plugin's guest router is mounted on start and
   unmounted on stop via the extended router hooks; the two-argument
   set_router_hooks form (no guest hooks) keeps working.
5. Guest tokens: mint/verify bound to (plugin_id, scope), domain-separated
   from the plugin-iframe tokens, PluginAPI capability gating.
6. Guest alias: a validated PLUGIN_INFO guest_alias additionally mounts the
   guest router at /<alias>/* — uniqueness, collision refusal, unmount, and
   the rate-limiter prefix registration (non-/api paths otherwise skip).
7. Loader manifest validation of guest_alias (shape, reserved names,
   capability requirement) and alias pass-through to the mount hook.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

import openavc.api.auth as auth_mod
from openavc.api.plugin_ext import (
    mint_guest_token,
    mint_plugin_token,
    mount_plugin_guest_router,
    mount_plugin_router,
    unmount_plugin_guest_router,
    unmount_plugin_router,
    verify_guest_token,
    verify_plugin_token,
)
from openavc.core.event_bus import EventBus
from openavc.core.plugin_api import PluginAPI, PluginPermissionError
from openavc.core.plugin_loader import (
    PluginLoader,
    _PLUGIN_CLASS_REGISTRY,
    _REGISTRY_LOCK,
    register_plugin_class,
)
from openavc.core.plugin_registry import PluginRegistry
from openavc.core.state_store import StateStore
from openavc.middleware import rate_limit as rate_limit_mod


def _set_auth(monkeypatch, password="", api_key="", username=""):
    monkeypatch.setattr(auth_mod, "_get_username", lambda: username)
    monkeypatch.setattr(auth_mod, "_get_password", lambda: password)
    monkeypatch.setattr(auth_mod, "_get_api_key", lambda: api_key)


def _make_api(plugin_id, capabilities):
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    macros = MagicMock()
    macros.execute = AsyncMock()
    devices = MagicMock()
    devices.send_command = AsyncMock(return_value={"status": "ok"})
    reg = PluginRegistry(plugin_id)
    api = PluginAPI(
        plugin_id=plugin_id,
        capabilities=capabilities,
        config={},
        registry=reg,
        state_store=state,
        event_bus=events,
        macro_engine=macros,
        device_manager=devices,
        platform_id="test_platform",
    )
    return api, reg


def _ping_router():
    router = APIRouter()

    @router.get("/ping")
    async def ping():
        return {"pong": True}

    return router


# ═══════════════════════════════════════════════════════════
#  1. mount / unmount
# ═══════════════════════════════════════════════════════════


class TestGuestMountUnmount:
    def test_mount_adds_routes_unmount_removes(self):
        app = FastAPI()
        before = len(app.router.routes)
        mount_plugin_guest_router(app, "acme", _ping_router())
        assert any(
            getattr(r, "path", "").startswith("/api/plugins/acme/guest")
            for r in app.router.routes
        )
        unmount_plugin_guest_router(app, "acme")
        assert len(app.router.routes) == before
        assert not any(
            getattr(r, "path", "").startswith("/api/plugins/acme/guest")
            for r in app.router.routes
        )

    def test_mount_is_idempotent(self):
        app = FastAPI()
        mount_plugin_guest_router(app, "acme", _ping_router())
        mount_plugin_guest_router(app, "acme", _ping_router())  # re-mount
        guest_routes = [
            r for r in app.router.routes
            if getattr(r, "path", "").startswith("/api/plugins/acme/guest")
        ]
        assert len(guest_routes) == 1

    def test_unmount_only_targets_one_plugin(self):
        app = FastAPI()
        mount_plugin_guest_router(app, "acme", _ping_router())
        mount_plugin_guest_router(app, "other", _ping_router())
        unmount_plugin_guest_router(app, "acme")
        assert not any(
            getattr(r, "path", "").startswith("/api/plugins/acme/guest")
            for r in app.router.routes
        )
        assert any(
            getattr(r, "path", "").startswith("/api/plugins/other/guest")
            for r in app.router.routes
        )

    def test_guest_and_ext_mounts_are_independent(self):
        """One plugin can carry both routers; unmounting one leaves the other."""
        app = FastAPI()
        mount_plugin_router(app, "acme", _ping_router())
        mount_plugin_guest_router(app, "acme", _ping_router())
        unmount_plugin_router(app, "acme")
        assert not any(
            getattr(r, "path", "").startswith("/api/plugins/acme/ext")
            for r in app.router.routes
        )
        assert any(
            getattr(r, "path", "").startswith("/api/plugins/acme/guest")
            for r in app.router.routes
        )
        unmount_plugin_guest_router(app, "acme")
        assert not any(
            getattr(r, "path", "").startswith("/api/plugins/acme/guest")
            for r in app.router.routes
        )


# ═══════════════════════════════════════════════════════════
#  2. No platform auth on guest routes
# ═══════════════════════════════════════════════════════════


class TestGuestRoutesAreOpen:
    GUEST_URL = "/api/plugins/acme/guest/ping"
    EXT_URL = "/api/plugins/acme/ext/ping"

    def _client(self):
        app = FastAPI()
        mount_plugin_guest_router(app, "acme", _ping_router())
        mount_plugin_router(app, "acme", _ping_router())
        return TestClient(app)

    def test_open_instance_allows(self, monkeypatch):
        _set_auth(monkeypatch)  # no auth configured
        assert self._client().get(self.GUEST_URL).status_code == 200

    def test_claimed_instance_allows_without_credentials(self, monkeypatch):
        """The point of guest routes: a claimed instance still serves them to
        an unauthenticated caller, while the authed /ext mount keeps its 401."""
        _set_auth(monkeypatch, password="secret")
        client = self._client()
        assert client.get(self.GUEST_URL).status_code == 200
        assert client.get(self.EXT_URL).status_code == 401


# ═══════════════════════════════════════════════════════════
#  3. register_guest_router
# ═══════════════════════════════════════════════════════════


class TestRegisterGuestRouter:
    def test_requires_guest_capability(self):
        api, _ = _make_api("acme", capabilities=[])
        with pytest.raises(PluginPermissionError):
            api.register_guest_router(_ping_router())

    def test_http_endpoints_alone_is_not_enough(self):
        """Unauthenticated routes are a bigger grant than authed /ext routes;
        the ordinary http_endpoints capability must not unlock them."""
        api, _ = _make_api("acme", capabilities=["http_endpoints"])
        with pytest.raises(PluginPermissionError):
            api.register_guest_router(_ping_router())

    def test_stores_router_with_capability(self):
        api, reg = _make_api("acme", capabilities=["guest_endpoints"])
        router = _ping_router()
        api.register_guest_router(router)
        assert reg.guest_router is router
        assert reg.http_router is None

    def test_rejects_non_router(self):
        api, _ = _make_api("acme", capabilities=["guest_endpoints"])
        with pytest.raises(TypeError):
            api.register_guest_router(object())


# ═══════════════════════════════════════════════════════════
#  4. Loader integration
# ═══════════════════════════════════════════════════════════


class GuestRouterPlugin:
    PLUGIN_INFO = {
        "id": "acme_guest",
        "name": "Acme Guest",
        "version": "1.0.0",
        "author": "Test",
        "description": "Registers a guest HTTP router.",
        "category": "utility",
        "license": "MIT",
        "platforms": ["all"],
        "capabilities": ["guest_endpoints"],
    }

    async def start(self, api):
        api.register_guest_router(_ping_router())

    async def stop(self):
        pass


class BothRoutersPlugin:
    PLUGIN_INFO = {
        "id": "acme_both",
        "name": "Acme Both",
        "version": "1.0.0",
        "author": "Test",
        "description": "Registers authed and guest routers.",
        "category": "utility",
        "license": "MIT",
        "platforms": ["all"],
        "capabilities": ["http_endpoints", "guest_endpoints"],
    }

    async def start(self, api):
        api.register_router(_ping_router())
        api.register_guest_router(_ping_router())

    async def stop(self):
        pass


@pytest.fixture(autouse=True)
def clean_plugin_registry():
    saved = dict(_PLUGIN_CLASS_REGISTRY)
    with _REGISTRY_LOCK:
        _PLUGIN_CLASS_REGISTRY.clear()
    yield
    with _REGISTRY_LOCK:
        _PLUGIN_CLASS_REGISTRY.clear()
        _PLUGIN_CLASS_REGISTRY.update(saved)


def _make_loader():
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    macros = MagicMock()
    macros.execute = AsyncMock()
    devices = MagicMock()
    return PluginLoader(state, events, macros, devices)


class TestLoaderGuestRouterHooks:
    @pytest.mark.asyncio
    async def test_guest_router_mounted_on_start_unmounted_on_stop(self):
        loader = _make_loader()
        register_plugin_class(GuestRouterPlugin)

        mount_calls = []
        unmount_calls = []
        guest_mount_calls = []
        guest_unmount_calls = []
        loader.set_router_hooks(
            lambda pid, router: mount_calls.append(pid),
            lambda pid: unmount_calls.append(pid),
            lambda pid, router, alias=None: guest_mount_calls.append((pid, router, alias)),
            lambda pid: guest_unmount_calls.append(pid),
        )

        started = await loader.start_plugin("acme_guest", {})
        assert started is True
        assert mount_calls == []  # no authed router registered
        assert len(guest_mount_calls) == 1
        assert guest_mount_calls[0][0] == "acme_guest"
        assert isinstance(guest_mount_calls[0][1], APIRouter)
        assert guest_mount_calls[0][2] is None  # no guest_alias declared

        await loader.stop_plugin("acme_guest", "switched_off")
        assert guest_unmount_calls == ["acme_guest"]

    @pytest.mark.asyncio
    async def test_both_routers_mounted(self):
        loader = _make_loader()
        register_plugin_class(BothRoutersPlugin)

        mount_calls = []
        guest_mount_calls = []
        loader.set_router_hooks(
            lambda pid, router, panel_paths=None, media_paths=None:
                mount_calls.append(pid),
            lambda pid: None,
            lambda pid, router, alias=None: guest_mount_calls.append(pid),
            lambda pid: None,
        )

        assert await loader.start_plugin("acme_both", {}) is True
        assert mount_calls == ["acme_both"]
        assert guest_mount_calls == ["acme_both"]

    @pytest.mark.asyncio
    async def test_two_arg_hook_form_still_works(self):
        """Callers that only wire the authed-router hooks (the pre-guest form)
        must keep working; a registered guest router is then simply not
        mounted rather than crashing start."""
        loader = _make_loader()
        register_plugin_class(GuestRouterPlugin)

        loader.set_router_hooks(
            lambda pid, router, panel_paths=None, media_paths=None: None,
            lambda pid: None,
        )

        assert await loader.start_plugin("acme_guest", {}) is True
        await loader.stop_plugin("acme_guest", "switched_off")


# ═══════════════════════════════════════════════════════════
#  5. Guest tokens
# ═══════════════════════════════════════════════════════════


class TestGuestTokens:
    def test_mint_verify_roundtrip(self):
        token, expires_at = mint_guest_token("acme", "session-1")
        assert verify_guest_token(token, "acme", "session-1")
        assert expires_at > 0

    def test_scope_may_contain_colons(self):
        """Scopes are plugin-defined and may be structured (e.g. whip:alice)."""
        token, _ = mint_guest_token("acme", "whip:alice")
        assert verify_guest_token(token, "acme", "whip:alice")
        assert not verify_guest_token(token, "acme", "whip:bob")
        assert not verify_guest_token(token, "acme", "alice")

    def test_wrong_scope_rejected(self):
        token, _ = mint_guest_token("acme", "session-1")
        assert not verify_guest_token(token, "acme", "session-2")

    def test_wrong_plugin_rejected(self):
        token, _ = mint_guest_token("acme", "session-1")
        assert not verify_guest_token(token, "other", "session-1")

    def test_expired_rejected(self):
        token, _ = mint_guest_token("acme", "session-1", ttl=-1)
        assert not verify_guest_token(token, "acme", "session-1")

    def test_tampered_rejected(self):
        token, _ = mint_guest_token("acme", "session-1")
        msg_b64, sig_b64 = token.split(".", 1)
        assert not verify_guest_token(f"{msg_b64}x.{sig_b64}", "acme", "session-1")
        assert not verify_guest_token("not-a-token", "acme", "session-1")
        assert not verify_guest_token("", "acme", "session-1")

    def test_empty_scope_raises(self):
        with pytest.raises(ValueError):
            mint_guest_token("acme", "")

    def test_domain_separation_from_plugin_tokens(self):
        """The two token families must never verify as each other."""
        guest_token, _ = mint_guest_token("acme", "session-1")
        plugin_token, _ = mint_plugin_token("acme")
        assert not verify_plugin_token(guest_token, "acme")
        assert not verify_guest_token(plugin_token, "acme", "session-1")


class TestPluginApiGuestTokens:
    def test_requires_guest_capability(self):
        api, _ = _make_api("acme", capabilities=["http_endpoints"])
        with pytest.raises(PluginPermissionError):
            api.mint_guest_token("session-1")
        with pytest.raises(PluginPermissionError):
            api.verify_guest_token("whatever", "session-1")

    def test_roundtrip_via_api_is_plugin_bound(self):
        api, _ = _make_api("acme", capabilities=["guest_endpoints"])
        other, _ = _make_api("other", capabilities=["guest_endpoints"])
        token, _ = api.mint_guest_token("session-1", ttl=60)
        assert api.verify_guest_token(token, "session-1")
        assert not api.verify_guest_token(token, "session-2")
        assert not other.verify_guest_token(token, "session-1")


# ═══════════════════════════════════════════════════════════
#  6. Guest alias (top-level short route)
# ═══════════════════════════════════════════════════════════


class TestGuestAlias:
    def test_alias_mounts_alongside_canonical_prefix(self):
        app = FastAPI()
        try:
            mount_plugin_guest_router(app, "acme", _ping_router(), alias="shortcut")
            client = TestClient(app)
            assert client.get("/shortcut/ping").status_code == 200
            assert client.get("/api/plugins/acme/guest/ping").status_code == 200
        finally:
            unmount_plugin_guest_router(app, "acme")

    def test_unmount_removes_alias_and_rate_limit_prefix(self):
        app = FastAPI()
        mount_plugin_guest_router(app, "acme", _ping_router(), alias="shortcut")
        assert rate_limit_mod._classify("GET", "/shortcut/ping") == "standard"
        unmount_plugin_guest_router(app, "acme")
        assert not any(
            getattr(r, "path", "").startswith("/shortcut")
            for r in app.router.routes
        )
        assert rate_limit_mod._classify("GET", "/shortcut/ping") == "skip"

    def test_remount_is_idempotent(self):
        app = FastAPI()
        try:
            mount_plugin_guest_router(app, "acme", _ping_router(), alias="shortcut")
            mount_plugin_guest_router(app, "acme", _ping_router(), alias="shortcut")
            alias_routes = [
                r for r in app.router.routes
                if getattr(r, "path", "").startswith("/shortcut")
            ]
            assert len(alias_routes) == 1
            assert TestClient(app).get("/shortcut/ping").status_code == 200
        finally:
            unmount_plugin_guest_router(app, "acme")

    def test_alias_taken_by_other_plugin_refused(self):
        """First plugin wins; the loser keeps its canonical guest routes."""
        app = FastAPI()
        try:
            mount_plugin_guest_router(app, "acme", _ping_router(), alias="shortcut")
            mount_plugin_guest_router(app, "other", _ping_router(), alias="shortcut")
            client = TestClient(app)
            assert client.get("/api/plugins/other/guest/ping").status_code == 200
            # The alias still routes to the first claimant only.
            unmount_plugin_guest_router(app, "other")
            assert client.get("/shortcut/ping").status_code == 200
        finally:
            unmount_plugin_guest_router(app, "acme")
            unmount_plugin_guest_router(app, "other")

    def test_alias_colliding_with_live_route_refused(self):
        app = FastAPI()

        @app.get("/shortcut/existing")
        async def existing():
            return {"platform": True}

        try:
            mount_plugin_guest_router(app, "acme", _ping_router(), alias="shortcut")
            client = TestClient(app)
            assert client.get("/shortcut/ping").status_code == 404  # alias refused
            assert client.get("/api/plugins/acme/guest/ping").status_code == 200
            assert client.get("/shortcut/existing").status_code == 200
        finally:
            unmount_plugin_guest_router(app, "acme")

    def test_alias_colliding_with_a_route_inside_an_included_router_refused(self):
        app = FastAPI()
        platform = APIRouter()

        @platform.get("/shortcut/existing")
        async def existing():
            return {"platform": True}

        app.include_router(platform)
        try:
            mount_plugin_guest_router(app, "acme", _ping_router(), alias="shortcut")
            client = TestClient(app)
            assert client.get("/shortcut/ping").status_code == 404  # alias refused
            assert client.get("/api/plugins/acme/guest/ping").status_code == 200
            assert client.get("/shortcut/existing").status_code == 200
        finally:
            unmount_plugin_guest_router(app, "acme")

    def test_a_route_without_a_path_does_not_stop_the_alias(self):
        from starlette.routing import Host

        app = FastAPI()
        app.router.routes.append(Host("devices.example.test", app=FastAPI()))
        try:
            assert mount_plugin_guest_router(app, "acme", _ping_router(), alias="shortcut") is None
            assert TestClient(app).get("/shortcut/ping").status_code == 200
        finally:
            unmount_plugin_guest_router(app, "acme")

    def test_the_api_schema_follows_mounts_and_unmounts(self):
        app = FastAPI()
        assert "/api/plugins/acme/guest/ping" not in app.openapi()["paths"]
        mount_plugin_guest_router(app, "acme", _ping_router())
        try:
            assert "/api/plugins/acme/guest/ping" in app.openapi()["paths"]
        finally:
            unmount_plugin_guest_router(app, "acme")
        assert "/api/plugins/acme/guest/ping" not in app.openapi()["paths"]

    def test_unmount_does_not_sweep_lookalike_paths(self):
        """Removing alias /shortcut must not remove /shortcut2 or /shortcutx."""
        app = FastAPI()

        @app.get("/shortcut2/thing")
        async def lookalike():
            return {"ok": True}

        try:
            mount_plugin_guest_router(app, "acme", _ping_router(), alias="shortcut")
            unmount_plugin_guest_router(app, "acme")
            assert TestClient(app).get("/shortcut2/thing").status_code == 200
        finally:
            unmount_plugin_guest_router(app, "acme")


class TestRateLimitPrefixRegistration:
    def test_registered_prefix_classifies_standard(self):
        rate_limit_mod.register_standard_prefix("/shortcut")
        try:
            assert rate_limit_mod._classify("GET", "/shortcut") == "standard"
            assert rate_limit_mod._classify("POST", "/shortcut/whip/x") == "standard"
            # Segment boundary: a lookalike path is not captured.
            assert rate_limit_mod._classify("GET", "/shortcutx/whip") == "skip"
        finally:
            rate_limit_mod.unregister_standard_prefix("/shortcut")
        assert rate_limit_mod._classify("GET", "/shortcut") == "skip"


# ═══════════════════════════════════════════════════════════
#  7. Loader validation + alias pass-through
# ═══════════════════════════════════════════════════════════


def _alias_plugin_class(alias, capabilities=("guest_endpoints",)):
    class AliasPlugin:
        PLUGIN_INFO = {
            "id": "acme_alias",
            "name": "Acme Alias",
            "version": "1.0.0",
            "author": "Test",
            "description": "Guest router with a top-level alias.",
            "category": "utility",
            "license": "MIT",
            "platforms": ["all"],
            "capabilities": list(capabilities),
            "guest_alias": alias,
        }

        async def start(self, api):
            api.register_guest_router(_ping_router())

        async def stop(self):
            pass

    return AliasPlugin


class TestGuestAliasManifestValidation:
    def _validate(self, alias, capabilities=("guest_endpoints",)):
        loader = _make_loader()
        return loader.validate_manifest(_alias_plugin_class(alias, capabilities))

    def test_valid_alias_passes(self):
        valid, error = self._validate("acme-go")
        assert valid, error

    @pytest.mark.parametrize(
        "alias",
        ["", "Has-Upper", "with/slash", "with space", "1leading-digit", "x" * 33, 42],
    )
    def test_bad_shape_rejected(self, alias):
        valid, error = self._validate(alias)
        assert not valid
        assert "guest_alias" in error

    @pytest.mark.parametrize("alias", ["api", "panel", "programmer", "pair", "setup"])
    def test_reserved_names_rejected(self, alias):
        valid, error = self._validate(alias)
        assert not valid
        assert "reserved" in error

    def test_requires_guest_endpoints_capability(self):
        valid, error = self._validate("shortcut", capabilities=("http_endpoints",))
        assert not valid
        assert "guest_endpoints" in error

    @pytest.mark.asyncio
    async def test_loader_passes_alias_to_mount_hook(self):
        loader = _make_loader()
        register_plugin_class(_alias_plugin_class("shortcut"))

        guest_mount_calls = []
        loader.set_router_hooks(
            lambda pid, router: None,
            lambda pid: None,
            lambda pid, router, alias=None: guest_mount_calls.append((pid, alias)),
            lambda pid: None,
        )

        assert await loader.start_plugin("acme_alias", {}) is True
        assert guest_mount_calls == [("acme_alias", "shortcut")]
        await loader.stop_plugin("acme_alias", "switched_off")


# ═══════════════════════════════════════════════════════════
#  8. A short guest address that could not be set up, on the plugin's card
# ═══════════════════════════════════════════════════════════


def _plugin_with_alias(plugin_id, name, alias):
    class AliasPlugin:
        PLUGIN_INFO = {
            "id": plugin_id,
            "name": name,
            "version": "1.0.0",
            "author": "Test",
            "description": "Guest router with a top-level alias.",
            "category": "utility",
            "license": "MIT",
            "platforms": ["all"],
            "capabilities": ["guest_endpoints"],
            "guest_alias": alias,
        }

        async def start(self, api):
            api.register_guest_router(_ping_router())

        async def stop(self):
            pass

    return AliasPlugin


def _loader_on(app):
    """A loader whose router hooks mount on ``app``, as main.py wires them."""
    loader = _make_loader()
    loader.set_router_hooks(
        lambda pid, router, panel_paths=None, media_paths=None: mount_plugin_router(
            app, pid, router, panel_paths, media_paths
        ),
        lambda pid: unmount_plugin_router(app, pid),
        lambda pid, router, alias=None: mount_plugin_guest_router(app, pid, router, alias),
        lambda pid: unmount_plugin_guest_router(app, pid),
    )
    return loader


HELD_BY_FIRST = (
    "The short guest address /shortcut is not set up: the plugin Acme First "
    "already had it when this plugin started. Guests can use "
    "/api/plugins/acme_second/guest instead. To move /shortcut to this plugin, "
    "disable Acme First, then disable and enable this plugin."
)


def _card(loader, plugin_id):
    listed = next(p for p in loader.list_plugins() if p["plugin_id"] == plugin_id)
    return listed, loader.get_plugin_info(plugin_id)


class TestRefusedAliasOnTheCard:
    def test_the_mount_says_why_the_alias_was_not_set_up(self):
        app = FastAPI()
        register_plugin_class(_plugin_with_alias("acme_first", "Acme First", "shortcut"))
        try:
            assert mount_plugin_guest_router(app, "acme_first", _ping_router(), "shortcut") is None
            assert mount_plugin_guest_router(
                app, "acme_second", _ping_router(), "shortcut"
            ) == HELD_BY_FIRST
        finally:
            unmount_plugin_guest_router(app, "acme_first")
            unmount_plugin_guest_router(app, "acme_second")

    @pytest.mark.asyncio
    async def test_an_alias_another_plugin_holds_shows_on_the_card(self):
        app = FastAPI()
        loader = _loader_on(app)
        register_plugin_class(_plugin_with_alias("acme_first", "Acme First", "shortcut"))
        register_plugin_class(_plugin_with_alias("acme_second", "Acme Second", "shortcut"))
        try:
            assert await loader.start_plugin("acme_first", {}) is True
            assert await loader.start_plugin("acme_second", {}) is True

            listed, detail = _card(loader, "acme_second")
            assert listed["status"] == "running"
            assert listed["problems"] == {"guest_alias": HELD_BY_FIRST}
            assert detail["problems"] == {"guest_alias": HELD_BY_FIRST}
            # The cloud's listing is told the same platform sentence.
            cloud = next(p for p in loader.list_plugins(for_cloud=True)
                         if p["plugin_id"] == "acme_second")
            assert cloud["problems"] == {"guest_alias": HELD_BY_FIRST}

            listed, detail = _card(loader, "acme_first")
            assert "problems" not in listed
            assert "problems" not in detail
        finally:
            await loader.stop_all()

    @pytest.mark.asyncio
    async def test_an_alias_a_server_route_holds_shows_on_the_card(self):
        app = FastAPI()

        @app.get("/shortcut/existing")
        async def existing():
            return {"platform": True}

        loader = _loader_on(app)
        register_plugin_class(_plugin_with_alias("acme_second", "Acme Second", "shortcut"))
        try:
            assert await loader.start_plugin("acme_second", {}) is True
            listed, detail = _card(loader, "acme_second")
            sentence = (
                "The short guest address /shortcut is not set up: this server "
                "already uses /shortcut. Guests can use "
                "/api/plugins/acme_second/guest instead."
            )
            assert listed["problems"] == {"guest_alias": sentence}
            assert detail["problems"] == {"guest_alias": sentence}
        finally:
            await loader.stop_all()

    @pytest.mark.asyncio
    async def test_the_record_holds_while_true_and_the_remedy_works(self):
        """Disabling the holder leaves the alias unmounted, so the card still
        says so; disabling and enabling the plugin then takes the alias and
        clears the record."""
        app = FastAPI()
        loader = _loader_on(app)
        register_plugin_class(_plugin_with_alias("acme_first", "Acme First", "shortcut"))
        register_plugin_class(_plugin_with_alias("acme_second", "Acme Second", "shortcut"))
        client = TestClient(app)
        try:
            await loader.start_plugin("acme_first", {})
            await loader.start_plugin("acme_second", {})

            await loader.stop_plugin("acme_first", "switched_off")
            assert client.get("/shortcut/ping").status_code == 404
            assert _card(loader, "acme_second")[0]["problems"] == {"guest_alias": HELD_BY_FIRST}

            await loader.stop_plugin("acme_second", "switched_off")
            assert "problems" not in _card(loader, "acme_second")[0]

            assert await loader.start_plugin("acme_second", {}) is True
            assert client.get("/shortcut/ping").status_code == 200
            listed, detail = _card(loader, "acme_second")
            assert "problems" not in listed
            assert "problems" not in detail
        finally:
            await loader.stop_all()

    @pytest.mark.asyncio
    async def test_a_mount_that_fails_shows_on_the_card(self):
        loader = _make_loader()
        register_plugin_class(BothRoutersPlugin)

        def broke(*args):
            raise RuntimeError("mount broke")

        loader.set_router_hooks(broke, lambda pid: None, broke, lambda pid: None)
        assert await loader.start_plugin("acme_both", {}) is True
        problems = {
            "routes": "This plugin's own web addresses could not be set up. "
                      "The Programmer's Log has the details.",
            "guest_routes": "This plugin's guest addresses could not be set up. "
                            "The Programmer's Log has the details.",
        }
        listed, detail = _card(loader, "acme_both")
        assert listed["problems"] == problems
        assert detail["problems"] == problems
        await loader.stop_plugin("acme_both", "switched_off")
        assert "problems" not in _card(loader, "acme_both")[0]


# ═══════════════════════════════════════════════════════════
#  9. api.guest_path(): where guests reach the plugin, as it stands
# ═══════════════════════════════════════════════════════════


class TestGuestPath:
    def test_needs_guest_endpoints(self):
        api, _ = _make_api("acme", capabilities=["state_read"])
        with pytest.raises(PluginPermissionError):
            api.guest_path()

    def test_the_long_address_without_a_short_one(self):
        api, _ = _make_api("acme", capabilities=["guest_endpoints"])
        assert api.guest_path() == "/api/plugins/acme/guest"

    @pytest.mark.asyncio
    async def test_the_short_address_from_start_on_and_the_long_one_once_refused(self):
        seen = {}

        def plugin(plugin_id, name):
            cls = _plugin_with_alias(plugin_id, name, "shortcut")
            original = cls.start

            async def start(self, api):
                seen[plugin_id] = api.guest_path()
                self.api = api
                await original(self, api)

            cls.start = start
            return cls

        app = FastAPI()
        loader = _loader_on(app)
        register_plugin_class(plugin("acme_first", "Acme First"))
        register_plugin_class(plugin("acme_second", "Acme Second"))
        try:
            await loader.start_plugin("acme_first", {})
            await loader.start_plugin("acme_second", {})
            # Inside start() the outcome is not known yet: the short address.
            assert seen == {"acme_first": "/shortcut", "acme_second": "/shortcut"}
            assert loader._instances["acme_first"].api.guest_path() == "/shortcut"
            assert loader._instances["acme_second"].api.guest_path() == (
                "/api/plugins/acme_second/guest"
            )
        finally:
            await loader.stop_all()
