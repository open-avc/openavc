#!/bin/bash
# OpenAVC Boot Info Display
#
# Shows the IP address and access URLs on the HDMI console (TTY1).
# Runs early in boot, before the desktop session starts, so the user
# can see how to connect even if they have no keyboard or mDNS.
#
# The message stays visible on the console until the desktop takes over.
# If no desktop (headless), it stays visible indefinitely.

# Where the server records where it listens once its listeners are bound
# (openavc/status_folder.py): "other_devices" is where another device opens it.
SERVER_FILE="${OPENAVC_DATA_DIR:-/var/lib/openavc}/status/server.json"
TTY="/dev/tty1"

# Where another device opens the server, "scheme port", as it recorded it.
# A record an earlier release wrote (one rolled back to keeps this script)
# names only its ports: https on the HTTPS port when that is on, else http on
# the HTTP port. With no record yet, where a server with nothing saved listens.
read_address() {
    python3 - "$SERVER_FILE" <<'PYEOF'
import json, sys
def where(record):
    there = record.get('other_devices')
    if there is not None:
        return there['scheme'], there['port']
    if record.get('tls_enabled') is True:
        return 'https', record['tls_port']
    return 'http', record['http_port']
try:
    with open(sys.argv[1]) as f:
        scheme, port = where(json.load(f))
    if scheme not in ('http', 'https') or type(port) is not int or not 0 < port < 65536:
        raise ValueError(port)
except Exception:
    scheme, port = 'http', 8080
print(scheme, port)
PYEOF
}

# base_url HOST SCHEME PORT: the start of an address, the port left out where
# the scheme implies it.
base_url() {
    if { [ "$2" = "http" ] && [ "$3" = "80" ]; } || { [ "$2" = "https" ] && [ "$3" = "443" ]; }; then
        echo "$2://$1"
    else
        echo "$2://$1:$3"
    fi
}

# render_box TITLE LINE [LINE ...]
#
# Prints a Unicode box to stdout, sized to its widest line so the borders
# always line up no matter how long the IP address, URL, or hostname is.
# The title is centred; a separator rule is drawn under it; one blank line
# pads the top and bottom of the body. Body lines are left-aligned (they
# carry their own leading indent). All body/title text is ASCII, so ${#...}
# measures display columns regardless of locale.
render_box() {
    local title="$1"; shift
    local -a body=("$@")
    local inner=${#title} line
    for line in "${body[@]}"; do
        [ ${#line} -gt "$inner" ] && inner=${#line}
    done
    inner=$((inner + 2))  # side gutters

    local rule="" i
    for ((i = 0; i < inner; i++)); do rule+="═"; done

    local tpad=$(( (inner - ${#title}) / 2 ))
    printf '    ╔%s╗\n' "$rule"
    printf '    ║%*s%s%*s║\n' "$tpad" '' "$title" "$((inner - tpad - ${#title}))" ''
    printf '    ╠%s╣\n' "$rule"
    printf '    ║%*s║\n' "$inner" ''
    for line in "${body[@]}"; do
        printf '    ║%-*s║\n' "$inner" "$line"
    done
    printf '    ║%*s║\n' "$inner" ''
    printf '    ╚%s╝\n' "$rule"
}

main() {
    # Wait (up to 30 seconds) for the network, and for the server to answer
    # where it recorded it listens: it starts beside this, so until its
    # listeners are bound the record is the last start's, and it is read
    # again at each attempt. A server that has not answered by then is
    # printed as the record says.
    ATTEMPTS=0
    IP_ADDR=""
    while [ $ATTEMPTS -lt 15 ]; do
        # The first non-loopback IPv4 address
        IP_ADDR=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") { print $(i + 1); exit }}')
        read -r SCHEME PORT <<< "$(read_address)"
        if [ -n "$IP_ADDR" ] && curl -sf -k "${SCHEME}://localhost:${PORT}/api/startup-status" > /dev/null 2>&1; then
            break
        fi
        ATTEMPTS=$((ATTEMPTS + 1))
        sleep 2
    done
    read -r SCHEME PORT <<< "$(read_address)"

    HOSTNAME=$(hostname)

    # Build the URL strings
    URL=$(base_url "$IP_ADDR" "$SCHEME" "$PORT")
    MDNS_URL=$(base_url "${HOSTNAME}.local" "$SCHEME" "$PORT")

    # Clear the TTY and display the info banner
    clear > "$TTY" 2>/dev/null

    if [ -n "$IP_ADDR" ]; then
        {
            echo
            echo
            render_box "OpenAVC Room Control" \
                "  IP Address:   ${IP_ADDR}" \
                "" \
                "  Programmer:   ${URL}/programmer" \
                "  Panel:        ${URL}/panel" \
                "  mDNS:         ${MDNS_URL}"
            echo
        } > "$TTY" 2>/dev/null
    else
        {
            echo
            echo
            render_box "OpenAVC Room Control" \
                "  No network connection detected." \
                "  Connect Ethernet and reboot, or configure" \
                "  Wi-Fi via raspi-config." \
                "" \
                "  mDNS:  $(base_url openavc.local "$SCHEME" "$PORT")"
            echo
        } > "$TTY" 2>/dev/null
    fi
}

# Only run when executed directly, so tests can source the file to exercise
# render_box without triggering the network wait or writing to the console.
if [ "${BASH_SOURCE[0]}" = "${0}" ]; then
    main
fi
