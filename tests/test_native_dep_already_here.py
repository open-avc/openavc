"""A download a plugin names that is already in .deps/ is not fetched again.

Two plugins can bundle the same helper (one FFmpeg build, one MediaMTX), and
a plugin is installed again on every update and every Retry, so without this
every install fetched the whole archive again (an FFmpeg archive is well over
100 MB) to write the same file. A download is fetched again when the entry
names another one, when the file is gone or its bytes changed, and when the
entry names no SHA-256 to know it by.
"""

import hashlib
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openavc.core import plugin_native_deps
from openavc.core.plugin_native_deps import install_native_deps
from tests.test_plugin_installer import _make_stream_response, _make_tar_archive, _stream_cm

PLATFORM = "linux_x64"


class Downloads:
    """Serves each archive a test puts at a URL, and counts what is fetched."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.fetched: list[str] = []

    def client(self, **_kwargs):
        client = AsyncMock()
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=False)
        client.stream = MagicMock(side_effect=self._stream)
        return client

    def _stream(self, _method, url, **_kwargs):
        self.fetched.append(url)
        return _stream_cm(_make_stream_response(self.files[url]))


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    served = Downloads()
    monkeypatch.setattr(plugin_native_deps, "PLUGIN_REPO_DIR", tmp_path)
    monkeypatch.setattr("openavc.core.plugin_loader.get_platform_id", lambda: PLATFORM)
    monkeypatch.setattr(plugin_native_deps, "_validate_download_url", AsyncMock())
    monkeypatch.setattr(plugin_native_deps, "inject_native_lib_paths", lambda deps_dir: None)
    with patch("openavc.core.plugin_native_deps.httpx.AsyncClient", side_effect=served.client):
        yield served


def _helper(downloads, url, data, *, pinned=True, member="acme-1/bin/acme"):
    """A native dependency whose download at ``url`` holds ``data`` as
    ``member``, named by its SHA-256 unless not ``pinned``."""
    archive = _make_tar_archive(member, data, compression="gz")
    downloads.files[url] = archive
    entry = {"type": "tar.gz", "url": url, "extract": member}
    if pinned:
        entry["sha256"] = hashlib.sha256(archive).hexdigest()
    return {"id": "acme", "name": "Acme Helper", "required": True, "platforms": {PLATFORM: entry}}


def _deps(tmp_path):
    return tmp_path / ".deps"


async def test_a_second_install_of_the_same_download_fetches_nothing(downloads, tmp_path):
    helper = _helper(downloads, "https://example.com/acme-1.tar.gz", b"ACME-1")

    assert await install_native_deps("acme_one", [helper]) == []
    assert await install_native_deps("acme_one", [helper]) == []

    assert downloads.fetched == ["https://example.com/acme-1.tar.gz"]
    assert (_deps(tmp_path) / "acme").read_bytes() == b"ACME-1"


async def test_two_plugins_naming_the_same_download_fetch_it_once(downloads, tmp_path):
    helper = _helper(downloads, "https://example.com/acme-1.tar.gz", b"ACME-1")

    await install_native_deps("acme_one", [helper])
    await install_native_deps("acme_two", [helper])

    assert downloads.fetched == ["https://example.com/acme-1.tar.gz"]


async def test_a_download_the_entry_no_longer_names_is_fetched(downloads, tmp_path):
    await install_native_deps("acme_one", [_helper(downloads, "https://example.com/acme-1.tar.gz", b"ACME-1")])

    newer = _helper(downloads, "https://example.com/acme-2.tar.gz", b"ACME-2")
    await install_native_deps("acme_one", [newer])
    await install_native_deps("acme_one", [newer])

    assert downloads.fetched == ["https://example.com/acme-1.tar.gz", "https://example.com/acme-2.tar.gz"]
    assert (_deps(tmp_path) / "acme").read_bytes() == b"ACME-2"


async def test_another_member_of_the_same_download_is_fetched(downloads, tmp_path):
    url = "https://example.com/acme-1.tar.gz"
    await install_native_deps("acme_one", [_helper(downloads, url, b"ACME-1", member="acme-1/bin/acme")])
    await install_native_deps("acme_two", [_helper(downloads, url, b"ACME-1", member="acme-1/acme")])

    assert downloads.fetched == [url, url]


@pytest.mark.parametrize("change", ["deleted", "rewritten"])
async def test_a_file_that_is_gone_or_changed_is_fetched_again(downloads, tmp_path, change):
    helper = _helper(downloads, "https://example.com/acme-1.tar.gz", b"ACME-1")
    await install_native_deps("acme_one", [helper])
    target = _deps(tmp_path) / "acme"
    if change == "deleted":
        target.unlink()
    else:
        target.write_bytes(b"ACME-X")

    await install_native_deps("acme_one", [helper])

    assert len(downloads.fetched) == 2
    assert target.read_bytes() == b"ACME-1"


async def test_an_entry_that_names_no_sha256_is_fetched_every_time(downloads, tmp_path):
    helper = _helper(downloads, "https://example.com/acme-1.tar.gz", b"ACME-1", pinned=False)

    await install_native_deps("acme_one", [helper])
    await install_native_deps("acme_one", [helper])

    assert len(downloads.fetched) == 2


async def test_the_same_file_placed_before_any_record_is_fetched_once_more(downloads, tmp_path):
    """An install made before records were kept left the file and nothing
    beside it: the next install fetches once, and records it."""
    helper = _helper(downloads, "https://example.com/acme-1.tar.gz", b"ACME-1")
    _deps(tmp_path).mkdir()
    (_deps(tmp_path) / "acme").write_bytes(b"ACME-1")

    await install_native_deps("acme_one", [helper])
    await install_native_deps("acme_one", [helper])

    assert len(downloads.fetched) == 1


async def test_a_record_that_cannot_be_written_leaves_the_install_done(downloads, tmp_path, monkeypatch):
    helper = _helper(downloads, "https://example.com/acme-1.tar.gz", b"ACME-1")
    monkeypatch.setattr(
        "openavc.core.plugin_native_record.atomic_write_text", MagicMock(side_effect=OSError("read-only")),
    )

    assert await install_native_deps("acme_one", [helper]) == []
    assert await install_native_deps("acme_one", [helper]) == []

    assert len(downloads.fetched) == 2
    assert (_deps(tmp_path) / "acme").read_bytes() == b"ACME-1"


@pytest.mark.parametrize("record", ["{not json", '["a list"]', '{"sha256": 5}'])
async def test_a_record_that_cannot_be_read_is_fetched_again(downloads, tmp_path, record):
    helper = _helper(downloads, "https://example.com/acme-1.tar.gz", b"ACME-1")
    await install_native_deps("acme_one", [helper])
    (records,) = (_deps(tmp_path) / ".downloaded").iterdir()
    records.write_text(record)

    await install_native_deps("acme_one", [helper])

    assert len(downloads.fetched) == 2
