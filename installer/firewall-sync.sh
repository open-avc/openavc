#!/bin/bash
# OpenAVC Firewall Sync
#
# Runs before the openavc service starts via ExecStartPre=-+ and keeps the
# host firewall in step with the configured listeners: the HTTP port, the
# HTTPS port when TLS is enabled, and port 80 when the Short URLs redirect
# is enabled. Every one of those settings requires a service restart to take
# effect, and this runs at exactly that moment — so enabling a feature in
# Settings opens its port, and disabling it closes the port again.
#
# It ALSO opens the ports the running plugins were given, read from
# plugin_ports.json (written by the server; see openavc/core/plugin_ports.py,
# which decides what a plugin may ask for and refuses a port the web
# listeners, a device or another plugin already holds). A plugin that bundles
# a sidecar listens on a port nothing else here knows about — the Video
# Panel's MediaMTX binds UDP 8189 for WebRTC — and until it is open a panel on
# the network gets no picture and no explanation.
#
# And it opens the ports the project's devices send updates to, read from
# push_ports.json (written by the server; see openavc/core/push_ports.py): a
# driver whose device dials back to a port of OpenAVC's own (push:
# tcp_listener) or sends to a multicast group (push: multicast). With those
# shut, the updates are dropped and only polling is left.
#
# And it opens the UDP ports a Discovery scan hears answers on (see
# openavc/discovery/answer_ports.py): its listeners' fixed ports and the range
# its own questions leave from, always, and the ports a driver's device
# answers on, read from scan_ports.json. A firewall cannot pair an answer
# with a question sent to a broadcast or multicast address, so with these
# shut a scan hears none of those answers and names fewer devices.
#
# firewalld keeps the open ports of each zone apart, and an adapter belongs to
# one zone, so a port opened in the default zone alone stays shut on an adapter
# in another. Every port is opened in the default zone and in each other zone
# that holds an adapter and treats traffic the normal way (its target is
# "default"). A zone that drops or rejects what it has no rule for (drop,
# block) was made to stay shut, and one that accepts everything (trusted) is
# open already; both are left alone. ufw's rules cover every adapter.
#
# Ports are `port/proto` throughout, because a plugin port may be UDP and the
# configured listeners never are. A state file from an older version holds
# bare numbers; those are read as /tcp, which is what they were.
#
# TIMING, worth knowing: this runs BEFORE the server, so it acts on what the
# previous run left behind. Enabling a plugin, or adding a device that
# listens for pushes, opens its port at the next service start, not
# immediately. The server says so at the time.
#
# - The "+" prefix runs this script as root (ufw/firewall-cmd need it)
# - The "-" prefix ensures non-zero exit doesn't block service startup
# - It acts on what the coming start binds, never on the status folder's
#   record of the last start (that is a restart behind a port just changed):
#   system.json (the file Settings writes) over the shipped defaults, with a
#   variable the service sets (Environment=, which reaches ExecStartPre too,
#   as in an override made with `systemctl edit`) winning as it does for the
#   server. The data directory is passed as a command-line argument.
# - No active firewall (no ufw, no firewalld, or both inactive) -> no-op.
#   Only ports this script opened earlier (tracked in $DATA_DIR/.firewall_ports)
#   are ever removed; rules an admin added by hand are never touched. The
#   record names the firewall that holds them (`by=ufw`, or
#   `by=firewalld:<default zone>`), then each port: as it is in the default
#   zone, `zone:port/proto` in another. A record with no `by=` is an older
#   version's, whose ports are in the firewall found now, in its default zone.
#
# MUST exit 0 always. Non-zero exit from ExecStartPre permanently stops the
# service (Restart=always does NOT retry ExecStartPre failures).
#
# --dry-run prints the detected backend and planned changes without applying
# anything (used by the test suite; also handy for support).

