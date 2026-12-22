"""THE removal of a folder with everything in it.

Windows refuses to delete a file marked read-only, and a copy keeps that
mark, so a project that came from a read-only share, a disc or some sync
tools holds files a plain ``shutil.rmtree`` stops at; elsewhere a folder
that is not writable keeps what is in it. ``clear_tree`` and ``remove_tree``
try again with everything in the folder made removable: the first for what
is passing (a staged copy, what a swap moved aside) and only says whether it
is gone, the second raises why it is not.

``delete_whole`` is the delete someone asked for (a Project Library copy, a
custom control): all of it goes, or none. It is moved aside by one rename
first, which Windows refuses while another program has a file in it open, so
a delete that fails (``DeleteRefused``) has removed nothing.
"""

from __future__ import annotations

import os
import secrets
import shutil
import stat
from pathlib import Path

from openavc.utils.logger import get_logger
from openavc.utils.paths import is_link

log = get_logger(__name__)

#: Whether a file another program has open keeps the folder it is in from
#: being moved: Windows' rule. Elsewhere a move the system refuses is a
#: matter of permissions.
OPEN_FILES_HOLD_A_FOLDER = os.name == "nt"

#: How the name of what ``delete_whole`` moved aside ends:
#: ``.<random>.deleting``, beside where it was. It is short, so what is in a
#: folder keeps a path Windows can still reach.
DELETING = ".deleting"


class DeleteRefused(PermissionError):
    """A delete the system refused, with everything still in place.
    ``sentence`` is what to do about it, for the door to say after what was
    not deleted (``api/errors.failed_write_answered``), or None where the
    refusal is a plain matter of permissions, which every door words."""

    def __init__(self, target: Path, refused: PermissionError) -> None:
        super().__init__(refused.errno, refused.strerror)
        self.sentence = None
        if OPEN_FILES_HOLD_A_FOLDER:
            held = "a file in it" if target.is_dir() else "it"
            self.sentence = (
                f"Close any program that has {held} open, such as an editor or a backup tool, and try again."
            )


def _move(src: Path, dst: Path) -> None:
    src.rename(dst)


def delete_whole(target: Path) -> None:
    """``target``, a file or a folder, deleted: moved aside in its own folder
    by one rename, then removed. Raises ``DeleteRefused``, or the rename's
    ``OSError``, with nothing removed. What cannot be removed once aside is
    logged and tried again by the next delete beside it
    (``clear_deleted``)."""
    clear_deleted(target.parent)
    aside = target.with_name(f".{secrets.token_hex(4)}{DELETING}")
    try:
        _move(target, aside)
    except PermissionError as refused:
        raise DeleteRefused(target, refused) from refused
    clear_tree(aside)


def clear_deleted(folder: Path) -> None:
    """What a delete in ``folder`` moved aside and did not finish removing
    (a power cut), removed. Never raises."""
    for aside in folder.glob(f".*{DELETING}"):
        clear_tree(aside)


def clear_tree(root: Path) -> bool:
    """``root`` removed as ``remove_tree`` does, as much of it as can be.
    True once it is gone, or was never there; what is still there is logged.
    Never raises."""
    if _gone(root):
        return True
    log.warning("Could not be removed, or not all of it: %s", root)
    return False


def remove_tree(root: Path) -> None:
    """``root`` removed: a folder with everything in it, a file, or a link as
    itself, never what it leads to. Tried again with everything in it made
    removable when the first try leaves some of it. Raises the ``OSError``
    that kept what is still there."""
    if not _gone(root):
        _remove(root, ignore_errors=False)


def _gone(root: Path) -> bool:
    if not os.path.lexists(root):
        return True
    _remove(root, ignore_errors=True)
    if os.path.lexists(root):
        _make_removable(root)
        _remove(root, ignore_errors=True)
    return not os.path.lexists(root)


def _remove(root: Path, *, ignore_errors: bool) -> None:
    if root.is_dir() and not is_link(root):
        shutil.rmtree(root, ignore_errors=ignore_errors)
        return
    try:
        _unlink(root)
    except OSError:
        if not ignore_errors:
            raise


def _unlink(path: Path) -> None:
    """A file or a link removed; a junction, or a link to a folder on
    Windows, is removed as the folder it looks like."""
    try:
        os.unlink(path)
    except OSError:
        if not is_link(path):
            raise
        os.rmdir(path)


def _make_removable(root: Path) -> None:
    """Every folder and file under ``root``, and ``root``, made its owner's
    to change. Each folder is changed before it is walked into. Never
    raises."""
    if is_link(root):
        return
    _owners_to_change(str(root), stat.S_IRWXU if root.is_dir() else stat.S_IWUSR)
    for folder, folders, files in os.walk(root):
        for name in folders:
            _owners_to_change(os.path.join(folder, name), stat.S_IRWXU)
        for name in files:
            _owners_to_change(os.path.join(folder, name), stat.S_IWUSR)


def _owners_to_change(path: str, mode: int) -> None:
    """``mode`` added to ``path``'s own, a link left alone. Never raises."""
    try:
        if not os.path.islink(path):
            os.chmod(path, os.stat(path).st_mode | mode)
    except OSError:
        pass
