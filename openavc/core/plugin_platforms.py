"""Which systems a plugin runs on, in words: THE sentence for a plugin whose
``platforms`` leave out the system OpenAVC runs on ("Runs on Windows and
Linux; this system is macOS"). Browse shows it on the plugin's card with
Install off (core/plugin_browse.py), an update that would bring it is not
offered (core/plugin_updates.py), and the installer refuses with it
(core/plugin_installer.py ``NotForThisSystem``).

Whether a plugin runs on a platform is core/plugin_declarations.py's
``platform_supported``; which platform this is, core/plugin_loader.py's
``get_platform_id``. This module only says the answer.
"""

from __future__ import annotations

from typing import Any

from openavc.core import plugin_loader
from openavc.core.plugin_declarations import PLATFORM_IDS, platform_supported

#: Each platform id: the system it is, and the word that tells it apart from
#: that system's other ids ("" for a system with one).
SYSTEMS: dict[str, tuple[str, str]] = {
    "win_x64": ("Windows", ""),
    "linux_x64": ("Linux", "x64"),
    "linux_arm64": ("Linux", "ARM64"),
    "mac_arm64": ("macOS", "Apple silicon"),
    "mac_x64": ("macOS", "Intel"),
}


def not_for_this_system(platforms: Any, platform_id: str | None = None) -> str | None:
    """Why a plugin that declares ``platforms`` does not run here, as one
    sentence with no full stop, or None when it runs here: it lists this
    system or ``all``, declares none (None), or computes them when it runs.
    ``platform_id`` is this system's, read when not given.

    The plugin's systems are named in the table's order; a system it lists
    only some ids of is named with them ("Linux (x64)"), and this system is
    named with its own word when the plugin lists the same system for
    another processor ("this system is Linux (ARM64)").
    """
    here = platform_id or plugin_loader.get_platform_id()
    if platforms is None or platform_supported({"platforms": platforms}, here):
        return None
    listed = [p for p in PLATFORM_IDS if isinstance(platforms, (list, tuple)) and p in platforms]
    if not listed:
        return f"Does not run on {_this_system(here, listed, alone=True)}"
    return f"Runs on {_joined(_named(listed))}; this system is {_this_system(here, listed)}"


def _named(listed: list[str]) -> list[str]:
    """Each system ``listed`` names, with its ids' words when it names only
    some of that system's ids."""
    names: list[str] = []
    for system in dict.fromkeys(name for name, _ in SYSTEMS.values()):
        ids = [p for p, (name, _) in SYSTEMS.items() if name == system]
        mine = [p for p in ids if p in listed]
        if not mine:
            continue
        if len(mine) == len(ids):
            names.append(system)
        else:
            names.append(f"{system} ({' or '.join(SYSTEMS[p][1] for p in mine)})")
    return names


def _this_system(here: str, listed: list[str], *, alone: bool = False) -> str:
    """This system's name, with its own word when ``listed`` names the same
    system for another processor."""
    if here not in SYSTEMS:
        return "this system" if alone else "none of these"
    system, word = SYSTEMS[here]
    same_system = any(SYSTEMS[p][0] == system for p in listed)
    return f"{system} ({word})" if same_system and word else system


def _joined(names: list[str]) -> str:
    """"A", "A and B", "A, B and C"."""
    if len(names) < 3:
        return " and ".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"
