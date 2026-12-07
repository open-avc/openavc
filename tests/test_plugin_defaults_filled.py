"""A setting a plugin update added: its default reaches the plugin and the
settings form, and nothing is written until the next save.

A project saved before an update holds no value for a field the new version
declares. The plugin is handed that field's default (``with_defaults``, which
the loader's one door, ``PluginLoader.filled_config``, asks before it fills in
the saved logins), and the settings form draws it (the config read answers
the same filled config, a login still as the marker). The project file is
left as it was; the default reaches it at the next save.

A value the config holds is never written over: a blank or a null the
integrator saved, and, for a field inside a group, the same key written at
the top level by hand (a plugin that reads its settings flat lets the
group's value win, so a filled group value would hide the hand-written one).

An invented plugin throughout.
"""

from __future__ import annotations

import copy
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from openavc.api import plugins as plugin_routes
from openavc.api import rest
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core.device_logins import SAVED_LOGIN
from openavc.core.plugin_config import (
    config_references,
    missing_required_fields,
    validate_plugin_config,
    with_defaults,
)
from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY, register_plugin_class
from openavc.core.project_loader import (
    PluginConfig,
    ProjectConfig,
    ProjectMeta,
    build_default_plugin_config,
)
from openavc.main import app
from openavc.utils.log_redaction import get_secret_registry

PLUGIN_ID = "acme_gadget"

_SCHEMA: dict[str, Any] = {
    "host": {"type": "string", "label": "Host", "required": True},
    "password": {"type": "string", "label": "Password", "default": "", "secret": True},
    "retain": {"type": "boolean", "label": "Retain", "default": True},
    "label": {"type": "string", "label": "Label", "default": "Acme"},
    "connection": {
        "type": "group",
        "label": "Connection",
        "fields": {
            "api_key": {"type": "string", "label": "API key", "secret": True},
            "verify_tls": {"type": "boolean", "label": "Verify TLS", "default": True},
            "port": {"type": "integer", "label": "Port", "default": 4000},
        },
    },
    "routes": {
        "type": "mapping_list",
        "label": "Routes",
        "item_schema": {"topic": {"type": "string"}},
    },
}


# --- the defaults function --------------------------------------------------------------


def test_each_field_the_config_holds_no_value_for_gets_its_default_at_its_path():
    assert with_defaults(_SCHEMA, {"host": "192.0.2.30"}) == {
        "host": "192.0.2.30",
        "password": "",
        "retain": True,
        "label": "Acme",
        "connection": {"verify_tls": True, "port": 4000},
        "routes": [],
    }


def test_a_value_the_config_holds_is_kept_a_blank_and_a_null_included():
    config = {
        "host": "192.0.2.30",
        "password": SAVED_LOGIN,
        "retain": False,
        "label": "",
        "connection": {"verify_tls": None, "port": 5000},
        "routes": [{"topic": "room/1"}],
    }
    assert with_defaults(_SCHEMA, config) == config


def test_a_field_in_a_group_is_not_filled_over_its_key_written_at_the_top_level():
    filled = with_defaults(_SCHEMA, {"host": "192.0.2.30", "port": 4100})

    assert filled["port"] == 4100
    assert filled["connection"] == {"verify_tls": True}


def test_a_field_the_schema_declares_at_the_top_level_does_not_stand_for_one_in_a_group():
    schema = {
        "port": {"type": "integer", "default": 1},
        "connection": {"type": "group", "fields": {"port": {"type": "integer", "default": 2}}},
    }
    assert with_defaults(schema, {"port": 5}) == {"port": 5, "connection": {"port": 2}}


def test_a_group_saved_as_something_other_than_a_dict_is_left_as_it_is():
    assert with_defaults(_SCHEMA, {"connection": "east"})["connection"] == "east"


def test_the_config_handed_in_is_never_changed():
    config = {"host": "192.0.2.30", "connection": {"api_key": SAVED_LOGIN}}
    before = copy.deepcopy(config)

    filled = with_defaults(_SCHEMA, config)
    filled["connection"]["region"] = "east"
    filled["routes"].append({"topic": "room/2"})

    assert config == before
    assert _SCHEMA["routes"].get("default") is None


def test_a_schema_or_a_config_that_is_not_a_dict_fills_nothing_and_raises_nothing():
    assert with_defaults("not a schema", {"host": "h"}) == {"host": "h"}
    assert with_defaults({"bad": "field", "g": {"type": "group", "fields": ["x"]}}, {}) == {"g": {}}
    assert with_defaults(_SCHEMA, ["not", "a", "config"]) == ["not", "a", "config"]


