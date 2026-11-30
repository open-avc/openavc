"""core/supervision.py: the wait before a loop tries again, which faults end
the trying, and when it gives up; and the service record that
core/runtime_services.py keeps for each service beside the project.

The give-up cases are the loops' own: a device stops after two permanent
faults in a row, the cloud agent at its first fatal refusal, a device's event
stream at a refused login, and an Inter-System peer that refuses our key is
asked again slowly and never given up on.
"""

from __future__ import annotations

from datetime import datetime

import random

import pytest

from openavc.core.runtime_services import (
    FAILED_TO_START,
    OFF,
    SERVICE_STATES,
    SERVICES,
    ServiceRecord,
)
from openavc.core.state_store import StateStore
from openavc.core.supervision import (
    GIVEN_UP,
    RETRYING,
    RUNNING,
    Fault,
    GiveUp,
    Schedule,
    Supervisor,
)


# --- Schedule ---------------------------------------------------------------


def test_a_schedule_ramps_then_grows_to_its_cap():
    schedule = Schedule(first=5, factor=2, cap=60, ramp=(1, 2))
    assert [schedule.base(n) for n in range(8)] == [1, 2, 5, 10, 20, 40, 60, 60]


def test_a_schedule_with_no_growth_holds_its_first_wait():
    schedule = Schedule(first=300)
    assert [schedule.wait(n) for n in range(3)] == [300, 300, 300]


def test_a_wait_far_past_the_cap_is_the_cap():
    """No float to overflow, however long a loop has been failing."""
    assert Schedule(first=1, factor=2, cap=30).wait(1_000_000) == 30


def test_jitter_moves_each_wait_inside_its_bounds():
    schedule = Schedule(first=5, jitter=0.2)
    assert schedule.wait(0, rand=lambda low, high: low) == pytest.approx(4.0)
    assert schedule.wait(0, rand=lambda low, high: high) == pytest.approx(6.0)
    for _ in range(200):
        assert 4.0 <= schedule.wait(0) <= 6.0


def test_jitter_is_drawn_when_the_wait_is_asked(monkeypatch):
    """A loop's test can fix the draw by swapping random.uniform."""
    monkeypatch.setattr(random, "uniform", lambda low, high: high)
    assert Schedule(first=5, jitter=0.2).wait(0) == pytest.approx(6.0)


def test_the_cap_bounds_a_jittered_and_stretched_wait():
    schedule = Schedule(first=10, factor=2, cap=40, jitter=0.5)
    assert schedule.wait(5, rand=lambda low, high: high) == 40
    assert schedule.wait(0, stretch=16) == 40


def test_stretch_multiplies_the_wait():
    """A device that keeps dropping just after it connects waits longer."""
    schedule = Schedule(first=5, ramp=(1, 2))
    assert schedule.wait(0, stretch=4) == 4
    assert schedule.wait(9, stretch=4) == 20


def test_steady_replaces_the_wait_after_the_ramp():
    schedule = Schedule(first=5, ramp=(1, 2), jitter=0.2).steady(9)
    assert (schedule.ramp, schedule.first, schedule.jitter) == ((1, 2), 9, 0.2)


@pytest.mark.parametrize("kwargs", [
    {"first": 0},
    {"first": 5, "factor": 0.5},
    {"first": 5, "factor": 2},  # grows, with no cap
    {"first": 5, "factor": 2, "cap": 4},
    {"first": 5, "ramp": (1, 0)},
    {"first": 5, "jitter": 1},
    {"first": 5, "jitter": -0.1},
])
def test_a_schedule_that_cannot_be_kept_is_refused(kwargs):
    with pytest.raises(ValueError):
        Schedule(**kwargs)


# --- The give-up ------------------------------------------------------------


def test_a_device_gives_up_after_two_permanent_faults_in_a_row():
    give_up = GiveUp(permanent_tries=2)
    assert give_up.after(Fault.PERMANENT) is False
    assert give_up.after(Fault.TRANSIENT) is False  # starts the count again
    assert give_up.after(Fault.PERMANENT) is False
    assert give_up.after(Fault.PERMANENT) is True


def test_a_transient_fault_never_gives_up():
    give_up = GiveUp(permanent_tries=1)
    assert not any(give_up.after(Fault.TRANSIENT) for _ in range(1000))


def test_a_give_up_needs_at_least_one_try():
    with pytest.raises(ValueError):
        GiveUp(permanent_tries=0)


# --- The supervisor ---------------------------------------------------------


class _Fatal(Exception):
    pass


def _cloud_fault(cause: object) -> Fault:
    return Fault.PERMANENT if isinstance(cause, _Fatal) else Fault.TRANSIENT


def test_the_cloud_agent_walks_its_schedule_and_stops_at_a_fatal_refusal():
    told: list[tuple[str, str]] = []
    supervisor = Supervisor(
        Schedule(first=5, factor=2, cap=300), fault_class=_cloud_fault,
        tell=lambda state, reason: told.append((state, reason)),
    )
    assert [supervisor.failed(OSError("down")) for _ in range(3)] == [5, 10, 20]
    assert supervisor.failed(_Fatal(), "This system's key was removed.") is None
    assert supervisor.given_up is True
    assert told[-1] == (GIVEN_UP, "This system's key was removed.")
    assert {state for state, _ in told[:-1]} == {RETRYING}


def test_an_event_stream_stops_at_a_refused_login():
    supervisor = Supervisor(Schedule(first=1, factor=2, cap=30))
    assert supervisor.failed(Fault.TRANSIENT) == 1
    assert supervisor.failed(Fault.PERMANENT, "The device refused the login.") is None


