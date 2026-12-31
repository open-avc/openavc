"""Which driver the person chose, and exactly which file will run.

A report has to say what was tested, precisely enough that a later reader can
tell the published driver from a locally edited copy: the driver's id, version
and format; where it came from (the community catalog, a file the person
imported, or one built into OpenAVC); and, for every file beside it on disk,
its SHA-256 against the one the catalog publishes for that file. A difference
is flagged, never hidden: a modified copy is a fair thing to audit, as long as
the report says it was one.

The person's own answers travel with it: the manufacturer and model they say
the device is (and whether the driver lists that model), the firmware they
read off the device, and whether their choice agreed with the verdict the
network check reached before they were asked.
"""

from __future__ import annotations

import hashlib
import inspect
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openavc.audit.driver_reading import installed
from openavc.drivers.driver_model import PYTHON
from openavc.drivers.transport_choice import declared_transport
from openavc.utils.logger import get_logger
from openavc.utils.model_key import model_key, same_model

log = get_logger(__name__)

SOURCE_CATALOG = "catalog"
SOURCE_IMPORTED = "imported"
SOURCE_BUILT_IN = "built_in"


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def driver_main_file(driver_id: str) -> Path | None:
    """The file that defines ``driver_id``, as the loader serves it
    (``driver_loader.serving_file``, either kind). A Python class with no
    library file behind it is its own source file; a class built from a
    definition whose file is gone has none."""
    from openavc.drivers import plugin_drivers
    from openavc.drivers.driver_loader import serving_file
    from openavc.system_config import DRIVER_DEFINITIONS_DIR, DRIVER_REPO_DIR

    reading = installed(driver_id)
    cls = reading.driver
    if cls is None:
        return None
    # A plugin's own folder first: the library's copy of an id is the one
    # that serves it.
    found = serving_file(
        [*plugin_drivers.folders(), DRIVER_DEFINITIONS_DIR, DRIVER_REPO_DIR], driver_id,
    )
    if found is not None:
        return found
    if reading.model.kind != PYTHON:
        return None
    try:
        source = inspect.getsourcefile(cls)
    except (TypeError, OSError):
        source = None
    return Path(source) if source else None


def driver_files(main: Path) -> list[Path]:
    """The driver file and the companions that run with it. Its collections
    say nothing of how it works, and may be somebody's own."""
    from openavc.drivers.driver_loader import driver_companions

    return [main, *(companion for companion in driver_companions(main) if companion.suffix == ".py")]