def test_a_new_config_is_the_defaults_over_nothing():
    assert build_default_plugin_config(_SCHEMA) == with_defaults(_SCHEMA, {})


# --- the readers that judge what the form shows ------------------------------------------------

_CHOICE = {
    "mode": {
        "type": "select",
        "label": "Mode",
        "default": "cloud",
        "options": [{"value": "cloud", "label": "Cloud"}, {"value": "local", "label": "Local"}],
    },
    "token": {"type": "string", "label": "Token", "required": True, "visible_when": {"mode": "cloud"}},
    "target": {"type": "device_ref", "label": "Target", "visible_when": {"mode": "cloud"}},
}


def test_a_required_setting_a_defaulted_choice_shows_is_asked_for():
    """The form shows Token, since Mode draws as its default; the page's
    "Needs: ..." line names it too."""
    assert missing_required_fields({}, _CHOICE) == [("token", "Token")]


def test_a_reference_a_defaulted_choice_shows_is_read():
    class _AcmeChoice:
        CONFIG_SCHEMA = _CHOICE

    with patch.dict(_PLUGIN_CLASS_REGISTRY, {"acme_choice": _AcmeChoice}):
        refs = config_references("acme_choice", {"token": "t", "target": "proj1"})

    assert [(ref.type, ref.value) for ref in refs] == [("device_ref", "proj1")]


# --- the running system ------------------------------------------------------------------


class _AcmeGadget:
    PLUGIN_INFO = {
        "id": PLUGIN_ID,
        "name": "Acme Gadget",
        "version": "2.0.0",
        "author": "Acme",
        "description": "An invented plugin whose update added settings.",
        "category": "integration",
        "license": "MIT",
        "platforms": ["all"],
        "capabilities": [],
    }
    CONFIG_SCHEMA = _SCHEMA

    #: Every config a start handed an instance, in order.
    handed: list[dict[str, Any]] = []

    async def start(self, api):
        type(self).handed.append(copy.deepcopy(api.config))

    async def stop(self):
        pass


#: As a project saved before the update holds it: no Retain, no Verify TLS,
#: no Port, and a login typed in by hand that the load moves to the login file.
_SAVED = {"host": "192.0.2.30", "connection": {"api_key": "key-ABCDEF"}}


@pytest.fixture(autouse=True)
def _plugin():
    registry = dict(_PLUGIN_CLASS_REGISTRY)
    _AcmeGadget.handed = []
    register_plugin_class(_AcmeGadget)
    yield
    _PLUGIN_CLASS_REGISTRY.clear()
    _PLUGIN_CLASS_REGISTRY.update(registry)
    get_secret_registry().clear()


@pytest.fixture
async def engine(tmp_path, monkeypatch):
    from openavc.core.engine import Engine

    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("OPENAVC_DATA_DIR", str(data))
    eng = Engine(str(tmp_path / "project" / "project.avc"))
    eng.project_path.parent.mkdir(parents=True)
    eng.plugin_loader.set_save_config_fn(eng._save_plugin_config)
    rest.set_engine(eng)
    plugin_routes.set_engine(eng)
    try:
        with patch("openavc.transport.tcp.TCPTransport.create", AsyncMock()):
            yield eng
    finally:
        rest.set_engine(None)
        plugin_routes.set_engine(None)
        await eng.plugin_loader.stop_all()


@pytest.fixture
async def client(engine):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        yield http


async def _loaded(engine, config: dict[str, Any]) -> None:
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), devices=[], connections={},
        plugins={PLUGIN_ID: PluginConfig(enabled=True, config=copy.deepcopy(config))},
    )
    engine.project_path.write_text(json.dumps(project.model_dump(mode="json")), encoding="utf-8")
    await engine.reload_project()
    assert engine.plugin_loader.is_running(PLUGIN_ID)


def _on_disk(engine) -> dict[str, Any]:
    saved = json.loads(engine.project_path.read_text(encoding="utf-8"))
    return saved["plugins"][PLUGIN_ID]["config"]


async def test_the_plugin_is_handed_each_new_default_and_the_file_is_left_as_it_was(engine):
    await _loaded(engine, _SAVED)

    handed = _AcmeGadget.handed[-1]
    assert handed["retain"] is True
    assert handed["connection"] == {"api_key": "key-ABCDEF", "verify_tls": True, "port": 4000}
    assert handed["routes"] == []

    on_disk = _on_disk(engine)
    assert on_disk == {"host": "192.0.2.30", "connection": {"api_key": SAVED_LOGIN}}
    assert engine.project.plugins[PLUGIN_ID].config == on_disk