DATA_DIR="${1:-/var/lib/openavc}"
CONFIG_FILE="$DATA_DIR/system.json"
PLUGIN_PORTS_FILE="$DATA_DIR/plugin_ports.json"
PUSH_PORTS_FILE="$DATA_DIR/push_ports.json"
SCAN_PORTS_FILE="$DATA_DIR/scan_ports.json"
STATE_FILE="$DATA_DIR/.firewall_ports"
# Which firewall this run found (ufw, firewalld or none), written every run:
# a Discovery scan warns about a shut answer port only while one is on, and
# the state file alone cannot say so, since it stays when the firewall is
# turned off.
BACKEND_FILE="$DATA_DIR/.firewall_backend"
LOG_TAG="firewall-sync"
PYTHON="${PYTHON:-/usr/bin/python3}"

DRY_RUN=0
for arg in "$@"; do
    [ "$arg" = "--dry-run" ] && DRY_RUN=1
done

log() {
    if [ "$DRY_RUN" = "1" ]; then
        echo "$1"
    else
        logger -t "$LOG_TAG" "$1" 2>/dev/null || echo "$LOG_TAG: $1"
    fi
}

# --- Desired ports: system.json and the service's variables, over the defaults ---
#
# The defaults, the variables and how a variable is read are the server's
# (DEFAULTS, ENV_OVERRIDES and _parse_env_value in openavc/system_config.py);
# tests/test_firewall_sync.py holds the two together.

desired_ports() {
    "$PYTHON" - "$CONFIG_FILE" "$PLUGIN_PORTS_FILE" "$PUSH_PORTS_FILE" "$SCAN_PORTS_FILE" <<'PYEOF'
import json, os, sys

cfg = {}
try:
    with open(sys.argv[1]) as f:
        cfg = json.load(f)
except Exception:
    pass  # missing/unreadable config -> shipped defaults

network = cfg.get("network", {}) if isinstance(cfg, dict) else {}
tls = cfg.get("tls", {}) if isinstance(cfg, dict) else {}


def setting(saved, variable):
    """A variable set for the service wins over the saved value, read as the
    server reads it: a number that is not one leaves the saved value, and a
    switch is on only for true, 1 or yes."""
    raw = os.environ.get(variable)
    if raw is None:
        return saved
    if isinstance(saved, bool):
        return raw.lower() in ("true", "1", "yes")
    try:
        return int(raw)
    except ValueError:
        return saved


http_port = setting(int(network.get("http_port", 8080)), "OPENAVC_PORT")
short_urls = setting(bool(network.get("port80_redirect", False)), "OPENAVC_PORT80_REDIRECT")
https = setting(bool(tls.get("enabled", False)), "OPENAVC_TLS_ENABLED")
https_port = setting(int(tls.get("port", 8443)), "OPENAVC_TLS_PORT")

# The instance's own listeners. All TCP; none of these is ever UDP. The
# server holds the same three against a plugin that asks for one
# (openavc/core/plugin_ports.py web_ports; tests/test_firewall_sync.py holds
# the two together).
ports = {(http_port, "tcp")}
if https:
    ports.add((https_port, "tcp"))
if short_urls:
    ports.add((80, "tcp"))

# A Discovery scan's listeners (SSDP announcements, mDNS, AMX DDP beacons) and
# the range its questions leave from: openavc/discovery/answer_ports.py's
# LISTENER_PORTS and ANSWER_PORTS (tests/test_firewall_sync.py holds the two
# together). Open whatever the drivers are, so a fresh install's first scan
# hears its answers.
SCAN_LISTENER_PORTS = (1900, 5353, 9131)
SCAN_ANSWER_RANGE = "28400-28463/udp"
ports.update((port, "udp") for port in SCAN_LISTENER_PORTS)

# The ports the running plugins were given, the ports devices push to, then
# the ports devices answer a scan on: each file is the list the server
# exported, every entry whole (a port number, and "tcp" or "udp"). Read as written: what may be asked for is the server's
# to decide, and an entry in any other shape is skipped, since this runs as
# root on a file the service account writes. A malformed entry (or file) is
# skipped rather than failing the whole sync: one bad entry must not close the
# HTTP port.
for path in sys.argv[2:5]:
    try:
        with open(path) as f:
            exported = json.load(f).get("ports") or []
    except Exception:
        exported = []
    for entry in exported:
        if not isinstance(entry, dict):
            continue
        port, proto = entry.get("port"), entry.get("protocol")
        if type(port) is int and 0 < port < 65536 and proto in ("tcp", "udp"):
            ports.add((port, proto))

print(" ".join([f"{p}/{proto}" for p, proto in sorted(ports)] + [SCAN_ANSWER_RANGE]))
PYEOF
}

