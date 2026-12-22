"""Install a plugin's Python requirements into a target directory.

Two strategies behind one door (``install_requirements``): in a normal
checkout it shells out to pip, and in a frozen PyInstaller build — where
``sys.executable`` is the server exe and pip does not exist — it resolves and
downloads wheels from PyPI itself. Choosing between them is package-manager
knowledge, not plugin knowledge, so it lives here rather than in the caller.

The frozen path is a small pip: what a requirement string means (its name,
extras, version specifiers and environment marker, which release it allows,
and which of an installed package's ``Requires-Dist`` apply for the extras
asked of it) is ``plugin_requirements``', which asks ``packaging`` as pip
does; this module adds wheel-tag compatibility scoring against the running
interpreter and platform, and a breadth-first walk (``_InstallRun``) that
installs each package once and queues its dependencies once per extra asked
of it, read out of the wheel's METADATA, or out of the copy already here.
It is deliberately simple — no dependency solver, no sdist builds — because
the plugins that need it declare a handful of pure or wheel-shipped packages.

A copy already here is never fetched or installed again, by either route,
whatever version is asked (``_here``). It is found by its METADATA, so by its
version too: the server's own copy, which a plugin imports ahead of anything
in .deps, or else the one in the shared .deps folder, which another plugin may
use. One whose version does not meet the requirement is kept, and the log says
so. pip is never given it: its ``--target`` would keep the code and write a
second version record beside it, after which no later run could tell which
version is there. Most of the frozen build's own packages carry no METADATA;
one of those is found by the import name its name gives, and its version is
not known.

Requirement strings arrive from community plugin source and are untrusted:
``install_requirements`` runs every one through ``_is_safe_requirement``
before anything reaches pip's argv or a PyPI query.

Neither route fails the install for a package it could not install: each
answers what is unmet (core/plugin_outcome.py ``Unmet``), named as the plugin
asked for it, why in OpenAVC's words (the Log has pip's or the network's),
and whether a retry could change it. A copy kept at a version that does not
meet its requirement is unmet too, with no retry.
"""

import asyncio
import csv
import email
import importlib.metadata
import importlib.util
import platform as platform_mod
import re
import sys
import zipfile
from email.message import Message
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import NamedTuple

import httpx
from packaging import tags as packaging_tags
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

from openavc.core import plugin_requirements
from openavc.core.plugin_artifacts import _check_zip_bomb, _download_capped
from openavc.core.plugin_outcome import Unmet
from openavc.utils.fileio import flush_tree, flush_written
from openavc.utils.logger import get_logger
from openavc.utils.paths import safe_path_within
from openavc.utils.spawn import CREATE_NO_WINDOW
from openavc.utils.outbound import internet_client

log = get_logger(__name__)

_VCS_PREFIXES = ("git+", "hg+", "svn+", "bzr+")


