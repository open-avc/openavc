"""
Rollback system for failed updates.

Supports both automatic rollback (server crash after update) and
manual rollback (user-initiated via API).

An automatic rollback, in order (``main._roll_back_a_failed_update``): it
stops before touching anything when there is no earlier version the program
that puts one back would take, or on Windows when the kept installer is not
accepted by the signature check an update makes
(``refuse_with_nothing_to_go_back_to``); puts the projects back from the
pre-update backup (``restore_pre_update_data``); then hands the earlier
version to what installs it (``begin_automatic_rollback``), a Windows
installer only once that check accepts it (``_check_kept_installer``). Each stop says why on the start page
(``updater/rollback_stop.py``). Which release a rollback restores is
``updater/rollback_target.py``'s rule.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from openavc.utils.fileio import atomic_write_text, replace_durably
from openavc.utils.spawn import CREATE_NO_WINDOW
from openavc.updater import rollback_stop
from openavc.updater.rollback_stop import RollbackStopped
from openavc.updater.rollback_target import (
    RollbackTarget,
    cached_installers,
    is_installer_of,
    rollback_target,
)
from openavc.utils.version_rule import read_version

log = logging.getLogger(__name__)

PENDING_UPDATE_MARKER = "pending-update"
ROLLBACK_MARKER = "apply-rollback"

# Where the kernel publishes an identity for the running boot. Linux-only,
# which covers the Linux package, the Pi image, Docker and the Android
# appliance — every deployment that gets power-cycled as a matter of course.
BOOT_ID_PATH = "/proc/sys/kernel/random/boot_id"


def _current_boot_id() -> str | None:
    """Identity of the OS boot this process belongs to, or None.

    Used to tell a startup that crashed from one the machine cut short. There
    is no portable way to ask, and Windows and macOS have no answer here at
    all; None means "can't tell", and every caller must stay correct without
    it rather than assume anything.
    """
    try:
        with open(BOOT_ID_PATH, encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def clear_stale_rollback_marker(data_dir: Path) -> bool:
    """Drop a leftover apply-rollback marker at server startup.

    The marker is consumed (and removed) by the root-level wrapper that runs
    before this process on every supported deployment (update-helper.sh via
    ExecStartPre on Linux, the launchd run wrapper on macOS). One still
    present when Python starts was never consumed — the process that wrote
    it didn't exit, or the deployment has no wrapper (dev, Docker). Left in
    place, the next unrelated restart would apply it and silently downgrade
    the install. Returns True if a stale marker was removed.
    """
    marker = data_dir / ROLLBACK_MARKER
    try:
        marker.unlink()
    except FileNotFoundError:
        return False
    except OSError:
        log.exception("Could not remove stale apply-rollback marker at startup")
        return False
    log.warning("Removed stale apply-rollback marker at startup")
    return True


#: Every task the updater registers is named with this, then the version.
UPDATE_TASK_PREFIX = "OpenAVCUpdate-"

#: How long after it is scheduled the installer task is set to start (to the
#: second). The restart door's wait and its longest exit fit inside it
#: (openavc/restart.py), so the server has normally ended by then; an
#: installer that finds it running stops the service itself
#: (installer/setup.iss, PrepareToInstall).
INSTALLER_LEAD_SECONDS = 15

#: How long the leftover-task cleanup may take before startup goes on without it.
LEFTOVER_TASKS_TIMEOUT_SECONDS = 30


def _system32(program: str) -> str:
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    return str(Path(root) / "System32" / program)


def _schtasks() -> str:
    return _system32("schtasks.exe")


# Every OpenAVCUpdate-* task in the root folder that is not running, removed
# one at a time; State is an enum, the same in every language, where
# schtasks' Status column is translated. One line out per task. The folder is
# listed and filtered by name: asked for a name no task has, Get-ScheduledTask
# raises, and PowerShell ends with code 1 even when that is silenced.
_LEFTOVER_TASKS_SCRIPT = (
    "Get-ScheduledTask -TaskPath '\\' | Where-Object { "
    "$_.TaskName -like '" + UPDATE_TASK_PREFIX + "*' -and $_.State -ne 'Running' } | "
    "ForEach-Object { $name = $_.TaskName; try { "
    "Unregister-ScheduledTask -TaskName $name -TaskPath $_.TaskPath -Confirm:$false "
    "-ErrorAction Stop; 'removed ' + $name } catch { 'kept ' + $name + ': ' + "
    "$_.Exception.Message } }"
)


def remove_leftover_update_tasks() -> list[str]:
    """Delete the update tasks earlier runs left registered; return their names.

    Every task named ``OpenAVCUpdate-*`` that is not running goes, whatever
    version or test made it: updaters before this one never deleted theirs,
    so an install updated in-app several times holds one per update, each
    pointing at a cached installer, and a restart can run them again
    (``_launch_installer_via_scheduler``). A running one is kept: at the
    first start after an update it is the installer that just started this
    server, and its own last action deletes it.

    Called at startup before anything can schedule a task (the automatic
    rollback does), and on Windows installs only. Nothing it meets can stop
    the server starting: every failure is logged and the list comes back
    short.
    """
    if sys.platform != "win32":
        return []
    # PSModulePath left out, as installer_signature.read_signature does.
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    try:
        result = subprocess.run(
            [_system32(r"WindowsPowerShell\v1.0\powershell.exe"), "-NoLogo", "-NoProfile",
             "-NonInteractive", "-Command", _LEFTOVER_TASKS_SCRIPT],
            capture_output=True, timeout=LEFTOVER_TASKS_TIMEOUT_SECONDS, env=env,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("Could not look for leftover update tasks: %s", e)
        return []
    removed = []
    for line in result.stdout.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if line.startswith("removed "):
            removed.append(line[len("removed "):])
        elif line.startswith("kept "):
            log.warning("Could not delete leftover update task %s", line[len("kept "):])
    if result.returncode != 0:
        log.warning(
            "Looking for leftover update tasks ended with code %d", result.returncode,
        )
    if removed:
        log.info("Deleted %d leftover update task(s): %s", len(removed), ", ".join(removed))
    return removed


def _launch_installer_via_scheduler(installer: Path, label: str) -> bool:
    """Schedule a one-time Windows task to run the installer INSTALLER_LEAD_SECONDS from now.

    Launching the installer as a direct child via subprocess.Popen does not
    work under NSSM: NSSM walks the service's process tree on exit and kills
    every descendant. Task Scheduler runs the task under taskhostw.exe, in
    its own process tree, completely outside NSSM's awareness.

    We register the task via XML rather than schtasks CLI flags because:
      - schtasks /st truncates seconds (e.g., 22:18:44 -> 22:18:00), which
        can leave the trigger in the past and the task never fires
      - StartWhenAvailable defaults to false via CLI, so a slightly-late
        trigger is silently skipped forever
      - RunLevel via /ru SYSTEM defaults to LeastPrivilege, which can prevent
        the installer from running with full admin rights

    The task's last action deletes the task. Left registered, a one-time
    task with StartWhenAvailable can be run again as a missed start: on one
    Windows install a restart had Task Scheduler run every update task it
    still held, and the oldest installer to finish put that version back in
    place of the current one. The delete runs whether the installer
    succeeded, failed or was missing. The trigger has no end, because one
    that expired before the task could run (the machine slept straight
    after scheduling it) would leave the server exited with nothing to
    install. A task this action did not get to delete is removed by
    ``remove_leftover_update_tasks`` at the next start.
    """
    run_at = (datetime.now() + timedelta(seconds=INSTALLER_LEAD_SECONDS)).strftime("%Y-%m-%dT%H:%M:%S")
    task_name = f"{UPDATE_TASK_PREFIX}{label}"
    delete_task = xml_escape(f'/delete /f /tn "{task_name}"')

    xml = f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>OpenAVC</Author>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <StartBoundary>{run_at}</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Settings>
    <StartWhenAvailable>true</StartWhenAvailable>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <Enabled>true</Enabled>
  </Settings>
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Actions Context="Author">
    <Exec>
      <Command>{installer}</Command>
      <Arguments>/VERYSILENT /SUPPRESSMSGBOXES /NORESTART</Arguments>
    </Exec>
    <Exec>
      <Command>{_schtasks()}</Command>
      <Arguments>{delete_task}</Arguments>
    </Exec>
  </Actions>
</Task>'''

    xml_path = installer.parent / f"_{task_name}.xml"
    try:
        xml_path.write_text(xml, encoding="utf-16")
        subprocess.run(
            ["schtasks", "/create", "/f", "/tn", task_name, "/xml", str(xml_path)],
            check=True, capture_output=True, text=True, timeout=30,
            creationflags=CREATE_NO_WINDOW,
        )
        log.info("Scheduled installer task '%s' to run at %s", task_name, run_at)
        return True
    except subprocess.CalledProcessError as e:
        log.error("Failed to schedule installer task: %s", e.stderr.strip() if e.stderr else e)
        return False
    except (OSError, subprocess.TimeoutExpired) as e:
        log.error("Failed to schedule installer task: %s", e)
        return False
    finally:
        xml_path.unlink(missing_ok=True)


def write_pending_marker(
    data_dir: Path,
    from_version: str,
    to_version: str,
    backup_path: Path | None = None,
) -> None:
    """Write a marker file before applying an update.

    The marker is the question "did the new version get itself running?" left
    on disk. It is cleared the moment the engine finishes starting, so one
    still present at startup says the previous boot never got that far.
    ``backup_path`` records the pre-update backup zip so that rollback can
    restore user data from it, and ``boot`` records which OS boot the attempt
    counter belongs to (see ``record_startup_attempt``).
    """
    marker_path = data_dir / PENDING_UPDATE_MARKER
    marker_data = {
        "from_version": from_version,
        "to_version": to_version,
        "attempts": 0,
    }
    boot = _current_boot_id()
    if boot is not None:
        marker_data["boot"] = boot
    if backup_path is not None:
        marker_data["backup"] = str(backup_path)
    atomic_write_text(marker_path, json.dumps(marker_data), 0o644)
    log.info("Wrote pending-update marker: %s -> %s", from_version, to_version)


def read_pending_marker(data_dir: Path) -> dict | None:
    """Read the pending-update marker if it exists."""
    marker_path = data_dir / PENDING_UPDATE_MARKER
    if not marker_path.exists():
        return None
    try:
        data = json.loads(marker_path.read_text(encoding="utf-8"))
        return data
    except (json.JSONDecodeError, OSError) as e:
        log.warning("Failed to read pending-update marker: %s", e)
        return None


def record_startup_attempt(data_dir: Path) -> int:
    """Count this boot as one attempt at starting the updated version.

    Returns the number of consecutive startups **within the current OS boot**
    that failed to get the engine up; at 2 the caller rolls back.

    Scoping the count to one boot is what keeps a power cut from being read as
    a crash. A version that genuinely cannot run is relaunched immediately by
    whatever supervises it — systemd, NSSM, the appliance shell — so it fails
    twice inside the same boot within seconds, which is the signal rollback
    exists for. A panel that loses power mid-startup, or is rebooted by the
    person who just installed the update, comes back on a NEW boot, and that
    tells us nothing about the version, so the count starts again.

    Where the boot cannot be identified (Windows, macOS: no /proc) every
    startup counts, which is what this did everywhere before. That is safe now
    only because the marker is cleared the moment the engine starts: a restart
    after a successful start no longer finds a marker to count against. A
    power cut or a restart of the computer during the first start does count
    there, so the next start rolls the update back; ``docs/updates.md``
    (Automatic Rollback) says so for each install type.
    """
    marker_path = data_dir / PENDING_UPDATE_MARKER
    data = read_pending_marker(data_dir)
    if data is None:
        return 0

    boot = _current_boot_id()
    recorded = data.get("boot")
    same_boot = boot is None or recorded is None or boot == recorded
    if same_boot:
        data["attempts"] = data.get("attempts", 0) + 1
    else:
        log.info(
            "Machine restarted since the last startup attempt on this update; "
            "counting it as the first attempt rather than a crash",
        )
        data["attempts"] = 1
        data["boot"] = boot

    atomic_write_text(marker_path, json.dumps(data), 0o644)
    return data["attempts"]


def clear_pending_marker(data_dir: Path) -> None:
    """Remove the pending-update marker (server started successfully)."""
    marker_path = data_dir / PENDING_UPDATE_MARKER
    if marker_path.exists():
        marker_path.unlink()
        log.info("Cleared the pending-update marker")


class UpdateCannotUpdate(Exception):
    """The first start after an update went on without its update checks."""


def settle_before_rollback(data_dir: Path) -> None:
    """Settle the update the automatic rollback is about to undo, on the new
    version, which it reached (the update manager's start does,
    ``update_run.settle``): the version it goes back to then reads it as
    reverted, whatever release that is, even when the first start crashed
    before it settled anything. A settle that fails is logged: the rollback
    goes on."""
    try:
        from openavc.updater.manager import UpdateManager

        UpdateManager(data_dir=data_dir)
    except Exception:
        log.exception("Could not record the update before rolling it back")


def confirm_startup(data_dir: Path, updates, went_without=()) -> None:
    """Clear the pending-update marker once the engine is running.

    Called from ``main._initialize_engine`` the moment ``engine.start()``
    returns: the new version imported, loaded the project, brought up devices
    and plugins, and the HTTP listener was already serving before any of that.
    That is a direct observation that the update can run, and it is the whole
    test — this used to be a 60-second timer instead, which measured whether
    anybody touched the box rather than whether the new version worked, and on
    an appliance (restarted by its supervisor, power-cycled in a room) it
    reverted good updates as a matter of course.

    The marker is always cleared (so the attempt counter can't trip on a later
    restart), but only an update that applied is logged as a success:
    ``updates`` is the update manager, whose ``last_update_applied`` is how
    this start settled the last run (``update_run.settle``; None, as when the
    update checks did not start, is not applied), so a marker that survived a
    *failed* apply (the helper aborted, version unchanged) never logs
    "confirmed successful" against the target it never reached.

    A confirmed update is also when the update cache is trimmed to what can
    still be used (``_trim_update_cache``).

    ``went_without`` is the parts the start went on past
    (``StartRun.problems``); one of them can keep the update from being
    confirmed (``_refuse_without_update_checks``).
    """
    from openavc.version import __version__

    marker = read_pending_marker(data_dir)
    if not marker:
        return
    _refuse_without_update_checks(marker, went_without)
    started = _marker_written_at(data_dir)
    clear_pending_marker(data_dir)
    from_version = marker.get("from_version", "")
    to_version = marker.get("to_version", "")
    if updates is not None and updates.last_update_applied:
        log.info(
            "Update confirmed successful after startup (v%s -> v%s)",
            from_version, __version__,
        )
        _trim_update_cache(data_dir, from_version, started)
    else:
        log.warning(
            "Update to v%s did not take effect (still running v%s); "
            "cleared stale pending-update marker",
            to_version, __version__,
        )


def _refuse_without_update_checks(marker: dict, went_without) -> None:
    """THE rule for which part that did not start keeps a new version from
    being confirmed: only the update checks. A version that cannot look for
    updates cannot take the one that fixes it, from the IDE or the cloud, so
    that start fails (``UpdateCannotUpdate``, its sentence on the start page)
    and the next start rolls the update back. Any other part (a plugin, a
    script, the driver library) is the integrator's to fix and still
    confirms the update."""
    from openavc.core.engine_lifecycle import UPDATE_CHECKS

    if any(problem.stage == UPDATE_CHECKS.stage for problem in went_without):
        raise UpdateCannotUpdate(
            f"The update checks did not start on this version ({marker.get('to_version')}), "
            "so it could not take the update that fixes it. "
            f"The next start goes back to {marker.get('from_version')}."
        )


def prune_installer_cache(
    data_dir: Path, from_version: str, written_by: float | None = None,
) -> list[str]:
    """Windows: delete the cached installers no rollback can use; return their names.

    Every in-app update downloads its installer into ``update-cache``, and
    every installer copies itself there as well (``CacheInstallerForRollback``
    in setup.iss). Nothing else ever deleted one, so a PC updated a dozen times
    held a dozen installers and hundreds of MB. A rollback needs two: the
    running version's own (the target of a rollback after the next update) and
    the one ``rollback_target`` names, the version this update came from.
    Those stay and the rest go, so Rollback offers ``from_version`` afterwards.

    When ``from_version`` has no installer here, the newest earlier one stays,
    which is what Rollback offers. So does one written after
    ``written_by``: an update the cloud pushed while the engine started may
    have downloaded it and not yet run it. A file whose name does not carry a
    version is not one of ours and is left alone. Called once an update is
    confirmed (``confirm_startup``), when no update or rollback is running.
    Nothing here can stop the server starting: every failure is logged and the
    list comes back short.
    """
    from openavc.version import __version__

    cache_dir = data_dir / "update-cache"
    try:
        installers = cached_installers(cache_dir)
        target = _cache_target(data_dir, from_version, __version__)
    except OSError:
        log.warning("Could not read the installer cache; leaving it as it is", exc_info=True)
        return []
    removed = _remove_cached_files([
        inst for inst in _installers_no_rollback_uses(installers, target, __version__)
        if written_by is None or _written_by(inst, written_by)
    ])
    if removed:
        log.info(
            "Removed %d cached installer(s) no rollback uses: %s",
            len(removed), ", ".join(removed),
        )
    return removed


def _marker_written_at(data_dir: Path) -> float | None:
    """When the pending-update marker was last written: at the latest, the
    start of this boot, which counts its attempt before anything can download."""
    try:
        return (data_dir / PENDING_UPDATE_MARKER).stat().st_mtime
    except OSError:
        return None


def _trim_update_cache(data_dir: Path, from_version: str, started: float | None) -> None:
    """After a confirmed update, what was written before ``started``: on
    Windows the installers no rollback uses (``prune_installer_cache``),
    elsewhere the update archives (``prune_update_archives``).

    A failure in it never reaches startup, whatever the cache holds.
    """
    try:
        if sys.platform == "win32":
            prune_installer_cache(data_dir, from_version, written_by=started)
        elif started is not None:
            prune_update_archives(data_dir, written_by=started)
    except Exception:
        log.exception("Could not trim the update cache")


# The records that name an archive the root helper will still apply: the
# instruction it reads on the next start, and the one it set aside to retry.
_ARCHIVE_RECORDS = ("apply-update.json", "apply-update.retry")


def prune_update_archives(data_dir: Path, written_by: float) -> list[str]:
    """Linux and macOS: delete the update archives and their ``.sig``; return their names.

    Every in-app update downloads its ``.tar.gz`` and the archive's ``.sig``
    into ``update-cache``, and the root helper that applies it
    (update-helper.sh, openavc-macos-run.sh) never deletes them. A rollback on
    these platforms restores the ``.previous`` tree, never an archive, so once
    an update is confirmed none is used again, except one the helper will
    still apply: an archive ``apply-update.json`` or ``apply-update.retry``
    names stays, with its ``.sig``. So does a file written after
    ``written_by``: an update the cloud pushed while the engine started may
    still be downloading it, under its final name. A record that cannot be
    read leaves every archive in place. Nothing here can stop the server
    starting.
    """
    keep = _archives_still_named(data_dir)
    if keep is None:
        log.warning("An update record could not be read; leaving the update archives as they are")
        return []
    cache_dir = data_dir / "update-cache"
    try:
        archives = [*cache_dir.glob("*.tar.gz"), *cache_dir.glob("*.tar.gz.sig")]
    except OSError:
        log.warning("Could not read the update cache; leaving it as it is", exc_info=True)
        return []
    removed = _remove_cached_files(sorted(
        a for a in archives
        if a.name.removesuffix(".sig") not in keep and _written_by(a, written_by)
    ))
    if removed:
        log.info("Removed %d update archive file(s) no longer used: %s", len(removed), ", ".join(removed))
    return removed


def _written_by(path: Path, moment: float) -> bool:
    try:
        return path.stat().st_mtime <= moment
    except OSError:
        return False


def _archives_still_named(data_dir: Path) -> set[str] | None:
    """The file names of the archives an update record names; None when a
    record is there but cannot be read."""
    names: set[str] = set()
    for record in _ARCHIVE_RECORDS:
        path = data_dir / record
        if not path.exists():
            continue
        try:
            artifact = json.loads(path.read_text(encoding="utf-8")).get("artifact") or ""
        except (OSError, ValueError, AttributeError):
            return None
        names.add(Path(str(artifact)).name)
    return names


def _installers_no_rollback_uses(
    installers: list[Path], target: RollbackTarget | None, running: str,
) -> list[Path]:
    """All but the running version's installer and ``target``'s, the one a
    rollback restores (``rollback_target``)."""
    running_version = read_version(running)
    return [
        inst for inst in installers
        if not is_installer_of(inst, running_version) and (target is None or inst != target.path)
    ]


def _remove_cached_files(installers: list[Path]) -> list[str]:
    """Delete each cached file; return the names that went. One that cannot
    be deleted (an installer still running holds its file open) is logged and kept."""
    removed = []
    for inst in installers:
        try:
            inst.unlink()
        except OSError as e:
            log.warning("Could not remove cached file %s: %s", inst.name, e)
        else:
            removed.append(inst.name)
    return removed


def check_rollback_needed(data_dir: Path) -> bool:
    """Check if automatic rollback should be triggered.

    Called early in server startup. A marker still on disk means the previous
    startup never got the engine running (``confirm_startup`` clears it as
    soon as it does), so the count here is a count of failed startups, not of
    restarts. Returns True at 2 within one OS boot — see
    ``record_startup_attempt`` for why the boot matters.

    Never for an update that did not apply (``checker.update_applied``): the
    update helper refuses a release it cannot apply before anything moves,
    leaving the version that was running and the copy an earlier update kept,
    so a rollback then would install that older copy rather than undo the
    update.
    """
    from openavc.updater.checker import update_applied
    from openavc.version import __version__

    marker = read_pending_marker(data_dir)
    if marker is None:
        return False

    attempts = record_startup_attempt(data_dir)
    from_version = str(marker.get("from_version") or "")
    to_version = str(marker.get("to_version") or "")
    if attempts >= 2 and not update_applied(__version__, from_version, to_version):
        log.warning(
            "v%s has failed to start again, but the update to v%s never applied, "
            "so there is nothing to roll back.",
            __version__, to_version,
        )
        return False
    if attempts >= 2:
        log.error(
            "Server has failed to start after update (%s -> %s). "
            "Automatic rollback will be triggered.",
            marker.get("from_version"),
            marker.get("to_version"),
        )
        return True

    log.info(
        "Pending update marker found (attempt %d). "
        "The update is confirmed once the engine finishes starting.",
        attempts,
    )
    return False


def refuse_with_nothing_to_go_back_to(data_dir: Path, app_dir: Path) -> None:
    """The automatic rollback's first step, before any project is put back:
    stop the start when ``rollback_target`` names nothing for the update the
    marker names (on Windows no earlier installer is kept; on Linux and macOS
    the kept copy is missing or one its helper would refuse), or on Windows
    when the installer it names is not accepted by the signature check an
    update makes (``_check_kept_installer``).

    Nothing is touched then. The marker is cleared, so the next start is an
    ordinary start of the new version rather than this stop again: on Windows
    and macOS one power cut during the first start is enough to reach this
    stop, and a version that can run is not kept from running. The start stops with the sentence that
    says so (``RollbackStopped``)."""
    marker = read_pending_marker(data_dir) or {}
    sentence = _why_nothing_to_go_back_to(data_dir, app_dir, marker)
    if sentence is None:
        return
    log.error("The automatic rollback stopped before it changed anything: %s", sentence)
    clear_pending_marker(data_dir)
    raise RollbackStopped(sentence)


def _why_nothing_to_go_back_to(data_dir: Path, app_dir: Path, marker: dict) -> str | None:
    """The sentence the start stops with when the automatic rollback for
    ``marker`` has nothing it may go back to; None when it has."""
    from openavc.updater.installer_signature import InstallerSignatureError

    target = _automatic_target(data_dir, app_dir, marker)
    if target is None:
        return rollback_stop.nothing_to_go_back_to(marker)
    if sys.platform == "win32":
        try:
            _check_kept_installer(target)
        except InstallerSignatureError as e:
            return rollback_stop.installer_not_accepted(marker, e.problem)
    return None


def _automatic_target(data_dir: Path, app_dir: Path, marker: dict) -> RollbackTarget | None:
    """What the automatic rollback for the update ``marker`` names restores:
    ``perform_rollback``'s installer on Windows, the kept copy elsewhere."""
    from_version = str(marker.get("from_version") or "") or None
    leaving = str(marker.get("to_version") or "")
    if sys.platform == "win32":
        return _cache_target(data_dir, from_version, leaving)
    return rollback_target(sys.platform, _kept_copy(app_dir), from_version, leaving=leaving)


