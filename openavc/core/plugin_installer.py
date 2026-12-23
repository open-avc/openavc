"""
Plugin installer — download, install and uninstall catalog plugins. An update
is core/plugin_update.py's, around this module's install.

Mirrors the driver install system: downloads a plugin's files from one of
the plugin catalogs (core/plugin_catalogs.py is the table of them, and
core/plugin_browse.py what each lists) and handles the install/uninstall
lifecycle. An install belongs to the catalog
its address names: every request and every hash of it is held to that one
catalog, and the plugin's folder records it, so its updates come from there.

A plugin that arrives with a project's bundle (core/bundled_plugins.py) goes
through the same stages (``install_files``): the plugin id rule, the
plugin's lock, the systems it runs on, its minimum OpenAVC version, its
dependencies and its load.
Only where its files come from differs, and a version installed here already
is kept rather than refused.

Dependency *installation* is not here. After the download, and before
anything is installed for the plugin, this module reads what the plugin
declares, once, without importing it: `plugin_source.read_folder`, which
reads the file the loader will import (`plugin_source.candidate_files`). Only
that class's
PLUGIN_INFO counts. Its `platforms` (core/plugin_platforms.py) and its
`min_openavc_version` can refuse the install; its
`dependencies` and `native_dependencies` go to the module that knows how to
install that kind of thing: `plugin_wheels` for Python requirements,
`plugin_native_deps` for system libraries. Both sit on `plugin_artifacts`,
which bounds what any downloaded byte stream can do to us. A value the source
computes when the plugin runs cannot be read; nothing is installed or checked
for it here, and the log says which value. A dependency that could not be
installed never fails the install: what both answer is unmet goes in the
plugin's outcome record, the install's answer says it (``needs_attention``),
and ``retry_dependencies`` runs that stage again, and nothing else.

Whether a plugin may be uninstalled now is decided here, once
(``uninstall_refusal``). Both uninstall doors ask it before they stop the
plugin, and the Programmer's plugin lists carry its answer for each installed
plugin (``with_removal``), so the Programmer's Uninstall holds no rule of its
own.
"""

import asyncio
import importlib
import importlib.util
import re
import shutil
import tempfile
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from openavc.core import plugin_catalogs
from openavc.core.plugin_catalogs import PluginCatalog
from openavc.core.checked_names import checked_plugin_id
from openavc.core.plugin_declarations import UNREAD, Declared, info_value, plugin_id_problem
from openavc.core import plugin_outcome
from openavc.core.plugin_import import (
    add_deps_to_import_path,
    load_plugin_class,
    purge_plugin_modules,
)
from openavc.core.plugin_loader import (
    _PLUGIN_CLASS_REGISTRY,
    register_plugin_class,
    unregister_plugin_class,
)
from openavc.core.plugin_artifacts import (
    _DownloadBudget,
    _check_zip_bomb,
    _download_capped,
)
from openavc.core.plugin_native_deps import install_native_deps
from openavc.core.plugin_platforms import not_for_this_system
from openavc.core.plugin_source import read_folder
from openavc.core.plugin_wheels import install_requirements
from openavc.core.system_plugins import (
    CANNOT_UNINSTALL,
    is_part_of_system,
    part_of_system,
    refuse_catalog_install,
)
from openavc.drivers import plugin_drivers
from openavc.system_config import PLUGIN_DATA_DIR, PLUGIN_REPO_DIR
from openavc.utils.community_integrity import (
    ArtifactHashes,
    CatalogCheck,
    catalog_relpath,
)
from openavc.utils.fileio import flush_tree
from openavc.utils.logger import get_logger
from openavc.utils.paths import safe_path_within
from openavc.utils.outbound import internet_client, internet_failure

log = get_logger(__name__)


def _sanitize_filename(name: str) -> str:
    """Remove unsafe characters from a filename."""
    return re.sub(r"[^a-zA-Z0-9_\-.]", "", name)


def _validate_catalog_url(url: str) -> PluginCatalog:
    """The plugin catalog ``url`` is a file of; ``ValueError`` when it is a
    file of none.

    A hostname allowlist alone gives false assurance of a trusted source: any
    attacker-controlled GitHub repo passes a ``*.githubusercontent.com`` check,
    yet plugin code is executed in-process. So the URL must point at one of
    the catalog repositories OpenAVC installs from (core/plugin_catalogs.py),
    not merely "some GitHub URL". https-only.

    The rule itself lives in ``openavc.utils.community_integrity`` so drivers —
    which are equally arbitrary in-process code — are pinned by the same one.
    """
    return plugin_catalogs.of_url(url)


