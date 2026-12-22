#!/bin/bash
# OpenAVC privileged action helper. Runs as ROOT via openavc-privileged.service,
# triggered by openavc-privileged.path when the unprivileged server drops a
# request file. Hard-coded to the 'openavc' user and a fixed action vocabulary;
# it never executes content from a request file.
#
# PROTOCOL: set_password-in-request
#
# That marker is read by the server (openavc/host_control.py) to tell this
# helper from the one that shipped before it, which read the password out of
# system.json instead. Do not reword it. The server refuses to send a
# password-carrying request to a helper that does not declare it -- an older
# copy would read the stored value, which is a hash now, and set the OS account
# password to the literal hash. This file is installed by the Pi image AND
# refreshed by installer/update-helper.sh, so an appliance flashed before the
# change picks the new one up on the start that applies the update.
#
# The password arriving in the request grants no privilege the server did not
# already have: it is the server that set it, one moment earlier. It is read
# from the file rather than passed as an argument so it never appears in the
# process list, and the request is deleted below whatever the outcome.
set -u

DATA_DIR="${1:-/var/lib/openavc}"
REQ_DIR="$DATA_DIR/priv-requests"
RES_DIR="$DATA_DIR/priv-results"
OPENAVC_USER="openavc"
PYTHON="${PYTHON:-/usr/bin/python3}"
LOG_TAG="openavc-privileged"

# Everything in the data folder is read, written and removed as the account
# that owns it. It can put a link in place of any name there, and root
# following one would write, own or delete whatever the link names.
as_openavc() {
    if [ "$(id -u)" -eq 0 ]; then
        runuser -u "$OPENAVC_USER" -- "$@"
    else
        "$@"
    fi
}

as_openavc mkdir -p "$RES_DIR"

reboot_after=0
shopt -s nullglob
for req in "$REQ_DIR"/*.json; do
    id="$(basename "$req" .json)"
    action="$(as_openavc "$PYTHON" -c "import json,sys; print(json.load(open(sys.argv[1])).get('action',''))" "$req" 2>/dev/null)"
    want_result="$(as_openavc "$PYTHON" -c "import json,sys; print(bool(json.load(open(sys.argv[1])).get('want_result', False)))" "$req" 2>/dev/null)"
    ok=false
    error=""

    case "$action" in
        set_password)
            pw="$(as_openavc "$PYTHON" -c "import json,sys; sys.stdout.write(json.load(open(sys.argv[1])).get('password',''))" "$req" 2>/dev/null)"
            # chpasswd takes one account per line, so a password holding a line
            # break would name another account, root's included.
            if [[ "$pw" == *$'\n'* ]]; then
                error="password has a line break"
            elif [ -n "$pw" ]; then
                if printf '%s:%s\n' "$OPENAVC_USER" "$pw" | chpasswd; then
                    ok=true
                    echo "$LOG_TAG: synced OS password for $OPENAVC_USER"
                else
                    error="chpasswd failed"
                fi
            else
                # No web password (unclaimed / cleared) -> keep the account
                # locked so it never has a usable password.
                if passwd -l "$OPENAVC_USER" >/dev/null 2>&1; then
                    ok=true
                    echo "$LOG_TAG: no web password set; locked $OPENAVC_USER"
                else
                    error="lock failed"
                fi
            fi
            ;;
        set_ssh)
            enabled="$(as_openavc "$PYTHON" -c "import json,sys; print(bool(json.load(open(sys.argv[1])).get('enabled', False)))" "$req" 2>/dev/null)"
            if [ "$enabled" = "True" ]; then
                if systemctl enable --now ssh >/dev/null 2>&1; then ok=true; else error="ssh enable failed"; fi
            else
                systemctl disable --now ssh >/dev/null 2>&1
                systemctl disable --now ssh.socket >/dev/null 2>&1
                ok=true
            fi
            ;;
        reboot)
            ok=true
            reboot_after=1
            ;;
        *)
            error="unknown action"
            ;;
    esac

    # Result file (only when the server is waiting on one). error strings are a
    # fixed ASCII set with no quotes/backslashes, so this raw JSON is safe.
    if [ "$want_result" = "True" ]; then
        # shellcheck disable=SC2016  # expanded by the shell it starts
        as_openavc /bin/sh -c 'printf "{\"ok\": %s, \"error\": \"%s\"}\n" "$2" "$3" > "$1"' \
            sh "$RES_DIR/$id.json" "$ok" "$error"
    fi
    as_openavc rm -f "$req"
    [ -n "$error" ] && echo "$LOG_TAG: action=$action id=$id error=$error"
done

if [ "$reboot_after" -eq 1 ]; then
    # Hand the reboot to systemd as its own timer. This script runs as a
    # oneshot service, and systemd kills everything the service leaves behind
    # when it exits, so a backgrounded "sleep; reboot" here never fires. The
    # delay lets the server's answer reach the browser first.
    if ! systemd-run --quiet --on-active=2 /usr/bin/systemctl reboot; then
        echo "$LOG_TAG: action=reboot error=could not schedule the reboot"
    fi
fi
exit 0
