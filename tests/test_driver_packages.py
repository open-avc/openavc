"""The packages a driver may import ship whole in the frozen builds.

``openavc/drivers/driver_packages.py`` names them; ``installer/openavc.spec``
collects every module of each and fails the build when one is not in the
bundle. The spec runs here with PyInstaller's two calls stood in for, so CI
checks what it hands the analysis without building anything.
"""

from __future__ import annotations

import importlib.metadata
import re
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from openavc.drivers.driver_packages import (
    DRIVER_PACKAGES,
    FROZEN_BUILD_EXCLUDES,
    promised_module,
    promised_standard_library_module,
    standard_library_modules,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = REPO_ROOT / "installer" / "openavc.spec"


def _fake_tree(package: str) -> list[str]:
    """What a package's walk finds: its own modules and its tests."""
    return [package, f"{package}.part", f"{package}.inner.deep", f"{package}.tests.test_part"]


def _collect_submodules(package: str, filter: Any = None) -> list[str]:  # noqa: A002 - PyInstaller's name
    return [name for name in _fake_tree(package) if filter is None or filter(name)]


class _Analysis:
    """Records what the spec asks for and bundles it all, minus ``leave_out``."""

    leave_out: set[str] = set()
    as_binaries: set[str] = set()
    last: _Analysis | None = None

    def __init__(self, scripts: list[str], **kwargs: Any) -> None:
        self.kwargs = kwargs
        hidden = set(kwargs["hiddenimports"]) - self.leave_out
        self.pure = [(name, f"/{name}.py", "PYMODULE") for name in hidden - self.as_binaries]
        self.binaries = [
            (name.replace(".", "/") + ".abi3.so", f"/{name}.so", "EXTENSION")
            for name in hidden & self.as_binaries
        ]
        self.scripts = self.zipped_data = self.zipfiles = self.datas = []
        _Analysis.last = self


#: PyInstaller's start-up modules, which go into base_library.zip.
_BASE_MODULES = {"encodings", "os", "re", "collections"}


def _run_spec(monkeypatch: pytest.MonkeyPatch) -> _Analysis:
    hooks = types.ModuleType("PyInstaller.utils.hooks")
    hooks.collect_submodules = _collect_submodules  # type: ignore[attr-defined]
    compat = types.ModuleType("PyInstaller.compat")
    compat.PY3_BASE_MODULES = _BASE_MODULES  # type: ignore[attr-defined]
    for name in ("PyInstaller", "PyInstaller.utils"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks)
    monkeypatch.setitem(sys.modules, "PyInstaller.compat", compat)
    namespace = {
        "__file__": str(SPEC_PATH),
        "SPECPATH": str(SPEC_PATH.parent),
        "Analysis": _Analysis,
        "PYZ": lambda *a, **k: None,
        "EXE": lambda *a, **k: None,
        "COLLECT": lambda *a, **k: None,
    }
    exec(compile(SPEC_PATH.read_text(encoding="utf-8"), str(SPEC_PATH), "exec"), namespace)
    assert _Analysis.last is not None
    return _Analysis.last


@pytest.fixture(autouse=True)
def _fresh_analysis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_Analysis, "leave_out", set())
    monkeypatch.setattr(_Analysis, "as_binaries", set())
    monkeypatch.setattr(_Analysis, "last", None)


def test_every_driver_package_is_collected_whole_but_its_tests(monkeypatch):
    hidden = set(_run_spec(monkeypatch).kwargs["hiddenimports"])
    for package in DRIVER_PACKAGES:
        assert {package, f"{package}.part", f"{package}.inner.deep"} <= hidden
        assert f"{package}.tests.test_part" not in hidden


def test_the_frozen_build_leaves_out_the_excluded_standard_library(monkeypatch):
    excludes = set(_run_spec(monkeypatch).kwargs["excludes"])
    assert FROZEN_BUILD_EXCLUDES <= excludes


def test_a_driver_package_the_build_cannot_find_fails_it(monkeypatch):
    monkeypatch.setattr(
        sys.modules[__name__], "_fake_tree",
        lambda package: [] if package == "croniter" else [package, f"{package}.part"],
    )
    with pytest.raises(SystemExit, match=r"could not find packages drivers may import .*croniter"):
        _run_spec(monkeypatch)


def test_a_promised_module_the_bundle_lacks_fails_the_build(monkeypatch):
    _Analysis.leave_out = {"cryptography.inner.deep"}
    with pytest.raises(SystemExit, match=r"leaves out modules drivers may import .*cryptography\.inner\.deep"):
        _run_spec(monkeypatch)