def _held_to(catalog: PluginCatalog):
    """The request hook that holds every request an install sends, redirect
    hops included, to the install's own catalog. A check of the first URL
    alone would let a redirect take the download anywhere."""

    async def require(request: httpx.Request) -> None:
        plugin_catalogs.require_within(catalog, str(request.url))

    return require


def _is_safe_entry_name(name: str) -> bool:
    """True if a GitHub Contents API entry name is a plain filename.

    The API returns basenames, so anything with a path separator, a '.'/'..'
    component, or a NUL is anomalous (a tampered/MITM'd listing) and is skipped
    before it can redirect a write outside the plugin directory.
    """
    return bool(name) and name not in (".", "..") and not (
        "/" in name or "\\" in name or "\x00" in name
    )




# Per-plugin async lock serializing install/update/uninstall of the SAME id so
# two concurrent requests can't interleave dir creation, dep installs, and the
# failure-cleanup rmtree (which could otherwise wipe a sibling's in-progress
# install). Created lazily; the dict get/set is await-free so the event loop
# can't switch mid-check (no guard lock needed).
_plugin_op_locks: dict[str, asyncio.Lock] = {}


def _get_plugin_lock(plugin_id: str) -> asyncio.Lock:
    lock = _plugin_op_locks.get(plugin_id)
    if lock is None:
        lock = asyncio.Lock()
        _plugin_op_locks[plugin_id] = lock
    return lock


def under_way(plugin_id: str) -> bool:
    """Whether an install, update or uninstall of ``plugin_id`` holds its
    lock now: its folder is that operation's until it ends."""
    lock = _plugin_op_locks.get(plugin_id)
    return lock is not None and lock.locked()


# ──── Catalog Hashes ────


@dataclass(frozen=True)
class _CatalogInstall:
    """One install's catalog, and its check against that catalog's hashes."""

    catalog: PluginCatalog
    check: CatalogCheck


async def _fetch_plugin_hashes(plugin_id: str, catalog: PluginCatalog) -> ArtifactHashes:
    """``catalog``'s per-file hashes for one plugin, read server-side.

    A plugin installs as a directory whose file list comes from the GitHub
    Contents API — attacker-supplied in the threat model this defends against —
    so a per-file manifest is the only form of hash that means anything here.
    Fetched fresh per install rather than cached: it is one small request beside
    a multi-file download, and a stale copy would reject a legitimately updated
    plugin.
    """
    files = None
    try:
        async with internet_client(timeout=15.0) as client:
            resp = await client.get(catalog.file_url("manifest.json"))
            resp.raise_for_status()
            data = resp.json()
        entry = (data.get("plugins") or {}).get(plugin_id)
        if isinstance(entry, dict) and isinstance(entry.get("files"), dict):
            files = entry["files"]
    except (httpx.HTTPError, OSError, ValueError, AttributeError) as e:
        # Treated as "no hashes published", the same as a catalog that predates
        # the manifest. See community_integrity's module docstring: this control
        # rides the same channel as the artifact, so a fetch an attacker could
        # suppress is one they could also rewrite.
        log.warning("Could not read the plugin manifest for '%s': %s", plugin_id, e)

    return ArtifactHashes(
        f"Plugin '{plugin_id}'", files, source=f"the {catalog.name} plugin catalog's manifest"
    )


# What a person sees when a plugin's download and the manifest still disagree
# after the manifest was fetched again: almost always a plugin updated in the
# last few minutes, while GitHub's CDN still serves the previous copy of one
# side. The hashes go to the log (CatalogCheck).
_PLUGIN_NOT_YET_INSTALLABLE = (
    "This plugin was updated a few minutes ago and cannot be installed yet. "
    "Try again in five minutes."
)


async def _plugin_catalog_check(plugin_id: str, catalog: PluginCatalog) -> CatalogCheck:
    """One install's check against its catalog's manifest. The manifest is
    never cached here, so the one refetch CatalogCheck makes is simply another
    fetch."""
    return await CatalogCheck.fetch(
        lambda _force: _fetch_plugin_hashes(plugin_id, catalog),
        refusal=_PLUGIN_NOT_YET_INSTALLABLE,
    )


def _validate_plugin_id(plugin_id: str) -> str:
    """The plugin id, refused (``ValueError``, plugin_declarations' sentence)
    when it is not one, before it becomes a folder under ``plugin_repo/``;
    a door builds its paths from what this answers (core/checked_names)."""
    checked = checked_plugin_id(plugin_id)
    if checked is None:
        raise ValueError(plugin_id_problem(plugin_id))
    return checked


# ──── Install ────


