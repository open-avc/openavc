"""Regression tests for the Driver Builder's action rules (validateDriver.ts)
and the Actions editor's pure helpers (actionsEditorHelpers.ts).

A driver can promote commands to Quick Action buttons (``actions`` +
legacy ``quick_actions``) and declare a browser-reachable web interface
(``web_ui``). Every rule about what those blocks may contain — unique ids,
kinds and availabilities from the contract tables, a command action that
resolves, visible_when conditions with a key and a known operator — is the
platform's, and comes back from ``POST /api/driver-definitions/validate``
(tested in test_driver_definition_validate.py, word for word against the save
path). The Builder used to mirror all of it in TypeScript; that copy is gone.

What is left here, and what these tests cover: the placeholder advice for link
URLs and a web_ui template (a warning — the platform substitutes {host},
{port} and config fields, and leaves anything else verbatim in the opened
URL), that a valid actions block raises nothing at all, and the Actions
editor's pure helpers (quick_actions conversion, visible_when mode detection,
condition-value coercion). Bundles the real TypeScript with the esbuild in
openavc/web/programmer/node_modules. Skips when the Node toolchain or esbuild is
absent rather than failing the Python-only CI gate.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests import gates

# Repo root = openavc/ (this file is openavc/tests/test_driver_builder_actions.py).
OPENAVC_ROOT = Path(__file__).resolve().parents[1]

HARNESS = OPENAVC_ROOT / "tests" / "fixtures" / "driver_builder_actions_harness.cjs"
BUILDER_DIR = (
    OPENAVC_ROOT / "openavc" / "web" / "programmer" / "src" / "components" / "driver-builder"
)
VALIDATOR = BUILDER_DIR / "validateDriver.ts"
HELPERS = BUILDER_DIR / "actionsEditorHelpers.ts"
BLOCK_EDIT = BUILDER_DIR.parent / "shared" / "conditionBlockEdit.ts"
NODE_MODULES = OPENAVC_ROOT / "openavc" / "web" / "programmer" / "node_modules"
ESBUILD_DIR = NODE_MODULES / "esbuild"


def _toolchain_reason() -> str | None:
    if shutil.which("node") is None:
        return "node not installed"
    if not ESBUILD_DIR.is_dir():
        return "esbuild not installed (run `npm ci` in openavc/web/programmer)"
    if not HARNESS.is_file():
        return "driver builder actions harness missing"
    if not VALIDATOR.is_file():
        return "validateDriver.ts missing"
    if not HELPERS.is_file():
        return "actionsEditorHelpers.ts missing"
    if not BLOCK_EDIT.is_file():
        return "conditionBlockEdit.ts missing"
    return None


@pytest.fixture(scope="module")
def actions_results() -> dict:
    reason = _toolchain_reason()
    if reason:
        gates.skip_or_fail(gates.NODE, reason)
    proc = subprocess.run(
        ["node", str(HARNESS), str(VALIDATOR), str(HELPERS), str(BLOCK_EDIT)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(OPENAVC_ROOT),
        env={**os.environ, "NODE_PATH": str(NODE_MODULES)},
        timeout=120,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"driver builder actions harness crashed (rc={proc.returncode}):\n{proc.stderr}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:  # pragma: no cover - defensive
        raise AssertionError(
            f"could not parse harness output:\n{proc.stdout}\n---\n{proc.stderr}"
        ) from exc


# One pytest case per harness scenario, so a failure names the exact behaviour.
SCENARIOS = [
    "actions_clean_ok",
    "action_link_no_url_ok",
    "quick_actions_ok",
    "web_ui_unknown_placeholder_warning",
    "web_ui_known_placeholders_ok",
    "link_url_unknown_placeholder_warning",
    "convert_quick_appends_and_skips",
    "convert_quick_edge_inputs",
    "visible_when_mode_matrix",
    "coerce_condition_value_matrix",
    "extra_keys_preserved",
]


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_driver_builder_actions(actions_results: dict, scenario: str) -> None:
    assert scenario in actions_results, f"harness did not report {scenario}"
    outcome = actions_results[scenario]
    assert outcome["pass"], f"{scenario} failed: detail={outcome.get('detail')!r}"
