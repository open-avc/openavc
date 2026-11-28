"""The simulator validator judges a driver's template text as the simulator
built from the same file sends it.

For every shipped YAML driver with a ``simulator:`` section, each template
reply the driver's own lines draw and each ``notifications:`` message are
compared (``tests/simulated_templates.py``): the text the validator judges is
the text the simulator sends, and the ``{state.key}`` references the validator
says stay literal are the ones the simulator leaves, less a child a project
may add. Invented devices hold the cases the shipped files do not reach: a
scaled value, a child's value, a format spec, a hyphenated key, a reference to
nothing.

The same carve-out as tests/test_driver_round_trip_parity.py: a corpus-wide
sweep of a platform property that names no product. It cannot live in
openavc-drivers, whose CI carries no ``openavc`` package.
"""

from __future__ import annotations

import copy

import pytest
import yaml

from tests import gates
from tests.driver_library import DRIVERS_ROOT, yaml_driver_files
from tests.simulated_templates import Compared, compared


def _disagreements(found: list[Compared]) -> list[Compared]:
    return [c for c in found if c.judged != c.sent or c.said_literal != c.left_literal]


def _shipped() -> list[tuple[str, list[Compared]]]:
    found = []
    for path in yaml_driver_files():
        definition = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(definition, dict):
            found.append((path.stem, compared(definition)))
    return found


_FILES = list(yaml_driver_files()) if DRIVERS_ROOT.is_dir() else []


@gates.skipif_missing(
    gates.DRIVER_CORPUS, None if _FILES else f"no community drivers found at {DRIVERS_ROOT}",
)
def test_every_shipped_template_is_judged_as_its_simulator_sends_it():
    shipped = _shipped()
    wrong = [(name, c) for name, found in shipped for c in _disagreements(found)]
    assert not wrong, "\n".join(f"{name}: {c}" for name, c in wrong)
    # The sweep compares something: the shipped files' notifications and the
    # template replies their own lines draw.
    assert sum(len(found) for _name, found in shipped) >= 10


# ── invented devices ──

_BASE: dict = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "tcp",
    "delimiter": "\r\n",
    "state_variables": {
        "power": {"type": "boolean", "label": "Power"},
        "level": {"type": "number", "scale": 0.01, "label": "Level"},
        "out-1": {"type": "integer", "label": "Out 1"},
    },
    "child_entity_types": {
        "zone": {
            "label": "Zone",
            "id_format": {"type": "integer", "min": 1, "max": 4},
            "state_variables": {"gain": {"type": "number", "scale": 0.5, "label": "Gain"}},
            "instances": {"count": 2},
        },
    },
    "commands": {
        "level_query": {"send": "L?\r\n"},
        "zone_query": {"send": "Z?\r\n"},
        "out_query": {"send": "O?\r\n"},
        "missing_query": {"send": "M?\r\n"},
    },
    "responses": [{"match": "^L(-?\\d+)$", "set": {"level": "$1"}}],
}

_INVENTED: dict[str, tuple[dict, int]] = {
    "scaled, spec, child and hyphen in replies": ({
        "initial_state": {"level": -12.5, "out-1": 3},
        "command_handlers": [
            {"receive": "L\\?", "respond": "L{state.level} {state.level:+06d}"},
            {"receive": "Z\\?", "respond": "Z{state.zone.1.gain} {state.zone.2.gain:03d}"},
            {"receive": "O\\?", "respond": "O{state.out-1} P{state.power:d}"},
            {"receive": "M\\?", "respond": "M{state.nope} {state.zone.4.gain} {state.zone.1.nope}"},
        ],
    }, 4),
    "scaled, spec and missing in notifications": ({
        "initial_state": {"level": 0.5},
        "notifications": {
            "level": "L{value} {state.zone.1.gain:d}",
            "power": {"true": "P{value:d} {state.level}", "false": "P0 {state.missing}"},
            "out-1": "O{value:02d} {state.out-1:x}",
        },
    }, 4),
}


@pytest.mark.parametrize("name", sorted(_INVENTED))
def test_an_invented_template_is_judged_as_its_simulator_sends_it(name):
    section, expected_count = _INVENTED[name]
    definition = copy.deepcopy(_BASE)
    definition["simulator"] = copy.deepcopy(section)
    found = compared(definition)
    assert len(found) == expected_count, found
    assert not _disagreements(found), _disagreements(found)


def test_a_reference_to_nothing_is_said_and_left_alike():
    definition = copy.deepcopy(_BASE)
    definition["simulator"] = copy.deepcopy(_INVENTED["scaled, spec, child and hyphen in replies"][0])
    (missing,) = [c for c in compared(definition) if c.where == "reply to 'M?'"]
    assert missing.said_literal == missing.left_literal == {"{state.nope}", "{state.zone.1.nope}"}
    assert "{state.zone.4.gain}" in missing.sent