def _extract_plugin_zip(content: bytes, plugin_dir: Path) -> None:
    """Extract a plugin zip into plugin_dir (sync; run via to_thread)."""
    with zipfile.ZipFile(BytesIO(content)) as zf:
        _check_zip_bomb(zf, label="Plugin archive")
        for name in zf.namelist():
            parts = name.split("/", 1)
            relative = parts[1] if len(parts) > 1 else name
            target = safe_path_within(plugin_dir, relative)
            if target is None:
                log.warning(f"Skipping zip entry with unsafe path: {name}")
                continue
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(name))


async def install_plugin(plugin_id: str, file_url: str) -> dict[str, Any]:
    """
    Download and install a plugin from the catalog its address names.

    Args:
        plugin_id: The plugin identifier.
        file_url: Full URL to the plugin file or directory zip, in one of the
            plugin catalogs (core/plugin_catalogs.py).

    Returns:
        {"status": "installed", "plugin_id": plugin_id}

    A plugin that is part of the system is not installed from a catalog
    (``PartOfSystemError``, core/system_plugins.py).
    """
    plugin_id = _validate_plugin_id(plugin_id)
    refuse_catalog_install(plugin_id)
    async with _get_plugin_lock(plugin_id):
        result = await _do_install(plugin_id, file_url)
        await plugin_drivers.follow(*plugin_drivers.drivers_of(plugin_id))
        return result


async def _do_install(plugin_id: str, file_url: str) -> dict[str, Any]:
    """Install body, run while holding the plugin lock (see install_plugin /
    core/plugin_update.py). Assumes plugin_id is already validated."""
    source = _validate_catalog_url(file_url)
    PLUGIN_REPO_DIR.mkdir(parents=True, exist_ok=True)
    plugin_dir = PLUGIN_REPO_DIR / plugin_id

    if plugin_dir.exists():
        raise ValueError(f"Plugin '{plugin_id}' is already installed")

    # Fetched before anything is downloaded, so a plugin whose bytes don't match
    # the catalog is refused with nothing yet written to plugin_repo/.
    install = _CatalogInstall(source, await _plugin_catalog_check(plugin_id, source))

    async def download(folder: Path) -> None:
        await _download_plugin(plugin_id, file_url, folder, install)
        # Written last, over anything of that name the download carried: the
        # plugin's updates come from this catalog and no other.
        plugin_catalogs.record(folder, source)

    return await _install_into(plugin_id, plugin_dir, download)


#: Writes a plugin's files into the folder it is given.
PutFiles = Callable[[Path], Awaitable[None]]


async def _install_into(plugin_id: str, plugin_dir: Path, put_files: PutFiles) -> dict[str, Any]:
    """The install's stages once ``plugin_dir`` is free: the files put in
    place, what the plugin declares (the systems it runs on and its minimum
    OpenAVC version, then its dependencies), the folder on disk, so a power
    cut after the install leaves it whole, and its code loaded, answered as
    ``_registered`` answers.
    A failure on the way removes the folder and its drivers, and is raised."""
    try:
        await put_files(plugin_dir)
        await _install_declared(plugin_id, plugin_dir)
        await asyncio.to_thread(flush_tree, plugin_dir)
        return _registered(plugin_id, plugin_dir)

    except Exception:  # Catch-all: ensures cleanup of partial install before re-raising
        if plugin_dir.exists():
            shutil.rmtree(plugin_dir, ignore_errors=True)
        plugin_drivers.release(plugin_id)
        raise


#: How ``install_files`` answers a plugin installed here already.
KEPT = "kept"


def download_failure(plugin_id: str, exc: Exception) -> str | None:
    """THE sentence for a plugin whose download did not arrive, an install's or
    an update's, or None when ``exc`` is some other failure. A refused
    certificate or proxy says so (``utils/outbound.internet_failure``)."""
    if isinstance(exc, httpx.HTTPStatusError):
        # A stale catalog entry, a moved file: which address, and what it said.
        return (
            f"Could not fetch plugin '{plugin_id}' from {exc.request.url}: "
            f"upstream returned {exc.response.status_code}"
        )
    if isinstance(exc, httpx.RequestError):
        return internet_failure(exc, "raw.githubusercontent.com") or (
            f"Could not download plugin '{plugin_id}'. Check that this system can reach the internet."
        )
    return None