def _is_safe_requirement(req: str) -> bool:
    """True if ``req`` is a plain name-based pip requirement.

    Rejects exactly the shapes that turn ``pip install <req>`` into something
    other than "install this named package from the default index":
      - a leading '-' / '.' / path char -> pip option injection
        ('--index-url=...', '-r file', '-e .') or a local path install
      - a URL ('http://...', 'file://...') -> arbitrary download/sdist exec
      - a VCS spec ('git+https://...') -> clone + setup.py exec
      - a PEP 508 direct reference ('name @ url')
    Extras ('pkg[extra]'), version specifiers, and environment markers
    ('pkg; sys_platform=="win32"') are PEP 508 features that stay one argv
    element under shell=False, so they're allowed.
    """
    s = req.strip()
    if not s or s[0] in "-./\\":
        return False
    low = s.lower()
    if "://" in low or "@" in s or any(p in low for p in _VCS_PREFIXES):
        return False
    # The leading token must be a valid PEP 503 distribution name.
    return bool(re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*", s))


async def install_requirements(
    requirements: list[str], deps_dir: Path, plugin_id: str
) -> list[Unmet]:
    """Install ``requirements`` into ``deps_dir``, by whichever route works
    here: what is unmet afterwards (the module docstring).

    The safety gate runs at this door rather than in the caller so it cannot be
    bypassed by reaching the installer directly — raising aborts the whole
    install, and the caller cleans up the partial directory or rolls back an
    update.
    """
    for req in requirements:
        if not _is_safe_requirement(req):
            raise ValueError(
                f"Unsafe dependency specifier in plugin '{plugin_id}': {req!r}. "
                "Dependencies must be plain 'package' or 'package>=x.y' names."
            )

    log.info(f"Installing pip dependencies for '{plugin_id}': {requirements}")

    if getattr(sys, "frozen", False):
        # Frozen (PyInstaller): sys.executable is the server exe, not Python.
        # Download wheels directly from PyPI instead.
        return await _install_deps_from_pypi(requirements, deps_dir, plugin_id)
    return await _install_with_pip(requirements, deps_dir, plugin_id)


#: What pip's run, when it did not succeed, says of each package it left out.
_PIP_TIMED_OUT = "pip did not finish within 2 minutes"
_PIP_FAILED = "pip could not install it; the Log has pip's message"
_PIP_NOT_RUN = "pip could not be run; the Log has why"


async def _install_with_pip(requirements: list[str], deps_dir: Path, plugin_id: str) -> list[Unmet]:
    """pip installs, in one run, each requirement with no copy here: what is
    unmet is each copy here that does not meet its requirement and, when the
    run did not succeed, each requirement pip was given that has no copy here
    afterwards."""
    asked, unmet = [], []
    for req in requirements:
        here = _here_for_pip(req, deps_dir, plugin_id)
        if here is None:
            asked.append(req)
        elif here.kept is not None:
            unmet.append(here.kept)
    failure = None
    if asked:
        failure = await _run_pip(asked, deps_dir, plugin_id)
        await asyncio.to_thread(flush_tree, deps_dir)
    if failure is not None:
        unmet += [left for left in (_left_out_by_pip(req, deps_dir, failure) for req in asked) if left is not None]
    return unmet


async def _run_pip(requirements: list[str], deps_dir: Path, plugin_id: str) -> str | None:
    """Run pip once over ``requirements``: None when it succeeded, else what
    each package it left out is told. Async subprocess, not subprocess.run —
    a pip resolve can take the full 120s and this runs on the event loop of a
    live engine (device polling, WS, cloud heartbeats)."""
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "pip", "install",
            "--target", str(deps_dir), *requirements,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )
        try:
            _stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=120
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            log.warning(
                f"Could not install deps for '{plugin_id}': "
                f"pip timed out after 120s"
            )
            return _PIP_TIMED_OUT
        if proc.returncode != 0:
            log.warning(
                f"pip install failed for '{plugin_id}': "
                f"{stderr.decode('utf-8', errors='replace')}"
            )
            return _PIP_FAILED
    except OSError as e:
        log.warning(f"Could not install deps for '{plugin_id}': {e}")
        return _PIP_NOT_RUN
    return None


def _here_for_pip(req: str, deps_dir: Path, plugin_id: str) -> "_Here | None":
    """``_here`` for the plugin's ``req``, or None when pip is to be given it:
    no copy is here, or it is a string only pip can judge (pip refuses it, and
    ``_left_out_by_pip`` names it). One whose marker rules out this machine
    installs nothing."""
    try:
        requirement = plugin_requirements.parse(req)
        if not plugin_requirements.applies_here(requirement):
            return _NOTHING_TO_INSTALL
    except plugin_requirements.UNREADABLE:
        return None
    return _here(plugin_id, requirement, canonicalize_name(requirement.name), deps_dir)


def _left_out_by_pip(req: str, deps_dir: Path, failure: str) -> Unmet | None:
    """``req`` unmet, told ``failure``, when pip's run that did not succeed
    left no copy of it here."""
    try:
        requirement = plugin_requirements.parse(req)
        if not plugin_requirements.applies_here(requirement):
            return None
    except plugin_requirements.UNREADABLE:
        return Unmet(req, _NOT_A_REQUIREMENT, retry=False)
    name = canonicalize_name(requirement.name)
    if _installed_copy(name, deps_dir) is not None or _found_by_import_name(name, deps_dir):
        return None
    return Unmet(req, failure)


async def _install_deps_from_pypi(
    requirements: list[str], deps_dir: Path, plugin_id: str
) -> list[Unmet]:
    """Download and extract wheel files directly from PyPI: what is unmet.

    Used in frozen (PyInstaller) environments where pip is not available.
    Handles transitive dependencies by reading wheel METADATA.
    """
    run = _InstallRun(deps_dir, plugin_id)
    queue = [
        requirement
        for requirement in (run.plugin_requirement(req) for req in requirements)
        if requirement is not None
    ]
    async with internet_client(timeout=30.0, follow_redirects=True) as client:
        while queue:
            queue.extend(await run.take(client, queue.pop(0)))
    return run.unmet


