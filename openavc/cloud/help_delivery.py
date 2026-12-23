"""What becomes of a help request on its way to the cloud.

A help request goes up as an alert whose id is ``help:<id>``, in the
sequencer's buffer like any message until the cloud answers for it. The agent
hands each answer here, and ``core/help_requests.py`` tells the room: an ack
that covers the request confirms it (`confirm`), a not_taken says nobody has it
(`not_taken`). One the room has stopped waiting for is taken out of the buffer
(`withdraw`), so a later connection does not deliver it.

An agent with no help subsystem wired (``help_requests`` None) tells nobody.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from openavc.cloud.protocol import ALERT, extract_payload

if TYPE_CHECKING:
    from openavc.cloud.sequencer import Sequencer
    from openavc.core.help_requests import HelpRequests

_PREFIX = "help:"


def help_request_of(msg: dict[str, Any]) -> str | None:
    """The id of the help request a buffered message carries, or None."""
    if msg.get("type") != ALERT:
        return None
    alert_id = extract_payload(msg).get("alert_id")
    if isinstance(alert_id, str) and alert_id.startswith(_PREFIX):
        return alert_id.removeprefix(_PREFIX)
    return None


def confirm(help_requests: HelpRequests | None, taken: Iterable[dict[str, Any]]) -> None:
    """The cloud acknowledged these messages: it has each help request among them."""
    if help_requests is None:
        return
    for help_id in filter(None, map(help_request_of, taken)):
        help_requests.confirmed(help_id)


def not_taken(help_requests: HelpRequests | None, msg: dict[str, Any]) -> None:
    """The cloud did not take this message, which is not sent again."""
    help_id = help_request_of(msg)
    if help_id and help_requests is not None:
        help_requests.not_taken(help_id)


def withdraw(sequencer: Sequencer, help_id: str) -> None:
    """Send this help request no more."""
    for msg in sequencer.get_unacked_messages():
        if help_request_of(msg) == help_id:
            sequencer.withdraw(msg["seq"])
