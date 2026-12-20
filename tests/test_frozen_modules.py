"""The list of modules a frozen build holds (``installer/frozen_modules.py``).

Each release build writes it beside the installer from the bundle it ships.
What a file in the bundle's folder is as a module, and the refusal to write a
list that is no server bundle's, are held here; reading a real bundle needs
PyInstaller's archive and runs in the release and frozen-build jobs.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "installer" / "frozen_modules.py"
_spec = importlib.util.spec_from_file_location("_frozen_modules", SCRIPT)
frozen_modules = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(frozen_modules)


@pytest.mark.parametrize(("relative", "module"), [
    ("cryptography/hazmat/bindings/_rust.abi3.so", "cryptography.hazmat.bindings._rust"),
    ("yaml/__init__.pyc", "yaml"),
    ("lib-dynload/_ssl.cpython-312-darwin.so", "_ssl"),
    ("python312.dll", None),
    ("certifi/cacert.pem", None),
    ("openavc/web/programmer/dist/index.js", None),
    ("some-package/mod.py", None),
])
def test_what_a_bundled_file_is_as_a_module(relative, module):
    assert frozen_modules.module_from_path(Path(relative)) == module


def test_a_list_that_is_no_server_bundles_is_not_written(tmp_path):
    out = tmp_path / "modules.txt"
    with pytest.raises(SystemExit, match="Not a server bundle"):
        frozen_modules.write_list({f"m{i}" for i in range(2000)}, out)
    with pytest.raises(SystemExit, match="Not a server bundle"):
        frozen_modules.write_list({"openavc.drivers.base", "os"}, out)
    assert not out.exists()


def test_the_list_is_one_module_a_line_sorted(tmp_path):
    out = tmp_path / "dist" / "modules.txt"
    modules = {f"m{i:04d}" for i in range(1000)} | {"openavc.drivers.base"}
    frozen_modules.write_list(modules, out)
    assert out.read_text(encoding="utf-8").splitlines() == sorted(modules)
