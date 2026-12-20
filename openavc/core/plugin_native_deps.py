"""Install the native (non-Python) libraries a plugin declares.

Some plugins wrap a system library or a shipped binary — hidapi, ffmpeg,
MediaMTX — which pip cannot provide. A plugin declares those in
``native_dependencies`` in its PLUGIN_INFO, and this module resolves them for
the running platform: check whether the thing is already present, and if not
install it either by pulling one file out of a release archive or by running
the platform's own package-manager command. An archive entry that names a
``sha256`` is installed only when the download has that SHA-256 (any case);
one that does not is unmet, with nothing written. A file such an entry put in
place is recorded, and an install that names the same download again fetches
nothing while the file is unchanged (core/plugin_native_record.py).

A helper is never written into the file already at its place, since another
plugin may be running it (two plugins can name the same MediaMTX or FFmpeg):
the same bytes already there are left alone, and different ones are written
beside it and renamed into place, so a running copy keeps its own file. On a
Mac every later start of a program rewritten in place is killed; Linux and
Windows refuse the write.

Everything lands in ``plugin_repo/.deps/``, the same directory
``plugin_wheels`` fills, and the directory is injected into the process's
DLL / shared-library search path afterwards so a just-installed library is
loadable without a restart.

A library that could not be installed does not fail the install: each is
answered as unmet (core/plugin_outcome.py ``Unmet``), why in OpenAVC's words
and whether a retry could change it. A required one with no entry for this
platform is unmet too; an optional one is passed over.

Separate from ``plugin_wheels`` because they share nothing but that output
directory: no call crosses between them, and the substrates could hardly be
less alike (ctypes probes, the Windows registry, tar/zip sniffing, and
subprocess package managers on this side; PyPI metadata and wheel tags on
the other).
"""

import asyncio
import ctypes.util
import hashlib
import os
import platform as platform_mod
import subprocess
import tarfile
import zipfile
from io import BytesIO
from pathlib import Path

import httpx

from openavc.core.plugin_artifacts import (
    _MAX_UNCOMPRESSED_BYTES,
    _download_capped,
    _validate_download_request,
    _validate_download_url,
)
from openavc.core.plugin_native_record import already_here, pinned_digest, remember
from openavc.core.plugin_outcome import Unmet
from openavc.system_config import PLUGIN_REPO_DIR
from openavc.utils.fileio import atomic_write_bytes, TempName
from openavc.utils.logger import get_logger
from openavc.utils.spawn import CREATE_NO_WINDOW
from openavc.utils.outbound import internet_client

log = get_logger(__name__)

# Native-dep platform entries with one of these `type` values are downloaded
# and a single file extracted from them. The actual container format (zip vs.
# gzip/xz tarball) is sniffed from the URL and magic bytes, not this field —
# `"zip"` is the historical generic value and stays valid for any archive.
_ARCHIVE_DEP_TYPES = frozenset({
    "zip", "tar", "tar.gz", "tgz", "tar.xz", "txz", "archive",
})


async def install_native_deps(plugin_id: str, native_deps: list[dict]) -> list[Unmet]:
    """Install every declared native dep that isn't already present: what is
    unmet afterwards.

    Best-effort per dep: a failure is logged (loudly, if the dep is marked
    required), answered as unmet, and the rest still run.
    """
    from openavc.core.plugin_loader import get_platform_id

    current_platform = get_platform_id()
    deps_dir = PLUGIN_REPO_DIR / ".deps"
    deps_dir.mkdir(exist_ok=True)

    unmet = []
    for dep in native_deps:
        dep_name = dep.get("name", dep.get("id", "unknown"))
        why = await _install_native_dep(plugin_id, dep, current_platform, deps_dir)
        if why is not None:
            unmet.append(Unmet(dep_name, *why))

    # After installing native deps, inject .deps/ into DLL search paths
    # immediately (scan_plugins does this at startup, but runtime installs
    # need it too).
    inject_native_lib_paths(deps_dir)
    return unmet


#: Why a library is unmet, and whether a retry could change it.
_NO_DOWNLOAD_HERE = ("the plugin names no download of it for this system", False)
_NO_INSTALL_METHOD = ("the plugin names no way to install it on this system", False)
_NOT_THE_FILE_NAMED = ("the downloaded file did not match the one the plugin names", False)


class DigestMismatch(ValueError):
    """A download whose SHA-256 is not the one its platform entry names."""


