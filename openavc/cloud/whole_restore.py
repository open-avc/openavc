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

import hashlib
import secrets
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from openavc.cloud.answer import Answer, applied_push_answer
from openavc.cloud.backup_logins_answer import push_logins, take_deploy_logins
from openavc.cloud.pushed_project import PushRefused, not_applied_answer, read_push
from openavc.cloud.whole_copy import DOOR, Links, Signer, WholeCopies
from openavc.core import project_unit, whole_project
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The folders a whole copy carries its files in, beside its project file.
FOLDERS = (
    project_unit.SCRIPTS_DIR, *project_unit.FILE_TREES, whole_project.DRIVERS_DIR, whole_project.PLUGINS_DIR,
)

#: What a plugin's warning says to do to try it once more.
AGAIN = "restore the backup again"

#: Room kept free on the disk beyond what the restore writes.
MARGIN = 64 * 1024 * 1024

#: Bytes read and written at a time.
BLOCK = 1024 * 1024

#: Tries for a request the cloud did not answer, before any of a file arrives.
ATTEMPTS = 3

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


@dataclass(frozen=True)
class Entry:
    """One file of the copy as the cloud's list names it."""

    path: str
    size: int
    sha256: str


def may_hold(path: str) -> bool:
    """Whether a whole copy may hold a file at ``path``: its project file, or
    a file in one of the folders an Export carries, written plainly (no
    empty, ``.`` or ``..`` part, no backslash or drive)."""
    if path == whole_project.PROJECT_FILE:
        return True
    parts = path.split("/")
    return (
        len(parts) >= 2 and parts[0] in FOLDERS and "\\" not in path and ":" not in path
        and all(part not in ("", ".", "..") for part in parts)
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
        return [Entry(str(f["path"]), int(f["size"]), str(f["sha256"])) for f in answer["files"]]
    except (KeyError, TypeError, ValueError) as e:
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
        async with holding(*project_library.bundled_driver_ids(staged.path)):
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
        async with self._links.client(signer) as client:
            answer = await self._get_json(client, signer, f"{DOOR}/{copy_id}")
            entries = read_entries(answer)
            kept = await asyncio.to_thread(_kept_here, self._engine.project_path.parent, read_left_out(answer, entries))
            held = await self._copies.held(await self._engine.read_saved_project(with_scripts=True))
            folder = project_library.incoming_folder()
            running = sum(item.size for item in held.values())
            await asyncio.to_thread(_check_room, folder, entries, running, sum(kept.values()))
            path = folder / f"restore-{secrets.token_hex(8)}.zip"
            try:
                await _Bundle(path, client, signer, copy_id).write(entries, held)
                return Staged(path, await asyncio.to_thread(_project_json, path), tuple(kept))
            except BaseException:
                path.unlink(missing_ok=True)
                raise

    async def _get_json(self, client: httpx.AsyncClient, signer: Signer, path: str) -> Any:
        response = await _send(client, signer, path)
        try:
            return response.json()
        except ValueError as e:
            raise RestoreFailed(UNREADABLE) from e


def restored_answer(request_id: str, failed: Any, logins: dict[str, Any], installs: Any) -> Answer:
    """An applied restore's answer: an applied push's, with no copy of the
    project it replaced, and what the bundle's drivers and plugins came to,
    in the sentence and listed in the result (``installed_drivers``,
    ``installed_plugins``, ``warnings``), masked as the cloud may carry
    them."""
    from dataclasses import replace

    from openavc.utils.secret_audience import Exit
    from openavc.utils.secret_exits import message_as

    said = message_as(Exit.CLOUD, {key: list(value) for key, value in (
        ("installed_drivers", installs.installed_drivers),
        ("installed_plugins", installs.installed_plugins),
        ("warnings", installs.warnings),
    ) if value})
    answer = applied_push_answer(request_id, None, failed, {**logins, **said})
    installed = _installed_words(len(installs.installed_drivers), len(installs.installed_plugins))
    return replace(answer, sentence=f"{answer.sentence} {installed}") if installed else answer


def _installed_words(drivers: int, plugins: int) -> str:
    """"Installed from the backup: 2 drivers and 1 plugin.", or nothing."""
    def count(n: int, word: str) -> str:
        return f"{n} {word}" if n == 1 else f"{n} {word}s"

    parts = [count(n, word) for n, word in ((drivers, "driver"), (plugins, "plugin")) if n]
    return f"Installed from the backup: {' and '.join(parts)}." if parts else ""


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


async def _send(client: httpx.AsyncClient, signer: Signer, path: str, *, stream: bool = False) -> httpx.Response:
    """A signed GET of ``path`` below the cloud's address, tried again when
    the cloud does not answer; the response, open when ``stream``.
    ``RestoreFailed`` for one that never comes or is not 200."""
    import asyncio

    from openavc.api.ai_proxy import SystemSignature

    request = client.build_request("GET", signer.url(path))
    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = await client.send(request, auth=SystemSignature(signer.system_id, signer.key), stream=stream)
            break
        except httpx.TransportError as e:
            if attempt == ATTEMPTS:
                log.warning(f"Cloud restore: no answer from the cloud for {path}: {e!r}")
                raise RestoreFailed(UNREACHABLE) from e
            await asyncio.sleep(attempt)
    if response.status_code != 200:
        await response.aclose()
        log.warning(f"Cloud restore: the cloud answered {response.status_code} for {path}")
        raise RestoreFailed(REFUSED)
    return response


class _Bundle:
    """The bundle a whole copy is written into, a file at a time."""

    def __init__(self, path: Path, client: httpx.AsyncClient, signer: Signer, copy_id: str) -> None:
        self._path = path
        self._client = client
        self._signer = signer
        self._copy_id = copy_id

    async def write(self, entries: list[Entry], held: dict[str, Any]) -> None:
        """Each of ``entries`` into the bundle: from ``held`` (this system's
        files by SHA-256) when it is there, fetched otherwise."""
        import asyncio

        zf = await asyncio.to_thread(zipfile.ZipFile, self._path, "w", zipfile.ZIP_STORED, True)
        try:
            for entry in entries:
                mine = held.get(entry.sha256)
                if mine is not None:
                    await asyncio.to_thread(mine.member.write_into, zf, entry.path)
                else:
                    await self._fetch_into(zf, entry)
        finally:
            await asyncio.to_thread(zf.close)

    async def _fetch_into(self, zf: zipfile.ZipFile, entry: Entry) -> None:
        import asyncio

        response = await _send(self._client, self._signer, f"{DOOR}/{self._copy_id}/files/{entry.sha256}", stream=True)
        digest, count = hashlib.sha256(), 0
        info = zipfile.ZipInfo(entry.path)
        try:
            out = await asyncio.to_thread(zf.open, info, "w", force_zip64=entry.size >= 2**31)
            try:
                async for block in response.aiter_bytes(BLOCK):
                    digest.update(block)
                    count += len(block)
                    if count > entry.size:
                        break
                    await asyncio.to_thread(out.write, block)
            finally:
                await asyncio.to_thread(out.close)
        except httpx.TransportError as e:
            log.warning(f"Cloud restore: {entry.path!r} stopped arriving before its end: {e!r}")
            raise RestoreFailed(UNREACHABLE) from e
        finally:
            await response.aclose()
        if (count, digest.hexdigest()) != (entry.size, entry.sha256):
            log.warning(f"Cloud restore: {entry.path!r} arrived as {count} bytes that are not the file named")
            raise RestoreFailed(CHANGED)
