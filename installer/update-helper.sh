#!/bin/bash
# OpenAVC Update Helper
#
# Runs before the openavc service starts via ExecStartPre=-+
# Checks for pending update or rollback instructions and applies them.
#
# - The "+" prefix runs this script as root, bypassing ProtectSystem=strict
# - The "-" prefix ensures non-zero exit doesn't block service startup
# - The unit's Environment= lines (a drop-in's included) reach this script as
#   they reach the server, so OPENAVC_FIRMWARE_HOST set that way is seen
#   below. The data directory is still passed as an argument, since a
#   supervisor other than the stock unit may run this with no environment.
#
# MUST exit 0 always. Non-zero exit from ExecStartPre permanently stops the
# service (Restart=always does NOT retry ExecStartPre failures).


# Firmware ownership must be checked before any update marker is consumed.
# The explicit argument covers supervisors that do not pass the server environment.
# A firmware host is the server's (openavc/updater/host.py): the variable set to
# anything, or anything at the default path, even a file it cannot read or a
# broken link. tests/test_firmware_host_parity.py holds this check to it.
FIRMWARE_HOST="${3:-${OPENAVC_FIRMWARE_HOST:-/etc/openavc-firmware-host.json}}"
if [ "${3+x}" = x ] || [ "${OPENAVC_FIRMWARE_HOST+x}" = x ] || [ -e "$FIRMWARE_HOST" ] || [ -L "$FIRMWARE_HOST" ]; then
    echo "OpenAVC updates are managed through the product's firmware update settings."
    exit 0
fi

DATA_DIR="${1:-/var/lib/openavc}"
APP_DIR="${2:-/opt/openavc}"
UPDATE_FILE="$DATA_DIR/apply-update.json"
ROLLBACK_FILE="$DATA_DIR/apply-rollback"
LOG_TAG="update-helper"
PYTHON="${PYTHON:-/usr/bin/python3}"

