#!/bin/bash -e
# Final system configuration: user, services, auto-login, kiosk integration.

OPENAVC_USER="openavc"
DATA_DIR="/var/lib/openavc"

# --- User and permissions ---
#
# The 'openavc' user is created by pi-gen's stage1 from FIRST_USER_NAME
# with the password from FIRST_USER_PASS. The first-boot rename wizard is
# skipped via DISABLE_FIRST_BOOT_USER_RENAME=1 in config, so the user we
# get out of stage1 is the user the system boots into.
chown -R "$OPENAVC_USER:$OPENAVC_USER" /opt/openavc
chown -R "$OPENAVC_USER:$OPENAVC_USER" "$DATA_DIR"
mkdir -p /var/log/openavc
chown -R "$OPENAVC_USER:$OPENAVC_USER" /var/log/openavc

# Add openavc user to video and input groups (needed for display + touch),
# and plugdev so the Stream Deck udev rule (GROUP=plugdev, 0660) grants the
# service user raw HID access without a world-writable device node.
usermod -aG video,input,dialout,plugdev "$OPENAVC_USER"
# And gpio, so a GPIO device can open the board's GPIO chips (Raspberry Pi
# OS grants /dev/gpiochip* to that group). Asked first, so an image without
# the group still builds.
if getent group gpio >/dev/null; then
    usermod -aG gpio "$OPENAVC_USER"
fi

# --- Privileged action helper (C10) ---
#
# The server runs as the unprivileged 'openavc' user with NoNewPrivileges=true,
# so it CANNOT use sudo (setuid is ignored — that also means the old
# `sudo /sbin/reboot` approach never worked). Privileged actions — syncing the
# OS account password to the web admin password, toggling SSH, rebooting — are
# performed by this root-owned helper, triggered by a systemd .path unit when
# the server drops a request file in the spool directory.
#
# The helper lives in /usr/local/sbin (root-only-writable) — NOT under
# /opt/openavc, which is chowned to 'openavc' and could otherwise be rewritten
# by a compromised server to gain root. It is hard-coded to the openavc user
# and a fixed action set, so the server can never target root or run arbitrary
# commands. (Host network config does NOT go through here — NetworkManager
# authorizes over D-Bus, so it gets a scoped polkit rule below instead.)
#
# set_password takes the password from the request file, because the stored one
# is a hash now. That is why the helper travels with the release rather than
# living only in this image: the previous stage installs it from
# installer/openavc-privileged-helper.sh, the single copy, and
# installer/update-helper.sh refreshes an already-flashed appliance from the
# same file. Re-assert the trust boundary here — root-owned, in a directory the
# service user cannot write.
chown root:root /usr/local/sbin/openavc-privileged-helper.sh
chmod 755 /usr/local/sbin/openavc-privileged-helper.sh

# Its systemd path unit, which watches the request spool and triggers it, and
# the oneshot unit it triggers are laid down below with the image's other
# files. A separate root unit is unaffected by the server's NoNewPrivileges
# (systemd.exec(5): "no effect on processes ... invoked ... through ...
# arbitrary IPC services").

# Request/result spool (server-writable; the watcher watches only requests so
# result files can't re-trigger it). The data dir itself is created by the host
# 01-install stage; ensure the subdirs exist and are owned by the server user.
mkdir -p "$DATA_DIR/priv-requests" "$DATA_DIR/priv-results"
chown "$OPENAVC_USER:$OPENAVC_USER" "$DATA_DIR/priv-requests" "$DATA_DIR/priv-results"
chmod 700 "$DATA_DIR/priv-requests" "$DATA_DIR/priv-results"

# --- Host network configuration authorization ---
#
# The Network page (Programmer System Settings + the /setup screen) drives
# nmcli as the unprivileged 'openavc' user. NetworkManager authorizes over
# D-Bus via polkit — which NoNewPrivileges does not affect — so a scoped
# polkit rule, not the request-file helper, is the right mechanism here:
# reads (status, WiFi scans) need rich results the helper protocol doesn't
# carry, and polkit is NetworkManager's native authorization layer.
# Scope: NetworkManager actions + hostname changes, nothing else.
# The rule is installer/host-files/pi/50-openavc-network.rules, laid down
# below.

