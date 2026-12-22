"""
Unit tests for the OpenAVC plugin system lifecycle.

Covers:
1. Manifest validation (required fields, license, category)
2. PluginAPI namespace isolation (state prefixing, event prefixing, capability enforcement)
3. PluginRegistry cleanup (tracking and removal of all registrations)
4. Error isolation (start failure status, callback failure tracking)
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.plugin_api import PluginAPI, PluginPermissionError
from openavc.core.plugin_loader import (
    MAX_CALLBACK_FAILURES,
    PluginLoader,
    _PLUGIN_CLASS_REGISTRY,
    _REGISTRY_LOCK,
    register_plugin_class,
    validate_extensions,
)
from openavc.core.plugin_registry import PluginRegistry
from openavc.core.state_store import StateStore


# ──── Mock Plugin Classes ────


class ValidPlugin:
    """A well-formed plugin with all required fields and common capabilities."""

    PLUGIN_INFO = {
        "id": "valid_plugin",
        "name": "Valid Plugin",
        "version": "1.0.0",
        "author": "Test Author",
        "description": "A valid test plugin.",
        "category": "utility",
        "license": "MIT",
        "platforms": ["all"],
        "capabilities": ["state_read", "state_write", "event_emit", "event_subscribe"],
    }

    def __init__(self):
        self.api = None
        self.started = False
        self.stopped = False

    async def start(self, api):
        self.api = api
        self.started = True
        await api.state_set("status", "active")

    async def stop(self):
        self.stopped = True


class FailingStartPlugin:
    """Plugin that raises during start()."""

    PLUGIN_INFO = {
        "id": "failing_start",
        "name": "Failing Start Plugin",
        "version": "0.1.0",
        "author": "Test",
        "description": "Explodes on start.",
        "category": "utility",
        "license": "MIT",
        "capabilities": [],
    }

    async def start(self, api):
        raise ValueError("Kaboom on start")

    async def stop(self):
        pass


class MinimalPlugin:
    """Plugin with no capabilities at all."""

    PLUGIN_INFO = {
        "id": "minimal",
        "name": "Minimal Plugin",
        "version": "0.1.0",
        "author": "Test",
        "description": "Does nothing.",
        "category": "utility",
        "license": "MIT",
        "capabilities": [],
    }

    async def start(self, api):
        self.api = api

    async def stop(self):
        pass


# ──── Fixtures ────


@pytest.fixture
def state():
    return StateStore()


@pytest.fixture
def events():
    return EventBus()


@pytest.fixture
def wired(state, events):
    state.set_event_bus(events)
    return state, events


@pytest.fixture
def mock_macros():
    m = MagicMock()
    m.execute = AsyncMock()
    return m


@pytest.fixture
def mock_devices():
    d = MagicMock()
    d.send_command = AsyncMock(return_value={"status": "ok"})
    return d


@pytest.fixture
def registry():
    return PluginRegistry("lifecycle_test")


@pytest.fixture
def loader(wired, mock_macros, mock_devices):
    state, events = wired
    return PluginLoader(state, events, mock_macros, mock_devices)


@pytest.fixture(autouse=True)
def clean_plugin_registry():
    """Ensure the global plugin class registry is clean for each test."""
    saved = dict(_PLUGIN_CLASS_REGISTRY)
    with _REGISTRY_LOCK:
        _PLUGIN_CLASS_REGISTRY.clear()
    yield
    with _REGISTRY_LOCK:
        _PLUGIN_CLASS_REGISTRY.clear()
        _PLUGIN_CLASS_REGISTRY.update(saved)


def _make_api(
    plugin_id,
    capabilities,
    state_store,
    event_bus,
    mock_macros,
    mock_devices,
    config=None,
    failure_reporter=None,
    success_reporter=None,
):
    """Helper to build a PluginAPI with a fresh PluginRegistry."""
    reg = PluginRegistry(plugin_id)
    return PluginAPI(
        plugin_id=plugin_id,
        capabilities=capabilities,
        config=config or {},
        registry=reg,
        state_store=state_store,
        event_bus=event_bus,
        macro_engine=mock_macros,
        device_manager=mock_devices,
        platform_id="test_platform",
        failure_reporter=failure_reporter,
        success_reporter=success_reporter,
    ), reg


# ═══════════════════════════════════════════════════════════
#  1. Manifest Validation
# ═══════════════════════════════════════════════════════════


class TestManifestValidation:
    """Tests for PluginLoader.validate_manifest."""

    def test_valid_manifest_passes(self, loader):
        valid, error = loader.validate_manifest(ValidPlugin)
        assert valid is True
        assert error == ""

    def test_missing_id_field(self, loader):
        class NoId:
            PLUGIN_INFO = {
                "name": "No ID",
                "version": "1.0.0",
                "author": "X",
                "description": "No id.",
                "category": "utility",
                "license": "MIT",
            }

        valid, error = loader.validate_manifest(NoId)
        assert valid is False
        assert "Missing required fields" in error
        assert "id" in error

    def test_missing_name_field(self, loader):
        class NoName:
            PLUGIN_INFO = {
                "id": "no_name",
                "version": "1.0.0",
                "author": "X",
                "description": "No name.",
                "category": "utility",
                "license": "MIT",
            }

        valid, error = loader.validate_manifest(NoName)
        assert valid is False
        assert "name" in error

    def test_missing_version_field(self, loader):
        class NoVersion:
            PLUGIN_INFO = {
                "id": "no_ver",
                "name": "No Version",
                "author": "X",
                "description": "No version.",
                "category": "utility",
                "license": "MIT",
            }

        valid, error = loader.validate_manifest(NoVersion)
        assert valid is False
        assert "version" in error

    def test_missing_author_field(self, loader):
        class NoAuthor:
            PLUGIN_INFO = {
                "id": "no_auth",
                "name": "No Author",
                "version": "1.0.0",
                "description": "No author.",
                "category": "utility",
                "license": "MIT",
            }

        valid, error = loader.validate_manifest(NoAuthor)
        assert valid is False
        assert "author" in error

    def test_missing_description_field(self, loader):
        class NoDesc:
            PLUGIN_INFO = {
                "id": "no_desc",
                "name": "No Desc",
                "version": "1.0.0",
                "author": "X",
                "category": "utility",
                "license": "MIT",
            }

        valid, error = loader.validate_manifest(NoDesc)
        assert valid is False
        assert "description" in error

    def test_missing_category_field(self, loader):
        class NoCat:
            PLUGIN_INFO = {
                "id": "no_cat",
                "name": "No Category",
                "version": "1.0.0",
                "author": "X",
                "description": "No category.",
                "license": "MIT",
            }

        valid, error = loader.validate_manifest(NoCat)
        assert valid is False
        assert "category" in error

    def test_missing_license_field(self, loader):
        class NoLic:
            PLUGIN_INFO = {
                "id": "no_lic",
                "name": "No License",
                "version": "1.0.0",
                "author": "X",
                "description": "No license.",
                "category": "utility",
            }

        valid, error = loader.validate_manifest(NoLic)
        assert valid is False
        assert "license" in error

    def test_missing_multiple_fields(self, loader):
        class Sparse:
            PLUGIN_INFO = {"id": "sparse"}

        valid, error = loader.validate_manifest(Sparse)
        assert valid is False
        assert "Missing required fields" in error

    def test_no_plugin_info_at_all(self, loader):
        class Empty:
            pass

        valid, error = loader.validate_manifest(Empty)
        assert valid is False
        assert "Missing or invalid PLUGIN_INFO" in error

    def test_plugin_info_not_dict(self, loader):
        class BadType:
            PLUGIN_INFO = "not a dict"

        valid, error = loader.validate_manifest(BadType)
        assert valid is False
        assert "Missing or invalid PLUGIN_INFO" in error

    # ── License checks ──

    def test_gpl_license_rejected(self, loader):
        class GplPlugin:
            PLUGIN_INFO = {
                "id": "gpl",
                "name": "GPL Plugin",
                "version": "1.0.0",
                "author": "X",
                "description": "GPL.",
                "category": "utility",
                "license": "GPL-3.0",
            }

        valid, error = loader.validate_manifest(GplPlugin)
        assert valid is False
        assert "not MIT-compatible" in error

    def test_lgpl_license_rejected(self, loader):
        class LgplPlugin:
            PLUGIN_INFO = {
                "id": "lgpl",
                "name": "LGPL",
                "version": "1.0.0",
                "author": "X",
                "description": "LGPL.",
                "category": "utility",
                "license": "LGPL-2.1",
            }

        valid, error = loader.validate_manifest(LgplPlugin)
        assert valid is False
        assert "not MIT-compatible" in error

    def test_agpl_license_rejected(self, loader):
        class AgplPlugin:
            PLUGIN_INFO = {
                "id": "agpl",
                "name": "AGPL",
                "version": "1.0.0",
                "author": "X",
                "description": "AGPL.",
                "category": "utility",
                "license": "AGPL-3.0",
            }

        valid, error = loader.validate_manifest(AgplPlugin)
        assert valid is False
        assert "not MIT-compatible" in error

    def test_mit_license_accepted(self, loader):
        valid, _ = loader.validate_manifest(ValidPlugin)
        assert valid is True

    def test_apache_license_accepted(self, loader):
        class Apache:
            PLUGIN_INFO = {
                "id": "apache",
                "name": "Apache",
                "version": "1.0.0",
                "author": "X",
                "description": "Apache 2.",
                "category": "utility",
                "license": "Apache-2.0",
            }

        valid, error = loader.validate_manifest(Apache)
        assert valid is True
        assert error == ""

    def test_bsd3_license_accepted(self, loader):
        class Bsd3:
            PLUGIN_INFO = {
                "id": "bsd3",
                "name": "BSD3",
                "version": "1.0.0",
                "author": "X",
                "description": "BSD-3.",
                "category": "utility",
                "license": "BSD-3-Clause",
            }

        valid, _ = loader.validate_manifest(Bsd3)
        assert valid is True

    def test_isc_license_accepted(self, loader):
        class Isc:
            PLUGIN_INFO = {
                "id": "isc",
                "name": "ISC",
                "version": "1.0.0",
                "author": "X",
                "description": "ISC.",
                "category": "utility",
                "license": "ISC",
            }

        valid, _ = loader.validate_manifest(Isc)
        assert valid is True

    def test_license_check_is_case_insensitive(self, loader):
        class MixedCase:
            PLUGIN_INFO = {
                "id": "mixcase",
                "name": "Mixed",
                "version": "1.0.0",
                "author": "X",
                "description": "Mixed case MIT.",
                "category": "utility",
                "license": "mIt",
            }

        valid, _ = loader.validate_manifest(MixedCase)
        assert valid is True

    # ── Category checks ──

    def test_invalid_category_rejected(self, loader):
        class BadCat:
            PLUGIN_INFO = {
                "id": "badcat",
                "name": "Bad Cat",
                "version": "1.0.0",
                "author": "X",
                "description": "Invalid category.",
                "category": "teleporter",
                "license": "MIT",
            }

        valid, error = loader.validate_manifest(BadCat)
        assert valid is False
        assert "Invalid category" in error
        assert "teleporter" in error

    def test_control_surface_category_valid(self, loader):
        class Surface:
            PLUGIN_INFO = {
                "id": "surface",
                "name": "Surface",
                "version": "1.0.0",
                "author": "X",
                "description": "Control surface.",
                "category": "control_surface",
                "license": "MIT",
            }

        valid, _ = loader.validate_manifest(Surface)
        assert valid is True

    def test_integration_category_valid(self, loader):
        class Integration:
            PLUGIN_INFO = {
                "id": "integ",
                "name": "Integration",
                "version": "1.0.0",
                "author": "X",
                "description": "Integration.",
                "category": "integration",
                "license": "MIT",
            }

        valid, _ = loader.validate_manifest(Integration)
        assert valid is True

    def test_sensor_category_valid(self, loader):
        class Sensor:
            PLUGIN_INFO = {
                "id": "sensor",
                "name": "Sensor",
                "version": "1.0.0",
                "author": "X",
                "description": "Sensor.",
                "category": "sensor",
                "license": "MIT",
            }

        valid, _ = loader.validate_manifest(Sensor)
        assert valid is True

    def test_utility_category_valid(self, loader):
        valid, _ = loader.validate_manifest(ValidPlugin)
        assert valid is True

    # ── Invalid capabilities ──

    def test_unknown_capability_rejected(self, loader):
        class BadCap:
            PLUGIN_INFO = {
                "id": "badcap",
                "name": "BadCap",
                "version": "1.0.0",
                "author": "X",
                "description": "Unknown cap.",
                "category": "utility",
                "license": "MIT",
                "capabilities": ["fly", "teleport"],
            }

        valid, error = loader.validate_manifest(BadCap)
        assert valid is False
        assert "Unknown capabilities" in error

    def test_invalid_config_schema_type_rejected(self, loader):
        class BadSchema:
            PLUGIN_INFO = {
                "id": "badschema",
                "name": "BadSchema",
                "version": "1.0.0",
                "author": "X",
                "description": "Bad schema.",
                "category": "utility",
                "license": "MIT",
            }
            CONFIG_SCHEMA = "not a dict"

        valid, error = loader.validate_manifest(BadSchema)
        assert valid is False
        assert "CONFIG_SCHEMA must be a dict" in error


# ═══════════════════════════════════════════════════════════
#  2. PluginAPI Namespace Isolation
# ═══════════════════════════════════════════════════════════


class TestPluginAPINamespaceIsolation:
    """Tests for state key auto-prefixing, event name auto-prefixing,
    and capability enforcement."""

    # ── State key auto-prefixing ──

    @pytest.mark.asyncio
    async def test_state_set_bare_key_gets_prefixed(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, _reg = _make_api(
            "myplug",
            ["state_write"],
            state, events, mock_macros, mock_devices,
        )
        await api.state_set("volume", 75)
        assert state.get("plugin.myplug.volume") == 75

    @pytest.mark.asyncio
    async def test_state_set_already_prefixed_key_not_double_prefixed(
        self, wired, mock_macros, mock_devices
    ):
        state, events = wired
        api, _reg = _make_api(
            "myplug",
            ["state_write"],
            state, events, mock_macros, mock_devices,
        )
        await api.state_set("plugin.myplug.volume", 50)
        # Should NOT be plugin.myplug.plugin.myplug.volume
        assert state.get("plugin.myplug.volume") == 50
        assert state.get("plugin.myplug.plugin.myplug.volume") is None

    @pytest.mark.asyncio
    async def test_state_set_tracks_key_in_registry(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, reg = _make_api(
            "tracker",
            ["state_write"],
            state, events, mock_macros, mock_devices,
        )
        await api.state_set("count", 10)
        assert "plugin.tracker.count" in reg.state_keys_set

    @pytest.mark.asyncio
    async def test_state_set_rejects_nested_objects(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, _reg = _make_api(
            "nested",
            ["state_write"],
            state, events, mock_macros, mock_devices,
        )
        with pytest.raises(PluginPermissionError, match="flat primitives"):
            await api.state_set("data", {"key": "value"})

    @pytest.mark.asyncio
    async def test_state_set_rejects_list_values(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, _reg = _make_api(
            "listval",
            ["state_write"],
            state, events, mock_macros, mock_devices,
        )
        with pytest.raises(PluginPermissionError, match="flat primitives"):
            await api.state_set("items", [1, 2, 3])

    @pytest.mark.asyncio
    async def test_state_set_accepts_none(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, _reg = _make_api(
            "noneval",
            ["state_write"],
            state, events, mock_macros, mock_devices,
        )
        # None is a valid flat primitive
        await api.state_set("cleared", None)
        assert state.get("plugin.noneval.cleared") is None

    @pytest.mark.asyncio
    async def test_state_set_accepts_bool(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, _reg = _make_api(
            "boolval",
            ["state_write"],
            state, events, mock_macros, mock_devices,
        )
        await api.state_set("active", True)
        assert state.get("plugin.boolval.active") is True

    @pytest.mark.asyncio
    async def test_variable_set_writes_to_var_namespace(self, wired, mock_macros, mock_devices):
        """variable_set writes to var.<id> when variable_write is declared."""
        state, events = wired
        api, _reg = _make_api(
            "varwriter",
            ["variable_write"],
            state, events, mock_macros, mock_devices,
        )
        await api.variable_set("room_mode", "presentation")
        assert state.get("var.room_mode") == "presentation"

    @pytest.mark.asyncio
    async def test_variable_set_rejects_non_primitives(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, _reg = _make_api(
            "varwriter",
            ["variable_write"],
            state, events, mock_macros, mock_devices,
        )
        with pytest.raises(PluginPermissionError, match="flat primitives"):
            await api.variable_set("complex", {"a": 1})

    @pytest.mark.asyncio
    async def test_variable_set_requires_variable_write(self, wired, mock_macros, mock_devices):
        """variable_set requires variable_write — state_write alone is insufficient."""
        state, events = wired
        api, _reg = _make_api(
            "stateonly",
            ["state_write"],
            state, events, mock_macros, mock_devices,
        )
        with pytest.raises(PluginPermissionError, match="variable_write"):
            await api.variable_set("room_mode", "presentation")
        assert state.get("var.room_mode") is None

    @pytest.mark.asyncio
    async def test_variable_write_does_not_grant_state_set(self, wired, mock_macros, mock_devices):
        """variable_write and state_write are independent — variable_write alone
        does not let a plugin set keys in its own plugin.<id>.* namespace."""
        state, events = wired
        api, _reg = _make_api(
            "varonly",
            ["variable_write"],
            state, events, mock_macros, mock_devices,
        )
        with pytest.raises(PluginPermissionError, match="state_write"):
            await api.state_set("status", "running")

    @pytest.mark.asyncio
    async def test_plugin_with_both_capabilities_can_use_both(
        self, wired, mock_macros, mock_devices
    ):
        """A plugin granted both capabilities can use both APIs."""
        state, events = wired
        api, _reg = _make_api(
            "both",
            ["state_write", "variable_write"],
            state, events, mock_macros, mock_devices,
        )
        await api.state_set("status", "running")
        await api.variable_set("room_mode", "active")
        assert state.get("plugin.both.status") == "running"
        assert state.get("var.room_mode") == "active"

    # ── Event name auto-prefixing ──

    @pytest.mark.asyncio
    async def test_event_emit_auto_prefixed(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, _reg = _make_api(
            "evtplug",
            ["event_emit"],
            state, events, mock_macros, mock_devices,
        )
        received = []
        events.on("plugin.evtplug.button.pressed", lambda e, p: received.append(e))

        await api.event_emit("button.pressed", {"button_id": "btn1"})
        assert len(received) == 1
        assert received[0] == "plugin.evtplug.button.pressed"

    @pytest.mark.asyncio
    async def test_event_emit_prefix_includes_plugin_id(self, wired, mock_macros, mock_devices):
        """Two plugins emitting the same event name produce different full names."""
        state, events = wired
        api_a, _ = _make_api("plug_a", ["event_emit"], state, events, mock_macros, mock_devices)
        api_b, _ = _make_api("plug_b", ["event_emit"], state, events, mock_macros, mock_devices)

        received = []
        events.on("plugin.*", lambda e, p: received.append(e))

        await api_a.event_emit("ping")
        await api_b.event_emit("ping")

        assert "plugin.plug_a.ping" in received
        assert "plugin.plug_b.ping" in received

    @pytest.mark.asyncio
    async def test_event_subscribe_can_listen_to_any_event(
        self, wired, mock_macros, mock_devices
    ):
        """Plugins can subscribe to events outside their namespace."""
        state, events = wired
        api, _reg = _make_api(
            "listener",
            ["event_subscribe"],
            state, events, mock_macros, mock_devices,
        )
        received = []

        async def handler(event_name, payload):
            received.append(event_name)

        await api.event_subscribe("device.connected.*", handler)
        await events.emit("device.connected.proj1")
        assert len(received) == 1
        assert received[0] == "device.connected.proj1"

    @pytest.mark.asyncio
    async def test_event_subscribe_tracks_in_registry(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, reg = _make_api(
            "trackevt",
            ["event_subscribe"],
            state, events, mock_macros, mock_devices,
        )
        sub_id = await api.event_subscribe("test.*", lambda e, p: None)
        assert sub_id in reg.event_subscriptions

    # ── Capability enforcement ──

    @pytest.mark.asyncio
    async def test_state_read_without_capability_raises(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, _reg = _make_api("noperm", [], state, events, mock_macros, mock_devices)
        with pytest.raises(PluginPermissionError, match="state_read"):
            await api.state_get("var.x")

    @pytest.mark.asyncio
    async def test_state_write_without_capability_raises(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, _reg = _make_api(
            "noperm", ["state_read"], state, events, mock_macros, mock_devices
        )
        with pytest.raises(PluginPermissionError, match="state_write"):
            await api.state_set("key", "val")

    @pytest.mark.asyncio
    async def test_event_emit_without_capability_raises(self, wired, mock_macros, mock_devices):
        state, events = wired
        api, _reg = _make_api("noperm", [], state, events, mock_macros, mock_devices)
        with pytest.raises(PluginPermissionError, match="event_emit"):
            await api.event_emit("test.event")

    @pytest.mark.asyncio
    async def test_event_subscribe_without_capability_raises(
        self, wired, mock_macros, mock_devices
    ):
        state, events = wired
        api, _reg = _make_api("noperm", [], state, events, mock_macros, mock_devices)
        with pytest.raises(PluginPermissionError, match="event_subscribe"):
            await api.event_subscribe("test.*", lambda e, p: None)

    @pytest.mark.asyncio
    async def test_macro_execute_without_capability_raises(
        self, wired, mock_macros, mock_devices
    ):
        state, events = wired
        api, _reg = _make_api("noperm", [], state, events, mock_macros, mock_devices)
        with pytest.raises(PluginPermissionError, match="macro_execute"):
            await api.macro_execute("some_macro")

    @pytest.mark.asyncio
    async def test_device_command_without_capability_raises(
        self, wired, mock_macros, mock_devices
    ):
        state, events = wired
        api, _reg = _make_api("noperm", [], state, events, mock_macros, mock_devices)
        with pytest.raises(PluginPermissionError, match="device_command"):
            await api.device_command("dev1", "power_on")

    @pytest.mark.asyncio
    async def test_permission_error_lists_declared_capabilities(
        self, wired, mock_macros, mock_devices
    ):
        state, events = wired
        api, _reg = _make_api(
            "partial", ["state_read"], state, events, mock_macros, mock_devices
        )
        with pytest.raises(PluginPermissionError, match="state_read") as exc_info:
            await api.state_set("x", 1)
        # The error message should mention what was declared
        assert "state_read" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_variable_set_requires_variable_write_capability(
        self, wired, mock_macros, mock_devices
    ):
        state, events = wired
        api, _reg = _make_api(
            "noperm", ["state_read"], state, events, mock_macros, mock_devices
        )
        with pytest.raises(PluginPermissionError, match="variable_write"):
            await api.variable_set("room_mode", "off")


# ═══════════════════════════════════════════════════════════
#  3. PluginRegistry Cleanup
# ═══════════════════════════════════════════════════════════


class TestPluginRegistryCleanup:
    """Tests for PluginRegistry tracking and cleanup."""

    def test_track_state_subscription(self, registry):
        registry.track_state_subscription("sub_abc")
        assert "sub_abc" in registry.state_subscriptions

    def test_track_multiple_state_subscriptions(self, registry):
        registry.track_state_subscription("sub_1")
        registry.track_state_subscription("sub_2")
        assert len(registry.state_subscriptions) == 2

    def test_track_event_subscription(self, registry):
        registry.track_event_subscription("evt_xyz")
        assert "evt_xyz" in registry.event_subscriptions

    def test_track_state_key(self, registry):
        registry.track_state_key("plugin.lifecycle_test.foo")
        assert "plugin.lifecycle_test.foo" in registry.state_keys_set

    def test_track_state_key_deduplicates(self, registry):
        registry.track_state_key("plugin.lifecycle_test.foo")
        registry.track_state_key("plugin.lifecycle_test.foo")
        assert len(registry.state_keys_set) == 1

    def test_track_task(self, registry):
        task = MagicMock(spec=asyncio.Task)
        registry.track_task(task)
        assert task in registry.managed_tasks

    def test_untrack_task(self, registry):
        task = MagicMock(spec=asyncio.Task)
        registry.track_task(task)
        registry.untrack_task(task)
        assert task not in registry.managed_tasks

    def test_untrack_nonexistent_task_no_error(self, registry):
        task = MagicMock(spec=asyncio.Task)
        # Should not raise
        registry.untrack_task(task)

    def test_track_periodic_task(self, registry):
        registry.track_periodic_task("periodic_abc")
        assert "periodic_abc" in registry.periodic_task_ids

    @pytest.mark.asyncio
    async def test_cleanup_removes_state_subscriptions(self, wired, registry):
        state, events = wired
        sub_id = state.subscribe("var.*", lambda k, o, n, s: None)
        registry.track_state_subscription(sub_id)

        await registry.cleanup(state, events)
        assert len(registry.state_subscriptions) == 0

    @pytest.mark.asyncio
    async def test_cleanup_removes_event_subscriptions(self, wired, registry):
        state, events = wired
        handler_id = events.on("device.*", lambda e, p: None)
        registry.track_event_subscription(handler_id)

        await registry.cleanup(state, events)
        assert len(registry.event_subscriptions) == 0
        # Handler should no longer fire
        received = []
        events.on("device.connected.x", lambda e, p: received.append(e))
        await events.emit("device.connected.x")
        # Only our new handler fires, not the removed one
        assert len(received) == 1

    @pytest.mark.asyncio
    async def test_cleanup_deletes_state_keys(self, wired, registry):
        state, events = wired
        state.set("plugin.lifecycle_test.counter", 42, source="test")
        registry.track_state_key("plugin.lifecycle_test.counter")

        await registry.cleanup(state, events)
        assert state.get("plugin.lifecycle_test.counter") is None
        assert len(registry.state_keys_set) == 0

    @pytest.mark.asyncio
    async def test_cleanup_cancels_tasks(self, wired, registry):
        state, events = wired

        task = asyncio.create_task(asyncio.sleep(300))
        registry.track_task(task)

        await registry.cleanup(state, events)
        assert len(registry.managed_tasks) == 0
        # Task should be cancelled after cleanup
        assert task.done()
        assert task.cancelled()

    @pytest.mark.asyncio
    async def test_cleanup_clears_periodic_task_ids(self, wired, registry):
        state, events = wired
        registry.track_periodic_task("periodic_1")
        registry.track_periodic_task("periodic_2")

        await registry.cleanup(state, events)
        assert len(registry.periodic_task_ids) == 0

    @pytest.mark.asyncio
    async def test_cleanup_handles_already_done_tasks(self, wired, registry):
        """cleanup should not error if a task already finished."""
        state, events = wired

        async def instant():
            return

        task = asyncio.create_task(instant())
        await task  # Let it finish
        registry.track_task(task)

        # Should not raise
        await registry.cleanup(state, events)
        assert len(registry.managed_tasks) == 0

    @pytest.mark.asyncio
    async def test_cleanup_handles_missing_state_key(self, wired, registry):
        """cleanup should not error if a tracked state key was already removed."""
        state, events = wired
        registry.track_state_key("plugin.lifecycle_test.gone")
        # Key never existed in state

        # Should not raise
        await registry.cleanup(state, events)
        assert len(registry.state_keys_set) == 0

    @pytest.mark.asyncio
    async def test_full_cleanup_scenario(self, wired):
        """End-to-end: register state sub, event handler, state keys,
        task, and periodic ID, then clean all up."""
        state, events = wired
        reg = PluginRegistry("full_cleanup")

        # State subscription
        sub_id = state.subscribe("plugin.full_cleanup.*", lambda k, o, n, s: None)
        reg.track_state_subscription(sub_id)

        # Event subscription
        handler_id = events.on("test.event", lambda e, p: None)
        reg.track_event_subscription(handler_id)

        # State key
        state.set("plugin.full_cleanup.value", 100, source="test")
        reg.track_state_key("plugin.full_cleanup.value")

        # Background task
        async def bg():
            await asyncio.sleep(300)

        task = asyncio.create_task(bg())
        reg.track_task(task)

        # Periodic task ID
        reg.track_periodic_task("periodic_abc")

        await reg.cleanup(state, events)

        assert len(reg.state_subscriptions) == 0
        assert len(reg.event_subscriptions) == 0
        assert len(reg.state_keys_set) == 0
        assert len(reg.managed_tasks) == 0
        assert len(reg.periodic_task_ids) == 0
        assert state.get("plugin.full_cleanup.value") is None


# ═══════════════════════════════════════════════════════════
#  4. Error Isolation
# ═══════════════════════════════════════════════════════════


class TestErrorIsolation:
    """Tests for plugin start failure status and callback failure tracking."""

    @pytest.mark.asyncio
    async def test_start_failure_sets_error_status(self, loader):
        register_plugin_class(FailingStartPlugin)
        success = await loader.start_plugin("failing_start")
        assert success is False
        assert loader.get_plugin_status("failing_start") == "error"
        assert "failing_start" not in loader._instances

    @pytest.mark.asyncio
    async def test_start_failure_records_error_message(self, loader):
        register_plugin_class(FailingStartPlugin)
        await loader.start_plugin("failing_start")
        error_msg = loader._errors.get("failing_start", "")
        assert "Kaboom on start" in error_msg

    @pytest.mark.asyncio
    async def test_start_failure_emits_plugin_error_event(self, loader, wired):
        _, events = wired
        register_plugin_class(FailingStartPlugin)

        received = []
        events.on("plugin.error", lambda e, p: received.append(p))

        await loader.start_plugin("failing_start")
        assert len(received) == 1
        assert received[0]["plugin_id"] == "failing_start"
        assert "Kaboom on start" in received[0]["error"]

    @pytest.mark.asyncio
    async def test_start_failure_cleans_up_partial_registrations(self, loader, wired):
        """If start() fails mid-way, any state keys or subscriptions set
        during start() should be cleaned up."""
        state, events = wired

        class PartialFailPlugin:
            PLUGIN_INFO = {
                "id": "partial_fail",
                "name": "Partial Fail",
                "version": "0.1.0",
                "author": "X",
                "description": "Sets state then fails.",
                "category": "utility",
                "license": "MIT",
                "capabilities": ["state_write"],
            }

            async def start(self, api):
                await api.state_set("before_crash", "yes")
                raise RuntimeError("mid-start crash")

            async def stop(self):
                pass

        register_plugin_class(PartialFailPlugin)
        await loader.start_plugin("partial_fail")

        # The state key should have been cleaned up
        assert state.get("plugin.partial_fail.before_crash") is None

    @pytest.mark.asyncio
    async def test_failed_plugin_does_not_block_others(self, loader):
        register_plugin_class(FailingStartPlugin)
        register_plugin_class(ValidPlugin)

        config = {
            "failing_start": {"enabled": True, "config": {}},
            "valid_plugin": {"enabled": True, "config": {}},
        }
        await loader.start_plugins(config)

        assert loader.get_plugin_status("failing_start") == "error"
        assert loader.get_plugin_status("valid_plugin") == "running"

    @pytest.mark.asyncio
    async def test_callback_failure_tracked(self, wired, mock_macros, mock_devices):
        """failure_reporter should be called when a state callback raises."""
        state, events = wired
        failures = []

        api, _reg = _make_api(
            "cbfail",
            ["state_read", "state_write"],
            state, events, mock_macros, mock_devices,
            failure_reporter=lambda: failures.append(1),
        )

        async def bad_callback(key, value, old_value):
            raise RuntimeError("callback error")

        await api.state_subscribe("var.*", bad_callback)
        state.set("var.test_trigger", "boom", source="test")
        await asyncio.sleep(0.1)

        assert len(failures) == 1

    @pytest.mark.asyncio
    async def test_callback_success_resets_failure_count(self, wired, mock_macros, mock_devices):
        """success_reporter should be called when a callback succeeds."""
        state, events = wired
        successes = []

        api, _reg = _make_api(
            "cbsuccess",
            ["state_read"],
            state, events, mock_macros, mock_devices,
            success_reporter=lambda: successes.append(1),
        )

        async def good_callback(key, value, old_value):
            pass

        await api.state_subscribe("var.*", good_callback)
        state.set("var.happy", 1, source="test")
        await asyncio.sleep(0.1)

        assert len(successes) == 1

    @pytest.mark.asyncio
    async def test_event_callback_failure_tracked(self, wired, mock_macros, mock_devices):
        """failure_reporter should fire when an event callback raises."""
        state, events = wired
        failures = []

        api, _reg = _make_api(
            "evtfail",
            ["event_subscribe"],
            state, events, mock_macros, mock_devices,
            failure_reporter=lambda: failures.append(1),
        )

        async def bad_handler(event_name, payload):
            raise RuntimeError("event callback error")

        await api.event_subscribe("test.*", bad_handler)
        await events.emit("test.boom")
        # The gather in EventBus.emit waits for handlers, but the error is
        # caught inside the wrapper so we just need a brief yield
        await asyncio.sleep(0.05)

        assert len(failures) == 1

    @pytest.mark.asyncio
    async def test_event_callback_success_reported(self, wired, mock_macros, mock_devices):
        state, events = wired
        successes = []

        api, _reg = _make_api(
            "evtok",
            ["event_subscribe"],
            state, events, mock_macros, mock_devices,
            success_reporter=lambda: successes.append(1),
        )

        async def good_handler(event_name, payload):
            pass

        await api.event_subscribe("test.*", good_handler)
        await events.emit("test.ok")
        await asyncio.sleep(0.05)

        assert len(successes) == 1

    @pytest.mark.asyncio
    async def test_auto_disable_after_max_callback_failures(self, loader, wired):
        """A plugin that exceeds MAX_CALLBACK_FAILURES consecutive callback
        failures should be auto-disabled."""
        state, events = wired

        class FragilePlugin:
            PLUGIN_INFO = {
                "id": "fragile",
                "name": "Fragile Plugin",
                "version": "0.1.0",
                "author": "X",
                "description": "Breaks on callbacks.",
                "category": "utility",
                "license": "MIT",
                "capabilities": ["state_read"],
            }

            async def start(self, api):
                self.api = api

                async def always_fail(key, value, old_value):
                    raise RuntimeError("always fails")

                await api.state_subscribe("var.*", always_fail)

            async def stop(self):
                pass

        register_plugin_class(FragilePlugin)
        await loader.start_plugin("fragile")
        assert loader.is_running("fragile")

        # Trigger callbacks beyond the threshold
        for i in range(MAX_CALLBACK_FAILURES + 2):
            state.set("var.trigger", i, source="test")
            # Let the async callback and auto-disable task run
            await asyncio.sleep(0.05)

        # Give a little extra time for the auto-disable task to complete
        await asyncio.sleep(0.15)

        assert not loader.is_running("fragile")
        assert loader.get_plugin_status("fragile") == "error"
        assert "Auto-disabled" in loader._errors.get("fragile", "")

    @pytest.mark.asyncio
    async def test_health_check_for_error_plugin(self, loader):
        register_plugin_class(FailingStartPlugin)
        await loader.start_plugin("failing_start")

        health = await loader.get_health("failing_start")
        assert health["status"] == "error"

    @pytest.mark.asyncio
    async def test_health_check_for_unknown_plugin(self, loader):
        health = await loader.get_health("nonexistent")
        assert health["status"] == "unknown"

    @pytest.mark.asyncio
    async def test_successful_start_clears_previous_error(self, loader):
        """If a plugin previously had an error but is restarted successfully,
        the error state should be cleared."""
        register_plugin_class(ValidPlugin)

        # Manually inject an error state
        loader._status["valid_plugin"] = "error"
        loader._errors["valid_plugin"] = "Previous error"

        success = await loader.start_plugin("valid_plugin")
        assert success is True
        assert loader.get_plugin_status("valid_plugin") == "running"
        assert "valid_plugin" not in loader._errors


# ═══════════════════════════════════════════════════════════
#  5. EXTENSIONS Validation
# ═══════════════════════════════════════════════════════════


def _valid_info(plugin_id="extplug", **extra):
    info = {
        "id": plugin_id,
        "name": "Ext Plugin",
        "version": "1.0.0",
        "author": "X",
        "description": "Has extensions.",
        "category": "utility",
        "license": "MIT",
    }
    info.update(extra)
    return info


class TestExtensionsValidation:
    """validate_extensions: shape + per-type id field + within-plugin dedup."""

    def test_non_dict_rejected(self):
        ok, err = validate_extensions([], "p", object)
        assert ok is False
        assert "must be a dict" in err

    def test_unknown_type_rejected(self):
        ok, err = validate_extensions({"widgets": []}, "p", object)
        assert ok is False
        assert "unknown extension type" in err

    def test_type_value_must_be_list(self):
        ok, err = validate_extensions({"views": {"id": "x"}}, "p", object)
        assert ok is False
        assert "must be a list" in err

    def test_entry_must_be_dict(self):
        ok, err = validate_extensions({"views": ["nope"]}, "p", object)
        assert ok is False
        assert "must be a dict" in err

    def test_views_require_id(self):
        ok, err = validate_extensions({"views": [{"label": "X"}]}, "p", object)
        assert ok is False
        assert "missing 'id'" in err

    def test_panel_elements_require_type_field(self):
        # panel_elements are keyed by `type`, not `id`.
        ok, err = validate_extensions(
            {"panel_elements": [{"label": "X"}]}, "p", object
        )
        assert ok is False
        assert "missing 'type'" in err

    def test_duplicate_id_within_plugin_rejected(self):
        ok, err = validate_extensions(
            {"views": [{"id": "dash"}, {"id": "dash"}]}, "p", object
        )
        assert ok is False
        assert "duplicate" in err

    def test_valid_extensions_pass(self):
        ok, err = validate_extensions(
            {
                "views": [{"id": "a"}, {"id": "b"}],
                "panel_elements": [{"type": "widget"}],
            },
            "p", object,
        )
        assert ok is True
        assert err == ""

    def test_validate_manifest_rejects_malformed_extensions(self, loader):
        class BadExt:
            PLUGIN_INFO = _valid_info("bad_ext")
            EXTENSIONS = []  # a list, not a dict — the A125 footgun

        valid, error = loader.validate_manifest(BadExt)
        assert valid is False
        assert "EXTENSIONS invalid" in error

    def test_validate_manifest_accepts_good_extensions(self, loader):
        class GoodExt:
            PLUGIN_INFO = _valid_info("good_ext")
            EXTENSIONS = {"views": [{"id": "v1", "label": "V1"}]}

        valid, error = loader.validate_manifest(GoodExt)
        assert valid is True


class TestGetAllExtensionsIsolation:
    """get_all_extensions: one bad plugin can't break the endpoint; it serves
    what the start accepts, and two plugins' entries of the same id both."""

    @pytest.mark.asyncio
    async def test_malformed_extensions_does_not_break_endpoint(self, loader):
        class GoodExtPlugin:
            PLUGIN_INFO = _valid_info("good_ext")
            EXTENSIONS = {"views": [{"id": "good_view", "label": "Good"}]}

            async def start(self, api):
                pass

            async def stop(self):
                pass

        register_plugin_class(GoodExtPlugin)
        await loader.start_plugin("good_ext")

        # A plugin that slipped a non-dict EXTENSIONS into a running instance
        # (e.g. mutated after load) must not blank the endpoint for everyone.
        class RogueExtPlugin:
            PLUGIN_INFO = _valid_info("rogue")
            EXTENSIONS = "not a dict"

        loader._instances["rogue"] = RogueExtPlugin()

        result = loader.get_all_extensions()
        view_ids = [v["id"] for v in result["views"]]
        assert "good_view" in view_ids

    @pytest.mark.asyncio
    async def test_a_declaration_changed_after_start_is_judged_again(self, loader):
        class MixedExtPlugin:
            PLUGIN_INFO = _valid_info("mixed")

            async def start(self, api):
                pass

            async def stop(self):
                pass

        register_plugin_class(MixedExtPlugin)
        await loader.start_plugin("mixed")
        # Changed after the start's check: the serve asks the start's rule
        # again, and serves none of a declaration it refuses.
        MixedExtPlugin.EXTENSIONS = {
            "views": [{"id": "ok"}, "garbage", {"id": "ok2"}]
        }

        result = loader.get_all_extensions()
        assert result["views"] == []

    @pytest.mark.asyncio
    async def test_the_same_id_in_two_plugins_is_served_for_both(self, loader):
        class PluginA:
            PLUGIN_INFO = _valid_info("plug_a")
            EXTENSIONS = {"views": [{"id": "dash", "label": "A dash"}]}

            async def start(self, api):
                pass

            async def stop(self):
                pass

        class PluginB:
            PLUGIN_INFO = _valid_info("plug_b")
            EXTENSIONS = {"views": [{"id": "dash", "label": "B dash"}]}

            async def start(self, api):
                pass

            async def stop(self):
                pass

        register_plugin_class(PluginA)
        register_plugin_class(PluginB)
        await loader.start_plugin("plug_a")
        await loader.start_plugin("plug_b")

        result = loader.get_all_extensions()
        dash_views = [(v["plugin_id"], v["label"]) for v in result["views"] if v["id"] == "dash"]
        assert dash_views == [("plug_a", "A dash"), ("plug_b", "B dash")]