# How an update is applied (the release staged and checked, the swap, the copy
# kept to roll back to) and what becomes of the server's instructions (a
# rollback wins over an update; an update that could not apply now is set
# aside and retried, defer_update) are the apply library's, read from the same
# install as this script: installer/ beside it once installed, the script's
# own folder in the source tree. An install without it applies no update and
# says so; it still rolls back.
case "${BASH_SOURCE[0]}" in
    */*) HELPER_DIR="${BASH_SOURCE[0]%/*}" ;;
    *) HELPER_DIR=. ;;
esac
APPLY_LIB=""
for candidate in "$HELPER_DIR/installer/apply-lib.sh" "$HELPER_DIR/apply-lib.sh"; do
    # shellcheck source-path=SCRIPTDIR source=apply-lib.sh
    if [ -f "$candidate" ] && . "$candidate"; then
        APPLY_LIB="$candidate"
        break
    fi
done

# The folders inside $APP_DIR that no release ships and every swap carries into
# the new release: the apply library's list for a Linux install, the same one a
# re-run of install.sh carries (LINUX_KEPT_DIRS says what each is for).
# shellcheck disable=SC2034  # read by the apply library
PRESERVE_DIRS=(${LINUX_KEPT_DIRS[@]+"${LINUX_KEPT_DIRS[@]}"})

# The subset of PRESERVE_DIRS that systemd may bind-mount via ReadWritePaths
# under ProtectSystem=strict (the legacy pre-data_dir repo locations). A bind
# mount turns them into mountpoints, so the mv/rm of the atomic swap below
# fails with EBUSY ("Device or resource busy"). prepare_legacy_repos() detaches
# the mount and drops the dir once it's drained so it never reappears as an
# EBUSY source. venv is never a mountpoint and is always preserved.
LEGACY_REPO_DIRS=(driver_repo plugin_repo)

# Whether $1 holds an OpenAVC code tree: its pyproject.toml and the package,
# under either name (is_app_dir_valid says why). What the apply library asks of
# a staged release before anything that runs is moved.
is_code_tree_valid() {
    [ -f "$1/pyproject.toml" ] && { [ -d "$1/openavc" ] || [ -d "$1/server" ]; }
}

# What the apply library asks of the staged release at $1: a code tree, given
# this script and the firewall sync helper where the unit's ExecStartPre lines
# run them, from the copies the release ships in installer/. Before the swap, so
# a start after an update that was cut off always has the helper to put it right.
place_helpers_and_check() {
    local name
    is_code_tree_valid "$1" || return 1
    for name in update-helper.sh firewall-sync.sh; do
        [ -f "$1/installer/$name" ] || continue
        cp "$1/installer/$name" "$1/$name" && chmod 755 "$1/$name"
    done
    return 0
}

# Sanity-check that a candidate install directory has the minimum set of
# files needed to actually start the service. Used before promoting
# $APP_DIR.previous on rollback so a partial cp -a (interrupted, disk
# full, OOM kill) cannot be promoted into the live slot and crash the
# service on the next start with no working install to fall back to (A61).
# The venv interpreter is executed, not merely checked for existence: an OS
# Python minor upgrade (apt 3.11 -> 3.12) can leave venv/bin/python3 as a
# dangling symlink that passes a file test but can't run, so a snapshot with
# such a venv must not be treated as a valid rollback target.
#
# The package directory is accepted under EITHER name, and that is deliberate:
# the only caller checks $APP_DIR.previous, which is by definition the install
# we are rolling BACK to, so during the openavc/ rename upgrade it is a
# pre-rename tree carrying server/ rather than openavc/. Requiring the new name
# here made every rollback off the rename release refuse with "appears corrupt"
# -- stranding the box on precisely the version it was trying to escape, and
# killing the automatic rollback that arms when the new version fails to start.
# A snapshot is a snapshot of whatever shipped; it does not adopt the running
# version's layout.
is_app_dir_valid() {
    local dir="$1"
    is_code_tree_valid "$dir" && \
    [ -f "$dir/venv/bin/python3" ] && \
    venv_runs "$dir"
}

# Run COMMAND of the Python environment in the install at DIR, as the account
# that owns it: the service's, which can change what is in it. Without the
# apply library (a release that shipped without it) only a rollback is left,
# and it runs the check as before.
in_venv() {
    local dir="$1" command="$2"
    shift 2
    if [ -n "$APPLY_LIB" ]; then
        as_owner_of "$dir/venv" "$dir/venv/bin/$command" "$@"
    else
        "$dir/venv/bin/$command" "$@"
    fi
}

# Whether the Python environment in the install at DIR starts.
venv_runs() {
    in_venv "$1" python3 -c 'import sys' >/dev/null 2>&1
}

# Have the install still in place put the saved logins back into the project
# file at $1 (the apply library's put_logins_back). As the account that owns
# the data folder, which is the server's, so the files stay that account's.
# The data folder is named because a supervisor other than the stock unit may
# run this with no environment.
run_put_back() {
    (cd "$APP_DIR" && as_owner_of "$DATA_DIR" env OPENAVC_DATA_DIR="$DATA_DIR" PYTHONDONTWRITEBYTECODE=1 \
        "$APP_DIR/venv/bin/python3" -m openavc.main --put-back-logins "$1")
}

# True if $1 is a mount point. Reads /proc/self/mountinfo (always present under
# systemd) rather than the `mountpoint` binary, which minimal images may lack.
# Field 5 of each mountinfo line is the mount point path.
is_mountpoint() {
    awk -v t="$1" '$5 == t { found = 1 } END { exit !found }' \
        /proc/self/mountinfo 2>/dev/null
}

# Detach any self-bind-mount on the legacy repo dirs and remove them if drained,
# so the atomic swap below can mv/rm $APP_DIR without hitting EBUSY on a
# mountpoint. systemd implements ReadWritePaths by bind-mounting each path onto
# itself inside the unit's mount namespace; renaming or removing a mountpoint
# fails with EBUSY. The umount is namespace-local (root via the unit's `+`
# ExecStartPre) and does not affect the host or the next start — the `-` prefix
# on the ReadWritePaths entries means a missing dir is simply skipped. Safe
# no-op on fresh installs (dirs absent) and on unmounted dirs.
prepare_legacy_repos() {
    local dir sub
    for sub in "${LEGACY_REPO_DIRS[@]}"; do
        dir="$APP_DIR/$sub"
        [ -d "$dir" ] || continue
        if is_mountpoint "$dir"; then
            umount "$dir" 2>/dev/null || umount -l "$dir" 2>/dev/null || \
                echo "$LOG_TAG: could not detach bind mount on $dir"
        fi
        # Empty means a prior migrate_legacy_repos already drained it into
        # $DATA_DIR — remove it for good so it stops recurring as an EBUSY
        # source and the install reaches the no-bind-mount end state. Non-empty
        # dirs are left for the runtime migration to drain and are carried
        # across the swap by the PRESERVE_DIRS loop.
        if [ -d "$dir" ] && [ -z "$(ls -A "$dir" 2>/dev/null)" ]; then
            rmdir "$dir" 2>/dev/null && echo "$LOG_TAG: removed drained legacy $sub"
        fi
    done
}

# Abort an in-progress update and put back the install that was running, which
# the swap kept as $APP_DIR.previous. Called when the freshly-installed tree
# can't be made startable (the venv interpreter can't be recreated, or the
# dependency sync fails), so
# the service never comes up live on a broken venv. Both callers hand the
# instruction to defer_update afterwards, so the attempt is retried on the next
# start rather than thrown away; what this function leaves behind is exactly the
# install that was running before the attempt.
recover_from_snapshot() {
    local prev="$APP_DIR.previous"
    if [ ! -d "$prev" ]; then
        echo "$LOG_TAG: no snapshot at $prev to recover from; manual intervention required"
        return 1
    fi
    echo "$LOG_TAG: restoring previous install from $prev (update aborted)"
    if apply_put_back "$APP_DIR"; then
        chown -R openavc:openavc "$APP_DIR" 2>/dev/null || true
        harden_privileged_paths
        echo "$LOG_TAG: in-place rollback complete; staying on the previous version"
    else
        echo "$LOG_TAG: in-place rollback FAILED; manual intervention required"
    fi
}

# Verify an update artifact's detached signature against the root-owned set of
# trusted public keys shipped in the CURRENTLY-INSTALLED release
# ($APP_DIR/installer/trusted-keys/*.pem). This is the authoritative integrity
# gate for the privilege boundary: anything running as the openavc
# service user can write apply-update.json pointing at its own tarball and
# trigger a restart, but it cannot forge a signature over that tarball, and it
# cannot replace the root-owned trusted keys — so root never extracts an
# attacker-supplied artifact.
#
# openssl is the verifier because the helper runs before/around the venv swap
# and must not depend on the venv it is replacing; openssl is present on every
# supported Linux and works on 1.1.1 + 3.x.
#
# Trust state:
#   - no trusted-keys dir / no *.pem  -> release signing NOT YET ARMED: warn and
#     allow, so this code can ship before the production key exists without
#     bricking every update. An attacker can't create the root-owned key dir to
#     force this state.
#   - keys present                    -> ENFORCED fail-closed: "${artifact}.sig"
#     must verify against at least one key, else refuse.
verify_artifact_signature() {
    local artifact="$1"
    local keys_dir="$APP_DIR/installer/trusted-keys"
    local sig="${artifact}.sig"

    local keys=()
    if [ -d "$keys_dir" ]; then
        local k
        for k in "$keys_dir"/*.pem; do
            [ -f "$k" ] && keys+=("$k")
        done
    fi

    if [ "${#keys[@]}" -eq 0 ]; then
        echo "$LOG_TAG: no trusted signing keys in $keys_dir — release signing not yet armed, skipping signature check"
        return 0
    fi

    if ! command -v openssl >/dev/null 2>&1; then
        echo "$LOG_TAG: openssl not found but signing is armed — refusing update (cannot verify integrity)"
        return 1
    fi

    if [ ! -f "$sig" ]; then
        echo "$LOG_TAG: signature $sig missing — refusing unverified update"
        return 1
    fi

    local key
    for key in "${keys[@]}"; do
        if openssl dgst -sha256 -verify "$key" -signature "$sig" "$artifact" >/dev/null 2>&1; then
            echo "$LOG_TAG: signature verified against $(basename "$key")"
            return 0
        fi
    done
    echo "$LOG_TAG: signature did not verify against any trusted key — refusing update"
    return 1
}

# Defense-in-depth for the trust root: keep the root-executed scripts and the
# signing-key store root-owned and unreachable-for-write by the service user, so
# the signature gate above never depends on the service user being unable to swap in
# its own key or rewrite the helper root runs, or the apply library
# (installer/apply-lib.sh) it reads. On Linux this is already enforced
# at runtime by the unit's ProtectSystem=strict (/opt/openavc is read-only to
# the service); asserting ownership too covers non-strict deployments and any
# future unit change. Owning a parent directory is enough to rename/replace a
# root-owned child, so $APP_DIR and installer/ are rooted as well — venv/openavc
# and the rest stay openavc-owned.
harden_privileged_paths() {
    local keys_dir="$APP_DIR/installer/trusted-keys"
    [ -d "$keys_dir" ] || return 0
    chown root:root "$APP_DIR" 2>/dev/null || true
    chown -R root:root "$APP_DIR/installer" 2>/dev/null || true
    chown root:root "$APP_DIR/update-helper.sh" "$APP_DIR/firewall-sync.sh" 2>/dev/null || true
    chmod 755 "$APP_DIR" "$APP_DIR/installer" "$keys_dir" 2>/dev/null || true
    # The Pi image's launchers: root runs the boot-info and first-boot ones at
    # boot, and the screen's runs in the desktop session, which is the service
    # account's, so none may be that account's to rewrite.
    if [ -d "$APP_DIR/scripts" ]; then
        chown -R root:root "$APP_DIR/scripts" 2>/dev/null || true
        chmod -R go-w "$APP_DIR/scripts" 2>/dev/null || true
    fi
    chmod 644 "$keys_dir"/*.pem 2>/dev/null || true
}

# Copy ARTIFACT and its signature to a folder only root can change and name the
# copy in $APPLY_FROM. The signature is checked on this copy and this copy is
# what is unpacked: the file the server downloaded is the service account's,
# which could replace it between the two.
take_artifact() {
    local folder="$APP_DIR.artifact" name="${1##*/}"
    rm -rf "$folder"
    # The umask closes it from the moment it exists; the chmod is for a parent
    # whose default ACL overrides the umask. Not mkdir -m, which fails outright
    # where the mode cannot be changed (Git Bash, where the tests run it too).
    (umask 077 && mkdir "$folder") || return 1
    chmod 700 "$folder" 2>/dev/null || true
    cp "$1" "$folder/$name" || return 1
    if [ -f "$1.sig" ]; then
        cp "$1.sig" "$folder/$name.sig" || return 1
    fi
    APPLY_FROM="$folder/$name"
}

