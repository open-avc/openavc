"""What a plugin's saved settings name in the project: a macro, a device, a
command, a state key.

A plugin's settings reach into the project as much as a page does: a row of a
message bridge that runs a macro on a message, a control surface's key that
runs one on a press. Deleting what they name breaks them as quietly as it
breaks a button. ``plugin_config.config_references`` reads them for the
reference walks, from two places: each field the plugin's ``CONFIG_SCHEMA``
types as naming a project part (``macro_ref``, ``device_ref``,
``command_ref``, ``state_key``), in a group or in a list's rows included, and
the plugin's own optional ``config_references(config)`` for a layout no
schema describes.

Every plugin, macro and device here is invented.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.core.plugin_config import (
    ConfigReference,
    config_references,
    field_shown,
)
from openavc.core.plugin_loader import register_plugin_class

CASES = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "plugin_field_shown_cases.json").read_text(encoding="utf-8")
)["cases"]


class _AcmeBridge:
    PLUGIN_INFO = {"id": "acme_bridge", "name": "Acme Bridge", "version": "1.0.0"}
    CONFIG_SCHEMA = {
        "startup_macro": {"type": "macro_ref", "label": "Startup Macro"},
        "connection": {
            "type": "group",
            "label": "Connection",
            "fields": {
                "lost_macro": {"type": "macro_ref", "label": "When Lost"},
                "host": {"type": "string", "label": "Host"},
            },
        },
        "inbound": {
            "type": "mapping_list",
            "label": "Inbound",
            "item_schema": {
                "action": {"type": "select", "label": "Action"},
                "macro_id": {"type": "macro_ref", "label": "Macro",
                             "visible_when": {"action": "run_macro"}},
                "device_id": {"type": "device_ref", "label": "Device",
                              "visible_when": {"action": "device_command"}},
            },
        },
        "mode": {"type": "select", "label": "Mode"},
        "fallback_macro": {"type": "macro_ref", "label": "Fallback",
                           "visible_when": {"mode": "fallback"}},
    }


def _install(plugin_class=_AcmeBridge) -> None:
    register_plugin_class(plugin_class)


def test_a_top_level_field_naming_a_macro_is_read():
    _install()
    assert config_references("acme_bridge", {"startup_macro": "lights_on"}) == [
        ConfigReference("macro_ref", "lights_on", "Startup Macro", "startup_macro"),
    ]


def test_a_field_inside_a_group_is_read_where_the_group_saves_it():
    _install()
    refs = config_references("acme_bridge", {"connection": {"lost_macro": "alarm", "host": "lights_on"}})
    assert refs == [ConfigReference("macro_ref", "alarm", "Connection, When Lost", "connection.lost_macro")]


def test_each_row_of_a_list_is_read_by_its_columns():
    _install()
    config = {"inbound": [
        {"action": "set_variable"},
        {"action": "run_macro", "macro_id": "lights_on"},
        {"action": "device_command", "device_id": "acme_widget"},
    ]}
    assert config_references("acme_bridge", config) == [
        ConfigReference("macro_ref", "lights_on", "Inbound, row 2, Macro", "inbound[1].macro_id"),
        ConfigReference("device_ref", "acme_widget", "Inbound, row 3, Device", "inbound[2].device_id"),
    ]


def test_a_column_its_row_hides_is_not_read():
    """The settings form hides a column whose visible_when the row does not
    meet, and keeps its value: a row switched away from running a macro still
    holds the macro it ran. The bridge acts on the row's action, so that macro
    is named by nothing anyone can see or fix."""
    _install()
    config = {"inbound": [{"action": "set_variable", "macro_id": "lights_on"}]}
    assert config_references("acme_bridge", config) == []


def test_a_field_hidden_beside_its_siblings_is_not_read():
    _install()
    assert config_references("acme_bridge", {"mode": "normal", "fallback_macro": "lights_on"}) == []
    assert config_references("acme_bridge", {"mode": "fallback", "fallback_macro": "lights_on"}) == [
        ConfigReference("macro_ref", "lights_on", "Fallback", "fallback_macro"),
    ]


def test_a_field_with_nothing_chosen_names_nothing():
    _install()
    config = {"startup_macro": "", "inbound": [{"action": "run_macro", "macro_id": ""}], "connection": None}
    assert config_references("acme_bridge", config) == []


def test_a_row_or_a_group_saved_as_something_else_is_passed_over():
    _install()
    assert config_references("acme_bridge", {"inbound": "lights_on", "connection": ["lights_on"]}) == []
    assert config_references("acme_bridge", {"inbound": ["lights_on", None]}) == []


def test_a_field_is_named_by_its_key_when_it_has_no_label():
    class _Bare:
        PLUGIN_INFO = {"id": "acme_bare", "name": "Acme Bare", "version": "1.0.0"}
        CONFIG_SCHEMA = {"on_start": {"type": "macro_ref"}}

    _install(_Bare)
    assert config_references("acme_bare", {"on_start": "lights_on"}) == [
        ConfigReference("macro_ref", "lights_on", "on_start", "on_start"),
    ]


def test_a_plugin_that_is_not_installed_names_nothing():
    assert config_references("acme_missing", {"startup_macro": "lights_on"}) == []


def test_a_config_that_is_not_an_object_names_nothing():
    _install()
    assert config_references("acme_bridge", ["lights_on"]) == []


class _AcmeSurface:
    """A control surface whose keys live in a layout no schema describes."""

    PLUGIN_INFO = {"id": "acme_surface", "name": "Acme Surface", "version": "1.0.0"}
    CONFIG_SCHEMA = {"idle_macro": {"type": "macro_ref", "label": "Idle Macro"}}

    @classmethod
    def config_references(cls, config):
        return [
            {"type": "macro_ref", "value": key["macro"], "where": f"Key {i + 1}"}
            for i, key in enumerate(config.get("keys", []))
        ]


def test_the_plugins_own_references_follow_its_typed_fields():
    _install(_AcmeSurface)
    config = {"idle_macro": "evening", "keys": [{"macro": "lights_on"}, {"macro": "evening"}]}
    assert config_references("acme_surface", config) == [
        ConfigReference("macro_ref", "evening", "Idle Macro", "idle_macro"),
        ConfigReference("macro_ref", "lights_on", "Key 1"),
        ConfigReference("macro_ref", "evening", "Key 2"),
    ]


def test_the_hook_is_handed_a_copy():
    class _Meddler:
        PLUGIN_INFO = {"id": "acme_meddler", "name": "Acme Meddler", "version": "1.0.0"}

        @classmethod
        def config_references(cls, config):
            config["keys"].clear()
            return []

    _install(_Meddler)
    config = {"keys": [{"macro": "lights_on"}]}
    config_references("acme_meddler", config)
    assert config == {"keys": [{"macro": "lights_on"}]}


@pytest.mark.parametrize(
    "answer",
    [
        [{"type": "macro_ref", "value": "", "where": "Key 1"}],
        [{"type": "macro_ref", "value": 3, "where": "Key 1"}],
        [{"type": "macro_ref", "value": "lights_on", "where": ""}],
        [{"type": "macro_ref", "value": "lights_on"}],
        [{"type": "string", "value": "lights_on", "where": "Key 1"}],
        ["lights_on"],
    ],
    ids=["empty value", "number value", "blank place", "no place", "not a naming type", "not an object"],
)
def test_an_entry_the_hook_answers_wrongly_is_dropped(answer):
    class _Loose:
        PLUGIN_INFO = {"id": "acme_loose", "name": "Acme Loose", "version": "1.0.0"}

        @classmethod
        def config_references(cls, config):
            return answer + [{"type": "macro_ref", "value": "evening", "where": "Key 2"}]

    _install(_Loose)
    assert config_references("acme_loose", {}) == [ConfigReference("macro_ref", "evening", "Key 2")]


def _hooked(hook):
    plugin_class = type("_Hooked", (), {
        "PLUGIN_INFO": {"id": "acme_hooked", "name": "Acme Hooked", "version": "1.0.0"},
        "CONFIG_SCHEMA": {"idle_macro": {"type": "macro_ref", "label": "Idle Macro"}},
        "config_references": hook,
    })
    _install(plugin_class)


def _raises(config):
    raise RuntimeError("layout unreadable")


async def _async_hook(config):
    return [{"type": "macro_ref", "value": "lights_on", "where": "Key 1"}]


@pytest.mark.parametrize(
    "hook",
    [
        staticmethod(_raises),
        staticmethod(lambda config: {"type": "macro_ref", "value": "lights_on", "where": "Key 1"}),
        staticmethod(_async_hook),
    ],
    ids=["raises", "not a list", "async"],
)
def test_a_hook_that_cannot_answer_leaves_the_typed_fields(hook, caplog):
    """A broken hook is the plugin's fault and is logged; the typed fields are
    still read, and nothing it might have named is made up."""
    _hooked(hook)
    assert config_references("acme_hooked", {"idle_macro": "evening"}) == [
        ConfigReference("macro_ref", "evening", "Idle Macro", "idle_macro"),
    ]
    assert "acme_hooked" in caplog.text


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_field_shown_corpus(case):
    """The settings form's rule for a hidden field, the same case file its
    TypeScript copy runs (``pluginFieldShown.test.ts``)."""
    assert field_shown(case["definition"], case["values"]) is case["shown"]


def test_the_corpus_reaches_every_branch():
    """Parity over cases that never take a branch passes for free."""
    definitions = [c["definition"] for c in CASES]
    assert any(not isinstance(d, dict) or "visible_when" not in d for d in definitions), "no field without a rule"
    assert any(isinstance(d, dict) and not isinstance(d.get("visible_when", {}), dict) for d in definitions), \
        "no rule that is not an object"
    assert any(c["shown"] and c["definition"].get("visible_when") for c in CASES if isinstance(c["definition"], dict)), \
        "no rule met"
    assert any(not c["shown"] for c in CASES), "no rule unmet"
