"""`openavc --put-back-logins`: the logins back into the project files.

For going back to an earlier version where the app has no Rollback. On Docker
that is the only way back: the image tag is changed by hand, and the earlier
version starts on the same data. It reads every login from the project file,
which since the login file holds the saved-login marker in their place, so it
would send the marker to the equipment as each password. Rollback in the app
(and the automatic one) avoids that by writing each saved login back first
(`core.device_logins.put_back_for_rollback`); this runs the same put-back by
hand, then exits without starting a server.

It refuses while OpenAVC answers on its port: the running server would move
the logins out again on its next save. On Docker::

    docker compose stop
    docker compose run --rm openavc --put-back-logins
    (change the image tag back, then)  docker compose up -d

The update helper runs it with the project file named
(``--put-back-logins <file>``, ``put_back_for_helper``) before it puts an
earlier version in place, at whichever start that is (installer/apply-lib.sh,
``put_logins_back``).
"""

from __future__ import annotations

import json
import os
import socket
import threading
from pathlib import Path
from typing import Any

from openavc.config import HTTP_PORT, PROJECT_PATH
from openavc.core.device_logins import put_back_for_rollback
from openavc.core.saved_markers import ANY, is_marker
from openavc.system_config import get_data_dir


#: How long the helper's put-back may take. The helper waits for it, and the
#: server, whichever version, starts after the helper.
HELPER_SECONDS = 60


def _server_answers(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def _markers(node: Any) -> int:
    """How many values under ``node`` say saved on this system: a login's, and
    a stream key's or password's saved in a macro step or a control."""
    if isinstance(node, dict):
        node = list(node.values())
    if isinstance(node, list):
        return sum(_markers(child) for child in node)
    return int(is_marker(node, ANY))


def _markers_in(path: Path) -> int:
    try:
        return _markers(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return 0


def _logins(count: int) -> str:
    return f"{count} login" if count == 1 else f"{count} logins"


def _put_back(project: Path) -> tuple[int, int]:
    """Put the logins back into ``project`` and the Project Library copies:
    how many were saved on the system before, and how many still say so."""
    data_dir = get_data_dir()
    files = [project] + sorted((data_dir / "saved_projects").glob("*/project.avc"))
    before = sum(_markers_in(f) for f in files)
    put_back_for_rollback(data_dir, project)
    return before, sum(_markers_in(f) for f in files)


def _give_up() -> None:
    print(f"The logins were not put back within {HELPER_SECONDS} seconds.", flush=True)
    os._exit(1)


def put_back_for_helper(project: str) -> int:
    """The update helper's: into the project file it names, which the server
    that asked for the earlier version ran. The helper runs before the server
    starts, so nothing is asked of the port: whatever answers there is some
    other program."""
    limit = threading.Timer(HELPER_SECONDS, _give_up)
    limit.daemon = True
    limit.start()
    before, left = _put_back(Path(project))
    limit.cancel()
    if before:
        print(f"Put back {before - left} of {_logins(before)} for the earlier version.")
    return 1 if left and left == before else 0


def main() -> int:
    if _server_answers(HTTP_PORT):
        print(
            f"OpenAVC is still running (port {HTTP_PORT} answers). Stop it first, "
            "then run this again. On Docker: docker compose stop"
        )
        return 1

    before, left = _put_back(Path(PROJECT_PATH))

    if before == 0:
        print("No login here is saved on the system. Nothing to put back.")
        return 0
    if left:
        rest = (
            "1 has nothing saved on this system and still says saved on this system: "
            "enter it again after going back."
            if left == 1 else
            f"{left} have nothing saved on this system and still say saved on this system: "
            "enter them again after going back."
        )
        print(f"Put back {before - left} of {_logins(before)}. {rest}")
        return 1 if left == before else 0
    print(
        f"Put back {_logins(before)} into the project files. Start the earlier version now; "
        "on Docker, change the image tag back, then docker compose up -d."
    )
    return 0
