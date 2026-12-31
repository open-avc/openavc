"""THE list of what a whole project is: every file an Export carries.

A whole project is its project file, its scripts, its file trees (uploaded
images and audio, custom controls, saved themes), every driver it uses that is
not part of OpenAVC (with that driver's simulator and discovery companions),
every plugin it uses (the files of the plugin's folder that travel,
``core/plugin_catalogs.export_files``), and its device logins when they are
sealed into the copy. Not its saved variable values, the system's settings or
the pairing (``core/project_unit.SYSTEM_BESIDE_PROJECT``): an Export leaves
them out and Import ignores them.

:func:`members` answers each file as a :class:`Member`: where it sits in the
bundle, where its bytes come from, its size and its SHA-256. The Export
writes its ``.zip`` from this list (``core/project_library``), and anything
else that copies a whole project asks the same list, so the two cannot
disagree about what a project holds. A file on disk stays on disk: the list
names it, and its bytes are read only when they are written or hashed.

Which tree may hold which file is each tree's own module's
(``core/asset_tree``, ``core/custom_ui``, ``core/theme_tree``); which file
serves a driver is the driver loader's (``drivers/driver_loader.serving_file``).
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openavc.core import asset_tree, custom_ui, login_bundle, project_unit, theme_tree
from openavc.core.plugin_catalogs import export_files as plugin_export_files
from openavc.system_config import DRIVER_REPO_DIR, PLUGIN_REPO_DIR

#: The project file's name in a bundle.
PROJECT_FILE = "project.avc"
#: The folder a bundle carries its drivers in.
DRIVERS_DIR = "drivers"
#: The folder a bundle carries its plugins in.
PLUGINS_DIR = "plugins"

#: The most everything but the images and sound may come to: the project file
#: (no save makes one over 10 MB), its scripts, custom controls (at most
#: custom_ui.MAX_TOTAL_SIZE), themes, drivers, plugins and sealed logins. An
#: import reads each of these whole, so together they stay bounded however
#: large the images and sound are, which are copied in blocks.
REST_BYTES = 250 * 1024 * 1024

#: The most a whole project can be: every image and sound a project may hold
#: and the rest. What Import takes at most.
MOST_BYTES = asset_tree.MAX_TOTAL_SIZE + REST_BYTES

_HASH_BLOCK = 1024 * 1024


@dataclass(frozen=True)
class Member:
    """One file of a whole project: ``path`` where it sits in the bundle,
    ``source`` the file on disk it is read from, or its bytes when it is made
    rather than read (the project file, a script, the sealed logins)."""

    path: str
    source: Path | bytes

    @property
    def size(self) -> int:
        if isinstance(self.source, bytes):
            return len(self.source)
        return self.source.stat().st_size

    def sha256(self) -> str:
        """The SHA-256 of the bytes the bundle carries, a file read in blocks."""
        if isinstance(self.source, bytes):
            return hashlib.sha256(self.source).hexdigest()
        digest = hashlib.sha256()
        with self.source.open("rb") as f:
            while block := f.read(_HASH_BLOCK):
                digest.update(block)
        return digest.hexdigest()

    def write_into(self, zf: zipfile.ZipFile, path: str | None = None) -> None:
        """Into a zip open for writing, at ``path`` (its own when None), a file
        copied from disk in blocks."""
        if isinstance(self.source, bytes):
            zf.writestr(path or self.path, self.source)
        else:
            zf.write(self.source, path or self.path)


def members(
    data: dict[str, Any],
    scripts: dict[str, str],
    project_dir: Path,
    *,
    driver_repo: Path = DRIVER_REPO_DIR,
    plugin_repo: Path = PLUGIN_REPO_DIR,
    sealed_logins: bytes | None = None,
) -> list[Member]:
    """Every file of the project ``data`` whose files sit in ``project_dir``,
    in the order an Export writes them: the project file, the scripts, the
    drivers, the plugins, the images and audio, the custom controls, the
    themes, then the sealed logins when there are any. ``scripts`` are the
    project's scripts by file name, as the caller read them."""
    found = [Member(PROJECT_FILE, json.dumps(data, indent=4, ensure_ascii=False).encode("utf-8"))]
    found += [
        Member(f"{project_unit.SCRIPTS_DIR}/{name}", source.encode("utf-8"))
        for name, source in scripts.items()
    ]
    found += [
        Member(f"{DRIVERS_DIR}/{name}", path)
        for name, path in driver_files(data.get("driver_dependencies", []), driver_repo)
    ]
    found += [Member(path, file) for path, file in plugin_files(data.get("plugin_dependencies", []), plugin_repo)]
    found += [Member(path, file) for path, file in asset_tree.zip_entries(project_dir / project_unit.ASSETS_DIR)]
    found += [Member(path, file) for path, file in custom_ui.zip_entries(project_dir / project_unit.UI_DIR)]
    found += [Member(path, file) for path, file in theme_tree.zip_entries(project_dir / project_unit.THEMES_DIR)]
    if sealed_logins is not None:
        found.append(Member(login_bundle.BUNDLE_MEMBER, sealed_logins))
    return found


def read_scripts(scripts_dir: Path) -> dict[str, str]:
    """The project's scripts by file name, read from ``scripts_dir``: the
    ``scripts`` that :func:`members` takes."""
    found: dict[str, str] = {}
    if scripts_dir.exists():
        for f in sorted(scripts_dir.glob("*.py")):
            found[f.name] = f.read_text(encoding="utf-8")
    return found


def driver_files(driver_deps: list[dict], driver_repo: Path) -> list[tuple[str, Path]]:
    """The installed file of each driver the project uses that is not part of
    OpenAVC, and its simulator and discovery companions, as ``(file name,
    path)``. The file is the one that serves the driver (``serving_files``:
    either kind, the copy that loads, the one named for the id over a renamed
    copy), or the one that would when none loads; a file named for the id in
    some other spelling is the fallback for a driver whose id cannot be read."""
    if not driver_repo.exists():
        return []

    from openavc.drivers.driver_loader import driver_companions, serving_files

    serving = serving_files([driver_repo], refused_too=True)
    files: dict[str, Path] = {}
    for dep in driver_deps:
        if dep.get("source") == "builtin":
            continue
        driver_id = dep.get("driver_id", "")
        main = serving.get(driver_id) or _named_for(driver_repo, driver_id)
        if main is None:
            continue
        files[main.name] = main
        for companion in driver_companions(main):
            files[companion.name] = companion
    return list(files.items())


def _named_for(driver_repo: Path, driver_id: str) -> Path | None:
    """A driver file in ``driver_repo`` named for ``driver_id`` in another
    spelling, for a driver no file there declares."""
    from openavc.drivers.driver_loader import is_driver_file

    return next(
        (
            f for ext in (".avcdriver", ".py") for f in sorted(driver_repo.glob(f"*{ext}"))
            if is_driver_file(f) and driver_id in (f.stem, f.stem.replace("-", "_"))
        ),
        None,
    )


def plugin_files(plugin_deps: list[dict], plugin_repo: Path) -> list[tuple[str, Path]]:
    """Every file that travels of each installed plugin the project uses, as
    ``(path in the bundle, path)``."""
    if not plugin_repo.exists():
        return []

    files = []
    for dep in plugin_deps:
        plugin_id = dep.get("plugin_id", "")
        plugin_dir = plugin_repo / plugin_id
        if not plugin_id or not plugin_dir.is_dir():
            continue
        for f in plugin_export_files(plugin_dir):
            files.append((f"{PLUGINS_DIR}/{f.relative_to(plugin_repo).as_posix()}", f))
    return files
