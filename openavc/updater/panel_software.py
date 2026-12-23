"""Panel software updates, staged by this server for a device supervisor.

On appliance hardware a device supervisor starts this server, keeps it
running and shows the panel. Integrators know it as the panel software. A
newer copy replaces it the way any installed app is replaced, and the
supervisor does that itself: this module only puts the new file where the
supervisor said to and, when asked, writes the request that tells it to
install. The supervisor decides WHETHER a file is fit (its own name, its own
signing key, strictly newer); this server decides WHEN to ask.

THE DECLARATION (``panel_software_declaration``) names every file used here.
None means no supervisor, and then nothing here says anything anywhere: no
state key, no log line.

THE ORDER, which the supervisor relies on. Any old request is removed first,
the download lands beside the update file and is renamed over it only once
its SHA-256 matches, and the request (``sha256=<lowercase hex>``) is written
last. The supervisor refuses a request whose file is missing or different,
so any other order is a recorded refusal.

WHEN TO ASK. A requested install runs once nobody has touched the panel for
the supervisor's idle window. A presentation generates no touches either, so
while the project's "Stay bright while" key reads on, the request is held
back here, and taken away again if the key comes on before the install
starts. With no key set, the idle window is the only guard.

NOTHING HERE CAN BE UNDONE. There is no rollback for panel software, so this
never stages a version at or below the installed one, never asks again for an
install the supervisor refused, and never stages while OpenAVC is applying its
own update. Backups never include any of these files: ``create_backup``
collects named files and trees, never the whole data directory, so a restore
cannot bring back a stale request.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from openavc.core.runtime_services import OFF as _OFF
from openavc.core.supervision import RETRYING, RUNNING, Listener, stopped_until_restart
from openavc.updater.panel_software_check import PanelSoftwareCheck
from openavc.updater.panel_software_declaration import (
    HEX64, PARTIAL_SUFFIX, Declaration, DeclarationError, one_line, positive_int, read_declaration, signer_set,
)
from openavc.updater.panel_software_offer import Offer, OfferFailed
from urllib.parse import urlparse

from openavc.utils.background import in_background
from openavc.utils.fileio import atomic_write_text, replace_durably

log = logging.getLogger(__name__)

# The supervisor's folder, relative to the data directory. The only name this
# module knows; everything else comes from the declaration in it.
SUPERVISOR_DIR = "supervisor"

# This server's own note of what it staged. Beside the supervisor's folder,
# not in it: that folder is the supervisor's.
RECORD_NAME = "panel-software-staged.json"

STATE_PREFIX = "system.panel_software."
STATE_FIELDS = (
    "version",
    "version_code",
    "last_result",
    "last_result_version",
    "last_result_message",
    "last_result_at",
    "pending_version",
    "pending_version_code",
    "pending_install",
    "install_idle_seconds",
    "available_version",
    "available_version_code",
    "check_error",
)

# What `install` may ask for. At the panel: staged, and somebody standing at
# it starts the install. When idle: the request is written, and the panel
# installs it once nobody has touched it for its idle window.
INSTALL_AT_PANEL = "at_panel"
INSTALL_WHEN_IDLE = "when_idle"
INSTALL_MODES = (INSTALL_AT_PANEL, INSTALL_WHEN_IDLE)

# `pending_install` when a requested update is waiting for the space to be
# free; the other values are the install modes above, or "" for nothing.
PENDING_HELD = "held"

POLL_SECONDS = 15.0
# The service record's reason after a refresh that failed.
STOPPED_ON_AN_ERROR = "Panel software updates stopped on an error. The server log has the details."
# Far above any panel software build and far below anything that could fill
# a panel's storage by accident.
MAX_UPDATE_BYTES = 256 * 1024 * 1024
MIN_FREE_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class StageOutcome:
    success: bool
    message: str
    # Empty on success; otherwise a stable word the cloud can match on.
    code: str = ""


NO_PANEL_SOFTWARE = StageOutcome(
    False, "This system has no panel software that can be updated remotely.", "no_panel_software"
)


def _partial(update_file: Path) -> Path:
    """Where a download is written until its hash matches."""
    return update_file.with_name(update_file.name + PARTIAL_SUFFIX)


def panel_software_summary(state) -> dict[str, str] | None:
    """The panel software's version and any update waiting for it, read from
    the state this module publishes; None where there is no panel software."""
    version = state.get(STATE_PREFIX + "version") if state is not None else None
    if not version:
        return None
    return {
        "version": str(version),
        "pending_version": str(state.get(STATE_PREFIX + "pending_version") or ""),
    }


@dataclass
class _Record:
    """What this server staged, and whether it has asked for the install."""

    sha256: str
    version: str
    version_code: int
    install: str
    size: int
    mtime_ns: int
    staged_at: str
    requested: bool = False

    @classmethod
    def from_dict(cls, data: Any) -> "_Record | None":
        if not isinstance(data, dict):
            return None
        try:
            record = cls(
                sha256=str(data["sha256"]),
                version=one_line(data.get("version")),
                version_code=int(data["version_code"]),
                install=str(data["install"]),
                size=int(data["size"]),
                mtime_ns=int(data["mtime_ns"]),
                staged_at=one_line(data.get("staged_at")),
                requested=bool(data.get("requested", False)),
            )
        except (KeyError, TypeError, ValueError):
            return None
        if not HEX64.fullmatch(record.sha256) or record.install not in INSTALL_MODES:
            return None
        return record


def _pending_install(record: _Record | None, held: bool) -> str:
    if record is None:
        return ""
    if record.install == INSTALL_WHEN_IDLE and held:
        return PENDING_HELD
    return record.install


def _state_values(decl: Declaration, record: _Record | None, held: bool) -> dict[str, Any]:
    """What is published, by field (STATE_FIELDS)."""
    return {
        "version": decl.version,
        "version_code": decl.version_code,
        "last_result": decl.last_result,
        "last_result_version": decl.last_result_version,
        "last_result_message": decl.last_result_message,
        "last_result_at": decl.last_result_at,
        "pending_version": record.version if record else "",
        "pending_version_code": record.version_code if record else None,
        "pending_install": _pending_install(record, held),
        "install_idle_seconds": decl.idle_seconds,
    }


def _write_atomic(path: Path, content: str) -> None:
    atomic_write_text(path, content, 0o644)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _label(version: str, version_code: int) -> str:
    return version or f"build {version_code}"


def _invalid(message: str) -> StageOutcome:
    return StageOutcome(False, message, "invalid_request")


def _signers_differ(wanted: frozenset[str], declared: frozenset[str]) -> bool:
    """Both sides name a signer and they are not the same one. Where either
    names none, the supervisor's own check of the file decides."""
    if not (wanted and declared):
        return False
    return wanted != declared


