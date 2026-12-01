"""THE rule for how a loop that keeps something going tries again: how long
it waits before each new try, which faults are worth waiting out, and when
it gives up.

**The wait** is a :class:`Schedule`: an optional ramp of first waits, then a
wait that grows by ``factor`` from ``first`` up to ``cap``, each one moved
by up to ``jitter`` either way and never longer than the cap. A loop
declares its own numbers as a Schedule beside the reasons for them (a
device's steady interval, the cloud's longest wait from the wire contract)
and asks it for every wait (:meth:`Schedule.wait`); no loop works a wait out
by itself. The ones that ask: a device's reconnect
(core/device_reconnect.py), the cloud agent's connection (cloud/agent.py),
an Inter-System peer (core/isc.py), a device's event stream
(transport/http_client.py), the trusted certificate's retry
(cloud/cert_manager.py), the network announcement's start
(discovery/mdns_advertiser.py), a filled-in setting's save
(core/learned_config.py), the appliance's missing programs
(system/os_programs.py) and the update manager's start
(core/runtime_services.py).

**The fault-class hook** answers, for what made a try fail, whether it is
:attr:`Fault.TRANSIENT` (waiting can clear it) or :attr:`Fault.PERMANENT`
(only a person can). **The give-up** is :class:`GiveUp`: a run of
permanent faults in a row as long as its ``permanent_tries`` ends the
trying, a transient one starts that count again, and a transient fault never
ends it by itself. A :class:`Supervisor` puts the three together for one
loop and tells whoever is listening (a service's record,
core/runtime_services.py) when it is running, retrying or has given up. The
cloud agent, an Inter-System peer, a device's event stream, the trusted
certificate, the network announcement and the update manager's start each
run on one, with their own fault class; the device's reconnect asks the
give-up rule (GiveUp) alone.

**A task that ends on an error** stops its service as surely as a give-up,
with nobody to try again: the task is set off by utils/background.py, which
logs the end, and :func:`stopped_until_restart` tells the service's
listener given up with ``NEEDS_A_RESTART``. A task the service starts again
by itself (a timer the next connection arms) is logged and nothing more.

Standard library only: core/, cloud/, transport/, discovery/ and system/ all
import it.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Callable

#: What a supervised loop tells its listener (core/runtime_services.py
#: keeps these words on a service's record, beside its own two).
RUNNING = "running"
RETRYING = "retrying"
GIVEN_UP = "given_up"


@dataclass(frozen=True)
class Schedule:
    """How long a loop waits before each new try.

    ``ramp`` gives the first waits one by one; after it, the wait starts at
    ``first`` and is multiplied by ``factor`` for each further try, up to
    ``cap``. ``jitter`` moves each wait by up to that fraction either way
    (0.2 is plus or minus 20%) so a room full of loops that failed together
    does not try again together; the cap still bounds the moved wait. A
    schedule that grows must have a cap.
    """

    first: float
    factor: float = 1.0
    cap: float | None = None
    ramp: tuple[float, ...] = ()
    jitter: float = 0.0

    def __post_init__(self) -> None:
        for holds, why in _SCHEDULE_RULES:
            if not holds(self):
                raise ValueError(why)

    def base(self, attempt: int) -> float:
        """The wait before try ``attempt`` again (0 is the first retry),
        before any jitter."""
        attempt = max(int(attempt), 0)
        if attempt < len(self.ramp):
            return self.ramp[attempt]
        steps = attempt - len(self.ramp)
        if self.factor == 1:
            return self.first
        # Past the cap there is nothing to multiply (and no float to overflow).
        if steps >= math.log(self.cap / self.first, self.factor):
            return self.cap
        return min(self.first * self.factor ** steps, self.cap)

    def wait(
        self,
        attempt: int,
        *,
        stretch: float = 1.0,
        rand: Callable[[float, float], float] | None = None,
    ) -> float:
        """The wait before try ``attempt`` again, jittered. ``stretch``
        multiplies it first (a device that keeps dropping just after it
        connects waits longer); the cap bounds the result. ``rand`` draws the
        jitter (``random.uniform``, looked up at each wait)."""
        wait = self.base(attempt) * stretch
        if self.jitter:
            draw = rand or random.uniform
            wait *= 1.0 + draw(-self.jitter, self.jitter)
        if self.cap is not None:
            wait = min(wait, self.cap)
        return wait

    def steady(self, first: float) -> "Schedule":
        """This schedule with ``first`` as its wait after the ramp: a loop
        whose steady wait is a setting builds it from the setting's value."""
        return replace(self, first=first)


#: What a schedule must be to be kept, each with the words for one that is not.
_SCHEDULE_RULES: tuple[tuple[Callable[[Schedule], bool], str], ...] = (
    (lambda s: s.first > 0, "a schedule's first wait must be more than 0"),
    (lambda s: s.factor >= 1, "a schedule's factor must be 1 or more"),
    (lambda s: s.factor == 1 or s.cap is not None, "a schedule that grows must have a cap"),
    (lambda s: s.cap is None or s.cap >= s.first,
     "a schedule's cap must be at least its first wait"),
    (lambda s: all(wait > 0 for wait in s.ramp),
     "every wait in a schedule's ramp must be more than 0"),
    (lambda s: 0 <= s.jitter < 1, "a schedule's jitter must be from 0 up to 1"),
)


