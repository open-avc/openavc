"""When this system checks for updates by itself, and what one check asks.

``UpdateManager`` owns the task that runs ``check_every`` and what OpenAVC's
own check does. On appliance hardware every check looks for panel software
too (``everything``), so one switch and one interval govern both.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_HOURS = 24


def hours_between(raw: Any) -> int:
    """The saved interval as whole hours, ``DEFAULT_HOURS`` for one that
    cannot be used: a word would stop the checks for good, and zero or less
    would never let them rest."""
    try:
        hours = int(raw)
    except (TypeError, ValueError):
        log.warning("Invalid auto_check_interval_hours %r; using %d", raw, DEFAULT_HOURS)
        return DEFAULT_HOURS
    if hours <= 0:
        log.warning("auto_check_interval_hours must be positive (got %r); using %d", raw, DEFAULT_HOURS)
        return DEFAULT_HOURS
    return hours


async def check_every(hours: int, check: Callable[[], Awaitable[Any]]) -> None:
    """Check shortly after a start, then every ``hours``. A check that fails is logged, and the next one runs."""
    wait = 30
    while True:
        await asyncio.sleep(wait)
        try:
            await check()
        except Exception as e:
            log.warning("Update check failed: %s", e)
        wait = hours * 3600


async def everything(
    check_openavc: Callable[[], Awaitable[dict[str, Any]]],
    check_panel_software: Callable[[], Awaitable[str]] | None,
) -> dict[str, Any]:
    """OpenAVC's own answer, with the newer panel software found beside it as
    ``panel_software_available`` ("" for none)."""
    answer, panel_software = await asyncio.gather(check_openavc(), _panel_software(check_panel_software))
    return {**answer, "panel_software_available": panel_software}


async def _panel_software(check: Callable[[], Awaitable[str]] | None) -> str:
    if check is None:
        return ""
    try:
        return await check()
    except Exception:
        log.exception("The check for panel software failed")
        return ""