def begin_automatic_rollback(data_dir: Path) -> None:
    """The automatic rollback's last step, the projects back: hand the
    earlier version to what installs it (``perform_rollback``). One that
    could not be handed over stops the start, saying so, with the marker
    kept, so the next start tries again (``RollbackStopped``)."""
    from openavc.updater.installer_signature import InstallerSignatureError

    try:
        if perform_rollback(data_dir, automatic=True):
            return
        why = None
    except InstallerSignatureError as e:
        why = e.problem
    raise RollbackStopped(rollback_stop.not_started(read_pending_marker(data_dir) or {}, why))


def restore_pre_update_data(data_dir: Path, project_path: Path | None = None) -> bool:
    """Restore user data from the pre-update backup during automatic rollback.

    Must run BEFORE the code rollback is initiated, while the version that
    applied the update is still executing: the rolled-back code may predate
    the running version's project-format migrations (and this function), so
    the data restore has to happen on this side of the code swap. Manual
    rollback deliberately does NOT restore data — the operator may roll back
    long after a confirmed update, and edits made since must not be silently
    discarded.

    **When the projects cannot be put back.** A backup that is missing or
    cannot be read changes nothing, and no later start can change that: the
    rollback goes on with the projects as the update left them, as a
    rollback by hand does, and the log says they were not put back. A backup
    whose files could not all be written back stops the rollback
    (``RollbackStopped``, its text the sentence the start stops with): the
    earlier version is not put back on what the failed one left, and the
    next start tries again, keeping what this one set aside.
    """
    marker = read_pending_marker(data_dir)
    if marker is None:
        return False
    backup = _find_pre_update_backup(data_dir, marker)
    if backup is None:
        _not_put_back(marker, "the backup taken before the update is missing")
        return False

    from openavc.updater.backup import BackupNotReadable, restore_user_data
    log.warning("Restoring user data from pre-update backup: %s", backup.name)
    try:
        return restore_user_data(data_dir, backup, project_path=project_path)
    except BackupNotReadable:
        log.exception("The pre-update backup %s could not be read", backup.name)
        _not_put_back(marker, "the backup taken before the update could not be read")
        return False
    except Exception as exc:
        log.exception("The projects could not be put back from %s", backup.name)
        raise RollbackStopped(rollback_stop.projects_not_put_back(marker, _worded(exc))) from exc


