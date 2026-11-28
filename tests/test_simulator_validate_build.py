"""The simulator validator builds the simulator once per YAML driver, on every
transport, and reports a build that raises instead of passing the file.

A driver that validates but cannot be simulated is what an author meets only
when a simulated device refuses to start. The validator's checks that ask a
simulator (the reply framing) ask the one it built, and a build that raises is
an error naming the exception: before, the only build sat inside the framing
check, ran only for a delimited transport and dropped a failure unreported,
the framing finding with it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from openavc.simulator import yaml_auto
from openavc.simulator.validate import _validate_file, validate_yaml_driver

_TCP: dict[str, Any] = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "utility",
    "version": "1.0.0",
    "transport": "tcp",
    "delimiter": "\r",
    "default_config": {"host": "", "port": 4999},
    "state_variables": {"power": {"type": "integer", "label": "Power"}},
    "commands": {"query_power": {"label": "Query Power", "send": "PWR?\r"}},
    "responses": [{"match": r"PWR (\d)", "set": {"power": "$1"}}],
}

_HTTP: dict[str, Any] = {
    **_TCP,
    "transport": "http",
    "default_config": {"host": "", "port": 80},
    "commands": {"power_on": {"label": "Power On", "method": "POST", "path": "/api/power"}},
    "responses": [],
}
del _HTTP["delimiter"]

_UDP: dict[str, Any] = {**_TCP, "transport": "udp"}

_OSC: dict[str, Any] = {
    **_TCP,
    "transport": "osc",
    "default_config": {"host": "", "port": 10023},
    "commands": {"power_on": {"label": "Power On", "address": "/power", "args": [{"type": "i", "value": 1}]}},
    "responses": [],
}
del _OSC["delimiter"]

TRANSPORTS = {"tcp": _TCP, "http": _HTTP, "udp": _UDP, "osc": _OSC}


def _file(tmp_path: Path, definition: dict) -> Path:
    path = tmp_path / "acme_widget.avcdriver"
    path.write_text(yaml.safe_dump(definition), encoding="utf-8")
    return path


@pytest.fixture
def builds(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each simulator the validator builds, by driver id."""
    built: list[str] = []
    real = yaml_auto.YAMLAutoSimulator

    def counted(device_id: str, *args: Any, **kwargs: Any) -> Any:
        built.append(device_id)
        return real(device_id, *args, **kwargs)

    monkeypatch.setattr(yaml_auto, "YAMLAutoSimulator", counted)
    return built


@pytest.fixture
def raising_build(monkeypatch: pytest.MonkeyPatch) -> None:
    """A simulator build that raises, as one the checks have not foreseen would."""

    def refused(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("cannot read this part")

    monkeypatch.setattr(yaml_auto, "YAMLAutoSimulator", refused)


@pytest.mark.parametrize("transport", sorted(TRANSPORTS))
def test_the_validator_builds_the_simulator_once_on_every_transport(
    tmp_path: Path, builds: list[str], transport: str,
) -> None:
    result = validate_yaml_driver(_file(tmp_path, TRANSPORTS[transport]))
    assert builds == ["acme_widget"]
    assert not [i for i in result.errors if i.check == "simulator_build"]


@pytest.mark.parametrize("transport", sorted(TRANSPORTS))
def test_a_build_that_raises_is_reported(
    tmp_path: Path, raising_build: None, transport: str,
) -> None:
    result = validate_yaml_driver(_file(tmp_path, TRANSPORTS[transport]))
    built = [i for i in result.errors if i.check == "simulator_build"]
    assert [i.message for i in built] == [
        "The simulator cannot be built from this driver, so it cannot be "
        "simulated: RuntimeError: cannot read this part. Correct the part of the "
        "file this names; if the driver passes python -m openavc.drivers.check, "
        "report this message as an OpenAVC problem."
    ]
    assert not result.passed


def test_the_command_line_reports_a_build_that_raises(
    tmp_path: Path, raising_build: None,
) -> None:
    result = _validate_file(_file(tmp_path, _TCP), "yaml")
    assert not [i for i in result.errors if i.check == "contract"]
    assert [i.check for i in result.errors] == ["simulator_build"]


def test_the_framing_check_asks_the_simulator_the_validator_built(
    tmp_path: Path, builds: list[str],
) -> None:
    """An unterminated hand-written reply is still found, from the one build."""
    definition = {
        **_TCP,
        "simulator": {
            "initial_state": {"power": 1},
            "command_handlers": [{"match": r"PWR\?", "handler": 'respond("PWR 1")'}],
        },
    }
    result = validate_yaml_driver(_file(tmp_path, definition))
    assert builds == ["acme_widget"]
    assert [i.check for i in result.errors] == ["reply_framing"]