async def install_files(plugin_id: str, put_files: PutFiles) -> dict[str, Any]:
    """Install a plugin whose files arrive with a project's bundle, through
    the stages an install from a catalog goes through: the plugin id rule
    (``ValueError``), the plugin's lock, the systems it runs on
    (``NotForThisSystem``), its minimum OpenAVC version
    (``NeedsNewerOpenAVC``), its dependencies and its load, answered as an
    install is.

    A plugin installed here already is kept, files and all, and answered
    ``KEPT`` with the version installed (``version``) and the version that
    arrived (``arrived_version``), each empty when its source does not say."""
    plugin_id = _validate_plugin_id(plugin_id)
    async with _get_plugin_lock(plugin_id):
        plugin_dir = PLUGIN_REPO_DIR / plugin_id
        if plugin_dir.exists():
            return await _kept(plugin_id, plugin_dir, put_files)
        PLUGIN_REPO_DIR.mkdir(parents=True, exist_ok=True)
        return await _install_into(plugin_id, plugin_dir, put_files)


async def _kept(plugin_id: str, plugin_dir: Path, put_files: PutFiles) -> dict[str, Any]:
    """The answer for a plugin installed here already. The version that
    arrived is read from a copy put in a folder of its own, outside the
    plugin folder, which is then removed."""
    with tempfile.TemporaryDirectory() as staging:
        arrived = Path(staging) / plugin_id
        arrived.mkdir()
        await put_files(arrived)
        arrived_version = plugin_outcome.info_text(plugin_outcome.source_info(arrived), "version")
    return {
        "status": KEPT,
        "plugin_id": plugin_id,
        "version": plugin_outcome.info_text(_installed_info(plugin_dir), "version"),
        "arrived_version": arrived_version,
    }


async def _download_plugin(
    plugin_id: str, file_url: str, plugin_dir: Path, install: _CatalogInstall,
) -> None:
    """The plugin's files from ``file_url`` into ``plugin_dir``: one ``.py``
    file, a zip archive, or a folder of the catalog. Every request is held to
    the install's catalog, and each file is checked against its hashes before
    it is written."""
    source, check = install.catalog, install.check
    async with internet_client(
        timeout=30.0,
        follow_redirects=True,
        event_hooks={"request": [_held_to(source)]},
    ) as client:
        if file_url.endswith(".py"):
            # Single file plugin
            content = await _download_capped(client, file_url, label="plugin file")
            await check.check(catalog_relpath(file_url, owner_repo=source.owner_repo), content)
            plugin_dir.mkdir(parents=True, exist_ok=True)
            filename = _sanitize_filename(Path(urlparse(file_url).path).name)
            target = safe_path_within(plugin_dir, filename)
            if target is None:
                raise ValueError(f"Unsafe plugin filename: {filename!r}")
            target.write_bytes(content)
            log.info(f"Installed plugin '{plugin_id}' from {filename}")

        elif file_url.endswith(".zip"):
            # Zip archive — extract off the event loop. The archive is
            # checked as one file, before extraction: an archive verified
            # afterwards has already written its members to disk.
            content = await _download_capped(client, file_url, label="plugin archive")
            await check.check(catalog_relpath(file_url, owner_repo=source.owner_repo), content)
            plugin_dir.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(_extract_plugin_zip, content, plugin_dir)
            log.info(f"Installed plugin '{plugin_id}' from zip archive")

        else:
            # Directory — download all files via GitHub Contents API
            plugin_dir.mkdir(parents=True, exist_ok=True)
            # Extract the path relative to the repo from the raw URL
            repo_path = file_url.replace(source.raw_url + "/", "")
            await _download_github_directory(client, repo_path, plugin_dir, install=install)
            # The listing that drove that walk came from the network, so
            # check it delivered the whole manifest and not a subset —
            # per-file hashes say nothing about a file that was dropped.
            check.require_complete()
            log.info(f"Installed plugin '{plugin_id}' from directory")


def _registered(plugin_id: str, plugin_dir: Path) -> dict[str, Any]:
    """Register the plugin class now, and answer how the install ended: a
    plugin whose code did not load is still installed (its files are there
    to update or uninstall), answered ``load_failed`` with why. Either says
    what needs attention (core/plugin_outcome.py ``attention``)."""
    register_error = load_installed(plugin_id, plugin_dir)
    if register_error:
        return {
            "status": plugin_outcome.LOAD_FAILED,
            "plugin_id": plugin_id,
            "error": register_error,
            **plugin_outcome.attention(plugin_dir),
        }
    return _installed_answer(plugin_id, plugin_dir)


def _installed_answer(plugin_id: str, plugin_dir: Path) -> dict[str, Any]:
    return {"status": "installed", "plugin_id": plugin_id, **plugin_outcome.attention(plugin_dir)}


