"""Every shipped driver's commands preview as the bytes they send.

A corpus-wide platform-contract sweep: the dry run builds each command with
the real runtime, so for the whole shipped library the preview and the wire
are the same thing by construction. This proves it by measurement rather than
by inspection, and it is the standing guard against the preview ever being
re-derived somewhere else — a second implementation would show up here as a
placeholder the wire resolved and the preview did not.

The sweep names no product and asserts nothing device-specific: it reads the
declared commands, supplies values their own schemas accept, and checks the
result against the format-spec rules the substituter documents. It resolves
the library through OPENAVC_DRIVERS_ROOT, falling back to the workspace
sibling, and a run that promised the corpus fails instead of collecting an
empty sweep.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from openavc.api.models import TestCommandRequest
from openavc.api.routes.driver_test import _dry_run_command
from openavc.drivers import compiled_protocol
from openavc.drivers.declared_names import substitution_names
from openavc.drivers.needed_params import params_as_sent
from openavc.drivers.spec import PLACEHOLDER
from tests import gates
from tests.driver_library import DRIVERS_ROOT, yaml_driver_files

OPENAVC_ROOT = Path(__file__).resolve().parents[1]
BUILTIN_DEFINITIONS = OPENAVC_ROOT / "openavc" / "drivers" / "definitions"

# Fields of a command that the send path substitutes and puts on the wire.
TEMPLATE_FIELDS = ("send", "address", "path", "body")

# A magic-packet command reads the MAC from a config field; the harness
# supplies one the way an integrator types it in, so the packet can build.
SAMPLE_MAC = "02:00:5e:00:53:01"


def _discover_driver_files() -> list[Path]:
    """Every shipped .avcdriver: the built-in generics plus the library."""
    return sorted(BUILTIN_DEFINITIONS.rglob("*.avcdriver")) + yaml_driver_files()


DRIVER_FILES = _discover_driver_files()


def _templates(cmd: dict[str, Any]) -> list[str]:
    """Every substituted string in one command definition."""
    out = [cmd[f] for f in TEMPLATE_FIELDS if isinstance(cmd.get(f), str)]
    for arg in cmd.get("args") or []:
        if isinstance(arg, dict) and isinstance(arg.get("value"), str):
            out.append(arg["value"])
    for key in ("query_params", "headers"):
        block = cmd.get(key)
        if isinstance(block, dict):
            out += [v for v in block.values() if isinstance(v, str)]
    udp = cmd.get("udp")
    if isinstance(udp, dict):
        out += [udp[f] for f in ("payload", "host", "port") if isinstance(udp.get(f), str)]
    return out


def _command_config(cmd: dict[str, Any]) -> dict[str, Any]:
    """Config a command needs beyond the connection: the MAC a wake reads."""
    udp = cmd.get("udp")
    if isinstance(udp, dict) and isinstance(udp.get("magic_packet"), str):
        return {udp["magic_packet"]: SAMPLE_MAC}
    return {}


def _synthesize(pdef: Any) -> Any:
    """A value the command's own param schema accepts, or None if unclear.

    Deliberately conservative: a param this can't satisfy is simply not
    supplied. An optional one's placeholder is left unresolved, as the
    runtime leaves it, so the command still previews and the assertions
    below only ever speak about params that were supplied; a required one is
    named and the command skipped (``_unsatisfiable_required``).
    """
    if not isinstance(pdef, dict):
        return None
    if pdef.get("default") is not None:
        return pdef["default"]

    options = pdef.get("values")
    if isinstance(options, list) and options:
        first = options[0]
        return first.get("value") if isinstance(first, dict) else first

    ptype = pdef.get("type", "string")
    if ptype in ("integer", "number", "float"):
        low, high = pdef.get("min"), pdef.get("max")
        if isinstance(low, (int, float)):
            value = low
        elif isinstance(high, (int, float)):
            value = min(1, high)
        else:
            value = 1
        return int(value) if ptype == "integer" else value
    if ptype == "boolean":
        return True
    if pdef.get("pattern"):
        # Only supply a string when the declared regex actually accepts it.
        for candidate in ("1", "A", "test"):
            try:
                if re.fullmatch(pdef["pattern"], candidate):
                    return candidate
            except re.error:
                return None
        return None
    return "1"


def _command_params(cmd: dict[str, Any]) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for name, pdef in (cmd.get("params") or {}).items():
        value = _synthesize(pdef)
        if value is not None:
            params[name] = value
    return params


def _unsatisfiable_required(
    doc: dict[str, Any], command: str, cmd: dict[str, Any], params: dict[str, Any],
) -> list[str]:
    """Required params `_synthesize` could not produce a value for, required
    as the runtime reads it: declared so, or a param the command sends with
    no default and nothing else to fill it (`needed_params`)."""
    as_sent = params_as_sent(command, cmd, doc.get("commands"), substitution_names(doc))
    return [
        name
        for name, pdef in (as_sent or {}).items()
        if isinstance(pdef, dict) and pdef.get("required") and params.get(name) is None
    ]


def _previewable_commands(doc: dict[str, Any]) -> list[tuple[str, dict]]:
    """Commands the Builder can preview: declared, and not bridge-routed.

    An `ir:` command emits through a bound bridge rather than a transport of
    its own, so there is no wire for this endpoint to record.
    """
    out = []
    for name, cmd in (doc.get("commands") or {}).items():
        if isinstance(cmd, dict) and not cmd.get("ir"):
            out.append((name, cmd))
    return out


async def _preview(
    doc: dict[str, Any], name: str, params: dict, config: dict | None = None
) -> dict:
    return await _dry_run_command(
        TestCommandRequest(
            host="192.0.2.10",
            port=1 if doc.get("transport") != "serial" else "/dev/null",
            transport=doc.get("transport", "tcp"),
            definition=doc,
            command_name=name,
            params=params,
            config_overrides=config or {},
            dry_run=True,
        )
    )


@gates.skipif_missing(
    gates.DRIVER_CORPUS,
    None if len(DRIVER_FILES) > 4 else f"no community drivers found at {DRIVERS_ROOT}",
)
@pytest.mark.parametrize("driver_path", DRIVER_FILES, ids=lambda p: p.name)
async def test_every_command_previews_as_the_runtime_builds_it(driver_path: Path):
    """Each command previews, and resolves every placeholder it was given.

    A placeholder still standing for a param that was supplied means the
    preview stopped being the send.
    """
    doc = yaml.safe_load(driver_path.read_text(encoding="utf-8"))
    assert isinstance(doc, dict), f"{driver_path.name} is not a YAML mapping"

    failures: list[str] = []
    previewed = 0
    unsatisfiable: list[str] = []

    for name, cmd in _previewable_commands(doc):
        params = _command_params(cmd)
        # A required param this harness cannot invent a value for (a free-text
        # field behind a regex it can't solve) is now refused by the runtime
        # gate rather than left standing, so there is no preview to assert on.
        # Named rather than dropped: a sweep that quietly stops reaching
        # commands reports clean for the wrong reason.
        missing = _unsatisfiable_required(doc, name, cmd, params)
        if missing:
            unsatisfiable.append(f"{name}({', '.join(missing)})")
            continue
        result = await _preview(doc, name, params, _command_config(cmd))
        if not result["success"]:
            failures.append(f"{name}: {result['error']}")
            continue
        previewed += 1

        shown = " ".join(
            str(part)
            for part in (result.get("wire"), result.get("body"), result.get("headers"))
            if part
        )
        for template in _templates(cmd):
            for match in PLACEHOLDER.finditer(template):
                if match.group(1) not in params:
                    continue  # unsupplied: the runtime leaves it standing too
                if match.group(0) in shown:
                    failures.append(
                        f"{name}: {match.group(0)} survived into the preview "
                        f"({shown!r}) — the preview is no longer the send"
                    )

    assert not failures, f"{driver_path.name}:\n  " + "\n  ".join(failures)
    assert previewed or not _previewable_commands(doc), (
        f"{driver_path.name}: no command previewed"
        + (f" ({len(unsatisfiable)} skipped: {', '.join(unsatisfiable)})"
           if unsatisfiable else "")
    )


def _format_spec_commands(path: Path) -> list[tuple[str, dict, str, str]]:
    """(command, definition, param, spec) for each format spec in a command."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(doc, dict):
        return []
    found = []
    for name, cmd in _previewable_commands(doc):
        for template in _templates(cmd):
            for match in PLACEHOLDER.finditer(template):
                if match.group(2):
                    found.append((name, doc, match.group(1), match.group(2)))
    return found


