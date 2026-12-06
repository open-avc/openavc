"""THE rule for which platform releases read a driver's ``discovery:`` block.

The contract's registry (``spec``) records it once, as ``discovery_since``: on
the block, the release whose discovery reader first read it, and on each key a
later release added, the release that first read that key; and as
``discovery_since_forms`` for a value a later release reads differently from
the same key (an OUI hint naming an IEEE MA-M or MA-S block, which a release
before 0.36.0 cuts to three octets). ``FORMS`` is the test for each form, asked
of the rule that owns it. This reads it all for one block:

* ``discovery_releases`` names each part the block uses with its release;
* ``discovery_requires`` is the ``requires:`` the driver catalog writes the
  block with, so a release that would misread or refuse a newer key skips the
  block instead (``discovery_block`` skips a block whose ``requires:`` names a
  release newer than the one reading it).

Neither raises a driver's ``min_platform_version``: a release that skips the
block still installs and runs the driver, without its discovery hints.

Standard library, the contract's own ``spec`` and the discovery shapes
(``discovery_hint``) only: the catalog runs a copy in a job with no ``openavc``
package installed.
"""

from __future__ import annotations

from itertools import chain
from typing import Any, Callable, Iterator

from openavc.drivers.discovery_hint import names_a_block
from openavc.drivers.spec import DEFS, parse_version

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
