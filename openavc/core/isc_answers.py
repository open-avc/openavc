"""How a device command sent to another system can fail to be answered, and
THE words for it.

``ISCManager.send_command`` (core/isc.py) returns the peer's result or raises.
A peer that answered "no" is an :class:`ISCRemoteError`, in the peer's own
sentence. A command the peer never answered is not a refusal: it was sent, so
it may still run there, and sending it again could run it twice. A script
reads that in the exception, and the REST answer and the AI assistant through
:func:`no_answer_text`.
"""

from __future__ import annotations

#: How long a command sent to a peer waits for its answer.
COMMAND_ANSWER_SECONDS = 10.0

#: What a sender is told of a command that reached a peer and got no answer.
MAY_STILL_RUN = "The command may still run there, so check the equipment before sending it again."


class ISCRemoteError(RuntimeError):
    """The peer answered a remote command, and its answer was "no".

    The distinction this exists to preserve is the one the caller has to act
    on: a refusal carries the remote instance's OWN sentence — its policy
    allowlist denied the command, it is at its concurrent-command cap, or its
    device reported a fault — and each of those is fixed somewhere different,
    on the far box. A transport failure (no connection, a timeout, the peer
    dropping mid-command) is a ``ConnectionError`` or ``TimeoutError``
    instead, because nothing over there ever formed an opinion.

    ``sentence`` is that sentence, the one part a door shows: the peer worded
    it for whoever sent the command, and nothing this system raised is in it.

    ``RuntimeError`` remains the base so a script that already catches one
    around ``isc.send_command`` keeps working.
    """

    def __init__(self, sentence: object) -> None:
        self.sentence = str(sentence)
        super().__init__(self.sentence)


class ISCUnanswered(ConnectionError):
    """The peer dropped with a command sent to it and not answered, so the
    command may still run there: unlike any other ``ConnectionError`` from
    ``ISCManager.send_command``, sending it again could run it twice. Its
    sentence is the platform's own, safe to show."""

    def __init__(self, instance_id: str) -> None:
        super().__init__(f"ISC peer '{instance_id}' disconnected before answering. {MAY_STILL_RUN}")


def command_timed_out_text(instance_id: str) -> str:
    """The sentence for a command a peer did not answer in time."""
    return f"The command to ISC peer '{instance_id}' timed out. {MAY_STILL_RUN}"


def no_answer_text(instance_id: str, failure: ConnectionError | TimeoutError) -> str:
    """What a door says when a command to a peer got no answer: it timed out,
    the peer dropped with it unanswered, or there was no connection to send
    it on."""
    if isinstance(failure, TimeoutError):
        return command_timed_out_text(instance_id)
    if isinstance(failure, ISCUnanswered):
        return str(failure)
    return f"ISC peer '{instance_id}' is not connected"
