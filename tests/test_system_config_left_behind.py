"""A test that reads the system config from a data folder of its own leaves
the next test the session's settings, with the name the test client uses.

Kept, that folder's settings lack the test client's name under Names for this
system (conftest's ``_isolated_system_config``), so every later request on the
worker is refused as made at another name. The two tests below run in this
order on one worker: each file is its own group under ``--dist loadgroup``.
"""

from __future__ import annotations

from openavc.system_config import get_system_config, reset_system_config
from tests.conftest import TEST_CLIENT_NAME


def test_a_test_reads_the_settings_of_a_data_folder_of_its_own(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAVC_DATA_DIR", str(tmp_path))
    reset_system_config()

    assert get_system_config().data_dir == tmp_path
    assert TEST_CLIENT_NAME not in get_system_config().get("network", "host_names", [])


def test_the_next_test_reads_the_sessions_settings_again():
    assert TEST_CLIENT_NAME in get_system_config().get("network", "host_names", [])
