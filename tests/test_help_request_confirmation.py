"""A help request reads requested only once the cloud confirms it has it.

Until then the panel says ``sending``, and with no confirmation in time, or
word from the cloud that it did not take the request, ``unreachable``, so the
person in the space calls instead of waiting. The agent here is the real one,
its socket and session stood in for.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from websockets.exceptions import ConnectionClosed

from openavc.cloud.agent import CloudAgent
from openavc.cloud.protocol import ACK, ALERT, ERROR, HEARTBEAT, NOT_TAKEN
from openavc.cloud.sequencer import Sequencer
from openavc.core import help_requests
from openavc.core.event_bus import EventBus
from openavc.core.help_requests import (
    ACKNOWLEDGED, IDLE, KEY_STATE, REQUESTED, SENDING, UNREACHABLE, HelpRequests,
)
from openavc.core.state_store import StateStore


class _Session:
    def sign_outgoing(self, msg):
        msg["sig"] = "f" * 64

    def verify_incoming(self, msg):
        return True

    def check_rotation(self, seq):
        return None


class _Socket:
    """Records what reached it; ``closed`` is a connection that has dropped."""

    def __init__(self):
        self.sent: list[dict] = []
        self.closed = False

    async def send(self, raw):
        if self.closed:
            raise ConnectionClosed(None, None)
        self.sent.append(json.loads(raw))


class _Room:
    """A space with its help requests and its connected cloud agent."""

    def __init__(self):
        self.state, self.events, self.project = StateStore(), EventBus(), None
        agent = self.cloud_agent = CloudAgent.__new__(CloudAgent)
        agent._sequencer, agent._session, agent._ws = Sequencer(100), _Session(), _Socket()
        agent._connected, agent._throttles, agent._enabled_capabilities = True, {}, []
        agent._sig_failure_count, agent._alert_monitor = 0, None
        self.help = HelpRequests(self)
        self.help.declare_keys()
        agent.set_help_requests(self.help)
        self._down = 0

    @property
    def shown(self):
        return self.state.get(KEY_STATE)

    async def hears(self, msg_type, payload):
        self._down += 1
        await self.cloud_agent._handle_message(
            {"type": msg_type, "seq": self._down, "payload": payload})

    async def reconnects(self):
        """The next connection: a new socket, and what is held sent again."""
        self.cloud_agent._ws = _Socket()
        self.cloud_agent._sequencer.reset_for_new_session()
        self._down = 0
        await self.cloud_agent._replay_buffered(1)
        return self.cloud_agent._ws.sent


@pytest.fixture
def room():
    return _Room()


@pytest.fixture
def short_wait(monkeypatch):
    monkeypatch.setattr(help_requests, "CONFIRM_WITHIN_SECONDS", 0.05)


async def test_a_request_reads_sending_until_the_cloud_confirms_it(room):
    seen = []
    room.state.subscribe(KEY_STATE, lambda key, old, new, source: seen.append(new))
    await room.help.raise_request(message="Projector will not start")
    assert room.shown == SENDING

    await room.hears(ACK, {"last_seq": 1})
    assert room.shown == REQUESTED
    assert seen == [SENDING, REQUESTED]


async def test_a_confirmed_request_stays_requested_once_the_wait_is_over(room, short_wait):
    await room.help.raise_request()
    await room.hears(ACK, {"last_seq": 1})
    await asyncio.sleep(0.1)
    assert room.shown == REQUESTED


async def test_an_ack_for_what_went_before_the_request_does_not_confirm_it(room):
    await room.cloud_agent.send_message(HEARTBEAT, {})
    await room.help.raise_request()
    await room.hears(ACK, {"last_seq": 1})
    assert room.shown == SENDING


async def test_a_request_nothing_confirms_reads_unreachable(room, short_wait):
    await room.help.raise_request()
    await asyncio.sleep(0.1)
    assert room.shown == UNREACHABLE


async def test_a_request_the_cloud_could_not_store_reads_unreachable_though_the_ack_passes_it(room):
    """The acknowledgement covers every message up to it, one the cloud could
    not store included, so what names the request comes first and decides."""
    await room.help.raise_request()
    await room.hears(ERROR, {"code": "ingest_failed", "message": "x", "ref_type": ALERT})
    await room.hears(NOT_TAKEN, {"seq": 1, "retry_after_seconds": 10})
    assert room.shown == UNREACHABLE
    await room.hears(ACK, {"last_seq": 1})
    assert room.shown == UNREACHABLE


@pytest.mark.parametrize("closed_before_the_send", [True, False])
async def test_a_drop_that_comes_back_in_time_still_gets_the_request_through(
    room, closed_before_the_send,
):
    room.cloud_agent._ws.closed = closed_before_the_send
    await room.help.raise_request(message="Projector will not start")
    assert room.shown == SENDING

    [again] = await room.reconnects()
    assert again["payload"]["message"] == "Projector will not start"
    await room.hears(ACK, {"last_seq": again["seq"]})
    assert room.shown == REQUESTED


async def test_a_request_that_ran_out_of_time_is_never_sent_later(room, short_wait):
    """The panel told the person to call: a request arriving once the
    connection is back is about a need somebody has already dealt with."""
    room.cloud_agent._ws.closed = True
    await room.help.raise_request()
    await asyncio.sleep(0.1)
    assert room.shown == UNREACHABLE
    assert await room.reconnects() == []


async def test_a_request_dropped_unconfirmed_leaves_its_number_out_of_the_next_session(room, short_wait):
    room.cloud_agent._ws.closed = True
    await room.help.raise_request()
    await asyncio.sleep(0.1)
    await room.reconnects()
    await room.cloud_agent.send_message(HEARTBEAT, {})
    assert [m["seq"] for m in room.cloud_agent._ws.sent] == [2]


async def test_an_acknowledgement_wins_over_everything_the_wait_says(room, short_wait):
    result = await room.help.raise_request()
    await asyncio.sleep(0.1)
    assert room.shown == UNREACHABLE
    await room.help.handle_acknowledged({"help_id": result["help_id"], "acknowledged_by": "Ben"})
    assert room.shown == ACKNOWLEDGED

    result = await room.help.raise_request(cooldown=0)
    await room.help.handle_acknowledged({"help_id": result["help_id"], "acknowledged_by": "Ben"})
    await room.hears(ACK, {"last_seq": 2})
    await asyncio.sleep(0.1)
    assert room.shown == ACKNOWLEDGED


async def test_an_older_requests_wait_says_nothing_of_the_newer_one(room, monkeypatch):
    monkeypatch.setattr(help_requests, "CONFIRM_WITHIN_SECONDS", 0.05)
    await room.help.raise_request(message="first", cooldown=0)
    await asyncio.sleep(0)  # its wait has begun
    monkeypatch.setattr(help_requests, "CONFIRM_WITHIN_SECONDS", 5)
    await room.help.raise_request(message="second", cooldown=0)
    await asyncio.sleep(0.1)
    assert room.shown == SENDING
    # Only the first was given up on.
    assert [m["payload"]["message"] for m in room.cloud_agent._sequencer.get_unacked_messages()] == ["second"]


async def test_a_press_after_one_that_was_not_sent_goes_out(room, short_wait):
    """The panel says the request could not be sent, so the person presses
    again: the cooldown spares whoever answers, and nobody got that one."""
    await room.help.raise_request(message="first")
    await asyncio.sleep(0.1)
    assert room.shown == UNREACHABLE

    again = await room.help.raise_request(message="second")
    assert again["raised"] and again["sent"]
    await room.hears(ACK, {"last_seq": 2})
    assert room.shown == REQUESTED
    assert (await room.help.raise_request(message="third"))["raised"] is False


async def test_with_no_cloud_the_cooldown_holds_the_next_one_back(room):
    """Another could not be sent either, and what this system does with
    ``help.requested`` would repeat for as long as a trigger keeps firing."""
    room.cloud_agent._connected = False
    await room.help.raise_request(message="first")
    assert room.shown == UNREACHABLE
    held = await room.help.raise_request(message="second")
    assert held["raised"] is False and held["code"] == "help_cooldown"

    room.cloud_agent._connected = True
    assert (await room.help.raise_request(message="third"))["sent"]


async def test_an_older_request_that_was_not_sent_leaves_the_newer_ones_cooldown(room):
    first = await room.help.raise_request(message="first", cooldown=0)
    await room.help.raise_request(message="second", cooldown=0)
    room.help.not_taken(first["help_id"])
    assert (await room.help.raise_request(message="third"))["raised"] is False


async def test_a_clear_while_it_is_sent_stays_clear(room, short_wait):
    await room.help.raise_request()
    room.help.clear()
    await room.hears(ACK, {"last_seq": 1})
    await asyncio.sleep(0.1)
    assert room.shown == IDLE