@dataclass(frozen=True)
class _Request:
    """An update as the cloud sent it (``stage``'s arguments), and how each
    part reads once checked."""

    update_url: Any
    checksum_sha256: Any
    target_version: Any
    target_version_code: Any
    signer_sha256: Any
    install: Any

    @property
    def url(self) -> str:
        return self.update_url if isinstance(self.update_url, str) else ""

    @property
    def sha256(self) -> str:
        sha = self.checksum_sha256
        return sha.strip().lower() if isinstance(sha, str) else ""

    @property
    def version_code(self) -> int | None:
        return positive_int(self.target_version_code)

    @property
    def version(self) -> str:
        return one_line(self.target_version)[:64]

    @property
    def label(self) -> str:
        return _label(self.version, self.version_code)

    @property
    def mode(self) -> str:
        return INSTALL_AT_PANEL if self.install is None else self.install

    @property
    def signers(self) -> frozenset[str]:
        return signer_set(self.signer_sha256) if self.signer_sha256 else frozenset()

    def refusal(self) -> StageOutcome | None:
        """Why this update cannot be staged on any panel, or None."""
        scheme = urlparse(self.url).scheme
        if scheme != "https":
            return _invalid(f"Refusing a download address that is not HTTPS ({scheme or 'none'}).")
        if not HEX64.fullmatch(self.sha256):
            return _invalid("The update has no valid SHA-256 checksum, so nothing was staged.")
        if self.version_code is None:
            return _invalid("The update has no valid version code, so nothing was staged.")
        if self.mode not in INSTALL_MODES:
            return _invalid(f"Unknown install choice {self.install!r}.")
        if self.signer_sha256 and not self.signers:
            return _invalid("The update's signer is not a valid SHA-256 value.")
        return None

    def refusal_for(self, decl: Declaration) -> StageOutcome | None:
        """Why the panel software ``decl`` describes cannot take this update, or None."""
        if self.version_code <= decl.version_code:
            return StageOutcome(
                False,
                f"This panel already has panel software {_label(decl.version, decl.version_code)}, "
                f"which is the same as {self.label} or newer.",
                "not_newer",
            )
        if _signers_differ(self.signers, decl.signers):
            return StageOutcome(
                False,
                f"Panel software {self.label} is not signed with this panel's key, so nothing was staged.",
                "wrong_signer",
            )
        return None


