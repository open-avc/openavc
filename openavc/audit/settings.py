"""Device settings: write one, see it read back, put the old value back.

A driver's device settings (``device_settings``) are values that live on the
device itself: a name, a network option, a mode it keeps across restarts. The
audit tests the one the person picks, the way production writes it:

- **The write** goes through the sandbox manager's ``set_device_setting``: the
  setting must be declared, the device connected, and the value passes the
  platform's ``validate_device_setting_value`` gate (which also puts it in its
  declared type).
- **The read-back** is the device manager's own rule for a queued write
  (``DeviceManager.await_setting_readback``): the device reports the value,
  in its own form if it likes, within two poll cycles and some slack.
- **The old value goes back** the same way at once, and is read back too.

**Nothing is written that cannot be put back.** The audit writes a setting
only when it can read the value the setting has now (the status value it
reads back through, the platform's ``readback_state_key``, as the device page
shows it, is one the device has reported) and that value is one the setting
accepts (the same gate the write passes), never writes the value it already
has, and puts back any setting still changed when the driver stops: Test
another driver, Connect again, Finish, Cancel or a timeout. "Put it back"
retries a restore that did not read back.

Whether the device shows a value (the one asked for is there already, a
write the device never reported, a fresh read that says what was there) is
read by the rule that confirms the write (``readback_confirms``), so a
device that reports an option's label shows its value.

A write counts as sent from the moment it starts, so an audit that ends while
the device has not reported it back yet still puts the old value back; so does
a write whose call failed after bytes had gone to the device. The value put
back is read fresh first when the driver has a status query for it
(``query_for``), so a change made at the device since the last poll is the
one restored.

One setting at a time, and never while a command is being watched, so a
read-back belongs to the write that asked for it.

**A setting the driver marks secret** (``drivers/secret_params.is_secret_device_setting``,
an access code) is tested the same way, and its value never leaves as
itself: it reads ``***`` in the list, the trial, every sentence and every
refusal, and each value the audit handles (typed, read, written back) is
kept with the run's secrets before anything is sent, so the traffic, an
error the driver raised and the report mask it wherever else it turns up.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from openavc.audit.command_catalog import command_catalog
from openavc.audit.command_window import WindowRecord
from openavc.audit.commands import QUERY_WINDOW_SECONDS
from openavc.audit.driver_reading import model_for, reading_of
from openavc.audit.observe import command_sent_nothing, recorded
from openavc.audit.session import AuditError, error_sentence
from openavc.core.setting_readback import readback_confirms, readback_state_key
from openavc.drivers.base import validate_device_setting_value
from openavc.drivers.secret_params import is_secret_device_setting
from openavc.utils.boolean_words import value_text
from openavc.utils.log_redaction import REDACTED, secret_text
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.audit.passes import DriverRun
    from openavc.audit.session import AuditSession

log = get_logger(__name__)

# The longest the audit waits for a setting it puts back as the driver stops,
# so ending an audit never waits out a long poll cycle.
STOP_READBACK_SECONDS = 5.0

WRITING = "writing"
RESTORING = "restoring"
DONE = "done"

NO_SUCH_SETTING = "{driver} has no device setting named {key}."
CANNOT_READ = (
    "OpenAVC cannot read {label} from the device, so it could not put it back. "
    "The audit leaves it alone."
)
NOT_REPORTED_YET = "The device has not reported {label} yet. Once it does, the audit can test it."
CANNOT_PUT_BACK = (
    "{label} is {value} now, which is not a value OpenAVC can write back ({why}), so "
    "the audit does not change it."
)
SAME_VALUE = "{label} is {value} already. Choose a different value to test writing it."
BUSY = "Wait for {label} to finish before changing a setting."
NOTHING_TO_PUT_BACK = "{label} was not changed by the audit, so there is nothing to put back."
NOT_CONNECTED_YET = "Connect the driver first, on the Connect and listen step."


# Parts of a setting's declaration the wizard's value field has no use for.
_NOT_FOR_THE_FIELD = frozenset({"write", "label", "help", "state_key", "setup"})


def _value_text(value: Any) -> str:
    return value_text(value, "nothing")


def _shown(secret: bool, value: Any) -> Any:
    """A setting's value as the audit shows it: ``***`` for a secret one."""
    return REDACTED if secret and value not in (None, "") else recorded(value)


