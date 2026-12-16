"""Each way the cloud's side of the handshake can fail ends it with the reason
the agent acts on.

The agent's connection loop reads a HandshakeError's reason: a refusal the
cloud named is its own (`auth_failed`'s reason), a message out of order is
`unexpected_message`, and a challenge or session start the agent cannot use is
`bad_challenge` or `bad_session_start`. These drive the real handshake through
a scripted cloud, one failure at each step.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from openavc.cloud.crypto import generate_nonce, generate_system_key
from openavc.cloud.handshake import Handshake, HandshakeError
from openavc.cloud.protocol import AUTH_FAILED, CHALLENGE, SESSION_START

SESSION = {
    "session_id": "session-123", "session_token": "token-abc",
    "signing_key_salt": generate_nonce(32).encode("utf-8").hex(),
    "session_expires": "2099-01-01T00:00:00.000Z",
    "enabled_capabilities": ["monitoring"], "config": {},
}


def _frame(msg_type: str, payload: dict) -> str:
    return json.dumps({"type": msg_type, "ts": "2026-12-16T12:00:00.000Z", "payload": payload})


def _challenge(nonce: str | None = None) -> str:
    return _frame(CHALLENGE, {"nonce": generate_nonce() if nonce is None else nonce})


async def _reason(*frames: str) -> str:
    """The reason the handshake failed with, the cloud answering with ``frames``."""
    inbox: asyncio.Queue = asyncio.Queue()
    for frame in frames:
        inbox.put_nowait(frame)

    async def send(_msg):
        pass

    handshake = Handshake("6f1c9e2a-4b7d-4e0a-9a33-2c8d5e7f1b90", generate_system_key(), "0.42.1", [])
    with pytest.raises(HandshakeError) as failed:
        await handshake.perform(send, inbox.get)
    return failed.value.reason


@pytest.mark.asyncio
@pytest.mark.parametrize("frames, reason", [
    pytest.param([_frame(SESSION_START, SESSION)], "unexpected_message", id="no-challenge"),
    pytest.param([_challenge(nonce="")], "bad_challenge", id="challenge-without-nonce"),
    pytest.param([_challenge(), _frame(AUTH_FAILED, {"reason": "bad_proof", "message": "No"})],
                 "bad_proof", id="refused-at-the-proof"),
    pytest.param([_challenge(), _challenge()], "unexpected_message", id="no-session-start"),
    pytest.param([_challenge(), _frame(SESSION_START, dict(SESSION, session_token=""))],
                 "bad_session_start", id="session-start-without-token"),
    pytest.param([_challenge(), _frame(SESSION_START, dict(SESSION, signing_key_salt="zz"))],
                 "bad_session_start", id="salt-not-hex"),
])
async def test_each_failure_ends_the_handshake_with_its_reason(frames, reason):
    assert await _reason(*frames) == reason
