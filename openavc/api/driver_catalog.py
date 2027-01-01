"""The community driver catalog as this server reads it: which addresses are
the catalog's, the file hashes it publishes for a driver, and bringing one
driver's files in from it (``CatalogFiles``).

Every file a community install or update downloads goes through
``CatalogFiles._fetch``: one internet request (``utils/outbound.py``'s client:
the OS certificate store, the environment's proxy, a 15 second timeout), then
the check against the hashes the catalog publishes for that file's own path,
before anything is written. The hashes are looked up here from the community
index, never taken from the request, and a disagreement fetches the index once
more past the cached copy before refusing (``utils/community_integrity.py``
``CatalogCheck``). This server keeps one copy of the index (``index_cache``),
which every reader asks: Browse Community, every install's check, the AI's
catalog tools, a device page's missing-driver list and its Install Missing,
and Discovery (``main.py`` hands it to the scan's engine, whose copy the
Device Audit and the problem report read). The AI's model lookup reads this
server's one copy of ``devices.json`` (``devices_cache``).

Which entry an id reads is the first the index lists for it
(``entries_by_id``), and the address a listed driver is installed from is
``catalog_file_url``, which the missing-driver list and the AI's
``download_url`` ask. Install & Add and Install Missing ask
``catalog_install`` (``catalog_install_in`` for a batch read from one copy)
for the address and the floor rather than take either from the caller.

Each of the three files an install may bring answers a failure in its own
words (the main file, a YAML driver's declared companion, a Python driver's
conventional companions), and those differ on purpose or by history:
``tests/test_driver_catalog_fetch_pins.py`` holds each as it is. Nothing here
writes a file: each download comes back as bytes, and the door hands them all
to ``drivers/driver_change.admit``, which checks them, stages them and puts
them in place, or leaves the installed driver as it was. The driver's
collections, a file of data that is never needed, go in after it
(``CollectionsDownload``).
"""

import asyncio
import re
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple
from urllib.parse import urlparse

from fastapi import HTTPException

from openavc.api.errors import api_error as _api_error
from openavc.core.collection.brought import Arrived, bring
from openavc.drivers.driver_file_kind import collections_file
from openavc.drivers.driver_file_name import DRIVER_FILE_STEM
from openavc.drivers.driver_loader import (
    COMPANION_SUFFIXES,
    DISCOVERY_COMPANION_SUFFIX,
    companion_relpath_from_yaml,
    declared_driver_info,
    read_ahead,
    require_mutable_driver_file,
)
from openavc.utils.community_integrity import DRIVERS_OWNER_REPO, catalog_relpath
from openavc.utils.logger import get_logger
from openavc.utils.outbound import internet_client, internet_failure

# The Log view shows a line's logger name, and these lines are the driver
# routes' to a reader.
log = get_logger("openavc.api.routes.drivers")

# The community index every reader asks (``index_cache``), and the device
# catalog the AI reads (``devices_cache``).
_index_cache: Any = None
_devices_cache: Any = None


def index_cache() -> Any:
    """This server's one cached copy of the community index, made on first
    use: Browse Community lists it, every install's hash lookup reads it, and
    so do the AI's catalog tools, a device page's missing drivers and the
    Discovery scan."""
    global _index_cache
    if _index_cache is None:
        from openavc.discovery.community_index import CommunityIndexCache

        _index_cache = CommunityIndexCache()
    return _index_cache


def devices_cache() -> Any:
    """The cached community device catalog (``devices.json``), made on first
    use: the AI's lookup of the drivers for a manufacturer and model reads it."""
    global _devices_cache
    if _devices_cache is None:
        from openavc.discovery.community_index import CommunityDevicesCache

        _devices_cache = CommunityDevicesCache()
    return _devices_cache


def entries_by_id(drivers: list[Any]) -> dict[str, dict[str, Any]]:
    """Each driver id's entry in the index: the first one it lists for the id.
    An element that is not an object, or names no id, is left out."""
    entries: dict[str, dict[str, Any]] = {}
    for entry in drivers:
        driver_id = _entry_id(entry)
        if driver_id:
            entries.setdefault(driver_id, entry)
    return entries


def _entry_id(entry: Any) -> str:
    """The driver id an index element names; empty for an element that is not
    an object or whose id is not text."""
    driver_id = entry.get("id") if isinstance(entry, dict) else None
    return driver_id if isinstance(driver_id, str) else ""


def catalog_file_url(entry: Mapping[str, Any] | None) -> str | None:
    """The address an index entry's driver file is installed from, on the
    catalog's published branch; None for an entry that names no file."""
    from openavc.discovery.community_index import COMMUNITY_REPO_URL

    file = entry.get("file") if entry else None
    if not isinstance(file, str) or not file:
        return None
    return f"{COMMUNITY_REPO_URL}/{file}"


