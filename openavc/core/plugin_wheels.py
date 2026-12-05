"""Install a plugin's Python requirements into a target directory.

Two strategies behind one door (``install_requirements``): in a normal
checkout it shells out to pip, and in a frozen PyInstaller build — where
``sys.executable`` is the server exe and pip does not exist — it resolves and
downloads wheels from PyPI itself. Choosing between them is package-manager
knowledge, not plugin knowledge, so it lives here rather than in the caller.

The frozen path is a small pip: what a requirement string means (its name,
extras, version specifiers and environment marker, and which release it
allows) is ``plugin_requirements``', which asks ``packaging`` as pip does; this
module adds wheel-tag compatibility scoring against the running interpreter
and platform, and a breadth-first walk of transitive ``Requires-Dist`` entries
read out of each wheel's METADATA. It is deliberately simple — no dependency
solver, no sdist builds — because the plugins that need it declare a handful
of pure or wheel-shipped packages.

Requirement strings arrive from community plugin source and are untrusted:
``install_requirements`` runs every one through ``_is_safe_requirement``
before anything reaches pip's argv or a PyPI query.
"""

import asyncio
import platform as platform_mod
import re
import sys
import zipfile
from io import BytesIO
from pathlib import Path

import httpx
from packaging import tags as packaging_tags
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

