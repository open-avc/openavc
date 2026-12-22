"""
OpenAVC Asset Management API.

Handles uploading, listing, serving, and deleting project assets
(images, icons, backgrounds, audio) used by the panel UI and plugins.
"""

import asyncio
import os
import re
import stat
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Any

from openavc.api.host_policy import ProgrammerRoute, RenderRoute
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse

from openavc.api.auth import require_programmer_auth
from openavc.core import file_news
from openavc.core.checked_names import checked_file_name
from openavc.core.asset_references import asset_users
# The file types an asset may be, how large it may be, and the SVG check, live
# with the tree's other rules, because an import and a backup restore ask them too.
from openavc.core.asset_tree import (
    ALLOWED_EXTENSIONS,
    AUDIO_EXTENSIONS,
    MAX_TOTAL_SIZE,
    is_asset_type,
    max_size_for,
    svg_problem,
)
from openavc.utils.fileio import atomic_write_bytes
from openavc.utils.logger import get_logger
from openavc.utils.paths import safe_path_within

log = get_logger(__name__)

router = APIRouter(route_class=ProgrammerRoute, prefix="/api", dependencies=[Depends(require_programmer_auth)])
# Open router for serving assets to the panel (no auth required)
open_router = APIRouter(route_class=RenderRoute, prefix="/api")

_engine = None

IMAGE_MIME_TYPES = {
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/svg+xml",
    "image/x-icon", "image/vnd.microsoft.icon",
}
AUDIO_MIME_TYPES = {
    "audio/mpeg", "audio/mp3",
    "audio/wav", "audio/wave", "audio/x-wav",
    "audio/ogg", "audio/vorbis",
    "audio/mp4", "audio/x-m4a", "audio/aac",
}
ALLOWED_MIME_TYPES = IMAGE_MIME_TYPES | AUDIO_MIME_TYPES

#: The name a picture or sound may have: any but one holding a mark a folder on
#: Windows or an address cannot hold as it is, or starting with a dot, which
#: hides the file, or a space.
FILENAME_PATTERN = re.compile(r'(?![. ])[^<>:"/\\|?*#%]+\.[a-zA-Z0-9]+')


def _asset_type(ext: str) -> str:
    """Classify an extension as 'image' or 'audio'. Caller must pre-validate ext."""
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    return "image"


def set_engine(engine) -> None:
    global _engine
    _engine = engine


def _get_engine():
    if _engine is None:
        raise HTTPException(status_code=503, detail="Engine not started")
    return _engine


def _assets_dir() -> Path:
    """Get the assets directory for the current project."""
    engine = _get_engine()
    project_dir = Path(engine.project_path).parent
    assets_dir = project_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    return assets_dir


def _assets_dir_for(project_id: str) -> Path:
    """Resolve the assets directory addressed by a ``project_id`` URL segment.

    The panel and IDE address the live project as ``default`` (and some older
    links omit it); that maps to the active project's assets dir — the
    long-standing behavior. Any other id names a saved library project and
    resolves to *its* assets dir, so a library-project asset URL serves that
    project's bytes instead of silently returning the active project's. The
    dir may legitimately not exist (a library project with no assets); the
    caller's existence check then yields a clean 404.
    """
    if project_id in ("", "default"):
        return _assets_dir()
    from openavc.core.project_library import _lib_dir
    from openavc.utils.paths import sanitize_id
    return _lib_dir() / sanitize_id(project_id) / "assets"


def _require_active_project(project_id: str) -> None:
    """Guard the write endpoints (upload/delete) to the active project.

    ``default`` (or empty) addresses the active project — the one being
    edited — and is the only id these mutating routes accept. Any other id
    names a saved library project, which this surface deliberately does not
    mutate (there's no editing UI for a library project's assets). Reject it
    explicitly with a 404 rather than silently writing to the active project:
    a mis-addressed write must fail loudly, not land on the wrong project.

    The active project's own id is refused too: a read by an id other than
    ``default`` resolves to the library, so accepting it here would send a
    write and a read of the same URL to two different folders. The refusal
    says what to send, because that caller did name the active project.
    """
    if project_id not in ("", "default"):
        raise HTTPException(
            status_code=404,
            detail=(
                "Assets can be changed only in the active project, and its id "
                "here is always 'default'. Use /api/projects/default/assets."
            ),
        )


def _asset_files(assets_dir: Path) -> list[tuple[Path, os.stat_result]]:
    """Each regular file in ``assets_dir``, with what one read of it said.

    A file deleted between the listing and the read (another Programmer tab
    deleting while this one lists or uploads) is left out rather than failing
    the whole request.
    """
    found: list[tuple[Path, os.stat_result]] = []
    for f in sorted(assets_dir.iterdir()):
        try:
            info = f.stat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(info.st_mode):
            found.append((f, info))
    return found