# ═══════════════════════════════════════════════════════════
#  6. Lifecycle-Hook Timeouts
# ═══════════════════════════════════════════════════════════


class TestLifecycleTimeouts:
    @pytest.mark.asyncio
    async def test_start_hook_timeout_fails_cleanly(self, loader, monkeypatch):
        monkeypatch.setattr("openavc.core.plugin_loader.PLUGIN_START_TIMEOUT", 0.05)

        class HangStart:
            PLUGIN_INFO = _valid_info("hang_start")

            async def start(self, api):
                await asyncio.sleep(10)

            async def stop(self):
                pass

        register_plugin_class(HangStart)
        success = await loader.start_plugin("hang_start")
        assert success is False
        assert loader.get_plugin_status("hang_start") == "error"
        assert "timed out" in loader._errors.get("hang_start", "")
        assert not loader.is_running("hang_start")

    @pytest.mark.asyncio
    async def test_stop_hook_timeout_still_tears_down(self, loader, monkeypatch):
        monkeypatch.setattr("openavc.core.plugin_loader.PLUGIN_STOP_TIMEOUT", 0.05)

        class HangStop:
            PLUGIN_INFO = _valid_info("hang_stop")

            async def start(self, api):
                pass

            async def stop(self):
                await asyncio.sleep(10)

        register_plugin_class(HangStop)
        await loader.start_plugin("hang_stop")
        assert loader.is_running("hang_stop")

        # Must return (not hang) and complete teardown despite the stuck stop().
        await asyncio.wait_for(loader.stop_plugin("hang_stop", "switched_off"), timeout=2.0)
        assert not loader.is_running("hang_stop")
        assert loader.get_plugin_status("hang_stop") == "stopped"

    @pytest.mark.asyncio
    async def test_health_check_timeout(self, loader, monkeypatch):
        monkeypatch.setattr("openavc.core.plugin_loader.PLUGIN_HEALTH_TIMEOUT", 0.05)

        class HangHealth:
            PLUGIN_INFO = _valid_info("hang_health")

            async def start(self, api):
                pass

            async def stop(self):
                pass

            async def health_check(self):
                await asyncio.sleep(10)

        register_plugin_class(HangHealth)
        await loader.start_plugin("hang_health")

        health = await asyncio.wait_for(
            loader.get_health("hang_health"), timeout=2.0
        )
        assert health["status"] == "error"
        assert "timed out" in health["message"]