class _InstallRun:
    """One frozen install's walk through a plugin's requirements.

    Each package is installed once, and its dependencies are queued once for
    the package itself and once for each extra asked of it, however many
    requirements ask; so an extra asked of a package installed earlier, in
    this run or by another plugin, or of one the server carries, still brings
    what that extra needs. What a package depends on is read out of its
    METADATA, from the wheel just installed or from the copy already here.
    """

    def __init__(self, deps_dir: Path, plugin_id: str):
        self.deps_dir = deps_dir
        self.plugin_id = plugin_id
        #: What could not be installed as asked, in the order it was met.
        self.unmet: list[Unmet] = []
        # Each package met, by name: the extras whose dependencies are queued
        # ("" for its own).
        self._queued: dict[str, set[str]] = {}
        # Its METADATA, once read; None when there is none to read.
        self._metadata: dict[str, Message | None] = {}

    async def take(self, client: httpx.AsyncClient, requirement: Requirement) -> list[Requirement]:
        """Install ``requirement``'s package unless it is here already, and
        return the dependencies that brings for the extras it asks.

        A direct reference (``name @ url``, which a wheel's METADATA may
        carry; the gate refuses it from a plugin) is never fetched.
        """
        if requirement.url:
            log.warning(
                f"[{self.plugin_id}] Skipping '{requirement}': it names a download "
                "address, and only releases from PyPI are installed"
            )
            self.unmet.append(Unmet(str(requirement), "it names a download address, not a PyPI release", retry=False))
            return []
        name = canonicalize_name(requirement.name)
        if name not in self._queued and not await self._install(client, requirement, name):
            return []
        return self._dependencies(name, requirement.extras)

    async def _install(self, client: httpx.AsyncClient, requirement: Requirement, name: str) -> bool:
        """Put ``requirement``'s package in .deps unless a copy is here
        already; False when it could not be."""
        if self._here_already(requirement, name):
            # What it depends on came with it.
            self._queued[name] = {""}
            return True
        try:
            wheel_url, wheel_name = await _find_best_wheel(client, requirement)
            if not wheel_url:
                log.warning(f"[{self.plugin_id}] No compatible wheel found for '{requirement}'")
                self.unmet.append(Unmet(str(requirement), _NO_RELEASE_HERE, retry=False))
                return False
            log.info(f"[{self.plugin_id}] Downloading {wheel_name}")
            wheel_bytes = await _download_capped(client, wheel_url, label=f"wheel {wheel_name}")
            # Wheels are zip files — extract into .deps/ off the loop
            metadata = await asyncio.to_thread(_extract_wheel, wheel_bytes, self.deps_dir)
        except (httpx.HTTPError, OSError, ValueError, zipfile.BadZipFile) as e:
            log.warning(f"[{self.plugin_id}] Failed to install '{requirement}': {e}")
            self.unmet.append(Unmet(str(requirement), _failed_download(e)))
            return False
        self._queued[name] = set()
        self._metadata[name] = metadata
        log.info(f"[{self.plugin_id}] Installed {wheel_name} to .deps/")
        return True

    def _here_already(self, requirement: Requirement, name: str) -> bool:
        """True when a copy of ``name`` is here already (``_here``); one
        whose version does not meet ``requirement`` is unmet."""
        here = _here(self.plugin_id, requirement, name, self.deps_dir)
        if here is None:
            return False
        self._metadata[name] = None if here.copy is None else here.copy.metadata
        if here.kept is not None:
            self.unmet.append(here.kept)
        return True

    def _dependencies(self, name: str, extras: set[str]) -> list[Requirement]:
        """What ``name`` depends on, for itself and the ``extras`` asked of
        it, that has not been queued yet."""
        new = ({""} | plugin_requirements.canonical_extras(extras)) - self._queued[name]
        if not new:
            return []
        self._queued[name] |= new
        metadata = self._metadata_of(name)
        if metadata is None:
            self._unreadable(name, new - {""})
            return []
        return self._requirements(name, metadata, new)

    def _requirements(self, name: str, metadata: Message, wanted: set[str]) -> list[Requirement]:
        """The requirements in ``name``'s ``metadata`` that apply here for
        ``wanted``: "" for the package's own, and each extra asked of it."""
        requires = metadata.get_all("Requires-Dist") or []
        provides = metadata.get_all("Provides-Extra") or []
        extras = sorted(wanted - {""})
        # pip reads a package's own dependencies and its extras' apart.
        reads = ([()] if "" in wanted else []) + ([extras] if extras else [])
        found = []
        for asked in reads:
            found += self._read(name, plugin_requirements.dependencies(requires, provides, asked))
        return found

    def _unreadable(self, name: str, extras: set[str]) -> None:
        """Say that what ``extras`` of ``name`` need is not installed, when
        the copy here has no METADATA that can be read."""
        if extras:
            asked = f"{name}[{','.join(sorted(extras))}]"
            log.warning(
                f"[{self.plugin_id}] What '{asked}' needs is not "
                f"installed: the copy of '{name}' here has no METADATA that can be read"
            )
            self.unmet.append(Unmet(asked, f"what it needs cannot be read from the {name} here", retry=False))

    def plugin_requirement(self, req: str) -> Requirement | None:
        """The requirement the plugin's ``req`` declares, or None (with a log
        line) when there is nothing to install for it here.

        A string pip would refuse (one that is not a requirement, or whose
        marker cannot be evaluated) is skipped rather than aborting the rest,
        as a failed download is, and is unmet. A requirement whose marker
        rules out this machine installs nothing, as pip ignores it.
        """
        try:
            requirement = plugin_requirements.parse(req)
            applies = plugin_requirements.applies_here(requirement)
        except plugin_requirements.UNREADABLE as e:
            log.warning(f"[{self.plugin_id}] Skipping '{req}': not a valid requirement ({e})")
            self.unmet.append(Unmet(req, _NOT_A_REQUIREMENT, retry=False))
            return None
        if not applies:
            log.info(f"[{self.plugin_id}] Skipping '{req}': its marker does not match this system")
            return None
        return requirement

    def _metadata_of(self, name: str) -> Message | None:
        """``name``'s METADATA: the wheel's this run installed, else the
        copy's found here (None when it has none that can be read)."""
        return self._metadata.get(name)

    def _read(self, name: str, found: plugin_requirements.Dependencies) -> list[Requirement]:
        """The requirements ``found`` applies here, with a log line for what
        it passed over."""
        for text in found.invalid:
            log.warning(f"[{self.plugin_id}] Skipping '{text}', which '{name}' needs: not a valid requirement")
        for extra in found.unknown_extras:
            log.warning(f"[{self.plugin_id}] '{name}' does not provide the extra '{extra}'")
        return found.requirements