async def test_a_reconcile_of_a_config_with_no_new_values_does_not_restart_the_plugin(engine):
    await _loaded(engine, _SAVED)
    starts = len(_AcmeGadget.handed)

    def rename(project):
        project.project.name = "Hall 2"

    await engine.apply_project_edit(rename)
    await engine._sync_plugins()

    assert len(_AcmeGadget.handed) == starts
    assert not engine.plugin_loader.config_differs(PLUGIN_ID, engine.project.plugins[PLUGIN_ID].config)


async def test_the_settings_form_draws_the_defaults_and_a_login_stays_the_marker(engine, client):
    await _loaded(engine, _SAVED)

    shown = (await client.get(f"/api/plugins/{PLUGIN_ID}/config")).json()

    assert shown["config"]["retain"] is True
    assert shown["config"]["connection"] == {"api_key": SAVED_LOGIN, "verify_tls": True, "port": 4000}
    assert "key-ABCDEF" not in json.dumps(shown)


async def test_the_next_save_writes_the_defaults_without_restarting_the_plugin(engine, client):
    await _loaded(engine, _SAVED)
    starts = len(_AcmeGadget.handed)
    shown = (await client.get(f"/api/plugins/{PLUGIN_ID}/config")).json()["config"]

    reply = await client.put(f"/api/plugins/{PLUGIN_ID}/config", json=shown)

    assert reply.status_code == 200, reply.text
    assert len(_AcmeGadget.handed) == starts
    assert _on_disk(engine) == {**shown, "connection": {**shown["connection"], "api_key": SAVED_LOGIN}}


async def test_a_value_written_at_the_top_level_by_hand_still_reaches_the_plugin(engine):
    await _loaded(engine, {**_SAVED, "port": 4100})

    handed = _AcmeGadget.handed[-1]
    assert handed["port"] == 4100
    assert "port" not in handed["connection"]


async def test_a_start_with_no_config_and_a_loader_with_no_login_filler_still_fill_the_defaults(engine):
    loader = engine.plugin_loader
    loader.set_config_filler(None)

    assert loader.filled_config(PLUGIN_ID, None)["connection"]["verify_tls"] is True
    assert await loader.start_plugin(PLUGIN_ID)
    assert _AcmeGadget.handed[-1]["retain"] is True


async def test_a_login_filler_that_fails_still_hands_the_defaults(engine):
    def broken(plugin_id, config):
        raise RuntimeError("the login file could not be read")

    engine.plugin_loader.set_config_filler(broken)

    assert engine.plugin_loader.filled_config(PLUGIN_ID, {"host": "h"})["retain"] is True


async def test_the_assistant_reads_the_defaults_and_can_send_them_back_unchanged(engine):
    await _loaded(engine, _SAVED)
    starts = len(_AcmeGadget.handed)
    handler = AIToolHandler(MagicMock(), MagicMock(), MagicMock())
    handler._get_engine = lambda: engine

    got = await handler._get_plugin_config({"plugin_id": PLUGIN_ID})
    assert got["config"]["retain"] is True
    assert got["config"]["password"] == ""
    assert got["config"]["connection"]["verify_tls"] is True

    sent = await handler._update_plugin_config({"plugin_id": PLUGIN_ID, "config": got["config"]})

    assert "error" not in sent, sent
    assert len(_AcmeGadget.handed) == starts
    assert _on_disk(engine)["retain"] is True
    assert _on_disk(engine)["connection"]["api_key"] == SAVED_LOGIN


def test_a_default_its_own_field_s_type_refuses_is_not_filled():
    """A save checks each value's type, and the settings form saves what it
    draws: a default of the wrong type, filled, would refuse every save of
    the plugin's settings. Left out, the field shows empty and the plugin
    reads it as it did before."""
    schema = {
        "port": {"type": "integer", "default": "5"},
        "ratio": {"type": "float", "default": 0.5},
        "on": {"type": "boolean", "default": "yes"},
        "name": {"type": "string", "default": 7},
        "mode": {"type": "select", "default": 2, "options": [{"value": 2, "label": "Two"}]},
        "nothing": {"type": "integer", "default": None},
    }

    filled = with_defaults(schema, {})

    assert filled == {"ratio": 0.5, "mode": 2, "nothing": None}
    assert validate_plugin_config(filled, schema) is None
    assert build_default_plugin_config(schema) == filled
