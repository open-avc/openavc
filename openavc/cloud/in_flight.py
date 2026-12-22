"""
OpenAVC Cloud: THE rule for a request from the cloud while it runs.

A request (a message the wire contract gives an answer, ``REQUEST_ANSWERS``)
runs as its own task, held here by its record until it ends, so the agent's
receive loop never waits on one: pings, acks and session messages are read
while a device command, a diagnostic, a push or an update runs, and the
silence watchdog counts them. A message whose event a script may hear (an
alert-rules update, a help acknowledgement) runs the same way, with no answer
to give. At most ``MAX_RUNNING`` run at once; the agent refuses a request
past that in kind, with ``BUSY``.

A reconnect ends no request. An answer made while there is no connection, or
while the cloud's throttle holds its type, is held (``hold``: at most
``MAX_HELD``, the oldest dropped first), and the agent sends what is held once
the next connection is up or the throttle lifts (``take_held``); the cloud
takes an answer by its request_id on whichever connection it arrives. A stop
ends every request still running except the one that asked for the stop, and
answers each that had not answered, in kind, with ``STOPPED``, while the
connection can still carry it (``stop``); what was held goes with it. A
system update is the exception (``NOT_ANSWERED_AT_STOP``): the cloud settles
it on the version the system next reports.

A request whose handler raised past its own answer is answered with
``NOT_FINISHED``, and one whose answer is larger than one message with
``TOO_LARGE_TO_SEND`` in its place (``sendable``).
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from openavc.cloud.answer import (
    NOT_FINISHED, STOPPED, TOO_LARGE_TO_SEND, Answer, build_answer_payload,
)
from openavc.cloud.message_size import payload_fits
from openavc.cloud.protocol import (
    COMMAND_RESULT, REQUEST_ANSWERS, SOFTWARE_UPDATE, UPSTREAM_PAYLOAD_BUILDERS, request_id_of,
)
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The message types that answer a request.
ANSWER_TYPES = frozenset(REQUEST_ANSWERS.values())

#: How many requests run at once.
MAX_RUNNING = 64

#: How many answers are held while there is no connection or a throttle.
MAX_HELD = 64

#: How long a stop waits for the requests it ended to finish ending.
STOP_WAIT_SECONDS = 5.0

#: The requests a stop ends without an answer. A system update may still
#: install after it (an installer, once started, runs on its own), and the
#: cloud settles one on the version the system next reports, which an answer
#: saying it failed would overrule.
NOT_ANSWERED_AT_STOP = frozenset({SOFTWARE_UPDATE})

#: What a request past ``MAX_RUNNING`` is refused with.
BUSY = (
    "This system is already running as many requests from OpenAVC Cloud as it takes at once. "
    "Send it again once those finish."
)

#: What sends a message to the cloud: ``CloudAgent.send_message``.
Send = Callable[[str, dict[str, Any]], Awaitable[Any]]
Handler = Callable[[dict[str, Any]], Awaitable[None]]


@dataclass
class _Request:
    """A request while it runs: the message, and whether it has answered."""

    msg: dict[str, Any]
    request_id: str
    answered: bool = False

    @property
    def label(self) -> str:
        return f"{self.msg.get('type', '')} {self.request_id}"


def _failure(answer_type: str, request_id: str, sentence: str) -> dict[str, Any]:
    """A failed answer of this type saying ``sentence``: an answer record for
    a ``command_result``, the type's own payload for the rest."""
    if answer_type == COMMAND_RESULT:
        return build_answer_payload(request_id, Answer(False, sentence))
    return UPSTREAM_PAYLOAD_BUILDERS[answer_type](request_id=request_id, success=False, error=sentence)