# ═══════════════════════════════════════════════════════════
#  7. Lifecycle Concurrency: locks, epoch, config
# ═══════════════════════════════════════════════════════════


class _ConfigEchoPlugin:
    PLUGIN_INFO = _valid_info("cfg_echo")

    async def start(self, api):
        self.api = api

    async def stop(self):
        pass


class TestLifecycleConcurrency:
    @pytest.mark.asyncio
    async def test_already_running_different_config_restarts_to_apply(self, loader):
        register_plugin_class(_ConfigEchoPlugin)
        await loader.start_plugin("cfg_echo", {"a": 1})
        first = loader._instances["cfg_echo"]

        # A second start with a DIFFERENT config must apply it (not silently
        # drop it) — done by restarting the instance.
        await loader.start_plugin("cfg_echo", {"a": 2})
        second = loader._instances["cfg_echo"]
        assert second is not first
        assert loader.get_running_config("cfg_echo") == {"a": 2}

    @pytest.mark.asyncio
    async def test_already_running_same_config_is_noop(self, loader):
        register_plugin_class(_ConfigEchoPlugin)
        await loader.start_plugin("cfg_echo", {"a": 1})
        first = loader._instances["cfg_echo"]

        await loader.start_plugin("cfg_echo", {"a": 1})
        second = loader._instances["cfg_echo"]
        assert second is first  # no needless restart

    @pytest.mark.asyncio
    async def test_stale_auto_disable_does_not_kill_restarted_instance(self, loader):
        register_plugin_class(ValidPlugin)
        await loader.start_plugin("valid_plugin")
        stale_epoch = loader._instance_epoch["valid_plugin"]

        # Restart: the running instance is now a different epoch.
        await loader.stop_plugin("valid_plugin", "switched_off")
        await loader.start_plugin("valid_plugin")
        assert loader.is_running("valid_plugin")

        # A queued auto-disable from the OLD instance must no-op.
        await loader._auto_disable_plugin("valid_plugin", stale_epoch)
        assert loader.is_running("valid_plugin")
        assert loader.get_plugin_status("valid_plugin") == "running"

    @pytest.mark.asyncio
    async def test_auto_disable_scheduled_once_past_threshold(self, loader, monkeypatch):
        """Once the failure threshold is crossed, further failures don't
        each spawn a duplicate _auto_disable_plugin task."""
        state = loader._state
        calls = []

        async def fake_disable(pid, epoch):
            calls.append((pid, epoch))  # deliberately does NOT clear the guard

        monkeypatch.setattr(loader, "_auto_disable_plugin", fake_disable)

        class Fragile:
            PLUGIN_INFO = _valid_info("fragile2", capabilities=["state_read"])

            async def start(self, api):
                async def always_fail(key, value, old_value):
                    raise RuntimeError("always fails")

                await api.state_subscribe("var.*", always_fail)

            async def stop(self):
                pass

        register_plugin_class(Fragile)
        await loader.start_plugin("fragile2")

        for i in range(MAX_CALLBACK_FAILURES + 5):
            state.set("var.trigger", i, source="test")
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)

        assert len(calls) == 1

    async def test_auto_disable_task_strongly_referenced(self, loader, monkeypatch):
        """The spawned auto-disable task is held by the loader while pending
        (asyncio only weakly references tasks) and self-prunes when done."""
        state = loader._state
        release = asyncio.Event()

        async def slow_disable(pid, epoch):
            await release.wait()

        monkeypatch.setattr(loader, "_auto_disable_plugin", slow_disable)

        class Fragile3:
            PLUGIN_INFO = _valid_info("fragile3", capabilities=["state_read"])

            async def start(self, api):
                async def always_fail(key, value, old_value):
                    raise RuntimeError("always fails")

                await api.state_subscribe("var.*", always_fail)

            async def stop(self):
                pass

        register_plugin_class(Fragile3)
        await loader.start_plugin("fragile3")

        for i in range(MAX_CALLBACK_FAILURES + 2):
            state.set("var.trigger3", i, source="test")
            await asyncio.sleep(0.01)

        assert loader._auto_disable_tasks, (
            "in-flight auto-disable task must be strongly referenced"
        )
        release.set()
        await asyncio.sleep(0.05)
        assert not loader._auto_disable_tasks


