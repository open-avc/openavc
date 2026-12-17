"""A helper two plugins name (one MediaMTX, one FFmpeg in .deps/) is never
written into while another plugin may be running it."""

import sys
from unittest.mock import patch

import pytest

from openavc.core.plugin_native_deps import _extract_native_dep_file
from tests.test_plugin_installer import _make_tar_archive, _make_zip_archive


class TestHelperAnotherPluginMayBeRunning:
    """Two plugins can name the same helper (one MediaMTX, one FFmpeg in
    .deps/), and installing the second must not write into the file the
    first is running: on a Mac every later start of a program rewritten in
    place is killed, and Linux and Windows refuse the write."""

    _ARCHIVES = {
        "zip": ("https://x/mediamtx.zip", lambda data: _make_zip_archive("mediamtx", data)),
        "tar.gz": ("https://x/mediamtx.tar.gz",
                   lambda data: _make_tar_archive("mediamtx", data, compression="gz")),
    }

    @pytest.fixture
    def deps(self, tmp_path):
        deps = tmp_path / ".deps"
        deps.mkdir()
        return deps

    def _install(self, deps_dir, fmt, data):
        url, build = self._ARCHIVES[fmt]
        _extract_native_dep_file("MediaMTX", url, build(data), "mediamtx", deps_dir)

    @pytest.mark.parametrize("fmt", ["zip", "tar.gz"])
    def test_the_same_helper_already_there_is_left_untouched(self, deps, fmt):
        target = deps / "mediamtx"
        target.write_bytes(b"HELPER-1.18.2")
        before = target.stat()

        self._install(deps, fmt, b"HELPER-1.18.2")

        after = target.stat()
        assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)

    def test_a_different_helper_takes_the_old_ones_place(self, deps):
        (deps / "mediamtx").write_bytes(b"HELPER-OLD")

        self._install(deps, "tar.gz", b"HELPER-NEW")

        target = deps / "mediamtx"
        assert target.read_bytes() == b"HELPER-NEW"
        if sys.platform != "win32":
            assert target.stat().st_mode & 0o777 == 0o755
        assert [p.name for p in deps.iterdir()] == ["mediamtx"]

    @pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot replace an open file")
    def test_a_program_running_the_old_helper_keeps_its_own_file(self, deps):
        target = deps / "mediamtx"
        target.write_bytes(b"HELPER-OLD")
        old_inode = target.stat().st_ino

        with open(target, "rb") as running:
            self._install(deps, "tar.gz", b"HELPER-NEW")
            assert running.read() == b"HELPER-OLD"

        assert target.read_bytes() == b"HELPER-NEW"
        assert target.stat().st_ino != old_inode

    def test_a_helper_that_cannot_take_the_old_ones_place_leaves_it_as_it_was(self, deps):
        target = deps / "mediamtx"
        target.write_bytes(b"HELPER-OLD")

        with patch("openavc.core.plugin_native_deps.os.replace", side_effect=PermissionError("in use")):
            with pytest.raises(PermissionError):
                self._install(deps, "tar.gz", b"HELPER-NEW")

        assert target.read_bytes() == b"HELPER-OLD"
        assert [p.name for p in deps.iterdir()] == ["mediamtx"]
