"""The firewall-sync helper keeps ufw/firewalld in step with configured ports.

Exercises installer/firewall-sync.sh in --dry-run mode: desired-port
computation from system.json, add/remove diffing against the state file, and
backend gating. Platform-level — no firewall is touched. Needs a bash
interpreter (present on Linux CI and on Windows runners via Git Bash;
skipped otherwise).
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from openavc.discovery import answer_ports
from tests import gates

SCRIPT = Path(__file__).resolve().parents[1] / "installer" / "firewall-sync.sh"
BASH = shutil.which("bash")

pytestmark = gates.skipif_missing(
    gates.BASH, None if BASH else "bash not available"
)


#: What a scan always needs open, which every run plans: left out of what
#: ``run_sync`` returns unless asked for, so the tests about the other ports
#: read as before.
SCAN = answer_ports.fixed_tokens()


def _names_a_scan_port(word: str) -> bool:
    return any(word.endswith(token) or word.endswith(token.replace("-", ":")) for token in SCAN)


def _without_scan_ports(fields: dict, planned: list[str]) -> tuple[dict, list[str]]:
    for key in ("DESIRED", "ADD", "REMOVE"):
        if key in fields:
            fields[key] = " ".join(w for w in fields[key].split() if w not in SCAN)
    return fields, [line for line in planned if not any(_names_a_scan_port(w) for w in line.split())]


#: A firewalld that knows these zones: what it answers a question with, and
#: every change it is asked for, written down.
FIREWALL_CMD = """#!/bin/sh
case "$*" in
  --get-default-zone) echo {default} ;;
  --get-active-zones) printf '%s' {active} ;;
  "--permanent --zone="*" --get-target")
    zone="${{2#--zone=}}"
    case "$zone" in {targets} *) echo "Error: INVALID_ZONE: $zone" >&2; exit 112 ;; esac ;;
  *) echo "$*" >> {log} ;;
