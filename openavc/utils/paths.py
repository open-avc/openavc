"""Filesystem path-safety helpers shared across the API and cloud-tool layers."""

import os
import re
from pathlib import Path

_SCRIPT_FILENAME_RE = re.compile(r"^[a-zA-Z0-9_\-]+\.py$")

# A Windows junction is a folder link that is_symlink() does not report.
# os.path.isjunction arrived in Python 3.12; junctions exist only on Windows.
_is_junction = getattr(os.path, "isjunction", lambda _path: False)


def is_safe_script_filename(name: str) -> bool:
    """True when ``name`` is a bare Python script filename.

    Scripts live as flat files directly under a project's ``scripts/`` dir, so
    a valid ``file`` is a single basename like ``room_scripts.py`` — no
    directory separators, no ``..``, and a ``.py`` extension. This is stricter
    than :func:`safe_path_within`, which only blocks escaping the base dir: it
    also rejects nested subpaths and non-.py extensions, so an authoring
    surface can't drop a file into an unexpected subdir or with an unexpected
    type. Mirrors the ``.py``-basename discipline the driver endpoints enforce.
    """
    return bool(_SCRIPT_FILENAME_RE.fullmatch(name))


def safe_path_within(base: Path, candidate: str) -> Path | None:
    """Resolve ``candidate`` under ``base`` and confirm it stays inside.

    Returns the resolved absolute path when ``candidate`` is contained within
    ``base``; returns ``None`` when it escapes — via ``..``, an absolute path,
    or a symlink that resolves outside. Callers decide how to surface the
    rejection (HTTP 400, an AI-tool error dict, skip-the-zip-member, etc.).

    Written as ``os.path.realpath`` and then a prefix check that ends in a
    separator (so ``base2`` is not inside ``base``): the form code scanning
    reads as a path check, so a path this answers is not flagged wherever
    its caller uses it. ``Path.resolve`` is ``os.path.realpath``, so a link is
    followed the same way.

    A candidate on another drive, or on Windows one that names another
    computer (``\\\\host\\share``), is refused before anything is looked up:
    resolving it would make Windows connect to that computer and sign in to it
    as the account the server runs as.
    """
    if "\x00" in candidate:
        return None
    root = os.path.realpath(base)
    joined = os.path.join(root, candidate)
    if os.path.splitdrive(joined)[0].lower() != os.path.splitdrive(root)[0].lower():
        return None
    resolved = os.path.realpath(joined)
    if resolved == root:
        return Path(root)
    if not resolved.startswith(root if root.endswith(os.sep) else root + os.sep):
        return None
    return Path(resolved)


def plain_file_in(base: Path, name: str) -> Path | None:
    """``base / name`` resolved, when ``name`` is one plain file name that
    lands directly in ``base`` on every platform; ``None`` otherwise.

    For a name that arrives from outside and is meant to be a single file in
    ``base``, such as the last part of an archive member's path. Taking
    ``Path(member).name`` is not enough on Windows: for ``drivers/D:x.py``
    that is ``D:x.py``, and ``base / "D:x.py"`` is a path on drive D:, outside
    ``base``. So the name may hold no separator of either platform, no colon
    (a drive or a stream) and no NUL, may not be ``.`` or ``..``, and must
    still resolve to a file directly inside ``base``.
    """
    if not name or name in (".", "..") or any(c in name for c in "/\\:\x00"):
        return None
    target = safe_path_within(base, name)
    if target is None or target.parent != base.resolve():
        return None
    return target


def passes_through_link(base: Path, relpath: str) -> bool:
    """True when ``relpath`` reaches a link on its way down from ``base``.

    A symlink or a junction at any step below ``base``: the file itself, or
    any folder on the way to it. ``base`` and the folders above it are not
    asked, so a base that is itself a link (a plugin folder linked in while
    it is developed) still works.

    Asked of the path as given. A resolved path has had its links followed
    already, so asking it whether it is a link always answers no.
    """
    current = base
    for part in Path(relpath).parts:
        current = current / part
        if is_link(current):
            return True
    return False


def files_below(base: Path) -> list[Path]:
    """Every regular file under ``base``, sorted, none of them reached by a link.

    A linked folder is not walked into and a linked file is left out, so a
    copy or an archive of ``base`` holds what is really in it and nothing a
    link points to elsewhere. ``rglob`` already skips a symlinked folder but
    walks into a junction, and keeps a symlinked file. ``base`` itself may be
    a link, as in :func:`passes_through_link`.
    """
    if not base.is_dir():
        return []
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(base):
        here = Path(dirpath)
        dirnames[:] = [name for name in dirnames if not is_link(here / name)]
        for name in filenames:
            path = here / name
            if path.is_file() and not is_link(path):
                found.append(path)
    return sorted(found)


def unhidden_files(root: Path, pattern: str) -> list[Path]:
    """The files under ``root`` matching ``pattern``, by path, leaving out any
    under a hidden folder (a name starting with a dot).

    Discovery's companion scan reads a driver folder through this: a driver
    change stages its files in a ``.staging-*`` folder beside the installed
    ones, and one a crash leaves holds copies of files already installed,
    which must not load as a second copy."""
    return sorted(
        path for path in root.rglob(pattern)
        if not any(part.startswith(".") for part in path.relative_to(root).parts[:-1])
    )


def is_link(path: Path) -> bool:
    """True when ``path`` is a symlink or a junction. Never raises: a path
    that cannot be read is not reported as a link."""
    return os.path.islink(path) or _is_junction(path)


# Names Windows reserves as legacy device files; a directory named any of these
# (case-insensitively, with or without an extension) can't be created normally.
_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def sanitize_id(raw: str) -> str:
    """Sanitize a string to a valid, lowercase, filesystem-safe project ID.

    Lowercased so ids that differ only in case (``Lobby`` vs ``lobby``) map to
    one project on case-insensitive filesystems instead of spuriously
    colliding. Windows reserved device names (``con``, ``nul``, ``com1`` ...)
    get a suffix so the project directory can actually be created.
    """
    s = re.sub(r"[^a-zA-Z0-9_-]", "_", raw.strip())
    s = re.sub(r"_+", "_", s).strip("_").lower()
    if not s:
        return "untitled"
    if s in _WINDOWS_RESERVED:
        s = f"{s}_project"
    return s
