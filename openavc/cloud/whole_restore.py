"""
OpenAVC Cloud: THE system's half of restoring a whole cloud backup.

A restore of a whole copy comes as a config_push naming the copy (``copy``) in
place of a project, sent only to a system with whole project backups. In order:

1. ``stage``: a backup's upload under way stopped (it reads the files the
   restore replaces), the copy's list read from the cloud's backup door
   (``GET <cloud>/api/v1/backups/system/copies/<id>``, signed as this system),
   and its files written into one bundle laid out as an Export lays it out
   (``core/whole_project``), in the library's incoming folder on the data disk
   (``project_library.incoming_folder``). A file this system already holds
   with the same SHA-256 (the running project's own, ``WholeCopies.held``) is
   copied from here; every other is fetched (``GET .../copies/<id>/files/
   <sha256>``) at full speed, since someone asked and is waiting, and checked
   against its size and hash as it is written. A file whose path no Export
   holds is left out. A file the copy left out (the list's ``left_out``: over
   its ceiling, let go for room, or changed while it was taken) is not in the
   bundle: this system keeps its own file at that path in the project folder,
   if it has one, copied across as the replace stages the project
   (``project_replace.keeping``), so a restore never takes
   away a file the copy could not hold. A disk with no room for the bundle,
   the copy staged beside the project (the files kept among it) and the
   backup of the running project refuses the restore before anything is
   fetched.
2. ``restore``: the project file read as a push is (``pushed_project``), the
   bundle's drivers and plugins brought in (``project_library.bring_bundle``,
   their ids held), the project replaced by the whole of it
   (``project_replace.from_whole_copy`` through ``Engine.replace_with``: its
   own backup first, its saved values kept), the driver lists told again,
   and the logins the push carries handled as any restore's
   (``backup_logins_answer``), after the replace, which drops the sealed
   logins an earlier restore left waiting.

The answer is an applied push's (``answer.applied_push_answer``) with no copy
of the project it replaced, since the system's own backup is the way back,
and what the bundle's drivers and plugins came to (``restored_answer``: a
count in the sentence, and ``installed_drivers``, ``installed_plugins`` and
``warnings`` in the result). A driver or plugin already installed here stays
as it is, as an import leaves it.

A file the cloud stops sending part way fails the restore, which starts again
from the start when it is sent again; the files this system already holds are
never fetched. Anything that stops it answers not
applied, the previous project still running. The bundle is removed whatever
happens, and a start clears one a stop left
(``project_library.clear_passing_folders``).
"""

from __future__ import annotations

import asyncio
import secrets
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openavc.cloud import cloud_files
from openavc.cloud.answer import Answer, answer_value, applied_push_answer
from openavc.cloud.backup_logins_answer import push_logins, take_deploy_logins
from openavc.cloud.cloud_files import Entry, FetchFailed, may_hold
from openavc.cloud.pushed_project import PushRefused, not_applied_answer, read_push
from openavc.cloud.whole_copy import DOOR, Links, WholeCopies
from openavc.core import project_unit, whole_project
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: How the fetches are logged.
DOING = "Cloud restore"

#: What a plugin's warning says to do to try it once more.
AGAIN = "restore the backup again"

#: Room kept free on the disk beyond what the restore writes.
MARGIN = 64 * 1024 * 1024

#: Why a restore was not applied (``api/error_messages.not_applied``'s why).
NO_PAIRING = "this system holds no pairing, so it could not fetch the backup."
UNREACHABLE = (
    "this system could not fetch the backup's files from the cloud. Check its internet "
    "connection, then restore again."
)
REFUSED = "the cloud would not send this system the backup's files. The Programmer's Log has the reason."
UNREADABLE = "the cloud's list of the backup's files could not be read."
NO_PROJECT = "the backup holds no project file."
CHANGED = "a file the cloud sent was not the file the backup names. Restore again."

#: A fetch that failed (``cloud_files.FetchFailed``), in a restore's words.
_FETCH_WORDS = {
    cloud_files.UNREACHABLE: UNREACHABLE,
    cloud_files.REFUSED: REFUSED,
    cloud_files.CHANGED: CHANGED,
    cloud_files.UNREADABLE: UNREADABLE,
}


class RestoreFailed(Exception):
    """A whole copy that could not be staged; its text is the answer."""

    def __init__(self, why: str) -> None:
        from openavc.api.error_messages import not_applied

        super().__init__(not_applied(why))


def _no_room(needed: int, free: int) -> str:
    from openavc.drivers.command_files import describe_size

    return (
        f"this system's disk does not have room for the backup: it needs {describe_size(needed)} "
        f"free and has {describe_size(free)}. Free up disk space, then restore again."
    )


