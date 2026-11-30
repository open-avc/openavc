"""
OpenAVC Cloud: THE record of what a request from the cloud did.

``Answer`` is what a request's ``command_result`` says: whether it did what
it asked, in words for the person who sent it, what it produced, and, for an
answer that is not a plain success or failure, a code with how far it got.
Each handler fills it from the platform's own outcome, and the cloud keeps it
whole. A device command fills it today (``command_handler.py``); a push, a
restart and an update still answer with the four fields every release reads.

Its fields, codes and limits are the wire contract's, asked of ``protocol.py``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from openavc.cloud.protocol import (
    ANSWER_RESULT_MAX_BYTES,
    build_command_result_payload,
    vocabulary,
)

#: The codes an answer's ``code`` and ``outcome`` draw from.
ANSWER_CODES = vocabulary("answer_codes")
COMMAND_OUTCOMES = vocabulary("command_outcomes")


@dataclass(frozen=True)
class Answer:
    """THE record of what a request from the cloud did, sent as its
    ``command_result``: whether it did what it asked (``success``), in words
    for the person who sent it (``sentence``, also the ``error`` of a
    failure), what it produced (``result``), and, for an answer that is not a
    plain success or failure, a code (``code``, from ``answer_codes``) with
    how far it got (``outcome``). Each handler fills it from the platform's
    own outcome; the cloud keeps it whole. A device command fills it today.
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
    them. ``result`` must already be what ``answer_value`` returns."""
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