def _not_put_back(marker: dict, reason: str) -> None:
    log.warning(
        "The projects were not put back: %s. Going back to v%s with the projects as v%s left them.",
        reason, marker.get("from_version") or "unknown", marker.get("to_version") or "unknown",
    )


def _worded(exc: Exception) -> str | None:
    """Why a file could not be written back, and what to do, in words; None
    when the error has none."""
    from openavc.api.error_messages import worded_write_failure
    from openavc.updater.backup import RestoreFailed

    return worded_write_failure(exc.cause if isinstance(exc, RestoreFailed) else exc)


def _find_pre_update_backup(data_dir: Path, marker: dict) -> Path | None:
    """Locate the backup zip for the update being rolled back."""
    recorded = marker.get("backup")
    if recorded:
        path = Path(recorded)
        if path.is_file():
            return path
        log.warning("Pre-update backup recorded in marker is missing: %s", recorded)
    # Marker written by an older version (no backup field): fall back to the
    # newest backup taken before an update from the version we're rolling back to.
    from_version = marker.get("from_version")
    if not from_version:
        return None
    from openavc.updater.backup import update_backups_from
    candidates = update_backups_from(data_dir, from_version)
    return candidates[-1] if candidates else None


def _macos_previous_bundle(app_dir: Path) -> Path | None:
    """The ``OpenAVC.app.previous`` snapshot the macOS rollback restores.

    The launchd update wrapper snapshots the whole ``.app`` bundle to
    ``<bundle>.previous`` before swapping in an update, so rollback restores
    that. ``app_dir`` resolves *inside* the bundle (``sys._MEIPASS``), so walk
    up to the enclosing ``.app`` and name its sibling snapshot. Returns None
    when not running from a ``.app`` (e.g. source/dev).
    """
    for parent in (app_dir, *app_dir.parents):
        if parent.name.endswith(".app"):
            return parent.parent / f"{parent.name}.previous"
    return None