def read_left_out(answer: Any, entries: list[Entry]) -> list[str]:
    """The paths the door's answer names as left out that a project folder
    holds a file at (its scripts and file trees, never a driver or plugin,
    which stay installed whatever a restore holds) and the copy does not
    send. An answer without the list (a cloud from before it) names none."""
    named = answer.get("left_out") if isinstance(answer, dict) else None
    if not isinstance(named, list):
        return []
    sent = {entry.path for entry in entries}
    trees = (project_unit.SCRIPTS_DIR, *project_unit.FILE_TREES)
    return [
        path for path in named
        if isinstance(path, str) and path not in sent and may_hold(path) and path.split("/", 1)[0] in trees
    ]


def read_entries(answer: Any) -> list[Entry]:
    """The door's list, each file one ``Entry``; ``RestoreFailed`` for one
    that is not a list of files, or that holds no project file. A path no
    Export holds is left out, said in the log."""
    kept = []
    for entry in _listed(answer):
        if may_hold(entry.path):
            kept.append(entry)
        else:
            log.warning(f"Cloud restore: left out {entry.path!r}, which no project holds there")
    if not any(entry.path == whole_project.PROJECT_FILE for entry in kept):
        raise RestoreFailed(NO_PROJECT)
    return kept


def _listed(answer: Any) -> list[Entry]:
    """Every file the door's answer lists; ``RestoreFailed`` for an answer
    that is not a list of files."""
    try:
        return cloud_files.entries_in(answer)
    except FetchFailed as e:
        raise RestoreFailed(UNREADABLE) from e


@dataclass
class Staged:
    """A whole copy written into one bundle on disk, its project file, and
    the paths of the files it left out that this system keeps."""

    path: Path
    project_json: dict[str, Any]
    kept: tuple[str, ...] = ()

    def remove(self) -> None:
        self.path.unlink(missing_ok=True)


class WholeRestores:
    """Whole cloud backups restored onto the running project: ``engine``
    replaces it, ``copies`` names the files this system already holds."""

    def __init__(self, engine: Any, copies: WholeCopies, *, links: Links | None = None) -> None:
        self._engine = engine
        self._copies = copies
        self._links = links or Links()

    async def restore(self, request_id: str, payload: dict[str, Any]) -> Answer:
        """Restore the copy a config_push names (``payload``, read): the
        answer record its push answers."""
        staged: Staged | None = None
        # A backup's upload reads the files this replaces: stopped first, its
        # copy finished on the cloud's next pass.
        await self._copies.stop()
        try:
            staged = await self.stage(payload["copy"]["id"])
            project, notes = read_push(staged.project_json)
            outcome, installs = await self._replace(staged, project, notes)
        except (RestoreFailed, PushRefused) as refused:
            return Answer(False, str(refused))
        except Exception as e:
            # A restore that fails anywhere (the drivers, the backup, the
            # swap, the load) was not taken in: the project before it runs.
            return Answer(False, not_applied_answer(e))
        finally:
            if staged is not None:
                staged.remove()
        await take_deploy_logins(self._engine, payload)
        said = push_logins(self._engine, payload, None)
        return restored_answer(request_id, outcome.failed, said, installs)

    async def _replace(self, staged: Staged, project: Any, notes: Any) -> tuple[Any, Any]:
        from openavc.core import project_library, project_replace
        from openavc.drivers.driver_change import announce, holding

        devices = staged.project_json.get("devices") or []
        async with holding(*await asyncio.to_thread(project_library.bundled_driver_ids, staged.path)):
            installs = await project_library.bring_bundle(staged.path, devices, again=AGAIN)
        # Again: a backup may have started an upload while the copy came.
        await self._copies.stop()
        project_file = self._engine.project_path
        prepared = project_replace.keeping(
            project_replace.from_whole_copy(staged.path, project, notes, project_file),
            project_file.parent, staged.kept,
        )
        outcome = await self._engine.replace_with(prepared)
        # Told again once the restored project runs, so the devices each
        # driver lists are its own.
        await announce()
        return outcome, installs

    async def stage(self, copy_id: str) -> Staged:
        """The copy ``copy_id``'s files in one bundle (the module docstring,
        step 1). Raises ``RestoreFailed``."""
        import asyncio

        from openavc.core import project_library

        signer = self._links.signer()
        if signer is None:
            raise RestoreFailed(NO_PAIRING)
        try:
            async with self._links.client(signer) as client:
                door = cloud_files.Door(client, signer, DOING)
                answer = await door.json_at(f"{DOOR}/{copy_id}")
                entries = read_entries(answer)
                kept = await asyncio.to_thread(
                    _kept_here, self._engine.project_path.parent, read_left_out(answer, entries))
                held = await self._copies.held(await self._engine.read_saved_project(with_scripts=True))
                folder = project_library.incoming_folder()
                running = sum(item.size for item in held.values())
                await asyncio.to_thread(_check_room, folder, entries, running, sum(kept.values()))
                path = folder / f"restore-{secrets.token_hex(8)}.zip"
                try:
                    await cloud_files.Bundle(path, door, f"{DOOR}/{copy_id}/files").write(entries, held)
                    return Staged(path, await asyncio.to_thread(_project_json, path), tuple(kept))
                except BaseException:
                    path.unlink(missing_ok=True)
                    raise
        except FetchFailed as failed:
            raise RestoreFailed(_FETCH_WORDS[failed.kind]) from failed