handle_update() {
    apply_staged_update
    rm -rf "$APP_DIR.artifact"
    # Re-exec the freshly-installed helper so any newer post-update
    # logic it carries — notably sync_unit below — runs in THIS update cycle
    # instead of one update later. UPDATE_FILE is already gone, so the re-exec'd
    # helper skips handle_update and proceeds straight to sync_unit. The env
    # guard prevents an exec loop. (A box still on a pre-this-change helper has
    # no re-exec, so its unit sync lands on the next start after the update —
    # the irreducible one-update bootstrap lag.)
    if [ "$UPDATE_APPLIED" = 1 ] && [ -z "${OPENAVC_HELPER_REEXEC:-}" ] && [ -x "$APP_DIR/update-helper.sh" ]; then
        export OPENAVC_HELPER_REEXEC=1
        echo "$LOG_TAG: re-exec'ing updated helper to finish post-update steps"
        exec "$APP_DIR/update-helper.sh" "$DATA_DIR" "$APP_DIR"
    fi
}

# Set by apply_staged_update once the release is live and its steps are done.
UPDATE_APPLIED=0

apply_staged_update() {
    read_instruction

    # If python3 isn't available or JSON is malformed, skip the update
    if [ -z "$ARTIFACT" ]; then
        echo "$LOG_TAG: failed to parse $UPDATE_FILE (python3 missing or JSON malformed), skipping"
        rm -f "$UPDATE_FILE"
        return
    fi

    if [ ! -f "$ARTIFACT" ]; then
        echo "$LOG_TAG: artifact not found: $ARTIFACT, skipping"
        rm -f "$UPDATE_FILE"
        return
    fi

    if ! take_artifact "$ARTIFACT"; then
        echo "$LOG_TAG: could not copy $ARTIFACT beside the install; the update was not applied"
        defer_update "could not copy the release beside the install"
        return
    fi

    # Integrity gate: verify the artifact's signature before doing ANY
    # work with it (extract/swap). Fail-closed once signing is armed.
    if ! verify_artifact_signature "$APPLY_FROM"; then
        echo "$LOG_TAG: artifact failed signature verification, skipping update"
        rm -f "$UPDATE_FILE"
        return
    fi

    echo "$LOG_TAG: applying update to v$TO_VER from $ARTIFACT"

    # Detach/clean up the legacy repo bind mounts before the swap so its
    # renames don't fail with EBUSY on a mountpoint.
    prepare_legacy_repos

    # For an earlier release, the saved logins first, while the install that
    # can put them back is the one in place.
    put_logins_back run_put_back

    # 1-5. Unpack the release into $APP_DIR.new and check it, carry the
    #    PRESERVE_DIRS into it, keep the running install as $APP_DIR.previous
    #    and swap (installer/apply-lib.sh has the order, what each failure
    #    leaves, and whether the instruction is dropped or set aside to retry).
    #    The release's own copy of this script and of the firewall sync helper
    #    are placed in it before the swap (place_helpers_and_check).
    apply_update "$APP_DIR" "" place_helpers_and_check || return

    # The swap moved $APP_DIR aside, so this shell's working directory (the
    # unit's WorkingDirectory=$APP_DIR) is now $APP_DIR.previous. Move to / so
    # nothing below runs inside the copy kept to roll back to.
    cd / 2>/dev/null || true

    # 6. Make the venv functional, then sync dependencies against the new
    #    release's requirements.txt.
    #
    #    The carried-across venv came from the old release. An OS Python minor bump
    #    (apt moves 3.11 -> 3.12) can leave its interpreter dangling, or
    #    repointed at a minor whose site-packages it lacks — either way the
    #    next start runs a non-functional install. Test the interpreter; if it
    #    can't run, recreate the venv with the current system python3 (needs
    #    python3-venv, shipped by install.sh and the Pi image). A recreated venv
    #    is empty, so the pip sync below repopulates it.
    if [ -d "$APP_DIR/venv" ] && ! venv_runs "$APP_DIR"; then
        echo "$LOG_TAG: venv interpreter is non-functional (likely an OS python minor bump) — recreating"
        rm -rf "$APP_DIR/venv"
        if ! "$PYTHON" -m venv "$APP_DIR/venv"; then
            echo "$LOG_TAG: failed to recreate venv (is python3-venv installed?); aborting update"
            recover_from_snapshot
            defer_update "could not rebuild the Python environment"
            return
        fi
        chown -R openavc:openavc "$APP_DIR/venv" 2>/dev/null || true
    fi

    #    A failed dependency sync must NOT be reported as success: going live on
    #    a venv missing its packages crash-loops the service on ImportError with
    #    no rollback armed. Keep pip's stderr in the journal, check its real exit
    #    status, and on failure abort the update — rolling back in place to the
    #    snapshot so the service comes up on the previous working version.
    #    --no-cache-dir: a cache would rarely help, since an update downloads
    #    only requirements whose version changed and a venv rebuilt for a new
    #    Python minor needs that minor's wheels, and the service account's home
    #    is the install, which it cannot write.
    if [ -x "$APP_DIR/venv/bin/pip" ] && [ -f "$APP_DIR/requirements.txt" ]; then
        echo "$LOG_TAG: syncing venv dependencies"
        if ! in_venv "$APP_DIR" pip install -r "$APP_DIR/requirements.txt" --quiet --no-cache-dir; then
            echo "$LOG_TAG: venv dependency sync failed; aborting update and rolling back in place"
            recover_from_snapshot
            defer_update "could not download the release's dependencies"
            return
        fi
    fi

    # Ensure correct ownership (service runs as openavc user)
    chown -R openavc:openavc "$APP_DIR" 2>/dev/null || true
    # Re-assert root ownership on the trust root + root-executed scripts.
    harden_privileged_paths

    apply_finished "$APP_DIR"
    echo "$LOG_TAG: update to v$TO_VER applied successfully"
    UPDATE_APPLIED=1
}