async def retry_dependencies(plugin_id: str) -> dict[str, Any]:
    """Run an installed plugin's dependency stage again, and nothing else:
    answered as an install is. A plugin whose code did not load is loaded
    again, since a package it lacked may be there now."""
    plugin_id = _validate_plugin_id(plugin_id)
    async with _get_plugin_lock(plugin_id):
        plugin_dir = PLUGIN_REPO_DIR / plugin_id
        if not plugin_dir.is_dir():
            raise ValueError(f"Plugin '{plugin_id}' is not installed")
        await _install_dependencies(plugin_id, plugin_dir, _read_declarations(plugin_dir))
        if plugin_id in _PLUGIN_CLASS_REGISTRY:
            return _installed_answer(plugin_id, plugin_dir)
        result = _registered(plugin_id, plugin_dir)
    await plugin_drivers.follow(*plugin_drivers.drivers_of(plugin_id))
    return result


def load_installed(plugin_id: str, plugin_dir: Path) -> str | None:
    """Load a plugin that has just arrived in ``plugin_dir`` and record how
    its code loaded (core/plugin_outcome.py): None once its class is
    registered, else why not. Every door that puts a plugin's files in place
    calls it: an install, an update and its put-back, a project bundle."""
    error = _register_installed_plugin(plugin_id, plugin_dir)
    if error:
        # Every way it fails, in the Log, where the AI assistant's answer
        # for a plugin that did not load sends the reader.
        log.warning(f"Plugin '{plugin_id}' was installed but did not load: {error}")
    plugin_outcome.note_load(plugin_dir, error)
    return error


async def _download_github_directory(
    client: httpx.AsyncClient, repo_path: str, dest_dir: Path,
    *, install: _CatalogInstall, budget: "_DownloadBudget | None" = None,
    _depth: int = 0, _max_depth: int = 5,
) -> None:
    """Recursively download a directory of the install's catalog from GitHub
    using the Contents API."""
    source = install.catalog
    if budget is None:
        budget = _DownloadBudget()
    if _depth >= _max_depth:
        log.warning(f"Skipping directory at depth {_depth} (max {_max_depth}): {repo_path}")
        return

    api_url = f"{source.contents_url}/{repo_path}?ref=main"
    # Re-validate: repo_path is built from a (now-validated) file_url and from
    # nested entry names; this catches a '..' that would walk the api path off
    # the catalog repo (defense in depth against a tampered listing).
    plugin_catalogs.require_within(source, api_url)
    resp = await client.get(api_url)
    resp.raise_for_status()
    entries = resp.json()

    if not isinstance(entries, list):
        raise ValueError(f"Expected directory listing, got: {type(entries)}")

    for entry in entries:
        name = entry.get("name", "")
        entry_type = entry.get("type", "")
        if not _is_safe_entry_name(name):
            log.warning(f"Skipping directory entry with unsafe name: {name!r}")
            continue
        safe_name = _sanitize_filename(name)
        if not safe_name:
            log.warning(f"Skipping file with unsafe name: {name!r}")
            continue
        # is_relative_to guard (parity with the zip path) so a sanitized name
        # can never resolve outside the plugin dir.
        target = safe_path_within(dest_dir, safe_name)
        if target is None:
            log.warning(f"Skipping entry that escapes the plugin dir: {name!r}")
            continue
        if entry_type == "file":
            download_url = entry.get("download_url", "")
            if download_url:
                # The download_url is harvested from a network-controlled JSON
                # body — re-validate it against the catalog before fetching
                # (the top-level file_url check doesn't cover nested URLs).
                plugin_catalogs.require_within(source, download_url)
                content = await _download_capped(
                    client, download_url, label=f"plugin file {safe_name}"
                )
                budget.add_file(len(content))
                # Checked before the write. The manifest is keyed by the file's
                # real repo path, not the sanitized local name, so a listing
                # that renames a file on the way in cannot find a hash to match.
                await install.check.check(
                    catalog_relpath(download_url, owner_repo=source.owner_repo), content,
                )
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
        elif entry_type == "dir":
            target.mkdir(parents=True, exist_ok=True)
            await _download_github_directory(
                client, f"{repo_path}/{name}", target,
                install=install, budget=budget,
                _depth=_depth + 1, _max_depth=_max_depth,
            )


# ──── What the plugin declares ────


def _read_declarations(plugin_dir: Path) -> Declared | None:
    """The plugin's declarations, read from source without running it, from
    the file the loader would take its class from."""
    return read_folder(plugin_dir).declared


def _declared(plugin_id: str, declared: Declared | None, key: str) -> Any:
    """``PLUGIN_INFO[key]``, or None. A value the source computes is None
    here too, and the log names it."""
    if declared is None:
        return None
    value = info_value(declared.info, key)
    if value is UNREAD:
        log.warning(
            f"Plugin '{plugin_id}': PLUGIN_INFO['{key}'] is built when the plugin "
            "runs, so it could not be read before installing and nothing was done for it"
        )
        return None
    return value


