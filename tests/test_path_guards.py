"""The path guards, and the code-scanning model that names them.

``utils/paths.safe_path_within`` is the containment check every caller asks
before a name from outside becomes a path: inside its base, it answers the
resolved path; out of it by ``..``, an absolute path, a link or a sibling
folder that only shares the base's spelling, it answers None.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from openavc.utils.paths import safe_path_within


@pytest.fixture
def base(tmp_path: Path) -> Path:
    folder = tmp_path / "base"
    (folder / "inner").mkdir(parents=True)
    (folder / "inner" / "a.txt").write_text("a")
    return folder


def test_a_name_inside_is_answered_resolved(base: Path):
    assert safe_path_within(base, "inner/a.txt") == (base / "inner" / "a.txt").resolve()


def test_a_name_that_does_not_exist_yet_is_answered_too(base: Path):
    assert safe_path_within(base, "inner/new.txt") == (base / "inner" / "new.txt").resolve()


@pytest.mark.parametrize("name", ["", ".", "inner/.."])
def test_the_base_itself_is_inside(base: Path, name: str):
    assert safe_path_within(base, name) == base.resolve()


@pytest.mark.parametrize("name", ["..", "../x", "inner/../../x", "../base2/x"])
def test_a_name_that_climbs_out_is_refused(base: Path, name: str):
    (base.parent / "base2").mkdir(exist_ok=True)
    assert safe_path_within(base, name) is None


def test_a_sibling_that_only_shares_the_spelling_is_refused(base: Path):
    sibling = base.parent / "base-sibling"
    sibling.mkdir()
    assert safe_path_within(base, str(sibling / "x")) is None


def test_an_absolute_path_outside_is_refused(base: Path):
    assert safe_path_within(base, str(base.parent / "elsewhere.txt")) is None


def test_an_absolute_path_inside_is_answered(base: Path):
    inside = base / "inner" / "a.txt"
    assert safe_path_within(base, str(inside)) == inside.resolve()


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symlinks need privileges on Windows")
def test_a_link_inside_that_leads_out_is_refused(base: Path):
    outside = base.parent / "outside"
    outside.mkdir()
    (base / "leak").symlink_to(outside, target_is_directory=True)
    assert safe_path_within(base, "leak/x") is None


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symlinks need privileges on Windows")
def test_a_base_that_is_itself_a_link_still_holds_its_own_files(base: Path):
    linked = base.parent / "linked"
    linked.symlink_to(base, target_is_directory=True)
    assert safe_path_within(linked, "inner/a.txt") == (base / "inner" / "a.txt").resolve()
    assert safe_path_within(linked, "../outside") is None


def test_the_answer_is_a_path(base: Path):
    assert isinstance(safe_path_within(base, "inner"), Path)


# --- The code-scanning model ------------------------------------------------------

REPO = Path(__file__).resolve().parent.parent
PACKAGE = REPO / "openavc"
MODEL = REPO / ".github/codeql/extensions/openavc-path-guards/models/path-guards.model.yml"


def _modeled() -> list[tuple[str, str]]:
    """Each modeled check as (module, function), read off its row's path."""
    import re

    import yaml

    rows = yaml.safe_load(MODEL.read_text(encoding="utf-8"))["extensions"][0]["data"]
    found = []
    for package, path, kind in rows:
        assert (package, kind) == ("openavc", "path-injection"), path
        members = re.findall(r"Member\[(\w+)\]", path)
        assert path == "".join(f"Member[{m}]." for m in members) + "ReturnValue", path
        found.append((".".join(["openavc", *members[:-1]]), members[-1]))
    return found


def test_every_row_names_a_check_that_exists():
    import importlib

    for module, function in _modeled():
        assert callable(getattr(importlib.import_module(module), function, None)), (module, function)


def _misses(source: str, module: str, function: str, own: bool) -> list[str]:
    """Each place in ``source`` that reaches ``function`` in a way the model
    cannot match: a relative import, or (``own``) a call inside its module."""
    import ast

    tree = ast.parse(source)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level and any(
                alias.name == function for alias in node.names):
            found.append(f"{node.lineno} relative import of {function}")
        if own and isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == function:
            found.append(f"{node.lineno} call inside {module}")
    return found