async def _install_native_dep(
    plugin_id: str, dep: dict, current_platform: str, deps_dir: Path,
) -> tuple[str, bool] | None:
    """Install one declared native dep unless it is present: None once it
    is, or is optional with no entry for this platform; else why it is
    unmet, and whether a retry could change that."""
    dep_name = dep.get("name", dep.get("id", "unknown"))

    # Check if the platform has install info for this dep
    platforms = dep.get("platforms", {})
    if current_platform not in platforms:
        if not dep.get("required", False):
            return None
        log.warning(
            f"Native dep '{dep_name}' for plugin '{plugin_id}' has no install "
            f"info for platform '{current_platform}'"
        )
        return _NO_DOWNLOAD_HERE

    # Check if already installed (to_thread: ctypes/registry/command
    # probes can block)
    if await asyncio.to_thread(_check_native_dep, dep):
        log.debug(f"Native dep '{dep_name}' already available")
        return None

    platform_info = platforms[current_platform]
    log.info(f"Installing native dep '{dep_name}' for plugin '{plugin_id}'")

    try:
        return await _install_by_declared_method(dep_name, platform_info, deps_dir)
    except (OSError, ValueError, httpx.HTTPError) as e:
        return _install_failed(plugin_id, dep, e)


async def _install_by_declared_method(
    dep_name: str, platform_info: dict, deps_dir: Path,
) -> tuple[str, bool] | None:
    """Install one dep the way its platform entry says (an archive or a
    command): None once installed, else why it is unmet. Raises what the
    download, extraction or command raised."""
    if platform_info.get("type") in _ARCHIVE_DEP_TYPES:
        await _install_native_dep_archive(dep_name, platform_info, deps_dir)
        return None
    if platform_info.get("install_cmd"):
        # to_thread: runs a system command with a 60s timeout
        return await asyncio.to_thread(_install_native_dep_command, dep_name, platform_info)
    log.warning(f"No install method for native dep '{dep_name}'")
    return _NO_INSTALL_METHOD


def _install_failed(plugin_id: str, dep: dict, e: Exception) -> tuple[str, bool]:
    """Log why a dep whose install raised ``e`` is unmet, and answer it."""
    dep_name = dep.get("name", dep.get("id", "unknown"))
    if isinstance(e, DigestMismatch):
        log.error(f"Native dep '{dep_name}' for plugin '{plugin_id}' was not installed: {e}")
        return _NOT_THE_FILE_NAMED
    log.warning(f"Could not install native dep '{dep_name}': {e}")
    if dep.get("required", False):
        log.error(
            f"Required native dep '{dep_name}' could not be installed. "
            f"The plugin may not work. See plugin README for manual install steps."
        )
    return _failed_archive(e), True


def _failed_archive(e: Exception) -> str:
    """Why a library whose download or extraction raised ``e`` is unmet."""
    if isinstance(e, httpx.HTTPError):
        return "its download failed"
    if isinstance(e, OSError):
        return "it could not be written to the plugins' package folder"
    return "its download could not be used; the Log has why"


def inject_native_lib_paths(deps_dir: Path) -> None:
    """Add .deps/ to DLL/shared-library search paths for the current process.

    Installs call it after placing a library, and the startup scan for a
    ``.deps`` that is already there (core/plugin_import.py).
    """
    deps_str = str(deps_dir)
    system = platform_mod.system().lower()
    if system == "windows":
        _inject_windows_dll_paths(deps_str)
    elif system == "linux":
        _inject_ld_library_path(deps_str)


def _inject_windows_dll_paths(deps_str: str) -> None:
    """Both are needed: add_dll_directory for LoadLibrary, PATH for
    ctypes.util.find_library."""
    try:
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(deps_str)
        if deps_str not in os.environ.get("PATH", ""):
            os.environ["PATH"] = deps_str + os.pathsep + os.environ.get("PATH", "")
        log.debug(f"Injected {deps_str} into Windows DLL search paths")
    except OSError as e:
        log.debug(f"Could not inject DLL paths: {e}")


def _inject_ld_library_path(deps_str: str) -> None:
    current_ld = os.environ.get("LD_LIBRARY_PATH", "")
    if deps_str not in current_ld:
        os.environ["LD_LIBRARY_PATH"] = deps_str + (":" + current_ld if current_ld else "")
        log.debug(f"Injected {deps_str} into LD_LIBRARY_PATH")