handle_rollback() {
    PREVIOUS="$APP_DIR.previous"
    if [ ! -d "$PREVIOUS" ]; then
        echo "$LOG_TAG: no previous version at $PREVIOUS, cannot rollback"
        rm -f "$ROLLBACK_FILE"
        return
    fi

    # Integrity check (A61): a partial cp -a (interrupted, disk full, OOM
    # kill during a prior update) can leave $PREVIOUS as a directory that
    # exists but lacks key files. Promoting it would crash the service on
    # the next start and leave no working install at all.
    if ! is_app_dir_valid "$PREVIOUS"; then
        echo "$LOG_TAG: $PREVIOUS appears corrupt (missing key files), refusing rollback"
        rm -f "$ROLLBACK_FILE"
        return
    fi

    echo "$LOG_TAG: rolling back to previous version"
    if [ -n "$APPLY_LIB" ]; then
        read_put_back "$ROLLBACK_FILE"
        put_logins_back run_put_back
    fi

    FAILED="$APP_DIR.failed"
    rm -rf "$FAILED"
    if ! mv "$APP_DIR" "$FAILED"; then
        echo "$LOG_TAG: failed to move current install aside, skipping rollback"
        rm -f "$ROLLBACK_FILE"
        return
    fi

    if ! mv "$PREVIOUS" "$APP_DIR"; then
        echo "$LOG_TAG: failed to restore previous version, attempting recovery"
        # Try to put the failed version back so we have something
        mv "$FAILED" "$APP_DIR" 2>/dev/null || true
        rm -f "$ROLLBACK_FILE"
        return
    fi

    rm -rf "$FAILED"
    chown -R openavc:openavc "$APP_DIR" 2>/dev/null || true
    harden_privileged_paths
    rm -f "$ROLLBACK_FILE"
    echo "$LOG_TAG: rollback complete"
}

