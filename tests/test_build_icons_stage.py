"""The icon build runs where the Docker image builds the frontend.

The image's frontend stage (``Dockerfile``, stage 1) holds only the web
folders: ``programmer/``, ``simulator/`` and ``panel/`` side by side, with no
Python package around them. ``npm run build`` runs ``scripts/build-icons.mjs``
there, so the script has to finish in that layout; a write into a folder the
stage does not have fails the build, and the image is built only when a release
is cut. This lays the folders out the same way and runs the real script.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from tests import gates

WEB = Path(__file__).resolve().parents[1] / "openavc" / "web"
PROGRAMMER = WEB / "programmer"
NODE_MODULES = PROGRAMMER / "node_modules"


def _stage(tmp_path) -> Path:
    if shutil.which("node") is None or not (NODE_MODULES / "lucide-static").is_dir():
        gates.skip_or_fail(gates.NODE, "node or lucide-static not installed (run `npm ci` in openavc/web/programmer)")
    stage = tmp_path / "build"
    programmer = stage / "programmer"
    shutil.copytree(PROGRAMMER / "scripts", programmer / "scripts")
    (programmer / "src" / "components" / "ui-builder").mkdir(parents=True)
    (programmer / "node_modules").symlink_to(NODE_MODULES, target_is_directory=True)
    (stage / "panel" / "modules").mkdir(parents=True)
    return programmer


def _build_icons(programmer: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["node", "scripts/build-icons.mjs"],
        cwd=programmer, capture_output=True, text=True, timeout=120,
    )


@gates.skipif_missing(gates.SYMLINKS, gates.symlink_reason())
def test_build_icons_finishes_with_only_the_web_folders(tmp_path) -> None:
    programmer = _stage(tmp_path)
    stage = programmer.parent

    proc = _build_icons(programmer)

    assert proc.returncode == 0, proc.stderr
    assert (stage / "panel" / "icons.svg").is_file()
    assert (stage / "panel" / "modules" / "icon_aliases.gen.js").is_file()
    assert (programmer / "src" / "components" / "ui-builder" / "spriteIconNames.ts").is_file()


@gates.skipif_missing(gates.SYMLINKS, gates.symlink_reason())
def test_build_icons_refuses_to_drop_a_name_the_panel_drew(tmp_path) -> None:
    """A saved project may name any icon the panel drew before. A Lucide
    release that renames one without leaving an alias stops the build, naming
    it, rather than leaving that control blank on the panel."""
    programmer = _stage(tmp_path)
    names = programmer / "src" / "components" / "ui-builder" / "spriteIconNames.ts"
    names.write_text(
        'export const SPRITE_ICON_NAMES: string[] = ["house", "no-such-icon-anywhere"];\n'
        'export const OLD_ICON_NAMES: string[] = ["home"];\n',
        encoding="utf-8",
    )

    proc = _build_icons(programmer)

    assert proc.returncode != 0
    assert "no longer draws no-such-icon-anywhere, which a saved project" in proc.stderr
    assert not (programmer.parent / "panel" / "icons.svg").exists()
