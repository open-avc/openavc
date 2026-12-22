"""system.json on disk: how it is read, the copy of it that was last good, and
what becomes of one that cannot be read.

THE rule: a settings file that is there and cannot be read (a comma lost in a
hand edit, a file another account owns, a damaged disk) is never read as
default settings. The defaults hold no password, so the next person to open
the Programmer would be offered the setup screen, and the next save would write
them over the file. Only a file that is not there is a system with no settings
yet.

``SystemConfig`` (system_config.py) keeps ``system.json.last-good`` beside the
file, written with every save and brought up to date at each start with a file
edited by hand. An unreadable file is answered from it: the server runs with
the settings it last saved, keeps the file as ``system.json.unreadable`` and
writes a readable one in its place. With no copy to read either, the server is
locked (``lock``): the settings are the defaults, nobody can sign in, only
approved panels open, and nothing is saved over the file until somebody
corrects it or resets the login (api/auth.apply_reset_request).
"""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openavc.utils.fileio import TempName, atomic_write_bytes

_TEMP = TempName(".system_")


@dataclass(frozen=True)
class Reading:
    """What a settings file held. ``values`` is None when there is no file, or
    when there is one and ``problem`` says why it cannot be read."""

    values: dict[str, Any] | None
    problem: str = ""


@dataclass(frozen=True)
class FileProblem:
    """system.json could not be read when this server started: why, in words
    that quote nothing from it, and whether the last good copy stood in."""

    reason: str
    recovered: bool


class SettingsFileUnreadable(OSError):
    """A save refused: system.json cannot be read and no copy of it can, so
    writing the settings in use would replace it with defaults. ``sentence``
    is what the door that was saving answers (api/errors)."""

    sentence = "The settings file (system.json) could not be read at startup. Correct it, then restart OpenAVC."


def good_copy(path: Path) -> Path:
    return path.with_name(path.name + ".last-good")


def set_aside_name(path: Path) -> Path:
    return path.with_name(path.name + ".unreadable")


def read(path: Path, sections: dict[str, Any]) -> Reading:
    """The settings in ``path``. ``sections`` are the defaults, whose names
    must each hold a group of settings where the file has them. Any encoding
    an editor saves JSON in is read, a byte order mark included."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return Reading(None)
    except PermissionError:
        return Reading(None, "OpenAVC does not have permission to read it")
    except OSError as e:
        return Reading(None, f"the system could not read it ({e.strerror or type(e).__name__})")
    if not raw.strip():
        return Reading(None, "it is empty")
    try:
        values = json.loads(raw)
    except json.JSONDecodeError as e:
        return Reading(None, f"line {e.lineno}, column {e.colno}: {e.msg}")
    except (UnicodeDecodeError, RecursionError):
        return Reading(None, "it is not JSON text")
    return _checked(values, sections)


def _checked(values: Any, sections: dict[str, Any]) -> Reading:
    if not isinstance(values, dict):
        return Reading(None, "it is not a JSON object")
    for name in sections:
        if not isinstance(values.get(name, {}), dict):
            return Reading(None, f'"{name}" does not hold a group of settings')
    return Reading(values)


def lock(settings: dict[str, Any]) -> None:
    """The runtime settings of a server that cannot read its own: a password
    nobody knows, so it is not offered for setup, and approved panels only.
    What the environment sets is layered on afterwards and still counts."""
    settings["auth"]["programmer_password"] = secrets.token_urlsafe(32)
    settings["auth"]["allow_anonymous"] = False
    settings["panels"]["access"] = "approved"


def write(path: Path, content: bytes) -> None:
    """``content`` in place of ``path``, whole or not at all (utils/fileio)."""
    atomic_write_bytes(path, content, temp=_TEMP)


def write_over_unreadable(path: Path, content: bytes) -> None:
    """``content`` in place of a file that could not be read, which is kept
    beside it (``set_aside_name``). The file is copied there, so ``path`` is
    never missing meanwhile: a system with no file at all is one with no
    settings yet. One that cannot be read to copy is moved, and moved back
    when the write then fails."""
    aside = set_aside_name(path)
    try:
        write(aside, path.read_bytes())
    except OSError:
        os.replace(path, aside)
        try:
            write(path, content)
        except OSError:
            os.replace(aside, path)
            raise
        return
    write(path, content)