esac
"""

#: The targets a stock firewalld ships its zones with.
STOCK_TARGETS = {
    "public": "default", "work": "default", "home": "default",
    "trusted": "ACCEPT", "docker": "ACCEPT", "drop": "DROP", "block": "%%REJECT%%",
}


def firewalld(tmp_path, adapters, default="public", targets=None):
    """Put a stub ``firewall-cmd`` in ``tmp_path`` whose active zones are
    ``adapters`` (the zone's heading: its interfaces)."""
    active = "".join(
        f"{heading}\n" + (f"  interfaces: {names}\n" if names else "  sources: 10.9.0.0/16\n")
        for heading, names in adapters.items()
    )
    folder = tmp_path / "stub-bin"
    folder.mkdir(exist_ok=True)
    stub = folder / "firewall-cmd"
    stub.write_text(FIREWALL_CMD.format(
        default=default, active=shlex.quote(active), log=shlex.quote(str(tmp_path / "changes.log")),
        targets=" ".join(
            f"{zone}) echo {shlex.quote(target)} ;;" for zone, target in {**STOCK_TARGETS, **(targets or {})}.items()
        ),
    ))
    stub.chmod(0o755)


def _environment(tmp_path, backend):
    """What the helper runs under: the firewall it is to find, and the stub
    ``firewall-cmd`` when that is firewalld (one zone, one adapter, unless the
    test set up its own)."""
    if backend == "firewalld" and not (tmp_path / "stub-bin").exists():
        firewalld(tmp_path, {"public": "eth0"})
    return {
        **os.environ, "FIREWALL_SYNC_BACKEND": backend, "PYTHON": sys.executable,
        "PATH": os.pathsep.join([str(tmp_path / "stub-bin"), os.environ["PATH"]]),
    }


def run_sync(
    tmp_path, config=None, state=None, backend="ufw", plugin_ports=None, push_ports=None,
    scan_ports=None, scan=False,
):
    """Run the helper in --dry-run mode; return (fields, planned_commands),
    the scan's fixed ports left out unless ``scan``."""
    for name, ports in (("plugin_ports.json", plugin_ports), ("push_ports.json", push_ports),
                        ("scan_ports.json", scan_ports)):
        if ports is not None:
            (tmp_path / name).write_text(
                ports if isinstance(ports, str) else json.dumps({"ports": ports})
            )
    if config is not None:
        (tmp_path / "system.json").write_text(
            config if isinstance(config, str) else json.dumps(config)
        )
    if state is not None:
        (tmp_path / ".firewall_ports").write_text(state)
    result = subprocess.run(
        [BASH, str(SCRIPT), str(tmp_path), "--dry-run"],
        capture_output=True,
        text=True,
        timeout=60,
        env=_environment(tmp_path, backend),
    )
    # ExecStartPre contract: the helper must NEVER exit non-zero.
    assert result.returncode == 0, result.stderr
    fields = {}
    planned = []
    for line in result.stdout.splitlines():
        if line.startswith("WOULD RUN: "):
            planned.append(line.removeprefix("WOULD RUN: "))
        elif "=" in line:
            key, _, value = line.partition("=")
            fields[key] = value
    return (fields, planned) if scan else _without_scan_ports(fields, planned)


def test_defaults_open_http_port_only(tmp_path):
    fields, planned = run_sync(tmp_path)  # no system.json at all
    assert fields["DESIRED"] == "8080/tcp"
    assert fields["ADD"] == "8080/tcp"
    assert fields["REMOVE"] == ""
    assert planned == ["ufw allow 8080/tcp comment OpenAVC (managed)"]


def test_tls_enabled_adds_tls_port(tmp_path):
    fields, _ = run_sync(tmp_path, config={"tls": {"enabled": True, "port": 9443}})
    assert fields["DESIRED"] == "8080/tcp 9443/tcp"


def test_port80_redirect_adds_port_80(tmp_path):
    fields, _ = run_sync(
        tmp_path,
        config={"network": {"port80_redirect": True}, "tls": {"enabled": True}},
    )
    assert fields["DESIRED"] == "80/tcp 8080/tcp 8443/tcp"


def test_custom_http_port_honored(tmp_path):
    fields, _ = run_sync(tmp_path, config={"network": {"http_port": 9090}})
    assert fields["DESIRED"] == "9090/tcp"


def test_disabled_features_close_previously_opened_ports(tmp_path):
    """Ports the helper opened earlier are removed once no longer configured;
    ports it never opened are left alone (admin rules are not ours to touch)."""
    fields, planned = run_sync(
        tmp_path,
        config={},
        state="8080 8443 80",
        backend="firewalld",
    )
    assert fields["ADD"] == ""
    assert set(fields["REMOVE"].split()) == {"8443/tcp", "80/tcp"}
    assert "firewall-cmd --permanent --remove-port=8443/tcp" in planned
    assert "firewall-cmd --permanent --remove-port=80/tcp" in planned
    assert "firewall-cmd --reload" in planned
    assert not any("--add-port" in cmd for cmd in planned)


def test_in_sync_plans_nothing(tmp_path):
    fields, planned = run_sync(tmp_path, config={}, state="8080/tcp")
    assert fields["ADD"] == ""
    assert fields["REMOVE"] == ""
    assert planned == []


def test_no_active_firewall_is_a_noop(tmp_path):
    fields, planned = run_sync(tmp_path, config={"tls": {"enabled": True}}, backend="none")
    assert fields["BACKEND"] == "none"
    assert "ADD" not in fields  # gate exits before planning any changes
    assert planned == []


def test_corrupt_config_falls_back_to_defaults(tmp_path):
    fields, _ = run_sync(tmp_path, config="{not json", backend="ufw")
    assert fields["DESIRED"] == "8080/tcp"


def test_dry_run_leaves_no_state_file(tmp_path):
    run_sync(tmp_path, config={"tls": {"enabled": True}})
    assert not (tmp_path / ".firewall_ports").exists()


# ── Ports a plugin declared ──────────────────────────────────────────────────
#
# A plugin that bundles a sidecar listens on a port nothing else here knows
# about. The Video Panel's MediaMTX binds UDP 8189 for WebRTC, which is the only
# path a panel in the room has, and until it is open that panel gets no picture
# and no explanation. The server writes the declaration to plugin_ports.json;
# this is the half that acts on it.


def test_a_declared_udp_port_is_opened(tmp_path):
    fields, planned = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}},
        plugin_ports=[{"port": 8189, "protocol": "udp", "reason": "WebRTC video"}],
    )
    assert fields["DESIRED"] == "8080/tcp 8189/udp"
    assert "ufw allow 8189/udp comment OpenAVC (managed)" in planned


