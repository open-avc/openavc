"""An edit to the project made by code that may be running inside another
change.

A plugin hook, or an event handler a change awaits, runs while that change
holds the reload lock (``ProjectChangesMixin._running_hooks``), so an edit it
awaited there would wait for itself. ``apply_or_defer_project_edit`` is the
door for such code: outside a change the edit is applied before the call
returns, and inside one it waits in a task of its own and is applied right
after that change. A plugin's own device is its caller
(core/plugin_devices.py). A bookkeeping save has the same choice in
``ProjectChangesMixin.persist_or_defer_bookkeeping_change``.

Mixed into the engine through ``ProjectChangesMixin``, whose lock, hook count
and change door it uses. Logs under the engine's name.
"""

from __future__ import annotations

import asyncio

from openavc.utils.background import in_background
from openavc.utils.logger import get_logger

log = get_logger("openavc.core.engine")


class ProjectDeferredEditsMixin:
    """The edits made inside another change, and the door that takes them."""

    def _init_deferred_edits(self) -> None:
        # Each edit made inside another change, waiting in a task of its own
        # to be applied after it.
        self._deferred_edits: set[asyncio.Task] = set()

    async def apply_or_defer_project_edit(self, mutate, *, failed: str) -> None:
        """``apply_project_edit`` from code that may be running inside a
        change that holds the reload lock.

        Inside one (``_running_hooks``), the edit is applied right after it,
        in a task of its own, against the project current then: a refusal or
        a failure is logged as ``failed``, and an edit still waiting once the
        engine is stopping is dropped. Otherwise it is applied before this
        returns, raising what the door raises.
        """
        if not self._hook_runs:
            await self.apply_project_edit(mutate)
            return
        task = in_background(self._apply_deferred_edit(mutate), log, failed)
        self._deferred_edits.add(task)
        task.add_done_callback(self._deferred_edits.discard)

    async def _apply_deferred_edit(self, mutate) -> None:
        """An edit made inside another change, applied once that one is done."""
        async with self._lock_for_a_change():
            if not self.stopping:
                await self._change_locked(mutate, reconcile=True)
