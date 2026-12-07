"""One walk of a plugin's CONFIG_SCHEMA, and one table of its field types.

``core/plugin_config.schema_fields`` yields every field a schema declares,
named by its path through groups (a group's values are saved nested under the
group), and ``FIELD_TYPES`` says which types a field may declare and what a
saved value of each must be. The readers that take a schema ask them: the type
check and the required check a save runs, the defaults an enable writes, the
required settings the AI assistant is told, and the logins
(``core/plugin_secrets``). Each reader therefore
sees a field inside a group where the others see it.

Uses an invented plugin's settings throughout.
"""

import pytest

from openavc.core import plugin_secrets
from openavc.core.plugin_config import (
    FIELD_TYPES,
    missing_required_fields,
    required_field_names,
    schema_fields,
    validate_plugin_config,
)
from openavc.core.project_loader import build_default_plugin_config
from openavc.core.saved_markers import SAVED_LOGIN

_SCHEMA = {
    "host": {"type": "string", "required": True, "label": "Host"},
    "threshold": {"type": "float", "default": 0.5},
    "advanced": {
        "type": "group",
        "label": "Advanced",
        "fields": {
            "retries": {"type": "integer", "default": 3},
            "api_key": {"type": "string", "required": True, "secret": True},
            "deep": {"type": "group", "fields": {"verbose": {"type": "boolean", "default": False}}},
        },
    },
    "routes": {
        "type": "mapping_list",
        "item_schema": {"topic": {"type": "string"}, "token": {"type": "string", "secret": True}},
    },
}


# --- the walk -------------------------------------------------------------------


def test_the_walk_names_each_field_by_its_path_a_group_before_what_it_holds():
    assert [f.name for f in schema_fields(_SCHEMA)] == [
        "host", "threshold", "advanced", "advanced.retries", "advanced.api_key",
        "advanced.deep", "advanced.deep.verbose", "routes",
    ]
    assert [f.path for f in schema_fields(_SCHEMA)][5] == ("advanced", "deep")


def test_the_walk_passes_over_what_the_start_refuses():
    schema = {
        "port": "9000",
        "list_group": {"type": "group", "fields": ["retries"]},
        "no_fields": {"type": "group"},
        "inner": {"type": "group", "fields": {"mode": 5, "ok": {"type": "string"}}},
    }
    assert [f.name for f in schema_fields(schema)] == ["list_group", "no_fields", "inner", "inner.ok"]
    assert list(schema_fields(None)) == []
    assert list(schema_fields(["host"])) == []


def test_what_each_field_says_of_itself():
    fields = {f.name: f for f in schema_fields(_SCHEMA)}
    assert fields["host"].required and not fields["host"].is_login
    assert fields["advanced.api_key"].required and fields["advanced.api_key"].is_login
    assert not fields["advanced.retries"].required
    assert fields["advanced"].is_group and not fields["advanced"].required
    # A mapping_list row's login is not a field's: a row has no id to file it under.
    assert not fields["routes"].is_login


def test_the_type_table_is_the_documented_list():
    assert set(FIELD_TYPES) == {
        "string", "text", "integer", "float", "boolean", "select", "color",
        "state_key", "macro_ref", "device_ref", "command_ref", "group", "mapping_list",
    }


# --- the type check a save runs -----------------------------------------------------


def test_a_failure_inside_a_group_has_one_prefix_and_its_path():
    assert validate_plugin_config({"advanced": {"retries": "three"}}, _SCHEMA) == (
        "Plugin config validation failed: Config field 'advanced.retries' should be integer, got str"
    )


def test_every_failure_is_named_at_once():
    assert validate_plugin_config(
        {"host": 5, "advanced": {"deep": {"verbose": "yes"}}}, _SCHEMA,
    ) == (
        "Plugin config validation failed: Config field 'host' should be string, got int; "
        "Config field 'advanced.deep.verbose' should be boolean, got str"
    )


def test_a_decimal_field_is_checked():
    assert validate_plugin_config({"threshold": "high"}, _SCHEMA) == (
        "Plugin config validation failed: Config field 'threshold' should be float, got str"
    )
    # The form's number box sends 1 for "1", which arrives as an int.
    assert validate_plugin_config({"threshold": 1}, _SCHEMA) is None
    assert validate_plugin_config({"threshold": 0.25}, _SCHEMA) is None


def test_the_checks_the_save_has_always_made_still_hold():
    # A whole number field has always taken true and false.
    assert validate_plugin_config({"advanced": {"retries": True}}, _SCHEMA) is None
    # A value that is not set is not a wrong one.
    assert validate_plugin_config({"host": None, "advanced": {"retries": None}}, _SCHEMA) is None
    # A group whose saved value is not a dict is not looked inside.
    assert validate_plugin_config({"advanced": "x"}, _SCHEMA) is None
    # A setting the schema does not declare is the plugin's own.
    assert validate_plugin_config({"retries": "three"}, _SCHEMA) is None


@pytest.mark.parametrize("field_type", ["select", "text", "color", "state_key", "number", "password", "nope"])
def test_a_type_whose_value_the_table_does_not_check_takes_any_value(field_type):
    assert validate_plugin_config({"x": 7}, {"x": {"type": field_type}}) is None


