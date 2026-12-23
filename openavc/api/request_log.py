"""What the web server's request log leaves out.

The request log has a line for each request: the address it came from, what it
asked for and the result (uvicorn's ``uvicorn.access`` logger, sent to the log
file by utils/logger.py). Two kinds are left out of it:

- **A device's update** (``/api/push/``). It is the device talking, so it is in
  that device's traffic, which is held in memory and never written to disk.
- **A check this computer makes of its own server every few seconds**, when it
  was answered: whether the server is up (the tray icon, the menu bar, Docker)
  and when the system's own screen should dim. They were most of the log. One
  that failed is kept, and so is one from another address.
"""

from __future__ import annotations

import logging

from openavc.transport.endpoint import is_loopback
from openavc.transport.http_listener import PUSH_PREFIX

ROUTINE_CHECKS = ("/api/health", "/api/startup-status", "/api/system/display-idle")


class LeftOut(logging.Filter):
    """Drops the requests above. uvicorn hands each line over as ``(client,
    method, path, http_version, status)``; anything else is kept."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) != 5:
            return True
        client, _method, path, _version, status = args
        if str(path).startswith(PUSH_PREFIX):
            return False
        # The client is its address and port, "127.0.0.1:52100".
        own = path in ROUTINE_CHECKS and is_loopback(str(client).rpartition(":")[0])
        return not (own and status == 200)


def leave_out_routine_requests() -> None:
    """Apply it to the web server's request log. Safe to call at every start."""
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, LeftOut) for f in access.filters):
        access.addFilter(LeftOut())
