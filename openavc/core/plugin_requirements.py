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
  pre-release only when the specifier names one or no final release matches.

``tests/fixtures/plugin_requirement_cases.json`` lists requirement strings and
the release pip installs for each; its test runs every case through pip and
through the frozen install, and both must give that answer.
"""

from collections.abc import Iterable

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version


def parse(text: str) -> Requirement:
    """The requirement ``text`` declares.

    Raises ``packaging.requirements.InvalidRequirement`` (a ``ValueError``)
    for a string pip would refuse too.
    """
    return Requirement(text)


def applies_here(requirement: Requirement) -> bool:
    """False when the requirement's environment marker rules out this machine."""
    return requirement.marker is None or requirement.marker.evaluate()


def newest_allowed(versions: Iterable[str], specifier: SpecifierSet) -> str | None:
    """The newest of ``versions`` that ``specifier`` allows, spelled as given.

    An empty specifier allows every release. A version that is not a valid
    version number is passed over, as pip passes it over. None when nothing
    is allowed.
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
    newest = max(allowed, default=None)
    return None if newest is None else spelled[newest]