def _check_native_dep(dep: dict) -> bool:
    """Check if a native dependency is already available."""
    check = dep.get("check", {})
    check_type = check.get("type", "")

    if check_type == "env_var":
        return bool(os.environ.get(check.get("key", ""), ""))

    elif check_type == "file_exists":
        return os.path.exists(check.get("path", ""))

    elif check_type == "library_load":
        # Check if the library can be found by ctypes
        system = platform_mod.system()
        names = check.get("names", {})
        lib_name = names.get(system, "")
        if not lib_name:
            return False
        # Check in .deps first
        deps_dir = PLUGIN_REPO_DIR / ".deps"
        if (deps_dir / lib_name).exists():
            return True
        # Check system paths — find_library expects name without 'lib' prefix
        # and extension (e.g. "hidapi-libusb" not "libhidapi-libusb.so")
        base = os.path.splitext(lib_name)[0]
        if base.startswith("lib"):
            base = base[3:]
        return ctypes.util.find_library(base) is not None

    elif check_type == "registry":
        if platform_mod.system() != "Windows":
            return False
        key_path = check.get("key", "")
        if not key_path:
            return False
        try:
            import winreg
            hive_map = {
                "HKLM": winreg.HKEY_LOCAL_MACHINE,
                "HKCU": winreg.HKEY_CURRENT_USER,
            }
            parts = key_path.replace("/", "\\").split("\\", 1)
            hive = hive_map.get(parts[0].upper())
            if hive is None or len(parts) < 2:
                return False
            with winreg.OpenKey(hive, parts[1]):
                return True
        except (OSError, ImportError):
            return False

    elif check_type == "command":
        cmd = check.get("command", "")
        if not cmd:
            return False
        try:
            import shlex
            result = subprocess.run(
                shlex.split(cmd), capture_output=True, timeout=10, shell=False,
                creationflags=CREATE_NO_WINDOW,
            )
            return result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    return False


def _detect_archive_format(url: str, data: bytes) -> str:
    """Classify an archive payload as 'zip', 'tar.gz', or 'tar.xz'.

    Prefers the URL extension (authoritative for GitHub release assets), then
    falls back to magic bytes for URLs that hide the extension behind a
    redirect or query string.
    """
    low = url.lower().split("?", 1)[0]
    if low.endswith((".tar.gz", ".tgz")):
        return "tar.gz"
    if low.endswith((".tar.xz", ".txz")):
        return "tar.xz"
    if low.endswith(".zip"):
        return "zip"
    if data[:4] == b"PK\x03\x04":
        return "zip"
    if data[:2] == b"\x1f\x8b":
        return "tar.gz"
    if data[:6] == b"\xfd7zXZ\x00":
        return "tar.xz"
    # Default to the historical behavior so a misnamed zip still works.
    return "zip"


async def _install_native_dep_archive(
    dep_name: str, platform_info: dict, deps_dir: Path
) -> None:
    """Download an archive and extract one file from it into .deps/.

    Handles .zip (zipfile) plus .tar.gz / .tar.xz (tarfile). MediaMTX ships
    its Linux/ARM builds as .tar.gz and BtbN's ffmpeg builds as .tar.xz, so a
    zip-only extractor can't install either on Linux. The `extract` field is
    the path of the file *inside* the archive; the file lands in .deps/ under
    its basename. Tar member mode bits (notably the executable bit) are
    preserved; the zip format can't carry them, so callers that need +x on a
    zip-sourced binary must chmod at use time.
    """
    url = platform_info.get("url", "")
    extract_path = platform_info.get("extract", "")
    if not url or not extract_path:
        raise ValueError(f"Missing url or extract path for '{dep_name}'")
    target = deps_dir / Path(extract_path).name
    # to_thread: reads the whole file, which can be a large program
    if await asyncio.to_thread(already_here, dep_name, target, platform_info):
        log.info(f"Native dep '{dep_name}' is already in {deps_dir}; not downloaded again")
        return

    # SSRF guard: the URL comes from plugin-declared native_dependencies and
    # points at an arbitrary host (not the catalog), so reject anything that
    # resolves to internal/metadata address space before fetching. Release
    # downloads redirect, so the same check runs again on every hop.
    await _validate_download_url(url)

    async with internet_client(
        timeout=60.0,
        follow_redirects=True,
        event_hooks={"request": [_validate_download_request]},
    ) as client:
        data = await _download_capped(
            client, url, label=f"native dependency {dep_name}"
        )
    _check_digest(dep_name, platform_info, data)

    # Decompress + extract off the event loop (xz/gzip payloads are CPU-bound)
    written = await asyncio.to_thread(
        _extract_native_dep_file, dep_name, url, data, extract_path, deps_dir
    )
    remember(target, platform_info, written)


