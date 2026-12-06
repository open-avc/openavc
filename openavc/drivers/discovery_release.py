"""THE rule for which platform releases read a driver's ``discovery:`` block.

The contract's registry (``spec``) records it once, as ``discovery_since``: on
the block, the release whose discovery reader first read it, and on each key a
later release added, the release that first read that key; and as
``discovery_since_forms`` for a value a later release reads differently from
the same key (an OUI hint naming an IEEE MA-M or MA-S block, which a release
before 0.36.0 cuts to three octets). ``FORMS`` is the test for each form, asked
of the rule that owns it. This reads it all for one block:

* ``discovery_releases`` names each part the block uses with its release;
* ``discovery_requires`` is the ``requires:`` a block is written with, so a
  release that would misread or refuse a newer key skips the block instead
  (``discovery_block`` skips a block whose ``requires:`` names a release newer
  than the one reading it);
* ``discovery_stamp_errors`` is what publishing asks of a driver file: where
  the block needs a release newer than the driver's ``min_platform_version``,
  the file writes that ``requires:`` itself, since the file is the copy an
  install keeps (the driver catalog refuses one that does not, and writes its
  index's copy with ``discovery_requires`` for every block).

None of them raises the floor the platform computes for a driver
(``spec.platform_requirements``): a release that skips the block still installs
and runs the driver, without its discovery hints. The one floor the stamp asks
is the catalog's, of a YAML file that writes ``requires:`` (the release that
first reads the key), in ``discovery_stamp_errors``.

Standard library, the contract's own ``spec``, the discovery shapes
(``discovery_hint``) and the version rule (``utils/version_rule.py``) only: the
catalog runs a copy in a job with no ``openavc`` package installed.
"""

from __future__ import annotations

from itertools import chain
from typing import Any, Callable, Iterator

from openavc.drivers.discovery_hint import names_a_block
from openavc.drivers.spec import DEFS, parse_version
from openavc.utils.version_rule import read_version

# The first release that reads ``requires:`` itself. An older one refuses the
# key as unknown, so a stamp keeps out only releases from this one on.
_REQUIRES_READ_FROM: str = DEFS["discoveryBlock"]["fields"]["requires"]["discovery_since"]

_SHAPES = ("one_of", "any_of", "all_of")

# The test for each form a ``discovery_since_forms`` entry names.
FORMS: dict[str, Callable[[Any], bool]] = {
    "oui_block": names_a_block,
}

_Part = tuple[Any, Any, str]


def discovery_releases(discovery: Any) -> list[tuple[str, str]]:
    """Each part of a ``discovery:`` block a release first read, with that
    release, newest first: the block's own at ``discovery``, then each key a
    later release added that the block uses (``discovery.tcp_probe.then``).

    A key written with no value reads as not declared and needs none; so does
    a key its place does not take, which is the reader's to refuse.
    """
    found: dict[str, str] = {}
    _releases_in(DEFS["discoveryBlock"], discovery, "discovery", found)
    by_place = sorted(found.items())
    return sorted(by_place, key=lambda part: _release(part[1]), reverse=True)


def discovery_requires(discovery: Any) -> str | None:
    """The ``requires:`` the catalog writes a block with: the newest release
    among the keys the block uses, when that is one from the first release
    that reads ``requires:``.

    None when every such release reads the whole block: a stamp older than
    that would only make the releases before it refuse a block they read in
    full. A ``requires:`` already written is the stamp, not a key it is
    written for.
    """
    if not isinstance(discovery, dict):
        return None
    releases = discovery_releases({k: v for k, v in discovery.items() if k != "requires"})
    if not releases:
        return None
    newest = releases[0][1]
    return newest if _release(newest) >= _release(_REQUIRES_READ_FROM) else None


def discovery_stamp_errors(driver: Any, tier: str = "yaml") -> list[str]:
    """What publishing asks of the ``requires:`` a driver file writes itself.

    A published driver is offered to every release from its
    ``min_platform_version`` on, and the copy a release installs is the file.
    Where the block needs a newer release than that (``discovery_requires``),
    the file's own ``requires:`` names it or a newer one, so a release in
    between installs the driver and skips only its hints. A YAML loader before
    the first release that reads ``requires:`` refuses the whole driver over
    the key, so a YAML file that writes one declares that release at least;
    such a release skips a Python driver's hints over it and runs the driver.

    A floor or a stamp that is no version is its own check's to refuse, and
    gets no sentence here. ``tier`` is the driver's format, "yaml" (a
    ``.avcdriver``) or "python" (a DRIVER_INFO).
    """
    judged = _stamp_judged(driver)
    if judged is None:
        return []
    discovery, floor, stamp = judged
    return [
        *_unstamped_errors(discovery, floor, stamp),
        *_below_the_reader_errors(floor, stamp, tier),
    ]


