"""
Update manager - orchestrates the full update lifecycle.

Coordinates: check -> backup -> download -> verify -> apply -> restart.
Manages state keys for UI binding and progress tracking.

THE answer to what an Install installs (``_install_version``): the target the
cloud staged while one waits, else the release the last check found,
published as ``system.update_install_version`` for the Updates page's button.
The maintenance window and an update the cloud sends with no download link
install the release their own check found instead (``apply_checked_update``).
Every update that applies drops a staged target (``_apply_artifact``).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from openavc import restart
from openavc.core.runtime_services import OFF
from openavc.core.supervision import RETRYING, RUNNING, Listener, stopped_until_restart
from openavc.updater.checker import (
    ReleaseInfo,
    UpdateChecker,
    is_newer,
    not_newer_refusal,
    same_version,
    still_an_update,
)
from openavc.updater import update_run
from openavc.updater.history import note_an_older_version
from openavc.updater.host_files import kept_host_files
from openavc.updater.set_aside import read_set_aside
from openavc.updater.platform import (
    DeploymentType,
    detect_deployment_type,
    offline_update_instructions,
    rollback_refusal,
    self_update_refusal,
    update_exit,
    updates_itself,
)
from openavc.updater.release_files import (
    CHECKSUMS_FILE,
    artifact_name as release_artifact_name,
    listed_checksum,
    signature_name,
)
from openavc.version import __version__
from openavc.utils.background import in_background
from openavc.utils.fileio import atomic_write_text
from openavc.utils.outbound import internet_client, internet_failure

log = logging.getLogger(__name__)

#: Free space an update needs beside its backup: the download, and what
#: applying it writes.
ROOM_FOR_THE_UPDATE = 500 * 1000 * 1000
_MB = 1000 * 1000


class NoRoomForUpdate(RuntimeError):
    """The disk has no room for the update; its text is the sentence the run
    ends with, after "Update failed: "."""

    def __init__(self, needed: int, free: int) -> None:
        from openavc.drivers.command_files import describe_size

        short = math.ceil((needed - free) / _MB) * _MB
        super().__init__(
            f"the disk does not have room for this update: it needs {describe_size(needed)} free "
            f"and has {describe_size(free)}. Free up at least {describe_size(short)}, then try again."
        )


def _require_room(folder: Path, needed: int) -> None:
    """Raise ``NoRoomForUpdate`` when the disk ``folder`` is on has fewer
    than ``needed`` bytes free."""
    free = shutil.disk_usage(str(folder)).free
    if free < needed:
        raise NoRoomForUpdate(needed, free)


class UpdateManager:
    """Orchestrates the update lifecycle for an OpenAVC instance.

    Provides the high-level API used by REST endpoints and the cloud agent.
    Updates state keys via the state_store for real-time UI feedback.
    """

    #: The version the last update installed, while an older one is running
    #: ("" otherwise); set once at startup (updater/history.py).
    _older_than_last_update = ""
    _run_record: update_run.RunRecord | None = None
    #: The last run as this start settled it (``update_run.settle``).
    _settled: update_run.UpdateRun | None = None
    #: Who hears how the automatic checks are; none until one is given.
    _tell: Listener | None = None
    #: The engine's read of the project's files between project changes
    #: (core/project_replace.py), which the backup taken first goes through;
    #: none for a manager made without an engine.
    _read_project_files: Callable[..., Awaitable[Any]] | None = None

    @property
    def run_record(self) -> update_run.RunRecord:
        """This system's update run (updater/update_run.py)."""
        if self._run_record is None:
            self._run_record = update_run.RunRecord(self._data_dir)
        return self._run_record

    @property
    def _firmware_host(self):
        from openavc.updater.host import get_firmware_host
        return get_firmware_host()

    def __init__(
        self,
        state_store=None,
        data_dir: Path | None = None,
        project_path: Path | None = None,
        *,
        tell: Listener | None = None,
    ):
        self._state = state_store
        # Who hears how the automatic checks are (their service record,
        # core/runtime_services.py): running, retrying after a failed check
        # with its error, off when they do not run.
        self._tell = tell
        self._checker = UpdateChecker()
        self._deployment_type = detect_deployment_type()
        self._auto_check_task: asyncio.Task | None = None
        self._maintenance_task: asyncio.Task | None = None
        self._maintenance_window: tuple | None = None  # the one that task runs on
        self._history: list[dict[str, Any]] = []

        # Data directory for backups and update cache
        if data_dir is None:
            from openavc.system_config import get_system_config
            self._data_dir = get_system_config().data_dir
        else:
            self._data_dir = data_dir

        # Project file path — used so the pre-update backup can also archive
        # project.avc + state.json + scripts/ + assets/ when OPENAVC_PROJECT
        # points outside data_dir.
        if project_path is None:
            from openavc import config as server_config
            project_path = Path(server_config.PROJECT_PATH)
        self._project_path = project_path

        # Firmware history belongs to the product updater. Do not reconcile
        # or consume generic updater records left in a reused data directory.
        if self._firmware_host:
            for key, value in self._firmware_host.status(__version__, self._deployment_type.value).items():
                if key.startswith("update_") or key == "staged_version":
                    self._set_state("system." + ("update_staged_version" if key == "staged_version" else key), value)
            return

        staged = self.get_staged_update()
        deferred = self.get_deferred_update()
        self._settle_at_start(staged, deferred)
        self._publish_last_result()
        self._older_than_last_update = note_an_older_version(self._history, __version__)

        # Re-surface a cloud-staged update across restarts. The staged record
        # persists on disk, but state keys don't — without this the IDE would
        # lose sight of a staged update the moment the server restarts.
        if staged:
            self._set_state(
                "system.update_staged_version", staged.get("target_version", "")
            )
        self._publish_install_version(staged)

        # An update the root helper could not apply and set aside to retry.
        # Say so once per start: this is the only signal that a box which looks
        # entirely healthy is not running the release somebody installed on it.
        if deferred:
            log.warning(
                "Update to v%s has not been applied (%s); %d attempt(s) so far, "
                "%s",
                deferred["to_version"],
                deferred["reason"] or "reason not recorded",
                deferred["attempts"],
                "no further attempts will be made"
                if deferred["final"]
                else "will retry on the next restart",
            )

    @property
    def update_in_progress(self) -> bool:
        """An update or rollback is in flight: from its start until it fails
        or the process ends (``RunRecord.in_flight``)."""
        return self.run_record.in_flight

    def busy_refusal(self) -> dict[str, Any] | None:
        """What an update, a rollback or a staged target asked for while one is
        in flight answers (``RunRecord.refusal``); None when none is."""
        refusal = self.run_record.refusal()
        return {"success": False, "error": refusal} if refusal else None

    def restart_refusal(self) -> str:
        """Why the restart door (``restart.py``) refuses a restart now
        (``RunRecord.restart_refusal``)."""
        return self.run_record.restart_refusal()

    def _set_state(self, key: str, value: Any) -> None:
        """Set a state key if state store is available."""
        if self._state:
            self._state.set(key, value, source="system")

    def _step(self, step: str) -> None:
        """The run's step, which the Updates page shows as the update's status."""
        self._set_state("system.update_status", step)
        self.run_record.step(step)

    def _load_history(self) -> None:
        """Load update history from disk."""
        history_path = self._data_dir / "update-history.json"
        if history_path.exists():
            try:
                self._history = json.loads(history_path.read_text(encoding="utf-8"))
            except (ValueError, OSError) as e:  # not JSON, or not text at all
                # Log rather than silently swallow: a corrupt history loses
                # every row, and the last run's end with it.
                log.warning("Could not read update history (%s); starting fresh", e)
                self._history = []
        if not isinstance(self._history, list):
            self._history = []

    def _settle_at_start(self, staged: dict[str, Any] | None, deferred: dict[str, Any] | None) -> None:
        """Load the history, settle how the last run ended (``update_run.settle``,
        with the staged target and the update the helper set aside) and write
        that end on its row."""
        self._load_history()
        self._settled = self.run_record.read_at_start(staged, self._history, __version__, deferred)
        self._write_end(self._settled)

    @property
    def last_update_applied(self) -> bool:
        """The last update or rollback, settled at this start, applied
        (``update_run.settle``): what confirming the start asks."""
        return self._settled is not None and self._settled.end == update_run.SUCCESS

    def _begin(self, run: update_run.UpdateRun) -> None:
        """``run`` begins in this process, with a history row of its own,
        pending until it ends. The row first: a run never begins without it."""
        self._add_history_entry(run.from_version, run.target, "pending", rollback=run.restores_previous)
        self.run_record.begin(run)

    def _write_end(self, run: update_run.UpdateRun | None) -> None:
        """Write how ``run`` ended on its own history row, the newest (every
        run writes its row as it begins). A row that already says it is left
        as it is."""
        row = self._history[0] if self._history and isinstance(self._history[0], dict) else None
        if not update_run.ends_on(row, run):
            return
        if run.end == update_run.SUCCESS and update_run.row_end(row) != update_run.SUCCESS:
            # What actually ran, which a release tag may not name.
            row["running_version"] = __version__
            if not same_version(__version__, run.target):
                row["note"] = f"Applied; running v{__version__} (release tag v{run.target})"
        row["status"], row["error"] = run.end, run.error
        log.log(
            logging.INFO if run.end == update_run.SUCCESS else logging.WARNING,
            "Update history: v%s -> v%s %s%s", run.from_version, run.target, run.end,
            f" ({run.error})" if run.error else "",
        )
        self._save_history()

    def _save_history(self) -> None:
        """Save update history to disk."""
        history_path = self._data_dir / "update-history.json"
        try:
            self._data_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_text(history_path, json.dumps(self._history, indent=2), 0o644)
        except OSError as e:
            log.warning("Failed to save update history: %s", e)
        self._publish_last_result()

    def _publish_last_result(self) -> None:
        """Publish how the newest update ended: its status, its release and its sentence.

        An update sent from the cloud is answered "started" just before the
        server exits, so this is where the cloud reads why one did not stick
        once the system is back: matched to the release it sent, and only for
        a failed or rolled-back end (`system.update_last_result*`).
        """
        row = self._history[0] if self._history else {}
        self._set_state("system.update_last_result", row.get("status", ""))
        self._set_state("system.update_last_result_version", row.get("to_version", ""))
        self._set_state("system.update_last_result_message", row.get("error", ""))

    def _add_history_entry(
        self, from_version: str, to_version: str, status: str, error: str = "",
        rollback: bool = False,
    ) -> None:
        """Record an update attempt in history."""
        self._history.insert(0, {
            "from_version": from_version,
            "to_version": to_version,
            "status": status,
            "error": error,
            "rollback": rollback,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        # Keep last 50 entries
        self._history = self._history[:50]
        self._save_history()

    def _get_artifact_name(self, release: ReleaseInfo) -> str:
        """The release file this system updates from (release_files.py)."""
        import platform
        return release_artifact_name(release.version, self._deployment_type, platform.machine())

    def _find_asset_url(self, release: ReleaseInfo, artifact_name: str) -> str:
        """Find the download URL for a specific artifact in the release assets."""
        for asset in release.assets:
            if asset.get("name") == artifact_name:
                return asset.get("url", "")
        return ""

    def _safe_artifact_filename(self, url_path: str, target_version: str) -> str:
        """Derive a safe artifact filename from a cloud-provided URL path.

        Returns the URL's basename only when it's a plain, separator-free token;
        otherwise synthesizes ``update-<sanitized-version>.<ext>``. This keeps
        URL-controlled path components (traversal, odd characters, Windows-invalid
        names) out of the download cache path and the scheduled-task XML.
        """
        import os
        import re
        base = os.path.basename(url_path or "")
        if base and not base.startswith(".") and re.fullmatch(r"[A-Za-z0-9._-]{1,128}", base):
            return base
        safe_ver = re.sub(r"[^A-Za-z0-9._-]", "_", target_version or "")[:32] or "unknown"
        ext = ".exe" if self._deployment_type == DeploymentType.WINDOWS_INSTALLER else ".tar.gz"
        return f"update-{safe_ver}{ext}"

    async def _download_update(self, release: ReleaseInfo) -> Path:
        """Download the platform-specific update artifact from GitHub release assets.

        Returns the path to the downloaded file.
        """
        artifact_name = self._get_artifact_name(release)
        artifact_url = self._find_asset_url(release, artifact_name)
        if not artifact_url:
            raise RuntimeError(f"Artifact '{artifact_name}' not found in release assets")

        artifact_path = await self._download_artifact(artifact_url, artifact_name)

        # Verify checksum via SHA256SUMS.txt from release assets.
        # Fail-closed: a release with no checksums file is refused rather than
        # applied unverified — absence of a checksum must never downgrade to
        # "apply anyway" (supply-chain protection).
        checksum_url = self._find_asset_url(release, CHECKSUMS_FILE)
        if not checksum_url:
            artifact_path.unlink(missing_ok=True)
            raise RuntimeError(
                f"No SHA256SUMS.txt in release assets for v{release.version} — "
                "refusing to apply an unverified update artifact."
            )
        await self._verify_checksum(checksum_url=checksum_url,
                                    artifact_path=artifact_path, artifact_name=artifact_name)

        # For tarball-swap deployments, fetch the artifact's detached signature
        # next to it so the root helper can verify it before extracting.
        if self._consumes_signed_tarball():
            sig_url = self._find_asset_url(release, signature_name(artifact_name))
            if sig_url:
                await self._download_sidecar_sig(sig_url, artifact_path)
            else:
                log.warning(
                    "No %s.sig in release assets — the root helper will refuse "
                    "this update if release signing is armed", artifact_name,
                )

        return artifact_path

    async def _download_artifact(self, url: str, filename: str) -> Path:
        """Download a file from a URL with progress tracking and resume support.

        Returns the path to the downloaded file.
        """
        download_dir = self._data_dir / "update-cache"
        download_dir.mkdir(parents=True, exist_ok=True)
        artifact_path = download_dir / filename

        _require_room(download_dir, ROOM_FOR_THE_UPDATE)

        log.info("Downloading update artifact: %s", url)
        await self.download_to(
            url, artifact_path,
            progress=lambda pct: self._set_state("system.update_progress", pct),
        )
        return artifact_path

    async def download_to(
        self,
        url: str,
        path: Path,
        *,
        progress=None,
        max_bytes: int | None = None,
    ) -> int:
        """GET ``url`` into ``path``, replacing whatever is there.

        Returns the size written. ``progress`` is called with 0..99 as bytes
        arrive (when the server says how many to expect); ``max_bytes`` stops a
        download that announces or delivers more than that. On any failure the
        file is removed and the error raised. Checks nothing about the content:
        callers verify the hash.
        """
        if path.exists():
            path.unlink()

        try:
            total = await _Download(url, path, progress, max_bytes).stream()
        except BaseException:
            # A mid-stream error/cancellation must not leave a partial file
            # behind (it would never be applied — the size/checksum gates
            # catch it — but it wastes disk until the next download).
            path.unlink(missing_ok=True)
            raise

        actual_size = path.stat().st_size
        log.info("Downloaded: %s (%d bytes, expected %d)", path.name, actual_size, total)

        if total > 0 and actual_size != total:
            path.unlink(missing_ok=True)
            raise RuntimeError(
                f"Download incomplete: got {actual_size} bytes, expected {total}"
            )

        return actual_size

    async def _verify_checksum(self, *, checksum_url: str, artifact_path: Path,
                               artifact_name: str) -> None:
        """Download SHA256SUMS.txt and verify the artifact checksum."""
        self._step("verifying")

        async with internet_client(timeout=30.0, follow_redirects=True) as c:
            resp = await c.get(checksum_url)
            resp.raise_for_status()
            checksums_text = resp.text

        expected_hash = listed_checksum(checksums_text, artifact_name)
        if not expected_hash:
            raise RuntimeError(f"Checksum for '{artifact_name}' not found in SHA256SUMS.txt")

        # Compute SHA256 of downloaded file (to_thread: artifacts are large)
        actual_hash = await asyncio.to_thread(self._file_sha256, artifact_path)

        if actual_hash != expected_hash:
            file_size = artifact_path.stat().st_size
            log.error(
                "Checksum mismatch for %s (%d bytes): expected %s, got %s",
                artifact_name, file_size, expected_hash, actual_hash,
            )
            artifact_path.unlink(missing_ok=True)
            raise RuntimeError(
                f"Checksum mismatch for {artifact_name} ({file_size} bytes): "
                f"expected {expected_hash[:16]}..., got {actual_hash[:16]}..."
            )

        log.info("Checksum verified for %s", artifact_name)

    async def _download_sidecar_sig(self, sig_url: str, artifact_path: Path) -> None:
        """Download the artifact's detached ``.sig`` next to it, best-effort.

        The root update-helper (Linux) is the *authoritative* integrity gate: it
        verifies ``${artifact}.sig`` against a root-owned trusted key that the
        service user can neither forge nor replace. manager.py runs AS that
        service user, so a manager-side verify would be bypassable and adds
        nothing to the trust model — its only job is to place the signature
        where the root helper looks (``str(artifact_path) + ".sig"``). If the
        signature isn't published (signing not yet armed, or the cloud hasn't
        started serving it), log and continue: the helper then treats the
        artifact as unsigned and refuses it only once signing is armed.
        """
        sig_path = Path(str(artifact_path) + ".sig")
        try:
            async with internet_client(timeout=30.0, follow_redirects=True) as c:
                resp = await c.get(sig_url)
                resp.raise_for_status()
                sig_path.write_bytes(resp.content)
            log.info("Downloaded update signature: %s", sig_path.name)
        except Exception as e:  # noqa: BLE001 — best-effort sidecar, never fatal here
            sig_path.unlink(missing_ok=True)
            log.warning(
                "No detached signature fetched for %s (%s) — the root helper "
                "will refuse this update if release signing is armed",
                artifact_path.name, e,
            )

    def _consumes_signed_tarball(self) -> bool:
        """True for deployments whose update is a root-helper-swapped tarball.

        These are the paths where the ``.sig`` sidecar matters (Linux/Pi via
        update-helper.sh, macOS via openavc-macos-run.sh, the Android
        appliance). Windows self-updates via the Authenticode-signed installer
        .exe, whose signature _apply_windows checks before scheduling it, so it
        needs no ``.sig``.
        """
        return self._deployment_type in (
            DeploymentType.LINUX_PACKAGE,
            DeploymentType.MACOS_APP,
            DeploymentType.ANDROID_APPLIANCE,
        )

    async def check_for_updates(self, channel: str | None = None) -> dict[str, Any]:
        """Check for available updates.

        Returns a dict with update info suitable for API response.
        """
        if self._firmware_host:
            return {**self._firmware_host.status(__version__, self._deployment_type.value),
                    "update_available": False, "channel": "",
                    "instructions": self._firmware_host.guidance}
        if channel is None:
            from openavc.system_config import get_system_config
            channel = get_system_config().get("updates", "channel", "stable")

        # Don't clobber an in-flight apply's status/progress UI. A concurrent
        # check (operator or cloud) would otherwise flip system.update_status to
        # checking/idle and stomp the apply's error mid-update.
        touch_status = not self.update_in_progress
        if touch_status:
            self._set_state("system.update_status", "checking")
            self._set_state("system.update_error", "")

        try:
            result = await self._checker.check(channel)
        finally:
            if touch_status:
                self._set_state("system.update_status", "idle")
        self._tell_checks(self._checker.last_error if result is None else "")

        self._publish_install_version(self.get_staged_update())
        if result is None:
            self._set_state("system.update_available", "")
            error = self._checker.last_error
            if error and touch_status:
                self._set_state("system.update_error", error)
            response: dict[str, Any] = {
                "update_available": False,
                "current_version": self._checker.current_version,
                "channel": channel,
                "error": error,
            }
            # A failed check is the whole experience on an isolated network: the
            # box never learns a version exists, so there is no update record to
            # attach guidance to. Say here that a file-based update is possible,
            # otherwise the only thing on screen is a network error.
            if error:
                response["offline_instructions"] = offline_update_instructions(
                    self._deployment_type
                )
            return response

        self._set_state("system.update_available", result.version)
        can_update = updates_itself(self._deployment_type)

        response = {
            "update_available": True,
            "current_version": self._checker.current_version,
            "available_version": result.version,
            "channel": channel,
            "prerelease": result.prerelease,
            "changelog": result.changelog,
            "published_at": result.published_at,
            "can_self_update": can_update,
            "deployment_type": self._deployment_type.value,
        }

        if not can_update:
            response["instructions"] = self_update_refusal(
                self._deployment_type, result.version)["instructions"]

        return response

    def _install_version(self, staged: dict[str, Any] | None) -> str:
        """THE answer to what an Install (``apply_update``) installs now, given
        the staged record read (``get_staged_update``): the target the cloud
        staged while one waits, else the release the last check found; "" when
        there is neither."""
        if staged:
            return str(staged["target_version"])
        release = self._checker.last_result
        return release.version if release else ""

    def _publish_install_version(self, staged: dict[str, Any] | None) -> None:
        """Publish what an Install installs (``system.update_install_version``),
        the version the Updates page names on its Install button."""
        self._set_state("system.update_install_version", self._install_version(staged))

    def _apply_refusal(self) -> dict[str, Any] | None:
        """Why no update may start now: the product firmware carries them, or
        one is in flight. None when one may."""
        if self._firmware_host:
            return self._firmware_host.refusal()
        return self.busy_refusal()

    async def apply_update(self) -> dict[str, Any]:
        """Install what an Install installs (``_install_version``, published
        for the Updates page): the target the cloud staged while one waits
        (``auto_restart=False``), from the cloud's URL; else the release the
        last check found.

        The full flow: backup -> download -> verify -> apply -> restart. For
        non-self-updating deployments, returns instructions instead. A failed
        install keeps the staged target, so it can be tried again.
        """
        refusal = self._apply_refusal()
        if refusal:
            return refusal
        staged = self.get_staged_update()
        if staged:
            return await self.apply_cloud_update(
                staged["target_version"],
                staged["update_url"],
                staged.get("checksum_sha256"),
                rollback=bool(staged.get("rollback")),
            )
        return await self._install_checked(self._checker.last_result)

    async def apply_checked_update(self, version: str) -> dict[str, Any]:
        """Install ``version``, the release a check just found, whatever the
        cloud has staged: the maintenance window's door and an update the
        cloud sends with no download link, each of which checks first.
        Refused when the last check found another release since."""
        refusal = self._apply_refusal()
        if refusal:
            return refusal
        release = self._checker.last_result
        if release is None or not same_version(release.version, version):
            return {
                "success": False,
                "error": f"v{version} is no longer the newest release this system finds. Try the update again.",
            }
        return await self._install_checked(release)

    async def _install_checked(self, release: ReleaseInfo | None) -> dict[str, Any]:
        """Install ``release``, found by the update check, from its GitHub
        release files."""
        if release is None:
            return {"success": False, "error": "No update available. Run check first."}

        if not updates_itself(self._deployment_type):
            return self_update_refusal(self._deployment_type, release.version)

        self._begin(update_run.UpdateRun(release.version, update_run.CHECKED, from_version=__version__))
        self._set_state("system.update_error", "")

        try:
            await self._require_room_for_all_of_it()
            backup_path = await self._back_up(release.version)

            # Step 2: Download + verify checksum
            self._step("downloading")
            self._set_state("system.update_progress", 0)
            artifact_path = await self._download_update(release)
            self._set_state("system.update_progress", 100)

            # Step 3: Write pending-update marker (records the backup so an
            # automatic rollback can restore user data from it)
            from openavc.updater.rollback import write_pending_marker
            write_pending_marker(self._data_dir, __version__, release.version,
                                 backup_path=backup_path)

            # Step 4: Apply (platform-specific)
            await self._apply_artifact(artifact_path, release.version, "update")
            return {"success": True, "message": f"Update to v{release.version} started"}

        except asyncio.CancelledError:
            # A cancellation at a download await point still needs the markers
            # cleared and a history row recorded, then must propagate.
            self._cleanup_failed_apply(release.version, "Update cancelled")
            raise
        except Exception as e:
            error_msg = f"Update failed: {internet_failure(e, 'github.com') or e}"
            log.exception(error_msg)
            self._cleanup_failed_apply(release.version, error_msg)
            return {"success": False, "error": error_msg}

    async def apply_cloud_update(
        self, target_version: str, update_url: str,
        checksum_sha256: str | None = None, *, rollback: bool = False,
    ) -> dict[str, Any]:
        """Download and apply an update using a cloud-provided URL and checksum.

        Unlike apply_update() which discovers artifacts from GitHub Releases,
        this method uses the exact URL and checksum the cloud platform provides.
        Refused first for any reason ``_cloud_update_refusal`` gives.
        """
        refusal = self._cloud_update_refusal(target_version, update_url, rollback)
        if refusal:
            return refusal
        from urllib.parse import urlparse
        parsed = urlparse(update_url)

        self._begin(update_run.UpdateRun(
            target_version, update_run.PUSHED, from_version=__version__, rollback=rollback,
            update_url=update_url, checksum_sha256=checksum_sha256,
        ))
        self._set_state("system.update_error", "")

        try:
            await self._require_room_for_all_of_it()
            backup_path = await self._back_up(target_version)

            # Step 2: Download from cloud-provided URL.
            # Sanitize the URL-derived filename to a safe basename — it reaches
            # the cache path and (on Windows) the scheduled-task XML, so path
            # separators / odd characters must never pass through. Fall back to a
            # synthesized name built from a sanitized version string.
            filename = self._safe_artifact_filename(parsed.path, target_version)

            self._step("downloading")
            self._set_state("system.update_progress", 0)
            artifact_path = await self._download_artifact(update_url, filename)
            self._set_state("system.update_progress", 100)

            # Step 3: Verify checksum — fail-closed.
            # The cloud only omits the checksum for a release whose
            # SHA256SUMS.txt was never registered; refuse rather than apply an
            # artifact we cannot verify (supply-chain protection).
            if not checksum_sha256:
                artifact_path.unlink(missing_ok=True)
                raise RuntimeError(
                    "No checksum provided for the update artifact — refusing to "
                    "apply an unverified update."
                )
            self._step("verifying")
            await self._verify_hash(artifact_path, checksum_sha256)

            # Fetch the detached signature (convention: artifact URL + ".sig")
            # next to the tarball for the root helper's integrity gate.
            # The cloud hands the agent the raw GitHub release-asset URL
            # (release_service stores browser_download_url verbatim), and CI
            # uploads each artifact's .sig as a sibling asset — so the sidecar
            # resolves at URL + ".sig" for any signed release. For unsigned
            # (pre-signing) releases it is simply absent and the helper
            # refuses only once signing is armed.
            if self._consumes_signed_tarball():
                await self._download_sidecar_sig(update_url + ".sig", artifact_path)

            # Step 4: Write pending-update marker (records the backup so an
            # automatic rollback can restore user data from it)
            from openavc.updater.rollback import write_pending_marker
            write_pending_marker(self._data_dir, __version__, target_version,
                                 backup_path=backup_path)

            await self._apply_artifact(artifact_path, target_version, "cloud update")
            return {"success": True, "message": f"Update to v{target_version} started"}

        except asyncio.CancelledError:
            self._cleanup_failed_apply(target_version, "Update cancelled")
            raise
        except Exception as e:
            error_msg = f"Update failed: {internet_failure(e, 'github.com') or e}"
            log.exception(error_msg)
            self._cleanup_failed_apply(target_version, error_msg)
            return {"success": False, "error": error_msg}

    async def _require_room_for_all_of_it(self) -> None:
        """Refuse an update the disk has no room for before it changes
        anything (``NoRoomForUpdate``): its backup and its download together,
        so a refused update leaves no backup behind and the free space it
        names is the free space there is. What a backup holds that cannot be
        read is the backup's own to say."""
        from openavc.updater.backup import most_a_backup_takes

        def check() -> None:
            try:
                backup = most_a_backup_takes(self._data_dir, self._project_path)
            except OSError:
                backup = 0
            _require_room(self._data_dir, ROOM_FOR_THE_UPDATE + backup)

        await asyncio.to_thread(check)

    async def _back_up(self, to_version: str, rollback: bool = False) -> Path:
        """Step 1 of every update and rollback: the backup it takes before
        it changes anything (``backup.back_up_first``, which raises
        ``BackupFailed`` when it could not be made, so the run stops), named
        for which it is; one to an earlier release, or to one whose version
        cannot be read, keeps the running project under its Backups too
        (``backup.keep_the_project``). In a thread: it zips the whole data
        folder, and the room is still live, so it starts between project
        changes (``backup.between_project_changes``)."""
        self._step("backing_up")
        from openavc.updater.backup import between_project_changes
        made = await between_project_changes(
            self._read_project_files, lambda: self._take_backup(to_version, rollback),
        )
        log.info("Backup created before the %s: %s", "rollback" if rollback else "update", made)
        return made

    async def _take_backup(self, to_version: str, rollback: bool) -> Path:
        from openavc.updater.backup import ROLLBACK, UPDATE, back_up_first, keep_the_project
        made = await asyncio.to_thread(
            back_up_first, self._data_dir, __version__,
            project_path=self._project_path, before=ROLLBACK if rollback else UPDATE,
        )
        if is_newer(__version__, to_version):
            await asyncio.to_thread(keep_the_project, self._project_path, to_version)
        return made

    def back_up_between_project_changes(self, read_project_files: Callable[..., Awaitable[Any]]) -> None:
        """Take the backup before an update or a rollback through
        ``read_project_files``, the engine's read of the project's files
        between project changes (core/runtime_services.py hands it over)."""
        self._read_project_files = read_project_files

    async def _apply_artifact(self, artifact_path: Path, to_version: str, source: str) -> None:
        """An update's last steps, its file downloaded and verified: apply it
        the way this install type does, drop a staged target (this update
        installs it, or replaces it), and end the process. Its history row
        stays pending until the next start settles it.

        One to an earlier release than this one (a rollback the cloud sent),
        or to one whose version cannot be read, puts the device logins back
        into the project files after the stop, as a rollback does
        (``_put_logins_back``): an earlier version reads every login from
        the project."""
        self._step("applying")
        if self._deployment_type == DeploymentType.WINDOWS_INSTALLER:
            await asyncio.to_thread(self._apply_windows, artifact_path, to_version)
        elif self._deployment_type in (DeploymentType.LINUX_PACKAGE,
                                       DeploymentType.MACOS_APP,
                                       DeploymentType.ANDROID_APPLIANCE):
            self._apply_linux(artifact_path, to_version)

        self.clear_staged_update()
        self._step("restarting")
        log.info("Update to v%s applied (%s), restarting...", to_version, source)
        earlier = is_newer(__version__, to_version)
        self._end_process(source, last=self._put_logins_back if earlier else None)

    def _cloud_update_refusal(
        self, target_version: str, update_url: str, rollback: bool,
    ) -> dict[str, Any] | None:
        """Why an update the cloud sent is not started, before anything is
        fetched; None when it may go ahead. A target that is not newer is
        refused unless the cloud marked it a rollback
        (``checker.not_newer_refusal``). The URL must be https, so a plain-HTTP
        or downgraded URL can't steer the download to an attacker: defense in
        depth on the transport, since the checksum is already fail-closed.
        """
        refusal = self._apply_refusal()
        if refusal:
            return refusal
        if not updates_itself(self._deployment_type):
            return self_update_refusal(self._deployment_type, target_version)
        from urllib.parse import urlparse
        scheme = urlparse(update_url).scheme
        if scheme != "https":
            return {"success": False, "error": f"Refusing non-HTTPS update URL (scheme: {scheme or 'none'})"}
        return not_newer_refusal(target_version, __version__, rollback)

    # --- Cloud-staged update (auto_restart=False) -----------------------

    def _staged_path(self) -> Path:
        return self._data_dir / "staged-update.json"

    def get_deferred_update(self) -> dict[str, Any] | None:
        """The update the root helper, or on Windows the installer, set aside
        (``set_aside.read_set_aside``), or None."""
        if self._firmware_host:
            return None
        return read_set_aside(
            self._data_dir, __version__,
            by_installer=self._deployment_type == DeploymentType.WINDOWS_INSTALLER,
        )

    def stage_update(
        self, target_version: str, update_url: str,
        checksum_sha256: str | None = None, *, rollback: bool = False,
    ) -> dict[str, Any] | None:
        """Persist a cloud-staged update so it can be applied manually later (A63).

        Called when the cloud sends ``software_update`` with
        ``auto_restart=False``. An Install (``apply_update``) installs this
        target until it is cleared: installed, or replaced by another update
        that applies. A rollback keeps its mark, so the record is read as one.
        Refused while an update or rollback is in flight (``busy_refusal``,
        returned); None otherwise.
        """
        if self._firmware_host:
            raise PermissionError(self._firmware_host.guidance)
        busy = self.busy_refusal()
        if busy:
            return busy
        import json
        payload = {
            "target_version": target_version,
            "update_url": update_url,
            "checksum_sha256": checksum_sha256,
            "rollback": rollback,
        }
        try:
            self._data_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_text(self._staged_path(), json.dumps(payload, indent=2), 0o644)
            self._set_state("system.update_staged_version", target_version)
            self._publish_install_version(payload)
            self.run_record.stage(update_run.UpdateRun(
                target_version, update_run.STAGED, update_run.WAITING, rollback=rollback,
                update_url=update_url, checksum_sha256=checksum_sha256,
            ))
            log.info("Cloud staged update for v%s", target_version)
        except OSError:
            log.exception("Failed to persist cloud-staged update")
        return None

    def get_staged_update(self) -> dict[str, Any] | None:
        """Return the staged-update record, or None if no update is staged.

        A record that no longer moves this system (``checker.still_an_update``:
        it was installed, or the system was updated past it another way) is
        dropped here, so nothing offers or installs it again.
        """
        if self._firmware_host:
            return None
        import json
        path = self._staged_path()
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.exception("Failed to read staged-update marker; ignoring")
            return None
        if not isinstance(data, dict):
            return None
        target = data.get("target_version")
        url = data.get("update_url")
        if not target or not url:
            return None
        if not still_an_update(target, __version__, bool(data.get("rollback"))):
            log.info("Dropping the cloud-staged update to v%s: this system runs v%s", target, __version__)
            self.clear_staged_update()
            return None
        return data

    def clear_staged_update(self) -> None:
        """Remove the staged-update marker: once any update applies, before a
        rollback, and when it no longer moves this system."""
        if self._firmware_host:
            return
        try:
            self._staged_path().unlink(missing_ok=True)
        except OSError:
            log.exception("Failed to clear staged-update marker")
        self._set_state("system.update_staged_version", "")
        self._publish_install_version(None)
        self.run_record.drop_waiting()

    @staticmethod
    def _file_sha256(path: Path) -> str:
        """SHA-256 of a file (sync; callers to_thread it — artifacts are large)."""
        sha256 = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                sha256.update(chunk)
        return sha256.hexdigest().lower()

    async def _verify_hash(self, artifact_path: Path, expected_hash: str) -> None:
        """Verify a downloaded artifact against a known SHA-256 hash."""
        actual_hash = await asyncio.to_thread(self._file_sha256, artifact_path)
        expected_hash = expected_hash.lower()

        if actual_hash != expected_hash:
            artifact_path.unlink(missing_ok=True)
            raise RuntimeError(
                f"Checksum mismatch: expected {expected_hash[:16]}..., got {actual_hash[:16]}..."
            )

        log.info("Checksum verified for %s", artifact_path.name)

    def _apply_windows(self, artifact_path: Path, new_version: str) -> None:
        """Apply update on Windows via silent installer scheduled through Task Scheduler.

        The Inno Setup installer caches itself during installation
        (CacheInstallerForRollback in setup.iss), so rollback is always possible.

        The installer runs via Windows Task Scheduler rather than as a child
        process. NSSM 2.24 walks the service's process tree on exit and kills
        every descendant by parent-PID enumeration, so any installer launched
        as a child of the dying server gets killed before it can replace files.
        Task Scheduler runs the task in its own process tree under
        taskhostw.exe, completely outside NSSM's awareness.

        The task runs the installer as SYSTEM, so nothing is scheduled until
        its Authenticode signature is checked against OpenAVC LLC's signer
        (installer_signature.py). A refused installer is deleted, so a later
        rollback cannot pick it up from the cache. Blocking (PowerShell and
        schtasks): callers run this in a thread.
        """
        from openavc.updater.installer_signature import (
            InstallerSignatureError,
            check_installer,
        )
        from openavc.updater.rollback import _launch_installer_via_scheduler

        try:
            check_installer(artifact_path, new_version)
        except InstallerSignatureError:
            artifact_path.unlink(missing_ok=True)
            raise

        log.info("Scheduling silent installer: %s", artifact_path.name)
        if not _launch_installer_via_scheduler(artifact_path, new_version):
            raise RuntimeError("Failed to schedule installer task")

    def _apply_linux(self, artifact_path: Path, to_version: str) -> None:
        """Write the update instruction for the privileged pre-start helper.

        Shared by the Linux and macOS self-update paths — both drop a tarball
        and a root-run helper swaps it in before the server relaunches:
        - Linux: update-helper.sh (systemd ExecStartPre=-+, bypasses
          ProtectSystem=strict) unpacks and checks the release, keeps
          /opt/openavc as /opt/openavc.previous, swaps, syncs the venv.
        - macOS: openavc-macos-run.sh (the LaunchDaemon's wrapper, runs as
          root) does the same with OpenAVC.app -> OpenAVC.app.previous.
        Both read this same apply-update.json and apply it through
        installer/apply-lib.sh. After this method returns, the
        caller ends the process through the restart door (``_end_process``),
        so the service manager relaunches and the helper applies the staged
        update.
        """
        instruction = {
            "artifact": str(artifact_path),
            "from_version": __version__,
            "to_version": to_version,
        }
        instruction_path = self._data_dir / "apply-update.json"
        atomic_write_text(instruction_path, json.dumps(instruction), 0o644)
        log.info("Wrote update instruction: %s -> v%s (%s)", __version__, to_version, instruction_path)

    def _clear_linux_apply_instruction(self) -> None:
        """Remove a stale Linux apply-update.json.

        update-helper.sh (ExecStartPre, runs as root) unconditionally consumes
        this file on the next service start, so a stale instruction left by a
        failed/aborted apply would otherwise drive a root-level apply on an
        unrelated future restart.
        """
        try:
            (self._data_dir / "apply-update.json").unlink(missing_ok=True)
        except OSError:
            log.exception("Failed to clear stale apply-update instruction")

    def _cleanup_failed_apply(self, to_version: str, error_msg: str) -> None:
        """Shared cleanup for a failed or cancelled apply.

        Clears the pending-update marker (so a later restart doesn't trigger a
        false rollback against a stale from_version) and the Linux apply
        instruction (so the root helper can't re-consume it), ends the run's
        history row failed, and surfaces the error in state.
        """
        from openavc.updater.rollback import clear_pending_marker
        # First, so the run is never left in flight by a step below.
        self.run_record.fail(error_msg)
        try:
            clear_pending_marker(self._data_dir)
        except OSError:
            log.exception("Failed to clear stale pending-update marker")
        self._clear_linux_apply_instruction()
        self._set_state("system.update_status", "error")
        self._set_state("system.update_error", error_msg)
        self._write_end(self.run_record.run)

    def _end_process(self, source: str, last=None) -> None:
        """End the process for the update or rollback just applied, through
        the restart door (``restart.exit_for_update``): the stop every
        restart runs, then this install's exit code (``platform.update_exit``),
        its service manager or installer starting the version applied. The door waits a
        moment first, so the answer to whoever asked gets out. ``last`` (the
        rollback's) runs after the stop and ends the process itself.

        The run stays in flight until the process ends, so another update
        or a rollback is refused from here on. A door that is not armed yet
        (the server's start is still running) ends nothing, and the version
        applied starts with the server's next start (a restart, once the
        door is armed, is one)."""
        ending = update_exit(self._deployment_type)
        log.info(
            "Ending the process for the %s (exit %d): %s",
            source, ending.code, ending.who_starts_it,
        )
        if not restart.exit_for_update(source, ending.code, last):
            log.warning(
                "The %s is applied and takes effect when the server next starts", source,
            )

    def _put_logins_back(self, end) -> None:
        """The rollback's last step, after the stop: each saved device login
        is put back into the project files, since the earlier version reads
        every login from the project (``core.device_logins.put_back_for_rollback``).
        After the stop, whose saves write the running project with its
        markers, and ``end`` (the process exit) is called holding the project
        save lock, so no save lands after the logins are back."""
        from openavc.core.device_logins import put_back_for_rollback

        put_back_for_rollback(self._data_dir, self._project_path, then=end)

    async def rollback(self) -> dict[str, Any]:
        """Rollback to the previous version. Refused while an update or
        rollback is in flight; one that raises or is cancelled ends its run
        failed, so it never stays in flight."""
        if self._firmware_host:
            return self._firmware_host.refusal()
        from openavc.updater.rollback import can_rollback, rollback_target_version
        from openavc.system_config import APP_DIR

        busy = self.busy_refusal()
        if busy:
            return busy

        refusal = rollback_refusal(self._deployment_type, can_rollback(APP_DIR))
        if refusal:
            return {"success": False, "error": refusal}

        # Resolve the actual target version up front so history can record a
        # real version instead of a placeholder.
        target_version = rollback_target_version(APP_DIR)
        self._begin(update_run.UpdateRun(
            target_version, update_run.PREVIOUS, from_version=__version__, rollback=True,
        ))
        try:
            return await self._roll_back(target_version)
        except asyncio.CancelledError:
            self._rollback_failed("Rollback cancelled")
            raise
        except Exception:
            log.exception("Rollback failed")
            self._rollback_failed("Rollback failed")
            return {"success": False, "error": "Rollback failed. Check server logs."}

    async def _roll_back(self, target_version: str) -> dict[str, Any]:
        """The rollback's steps, its run begun. One whose backup could not
        be made stops before anything changes, as an update does, and so
        does one whose kept Windows installer the signature check refuses,
        its sentence the run's error. The rollback itself runs in a thread:
        that check runs PowerShell."""
        from openavc.updater.backup import BackupFailed
        from openavc.updater.installer_signature import InstallerSignatureError
        from openavc.updater.rollback import perform_rollback

        try:
            await self._back_up(target_version, rollback=True)
        except BackupFailed as e:
            return self._rollback_failed(f"Rollback failed: {e}")

        # Drop any cloud-staged update before rolling back: it targets the very
        # version we're abandoning, and an Install would otherwise install it
        # again (it installs a staged target while one waits).
        self.clear_staged_update()

        self._step("applying")
        # Pass the versions explicitly: a manual rollback runs after the
        # pending-update marker is cleared, so perform_rollback can't recover
        # them from it. We're abandoning the running version (to_version) and
        # restoring the previous one (from_version, the rollback target).
        try:
            success = await asyncio.to_thread(
                perform_rollback,
                self._data_dir,
                from_version=target_version or "unknown",
                to_version=__version__,
                automatic=False,
            )
        except InstallerSignatureError as e:
            return self._rollback_failed(str(e))
        if not success:
            self._rollback_failed("Rollback failed")
            return {"success": False, "error": "Rollback failed. Check server logs."}

        self._step("restarting")
        # On Windows the installer perform_rollback scheduled starts the
        # earlier version; elsewhere the helper applies the rollback as
        # the service manager starts the server again.
        self._end_process("rollback", last=self._put_logins_back)
        return {"success": True, "message": "Rollback initiated, server will restart"}

    def _rollback_failed(self, error: str) -> dict[str, Any]:
        """End the rollback's run failed with ``error``; the answer that
        says so."""
        self.run_record.fail(error)
        self._set_state("system.update_status", "error")
        self._set_state("system.update_error", error)
        self._write_end(self.run_record.run)
        return {"success": False, "error": error}

    def get_status(self) -> dict[str, Any]:
        """Get current update status."""
        if self._firmware_host:
            return self._firmware_host.status(__version__, self._deployment_type.value)
        from openavc.updater.rollback import can_rollback
        from openavc.system_config import APP_DIR

        has_rollback = updates_itself(self._deployment_type) and can_rollback(APP_DIR)
        rollback_version = ""
        if has_rollback:
            # Derive the rollback target from what perform_rollback would
            # actually restore (cached installer / .previous tree), not from
            # history — history can name the version just rejected (the rollback
            # entry's own from_version) or one with no cached installer.
            from openavc.updater.rollback import rollback_target_version
            rollback_version = rollback_target_version(APP_DIR)

        staged = self.get_staged_update()
        deferred = self.get_deferred_update()

        return {
            "current_version": __version__,
            "deployment_type": self._deployment_type.value,
            "can_self_update": updates_itself(self._deployment_type),
            "update_available": self._state.get("system.update_available", "") if self._state else "",
            "update_channel": self._state.get("system.update_channel", "stable") if self._state else "stable",
            "update_status": self._state.get("system.update_status", "idle") if self._state else "idle",
            "update_progress": self._state.get("system.update_progress", 0) if self._state else 0,
            "update_error": self._state.get("system.update_error", "") if self._state else "",
            "staged_version": staged.get("target_version", "") if staged else "",
            "install_version": self._install_version(staged),
            "deferred_version": deferred["to_version"] if deferred else "",
            "deferred_attempts": deferred["attempts"] if deferred else 0,
            "deferred_reason": deferred["reason"] if deferred else "",
            "deferred_final": deferred["final"] if deferred else False,
            "kept_host_files": kept_host_files(),
            "rollback_available": has_rollback,
            "rollback_version": rollback_version,
            "last_update_version": self._older_than_last_update,
        }

    def get_history(self) -> list[dict[str, Any]]:
        """Get update history."""
        return list(self._history)

    @property
    def checks_automatically(self) -> bool:
        """The periodic checks run (start_auto_check started them)."""
        return self._auto_check_task is not None and not self._auto_check_task.done()

    def _tell_checks(self, error: str) -> None:
        """A check ended with ``error`` ("" when it worked): the record
        hears it while the automatic checks run."""
        if self.checks_automatically:
            self._say(RETRYING if error else RUNNING, error)

    def _say(self, state: str, reason: str = "") -> None:
        if self._tell is not None:
            self._tell(state, reason)

    async def start_auto_check(self, interval_hours: int = 24) -> None:
        """Start periodic background update checks. The record reads off
        when they do not run: the product firmware carries the updates, or
        the checks are switched off."""
        if self._firmware_host:
            self._say(OFF)
            return
        if self._auto_check_task and not self._auto_check_task.done():
            return  # Already running

        from openavc.system_config import get_system_config
        cfg = get_system_config()
        if not cfg.get("updates", "check_enabled", True):
            log.info("Automatic update checks disabled")
            self._say(OFF)
            return

        # Coerce + bound the configured interval: a string (e.g. "12" from
        # hand-edited system.json) would crash asyncio.sleep and stop checks
        # forever; 0/negative would turn the loop into a busy spin.
        raw_interval = cfg.get("updates", "auto_check_interval_hours", interval_hours)
        try:
            interval_hours = int(raw_interval)
        except (TypeError, ValueError):
            log.warning("Invalid auto_check_interval_hours %r; using 24", raw_interval)
            interval_hours = 24
        if interval_hours <= 0:
            log.warning("auto_check_interval_hours must be positive (got %r); using 24", raw_interval)
            interval_hours = 24

        async def _periodic_check():
            # Check shortly after startup
            await asyncio.sleep(30)
            try:
                await self.check_for_updates()
            except Exception as e:
                log.warning("Update check failed: %s", e)

            while True:
                await asyncio.sleep(interval_hours * 3600)
                try:
                    await self.check_for_updates()
                except Exception as e:
                    log.warning("Update check failed: %s", e)

        self._auto_check_task = in_background(
            _periodic_check(), log, "Automatic update checks stopped",
            then=stopped_until_restart(self._say),
        )
        self._say(RUNNING)
        log.info("Automatic update check every %d hour(s)", interval_hours)

    async def checks_changed(self) -> None:
        """Whether the automatic checks run, or how often, was saved: stop
        them and start them again on what is saved now, so switching them off
        stops them at once and a new interval holds from now. The maintenance
        window is a separate loop, and stays as it is."""
        task, self._auto_check_task = self._auto_check_task, None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await self.start_auto_check()

    async def stop_auto_check(self) -> None:
        """Stop periodic background update checks and maintenance window task."""
        if self._auto_check_task and not self._auto_check_task.done():
            self._auto_check_task.cancel()
            try:
                await self._auto_check_task
            except asyncio.CancelledError:
                pass
            self._auto_check_task = None
        await self._cancel_maintenance_task()

    async def _cancel_maintenance_task(self) -> None:
        """Cancel the maintenance-window loop and wait for it to actually stop.

        Awaiting matters when reconfiguring: a cancel-without-await leaves the
        old loop running to its next await point, so two loops could briefly
        coexist and issue redundant checks/applies.
        """
        task = self._maintenance_task
        self._maintenance_task = None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    @staticmethod
    def _parse_window_time(value: Any):
        """Parse a 'HH:MM' string into a datetime.time, or None if invalid.

        Rejects out-of-range values (e.g. 25:99) and non-strings so a hostile or
        malformed cloud field can never raise out of dt_time() and kill the
        maintenance task.
        """
        from datetime import time as dt_time
        if not isinstance(value, str):
            return None
        parts = value.split(":")
        if len(parts) != 2:
            return None
        try:
            hour, minute = int(parts[0]), int(parts[1])
        except ValueError:
            return None
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None
        return dt_time(hour, minute)

    @staticmethod
    def _resolve_tz(tz_name: Any):
        """Resolve a timezone name to a tzinfo: UTC when none is named, None
        for one that cannot be read (ZoneInfo raises ValueError/OSError on
        garbage or oversized values, which must not escape)."""
        if not tz_name:
            return timezone.utc
        if not isinstance(tz_name, str):
            return None
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo(tz_name)
        except (ImportError, KeyError, ValueError, OSError) as e:
            log.warning("Invalid maintenance_window_tz %r (%s)", tz_name, e)
            return None

    async def apply_update_policy(self, policy_config: dict[str, Any]) -> None:
        """Apply an update policy received from the cloud.

        ``policy_config`` crosses the cloud trust boundary, so every field is
        validated before use: an unknown ``policy`` falls back to manual, a
        malformed/missing/out-of-range window disables the auto loop (rather
        than crashing the maintenance task), and a bad timezone falls back to
        UTC. Keys: policy, maintenance_window_start, maintenance_window_end,
        maintenance_window_tz.
        """
        window = None if self._firmware_host else self._automatic_window(policy_config)
        running = self._maintenance_task is not None and not self._maintenance_task.done()
        if running and window == self._maintenance_window:
            return  # sent again on every reconnect: an update under way goes on
        # Tear down any existing maintenance loop and WAIT for it to stop before
        # starting a new one, so two loops can't transiently overlap.
        await self._cancel_maintenance_task()
        self._maintenance_window = window
        if window is None:
            return
        start_time, end_time, tz = window
        self._maintenance_task = in_background(
            self._maintenance_window_loop(start_time, end_time, tz), log,
            "Automatic updates in the maintenance window stopped",
        )
        log.info(
            "Auto-update scheduled during %02d:%02d-%02d:%02d %s",
            start_time.hour, start_time.minute, end_time.hour, end_time.minute,
            getattr(tz, "key", None) or "UTC",
        )

    def _automatic_window(self, policy_config: dict[str, Any]):
        """The window (start, end, tz) this policy installs updates in with
        nobody present, or None when it installs none on this system."""
        policy = policy_config.get("policy")
        if policy not in ("auto", "manual"):
            if policy is not None:
                log.warning("Unknown cloud update policy %r; treating as manual", policy)
            policy = "manual"
        log.info("Cloud update policy: %s", policy)

        if policy != "auto" or not updates_itself(self._deployment_type):
            return None

        # This loop is the only thing anywhere that installs an update with
        # nobody present, so it is the one `notify_only` has to reach -- an
        # update somebody presses, here or in the cloud portal, is not what
        # "automatically" means and still installs. Read at policy time rather
        # than cached: the setting is edited in Settings > Updates, and the
        # policy arrives again on every cloud session.
        from openavc.system_config import get_system_config
        if get_system_config().get("updates", "notify_only", False):
            log.info(
                "Cloud policy asks for automatic updates during a maintenance "
                "window, but this system is set to notify only; not scheduling"
            )
            return None
        return self._window_of(policy_config)

    @classmethod
    def _window_of(cls, policy: dict[str, Any]):
        """The policy's window as (start, end, tz), or None when this system
        cannot read a time or the zone: read in another zone, the window would
        install at another hour of the day."""
        window = (cls._parse_window_time(policy.get("maintenance_window_start")),
                  cls._parse_window_time(policy.get("maintenance_window_end")),
                  cls._resolve_tz(policy.get("maintenance_window_tz")))
        if None in window:
            log.warning("Auto update policy's maintenance window cannot be read; not scheduling auto-updates.")
            return None
        return window

    async def _maintenance_window_loop(self, start_time, end_time, tz) -> None:
        """Apply updates only while inside the [start, end) maintenance window:
        a check every day until one install is tried, whether or not anyone is
        using the system. A release this system rolled back is not installed
        again (``update_run.rolled_back_here``): it would restart the space and roll back
        every night until a newer one came out. A newer one installs, and a
        person's Install still installs it."""
        try:
            while True:
                # Wait until we're actually inside the window (enforces the end,
                # so an update can't fire any time after the start).
                await self._sleep_until_in_window(start_time, end_time, tz)

                if self.update_in_progress:
                    log.info(
                        "Maintenance window: %s Trying again tomorrow",
                        self.run_record.in_flight_sentence(),
                    )
                    await asyncio.sleep(24 * 3600)
                    continue

                result = await self.check_for_updates()
                if not result.get("update_available"):
                    await asyncio.sleep(24 * 3600)
                    continue
                if update_run.rolled_back_here(self._history, result["available_version"]):
                    log.info(
                        "Maintenance window: v%s was rolled back on this system, so it is not "
                        "installed automatically; a newer release is, and Install still installs it",
                        result["available_version"],
                    )
                    await asyncio.sleep(24 * 3600)
                    continue

                log.info("Maintenance window: applying update")
                await self.apply_checked_update(result["available_version"])
                return  # Update applied (or failed), stop the loop

        except asyncio.CancelledError:
            pass

    async def _sleep_until_in_window(self, start_time, end_time, tz) -> None:
        """Sleep (re-checking every 5 minutes) until inside [start, end)."""
        while not self._in_window(start_time, end_time, tz):
            await asyncio.sleep(300)

    def _in_window(self, start_time, end_time, tz) -> bool:
        """True when the current local time is within the [start, end) window."""
        now = datetime.now(timezone.utc)
        if tz is not None:
            now = now.astimezone(tz)
        now_t = now.time()
        if start_time <= end_time:
            return start_time <= now_t < end_time
        # Overnight window (e.g. 23:00-02:00) wraps past midnight.
        return now_t >= start_time or now_t < end_time


@dataclass(frozen=True)
class _Download:
    """The GET behind ``UpdateManager.download_to``."""

    url: str
    path: Path
    progress: Callable[[int], None] | None
    max_bytes: int | None

    async def stream(self) -> int:
        """Write the response body to ``path``. Returns the size the server
        announced, 0 when it announced none."""
        async with internet_client(timeout=300.0, follow_redirects=True) as client:
            async with client.stream("GET", self.url) as response:
                response.raise_for_status()
                total = self._announced(response)
                await self._write(response, total)
        return total

    def _announced(self, response) -> int:
        total = int(response.headers.get("content-length", 0))
        if self.max_bytes is not None and total > self.max_bytes:
            raise RuntimeError(
                f"the file is {total} bytes, over the {self.max_bytes}-byte limit"
            )
        return total

    async def _write(self, response, total: int) -> None:
        downloaded = 0
        with open(self.path, "wb") as f:
            async for chunk in response.aiter_bytes(chunk_size=65536):
                downloaded += len(chunk)
                if self.max_bytes is not None and downloaded > self.max_bytes:
                    raise RuntimeError(f"the file is over the {self.max_bytes}-byte limit")
                # to_thread: a 64KB write stalls on slow media
                # (SD cards) and this loop runs for the whole
                # artifact
                await asyncio.to_thread(f.write, chunk)
                if self.progress is not None and total > 0:
                    self.progress(min(int(downloaded * 100 / total), 99))