# --- Backend detection (FIREWALL_SYNC_BACKEND overrides, for tests) ---

detect_backend() {
    if [ -n "${FIREWALL_SYNC_BACKEND:-}" ]; then
        echo "$FIREWALL_SYNC_BACKEND"
        return
    fi
    if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
        echo "ufw"
        return
    fi
    if command -v firewall-cmd >/dev/null 2>&1 && [ "$(firewall-cmd --state 2>/dev/null)" = "running" ]; then
        echo "firewalld"
        return
    fi
    echo "none"
}

run_or_print() {
    if [ "$DRY_RUN" = "1" ]; then
        echo "WOULD RUN: $*"
    else
        "$@" >/dev/null 2>&1 || log "command failed (continuing): $*"
    fi
}

# Run a command with the rights of the account that owns the data folder, the
# service's: that account can put a link in place of any file there, and root
# would read or write whatever the link names.
as_data_owner() {
    local account
    account=$(stat -c %U "$DATA_DIR" 2>/dev/null || stat -f %Su "$DATA_DIR" 2>/dev/null)
    case "$(id -u):$account" in
        0:|0:root|0:UNKNOWN) "$@" ;;
        0:*) runuser -u "$account" -- "$@" ;;
        *) "$@" ;;
    esac
}

# Write TEXT to FILE in the data folder. Through a new file renamed over it,
# since the account that owns the folder may not write to one root left there
# before.
data_write() {
    # shellcheck disable=SC2016  # expanded by the shell it starts
    as_data_owner /bin/sh -c 'rm -f "$1.new" && printf "%s\n" "$2" > "$1.new" && mv -f "$1.new" "$1"' sh "$1" "$2"
}

# Every zone that holds an adapter now.
adapter_zones() {
    firewall-cmd --get-active-zones 2>/dev/null |
        awk '/^[^ \t]/ { zone = $1 } /^[ \t]+interfaces:[ \t]*[^ \t]/ { print zone }'
}

# The zones beside the default one to open the ports in: each that holds an
# adapter, and each the record names. An adapter that is unplugged, or not up
# yet as the service starts, takes its zone off the active list, and its ports
# must still be open when it is back.
other_zones() {
    local zone
    for zone in $( { adapter_zones; tr ' ' '\n' <<< "$MANAGED" | sed -n 's/:.*//p'; } | sort -u); do
        [ "$zone" = "$DEFAULT_ZONE" ] && continue
        [ "$(firewall-cmd --permanent --zone="$zone" --get-target 2>/dev/null)" = "default" ] && echo "$zone"
    done
}

