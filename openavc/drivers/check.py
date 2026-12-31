"""Contract-check one driver file from a terminal.

    python -m openavc.drivers.check path/to/driver.py
    python -m openavc.drivers.check path/to/driver.avcdriver
    python -m openavc.drivers.check path/to/drivers/        # whole directory

Works on any path. It needs no repo layout, no ``manufacturers.json`` and no
catalog, so a driver written for one job — or one that will never be
contributed — can be checked the same way a catalog driver is.

Why this exists: every gate that knows the driver contract used to sit
somewhere the author of a Python driver could not reach. ``build_index.py
--check`` lives in the community catalog repo and validates the whole catalog
against its manufacturer registry; ``openavc.simulator.validate`` takes any path but
checks driver-to-simulator parity, not the contract; the strict save-time
validation runs inside the Programmer IDE. A YAML author at least gets live
editor feedback from the ``# yaml-language-server:`` schema line — there is no
equivalent for a ``DRIVER_INFO`` dict, so the command line is the only place a
Python author can be told anything before runtime.

It defines no rules of its own. Every verdict comes from the same functions
the save doors, the loader and the catalog already call:

    .avcdriver   driver_loader.validate_driver_definition(..., strict=True)
                 — the whole rule set (unknown keys, cross-field rules, the
                 discovery block), exactly as the Builder's save runs it —
                 plus avcdriver_semantic.validate_driver_warnings, the
                 warnings the Builder shows beside the errors
    .py          python_info.extract_python_driver_info_full  ->
                 python_info.python_driver_refusals (a key the contract
                 does not declare, then python_driver_info_issues' strict
                 verdict, as the Code view's save asks it), plus the
                 warnings both kinds of driver draw, on the values the source
                 reader saw (python_info.holds_unread): driver_warnings'
                 credential_name_warnings, undeclared_color_warnings and
                 high_byte_warnings
    _sim.py      simulator_info.check_simulator_file, for a driver's
                 companion simulator (<driver>_sim.py, checked with the
                 driver, each finding opening with its file's name) and for
                 a simulator named on its own; an unknown key there is a
                 warning, not an error (the module says why)
    _collections.json   core/driver_collections_check.collection_errors, for the
                 collections beside a driver of either kind, checked with the
                 driver, each finding opening with their file's name

Posture is the authoring one: unknown keys are errors here, as they are at
save and at catalog publish, not the warnings the runtime loader settles for.
The loader is lenient on purpose — a driver written for a newer platform must
not vanish at load and take its devices offline — but a checker has no device
to protect.

Coverage is reported, never implied. A file it cannot read is an error, not a
skip; a Python value it cannot evaluate is named, and so is every check the
one skip left out because of it (``python_driver_reference_skips``); and the
two structural checks that need the loaded class are listed rather than
silently passed. A
check that raises on one file is that file's error, so a folder's other files
are still reported.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from openavc.drivers.driver_file_kind import collections_file, is_driver_file
from openavc.drivers.driver_warnings import (
    credential_name_warnings, high_byte_warnings, undeclared_color_warnings,
)
from openavc.drivers.python_driver_class import declares_driver_info
from openavc.drivers.python_info import (
    CLASS_DEPENDENT_CHECKS,
    ExtractError,
    extract_python_driver_info_full,
    holds_unread,
    python_driver_refusals,
    python_driver_reference_skips,
)
from openavc.drivers.simulator_info import check_simulator_file, companion_simulator
from openavc.drivers.spec import without_null_sections

@dataclass
class FileCheckResult:
    """What the contract check found in one file."""

    path: Path
    kind: str  # "yaml" | "python" | "simulator" | "unknown"
    errors: list[str] = field(default_factory=list)
    # Findings that never block anything: the list the Driver Builder shows
    # beside the errors. They never change the exit code.
    warnings: list[str] = field(default_factory=list)
    # Notes are coverage statements, not defects: places the check could not
    # reach. They never change the exit code, and they are never omitted.
    notes: list[str] = field(default_factory=list)
    # False when the file could not be parsed far enough to check anything.
    readable: bool = True

    @property
    def ok(self) -> bool:
        return not self.errors


def check_driver_file(path: Path) -> FileCheckResult:
    """Run the driver contract over one file.

    The single entry point for every caller — the CLI below,
    ``openavc.simulator.validate``, and any other door that wants the contract verdict
    on a path. Callers decide how to print it and what to exit with; they do
    not re-derive it. It never raises: a check that does is this file's error.
    """
    kind = _kind_of(path)
    if kind is None:
        return _unsupported(path)
    try:
        return _CHECKS[kind](path)
    except Exception as exc:  # one file the check cannot take is that file's error
        return FileCheckResult(
            path, kind, errors=[f"could not be checked ({exc})"], readable=False
        )


_KINDS = {".avcdriver": "yaml", ".py": "python"}


def _kind_of(path: Path) -> str | None:
    """Which check a file gets: a simulator by its companion name, else a
    driver by its extension."""
    if path.name.endswith("_sim.py"):
        return "simulator"
    return _KINDS.get(path.suffix)


def _unsupported(path: Path) -> FileCheckResult:
    return FileCheckResult(
        path,
        "unknown",
        errors=[
            f"unsupported file type '{path.suffix or path.name}'; expected "
            f".avcdriver (YAML) or .py (Python)"
        ],
        readable=False,
    )


def _check_yaml_driver(path: Path) -> FileCheckResult:
    result = FileCheckResult(path, "yaml")
    try:
        driver_def = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        result.errors.append(f"could not read as YAML: {exc}")
        result.readable = False
        return result
    if not isinstance(driver_def, dict):
        result.errors.append("top-level YAML must be a mapping")
        result.readable = False
        return result

    # Imported here, not at module scope: the discovery-block check pulls in
    # the discovery engine, and this module stays cheap to import.
    from openavc.drivers.avcdriver_semantic import validate_driver_warnings
    from openavc.drivers.driver_loader import validate_driver_definition

    result.errors.extend(validate_driver_definition(driver_def, strict=True))
    result.warnings.extend(validate_driver_warnings(driver_def))
    if result.ok:
        from openavc.drivers.yaml_driver_info import driver_info_for

        _add_collection_findings(result, driver_info_for(without_null_sections(driver_def)))
    return result


def _check_simulator(path: Path) -> FileCheckResult:
    """A simulator named on its own: its ``SIMULATOR_INFO``."""
    result = FileCheckResult(path, "simulator")
    _add_simulator_findings(result, path, "")
    return result


def _with_companion_simulator(result: FileCheckResult) -> FileCheckResult:
    """A driver's findings, then its companion simulator's, each of those
    opening with the simulator file's name."""
    sim_path = companion_simulator(result.path)
    if sim_path.is_file():
        _add_simulator_findings(result, sim_path, f"{sim_path.name}: ")
    return result


