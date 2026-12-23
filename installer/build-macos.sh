#!/usr/bin/env bash
# Build the macOS OpenAVC.app, .pkg installer, and self-update tarball.
#
# Outputs (in dist/):
#   OpenAVC-<ver>-macos-<arch>.pkg      first-install (double-click wizard;
#                                       the postinstall sets up the daemon)
#   openavc-<ver>-macos-<arch>.tar.gz   in-app self-update artifact
#
# Signing + notarization are OPTIONAL. They gate on APPLE_TEAM_ID being set,
# the same pattern as the Windows Azure-signing gate. With no Apple secrets the
# script still emits a working *unsigned* .pkg — the pre-enrollment / dev path.
#
# Prereqs: macOS, Python 3.11+ as $PYTHON (default python3), the frontends
# already built (openavc/web/programmer/dist, openavc/web/simulator/dist), and the build deps
# installed: pyinstaller + rumps (rumps is needed to freeze the menu-bar app).
# Run from anywhere: installer/build-macos.sh
#
# Fast iteration: set OPENAVC_PREBUILT_DIST=/path/to/dist/openavc to reuse an
# existing PyInstaller bundle instead of re-freezing.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"

VERSION="$("$PYTHON" installer/get-version.py)"
[ -n "$VERSION" ] || { echo "FAILED: could not read version from pyproject.toml"; exit 1; }

case "$(uname -m)" in
    arm64|aarch64) ARCH="arm64" ;;
    x86_64)        ARCH="x86_64" ;;
    *) echo "FAILED: unsupported arch $(uname -m)"; exit 1 ;;
esac

BUILD="$ROOT/build/macos"
DIST="$ROOT/dist"
APP="$BUILD/OpenAVC.app"
echo "============================================================"
echo " OpenAVC macOS build — v$VERSION  (macos-$ARCH)"
echo "============================================================"

# --- 1. Freeze the server (skip when a prebuilt dist is supplied) -----------
FROZEN="${OPENAVC_PREBUILT_DIST:-$DIST/openavc}"
if [ -n "${OPENAVC_PREBUILT_DIST:-}" ]; then
    echo "[1/5] Using prebuilt frozen dist: $FROZEN"
else
    echo "[1/5] Freezing server with PyInstaller"
    "$PYTHON" -m PyInstaller installer/openavc.spec --noconfirm --clean \
        --distpath "$DIST" --workpath "$BUILD/work"
fi
[ -x "$FROZEN/openavc-server" ] || { echo "FAILED: frozen server not at $FROZEN/openavc-server"; exit 1; }

# What the bundle holds, published with the release: the modules a community
# driver may import on this Mac app (installer/frozen_modules.py).
MODULES="$DIST/openavc-$VERSION-macos-$ARCH-modules.txt"
"$PYTHON" installer/frozen_modules.py "$FROZEN" "$MODULES"

# --- 1b. Freeze the menu-bar app (rumps) ------------------------------------
MENUBAR_FROZEN="${OPENAVC_PREBUILT_MENUBAR:-$DIST/openavc-menubar}"
if [ -n "${OPENAVC_PREBUILT_MENUBAR:-}" ]; then
    echo "[1b ] Using prebuilt menubar dist: $MENUBAR_FROZEN"
else
    echo "[1b ] Freezing menu-bar app with PyInstaller"
    "$PYTHON" -m PyInstaller installer/menubar.spec --noconfirm --clean \
        --distpath "$DIST" --workpath "$BUILD/work-menubar"
fi
[ -x "$MENUBAR_FROZEN/openavc-menubar" ] || { echo "FAILED: frozen menubar not at $MENUBAR_FROZEN/openavc-menubar"; exit 1; }