async def catalog_install(driver_id: str) -> Any:
    """The install this server's copy of the index gives for ``driver_id``
    (``catalog_install_in``), the index read once."""
    return catalog_install_in(entries_by_id(await index_cache().get_drivers()), driver_id)


def catalog_install_in(entries: dict[str, dict[str, Any]], driver_id: str) -> Any:
    """The install ``entries`` (``entries_by_id`` of the index) give for
    ``driver_id``: its file's address and the floor the index declares for
    it, as a ``CommunityDriverInstallRequest``; None when the index lists no
    file for the id (or could not be read)."""
    from openavc.api.models import CommunityDriverInstallRequest

    entry = entries.get(driver_id)
    file_url = catalog_file_url(entry)
    if entry is None or file_url is None:
        return None
    floor = entry.get("min_platform_version")
    return CommunityDriverInstallRequest(
        driver_id=driver_id,
        file_url=file_url,
        min_platform_version=floor if isinstance(floor, str) and floor else None,
    )


def _drivers_owner_repo() -> str:
    from openavc.utils.community_integrity import DRIVERS_OWNER_REPO
    return DRIVERS_OWNER_REPO


def _is_catalog_url(url: str) -> bool:
    """True when ``url`` is a file on the driver catalog's published branch."""
    from openavc.utils.community_integrity import (
        DRIVERS_OWNER_REPO,
        CommunityArtifactError,
        validate_catalog_url,
    )
    try:
        validate_catalog_url(url, owner_repo=DRIVERS_OWNER_REPO)
    except CommunityArtifactError:
        return False
    return True


def require_catalog_url(url: str, *, what: str) -> None:
    """Reject a driver URL that isn't under the official community catalog.

    A ``.py`` community driver is imported and registered — arbitrary
    server-side code — so "is it on github.com?" is not a source check: every
    attacker-controlled repo on GitHub answers yes. This pins installs to the
    curated catalog repo, the same way plugin installs are already pinned.

    It matters most for the callers that aren't a person clicking Install: the
    discovery install-and-match flow and the cloud AI's install tool both reach
    this endpoint with a URL chosen upstream.
    """
    from openavc.utils.community_integrity import (
        DRIVERS_OWNER_REPO,
        CommunityArtifactError,
        validate_catalog_url,
    )
    try:
        validate_catalog_url(url, owner_repo=DRIVERS_OWNER_REPO)
    except CommunityArtifactError as e:
        # Name the repo in every rejection, not just the wrong-path one. "It's
        # a GitHub URL" is precisely the test that was never enough, so the
        # message says which repo instead of which host.
        raise HTTPException(
            status_code=422,
            detail=(
                f"{what} must be an https URL under the official community "
                f"driver catalog ({DRIVERS_OWNER_REPO}) — {e}"
            ),
        )


# What a person sees when a driver's download and the catalog still disagree
# after the catalog was fetched again: almost always a driver updated in the
# last few minutes, while GitHub's CDN still serves the previous copy of one
# side. The hashes go to the log (CatalogCheck).
_DRIVER_NOT_YET_INSTALLABLE = (
    "This driver was updated a few minutes ago and cannot be installed yet. "
    "Try again in five minutes."
)


async def _catalog_hashes(driver_id: str, force: bool = False):
    """The catalog's declared file hashes for ``driver_id``.

    Looked up server-side from the community index — never taken from the
    request. A caller-supplied hash would be checked against bytes the same
    caller chose, which verifies nothing. ``force`` fetches the index now
    instead of answering from this server's cached copy.
    """
    from openavc.utils.community_integrity import ArtifactHashes

    files = None
    try:
        entry = entries_by_id(await index_cache().get_drivers(force=force)).get(driver_id)
        if entry is not None and isinstance(entry.get("files"), dict):
            files = entry["files"]
    except Exception:
        # Catalog unreachable. The artifact download itself would normally fail
        # too, so this is rare; treat it as "no hashes published" rather than
        # blocking an install on a catalog hiccup.
        log.warning("Could not read community catalog hashes for %r", driver_id)

    return ArtifactHashes(
        f"Driver '{driver_id}'", files, source="the community driver catalog"
    )