def test_an_entry_is_read_as_the_server_writes_it_and_nothing_is_filled_in(tmp_path):
    """The server writes every entry whole: a number, and "tcp" or "udp". What
    a plugin may ask for is the server's rule (core/plugin_ports.py), not this
    helper's, so an entry in any other shape is skipped rather than completed."""
    fields, _ = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}},
        plugin_ports=[
            {"port": 9999, "reason": "no protocol"},
            {"port": 9998, "protocol": "UDP", "reason": "capitals"},
            {"port": "9997", "protocol": "tcp", "reason": "a string"},
            {"port": 9996, "protocol": "udp", "plugin": "acme", "reason": "as written"},
        ],
    )
    assert fields["DESIRED"] == "8080/tcp 9996/udp"


def test_disabling_the_plugin_closes_its_port(tmp_path):
    """An empty list is how the server says "nobody needs this any more". A rule
    that outlived the plugin that asked for it is worse than never opening one."""
    fields, planned = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}},
        state="8080/tcp 8189/udp",
        plugin_ports=[],
    )
    assert fields["REMOVE"] == "8189/udp"
    assert "ufw delete allow 8189/udp" in planned


def test_a_malformed_entry_is_skipped_not_fatal(tmp_path):
    """One bad plugin manifest must not close the HTTP port."""
    fields, _ = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}},
        plugin_ports=[
            {"port": 8189, "protocol": "udp", "reason": "good"},
            {"port": 70000, "reason": "out of range"},
            {"port": "nonsense"},
            {"port": 5000, "protocol": "sctp", "reason": "not a protocol we open"},
        ],
    )
    assert fields["DESIRED"] == "8080/tcp 8189/udp"


def test_a_corrupt_plugin_ports_file_leaves_the_listeners_alone(tmp_path):
    fields, _ = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}},
        plugin_ports="{not json at all",
    )
    assert fields["DESIRED"] == "8080/tcp"


def test_a_missing_plugin_ports_file_is_normal(tmp_path):
    """Most instances have no plugin declaring a port, and never write the file."""
    fields, _ = run_sync(tmp_path, config={"network": {"http_port": 8080}})
    assert fields["DESIRED"] == "8080/tcp"


def test_a_state_file_from_before_udp_existed_is_read_as_tcp(tmp_path):
    """Bare port numbers are what the old version wrote, and they were all TCP.
    Reading them any other way makes every managed port look unmanaged: the next
    run re-adds rules that are already there and never closes the ones that
    should go."""
    fields, _ = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}, "tls": {"enabled": True, "port": 8443}},
        state="8080 8443",
    )
    assert fields["ADD"] == ""
    assert fields["REMOVE"] == ""


# --- Ports the project's devices push to (push_ports.json, core/push_ports.py) ---


def test_a_dial_back_camera_and_a_multicast_mixer_get_their_ports(tmp_path):
    fields, planned = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}},
        push_ports=[
            {"port": 17000, "protocol": "udp", "devices": ["mix1"], "reason": "Pushes from Mixer"},
            {"port": 31004, "protocol": "tcp", "devices": ["cam1"], "reason": "Pushes from Camera 1"},
        ],
    )
    assert fields["DESIRED"] == "8080/tcp 17000/udp 31004/tcp"
    assert "ufw allow 17000/udp comment OpenAVC (managed)" in planned
    assert "ufw allow 31004/tcp comment OpenAVC (managed)" in planned


def test_firewalld_opens_a_push_port_and_reloads(tmp_path):
    _fields, planned = run_sync(
        tmp_path,
        backend="firewalld",
        config={"network": {"http_port": 8080}},
        state="8080/tcp",
        push_ports=[{"port": 31004, "protocol": "tcp", "reason": "Pushes from Camera 1"}],
    )
    assert planned == [
        "firewall-cmd --permanent --add-port=31004/tcp",
        "firewall-cmd --reload",
    ]


