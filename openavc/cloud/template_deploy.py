"""
OpenAVC Cloud: THE system's half of a template deployed with its files, and
of the rollback that puts back the backup one took.

A deploy that brings files comes as a config_push carrying the project to run
(``project_json``: the template's, or the template's programming merged into
this system's own project when the cloud merged it) and ``template_files``
naming the deploy, sent only to a system with template files. In order:

1. ``stage``: a backup's upload under way stopped (it reads the files the
   deploy replaces); the deploy's list read from the cloud's template door
   (``GET <cloud>/api/v1/templates/system/deploys/<id>``, signed as this
   system), which names the files the deploy brings: the cloud chose them by
   what the deploy replaces (every file for a full replace; for an update of
   the template's content, its scripts, images and audio, custom controls and
   themes, never a driver or plugin). Each is written, with the pushed
   project file, into one bundle laid out as an Export lays it out, in the
   library's incoming folder on the data disk: a file this system already
   holds with the same SHA-256 copied from here, every other fetched
   (``.../deploys/<id>/files/<sha256>``) and checked against its size and
   hash as it is written (``cloud_files``). A path no Export holds is left
   out. A disk without room for the bundle twice and the backup of the
   running project refuses the deploy before anything is fetched.
2. ``deploy``: the pushed project read as any push's is (``pushed_project``),
   before anything is fetched; the bundle's drivers and plugins brought in
   (``project_library.bring_bundle``, their ids held); the project replaced
   by it (``project_replace.from_template_deploy`` through
   ``Engine.replace_with``, the revision the push was built on checked
   first): each file the deploy brings written in place of this system's own
   at that path, every other file of this system's kept
   (``project_replace.keeping``), its saved values and its stamp kept, and
   the push's backup ("Before cloud config push") taken first. The logins the
   push carries are filed as any push's are.

The answer is an applied push's with no copy of the project it replaced, and
what the bundle's drivers and plugins came to, as a whole restore answers
(``whole_restore.installed_result``, ``said_installed``); it names the backup
the replace took (``previous_backup``, as ``backup_manager.backup_id`` names it), which the
cloud's Rollback sends back as ``restore_backup`` (``put_back``): that backup
restored with its files as the system's Backups page restores one. Anything
that stops either answers not applied, the previous project still running.
The bundle is removed whatever happens.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openavc.cloud import cloud_files
from openavc.cloud.answer import Answer, applied_push_answer
from openavc.cloud.backup_logins_answer import push_logins, take_deploy_logins
from openavc.cloud.cloud_files import Entry, FetchFailed, may_hold
from openavc.cloud.pushed_project import PushRefused, not_applied_answer, read_push
from openavc.cloud.whole_copy import Links, WholeCopies
from openavc.cloud.whole_restore import installed_result, said_installed
from openavc.core import project_unit, whole_project
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The cloud's door for a deploy's files, below its address.
DOOR = "/api/v1/templates/system/deploys"

#: How the fetches are logged.
DOING = "Cloud template deploy"

#: What a plugin's warning says to do to try it once more.
AGAIN = "deploy the template again"

#: Room kept free on the disk beyond what the deploy writes.
MARGIN = 64 * 1024 * 1024

#: Why a deploy was not applied (``api/error_messages.not_applied``'s why).
NO_PAIRING = "this system holds no pairing, so it could not fetch the template's files."
UNREACHABLE = (
    "this system could not fetch the template's files from the cloud. Check its internet "
    "connection, then deploy again."
)
REFUSED = "the cloud would not send this system the template's files. The Programmer's Log has the reason."
UNREADABLE = "the cloud's list of the template's files could not be read."
CHANGED = "a file the cloud sent was not the file the template names. Deploy again."

#: Why a rollback put nothing back.
NO_BACKUP = (
    "this system no longer has the backup it took before the deploy, so nothing was put back. "
    "Its Backups page lists the backups it still has."
)
BACKUP_UNREADABLE = "the backup this system took before the deploy could not be read, so nothing was put back."

_FETCH_WORDS = {
    cloud_files.UNREACHABLE: UNREACHABLE,
    cloud_files.REFUSED: REFUSED,
    cloud_files.CHANGED: CHANGED,
    cloud_files.UNREADABLE: UNREADABLE,
}

#: The folders a deploy may write a file of this system's in place of: the
#: project's own files. Drivers and plugins are installed, never swapped.
OWN_FOLDERS = (project_unit.SCRIPTS_DIR, *project_unit.FILE_TREES)


class DeployFailed(Exception):
    """A deploy that could not be staged; its text is the answer."""

    def __init__(self, why: str) -> None:
        from openavc.api.error_messages import not_applied

        super().__init__(not_applied(why))


def _no_room(needed: int, free: int) -> str:
    from openavc.drivers.command_files import describe_size

    return (
        f"this system's disk does not have room for the template's files: it needs "
        f"{describe_size(needed)} free and has {describe_size(free)}. Free up disk space, then deploy again."
    )


def read_entries(answer: Any) -> list[Entry]:
    """The files the door's list names that a project holds beside its
    project file; one at a path no Export holds is left out, said in the log.
    ``DeployFailed`` for an answer that is not a list of files."""
    try:
        listed = cloud_files.entries_in(answer)
    except FetchFailed as e:
        raise DeployFailed(UNREADABLE) from e
    kept = []
    for entry in listed:
        if entry.path != whole_project.PROJECT_FILE and may_hold(entry.path):
            kept.append(entry)
        else:
            log.warning(f"Cloud template deploy: left out {entry.path!r}, which no project holds there")
    return kept


@dataclass
class Staged:
    """The deploy's files written into one bundle on disk."""

    path: Path

    def remove(self) -> None:
        self.path.unlink(missing_ok=True)