def driver_identity(driver_id: str, catalog: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Everything a report says about the driver that ran.

    ``catalog`` is the community index as fetched (``None`` or empty when it
    could not be). File paths stay on the server; the record names files by
    their base name.
    """
    from openavc.drivers.driver_loader import is_builtin_definition_path

    info = dict(installed(driver_id).info)
    entry = next((d for d in (catalog or []) if d.get("id") == driver_id), None)
    main = driver_main_file(driver_id)
    fmt = "python" if main is not None and main.suffix == ".py" else "avcdriver"

    installed_version = str(info.get("version") or "")
    catalog_version = str(entry.get("version") or "") if entry else ""
    # The catalog publishes hashes for its current version only, so a copy of
    # any other version has nothing to be compared with: an unedited older copy
    # would otherwise read as edited.
    published = entry.get("files") if isinstance(entry, dict) else None
    if catalog_version != installed_version:
        published = None
    published_by_name: dict[str, str] = {}
    if isinstance(published, dict):
        for path, digest in published.items():
            published_by_name[Path(str(path)).name] = str(digest).lower()

    files: list[dict[str, Any]] = []
    # The bytes hashed are the bytes the report carries (``driver/`` in the
    # zip), read once, so a file updated later cannot stand in for this one.
    contents: dict[str, bytes] = {}
    for path in driver_files(main) if main is not None else []:
        data = _read(path)
        digest = hashlib.sha256(data).hexdigest() if data is not None else None
        if data is not None:
            contents[path.name] = data
        catalog_digest = published_by_name.get(path.name)
        files.append({
            "name": path.name,
            "sha256": digest,
            "catalog_sha256": catalog_digest,
            "matches_catalog": None if catalog_digest is None else digest == catalog_digest,
        })
    local_names = {f["name"] for f in files}
    missing = sorted(name for name in published_by_name if name not in local_names)

    if main is not None and is_builtin_definition_path(main):
        source = SOURCE_BUILT_IN
    elif entry is not None:
        source = SOURCE_CATALOG
    elif main is not None and main.suffix == ".py" and _within_app(main):
        source = SOURCE_BUILT_IN
    else:
        source = SOURCE_IMPORTED

    return {
        "id": driver_id,
        "name": info.get("name") or driver_id,
        "manufacturer": info.get("manufacturer", ""),
        "version": installed_version,
        "format": fmt,
        "transport": declared_transport(info),
        "source": source,
        "files": files,
        "catalog_files_missing": missing,
        "modified": _modified(files),
        "catalog": {
            "listed": entry is not None,
            "version": catalog_version,
            "verified": bool(entry.get("verified")) if entry else None,
            "checked": catalog is not None and len(catalog) > 0,
        },
        "_paths": [str(p) for p in (driver_files(main) if main is not None else [])],
        "_contents": contents,
    }


def _modified(files: list[dict[str, Any]]) -> bool | None:
    """True when a file differs from the catalog's copy, False when every file
    compared matches it, None when nothing could be compared (the catalog was
    not reached, does not list the driver, or lists another version)."""
    compared = [f["matches_catalog"] for f in files if f["matches_catalog"] is not None]
    return (not all(compared)) if compared else None


def _within_app(path: Path) -> bool:
    """A Python driver shipped inside OpenAVC itself (not in driver_repo)."""
    from openavc.system_config import DRIVER_REPO_DIR

    try:
        path.resolve().relative_to(Path(DRIVER_REPO_DIR).resolve())
        return False
    except ValueError:
        return True


def compatible_models(driver_id: str, catalog: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The driver's model list: the catalog's, else the driver's own."""
    entry = next((d for d in (catalog or []) if d.get("id") == driver_id), None)
    if entry and isinstance(entry.get("compatible_models"), list):
        return list(entry["compatible_models"])
    models = installed(driver_id).info.get("compatible_models")
    return list(models) if isinstance(models, list) else []


def model_listing(
    driver_id: str,
    manufacturer: str,
    model: str,
    catalog: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Whether the driver lists this model for this manufacturer, however it
    is spelled (``utils/model_key``), and at what confidence. ``listed`` is
    None when no model was entered."""
    maker_key = manufacturer.strip().lower()
    if not model_key(model):
        return {"listed": None, "confidence": None}
    for group in compatible_models(driver_id, catalog):
        if maker_key and str(group.get("manufacturer", "")).strip().lower() != maker_key:
            continue
        for listed in group.get("models") or []:
            if same_model(str(listed), model):
                return {"listed": True, "confidence": group.get("confidence")}
    return {"listed": False, "confidence": None}


def verdict_agreement(verdict: dict[str, Any] | None, driver_id: str) -> str:
    """How the person's choice relates to what the network check concluded:
    ``agrees`` (it identified this driver), ``candidate`` (one it thought
    might fit), ``differs`` (it identified another), ``no_verdict``."""
    if not verdict:
        return "no_verdict"
    ident = verdict.get("identification") or {}
    identified = ident.get("driver_id")
    if identified == driver_id:
        return "agrees"
    if driver_id in (ident.get("candidates") or []):
        return "candidate"
    if identified:
        return "differs"
    return "no_verdict"


@dataclass
class DriverChoice:
    """What the person chose on the "Which driver?" step."""

    driver_id: str
    manufacturer: str = ""
    model: str = ""
    firmware: str = ""
    identity: dict[str, Any] = field(default_factory=dict)
    model_listing: dict[str, Any] = field(default_factory=dict)
    verdict_agreement: str = "no_verdict"

    def to_dict(self) -> dict[str, Any]:
        identity = {k: v for k, v in self.identity.items() if not k.startswith("_")}
        return {
            "driver_id": self.driver_id,
            "manufacturer": self.manufacturer,
            "model": self.model,
            "firmware": self.firmware,
            "identity": identity,
            "model_listing": dict(self.model_listing),
            "verdict_agreement": self.verdict_agreement,
        }

    @property
    def file_paths(self) -> list[str]:
        """Where the driver's files are on this server."""
        return list(self.identity.get("_paths") or [])

    @property
    def file_contents(self) -> dict[str, bytes]:
        """Each driver file's bytes as they were when chosen, by base name
        (what the report zip carries under ``driver/``)."""
        return dict(self.identity.get("_contents") or {})
