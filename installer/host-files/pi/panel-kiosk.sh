#!/bin/bash
# OpenAVC Panel / Setup Screen Launcher
#
# Runs from the labwc autostart inside the graphical session.
#
# If kiosk mode is enabled:  fullscreen Chromium showing the Panel UI.
# If kiosk mode is disabled: fullscreen Chromium showing the server-served
#   setup screen (/setup) with live IP address, access URLs, and first-run
#   instructions.
#
# The page opens as soon as the server answers /api/startup-status, which it
# does from the moment it is listening. Until the server is ready, every page
# it serves is its own startup screen: it waits, reloads when the server is
# ready, and shows the reason when a start fails. If the server never answers,
# a minimal local fallback page is shown that keeps asking the same question
# and forwards to the real page once the server answers.
#
# Touch input (USB HID) is handled by the Linux kernel automatically.
# No special drivers needed for HDMI + USB touch displays.

DATA_DIR="${OPENAVC_DATA_DIR:-/var/lib/openavc}"
CONFIG_FILE="$DATA_DIR/system.json"
# Where the server records where it listens once its listeners are bound
# (openavc/status_folder.py): "this_computer" is where to open it here.
SERVER_FILE="$DATA_DIR/status/server.json"
FALLBACK_PAGE="/tmp/openavc-fallback.html"

# --- This screen's own settings, from system.json ---

read_config() {
    python3 - "$CONFIG_FILE" <<'PYEOF'
import json, sys
try:
    with open(sys.argv[1]) as f:
        kiosk = json.load(f).get('kiosk') or {}
except Exception:
    kiosk = {}
# A Target URL every save wrote without anyone choosing it, read as empty:
# this system's panel wherever it is served (settings_across_releases.py).
FORMER = ('http://localhost:8080/panel',)
target = kiosk.get('target_url') or ''
print(kiosk.get('enabled', False))
print('' if target in FORMER else target)
print(kiosk.get('cursor_visible', False))
PYEOF
}

# --- Where to open the server, as it recorded it ---
#
# Prints "scheme port". The screen starts with the computer, beside the
# server, so until this start's listeners are bound the record is the last
# start's: it is read again at every attempt of the wait below. A record an
# earlier release wrote (one rolled back to keeps this script) names only its
# ports: https on the HTTPS port when that is on, else http on the HTTP port,
# as that release's own launcher opened it. With no record yet, where a
# server with nothing saved listens.