async def catalog_check(driver_id: str):
    """One install's or update's check against the catalog (main file and
    companions alike), which fetches the catalog again once before refusing.
    An id the catalog cannot hold (``driver_id``: its build refuses one
    outside the id pattern) is refused before anything is fetched."""
    from openavc.drivers.driver_id import id_refusal
    from openavc.utils.community_integrity import CatalogCheck

    refused = id_refusal(driver_id)
    if refused:
        raise HTTPException(status_code=422, detail=f"Not a driver id the catalog publishes: {refused}")

    return await CatalogCheck.fetch(
        lambda force: _catalog_hashes(driver_id, force=force),
        refusal=_DRIVER_NOT_YET_INSTALLABLE,
    )


async def _verify_against_catalog(catalog, url: str, data: bytes) -> None:
    """Check downloaded bytes against the catalog before they reach the disk.

    502 rather than 422 on a mismatch: the request was fine, the upstream
    served something other than what the catalog says it publishes.
    """
    if catalog is None:
        return
    from openavc.utils.community_integrity import CommunityArtifactError
    try:
        await catalog.check(catalog_relpath(url, owner_repo=DRIVERS_OWNER_REPO), data)
    except CommunityArtifactError as e:
        raise HTTPException(status_code=502, detail=str(e))


def _companion_name(suffixes: tuple[str, ...]) -> "re.Pattern[str]":
    """A companion file name the catalog doors will write: a driver file stem,
    then one of ``suffixes``, judged whole (``fullmatch``)."""
    return re.compile(rf"{DRIVER_FILE_STEM}({'|'.join(map(re.escape, suffixes))})")


# The companion a YAML driver declares is its discovery file, and a Python
# driver's are found by name: one per suffix the loader knows, so a new kind
# of companion is fetched where it is published without a second list here.
_DECLARED_COMPANION_NAME = _companion_name((DISCOVERY_COMPANION_SUFFIX,))
_CONVENTIONAL_COMPANION_NAME = _companion_name(COMPANION_SUFFIXES)


class CompanionFetch(NamedTuple):
    """Outcome of a best-effort companion fetch: its bytes, or None.

    ``published`` is the field that matters to update, and it is deliberately
    narrow: it is ``False`` **only** when the catalog answered a definite 404,
    meaning this version of the driver genuinely ships without that companion.
    Every other unhappy path — a transport error, a refused hostname, a name
    that isn't one of the two documented suffixes — leaves it ``True``, because
    those mean "we don't know", and update deletes the local copy when it is
    ``False``. Getting that distinction backwards would delete a working
    simulator every time the network hiccuped.
    """

    content: bytes | None
    published: bool = True


class PythonCompanions(NamedTuple):
    """A Python driver's conventional companions as the catalog answered:
    the ones fetched, by file name, and the names it definitely does not
    publish (a 404)."""

    fetched: dict[str, bytes]
    unpublished: list[str]


class CollectionsDownload(NamedTuple):
    """A driver's collections as the catalog answered: the file, None for a
    driver that has none, or ``problem``, why it could not be fetched. They
    are never needed, so that is said and the driver goes in without them."""

    file: bytes | None = None
    problem: str = ""

    async def bring(self, main: Path) -> Arrived:
        """Put them beside the driver file ``main``, once it is in."""
        if self.problem:
            return Arrived((), self.problem)
        return await asyncio.to_thread(bring, main, self.file, from_library=True)


class CatalogDownload(NamedTuple):
    """Everything a catalog driver brings, downloaded and checked against
    the catalog with nothing written: the files by name, the optional ones
    among them (a Python driver's conventional companions), the
    companions the catalog definitely no longer publishes, and its
    collections, which go in after it."""

    files: dict[str, bytes]
    optional: tuple[str, ...]
    unpublished: list[str]
    collections: CollectionsDownload = CollectionsDownload()


def refuse_another_id(internal_id: object, expected_id: str) -> None:
    """The 422 for a downloaded driver that declares an id other than the one
    asked for; nothing for one that declares none, or none readable."""
    if not isinstance(internal_id, str):
        return
    if internal_id in ("", expected_id):
        return
    raise HTTPException(
        status_code=422,
        detail=(
            f"Downloaded driver declares id '{internal_id}', not the "
            f"requested '{expected_id}'. Install it under id '{internal_id}'."
        ),
    )


def _driver_file_kind(url: str) -> str:
    """The kind of driver a catalog URL names, by its extension."""
    if url.endswith(".avcdriver"):
        return ".avcdriver"
    if url.endswith(".py"):
        return ".py"
    raise HTTPException(status_code=422, detail="URL must point to a .avcdriver or .py file")