# --- 2. Assemble OpenAVC.app ------------------------------------------------
echo "[2/5] Assembling OpenAVC.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
# The frozen onedir bundles go in Contents/Resources/, NOT Contents/MacOS/.
# PyInstaller's bootloader switches to .app-mode path resolution (it looks for
# the Python runtime in Contents/Frameworks/) only when its executable lives in
# Contents/MacOS/. From Contents/Resources/ it uses normal onedir mode and
# finds its sibling _internal. Each binary keeps its own _internal (no risky
# merge). Only the two shell scripts (no bootloader) live in MacOS.
cp -a "$FROZEN" "$APP/Contents/Resources/server"
cp -a "$MENUBAR_FROZEN" "$APP/Contents/Resources/menubar"
cp installer/openavc-macos-run.sh "$APP/Contents/MacOS/openavc-macos-run.sh"
chmod 755 "$APP/Contents/MacOS/openavc-macos-run.sh"
# The apply library the wrapper applies an update with, read from beside it.
# The signing step below signs it like the wrapper.
cp installer/apply-lib.sh "$APP/Contents/MacOS/apply-lib.sh"
chmod 644 "$APP/Contents/MacOS/apply-lib.sh"
# CFBundleExecutable — what opening the app from Finder actually does. It
# restarts the menu bar LaunchAgent, which is the only way back to the icon
# after "Quit Menu Bar App". The server's run wrapper stays where it is
# because the installed /Library/LaunchDaemons plist names that exact path and
# a self-update replaces the bundle without touching the plist; moving it
# would leave an upgraded machine with a daemon pointing at a missing file.
cp installer/openavc-menubar-launch.sh "$APP/Contents/MacOS/OpenAVC"
chmod 755 "$APP/Contents/MacOS/OpenAVC"
cp installer/com.openavc.server.plist "$APP/Contents/Resources/com.openavc.server.plist"
cp installer/com.openavc.menubar.plist "$APP/Contents/Resources/com.openavc.menubar.plist"
# The list of what the .pkg lays down outside the bundle (the two launch
# settings above) and every version of each OpenAVC shipped, which the run
# wrapper's keep rule reads at each launch (installer/host-files).
mkdir -p "$APP/Contents/Resources/host-files"
cp installer/host-files/manifest installer/host-files/shipped "$APP/Contents/Resources/host-files/"
# Bundle the uninstaller so the menu-bar "Uninstall OpenAVC..." item (and a
# manual `sudo bash` run) can fully remove the services, app, and receipt.
cp installer/macos-uninstall.sh "$APP/Contents/Resources/macos-uninstall.sh"
chmod 755 "$APP/Contents/Resources/macos-uninstall.sh"
# Trusted release-signing keys: the run wrapper verifies update tarballs
# against the CURRENTLY-INSTALLED bundle's key set before swapping bundles
# (same gate as Linux's update-helper.sh). An empty set = signing not armed.
cp -a installer/trusted-keys "$APP/Contents/Resources/trusted-keys"
if [ -f installer/openavc.icns ]; then
    cp installer/openavc.icns "$APP/Contents/Resources/openavc.icns"
else
    echo "WARNING: installer/openavc.icns missing — app will show the generic bundle icon"
fi

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key><string>OpenAVC</string>
    <key>CFBundleDisplayName</key><string>OpenAVC</string>
    <key>CFBundleIdentifier</key><string>com.openavc.app</string>
    <key>CFBundleVersion</key><string>$VERSION</string>
    <key>CFBundleShortVersionString</key><string>$VERSION</string>
    <key>CFBundleExecutable</key><string>OpenAVC</string>
    <key>CFBundleIconFile</key><string>openavc.icns</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>LSMinimumSystemVersion</key><string>11.0</string>
    <!-- LSUIElement, not LSBackgroundOnly: this bundle now opens the menu bar
         app, and BackgroundOnly forbids a process from drawing any UI at all,
         menu bar items included. UIElement is the agent-app posture we want —
         a status item and no Dock tile. -->
    <key>LSUIElement</key><true/>
</dict>
</plist>
PLIST

# --- 3. Code-sign (optional — hardened runtime, inside-out) -----------------
if [ -n "${APPLE_TEAM_ID:-}" ] && [ -n "${APPLE_APP_SIGNING_IDENTITY:-}" ]; then
    echo "[3/5] Code-signing app (hardened runtime)"
    ENT="$ROOT/installer/macos-entitlements.plist"
    # Nested Mach-O first, then the two main executables, then the bundle.
    # Match by file *type*, not extension: PyInstaller bundles the Python runtime
    # as Python.framework/Versions/3.12/Python — a Mach-O binary with no
    # extension — which an *.dylib/*.so glob misses. An unsigned nested binary
    # fails notarization ("signature invalid / no secure timestamp"), so detect
    # Mach-O with `file` and sign everything that is one.
    find "$APP/Contents/Resources" -type f -print0 |
        while IFS= read -r -d '' lib; do
            case "$(file -b "$lib")" in
                *Mach-O*) codesign --force --timestamp --options runtime --sign "$APPLE_APP_SIGNING_IDENTITY" "$lib" ;;
            esac
        done
    codesign --force --timestamp --options runtime --entitlements "$ENT" \
        --sign "$APPLE_APP_SIGNING_IDENTITY" "$APP/Contents/Resources/server/openavc-server"
    codesign --force --timestamp --options runtime --entitlements "$ENT" \
        --sign "$APPLE_APP_SIGNING_IDENTITY" "$APP/Contents/Resources/menubar/openavc-menubar"
    # Everything in Contents/MacOS EXCEPT the bundle executable. The executable
    # named by CFBundleExecutable is sealed by the bundle signature below, but
    # any other file sitting beside it is a nested code object that codesign
    # requires to be signed in its own right — and it refuses to seal the
    # bundle at all while one is not, with "code object is not signed at all /
    # In subcomponent: <path>". The run wrapper became such a file the moment
    # the menu-bar shim took over as the executable; the wrapper cannot simply
    # move, because the installed LaunchDaemon plist names its exact path.
    # A loop rather than one more explicit line: the next script dropped in
    # here would otherwise break the release build and nothing before the tag
    # would say so.
    BUNDLE_EXE="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APP/Contents/Info.plist")"
    find "$APP/Contents/MacOS" -type f -print0 |
        while IFS= read -r -d '' f; do
            [ "$(basename "$f")" = "$BUNDLE_EXE" ] && continue
            codesign --force --timestamp --options runtime \
                --sign "$APPLE_APP_SIGNING_IDENTITY" "$f"
        done
    codesign --force --timestamp --options runtime --entitlements "$ENT" \
        --sign "$APPLE_APP_SIGNING_IDENTITY" "$APP"