# Keep the active systemd unit in sync with the one shipped in the release.
# The in-app update swaps $APP_DIR but never rewrites
# /etc/systemd/system/openavc.service, so unit changes (hardening, env vars, the
# AmbientCapabilities=CAP_NET_RAW that discovery's ping sweep needs) otherwise
# never deploy via update — only via an install.sh re-run. Idempotent: acts only
# when the effective desired unit differs from the active one, so it's a cheap
# no-op on every normal start and self-heals a stale unit after a reboot.
#
# A daemon-reload during ExecStartPre does NOT re-apply to the already-parsed
# current job, so a changed unit is activated by a deferred one-shot restart.
# The delay is deliberate and must stay comfortably longer than a normal
# engine start: an update is confirmed when the engine finishes starting
# (openavc/main._initialize_engine -> updater.rollback.confirm_startup), and a
# restart landing before that leaves the pending-update marker on disk, so the
# next start counts as a second failed startup and rolls back a perfectly good
# update.
sync_unit() {
    local src="$APP_DIR/installer/openavc.service"
    local dst="/etc/systemd/system/openavc.service"
    [ -f "$src" ] || return 0
    [ -n "$APPLY_LIB" ] || return 0
    command -v systemctl >/dev/null 2>&1 || return 0

    # The unit this host should run: the shipped one, made for the host by the
    # apply library, as install.sh writes it, so the comparison below finds
    # nothing to change after a reinstall on a host without CAP_NET_RAW.
    local desired
    desired=$(mktemp 2>/dev/null) || return 0
    if ! host_unit "$src" "$desired" 2>/dev/null; then
        rm -f "$desired"
        return 0
    fi

    if [ -f "$dst" ] && cmp -s "$desired" "$dst"; then
        rm -f "$desired"
        return 0  # already in sync — nothing to do
    fi

    # On disk whole before it takes the name: a unit a power cut left empty
    # would keep the service from starting at all, this helper with it.
    echo "$LOG_TAG: systemd unit changed — refreshing $dst"
    if ! { cp "$desired" "$dst.new" && chmod 644 "$dst.new" && sync && mv -f "$dst.new" "$dst"; } 2>/dev/null; then
        echo "$LOG_TAG: failed to write $dst (service continues on the old unit)"
        rm -f "$desired" "$dst.new"
        return 0
    fi
    rm -f "$desired"
    systemctl daemon-reload 2>/dev/null || true

    # Activate the new unit with a deferred restart (see above). If the
    # timer is lost before it fires (e.g. a reboot first), the next start's
    # sync_unit re-detects the diff and reschedules, so the unit still converges.
    if command -v systemd-run >/dev/null 2>&1; then
        if systemd-run --on-active=90 --timer-property=AccuracySec=1s \
                systemctl restart openavc.service >/dev/null 2>&1; then
            echo "$LOG_TAG: scheduled service restart (~90s) to apply the new unit"
        else
            echo "$LOG_TAG: could not schedule unit-refresh restart; new unit applies on next restart"
        fi
    else
        echo "$LOG_TAG: systemd-run unavailable; new unit applies on next restart"
    fi
}