def test_plugin_and_push_ports_are_opened_together_and_a_shared_one_once(tmp_path):
    fields, _ = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}},
        plugin_ports=[{"port": 8189, "protocol": "udp", "reason": "WebRTC video"}],
        push_ports=[
            {"port": 8189, "protocol": "udp", "reason": "Pushes from Mixer"},
            {"port": 31004, "protocol": "tcp", "reason": "Pushes from Camera 1"},
        ],
    )
    assert fields["DESIRED"] == "8080/tcp 8189/udp 31004/tcp"


def test_a_device_removed_closes_its_push_port_and_nothing_else(tmp_path):
    fields, planned = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}},
        state="8080/tcp 8189/udp 31004/tcp",
        plugin_ports=[{"port": 8189, "protocol": "udp", "reason": "WebRTC video"}],
        push_ports=[],
    )
    assert fields["REMOVE"] == "31004/tcp"
    assert planned == ["ufw delete allow 31004/tcp"]


def test_a_corrupt_push_ports_file_leaves_everything_else_alone(tmp_path):
    fields, _ = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}},
        plugin_ports=[{"port": 8189, "protocol": "udp", "reason": "WebRTC video"}],
        push_ports="{not json",
    )
    assert fields["DESIRED"] == "8080/tcp 8189/udp"


def test_a_malformed_push_entry_is_skipped(tmp_path):
    fields, _ = run_sync(
        tmp_path,
        config={"network": {"http_port": 8080}},
        push_ports=[
            "not an entry",
            {"port": 0, "protocol": "tcp"},
            {"port": 31004, "protocol": "tcp", "reason": "Pushes from Camera 1"},
        ],
    )
    assert fields["DESIRED"] == "8080/tcp 31004/tcp"


# --- The web ports: this helper's and the server's agree ---
#
# The helper runs before the server starts, so the ports to open are the ones
# the coming start binds: what system.json holds, under any variable the
# service sets (an override made with `systemctl edit`), over the shipped
# defaults. It works them out itself, since it runs as root and imports
# nothing the service account can write. The server's own load of the same
# file under the same variables (system_config.py), and the ports it then
# holds against a plugin that asks for one (core/plugin_ports.py web_ports),
# are held to it here.

# Each listener setting a variable can hold, by the field it holds, so the
# variable's name is the server's (ENV_OVERRIDES).
LISTENER_FIELDS = [
    ("network", "http_port"), ("network", "port80_redirect"), ("tls", "enabled"), ("tls", "port"),
]


@pytest.mark.parametrize("settings, variables", [
    ({}, {}),
    ({"network": {"http_port": 9000}}, {}),
    ({"tls": {"enabled": True}}, {}),
    ({"tls": {"enabled": True, "port": 9443}, "network": {"port80_redirect": True}}, {}),
    ({"tls": {"enabled": True, "redirect_http": False}}, {}),
    ({"network": {"http_port": 80, "port80_redirect": True}}, {}),
    ({"network": {"http_port": 9000}}, {("network", "http_port"): "9090"}),
    ({"network": {"http_port": 9000}}, {("network", "http_port"): "not a port"}),
    ({"tls": {"port": 9443}}, {("tls", "enabled"): "yes"}),
    ({"tls": {"enabled": True}}, {("tls", "enabled"): "off"}),
    ({"tls": {"enabled": True}}, {("tls", "enabled"): "TRUE", ("tls", "port"): "9553"}),
    ({}, {("network", "port80_redirect"): "1"}),
    ({"network": {"port80_redirect": True}}, {("network", "port80_redirect"): "false"}),
])
def test_the_helper_opens_the_web_ports_the_coming_start_binds(tmp_path, monkeypatch, settings, variables):
    from openavc.core.plugin_ports import web_ports
    from openavc.system_config import ENV_OVERRIDES, SystemConfig

    for field in LISTENER_FIELDS:
        monkeypatch.delenv(ENV_OVERRIDES[field][0], raising=False)
    for field, value in variables.items():
        monkeypatch.setenv(ENV_OVERRIDES[field][0], value)

    fields, _ = run_sync(tmp_path, config=settings)

    coming = SystemConfig()
    coming._data_dir, coming._file_path = tmp_path, tmp_path / "system.json"
    coming.load()
    held = web_ports(
        http_port=coming.get("network", "http_port"),
        https_port=coming.get("tls", "port") if coming.get("tls", "enabled") else None,
        short_urls=coming.get("network", "port80_redirect"),
    )
    assert fields["DESIRED"] == " ".join(f"{port}/{proto}" for port, proto in sorted(held))