# --- Lock the OS account; ship SSH off (C10) ---
#
# The build-time FIRST_USER_PASS is a throwaway. Lock the account so no
# published credential ships. The integrator's web setup syncs a real password
# via the helper above (chpasswd unlocks + sets in one step). Kiosk autologin
# does not use the password, so locking does not affect the kiosk display.
passwd -l "$OPENAVC_USER"

# SSH ships disabled (ENABLE_SSH=0 in config). Defensive in case the base image
# enabled it; the integrator turns it on from Settings > Security.
systemctl disable ssh 2>/dev/null || true
systemctl disable ssh.socket 2>/dev/null || true

# --- The files the image lays down outside the code tree ---
#
# The screen launcher and the boot-info and first-boot scripts with their
# units, the privileged helper's units, the network-settings polkit rule, the
# Stream Deck udev rule, the network announcement, the desktop session's
# files, the screen-blanking setting and the login banner:
# installer/host-files/manifest's pi_image lines, laid down by the apply
# library from the release this image carries, as every update after it
# refreshes them (installer/update-helper.sh, sync_host_files). The marker
# names that list for those updates, and the record of what was laid down is
# how one tells the image's files from a file the integrator changed.
HOST_FILES_DIR=/etc/openavc-host-files
mkdir -p "$HOST_FILES_DIR"
echo pi_image > "$HOST_FILES_DIR/set"
(
    # shellcheck disable=SC2034  # read by the apply library
    LOG_TAG="pi-image"
    # shellcheck disable=SC2034
    HOST_RECORD="$HOST_FILES_DIR/laid-down"
    # shellcheck disable=SC2034
    HOST_KEPT="$HOST_FILES_DIR/kept"
    # shellcheck source=SCRIPTDIR/../../../apply-lib.sh
    . /opt/openavc/installer/apply-lib.sh
    refresh_host_files pi_image /opt/openavc/installer/host-files /opt/openavc/installer/host-files install
)

# --- Enable services ---

# Defensive: even with DISABLE_FIRST_BOOT_USER_RENAME=1, the userconf-pi
# package is still installed by export-image/01-user-rename/00-packages,
# so the userconfig.service unit file remains on disk (just not enabled).
# Disable it explicitly in case a future package update or postinst
# enables it. See pi-gen issue #913.
systemctl disable userconfig.service 2>/dev/null || true

systemctl enable openavc.service
# Note: openavc-panel.service is NOT enabled. The kiosk is launched from
# the labwc autostart instead, which runs inside the graphical session
# and has proper access to the Wayland display.
systemctl enable openavc-firstboot.service
systemctl enable avahi-daemon.service
# Boot info display: prints the device IP + access URLs on the HDMI console
# so a headless unit can be commissioned without a keyboard or mDNS. The unit
# is installed by the 01-install stage but does nothing until it is enabled.
systemctl enable openavc-info.service
# Watcher for privileged actions (OS password sync, SSH toggle, reboot).
systemctl enable openavc-privileged.path

# Create first-boot marker
touch "$DATA_DIR/.firstboot"

# --- Auto-login for kiosk display ---

# Configure auto-login so the desktop session starts without interaction.
# This is required for the kiosk display to work (Chromium needs a
# graphical session). If no display is connected, the desktop session
# starts but has no visible output. The server runs regardless.

# Raspberry Pi OS uses lightdm for display management
LIGHTDM_CONF="/etc/lightdm/lightdm.conf"
if [ -f "$LIGHTDM_CONF" ]; then
    # Set auto-login user — handles both commented and uncommented lines
    # (Pi OS may already have autologin-user=rpi-first-boot-wizard set)
    if grep -q "^autologin-user=" "$LIGHTDM_CONF"; then
        sed -i "s/^autologin-user=.*/autologin-user=$OPENAVC_USER/" "$LIGHTDM_CONF"
    elif grep -q "^#autologin-user=" "$LIGHTDM_CONF"; then
        sed -i "s/^#autologin-user=.*/autologin-user=$OPENAVC_USER/" "$LIGHTDM_CONF"
    else
        sed -i "/^\[Seat:\*\]/a autologin-user=$OPENAVC_USER" "$LIGHTDM_CONF"
    fi