def can_rollback(app_dir: Path) -> bool:
    """Whether this system has a release to roll back to: ``rollback_target``
    names one. The Updates card offers Rollback, and a person's Rollback
    runs, only then."""
    return _target_here(app_dir) is not None


def _target_here(app_dir: Path) -> RollbackTarget | None:
    """The release a Rollback a person starts restores, from the release
    running: on Windows from the installer cache in the data folder,
    elsewhere the copy kept beside the installation (``_kept_copy``)."""
    from openavc.version import __version__

    if sys.platform == "win32":
        from openavc.system_config import get_system_config
        return _cache_target(get_system_config().data_dir, None, __version__)
    return rollback_target(sys.platform, _kept_copy(app_dir), leaving=__version__)


def _kept_copy(app_dir: Path) -> Path | None:
    """Where Linux and macOS keep the earlier installation a rollback
    restores: on macOS the ``OpenAVC.app.previous`` bundle the launchd
    wrapper snapshots, on Linux ``<app_dir>.previous``."""
    if sys.platform == "darwin":
        return _macos_previous_bundle(app_dir)
    return app_dir.parent / f"{app_dir.name}.previous"


def _cache_target(data_dir: Path, from_version: str | None, leaving: str) -> RollbackTarget | None:
    """The cached installer a Windows rollback leaving ``leaving`` runs
    (``rollback_target``): the card's, the run's and the trim's."""
    return rollback_target("win32", data_dir / "update-cache", from_version, leaving=leaving)


