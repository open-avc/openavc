"""A device's queue of settings as its page reviews it: why a queued value did
not land the last time it was sent, and taking one value off the queue.

THE record of a queued value's failure is ``PendingFailures``, kept by the
setting door (core/pending_settings.py) for each device: the device reported
another value, or nothing at all, once the read-back window closed
(``reported``, None for nothing), or the send itself failed (``error``, the
sentence Change Setting answers a failed write with, so a driver's own text
stays in the log). A failure is kept with the value as it sat in the queue
and served (``queued_failures``) only while the queue still holds that value:
once the value is sent again, a newer one is queued, or it leaves the queue,
the reason no longer says how it stands (``keep_only`` after a clear or a
queue that comes in). A device that dropped during the send is away, not
failed. Kept while the server runs, never in the project; after a restart
the next send says again.

THE removal of one value from a device's queue, unsent, is
``remove_pending_setting``: through the queue keeper's ``remove``, which
with the engine's saves the queue to the project first
(core/pending_queue.py) and calls ``take_out`` back once the file holds it.

``PendingReviewMixin`` is mixed into ``PendingSettingsMixin``, which sets up
``_failures`` and the queue keeper; ``hold_queue`` is the rule both modules
write a device record's queue by.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TYPE_CHECKING

from openavc.core.device_errors import DeviceNotFoundError

if TYPE_CHECKING:
    from openavc.core.state_store import StateStore


def hold_queue(config: dict[str, Any], queue: dict[str, Any]) -> dict[str, Any]:
    """Make ``queue`` the queue a device's record holds, with no entry for
    an empty one; the queue it held before."""
    held = config.pop("pending_settings", None) or {}
    if queue:
        config["pending_settings"] = dict(queue)
    return held


@dataclass(frozen=True)
class _Failure:
    """One queued value's last failure, with the value as it was queued."""

    queued: Any
    reported: Any = None
    error: str | None = None


class PendingFailures:
    """Each device's queued values that did not land, by setting key."""

    def __init__(self) -> None:
        self._kept: dict[str, dict[str, _Failure]] = {}

    def not_read_back(self, device_id: str, key: str, queued: Any, reported: Any) -> None:
        """Queued value ``queued`` was sent, and the device reported
        ``reported`` (None: nothing) when the read-back window closed."""
        self._kept.setdefault(device_id, {})[key] = _Failure(queued, reported=reported)

    def send_failed(self, device_id: str, key: str, queued: Any, error: str) -> None:
        """Sending queued value ``queued`` failed; ``error`` says why."""
        self._kept.setdefault(device_id, {})[key] = _Failure(queued, error=error)

    def forget(self, device_id: str, key: str) -> None:
        """Drop setting ``key``'s failure: its value was sent again, or left
        the queue."""
        held = self._kept.get(device_id)
        if held is not None:
            held.pop(key, None)
            if not held:
                del self._kept[device_id]

    def keep_only(self, device_id: str, queue: dict[str, Any]) -> None:
        """Drop each failure whose value ``queue`` (the device's queue now)
        no longer holds: it left the queue, or another value took its place."""
        held = self._kept.pop(device_id, {})
        kept = {key: f for key, f in held.items() if key in queue and queue[key] == f.queued}
        if kept:
            self._kept[device_id] = kept

    def served(self, device_id: str, queue: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Each failure whose value ``queue`` (the device's queue now) still
        holds: key -> ``{"reported", "error"}``."""
        return {
            key: {"reported": failure.reported, "error": failure.error}
            for key, failure in self._kept.get(device_id, {}).items()
            if key in queue and queue[key] == failure.queued
        }


class PendingReviewMixin:
    """Why a queued value did not land, and taking one off the queue."""

    state: StateStore
    _device_configs: dict[str, dict[str, Any]]
    _failures: PendingFailures
    _queue_keeper: Any
    accepts_commands: Any

    def queued_settings(self, device_id: str) -> dict[str, Any]:
        """The device's queue as the running system holds it, a copy."""
        config = self._device_configs.get(device_id) or {}
        pending = config.get("pending_settings")
        return dict(pending) if isinstance(pending, dict) else {}

    def queued_failures(self, device_id: str) -> dict[str, dict[str, Any]]:
        """Why each value still queued did not land when last sent, by key."""
        return self._failures.served(device_id, self.queued_settings(device_id))

    async def remove_pending_setting(self, device_id: str, key: str) -> bool:
        """Take setting ``key``'s value off the device's queue, unsent, and
        answer whether one was queued. Kept by the queue keeper, which with
        the engine's saves the queue to the project first (waiting for the
        change lock) and raises when it cannot, the value still queued."""
        if device_id not in self._device_configs:
            raise DeviceNotFoundError(f"Device '{device_id}' not found")
        if key not in self.queued_settings(device_id):
            return False
        await self._queue_keeper.remove(device_id, key)
        return True

    def take_out(self, device_id: str, key: str) -> None:
        """Take setting ``key`` off the running queue (a keeper's removal,
        once kept), with the reason its value did not land."""
        config = self._device_configs.get(device_id)
        if config is not None:
            queue = self.queued_settings(device_id)
            queue.pop(key, None)
            hold_queue(config, queue)
        self._failures.forget(device_id, key)

    def _note_send_failure(self, run: Any, key: str, queued: Any, exc: Exception) -> None:
        """Keep why sending queued ``key`` failed in ``run`` (a pass over the
        queue), worded as Change Setting words a failed write (which logs a
        driver's own text). A device that dropped during the send is away,
        as a write to an away device is queued: nothing failed, nothing kept."""
        from openavc.api.error_messages import describe_setting_failure

        if not self.accepts_commands(run.device_id):
            return
        sentence = describe_setting_failure(exc, run.device_id, key, state=self.state, driver=run.driver)
        self._failures.send_failed(run.device_id, key, queued, sentence)