# Keep the privileged action helper in sync with the one shipped in the release.
#
# It lives in /usr/local/sbin (root-only, outside the server-writable tree) and
# is installed by the Pi appliance image — so before this, the only way a change
# to it reached a running appliance was a reflash. That mattered the moment the
# admin password stopped being stored in cleartext: the old copy reads
# auth.programmer_password out of system.json to run chpasswd, which now yields
# a hash, and it would set the OS account password to that literal string.
#
# Refreshes only when the destination already exists. Its presence is what says
# "this is an appliance with the privileged path unit"; a generic Linux box
# never had one and does not get one from an update. Same idempotent
# compare-then-copy shape as sync_unit, minus the restart — the helper is
# oneshot, so the next request picks up the new file with nothing to reload.
sync_privileged_helper() {
    local src="$APP_DIR/installer/openavc-privileged-helper.sh"
    local dst="/usr/local/sbin/openavc-privileged-helper.sh"
    [ -f "$src" ] || return 0
    [ -f "$dst" ] || return 0
    cmp -s "$src" "$dst" && return 0

    echo "$LOG_TAG: privileged helper changed — refreshing $dst"
    if ! cp "$src" "$dst" 2>/dev/null; then
        echo "$LOG_TAG: failed to write $dst (appliance keeps the previous helper)"
        return 0
    fi
    chown root:root "$dst" 2>/dev/null || true
    chmod 755 "$dst" 2>/dev/null || true
}

