"""Plugin REST endpoint hardening: config validation, restart outcome,
context-action guards.

The REST config path persisted whatever JSON arrived (the cloud AI path
validated against CONFIG_SCHEMA — the IDE's own path could break a plugin
the AI path would have protected), the config-update restart discarded the
start result (a bad config silently left the plugin stopped with
enabled=true), and the context-action endpoint emitted events for any
plugin id / action name / payload shape the client sent.

Uses an invented plugin (acme_widget) throughout.
"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import openavc.core.plugin_loader as pl
from openavc.api.plugins import emit_context_action, get_plugin_config, update_plugin_config
from openavc.core.event_bus import EventBus
from openavc.core.plugin_config import missing_required_fields, validate_plugin_config
from openavc.core.plugin_loader import PluginLoader
from openavc.core.project_loader import PluginConfig, ProjectConfig, ProjectMeta
from openavc.core.state_store import StateStore
from openavc.core.project_changes import ApplyOutcome


class _AcmeWidgetPlugin:
    PLUGIN_INFO = {"id": "acme_widget", "name": "Acme Widget"}
    CONFIG_SCHEMA = {
        "host": {"type": "string", "required": True},
        "port": {"type": "integer"},
        "advanced": {
            "type": "group",
            "fields": {"retries": {"type": "integer"}},
        },
    }


class _FakeRequest:
    def __init__(self, body):
        self._body = body

    async def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class _RecordingEvents:
    def __init__(self):
        self.emitted = []

    async def emit(self, event, payload):
        self.emitted.append((event, payload))


def _project():
    return ProjectConfig(
        project=ProjectMeta(id="t", name="Test"),
        devices=[],
        connections={},
        plugins={"acme_widget": PluginConfig(enabled=True, config={"host": "10.0.0.9"})},
    )


def _engine(monkeypatch, *, move="restarted", running=True):
    """``move`` is what the change's reconcile did to the plugin (None:
    nothing), ``running`` whether the plugin runs after it."""
    engine = SimpleNamespace(
        project=_project(),
        project_path="unused.avc",
        plugin_loader=SimpleNamespace(is_running=lambda plugin_id: running),
        events=_RecordingEvents(),
        _project_revision=0,
    )

    # The route hands a mutate callback to apply_project_edit; mirror the
    # copy-mutate-swap-and-bump contract and answer what the reconcile did
    # (the reconcile itself runs in tests/test_plugin_config_through_the_change.py).
    async def _apply_edit(mutate):
        new_project = engine.project.model_copy(deep=True)
        mutate(new_project)
        engine.project = new_project
        engine._project_revision += 1
        moves = (("acme_widget", move),) if move else ()
        return ApplyOutcome(str(engine._project_revision), plugin_moves=moves)

    engine.apply_project_edit = _apply_edit
    monkeypatch.setattr("openavc.api.plugins._engine", engine)
    return engine


# ── validate_plugin_config (shared core module) ──


def test_validator_flags_wrong_types_but_tolerates_missing_required():
    schema = _AcmeWidgetPlugin.CONFIG_SCHEMA
    # Missing required fields are a warning concern (the form saves
    # incrementally during setup), not a type error.
    assert validate_plugin_config({}, schema) is None
    assert missing_required_fields({}, schema) == [("host", "host")]
    assert missing_required_fields({"host": "x"}, schema) == []
    err = validate_plugin_config({"host": "x", "port": "not-an-int"}, schema)
    assert err is not None and "port" in err
    # Group fields recurse
    err = validate_plugin_config(
        {"host": "x", "advanced": {"retries": "three"}}, schema
    )
    assert err is not None and "retries" in err
    # Valid config passes
    assert validate_plugin_config({"host": "x", "port": 80}, schema) is None


def test_missing_required_reports_group_fields_dotted():
    schema = {
        "creds": {
            "type": "group",
            "fields": {"api_key": {"type": "string", "required": True}},
        },
    }
    assert missing_required_fields({}, schema) == [("creds.api_key", "api_key")]
    assert missing_required_fields({"creds": {"api_key": "k"}}, schema) == []


def test_cloud_path_uses_shared_validator():
    """The cloud AI path must use the identical validator (parity pin)."""
    import inspect

    from openavc.cloud.tools import plugin_tools

    src = inspect.getsource(plugin_tools)
    assert "openavc.core.plugin_config" in src
    assert "validate_config_for_plugin" in src
    assert "missing_required_for_plugin" in src


# ── PUT /plugins/{id}/config ──


@pytest.mark.asyncio
async def test_update_config_rejects_schema_violations(monkeypatch):
    engine = _engine(monkeypatch)
    monkeypatch.setitem(pl._PLUGIN_CLASS_REGISTRY, "acme_widget", _AcmeWidgetPlugin)

    with pytest.raises(HTTPException) as exc:
        await update_plugin_config("acme_widget", _FakeRequest({"port": "eighty"}))
    assert exc.value.status_code == 400
    assert "validation failed" in exc.value.detail
    # Nothing persisted
    assert engine.project.plugins["acme_widget"].config == {"host": "10.0.0.9"}


@pytest.mark.asyncio
async def test_update_config_rejects_non_object_body(monkeypatch):
    _engine(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        await update_plugin_config("acme_widget", _FakeRequest(["not", "a", "dict"]))
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_update_config_accepts_valid_and_reports_outcome(monkeypatch):
    engine = _engine(monkeypatch, move="hot_applied")
    monkeypatch.setitem(pl._PLUGIN_CLASS_REGISTRY, "acme_widget", _AcmeWidgetPlugin)

    result = await update_plugin_config(
        "acme_widget", _FakeRequest({"host": "10.0.0.10", "port": 81})
    )
    assert result["status"] == "updated"
    assert result["applied"] == "hot_applied"
    assert "warning" not in result
    assert engine.project.plugins["acme_widget"].config == {"host": "10.0.0.10", "port": 81}


@pytest.mark.asyncio
async def test_update_config_partial_save_persists_with_warning(monkeypatch):
    """First-time setup saves the config form incrementally — a save that
    still lacks a required field must persist (with a warning naming the
    field), not 400. Rejecting it made the IDE's autosave toast an error
    after every keystroke until the whole form was filled."""
    engine = _engine(monkeypatch, move="start_failed")
    monkeypatch.setitem(pl._PLUGIN_CLASS_REGISTRY, "acme_widget", _AcmeWidgetPlugin)

    result = await update_plugin_config("acme_widget", _FakeRequest({"port": 81}))
    assert result["status"] == "updated"
    assert "host" in result["warning"]
    assert "can't run" in result["warning"]
    assert engine.project.plugins["acme_widget"].config == {"port": 81}


class _AcmeLabelledPlugin:
    PLUGIN_INFO = {"id": "acme_widget", "name": "Acme Widget"}
    CONFIG_SCHEMA = {
        "host": {"type": "string", "required": True, "label": "Host address"},
        "connection": {
            "type": "group",
            "label": "Connection",
            "fields": {"api_key": {"type": "string", "required": True, "label": "API key"}},
        },
    }


@pytest.mark.asyncio
async def test_update_config_names_each_missing_setting_by_its_label(monkeypatch):
    """The plugin's page says "Needs: ..." in the words the settings form
    shows, in the form's order; missing_required stays the sorted paths."""
    _engine(monkeypatch, move="start_failed")
    monkeypatch.setitem(pl._PLUGIN_CLASS_REGISTRY, "acme_widget", _AcmeLabelledPlugin)

    result = await update_plugin_config("acme_widget", _FakeRequest({"connection": {}}))
    assert result["missing_required"] == ["connection.api_key", "host"]
    assert result["missing_required_labels"] == ["Host address", "API key"]
    assert "Host address (host), API key (connection.api_key)" in result["warning"]

    result = await update_plugin_config(
        "acme_widget", _FakeRequest({"host": "10.0.0.9", "connection": {"api_key": "k"}}),
    )
    assert "missing_required" not in result
    assert "missing_required_labels" not in result