def test_a_promised_module_bundled_as_a_compiled_file_counts(monkeypatch):
    _Analysis.as_binaries = {"cryptography.inner.deep", "Cryptodome.part"}
    _run_spec(monkeypatch)


def test_the_standard_library_ships_whole_but_the_parts_the_build_leaves_out(monkeypatch):
    """Both frozen builds hold the same standard library: every pure-Python
    module but the excluded ones, the tools and the tests. The start-up
    modules ship in base_library.zip, so they are not asked for again."""
    hidden = set(_run_spec(monkeypatch).kwargs["hiddenimports"])
    for name in ("plistlib", "mailbox", "json.tool", "email.mime.text", "asyncio.windows_events"):
        assert name in hidden, name
    for name in ("unittest", "tkinter", "idlelib", "test.support", "os", "encodings.utf_8", "site"):
        assert name not in hidden, name


def test_a_standard_library_module_the_bundle_lacks_fails_the_build(monkeypatch):
    _Analysis.leave_out = {"plistlib"}
    with pytest.raises(SystemExit, match=r"leaves out modules drivers may import .*plistlib"):
        _run_spec(monkeypatch)


def test_the_standard_library_is_read_from_its_file_names(tmp_path):
    for relative in (
        "plistlib.py", "json/__init__.py", "json/tool.py", "asyncio/windows_events.py",
        "unittest/case.py", "idlelib/editor.py", "ctypes/test/test_x.py", "sqlite3/tests/t.py",
        "site-packages/httpx/__init__.py", "config-3.12-darwin/x.py", "lib-dynload/readme.py",
        "site.py", "sitecustomize.py",
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    assert standard_library_modules(tmp_path) == ["asyncio.windows_events", "json", "json.tool", "plistlib"]


@pytest.mark.parametrize(("name", "promised"), [
    ("plistlib", True),
    ("xml.dom.minidom", True),
    ("tkinter.ttk", False),
    ("unittest.mock", False),
    ("lib2to3.pgen2", False),
    ("idlelib.idle_test.test_x", False),
    ("ctypes.test.test_bytes", False),
    ("turtle", False),
])
def test_what_of_the_standard_library_a_driver_is_promised(name, promised):
    assert promised_standard_library_module(name) is promised


@pytest.mark.parametrize(("name", "promised"), [
    ("cryptography.hazmat.primitives.ciphers.aead", True),
    ("Cryptodome.Cipher._raw_aes", True),
    ("openavc.drivers.base", True),
    ("croniter.tests.test_croniter", False),
    ("ifaddr.test_ifaddr", False),
    ("Cryptodome.SelfTest.Cipher", False),
    ("aiohttp.pytest_plugin", False),
    ("serial.__main__", False),
    ("openavc.simulator", False),
    ("openavc.simulator.base", False),
    ("fastapi.routing", False),
])
def test_what_a_driver_is_promised(name, promised):
    assert promised_module(name) is promised


def _required_distributions() -> set[str]:
    """requirements.txt's distributions and everything they require."""
    text = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    wanted = {
        re.split(r"[\[=<>!~ ;]", line.strip(), maxsplit=1)[0].lower()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    seen: set[str] = set()
    while wanted:
        name = wanted.pop().replace("_", "-")
        if name in seen:
            continue
        seen.add(name)
        try:
            requires = importlib.metadata.requires(name) or []
        except importlib.metadata.PackageNotFoundError:
            continue
        wanted.update(
            re.split(r"[\[=<>!~ ;()]", r, maxsplit=1)[0].lower()
            for r in requires
            if "extra ==" not in r
        )
    return seen


def test_every_driver_package_is_one_the_platform_installs():
    """A package promised to drivers comes from requirements.txt, directly or
    as what one of its packages needs, so every install type has it."""
    installed = _required_distributions()
    by_import = importlib.metadata.packages_distributions()
    for package in DRIVER_PACKAGES - {"openavc"}:
        distributions = {d.lower().replace("_", "-") for d in by_import.get(package, [])}
        assert distributions & installed, f"'{package}' is not installed by requirements.txt"


def test_the_driver_guide_names_every_package_a_driver_may_import():
    guide = (REPO_ROOT / "docs" / "creating-drivers.md").read_text(encoding="utf-8")
    section = guide.split("### What a Python driver may import", 1)[1].split("\n### ", 1)[0]
    named = set(re.findall(r"`([A-Za-z_][A-Za-z0-9_]*)`", section))
    assert DRIVER_PACKAGES <= named, sorted(DRIVER_PACKAGES - named)