def _add_simulator_findings(result: FileCheckResult, sim_path: Path, prefix: str) -> None:
    verdict = check_simulator_file(sim_path)
    result.errors.extend(prefix + message for message in verdict.errors)
    result.warnings.extend(prefix + message for message in verdict.warnings)
    result.notes.extend(f"{prefix}not checked: {skip}" for skip in verdict.skipped)


def _add_collection_findings(result: FileCheckResult, info: dict) -> None:
    """What the collections beside a driver do that the driver does not."""
    name = collections_file(result.path.name)
    if not result.path.with_name(name).is_file():
        return
    # Here for the reason above: only a driver with collections needs them read.
    from openavc.core.driver_collections_check import collection_errors

    is_whole = not any(holds_unread(info.get(section)) for section in _WHAT_A_DRIVER_HAS)
    found = collection_errors(result.path, info, is_whole=is_whole)
    result.errors.extend(f"{name}: {message}" for message in found)
    if not is_whole:
        result.notes.append(
            f"not checked: that the driver has what {name} uses, since some of its "
            "commands or statuses could not be read from the source"
        )


_WHAT_A_DRIVER_HAS = ("commands", "state_variables", "child_entity_types")


def _check_python_driver(path: Path) -> FileCheckResult:
    result = FileCheckResult(path, "python")
    try:
        info, unevaluated = extract_python_driver_info_full(path)
    except (OSError, ExtractError) as exc:
        # Not a skip. A file the checker cannot read is a file the checker
        # cannot vouch for, and saying nothing about it reads as a pass.
        message = str(exc)
        prefix = f"{path.name}: "
        result.errors.append(
            message[len(prefix):] if message.startswith(prefix) else message
        )
        result.readable = False
        return result

    result.errors.extend(python_driver_refusals(info))
    result.warnings.extend(credential_name_warnings(info, _seen_whole))
    result.warnings.extend(undeclared_color_warnings(info, _seen_whole))
    result.warnings.extend(message for _, message in high_byte_warnings(info, python=True))

    if result.ok:
        _add_collection_findings(result, info)

    for skip in python_driver_reference_skips(info):
        result.notes.append(f"not checked: {skip}")

    if unevaluated:
        result.notes.append(
            f"{len(unevaluated)} value(s) could not be read from the source "
            f"(built from a constant, a call or a comprehension); keys nested "
            f"under them are unchecked: {', '.join(unevaluated)}"
        )
    skipped = _class_dependent_notes(info)
    if skipped:
        result.notes.append(
            f"{len(skipped)} check(s) skipped, they need the loaded driver "
            f"class: {'; '.join(skipped)}"
        )
    return result