def test_an_isc_peer_that_refuses_our_key_is_asked_again_slowly_and_never_given_up():
    supervisor = Supervisor(
        Schedule(first=5, factor=2, cap=60),
        permanent_tries=None, permanent_schedule=Schedule(first=300),
    )
    assert supervisor.failed(Fault.TRANSIENT) == 5
    assert [supervisor.failed(Fault.PERMANENT) for _ in range(50)] == [300] * 50
    assert supervisor.given_up is False


def test_a_device_supervisor_gives_up_after_its_second_permanent_fault():
    supervisor = Supervisor(Schedule(first=5), permanent_tries=2)
    assert supervisor.failed(Fault.PERMANENT) == 5
    assert supervisor.failed(Fault.PERMANENT) is None


def test_a_try_that_works_starts_the_schedule_and_the_count_again():
    told: list[str] = []
    supervisor = Supervisor(
        Schedule(first=5, factor=2, cap=60), permanent_tries=2,
        tell=lambda state, reason: told.append(state),
    )
    supervisor.failed(Fault.TRANSIENT)
    supervisor.failed(Fault.PERMANENT)
    supervisor.succeeded()
    assert told[-1] == RUNNING
    assert supervisor.failed(Fault.PERMANENT) == 5  # one permanent, not two
    assert supervisor.attempt == 1


def test_starting_over_tells_nobody_and_starts_the_schedule_and_the_count_again():
    """A person changed the setting that was refused: the next try is a
    fresh one, but nothing is running yet."""
    told: list[str] = []
    supervisor = Supervisor(
        Schedule(first=5, factor=2, cap=60), permanent_tries=2,
        tell=lambda state, reason: told.append(state),
    )
    supervisor.failed(Fault.TRANSIENT)
    supervisor.failed(Fault.PERMANENT)
    supervisor.start_over()
    assert told == [RETRYING, RETRYING]
    assert supervisor.attempt == 0
    assert supervisor.failed(Fault.PERMANENT) == 5  # one permanent, not two


def test_a_cause_that_names_its_own_wait_waits_it_and_the_fault_class_still_decides():
    supervisor = Supervisor(Schedule(first=86400), permanent_tries=1)
    assert supervisor.failed("busy", schedule=Schedule(first=300)) == 300
    assert supervisor.failed(Fault.PERMANENT, schedule=Schedule(first=300)) is None


def test_given_up_says_what_the_last_failure_answered():
    """A loop that goes on after a give-up (a person asked again) is not
    still given up once a failure is waited out."""
    supervisor = Supervisor(Schedule(first=5), permanent_tries=1)
    assert supervisor.failed(Fault.PERMANENT) is None
    assert supervisor.given_up is True
    assert supervisor.failed(Fault.TRANSIENT) == 5
    assert supervisor.given_up is False


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_a_failed_try_is_due_once_its_wait_has_passed():
    """When the next try is due lives on the supervisor, so a loop whose
    timer was cancelled (its connection dropped) can arm it again for the
    time left."""
    clock = _Clock()
    supervisor = Supervisor(Schedule(first=300), clock=clock)
    assert supervisor.left() is None
    assert supervisor.failed(Fault.TRANSIENT) == 300
    assert supervisor.left() == 300
    clock.now += 120
    assert supervisor.left() == 180
    clock.now += 500
    assert supervisor.left() == 0


@pytest.mark.parametrize("end", ["succeeded", "start_over", "give_up"])
def test_no_try_is_due_once_one_works_it_starts_over_or_it_gives_up(end):
    supervisor = Supervisor(Schedule(first=300), permanent_tries=2, clock=_Clock())
    supervisor.failed(Fault.PERMANENT)
    if end == "give_up":
        assert supervisor.failed(Fault.PERMANENT) is None
    else:
        getattr(supervisor, end)()
    assert supervisor.left() is None


# --- The service record -----------------------------------------------------


def test_the_service_states_are_the_supervisor_words_and_the_start_words():
    assert SERVICE_STATES == (RUNNING, RETRYING, GIVEN_UP, FAILED_TO_START, OFF)


def test_a_service_record_writes_its_three_keys():
    state = StateStore()
    record = ServiceRecord(state, "isc")
    record.mark(RETRYING, "A peer refused this system's key.")
    assert state.get("system.service.isc.state") == RETRYING
    assert state.get("system.service.isc.reason") == "A peer refused this system's key."
    assert datetime.fromisoformat(state.get("system.service.isc.since")).tzinfo is not None


def test_since_moves_only_when_the_state_does():
    state = StateStore()
    record = ServiceRecord(state, "cloud_agent")
    record.mark(RETRYING, "No answer from the cloud.")
    state.set("system.service.cloud_agent.since", "earlier")
    record.mark(RETRYING, "The cloud closed the connection.")
    assert state.get("system.service.cloud_agent.since") == "earlier"
    assert state.get("system.service.cloud_agent.reason") == "The cloud closed the connection."
    record.mark(RUNNING)
    assert state.get("system.service.cloud_agent.since") != "earlier"
    assert state.get("system.service.cloud_agent.reason") == ""


def test_a_supervisor_tells_a_service_record():
    state = StateStore()
    supervisor = Supervisor(Schedule(first=5), tell=ServiceRecord(state, "mdns_announcement").mark)
    supervisor.failed(Fault.TRANSIENT, "No network yet.")
    assert state.get("system.service.mdns_announcement.state") == RETRYING
    supervisor.succeeded()
    assert state.get("system.service.mdns_announcement.state") == RUNNING


def test_a_record_refuses_a_name_or_a_state_it_does_not_know():
    with pytest.raises(ValueError):
        ServiceRecord(StateStore(), "acme_service")
    record = ServiceRecord(StateStore(), SERVICES[0])
    with pytest.raises(ValueError):
        record.mark("sleeping")