# --- the required check ---------------------------------------------------------


def test_the_required_check_reads_each_field_at_its_path():
    assert missing_required_fields({"host": "h", "advanced": {"api_key": "k"}}, _SCHEMA) == []
    # A field written beside its group is not the group's.
    assert missing_required_fields({"host": "h", "api_key": "k"}, _SCHEMA) == [("advanced.api_key", "api_key")]
    # A group whose saved value is not a dict holds nothing.
    assert missing_required_fields({"host": "h", "advanced": "x"}, _SCHEMA) == [("advanced.api_key", "api_key")]


def test_a_required_field_left_blank_is_missing_as_a_device_s_is():
    """The settings form saves a box someone empties as "" (a number as
    null), so a required field typed in and cleared again is still unset:
    blank is None or text of nothing but spaces (``core/required_config``)."""
    blank = {"host": "  ", "advanced": {"api_key": None}}
    assert missing_required_fields(blank, _SCHEMA) == [("host", "Host"), ("advanced.api_key", "api_key")]
    assert missing_required_fields({"host": "", "advanced": {"api_key": "k"}}, _SCHEMA) == [("host", "Host")]
    schema = {"on": {"type": "boolean", "required": True}, "level": {"type": "integer", "required": True}}
    assert missing_required_fields({"on": False, "level": 0}, schema) == []


def test_each_missing_setting_is_named_by_its_label_in_the_order_the_form_shows_them():
    """The plugin's page says what is missing in the words its settings form
    shows, and the AI assistant is told the same: a field's label, else its
    own key, as the form draws a field with no label."""
    assert missing_required_fields({}, _SCHEMA) == [("host", "Host"), ("advanced.api_key", "api_key")]
    labelled = {"b": {"type": "string", "required": True, "label": "Second"},
                "a": {"type": "string", "required": True, "label": "  "}}
    assert missing_required_fields({}, labelled) == [("b", "Second"), ("a", "a")]


def test_a_required_field_the_form_hides_is_not_missing():
    """The settings form draws a field only where its visible_when holds, and
    a group's fields only where the group shows. The plugin acts on what the
    form shows, so the page's "Needs: ..." never names a field nobody can
    see or fill in."""
    schema = {
        "auth": {"type": "boolean", "default": False},
        "password": {"type": "string", "required": True, "label": "Password",
                     "visible_when": {"auth": True}},
        "tls": {"type": "group", "label": "TLS", "visible_when": {"auth": True},
                "fields": {"cert": {"type": "string", "required": True, "label": "Certificate"}}},
    }
    assert missing_required_fields({"auth": False}, schema) == []
    assert missing_required_fields({}, schema) == []
    assert missing_required_fields({"auth": True}, schema) == [
        ("password", "Password"), ("tls.cert", "Certificate"),
    ]


def test_a_required_login_saved_on_another_system_is_set():
    """A login the project marks as saved holds the marker. One this system
    does not have is asked for by the settings form's own login box
    (``needs_login``), not listed as missing."""
    assert missing_required_fields({"host": "h", "advanced": {"api_key": SAVED_LOGIN}}, _SCHEMA) == []


def test_the_required_names_enter_a_group_as_the_required_check_does():
    assert required_field_names(_SCHEMA) == ["host", "advanced.api_key"]
    assert [name for name, _ in missing_required_fields({}, _SCHEMA)] == required_field_names(_SCHEMA)


# --- the defaults an enable writes ----------------------------------------------------------


def test_the_defaults_sit_at_each_field_s_path():
    assert build_default_plugin_config(_SCHEMA) == {
        "threshold": 0.5,
        "advanced": {"retries": 3, "deep": {"verbose": False}},
        "routes": [],
    }


def test_a_group_is_made_even_when_nothing_inside_it_has_a_default():
    assert build_default_plugin_config({
        "a": {"type": "group", "fields": {"x": {"type": "string"}}},
        "b": {"type": "group", "fields": ["x"]},
        "c": {"type": "group"},
        "rows": {"type": "mapping_list", "default": [{"topic": "t"}]},
    }) == {"a": {}, "b": {}, "c": {}, "rows": [{"topic": "t"}]}


def test_a_default_is_a_copy_the_config_owns():
    schema = {"rows": {"type": "mapping_list", "default": [{"topic": "t"}]}}
    build_default_plugin_config(schema)["rows"].append({"topic": "u"})
    assert schema["rows"]["default"] == [{"topic": "t"}]


# --- the logins -------------------------------------------------------------------------


def test_the_logins_are_the_walk_s_login_fields():
    class _Acme:
        CONFIG_SCHEMA = _SCHEMA

    assert plugin_secrets.declared(_Acme).schema_fields == (("advanced", "api_key"),)
    assert plugin_secrets.unsupported_row_secrets(_SCHEMA) == ["routes.token"]
    assert plugin_secrets.unsupported_row_secrets(
        {"outer": {"type": "group", "fields": {"routes": _SCHEMA["routes"]}}},
    ) == ["outer.routes.token"]