#: Why a package is unmet, in OpenAVC's words; the Log has the rest.
_NOT_A_REQUIREMENT = "it is not a valid requirement"
_NO_RELEASE_HERE = "PyPI has no release of it that installs on this system"


def _failed_download(e: Exception) -> str:
    """Why a wheel whose download or extraction raised ``e`` is unmet."""
    if isinstance(e, httpx.HTTPError):
        return "its download from PyPI failed"
    if isinstance(e, OSError):
        return "it could not be written to the plugins' package folder"
    return "its download from PyPI could not be read"


def _kept(plugin_id: str, requirement: Requirement, name: str, copy: "_Copy") -> Unmet:
    """Say that ``copy``, which does not meet ``requirement``, stays: in the
    Log, and as what is unmet, which a retry cannot change."""
    if copy.the_servers:
        log.warning(
            f"[{plugin_id}] '{requirement}' is not met by {name} {copy.version}, "
            "which comes with OpenAVC; the plugin uses that copy"
        )
        return Unmet(str(requirement), f"OpenAVC comes with {name} {copy.version}, which the plugin uses", retry=False)
    log.warning(
        f"[{plugin_id}] '{requirement}' is not met by the {name} {copy.version} "
        "installed for plugins, which is kept"
    )
    return Unmet(
        str(requirement),
        f"the {name} {copy.version} installed for plugins, which another plugin may use, is kept",
        retry=False,
    )