class TestTheScansAnswerPorts:
    """A firewall cannot pair an answer with a question sent to a broadcast
    or multicast address, so the ports a scan hears on are opened ahead."""

    def test_a_fresh_install_opens_the_scans_ports(self, tmp_path):
        fields, planned = run_sync(tmp_path, scan=True)
        assert fields["DESIRED"].split() == ["1900/udp", "5353/udp", "8080/tcp", "9131/udp",
                                             "28400-28463/udp"]
        assert "ufw allow 28400:28463/udp comment OpenAVC (managed)" in planned
        assert "ufw allow 9131/udp comment OpenAVC (managed)" in planned

    def test_firewalld_takes_the_range_as_written(self, tmp_path):
        _fields, planned = run_sync(tmp_path, backend="firewalld", state="8080/tcp", scan=True)
        assert "firewall-cmd --permanent --add-port=28400-28463/udp" in planned
        assert planned[-1] == "firewall-cmd --reload"

    def test_the_range_reads_back_from_the_record(self, tmp_path):
        fields, planned = run_sync(tmp_path, state=" ".join(["8080/tcp", *SCAN]), scan=True)
        assert fields["ADD"] == "" and fields["REMOVE"] == ""
        assert planned == []

    def test_a_drivers_answer_port_is_opened_and_closed_with_it(self, tmp_path):
        fields, planned = run_sync(
            tmp_path, state="8080/tcp",
            scan_ports=[{"port": 62386, "protocol": "udp", "reason": "Discovery answers for Acme"}],
        )
        assert fields["ADD"] == "62386/udp"
        assert planned == ["ufw allow 62386/udp comment OpenAVC (managed)"]
        fields, planned = run_sync(tmp_path, state="8080/tcp 62386/udp", scan_ports=[])
        assert fields["REMOVE"] == "62386/udp"
        assert planned == ["ufw delete allow 62386/udp"]

    def test_a_malformed_answer_port_is_skipped(self, tmp_path):
        fields, _ = run_sync(
            tmp_path, scan_ports=[{"port": "62386", "protocol": "udp"}, {"port": 70000, "protocol": "udp"}],
        )
        assert fields["DESIRED"] == "8080/tcp"

    def test_the_helper_opens_what_the_scan_listens_on(self, tmp_path):
        """The helper's copy of the fixed ports is the scan's own."""
        fields, _ = run_sync(tmp_path, scan=True)
        assert [w for w in fields["DESIRED"].split() if w != "8080/tcp"] == sorted(
            SCAN, key=lambda w: (w.count("-"), int(w.split("/")[0].split("-")[0])),
        )


class TestTheHelperSaysWhichFirewallItFound:
    """A scan warns about a shut answer port only while a firewall is on
    (``answer_ports.closed``): the helper writes which one it found at every
    start, and its record of the ports it opened stays when the firewall is
    turned off."""

    def test_a_host_with_no_firewall_on_is_recorded_as_none(self, tmp_path):
        (tmp_path / ".firewall_ports").write_text("8080/tcp")
        result = subprocess.run(
            [BASH, str(SCRIPT), str(tmp_path)], capture_output=True, text=True, timeout=60,
            env={**os.environ, "FIREWALL_SYNC_BACKEND": "none", "PYTHON": sys.executable},
        )
        assert result.returncode == 0, result.stderr
        assert (tmp_path / answer_ports.FIREWALL_BACKEND).read_text().strip() == "none"
        assert (tmp_path / ".firewall_ports").read_text() == "8080/tcp"
        assert answer_ports.closed(tmp_path, []) == []

    def test_a_dry_run_records_nothing(self, tmp_path):
        run_sync(tmp_path)
        assert not (tmp_path / answer_ports.FIREWALL_BACKEND).exists()