class TemplateDeploys:
    """Templates deployed with their files onto the running project:
    ``engine`` replaces it, ``copies`` names the files this system already
    holds."""

    def __init__(self, engine: Any, copies: WholeCopies, *, links: Links | None = None) -> None:
        self._engine = engine
        self._copies = copies
        self._links = links or Links()

    async def deploy(self, request_id: str, payload: dict[str, Any]) -> Answer:
        """Apply the deploy a config_push names (``payload``, read): the
        answer record its push answers."""
        staged: Staged | None = None
        # A backup's upload reads the files this replaces: stopped first, its
        # copy finished on the cloud's next pass.
        await self._copies.stop()
        try:
            project, notes = read_push(payload["project_json"])
            staged = await self.stage(payload["template_files"]["id"], payload["project_json"])
            outcome, installs, taken = await self._replace(staged, project, notes, payload)
        except (DeployFailed, PushRefused) as refused:
            return Answer(False, str(refused))
        except Exception as e:
            # A deploy that fails anywhere (the drivers, the backup, the swap,
            # the load) was not taken in: the project before it runs.
            return Answer(False, not_applied_answer(e))
        finally:
            if staged is not None:
                staged.remove()
        await take_deploy_logins(self._engine, payload)
        said = self._naming(push_logins(self._engine, payload, None), taken)
        answer = applied_push_answer(request_id, None, outcome.failed, installed_result(said, installs))
        return said_installed(answer, installs, "the template")

    async def _replace(self, staged: Staged, project: Any, notes: Any, payload: dict[str, Any]) -> tuple[Any, Any, Path | None]:
        from openavc.core import project_library, project_replace
        from openavc.drivers.driver_change import announce, holding

        devices = payload["project_json"].get("devices") or []
        async with holding(*await asyncio.to_thread(project_library.bundled_driver_ids, staged.path)):
            installs = await project_library.bring_bundle(staged.path, devices, again=AGAIN)
        # Again: a backup may have started an upload while the files came.
        await self._copies.stop()
        project_file = self._engine.project_path
        own = await asyncio.to_thread(own_files, project_file.parent)
        prepared = project_replace.keeping(
            project_replace.from_template_deploy(staged.path, project, notes, project_file),
            project_file.parent, own,
        )
        outcome = await self._engine.replace_with(prepared, expected_revision=payload["expected_revision"])
        # Told again once the deployed project runs, so the devices each
        # driver lists are its own.
        await announce()
        return outcome, installs, prepared.taken

    async def stage(self, deploy_id: str, project_json: dict[str, Any]) -> Staged:
        """The deploy ``deploy_id``'s files, and the pushed project file, in
        one bundle (the module docstring, step 1). Raises ``DeployFailed``."""
        from openavc.core import project_library

        signer = self._links.signer()
        if signer is None:
            raise DeployFailed(NO_PAIRING)
        try:
            async with self._links.client(signer) as client:
                door = cloud_files.Door(client, signer, DOING)
                entries = read_entries(await door.json_at(f"{DOOR}/{deploy_id}"))
                held = await self._copies.held(await self._engine.read_saved_project(with_scripts=True))
                folder = project_library.incoming_folder()
                running = sum(item.size for item in held.values())
                await asyncio.to_thread(_check_room, folder, entries, running)
                path = folder / f"deploy-{secrets.token_hex(8)}.zip"
                project = json.dumps(project_json).encode("utf-8")
                try:
                    await cloud_files.Bundle(path, door, f"{DOOR}/{deploy_id}/files").write(
                        entries, held, first={whole_project.PROJECT_FILE: project})
                    return Staged(path)
                except BaseException:
                    path.unlink(missing_ok=True)
                    raise
        except FetchFailed as failed:
            raise DeployFailed(_FETCH_WORDS[failed.kind]) from failed

    def _naming(self, said: dict[str, Any], taken: Path | None) -> dict[str, Any]:
        """``said`` naming the backup a replace took (``previous_backup``),
        which a rollback puts back, when it took one."""
        if taken is not None:
            from openavc.core.backup_manager import backup_id

            said["previous_backup"] = backup_id(self._engine.project_path.parent, taken)
        return said

    async def put_back(self, request_id: str, payload: dict[str, Any]) -> Answer:
        """A rollback of a deploy that brought files (``restore_backup``):
        the backup it took restored, files and all, as the Backups page
        restores one, after a backup of the project it replaces, which the
        answer names in turn, so the rollback can itself be rolled back."""
        from openavc.api.error_messages import not_applied
        from openavc.core import backup_manager, project_replace

        try:
            backup = backup_manager.named_backup(self._engine.project_path.parent, payload["restore_backup"])
            prepared = project_replace.from_backup(backup)
        except backup_manager.NotABackup:
            return Answer(False, not_applied(NO_BACKUP))
        except backup_manager.BackupUnreadable:
            return Answer(False, not_applied(BACKUP_UNREADABLE))
        except Exception as e:
            return Answer(False, not_applied_answer(e))
        await self._copies.stop()
        try:
            outcome = await self._engine.replace_with(prepared)
        except Exception as e:
            return Answer(False, not_applied_answer(e))
        said = self._naming(push_logins(self._engine, payload, None), prepared.taken)
        return applied_push_answer(request_id, None, outcome.failed, said)


def own_files(project_folder: Path) -> tuple[str, ...]:
    """Every file of this system's own in the project's folders a deploy may
    write in place of (its scripts and file trees), by its path in an
    Export's layout: the files a deploy keeps where it brings none."""
    roots = [project_folder / folder for folder in OWN_FOLDERS]
    found = (path for root in roots if root.is_dir() for path in sorted(root.rglob("*")))
    return tuple(p.relative_to(project_folder).as_posix() for p in found if p.is_file() and not p.is_symlink())


def _check_room(folder: Path, entries: list[Entry], running: int) -> None:
    """Refuse a deploy the disk holding ``folder`` has no room for: the
    bundle, the files staged beside the project as the replace writes them,
    and the backup the replace takes of the running project (``running``
    bytes), which the files it keeps are part of."""
    folder.mkdir(parents=True, exist_ok=True)
    needed = 2 * sum(entry.size for entry in entries) + 2 * running + MARGIN
    free = shutil.disk_usage(folder).free
    if free < needed:
        raise DeployFailed(_no_room(needed, free))