@pytest.mark.asyncio
async def test_reading_the_config_says_which_required_settings_are_unset(monkeypatch):
    """The plugin's page reads what is missing when it opens, before any save."""
    engine = _engine(monkeypatch)
    engine.device_logins = None
    monkeypatch.setitem(pl._PLUGIN_CLASS_REGISTRY, "acme_widget", _AcmeLabelledPlugin)

    shown = await get_plugin_config("acme_widget")
    assert shown["missing_required"] == ["connection.api_key"]
    assert shown["missing_required_labels"] == ["API key"]

    engine.project.plugins["acme_widget"].config = {"host": "h", "connection": {"api_key": "k"}}
    shown = await get_plugin_config("acme_widget")
    assert shown["missing_required"] == []
    assert shown["missing_required_labels"] == []


@pytest.mark.asyncio
async def test_update_config_surfaces_restart_failure(monkeypatch):
    """A config that breaks the plugin must not report a clean update —
    the plugin is left stopped and the user needs to know."""
    _engine(monkeypatch, move="start_failed")
    monkeypatch.setitem(pl._PLUGIN_CLASS_REGISTRY, "acme_widget", _AcmeWidgetPlugin)

    result = await update_plugin_config("acme_widget", _FakeRequest({"host": "x"}))
    assert result["applied"] == "start_failed"
    assert "failed to start with it" in result["warning"]


