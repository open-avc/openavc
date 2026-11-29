"""The Raspberry Pi image's launchers in /opt/openavc/scripts are root's.

The boot-info and first-boot units run their scripts as root at boot, while the
image's desktop session, which shows the screen, runs as the service account.
Left that account's, as the image's `chown -R openavc /opt/openavc` and every
update's ownership pass made them, a process in the desktop session (the
kiosk's browser) could rewrite a script root runs at the next boot. The update
helper's pass over the trust root takes the folder back each update and
rollback.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
HELPER = REPO_ROOT / "installer" / "update-helper.sh"


def _function(text: str, name: str) -> str:
    body = text[text.index(f"{name}() {{"):]
    return body[:body.index("\n}\n")]


def test_the_helpers_ownership_pass_takes_the_launchers_folder_back() -> None:
    harden = _function(HELPER.read_text(encoding="utf-8"), "harden_privileged_paths")
    assert re.search(r'chown -R root:root "\$APP_DIR/scripts"', harden)
    assert re.search(r'chmod -R go-w "\$APP_DIR/scripts"', harden)


def test_every_ownership_pass_is_followed_by_it() -> None:
    """Each place the helper gives the tree to the service account gives the
    trust root, the launchers with it, back to root straight after."""
    text = HELPER.read_text(encoding="utf-8")
    passes = [m.start() for m in re.finditer(r'chown -R openavc:openavc "\$APP_DIR"', text)]
    assert passes
    for start in passes:
        assert "harden_privileged_paths" in text[start:start + 300], text[start:start + 300]