def test_every_check_is_reached_the_way_the_model_matches():
    modeled = _modeled()
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        dotted = ".".join(path.relative_to(REPO).with_suffix("").parts)
        source = path.read_text(encoding="utf-8")
        for module, function in modeled:
            if function in source:
                found += [f"{path.relative_to(REPO)}:{miss}"
                          for miss in _misses(source, module, function, dotted == module)]
    assert not found, (
        "code scanning matches these checks only through an absolute import from "
        f"another module (.github/codeql/extensions/openavc-path-guards): {found}"
    )


def test_the_sweep_sees_a_miss():
    stray = (
        "from ..utils.paths import sanitize_id\n"
        "def sanitize_id_twice(x):\n"
        "    return sanitize_id(sanitize_id(x))\n"
    )
    assert _misses(stray, "openavc.utils.paths", "sanitize_id", own=True) == [
        "1 relative import of sanitize_id", "3 call inside openavc.utils.paths",
        "3 call inside openavc.utils.paths"]


@pytest.mark.parametrize("given,answered", [
    ("acme_widget", "acme_widget"), ("Acme-Widget2", "Acme-Widget2"),
    ("../acme", None), ("acme/widget", None), ("acme_widget\n", None), ("", None), (None, None),
])
def test_a_driver_file_stem_is_handed_back_only_when_it_may_name_a_file(given, answered):
    from openavc.core.checked_names import checked_driver_file_stem

    assert checked_driver_file_stem(given) == answered


@pytest.mark.parametrize("given,answered", [
    ("acme_widget", "acme_widget"), ("Acme", None), ("acme-widget", None),
    ("../acme", None), ("acme\n", None), ("", None), (7, None),
])
def test_a_plugin_id_is_handed_back_only_when_it_is_one(given, answered):
    from openavc.core.checked_names import checked_plugin_id

    assert checked_plugin_id(given) == answered


def test_sanitize_id_is_the_one_the_library_uses():
    from openavc.core import project_library
    from openavc.utils import paths

    assert project_library.sanitize_id is paths.sanitize_id


@pytest.mark.parametrize("given,answered", [
    ("acme widget.png", "acme widget.png"), ("acme.png", "acme.png"), ("acme", "acme"),
    ("../acme.png", None), ("acme/b.png", None), ("acme\\b.png", None), ("C:acme.png", None),
    ("acme\x00.png", None), ("", None), (".", None), ("..", None), (None, None),
])
def test_a_file_name_is_handed_back_only_when_it_is_one_plain_name(given, answered):
    from openavc.core.checked_names import checked_file_name

    assert checked_file_name(given) == answered


def test_a_name_pattern_is_asked_where_it_is_written():
    """One pattern handed through the shared check for every caller is what
    code scanning cannot follow: it flags the pattern for every caller's text."""
    import inspect

    from openavc.core import checked_names

    assert list(inspect.signature(checked_names.checked_file_name).parameters) == ["text"]


def test_a_name_holding_a_nul_is_refused(base: Path):
    assert safe_path_within(base, "inner/\x00.txt") is None


@pytest.mark.parametrize("name", [
    "\\\\192.0.2.66\\share\\a.png", "//192.0.2.66/share/a.png", "\\\\?\\UNC\\192.0.2.66\\share\\a", "D:\\a.png",
])
def test_on_windows_another_computer_or_drive_is_never_looked_up(monkeypatch, name):
    """Resolving \\\\host\\share makes Windows connect to that host and sign in
    to it, so a panel asking for such a picture is refused before that."""
    import ntpath
    from types import SimpleNamespace

    looked_up: list[str] = []

    def realpath(path):
        looked_up.append(str(path))
        return ntpath.normpath(str(path))

    windows = SimpleNamespace(join=ntpath.join, splitdrive=ntpath.splitdrive, realpath=realpath)
    monkeypatch.setattr("openavc.utils.paths.os", SimpleNamespace(path=windows, sep="\\"))

    assert safe_path_within("C:\\OpenAVC\\assets", name) is None
    assert looked_up == ["C:\\OpenAVC\\assets"]
    assert safe_path_within("C:\\OpenAVC\\assets", "rooms/a.png") is not None
