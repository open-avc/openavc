#!/bin/bash
# Stage the server for the Raspberry Pi image: the archive the pi-gen stage
# unpacks into /opt/openavc, and the helpers and the systemd unit it installs
# beside it, all in stage-openavc/01-install-openavc/files/.
#
# Both Pi image builds run this one script: the published image
# (.github/workflows/release-pi.yml) and a local one (build.sh). A locally
# built image therefore carries the same tree as a release's, and a file added
# to the image is added once, here.
#
# Run it after the web UIs are built (their dist/ folders ship), from anywhere:
#   bash installer/pi-image/package-stage.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
STAGE_DIR="$SCRIPT_DIR/stage-openavc"

mkdir -p "$STAGE_DIR/01-install-openavc/files"
OPENAVC_ARCHIVE="$STAGE_DIR/01-install-openavc/files/openavc.tar.gz"

# One entry for the package, not a list of its parts: it holds the simulator,
# the web UIs and the themes, and a hand-listed set of its parts goes quietly
# stale the first time somebody adds one. The --exclude lines do the filtering
# (sources and node_modules stay out; the built dist/ ships). Drivers and
# plugins live in the data folder, so the archive has no driver_repo/ or
# plugin_repo/.
tar czf "$OPENAVC_ARCHIVE" \
    -C "$REPO_ROOT" \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude='.git' \
    --exclude='node_modules' \
    --exclude='.env' \
    --exclude='tests' \
    --exclude='.pytest_cache' \
    --exclude='.ruff_cache' \
    --exclude='installer/pi-image/pi-gen' \
    --exclude='openavc/web/programmer/node_modules' \
    --exclude='openavc/web/programmer/src' \
    --exclude='openavc/web/programmer/.env*' \
    --exclude='openavc/web/simulator/node_modules' \
    --exclude='openavc/web/simulator/src' \
    --exclude='openavc/web/simulator/.env*' \
    openavc/ \
    requirements.txt \
    pyproject.toml \
    installer/apply-lib.sh \
    installer/host-files/ \
    installer/trusted-keys/ \
    LICENSE

echo "Archive created: $(du -h "$OPENAVC_ARCHIVE" | cut -f1)"

# The helpers and the unit the stage installs, each copied from installer/,
# the one copy of it. The release archive carries the same files, so an in-app
# update refreshes them on an image already flashed, and the unit the image
# installs is the one the updater's sync_unit compares the active unit to.
cp "$REPO_ROOT/installer/update-helper.sh" "$STAGE_DIR/01-install-openavc/files/update-helper.sh"
cp "$REPO_ROOT/installer/openavc-privileged-helper.sh" "$STAGE_DIR/01-install-openavc/files/openavc-privileged-helper.sh"
cp "$REPO_ROOT/installer/firewall-sync.sh" "$STAGE_DIR/01-install-openavc/files/firewall-sync.sh"
cp "$REPO_ROOT/installer/openavc.service" "$STAGE_DIR/01-install-openavc/files/openavc.service"
