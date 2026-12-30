"""The project's revision: the token every change to the project is saved
under, and the read of the project that carries it.

THE revision token is ``_project_revision``: an opaque token, compared for
equality and nothing else (``_init_project_revision`` says why). Each change
mints the next one (``_new_revision``) under ``_reload_lock`` and puts the
one before it back when the change does not run (the change door,
``core/project_changes.py``). A change sent with the revision it was built on
is refused when the project has moved past it (``_check_revision``,
``ProjectRevisionConflictError``), checked under the same lock that mints
the next one; a save sent again because its answer was lost is answered with
what it did (``_resent_outcome``).

THE read a change built elsewhere starts from is ``read_saved_project``: the
project file and the revision it holds, read together under the lock (the
cloud reads the project this way, merges a template into it and pushes the
result back with that revision).

A revision outlasts a restart while the file does not change: each change the
file holds is recorded with the file's fingerprint (``_record_revision``,
``core/project_revision_record``), and a start that saved nothing through a
change door takes the recorded one back when the file still matches it
(``_settle_revision_at_start``). So an edit the Programmer kept across a
restart is saved as it was made, and one made on an earlier revision is
refused as before.

Mixed into Engine through ``ProjectChangesMixin``, which holds the lock.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from dataclasses import dataclass
from typing import Any

from openavc.core import project_revision_record
from openavc.utils.logger import get_logger

log = get_logger(__name__)


class ProjectRevisionConflictError(Exception):
    """A revision-checked save found a newer project revision on the server.

    ``current`` is the revision the project holds now, read under the same
    lock as the check: a client sends the same change again naming it to
    save over the newer project (the Programmer's "save mine over it")."""

    def __init__(self, message: str, current: str | None = None) -> None:
        super().__init__(message)
        self.current = current


@dataclass(frozen=True)
class SavedRead:
    """The project file as JSON and the revision it holds, read together
    (:meth:`ProjectRevisionMixin.read_saved_project`): a change built on the
    read elsewhere is sent back with ``revision`` as its expected revision."""

    project_json: Any
    revision: str
    #: The project's scripts by file name, read under the same lock, when
    #: the read asked for them (a whole cloud backup); None otherwise.
    scripts: dict[str, str] | None = None


@dataclass(frozen=True)
class NamedSave:
    """The save that made the current revision, by the operation id its
    sender gave it, and what it did (the change door's ``ApplyOutcome``)."""

    operation: str
    outcome: Any


class ProjectRevisionMixin:
    """The revision token: minted, checked, and read with the file."""

    def _init_project_revision(self) -> None:
        # The project's revision, as an OPAQUE token — compared for equality
        # and nothing else. It was a counter from 0, which meant every run
        # handed out the same values: a Builder tab left open across a restart
        # held an `If-Match` the new process agreed with, and its first autosave
        # saved over everything anyone had done since, with no 409 and nothing
        # in the log, because as far as the server could tell it WAS a valid
        # save. The random half makes a token from an earlier run unmatchable;
        # the counter half keeps a log line readable ("the 12th save this run").
        # Never parse it or order it. The one token a start takes back is the
        # last run's, and only while the file holds the bytes it was recorded
        # with (_settle_revision_at_start): no save since, so nothing a holder
        # of it could save over.
        self._boot_id: str = secrets.token_hex(4)
        self._revision_counter: int = 0  # saves committed this run
        self._project_revision: str = f"{self._boot_id}-0"
        # The last save that came with an operation id: one slot, in memory,
        # so the same save sent again after its answer was lost is recognised
        # while it is still the current revision (_resent_outcome).
        self._last_named_save: NamedSave | None = None

    async def read_saved_project(self, *, with_scripts: bool = False) -> SavedRead:
        """THE read a change built elsewhere starts from (the cloud reads the
        project, merges a template into it and pushes the result back): the
        project file and the revision it holds, read together under
        ``_reload_lock``. A change takes its revision before its file is
        written (``ProjectChangesMixin._swap_in``), so a read made beside the
        lock could pair the file as it was with the new revision, and a
        change built on it would pass the revision check and replace that
        change. ``with_scripts`` reads the project's scripts under the same
        lock (``SavedRead.scripts``), so a whole cloud backup's list holds the
        scripts the project file names. Raises what the read raises
        (``FileNotFoundError``, a ``ValueError`` for a file that is not JSON)."""
        async with self._reload_lock:
            text = await asyncio.to_thread(self.project_path.read_text, encoding="utf-8")
            scripts = None
            if with_scripts:
                from openavc.core import project_unit, whole_project

                scripts = await asyncio.to_thread(
                    whole_project.read_scripts, self.project_path.parent / project_unit.SCRIPTS_DIR,
                )
            return SavedRead(json.loads(text), self._project_revision, scripts)

    def _check_revision(self, expected_revision: str | None) -> None:
        """Refuse a save made against a revision this run has moved past;
        ``None`` skips the check. Caller holds ``_reload_lock``."""
        if expected_revision is None or expected_revision == self._project_revision:
            return
        if self._revision_counter == 0:
            # Nothing has been saved since this process started, so no
            # other writer can have invalidated the caller's token — it
            # is from an earlier run. "Another session" would send them
            # looking for a colleague who was never there.
            raise ProjectRevisionConflictError(
                "The system restarted since this page loaded the project. "
                "Reload to see the latest changes.",
                current=self._project_revision,
            )
        raise ProjectRevisionConflictError(
            "Project was modified by another session. "
            "Reload to see the latest changes.",
            current=self._project_revision,
        )

    def _resent_outcome(self, operation: str | None) -> Any:
        """What the save named ``operation`` did, when it is the one that
        made the current revision; ``None`` otherwise. Once anything else has
        moved the revision, the resend is checked as any other save is: an
        answer of "saved" with the newer revision would let its sender save
        over that change without seeing it. Caller holds ``_reload_lock``."""
        last = self._last_named_save
        current = (operation, self._project_revision)
        if last is None or (last.operation, last.outcome.revision) != current:
            return None
        log.info("A save sent again after its answer was lost was already applied")
        return last.outcome

    def _new_revision(self) -> str:
        """Mint the next revision token: this run's id plus a save count."""
        self._revision_counter += 1
        return f"{self._boot_id}-{self._revision_counter}"

    async def _file_holds_change(self) -> None:
        """The project file holds what runs now, written by the change or
        loaded from it: the next timed backup is due, and the revision is
        recorded with the file. Never raises."""
        self._dirty_since_backup = True
        await self._record_revision()

    async def _record_revision(self) -> None:
        """Record the running revision as the one the project file holds, once
        the file holds the change (``core/project_revision_record``). Logged,
        never raised: without a record, the next start mints a new revision."""
        try:
            await asyncio.to_thread(project_revision_record.write, self.project_path, self._project_revision)
        except Exception:
            log.warning("Could not record the project's revision; the next start begins a new one", exc_info=True)

    async def _settle_revision_at_start(self) -> None:
        """Once a start has made its own saves: take back the revision the
        last run recorded when the file still holds the bytes it was recorded
        with, and nothing has been saved through a change door this run;
        otherwise record the one the start runs on."""
        if self._revision_counter == 0:
            try:
                kept = await asyncio.to_thread(project_revision_record.read, self.project_path)
            except Exception:
                log.warning("Could not read the project's recorded revision", exc_info=True)
                kept = None
            if kept is not None:
                self._project_revision = kept
                return
        await self._record_revision()