def _on_the_wire(value: Any, pdef: Any) -> Any:
    """The value a parameter puts on the wire before its format spec: the
    device's word from its `map`, else the value through its `scale` /
    `offset` (unchanged when it declares neither). The same two shared
    functions the runtime's send calls, in the same order."""
    if not isinstance(pdef, dict):
        return value
    word = compiled_protocol.map_word(value, pdef.get("map"))
    if word is not None:
        return word
    return compiled_protocol.value_to_wire(value, pdef)


def _drivers_using_format_specs() -> list[Path]:
    return [p for p in DRIVER_FILES if _format_spec_commands(p)]


FORMAT_SPEC_DRIVERS = _drivers_using_format_specs()


@gates.skipif_missing(
    gates.DRIVER_CORPUS,
    None if len(DRIVER_FILES) > 4 else f"no community drivers found at {DRIVERS_ROOT}",
)
@pytest.mark.parametrize(
    "driver_path", FORMAT_SPEC_DRIVERS, ids=lambda p: p.name
)
async def test_format_specs_render_formatted_not_verbatim(driver_path: Path):
    """The case the deleted TypeScript preview got wrong, over real drivers.

    `{level:02X}` has to reach the preview as the runtime formats it. The
    oracle is Python's own format(), which is what the substituter calls —
    not a second parser of the spec grammar. It formats the value the
    parameter puts on the wire, as the send does: a gain of -18 dB declared
    with `offset: -18` and sent as `{gain:03d}` goes out as `000`.

    The driver list is derived from the corpus at collection time, so a new
    driver using a format spec is covered the day it lands.
    """
    failures: list[str] = []
    for name, doc, param, spec in _format_spec_commands(driver_path):
        cmd = doc["commands"][name]
        params = _command_params(cmd)
        if param not in params:
            continue
        result = await _preview(doc, name, params)
        assert result["success"], f"{name}: {result['error']}"

        shown = " ".join(
            str(part)
            for part in (result.get("wire"), result.get("body"))
            if part
        )
        try:
            expected = format(
                _on_the_wire(params[param], (cmd.get("params") or {}).get(param)), spec
            )
        except (ValueError, TypeError):
            continue  # the driver's own spec/type pairing, not our business
        if expected not in shown:
            failures.append(
                f"{name}: expected {{{param}:{spec}}} to render as {expected!r}, "
                f"preview was {shown!r}"
            )
    assert not failures, f"{driver_path.name}:\n  " + "\n  ".join(failures)


@gates.skipif_missing(
    gates.DRIVER_CORPUS,
    None if len(DRIVER_FILES) > 4 else f"no community drivers found at {DRIVERS_ROOT}",
)
def test_the_format_spec_sweep_actually_covers_something():
    """A derived list that quietly became empty would pass every case above."""
    assert FORMAT_SPEC_DRIVERS, (
        "no shipped driver uses a format spec in a command — either the "
        "corpus changed or the detection above stopped working"
    )