@pytest.mark.asyncio
async def test_update_config_without_installed_plugin_still_saves(monkeypatch):
    """Config for a missing (not-installed) plugin persists unvalidated so
    it survives until the plugin is installed."""
    engine = _engine(monkeypatch, move=None, running=False)
    pl._PLUGIN_CLASS_REGISTRY.pop("acme_widget", None)

    result = await update_plugin_config("acme_widget", _FakeRequest({"anything": True}))
    assert result["status"] == "updated"
    assert engine.project.plugins["acme_widget"].config == {"anything": True}
    assert result["applied"] == "not_running"


# ── restart_or_apply outcome (loader) ──


@pytest.mark.asyncio
async def test_restart_or_apply_reports_start_failure(monkeypatch):
    loader = PluginLoader(StateStore(), EventBus(), None, None)
    monkeypatch.setattr(loader, "is_running", lambda pid: True)

    async def _no_hot(pid, cfg):
        return False

    async def _stop(pid, reason):
        return None

    async def _start_fails(pid, config=None):
        return False

    monkeypatch.setattr(loader, "apply_config", _no_hot)
    monkeypatch.setattr(loader, "_stop_plugin_locked", _stop)
    monkeypatch.setattr(loader, "_start_plugin_locked", _start_fails)

    assert await loader.restart_or_apply("acme_widget", {"x": 1}) == "start_failed"


# ── POST /plugins/{id}/context-action/{action} ──


