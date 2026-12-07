"""
OpenAVC Cloud: THE record of what a request from the cloud did.

``Answer`` is what a request's ``command_result`` says: whether it did what
it asked, in words for the person who sent it, what it produced, and, for an
answer that is not a plain success or failure, a code with how far it got.
Each handler fills it from the platform's own outcome, and the cloud keeps it
whole. A device command, a config push (an applied push's is
``applied_push_answer``), an update for OpenAVC (``updater_answer``) and one
for the panel software fill it (``command_handler.py``); a restart still
answers with the four fields every release reads. A request that raised past
its own answer says ``NOT_FINISHED``, and one a stop ended says ``STOPPED``
(``in_flight.py``).

Its fields, codes and limits are the wire contract's, asked of ``protocol.py``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Iterable

from openavc.cloud.protocol import (
    ANSWER_RESULT_MAX_BYTES,
    CONFIG_APPLIED,
    MAX_EMBED_BYTES,
    build_command_result_payload,
    vocabulary,
)
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The codes an answer's ``code`` and ``outcome`` draw from.
ANSWER_CODES = vocabulary("answer_codes")
COMMAND_OUTCOMES = vocabulary("command_outcomes")

#: The code of a project change that was applied with part of it not running.
APPLIED_IN_PART = "applied_in_part"

#: What a push's answer keeps beside the rollback copy it carries: the
#: message's envelope, the sentence and the parts not running. A copy larger
#: than ``MAX_EMBED_BYTES`` less this is refused before the push changes
#: anything (``command_handler._RollbackCopy``), so the answer always fits.
PUSH_ANSWER_ROOM = 4096

#: What a message holds besides its payload (its type and time) and the
#: sender's margin does not already cover.
_ENVELOPE_BYTES = 256


#: What a request answers when it raised something nothing worded. The cloud
#: keeps the answer and shows it, so it is never the exception's own text,
#: which can hold a path or a value on this system; the cause is in the log.
NOT_FINISHED = "This system could not finish the request. The Programmer's Log has the details."

#: What a request still running when the agent stopped answers
#: (``cloud/in_flight.py``): a restart, a shutdown, an unpair or the cloud
#: switched off ended it partway.
STOPPED = (
    "This system stopped before the request finished, so it may have been done only in part. "
    "Check the system before sending it again."
)

#: What a pushed project that replaced the running one says, every part of it running.
APPLIED = "Applied. The new project is running."

#: How many of the parts not running an applied push's sentence names.
PARTS_NAMED = 3

_PART_KINDS = {"device": "Device", "plugin": "Plugin", "script": "Script"}


def _full_stop(text: str) -> str:
    """``text`` ending as a sentence ends."""
    text = text.strip()
    if text and text[-1] not in ".!?":
        text += "."
    return text


def _named_part(part: dict[str, str]) -> str:
    detail = _full_stop(part["detail"])
    return f"{_PART_KINDS.get(part['kind'], part['kind'].capitalize())} '{part['id']}': {detail}"


def describe_applied(not_running: list[dict[str, str]], *, named: int = PARTS_NAMED) -> str:
    """The sentence for a pushed project that replaced the running one, from
    ``api/error_messages.describe_not_running``'s list: ``APPLIED`` when every
    part runs; otherwise how many parts are not running, the first ``named``
    of them each with its own sentence, and where to see the rest."""
    count = len(not_running)
    if not count:
        return APPLIED
    head = (
        "Applied, but 1 part of the new project is not running."
        if count == 1 else f"Applied, but {count} parts of the new project are not running."
    )
    shown = [_named_part(part) for part in not_running[:named]]
    if not shown:
        shown.append("Open this system's Programmer to see each one.")
    elif count > len(shown):
        shown.append(f"Open this system's Programmer to see the other {count - len(shown)}.")
    return " ".join([head, *shown])


@dataclass(frozen=True)
class Answer:
    """THE record of what a request from the cloud did, sent as its
    ``command_result``: whether it did what it asked (``success``), in words
    for the person who sent it (``sentence``, also the ``error`` of a
    failure), what it produced (``result``), and, for an answer that is not a
    plain success or failure, a code (``code``, from ``answer_codes``) with
    how far it got (``outcome``). Each handler fills it from the platform's
    own outcome; the cloud keeps it whole. A device command, a config push
    and an update (OpenAVC's or the panel software's) fill it.
    """

    success: bool
    sentence: str
    result: Any = None
    code: str | None = None
    outcome: str | None = None

    def __post_init__(self) -> None:
        if self.code is not None and self.code not in ANSWER_CODES:
            raise ValueError(f"Unknown answer code: {self.code}")
        if self.outcome is not None and self.outcome not in COMMAND_OUTCOMES:
            raise ValueError(f"Unknown command outcome: {self.outcome}")


def build_answer_payload(request_id: str, answer: Answer) -> dict[str, Any]:
    """An answer record as its ``command_result``: the four fields every
    release reads, then the sentence, and the code and outcome when it has
    them. ``result`` must already be what ``answer_value`` returns, or an
    applied push's (``applied_push_answer``)."""
    payload = build_command_result_payload(
        request_id, answer.success, answer.result,
        None if answer.success else answer.sentence,
    )
    payload["sentence"] = answer.sentence
    if answer.code is not None:
        payload["code"] = answer.code
    if answer.outcome is not None:
        payload["outcome"] = answer.outcome
    return payload


