#!/bin/bash -e
# Copy OpenAVC files into the image rootfs (runs on host, not in chroot).

FILES_DIR="$(dirname "$0")/files"

# Extract server archive
echo "Extracting OpenAVC server..."
tar xzf "$FILES_DIR/openavc.tar.gz" -C "${ROOTFS_DIR}/opt/openavc/"

# Copy the service unit
install -m 644 "$FILES_DIR/openavc.service" \
    "${ROOTFS_DIR}/etc/systemd/system/openavc.service"

# Copy update helper script (referenced by ExecStartPre in openavc.service)
install -m 755 "$FILES_DIR/update-helper.sh" \
    "${ROOTFS_DIR}/opt/openavc/update-helper.sh"

# Privileged action helper (root-owned, outside the server-writable tree — see
# 02-configure, which installs the systemd units that drive it). Kept as a real
# file rather than written inline so the same copy ships in the release tarball
# and an in-app update can refresh it.
mkdir -p "${ROOTFS_DIR}/usr/local/sbin"
install -m 755 "$FILES_DIR/openavc-privileged-helper.sh" \
    "${ROOTFS_DIR}/usr/local/sbin/openavc-privileged-helper.sh"

# Copy firewall sync helper (referenced by ExecStartPre in openavc.service;
# no-op on stock Pi OS, keeps ports open if the integrator enables ufw)
install -m 755 "$FILES_DIR/firewall-sync.sh" \
    "${ROOTFS_DIR}/opt/openavc/firewall-sync.sh"

# The launchers, units and rules the image lays down outside the code tree are
# installer/host-files/manifest's pi_image lines, laid down by 02-configure
# with the apply library, the way an update refreshes them.

# Copy default system.json
mkdir -p "${ROOTFS_DIR}/var/lib/openavc"
install -m 644 "$FILES_DIR/default-system.json" \
    "${ROOTFS_DIR}/var/lib/openavc/system.json"

# The project folder, empty: the server's first start puts the starter
# project in place (02-configure checks the server can find it).
mkdir -p "${ROOTFS_DIR}/var/lib/openavc/projects/default"