def _declared_entries(
    plugin_id: str, declared: Declared | None, key: str, entry_type: type
) -> list:
    """The entries of the list ``PLUGIN_INFO[key]`` that are ``entry_type``.
    Anything else in its place installs nothing, and the log names it."""
    value = _declared(plugin_id, declared, key)
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        log.warning(f"Plugin '{plugin_id}': PLUGIN_INFO['{key}'] is not a list, so nothing was installed for it")
        return []
    entries = [entry for entry in value if isinstance(entry, entry_type)]
    if len(entries) < len(value):
        log.warning(
            f"Plugin '{plugin_id}': PLUGIN_INFO['{key}'] has entries that are not "
            f"{_ENTRY_WORDS[entry_type]}; they were left out"
        )
    return entries


_ENTRY_WORDS = {str: "text", dict: "a dict"}


async def _install_declared(plugin_id: str, plugin_dir: Path) -> None:
    """What the plugin declares, read once from the file the loader will
    import, before anything is installed for it: a plugin for another system
    or one that needs a newer OpenAVC is refused first (otherwise its
    dependencies would install and the mismatch would only surface at
    enable), then its pip and native dependencies (e.g. hidapi.dll for
    Stream Deck) are installed."""
    declared = _read_declarations(plugin_dir)
    _check_platforms(plugin_id, declared)
    _check_min_openavc_version(plugin_id, declared)
    await _install_dependencies(plugin_id, plugin_dir, declared)


async def _install_dependencies(plugin_id: str, plugin_dir: Path, declared: Declared | None) -> None:
    """The dependency stage: the plugin's pip and native dependencies
    installed, and what is unmet written to its outcome record."""
    unmet = [*await _install_pip_deps(plugin_id, declared), *await _install_native_deps(plugin_id, declared)]
    plugin_outcome.note_dependencies(plugin_dir, unmet)


async def _install_pip_deps(plugin_id: str, declared: Declared | None) -> list[plugin_outcome.Unmet]:
    """Install a plugin's declared pip dependencies into plugin_repo/.deps/:
    what is unmet."""
    deps = _declared_entries(plugin_id, declared, "dependencies", str)
    if not deps:
        return []

    deps_dir = PLUGIN_REPO_DIR / ".deps"
    deps_dir.mkdir(exist_ok=True)

    # plugin_wheels owns the install itself, including the safety gate on these
    # untrusted specifier strings and the frozen-vs-pip strategy choice.
    return await install_requirements(deps, deps_dir, plugin_id)


async def _install_native_deps(plugin_id: str, declared: Declared | None) -> list[plugin_outcome.Unmet]:
    """Check and install native dependencies declared in PLUGIN_INFO: what
    is unmet."""
    native_deps = _declared_entries(plugin_id, declared, "native_dependencies", dict)
    if not native_deps:
        return []
    return await install_native_deps(plugin_id, native_deps)


class NotForThisSystem(ValueError):
    """The plugin's ``platforms`` leave out this system: ``why`` says which
    systems it runs on and which this one is ("runs on Windows and Linux;
    this system is macOS"), so a door that brings plugins in another way (a
    project's bundle) can say it in its own sentence."""

    def __init__(self, plugin_id: str, said: str):
        self.why = said[0].lower() + said[1:]
        super().__init__(f"Plugin '{plugin_id}' {self.why}.")


def _check_platforms(plugin_id: str, declared: Declared | None) -> None:
    """Raise ``NotForThisSystem`` when the plugin does not run on this system
    (core/plugin_platforms.py). Platforms the source computes when it runs
    are judged by its start."""
    said = not_for_this_system(_declared(plugin_id, declared, "platforms"))
    if said:
        raise NotForThisSystem(plugin_id, said)


class NeedsNewerOpenAVC(ValueError):
    """The plugin declares a ``min_openavc_version`` newer than this system:
    ``required`` and ``current``, so a door that brings plugins in another
    way (a project's bundle) can say what to do next in its own words."""

    def __init__(self, plugin_id: str, required: str, current: str):
        super().__init__(
            f"Plugin '{plugin_id}' requires OpenAVC v{required} or later "
            f"(current: v{current}). Update OpenAVC, then install it again."
        )
        self.required = required
        self.current = current