def _check_kept_installer(target: RollbackTarget) -> None:
    """Refuse the kept installer ``target`` names unless it carries OpenAVC
    LLC's signature: the check an update makes of the installer it downloaded
    (``installer_signature.check_installer``), worded for a rollback. Raises
    ``InstallerSignatureError``.

    One refused for what the file is (not signed, changed since it was signed,
    signed by someone else) is deleted, as a refused download is, so neither
    the Updates card nor a later rollback offers it again. One whose signature
    this machine could not confirm stays for another try: it is the only copy.
    Blocking (PowerShell): it can wait on a revocation list."""
    from openavc.updater.installer_signature import InstallerSignatureError, check_installer

    try:
        check_installer(target.path, target.version, rollback=True)
    except InstallerSignatureError as e:
        if e.of_the_file:
            _remove_cached_files([target.path])
        raise


def perform_rollback(
    data_dir: Path,
    from_version: str | None = None,
    to_version: str | None = None,
    automatic: bool = False,
) -> bool:
    """Restore the previous version of OpenAVC.

    Called automatically when the server crashes after an update (attempts >= 2),
    or manually via the REST API. Blocking: on Windows the kept installer's
    signature is checked first, and a refusal raises
    ``InstallerSignatureError`` with nothing scheduled.

    ``from_version``/``to_version`` are used as given when the caller supplies
    them (the manual API path knows both directly). Otherwise they fall back to
    the pending-update marker, which is the source for the automatic path. The
    marker is gone by the time a manual rollback runs (it's cleared once an
    update is confirmed), so without the override both would read "unknown".

    ``automatic`` says which of the two callers this is, and only the log line
    reads it. Both paths land here, and the message used to assert the new
    version "failed after update" either way -- so a deliberate rollback a
    person asked for was recorded in the log as a crash. That reads as a fault
    to whoever opens the log later, which is exactly when it misleads.

    Returns True if rollback was initiated, False if no previous version available.
    """
    if from_version is None or to_version is None:
        marker = read_pending_marker(data_dir)
        if from_version is None:
            from_version = marker.get("from_version", "unknown") if marker else "unknown"
        if to_version is None:
            to_version = marker.get("to_version", "unknown") if marker else "unknown"

    if sys.platform == "win32":
        return _rollback_windows(data_dir, from_version, to_version, automatic)
    else:
        return _rollback_linux(data_dir, from_version, to_version, automatic)


