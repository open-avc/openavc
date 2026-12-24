"""The device keys the platform writes for every device have one home
(drivers/spec.py PLATFORM_DEVICE_KEYS, which core/device_info.py re-exports),
and both lists that skip them read it: the AI's property check and the device
audit. The driver check reads it too: no driver declares a state variable of
that name, in either format."""

from __future__ import annotations

import inspect
import re

import pytest

from openavc.audit.observe import is_platform_key
from openavc.cloud.tools.ui_lookups import undeclared_state_property
from openavc.core.device_info import PLATFORM_DEVICE_KEYS
from openavc.core.device_manager import DeviceManager
from openavc.drivers.avcdriver_semantic import check_driver_definition
from openavc.drivers.python_info import UNEVALUATED, check_python_driver_info
from openavc.drivers.spec import PLATFORM_STATE_PROPS

# A state key the manager names: f"device.{device_id}.connected" and the like,
# or one it writes through its door for a part of the presence word
# (self._set_device_state(device_id, "paused", True)).
_KEY = re.compile(r'f"device\.\{\w+\}\.(\w+)"')
_DOOR_KEY = re.compile(r'_set_device_state\(\s*\w+,\s*"(\w+)"')


def _keys_the_manager_names() -> set[str]:
    """Every device.<id>.<key> literal in DeviceManager's module and the
    mixins it is built from, and every key it writes through its door."""
    modules = {inspect.getmodule(cls) for cls in DeviceManager.__mro__}
    sources = [inspect.getsource(m) for m in modules if m and m.__name__.startswith("openavc.")]
    return {key for source in sources for pattern in (_KEY, _DOOR_KEY) for key in pattern.findall(source)}


def test_the_list_is_every_key_the_device_manager_names():
    named = _keys_the_manager_names()
    assert named, "the scan found no device keys at all; the pattern no longer matches the code"
    assert sorted(named - PLATFORM_DEVICE_KEYS) == [], "written by the device manager, missing from the list"
    assert sorted(PLATFORM_DEVICE_KEYS - named) == [], "on the list, never written by the device manager"


@pytest.mark.parametrize("key", sorted(PLATFORM_DEVICE_KEYS))
def test_the_audit_never_counts_a_platform_key_as_a_change(key):
    assert is_platform_key(key)


class _Amp:
    DRIVER_INFO = {"id": "acme_widget", "state_variables": {"level": {"type": "float"}}}
    config = None


class _Devices:
    def get_driver(self, device_id):
        return _Amp() if device_id == "amp" else None


@pytest.mark.parametrize("key", sorted(PLATFORM_DEVICE_KEYS))
def test_the_ai_never_calls_a_platform_key_undeclared(key):
    assert undeclared_state_property(_Devices(), ["amp"], f"device.amp.{key}") is None


def test_the_ai_still_calls_a_name_the_driver_does_not_declare_undeclared():
    assert undeclared_state_property(_Devices(), ["amp"], "device.amp.levl") == {"level"}


def _declaring(name: str, **var) -> dict:
    return {
        "id": "acme_widget", "name": "Acme Widget", "manufacturer": "Acme",
        "category": "utility", "transport": "tcp",
        "state_variables": {name: {"type": "string", "label": "Reading", **var}},
        "child_entity_types": {
            "zone": {"label": "Zone", "state_variables": {name: {"type": "string"}}},
        },
    }


def _said(name: str) -> str:
    return (
        f"State variable '{name}': OpenAVC writes '{name}' itself on every device, so the "
        f"driver's value and OpenAVC's would replace each other. Name it for what it "
        f"reports, such as 'unit_{name}'"
    )


@pytest.mark.parametrize("check", [check_driver_definition, check_python_driver_info])
@pytest.mark.parametrize("key", sorted(PLATFORM_DEVICE_KEYS - PLATFORM_STATE_PROPS))
def test_a_state_variable_named_as_a_platform_key_is_refused_where_a_driver_is_written(key, check):
    """A driver's own ``paused`` holds its device as if somebody had paused
    it. A child's is its own key and draws nothing. A driver already
    installed still loads and says so."""
    assert check(_declaring(key), strict=True).errors == [_said(key)]
    loaded = check(_declaring(key))
    assert (loaded.errors, loaded.notices) == ([], [_said(key)])


@pytest.mark.parametrize("check", [check_driver_definition, check_python_driver_info])
@pytest.mark.parametrize("name", [*sorted(PLATFORM_STATE_PROPS), "playback_paused"])
def test_a_name_the_driver_may_write_draws_nothing(name, check):
    assert check(_declaring(name), strict=True).errors == []


def test_a_name_is_judged_beside_a_definition_built_in_code():
    info = _declaring("paused")
    info["state_variables"]["paused"] = UNEVALUATED
    assert check_python_driver_info(info, strict=True).errors == [_said("paused")]