def _check_min_openavc_version(plugin_id: str, declared: Declared | None) -> None:
    """Raise ``NeedsNewerOpenAVC`` if the plugin requires a newer OpenAVC
    than running.

    Called during install (before pip deps install + class registration)
    so the user doesn't pay for a download that's going to fail to enable
    later anyway. Mirrors the runtime check in core/plugin_manifest.py.
    """
    min_version = _declared(plugin_id, declared, "min_openavc_version")
    if not min_version or not isinstance(min_version, str):
        return
    from openavc.version import __version__
    try:
        from packaging.version import Version, InvalidVersion
    except ImportError:
        # packaging is a hard dependency; if it's missing something else
        # is very wrong — fail open rather than block the install.
        return
    try:
        if Version(__version__) < Version(min_version):
            raise NeedsNewerOpenAVC(plugin_id, min_version, __version__)
    except InvalidVersion:
        # Bad version string in PLUGIN_INFO is a plugin authoring bug,
        # not a runtime blocker. Let it through; validate_manifest will
        # surface it on enable.
        return


def _clear_installed_bytecode(plugin_dir: Path) -> None:
    """Discard caches for replaced source, including PYTHONPYCACHEPREFIX.

    A same-size update within one timestamp second otherwise reuses the old
    code. Moving the old directory only removes an adjacent __pycache__, not
    a cache outside that directory. Clear helpers too, including lazy imports.
    """
    for source in plugin_dir.rglob("*.py"):
        Path(importlib.util.cache_from_source(str(source))).unlink(missing_ok=True)
    importlib.invalidate_caches()


def _register_installed_plugin(plugin_id: str, plugin_dir: Path) -> str | None:
    """Try to import and register a newly installed plugin: None on success,
    or why it did not load (``load_installed`` records it).

    The plugin is loaded as the startup scan loads a folder
    (core/plugin_import.py ``load_plugin_class``), holding it to a class
    whose id is ``plugin_id``: inside a per-plugin package namespace, so a
    multi-file plugin's helper modules import via relative imports and can't
    collide with another plugin's same-named helpers in sys.modules.

    The drivers in its ``drivers`` folder are registered with it
    (drivers/plugin_drivers.py), whether or not its class loads, as a start
    registers them; the door that called says so afterwards
    (``plugin_drivers.follow``).
    """
    try:
        _clear_installed_bytecode(plugin_dir)
    except OSError as exc:
        return f"OpenAVC could not refresh cached plugin code. Check write access to the Python cache directory, then retry: {exc}"
    # Refresh the whole package before loading the new entry and its helpers.
    purge_plugin_modules(f"plugin_{plugin_dir.name}")
    add_deps_to_import_path(PLUGIN_REPO_DIR / ".deps")
    plugin_drivers.load(plugin_id, plugin_dir)

    loaded = load_plugin_class(plugin_dir, plugin_id)
    if loaded.plugin_class is None:
        return loaded.problem
    register_plugin_class(loaded.plugin_class)
    log.info(f"Registered plugin class '{plugin_id}'")
    return None


# ──── Uninstall ────


def uninstall_refusal(plugin_id: str, project_plugins: dict | None = None) -> str | None:
    """Why ``plugin_id`` may not be uninstalled now, or None when it may:
    THE rule a door asks before it stops the plugin, so one that stays is
    never stopped for a removal that does not happen, and that
    ``uninstall_plugin`` holds to under its lock. An id that could not be a
    plugin's raises ``ValueError``, as every installer entry point does."""
    plugin_id = _validate_plugin_id(plugin_id)
    if not (PLUGIN_REPO_DIR / plugin_id).exists():
        return f"Plugin '{plugin_id}' is not installed"
    if is_part_of_system(plugin_id):
        return CANNOT_UNINSTALL
    entry = (project_plugins or {}).get(plugin_id)
    if entry is not None:
        enabled = entry.enabled if hasattr(entry, "enabled") else entry.get("enabled", False)
        if enabled:
            return (
                f"Plugin '{plugin_id}' is currently enabled in the project. "
                f"Disable it before uninstalling."
            )
    # Its drivers go with it, so not while a project device is on one.
    return plugin_drivers.in_use(plugin_id)


def with_removal(listed: dict[str, Any], project_plugins: dict | None = None) -> dict[str, Any]:
    """``listed``, an installed plugin as a list names it (by ``plugin_id``,
    or by ``id`` in Browse's installed list), with what ``uninstall_refusal``
    says of it now: ``uninstall_refusal``, the rule's sentence, when it may
    not be uninstalled, and nothing added when it may. The Programmer's lists
    carry it, so its Uninstall is held back by this rule and keeps none of
    its own."""
    plugin_id = listed.get("plugin_id") or listed.get("id") or ""
    # A folder whose name no plugin could have is answered with the id rule's
    # sentence, the one uninstall_refusal raises for it.
    refusal = plugin_id_problem(plugin_id) or uninstall_refusal(plugin_id, project_plugins)
    return {**listed, "uninstall_refusal": refusal} if refusal else listed


