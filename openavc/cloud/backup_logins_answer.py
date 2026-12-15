"""What the cloud's requests carry about the project's logins
(core/cloud_backup_logins): a backup's sealed logins on get_project, and on
an applied config push the logins a template deploy came with, filed where
the project marks one and nothing is saved here (``take_deploy_logins``), the
restored backup's sealed logins kept while the
project marks a login this system has nothing saved for (a device on a driver
not installed yet included: ``BackupLogins.lacks_logins``), what
waits, and the replaced project's sealed logins for the cloud's copy of it.

``host`` is the engine (``backup_logins``, ``logins_waiting``, ``project``),
or None on a
handler that takes no part in logins (the simulator's). Neither ever fails
the request it rides on: a failure is logged and the answer goes without.
"""

from __future__ import annotations

import json
from typing import Any

from openavc.cloud.answer import PUSH_ANSWER_ROOM
from openavc.cloud.protocol import MAX_EMBED_BYTES
from openavc.utils.logger import get_logger

log = get_logger(__name__)


def backup_logins_of(host: Any, project_json: Any, asked: bool) -> dict[str, Any]:
    """What a backup's get_project carries about the project's logins, when
    it ``asked``: them sealed with the backup passphrase, when backups
    include logins and it holds any saved here, and whether it holds any."""
    if host is None or not asked:
        return {}
    backup_logins = host.backup_logins
    try:
        sealed = backup_logins.bundle_for(project_json)
        held = {"holds_logins": backup_logins.holds_logins(project_json)}
        return {**held, "sealed_logins": sealed} if sealed else held
    except Exception:
        log.exception("The project's logins could not be sealed for the backup; it goes without them")
        return {}


async def take_deploy_logins(host: Any, payload: dict[str, Any]) -> None:
    """After an applied push: file the logins it came with (config_push's
    ``logins``, a template deploy's) through the engine, which keeps only what
    the project marks and nothing here has yet. A failure is logged and the
    devices wait for their logins, as when none came."""
    if host is None or not payload["logins"]:
        return
    from openavc.core.login_bundle import found_in

    try:
        await host.take_pushed_logins(found_in(payload["logins"]))
    except Exception:
        log.exception("Config push applied; the logins it came with could not be saved on this system")


def push_logins(host: Any, payload: dict[str, Any], previous: dict[str, Any] | None) -> dict[str, Any]:
    """After an applied push: a restored backup's sealed logins are kept
    while the new project marks a login this system lacks, and forgotten
    otherwise (another project arrived); and what the push asked about its
    logins, for its answer."""
    if host is None:
        return {}
    try:
        waiting = host.logins_waiting()
        kept = _keep_restored(host, payload["sealed_logins"])
        answer: dict[str, Any] = {}
        if payload["report_logins_needed"]:
            answer["needs_login"] = waiting
            answer["sealed_logins_waiting"] = kept
        if payload["include_sealed_logins"] and previous:
            answer.update(_previous_sealed(host.backup_logins, previous))
        return answer
    except Exception:
        log.exception("Config push applied; what it left waiting for a login could not be read")
        return {}


def _previous_sealed(backup_logins: Any, previous: dict[str, Any]) -> dict[str, Any]:
    """The replaced project's sealed logins, when they fit beside its copy."""
    sealed = backup_logins.bundle_for(previous)
    room = MAX_EMBED_BYTES - PUSH_ANSWER_ROOM - len(json.dumps(previous))
    return {"previous_sealed_logins": sealed} if sealed and len(sealed) <= room else {}


def _keep_restored(host: Any, sealed: Any) -> bool:
    """Keep ``sealed`` (a restored backup's sealed logins) while the project
    marks a login this system has nothing saved for, a device on a driver or
    a plugin not installed yet included; forget any kept before. Whether they
    are kept."""
    backup_logins = host.backup_logins
    if _carries(sealed) and _lacks_a_login(host):
        from openavc.core.login_bundle import BundleUnreadable

        try:
            backup_logins.keep_restored(sealed)
            return True
        except BundleUnreadable:
            log.warning("A restored backup's sealed logins could not be read; they are not kept")
    backup_logins.drop_restored()
    return False


def _lacks_a_login(host: Any) -> bool:
    """Whether the running project marks a login this system has nothing
    saved for (``BackupLogins.lacks_logins``)."""
    project = host.project
    return project is not None and host.backup_logins.lacks_logins(project)


def _carries(sealed: Any) -> bool:
    return isinstance(sealed, str) and sealed != ""