def _stamp_judged(driver: Any) -> tuple[dict[str, Any], Any, Any] | None:
    """The block, the declared floor and the stamp, or None when there is no
    block to judge or the floor or the stamp is no version. No floor declared
    (None or blank) reads as offered to every release; a stamp of None is no
    stamp."""
    discovery = driver.get("discovery") if isinstance(driver, dict) else None
    if not isinstance(discovery, dict):
        return None
    floor = driver.get("min_platform_version")
    stamp = discovery.get("requires")
    if _no_version(floor, (None, "")) or _no_version(stamp, (None,)):
        return None
    return discovery, floor, stamp


def _unstamped_errors(discovery: dict[str, Any], floor: Any, stamp: Any) -> list[str]:
    """A block that needs a newer release than the floor, with no stamp at
    that release in the file."""
    gate = discovery_requires(discovery)
    if gate is None:
        return []
    if _covers(floor, gate) or _covers(stamp, gate):
        return []
    return [_unstamped(discovery, floor, stamp, gate)]


def _below_the_reader_errors(floor: Any, stamp: Any, tier: str) -> list[str]:
    """A YAML file that writes ``requires:`` with a floor older than the
    release that first reads the key."""
    if tier != "yaml" or stamp is None:
        return []
    if _covers(floor, _REQUIRES_READ_FROM):
        return []
    return [_stamp_below_its_reader(floor)]


def _no_version(value: Any, absent: tuple[Any, ...]) -> bool:
    """Whether a written value is one the version rule cannot read."""
    return value not in absent and read_version(value) is None


def _covers(version: Any, release: str) -> bool:
    read = read_version(version)
    return read is not None and read >= read_version(release)


def _floor_is(floor: Any) -> str:
    if floor in (None, ""):
        return "min_platform_version is not declared"
    return f'min_platform_version is "{floor}"'


def _unstamped(discovery: dict[str, Any], floor: Any, stamp: Any, gate: str) -> str:
    parts = [
        where
        for where, version in discovery_releases(
            {k: v for k, v in discovery.items() if k != "requires"}
        )
        if version == gate
    ]
    named = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    needs = f"which {'needs' if len(parts) == 1 else 'need'} platform {gate}"
    if stamp is not None:
        return (
            f'discovery.requires is "{stamp}", but the block uses {named}, '
            f'{needs}. Raise it to "{gate}".'
        )
    return (
        f"discovery uses {named}, {needs}, but {_floor_is(floor)}. "
        f'Add requires: "{gate}" to the discovery block, so a release before '
        f"{gate} still installs the driver and skips only its discovery hints, "
        f'or raise min_platform_version to "{gate}".'
    )


def _stamp_below_its_reader(floor: Any) -> str:
    remedy = (
        f'Add min_platform_version: "{_REQUIRES_READ_FROM}".'
        if floor in (None, "")
        else f'Raise min_platform_version to "{_REQUIRES_READ_FROM}".'
    )
    return (
        f"discovery.requires is read from platform {_REQUIRES_READ_FROM}, and a "
        f"release before it refuses the whole driver over it, but "
        f"{_floor_is(floor)}. {remedy}"
    )


def _release(version: str) -> tuple[int, ...]:
    return parse_version(version) or ()


def _releases_in(node: Any, value: Any, at: str, found: dict[str, str]) -> None:
    if not isinstance(node, dict) or value is None:
        return
    _keep_oldest(found, at, node.get("discovery_since"))
    for form in node.get("discovery_since_forms") or ():
        if FORMS[form["form"]](value):
            _keep_oldest(found, at, form["version"])
    if "ref" in node:
        _releases_in(DEFS[node["ref"]], value, at, found)
        return
    for inner_node, inner, where in _parts(node, value, at):
        _releases_in(inner_node, inner, where, found)


def _keep_oldest(found: dict[str, str], at: str, since: str | None) -> None:
    """Record ``since`` at ``at``. Where two shapes reach one place the older
    release is the honest answer: the block only has to be read under one."""
    if not since:
        return
    held = found.get(at)
    if held is None or _release(since) < _release(held):
        found[at] = since


def _parts(node: dict[str, Any], value: Any, at: str) -> Iterator[_Part]:
    """Each (node, value, place) one step into ``value``: a mapping's keys, a
    list's entries, and the value itself under each shape it may take."""
    if isinstance(value, dict):
        yield from _keys(node, value, at)
    elif isinstance(value, list):
        yield from _entries(node, value, at)
    for branch in chain.from_iterable(node.get(shape, ()) for shape in _SHAPES):
        yield branch, value, at


def _keys(node: dict[str, Any], value: dict[str, Any], at: str) -> Iterator[_Part]:
    fields = node.get("fields") or {}
    extra = node.get("extra")
    other = extra if isinstance(extra, dict) else None
    for key, inner in value.items():
        yield fields.get(key, other), inner, f"{at}.{key}"


def _entries(node: dict[str, Any], value: list[Any], at: str) -> Iterator[_Part]:
    for index, inner in enumerate(value):
        yield node.get("items"), inner, f"{at}[{index}]"
