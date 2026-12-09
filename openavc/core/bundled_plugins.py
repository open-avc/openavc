"""A project bundle's plugins: each brought in through the install
transaction (core/plugin_installer.py ``install_files``), and what the
import or the open says of it.

A bundle (an export's ``.zip``, a starter's ``bundle.zip``) holds each plugin
as a folder under ``plugins/``, named for the plugin's id. Each goes through
the stages an install from a plugin catalog does: the plugin id rule, the
plugin's lock, the systems it runs on, its minimum OpenAVC version, its
dependencies and its load. A
version installed here already is kept, and the import says so when the
bundle's copy is another version. A plugin left out leaves the rest of the
bundle, and the project, as they are.

Installing a plugin's dependencies waits on pip, so a bundle's plugins come in
after the rest of it: the import's door and the open's door
(api/routes/project.py, through core/project_library.py's
``bring_imported_plugins`` and ``bring_library_plugins``) await ``bring`` once
the project is in the library, or prepared to replace the running one, and
before it runs.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openavc.core import plugin_installer, plugin_outcome
from openavc.utils.logger import get_logger
from openavc.utils.paths import safe_path_within

log = get_logger(__name__)

#: Where a bundle holds its plugins, a folder each.
PREFIX = "plugins/"


@dataclass
class Brought:
    """What came of a bundle's plugins: the ids installed, and what the
    import or the open says, in order."""

    installed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def carried(zf: zipfile.ZipFile) -> list[str]:
    """The names of the folders under ``plugins/`` in a bundle, each a
    plugin's id, in order."""
    folders = {name.split("/")[1] for name in zf.namelist() if name.startswith(PREFIX)}
    return sorted(folders - {""})


async def bring(zf: zipfile.ZipFile, *, again: str) -> Brought:
    """Each plugin ``zf`` carries, through the install transaction.
    ``again`` ends the sentence for a plugin that needs a newer OpenAVC: what
    brings the bundle in again ("import the project again")."""
    brought = Brought()
    for plugin_id in carried(zf):
        await _bring_one(zf, plugin_id, brought, again)
    return brought


async def _bring_one(zf: zipfile.ZipFile, plugin_id: str, brought: Brought, again: str) -> None:
    try:
        answer = await plugin_installer.install_files(plugin_id, _files_of(zf, plugin_id))
    except plugin_installer.NeedsNewerOpenAVC as e:
        why = (
            f"it requires OpenAVC v{e.required} or later, and this system runs v{e.current}. "
            f"Update OpenAVC, then {again}."
        )
        brought.warnings.append(_not_installed(plugin_id, why))
        return
    except plugin_installer.NotForThisSystem as e:
        brought.warnings.append(_not_installed(plugin_id, f"it {e.why}."))
        return
    except ValueError as e:
        brought.warnings.append(_not_installed(plugin_id, str(e)))
        return
    except Exception as e:  # Catch-all: one plugin that fails leaves the rest of the bundle
        log.exception("Bundled plugin '%s' could not be installed", plugin_id)
        brought.warnings.append(_not_installed(plugin_id, str(e) or type(e).__name__))
        return
    if answer["status"] == plugin_installer.KEPT:
        brought.warnings += _kept(answer)
        return
    brought.installed.append(plugin_id)
    log.info(f"Installed bundled plugin: {plugin_id}")
    brought.warnings += _installed(answer)


def _files_of(zf: zipfile.ZipFile, plugin_id: str) -> plugin_installer.PutFiles:
    """What writes the plugin's files from the bundle into a folder."""
    prefix = f"{PREFIX}{plugin_id}/"
    members = [(name, name[len(prefix):]) for name in zf.namelist() if name.startswith(prefix)]

    async def put(folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for name, relative in members:
            if not relative:
                continue
            # A member whose path leaves the plugin's folder
            # ("plugins/acme/../../x.py") is skipped: the plugin's .py files
            # are imported, so an escape is code run from anywhere.
            target = safe_path_within(folder, relative)
            if target is None:
                log.warning("Skipping unsafe plugin file path in bundle: %r", name)
                continue
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(name))

    return put


# ──── What the import or the open says ────


def _not_installed(plugin_id: str, why: str) -> str:
    return f"Plugin '{plugin_id}' came with this project but was not installed: {why}"


def _installed(answer: dict[str, Any]) -> list[str]:
    """What is said of a plugin the bundle installed: nothing when its code
    loaded and its dependencies are met."""
    plugin_id = answer["plugin_id"]
    if answer["status"] == plugin_outcome.LOAD_FAILED:
        return [
            f"Plugin '{plugin_id}' came with this project but did not load on this system. "
            "Check the Plugins page."
        ]
    lines = [line["text"] for line in answer.get("needs_attention", [])]
    if not lines:
        return []
    return [
        f"Plugin '{plugin_id}' came with this project and was installed, but needs attention: "
        f"{'; '.join(lines)}. Check the Plugins page."
    ]


def _kept(answer: dict[str, Any]) -> list[str]:
    """What is said of a plugin installed here already: that its copy was
    kept, unless the bundle's is the same version, and that its code did not
    load when it did not."""
    plugin_id = answer["plugin_id"]
    installed, arrived = answer["version"], answer["arrived_version"]
    said = []
    if not installed or installed != arrived:
        said.append(_kept_sentence(plugin_id, installed, arrived))
    if plugin_outcome.not_loaded_among([plugin_id], None):
        said.append(did_not_load_here(plugin_id))
    return said


def _kept_sentence(plugin_id: str, installed: str, arrived: str) -> str:
    if installed and arrived:
        return (
            f"Plugin '{plugin_id}' is already installed here at version {installed}, "
            f"so this project's copy (version {arrived}) was not installed."
        )
    return f"Plugin '{plugin_id}' is already installed here, so this project's copy was not installed."


def did_not_load_here(plugin_id: str) -> str:
    """What an import says of a plugin the project uses that was installed
    here already and whose code did not load (core/plugin_outcome.py)."""
    return f"Plugin '{plugin_id}' is installed on this system but did not load. Check the Plugins page."