def _extract_wheel(wheel_bytes: bytes, deps_dir: Path) -> Message | None:
    """Extract a wheel into .deps/, what it wrote on disk before it
    answers, and return its METADATA (sync; run via to_thread)."""
    written = []
    with zipfile.ZipFile(BytesIO(wheel_bytes)) as whl:
        _check_zip_bomb(whl, label="Wheel")
        for name in whl.namelist():
            # Skip .dist-info/RECORD (file hashes) — not needed
            target = safe_path_within(deps_dir, name)
            if target is None:
                log.warning(f"Skipping wheel entry with unsafe path: {name}")
                continue
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(whl.read(name))
                written.append(target)

        flush_written(deps_dir, written)
        return _wheel_metadata(whl)


def _wheel_metadata(whl: zipfile.ZipFile) -> Message | None:
    """The wheel's own METADATA, or None when it has none.

    Its own is the one in the ``.dist-info`` folder at the wheel's top; a
    package may carry others inside it, for what it vendors.
    """
    for name in whl.namelist():
        folder, _, file = name.partition("/")
        if folder.endswith(".dist-info") and file == "METADATA":
            try:
                return email.message_from_string(whl.read(name).decode("utf-8", errors="replace"))
            except (KeyError, OSError):
                return None
    return None


class _Copy(NamedTuple):
    """A copy of a package installed already, found by its METADATA."""

    #: Its METADATA; None when it has none, or .deps records several versions
    #: of the package and which one is on disk cannot be told.
    metadata: Message | None
    #: True for one the server carries itself, which a plugin imports ahead
    #: of anything in .deps.
    the_servers: bool

    @property
    def version(self) -> str | None:
        return None if self.metadata is None else self.metadata.get("Version")


class _Here(NamedTuple):
    """What is here already for a requirement: the copy found by its
    METADATA (None when found by its import name alone, or when nothing is to
    be installed here), and the line when that copy does not meet the
    requirement."""

    copy: _Copy | None
    kept: Unmet | None


#: A requirement whose marker rules out this machine: nothing to install.
_NOTHING_TO_INSTALL = _Here(None, None)


def _here(plugin_id: str, requirement: Requirement, name: str, deps_dir: Path) -> _Here | None:
    """The copy of ``name`` here already, whatever version ``requirement``
    asks, or None: the server's own is the one a plugin imports, and one in
    .deps may be another plugin's. The log says when its version does not
    meet ``requirement`` (then it is unmet), or cannot be read."""
    copy = _installed_copy(name, deps_dir)
    if copy is None and not _found_by_import_name(name, deps_dir):
        return None
    met = plugin_requirements.met_by(requirement, None if copy is None else copy.version)
    if met is False:
        return _Here(copy, _kept(plugin_id, requirement, name, copy))
    if met is None and requirement.specifier:
        log.info(
            f"[{plugin_id}] '{requirement}' is not checked: the version of the "
            f"{name} already installed cannot be read"
        )
    return _Here(copy, None)


def _installed_copy(name: str, deps_dir: Path) -> _Copy | None:
    """The copy of ``name`` a plugin imports, found by its METADATA: the
    server's own, which comes first on the import path, else the one in
    ``deps_dir``. None when neither records it."""
    for found in importlib.metadata.distributions(name=name, path=_servers_import_path(deps_dir)):
        if _carried(found):
            return _Copy(_read_metadata(found), the_servers=True)
    records = [
        _read_metadata(found)
        for found in importlib.metadata.distributions(name=name, path=[str(deps_dir)])
    ]
    if not records:
        return None
    # Records of several versions are left where an older install extracted a
    # newer release over an older one. One version found twice is one copy.
    versions = {None if metadata is None else metadata.get("Version") for metadata in records}
    return _Copy(records[0] if len(versions) == 1 else None, the_servers=False)


def _servers_import_path(deps_dir: Path) -> list[str]:
    """Where the server's own packages import from: the import path, less
    .deps."""
    deps = deps_dir.resolve()
    return [entry for entry in sys.path if Path(entry).resolve() != deps]


def _carried(found: importlib.metadata.Distribution) -> bool:
    """True when the code ``found`` records is here, not only the record: the
    frozen build keeps some packages' METADATA, and leaves some packages out.
    Asked of the top-level names its RECORD lists; one with no RECORD is not
    taken as here.

    The RECORD is read as written: ``Distribution.files`` drops a file not on
    disk, and the frozen build keeps pure-Python code in its archive.
    """
    names = set()
    for row in csv.reader((found.read_text("RECORD") or "").splitlines()):
        parts = PurePosixPath(row[0]).parts if row else ()
        if not parts:
            continue
        top = parts[0] if len(parts) > 1 else parts[0].split(".")[0]
        if top.isidentifier() and top != "__pycache__":
            names.add(top)
    return any(_importable(name) for name in names)


