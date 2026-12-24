"""THE platform release a driver needs, against the one it declares.

Every field the platform grew carries the release that grew it (``since`` in
``spec``'s registry, read by ``spec.platform_requirements``), so the floor a
driver needs is computed, and ``platform_version_errors`` says when its
``min_platform_version`` is lower. Four floors are not a field: a Python driver
loads only from ``PYTHON_DRIVER_SINCE`` (a declaration below it is refused;
none declared asks for one only when another need does); a serial line
setting written in a form the older releases misread needs
``serial_line.SPELLINGS_SINCE``; an HTTP driver's query line with more in
it than a path, which they send as a GET of the whole line, needs
``http_line.READ_SINCE``; and a query reporting a property every child has,
on a type that does not declare it, needs ``CHILD_PROPERTY_READ_SINCE``,
since they refuse the driver. The highest is the one named. The author's doors
refuse it (``avcdriver_semantic.check_driver_definition``, which re-exports
this); publishing additionally requires the declaration.

A declared floor is read by the version rule (``utils/version_rule.py``), as
the install gate reads it, so a release candidate is older than its release:
a driver declaring ``0.40.0-rc1`` does not cover a field 0.40.0 grew.

Purity contract: standard library plus ``spec``, ``serial_line``, the driver
model, the query entries' reading, the HTTP line reading and the version rule;
vendored into openavc-drivers and openavc-sdk with the definition walk.
"""

from __future__ import annotations

from typing import Any, Callable, NamedTuple

from openavc.drivers.declared_names import DeclaredSections
from openavc.drivers.driver_model import query_lines, read_driver, runs_as_command
from openavc.drivers.query_entry_checks import ChildRead, child_reads
from openavc.drivers.serial_line import SPELLINGS_SINCE, spelling_floors
from openavc.drivers.spec import CHILD_RESERVED_PROPS, platform_requirements, transport_traits
from openavc.drivers.transport_choice import declared_transport
from openavc.transport.http_line import READ_SINCE, more_than_a_path
from openavc.utils.version_rule import read_version

#: The first release whose platform package a Python driver imports: 0.24.x
#: and earlier shipped it under another name, so no Python driver loads there.
PYTHON_DRIVER_SINCE = "0.25.0"

#: The first release that loads a driver whose query reports a property every
#: child has (``online``, ``label``, the offline pair) on a type that does not
#: declare it. The ones before refuse the driver.
CHILD_PROPERTY_READ_SINCE = "0.43.0"


# How many offending fields a min_platform_version message names before it
# stops listing. Enough to see the pattern; the author only has to fix the
# declaration once regardless of how many fields forced it.
_MAX_NAMED_REQUIREMENTS = 4


def _requirement_summary(
    requirements: list[tuple[str, str]], floor: str
) -> tuple[str, str]:
    """The offending field list, and how to refer back to it in the sentence."""
    names = [where for where, version in requirements if version == floor]
    shown = ", ".join(names[:_MAX_NAMED_REQUIREMENTS])
    rest = len(names) - _MAX_NAMED_REQUIREMENTS
    if rest > 0:
        return f"{shown} (+{rest} more)", "those fields"
    return shown, "that field" if len(names) == 1 else "those fields"


class _Need(NamedTuple):
    """One reason a driver needs a release: the release, the sentence for a
    declaration below it, and the sentence when publishing finds nothing
    declared (None: this need alone asks for no declaration)."""

    floor: str
    too_low: Callable[[str], str]
    undeclared: str | None


def _field_need(driver_def: dict[str, Any], tier: str) -> _Need | None:
    requirements = platform_requirements(driver_def, tier)
    if not requirements:
        return None
    floor = requirements[0][1]
    named, them = _requirement_summary(requirements, floor)
    return _Need(
        floor,
        lambda declared: (
            f'min_platform_version is "{declared}", but this driver uses {named}, '
            f'which needs platform {floor}. Raise it to "{floor}", or drop '
            f"{them} if the driver has to keep installing on {declared}."
        ),
        f"min_platform_version is not declared, but this driver uses "
        f"{named}, which needs platform {floor}. Without it the driver "
        f"installs on older releases that ignore {them}. Add "
        f'min_platform_version: "{floor}".',
    )


def _shown(value: object) -> str:
    return f'"{value}"' if isinstance(value, str) else str(value)


def _spelling_need(driver_def: dict[str, Any]) -> _Need | None:
    floors = spelling_floors(driver_def.get("default_config"))
    if not floors:
        return None
    written = " or ".join(f"default_config.{key} written {_shown(was)}" for key, was, _ in floors)
    fixes = " and ".join(_shown(reading) for _, _, reading in floors)
    it = "it" if len(floors) == 1 else "them"
    misread = f"platform releases before {SPELLINGS_SINCE} can't read {written}"
    return _Need(
        SPELLINGS_SINCE,
        lambda declared: (
            f'min_platform_version is "{declared}", but {misread}. Write {it} '
            f'{fixes}, or raise min_platform_version to "{SPELLINGS_SINCE}".'
        ),
        f"min_platform_version is not declared, but {misread}. Write {it} "
        f'{fixes}, or add min_platform_version: "{SPELLINGS_SINCE}".',
    )


def _sends_request_lines(driver_def: dict[str, Any]) -> bool:
    traits = transport_traits(declared_transport(driver_def))
    return traits is not None and traits.line_form == "http"