def restored_answer(request_id: str, failed: Any, logins: dict[str, Any], installs: Any) -> Answer:
    """An applied restore's answer: an applied push's, with no copy of the
    project it replaced, and what the bundle's drivers and plugins came to
    (``installed_result``, ``said_installed``)."""
    answer = applied_push_answer(request_id, None, failed, installed_result(logins, installs))
    return said_installed(answer, installs, "the backup")


def installed_result(kept: dict[str, Any], installs: Any) -> dict[str, Any]:
    """``kept`` with what a bundle's drivers and plugins came to listed
    beside it (``installed_drivers``, ``installed_plugins``, ``warnings``),
    masked as the cloud may carry them. Lists past the bound on a result
    (``answer_value``) are left out, the counts kept in the sentence, so what
    ``kept`` carries (a template deploy's ``previous_backup`` among it)
    always reaches the cloud."""
    from openavc.utils.secret_audience import Exit
    from openavc.utils.secret_exits import message_as

    said = message_as(Exit.CLOUD, {key: list(value) for key, value in (
        ("installed_drivers", installs.installed_drivers),
        ("installed_plugins", installs.installed_plugins),
        ("warnings", installs.warnings),
    ) if value})
    listed = {**kept, **said}
    return listed if not said or answer_value(listed)[1] else dict(kept)


def said_installed(answer: Answer, installs: Any, source: str) -> Answer:
    """``answer`` with what was installed from ``source`` ("the backup",
    "the template") said after its sentence, when anything was."""
    from dataclasses import replace

    installed = _installed_words(len(installs.installed_drivers), len(installs.installed_plugins), source)
    return replace(answer, sentence=f"{answer.sentence} {installed}") if installed else answer


def _installed_words(drivers: int, plugins: int, source: str) -> str:
    """"Installed from the backup: 2 drivers and 1 plugin.", or nothing."""
    def count(n: int, word: str) -> str:
        return f"{n} {word}" if n == 1 else f"{n} {word}s"

    parts = [count(n, word) for n, word in ((drivers, "driver"), (plugins, "plugin")) if n]
    return f"Installed from {source}: {' and '.join(parts)}." if parts else ""


def _kept_here(project_folder: Path, left_out: list[str]) -> dict[str, int]:
    """Each of ``left_out`` this system has a file at in ``project_folder``,
    with its size: the files a restore keeps."""
    kept = {}
    for path in left_out:
        source = project_folder / path
        if source.is_file() and not source.is_symlink():
            kept[path] = source.stat().st_size
    return kept


def _check_room(folder: Path, entries: list[Entry], running: int, kept: int = 0) -> None:
    """Refuse a copy the disk holding ``folder`` has no room for: the bundle,
    the copy staged beside the project as the replace writes it (with the
    ``kept`` bytes of this system's files it left out), and the backup the
    replace takes of the running project (``running`` bytes)."""
    folder.mkdir(parents=True, exist_ok=True)
    needed = 2 * sum(entry.size for entry in entries) + kept + running + MARGIN
    free = shutil.disk_usage(folder).free
    if free < needed:
        raise RestoreFailed(_no_room(needed, free))


def _project_json(path: Path) -> dict[str, Any]:
    """The bundle's project file, read as JSON; ``RestoreFailed`` for one
    that is not a project."""
    import json

    with zipfile.ZipFile(path) as zf:
        try:
            data = json.loads(zf.read(whole_project.PROJECT_FILE))
        except ValueError as e:
            raise RestoreFailed(NO_PROJECT) from e
    if not isinstance(data, dict) or not data:
        raise RestoreFailed(NO_PROJECT)
    return data
