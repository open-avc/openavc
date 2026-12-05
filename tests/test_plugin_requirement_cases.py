"""A plugin's requirements install the same release with pip and when frozen.

A checkout installs a plugin's requirements with pip; a frozen build cannot
run pip and fetches wheels from PyPI itself (``core/plugin_wheels.py``, asking
``core/plugin_requirements.py``). ``fixtures/plugin_requirement_cases.json``
lists requirement strings, the releases on offer, and the release pip
installs. Each case runs here twice: through pip, from a local index holding
those releases, so the recorded answer is pip's own; and through the frozen
install's whole loop, against a fake PyPI, so the frozen build installs it.
Its trees do the same for packages that depend on others: which of a
package's dependencies apply here, for the extras asked of it, and so every
distribution that is installed.
"""

import importlib.metadata
import json
import subprocess
import sys
import zipfile
from contextlib import asynccontextmanager
from html import escape
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from openavc.core import plugin_wheels
from openavc.core.plugin_wheels import _install_deps_from_pypi

CASES_PATH = Path(__file__).parent / "fixtures" / "plugin_requirement_cases.json"
_CORPUS = json.loads(CASES_PATH.read_text(encoding="utf-8"))


# ──── Wheels and indexes ────


def _release(entry: str | dict) -> dict:
    """A case's release: a version, or a version with what PyPI says of its
    files (yanked, Requires-Python, the wheel's tag) and what its METADATA
    says (Requires-Dist, Provides-Extra)."""
    release = {"version": entry} if isinstance(entry, str) else dict(entry)
    release.setdefault("yanked", False)
    release.setdefault("requires_python", None)
    release.setdefault("tag", "py3-none-any")
    release.setdefault("requires", ())
    release.setdefault("provides", ("fast",))
    return release


CASES = [
    {**case, "releases": [_release(r) for r in case.get("releases", _CORPUS["releases"])]}
    for case in _CORPUS["cases"]
]
CASE_IDS = [f"{case['requirement']} ({case['shows']})" for case in CASES]

TREES = [
    {
        **tree,
        "projects": {
            name: [_release(r) for r in releases]
            for name, releases in tree["projects"].items()
        },
    }
    for tree in _CORPUS["trees"]
]
TREE_IDS = [f"{' + '.join(tree['requirements'])} ({tree['shows']})" for tree in TREES]


def _wheel_name(name: str, release: dict) -> str:
    return f"{name.replace('-', '_')}-{release['version']}-{release['tag']}.whl"


def _wheel(name: str, release: dict) -> bytes:
    """A minimal valid pure-Python wheel."""
    module = name.replace("-", "_")
    info = f"{module}-{release['version']}.dist-info"
    metadata = [
        "Metadata-Version: 2.1",
        f"Name: {name}",
        f"Version: {release['version']}",
        *(f"Provides-Extra: {extra}" for extra in release["provides"]),
        *(f"Requires-Dist: {req}" for req in release["requires"]),
    ]
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as whl:
        whl.writestr(f"{module}/__init__.py", "")
        whl.writestr(f"{info}/METADATA", "\n".join(metadata) + "\n")
        whl.writestr(
            f"{info}/WHEEL",
            "Wheel-Version: 1.0\nGenerator: tests\nRoot-Is-Purelib: true\n"
            f"Tag: {release['tag']}\n",
        )
        whl.writestr(f"{info}/RECORD", "")
    return buf.getvalue()


def _local_index(root: Path, projects: dict[str, list[dict]]) -> Path:
    """A PEP 503 index on disk offering each project's releases."""
    files = root / "files"
    files.mkdir()
    for project_name, releases in projects.items():
        project = root / "simple" / project_name
        project.mkdir(parents=True)
        links = []
        for release in releases:
            name = _wheel_name(project_name, release)
            (files / name).write_bytes(_wheel(project_name, release))
            attrs = ' data-yanked=""' if release["yanked"] else ""
            if release["requires_python"]:
                attrs += f' data-requires-python="{escape(release["requires_python"])}"'
            links.append(f'<a href="{escape((files / name).as_uri())}"{attrs}>{escape(name)}</a>')
        (project / "index.html").write_text(
            "<!DOCTYPE html><html><body>\n" + "\n".join(links) + "\n</body></html>\n",
            encoding="utf-8",
        )
    return root / "simple"