from openavc.core import plugin_requirements
from openavc.core.plugin_artifacts import _check_zip_bomb, _download_capped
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
) -> None:
    """Install ``requirements`` into ``deps_dir``, by whichever route works here.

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
        await _install_deps_from_pypi(requirements, deps_dir, plugin_id)
        return

    # Development: use pip normally. Async subprocess, not subprocess.run —
    # a pip resolve can take the full 120s and this runs on the event
    # loop of a live engine (device polling, WS, cloud heartbeats).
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
            return
        if proc.returncode != 0:
            log.warning(
                f"pip install failed for '{plugin_id}': "
                f"{stderr.decode('utf-8', errors='replace')}"
            )
    except OSError as e:
        log.warning(f"Could not install deps for '{plugin_id}': {e}")


async def _install_deps_from_pypi(
    requirements: list[str], deps_dir: Path, plugin_id: str
) -> None:
    """Download and extract wheel files directly from PyPI.

    Used in frozen (PyInstaller) environments where pip is not available.
    Handles transitive dependencies by reading wheel METADATA.
    """
    installed: set[str] = set()  # Track what we've installed to avoid loops
    queue = list(requirements)

    async with internet_client(timeout=30.0, follow_redirects=True) as client:
        while queue:
            req = queue.pop(0)
            requirement = _requirement_to_fetch(req, plugin_id)
            if requirement is None:
                continue
            normalized = canonicalize_name(requirement.name)

            if normalized in installed:
                continue
            # Skip packages already in the deps dir or bundled with the app
            if _package_already_available(normalized, deps_dir):
                installed.add(normalized)
                continue

            try:
                wheel_url, wheel_name = await _find_best_wheel(client, requirement)
                if not wheel_url:
                    log.warning(
                        f"[{plugin_id}] No compatible wheel found for '{req}'"
                    )
                    continue

                log.info(f"[{plugin_id}] Downloading {wheel_name}")
                wheel_bytes = await _download_capped(
                    client, wheel_url, label=f"wheel {wheel_name}"
                )

                # Wheels are zip files — extract into .deps/ off the loop
                new_deps = await asyncio.to_thread(
                    _extract_wheel, wheel_bytes, deps_dir
                )
                # Each is read when it is taken off the queue, where one
                # already installed is passed over.
                queue.extend(new_deps)

                installed.add(normalized)
                log.info(f"[{plugin_id}] Installed {wheel_name} to .deps/")

            except (httpx.HTTPError, OSError, ValueError, zipfile.BadZipFile) as e:
                log.warning(f"[{plugin_id}] Failed to install '{req}': {e}")


def _extract_wheel(wheel_bytes: bytes, deps_dir: Path) -> list[str]:
    """Extract a wheel into .deps/ and return its transitive requirements
    (sync; run via to_thread)."""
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

        # Read transitive dependencies from METADATA
        return _read_wheel_deps(whl)


def _requirement_to_fetch(req: str, plugin_id: str) -> Requirement | None:
    """The requirement ``req`` declares, or None (with a log line) when there
    is nothing to fetch from PyPI for it here.

    A string pip would refuse is skipped rather than aborting the rest, as a
    failed download is. A direct reference (``name @ url``, which a wheel's
    METADATA may carry; the gate refuses it from a plugin) is never fetched.
    A requirement whose marker rules out this machine installs nothing, as
    pip ignores it.
    """
    try:
        requirement = plugin_requirements.parse(req)
    except InvalidRequirement as e:
        log.warning(f"[{plugin_id}] Skipping '{req}': not a valid requirement ({e})")
        return None
    if requirement.url:
        log.warning(
            f"[{plugin_id}] Skipping '{req}': it names a download address, "
            "and only releases from PyPI are installed"
        )
        return None
    if not plugin_requirements.applies_here(requirement):
        log.info(f"[{plugin_id}] Skipping '{req}': its marker does not match this system")
        return None
    return requirement


def _package_already_available(normalized_name: str, deps_dir: Path) -> bool:
    """Check if a package is already installed in .deps/ or available in sys.path."""
    # Check .deps/ for a directory matching the package name
    pkg_dir_name = normalized_name.replace("-", "_")
    if (deps_dir / pkg_dir_name).is_dir():
        return True
    # Check for single-file module
    if (deps_dir / f"{pkg_dir_name}.py").exists():
        return True
    # Check if importable (bundled with app or stdlib)
    try:
        import importlib.util
        spec = importlib.util.find_spec(pkg_dir_name)
        return spec is not None
    except (ModuleNotFoundError, ValueError):
        return False


def _get_platform_tags() -> list[str]:
    """Get compatible platform tags for wheel matching, ordered by preference."""
    arch = platform_mod.machine().lower()
    system = platform_mod.system().lower()

    if system == "windows":
        if arch in ("amd64", "x86_64"):
            return ["win_amd64", "any"]
        elif arch == "arm64":
            return ["win_arm64", "any"]
        return ["win32", "any"]

    elif system == "linux":
        # manylinux tags — accept a range of glibc versions
        if arch in ("x86_64", "amd64"):
            plat = "x86_64"
        elif arch in ("aarch64", "arm64"):
            plat = "aarch64"
        else:
            plat = arch
        tags = []
        # Common manylinux tags (newer to older)
        for ml in [
            "manylinux_2_35", "manylinux_2_34", "manylinux_2_31",
            "manylinux_2_28", "manylinux_2_27", "manylinux_2_24",
            "manylinux_2_17", "manylinux2014", "manylinux2010", "manylinux1",
        ]:
            tags.append(f"{ml}_{plat}")
        tags.append(f"linux_{plat}")
        tags.append("any")
        return tags

    elif system == "darwin":
        return [*_mac_platform_tags(arch), "any"]

    return ["any"]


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


def _read_wheel_deps(whl: zipfile.ZipFile) -> list[str]:
    """Read Requires-Dist entries from a wheel's METADATA file.

    Only returns unconditional dependencies (no extras, no markers that
    restrict to specific platforms we're not on).
    """
    for name in whl.namelist():
        if name.endswith(".dist-info/METADATA"):
            try:
                metadata = whl.read(name).decode("utf-8", errors="replace")
            except (KeyError, OSError):
                continue

            deps = []
            for line in metadata.splitlines():
                if not line.startswith("Requires-Dist:"):
                    continue
                value = line[len("Requires-Dist:"):].strip()
                # Skip conditional dependencies (extras, env markers)
                if "extra ==" in value:
                    continue
                # Strip markers after ';' — we take the base package
                if ";" in value:
                    # Only include if the marker is not platform-restrictive
                    # or applies to our platform. Simplified: skip complex markers.
                    marker = value.split(";", 1)[1].strip()
                    # Accept os_name == 'nt' on Windows, 'posix' on Linux
                    current_os = "nt" if sys.platform == "win32" else "posix"
                    if "os_name" in marker and f'"{current_os}"' not in marker and f"'{current_os}'" not in marker:
                        continue
                    if "sys_platform" in marker and f'"{sys.platform}"' not in marker and f"'{sys.platform}'" not in marker:
                        continue
                    value = value.split(";", 1)[0].strip()
                deps.append(value)
            return deps
    return []