def _rollback_reason(automatic: bool, from_version: str, to_version: str) -> str:
    """One sentence naming why a rollback is happening, for the log."""
    if automatic:
        return f"v{to_version} failed to start after updating from v{from_version}"
    return f"requested: leaving v{to_version} and restoring v{from_version}"


def _rollback_windows(
    data_dir: Path, from_version: str, to_version: str, automatic: bool = False,
) -> bool:
    """Rollback on Windows by re-running the cached installer
    ``rollback_target`` names, leaving ``to_version``, once its signature is
    accepted (``_check_kept_installer``, which raises when it is not)."""
    target = _cache_target(data_dir, from_version, to_version)
    if target is None:
        log.error("Rollback failed: no installer for a release before v%s is kept", to_version)
        return False
    _check_kept_installer(target)
    installer = target.path
    log.warning(
        "Rollback (%s): scheduling cached installer %s -- %s",
        "automatic" if automatic else "manual",
        installer.name,
        _rollback_reason(automatic, from_version, to_version),
    )

    if not _launch_installer_via_scheduler(installer, f"rollback-{from_version}"):
        return False
    # Cleared only once the installer is set to run: a start that could not
    # schedule it keeps the marker, and the next start tries again.
    clear_pending_marker(data_dir)
    return True


def _write_rollback_marker(data_dir: Path, text: str) -> None:
    """Stage-and-rename so a failed write can't leave the marker behind: the
    helper consumes it unconditionally on the next service start, so a marker
    that exists while the caller reports failure (and keeps running) would
    silently downgrade on a later unrelated restart."""
    tmp = data_dir / f"{ROLLBACK_MARKER}.tmp"
    try:
        tmp.write_text(text, encoding="utf-8")
        replace_durably(tmp, data_dir / ROLLBACK_MARKER)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def name_project_for_put_back(data_dir: Path, project_path: Path) -> None:
    """Name the running project in the marker of the rollback just asked for,
    so the helper has the saved logins put back into it before the swap
    (``put_back_logins``, as in ``UpdateManager._apply_linux``'s instruction).
    For a rollback a person asked for: the start behind an automatic one has
    put them back already. Windows writes no marker, so nothing is named."""
    if not (data_dir / ROLLBACK_MARKER).exists():
        return
    try:
        _write_rollback_marker(data_dir, json.dumps({"put_back_logins": str(project_path)}))
    except OSError as e:
        log.warning("The rollback marker does not name the project, so only this stop puts the logins back: %s", e)