def _seen_whole(place: str, unit: object) -> bool:
    """Whether the source reader saw ``unit`` whole, the one value a warning
    on a Python driver is judged on (``python_info.holds_unread``)."""
    return not holds_unread(unit)


def _class_dependent_notes(info: dict) -> list[str]:
    """Which class-dependent checks this driver would have been subject to.

    Reported only when the declaration that triggers one is present, so the
    note names a real gap rather than boilerplate on every file.
    """
    skipped: list[str] = []
    actions = info.get("actions")
    if isinstance(actions, list) and any(
        isinstance(a, dict) and a.get("kind") == "setup" for a in actions
    ):
        skipped.append(CLASS_DEPENDENT_CHECKS[0])
    if isinstance(info.get("device_settings"), dict) and info["device_settings"]:
        skipped.append(CLASS_DEPENDENT_CHECKS[1])
    return skipped


_CHECKS = {
    "yaml": lambda path: _with_companion_simulator(_check_yaml_driver(path)),
    "python": lambda path: _with_companion_simulator(_check_python_driver(path)),
    "simulator": _check_simulator,
}


# Directories a driver never lives in. Without this a walk of a driver repo
# picks up its own test suite: a driver test defines a stub base class carrying
# `DRIVER_INFO: dict = {}`, which is a real declaration by any honest reading of
# the source — 55 of them in the community repo today.
NON_DRIVER_DIRS = frozenset(
    {"__pycache__", ".git", ".venv", "venv", "node_modules", "tests", "test"}
)


def _is_test_module(path: Path) -> bool:
    return path.name == "conftest.py" or path.name.startswith("test_")


@dataclass
class DirectoryScan:
    """What a directory walk found, and what it passed over."""

    files: list[Path] = field(default_factory=list)
    # Files that declare a DRIVER_INFO but sit where a driver never does.
    # Counted and reported rather than dropped: an unexplained skip and a
    # clean pass look identical from the outside.
    skipped: list[Path] = field(default_factory=list)