def _request_line_need(driver_def: dict[str, Any], tier: str) -> _Need | None:
    """The lines an HTTP driver sends on its own that name a method or carry a
    body. A line that is a command's name runs as that command, on any release."""
    if tier == "python" or not _sends_request_lines(driver_def):
        return None
    commands = driver_def.get("commands")
    places = [
        (line.place, READ_SINCE)
        for sent in query_lines(read_driver(driver_def))
        if more_than_a_path(sent.text) and not runs_as_command(commands, sent.text)
        for line in sent.lines
    ]
    if not places:
        return None
    named, _ = _requirement_summary(places, READ_SINCE)
    misread = (
        f"platform releases before {READ_SINCE} send a request line that is more than a "
        f"path ({named}) as a GET of the whole line"
    )
    fix = "Write a bare path or a command's name there"
    return _Need(
        READ_SINCE,
        lambda declared: (
            f'min_platform_version is "{declared}", but {misread}. {fix}, or '
            f'raise min_platform_version to "{READ_SINCE}".'
        ),
        f"min_platform_version is not declared, but {misread}. {fix}, or add "
        f'min_platform_version: "{READ_SINCE}".',
    )


def _child_property_need(driver_def: dict[str, Any], tier: str) -> _Need | None:
    """The queries that report a property every child has, on a child type
    that does not declare it: declared, it is a variable of the type's own,
    which every release reads."""
    if tier == "python":
        return None
    child_types = DeclaredSections(driver_def).child_types
    places = [
        (f"{read.place} reads '{read.variable}'", CHILD_PROPERTY_READ_SINCE)
        for read in child_reads(driver_def)
        if _undeclared_property(read, child_types)
    ]
    if not places:
        return None
    named, _ = _requirement_summary(places, CHILD_PROPERTY_READ_SINCE)
    refused = (
        f"platform releases before {CHILD_PROPERTY_READ_SINCE} refuse a query that reports "
        f"a property its child type does not declare ({named})"
    )
    fix = "Declare it under that child type's state_variables"
    return _Need(
        CHILD_PROPERTY_READ_SINCE,
        lambda declared: (
            f'min_platform_version is "{declared}", but {refused}. {fix}, or '
            f'raise min_platform_version to "{CHILD_PROPERTY_READ_SINCE}".'
        ),
        f"min_platform_version is not declared, but {refused}. {fix}, or add "
        f'min_platform_version: "{CHILD_PROPERTY_READ_SINCE}".',
    )


def _undeclared_property(read: ChildRead, child_types: dict[Any, Any]) -> bool:
    type_def = child_types.get(read.child_type) if isinstance(read.child_type, str) else None
    if not isinstance(type_def, dict) or read.variable not in CHILD_RESERVED_PROPS:
        return False
    declared = type_def.get("state_variables")
    return not isinstance(declared, dict) or read.variable not in declared


def _python_need(tier: str) -> _Need | None:
    """A Python driver that declares a release declares one it loads on; one
    that declares none asks for no declaration on that account alone."""
    if tier != "python":
        return None
    return _Need(
        PYTHON_DRIVER_SINCE,
        lambda declared: (
            f'min_platform_version is "{declared}", but a Python driver loads '
            f'only on platform {PYTHON_DRIVER_SINCE} or later. Raise it to '
            f'"{PYTHON_DRIVER_SINCE}".'
        ),
        None,
    )


def _highest(needs: list[_Need]) -> _Need | None:
    """The need whose release covers the others; the first listed on a tie."""
    return max(needs, key=lambda need: read_version(need.floor), default=None)


def platform_version_errors(
    driver_def: dict[str, Any],
    *,
    require_declaration: bool = False,
    tier: str = "yaml",
) -> list[str]:
    """Check ``min_platform_version`` against the release the driver needs:
    its fields', its format's, its serial spellings', its request lines' and
    its child reads', the highest named.

    Every field the platform grew carries the release that grew it (``since``
    in the registry), so what a driver needs is computable rather than
    remembered. Declaring less than that is not a lint: the install gate
    honours the declaration, so the driver installs on a release that reads
    the file, ignores the fields it does not know, and runs wrong — a push
    subscription that never arms, a command whose framing is dropped.

    ``require_declaration`` additionally rejects a driver that uses a gated
    field and declares nothing at all. Off by default: a locally authored
    driver has no install gate to satisfy and is being written against the
    platform it is sitting on. On for publishing, where the field is what
    stops the driver reaching someone running an older release.

    ``tier`` is the driver's format ("yaml" or "python"); a few floors bind
    one format only (``spec.platform_requirements``).
    """
    if not isinstance(driver_def, dict):
        return []
    needs = _needs(driver_def, tier)
    declared = driver_def.get("min_platform_version")
    if declared is None or declared == "":
        return _undeclared_errors(needs) if require_declaration else []
    need = _highest(needs)
    return [] if need is None else _declared_errors(need, declared)


def _needs(driver_def: dict[str, Any], tier: str) -> list[_Need]:
    """Every reason this driver needs a release: its fields', its serial
    spellings', its request lines', its child reads', its format's."""
    found = (
        _field_need(driver_def, tier),
        _spelling_need(driver_def),
        _request_line_need(driver_def, tier),
        _child_property_need(driver_def, tier),
        _python_need(tier),
    )
    return [need for need in found if need is not None]


def _undeclared_errors(needs: list[_Need]) -> list[str]:
    """Publishing with nothing declared: the highest need that asks for a
    declaration, said once."""
    asked = _highest([need for need in needs if need.undeclared])
    return [asked.undeclared] if asked else []


def _declared_errors(need: _Need, declared: object) -> list[str]:
    """A declaration that is no version, or one below ``need``'s release."""
    parsed = read_version(declared)
    if parsed is None:
        return [
            f"min_platform_version must be a version number like "
            f'"{need.floor}" (got {declared!r})'
        ]
    return [] if parsed >= read_version(need.floor) else [need.too_low(declared)]
