"""The simulator validator says a ``notifications:`` section works only when
the simulated device has somewhere to send it.

An HTTP or OSC device has no control link to push on, so its notifications
need the ``push:`` block's channel, and the simulator opens one only when the
block's target comes to something once the device's settings are filled in. The
validator asks the simulator's own rule, so the two are compared here for every
push type the driver contract knows.

Invented device (``acme_widget``) and synthetic payloads throughout.
"""

from __future__ import annotations

import pytest

from openavc.drivers.spec import PUSH_TYPE_KEYS
from openavc.simulator.push_channels import PUSH_KINDS
from openavc.simulator.validate import validate_yaml_driver
from openavc.simulator.yaml_auto import YAMLAutoSimulator

_PUSH = {
    "multicast": {"type": "multicast", "group": "{mcast_group}", "port": "{notify_port}"},
    "sse": {"type": "sse", "path": "{events_path}"},
    "udp_listener": {"type": "udp_listener", "port": "{notify_port}"},
    "tcp_listener": {"type": "tcp_listener", "port": 0},
    "http_listener": {"type": "http_listener"},
}
_FILLED = {"mcast_group": "239.1.1.1", "notify_port": 5000, "events_path": "/events"}


def _driver(push: dict | None, transport: str = "http", **settings) -> dict:
    definition = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "manufacturer": "Acme",
        "category": "utility",
        "version": "1.0.0",
        "author": "Test",
        "description": "Invented device for the notification channel check",
        "transport": transport,
        "default_config": {"host": "", "port": 80, **_FILLED, **settings},
        "config_schema": {
            "host": {"type": "string", "required": True, "label": "Address"},
            "port": {"type": "integer", "label": "Port"},
            "mcast_group": {"type": "string", "label": "Notification group"},
            "notify_port": {"type": "integer", "label": "Notification port"},
            "events_path": {"type": "string", "label": "Events path"},
        },
        "state_variables": {"level": {"type": "integer", "label": "Level"}},
        "responses": [{"match": r"^LVL (\d+)$", "set": {"level": "$1"}}],
        "commands": {},
        "simulator": {"initial_state": {"level": 5}, "notifications": {"level": "LVL {value}"}},
    }
    if push is not None:
        definition["push"] = push
    return definition


def _said(definition: dict, tmp_path) -> list[str]:
    import yaml

    path = tmp_path / "acme_widget.avcdriver"
    path.write_text(yaml.safe_dump(definition), encoding="utf-8")
    return [
        issue.message for issue in validate_yaml_driver(path).issues
        if issue.check == "notifications"
    ]


def test_a_multicast_group_left_blank_is_said_and_names_the_field(tmp_path):
    said = _said(_driver(_PUSH["multicast"], mcast_group=""), tmp_path)
    assert len(said) == 1
    assert "group '{mcast_group}'" in said[0]
    assert "port '" not in said[0]


def test_the_same_driver_with_the_group_set_says_nothing(tmp_path):
    assert _said(_driver(_PUSH["multicast"]), tmp_path) == []


def test_each_field_that_comes_to_nothing_is_named(tmp_path):
    blank = _driver(_PUSH["multicast"], mcast_group="10.0.0.1", notify_port="")
    [said] = _said(blank, tmp_path)
    assert "group '{mcast_group}' and port '{notify_port}'" in said


@pytest.mark.parametrize(("kind", "setting", "named"), [
    ("sse", {"events_path": "events"}, "path '{events_path}'"),
    ("udp_listener", {"notify_port": 0}, "port '{notify_port}'"),
])
def test_the_other_channels_with_a_target_are_judged_too(kind, setting, named, tmp_path):
    [said] = _said(_driver(_PUSH[kind], **setting), tmp_path)
    assert named in said


def test_a_device_that_pushes_on_its_control_link_needs_no_channel(tmp_path):
    """The simulator falls back to the control link when the block comes to
    nothing, so the message still goes out."""
    said = _said(_driver(_PUSH["multicast"], transport="udp", mcast_group=""), tmp_path)
    assert said == []


def test_every_push_type_of_the_contract_is_one_the_simulator_sends_on():
    assert set(PUSH_KINDS) == set(PUSH_TYPE_KEYS) == set(_PUSH)


@pytest.mark.parametrize("transport", ["http", "osc", "udp", "tcp"])
@pytest.mark.parametrize("settings", [{}, {"mcast_group": "", "notify_port": "", "events_path": ""}],
                         ids=["filled", "blank"])
@pytest.mark.parametrize("kind", [None, *_PUSH])
def test_the_validator_and_the_simulator_agree(kind, settings, transport, tmp_path):
    if kind == "sse" and transport != "http":
        pytest.skip("the driver contract refuses an event stream off HTTP")
    definition = _driver(_PUSH[kind] if kind else None, transport=transport, **settings)
    simulator = YAMLAutoSimulator("t", dict(definition["default_config"]), driver_def=definition)
    assert simulator._sends_notifications() is (not _said(definition, tmp_path))