# ═══════════════════════════════════════════════════════════
#  8. State-key hygiene & incompatible surfacing
# ═══════════════════════════════════════════════════════════


class _LinuxOnlyPlugin:
    PLUGIN_INFO = _valid_info("linux_only", platforms=["linux_arm64"])

    async def start(self, api):
        pass

    async def stop(self):
        pass


class TestStateKeyHygiene:
    @pytest.mark.asyncio
    async def test_missing_keys_deleted_not_set_none(self, loader):
        """Clearing missing state uses delete(), so no dead None-valued
        keys linger in the snapshot broadcast to panels."""
        loader._state.set("plugin.valid_plugin.missing", True)
        loader._state.set("plugin.valid_plugin.missing_reason", "x")
        register_plugin_class(ValidPlugin)

        await loader.start_plugin("valid_plugin")
        snap = loader._state.snapshot()
        assert "plugin.valid_plugin.missing" not in snap
        assert "plugin.valid_plugin.missing_reason" not in snap

    @pytest.mark.asyncio
    async def test_incompatible_and_auto_disabled_cleared_on_start(self, loader):
        """A successful start clears any stale incompatible/auto_disabled
        flag from a prior run."""
        loader._state.set("plugin.valid_plugin.incompatible", True)
        loader._state.set("plugin.valid_plugin.auto_disabled", True)
        register_plugin_class(ValidPlugin)

        await loader.start_plugin("valid_plugin")
        snap = loader._state.snapshot()
        assert "plugin.valid_plugin.incompatible" not in snap
        assert "plugin.valid_plugin.auto_disabled" not in snap

    @pytest.mark.asyncio
    async def test_manual_stop_clears_auto_disabled(self, loader):
        register_plugin_class(ValidPlugin)
        await loader.start_plugin("valid_plugin")
        loader._state.set("plugin.valid_plugin.auto_disabled", True)

        await loader.stop_plugin("valid_plugin", "switched_off")
        assert "plugin.valid_plugin.auto_disabled" not in loader._state.snapshot()

    def test_remove_tracking_clears_all_state_keys(self, loader):
        for suffix in ("incompatible", "auto_disabled", "missing", "missing_reason"):
            loader._state.set(f"plugin.ghost.{suffix}", True)
        loader._incompatible_plugins["ghost"] = {"plugin_id": "ghost"}
        loader._status["ghost"] = "incompatible"

        loader.remove_plugin_tracking("ghost")
        snap = loader._state.snapshot()
        assert not any(k.startswith("plugin.ghost.") for k in snap)
        assert "ghost" not in loader._incompatible_plugins
        assert "ghost" not in loader._status

    @pytest.mark.asyncio
    async def test_a_removed_plugin_keeps_one_lock_for_whoever_waits_on_it(self, loader):
        """A start already waiting held the old lock while the next start made
        a new one, and the two ran together."""
        lock = loader._get_lock("ghost")
        loader.remove_plugin_tracking("ghost")
        assert loader._get_lock("ghost") is lock

    @pytest.mark.asyncio
    async def test_incompatible_start_reports_incompatible_not_error(self, loader):
        """Enabling an incompatible plugin surfaces as 'incompatible'
        (its own banner), not a generic 'error' / 'Invalid manifest'."""
        loader._platform_id = "win_x64"
        register_plugin_class(_LinuxOnlyPlugin)

        success = await loader.start_plugin("linux_only")
        assert success is False
        assert loader.get_plugin_status("linux_only") == "incompatible"
        assert "linux_only" not in loader._errors
        assert loader._state.snapshot().get("plugin.linux_only.incompatible") is True

    @pytest.mark.asyncio
    async def test_list_plugins_surfaces_incompatible(self, loader):
        """An incompatible plugin shows up with status 'incompatible'
        and compatible=False so the IDE can render its distinct banner."""
        loader._platform_id = "win_x64"
        register_plugin_class(_LinuxOnlyPlugin)
        await loader.start_plugin("linux_only")

        entry = next(
            p for p in loader.list_plugins() if p["plugin_id"] == "linux_only"
        )
        assert entry["status"] == "incompatible"
        assert entry["compatible"] is False

    @pytest.mark.asyncio
    async def test_plugin_log_tasks_are_bounded(self, loader, monkeypatch):
        """A plugin logging in a tight loop can't spawn unbounded
        one-shot event tasks."""
        monkeypatch.setattr("openavc.core.plugin_loader.MAX_PENDING_LOG_EVENTS", 5)

        for i in range(50):
            loader._plugin_log("noisy", f"msg {i}")
        # Capped before the tasks even get a chance to run.
        assert len(loader._log_tasks) <= 5

        await asyncio.sleep(0.05)  # let the queued mirrors drain


