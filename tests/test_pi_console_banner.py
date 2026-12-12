"""The Raspberry Pi image's console banner (openavc-info.sh): the addresses
it prints for another device to open are where the server says it listens.

The server records, once its listeners are bound, where another device opens
it (``other_devices`` in the status folder's server.json,
openavc/status_folder.py). The banner runs as the computer starts, beside the
server, so until this start's listeners are bound the record is the last
start's: it waits for the server to answer where the record says, reading the
record again at each attempt.

The script is sourced here and its ``main`` run with stand-ins for ip, curl,
sleep, hostname and clear, and the console pointed at a file, so what it asks
and what it prints are the script's own.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests import gates

SCRIPT = Path(__file__).resolve().parents[1] / "installer" / "host-files" / "pi" / "openavc-info.sh"
IP = "192.168.1.50"

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the banner is a bash script for the Raspberry Pi image"),
    gates.skipif_missing(gates.BASH, None if shutil.which("bash") else "bash not installed"),
]


def _stand_in(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _record(data: Path, scheme: str, port: int) -> str:
    return json.dumps({
        "http_port": port, "tls_enabled": scheme == "https", "tls_port": port,
        "other_devices": {"scheme": scheme, "port": port},
    })


def _banner(tmp_path, record: str | None, curl: str = "exit 0", network: bool = True) -> tuple[list[str], str]:
    """Run the banner; what curl was asked and what reached the console."""
    data = tmp_path / "data"
    (data / "status").mkdir(parents=True)
    if record is not None:
        (data / "status" / "server.json").write_text(record, encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    asked = tmp_path / "asked"
    route = f"1.1.1.1 via 192.168.1.1 dev eth0 src {IP} uid 1000" if network else ""
    _stand_in(bin_dir, "ip", f"echo '{route}'")
    _stand_in(bin_dir, "curl", f'echo "$@" >> "{asked}"\n{curl}')
    _stand_in(bin_dir, "sleep", "exit 0")
    _stand_in(bin_dir, "hostname", "echo openavc-lobby")
    _stand_in(bin_dir, "clear", "exit 0")
    console = tmp_path / "console"
    env = dict(os.environ, OPENAVC_DATA_DIR=str(data), PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    subprocess.run(
        ["bash", "-c", f"source '{SCRIPT}'; TTY='{console}'; main"],
        env=env, check=True, capture_output=True, timeout=60,
    )
    said = asked.read_text(encoding="utf-8").splitlines() if asked.exists() else []
    return said, console.read_text(encoding="utf-8")


def test_https_served_alone_is_printed_as_https(tmp_path):
    asked, printed = _banner(tmp_path, _record(tmp_path, "https", 8444))

    assert asked == ["-sf -k https://localhost:8444/api/startup-status"]
    assert f"Programmer:   https://{IP}:8444/programmer" in printed
    assert "mDNS:         https://openavc-lobby.local:8444" in printed


def test_the_http_port_beside_https_is_printed_as_recorded(tmp_path):
    _, printed = _banner(tmp_path, _record(tmp_path, "http", 8090))

    assert f"Programmer:   http://{IP}:8090/programmer" in printed
    assert f"Panel:        http://{IP}:8090/panel" in printed


@pytest.mark.parametrize("scheme, port, shown", [("http", 80, "http://"), ("https", 443, "https://")])
def test_the_port_a_scheme_implies_is_left_out(tmp_path, scheme, port, shown):
    _, printed = _banner(tmp_path, _record(tmp_path, scheme, port))

    assert f"Programmer:   {shown}{IP}/programmer" in printed


def test_a_record_the_last_start_left_is_read_again_once_this_start_replaces_it(tmp_path):
    """Here the port was changed in Settings before the computer restarted."""
    server_file = tmp_path / "data" / "status" / "server.json"
    curl = (
        'case "$*" in *:8091/*) exit 0 ;; esac\n'
        f"printf '%s' '{_record(tmp_path, 'http', 8091)}' > '{server_file}'\n"
        "exit 7"
    )

    asked, printed = _banner(tmp_path, _record(tmp_path, "http", 8090), curl=curl)

    assert asked == [
        "-sf -k http://localhost:8090/api/startup-status",
        "-sf -k http://localhost:8091/api/startup-status",
    ]
    assert f"Programmer:   http://{IP}:8091/programmer" in printed


#: server.json as 0.41.0 writes it at every start (read off a Raspberry Pi
#: running it): its ports, and no ``this_computer`` or ``other_devices``.
EARLIER_RELEASE_RECORD = {
    "http_port": 8085, "tls_enabled": False, "tls_port": 8443,
    "listen": {"mode": "any", "addresses": ["0.0.0.0"], "problem": None},
}


@pytest.mark.parametrize("tls, expected", [(False, "http://{ip}:8085"), (True, "https://{ip}:8443")])
def test_a_record_an_earlier_release_wrote_is_printed_by_its_ports(tmp_path, tls, expected):
    """A rollback to an earlier release keeps this banner, and that release
    records only its ports: https on the HTTPS port when that is on, else
    http on the HTTP port. Not port 8080, where nothing may answer."""
    record = json.dumps({**EARLIER_RELEASE_RECORD, "tls_enabled": tls})

    asked, printed = _banner(tmp_path, record)

    url = expected.format(ip=IP)
    assert asked == [f"-sf -k {expected.format(ip='localhost')}/api/startup-status"]
    assert f"Programmer:   {url}/programmer" in printed


def test_where_other_devices_open_it_outranks_the_ports(tmp_path):
    record = json.dumps({**EARLIER_RELEASE_RECORD, "other_devices": {"scheme": "https", "port": 8444}})

    _, printed = _banner(tmp_path, record)

    assert f"Programmer:   https://{IP}:8444/programmer" in printed


@pytest.mark.parametrize("record", [None, "{not json", "[]", '{"tls_enabled": true}'])
def test_with_no_record_it_prints_where_a_new_server_listens(tmp_path, record):
    from openavc.system_config import DEFAULTS

    _, printed = _banner(tmp_path, record, curl="exit 7")

    assert not DEFAULTS["tls"]["enabled"]
    assert f"Programmer:   http://{IP}:{DEFAULTS['network']['http_port']}/programmer" in printed


def test_with_no_network_it_prints_the_recorded_address_for_mdns(tmp_path):
    _, printed = _banner(tmp_path, _record(tmp_path, "https", 8444), network=False)

    assert "No network connection detected." in printed
    assert "mDNS:  https://openavc.local:8444" in printed