def _bytes_as_text(value: Any) -> str:
    """Bytes as UTF-8 text, the one value JSON cannot hold that is carried."""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", errors="replace")
    raise TypeError(type(value).__name__)


def answer_value(value: Any) -> tuple[Any, bool]:
    """The value an answer's ``result`` carries, and whether it fits.

    JSON as it is, bytes as their UTF-8 text; nothing for any other value JSON
    cannot hold (an object, such as the response an HTTP command hands back,
    a number that is not finite, a key that is not text), so the line says
    only that the command was sent and a command that ran is never answered
    as failed because of what it handed back; and nothing, with ``False``,
    past ``ANSWER_RESULT_MAX_BYTES``.
    """
    try:
        text = json.dumps(value, default=_bytes_as_text, allow_nan=False)
    except (TypeError, ValueError):
        return None, True
    if len(text.encode("utf-8")) > ANSWER_RESULT_MAX_BYTES:
        return None, False
    return json.loads(text), True


def _fits(request_id: str, answer: Answer) -> bool:
    """Whether the answer goes out whole: within what one message embeds,
    its envelope added (the check ``CloudAgent._send_signed`` makes)."""
    payload = build_answer_payload(request_id, answer)
    return len(json.dumps(payload)) + _ENVELOPE_BYTES <= MAX_EMBED_BYTES


def applied_push_answer(
    request_id: str, previous: dict[str, Any] | None, failed: Iterable[Any],
    logins: dict[str, Any] | None = None,
) -> Answer:
    """What an applied config push answers: success, in
    ``describe_applied``'s words, with the project it
    replaced under ``previous_project_json`` (the cloud's rollback copy) and,
    when a part of the new project is not running (``failed``, the change's
    ``FailedPart``s), the code ``APPLIED_IN_PART`` and each part under
    ``not_running`` as Save lists them.

    The fullest of these that fits one message: the list goes first (and
    past ``ANSWER_RESULT_MAX_BYTES``), then the names in the sentence, which
    keeps the count; the copy is never left out, and the room it leaves was
    checked before the push changed anything (``PUSH_ANSWER_ROOM``). What the
    push asked about its logins (``logins``) goes beside the copy. The push
    is applied whatever is said about its parts: one that cannot be listed
    answers plain ``APPLIED``, since a failure would be counted failed and
    leave the cloud no copy to roll back to."""
    kept: dict[str, Any] = {"previous_project_json": previous} if previous else {}
    # What the push asked about its logins (``push_logins_answer``): the
    # replaced project's sealed logins, what waits for a login now.
    kept.update(logins or {})
    try:
        in_part = _applied_in_part(request_id, kept, failed)
    except Exception:
        # Catch-all: see the docstring; the cause is in the log.
        log.exception("Config push applied; the parts of it not running could not be listed")
        in_part = None
    return in_part or Answer(True, APPLIED, result=kept or CONFIG_APPLIED)


#: What an update answers when the updater's result says nothing in words.
UPDATE_STARTED = "The update started."
UPDATE_NOT_STARTED = "The update did not start."

#: What an update answers when this system's updates are not running: still
#: starting, or their start failed and the engine is trying it again
#: (core/runtime_services.py).
UPDATES_NOT_RUNNING = (
    "Updates are not running on this system, so the update did not start. If it has just "
    "started, send the update again in a minute; if not, its Check for updates service says why."
)

#: What an update sent with no file of the cloud's answers when the check for
#: updates it ran instead failed, before the checker's own words.
CHECK_FAILED = "The check for updates failed, so the update did not start."


def check_failed_answer(error: str) -> Answer:
    """What a ``software_update`` answers when the check for updates it ran
    failed (the checker's ``error``): never "already up to date", which the
    system cannot know."""
    return updater_answer({"success": False, "error": f"{CHECK_FAILED} {_full_stop(error)}".strip()})


def updater_answer(result: dict[str, Any]) -> Answer:
    """What a ``software_update`` answers from the updater's result: its
    ``message`` when it has one (an update that started, a target that is no
    update); otherwise why it did not go ahead (``error``), then what to do
    instead (``instructions``) when that says something more. A code the
    updater keeps beside its words (``not_newer``) is its own, and stays
    here."""
    success = result.get("success") is True
    message = result.get("message")
    said = [message] if message else [result.get("error"), result.get("instructions")]
    sentence = " ".join(dict.fromkeys(part for part in said if isinstance(part, str) and part))
    return Answer(success, sentence or (UPDATE_STARTED if success else UPDATE_NOT_STARTED))


def _applied_in_part(
    request_id: str, kept: dict[str, Any], failed: Iterable[Any],
) -> Answer | None:
    """An applied push's answer naming the parts not running, the fullest
    that fits; None when every part runs. Each part's sentence can quote what
    its driver or script raised, so it leaves as the cloud may carry it
    (``utils/secret_exits``), as the relay sends a device card's."""
    from openavc.api.error_messages import describe_not_running
    from openavc.utils.secret_audience import Exit
    from openavc.utils.secret_exits import message_as

    not_running = message_as(Exit.CLOUD, describe_not_running(failed))
    if not not_running:
        return None
    listed, fits = answer_value({"not_running": not_running})
    tries = [(PARTS_NAMED, {**kept, **listed})] if fits and listed else []
    tries += [(PARTS_NAMED, kept), (0, kept)]
    for named, result in tries:
        answer = Answer(
            True, describe_applied(not_running, named=named),
            result=result or CONFIG_APPLIED, code=APPLIED_IN_PART,
        )
        if _fits(request_id, answer):
            break
    return answer