class Fault(Enum):
    """What the fault-class hook answers for what made a try fail."""

    TRANSIENT = "transient"  # waiting can clear it: try again on the schedule
    PERMANENT = "permanent"  # only a person can clear it: counts toward the give-up


#: The fault-class hook: what made a try fail, answered transient or permanent.
FaultClass = Callable[[object], Fault]


def _always_transient(_cause: object) -> Fault:
    return Fault.TRANSIENT


@dataclass
class GiveUp:
    """THE give-up rule: ``permanent_tries`` permanent faults in a row end
    the trying; a transient fault starts the count again and never ends it by
    itself. ``permanent_tries=None`` never gives up (a permanent fault only
    changes how long the loop waits, :class:`Supervisor`)."""

    permanent_tries: int | None = 1
    in_a_row: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        if self.permanent_tries is not None and self.permanent_tries < 1:
            raise ValueError("permanent_tries must be 1 or more, or None")

    def after(self, fault: Fault) -> bool:
        """Count one failed try; True when the trying ends here."""
        if fault is not Fault.PERMANENT:
            self.in_a_row = 0
            return False
        self.in_a_row += 1
        return self.permanent_tries is not None and self.in_a_row >= self.permanent_tries

    def reset(self) -> None:
        self.in_a_row = 0


#: Who a supervisor tells: (one of RUNNING, RETRYING, GIVEN_UP, the reason).
Listener = Callable[[str, str], None]

#: Why a service reads given up when a task that keeps it going ended on an
#: error: nothing starts that task again until the server restarts.
NEEDS_A_RESTART = (
    "Stopped on an error. Restart the server to start it again; the server "
    "log has the details."
)


def stopped_until_restart(tell: Listener | None) -> Callable[[BaseException], None]:
    """What a service hands utils/background.py as ``then`` for a task whose
    end stops the service until the server restarts: ``tell`` hears given
    up, with NEEDS_A_RESTART. A service nobody listens to says nothing."""

    def told(_exc: BaseException) -> None:
        if tell is not None:
            tell(GIVEN_UP, NEEDS_A_RESTART)

    return told

#: What a failed try hands :meth:`Supervisor.failed`: the cause the hook
#: classifies (an exception, a fault code), or a Fault a loop has decided.
Cause = object


class Supervisor:
    """One loop's tries: its schedule, its fault-class hook and its give-up,
    and who is told how it is.

    A loop calls :meth:`failed` after each failed try, and waits what it
    answers before the next, or stops when it answers None (given up); it
    calls :meth:`succeeded` once a try works, which starts the schedule and
    the give-up count again, and :meth:`start_over` when something outside
    the loop makes the next try a fresh one (a person changed the setting
    that was refused, the far end moved). ``permanent_schedule`` is how long
    it waits after a permanent fault when the give-up never comes
    (``permanent_tries=None``): a peer that refuses our key is asked again
    slowly, since a person may fix it on the other side.

    When the next try is due is kept here too (:meth:`left`), so a loop whose
    timer is cancelled with its connection (the trusted certificate's retry)
    arms it again for the time left when the connection comes back.
    """

    def __init__(
        self,
        schedule: Schedule,
        *,
        fault_class: FaultClass = _always_transient,
        permanent_tries: int | None = 1,
        permanent_schedule: Schedule | None = None,
        tell: Listener | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.schedule = schedule
        self.permanent_schedule = permanent_schedule or schedule
        self._fault_class = fault_class
        self._give_up = GiveUp(permanent_tries)
        self._tell = tell
        self._clock = clock or time.monotonic
        self.attempt = 0  # failed tries since the last one that worked
        self.given_up = False
        self.due_at: float | None = None  # the clock's time the next try is due

    def classify(self, cause: Cause) -> Fault:
        """What the hook answers for ``cause`` (a Fault answers itself)."""
        if isinstance(cause, Fault):
            return cause
        return self._fault_class(cause)

    def failed(
        self, cause: Cause, reason: str = "", *, schedule: Schedule | None = None,
    ) -> float | None:
        """A try failed because of ``cause``: the wait before the next, or
        None when the loop gives up. ``reason`` is the words the listener is
        told. ``schedule`` is the wait for a cause that names its own (the
        cloud saying an earlier request is still running); the fault class
        still decides the give-up."""
        fault = self.classify(cause)
        self.given_up = self._give_up.after(fault)
        if self.given_up:
            self.due_at = None
            self._say(GIVEN_UP, reason)
            return None
        if schedule is None:
            schedule = self.permanent_schedule if fault is Fault.PERMANENT else self.schedule
        wait = schedule.wait(self.attempt)
        self.due_at = self._clock() + wait
        self.attempt += 1
        self._say(RETRYING, reason)
        return wait

    def succeeded(self) -> None:
        """A try worked: the next failure waits the schedule's first wait."""
        self.start_over()
        self._say(RUNNING, "")

    def start_over(self) -> None:
        """The next try is a fresh one: the schedule and the give-up count
        start again, and nobody is told anything, since nothing has worked
        yet."""
        self.attempt = 0
        self._give_up.reset()
        self.given_up = False
        self.due_at = None

    def left(self) -> float | None:
        """Seconds until the next try is due (0 once it is), or None when no
        try is waiting: the loop runs, has given up, or is starting over."""
        if self.due_at is None:
            return None
        return max(self.due_at - self._clock(), 0.0)

    def _say(self, state: str, reason: str) -> None:
        if self._tell is not None:
            self._tell(state, reason)