# A forgotten Programmer password on a Pi: a file named openavc-reset-password
# (or openavc-reset-password.txt, what Notepad saves) on the SD card's boot
# partition, the one any computer can open, becomes the data-folder request the
# server applies when it starts (RESET_REQUEST_NAMES in openavc/api/auth.py).
# Here rather than in the server because removing it from the boot partition
# takes root. The boot file is removed only once the request is written, so a
# failed write leaves it for the next start. Absent everywhere but a Pi that
# was asked, so on every other box this is a handful of failed file tests.
# OPENAVC_BOOT_DIRS exists for the tests; systemd passes no environment here.
take_boot_reset_request() {
    local dir name found=()
    for dir in ${OPENAVC_BOOT_DIRS:-/boot/firmware /boot}; do
        for name in openavc-reset-password openavc-reset-password.txt; do
            [ -f "$dir/$name" ] && found+=("$dir/$name")
        done
    done
    [ "${#found[@]}" -gt 0 ] || return 0
    if [ -n "$APPLY_LIB" ] && [ -d "$DATA_DIR" ] &&
        as_owner_of "$DATA_DIR" touch "$DATA_DIR/reset-programmer-password" 2>/dev/null; then
        rm -f "${found[@]}" 2>/dev/null || true
        echo "$LOG_TAG: ${found[0]} found; the Programmer login will be reset"
    else
        echo "$LOG_TAG: ${found[0]} found, but $DATA_DIR could not take the reset request"
    fi
    return 0
}

take_boot_reset_request || true

# What this install laid down outside its code tree (installer/host-files/
# manifest: the Pi image's launchers, units and rules), brought to the release
# it runs by the apply library's keep rule (refresh_host_files): a file someone
# changed stays, with the release's saved beside it as <name>.new. Run at every
# start, as sync_unit is, so a start after an update or a rollback, or one the
# last attempt did not finish, converges; a file already current costs a hash.
# The record of what was laid down, the note of what was kept (which the
# Updates page reads) and the marker naming the install's list are under
# /etc/openavc-host-files, root's, outside the tree a swap replaces.
# OPENAVC_HOST_ROOT exists for the tests; systemd passes no environment here.
HOST_ROOT="${OPENAVC_HOST_ROOT:-}"
HOST_FILES_DIR="$HOST_ROOT/etc/openavc-host-files"

