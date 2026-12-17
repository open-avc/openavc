"""THE swap of a project's files on disk for another project's, and the
"replace in progress" marker a start reads first.

A replace (``core/project_replace``), and a start's starter, restored
backup or Recovery Project (``core/project_recovery``, through
``project_replace.replace_files``), stage what comes in, in a
working folder beside the project file (``WORK_DIR``), then swap each entry
the project is made of (``core/project_unit``, the project file and the
start's notice, ``recovery.json``, included) by renames: the live entry is
moved aside into the working folder and the staged one moved into its place.
An entry the incoming project does not have is moved aside and nothing takes
its place. Every rename is undone, last first, when one fails or when the
caller asks (``Staged.swap_back``), and the working folder is removed once
the caller is done (``Staged.discard``). A rename the system refuses names
the entry it would not move (``EntryRefused``), and a working folder an
earlier swap left that cannot be removed refuses the next one before it
stages anything (``LeftoversKept``).

What is staged is on disk before ``stage`` returns, so before the marker
and the first rename. The renames themselves reach the disk at once, while
what was written into the staged files can stay in memory for half a minute
or more: without the flush, a power cut after the swap would find the
swapped-in project file and its files empty, with the marker already gone
and nothing to put back.

The marker (``write_marker``) names the backup a replace took of the project
it replaces. It is on disk before the first rename and removed after the
last, so a power cut part way through leaves it there, and the next start
(``core/project_recovery.load_or_recover``) puts that backup back before it
reads anything else: the project before the replace, never a mix of two,
while that backup can be read.

Engine-free, so the start reads it before there is an engine.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from openavc.core import project_unit
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The working folder, beside the project file: ``new/`` holds what is
#: coming in, ``old/`` what the swap moved aside.
WORK_DIR = ".replacing"

#: The marker, beside the project file.
MARKER_NAME = "replace.json"

#: The start's notice about the project it had to load
#: (``core/project_recovery.MARKER_NAME``): not part of the project, so no
#: backup holds it, and a replace moves it aside with the project it is about.
RECOVERY_NOTICE = "recovery.json"


#: Whether a file another program has open keeps the folder it is in from
#: being moved: Windows' rule. Elsewhere a move the system refuses is a
#: matter of permissions.
OPEN_FILES_HOLD_A_FOLDER = os.name == "nt"


class EntryRefused(PermissionError):
    """A swap's rename of ``entry`` (a name from ``entries``) that the system
    refused: on Windows, most often a file in it that another program has
    open; elsewhere, no permission to change the project's folder. The swap
    put back what it had moved before this reached its caller. ``why`` is
    what a change that was not applied says of it
    (``api/error_messages.describe_change_failure``): which part of the
    project, and what to do about it on this system."""

    def __init__(self, entry: str, refused: PermissionError) -> None:
        super().__init__(refused.errno, refused.strerror)
        self.entry = entry

    @property
    def why(self) -> str:
        from openavc.api.error_messages import write_failure_why

        folder = self.entry in (project_unit.SCRIPTS_DIR, *project_unit.FILE_TREES)
        what = f"the project's {self.entry} folder" if folder else f"{self.entry} in the project's folder"
        if not OPEN_FILES_HOLD_A_FOLDER:
            return f"{what} could not be moved. {write_failure_why(self)}"
        held = "a file in it" if folder else "it"
        return (
            f"{what} could not be moved. Close any program that has {held} open, "
            "such as an editor or a backup tool, and try again."
        )


class LeftoversKept(OSError):
    """The working folder an earlier swap left could not be removed
    (``clear_leftovers`` logged it), so nothing is staged for another: its
    renames would meet what is still there. ``why`` is what a change that
    was not applied says of it."""

    why = (
        "a working folder an earlier project change left behind could not be removed "
        f"({WORK_DIR}, in the project's folder). Close any program that has a file in it open, "
        "or delete that folder, and try again."
    )

    def __init__(self, work: Path) -> None:
        super().__init__(f"The working folder of an earlier project swap is still there: {work}")


def entries(project_file: Path, *, beside: bool = True) -> tuple[str, ...]:
    """The names a replace of ``project_file`` swaps, in the order it swaps
    them: what sits beside it (``project_unit.BESIDE_PROJECT``) unless
    ``beside`` is False (a backup that holds the project file alone), the
    start's notice, and the project file last."""
    kept = project_unit.BESIDE_PROJECT if beside else ()
    return (*kept, RECOVERY_NOTICE, project_file.name)


