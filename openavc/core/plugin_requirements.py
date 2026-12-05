"""What a plugin's requirement string means, on the install that has no pip.

A checkout installs a plugin's requirements with pip, which reads each string
itself. A frozen build cannot run pip, so ``plugin_wheels`` fetches wheels
from PyPI and asks this module what each string means. The answers come from
``packaging``, the library pip itself uses for them:

- ``parse`` reads the string: name, extras, version specifiers (``>=1.0,<2.0``,
  ``==1.*``, ``~=1.4``, the older parenthesised form) and environment marker.
- ``applies_here`` evaluates the marker on this machine; a requirement whose
  marker is false installs nothing, as pip skips it.
- ``newest_allowed`` picks the newest release the specifiers allow, taking a
  pre-release only when the specifier names one or no final release matches,
  and a yanked release only when the specifier pins exactly that version.
- ``supports_this_python`` reads a release's Requires-Python; a release that
  rules out this interpreter is passed over, as pip passes it over.
- ``dependencies`` reads an installed package's Requires-Dist for the extras
  asked of it: which of its requirements apply here, each marker evaluated
  with those extras as pip evaluates it.
- ``met_by`` judges the version of a copy already installed against the
  specifiers, as pip judges one: a pre-release counts.

``tests/fixtures/plugin_requirement_cases.json`` lists requirement strings and
the release pip installs for each, and trees of packages that depend on
others with every distribution pip installs; its test runs every case through
pip and through the frozen install, and both must give that answer.
"""

import sys
from collections.abc import Collection, Iterable
from functools import lru_cache
from typing import NamedTuple

from packaging.markers import UndefinedComparison
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version


#: What reading a requirement raises when pip could not read it either: a
#: string that is not a requirement (``parse``), or a marker that cannot be
#: evaluated, such as ``python_version ~= "x"`` (``applies_here``). Both are
#: ``ValueError``s.
UNREADABLE = (InvalidRequirement, UndefinedComparison)


def parse(text: str) -> Requirement:
    """The requirement ``text`` declares.

    Raises ``packaging.requirements.InvalidRequirement`` (a ``ValueError``)
    for a string pip would refuse too.
    """
    return Requirement(text)


def applies_here(requirement: Requirement) -> bool:
    """False when the requirement's environment marker rules out this machine.

    Raises ``packaging.markers.UndefinedComparison`` for a marker that cannot
    be evaluated.
    """
    return _holds_for_any(requirement, [{"extra": ""}])


class Dependencies(NamedTuple):
    """What ``dependencies`` found in a package's Requires-Dist."""

    #: The requirements that apply here, for the extras asked.
    requirements: list[Requirement]
    #: Requires-Dist values that are not requirements, or whose marker
    #: cannot be evaluated.
    invalid: list[str]
    #: Extras asked for that the package does not provide.
    unknown_extras: list[str]


def dependencies(
    requires_dist: Iterable[str],
    provides_extra: Iterable[str],
    extras: Iterable[str] = (),
) -> Dependencies:
    """Which of a package's ``requires_dist`` apply here when ``extras`` are
    asked of it, as pip reads them.

    An extra the package does not list in ``provides_extra`` is ignored.
    A requirement with no marker always applies. With no extras, a marker is
    evaluated with ``extra`` empty, so one naming an extra fails; with extras,
    it applies when it holds for any of them. Extras are matched however they
    are spelled.
    """
    provided = canonical_extras(provides_extra)
    asked = canonical_extras(extras)
    contexts = [{"extra": extra} for extra in sorted(asked & provided)] or [{"extra": ""}]
    found = Dependencies([], [], sorted(asked - provided))
    for text in requires_dist:
        try:
            requirement = parse(text.strip())
            holds = _holds_for_any(requirement, contexts)
        except UNREADABLE:
            found.invalid.append(text)
            continue
        if holds:
            found.requirements.append(requirement)
    return found


def canonical_extras(extras: Iterable[str]) -> set[str]:
    """``extras`` as pip compares them, however each is spelled."""
    return {canonicalize_name(extra) for extra in extras}


def _holds_for_any(requirement: Requirement, contexts: list[dict[str, str]]) -> bool:
    """True when ``requirement`` has no marker, or its marker holds here in
    one of ``contexts``."""
    marker = requirement.marker
    return marker is None or any(marker.evaluate(context) for context in contexts)


def met_by(requirement: Requirement, version: str | None) -> bool | None:
    """Whether a copy already installed at ``version`` meets ``requirement``'s
    version specifiers.

    A pre-release counts, as it does when pip finds a copy installed: which
    releases may be picked is a question only for the release fetched. None
    when there is no version to judge, or it is not a version number.
    """
    if version is None:
        return None
    try:
        return requirement.specifier.contains(Version(version), prereleases=True)
    except InvalidVersion:
        return None


@lru_cache(maxsize=256)
def supports_this_python(requires_python: str | None) -> bool:
    """False when a release's Requires-Python rules out this interpreter.

    A value that is not a valid specifier rules out nothing, as pip reads it.
    """
    if not requires_python:
        return True
    try:
        supported = SpecifierSet(requires_python)
    except InvalidSpecifier:
        return True
    return Version(".".join(map(str, sys.version_info[:3]))) in supported


def newest_allowed(
    versions: Iterable[str],
    specifier: SpecifierSet,
    yanked: Collection[str] = (),
) -> str | None:
    """The newest of ``versions`` that ``specifier`` allows, spelled as given.

    An empty specifier allows every release. A version that is not a valid
    version number is passed over, as pip passes it over. A version in
    ``yanked`` counts only when the specifier pins one exact version (``==``
    without a wildcard, or ``===``) and every version it allows is yanked
    (PEP 592). None when nothing is allowed.
    """
    spelled: dict[Version, str] = {}
    for text in versions:
        try:
            spelled.setdefault(Version(text), text)
        except InvalidVersion:
            continue
    # The second pass is the fallback to pre-releases when no final release
    # matches. The packaging pinned here makes it only for an empty specifier;
    # pip's own copy (26.2 in pip 26.1) makes it for every specifier.
    allowed = list(specifier.filter(spelled)) or list(
        specifier.filter(spelled, prereleases=True)
    )
    # A yanked final release still counts in the step above, keeping
    # pre-releases out, as it does for pip.
    if not (_pins(specifier) and all(spelled[v] in yanked for v in allowed)):
        allowed = [v for v in allowed if spelled[v] not in yanked]
    newest = max(allowed, default=None)
    return None if newest is None else spelled[newest]


def _pins(specifier: SpecifierSet) -> bool:
    """True when ``specifier`` names one exact version."""
    return any(
        spec.operator == "==="
        or (spec.operator == "==" and not spec.version.endswith(".*"))
        for spec in specifier
    )