async def uninstall_plugin(
    plugin_id: str,
    project_plugins: dict | None = None,
    *,
    remove_data: bool = False,
) -> dict[str, Any]:
    """
    Uninstall a plugin. Refused (``ValueError``) when ``uninstall_refusal``
    says it may not go: it is not installed, it is part of the system, the
    current project has it enabled, or a project device is on one of its
    drivers. Its drivers go with it (drivers/plugin_drivers.py).

    Args:
        plugin_id: Plugin to uninstall.
        project_plugins: Current project's plugins dict (for safety check).
        remove_data: If True, also delete the plugin's persistent data
            directory (PLUGIN_DATA_DIR/<plugin_id>). Default False — the
            data dir is kept so a future reinstall of the same plugin can
            pick up cached binaries, downloaded models, etc., without
            re-downloading. Users opt in via the IDE uninstall dialog or
            the REST endpoint's `?remove_data=true` query parameter.
    """
    plugin_id = _validate_plugin_id(plugin_id)
    async with _get_plugin_lock(plugin_id):
        plugin_dir = PLUGIN_REPO_DIR / plugin_id
        refusal = uninstall_refusal(plugin_id, project_plugins)
        if refusal:
            raise ValueError(refusal)

        # Remove code, and the drivers that came with it
        shutil.rmtree(plugin_dir, ignore_errors=True)
        unregister_plugin_class(plugin_id)
        await plugin_drivers.follow(*plugin_drivers.release(plugin_id))

        # Optionally remove data
        data_removed = False
        if remove_data:
            data_dir = PLUGIN_DATA_DIR / plugin_id
            if data_dir.exists():
                shutil.rmtree(data_dir, ignore_errors=True)
                data_removed = True

        log.info(
            "Uninstalled plugin '%s'%s",
            plugin_id,
            " (data discarded)" if data_removed else "",
        )

        return {"status": "uninstalled", "plugin_id": plugin_id, "data_removed": data_removed}


def get_plugin_data_info(plugin_id: str) -> dict[str, Any]:
    """Report whether a plugin has a persistent data directory and its size.

    Used by the IDE to show a "discard X MB of plugin data?" prompt when
    the user uninstalls a plugin. Returns size 0 with exists=False when
    the plugin has never written to its data dir.
    """
    plugin_id = _validate_plugin_id(plugin_id)
    data_dir = PLUGIN_DATA_DIR / plugin_id

    if not data_dir.exists():
        return {"plugin_id": plugin_id, "exists": False, "size_bytes": 0}

    size = 0
    for entry in data_dir.rglob("*"):
        if entry.is_file():
            try:
                size += entry.stat().st_size
            except OSError:
                pass
    return {"plugin_id": plugin_id, "exists": True, "size_bytes": size}


# ──── List Installed ────


def list_installed_plugins() -> list[dict[str, Any]]:
    """List all plugins installed in plugin_repo/, as Browse reads them:
    each ``loaded``, or ``load_failed`` with why when its outcome record
    says its code did not load (core/plugin_outcome.py)."""
    if not PLUGIN_REPO_DIR.is_dir():
        return []
    installed = [
        _installed_item(entry)
        for entry in sorted(PLUGIN_REPO_DIR.iterdir())
        if entry.is_dir() and not entry.name.startswith((".", "_"))
    ]
    return _marked_part_of_system(installed)


def _installed_info(plugin_dir: Path) -> dict:
    """An installed plugin's ``PLUGIN_INFO``: its registered class's, or as
    its source declares it when its code did not load."""
    registered = _PLUGIN_CLASS_REGISTRY.get(plugin_dir.name)
    return getattr(registered, "PLUGIN_INFO", None) or plugin_outcome.source_info(plugin_dir)


def _installed_item(plugin_dir: Path) -> dict[str, Any]:
    """One installed plugin as the Installed list reads it: its name and
    version from its registered class, or from its source when its code did
    not load, and how its code loaded (core/plugin_outcome.py)."""
    info = _installed_info(plugin_dir)
    item: dict[str, Any] = {
        "id": plugin_dir.name,
        "name": info.get("name") or plugin_dir.name,
        "version": info.get("version") or "",
        "source": "community",
        **plugin_outcome.browse_status(plugin_dir, registered=plugin_dir.name in _PLUGIN_CLASS_REGISTRY),
    }

    # The catalog its updates come from; absent when none is its own.
    catalog = plugin_catalogs.came_from(plugin_dir)
    if catalog is not None:
        item["catalog"] = catalog.id
        item["catalog_name"] = catalog.name
    return item


def _marked_part_of_system(installed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each installed plugin, with ``part_of_system`` on the ones the
    system's installer named (core/system_plugins.py)."""
    system = part_of_system()
    return [
        {**item, "part_of_system": True} if item["id"] in system else item
        for item in installed
    ]
