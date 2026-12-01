"""Why a plugin ends: THE reasons the platform ends one for.

Each is a word. The loader (core/plugin_loader.py) is given one with every
end and decides from it what the end adds to the stop: a plugin that is
leaving the project or the system is forgotten, and one whose own start
failed has nothing mounted to take down. Every door that ends a plugin names
its reason from here, so no two doors spell one differently.
"""

from __future__ import annotations

# The project's entry for the plugin was turned off: in the Programmer, by
# the AI assistant, or by a project that was loaded with it turned off.
SWITCHED_OFF = "switched_off"
# The project no longer lists the plugin: its entry was removed, or a project
# was loaded that has none.
NOT_IN_PROJECT = "not_in_project"
# The plugin is being uninstalled.
REMOVED = "removed"
# The plugin is restarted to take new settings; its start follows.
SETTINGS = "settings"
# A new version of the plugin is being installed.
UPDATE = "update"
# The server is stopping or restarting.
SERVER_STOPPING = "server_stopping"
# The plugin's callbacks failed too many times in a row.
FAILURES = "failures"
# The plugin's own start raised or timed out.
START_FAILED = "start_failed"

STOP_REASONS = (
    SWITCHED_OFF,
    NOT_IN_PROJECT,
    REMOVED,
    SETTINGS,
    UPDATE,
    SERVER_STOPPING,
    FAILURES,
    START_FAILED,
)