fi

# Also configure via raspi-config nonint (belt and suspenders)
if command -v raspi-config &> /dev/null; then
    raspi-config nonint do_boot_behaviour B4 2>/dev/null || true
fi

# --- Kiosk display integration ---

# --- labwc display configuration ---
#
# RPi OS runs labwc via labwc-pi which passes -m (merge-config), so both
# the system autostart (/etc/xdg/labwc/autostart) and user autostart run.
# We must strip the desktop shell from the system autostart, otherwise
# pcmanfm (wallpaper + icons) and wf-panel-pi (taskbar) appear before
# Chromium loads, and users can interact with them.

# The system autostart, replaced, keeps only the display detection; the
# user's starts the OpenAVC display (panel or info screen); the user's rc.xml
# turns off touch mouse emulation for native swipe scrolling, removes
# Chromium's window decorations and forces fullscreen on first map (a
# workaround for a labwc/Chromium race, labwc issue #1994). All three are laid
# down above: installer/host-files/pi/labwc-*.
LABWC_DIR="/home/$OPENAVC_USER/.config/labwc"

# --- Screen blanking and the SSH banner ---
#
# DPMS never turns the display off (installer/host-files/pi/10-no-blanking.conf)
# and an SSH login shows the access URLs (installer/host-files/pi/motd), both
# laid down above.

# --- Build verification ---
#
# Hard-check the final image state. If any of these fail, abort the build
# rather than producing an image that boots into the wrong user / blank
# desktop. Every check here corresponds to a real failure mode we have
# previously shipped.
echo "=== OpenAVC pi-image build verification ==="
errors=0

if ! id "$OPENAVC_USER" >/dev/null 2>&1; then
    echo "FATAL: $OPENAVC_USER user does not exist"
    errors=$((errors + 1))
fi

if id rpi-first-boot-wizard >/dev/null 2>&1; then
    echo "FATAL: rpi-first-boot-wizard user still exists (userconf-pi purge incomplete)"
    errors=$((errors + 1))
fi

if [ -f "$LIGHTDM_CONF" ]; then
    if ! grep -q "^autologin-user=$OPENAVC_USER\$" "$LIGHTDM_CONF"; then
        echo "FATAL: lightdm autologin-user is not '$OPENAVC_USER':"
        grep -i autologin "$LIGHTDM_CONF" || echo "  (no autologin-user line found)"
        errors=$((errors + 1))
    fi
else
    echo "FATAL: $LIGHTDM_CONF does not exist"
    errors=$((errors + 1))
fi

state=$(systemctl is-enabled userconfig.service 2>&1 || true)
case "$state" in
    masked|disabled|not-found) ;;
    *)
        echo "FATAL: userconfig.service is in unexpected state: $state"
        errors=$((errors + 1))
        ;;
esac

if [ -e /etc/xdg/autostart/piwiz.desktop ]; then
    echo "FATAL: piwiz.desktop autostart still present"
    errors=$((errors + 1))
fi

# The server's first start puts the starter project in place, from the copy
# inside its own package. None found means the image would boot on an empty
# Recovery Project.
if ! runuser -u "$OPENAVC_USER" -- sh -c 'cd /opt/openavc && OPENAVC_DATA_DIR=/var/lib/openavc OPENAVC_LOG_DIR=/var/log/openavc ./venv/bin/python -c "import sys; from openavc.system_config import get_seed_project_path; sys.exit(get_seed_project_path() is None)"'; then
    echo "FATAL: the server finds no starter project in /opt/openavc"
    errors=$((errors + 1))
fi