# Read the record into MANAGED: the ports this script opened in the firewall
# found now, a port in the default zone as it is and one in another zone as
# `zone:port/proto`.
read_managed() {
    local word port zone holder="" recorded_zone="$DEFAULT_ZONE"
    MANAGED=""
    [ -f "$STATE_FILE" ] || return
    RECORD="$(as_data_owner cat "$STATE_FILE" 2>/dev/null)"
    # A word that is neither a port nor the firewall's name is left out: what
    # is read here reaches the firewall's command line and the system log.
    for word in $RECORD; do
        if [[ "$word" =~ ^by=(ufw|firewalld)(:([A-Za-z0-9_/-]+))?$ ]]; then
            holder="${BASH_REMATCH[1]}"
            recorded_zone="${BASH_REMATCH[3]}"
        fi
    done
    [ -n "$holder" ] && [ "$holder" != "$BACKEND" ] && return
    for word in $RECORD; do
        [[ "$word" =~ ^(([A-Za-z0-9_/-]+):)?([0-9]+(-[0-9]+)?(/(tcp|udp))?)$ ]] || continue
        zone="${BASH_REMATCH[2]:-$recorded_zone}"
        # A state file written before UDP existed holds bare port numbers.
        # Those were all TCP, so read them as such -- otherwise every one of
        # them looks unmanaged, and the next run re-adds rules that are already
        # there and never closes the ones that should go.
        port="${BASH_REMATCH[3]}"
        case "$port" in */*) ;; *) port="$port/tcp" ;; esac
        [ "$zone" = "$DEFAULT_ZONE" ] || port="$zone:$port"
        MANAGED="$MANAGED $port"
    done
    MANAGED="${MANAGED# }"
}

# Add or remove one port, in the zone it names (the default one if none).
change_port() {
    local change="$1" port="${2##*:}" zone=""
    [ "$port" = "$2" ] || zone="${2%%:*}"
    case "$BACKEND:$change" in
        # A range is first-last; ufw writes it first:last.
        ufw:add) run_or_print ufw allow "${port/-/:}" comment "OpenAVC (managed)" ;;
        ufw:remove) run_or_print ufw delete allow "${port/-/:}" ;;
        firewalld:*) run_or_print firewall-cmd --permanent ${zone:+"--zone=$zone"} "--$change-port=$port" ;;
    esac
    [ "$change" = "add" ] && change="opened" || change="closed"
    log "$change port $port${zone:+ in zone $zone} ($BACKEND)"
}

main() {
    DESIRED="$(desired_ports)"
    if [ -z "$DESIRED" ]; then
        log "could not compute ports; leaving firewall unchanged"
        return
    fi

    BACKEND="$(detect_backend)"
    [ "$DRY_RUN" = "1" ] && echo "BACKEND=$BACKEND" && echo "DESIRED=$DESIRED"
    if [ "$DRY_RUN" != "1" ]; then
        data_write "$BACKEND_FILE" "$BACKEND" 2>/dev/null || true
    fi
    if [ "$BACKEND" = "none" ]; then
        return
    fi

    HOLDER="$BACKEND"
    DEFAULT_ZONE=""
    if [ "$BACKEND" = "firewalld" ]; then
        DEFAULT_ZONE="$(firewall-cmd --get-default-zone 2>/dev/null)"
        if [ -z "$DEFAULT_ZONE" ]; then
            log "firewalld did not name its default zone; leaving firewall unchanged"
            return
        fi
        HOLDER="firewalld:$DEFAULT_ZONE"
    fi
    RECORD=""
    read_managed
    if [ "$BACKEND" = "firewalld" ]; then
        PORTS="$DESIRED"
        for zone in $(other_zones); do
            for p in $PORTS; do
                DESIRED="$DESIRED $zone:$p"
            done
        done
        [ "$DRY_RUN" = "1" ] && echo "DEFAULT_ZONE=$DEFAULT_ZONE"
    fi

    # Ports to add: desired but not yet managed. Ports to remove: managed
    # but no longer desired. Everything else is left exactly as it is.
    ADD=""
    for p in $DESIRED; do
        case " $MANAGED " in *" $p "*) ;; *) ADD="$ADD $p" ;; esac
    done
    REMOVE=""
    for p in $MANAGED; do
        case " $DESIRED " in *" $p "*) ;; *) REMOVE="$REMOVE $p" ;; esac
    done

    [ "$DRY_RUN" = "1" ] && echo "ADD=${ADD# }" && echo "REMOVE=${REMOVE# }"
    for p in $ADD; do
        change_port add "$p"
    done
    for p in $REMOVE; do
        change_port remove "$p"
    done
    if [ "$BACKEND" = "firewalld" ] && [ -n "$ADD$REMOVE" ]; then
        run_or_print firewall-cmd --reload
    fi

    if [ "$DRY_RUN" != "1" ] && [ "$RECORD" != "by=$HOLDER $DESIRED" ]; then
        data_write "$STATE_FILE" "by=$HOLDER $DESIRED" 2>/dev/null || \
            log "could not write $STATE_FILE (ports stay open; next run may re-add)"
    fi
}

main
exit 0
