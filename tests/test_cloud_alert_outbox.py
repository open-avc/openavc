"""What the agent keeps of the alerts its monitor raises, until the cloud has them.

Each rule of ``cloud/alert_outbox.py`` is a test here: when a held message
leaves (an ack), when it goes back to waiting (a not_taken, a connection that
ends), a raise that clears before the cloud has it, the cap and its order, the
two latest-wins slots, and the pace.
"""

from __future__ import annotations

from openavc.cloud.alert_outbox import MAX_RECORDS, PACE_PER_MINUTE, AlertOutbox
from openavc.cloud.protocol import (
    ACTIVE_ALERTS, ALERT, ALERT_RESOLVED, MONITORS,
    build_alert_payload, build_alert_resolved_payload,
)

NOW = 1000.0


def _raise(alert_id: str) -> dict:
    return build_alert_payload(
        alert_id=alert_id, rule_id="r1", severity="warning", category="device",
        device_id="acme1", message=f"{alert_id} fired", detail={},
        fired_at="2026-12-04T10:00:00+00:00",
    )


def _clear(alert_id: str, reason: str = "recovered") -> dict:
    return build_alert_resolved_payload(
        alert_id, resolved_at="2026-12-04T10:05:00+00:00", reason=reason,
    )


def _outbox(active=()) -> AlertOutbox:
    return AlertOutbox(lambda: {"alert_ids": sorted(active)})


def _send_all(outbox: AlertOutbox, now: float = NOW, first_seq: int = 1) -> list:
    """Send everything due, numbering from first_seq; answer what went."""
    went = outbox.due(now)
    for offset, item in enumerate(went):
        outbox.sent(item, first_seq + offset, now)
    return went


def _ids(items) -> list:
    return [(i.msg_type, i.payload.get("alert_id")) for i in items]


# --- On an ack ---


def test_an_ack_delivers_every_message_at_or_below_it_and_a_record_leaves_once_all_its_parts_have():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    outbox.raised(_raise("b"))
    _send_all(outbox)                      # a=1, b=2
    outbox.acknowledged(1)
    assert len(outbox) == 1
    assert outbox.due(NOW) == []           # b is still out, not waiting
    outbox.acknowledged(2)
    assert len(outbox) == 0


def test_an_old_ack_changes_nothing_and_a_raise_acked_before_its_clear_leaves_the_clear_held():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    _send_all(outbox)                      # a=1
    outbox.acknowledged(1)
    outbox.acknowledged(1)
    assert len(outbox) == 0
    outbox.cleared("a", _clear("a"))
    assert _ids(outbox.due(NOW)) == [(ALERT_RESOLVED, "a")]


# --- On a not_taken ---


def test_a_message_the_cloud_did_not_take_waits_its_turn_and_is_not_covered_by_a_later_ack():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    outbox.raised(_raise("b"))
    _send_all(outbox)                      # a=1, b=2
    assert outbox.not_taken(1, 10, NOW) is True
    outbox.acknowledged(2)                 # the cumulative ack passes over the refused one
    assert len(outbox) == 1
    assert outbox.due(NOW + 9) == []
    assert _ids(outbox.due(NOW + 10)) == [(ALERT, "a")]


def test_a_not_taken_for_a_sequence_the_outbox_never_sent_is_not_its():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    _send_all(outbox)
    assert outbox.not_taken(7, 10, NOW) is False


# --- When the connection ends ---


def test_what_was_sent_and_not_acked_goes_back_to_waiting_when_the_connection_ends():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    outbox.raised(_raise("b"))
    _send_all(outbox)                      # a=1, b=2
    outbox.acknowledged(1)
    outbox.connection_ended()
    went = _send_all(outbox, first_seq=1)  # the new session numbers from 1 again
    assert _ids(went) == [(ALERT, "b")]
    outbox.acknowledged(1)
    assert len(outbox) == 0


def test_a_message_whose_connection_ended_while_it_was_sent_waits_again():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    [item] = outbox.due(NOW)
    outbox.connection_ended()              # while the send was under way
    outbox.sent(item, 1, NOW)
    outbox.acknowledged(1)                 # the new session's first ack
    assert len(outbox) == 1
    assert _ids(outbox.due(NOW)) == [(ALERT, "a")]


# --- A raise that clears before the cloud has it ---


def test_a_raise_sent_after_its_alert_cleared_carries_the_clear_and_the_clear_is_not_sent_apart():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    outbox.cleared("a", _clear("a", reason="rule_removed"))
    [item] = outbox.due(NOW)
    assert item.msg_type == ALERT
    assert item.payload["resolved_at"] == "2026-12-04T10:05:00+00:00"
    assert item.payload["resolved_reason"] == "rule_removed"
    assert item.payload["fired_at"] == "2026-12-04T10:00:00+00:00"
    outbox.sent(item, 1, NOW)
    assert outbox.due(NOW) == []
    outbox.acknowledged(1)
    assert len(outbox) == 0