def _rename_on_disk(src: Path, dst: Path) -> None:
    os.replace(src, dst)


def _sync_folder(folder: Path) -> None:
    """The folder's own entry list on disk, so the renames in it are kept
    through a power cut. Not every system opens a folder (Windows): there
    the renames are as durable as the system makes them."""
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def moved_aside(project_dir: Path) -> Path:
    """Where a swap moves the live entries it replaces, in its working
    folder: what a swap a power cut stopped leaves of the project before
    it, until the working folder is removed."""
    return project_dir / WORK_DIR / "old"


def _flush_contents(path: Path) -> None:
    """``path``'s contents on disk. Windows flushes only a file opened for
    writing, and one that is read-only there is left as durable as the
    system makes it; elsewhere the file is opened for reading, so a copy
    that kept a read-only mode is flushed too."""
    if os.name == "nt":
        try:
            with open(path, "r+b") as handle:
                os.fsync(handle.fileno())
        except PermissionError:
            pass
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _sync_file(path: Path) -> None:
    """``path``'s contents on disk, and its name in its folder."""
    _flush_contents(path)
    _sync_folder(path.parent)


def _flush_tree(root: Path) -> None:
    """Everything under ``root`` on disk: each file's contents, then each
    folder's list of names, the deepest first and ``root`` last. A file
    renamed into a name nothing held is kept empty through a power cut
    until its contents are written out (ext4's delayed allocation), and the
    swap's renames are flushed with the project folder, so what a swap
    brings in is flushed before it starts. A link is neither followed nor
    flushed."""
    for folder, _folders, files in os.walk(root, topdown=False):
        here = Path(folder)
        for name in files:
            path = here / name
            if not path.is_symlink() and path.is_file():
                _flush_contents(path)
        _sync_folder(here)


@dataclass
class Staged:
    """What is coming in, staged under ``WORK_DIR`` beside the live project,
    and the renames made so far, which ``swap_back`` undoes."""

    project_dir: Path
    names: tuple[str, ...]
    _done: list[tuple[Path, Path]] = field(default_factory=list)

    @property
    def work(self) -> Path:
        return self.project_dir / WORK_DIR

    @property
    def incoming(self) -> Path:
        return self.work / "new"

    @property
    def aside(self) -> Path:
        return moved_aside(self.project_dir)

    @property
    def partway(self) -> bool:
        """Whether renames are left made: after a ``swap_in``, all of them;
        after a failed swap whose undo also failed, some. False when the
        live entries are the ones before the swap."""
        return bool(self._done)

    def _rename(self, src: Path, dst: Path) -> None:
        _rename_on_disk(src, dst)
        self._done.append((src, dst))

    def _swap_entry(self, name: str) -> None:
        """``name``: the live one moved aside, the staged one moved into its
        place. A rename the system refuses raises naming it."""
        live = self.project_dir / name
        try:
            if os.path.lexists(live):
                self._rename(live, self.aside / name)
            if os.path.lexists(self.incoming / name):
                self._rename(self.incoming / name, live)
        except PermissionError as refused:
            raise EntryRefused(name, refused) from refused

    def swap_in(self) -> None:
        """Each entry in turn (``_swap_entry``). A rename that fails undoes
        the ones made and raises."""
        self.aside.mkdir(parents=True, exist_ok=True)
        try:
            for name in self.names:
                self._swap_entry(name)
        except OSError:
            log.exception("A project swap stopped part way; putting back the entries it moved")
            self.swap_back()
            raise
        _sync_folder(self.project_dir)

    def swap_back(self) -> None:
        """Every rename made, undone, last first: the live entries are the
        ones before the swap again. A rename that fails raises, and the
        marker, which the caller still holds, has the start put the backup
        back."""
        while self._done:
            src, dst = self._done.pop()
            _rename_on_disk(dst, src)
        _sync_folder(self.project_dir)

    def discard(self) -> None:
        """The working folder removed: after a swap, what it moved aside;
        after a swap back or none, what was staged. Never raises."""
        clear_leftovers(self.project_dir)


