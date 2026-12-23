"""The audit's own pass: it sends the commands it can check and put back, one at a time.

The person starts it with one press on the commands step, after a sentence that says it will change
what the device is doing and put each change back. Each command it tries is a trial like a pressed
one (``audit/commands.py``): the same Send, the same window, the same read of what it declares it
sets, and the person can still answer "Did it happen?" for it. What it sends, with what values, and
the send that puts each back come from ``audit/auto_plan.py``, planned again before every command
from the device as it reports itself then.

**Putting back.** After each command's window closes, the pass sends its way back unless nothing
reached the device and every variable still reads as before (a refusal before a byte went out).
It waits up to ``BACK_RETRY_SECONDS`` for the driver to be connected first: some devices close
their control port for a moment on a change (an input switch). The put-back counts only once it
reached the device, and the variables must read what they read before. One that does not
gets one more try after ``BACK_RETRY_SECONDS`` (a projector that refuses a command just after
another); if it still does not, the pass stops at once and says what was left changed, so the
person can put it back at the device. Stop, Test another driver, Connect again, Finish, Cancel, a
timeout and a lost connection all end the pass the same way: a command sent and not yet put back is
put back first while the driver can still reach the device, in one short window with no second
try, and not at all when it already reads as before.

**How many.** At most ``MAX_TRIES`` commands, a put-back not counted; each takes about two windows.
What is not tried, and why, is kept with the pass for the wizard and the report.

Every trial the pass sends carries ``audit_pass``: ``{"role": "try" | "put_back", "of": <the
trial put back, for a put-back>}``, so the report and the suggested confidence keep what the audit
sent apart from what the person sent.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any

from openavc.audit.auto_plan import Device, NotTried, Step, plan
from openavc.audit.auto_plan import preview as planned
from openavc.audit.session import AuditError
from openavc.audit.setting_reading import secret_status_values, shown_status_value
from openavc.ui.matrix_inference import propose_matrices
from openavc.utils.boolean_words import value_text
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.audit.commands import CommandPass, CommandTrial

log = get_logger(__name__)

MAX_TRIES = 12
BACK_RETRY_SECONDS = 15.0
# How long a put-back is watched when the audit is stopping: one short window, no second try, so
# a Stop answers within a request's time.
STOP_BACK_SECONDS = 5.0
# How often a put-back waiting for the link looks again.
LINK_POLL_SECONDS = 0.1
LABEL = "the automatic commands"
NOTHING_TO_TRY = (
    "No command can be tried automatically: each one needs a confirmation, a restart or a file "
    "first, declares nothing it changes, or cannot be put back. Send them one at a time."
)
LEFT_CHANGED = "{label} was not put back: it is {now} and was {before}. Set it back at the device."
DISCONNECTED = "Stopped: the device disconnected."
STOPPED = "Stopped before every command was tried."
ERROR = "Stopped by an error."
NOT_PUT_BACK = "{label} was not put back. Check it at the device."

IDLE, RUNNING, DONE = "idle", "running", "done"


class AutoPass:
    """The pass for one driver run's commands step."""

    def __init__(self, commands: "CommandPass") -> None:
        self.commands = commands
        self.status = IDLE
        # One row per command tried: {"try", "back", "command", "label", "put_back"}; put_back is
        # True, False, or None when nothing needed putting back.
        self.steps: list[dict[str, Any]] = []
        self.not_tried: list[NotTried] = []
        self.ended: str = ""
        self.left_changed: list[dict[str, Any]] = []
        self.back_retry_seconds = BACK_RETRY_SECONDS
        self.stop_back_seconds = STOP_BACK_SECONDS
        self._task: asyncio.Task | None = None
        # How many it could try, and why the rest cannot be, as last planned with nothing watched.
        self._can_try = 0
        self._preview: list[NotTried] = []
        # The step sent and not yet put back.
        self._open: tuple[Step, "CommandTrial"] | None = None

    @property
    def running(self) -> bool:
        return self.status == RUNNING

    # -- what it reads ------------------------------------------------------------------------------

    def device(self) -> Device:
        """The device as the plan reads it now."""
        commands = self.commands
        sandbox = commands.run.listen.sandbox
        reading = commands._reading()
        children = _children(reading.driver)
        config = getattr(reading.driver, "config", None)
        routes = propose_matrices(
            sandbox.device_id, dict(reading.info), _rows(reading.driver, children),
            config if isinstance(config, dict) else None, declared_only=True,
        )
        return Device(
            catalog=commands.catalog(), state=dict(sandbox.device_state()), driver=reading,
            children=children, routes=routes,
            moving=set(commands.run.moving_since(time.time() - _moving_seconds())),
        )

    def preview(self) -> tuple[int, list[NotTried]]:
        """How many commands the pass could try now, and why each other one could not be; nothing
        while the driver is not connected."""
        if not self._link_up():
            return 0, []
        try:
            return planned(self.device())
        except Exception:
            log.debug("Planning the automatic commands failed", exc_info=True)
            return 0, []

    # -- running ------------------------------------------------------------------------------------

    async def start(self) -> None:
        commands = self.commands
        commands._refuse_if_busy()
        listen = commands._live()
        step, skipped = plan(self.device(), set())
        if step is None:
            self.not_tried = skipped
            raise AuditError(NOTHING_TO_TRY)
        listen.end_window_now("The audit's own pass started")
        commands.session.enter_step("commands")
        self.status, self.steps, self.not_tried, self.ended, self.left_changed = RUNNING, [], skipped, "", []
        commands.session.add_timeline(
            "commands.auto", "Started sending commands automatically, each put back once checked.",
            run=commands.run.index,
        )
        commands.publish_update()
        self._task = commands.session.track_task(asyncio.create_task(self._run()), fails=self._failed)

    async def _run(self) -> None:
        """Plan, try, put back, until nothing is left, the cap, or a stop. A raise ends the pass in
        ``_failed``, a cancel in ``stop``."""
        done: set[str] = set()
        while len(self.steps) < MAX_TRIES:
            if not self._link_up():
                self.ended = DISCONNECTED
                break
            step, self.not_tried = plan(self.device(), done)
            if step is None:
                break
            done |= {step.send.command, step.back.command}
            if not await self._one(step):
                break
        self._close()

    async def _one(self, step: Step) -> bool:
        """Try one command and put it back; False when the pass must stop. The step is open from the
        moment its command is sent, so a stop inside its window still puts it back."""
        tried = self.commands.open_audit_trial(step.send, role="try")
        self._open = (step, tried)
        row = {"try": tried.number, "back": None, "command": step.send.command, "label": step.send.label,
               "put_back": None}
        self.steps.append(row)
        await self.commands._send_and_watch(tried)
        if _needs_back(tried, step, self):
            row["put_back"] = await self._put_back(step, tried, row)
        self._open = None
        self.commands.publish_update()
        return row["put_back"] is not False

    async def _put_back(self, step: Step, tried: "CommandTrial", row: dict[str, Any],
                        stopping: bool = False) -> bool:
        """Send the way back and check it read back; once more after ``back_retry_seconds``, unless
        the audit is stopping (one short window then). Each attempt first waits up to
        ``back_retry_seconds`` for the link: a device that closes its port for a moment on a change
        (an input switch) is put back once the driver reconnects."""
        window = self.stop_back_seconds if stopping else None
        for attempt in range(1 if stopping else 2):
            if attempt:
                await asyncio.sleep(self.back_retry_seconds)
            if not await self._link_back(0.0 if stopping else self.back_retry_seconds):
                break
            back = self.commands.open_audit_trial(step.back, role="put_back", of=tried.number)
            row["back"] = back.number
            await self.commands._send_and_watch(back, window=window)
            if self._back_sent(row) and self._reads_before(step):
                return True
        self._left_changed(step)
        return False

    def _link_up(self) -> bool:
        """Is the driver connected to the device now? Started is not enough: a dropped link
        reconnects in the background, and nothing sent then reaches the device."""
        listen = self.commands.run.listen
        return self.commands._connected() and listen.sandbox.connected()

    async def _link_back(self, seconds: float) -> bool:
        """Is the link up, or up again within ``seconds``?"""
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while not self._link_up():
            if loop.time() >= end:
                return False
            await asyncio.sleep(LINK_POLL_SECONDS)
        return True

    def _back_sent(self, row: dict[str, Any]) -> bool:
        """Did the row's put-back reach the device? A reading of the old value does not prove it."""
        from openavc.audit.commands import _sent

        return any(t.number == row.get("back") and _sent(t) for t in self.commands.trials)

    def _reads_before(self, step: Step) -> bool:
        device = self.device()
        return all(device.holds(key, value, device.state.get(key)) for key, value in step.before.items())

    def _left_changed(self, step: Step) -> None:
        device = self.device()
        secret = secret_status_values(device.driver.info)
        self.left_changed = [
            {"state_key": key, "label": device.label(key), "before": shown_status_value(secret, key, value),
             "now": shown_status_value(secret, key, device.state.get(key))}
            for key, value in step.before.items() if not device.holds(key, value, device.state.get(key))
        ]
        first = self.left_changed[0] if self.left_changed else None
        self.ended = LEFT_CHANGED.format(
            label=first["label"], now=_shown(first["now"]), before=_shown(first["before"]),
        ) if first else _ending(DISCONNECTED if not self._link_up() else "", step.send.label)
        self.commands.session.add_timeline("commands.auto_left_changed", self.ended, run=self.commands.run.index)

    def _close(self) -> None:
        if self.status != RUNNING:
            return
        self.status = DONE
        self.commands.session.add_timeline("commands.auto_done", self.summary(), run=self.commands.run.index)
        self.commands.publish_update()

    def summary(self) -> str:
        """What the pass did, in the one sentence the wizard, the timeline and the report show."""
        return summary(self.steps, self.ended)

    def _failed(self, exc: BaseException) -> None:
        """The pass raised: the command it was on closes with the failure (the commands step's own
        catch), and the pass ends saying so."""
        opened, self._open = self._open, None
        if opened is not None:
            self._row(opened[1])["put_back"] = False
        self.ended = self.ended or _ending(ERROR, opened[0].send.label if opened else None)
        self.commands._failed(exc)
        self._close()

    async def stop(self, why: str = STOPPED) -> None:
        """End the pass now; a command sent and not put back goes back first."""
        await self._cancel()
        opened, self._open = self._open, None
        left = await self._settle_open(*opened) if opened is not None else None
        if self.status == RUNNING and not self.ended:
            self.ended = _ending(why, left)
        self._close()

    async def _cancel(self) -> None:
        """Cancel the running pass and wait for it to unwind (never the task that is asking)."""
        task = self._task
        if task is None or task.done() or task is asyncio.current_task():
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _settle_open(self, step: Step, tried: "CommandTrial") -> str | None:
        """Put back the step the stop caught; the label of its command when it is left not put back.
        A put-back already sent that reads as before is not sent again."""
        row = self._row(tried)
        if self._back_sent(row) and self._reads_before(step):
            row["put_back"] = True
            return None
        if not _needs_back(tried, step, self):
            return None
        row["put_back"] = await self._stop_put_back(step, tried, row)
        return None if row["put_back"] else step.send.label

    async def _stop_put_back(self, step: Step, tried: "CommandTrial", row: dict[str, Any]) -> bool:
        if not self._link_up():
            return False
        try:
            return await self._put_back(step, tried, row, stopping=True)
        except Exception:
            log.warning("Putting %s back failed as the automatic commands stopped", step.send.label, exc_info=True)
            return False

    def _row(self, tried: "CommandTrial") -> dict[str, Any]:
        """The row of the command tried as ``tried`` (an empty one if it has none)."""
        return next((r for r in self.steps if r["try"] == tried.number), {})

    # -- what it shows ------------------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """The pass for the wizard and the report. Before it runs, ``not_tried`` is why each command
        could not be tried now, planned again whenever nothing is being watched."""
        if self.status != RUNNING and self.commands.current() is None:
            self._can_try, self._preview = self.preview()
        not_tried = self._preview if self.status == IDLE else self.not_tried
        return {
            "status": self.status,
            "can_try": self._can_try,
            "max_tries": MAX_TRIES,
            "steps": [dict(r) for r in self.steps],
            "not_tried": [n.to_dict() for n in not_tried],
            "ended": self.ended,
            "summary": self.summary() if self.status != IDLE else "",
            "left_changed": [dict(c) for c in self.left_changed],
        }


def _ending(why: str, left: str | None) -> str:
    """Why the pass ended, and the command it left not put back, if any."""
    left_line = NOT_PUT_BACK.format(label=left) if left else ""
    return " ".join(part for part in (why, left_line) if part)


def summary(steps: list[dict[str, Any]], ended: str = "") -> str:
    """How many commands were tried, how many put back, how many needed nothing put back, and why
    the pass ended early when it did."""
    tried = len(steps)
    back = sum(1 for s in steps if s.get("put_back") is True)
    nothing = sum(1 for s in steps if s.get("put_back") is None)
    line = f"{tried} command{'s were' if tried != 1 else ' was'} tried automatically, {back} put back"
    line += f", {nothing} with nothing to put back." if nothing else "."
    return f"{line} {ended}" if ended else line


def _needs_back(tried: "CommandTrial", step: Step, auto: AutoPass) -> bool:
    """Put back unless nothing reached the device and every variable still reads as before."""
    sent = tried.heard is not None and tried.heard.may_have_sent()
    return sent or not auto._reads_before(step)


def _children(driver: Any) -> dict[str, list[Any]]:
    """Each child type's registered local ids, in order; none for a driver class (not connected)."""
    kinds = getattr(driver, "get_child_entity_types", None)
    listing = getattr(driver, "list_children", None)
    if not callable(kinds) or not callable(listing):
        return {}
    try:
        return {str(ctype): list(listing(ctype)) for ctype in kinds()}
    except Exception:
        return {}


def _rows(driver: Any, children: dict[str, list[Any]]) -> dict[str, list[dict[str, Any]]]:
    """The roster as the routing reader takes it: each child's local id and its padded id."""
    return {
        ctype: [{"local_id": local, "local_id_padded": _padded(driver, ctype, local)} for local in ids]
        for ctype, ids in children.items()
    }


def _padded(driver: Any, ctype: str, local: Any) -> str:
    try:
        return str(driver.format_child_id(ctype, local))
    except Exception:
        return str(local)


def _moving_seconds() -> float:
    from openavc.audit.commands import ALREADY_MOVING_SECONDS

    return ALREADY_MOVING_SECONDS


def _shown(value: Any) -> str:
    return value_text(None if value == "" else value, "nothing")
