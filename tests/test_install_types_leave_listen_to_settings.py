"""Every install type leaves who can connect to Settings.

Each installer used to put OPENAVC_BIND=0.0.0.0 in the service's start-up
settings, which held Settings > Network > Accept connections from at every
network and locked it. The installed default is every network anyway, so the
variable now only appears where someone set it on purpose:

- Windows: install-service.bat and the update's merge
  (test_installer_keeps_admin_settings.py).
- Linux and the Pi: the systemd unit, which install.sh installs; an update
  replaces the installed unit at the next start (update-helper.sh sync_unit),
  and an override an administrator wrote stays. The Pi's seeded system.json
  no longer carries a bind address either.
- macOS: the LaunchDaemon plist. The run wrapper replaces settings left as
  an earlier .pkg installed them, 0.0.0.0 and all, by this release's, keeps
  settings someone changed (installer/apply-lib.sh, refresh_host_files), and
  starts the server with OPENAVC_BIND as the installed file holds it now,
  because launchd keeps what it loaded until the job is loaded again.
- Docker: the image keeps 0.0.0.0 on purpose; the compose file decides who
  can connect (OPENAVC_BIND under environment: with host networking, ports:
  with bridge networking), and Settings says so.

The wrapper runs below are the real script under bash against a real plist.
On a Mac they use the real PlistBuddy; elsewhere a stand-in that reads and
writes the plist the same way (tests/macos_launch_settings.py).
"""

from __future__ import annotations

import json
import plistlib
import re
from pathlib import Path

import pytest

from tests.macos_launch_settings import INSTALLED, bash_path, sandboxed_mac

REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALLER = REPO_ROOT / "installer"
UNIT = INSTALLER / "openavc.service"
PI_SYSTEM_JSON = (
    INSTALLER / "pi-image" / "stage-openavc" / "01-install-openavc" / "files"
    / "default-system.json"
)
MAC_PLIST = INSTALLER / "com.openavc.server.plist"
MAC_WRAPPER = INSTALLER / "openavc-macos-run.sh"
DOCKERFILE = REPO_ROOT / "Dockerfile"


def _environment(unit_text: str) -> list[str]:
    return re.findall(r"^Environment=(\S+)$", unit_text, re.M)


# -- Linux and the Pi ---------------------------------------------------------


def test_the_systemd_unit_leaves_who_can_connect_to_settings():
    names = [entry.split("=", 1)[0] for entry in _environment(UNIT.read_text(encoding="utf-8"))]
    assert "OPENAVC_DATA_DIR" in names, "the parser no longer finds the unit's variables"
    assert "OPENAVC_BIND" not in names


def test_the_pi_image_seeds_no_bind_address():
    """The installed default is every network; a seeded value is only one more
    place for it to be read from."""
    seeded = json.loads(PI_SYSTEM_JSON.read_text(encoding="utf-8"))
    assert "bind_address" not in seeded["network"]
    assert "accept_connections_from" not in seeded["network"]


# -- macOS ---------------------------------------------------------------------


def test_the_launch_settings_leave_who_can_connect_to_settings():
    with MAC_PLIST.open("rb") as handle:
        daemon = plistlib.load(handle)
    environment = daemon["EnvironmentVariables"]
    assert "OPENAVC_DATA_DIR" in environment
    assert "OPENAVC_BIND" not in environment


# -- Docker --------------------------------------------------------------------


def test_the_docker_image_keeps_every_address():
    """Inside a bridge-networked container only 0.0.0.0 is reachable through
    the published port; the compose file decides who can connect."""
    lines = DOCKERFILE.read_text(encoding="utf-8").splitlines()
    assert "ENV OPENAVC_BIND=0.0.0.0" in lines


# -- the macOS run wrapper, run for real ---------------------------------------

@pytest.fixture
def mac(tmp_path):
    return sandboxed_mac(tmp_path)


def test_an_update_removes_the_bind_earlier_installers_set(mac):
    """Every .pkg before v0.37.0 put OPENAVC_BIND=0.0.0.0 in the settings;
    left as that .pkg installed them, they are this release's now."""
    mac.install_shipped("v0.36.0")

    started_with = mac.run(loaded_bind="0.0.0.0")

    assert started_with == "OPENAVC_BIND=<unset>"
    assert "OPENAVC_BIND" not in mac.installed()["EnvironmentVariables"]


def test_settings_someone_changed_keep_their_bind_and_are_named(mac):
    """Changed since, they are kept, bind and all, with this release's beside
    them and the Updates page told."""
    mac.install(OPENAVC_BIND="0.0.0.0")

    assert mac.run(loaded_bind="0.0.0.0") == "OPENAVC_BIND=0.0.0.0"
    assert mac.installed()["EnvironmentVariables"]["OPENAVC_BIND"] == "0.0.0.0"
    assert mac.daemon_plist.with_name(mac.daemon_plist.name + ".new").exists()
    assert mac.kept_note.read_text().split() == ["/Library/LaunchDaemons/com.openavc.server.plist"]


def test_launchds_stale_copy_does_not_reach_the_server(mac):
    """Removed from the file, by the wrapper or an administrator, but still in
    what launchd loaded: a restart from Settings must not bring it back."""
    mac.install()

    assert mac.run(loaded_bind="0.0.0.0") == "OPENAVC_BIND=<unset>"
    assert mac.installed() == INSTALLED


@pytest.mark.parametrize("chosen", ["10.20.30.5", "127.0.0.1", "::"])
def test_a_bind_someone_set_on_purpose_stays_and_applies(mac, chosen):
    mac.install(OPENAVC_BIND=chosen)

    assert mac.run(loaded_bind="0.0.0.0") == f"OPENAVC_BIND={chosen}"
    assert mac.installed()["EnvironmentVariables"]["OPENAVC_BIND"] == chosen


def test_a_bind_added_to_the_file_applies_at_the_next_start(mac):
    mac.install(OPENAVC_BIND="10.20.30.5")

    assert mac.run(loaded_bind=None) == "OPENAVC_BIND=10.20.30.5"


def test_a_sandbox_run_leaves_the_launch_settings_alone(mac):
    """OPENAVC_APP elsewhere and no file named: nothing is read or changed."""
    mac.install(OPENAVC_BIND="0.0.0.0")
    before = mac.daemon_plist.read_bytes()

    assert mac.run(loaded_bind="0.0.0.0", name_plist=False) == "OPENAVC_BIND=0.0.0.0"
    assert mac.daemon_plist.read_bytes() == before


def test_unreadable_launch_settings_change_nothing(mac):
    mac.daemon_plist.write_bytes(b"not a plist")

    assert mac.run(loaded_bind="0.0.0.0") == "OPENAVC_BIND=0.0.0.0"
    assert mac.daemon_plist.read_bytes() == b"not a plist"


def test_a_firmware_host_keeps_its_launch_settings(mac, tmp_path):
    """The product's firmware owns its configuration, as it owns its updates."""
    mac.install(OPENAVC_BIND="0.0.0.0")
    before = mac.daemon_plist.read_bytes()
    host = tmp_path / "firmware-host.json"
    host.write_text("{}", encoding="utf-8")

    started_with = mac.run(
        loaded_bind="0.0.0.0", extra={"OPENAVC_FIRMWARE_HOST": bash_path(host)},
    )

    assert started_with == "OPENAVC_BIND=0.0.0.0"
    assert mac.daemon_plist.read_bytes() == before
