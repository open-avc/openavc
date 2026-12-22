"""The plugin catalogs: THE table of where plugins are installed from, which
catalog a download belongs to, and which catalog an installed plugin came from.

OpenAVC installs plugins from the catalogs in ``CATALOGS`` and from nowhere
else. Each is a repository whose published branch holds ``index.json`` (the
plugins it lists) and ``manifest.json`` (the SHA-256 of every file of each
plugin). The table is built in: no setting, project or request adds a catalog.
A download's address says which catalog it belongs to (``of_url``); the
installer then holds every request of that install to the same catalog
(``require_within``) and checks each file against that catalog's manifest
(utils/community_integrity.py, the one trust policy for all of them).

An installed plugin belongs to the catalog it was installed from. ``record``
writes that catalog's id in the plugin's folder (``RECORD``) and ``came_from``
reads it back; a project export takes the record along with the plugin's
files (``export_files``), so a plugin that arrives with a project keeps its
catalog. A plugin's
updates come from its own catalog only (``for_update``), so a plugin with the
same ID in another catalog never replaces it.

A plugin with no record was installed before the record existed, copied in by
hand, or exported by an earlier release: it belongs to the first catalog, the
only one there was. The exception is a plugin that is part of the system
(core/system_plugins.py): without a record no catalog updates it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from openavc.core.system_plugins import (
    UPDATED_FROM_ITS_OWN_CATALOG,
    PartOfSystemError,
    is_part_of_system,
)
from openavc.utils.community_integrity import (
    CATALOG_REF,
    PLUGINS_OWNER_REPO,
    CommunityArtifactError,
    catalog_repo_of,
    validate_catalog_url,
)
from openavc.utils.fileio import atomic_write_text


@dataclass(frozen=True)
class PluginCatalog:
    """One catalog: the id an installed plugin records, the name and the
    sentence Browse shows, and the repository it is published in."""

    id: str
    name: str
    description: str
    owner_repo: str

    @property
    def raw_url(self) -> str:
        """Where the catalog's files are fetched from."""
        return f"https://raw.githubusercontent.com/{self.owner_repo}/{CATALOG_REF}"

    @property
    def contents_url(self) -> str:
        """Where a folder of the catalog is listed."""
        return f"https://api.github.com/repos/{self.owner_repo}/contents"

    def file_url(self, path: str) -> str:
        """The address of ``path`` in the catalog (an entry's ``file``)."""
        return f"{self.raw_url}/{path}"


COMMUNITY = PluginCatalog(
    id="community",
    name="Community",
    description="Open-source plugins from the OpenAVC community library.",
    owner_repo=PLUGINS_OWNER_REPO,
)
OPENAVC = PluginCatalog(
    id="openavc",
    name="OpenAVC",
    description="Plugins published by OpenAVC.",
    owner_repo="open-avc/openavc-first-party-plugins",
)

# In the order Browse lists them. The first is the catalog of a plugin that
# has no record (see the module docstring).
CATALOGS: tuple[PluginCatalog, ...] = (COMMUNITY, OPENAVC)

# The file in an installed plugin's folder that holds its catalog's id.
RECORD = ".catalog"


class NotItsCatalogError(ValueError):
    """An update named a catalog other than the one the plugin came from."""


def by_id(catalog_id: str) -> PluginCatalog | None:
    return next((catalog for catalog in CATALOGS if catalog.id == catalog_id), None)


def _as_plugin_url(error: CommunityArtifactError) -> ValueError:
    return ValueError(str(error).replace("Community artifact URL", "Plugin URL"))


def of_url(url: str) -> PluginCatalog:
    """The catalog ``url`` is a file of. ``ValueError`` when it is a file of
    none: a hostname check alone would pass any repository on the same host,
    and a plugin's code runs inside the server."""
    try:
        owner_repo = catalog_repo_of(url, [catalog.owner_repo for catalog in CATALOGS])
    except CommunityArtifactError as e:
        raise _as_plugin_url(e) from None
    return next(catalog for catalog in CATALOGS if catalog.owner_repo == owner_repo)


def require_within(catalog: PluginCatalog, url: str) -> None:
    """``ValueError`` unless ``url`` is a file of ``catalog``: asked of every
    request of an install, so neither a redirect nor a listed download address
    takes it to another catalog."""
    try:
        validate_catalog_url(url, owner_repo=catalog.owner_repo)
    except CommunityArtifactError as e:
        raise _as_plugin_url(e) from None


def record(plugin_dir: Path, catalog: PluginCatalog) -> None:
    """Write that the plugin in ``plugin_dir`` was installed from ``catalog``."""
    atomic_write_text(plugin_dir / RECORD, f"{catalog.id}\n")


def export_files(plugin_dir: Path) -> list[Path]:
    """The files of the plugin in ``plugin_dir`` that a project export takes:
    every file but the bytecode Python leaves behind (a .pyc is stamped with
    the interpreter that wrote it and is written again on the other machine)
    and the dot-files. The one dot-file that does travel is the record, so
    the plugin's updates on the other machine come from the same catalog."""
    record = plugin_dir / RECORD
    kept = []
    for f in plugin_dir.rglob("*"):
        if not f.is_file() or _is_bytecode(f):
            continue
        if f == record or not f.name.startswith("."):
            kept.append(f)
    return kept


def _is_bytecode(f: Path) -> bool:
    return "__pycache__" in f.parts or f.suffix in (".pyc", ".pyo")


def came_from(plugin_dir: Path) -> PluginCatalog | None:
    """The catalog the plugin in ``plugin_dir`` came from, or None when no
    catalog here is its own: its record names a catalog this release does not
    have, or it is part of the system and has no record."""
    try:
        recorded = (plugin_dir / RECORD).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None if is_part_of_system(plugin_dir.name) else CATALOGS[0]
    except (OSError, UnicodeDecodeError):
        return None
    return by_id(recorded)


#: Why a plugin that came from no catalog this OpenAVC installs from has no
#: update (one that is part of the system says system_plugins'
#: UPDATED_FROM_ITS_OWN_CATALOG).
NOT_FROM_A_CATALOG = (
    "This plugin did not come from a catalog this OpenAVC installs from, "
    "so it is not updated from one."
)


def for_update(plugin_dir: Path, file_url: str) -> PluginCatalog:
    """The catalog an update of the plugin in ``plugin_dir`` from ``file_url``
    installs from, which must be the one it came from.

    ``PartOfSystemError`` for a plugin that is part of the system and
    ``NotItsCatalogError`` for any other when the address is another
    catalog's, or the plugin has no catalog here; ``ValueError`` when the
    address is no catalog's.
    """
    origin = came_from(plugin_dir)
    part_of_system = is_part_of_system(plugin_dir.name)
    if origin is None and part_of_system:
        raise PartOfSystemError(UPDATED_FROM_ITS_OWN_CATALOG)
    catalog = of_url(file_url)
    if catalog is not origin:
        raise _not_its_catalog(origin, catalog, part_of_system)
    return catalog


def _not_its_catalog(
    origin: PluginCatalog | None, catalog: PluginCatalog, part_of_system: bool,
) -> ValueError:
    """The refusal of an update from ``catalog`` for a plugin that came from
    ``origin``."""
    if part_of_system:
        return PartOfSystemError(UPDATED_FROM_ITS_OWN_CATALOG)
    if origin is None:
        return NotItsCatalogError(NOT_FROM_A_CATALOG)
    return NotItsCatalogError(
        f"This plugin was installed from the {origin.name} catalog and is updated "
        f"only from that catalog. The {catalog.name} catalog's plugin with this ID "
        "is a different plugin."
    )