@dataclass
class SettingTrial:
    """One setting written and put back."""

    number: int
    key: str
    label: str
    # The value it had (as the device reported it, and as it is written
    # back), and the value asked for, in the setting's declared type.
    original: Any
    value: Any
    started_at: float
    restore_value: Any = None
    status: str = WRITING
    # Each half: {"at", "error", "confirmed", "value", "after"}, plus "sent"
    # (a failed call had already sent bytes), "interrupted" (the audit
    # ended before the read-back did) and "stopped" (the audit's own failure
    # while it waited, as a sentence); ``restore`` also says whether the
    # audit did it on its own as the driver stopped.
    write: dict[str, Any] = field(default_factory=dict)
    restore: dict[str, Any] | None = None
    # The device's state before the write (for "what changed").
    before: dict[str, Any] = field(default_factory=dict)
    # The driver marks the setting secret: its values read as ``***``.
    secret: bool = False

    def shown(self, value: Any) -> Any:
        """A value of this setting as the trial shows it."""
        return _shown(self.secret, value)

    def shown_half(self, half: dict[str, Any]) -> dict[str, Any]:
        """One half (the write or the put-back) as the trial shows it."""
        return {**half, "value": self.shown(half["value"])} if "value" in half else dict(half)

    def put_back(self) -> bool:
        """The original value is back, as far as the device says."""
        return bool(self.restore and self.restore.get("confirmed"))

    def needs_putting_back(self) -> bool:
        """The write may have reached the device and the original is not
        confirmed back."""
        return "at" in self.write and _may_have_landed(self.write) and not self.put_back()

    def can_put_back(self) -> bool:
        """"Put it back" takes this trial: it is over, and still needs
        putting back. The route asks it, and the wizard shows the button by
        it (``can_put_back`` in :meth:`to_dict`)."""
        return self.status == DONE and self.needs_putting_back()

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "key": self.key,
            "label": self.label,
            "original": self.shown(self.original),
            "value": self.shown(self.value),
            "started_at": self.started_at,
            "status": self.status,
            "write": self.shown_half(self.write),
            "restore": self.shown_half(self.restore) if self.restore else None,
            "can_put_back": self.can_put_back(),
            "summary": setting_sentence(self) if self.status == DONE else "",
        }