# The service runs /opt/openavc/venv/bin/python -m openavc.main as the openavc
# user. Prove that interpreter can import the server and its dependencies —
# an install that landed anywhere but this venv (or not at all) would ship an
# image whose service crash-loops on import at first boot. Run as the service
# user with the service's env so path resolution matches the real unit and
# anything the import touches stays user-owned.
if ! runuser -u "$OPENAVC_USER" -- sh -c 'cd /opt/openavc && OPENAVC_DATA_DIR=/var/lib/openavc OPENAVC_LOG_DIR=/var/log/openavc ./venv/bin/python -c "import openavc.main"'; then
    echo "FATAL: venv python cannot import openavc.main (dependencies missing from /opt/openavc/venv?)"
    errors=$((errors + 1))
fi

if [ ! -f "$LABWC_DIR/autostart" ]; then
    echo "FATAL: openavc labwc autostart missing at $LABWC_DIR/autostart"
    errors=$((errors + 1))
fi

# The boot info display ships as a unit file but only runs if enabled; a unit
# left disabled means a headless first boot shows no IP/access URLs.
info_state=$(systemctl is-enabled openavc-info.service 2>&1 || true)
if [ "$info_state" != "enabled" ]; then
    echo "FATAL: openavc-info.service is not enabled: $info_state (boot info banner would not appear)"
    errors=$((errors + 1))
fi

# C10: the published OS login must be gone, the privileged helper must be in
# place and root-owned, and SSH must not ship enabled.
acct_status=$(passwd -S "$OPENAVC_USER" 2>/dev/null | awk '{print $2}')
if [ "$acct_status" != "L" ]; then
    echo "FATAL: $OPENAVC_USER account is not locked (status='$acct_status'; published password would ship)"
    errors=$((errors + 1))
fi

if [ ! -x /usr/local/sbin/openavc-privileged-helper.sh ]; then
    echo "FATAL: privileged helper missing or not executable"
    errors=$((errors + 1))
else
    helper_owner=$(stat -c '%U' /usr/local/sbin/openavc-privileged-helper.sh 2>/dev/null || echo '?')
    if [ "$helper_owner" != "root" ]; then
        echo "FATAL: privileged helper not owned by root (owner='$helper_owner' could let the server escalate)"
        errors=$((errors + 1))
    fi
fi

priv_state=$(systemctl is-enabled openavc-privileged.path 2>&1 || true)
if [ "$priv_state" != "enabled" ]; then
    echo "FATAL: openavc-privileged.path is not enabled: $priv_state"
    errors=$((errors + 1))
fi

for unit in ssh ssh.socket; do
    if [ "$(systemctl is-enabled "$unit" 2>&1 || true)" = "enabled" ]; then
        echo "FATAL: $unit is unexpectedly enabled (SSH must ship off)"
        errors=$((errors + 1))
    fi
done

# Every file the manifest lists for the image is in place and recorded as laid
# down, and the marker names the list, or the first update would read them as
# files the integrator changed and keep them.
if [ "$(cat "$HOST_FILES_DIR/set" 2>/dev/null)" != pi_image ]; then
    echo "FATAL: $HOST_FILES_DIR/set does not name the pi_image list"
    errors=$((errors + 1))
fi
while read -r entry_set _ owner _ _ _ path; do
    [ "$entry_set" = pi_image ] || continue
    if [ ! -f "$path" ]; then
        echo "FATAL: $path, which the manifest lists, was not laid down"
        errors=$((errors + 1))
    elif ! grep -q " $path\$" "$HOST_FILES_DIR/laid-down" 2>/dev/null; then
        echo "FATAL: $path is not in $HOST_FILES_DIR/laid-down"
        errors=$((errors + 1))
    elif [ "$(stat -c '%U:%G' "$path")" != "$owner" ]; then
        echo "FATAL: $path is owned by $(stat -c '%U:%G' "$path"), not $owner"
        errors=$((errors + 1))
    fi
done < /opt/openavc/installer/host-files/manifest

if [ "$errors" -gt 0 ]; then
    echo "Pi-image build aborted: $errors verification error(s) above"
    exit 1
fi

echo "Pi-image build verification: OK"
echo "OpenAVC Pi image configuration complete."
