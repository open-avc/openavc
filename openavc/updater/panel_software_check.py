"""Newer panel software this system has found by itself.

``PanelSoftwareCheck`` asks what is offered (``panel_software_offer``), keeps
the answer, and says which of it an Install would put on this panel. With the
automatic switch on it installs what it finds. Putting a release on the panel,
and every rule for whether it may go on, is ``panel_software``'s: this module
is handed ``install`` and ``refresh`` and never touches a file.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openavc.updater.panel_software_declaration import Declaration
from openavc.updater.panel_software_offer import Offer, OfferFailed, offered
from openavc.utils.background import in_background

if TYPE_CHECKING:
    from openavc.updater.panel_software import StageOutcome, _Record

log = logging.getLogger(__name__)


class PanelSoftwareCheck:
    """What the last check found: the release on offer, and why a check got no answer."""

    def __init__(
        self, data_dir: Path, *,
        on_panel: Callable[[], tuple[Declaration | None, _Record | None]],
        install: Callable[[Offer], Awaitable[StageOutcome]],
        refresh: Callable[[], None],
    ):
        self._data_dir = data_dir
        self._on_panel = on_panel
        self._install = install
        self._refresh = refresh
        self._offer: Offer | None = None
        self._error = ""
        self._installing: asyncio.Task | None = None

    async def ask(self) -> Offer | None:
        """The release offered now, kept as what this system found."""
        self._offer, self._error = await offered(self._data_dir), ""
        return self._offer

    async def look(self) -> str:
        """Ask, publish what was found, and install it where the automatic
        switch is on. The version an Install would install, "" for none; asks
        nobody on a system with no panel software."""
        if self._on_panel()[0] is None:
            return ""
        try:
            await self.ask()
        except OfferFailed as e:
            # What an earlier check found stays: an install asks again.
            self._error = str(e)
        else:
            self._install_unasked()
        self._refresh()
        decl, record = self._on_panel()
        available = self._available(decl, record) if decl is not None else None
        if available is None:
            return ""
        log.info("Panel software: %s is available (this panel has %s)", available.version, decl.version)
        return available.version

    async def stop(self) -> None:
        task, self._installing = self._installing, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def _available(self, decl: Declaration, record: _Record | None) -> Offer | None:
        """The offered release an Install would put on this panel: newer than
        what it runs, and not on it already waiting to install by itself."""
        from openavc.updater.panel_software import INSTALL_WHEN_IDLE

        offer = self._offer
        if offer is None or offer.version_code <= decl.version_code:
            return None
        waiting = record is not None and record.install == INSTALL_WHEN_IDLE
        return None if waiting and record.version_code >= offer.version_code else offer

    def state_values(self, decl: Declaration, record: _Record | None) -> dict[str, Any]:
        """What is published about it, by field (``panel_software.STATE_FIELDS``)."""
        available = self._available(decl, record)
        return {
            "available_version": available.version if available else "",
            "available_version_code": available.version_code if available else None,
            "check_error": self._error,
        }

    def _install_unasked(self) -> None:
        """Start installing what was just found, where the automatic switch is
        on, beside the check: the download can take minutes."""
        if self._installing is not None and not self._installing.done():
            return
        if not _automatic() or not self._installs_unasked(*self._on_panel()):
            return
        self._installing = in_background(
            self._install_found(self._offer), log, "Panel software: the automatic install stopped",
        )

    def _installs_unasked(self, decl: Declaration | None, record: _Record | None) -> bool:
        """Whether the automatic switch may install the offer: not one
        somebody is to start at the panel, nor one this panel has already
        failed to install."""
        offer = self._available(decl, record) if decl is not None else None
        if offer is None:
            return False
        if record is not None and record.version_code >= offer.version_code:
            return False
        already_failed = decl.last_result in ("failed", "refused")
        return not (already_failed and decl.last_result_version == offer.version)

    async def _install_found(self, offer: Offer) -> None:
        outcome = await self._install(offer)
        if not outcome.success:
            log.warning("Panel software: %s was not installed automatically: %s", offer.version, outcome.message)
            self._offer, self._error = offer, outcome.message
            self._refresh()


def _automatic() -> bool:
    """Whether panel software a check finds installs with nobody asking:
    its own switch, and never while the system is set to notify only."""
    from openavc.system_config import get_system_config

    config = get_system_config()
    return bool(config.get("updates", "panel_software_auto_install", False)) and not config.get(
        "updates", "notify_only", False
    )
