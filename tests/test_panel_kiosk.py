"""The Raspberry Pi image's screen launcher (panel-kiosk.sh): it opens the
page once the server answers at all, and the server's own startup screen
shows a start in progress, or why it failed, from there.

The script runs here with stand-ins for curl, sleep and chromium, so what it
asks and what it opens are the script's own.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "installer" / "host-files" / "pi" / "panel-kiosk.sh"
PI_SYSTEM_JSON = (
    REPO / "installer" / "pi-image" / "stage-openavc" / "01-install-openavc" / "files"
    / "default-system.json"
)

pytestmark = pytest.mark.skipif(
    os.name == "nt" or shutil.which("bash") is None or shutil.which("python3") is None,
    reason="the launcher is a bash script for the Raspberry Pi image",
)


def _stand_in(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _recorded(data: Path, scheme: str, port: int) -> None:
    """server.json as a server listening there wrote it (status_folder.py)."""
    status = data / "status"
    status.mkdir(exist_ok=True)
    (status / "server.json").write_text(json.dumps({
        "http_port": port, "tls_enabled": scheme == "https", "tls_port": port,
        "this_computer": {"scheme": scheme, "port": port},
    }), encoding="utf-8")


def _launch(tmp_path, system: dict, curl_answers: bool, recorded=None, curl=None) -> tuple[list[str], str]:
    """Run the launcher; what curl was asked and what chromium opened.

    ``recorded`` is where the server recorded it listens, (scheme, port), or
    the record's text as written, or None for no record yet; ``curl``
    replaces the stand-in's answer."""
    data = tmp_path / "data"
    data.mkdir()
    (data / "system.json").write_text(json.dumps(system), encoding="utf-8")
    if isinstance(recorded, str):
        (data / "status").mkdir()
        (data / "status" / "server.json").write_text(recorded, encoding="utf-8")
    elif recorded:
        _recorded(data, *recorded)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    asked = tmp_path / "asked"
    opened = tmp_path / "opened"
    _stand_in(bin_dir, "curl", f'echo "$@" >> "{asked}"\n' + (curl or f"exit {0 if curl_answers else 7}"))
    _stand_in(bin_dir, "sleep", "exit 0")
    _stand_in(bin_dir, "chromium", f'for last; do :; done\necho "$last" > "{opened}"')
    env = dict(os.environ, OPENAVC_DATA_DIR=str(data), PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    env.pop("DISPLAY", None)
    subprocess.run(["bash", str(SCRIPT)], env=env, check=True, capture_output=True, timeout=60)
    return asked.read_text(encoding="utf-8").splitlines(), opened.read_text(encoding="utf-8").strip()


def test_it_opens_the_page_once_the_server_answers_where_it_recorded_it_listens(tmp_path):
    """The server records the ports it bound, a variable that set one
    included; system.json holds what was saved, which may wait for a restart."""
    asked, opened = _launch(
        tmp_path, {"network": {"http_port": 8090}}, curl_answers=True, recorded=("http", 8091),
    )

    assert asked == ["-sf -k http://localhost:8091/api/startup-status"]
    assert opened == "http://localhost:8091/setup"


def test_with_kiosk_mode_on_it_opens_the_panel_over_https_when_https_is_served(tmp_path):
    system = {"kiosk": {"enabled": True}, "tls": {"enabled": False}}

    asked, opened = _launch(tmp_path, system, curl_answers=True, recorded=("https", 8444))

    assert asked == ["-sf -k https://localhost:8444/api/startup-status"]
    assert opened == "https://localhost:8444/panel"


def test_a_page_set_in_kiosk_settings_is_opened_as_set(tmp_path):
    system = {"kiosk": {"enabled": True, "target_url": "http://localhost:8091/panel?page=lobby"}}

    _, opened = _launch(tmp_path, system, curl_answers=True, recorded=("http", 8091))

    assert opened == "http://localhost:8091/panel?page=lobby"


def test_the_address_settings_saved_unchosen_opens_the_panel_where_it_is_served(tmp_path):
    """Saving Settings wrote this Target URL into system.json on every
    system, whoever chose it or not; with HTTPS served on its own port it
    answers nothing, so it reads as the field left empty."""
    system = {"kiosk": {"enabled": True, "target_url": "http://localhost:8080/panel"}}

    _, opened = _launch(tmp_path, system, curl_answers=True, recorded=("https", 8444))

    assert opened == "https://localhost:8444/panel"


def test_it_reads_the_same_unchosen_address_as_the_server():
    from openavc.settings_across_releases import FORMER_DEFAULTS

    match = re.search(r"^FORMER = (\(.*\))$", SCRIPT.read_text(encoding="utf-8"), re.M)

    assert match, "the launcher no longer names the addresses it reads as empty"
    assert ast.literal_eval(match.group(1)) == FORMER_DEFAULTS[("kiosk", "target_url")]


def test_the_pi_image_saves_no_target_url():
    """Left empty, the screen opens the panel wherever the server serves it."""
    seeded = json.loads(PI_SYSTEM_JSON.read_text(encoding="utf-8"))

    assert "target_url" not in seeded["kiosk"]


def test_a_record_the_last_start_left_is_read_again_once_this_start_replaces_it(tmp_path):
    """The screen starts with the computer, beside the server: until this
    start's listeners are bound, the record is the last start's. Here the
    port was changed in Settings before the computer restarted."""
    data = tmp_path / "data"
    curl = (
        'case "$*" in *:8091/*) exit 0 ;; esac\n'
        f'mkdir -p "{data}/status"\n'
        f"printf '%s' '{{\"this_computer\": {{\"scheme\": \"http\", \"port\": 8091}}}}'"
        f' > "{data}/status/server.json"\n'
        "exit 7"
    )

    asked, opened = _launch(tmp_path, {}, curl_answers=False, recorded=("http", 8090), curl=curl)

    assert asked == [
        "-sf -k http://localhost:8090/api/startup-status",
        "-sf -k http://localhost:8091/api/startup-status",
    ]
    assert opened == "http://localhost:8091/setup"


#: server.json as 0.41.0 writes it at every start (read off a Raspberry Pi
#: running it): its ports, and no ``this_computer`` or ``other_devices``.
EARLIER_RELEASE_RECORD = {
    "http_port": 8085, "tls_enabled": False, "tls_port": 8443,
    "listen": {"mode": "any", "addresses": ["0.0.0.0"], "problem": None},
}


@pytest.mark.parametrize("tls, expected", [(False, "http://localhost:8085"), (True, "https://localhost:8443")])
def test_a_record_an_earlier_release_wrote_is_opened_by_its_ports(tmp_path, tls, expected):
    """A rollback to an earlier release keeps this launcher, and that release
    records only its ports: https on the HTTPS port when that is on, else
    http on the HTTP port, as its own launcher opened it. Not port 8080,
    where nothing may answer, so the screen would never leave the page that
    waits for the server."""
    record = json.dumps({**EARLIER_RELEASE_RECORD, "tls_enabled": tls})

    asked, opened = _launch(tmp_path, {"network": {"http_port": 8090}}, curl_answers=True, recorded=record)

    assert asked == [f"-sf -k {expected}/api/startup-status"]
    assert opened == f"{expected}/setup"


def test_where_this_computer_opens_it_outranks_the_ports(tmp_path):
    record = json.dumps({**EARLIER_RELEASE_RECORD, "this_computer": {"scheme": "https", "port": 8444}})

    asked, _ = _launch(tmp_path, {}, curl_answers=True, recorded=record)

    assert asked == ["-sf -k https://localhost:8444/api/startup-status"]


@pytest.mark.parametrize("record", [None, "{not json", "[]", '{"tls_enabled": true}'])
def test_with_no_record_it_waits_where_a_new_server_listens(tmp_path, record):
    """No start has recorded where it listens (or the record cannot be read):
    where a server with nothing saved listens, not the port saved for the
    next start."""
    from openavc.system_config import DEFAULTS

    asked, opened = _launch(tmp_path, {"network": {"http_port": 8090}}, curl_answers=True, recorded=record)

    assert not DEFAULTS["tls"]["enabled"]
    port = DEFAULTS["network"]["http_port"]
    assert asked == [f"-sf -k http://localhost:{port}/api/startup-status"]
    assert opened == f"http://localhost:{port}/setup"


def test_the_fallback_page_asks_the_server_the_same_question():
    """The page shown when the server never answered goes on when it does:
    the same question as the wait before it, so the two agree."""
    script = SCRIPT.read_text(encoding="utf-8")
    fetch = next(line for line in script.splitlines() if "fetch(" in line)

    asked = re.findall(r"localhost:\$\{EFFECTIVE_PORT\}(/api/[a-z/-]+)", script)
    assert asked == ["/api/startup-status", "/api/startup-status"]
    assert "${PROTO}://localhost:${EFFECTIVE_PORT}/api/startup-status" in fetch