def asset_catalog(assets_dir: Path) -> list[dict[str, Any]]:
    """One ``{name, size, extension, type}`` per asset in ``assets_dir``: the
    asset list, and the ``project.assets`` state key (``core/file_news``)."""
    out: list[dict[str, Any]] = []
    for f, info in _asset_files(assets_dir):
        ext = f.suffix.lower()
        if ext in ALLOWED_EXTENSIONS:
            out.append({
                "name": f.name,
                "size": info.st_size,
                "extension": ext.lstrip("."),
                "type": _asset_type(ext),
            })
    return out


def _sanitize_filename(raw: str) -> str:
    """The name an upload is kept under: its last path part, with one kind of
    space and one spelling of each accented letter, so the name a Mac sends
    (its screenshots hold a narrow space before PM) is the name every other
    system asks for. Refused when it holds what ``FILENAME_PATTERN`` leaves
    out."""
    # Strip any path components (prevent directory traversal), read the same
    # on every system: Windows would take the "a:" of "a:b.png" for a drive.
    name = _one_spelling(PurePosixPath(raw.replace("\\", "/")).name)
    checked = checked_file_name(name) if name.isprintable() and FILENAME_PATTERN.fullmatch(name) else None
    if checked is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"{raw!r} can't be used as a file name here. Rename the file without "
                "< > : \" / \\ | ? * # % or a dot at the start, then upload it again."
            ),
        )
    return checked


def _one_spelling(name: str) -> str:
    """``name`` with every kind of space as a plain one and each accented
    letter as one character."""
    composed = unicodedata.normalize("NFC", name)
    return "".join(" " if unicodedata.category(c) == "Zs" else c for c in composed)


def _validate_svg(content: bytes) -> None:
    """Refuse an SVG that is not well-formed or carries script (core/asset_tree.py)."""
    problem = svg_problem(content)
    if problem:
        raise HTTPException(status_code=400, detail=problem)


def _get_total_size(assets_dir: Path) -> int:
    """Calculate total size of all assets."""
    return sum(info.st_size for _f, info in _asset_files(assets_dir))


# --- Endpoints ---


@open_router.get("/projects/{project_id}/assets/{filename:path}")
async def serve_asset(project_id: str, filename: str):
    """Serve an asset file (with caching headers). No auth required for panel access.

    Honors ``project_id``: ``default`` serves the active project, any other id
    serves that saved library project's assets. (The authenticated ``list``
    endpoint below honors the id the same way; the mutating ``upload``/
    ``delete`` endpoints act only on the active project and reject any other id,
    so library templates aren't mutated through this surface.)

    Only a file of a type an asset may be is served, the same types the listing
    shows: anything else in the folder (one copied in by hand, or brought by an
    import before imports checked the type) answers 404, so a page or a script
    there is never served from this address. The type is read from the file
    the path resolves to, so a link named like an image does not pass.

    Every answer carries ``Content-Security-Policy: sandbox``. The upload and
    an import refuse an SVG that carries script, but nothing re-checks a file
    already in the folder (one an import brought before imports checked SVGs,
    or one copied in by hand). The header makes a browser that opens the URL
    itself run no script and treat the document as from no origin; an
    ``<img>`` or a CSS background ignores it, which is how the panel and the
    Programmer draw an asset.
    """
    assets_dir = _assets_dir_for(project_id)
    # Prevent directory traversal
    safe_path = safe_path_within(assets_dir, filename)
    if safe_path is None:
        raise HTTPException(status_code=400, detail="Invalid path")
    if not safe_path.exists() or not safe_path.is_file() or not is_asset_type(safe_path.name):
        raise HTTPException(status_code=404, detail="Asset not found")

    return FileResponse(
        safe_path,
        headers={
            "Cache-Control": "public, max-age=3600",
            "Content-Security-Policy": "sandbox",
        },
    )


@router.get("/projects/{project_id}/assets")
async def list_assets(project_id: str) -> dict[str, Any]:
    """List all assets for the addressed project.

    ``default`` lists the active project; any other id lists that saved
    library project's assets. A project with no assets directory yields an
    empty list rather than an error.

    Each entry for the ACTIVE project also carries ``used_by``: who still shows
    it, in the words the delete refuses in, so the Asset Browser can say what a
    file is for before somebody presses delete rather than after. A library
    project is not loaded, so nothing can be said about what uses its assets
    and the key is left off entirely -- an empty list there would read as "used
    by nothing", which is a different claim.
    """
    assets_dir = _assets_dir_for(project_id)
    if not assets_dir.is_dir():
        return {"assets": [], "total_size": 0}
    assets = asset_catalog(assets_dir)
    engine = _get_engine()
    project = getattr(engine, "project", None) if engine else None
    if project is not None and project_id in ("", "default"):
        themes = _installed_themes()
        for asset in assets:
            asset["used_by"] = asset_users(project, asset["name"], themes=themes)
    return {"assets": assets, "total_size": _get_total_size(assets_dir)}