@pytest.mark.asyncio
async def test_context_action_unknown_plugin_404s(monkeypatch):
    engine = _engine(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        await emit_context_action("not_in_project", "route", _FakeRequest({}))
    assert exc.value.status_code == 404
    assert engine.events.emitted == []


@pytest.mark.asyncio
async def test_context_action_invalid_action_id_400s(monkeypatch):
    engine = _engine(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        await emit_context_action("acme_widget", "x.y/z", _FakeRequest({}))
    assert exc.value.status_code == 400
    # Shown beside the plugin's buttons: the reason, and who can fix it.
    assert exc.value.detail == (
        "The plugin names this action 'x.y/z', which is not an action name: a name starts with "
        "a letter, followed only by letters, digits, '_' or '-'. Ask the plugin's author to correct it."
    )
    assert engine.events.emitted == []


@pytest.mark.asyncio
async def test_context_action_id_with_a_trailing_newline_400s(monkeypatch):
    engine = _engine(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        await emit_context_action("acme_widget", "route\n", _FakeRequest({}))
    assert exc.value.status_code == 400
    assert engine.events.emitted == []


@pytest.mark.asyncio
async def test_context_action_non_dict_payload_400s(monkeypatch):
    engine = _engine(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        await emit_context_action("acme_widget", "route", _FakeRequest([1, 2]))
    assert exc.value.status_code == 400
    assert engine.events.emitted == []


@pytest.mark.asyncio
async def test_context_action_emits_dict_payload(monkeypatch):
    engine = _engine(monkeypatch)
    result = await emit_context_action(
        "acme_widget", "route", _FakeRequest({"row": "a", "col": "b"})
    )
    assert result["status"] == "emitted"
    assert engine.events.emitted == [
        ("plugin.acme_widget.action.route", {"row": "a", "col": "b"})
    ]


@pytest.mark.asyncio
async def test_context_action_missing_body_emits_empty_dict(monkeypatch):
    engine = _engine(monkeypatch)
    await emit_context_action("acme_widget", "refresh", _FakeRequest(ValueError("no body")))
    assert engine.events.emitted == [("plugin.acme_widget.action.refresh", {})]


# ── DELETE /plugins/{id}/config (remove project reference) ──


def _removal_engine(monkeypatch):
    """Engine that records what the route's edit applies through the seam.

    The route no longer stops the plugin or drops its tracking itself —
    the seam's plugin reconcile does (pinned by the _sync_plugins matrix in
    test_engine_reload_behavior). What the route owns is handing the seam a
    project without the entry.
    """
    from openavc.core.project_loader import PluginDependency

    calls = {"applied": []}

    project = _project()
    project.plugin_dependencies = [
        PluginDependency(plugin_id="acme_widget", plugin_name="Acme Widget"),
        PluginDependency(plugin_id="other_plugin", plugin_name="Other"),
    ]

    engine = SimpleNamespace(
        project=project,
        project_path="unused.avc",
        _project_revision=0,
    )

    async def _apply_edit(mutate):
        new_project = engine.project.model_copy(deep=True)
        mutate(new_project)
        calls["applied"].append(new_project)
        engine.project = new_project
        engine._project_revision += 1
        return ApplyOutcome(str(engine._project_revision))

    engine.apply_project_edit = _apply_edit
    monkeypatch.setattr("openavc.api.plugins._engine", engine)
    return engine, calls


@pytest.mark.asyncio
async def test_remove_config_deletes_reference_and_dependencies(monkeypatch):
    from openavc.api.plugins import remove_plugin_config

    engine, calls = _removal_engine(monkeypatch)
    result = await remove_plugin_config("acme_widget")

    assert result == {"status": "removed", "plugin_id": "acme_widget"}
    # Exactly one seam apply, carrying the removal (which bumps the revision
    # and lets the reconcile stop the plugin / drop its tracking).
    assert len(calls["applied"]) == 1
    assert "acme_widget" not in engine.project.plugins
    assert [d.plugin_id for d in engine.project.plugin_dependencies] == ["other_plugin"]
    assert engine._project_revision == 1


@pytest.mark.asyncio
async def test_remove_config_404s_when_not_in_project(monkeypatch):
    from openavc.api.plugins import remove_plugin_config

    engine, calls = _removal_engine(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        await remove_plugin_config("ghost_plugin")
    assert exc.value.status_code == 404
    assert "acme_widget" in engine.project.plugins  # untouched
    assert calls["applied"] == []
    assert engine._project_revision == 0


# ── Frontend wiring pins (missing-plugin banner Remove Plugin Config) ──


def test_frontend_remove_plugin_config_wiring():
    """The documented 'Remove Plugin Config' banner action exists end to end:
    button in MissingPluginBanner -> store action -> DELETE client call."""
    from pathlib import Path

    web = Path(__file__).resolve().parents[1] / "openavc" / "web" / "programmer" / "src"

    view = (web / "views" / "PluginsView.tsx").read_text(encoding="utf-8")
    assert "Remove Plugin Config" in view
    assert "removeConfig(plugin.plugin_id)" in view

    store = (web / "store" / "pluginStore.ts").read_text(encoding="utf-8")
    assert "removeConfig" in store
    assert "api.removePluginConfig" in store

    client = (web / "api" / "pluginClient.ts").read_text(encoding="utf-8")
    assert "removePluginConfig" in client
    assert (
        "request(`/plugins/${pluginId}/config`, { method: \"DELETE\" })" in client
    )


# ── A plugin's own validate_config hook ──


_STRAY = "dials[0]: index \"0\" is not a dial number, so it is on no dial."
_LOST = "buttons[0] has no index, so it is on no key."


class _AcmeSurfacePlugin:
    """Names each entry it would skip, the way a surface plugin does."""

    PLUGIN_INFO = {"id": "acme_widget", "name": "Acme Surface"}

    @classmethod
    def validate_config(cls, config):
        problems = []
        if any(isinstance(d, dict) and isinstance(d.get("index"), str) for d in config.get("dials", [])):
            problems.append(_STRAY)
        if any(isinstance(b, dict) and "index" not in b for b in config.get("buttons", [])):
            problems.append(_LOST)
        return problems


@pytest.mark.asyncio
async def test_update_config_refuses_a_problem_the_save_adds(monkeypatch):
    engine = _engine(monkeypatch)
    monkeypatch.setitem(pl._PLUGIN_CLASS_REGISTRY, "acme_widget", _AcmeSurfacePlugin)

    with pytest.raises(HTTPException) as exc:
        await update_plugin_config("acme_widget", _FakeRequest({"buttons": [{"page": 0}]}))
    assert exc.value.status_code == 400
    assert exc.value.detail == _LOST
    assert engine.project.plugins["acme_widget"].config == {"host": "10.0.0.9"}


@pytest.mark.asyncio
async def test_update_config_saves_a_problem_already_stored_and_names_it(monkeypatch):
    """An editor re-sends the whole stored config on every save. A problem it
    did not write and cannot draw must not stop it saving the part it did."""
    engine = _engine(monkeypatch)
    monkeypatch.setitem(pl._PLUGIN_CLASS_REGISTRY, "acme_widget", _AcmeSurfacePlugin)
    engine.project.plugins["acme_widget"].config = {"dials": [{"index": "0"}]}

    result = await update_plugin_config(
        "acme_widget", _FakeRequest({"dials": [{"index": "0"}], "buttons": [{"index": 1}]}),
    )
    assert result["status"] == "updated"
    assert result["config_problems"] == [_STRAY]
    assert engine.project.plugins["acme_widget"].config["buttons"] == [{"index": 1}]

    # And a new problem on top of the old one is still refused, by itself.
    with pytest.raises(HTTPException) as exc:
        await update_plugin_config(
            "acme_widget", _FakeRequest({"dials": [{"index": "0"}], "buttons": [{}]}),
        )
    assert exc.value.detail == _LOST


class _AcmeNumberedPlugin:
    """Names a skipped entry by its position, as a real list-based plugin does."""

    PLUGIN_INFO = {"id": "acme_widget", "name": "Acme Surface"}

    @classmethod
    def validate_config(cls, config):
        return [
            f"buttons[{i}]: index \"{b['index']}\" is not a key number, so it is on no key."
            for i, b in enumerate(config.get("buttons", []))
            if isinstance(b.get("index"), str)
        ]


@pytest.mark.asyncio
async def test_a_stored_problem_that_moves_up_the_list_is_not_new(monkeypatch):
    """Deleting the good entry ahead of a stored bad one renumbers the bad
    one. That must not read as a new problem, or the editor that deleted
    something is refused for an entry it never touched."""
    engine = _engine(monkeypatch)
    monkeypatch.setitem(pl._PLUGIN_CLASS_REGISTRY, "acme_widget", _AcmeNumberedPlugin)
    engine.project.plugins["acme_widget"].config = {"buttons": [{"index": 0}, {"index": "1"}]}

    result = await update_plugin_config("acme_widget", _FakeRequest({"buttons": [{"index": "1"}]}))
    assert result["status"] == "updated"
    assert result["config_problems"] == [
        'buttons[0]: index "1" is not a key number, so it is on no key.'
    ]

    # A second copy of the same problem is still one the save adds.
    with pytest.raises(HTTPException) as exc:
        await update_plugin_config(
            "acme_widget", _FakeRequest({"buttons": [{"index": "1"}, {"index": "1"}]}),
        )
    assert exc.value.detail == 'buttons[1]: index "1" is not a key number, so it is on no key.'


@pytest.mark.asyncio
async def test_a_hook_that_fails_never_blocks_a_save(monkeypatch):
    class _Broken:
        PLUGIN_INFO = {"id": "acme_widget"}

        def validate_config(self, config):  # an instance method: called on the class, it raises
            return ["never seen"]

    class _Async:
        PLUGIN_INFO = {"id": "acme_widget"}

        @classmethod
        async def validate_config(cls, config):
            return ["never seen"]

    class _Odd:
        PLUGIN_INFO = {"id": "acme_widget"}

        @staticmethod
        def validate_config(config):
            return "a sentence, not a list"

    for plugin in (_Broken, _Async, _Odd):
        engine = _engine(monkeypatch)
        monkeypatch.setitem(pl._PLUGIN_CLASS_REGISTRY, "acme_widget", plugin)
        result = await update_plugin_config("acme_widget", _FakeRequest({"host": "x"}))
        assert result["status"] == "updated", plugin.__name__
        assert "config_problems" not in result
        assert engine.project.plugins["acme_widget"].config == {"host": "x"}


def test_the_hook_is_handed_a_copy():
    from openavc.core.plugin_config import plugin_config_problems

    class _Meddler:
        PLUGIN_INFO = {"id": "acme_widget"}

        @staticmethod
        def validate_config(config):
            config["buttons"].clear()
            return []

    pl._PLUGIN_CLASS_REGISTRY["acme_widget"] = _Meddler
    try:
        config = {"buttons": [{"index": 0}]}
        assert plugin_config_problems("acme_widget", config) == []
        assert config == {"buttons": [{"index": 0}]}
    finally:
        pl._PLUGIN_CLASS_REGISTRY.pop("acme_widget", None)


def test_cloud_path_asks_the_plugin_the_same_way():
    """The AI's update_plugin_config refuses and reports exactly as the REST
    door does (parity pin; its behaviour is in test_ai_tool_handler_surgical)."""
    import inspect

    from openavc.cloud.tools import plugin_tools

    src = inspect.getsource(plugin_tools)
    assert "config_problems_added" in src