def stage(project_file: Path, project_bytes: bytes, fill: Callable[[Path], None] | None, *, beside: bool = True) -> Staged:
    """``project_bytes`` and what ``fill`` writes into the folder it is given
    (the scripts, the file trees, the saved values, each under its own name),
    staged beside ``project_file`` for a swap and flushed to disk. With
    ``beside``, every directory the project has beside its file is staged,
    empty when ``fill`` writes none, so a project that has none replaces the
    live one's with nothing. A failure removes what was staged and raises;
    a working folder an earlier swap left that cannot be removed raises
    ``LeftoversKept`` before anything is staged."""
    project_dir = project_file.parent
    clear_leftovers(project_dir)
    if os.path.lexists(project_dir / WORK_DIR):
        raise LeftoversKept(project_dir / WORK_DIR)
    staged = Staged(project_dir, entries(project_file, beside=beside))
    try:
        staged.incoming.mkdir(parents=True)
        (staged.incoming / project_file.name).write_bytes(project_bytes)
        if beside:
            for name in (project_unit.SCRIPTS_DIR, *project_unit.FILE_TREES):
                (staged.incoming / name).mkdir()
            if fill is not None:
                fill(staged.incoming)
        _flush_tree(staged.incoming)
    except BaseException:
        staged.discard()
        raise
    return staged


def replace_on_disk(project_file: Path, project_bytes: bytes, fill: Callable[[Path], None] | None, *, beside: bool = True) -> None:
    """The project at ``project_file`` replaced by ``project_bytes`` and
    what ``fill`` writes (``stage``) where no project is running: staged,
    swapped and the working folder removed, with no marker. A swap that
    fails puts back what it moved and raises."""
    staged = stage(project_file, project_bytes, fill, beside=beside)
    try:
        staged.swap_in()
    finally:
        staged.discard()


def _owners_to_change(path: str, mode: int) -> None:
    """``mode`` added to ``path``'s own, a link left alone. Never raises."""
    try:
        if not os.path.islink(path):
            os.chmod(path, os.stat(path).st_mode | mode)
    except OSError:
        pass


def _make_removable(root: Path) -> None:
    """Every folder and file under ``root`` made its owner's to change. A
    copy keeps a read-only mark, and Windows refuses to delete a file that
    carries one; elsewhere a folder that is not writable keeps what is in
    it. Each folder is changed before it is walked into. Never raises."""
    _owners_to_change(str(root), stat.S_IRWXU)
    for folder, folders, files in os.walk(root):
        for name in folders:
            _owners_to_change(os.path.join(folder, name), stat.S_IRWXU)
        for name in files:
            _owners_to_change(os.path.join(folder, name), stat.S_IWUSR)


def clear_leftovers(project_dir: Path) -> None:
    """The working folder a swap that finished, or never started its
    renames, left behind, removed: tried again with everything in it made
    removable (``_make_removable``) when the first try leaves some of it.
    What is still there after that is logged, and refuses the next swap
    (``stage``). Never raises."""
    work = project_dir / WORK_DIR
    if not os.path.lexists(work):
        return
    shutil.rmtree(work, ignore_errors=True)
    if os.path.lexists(work):
        _make_removable(work)
        shutil.rmtree(work, ignore_errors=True)
    if os.path.lexists(work):
        log.warning(f"The working folder of a project swap could not be removed: {work}")


# --- The marker ---------------------------------------------------------------


def write_marker(project_dir: Path, backup: str | None) -> None:
    """The marker naming ``backup`` (``backup_manager.backup_id``), or none
    when there was no project file to back up, on disk before this returns,
    and the backup it names on disk before the marker is: a backup written
    a moment ago can still be only in memory, and a power cut would leave
    the next start a marker naming an empty file. Raises when either cannot
    be written: a replace with no marker does not start its renames."""
    if backup is not None:
        _sync_file(project_dir / backup)
    path = project_dir / MARKER_NAME
    fd, tmp = tempfile.mkstemp(dir=str(project_dir), prefix=".replace_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump({"backup": backup}, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            Path(tmp).unlink(missing_ok=True)
    _sync_folder(project_dir)


def read_marker(project_dir: Path) -> dict | None:
    """The marker as written, or None when there is none. One that cannot
    be read names no backup."""
    path = project_dir / MARKER_NAME
    if not os.path.lexists(path):
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        log.warning(f"The replace-in-progress marker could not be read: {error}")
        return {"backup": None}
    if not isinstance(data, dict) or not isinstance(data.get("backup"), (str, type(None))):
        return {"backup": None}
    return {"backup": data["backup"]}


def clear_marker(project_dir: Path) -> None:
    """The marker removed, on disk before this returns. Raises when it
    cannot be: the start then puts the backup back."""
    (project_dir / MARKER_NAME).unlink(missing_ok=True)
    _sync_folder(project_dir)
