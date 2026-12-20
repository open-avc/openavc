"""A test that reads the system config from a data folder of its own leaves
the next test the session's settings, with the name the test client uses.

Kept, that folder's settings lack the test client's name under Names for this
system (conftest's ``_isolated_system_config``), so every later request on the
worker is refused as made at another name. The two tests below run in this
order on one worker: each file is its own group under ``--dist loadgroup``.
"""

from __future__ import annotations

import os

import pytest

from openavc.system_config import get_system_config, reset_system_config
from tests.conftest import TEST_CLIENT_NAME, put_back_the_session_system_config


def test_a_test_reads_the_settings_of_a_data_folder_of_its_own(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAVC_DATA_DIR", str(tmp_path))
    reset_system_config()

    assert get_system_config().data_dir == tmp_path
    assert TEST_CLIENT_NAME not in get_system_config().get("network", "host_names", [])


def test_the_next_test_reads_the_sessions_settings_again():
    assert TEST_CLIENT_NAME in get_system_config().get("network", "host_names", [])


# What the per-test reset puts back after each test, and names (conftest's
# ``put_back_the_session_system_config``; the reset fails the test that left
# any of it). Each test below leaves one thing and calls it the way the
# reset does.


def test_a_test_that_leaves_the_settings_as_they_were_is_not_named(_isolated_system_config):
    held = get_system_config()

    assert put_back_the_session_system_config(_isolated_system_config) == []
    assert get_system_config() is held


def test_settings_read_from_a_data_folder_of_its_own_are_forgotten_without_a_word(
    _isolated_system_config, tmp_path,
):
    reset_system_config()
    get_system_config()._data_dir = tmp_path

    assert put_back_the_session_system_config(_isolated_system_config) == []
    assert get_system_config().data_dir == _isolated_system_config


def test_the_data_folder_left_pointing_elsewhere_is_put_back(_isolated_system_config, tmp_path):
    os.environ["OPENAVC_DATA_DIR"] = str(tmp_path)
    try:
        left = put_back_the_session_system_config(_isolated_system_config)
    finally:
        os.environ["OPENAVC_DATA_DIR"] = str(_isolated_system_config)

    assert left == [f"OPENAVC_DATA_DIR pointing at {str(tmp_path)!r}"]
    assert get_system_config().data_dir == _isolated_system_config


@pytest.mark.parametrize("written", ["{}", '{"network": {"host_names": []}}', "not json", None])
def test_the_session_file_left_without_the_name_is_put_back(_isolated_system_config, written):
    path = _isolated_system_config / "system.json"
    before = path.read_bytes()
    if written is None:
        path.unlink()
    else:
        path.write_text(written, encoding="utf-8")
    reset_system_config()
    try:
        left = put_back_the_session_system_config(_isolated_system_config)
        names = get_system_config().get("network", "host_names", [])
    finally:
        path.write_bytes(before)
        reset_system_config()

    assert left == [f"the session's system.json without {TEST_CLIENT_NAME!r} under host_names"]
    assert TEST_CLIENT_NAME in names


def test_the_loaded_settings_left_without_the_name_are_read_again(_isolated_system_config):
    held = get_system_config()
    held.set("network", "host_names", [])

    left = put_back_the_session_system_config(_isolated_system_config)

    assert left == [f"the loaded system config without {TEST_CLIENT_NAME!r} under host_names"]
    assert get_system_config() is not held
    assert TEST_CLIENT_NAME in get_system_config().get("network", "host_names", [])
