"""What the cloud's requests carry about the project's logins
(core/cloud_backup_logins): a backup's sealed logins on get_project, and on
an applied config push the restored backup's sealed logins kept while
anything waits for them, what waits, and the replaced project's sealed
logins for the cloud's copy of it.

``host`` is the engine (``backup_logins``, ``logins_waiting``), or None on a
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


def push_logins(host: Any, payload: dict[str, Any], previous: dict[str, Any] | None) -> dict[str, Any]:
    """After an applied push: a restored backup's sealed logins are kept
    while the new project leaves anything waiting for a login, and forgotten
    otherwise (another project arrived); and what the push asked about its
    logins, for its answer."""
    if host is None:
        return {}
    try:
        waiting = host.logins_waiting()
        kept = _keep_restored(host.backup_logins, payload["sealed_logins"], waiting)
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


def _keep_restored(backup_logins: Any, sealed: Any, waiting: dict[str, Any]) -> bool:
    """Keep ``sealed`` (a restored backup's sealed logins) when anything
    waits for a login; forget any kept before. Whether they are kept."""
    if _carries(sealed) and any(waiting.values()):
        from openavc.core.login_bundle import BundleUnreadable

        try:
            backup_logins.keep_restored(sealed)
            return True
        except BundleUnreadable:
            log.warning("A restored backup's sealed logins could not be read; they are not kept")
    backup_logins.drop_restored()
    return False


def _carries(sealed: Any) -> bool:
    return isinstance(sealed, str) and sealed != ""