# ═══════════════════════════════════════════════════════════
#  Orphaned-task reaping on stop
# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_stop_reaps_orphaned_plugin_named_tasks(loader):
    """A task named ``plugin.<id>.*`` that escaped registry tracking must
    not survive stop_plugin. An escaped periodic task keeps executing its
    action after the plugin is gone (a leaked hold-repeat once drove a
    volume macro 4x/second through stop, uninstall, and reinstall)."""
    register_plugin_class(ValidPlugin)
    await loader.start_plugin("valid_plugin")

    fired = []

    async def runaway():
        while True:
            fired.append(1)
            await asyncio.sleep(0.01)

    rogue = asyncio.create_task(
        runaway(), name="plugin.valid_plugin.hold_repeat_DECK_4"
    )
    await asyncio.sleep(0.03)
    assert fired, "the rogue task should be running before the stop"

    await loader.stop_plugin("valid_plugin", "switched_off")
    await asyncio.sleep(0.05)
    assert rogue.done(), "stop_plugin must reap plugin-named orphan tasks"
    count = len(fired)
    await asyncio.sleep(0.05)
    assert len(fired) == count, "the orphan must stay silent after stop"


@pytest.mark.asyncio
async def test_stop_cancels_api_periodic_tasks_even_if_untracked(loader):
    """Belt-and-braces: periodic tasks held by the PluginAPI map are
    cancelled at stop even when the registry lost track of them."""
    register_plugin_class(ValidPlugin)
    await loader.start_plugin("valid_plugin")
    api = loader._apis["valid_plugin"]

    ticks = []

    def tick():
        ticks.append(1)

    api.create_periodic_task(tick, interval_seconds=0.01, name="poller")
    # Simulate a tracking escape: the registry forgets, the API map doesn't.
    loader._registries["valid_plugin"].managed_tasks.clear()

    await asyncio.sleep(0.03)
    assert ticks

    await loader.stop_plugin("valid_plugin", "switched_off")
    await asyncio.sleep(0.05)
    count = len(ticks)
    await asyncio.sleep(0.05)
    assert len(ticks) == count
