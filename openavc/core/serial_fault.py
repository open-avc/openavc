"""THE device card's words for a serial port that fails: one the account
OpenAVC runs as may not open, one that cannot be opened for another reason
(missing, held by another program), and a connection that dropped.
``core/connection_fault.classify_connection_fault`` asks it for every serial
failure, before anything else it matches, so a serial "Permission denied"
is never read as a login failure. Every answer is ``unreachable`` or
``transport_disconnected``: no offline reason of its own.
"""

from __future__ import annotations

import errno
import sys

from openavc.core.connection_fault import TRANSPORT_DISCONNECTED, UNREACHABLE, ConnectionFault

# Serial open failures (missing port, busy, no permission).
_OPEN_SIGS = (
    "could not open",
    "no such file",
    "filenotfound",
    "permission denied",
    "access is denied",
    "device or resource busy",
    "busy",
    "errno 2",
    "errno 13",
    "errno 16",
)


def serial_fault(hay: str, err_no: int | None, where: str) -> ConnectionFault:
    """A serial port's failure, from the lower-cased error text ``hay``, the
    errno found on the exception chain and the port ``where``."""
    if _permission_refused(hay, err_no):
        return ConnectionFault(UNREACHABLE, serial_permission_message(where))
    if any(sig in hay for sig in _OPEN_SIGS) or err_no in (errno.ENOENT, errno.EACCES, errno.EBUSY):
        return ConnectionFault(
            UNREACHABLE,
            f"Can't open serial port {where}. Check the cable, the port "
            f"path, and that no other program is using it.",
        )
    return ConnectionFault(
        TRANSPORT_DISCONNECTED,
        "The serial connection dropped. OpenAVC is retrying automatically.",
    )


def _permission_refused(hay: str, err_no: int | None) -> bool:
    """Whether the operating system refused OpenAVC's account the port.
    Windows answers "Access is denied" for a port another program holds, so
    there it is the in-use case, not this one."""
    if sys.platform == "win32":
        return False
    return err_no == errno.EACCES or "permission denied" in hay


def serial_permission_message(where: str) -> str:
    """The sentence for a serial port the account OpenAVC runs as may not
    open: the port belongs to a group (dialout on most Linux systems) the
    account is not in. Worded for Docker, where the compose file gives the
    container's user the group."""
    try:
        from openavc.updater.platform import DeploymentType, detect_deployment_type

        docker = detect_deployment_type() == DeploymentType.DOCKER
    except Exception:  # never let a wording lookup break a fault classification
        docker = False
    if docker:
        return (
            f"OpenAVC isn't allowed to open serial port {where}. In the compose file, "
            f"add the port's group under group_add as well as the port under devices "
            f"(dialout on most Linux hosts), then run docker compose up -d."
        )
    return (
        f"OpenAVC isn't allowed to open serial port {where}. Add the account OpenAVC "
        f"runs as to the port's group (on most Linux systems: sudo usermod -aG dialout "
        f"openavc), then restart OpenAVC."
    )