# The manifest's list this install lays down: the one its marker names, else
# the deployment marker's (appliance hardware), else the Raspberry Pi image's
# where the image's first-boot unit is (an image flashed before it wrote a
# marker, which this then writes), else a Linux install's.
host_file_set() {
    local named=""
    if [ -f "$HOST_FILES_DIR/set" ]; then
        read -r named < "$HOST_FILES_DIR/set"
    elif [ -f "$HOST_ROOT/etc/openavc-deployment" ]; then
        read -r named < "$HOST_ROOT/etc/openavc-deployment"
    elif [ -f "$HOST_ROOT/etc/systemd/system/openavc-firstboot.service" ]; then
        named=pi_image
        mkdir -p "$HOST_FILES_DIR" 2>/dev/null && echo "$named" > "$HOST_FILES_DIR/set" 2>/dev/null
    fi
    echo "${named:-linux_package}"
}

sync_host_files() {
    [ -n "$APPLY_LIB" ] || return 0
    local lists="$APP_DIR/installer/host-files"
    # shellcheck disable=SC2034  # read by the apply library
    HOST_RECORD="$HOST_FILES_DIR/laid-down"
    # shellcheck disable=SC2034
    HOST_KEPT="$HOST_FILES_DIR/kept"
    refresh_host_files "$(host_file_set)" "$lists" "$lists" update
}

# The groups whose device nodes the server opens. Every start, so an install
# made before this, a re-run of install.sh and an update all get them;
# systemd reads the account's groups again when it starts the server, after
# this. A host without a group is left as it is.
SERVICE_USER="openavc"

# The service account joins group $1, used for $2, unless it is in it
# already. Fails only when this host has no such group.
join_group() {
    local group="$1" what="$2"
    getent group "$group" >/dev/null 2>&1 || return 1
    id -nG "$SERVICE_USER" 2>/dev/null | tr ' ' '\n' | grep -qxF "$group" && return 0
    if usermod -aG "$group" "$SERVICE_USER" >/dev/null 2>&1; then
        echo "$LOG_TAG: added $SERVICE_USER to the $group group, for $what"
    else
        echo "$LOG_TAG: could not add $SERVICE_USER to the $group group; $what stay refused"
    fi
    return 0
}

# The serial port group: dialout, or uucp on Arch. A USB-to-serial adapter's
# device node is that group's (0660), so without it the server cannot open a
# device on a serial port.
join_serial_group() {
    local group
    id "$SERVICE_USER" >/dev/null 2>&1 || return 0
    for group in dialout uucp; do
        join_group "$group" "serial ports" && return 0
    done
    return 0
}

# The gpio group, on a host that has one (Raspberry Pi OS and other boards
# with GPIO pins): /dev/gpiochip* is that group's, so without it a GPIO device
# is refused.
join_gpio_group() {
    id "$SERVICE_USER" >/dev/null 2>&1 || return 0
    join_group gpio "GPIO pins" || return 0
}

# Main — act on the instructions, sync the unit, then always exit 0.
# handle_update may exec the freshly-installed helper; in that case sync_unit,
# sync_privileged_helper and sync_host_files run from the re-exec'd process instead
# (UPDATE_FILE already consumed). Which instruction is acted on, and what
# becomes of the others, is the apply library's (apply_instructions). Without
# the library no update can be applied, but a rollback can, so a release that
# shipped without it can still be left.
if [ -n "$APPLY_LIB" ]; then
    apply_instructions handle_update handle_rollback "$APP_DIR"
else
    [ -f "$UPDATE_FILE" ] &&
        echo "$LOG_TAG: $HELPER_DIR/installer/apply-lib.sh is missing, so no update can be applied; reinstall OpenAVC"
    [ -f "$ROLLBACK_FILE" ] && handle_rollback
fi
sync_unit
sync_privileged_helper
sync_host_files
join_serial_group
join_gpio_group
exit 0