def test_a_raise_out_when_its_alert_clears_is_followed_by_the_clear_and_both_carry_it_once_lost():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    _send_all(outbox)                      # the raise alone, seq 1
    outbox.cleared("a", _clear("a"))
    [clear] = _send_all(outbox, first_seq=2)
    assert clear.msg_type == ALERT_RESOLVED
    outbox.connection_ended()              # neither was acked
    [again] = outbox.due(NOW)
    assert again.msg_type == ALERT and again.payload["resolved_reason"] == "recovered"


def test_a_raise_the_cloud_did_not_take_carries_the_clear_that_went_out_after_it():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    _send_all(outbox)                      # raise=1
    outbox.cleared("a", _clear("a"))
    _send_all(outbox, first_seq=2)         # clear=2
    outbox.not_taken(1, 0, NOW)
    outbox.acknowledged(2)
    [again] = outbox.due(NOW)
    assert again.msg_type == ALERT and again.payload["resolved_at"]
    outbox.sent(again, 3, NOW)
    outbox.acknowledged(3)
    assert len(outbox) == 0


def test_a_clear_never_goes_before_its_raise_has_gone():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    _send_all(outbox)
    outbox.not_taken(1, 30, NOW)
    outbox.cleared("a", _clear("a"))
    assert outbox.due(NOW) == []


# --- The cap ---


def test_over_the_cap_the_oldest_cleared_record_goes_first():
    outbox = _outbox()
    outbox.raised(_raise("open-oldest"))
    outbox.raised(_raise("cleared"))
    outbox.cleared("cleared", _clear("cleared"))
    dropped = []
    for n in range(MAX_RECORDS - 1):
        dropped += outbox.raised(_raise(f"n{n}"))
    assert dropped == []
    assert len(outbox) == MAX_RECORDS
    assert "cleared" not in outbox.held_ids()
    assert outbox.held_ids()[0] == "open-oldest"


def test_over_the_cap_with_nothing_cleared_the_oldest_open_one_goes_and_is_named():
    outbox = _outbox()
    for n in range(MAX_RECORDS):
        assert outbox.raised(_raise(f"n{n}")) == []
    assert outbox.raised(_raise("newest")) == ["n0"]
    assert len(outbox) == MAX_RECORDS


# --- The slots ---


def test_the_manifest_goes_first_and_the_active_set_last_each_replaced_by_a_newer_one():
    active = {"a"}
    outbox = _outbox(active)
    outbox.manifest({"monitors": [{"key": "x"}]})
    outbox.active_set()
    outbox.raised(_raise("a"))
    outbox.manifest({"monitors": [{"key": "y"}]})
    active.add("late")                     # the set is read when it goes
    went = outbox.due(NOW)
    assert [i.msg_type for i in went] == [MONITORS, ALERT, ACTIVE_ALERTS]
    assert went[0].payload == {"monitors": [{"key": "y"}]}
    assert went[2].payload == {"alert_ids": ["a", "late"]}


def test_a_slot_leaves_on_its_ack_and_comes_back_when_the_connection_ends_unacked():
    outbox = _outbox()
    outbox.active_set()
    _send_all(outbox)
    outbox.connection_ended()
    assert [i.msg_type for i in outbox.due(NOW)] == [ACTIVE_ALERTS]
    _send_all(outbox)
    outbox.acknowledged(1)
    assert outbox.due(NOW) == []


# --- A message the wire refuses for good ---


def test_a_message_too_large_for_the_wire_drops_its_record_and_names_an_open_alert():
    outbox = _outbox()
    outbox.raised(_raise("a"))
    outbox.raised(_raise("b"))
    outbox.cleared("b", _clear("b"))
    first, second = outbox.due(NOW)
    assert outbox.never(first) == "a"
    assert outbox.never(second) is None    # already cleared: nothing to raise again
    assert len(outbox) == 0


# --- The pace ---


def test_no_more_than_the_pace_goes_in_any_minute():
    outbox = _outbox()
    for n in range(PACE_PER_MINUTE + 5):
        outbox.raised(_raise(f"n{n}"))
    assert len(_send_all(outbox)) == PACE_PER_MINUTE
    assert outbox.due(NOW + 59) == []
    assert len(outbox.due(NOW + 60)) == 5


# --- Turning alerts off ---


def test_dropping_the_outbox_names_the_open_alerts_the_cloud_never_had():
    outbox = _outbox()
    outbox.raised(_raise("delivered"))
    outbox.raised(_raise("waiting"))
    outbox.raised(_raise("history"))
    outbox.cleared("history", _clear("history"))
    _send_all(outbox)
    outbox.acknowledged(1)                 # "delivered" is the cloud's
    outbox.cleared("delivered", _clear("delivered"))
    assert outbox.clear() == ["waiting"]
    assert len(outbox) == 0