def _pip_report(
    requirements: list[str], projects: dict[str, list[dict]], tmp_path: Path, *pip_args: str
) -> dict[str, str]:
    """Each distribution pip would install for ``requirements``, by name."""
    index = _local_index(tmp_path, projects)
    report = tmp_path / "report.json"
    proc = subprocess.run(
        [
            sys.executable, "-m", "pip", "install",
            "--isolated", "--disable-pip-version-check", "--no-cache-dir",
            "--dry-run", "--ignore-installed", *pip_args,
            # A frozen build installs wheels only.
            "--only-binary", ":all:",
            "--index-url", index.as_uri(),
            "--report", str(report),
            *requirements,
        ],
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0:
        # pip's one way of installing nothing that is not a success.
        assert "No matching distribution found" in proc.stderr, proc.stderr
        return {}
    installs = json.loads(report.read_text(encoding="utf-8"))["install"]
    return {
        canonicalize_name(entry["metadata"]["name"]): entry["metadata"]["version"]
        for entry in installs
    }


def _pip_installs(requirement: str, releases: list[dict], tmp_path: Path) -> str | None:
    """The acme-widget release pip would install for ``requirement``, or None."""
    installs = _pip_report([requirement], {"acme-widget": releases}, tmp_path, "--no-deps")
    assert set(installs) <= {"acme-widget"}, installs
    return installs.get("acme-widget")


# ──── The frozen install, against a fake PyPI ────


class _FakePyPI:
    """Serves PyPI's project JSON for the projects it holds, 404 for others."""

    def __init__(self, projects: dict[str, list[str | dict]]):
        self.projects = {
            name: [_release(entry) for entry in releases]
            for name, releases in projects.items()
        }
        self.asked: list[str] = []
        self.wheels: dict[str, bytes] = {}

    def _project_json(self, name: str) -> dict:
        releases = {}
        for release in self.projects[name]:
            filename = _wheel_name(name, release)
            url = f"https://files.example.invalid/{filename}"
            self.wheels[url] = _wheel(name, release)
            releases[release["version"]] = [{
                "packagetype": "bdist_wheel",
                "filename": filename,
                "url": url,
                "yanked": release["yanked"],
                "requires_python": release["requires_python"],
            }]
        # PyPI's "latest": the newest final release, or the newest of all
        # when there is none.
        versions = [Version(v) for v in releases]
        finals = [v for v in versions if not v.is_prerelease]
        latest = str(max(finals or versions))
        return {"info": {"version": latest}, "releases": releases}

    async def get(self, url: str):
        self.asked.append(url)
        name = url.split("/pypi/", 1)[1].split("/", 1)[0]
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        if name in self.projects:
            resp.status_code = 200
            resp.json.return_value = self._project_json(name)
        else:
            resp.status_code = 404
        return resp

    async def download(self, _client, url: str, *, label: str) -> bytes:
        return self.wheels[url]


async def _frozen_install(requirements: list[str], pypi: _FakePyPI, deps_dir: Path) -> dict[str, str]:
    """Run the frozen install loop; return each distribution in ``deps_dir``
    afterwards, by name, with its version."""

    @asynccontextmanager
    async def _client(**_kwargs):
        yield pypi

    deps_dir.mkdir(exist_ok=True)
    with (
        patch.object(plugin_wheels, "internet_client", _client),
        patch.object(plugin_wheels, "_download_capped", pypi.download),
    ):
        await _install_deps_from_pypi(requirements, deps_dir, "acme_plugin")
    installed = {}
    for info in deps_dir.glob("*.dist-info"):
        name, version = info.name[: -len(".dist-info")].rsplit("-", 1)
        installed[canonicalize_name(name)] = version
    return installed


# ──── The case list ────


#: The first pip whose answers the list records: before it, pip's own copy of
#: packaging falls back to a pre-release only for a bare name.
PIP_FLOOR = Version("26.0")


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_pip_installs_the_recorded_release(case, tmp_path):
    pip_version = Version(importlib.metadata.version("pip"))
    if pip_version < PIP_FLOOR:
        pytest.skip(
            f"pip {pip_version} is older than {PIP_FLOOR}, whose answers this list "
            "records; `python -m pip install --upgrade pip` runs this half"
        )
    assert _pip_installs(case["requirement"], case["releases"], tmp_path) == case["pip"]


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
async def test_the_frozen_install_installs_the_release_pip_does(case, tmp_path):
    pypi = _FakePyPI({"acme-widget": case["releases"]})
    installed = await _frozen_install([case["requirement"]], pypi, tmp_path / ".deps")
    expected = {} if case["pip"] is None else {"acme-widget": case["pip"]}
    assert installed == expected


@pytest.mark.parametrize("tree", TREES, ids=TREE_IDS)
def test_pip_installs_the_recorded_tree(tree, tmp_path):
    pip_version = Version(importlib.metadata.version("pip"))
    if pip_version < PIP_FLOOR:
        pytest.skip(
            f"pip {pip_version} is older than {PIP_FLOOR}, whose answers this list "
            "records; `python -m pip install --upgrade pip` runs this half"
        )
    assert _pip_report(tree["requirements"], tree["projects"], tmp_path) == tree["pip"]


@pytest.mark.parametrize("tree", TREES, ids=TREE_IDS)
async def test_the_frozen_install_installs_the_tree_pip_does(tree, tmp_path):
    pypi = _FakePyPI(tree["projects"])
    installed = await _frozen_install(tree["requirements"], pypi, tmp_path / ".deps")
    assert installed == tree["pip"]


def test_the_case_list_reaches_every_kind_of_answer():
    """A list whose answers were all one kind would pass a resolver that
    ignored the specifier, the marker or the pre-release rule."""
    answers = {case["pip"] for case in CASES}
    assert None in answers
    assert any(case["pip"] and "rc" in case["pip"] for case in CASES)
    assert len(answers - {None}) >= 4
    # And a tree list whose answers were all one size would pass a reader
    # that took every dependency, or none.
    sizes = {len(tree["pip"]) for tree in TREES}
    assert {1, 2, 3} <= sizes


# ──── What only the frozen install does ────


async def test_a_requirement_whose_marker_fails_never_asks_pypi(tmp_path):
    pypi = _FakePyPI({"acme-widget": ["1.0"]})
    installed = await _frozen_install(
        ['acme-widget; python_version < "3"'], pypi, tmp_path / ".deps"
    )
    assert installed == {}
    assert pypi.asked == []


async def test_a_dependency_in_the_parenthesised_form_installs_in_range(tmp_path):
    """A wheel's Requires-Dist may use the older ``name (>=1.0,<2.0)`` form."""
    pypi = _FakePyPI({
        "acme-widget": [{"version": "1.0", "requires": ("acme-gadget (>=1.0,<2.0)",)}],
        "acme-gadget": ["0.9", "1.4", "2.0"],
    })
    installed = await _frozen_install(["acme-widget"], pypi, tmp_path / ".deps")
    assert installed == {"acme-widget": "1.0", "acme-gadget": "1.4"}


async def test_an_invalid_requirement_is_skipped_and_the_rest_install(tmp_path):
    pypi = _FakePyPI({"acme-widget": ["1.0"]})
    installed = await _frozen_install(["acme-gizmo>=", "acme-widget"], pypi, tmp_path / ".deps")
    assert installed == {"acme-widget": "1.0"}


async def test_a_dependency_naming_a_download_address_is_not_fetched(tmp_path):
    pypi = _FakePyPI({
        "acme-widget": [{
            "version": "1.0",
            "requires": ("acme-gadget @ https://example.invalid/acme_gadget-1.0-py3-none-any.whl",),
        }],
        "acme-gadget": ["1.0"],
    })
    installed = await _frozen_install(["acme-widget"], pypi, tmp_path / ".deps")
    assert installed == {"acme-widget": "1.0"}
    assert not any("acme-gadget" in url for url in pypi.asked)


async def test_an_invalid_dependency_is_skipped_and_the_rest_install(tmp_path):
    pypi = _FakePyPI({
        "acme-widget": [{"version": "1.0", "requires": ("acme-gizmo>=", "acme-gadget")}],
        "acme-gadget": ["1.0"],
        "acme-gizmo": ["1.0"],
    })
    installed = await _frozen_install(["acme-widget"], pypi, tmp_path / ".deps")
    assert installed == {"acme-widget": "1.0", "acme-gadget": "1.0"}


#: A marker that reads as one but cannot be evaluated: ``~=`` compares
#: versions, and "x" is not one.
UNEVALUABLE = 'python_version ~= "x"'


async def test_a_requirement_whose_marker_cannot_be_evaluated_is_skipped(tmp_path):
    pypi = _FakePyPI({"acme-widget": ["1.0"], "acme-gizmo": ["1.0"]})
    installed = await _frozen_install(
        [f"acme-gizmo; {UNEVALUABLE}", "acme-widget"], pypi, tmp_path / ".deps"
    )
    assert installed == {"acme-widget": "1.0"}


async def test_a_dependency_whose_marker_cannot_be_evaluated_is_skipped(tmp_path):
    pypi = _FakePyPI({
        "acme-widget": [{"version": "1.0", "requires": (f"acme-gizmo; {UNEVALUABLE}", "acme-gadget")}],
        "acme-gadget": ["1.0"],
        "acme-gizmo": ["1.0"],
    })
    installed = await _frozen_install(["acme-widget"], pypi, tmp_path / ".deps")
    assert installed == {"acme-widget": "1.0", "acme-gadget": "1.0"}


async def test_an_extra_of_a_package_installed_earlier_brings_its_dependencies(tmp_path):
    """The plugins share one .deps folder: a package another plugin installed
    is not fetched again, but an extra asked of it now still installs what
    that extra needs, read from the copy already there."""
    deps_dir = tmp_path / ".deps"
    widget = {"version": "1.0", "requires": ('acme-gadget; extra == "fast"',)}
    pypi = _FakePyPI({"acme-widget": [widget], "acme-gadget": ["1.0"]})
    assert await _frozen_install(["acme-widget"], pypi, deps_dir) == {"acme-widget": "1.0"}

    pypi.asked.clear()
    installed = await _frozen_install(["acme-widget[fast]"], pypi, deps_dir)
    assert installed == {"acme-widget": "1.0", "acme-gadget": "1.0"}
    assert not any("acme-widget" in url for url in pypi.asked)


async def test_a_response_without_a_release_list_offers_the_latest_release():
    """PyPI's project JSON may come without ``releases``; ``urls`` then holds
    the latest release's files, and the specifier still decides."""
    filename = _wheel_name("acme-widget", _release("2.0"))
    url = f"https://files.example.invalid/{filename}"
    resp = MagicMock(status_code=200)
    resp.json.return_value = {
        "info": {"version": "2.0"},
        "urls": [{"packagetype": "bdist_wheel", "filename": filename, "url": url}],
    }
    client = MagicMock()
    client.get = AsyncMock(return_value=resp)

    found = await plugin_wheels._find_best_wheel(client, Requirement("acme-widget"))
    assert found == (url, filename)
    found = await plugin_wheels._find_best_wheel(client, Requirement("acme-widget<2"))
    assert found == (None, None)


@pytest.mark.parametrize(
    ("platform_tags", "chosen"),
    [
        (["win_amd64", "any"], "native-windows"),
        (["manylinux_2_28_x86_64", "manylinux_2_17_x86_64", "linux_x86_64", "any"], "native-linux"),
        (["any"], "pure"),
    ],
)
def test_the_wheel_chosen_is_the_one_for_this_machine(platform_tags, chosen):
    """Of one release's files, a wheel built for this interpreter and
    platform first, a pure-Python one next; an sdist or another Python's
    wheel never."""
    files = [
        {"packagetype": "sdist", "filename": "acme_widget-1.0.tar.gz", "url": "sdist"},
        {"packagetype": "bdist_wheel", "filename": "acme_widget-1.0-cp311-cp311-win_amd64.whl", "url": "other-python"},
        {"packagetype": "bdist_wheel", "filename": "acme_widget-1.0-py3-none-any.whl", "url": "pure"},
        {"packagetype": "bdist_wheel", "filename": "acme_widget-1.0-cp312-cp312-win_amd64.whl", "url": "native-windows"},
        {
            "packagetype": "bdist_wheel",
            "filename": "acme_widget-1.0-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
            "url": "native-linux",
        },
    ]
    url, _name = plugin_wheels._best_wheel(files, ("cp312", "cp312", platform_tags))
    assert url == chosen


@pytest.mark.parametrize(
    ("machine", "mac_version", "chosen"),
    [
        ("arm64", "15.3.1", "mac-arm64"),
        ("x86_64", "13.6", "mac-universal2"),
        # A Python built for an older SDK reports macOS 11 and later as 10.16.
        ("arm64", "10.16", "mac-arm64"),
    ],
)
def test_a_mac_takes_the_wheel_built_for_it(machine, mac_version, chosen):
    """On macOS the platform's own wheels count, the native one before a
    pure-Python one, as pip ranks them."""
    files = [
        {"packagetype": "bdist_wheel", "filename": "acme_widget-1.0-py3-none-any.whl", "url": "pure"},
        {"packagetype": "bdist_wheel", "filename": "acme_widget-1.0-cp312-cp312-win_amd64.whl", "url": "windows"},
        {"packagetype": "bdist_wheel", "filename": "acme_widget-1.0-cp312-cp312-macosx_11_0_arm64.whl", "url": "mac-arm64"},
        {"packagetype": "bdist_wheel", "filename": "acme_widget-1.0-cp312-cp312-macosx_10_9_universal2.whl", "url": "mac-universal2"},
    ]
    with (
        patch.object(plugin_wheels.platform_mod, "system", return_value="Darwin"),
        patch.object(plugin_wheels.platform_mod, "machine", return_value=machine),
        patch.object(
            plugin_wheels.platform_mod, "mac_ver", return_value=(mac_version, ("", "", ""), machine)
        ),
    ):
        platform_tags = plugin_wheels._get_platform_tags()
    assert platform_tags[-1] == "any"
    url, _name = plugin_wheels._best_wheel(files, ("cp312", "cp312", platform_tags))
    assert url == chosen
