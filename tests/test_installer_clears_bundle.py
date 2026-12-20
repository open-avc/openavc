"""The Windows installer clears the bundle the release before left.

Inno Setup copies a release over the installed copy and never deletes on its
own, so the installer's ClearBundle empties _internal first, keeping the
folders the first releases kept a person's own files in. These run that
routine from setup.iss itself on a folder shaped like an install (Windows
with Inno Setup only); test_installer_conformance.py holds where the install
calls it and which folders it keeps.
"""

from __future__ import annotations

import ctypes
import re
import shutil
import sys
from pathlib import Path

import pytest

from tests import gates, inno_harness

ENDING = ".openavc-replaced"
KEY = r"Software\OpenAVC installer clears bundle test"


def _kept_folders() -> list[str]:
    found = re.search(
        r"^  BundleUserFolders = '([^']+)';$", inno_harness.SETUP_ISS.read_text(encoding="utf-8"), re.M,
    )
    assert found, "setup.iss names no BundleUserFolders; this reads the wrong lines"
    return sorted(found.group(1).split(","))


BUNDLE_USER_FOLDERS = _kept_folders()


def _windows_reason() -> str | None:
    if not sys.platform.startswith("win"):
        return "this is not Windows"
    if not inno_harness.iscc():
        return "Inno Setup (iscc) is not installed"
    return None


@pytest.fixture(scope="module")
def clear_bundle(tmp_path_factory):
    """ClearBundle on a folder, as the install runs it on {app}\\_internal: the
    folder is read from the registry."""
    gates.skip_or_fail(gates.HOST_FIREWALL, _windows_reason())
    import winreg

    exe = inno_harness.build(
        inno_harness.code_harness(
            inno_harness.SETUP_ISS.read_text(encoding="utf-8"), "OpenAVC clears bundle check",
            [
                f"if RegQueryStringValue(HKCU, '{KEY}', 'Folder', Folder) then",
                "  ClearBundle(Folder);",
            ],
            variables=["Folder: String;"],
            run_as_invoker=True,
        ),
        tmp_path_factory.mktemp("clear_bundle"), "clear_bundle",
    )

    def run(folder: Path) -> None:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            winreg.SetValueEx(key, "Folder", 0, winreg.REG_SZ, str(folder))
        try:
            inno_harness.run(exe)
        finally:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)

    return run


@pytest.fixture
def loaded(tmp_path):
    """Loads a copy of a library from a folder, as another program would, and
    lets it go after the test."""
    handles = []
    source = Path(sys.base_prefix) / "python3.dll"
    assert source.is_file(), f"no library to load a copy of at {source}"

    def load(path: Path) -> Path:
        shutil.copyfile(source, path)
        handles.append(ctypes.WinDLL(str(path)))
        return path

    yield load
    import _ctypes

    for library in handles:
        _ctypes.FreeLibrary(library._handle)


def _write(path: Path, text: str = "x = 1\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _bundle_an_earlier_release_left(tmp_path: Path) -> Path:
    bundle = tmp_path / "OpenAVC" / "_internal"
    _write(bundle / "acme" / "widget.py")
    _write(bundle / "acme-1.0.dist-info" / "METADATA", "Name: acme\nVersion: 1.0\n")
    _write(bundle / "openavc" / "web" / "programmer" / "dist" / "assets" / "index-0ld.js", "")
    _write(bundle / "base_library.zip", "")
    for name in BUNDLE_USER_FOLDERS:
        _write(bundle / name / "acme_projector" / "acme_projector.avcdriver", "id: acme_projector\n")
    return bundle


def test_everything_a_release_shipped_goes_and_what_a_person_made_stays(clear_bundle, tmp_path):
    bundle = _bundle_an_earlier_release_left(tmp_path)
    kept = sorted(
        str(path.relative_to(bundle)) for name in BUNDLE_USER_FOLDERS for path in (bundle / name).rglob("*")
    )

    clear_bundle(bundle)

    assert sorted(path.name for path in bundle.iterdir()) == sorted(BUNDLE_USER_FOLDERS)
    assert sorted(
        str(path.relative_to(bundle)) for name in BUNDLE_USER_FOLDERS for path in (bundle / name).rglob("*")
    ) == kept


def test_a_file_another_program_still_holds_stays_and_the_rest_goes(clear_bundle, loaded, tmp_path):
    """PrepareToInstall moved the held library aside; it cannot be deleted
    while it is held, so it stays where it is, and everything around it goes."""
    bundle = _bundle_an_earlier_release_left(tmp_path)
    held = loaded(bundle / "acme" / f"acme_native.pyd{ENDING}")
    held_at_the_top = loaded(bundle / f"ACME140.dll{ENDING}")

    clear_bundle(bundle)

    assert held.is_file()
    assert held_at_the_top.is_file()
    assert [path.name for path in (bundle / "acme").iterdir()] == [held.name]
    assert not (bundle / "acme-1.0.dist-info").exists()
    assert not (bundle / "openavc").exists()
    assert not (bundle / "base_library.zip").exists()


def test_a_first_install_has_nothing_to_clear(clear_bundle, tmp_path):
    bundle = tmp_path / "OpenAVC" / "_internal"

    clear_bundle(bundle)

    assert not (tmp_path / "OpenAVC").exists()