@router.post("/projects/{project_id}/assets")
async def upload_asset(project_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    """Upload an asset file. Returns the asset reference."""
    _require_active_project(project_id)
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename provided")

    filename = _sanitize_filename(file.filename)
    ext = Path(filename).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type {ext} not allowed. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    max_size = max_size_for(ext)

    # Read content
    content = await file.read()
    if len(content) > max_size:
        raise HTTPException(
            status_code=400,
            detail=f"File too large ({len(content)} bytes). Maximum for {ext} files: {max_size} bytes.",
        )

    # SVG sanitization
    if ext == ".svg":
        _validate_svg(content)

    engine = _get_engine()
    async with engine.holding_project_files():
        assets_dir = _assets_dir()
        total = _get_total_size(assets_dir)
        if total + len(content) > MAX_TOTAL_SIZE:
            raise HTTPException(
                status_code=400,
                detail=f"Project asset quota exceeded. Total: {total} bytes, limit: {MAX_TOTAL_SIZE} bytes.",
            )
        # Off the event loop: an asset can be large, and its flush to disk
        # takes as long as the disk needs.
        await asyncio.to_thread(atomic_write_bytes, assets_dir / filename, content, 0o644)
    log.info(f"Asset uploaded: {filename} ({len(content)} bytes)")
    await file_news.assets_changed(engine)

    return {
        "name": filename,
        "reference": f"assets://{filename}",
        "size": len(content),
        "type": _asset_type(ext),
    }


def _installed_themes() -> list[dict[str, Any]]:
    """Every theme a panel could be running, built-in and custom alike.

    A theme's ``page_defaults.background_image`` resolves through the same
    ``assets://`` path an element's does, so an asset only a theme names is
    still an asset in use -- and losing it takes the background off every page
    running that theme rather than one. Asked of the theme rule's lookup
    (``core/themes.py``) rather than re-globbing the two directories here: a
    second answer to "which themes exist" is how one door would come to
    disagree with the other.
    """
    from openavc.api.themes import _custom_themes_dir
    from openavc.core.themes import all_themes

    try:
        return all_themes(_custom_themes_dir())
    except Exception:
        # Deliberately everything, including the HTTPException that reader
        # raises when the themes module has no engine: whether themes can be
        # read is not a reason to refuse a delete or to answer 503 to a
        # listing. The consequence is a narrower answer, not a wrong one.
        log.debug("Themes unavailable for the asset reference check", exc_info=True)
        return []


@router.delete("/projects/{project_id}/assets/{filename}")
async def delete_asset(project_id: str, filename: str) -> dict[str, str]:
    """Delete an asset file.

    A file something still shows is not a file to delete, so this asks the same
    walk the AI's ``delete_asset`` asks (``core/asset_references.asset_users``)
    and refuses with the pages and elements named. The aftermath is the reason
    it refuses rather than warns: unlike a device or a script, a deleted asset
    leaves nothing behind to point somewhere else, and the panel says nothing
    at all -- a background that has gone draws the colour underneath and an
    icon that has gone draws nothing.
    """
    _require_active_project(project_id)
    safe_name = _sanitize_filename(filename)
    engine = _get_engine()
    async with engine.holding_project_files():
        _unlink_unless_shown(engine, _assets_dir() / safe_name)
    log.info(f"Asset deleted: {safe_name}")
    await file_news.assets_changed(engine)
    return {"status": "deleted", "name": safe_name}


def _unlink_unless_shown(engine, path: Path) -> None:
    """``path`` removed, refused while something in the running project
    still shows it. The caller holds the project files."""
    if not path.exists():
        raise HTTPException(status_code=404, detail="Asset not found")

    # Asked after the file is known to exist, so an element pointing at a name
    # that is already gone answers "not found" here and at the AI's door alike.
    project = getattr(engine, "project", None)
    if project is not None:
        still_shown = asset_users(project, path.name, themes=_installed_themes())
        if still_shown:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"'{path.name}' is still shown by {', '.join(still_shown)}. "
                    f"Point them at another file, or delete them first, "
                    f"then this asset can go."
                ),
            )
    path.unlink()
