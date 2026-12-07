"""A message the agent dropped before the cloud acknowledged it shows the cloud
a gap after a reconnect.

The cloud counts each connection's upstream sequence from 1 and logs a gap
when a number is missing. A reconnect renumbers what the agent still holds
into the new session, so a message dropped from the full buffer (or a whole
buffer dropped by a refused resume) keeps a number of its own, left unused,
until an ack passes it. A number a message's owner keeps for itself (the
alert outbox) or the cloud's not_taken already named is no gap.
"""

from __future__ import annotations

import json

import pytest

from openavc.cloud.agent import CloudAgent
from openavc.cloud.crypto import derive_signing_key, generate_system_key, verify_message_signature
from openavc.cloud.sequencer import Sequencer
from openavc.cloud.session import Session


def _numbers(seq: Sequencer) -> list[int]:
    """The numbers the replay would send, in order."""
    return [m["seq"] for m in seq.get_replay_messages(1)]


def _ack(seq: Sequencer, last: int) -> None:
    seq.handle_ack({"payload": {"last_seq": last}})


def _overflowed() -> Sequencer:
    """A full two-message buffer whose oldest message, a state batch, was
    evicted unacknowledged: 1 dropped, 2 and 3 held."""
    seq = Sequencer(max_buffer_size=2)
    seq.assign_seq({"type": "state_batch"})      # 1, evicted below
    seq.assign_seq({"type": "command_result"})   # 2
    seq.assign_seq({"type": "command_result"})   # 3
    return seq


def _cloud_gaps(numbers: list[int]) -> list[tuple[int, int]]:
    """What the cloud's gap check logs for a new connection's numbers:
    (expected, got) for each number that skips one."""
    gaps, last = [], 0
    for n in numbers:
        if n != last + 1:
            gaps.append((last + 1, n))
        last = n
    return gaps


class TestTheReplayKeepsAnEvictionsNumber:

    def test_an_evicted_message_leaves_its_number_unused_after_a_reconnect(self):
        seq = _overflowed()
        seq.reset_for_new_session()

        assert _numbers(seq) == [2, 3]
        assert _cloud_gaps(_numbers(seq)) == [(1, 2)]
        assert seq.next_seq == 4

    def test_an_eviction_between_held_messages_leaves_its_place(self):
        seq = Sequencer(max_buffer_size=2)
        seq.assign_seq({"type": "command_result"})  # 1
        seq.assign_seq({"type": "state_batch"})     # 2, evicted
        seq.assign_seq({"type": "command_result"})  # 3
        seq.reset_for_new_session()

        assert _numbers(seq) == [1, 3]

    def test_a_trailing_eviction_shows_on_the_next_message(self):
        seq = Sequencer(max_buffer_size=2)
        seq.assign_seq({"type": "command_result"})  # 1
        seq.assign_seq({"type": "command_result"})  # 2
        seq.assign_seq({"type": "state_batch"})     # 3, evicts itself
        seq.reset_for_new_session()

        assert _numbers(seq) == [1, 2]
        assert seq.assign_seq({"type": "heartbeat"}) == 4

    def test_a_reconnect_with_nothing_held_still_shows_the_gap(self):
        seq = Sequencer(max_buffer_size=1)
        seq.assign_seq({"type": "command_result"})  # 1
        seq.assign_seq({"type": "state_batch"})     # 2, evicts itself
        _ack(seq, 1)
        assert seq.buffer_count == 0

        seq.reset_for_new_session()

        assert seq.assign_seq({"type": "heartbeat"}) == 2

    def test_the_gap_survives_a_second_reconnect_before_any_ack(self):
        seq = _overflowed()
        seq.reset_for_new_session()
        seq.reset_for_new_session()

        assert _numbers(seq) == [2, 3]
        assert seq.next_seq == 4

    def test_an_ack_past_the_gap_closes_it(self):
        seq = _overflowed()
        seq.reset_for_new_session()
        _ack(seq, 3)

        seq.reset_for_new_session()

        assert seq.buffer_count == 0
        assert seq.next_seq == 1

    def test_an_ack_before_the_reconnect_covers_an_eviction_the_cloud_took(self):
        seq = _overflowed()
        _ack(seq, 2)

        seq.reset_for_new_session()

        assert _numbers(seq) == [1]
        assert seq.next_seq == 2

    def test_a_number_an_owner_keeps_is_no_gap(self):
        seq = Sequencer()
        seq.assign_seq({"type": "heartbeat"})   # 1
        seq.number({"type": "alert"})           # 2, the outbox's own
        seq.assign_seq({"type": "state_batch"}) # 3
        seq.reset_for_new_session()

        assert _numbers(seq) == [1, 2]
        assert seq.number({"type": "alert"}) == 3

    def test_a_message_the_cloud_named_not_taken_is_no_gap(self):
        seq = Sequencer()
        seq.assign_seq({"type": "heartbeat"})   # 1
        seq.assign_seq({"type": "alert"})       # 2, not taken
        seq.assign_seq({"type": "state_batch"}) # 3
        seq.take(2)
        seq.reset_for_new_session()

        assert _numbers(seq) == [1, 2]

    def test_new_numbers_sit_above_every_kept_one(self):
        seq = _overflowed()
        seq.reset_for_new_session()

        assert seq.number({"type": "alert"}) == 4
        assert seq.assign_seq({"type": "heartbeat"}) == 5

    def test_a_dropped_buffer_shows_as_a_gap(self):
        """A refused resume drops what the agent held: the next message shows
        the cloud each one, and so does the reconnect after it."""
        seq = Sequencer()
        seq.assign_seq({"type": "heartbeat"})    # 1
        seq.assign_seq({"type": "state_batch"})  # 2
        seq.reset_for_new_session()
        seq.clear_buffer()

        assert seq.buffer_count == 0
        assert seq.next_seq == 3

        seq.reset_for_new_session()
        assert seq.next_seq == 3

    def test_the_holes_kept_are_bounded(self):
        seq = Sequencer(max_buffer_size=2)
        for _ in range(50):
            seq.assign_seq({"type": "state_batch"})
        seq.reset_for_new_session()

        assert seq.buffer_count == 2
        assert seq.next_seq <= 2 + 2 + 1


@pytest.mark.asyncio
async def test_the_replayed_frames_carry_the_gap_signed_for_the_new_session():
    agent = CloudAgent.__new__(CloudAgent)
    seq = _overflowed()
    agent._sequencer = seq

    system_key = generate_system_key()
    old_key = derive_signing_key(system_key, b"salt", "s1")
    agent._session = Session("s1", "tok1", old_key, "2099-01-01T00:00:00Z", system_key)
    for msg in seq.get_replay_messages(1):
        agent._session.sign_outgoing(msg)

    new_key = derive_signing_key(system_key, b"salt", "s2")
    agent._session = Session("s2", "tok2", new_key, "2099-01-01T00:00:00Z", system_key)
    sent: list[dict] = []

    class _WS:
        async def send(self, raw):
            sent.append(json.loads(raw))

    agent._ws = _WS()
    seq.reset_for_new_session()

    await agent._replay_buffered(1)

    assert [m["seq"] for m in sent] == [2, 3]
    assert all(m["session"] == "tok2" for m in sent)
    assert all(verify_message_signature(new_key, m, m["sig"]) for m in sent)
    assert seq.buffer_count == 2