class CatalogFiles:
    """One install's or update's files from the community catalog.

    The install and the update bring a catalog driver onto this server the
    same way, so the rules they share live here: the kind of driver the URL
    names and the file it lands in (named for the id, not the URL), how every
    file is fetched (``_fetch``: an internet request, then the catalog check
    before anything is written), and the three files an install may bring,
    each with its own answer to a failure: the main file (a 502 naming the
    driver), the companion a YAML driver names (required: a 502 naming the
    companion) and a Python driver's conventional companions (optional: only
    a definite 404 says one is not published). Every file comes back as
    bytes; putting them in place is ``drivers/driver_change.admit``'s.
    """

    def __init__(self, driver_id: str, url: str, driver_repo: Path, catalog: Any) -> None:
        self.driver_id = driver_id
        self.url = url
        self.driver_repo = driver_repo
        self.catalog = catalog
        self.kind = _driver_file_kind(url)
        # Named for the id as it is written: catalog_check has refused an id
        # outside the pattern, and the catalog publishes none.
        self.file_name = f"{driver_id}{self.kind}"
        self.path = driver_repo / self.file_name

    async def _fetch(self, url: str, *, absent_ok: bool = False) -> Any:
        """One catalog file's response, checked against the catalog before
        any caller writes it. ``None`` for a 404 when ``absent_ok``; otherwise
        a refused status raises ``httpx.HTTPStatusError`` and a failed request
        ``httpx.RequestError``, for the caller to word, and a file the catalog
        does not publish the 502 that says so."""
        async with internet_client(timeout=15.0) as client:
            resp = await client.get(url)
            if absent_ok and resp.status_code == 404:
                return None
            resp.raise_for_status()
        await _verify_against_catalog(self.catalog, url, resp.content)
        return resp

    async def main_file(self) -> tuple[str, bytes]:
        """The driver file's text and bytes, checked against the catalog and
        refused for a protected id, both before anything is written. A failed
        download is the 502 a person sees: GitHub's own status when it refused,
        else why the request failed."""
        import httpx

        try:
            resp = await self._fetch(self.url)
        except httpx.HTTPStatusError as e:
            raise HTTPException(status_code=502, detail=f"GitHub returned {e.response.status_code}")
        except httpx.RequestError as e:
            raise _api_error(
                502,
                internet_failure(e, "raw.githubusercontent.com")
                or f"Failed to download driver '{self.driver_id}'",
                e,
            )
        await read_ahead(self.file_name, resp.content)
        require_mutable_driver_file(self.file_name, resp.content)
        return resp.text, resp.content

    async def download(self, check: Callable[[str, bytes], None]) -> CatalogDownload:
        """The driver file, then the companion a YAML driver names (required)
        or a Python driver's conventional ones (optional). ``check`` is asked
        of the driver file, and its declared id held to the one asked for,
        before anything else is fetched, so a driver this platform cannot run
        or that is not the one asked for costs no more requests."""
        yaml_text, content = await self.main_file()
        check(self.file_name, content)
        refuse_another_id(declared_driver_info(self.file_name, content).get("id"), self.driver_id)
        brought = {self.file_name: content}
        companion = await self.yaml_companion(yaml_text)
        if companion is not None:
            brought[companion[0]] = companion[1]
        python = await self.python_companions()
        brought.update(python.fetched)
        return CatalogDownload(brought, tuple(python.fetched), python.unpublished, await self.collections())

    async def collections(self) -> CollectionsDownload:
        """The driver's collections, asked for only when the catalog lists
        them: most drivers have none."""
        import httpx
        from urllib.parse import urljoin

        url = urljoin(self.url, collections_file(PurePosixPath(urlparse(self.url).path).name))
        if self.catalog is None or catalog_relpath(url, owner_repo=DRIVERS_OWNER_REPO) not in self.catalog.hashes.files:
            return CollectionsDownload()
        try:
            return CollectionsDownload((await self._fetch(url)).content)
        except (httpx.HTTPError, HTTPException) as error:
            log.warning("The collections of %s were not fetched: %s", self.driver_id, error)
            return CollectionsDownload(problem="The driver's collections could not be downloaded. Get them in Devices, on the Drivers tab.")

    async def yaml_companion(self, yaml_text: str) -> tuple[str, bytes] | None:
        """Download the companion a YAML driver names: its file name and
        bytes. ``None`` for a Python driver or a YAML that names none; a
        failure raises, with nothing written."""
        if self.kind != ".avcdriver":
            return None
        relpath = companion_relpath_from_yaml(yaml_text)
        if not relpath:
            return None
        return await self.declared_companion(relpath)

    async def declared_companion(self, companion_relpath: str) -> tuple[str, bytes]:
        """Download the companion a YAML driver declares: the name it has in
        the driver folder, and its bytes. Any failure raises a descriptive
        422 or 502, a request the network refused in the main file's words."""
        import httpx

        companion_filename, companion_url = self._declared_companion_source(companion_relpath)
        try:
            resp = await self._fetch(companion_url)
        except httpx.HTTPStatusError as e:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"Driver '{self.driver_id}' references companion "
                    f"{companion_filename!r}, but GitHub returned "
                    f"{e.response.status_code} for it. Install aborted."
                ),
            )
        except httpx.RequestError as e:
            raise _api_error(
                502,
                internet_failure(e, "raw.githubusercontent.com")
                or f"Driver '{self.driver_id}' references companion "
                f"{companion_filename!r} but the download failed",
                e,
            )
        return companion_filename, resp.content

    def _declared_companion_source(self, companion_relpath: str) -> tuple[str, str]:
        """The file name and catalog address a YAML's companion declaration
        resolves to, refused (422) before anything is asked for.

        ``companion_relpath`` is resolved against the YAML's URL and held to
        the same catalog rule as the YAML itself (the path comes from
        downloaded content, so a host check would let it name any repository
        on GitHub), and its file name to the documented ``_discovery.py``
        suffix and safe characters.
        """
        from urllib.parse import urljoin

        companion_filename = PurePosixPath(companion_relpath).name
        # Require the documented ``_discovery.py`` suffix. Anything else is
        # either a typo or an attempt to use the companion path to land an
        # arbitrary .py file in driver_repo. The uninstall path uses the
        # same suffix check before removing companion files, so this keeps
        # the install / uninstall contract symmetric.
        if not _DECLARED_COMPANION_NAME.fullmatch(companion_filename):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Driver '{self.driver_id}' declares companion "
                    f"{companion_relpath!r} with an invalid filename — must "
                    f"end in '{DISCOVERY_COMPANION_SUFFIX}' and use only letters, numbers, "
                    "hyphens, and underscores."
                ),
            )

        companion_url = urljoin(self.url, companion_relpath)
        if not _is_catalog_url(companion_url):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Driver '{self.driver_id}' references companion at "
                    f"{companion_url!r}, which is not a file in the official "
                    f"community driver catalog ({_drivers_owner_repo()})."
                ),
            )
        return companion_filename, companion_url

    async def python_companions(self) -> PythonCompanions:
        """Fetch a Python driver's discovery and simulator files, named from
        the URL's file name, so discovery's backup path works and the device
        can be simulated. A missing one is no failure; a definite 404 is
        named in ``unpublished``, for an update to remove the copy it had.

        The main file is named from the id instead, so the two names agree
        only while a catalog driver's file name matches its id.
        """
        companions = PythonCompanions({}, [])
        stem = PurePosixPath(urlparse(self.url).path).stem
        if self.kind != ".py" or not stem:
            return companions
        for suffix in COMPANION_SUFFIXES:
            name = f"{stem}{suffix}"
            fetch = await self.conventional_companion(name)
            if fetch.content is not None:
                companions.fetched[name] = fetch.content
            elif not fetch.published:
                companions.unpublished.append(name)
        return companions

    async def conventional_companion(self, companion_filename: str) -> CompanionFetch:
        """Best-effort fetch of one of a Python driver's sibling companions.

        Unlike ``declared_companion`` (YAML drivers, where the companion is
        declared and required), Python-driver companions (``*_discovery.py`` /
        ``*_sim.py``) are located by naming convention and are OPTIONAL: a
        missing one must not fail the install, because the main ``.py``
        controls hardware and auto-identifies from its inline ``tcp_probe``
        without them, and the simulator is a bonus.
        """
        import httpx
        from urllib.parse import urljoin

        # Convention-named, but validate anyway: only the documented suffixes,
        # so a redirect can't land an arbitrary .py in driver_repo.
        if not _CONVENTIONAL_COMPANION_NAME.fullmatch(companion_filename):
            return CompanionFetch(None)
        companion_url = urljoin(self.url, companion_filename)
        if not _is_catalog_url(companion_url):
            return CompanionFetch(None)

        try:
            # A companion that fails the catalog check is NOT swallowed like a
            # fetch error below: "optional" means it may be absent, not that a
            # wrong-bytes copy may be installed. Raises past this handler.
            resp = await self._fetch(companion_url, absent_ok=True)
        except (httpx.HTTPStatusError, httpx.RequestError) as e:
            log.warning(
                "Optional companion %s not installed: %s", companion_filename, e
            )
            return CompanionFetch(None)
        if resp is None:
            # The one case we can be sure about: this version ships without
            # that companion.
            return CompanionFetch(None, published=False)
        return CompanionFetch(resp.content)