else
    echo "[3/5] Skipping code-sign (no APPLE_TEAM_ID/APPLE_APP_SIGNING_IDENTITY) — unsigned build"
fi

mkdir -p "$DIST"

# --- 4. Build the .pkg ------------------------------------------------------
echo "[4/5] Building .pkg installer"
PKG_ROOT="$BUILD/pkgroot"
rm -rf "$PKG_ROOT"
mkdir -p "$PKG_ROOT"
cp -a "$APP" "$PKG_ROOT/OpenAVC.app"
COMPONENT="$BUILD/OpenAVC-component.pkg"

# App bundles are relocatable by default. That makes the installer Spotlight-
# search for an existing OpenAVC.app by bundle id and install *there* instead
# of /Applications — it finds this very build's staging copy and "installs"
# nothing. Force non-relocatable via a component plist so it always lands in
# /Applications.
COMPONENT_PLIST="$BUILD/component.plist"
pkgbuild --analyze --root "$PKG_ROOT" "$COMPONENT_PLIST"
"$PYTHON" - "$COMPONENT_PLIST" <<'PY'
import plistlib, sys
path = sys.argv[1]
with open(path, "rb") as f:
    comps = plistlib.load(f)
for c in comps:
    c["BundleIsRelocatable"] = False
    # Lay the app by replacing the bundle on disk whole, so a file the release
    # before shipped and this one does not is gone after a .pkg install, as it
    # is after an in-app update (pkgbuild's default; stated so it stays).
    c["BundleOverwriteAction"] = "upgrade"
    # Lay the app whatever version is installed. With the check on, an older
    # .pkg leaves a newer app in place and Installer still reports success.
    c["BundleIsVersionChecked"] = False
with open(path, "wb") as f:
    plistlib.dump(comps, f)
PY

pkgbuild \
    --root "$PKG_ROOT" \
    --component-plist "$COMPONENT_PLIST" \
    --install-location /Applications \
    --scripts installer/macos/scripts \
    --identifier com.openavc.pkg \
    --version "$VERSION" \
    "$COMPONENT"

FINAL_PKG="$DIST/OpenAVC-$VERSION-macos-$ARCH.pkg"
if [ -n "${APPLE_TEAM_ID:-}" ] && [ -n "${APPLE_INSTALLER_SIGNING_IDENTITY:-}" ]; then
    productbuild --package "$COMPONENT" --sign "$APPLE_INSTALLER_SIGNING_IDENTITY" "$FINAL_PKG"
else
    productbuild --package "$COMPONENT" "$FINAL_PKG"
fi
echo "      wrote $FINAL_PKG"

# Notarize + staple (optional — needs the App Store Connect API key).
# --timeout bounds --wait so a submission stuck in Apple's queue can't hang
# forever. It must clear a legitimately slow notarization, though: Apple's
# deep analysis (common on an early Developer ID submission) held the first
# one ~2h. Set it wide enough to be a true-hang backstop, not a killer of a
# slow success; on timeout the job fails and a re-run submits fresh.
if [ -n "${APPLE_TEAM_ID:-}" ] && [ -n "${APPLE_NOTARY_KEY_ID:-}" ]; then
    echo "      notarizing"
    xcrun notarytool submit "$FINAL_PKG" \
        --key "${APPLE_NOTARY_KEY_PATH:?APPLE_NOTARY_KEY_PATH required to notarize}" \
        --key-id "$APPLE_NOTARY_KEY_ID" \
        --issuer "${APPLE_NOTARY_ISSUER_ID:?APPLE_NOTARY_ISSUER_ID required}" \
        --wait --timeout 2h
    xcrun stapler staple "$FINAL_PKG"
fi

# --- 5. Self-update tarball (OpenAVC.app at the root) -----------------------
echo "[5/5] Building self-update tarball"
TARBALL="$DIST/openavc-$VERSION-macos-$ARCH.tar.gz"
tar czf "$TARBALL" -C "$BUILD" OpenAVC.app
echo "      wrote $TARBALL"

echo "============================================================"
echo " Done:"
echo "   $FINAL_PKG"
echo "   $TARBALL"
echo "============================================================"
