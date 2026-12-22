"""The data folder a test run keeps to, removed when the run ends.

``tests/conftest.py`` pins it before anything imports ``openavc.config``. The
process that makes the folder is the one that removes it: a parallel run's
workers are started with the folder already in their environment, so they
share the first process's and make none of their own.
"""

from __future__ import annotations

import atexit
import logging
import os
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

VARIABLE = "OPENAVC_DATA_DIR"
PREFIX = "openavc_test_import_"


def named_or_made(environ: Mapping[str, str]) -> str:
    """The data folder ``environ`` names (a developer's choice, or the folder
    of the run that started this process), or else a new empty one, removed
    when this process ends."""
    if VARIABLE in environ:
        return environ[VARIABLE]
    folder = Path(tempfile.mkdtemp(prefix=PREFIX))
    atexit.register(_remove, folder, os.getpid())
    return str(folder)


def _remove(folder: Path, made_by: int) -> None:
    """The folder removed by the process that made it, never by a copy of
    that process. One that cannot be removed is named, not raised: the run's
    own result stands."""
    if os.getpid() != made_by:
        return
    from openavc.utils.tree_removal import remove_tree

    # The server's log file is in the folder, and Windows keeps an open file.
    logging.shutdown()
    try:
        remove_tree(folder)
    except OSError as error:
        print(f"The test run's data folder could not be removed: {error}", file=sys.stderr)