read_address() {
    python3 - "$SERVER_FILE" <<'PYEOF'
import json, sys
def where(record):
    here = record.get('this_computer')
    if here is not None:
        return here['scheme'], here['port']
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

CONFIG_OUTPUT=$(read_config)
KIOSK_ENABLED=$(echo "$CONFIG_OUTPUT" | sed -n '1p')
TARGET_URL=$(echo "$CONFIG_OUTPUT" | sed -n '2p')
CURSOR_VISIBLE=$(echo "$CONFIG_OUTPUT" | sed -n '3p')

# --- Wait for the OpenAVC server to answer ---
#
# When HTTPS is served, the server's cert is self-signed by default — curl's
# -k skips verification during the boot wait loop. The flag is a no-op for
# plain http://.

echo "Waiting for OpenAVC server..."
ATTEMPTS=0
MAX_ATTEMPTS=60

while [ $ATTEMPTS -lt $MAX_ATTEMPTS ]; do
    read -r PROTO EFFECTIVE_PORT <<< "$(read_address)"
    if curl -sf -k ${PROTO}://localhost:${EFFECTIVE_PORT}/api/startup-status > /dev/null 2>&1; then
        echo "Server is answering."
        break
    fi
    ATTEMPTS=$((ATTEMPTS + 1))
    sleep 2
done

# --- Determine what this display should show ---
#
# Kiosk mode: the configured target (the panel by default).
# Otherwise:  the server-served setup screen. It renders live network info
# and first-run instructions from /api/setup/status.

if [ "$KIOSK_ENABLED" = "True" ]; then
    NEXT_URL="${TARGET_URL:-${PROTO}://localhost:${EFFECTIVE_PORT}/panel}"
    echo "Kiosk mode enabled. Target: $NEXT_URL"
else
    NEXT_URL="${PROTO}://localhost:${EFFECTIVE_PORT}/setup"
    echo "Kiosk mode disabled. Showing setup screen."
fi

if [ $ATTEMPTS -eq $MAX_ATTEMPTS ]; then
    # Server didn't answer. Show a local fallback page that keeps asking and
    # forwards to the real page once the server answers (a file:// page can
    # not read the answer, only that there was one).
    echo "WARNING: Server did not respond after ${MAX_ATTEMPTS} attempts. Showing fallback page."

    HOSTNAME=$(hostname)
    cat > "$FALLBACK_PAGE" << FALLBACKHTML
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OpenAVC</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    background: #1a1a2e; color: #e0e0e0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    display: flex; align-items: center; justify-content: center;
    min-height: 100vh; padding: 1.5rem; text-align: center;
  }
  .logo { font-size: 2rem; font-weight: 700; color: #8AB493; margin-bottom: 0.5rem; }
  p { color: #888; font-size: 0.85rem; line-height: 1.6; }
  .host { font-family: "Consolas", monospace; color: #fff; }
</style>
</head>
<body>
<div>
  <div class="logo">OpenAVC</div>
  <p>The OpenAVC server on <span class="host">${HOSTNAME}</span> has not started yet.<br>
  This screen keeps checking and will continue automatically.<br>
  If it never does, check the device's power and logs.</p>
</div>
<script>
(function () {
  'use strict';
  setInterval(function () {
    fetch('${PROTO}://localhost:${EFFECTIVE_PORT}/api/startup-status', { mode: 'no-cors', cache: 'no-store' })
      .then(function () { window.location.replace('${NEXT_URL}'); })
      .catch(function () {});
  }, 3000);
})();
</script>
</body>
</html>
FALLBACKHTML

    CHROMIUM_URL="file://${FALLBACK_PAGE}"
else
    CHROMIUM_URL="$NEXT_URL"
fi

# --- Configure display environment ---

# Disable screen blanking
if [ -n "$DISPLAY" ]; then
    xset s off 2>/dev/null || true
    xset -dpms 2>/dev/null || true
    xset s noblank 2>/dev/null || true
fi

# Hide cursor if configured (for touch-only panels)
if [ "$CURSOR_VISIBLE" != "True" ] && [ "$KIOSK_ENABLED" = "True" ]; then
    if command -v unclutter &> /dev/null; then
        unclutter -idle 0.5 -root &
    fi
fi

# --- Clean up Chromium crash flags ---

CHROMIUM_DIR="/home/openavc/.config/chromium"
mkdir -p "$CHROMIUM_DIR/Default"
sed -i 's/"exited_cleanly":false/"exited_cleanly":true/' \
    "$CHROMIUM_DIR/Default/Preferences" 2>/dev/null || true
sed -i 's/"exit_type":"Crashed"/"exit_type":"Normal"/' \
    "$CHROMIUM_DIR/Default/Preferences" 2>/dev/null || true

# --- Launch Chromium ---

echo "Launching Chromium: $CHROMIUM_URL"

exec chromium \
    --ozone-platform=wayland \
    --kiosk \
    --start-maximized \
    --start-fullscreen \
    --noerrdialogs \
    --disable-infobars \
    --disable-translate \
    --no-first-run \
    --check-for-update-interval=31536000 \
    --autoplay-policy=no-user-gesture-required \
    --disable-features=TranslateUI \
    --disable-session-crashed-bubble \
    --disable-component-update \
    --password-store=basic \
    --touch-events=enabled \
    --enable-touch-drag-drop \
    --allow-insecure-localhost \
    "$CHROMIUM_URL"