def _read_metadata(found: importlib.metadata.Distribution) -> Message | None:
    text = found.read_text("METADATA")
    return None if text is None else email.message_from_string(text)


def _found_by_import_name(name: str, deps_dir: Path) -> bool:
    """True when a copy of ``name`` with no METADATA is here, found by the
    import name its name gives: in .deps, or one of the server's own, most of
    whose METADATA the frozen build leaves out. A package whose import name is
    another (pyserial's is serial) is not found this way: it gets a copy in
    .deps, which the server's own, earlier on the import path, hides."""
    module = name.replace("-", "_")
    return (
        (deps_dir / module).is_dir()
        or (deps_dir / f"{module}.py").exists()
        or _importable(module)
    )


def _importable(module: str) -> bool:
    """True when top-level ``module`` can be imported here (found, not
    imported)."""
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _get_platform_tags() -> list[str]:
    """Get compatible platform tags for wheel matching, ordered by preference."""
    arch = platform_mod.machine().lower()
    system = platform_mod.system().lower()
    native = {
        "windows": _windows_platform_tags,
        "linux": _linux_platform_tags,
        "darwin": _mac_platform_tags,
    }.get(system)
    return [*(native(arch) if native else []), "any"]


def _windows_platform_tags(arch: str) -> list[str]:
    """The Windows wheel platform for this processor."""
    if arch in ("amd64", "x86_64"):
        return ["win_amd64"]
    if arch == "arm64":
        return ["win_arm64"]
    return ["win32"]


def _linux_platform_tags(arch: str) -> list[str]:
    """manylinux tags for a range of glibc versions (newer to older), then
    plain linux."""
    plat = {"amd64": "x86_64", "arm64": "aarch64"}.get(arch, arch)
    manylinux = [
        "manylinux_2_35", "manylinux_2_34", "manylinux_2_31",
        "manylinux_2_28", "manylinux_2_27", "manylinux_2_24",
        "manylinux_2_17", "manylinux2014", "manylinux2010", "manylinux1",
    ]
    return [f"{ml}_{plat}" for ml in manylinux] + [f"linux_{plat}"]


def _mac_platform_tags(arch: str) -> list[str]:
    """The macOS wheel platforms this Mac accepts, best first, as pip lists them."""
    release = platform_mod.mac_ver()[0]
    try:
        major, minor = (int(part) for part in (release.split(".") + ["0"])[:2])
    except ValueError:
        return []
    # A Python built for an older SDK reports macOS 11 and later as 10.16;
    # 11.0 is the oldest of those, so every wheel it accepts installs.
    version = (11, 0) if (major, minor) == (10, 16) else (major, minor)
    return list(packaging_tags.mac_platforms(version, arch))


def _get_python_tags() -> tuple[str, str]:
    """Get the Python version tag (e.g., 'cp312') and ABI tag."""
    major = sys.version_info.major
    minor = sys.version_info.minor
    # For frozen builds, read the version from the bundled DLL name
    if getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS", ""))
        for dll in meipass.glob("python3*.dll"):
            m = re.match(r"python(\d)(\d+)\.dll", dll.name)
            if m:
                major, minor = int(m.group(1)), int(m.group(2))
                break
    cp_tag = f"cp{major}{minor}"
    return cp_tag, cp_tag


async def _find_best_wheel(
    client: httpx.AsyncClient, requirement: Requirement
) -> tuple[str | None, str | None]:
    """Query PyPI for the release ``requirement`` allows and its best wheel here.

    Returns (url, filename) or (None, None) if nothing matches.
    """
    normalized = canonicalize_name(requirement.name)
    url = f"https://pypi.org/pypi/{normalized}/json"
    resp = await client.get(url)
    if resp.status_code == 404:
        return None, None
    resp.raise_for_status()
    # A project with thousands of releases takes tens of milliseconds to read
    # and choose from, so off the loop, as a wheel's extraction is.
    return await asyncio.to_thread(_choose_wheel, resp, requirement.specifier)