def _rollback_linux(
    data_dir: Path, from_version: str, to_version: str, automatic: bool = False,
) -> bool:
    """Write a rollback instruction for the ExecStartPre helper script.

    The actual rollback (swapping /opt/openavc.previous back into place) is
    performed by update-helper.sh which runs as root before the service starts,
    bypassing ProtectSystem=strict. The caller must exit the process after this
    returns True so systemd restarts the service and triggers the helper script.
    """
    try:
        _write_rollback_marker(data_dir, "")
    except OSError as e:
        log.error("Rollback failed: could not write rollback marker: %s", e)
        return False

    log.warning(
        "Rollback marker written (%s) -- %s. "
        "Rollback will apply on next service start.",
        "automatic" if automatic else "manual",
        _rollback_reason(automatic, from_version, to_version),
    )
    clear_pending_marker(data_dir)
    return True


def rollback_target_version(app_dir: Path) -> str:
    """The version a Rollback a person starts restores, for the Updates card
    and the run's history row: ``rollback_target``'s, never update history
    (which can name the release just left, or one with no installer kept).
    "" when there is none, or the kept copy does not say its version; whether
    Rollback is offered is ``can_rollback``'s answer, so "" alone never means
    it cannot run."""
    target = _target_here(app_dir)
    return target.version if target else ""
