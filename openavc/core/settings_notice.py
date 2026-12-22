"""The Dashboard's notice of a system.json that could not be read when this
server started (settings_file.py): the state keys it is published in.

``system.settings_recovery`` is ``"recovered"`` (the settings from the last
save are in use, and the file was put right), ``"unreadable"`` (default
settings are in use and nothing is saved until the file is corrected) or
``""``. ``system.settings_recovery_reason`` says what was wrong with it.
"""

from __future__ import annotations

from openavc.core.state_store import StateStore
from openavc.system_config import SystemConfig

KEY_STATE = "system.settings_recovery"
KEY_REASON = "system.settings_recovery_reason"

RECOVERED = "recovered"
UNREADABLE = "unreadable"


def publish(state: StateStore, config: SystemConfig) -> None:
    """Say what the start found, in state."""
    problem = config.file_problem
    outcome = "" if problem is None else RECOVERED if problem.recovered else UNREADABLE
    state.set(KEY_STATE, outcome, source="system")
    state.set(KEY_REASON, problem.reason if problem else "", source="system")


def dismiss(state: StateStore, config: SystemConfig) -> bool:
    """Somebody has read it. False when there was nothing to clear: no
    notice, or a file that still cannot be read, whose notice stays."""
    had_one = config.file_problem is not None and not config.locked
    config.dismiss_file_problem()
    publish(state, config)
    return had_one