def sendable(answer_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """The answer to send: this one, or, when it is larger than one message,
    one that says so. The cloud waits for an answer, so it is never dropped."""
    if payload_fits(payload):
        return payload
    request_id = payload.get("request_id", "")
    log.warning(f"The {answer_type} for cloud request {request_id} is too large to send")
    return _failure(answer_type, request_id, TOO_LARGE_TO_SEND)


def _cancelled_by_us() -> bool:
    """Whether the task running now was cancelled itself, rather than handed
    a CancelledError by something it awaited."""
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


class InFlight:
    """The requests from the cloud running now, and the answers held for the
    next connection (the module docstring has the rule)."""

    def __init__(self, send: Send) -> None:
        self._send = send
        self._running: dict[asyncio.Task, _Request] = {}
        self._held: deque[tuple[str, dict[str, Any]]] = deque()

    @property
    def running(self) -> int:
        """How many requests are running."""
        return len(self._running)

    def start(self, msg: dict[str, Any], handler: Handler) -> bool:
        """Run ``handler(msg)`` as a task of its own. False, with nothing
        started, when ``MAX_RUNNING`` already run."""
        if len(self._running) >= MAX_RUNNING:
            return False
        record = _Request(msg, request_id_of(msg) or "")
        task = asyncio.create_task(self._run(record, handler), name=f"cloud request {record.label}")
        self._running[task] = record
        task.add_done_callback(self._ended)
        return True

    def _ended(self, task: asyncio.Task) -> None:
        self._running.pop(task, None)

    async def settle(self) -> None:
        """Wait until every request running now has ended."""
        while self._running:
            await asyncio.wait(list(self._running))

    async def _run(self, record: _Request, handler: Handler) -> None:
        try:
            await handler(record.msg)
        except asyncio.CancelledError:
            if _cancelled_by_us():
                raise  # a stop: it answers
            log.warning(f"Cloud request {record.label} was cut off by something it waited on")
            await self._answer(record, NOT_FINISHED)
        except Exception:
            # Catch-all: a handler answers its own failures; this is what got past it.
            log.exception(f"Cloud request {record.label} failed")
            await self._answer(record, NOT_FINISHED)

    def answered(self, payload: dict[str, Any]) -> None:
        """An answer is on its way: its request has answered."""
        request_id = payload.get("request_id") if isinstance(payload, dict) else None
        for record in self._running.values():
            if record.request_id and record.request_id == request_id:
                record.answered = True

    def hold(self, msg_type: str, payload: dict[str, Any]) -> bool:
        """Keep an answer that cannot go now (no connection, or the cloud's
        throttle on its type), for when it can."""
        self._held.append((msg_type, payload))
        if len(self._held) > MAX_HELD:
            dropped_type, dropped = self._held.popleft()
            log.warning(
                f"Cloud agent: dropped the {dropped_type} held for request "
                f"{dropped.get('request_id')}: more than {MAX_HELD} answers waited to be sent"
            )
        return True

    def take_held(self) -> list[tuple[str, dict[str, Any]]]:
        """The answers held for this connection, oldest first; none are kept."""
        held = list(self._held)
        self._held.clear()
        return held

    async def stop(self) -> None:
        """End every request still running except the one asking, answer
        each that had not answered with ``STOPPED``, and drop what was held."""
        current = asyncio.current_task()
        ended = {task: record for task, record in self._running.items() if task is not current}
        await self._end(ended)
        for record in ended.values():
            await self._answer_stopped(record)
        self._held.clear()

    async def _answer_stopped(self, record: _Request) -> None:
        """Answer a request a stop ended, unless it is one the stop leaves
        unanswered (``NOT_ANSWERED_AT_STOP``)."""
        if record.msg.get("type") in NOT_ANSWERED_AT_STOP:
            log.warning(f"Cloud request {record.label} stopped; the version the system comes back on answers it")
            return
        await self._answer(record, STOPPED)

    @staticmethod
    async def _end(ended: dict[asyncio.Task, _Request]) -> None:
        """Cancel these requests and wait, a while, for them to end."""
        if not ended:
            return
        for task in ended:
            task.cancel()
        _done, still = await asyncio.wait(list(ended), timeout=STOP_WAIT_SECONDS)
        for task in still:
            log.warning(f"Cloud request {ended[task].label} did not end when stopped")

    async def _answer(self, record: _Request, sentence: str) -> None:
        """Answer a request that did not answer itself, in its own result
        type, with ``sentence``. One that answered, or that nothing could
        match an answer to, is left alone."""
        answer_type = REQUEST_ANSWERS.get(record.msg.get("type", ""))
        if record.answered or not (answer_type and record.request_id):
            return
        log.warning(f"Cloud request {record.label} ended without its answer: {sentence}")
        try:
            await self._send(answer_type, _failure(answer_type, record.request_id, sentence))
        except Exception:
            # Best effort: the connection may already be gone.
            log.debug(f"Could not answer cloud request {record.label}", exc_info=True)
