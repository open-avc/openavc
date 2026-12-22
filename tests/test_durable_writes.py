"""Every file the server writes in place reaches the disk before it replaces
the old one (openavc/utils/fileio.py).

A bare ``os.replace`` of a freshly written temp file is atomic and still not
safe: on storage mounted so that nothing writes a renamed file's contents out
first (appliance hardware), a power cut a few seconds after the rename brings
the file back empty. So a module that puts a file in place asks
``utils/fileio`` (``atomic_write_bytes``, ``atomic_write_text``, or
``replace_durably`` for a temp file it built itself), and this test fails a
module that calls ``os.replace`` or ``os.rename`` itself, unless it is one of
the renames listed below, each of which moves something already on disk or
flushes it on its own.
"""

from __future__ import annotations

import ast
from pathlib import Path

import openavc

PACKAGE = Path(openavc.__file__).parent

# module (relative to the package) -> (how many renames, why each is safe)
RENAMES_ALLOWED: dict[str, tuple[int, str]] = {
    "utils/fileio.py": (2, "THE durable rename: contents flushed before, the folder after"),
    "utils/backup_zip.py": (1, "the zip is flushed before (flush_file) and the folder after"),
    "core/backup_manager.py": (
        2, "write_zip's place callbacks: write_zip flushes the zip before and the folder after",
    ),
    "core/project_swap.py": (
        1, "a whole project's swap: what it staged is flushed first (fileio.flush_tree), the folder after",
    ),
    "core/ai_undo.py": (
        1, "a finished copy of the project, a folder: flushed first (fileio.flush_tree), the folder after",
    ),
    "core/plugin_update.py": (4, "whole plugin folders swapped aside and back"),
    "updater/backup.py": (7, "whole trees and links moved back at a rollback"),
    "core/state_persister.py": (1, "an unreadable state.json moved aside: a file already on disk"),
    "settings_file.py": (
        2, "a system.json that cannot be read moved aside, and back when the new one cannot be written",
    ),
    "transport/ssh_identity.py": (
        1, "the key's fallback claim: flushed before it takes the name, the folder after",
    ),
    "host_control.py": (
        1, "a request handed to the privileged helper and taken at once: nothing is kept",
    ),
}


def _renames(source: str) -> int:
    count = 0
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("replace", "rename")
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "os"
        ):
            count += 1
    return count


def _renames_by_module() -> dict[str, int]:
    found = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        count = _renames(path.read_text(encoding="utf-8"))
        if count:
            found[path.relative_to(PACKAGE).as_posix()] = count
    return found


def test_no_module_puts_a_file_in_place_without_the_durable_helper():
    found = _renames_by_module()
    unexplained = {
        module: count for module, count in found.items()
        if count > RENAMES_ALLOWED.get(module, (0, ""))[0]
    }
    assert not unexplained, (
        "These modules call os.replace or os.rename themselves: "
        f"{unexplained}. Write the file with utils/fileio.atomic_write_bytes or "
        "atomic_write_text, or put a temp file you built in place with "
        "replace_durably, so a power cut cannot bring it back empty. A rename "
        "that moves something already on disk goes in RENAMES_ALLOWED with why."
    )


def test_the_list_holds_no_rename_that_is_gone():
    found = _renames_by_module()
    stale = {
        module: allowed for module, (allowed, _why) in RENAMES_ALLOWED.items()
        if found.get(module, 0) < allowed
    }
    assert not stale, f"RENAMES_ALLOWED names more renames than these modules make: {stale}"
