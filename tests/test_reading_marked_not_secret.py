"""A status value its driver marks ``secret: false``, at every exit that masks
one by its name.

A value named like a credential (``token``, ``private``) reads ``***`` in the
cloud, the log, a problem report and a Device Audit. A device may give its own
id for a preset under such a name, so a driver marks that variable
``secret: false`` and each of those exits shows it. Everything it does not mark
stays masked. On an invented Acme device.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from openavc.audit.setting_reading import (
    StatusMask,
    shown_child_values,
    shown_status_records,
    shown_status_value,
    status_mask,
)
from openavc.cloud.state_relay import cloud_state_value
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore, _loggable
from openavc.drivers.base import BaseDriver
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.driver_loader import check_driver_definition
from openavc.drivers.python_info import check_python_driver_info
from openavc.drivers.secret_params import readings_marked_not_secret
from openavc.support.problem_report import Snapshot
from openavc.utils.log_redaction import (
    REDACTED,
    collect_secret_values,
    get_secret_registry,
    secret_config_keys,
)
from openavc.utils.secret_exits import named_secret_state

CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "masked_state_name_cases.json").read_text(encoding="utf-8")
)["cases"]

VARIABLES = {
    "scene_token": {"type": "string", "label": "Scene", "secret": False},
    "session_token": {"type": "string", "label": "Session"},
}
PRESET = {
    "label": "Preset",
    "id_format": {"type": "integer", "min": 1, "max": 20, "pad_width": 2},
    "state_variables": {
        "token": {"type": "string", "label": "Token", "secret": False},
        "auth_token": {"type": "string", "label": "Sign-in"},
    },
}
LAYER = {"label": "Layer", "id_format": {"type": "string"}, "dynamic": True, "state_variables": {}}

YAML_DRIVER = {
    "id": "acme_yaml", "name": "Acme Widget", "manufacturer": "Acme", "category": "utility",
    "transport": "tcp", "default_config": {"port": 1}, "commands": {}, "responses": [],
    "state_variables": VARIABLES,
    "child_entity_types": {"preset": PRESET},
}


class AcmeWidget(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_widget", "name": "Acme Widget", "manufacturer": "Acme", "category": "utility",
        "transport": "tcp", "state_variables": VARIABLES,
        "child_entity_types": {"preset": PRESET, "layer": LAYER},
    }

    async def send_command(self, command: str, params: dict[str, Any] | None = None) -> Any:
        return None


@pytest.fixture(autouse=True)
def _clean_registry():
    get_secret_registry().clear()
    yield
    get_secret_registry().clear()


def _running(cls: type = AcmeWidget, state: StateStore | None = None) -> BaseDriver:
    return cls("hall", {}, state or StateStore(), EventBus())


def _cloud(driver: BaseDriver, name: str) -> Any:
    key = f"device.hall.{name}"
    return cloud_state_value(key, driver.state.get(key))


@pytest.mark.parametrize("cls", [AcmeWidget, create_configurable_driver_class(YAML_DRIVER)], ids=["python", "yaml"])
def test_the_cloud_gets_a_marked_value_and_no_other(cls: type) -> None:
    driver = _running(cls)
    driver.set_states({"scene_token": "Scene_4", "session_token": "Tok-55aa"})
    driver.register_child("preset", 1, initial_state={"token": "Preset_1", "auth_token": "Tok-77ff"})
    assert _cloud(driver, "scene_token") == "Scene_4"
    assert _cloud(driver, "session_token") == REDACTED
    assert _cloud(driver, "preset.01.token") == "Preset_1"
    assert _cloud(driver, "preset.01.auth_token") == REDACTED


def test_the_cloud_is_told_the_marked_value_as_it_is_written() -> None:
    """The relay hears a change from inside the write, so the mark is known by then."""
    state = StateStore()
    heard: dict[str, Any] = {}
    state.subscribe("device.hall.*", lambda key, old, new, source: heard.update({key: cloud_state_value(key, new)}))
    driver = _running(state=state)
    driver.register_child("preset", 1, initial_state={"token": "Preset_1"})
    driver.set_state("scene_token", "Scene_4")
    assert heard["device.hall.preset.01.token"] == "Preset_1"
    assert heard["device.hall.scene_token"] == "Scene_4"


def test_a_sub_unit_that_brings_its_own_variables_marks_them_there() -> None:
    driver = _running()
    driver.register_child(
        "layer", "main", initial_state={"token": "Layer_9", "pin": "4417"},
        schema={"token": {"type": "string", "secret": False}, "pin": {"type": "string"}},
    )
    assert _cloud(driver, "layer.main.token") == "Layer_9"
    assert _cloud(driver, "layer.main.pin") == REDACTED


def test_a_value_kept_from_the_instance_before_is_shown_without_a_new_reading() -> None:
    state = StateStore()
    first = _running(state=state)
    first.register_child("preset", 1, initial_state={"token": "Preset_1"})
    get_secret_registry().forget("hall")
    second = _running(state=state)
    second.register_child("preset", 1)
    assert _cloud(second, "preset.01.token") == "Preset_1"


def test_a_device_taken_away_leaves_no_mark_for_the_next_one() -> None:
    driver = _running()
    driver.set_state("scene_token", "Scene_4")
    get_secret_registry().forget("hall")
    assert _cloud(driver, "scene_token") == REDACTED


def test_a_mark_counts_for_its_own_device_only() -> None:
    _running().set_state("scene_token", "Scene_4")
    assert cloud_state_value("device.lobby.scene_token", "Tok-55aa") == REDACTED
    assert cloud_state_value("var.scene_token", "Tok-55aa") == REDACTED


def test_a_driver_that_drops_the_mark_while_running_masks_the_next_value() -> None:
    driver = _running()
    driver.set_state("scene_token", "Scene_4")
    driver.DRIVER_INFO = {**driver.DRIVER_INFO, "state_variables": {"scene_token": {"type": "string"}}}
    driver.set_state("scene_token", "Tok-55aa")
    assert _cloud(driver, "scene_token") == REDACTED


def test_a_registered_secret_is_masked_in_a_marked_value() -> None:
    """The mark answers the name alone: a login the system holds never leaves."""
    driver = _running()
    get_secret_registry().add_runtime_secret("hall", "Lobby-7731")
    driver.set_state("scene_token", "Lobby-7731")
    assert _cloud(driver, "scene_token") == REDACTED


def test_a_setting_of_the_same_name_holds_the_same_value() -> None:
    """A setting that picks one of the device's own ids is shown with it; the
    login beside it, a name the driver marks nowhere and a username are not."""
    cls = type("AcmePicker", (AcmeWidget,), {"DRIVER_INFO": {
        **AcmeWidget.DRIVER_INFO,
        "state_variables": {**VARIABLES, "username": {"type": "string", "secret": False}},
        "config_schema": {"scene_token": {"type": "string"}, "auth_token": {"type": "string"}},
    }})
    config = {"scene_token": "Scene_4", "auth_token": "Tok-55aa", "username": "hallway", "password": "Lobby-7731"}
    driver = cls("hall", config, StateStore(), EventBus())
    driver.set_state("scene_token", "Scene_4")
    assert _cloud(driver, "scene_token") == "Scene_4"
    assert get_secret_registry().secrets_for("hall") == {"Tok-55aa", "hallway", "Lobby-7731"}
    readings = readings_marked_not_secret(cls.DRIVER_INFO)
    assert secret_config_keys(config, cls.DRIVER_INFO["config_schema"], readings) == {
        "auth_token", "username", "password",
    }


def test_a_setting_the_driver_marks_secret_stays_one_whatever_the_reading_says() -> None:
    schema = {"scene_token": {"type": "string", "secret": True}}
    config = {"scene_token": "Tok-55aa"}
    assert secret_config_keys(config, schema, {"scene_token"}) == {"scene_token"}
    assert collect_secret_values(config, schema, {"scene_token"}) == {"Tok-55aa"}


def test_the_log_shows_a_marked_value() -> None:
    driver = _running()
    driver.set_states({"scene_token": "Scene_4", "session_token": "Tok-55aa"})
    assert _loggable("device.hall.scene_token", "Scene_4") == "'Scene_4'"
    assert _loggable("device.hall.session_token", "Tok-55aa") == REDACTED


def test_a_problem_report_masks_what_is_not_marked() -> None:
    driver = _running()
    driver.set_states({"scene_token": "Scene_4", "session_token": "Tok-55aa"})
    driver.register_child("preset", 1, initial_state={"token": "Preset_1", "auth_token": "Tok-77ff"})
    held = SimpleNamespace(
        device_id="hall", state=driver.state.get_namespace("device.hall"), device_settings={},
        history=[{"key": "device.hall.preset.01.token", "old_value": "Preset_0", "new_value": "Preset_1"}],
    )
    assert Snapshot.state_secrets(held) == {"Tok-55aa", "Tok-77ff"}


def test_a_device_audit_shows_a_marked_value_from_the_declaration_alone() -> None:
    """Its report is written once the driver is gone, and the registry with it."""
    mask = status_mask(AcmeWidget.DRIVER_INFO)
    assert shown_status_value(mask, "scene_token", "Scene_4") == "Scene_4"
    assert shown_status_value(mask, "session_token", "Tok-55aa") == REDACTED
    assert shown_status_value(mask, "preset.01.token", "Preset_1") == "Preset_1"
    assert shown_status_value(mask, "relay.01.token", "Tok-77ff") == REDACTED
    assert shown_child_values(mask, {"preset": {"01": {"token": "Preset_1", "auth_token": "Tok-77ff"}}}) == {
        "preset": {"01": {"token": "Preset_1", "auth_token": REDACTED}},
    }
    assert shown_status_records(mask, [{"key": "preset.01.token", "old": None, "new": "Preset_1"}]) == [
        {"key": "preset.01.token", "old": None, "new": "Preset_1"},
    ]


def test_a_secret_setting_s_value_stays_masked_in_an_audit_whatever_the_mark() -> None:
    mask = StatusMask(secret=frozenset({"door_code"}), readings=frozenset({"door_code"}))
    assert shown_status_value(mask, "door_code", "7731") == REDACTED


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_which_names_are_masked(case: dict[str, Any]) -> None:
    assert named_secret_state(case["name"], "text") is case["masked"]


# ── The mark itself, where a driver is written and where one loads ──

_SAID = "secret can only be false"


def _marked(value: Any) -> dict[str, Any]:
    marked = {"token": {"type": "string", "label": "Token", "secret": value}}
    return {
        **YAML_DRIVER, "state_variables": marked,
        "child_entity_types": {"preset": {**PRESET, "state_variables": marked}},
    }


@pytest.mark.parametrize("check", [check_driver_definition, check_python_driver_info], ids=["yaml", "python"])
@pytest.mark.parametrize("value", [True, "no", 0, "false"])
def test_only_false_is_a_mark_and_a_driver_that_says_more_still_loads(check: Any, value: Any) -> None:
    written = check(_marked(value), strict=True).errors
    assert [message.split(":")[0] for message in written if _SAID in message] == [
        "State variable 'token'", "child_entity_types.preset.state_variables.token",
    ]
    assert len(written) == 2
    loaded = check(_marked(value))
    assert loaded.errors == []
    assert [message for message in loaded.notices if _SAID in message] == written


@pytest.mark.parametrize("check", [check_driver_definition, check_python_driver_info], ids=["yaml", "python"])
def test_the_mark_itself_passes(check: Any) -> None:
    assert check(_marked(False), strict=True).errors == []