def scan_for_drivers(path: Path) -> DirectoryScan:
    """Driver files under a path (or the file itself).

    A file named explicitly is always checked, whatever is in it — naming a
    path and being told nothing about it is the failure mode this command
    exists to remove. A directory walk skips what the loader's rule says is
    no driver (``is_driver_file``: companions, underscore-prefixed helpers),
    test modules, and any ``.py`` that does not declare a ``DRIVER_INFO`` at
    all. A ``.py`` Python cannot read is kept, so its error is reported
    (``declares_driver_info``).
    """
    if path.is_file():
        return DirectoryScan(files=[path])

    scan = DirectoryScan()
    for candidate in sorted(path.rglob("*.avcdriver")):
        if NON_DRIVER_DIRS.isdisjoint(candidate.parts):
            scan.files.append(candidate)
        else:
            scan.skipped.append(candidate)
    for candidate in sorted(path.rglob("*.py")):
        if not is_driver_file(candidate) or not declares_driver_info(candidate):
            continue
        if NON_DRIVER_DIRS.isdisjoint(candidate.parts) and not _is_test_module(
            candidate
        ):
            scan.files.append(candidate)
        else:
            scan.skipped.append(candidate)
    scan.files.sort()
    scan.skipped.sort()
    return scan


def iter_driver_files(path: Path) -> list[Path]:
    """The driver files under a path — the checkable half of a scan."""
    return scan_for_drivers(path).files


def _display_path(path: Path, root: Path) -> str:
    """The path as the caller would type it — relative where that is shorter.

    Native separators, so a Windows author gets ``drivers\\my_driver.py`` and
    can paste it back into their own shell. ``as_posix()`` would print
    ``C:/Users/...``, which no Windows tool emits and an editor's problem
    matcher will not recognise — and the point of this output format is that
    the terminal, CI and the IDE all say the same thing.
    """
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m openavc.drivers.check",
        description=(
            "Check a driver file against the OpenAVC driver contract. Works "
            "on .avcdriver (YAML) and .py (Python) drivers, at any path."
        ),
        epilog=(
            "Examples:\n"
            "  python -m openavc.drivers.check my_projector.py\n"
            "  python -m openavc.drivers.check data/driver_repo/\n"
            "\n"
            "Exits 1 when anything is wrong, 0 when the contract is clean.\n"
            "Warnings are printed and never change the exit code.\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "paths",
        nargs="+",
        metavar="PATH",
        help="Driver file or directory to check",
    )
    args = parser.parse_args(argv)

    targets: list[Path] = []
    skipped: list[Path] = []
    for raw in args.paths:
        path = Path(raw)
        if not path.exists():
            print(f"{raw}: error: no such file or directory", file=sys.stderr)
            return 1
        scan = scan_for_drivers(path)
        if not scan.files:
            print(f"{raw}: error: no driver files found", file=sys.stderr)
            return 1
        targets.extend(scan.files)
        skipped.extend(scan.skipped)

    cwd = Path.cwd()
    results = [check_driver_file(p) for p in targets]

    for result in results:
        where = _display_path(result.path, cwd)
        for message in result.errors:
            print(f"{where}: error: {message}", file=sys.stderr)
        for message in result.warnings:
            print(f"{where}: warning: {message}", file=sys.stderr)
        for note in result.notes:
            print(f"{where}: note: {note}")

    failed = [r for r in results if not r.ok]
    warned = [r for r in results if r.warnings]
    unreadable = [r for r in results if not r.readable]

    # A single clean file says nothing and exits 0. Anything else prints the
    # coverage line, because "no findings" and "did not look" are the same
    # output otherwise — and the second one is the dangerous one. A skip counts
    # as "did not look", so it prints the line too.
    if len(results) > 1 or failed or warned or skipped:
        summary = f"\n{len(results)} file(s) checked, {len(failed)} with errors, "
        if warned:
            summary += f"{len(warned)} with warnings, "
        summary += f"{len(unreadable)} unreadable"
        if skipped:
            summary += (
                f"; {len(skipped)} file(s) declaring a DRIVER_INFO were "
                f"skipped as tests or helpers"
            )
        print(f"{summary}.", file=sys.stderr if failed else sys.stdout)

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
