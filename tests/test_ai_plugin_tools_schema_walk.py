"""The AI's plugin tools read a plugin's settings schema through the one walk
of it (``core/plugin_config.schema_fields``).

Two answers depend on it: the settings ``get_plugin_config`` says must be
filled in before the plugin can start, and the name ``update_plugin_config``
gives a login typed into the conversation when it refuses it. A setting inside
a group is found where the walk finds it, by its path through groups, and
nowhere else: a field that is not a group has no settings inside it.

Uses an invented plugin (acme_bridge) throughout.
"""

from unittest.mock import MagicMock, patch

import pytest

from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.cloud.tools.plugin_tools import _typed_logins
from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY
from openavc.core.project_loader import PluginConfig


class _AcmeBridge:
    CONFIG_SCHEMA = {
        "broker": {"type": "string", "label": "Broker"},
        "connection": {"type": "group", "label": "Connection", "fields": {
            "host": {"type": "string", "label": "Host", "required": True},
            "api_key": {"type": "string", "secret": True},
            "auth_token": {"type": "string", "label": "Auth Token"},
            "auth": {"type": "group", "label": "Sign-in", "fields": {
                "secret_key": {"type": "string", "label": "Deep Key", "secret": True},
            }},
        }},
        "mode": {"type": "string", "label": "Mode", "fields": {
            "token": {"type": "string", "label": "Not A Setting"},
        }},
    }


def _typed(incoming: dict, stored: dict | None = None) -> list[str]:
    with patch.dict(_PLUGIN_CLASS_REGISTRY, {"acme_bridge": _AcmeBridge}):
        return _typed_logins("acme_bridge", incoming, stored or {})


def test_a_login_in_a_group_inside_a_group_is_named_by_its_label():
    assert _typed({"connection": {"auth": {"secret_key": "typed"}}}) == ["Deep Key"]


def test_an_unlabelled_login_is_named_by_its_key_made_readable():
    assert _typed({"connection": {"api_key": "typed"}}) == ["API Key"]


def test_a_setting_named_like_a_login_is_named_by_the_label_the_schema_gives_it():
    assert _typed({"connection": {"auth_token": "typed"}}) == ["Auth Token"]


def test_a_setting_the_schema_does_not_declare_is_named_by_its_path():
    assert _typed({"extra": {"token": "typed"}}) == ["extra.token"]


def test_a_field_that_is_not_a_group_holds_no_settings():
    """``mode`` is a text field: a ``fields`` written on it declares nothing,
    as the walk, the save's checks and the settings form all read it."""
    assert _typed({"mode": {"token": "typed"}}) == ["mode.token"]


@pytest.mark.asyncio
async def test_get_plugin_config_lists_a_required_setting_inside_a_group():
    handler = AIToolHandler(MagicMock(), MagicMock(), MagicMock())
    engine = MagicMock()
    engine.project.plugins = {"acme_bridge": PluginConfig(config={})}
    handler._get_engine = lambda: engine
    with patch.dict(_PLUGIN_CLASS_REGISTRY, {"acme_bridge": _AcmeBridge}):
        result = await handler._get_plugin_config({"plugin_id": "acme_bridge"})

    assert result["required_fields"] == ["connection.host"]
    assert result["schema"] == _AcmeBridge.CONFIG_SCHEMA