def test_only_ports_are_read_from_the_list_of_opened_ports(tmp_path):
    fields, planned = run_sync(tmp_path, state="9999/tcp root:x:0 --force 9000-9010/udp 7000")

    assert sorted(fields["REMOVE"].split()) == ["7000/tcp", "9000-9010/udp", "9999/tcp"]
    assert not any("root" in command or "force" in command for command in planned)


#: The record of an install from before zones, with every port it opens.
IN_STEP = " ".join(["8080/tcp", *SCAN])


def really_sync(tmp_path, **config):
    """Run the helper for real against the stub, the scan's own ports already
    off the comparison: the changes it asked firewalld for, and the record."""
    (tmp_path / "system.json").write_text(json.dumps(config))
    changes = tmp_path / "changes.log"
    changes.unlink(missing_ok=True)
    result = subprocess.run(
        [BASH, str(SCRIPT), str(tmp_path)], capture_output=True, text=True, timeout=60,
        env=_environment(tmp_path, "firewalld"),
    )
    assert result.returncode == 0, result.stderr
    asked = changes.read_text().splitlines() if changes.exists() else []
    record = (tmp_path / ".firewall_ports").read_text().split() if (tmp_path / ".firewall_ports").exists() else []
    return ([line for line in asked if not _names_a_scan_port(line)],
            [word for word in record if not _names_a_scan_port(word)])


