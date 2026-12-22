"""What ``SystemConfig`` (system_config.py) does about its file: answers one
that cannot be read (settings_file.py has the rule), keeps the last good copy
beside it, and THE way a door changes settings, ``saved_or_put_back``: saved,
or every setting as it was.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from openavc import settings_file

log = logging.getLogger("openavc.system_config")


class SettingsKeeping:
    """A mixin of ``SystemConfig``, which holds the layers named here and
    writes the file (``save``, ``_file_content``)."""

    _data: dict[str, Any]
    _file_data: dict[str, Any]
    _raw_file: dict[str, Any]
    _in_force: dict[tuple[str, str], Any]
    _data_dir: Path
    _file_path: Path
    _file_problem: settings_file.FileProblem | None = None
    # An unreadable system.json is still in place: the next save keeps it
    # beside the one it writes.
    _unreadable_in_place = False

    def save(self, *, raise_errors: bool = False) -> None:
        raise NotImplementedError

    def _file_content(self) -> bytes:
        raise NotImplementedError

    @property
    def file_problem(self) -> settings_file.FileProblem | None:
        """Why system.json could not be read when this server started, or None."""
        return self._file_problem

    @property
    def locked(self) -> bool:
        """system.json cannot be read and neither can its last good copy: the
        server runs on defaults, locked (settings_file.lock), and saves
        nothing over the file."""
        return self._file_problem is not None and not self._file_problem.recovered

    def _stored_settings(self, sections: dict[str, Any]) -> dict[str, Any]:
        """What system.json holds, its last good copy's settings when it cannot
        be read, or nothing. ``sections`` are the defaults. Reads only: the simulator and the driver checks
        load the settings too, and the server's start is what puts a file
        right (``put_file_right``)."""
        reading = settings_file.read(self._file_path, sections)
        self._file_problem = None
        self._unreadable_in_place = bool(reading.problem)
        if not reading.problem:
            if reading.values is None:
                log.info("No system.json found at %s (using defaults, will create on first save)", self._file_path)
                return {}
            log.info("Loaded system config from %s", self._file_path)
            return reading.values
        saved = settings_file.read(settings_file.good_copy(self._file_path), sections).values
        self._file_problem = settings_file.FileProblem(reading.problem, recovered=saved is not None)
        if saved is None:
            log.error(
                "Cannot read %s (%s), and there is no saved copy of it. Nobody can sign in and no "
                "settings are saved until the file is corrected and OpenAVC is restarted.",
                self._file_path, reading.problem,
            )
            return {}
        log.error("Cannot read %s (%s). Using the settings from the last save.", self._file_path, reading.problem)
        return saved

    def _write_file(self) -> None:
        if self.locked:
            raise settings_file.SettingsFileUnreadable(
                f"it cannot be read ({self._file_problem.reason}), so it is not saved over"
            )
        self._data_dir.mkdir(parents=True, exist_ok=True)
        if self._unreadable_in_place:
            settings_file.write_over_unreadable(self._file_path, self._file_content())
            log.warning(
                "Kept the unreadable system.json as %s", settings_file.set_aside_name(self._file_path).name,
            )
            self._unreadable_in_place = False
            return
        settings_file.write(self._file_path, self._file_content())

    def keep_good_copy(self) -> None:
        """The last good copy brought up to date with the settings system.json
        holds, when it is not already: with every save, and at the server's
        start for a file edited by hand. A copy that cannot be written is
        logged; the settings themselves are saved."""
        if self.locked:
            return
        path, content = settings_file.good_copy(self._file_path), self._file_content()
        try:
            if path.exists() and path.read_bytes() == content:
                return
            settings_file.write(path, content)
        except OSError as e:
            log.warning("Could not keep a copy of the settings in %s: %s", path, e)

    def put_file_right(self) -> None:
        """At the server's start: a system.json that could not be read written
        again from the settings in use, the unreadable one kept beside it, so
        everything else that reads the file (the host's helpers, an earlier
        release) finds one it can read. Raises OSError when it cannot be."""
        if self._unreadable_in_place and not self.locked:
            self.save(raise_errors=True)

    def start_over_from_defaults(self) -> None:
        """Let a locked server's next save replace the file it cannot read:
        somebody with the run of the data folder asked for the login to be
        reset (api/auth.apply_reset_request), which is the way out for one who
        cannot correct the file. The file is kept beside the new one."""
        if self.locked:
            self._file_problem = settings_file.FileProblem(self._file_problem.reason, recovered=True)

    def dismiss_file_problem(self) -> None:
        """Somebody has read the notice of a file that was put right."""
        if not self.locked:
            self._file_problem = None

    def layers(self) -> tuple[dict[str, Any], ...]:
        """Every layer as it is now, for ``put_layers_back``. The settings in
        force are copied shallowly: a value there is replaced, never changed,
        and one of them is a marker known by identity (``_REPLACED``)."""
        return (
            copy.deepcopy(self._data), copy.deepcopy(self._file_data),
            copy.deepcopy(self._raw_file), dict(self._in_force),
        )

    def put_layers_back(self, layers: tuple[dict[str, Any], ...]) -> None:
        self._data, self._file_data, self._raw_file, self._in_force = layers

    @contextmanager
    def saved_or_put_back(self) -> Iterator[None]:
        """THE way a door changes settings: what is set inside is saved when
        the block ends, and when it cannot be, or the block raises, every
        setting is as it was before and the error is raised. A change left in
        memory would run until the next restart and then be gone. Nothing is
        awaited inside, or another request's change would be put back too."""
        before = self.layers()
        try:
            yield
            self.save(raise_errors=True)
        except BaseException:
            self.put_layers_back(before)
            raise