def _choose_wheel(
    resp: httpx.Response, specifier: SpecifierSet
) -> tuple[str | None, str | None]:
    """The (url, filename) of the wheel to install from a PyPI project
    response, or (None, None) (sync; run via to_thread)."""
    wheels = _wheels_here(_releases(resp.json()))
    yanked = {version for version, (_url, _name, is_yanked) in wheels.items() if is_yanked}

    version = plugin_requirements.newest_allowed(wheels, specifier, yanked)
    if version is None:
        return None, None
    url, name, _yanked = wheels[version]
    return url, name


def _releases(data: dict) -> dict[str, list]:
    """Each release with files in a PyPI project response, by version.

    The latest release alone (``info.version`` and its ``urls``) when the
    response lists no releases.
    """
    releases = {
        version: files
        for version, files in (data.get("releases") or {}).items()
        if files
    }
    if not releases:
        latest = (data.get("info") or {}).get("version")
        if latest and data.get("urls"):
            releases = {latest: data["urls"]}
    return releases


def _wheels_here(releases: dict[str, list]) -> dict[str, tuple[str, str, bool]]:
    """Each release with a wheel this machine can install, by version: the
    best such wheel's (url, filename, whether it is yanked).

    A file whose Requires-Python rules out this interpreter does not count,
    and a yanked file only when the release has no other, as pip chooses
    among files before versions. A release with nothing left is not offered,
    so an older one that has a wheel here is chosen instead.
    """
    machine = _this_machine()
    wheels = {}
    for version, files in releases.items():
        usable = [
            f for f in files
            if plugin_requirements.supports_this_python(f.get("requires_python"))
        ]
        url, name = _best_wheel([f for f in usable if not f.get("yanked")], machine)
        is_yanked = False
        if url is None:
            url, name = _best_wheel(usable, machine)
            is_yanked = True
        if url is not None and name is not None:
            wheels[version] = (url, name, is_yanked)
    return wheels


def _this_machine() -> tuple[str, str, list[str]]:
    """This interpreter's Python and ABI tags and this platform's tags, which
    a wheel's tags are matched against."""
    cp_tag, abi_tag = _get_python_tags()
    return cp_tag, abi_tag, _get_platform_tags()


def _best_wheel(
    files: list[dict], machine: tuple[str, str, list[str]]
) -> tuple[str | None, str | None]:
    """The (url, filename) of the wheel among one release's ``files`` that
    suits ``machine`` (``_this_machine``) best, or (None, None)."""
    cp_tag, abi_tag, platform_tags = machine

    scored = []
    for f in files:
        filename = f.get("filename", "")
        if f.get("packagetype") != "bdist_wheel" or not filename.endswith(".whl"):
            continue
        score = _wheel_score(filename, cp_tag, abi_tag, platform_tags)
        if score is not None:
            scored.append((score, f))
    if not scored:
        return None, None
    # min() keeps the first of equal scores.
    _score, best = min(scored, key=lambda pair: pair[0])
    return best.get("url"), best.get("filename", "")


def _wheel_score(
    filename: str, cp_tag: str, abi_tag: str, platform_tags: list[str]
) -> int | None:
    """How well a wheel suits this interpreter and platform (lower is
    better), or None when it cannot be installed here."""
    # Wheel filename: name-ver(-build)?-pytag-abitag-plattag.whl
    parts = filename[:-4].split("-")
    if len(parts) < 5:
        return None
    py_tags, wheel_abi, plat_tags = parts[-3], parts[-2], parts[-1]
    if not _python_tag_fits(py_tags, cp_tag):
        return None
    if wheel_abi not in (abi_tag, "none", "abi3", f"abi{sys.version_info.major}"):
        return None
    plat_score = _platform_rank(plat_tags, platform_tags)
    if plat_score is None:
        return None
    # Prefer native wheels (lower plat_score) over pure-python, and CPython
    # wheels over the rest.
    return plat_score - 100 if py_tags.startswith("cp") else plat_score


def _python_tag_fits(py_tags: str, cp_tag: str) -> bool:
    """True when one of a wheel's Python tags names this interpreter."""
    major, minor = sys.version_info.major, sys.version_info.minor
    accepted = (cp_tag, f"cp{major}", "py3", f"py{major}{minor}", f"py{major}")
    return any(py in accepted for py in py_tags.split("."))


def _platform_rank(plat_tags: str, platform_tags: list[str]) -> int | None:
    """The best place among ``platform_tags`` of any of a wheel's platform
    tags, or None when none of them fits this machine."""
    ranks = [platform_tags.index(p) for p in plat_tags.split(".") if p in platform_tags]
    return min(ranks, default=None)
