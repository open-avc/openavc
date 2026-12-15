"""The runtime must honor the configured file-logging settings.

``logging.file_enabled`` / ``max_size_mb`` / ``max_files`` are saved and shown
in the UI; they used to be ignored (the handler hardcoded 10 MB / 3 files and
was always added), a backend/frontend parity violation. These tests pin that
the settings drive the actual rotating file handler.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler

import pytest

from openavc.utils import logger as lg


def _patch_cfg(monkeypatch, tmp_path, settings: dict) -> None:
    class _Cfg:
        def get(self, section, key, default=None):
            return settings.get(key, default)

    monkeypatch.setattr("openavc.system_config.get_system_config", lambda: _Cfg())
    monkeypatch.setattr("openavc.system_config.get_log_dir", lambda: tmp_path)


_FMT = logging.Formatter("%(message)s")


def test_build_file_handler_disabled_returns_none(monkeypatch, tmp_path):
    _patch_cfg(monkeypatch, tmp_path, {"file_enabled": False})
    assert lg._build_file_handler(_FMT) is None


@contextmanager
def _built(monkeypatch, tmp_path, settings: dict):
    """The file handler built from ``settings``, closed afterwards."""
    _patch_cfg(monkeypatch, tmp_path, {"file_enabled": True, **settings})
    h = lg._build_file_handler(_FMT)
    try:
        yield h
    finally:
        h.close()


def test_build_file_handler_honors_size_and_count(monkeypatch, tmp_path):
    with _built(monkeypatch, tmp_path, {"max_size_mb": 25, "max_files": 7}) as h:
        assert isinstance(h, RotatingFileHandler)
        assert (h.maxBytes, h.backupCount) == (25 * 1024 * 1024, 7)


@pytest.mark.parametrize("size, count", [("oops", None), (0, -2)])
def test_build_file_handler_bad_or_non_positive_values_fall_back_to_defaults(monkeypatch, tmp_path, size, count):
    with _built(monkeypatch, tmp_path, {"max_size_mb": size, "max_files": count}) as h:
        assert (h.maxBytes, h.backupCount) == (50 * 1024 * 1024, 5)


def test_set_file_logging_hot_applies_and_disables(monkeypatch, tmp_path):
    """set_file_logging swaps the live handler: a custom size takes effect, and
    disabling removes the file handler entirely — no restart required."""
    root = logging.getLogger()
    saved_handlers = root.handlers[:]
    saved_fh = lg._file_handler
    try:
        _patch_cfg(monkeypatch, tmp_path, {
            "file_enabled": True, "max_size_mb": 12, "max_files": 4,
        })
        lg.set_file_logging()
        assert isinstance(lg._file_handler, RotatingFileHandler)
        assert lg._file_handler.maxBytes == 12 * 1024 * 1024
        assert lg._file_handler.backupCount == 4
        assert lg._file_handler in root.handlers

        _patch_cfg(monkeypatch, tmp_path, {"file_enabled": False})
        lg.set_file_logging()
        assert lg._file_handler is None
        assert not any(isinstance(h, RotatingFileHandler) for h in root.handlers)
    finally:
        # Restore the root logger to exactly the handler set we found it with.
        for h in root.handlers[:]:
            if h not in saved_handlers:
                root.removeHandler(h)
        for h in saved_handlers:
            if h not in root.handlers:
                root.addHandler(h)
        lg._file_handler = saved_fh


def test_a_zero_file_count_still_bounds_the_log_file(monkeypatch, tmp_path):
    """Python's rotating handler never rotates with no old files allowed, so a
    count of 0 would grow the file without limit: the fewest kept is one."""
    with _built(monkeypatch, tmp_path, {"max_size_mb": 0.001, "max_files": 0}) as h:
        for _ in range(60):
            h.emit(logging.LogRecord("acme", logging.INFO, __file__, 1, "x" * 100, None, None))

    assert (tmp_path / "openavc.log").stat().st_size <= 0.001 * 1024 * 1024 + 200
    assert (tmp_path / "openavc.log.1").exists()
