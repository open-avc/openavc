"""Every table the driver contract generates into the Programmer is read there.

``types.gen.ts`` carries the contract's constant tables (``drivers/contract_gen_ts.py``,
from ``drivers/spec.py``) for the Driver Builder's pickers, checks and editors. A
table nothing imports is the sign of a hand-written copy beside it: the Builder
offering its own list of a vocabulary, so a member the contract adds reaches
the schema, the checker and the types while the Builder never offers it.

A table may go unread only for the reason written beside it here, and a table
with a single member only while it has one: a second member is a choice the
Builder must then offer, so the test fails until a picker reads the table.
"""
from __future__ import annotations

import re
from pathlib import Path

from openavc.drivers import spec

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "openavc" / "web" / "programmer" / "src"
_GENERATED = _SRC / "api" / "types.gen.ts"
# The generated file and the module that re-exports it.
_TYPES_MODULES = {_GENERATED.with_suffix(""), (_SRC / "api" / "types.ts").with_suffix("")}

# One-member tables, each written by the one editor that takes it; the table
# it names must still hold exactly one member.
_ONE_MEMBER = {
    "AUTH_TYPES": spec.AUTH_TYPES,  # the sign-in editor writes telnet_login
    "SEND_FRAME_TYPES": spec.SEND_FRAME_TYPES,  # the send framing editor writes length_prefix
    "PARAM_OPTIONS_FROM_SOURCES": spec.PARAM_OPTIONS_FROM_SOURCES,  # the cascade editor writes child_schema
}

# Tables no Programmer module has a reason to read, and why.
_NOT_READ = {
    "CONFIDENCE_LEVELS": "the Builder edits no compatible_models",
}

_EXPORT = re.compile(r"^export const ([A-Z][A-Z0-9_]*)", re.M)
_IMPORT = re.compile(r"import\s+(?:type\s+)?\{([^}]*)\}\s*from\s*[\"']([^\"']+)[\"']", re.S)


def _generated_tables() -> list[str]:
    return _EXPORT.findall(_GENERATED.read_text(encoding="utf-8"))


def _imported_from_types(path: Path) -> set[str]:
    """The names a module imports from types.gen.ts or the module that
    re-exports it, whatever relative path it reaches them by."""
    names: set[str] = set()
    for block, module in _IMPORT.findall(path.read_text(encoding="utf-8")):
        if not module.startswith("."):
            continue
        if (path.parent / module).resolve() not in _TYPES_MODULES:
            continue
        for item in block.split(","):
            name = re.sub(r"^type\s+", "", item.strip()).split(" as ")[0].strip()
            if name:
                names.add(name)
    return names


def _readers() -> dict[str, list[str]]:
    readers: dict[str, list[str]] = {}
    for path in sorted([*_SRC.rglob("*.ts"), *_SRC.rglob("*.tsx")]):
        if path.name.endswith(".gen.ts") or ".test." in path.name or "node_modules" in path.parts:
            continue
        for name in _imported_from_types(path):
            readers.setdefault(name, []).append(path.relative_to(_SRC).as_posix())
    return readers


def test_every_generated_table_has_a_reader():
    readers = _readers()
    unread = sorted(
        name for name in _generated_tables()
        if name not in readers and name not in _ONE_MEMBER and name not in _NOT_READ
    )
    assert unread == [], (
        f"generated into types.gen.ts and read by no Programmer module: {unread}. "
        "Build the Builder's choice list from the table (contractChoices.ts), or "
        "stop generating it"
    )


def test_a_one_member_table_left_unread_still_has_one_member():
    for name, table in _ONE_MEMBER.items():
        assert len(table) == 1, (
            f"{name} has {len(table)} members now: the Builder has to offer them, "
            "so read it from a picker and take it off _ONE_MEMBER"
        )


def test_the_tables_listed_here_are_still_generated_and_still_unread():
    tables = set(_generated_tables())
    readers = _readers()
    listed = set(_ONE_MEMBER) | set(_NOT_READ)
    assert sorted(listed - tables) == [], "listed here but no longer generated"
    assert sorted(name for name in listed if name in readers) == [], (
        "listed here but read now: take it off the list"
    )


def test_the_scan_sees_an_import_by_either_path():
    # The Builder's modules import the tables through api/types; api/'s own
    # modules import types.gen directly.
    readers = _readers()
    assert "components/driver-builder/contractChoices.ts" in readers["OSC_ARG_TYPES"]
    assert any(path.startswith("api/") for path in readers["TRUE_WORDS"])
