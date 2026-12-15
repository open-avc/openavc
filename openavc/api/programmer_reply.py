"""THE door a Programmer REST reply that reports how something went leaves by.

The Programmer hears about a failure two ways. Live, on its WebSocket, every
frame passes ``core/ws_hub.frame_as`` and leaves with every registered secret
and an address's password masked: the Programmer may not carry a secret
(``utils/secret_audience``). Over REST, when the same screen is opened again:
a plugin's card and its health, a trigger's last run, a script's errors and
traceback, a macro's or a trigger's test run, a file command's run. A plugin
whose start failed with its API key in the error, or a script whose exception
quotes a device's password, must read the same both ways.

:func:`programmer_reply` is the REST half. An endpoint it wraps answers as the
Programmer may carry it (:func:`reply_as_programmer`: each text at any depth
as ``utils/secret_exits.message_as`` gives it), and a refusal it raises
carries its sentence masked the same way.

It wraps the replies that report how something went, never one the Programmer
edits and saves back: the project and its sections, a device's or a plugin's
config (its logins are saved-login markers already), a script's or a driver's
source, the pages and the themes. Masked there, a text that spells a secret
would be saved back as ``***``. ``tests/test_programmer_reply.py`` sweeps the
API for a route that reads a kept failure without this door.

A name the Programmer finds a thing by stays as it is at any depth
(:data:`REPLY_NAMES`: the WebSocket's routing names, and a listed entry's
``id`` and ``trigger_id``): a reply lists its plugins, triggers and runs, and
an id masked because a password is spelled inside it would lose its row.
Except inside a ``result`` (:data:`ANSWER_FIELD`), where a reply carries what
a driver answered (Send Command, a device action, an IR test, a remote
system's command, a file command's run, a setup run's end): the names in
there are the driver's, so every text in it is masked, whatever its field is
called, as a WebSocket frame masks a field below its own top level.
"""

from __future__ import annotations

import functools
from typing import Any, Awaitable, Callable, TypeVar

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from starlette.responses import Response

from openavc.core.ws_hub import ROUTING_NAMES
from openavc.utils.secret_audience import Exit
from openavc.utils.secret_exits import message_as

# The names a reply's entries are found by, kept at any depth.
REPLY_NAMES = ROUTING_NAMES | {"id", "trigger_id"}

# The field a reply carries a driver's answer in; no name inside it is kept.
ANSWER_FIELD = "result"

Endpoint = TypeVar("Endpoint", bound=Callable[..., Awaitable[Any]])


def _named(key: Any, value: Any) -> bool:
    """Whether a field is a name its entry is found by, kept as it is."""
    if key not in REPLY_NAMES:
        return False
    return isinstance(value, str) or (
        isinstance(value, list) and all(isinstance(item, str) for item in value))


def _shown(value: Any, names_kept: bool = True) -> Any:
    if isinstance(value, dict):
        return {
            key: item if names_kept and _named(key, item)
            else _shown(item, names_kept and key != ANSWER_FIELD)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_shown(item, names_kept) for item in value]
    return message_as(Exit.PROGRAMMER, value)


def reply_as_programmer(reply: Any) -> Any:
    """``reply`` as the Programmer may carry it: encoded as FastAPI would
    send it, then a copy with each text masked at any depth but the names in
    :data:`REPLY_NAMES` outside a driver's answer. Never changes ``reply``."""
    return _shown(jsonable_encoder(reply))


def programmer_reply(endpoint: Endpoint) -> Endpoint:
    """THE door: ``endpoint``'s reply, and the sentence of a refusal it
    raises, leave as the Programmer may carry them. A ``Response`` it builds
    itself is sent as it is."""

    @functools.wraps(endpoint)
    async def answered(*args: Any, **kwargs: Any) -> Any:
        try:
            reply = await endpoint(*args, **kwargs)
        except HTTPException as refusal:
            refusal.detail = reply_as_programmer(refusal.detail)
            raise
        return reply if isinstance(reply, Response) else reply_as_programmer(reply)

    return answered  # type: ignore[return-value]
