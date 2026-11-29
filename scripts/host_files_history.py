"""Write installer/host-files/shipped: every version of each file an install
lays down outside the code tree (installer/host-files/manifest) that the
project ever shipped, by its SHA-256, read from the release tags.

The update helper (installer/apply-lib.sh, refresh_host_files) replaces a file
it finds at one of these versions and keeps one it does not: a file matching no
version the project shipped is the integrator's. So the list only ever grows: a
version, once shipped, stays on it, and the version each source file holds now
is added (tests/test_host_files.py holds that).

Before these files had sources of their own, the Raspberry Pi image's
configure step wrote most of them inline, so for those tags the script reads
the version out of that step; and every release since v0.37.0 has patched the
macOS LaunchDaemon's settings in place with PlistBuddy, so for the Mac the
patched forms are versions the project wrote too, made here the same way
(macOS only, where PlistBuddy is).

    python scripts/host_files_history.py           # rewrite the list
    python scripts/host_files_history.py --check   # fail if it is out of date

Run from the openavc checkout, with the release tags fetched
(``git fetch --tags``); a checkout without them has nothing to read.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOST_FILES = REPO / "installer" / "host-files"
MANIFEST = HOST_FILES / "manifest"
SHIPPED = HOST_FILES / "shipped"

STAGE = "installer/pi-image/stage-openavc"
OLD_FILES = f"{STAGE}/01-install-openavc/files"
CONFIGURE = f"{STAGE}/02-configure/00-run-chroot.sh"
PLISTBUDDY = Path("/usr/libexec/PlistBuddy")

# Where each destination's earlier versions were kept, before
# installer/host-files: a file in the Pi image's stage, or a heredoc in its
# configure step, named by the destination it was written to (the variables
# the step used, written out).
EARLIER_FILES = {
    "/opt/openavc/scripts/panel-kiosk.sh": f"{OLD_FILES}/panel-kiosk.sh",
    "/opt/openavc/scripts/openavc-firstboot.sh": f"{OLD_FILES}/openavc-firstboot.sh",
    "/opt/openavc/scripts/openavc-info.sh": f"{OLD_FILES}/openavc-info.sh",
    "/etc/systemd/system/openavc-firstboot.service": f"{OLD_FILES}/openavc-firstboot.service",
    "/etc/systemd/system/openavc-info.service": f"{OLD_FILES}/openavc-info.service",
    "/etc/systemd/system/openavc-panel.service": f"{OLD_FILES}/openavc-panel.service",
    "/etc/avahi/services/openavc-http.service": f"{OLD_FILES}/openavc-http.service.avahi",
    "/etc/udev/rules.d/99-streamdeck.rules": f"{OLD_FILES}/99-streamdeck.rules",
}
HEREDOC_TARGETS = {
    "/etc/systemd/system/openavc-privileged.path": "/etc/systemd/system/openavc-privileged.path",
    "/etc/systemd/system/openavc-privileged.service": "/etc/systemd/system/openavc-privileged.service",
    "/etc/polkit-1/rules.d/50-openavc-network.rules": "/etc/polkit-1/rules.d/50-openavc-network.rules",
    '"$LABWC_DIR/autostart"': "/home/openavc/.config/labwc/autostart",
    '"$LABWC_DIR/rc.xml"': "/home/openavc/.config/labwc/rc.xml",
    '"$SYSTEM_AUTOSTART"': "/etc/xdg/labwc/autostart",
    "/etc/X11/xorg.conf.d/10-no-blanking.conf": "/etc/X11/xorg.conf.d/10-no-blanking.conf",
    "/etc/motd": "/etc/motd",
}
MAC_SERVER_PLIST = "/Library/LaunchDaemons/com.openavc.server.plist"


def git(*args: str) -> bytes | None:
    done = subprocess.run(["git", *args], cwd=REPO, capture_output=True)
    return done.stdout if done.returncode == 0 else None


def read_at_tags(names: list[str]) -> dict[str, bytes]:
    """The contents of each "<tag>:<path>" that exists, in one git process."""
    done = subprocess.run(
        ["git", "cat-file", "--batch"], cwd=REPO, capture_output=True,
        input="".join(f"{name}\n" for name in names).encode(),
    )
    out, found, at = done.stdout, {}, 0
    for name in names:
        header_end = out.index(b"\n", at)
        header = out[at:header_end].split()
        at = header_end + 1
        if header[-1] == b"missing":
            continue
        size = int(header[2])
        found[name] = out[at:at + size]
        at += size + 1
    return found


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# Where a set's sources are in the source tree (the manifest's "source").
SOURCE_ROOTS = {"macos_app": "installer"}
DEFAULT_SOURCE_ROOT = "installer/host-files"


def source_path(set_name: str, source: str) -> str:
    """A manifest source's path in the source tree, from the repo root."""
    return f"{SOURCE_ROOTS.get(set_name, DEFAULT_SOURCE_ROOT)}/{source}"


def manifest_entries() -> list[tuple[str, str]]:
    """(source's path in the tree, destination) of every line in the manifest."""
    entries = []
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if not fields or fields[0].startswith("#"):
            continue
        entries.append((source_path(fields[0], fields[5]), fields[6]))
    return entries


def release_tags() -> list[str]:
    out = git("tag", "-l", "v*", "--sort=v:refname")
    return out.decode().split() if out else []


# A configure step's `cat > DEST << 'END'` ... `END`, its body read as bash
# writes it (through the newline before END).
HEREDOC = re.compile(r"^cat > (\S+) << '?(\w+)'?\n(.*?\n)\2$", re.MULTILINE | re.DOTALL)