@pytest.mark.skipif(sys.platform == "win32", reason="firewalld is Linux's; Git Bash does not run the stub by name")
class TestAnAdapterInAnotherZone:
    """firewalld keeps each zone's open ports apart, so a port opened in the
    default zone alone is refused on an adapter that is in another."""

    @pytest.mark.parametrize("default_heading", ["public", "public (default)"])
    def test_its_ports_are_opened_there_too(self, tmp_path, default_heading):
        firewalld(tmp_path, {default_heading: "eth0", "work": "eth1"})
        fields, planned = run_sync(
            tmp_path, backend="firewalld",
            plugin_ports=[{"port": 8189, "protocol": "udp", "reason": "WebRTC video"}],
        )
        assert planned == [
            "firewall-cmd --permanent --add-port=8080/tcp",
            "firewall-cmd --permanent --add-port=8189/udp",
            "firewall-cmd --permanent --zone=work --add-port=8080/tcp",
            "firewall-cmd --permanent --zone=work --add-port=8189/udp",
            "firewall-cmd --reload",
        ]
        assert fields["DEFAULT_ZONE"] == "public"

    def test_an_install_from_before_opens_only_what_the_other_zone_lacks(self, tmp_path):
        """A port an administrator took out of the default zone, to allow it
        from some addresses only, is not put back there."""
        firewalld(tmp_path, {"public": "eth0", "work": "eth1"})
        _fields, planned = run_sync(tmp_path, backend="firewalld", state=IN_STEP)
        assert planned == ["firewall-cmd --permanent --zone=work --add-port=8080/tcp", "firewall-cmd --reload"]

    @pytest.mark.parametrize("zone", ["drop", "block", "trusted", "docker", "unheard_of"])
    def test_a_zone_that_does_not_take_the_normal_rules_is_left_alone(self, tmp_path, zone):
        firewalld(tmp_path, {"public": "eth0", zone: "eth1"})
        _fields, planned = run_sync(tmp_path, backend="firewalld", state=IN_STEP)
        assert planned == []

    def test_a_zone_with_no_adapter_is_left_alone(self, tmp_path):
        firewalld(tmp_path, {"public": "eth0", "work": ""})
        _fields, planned = run_sync(tmp_path, backend="firewalld", state=IN_STEP)
        assert planned == []

    def test_the_default_zone_is_opened_whatever_its_target(self, tmp_path):
        firewalld(tmp_path, {"drop": "eth0"}, default="drop")
        _fields, planned = run_sync(tmp_path, backend="firewalld")
        assert planned == ["firewall-cmd --permanent --add-port=8080/tcp", "firewall-cmd --reload"]

    def test_the_next_start_changes_nothing_and_a_feature_turned_off_closes_every_zone(self, tmp_path):
        firewalld(tmp_path, {"public": "eth0", "work": "eth1"})
        asked, record = really_sync(tmp_path, tls={"enabled": True})
        assert len(asked) == 5
        assert record == ["by=firewalld:public", "8080/tcp", "8443/tcp", "work:8080/tcp", "work:8443/tcp"]

        assert really_sync(tmp_path, tls={"enabled": True}) == ([], record)

        asked, record = really_sync(tmp_path)
        assert asked == ["--permanent --remove-port=8443/tcp", "--permanent --zone=work --remove-port=8443/tcp",
                         "--reload"]
        assert record == ["by=firewalld:public", "8080/tcp", "work:8080/tcp"]

    def test_an_adapter_away_at_a_start_finds_its_ports_open_when_it_is_back(self, tmp_path):
        firewalld(tmp_path, {"public": "eth0", "work": "eth1"})
        really_sync(tmp_path)
        firewalld(tmp_path, {"public": "eth0"})
        assert really_sync(tmp_path) == ([], ["by=firewalld:public", "8080/tcp", "work:8080/tcp"])
        # A port wanted while it is away is opened for it as well.
        asked, _record = really_sync(tmp_path, tls={"enabled": True})
        assert "--permanent --zone=work --add-port=8443/tcp" in asked

    def test_an_adapter_moved_to_another_zone_has_its_ports_there(self, tmp_path):
        firewalld(tmp_path, {"public": "eth0", "work": "eth1"})
        really_sync(tmp_path)
        firewalld(tmp_path, {"public": "eth0", "home": "eth1"})
        assert really_sync(tmp_path)[0] == ["--permanent --zone=home --add-port=8080/tcp", "--reload"]

    def test_a_zone_an_administrator_shuts_is_closed(self, tmp_path):
        firewalld(tmp_path, {"public": "eth0", "work": "eth1"})
        really_sync(tmp_path)
        firewalld(tmp_path, {"public": "eth0", "work": "eth1"}, targets={"work": "DROP"})
        assert really_sync(tmp_path) == (["--permanent --zone=work --remove-port=8080/tcp", "--reload"],
                                         ["by=firewalld:public", "8080/tcp"])

    def test_a_new_default_zone_gets_the_ports(self, tmp_path):
        """The record says which zone was the default when its ports were
        opened, so they are not taken for the new one's."""
        firewalld(tmp_path, {"public": "eth0"})
        really_sync(tmp_path)
        firewalld(tmp_path, {"home": "eth0"}, default="home")
        assert really_sync(tmp_path) == (["--permanent --add-port=8080/tcp", "--reload"],
                                         ["by=firewalld:home", "8080/tcp", "public:8080/tcp"])

    def test_a_default_zone_that_cannot_be_read_changes_nothing(self, tmp_path):
        firewalld(tmp_path, {"public": "eth0", "work": "eth1"})
        _asked, record = really_sync(tmp_path)
        firewalld(tmp_path, {}, default="''")
        assert really_sync(tmp_path, tls={"enabled": True}) == ([], record)

    def test_a_host_that_changes_firewall_has_its_ports_opened_in_the_new_one(self, tmp_path):
        """Ports opened in ufw are not open in firewalld."""
        firewalld(tmp_path, {"public": "eth0"})
        (tmp_path / ".firewall_ports").write_text(" ".join(["by=ufw", "8080/tcp", *SCAN]))
        assert really_sync(tmp_path)[0] == ["--permanent --add-port=8080/tcp", "--reload"]

    def test_the_scan_reads_the_default_zones_ports_from_the_record(self, tmp_path):
        firewalld(tmp_path, {"public": "eth0", "work": "eth1"})
        really_sync(tmp_path)
        assert answer_ports.closed(tmp_path, []) == []