class SettingsPass:
    """The device settings of one driver run."""

    def __init__(
        self,
        session: "AuditSession",
        run: "DriverRun",
        *,
        stop_readback_seconds: float = STOP_READBACK_SECONDS,
    ) -> None:
        self.session = session
        self.run = run
        self.stop_readback_seconds = stop_readback_seconds
        self.trials: list[SettingTrial] = []
        self._task: asyncio.Task | None = None
        self._final: list[dict[str, Any]] | None = None
        # The list as the wizard last heard it.
        self._catalog_sent: list[dict[str, Any]] | None = None

    # -- what there is --------------------------------------------------------

    def _live(self):
        listen = self.run.listen
        if listen is None or not listen.sandbox.started:
            raise AuditError(NOT_CONNECTED_YET)
        return listen

    def _declaration(self, key: str) -> Any:
        """The device setting ``key`` as the driver declares it, or None."""
        return (self._definitions().get("device_settings") or {}).get(key)

    def _definitions(self) -> Mapping[str, Any]:
        return model_for(self.run).info

    def _readback_key(self, key: str) -> str | None:
        """The status value the setting ``key`` reads back through
        (``readback_state_key``), or None when the driver declares none."""
        variables = self._definitions().get("state_variables") or {}
        return readback_state_key(key, self._declaration(key), variables)

    def _secret(self, key: str) -> bool:
        return is_secret_device_setting(model_for(self.run).driver, key)

    def _keep(self, trial: SettingTrial, *values: Any) -> None:
        """A secret setting's values, kept with the run's secrets and the
        device's masking before anything is sent, as a secret parameter's are
        (``commands._keep_secrets``)."""
        if not trial.secret:
            return
        texts = {text for v in values if (text := secret_text(v))}
        if texts:
            self.run.secrets |= texts
            if self.run.listen is not None:
                self.run.listen.sandbox.observer.add_secrets(texts)

    def _masked(self, text: str) -> str:
        """An error's words with every secret known masked (a driver's
        exception may repeat the value it was given)."""
        listen = self.run.listen
        return listen.sandbox.observer.redactor().value(text) if listen is not None else text

    def catalog(self) -> list[dict[str, Any]]:
        """Every device setting the driver declares, with the value it has
        now and whether the audit can test it (and why not)."""
        listen = self.run.listen
        if self._final is not None and (listen is None or not listen.sandbox.started):
            return self._final
        reading = model_for(self.run)
        info = reading.info
        variables = info.get("state_variables") or {}
        state = listen.sandbox.device_state() if listen is not None and listen.sandbox.started else {}
        out = []
        for key, sdef in (info.get("device_settings") or {}).items():
            sdef = sdef if isinstance(sdef, dict) else {}
            state_key = readback_state_key(key, sdef, variables)
            current = state.get(state_key) if state_key is not None else None
            label = str(sdef.get("label") or key)
            reason = (
                CANNOT_READ.format(label=label) if state_key is None
                else NOT_REPORTED_YET.format(label=label) if current is None
                else ""
            )
            out.append({
                "key": key,
                "label": label,
                "help": str(sdef.get("help") or ""),
                # What the value field needs (type, allowed values, range): the
                # declaration as the driver wrote it, less how it is written.
                "definition": {
                    k: v for k, v in sdef.items() if k not in _NOT_FOR_THE_FIELD
                },
                "state_key": state_key,
                "value": _shown(is_secret_device_setting(reading.driver, key), current),
                "can_write": not reason,
                "reason": reason,
            })
        return out

    def current(self) -> SettingTrial | None:
        if self.trials and self.trials[-1].status != DONE:
            return self.trials[-1]
        return None

    # -- writing ----------------------------------------------------------------

    async def write(self, key: str, value: Any) -> SettingTrial:
        """Write ``value``, read it back, put the old value back, read that
        back (in the background)."""
        listen = self._live()
        self._refuse_if_busy()
        entry = next((s for s in self.catalog() if s["key"] == key), None)
        if entry is None:
            raise AuditError(NO_SUCH_SETTING.format(
                driver=self.run.choice.identity.get("name") or self.run.choice.driver_id, key=key,
            ))
        if not entry["can_write"]:
            raise AuditError(entry["reason"])
        sdef = self._declaration(key)
        try:
            typed = validate_device_setting_value(key, sdef, value)
        except ValueError as exc:
            raise AuditError(str(exc)) from exc
        original = listen.sandbox.device_state().get(entry["state_key"])
        # Shown as the trial shows it before there is one.
        shown = SettingTrial(0, key, entry["label"], original, typed, 0.0, secret=self._secret(key))
        if readback_confirms(key, sdef, typed, original):
            raise AuditError(SAME_VALUE.format(
                label=entry["label"], value=_value_text(shown.shown(original)),
            ))
        try:
            restore_value = validate_device_setting_value(key, sdef, original)
        except ValueError as exc:
            raise AuditError(CANNOT_PUT_BACK.format(
                label=entry["label"], value=_value_text(shown.shown(original)), why=exc,
            )) from exc
        trial = SettingTrial(
            number=len(self.trials) + 1,
            key=key,
            label=entry["label"],
            original=original,
            value=typed,
            restore_value=restore_value,
            started_at=time.time(),
            before=dict(listen.sandbox.device_state()),
            secret=shown.secret,
        )
        self._keep(trial, value, typed, original, restore_value)
        self.trials.append(trial)
        self.session.enter_step("commands")
        self.session.add_timeline(
            "setting.writing",
            f"Writing {trial.label}: {_value_text(trial.shown(typed))} "
            f"(it was {_value_text(trial.shown(original))}).",
            run=self.run.index, setting=key,
        )
        self._publish(trial)
        self._task = self.session.track_task(
            asyncio.create_task(self._round_trip(trial)),
            fails=lambda exc: self._failed(trial, exc),
        )
        return trial

    async def put_back(self, key: str) -> SettingTrial:
        """"Put it back": restore the original of the last write of ``key``
        whose restore did not read back."""
        self._live()
        self._refuse_if_busy()
        trial = next((t for t in reversed(self.trials) if t.key == key), None)
        if trial is None or not trial.can_put_back():
            label = trial.label if trial else key
            raise AuditError(NOTHING_TO_PUT_BACK.format(label=label))
        trial.status = RESTORING
        self._publish(trial)
        self._task = self.session.track_task(
            asyncio.create_task(self._restore_only(trial)),
            fails=lambda exc: self._failed(trial, exc),
        )
        return trial

    def _refuse_if_busy(self) -> None:
        busy = self.current()
        if busy is not None:
            raise AuditError(BUSY.format(label=busy.label))
        commands = self.run.commands
        label = commands.busy_with() if commands is not None else None
        if label is not None:
            raise AuditError(BUSY.format(label=label))

    @staticmethod
    def _half() -> dict[str, Any]:
        return {"at": time.time(), "error": "", "confirmed": False, "value": None}

    async def _one(
        self, trial: SettingTrial, value: Any, *, half: dict[str, Any],
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """One write of ``value`` to ``trial``'s setting and its read-back,
        recorded in ``half`` as it goes (the caller holds it before anything
        is sent)."""
        sandbox = self.run.listen.sandbox
        key = trial.key
        started = half["at"]
        sdef = self._declaration(key) or {}
        state_key = self._readback_key(key)
        # Already showing the value written (a restore after a write the
        # device never reported): the read-back passes at once and proves
        # nothing unless the device reports again.
        held = readback_confirms(key, sdef, value, sandbox.device_state().get(state_key))
        mark = sandbox.state.seq
        # Every message sent from here until the call is over, kept for the
        # report or not.
        heard = WindowRecord(sandbox.observer)
        try:
            await sandbox.manager.set_device_setting(sandbox.device_id, key, value)
        except asyncio.CancelledError:
            half["interrupted"] = True
            raise
        except Exception as exc:
            half["error"] = self._masked(error_sentence(exc))
            # A call that failed after bytes went out may still have changed it.
            half["sent"] = not command_sent_nothing(
                heard.sent(), started, time.time(), grace=0.0, started_inclusive=True,
            )
            return half
        finally:
            heard.close()
        try:
            confirmed, actual = await sandbox.manager.await_setting_readback(
                sandbox.device_id, key, value, timeout=timeout,
            )
        except asyncio.CancelledError:
            half["interrupted"] = True
            raise
        self._keep(trial, actual)
        half.update({
            "confirmed": confirmed,
            "value": recorded(actual),
            "after": round(time.time() - started, 1),
            "unchanged": confirmed and held and state_key not in sandbox.written_after(mark),
        })
        return half

    async def _refresh_original(self, trial: SettingTrial) -> None:
        """Read the value to put back fresh, when the driver has a status
        query for it that is sendable without asking: the last poll may be
        older than a change made at the device since. A query a single Send
        warns about is not sent on the person's behalf."""
        sandbox = self.run.listen.sandbox
        sdef = self._declaration(trial.key) or {}
        state_key = self._readback_key(trial.key)
        query = next((
            c for c in command_catalog(reading_of(sandbox.driver))
            if c["query_for"] == state_key and c["sendable_without_asking"]
        ), None)
        if query is None:
            return
        asked = sandbox.state.seq
        try:
            await sandbox.manager.send_command(sandbox.device_id, query["name"], {})
        except asyncio.CancelledError:
            raise
        except Exception:
            log.debug("Reading %s before writing it failed", trial.key, exc_info=True)
            return
        end = time.monotonic() + QUERY_WINDOW_SECONDS
        while state_key not in sandbox.written_after(asked) and time.monotonic() < end:
            await asyncio.sleep(0.05)
        fresh = sandbox.device_state().get(state_key)
        heard = state_key in sandbox.written_after(asked)
        self._keep(trial, fresh)
        self.session.add_timeline(
            "setting.read",
            f"Asked the device for {trial.label} before writing it ({query['label']}): "
            + (f"it reports {_value_text(trial.shown(fresh))}." if heard
               else "no reply, so the audit puts "
               f"back {_value_text(trial.shown(trial.original))}, the value it last reported."),
            run=self.run.index, setting=trial.key,
        )
        # The value it would put back, said another way (a label for its
        # value) or not at all: nothing moved at the device.
        if fresh is None or readback_confirms(trial.key, sdef, trial.restore_value, fresh):
            return
        trial.original = fresh
        trial.restore_value = validate_device_setting_value(trial.key, sdef, fresh)
        self._keep(trial, trial.restore_value)
        trial.before = dict(sandbox.device_state())

    async def _round_trip(self, trial: SettingTrial) -> None:
        try:
            try:
                await self._refresh_original(trial)
            except ValueError as exc:
                trial.write = {"at": time.time(), "error": CANNOT_PUT_BACK.format(
                    label=trial.label, value=_value_text(trial.shown(trial.original)), why=exc,
                ), "confirmed": False, "value": None, "sent": False}
                self.session.add_timeline(
                    "setting.written", trial.write["error"], run=self.run.index, setting=trial.key,
                )
                return
            if readback_confirms(
                trial.key, self._declaration(trial.key), trial.value, trial.original,
            ):
                # Changed at the device to the value asked for: nothing to write.
                trial.write = {"at": time.time(), "error": SAME_VALUE.format(
                    label=trial.label, value=_value_text(trial.shown(trial.original)),
                ), "confirmed": False, "value": None, "sent": False}
                self.session.add_timeline(
                    "setting.written", trial.write["error"], run=self.run.index, setting=trial.key,
                )
                return
            trial.write = self._half()
            try:
                await self._one(trial, trial.value, half=trial.write)
            finally:
                self.session.add_timeline(
                    "setting.written", _write_sentence(trial),
                    run=self.run.index, setting=trial.key,
                )
            if not trial.needs_putting_back():
                return
            trial.status = RESTORING
            self._publish(trial)
            await self._restore(trial)
        finally:
            trial.status = DONE
            self._publish(trial)

    def _failed(self, trial: SettingTrial, exc: BaseException) -> None:
        """The write or the put-back raised: the half it was on records the
        failure, and the setting is still put back when the driver stops
        (or by Put it back) if the write may have landed. Called by the
        session with the tracked task's exception."""
        why = self._masked(error_sentence(exc))
        half = trial.restore if trial.restore is not None else trial.write
        if "at" not in half:
            # Nothing was written yet.
            half.update({"at": time.time(), "error": why, "confirmed": False,
                         "value": None, "sent": False})
        else:
            half["stopped"] = why
        trial.status = DONE
        self.session.add_timeline(
            "setting.failed", setting_sentence(trial), run=self.run.index, setting=trial.key,
        )
        self._publish(trial)

    async def _restore_only(self, trial: SettingTrial) -> None:
        try:
            await self._restore(trial)
        finally:
            trial.status = DONE
            self._publish(trial)

    async def _restore(self, trial: SettingTrial, *, automatic: bool = False,
                       timeout: float | None = None) -> None:
        half = self._half()
        half["automatic"] = automatic
        trial.restore = half
        try:
            await self._one(trial, trial.restore_value, half=half, timeout=timeout)
        finally:
            self.session.add_timeline(
                "setting.restored", _restore_sentence(trial, half),
                run=self.run.index, setting=trial.key,
            )

    async def stop(self) -> None:
        """Before the driver stops: finish or cancel what is running, and put
        back every setting the audit changed that is not back yet."""
        task = self._task
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        listen = self.run.listen
        running = listen is not None and listen.sandbox.started
        for trial in self.trials:
            if trial.needs_putting_back() and running:
                try:
                    await self._restore(
                        trial, automatic=True, timeout=self.stop_readback_seconds,
                    )
                except Exception:
                    log.warning("Putting back %s failed as the audit stopped", trial.key,
                                exc_info=True)
            trial.status = DONE
        if running:
            self._final = self.catalog()
        self._publish()

    # -- reading ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        current = self.current()
        return {
            "catalog": self.catalog(),
            "current": current.number if current is not None else None,
            "trials": [t.to_dict() for t in self.trials],
        }

    def report_record(self) -> dict[str, Any]:
        return {
            "catalog": self.catalog(),
            "trials": [t.to_dict() for t in self.trials],
        }

    def refresh(self) -> None:
        """Tell the wizard the list again when the device's reports have
        moved it: a value the device reported after the driver connected is
        what makes a setting one the audit can put back."""
        catalog = self.catalog()
        if catalog != self._catalog_sent:
            self._catalog_sent = catalog
            self.session.publish({
                "type": "audit.settings", "run": self.run.index, "settings": {"catalog": catalog},
            })

    def _publish(self, trial: SettingTrial | None = None) -> None:
        commands = self.run.commands
        if commands is not None:
            commands.publish_update()  # "what changed" moves with a setting too
        current = self.current()
        catalog = self.catalog()
        self._catalog_sent = catalog
        self.session.publish({
            "type": "audit.settings",
            "run": self.run.index,
            "settings": {
                "catalog": catalog,
                "current": current.number if current is not None else None,
                "trials": [trial.to_dict()] if trial is not None else [],
            },
        })


def _may_have_landed(half: dict[str, Any]) -> bool:
    """A write that went out, or failed after sending bytes."""
    return not half.get("error") or bool(half.get("sent"))


def _read_back(half: dict[str, Any]) -> str:
    """What the device said after one write."""
    if half.get("unchanged"):
        return (
            f"the device reported nothing new, so OpenAVC still shows "
            f"{_value_text(half['value'])} from before the write."
        )
    if half.get("confirmed"):
        return f"the device reported it back after {half['after']} s."
    if half.get("interrupted"):
        return "the audit ended before the device reported it back."
    if half.get("stopped"):
        return (
            "the audit stopped waiting for the device to report it back: "
            f"{half['stopped'].rstrip('.')}."
        )
    if half.get("value") is None:
        return "the device did not report it back."
    return f"the device still reports {_value_text(half['value'])}."


def _write_sentence(trial: SettingTrial) -> str:
    half, value, label = trial.shown_half(trial.write), trial.shown(trial.value), trial.label
    if half.get("error"):
        sent = " Bytes had already gone to the device." if half.get("sent") else ""
        return f"Could not write {_value_text(value)} to {label}: {half['error']}{sent}"
    return f"Wrote {_value_text(value)} to {label}: {_read_back(half)}"


def _restore_sentence(trial: SettingTrial, half: dict[str, Any]) -> str:
    half, value, label = trial.shown_half(half), trial.shown(trial.original), trial.label
    stopped = " as the driver stopped" if half.get("automatic") else ""
    if half.get("error"):
        return f"Could not put {label} back to {_value_text(value)}{stopped}: {half['error']}"
    return f"Put {label} back to {_value_text(value)}{stopped}: {_read_back(half)}"


def setting_sentence(trial: SettingTrial) -> str:
    """What happened to a setting, as the timeline, the wizard and the
    summary say it."""
    text = _write_sentence(trial)
    if trial.restore is not None:
        text += " " + _restore_sentence(trial, trial.restore)
    elif trial.write and _may_have_landed(trial.write):
        text += " It was not put back."
    return text


def settings_for(session: "AuditSession", run: "DriverRun", **timings: Any) -> SettingsPass:
    """The run's settings pass, made when the driver first connects."""
    if run.settings is None:
        run.settings = SettingsPass(session, run)
        run.extra["settings"] = run.settings.to_dict
    for name, value in timings.items():
        setattr(run.settings, name, value)
    return run.settings