def heredocs(script: str) -> dict[str, bytes]:
    """What each heredoc in a configure step writes, by the destination it
    names, for the destinations HEREDOC_TARGETS knows."""
    return {
        HEREDOC_TARGETS[found.group(1)]: found.group(3).encode()
        for found in HEREDOC.finditer(script)
        if found.group(1) in HEREDOC_TARGETS
    }


def _plistbuddy(command: str, path: str, plist: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([str(PLISTBUDDY), "-c", command, path], input=plist, capture_output=True)


def _patched(plist: bytes, commands: tuple[str, ...]) -> bytes | None:
    """PLIST as PlistBuddy leaves it after COMMANDS, or None if one fails."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "p.plist"
        work.write_bytes(plist)
        if any(_plistbuddy(command, str(work)).returncode for command in commands):
            return None
        return work.read_bytes()


DROP_BIND = "Delete :EnvironmentVariables:OPENAVC_BIND"
ADD_BOUND = "Add :ExitTimeOut integer 20"


def _wrapper_edits(plist: bytes) -> list[tuple[str, ...]]:
    """The edits a wrapper since v0.37.0 made to PLIST, alone and together, in
    its order: OPENAVC_BIND=0.0.0.0 removed (v0.37.0 on), ExitTimeOut added
    (v0.41.0 on)."""
    bind = _plistbuddy("Print :EnvironmentVariables:OPENAVC_BIND", "/dev/stdin", plist)
    has_bind = bind.returncode == 0 and bind.stdout.strip() == b"0.0.0.0"
    needs_bound = _plistbuddy("Print :ExitTimeOut", "/dev/stdin", plist).returncode != 0
    edits = [(DROP_BIND,)] if has_bind else []
    if needs_bound:
        edits += [(ADD_BOUND,), (DROP_BIND, ADD_BOUND)] if has_bind else [(ADD_BOUND,)]
    return edits


def plistbuddy_forms(plist: bytes) -> list[bytes]:
    """The forms a macOS wrapper since v0.37.0 could leave the installed
    LaunchDaemon settings in (none where PlistBuddy is not, off a Mac)."""
    if not PLISTBUDDY.exists():
        return []
    forms = (_patched(plist, edits) for edits in _wrapper_edits(plist))
    return [form for form in forms if form is not None]


class TagFiles:
    """What one release tag holds of the files the manifest names."""

    def __init__(self, tag: str, contents: dict[str, bytes]) -> None:
        self.tag = tag
        self.contents = contents
        configure = contents.get(f"{tag}:{CONFIGURE}")
        self.inline = heredocs(configure.decode(errors="replace")) if configure else {}

    def versions(self, source: str, dest: str) -> list[bytes]:
        """What the tag shipped for DEST: its file (under today's path, else the
        one it had before installer/host-files), else what the configure step
        wrote; for the Mac's daemon settings, the wrapper's edits of it too."""
        found = self._file(source, dest)
        if dest == MAC_SERVER_PLIST:
            found += [form for data in found for form in plistbuddy_forms(data)]
        return found

    def _file(self, source: str, dest: str) -> list[bytes]:
        for path in (source, EARLIER_FILES.get(dest)):
            if path and f"{self.tag}:{path}" in self.contents:
                return [self.contents[f"{self.tag}:{path}"]]
        return [self.inline[dest]] if dest in self.inline else []


def _paths_read(entries: list[tuple[str, str]]) -> list[str]:
    """Every path a tag may hold a version under: each source, where it was
    before installer/host-files, and the configure step."""
    earlier = [EARLIER_FILES[dest] for _, dest in entries if dest in EARLIER_FILES]
    return sorted({CONFIGURE, *(source for source, _ in entries), *earlier})


def history() -> dict[str, set[str]]:
    """Every shipped version's SHA-256, by destination, and each source's now."""
    entries = manifest_entries()
    tags = release_tags()
    contents = read_at_tags([f"{tag}:{path}" for tag in tags for path in _paths_read(entries)])
    shipped = {dest: {sha256((REPO / source).read_bytes())} for source, dest in entries}
    for files in (TagFiles(tag, contents) for tag in tags):
        for source, dest in entries:
            shipped[dest].update(sha256(data) for data in files.versions(source, dest))
    return shipped


def render(shipped: dict[str, set[str]], keep: dict[str, set[str]]) -> str:
    lines = [
        "# Every version of each file in ./manifest the project ever shipped, by SHA-256.",
        "# Written by scripts/host_files_history.py from the release tags; it only grows.",
        "# A file found at one of these versions is replaced by the release's; any other",
        "# is the integrator's and kept (installer/apply-lib.sh, refresh_host_files).",
    ]
    for dest in sorted(shipped):
        for digest in sorted(shipped[dest] | keep.get(dest, set())):
            lines.append(f"{digest} {dest}")
    return "\n".join(lines) + "\n"


def read_shipped() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    if not SHIPPED.exists():
        return found
    for line in SHIPPED.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            digest, dest = line.split(" ", 1)
            found.setdefault(dest, set()).add(digest)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if the list is out of date")
    args = parser.parse_args()
    if not release_tags():
        print("No release tags in this checkout (git fetch --tags); nothing to read.")
        return 0 if args.check else 1
    if not PLISTBUDDY.exists():
        print("PlistBuddy is macOS's; the Mac's patched forms are kept from the list as it stands.")
    text = render(history(), read_shipped())
    if args.check:
        if not SHIPPED.exists() or SHIPPED.read_text(encoding="utf-8") != text:
            print(f"{SHIPPED.relative_to(REPO)} is out of date: run python scripts/host_files_history.py")
            return 1
        return 0
    SHIPPED.write_text(text, encoding="utf-8")
    print(f"Wrote {SHIPPED.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