@dataclass(frozen=True)
class _Destination:
    """Where the declaration puts an update, and the file that asks for its install."""

    declaration: Declaration
    update_file: Path
    request_file: Path


async def _verify_download(request: _Request, partial: Path) -> StageOutcome | None:
    """Check a finished download against its checksum. On a refusal it is deleted."""
    try:
        actual = await asyncio.to_thread(_sha256_file, partial)
    except OSError as e:
        _remove(partial)
        return StageOutcome(False, f"The downloaded file could not be read: {e}", "download_failed")
    if actual != request.sha256:
        _remove(partial)
        log.warning("Panel software: %s did not match its checksum; deleted", request.label)
        return StageOutcome(
            False,
            f"The download of panel software {request.label} did not match its checksum, "
            "so it was deleted and nothing was staged.",
            "checksum_mismatch",
        )
    return None


class PanelSoftwareUpdates:
    """Publishes the panel software's state and stages its updates.

    ``update_manager`` provides the download (``download_to``) and says when
    OpenAVC is applying its own update (``update_in_progress``).
    ``display_settings`` returns the project's display settings, read each time
    because a project can change under it.
    """

    def __init__(
        self,
        state,
        update_manager,
        *,
        data_dir: Path | None = None,
        display_settings: Callable[[], Any] | None = None,
        poll_seconds: float = POLL_SECONDS,
        tell: Listener | None = None,
    ) -> None:
        if data_dir is None:
            from openavc.system_config import get_system_config

            data_dir = get_system_config().data_dir
        self._state = state
        self._updates = update_manager
        self._data_dir = Path(data_dir)
        self._folder = self._data_dir / SUPERVISOR_DIR
        self._record_path = self._data_dir / RECORD_NAME
        self._display = display_settings or (lambda: None)
        self._poll_seconds = poll_seconds
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._hold_key = ""
        self._hold_sub: str | None = None
        self._published = False
        # Who hears how panel software updates are (their service record,
        # core/runtime_services.py): running while the device supervisor
        # declares itself, off while it does not, retrying after a refresh
        # that failed. ``_declared`` is what the last refresh read.
        self._tell = tell
        self._declared = False
        self._warned: str | None = None
        self._refresh_fault: str | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._found = PanelSoftwareCheck(
            self._data_dir, on_panel=self._on_panel, install=self._install, refresh=self._safe_refresh,
        )

    # ---- lifecycle ------------------------------------------------------

    async def start(self) -> None:
        if _firmware_host() is not None:
            self._say(_OFF)
            return
        self._loop = asyncio.get_running_loop()
        self._remove_leftover_partial()
        self._safe_refresh()
        if self._task is None or self._task.done():
            self._task = in_background(
                self._poll_loop(), log, "Panel software: the poll stopped",
                then=stopped_until_restart(self._say),
            )

    async def stop(self) -> None:
        await self._found.stop()
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._set_hold_subscription("")

    async def _poll_loop(self) -> None:
        while True:
            await asyncio.sleep(self._poll_seconds)
            self._safe_refresh()

    def _safe_refresh(self) -> None:
        try:
            self.refresh()
        except Exception as e:
            # Once per distinct fault: the poll repeats every few seconds.
            if self._refresh_fault != repr(e):
                self._refresh_fault = repr(e)
                log.exception("Panel software: refresh failed")
            self._say(RETRYING, STOPPED_ON_AN_ERROR)
        else:
            self._refresh_fault = None
            self._say(RUNNING if self._declared else _OFF)

    def _say(self, state: str, reason: str = "") -> None:
        if self._tell is not None:
            self._tell(state, reason)

    # ---- what is installed and what is waiting --------------------------

    def refresh(self) -> None:
        """Read the declaration, settle what this server staged, ask for or
        hold back the install, and publish the result as state.

        Does nothing while an update is being staged: staging publishes
        what it did itself, under the same lock."""
        if self._lock.locked():
            return
        decl = self._declaration()
        self._set_hold_subscription(self._current_hold_key() if decl is not None else "")
        record = self._read_record()
        held = False
        if record is not None:
            if decl is None:
                self._drop_record()
                record = None
            else:
                record, held = self._settle(decl, record)
        self._publish(decl, record, held)

    def _declaration(self) -> Declaration | None:
        try:
            decl = read_declaration(self._folder)
        except DeclarationError as e:
            if self._warned != str(e):
                self._warned = str(e)
                log.warning("Panel software: its declaration %s, so it is not shown or updated", e)
            return None
        self._warned = None
        return decl

    def _settle(self, decl: Declaration, record: _Record) -> tuple[_Record | None, bool]:
        """What is left of ``record`` now, and whether its install is held back."""
        targets = decl.targets(self._folder)
        if targets is None or self._spent(decl, record, targets[0]):
            self._drop_record()
            return None, False
        request_file = targets[1]
        requested_now = request_file.exists()
        if record.install != INSTALL_WHEN_IDLE:
            # Somebody at the panel starts this one, so nothing here asks.
            if requested_now:
                _remove(request_file)
            return record, False
        return self._settle_when_idle(record, request_file, requested_now)

    def _spent(self, decl: Declaration, record: _Record, update_file: Path) -> bool:
        """Whether the file this server staged is no longer waiting."""
        if not self._intact(update_file, record):
            # Installed (the supervisor deletes the file it installed from),
            # replaced by somebody else, or removed by hand.
            return True
        # Installed: the supervisor deletes the spent file at its next start.
        return decl.version_code >= record.version_code

    def _settle_when_idle(
        self, record: _Record, request_file: Path, requested_now: bool
    ) -> tuple[_Record | None, bool]:
        if record.requested and not requested_now:
            # The supervisor took the request away: it refused the file or the
            # install failed, and its declaration says which. Not asked again.
            self._drop_record()
            return None, False
        held = self._hold_engaged()
        if held:
            self._hold_back(record, request_file, requested_now)
        elif not (requested_now and record.requested):
            self._ask_for_install(record, request_file)
        return record, held

    def _hold_back(self, record: _Record, request_file: Path, requested_now: bool) -> None:
        if requested_now:
            _remove(request_file)
        if record.requested:
            record.requested = False
            self._write_record(record)

    def _ask_for_install(self, record: _Record, request_file: Path) -> None:
        _write_atomic(request_file, f"sha256={record.sha256}\n")
        record.requested = True
        self._write_record(record)

    def _publish(self, decl: Declaration | None, record: _Record | None, held: bool) -> None:
        self._declared = decl is not None
        if self._state is None:
            return
        if decl is None:
            self._unpublish()
            return
        values = {**_state_values(decl, record, held), **self._found.state_values(decl, record)}
        self._state.set_batch({STATE_PREFIX + k: v for k, v in values.items()}, source="system")
        self._published = True

    def _unpublish(self) -> None:
        if not self._published:
            return
        for field in STATE_FIELDS:
            self._state.delete(STATE_PREFIX + field, source="system")
        self._published = False

    # ---- looking for an update ------------------------------------------

    async def check(self) -> str:
        """Look for newer panel software (``PanelSoftwareCheck.look``): the
        version an Install would install, "" for none."""
        return await self._found.look()

    def _on_panel(self) -> tuple[Declaration | None, _Record | None]:
        """The panel software this server may update, and what it staged for it."""
        decl = self._declaration() if _firmware_host() is None else None
        return decl, self._read_record() if decl is not None else None

    async def install_available(self) -> StageOutcome:
        """Put the release offered now on this panel, to install once nobody
        is using it. Asks for it again, since a download link lasts an hour."""
        if _firmware_host() is None and self._declaration() is None:
            return NO_PANEL_SOFTWARE
        try:
            offer = await self._found.ask()
        except OfferFailed as e:
            return StageOutcome(False, str(e), "offer_failed")
        if offer is None:
            self._safe_refresh()
            return StageOutcome(False, "There is no newer panel software to install.", "nothing_offered")
        return await self._install(offer)

    async def _install(self, offer: Offer) -> StageOutcome:
        return await self.stage(
            update_url=offer.update_url,
            checksum_sha256=offer.checksum_sha256,
            target_version=offer.version,
            target_version_code=offer.version_code,
            signer_sha256=offer.signer_sha256 or None,
            install=INSTALL_WHEN_IDLE,
        )

    # ---- the space in use -----------------------------------------------

    def _current_hold_key(self) -> str:
        try:
            settings = self._display()
        except Exception:
            return ""
        return str(getattr(settings, "idle_dim_hold_state_key", "") or "").strip()

    def _hold_engaged(self) -> bool:
        try:
            settings = self._display()
            return bool(settings is not None and settings.hold_engaged(self._state))
        except Exception:
            return False

    def _set_hold_subscription(self, key: str) -> None:
        if key == self._hold_key:
            return
        if self._hold_sub is not None and self._state is not None:
            self._state.unsubscribe(self._hold_sub)
        self._hold_sub = None
        self._hold_key = key
        if key and self._state is not None:
            self._hold_sub = self._state.subscribe(key, self._on_hold_change)

    def _on_hold_change(self, *_args) -> None:
        # Settle on the event loop once the change that called this has
        # finished notifying. A script can write state from its own thread,
        # and that is the thread this is called on.
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._safe_refresh)

    # ---- the record of what this server staged --------------------------

    def _read_record(self) -> _Record | None:
        try:
            text = self._record_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as e:
            log.warning("Panel software: could not read %s: %s", self._record_path.name, e)
            return None
        try:
            record = _Record.from_dict(json.loads(text))
        except ValueError:
            record = None
        if record is None:
            log.warning("Panel software: %s is damaged; forgetting it", self._record_path.name)
            self._drop_record()
        return record

    def _write_record(self, record: _Record) -> None:
        _write_atomic(self._record_path, json.dumps(asdict(record), indent=2) + "\n")

    def _drop_record(self) -> None:
        _remove(self._record_path)

    def _remove_leftover_partial(self) -> None:
        """A download this server was writing when it stopped."""
        decl = self._declaration()
        targets = decl.targets(self._folder) if decl is not None else None
        if targets is not None:
            _remove(_partial(targets[0]))

    # ---- staging --------------------------------------------------------

    async def stage(
        self,
        *,
        update_url: Any,
        checksum_sha256: Any,
        target_version: Any,
        target_version_code: Any,
        signer_sha256: Any = None,
        install: Any = None,
    ) -> StageOutcome:
        """Download a panel software update to where the supervisor reads it.

        Never touches OpenAVC itself: no backup, no restart, nothing in the
        install directory. ``install`` is ``"at_panel"`` (the default) or
        ``"when_idle"``. The install itself happens later, and its result
        arrives in ``system.panel_software.last_result``.
        """
        host = _firmware_host()
        if host is not None:
            return StageOutcome(False, host.guidance, "firmware_managed")
        request = _Request(
            update_url, checksum_sha256, target_version, target_version_code, signer_sha256, install
        )
        refusal = request.refusal()
        if refusal is not None:
            return refusal
        if self._lock.locked():
            return StageOutcome(False, "A panel software update is already being staged on this system.", "busy")
        async with self._lock:
            return await self._stage_locked(request)

    async def _stage_locked(self, request: _Request) -> StageOutcome:
        if getattr(self._updates, "update_in_progress", False):
            return StageOutcome(
                False, "OpenAVC is installing its own update. Try again once it has restarted.", "server_updating"
            )
        dest = self._destination()
        if isinstance(dest, StageOutcome):
            return dest
        refusal = request.refusal_for(dest.declaration)
        if refusal is not None:
            return refusal
        restaged = self._restage(request, dest)
        if restaged is not None:
            return restaged
        refusal = self._space_refusal()
        if refusal is not None:
            return refusal
        return await self._download_and_stage(request, dest)

    def _destination(self) -> _Destination | StageOutcome:
        """Where the declaration puts an update, or why it puts it nowhere."""
        try:
            decl = read_declaration(self._folder)
        except DeclarationError as e:
            return StageOutcome(False, f"The panel software's declaration {e}, so nothing was staged.", "declaration_invalid")
        if decl is None:
            return NO_PANEL_SOFTWARE
        targets = decl.targets(self._folder)
        if targets is None:
            return StageOutcome(
                False,
                "The panel software names an update location outside its own folder, so nothing was staged.",
                "declaration_invalid",
            )
        return _Destination(decl, *targets)

    def _restage(self, request: _Request, dest: _Destination) -> StageOutcome | None:
        """The same file, staged already. Sent again, it is asked for again,
        under whichever install choice it now carries. None for any other file."""
        record = self._read_record()
        if record is None or record.sha256 != request.sha256:
            return None
        if not self._intact(dest.update_file, record):
            return None
        record.install = request.mode
        record.requested = False
        self._write_record(record)
        self._publish_after_stage()
        return StageOutcome(True, self._ready_message(request.label, request.mode, dest.declaration))

    def _space_refusal(self) -> StageOutcome | None:
        try:
            free = shutil.disk_usage(str(self._folder)).free
        except OSError as e:
            return StageOutcome(False, f"The panel software's folder could not be read: {e}", "declaration_invalid")
        if free < MIN_FREE_BYTES:
            return StageOutcome(
                False,
                f"Not enough free space to stage the update: {free // (1024 * 1024)} MB free, "
                f"{MIN_FREE_BYTES // (1024 * 1024)} MB needed.",
                "insufficient_space",
            )
        return None

    async def _download_and_stage(self, request: _Request, dest: _Destination) -> StageOutcome:
        # The order the supervisor relies on: the old request goes first, so
        # nothing can ask for a file while it is being replaced.
        _remove(dest.request_file)
        self._drop_record()
        self._publish_after_stage()

        partial = _partial(dest.update_file)
        log.info("Panel software: downloading %s", request.label)
        refusal = await self._download(request, partial)
        if refusal is not None:
            return refusal

        os.chmod(partial, 0o644)
        # Off the event loop: flushing a whole download can take seconds.
        await asyncio.to_thread(replace_durably, partial, dest.update_file)
        self._record_staged(request, dest.update_file)
        log.info("Panel software: %s staged (%s)", request.label, request.mode)
        self._publish_after_stage()
        return StageOutcome(True, self._ready_message(request.label, request.mode, dest.declaration))

    async def _download(self, request: _Request, partial: Path) -> StageOutcome | None:
        """Download the update to ``partial`` and check it. On a refusal
        nothing is left behind."""
        try:
            await self._updates.download_to(request.url, partial, max_bytes=MAX_UPDATE_BYTES)
        except Exception as e:
            _remove(partial)
            log.warning("Panel software: download of %s failed: %s", request.label, e)
            return StageOutcome(False, f"Panel software {request.label} could not be downloaded: {e}", "download_failed")
        return await _verify_download(request, partial)

    def _record_staged(self, request: _Request, update_file: Path) -> None:
        st = update_file.stat()
        self._write_record(
            _Record(
                sha256=request.sha256,
                version=request.version,
                version_code=request.version_code,
                install=request.mode,
                size=st.st_size,
                mtime_ns=st.st_mtime_ns,
                staged_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
        )

    def _publish_after_stage(self) -> None:
        # Called with the staging lock held, which refresh() reads as "do not
        # settle". Settle here directly instead.
        decl = self._declaration()
        record = self._read_record()
        held = False
        if decl is not None and record is not None:
            record, held = self._settle(decl, record)
        self._publish(decl, record, held)

    @staticmethod
    def _intact(update_file: Path, record: _Record) -> bool:
        try:
            st = update_file.stat()
        except OSError:
            return False
        return (st.st_size, st.st_mtime_ns) == (record.size, record.mtime_ns)

    def _ready_message(self, label: str, mode: str, decl: Declaration) -> str:
        if mode == INSTALL_AT_PANEL:
            return f"Panel software {label} is ready on this panel. It installs when somebody starts it at the panel."
        minutes = max(1, round(decl.idle_seconds / 60))
        wait = f"nobody has touched the panel for {minutes} minute{'s' if minutes != 1 else ''}"
        if self._current_hold_key():
            return (
                f"Panel software {label} is ready on this panel. It installs once the space is "
                f"not in use and {wait}."
            )
        return f"Panel software {label} is ready on this panel. It installs once {wait}."


def _remove(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


def _firmware_host():
    from openavc.updater.host import get_firmware_host

    return get_firmware_host()