def _check_digest(dep_name: str, platform_info: dict, data: bytes) -> None:
    """Raise DigestMismatch when the entry names a sha256 the download lacks."""
    expected = pinned_digest(platform_info)
    if expected is None:
        return
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise DigestMismatch(
            f"the download of '{dep_name}' has SHA-256 {actual}, not the {expected} its entry names"
        )


def _extract_native_dep_file(
    dep_name: str, url: str, data: bytes, extract_path: str, deps_dir: Path
) -> str:
    """Extract one file from a native-dep archive (sync; run via to_thread):
    the SHA-256 of the file now in place."""
    target_filename = Path(extract_path).name
    fmt = _detect_archive_format(url, data)
    if fmt == "zip":
        payload, mode_bits = _read_zip_member(dep_name, data, extract_path), None
    else:
        payload, mode_bits = _read_tar_member(dep_name, fmt, data, extract_path)
    _place_helper(deps_dir / target_filename, payload, mode_bits)
    log.info(f"Extracted {target_filename} ({len(payload)} bytes) to {deps_dir}")
    return hashlib.sha256(payload).hexdigest()


def _read_zip_member(dep_name: str, data: bytes, extract_path: str) -> bytes:
    with zipfile.ZipFile(BytesIO(data)) as zf:
        try:
            info = zf.getinfo(extract_path)
        except KeyError:
            raise ValueError(
                f"File '{extract_path}' not found in zip for '{dep_name}'"
            )
        if info.file_size > _MAX_UNCOMPRESSED_BYTES:
            raise ValueError(
                f"'{extract_path}' is too large to extract for '{dep_name}'"
            )
        return zf.read(extract_path)


def _read_tar_member(
    dep_name: str, fmt: str, data: bytes, extract_path: str
) -> tuple[bytes, int | None]:
    """The member's bytes, and its Unix mode bits (None when it has none), so
    an extracted binary stays executable without the consumer re-chmodding."""
    mode = "r:gz" if fmt == "tar.gz" else "r:xz"
    try:
        with tarfile.open(fileobj=BytesIO(data), mode=mode) as tf:
            member = _tar_member(tf, dep_name, extract_path)
            src = tf.extractfile(member)
            if src is None:
                raise ValueError(
                    f"'{extract_path}' is not a regular file in archive "
                    f"for '{dep_name}'"
                )
            return src.read(), (member.mode & 0o777) or None
    except tarfile.TarError as e:
        raise ValueError(f"Could not read archive for '{dep_name}': {e}")


def _tar_member(tf: tarfile.TarFile, dep_name: str, extract_path: str) -> tarfile.TarInfo:
    """The archive's member at ``extract_path``; refused when it is absent
    or too large to extract."""
    try:
        member = tf.getmember(extract_path)
    except KeyError:
        raise ValueError(
            f"File '{extract_path}' not found in archive for '{dep_name}'"
        )
    if member.size > _MAX_UNCOMPRESSED_BYTES:
        raise ValueError(
            f"'{extract_path}' is too large to extract for '{dep_name}'"
        )
    return member


def _place_helper(target: Path, payload: bytes, mode_bits: int | None) -> None:
    """Put a helper's bytes at ``target`` without writing into the file
    there, which another plugin may be running (the module docstring)."""
    if _holds(target, payload):
        return
    atomic_write_bytes(target, payload, mode_bits or 0o644, temp=TempName(f".{target.name}.", ""))


def _holds(target: Path, payload: bytes) -> bool:
    """True when ``target`` is a file with exactly these bytes."""
    try:
        return target.stat().st_size == len(payload) and target.read_bytes() == payload
    except OSError:
        return False


def _install_native_dep_command(dep_name: str, platform_info: dict) -> tuple[str, bool] | None:
    """Run a system command to install a native dependency: None once it
    ran, else why the library is unmet, and whether a retry could change
    that."""
    cmd = platform_info.get("install_cmd", "")

    # Split command string into list for safe execution (no shell injection)
    import shlex
    try:
        cmd_list = shlex.split(cmd)
    except ValueError as e:
        log.warning(f"Invalid install command for '{dep_name}': {e}")
        return "its install command cannot be read", False

    log.info(f"Running: {cmd_list}")
    try:
        result = subprocess.run(
            cmd_list, shell=False, capture_output=True, text=True, timeout=60,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as e:
        log.warning(f"Could not run install command for '{dep_name}': {e}")
        return "its install command could not be run; the Log has why", True
    if result.returncode != 0:
        log.warning(
            f"Command failed for '{dep_name}' (exit {result.returncode}): "
            f"{result.stderr.strip()}"
        )
        return "its install command failed", True
    log.info(f"Installed native dep '{dep_name}' via system command")
    return None
