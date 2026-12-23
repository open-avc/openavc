"""A driver's file is the one that declares its id, whatever it was called.

A browser saves a second download of the same file as "acme_widget (2).py",
and a person renames a starter copy before importing it. An upload used to
keep the name it arrived with, while the Code view, export and uninstall
looked for ``<id>.py``: the driver installed and could not be opened, and a
renamed copy left beside a later ``<id>.py`` shadowed it at the next start
(the first file alphabetically won). One rule now: an upload is saved under
its declared id, every door finds a driver by what each file declares, and
when two files are one driver the one named for its id wins.
"""

import io
import sys
import zipfile
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from openavc.api.routes.drivers import (
    installed_drivers,
    uninstall_driver,
    upload_driver,
    upload_driver_bundle,
)
from openavc.api.models import PythonDriverCreateRequest
from openavc.api.routes.python_drivers import (
    create_python_driver,
    delete_python_driver,
    export_python_driver_bundle,
    get_python_driver_source,
    reload_python_driver_endpoint,
    save_python_driver_source,
)
from openavc.drivers.driver_loader import list_python_drivers, load_python_drivers
from openavc.drivers.registry import get_driver_class, unregister_driver


def _source(mark: str, driver_id: str = "acme_widget") -> str:
    return (
        "from openavc.drivers.base import BaseDriver\n"
        "\n"
        f"MARK = {mark!r}\n"
        "\n"
        "\n"
        "class AcmeWidget(BaseDriver):\n"
        "    async def send_command(self, command, params=None): ...\n"
        "    DRIVER_INFO = {\n"
        f"        'id': {driver_id!r},\n"
        "        'name': 'Acme Widget',\n"
        "        'manufacturer': 'Acme',\n"
        "        'category': 'utility',\n"
        "        'version': '1.0.0',\n"
        "        'transport': 'tcp',\n"
        "    }\n"
        f"    MARK = {mark!r}\n"
    )


@pytest.fixture
def driver_repo(tmp_path, monkeypatch):
    repo = tmp_path / "driver_repo"
    repo.mkdir()
    monkeypatch.setattr("openavc.api.routes.drivers._get_driver_repo_dir", lambda: repo)
    monkeypatch.setattr("openavc.system_config.DRIVER_REPO_DIR", repo)
    return repo


@pytest.fixture(autouse=True)
def stub_engine_wiring(monkeypatch):
    for module in ("openavc.api.routes.python_drivers", "openavc.drivers.driver_change"):
        monkeypatch.setattr(f"{module}.register_driver", lambda cls: None)
    for module in ("drivers", "python_drivers"):
        monkeypatch.setattr(
            f"openavc.api.routes.{module}.restore_driver_registration", lambda driver_id, dirs: False
        )
    monkeypatch.setattr(
        "openavc.api.discovery.refresh_all_device_matches",
        AsyncMock(return_value=None),
        raising=False,
    )
    monkeypatch.setattr(
        "openavc.api.routes.drivers.announce_drivers_changed", AsyncMock(return_value=None)
    )
    yield
    for name in [n for n in sys.modules if n.startswith("openavc_driver_acme_widget")]:
        sys.modules.pop(name, None)
    unregister_driver("acme_widget")


class _Upload:
    def __init__(self, filename: str, data: bytes):
        self.filename = filename
        self._data = data

    async def read(self) -> bytes:
        return self._data


def _request(filename: str, data: bytes) -> MagicMock:
    req = MagicMock()
    req.form = AsyncMock(return_value={"file": _Upload(filename, data)})
    return req


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buf.getvalue()


def _py_files(repo):
    return sorted(p.name for p in repo.glob("*.py"))


# --- the upload doors --------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("arrived_as", ["acme_widget (2).py", "acme-widget-starter.py"])
async def test_an_upload_is_saved_under_its_declared_id(driver_repo, arrived_as):
    result = await upload_driver(_request(arrived_as, _source("new").encode()))

    assert result["driver_id"] == "acme_widget"
    assert result["file"] == "acme_widget.py"
    assert _py_files(driver_repo) == ["acme_widget.py"]
    source = await get_python_driver_source("acme_widget")
    assert "MARK = 'new'" in source["source"]


@pytest.mark.asyncio
async def test_a_yaml_upload_is_saved_under_its_declared_id(driver_repo):
    yaml_text = (
        "id: acme_widget\nname: Acme Widget\nmanufacturer: Acme\ncategory: utility\n"
        "version: 1.0.0\ntransport: tcp\ncommands: {}\n"
    )
    result = await upload_driver(_request("acme_widget (2).avcdriver", yaml_text.encode()))
    assert result["file"] == "acme_widget.avcdriver"
    assert sorted(p.name for p in driver_repo.iterdir()) == ["acme_widget.avcdriver"]


@pytest.mark.asyncio
async def test_a_driver_whose_id_cannot_be_read_keeps_a_safe_name_only(driver_repo):
    with pytest.raises(HTTPException) as refused:
        await upload_driver(_request("not a driver (2).py", b"def broken(:\n"))
    assert refused.value.status_code == 422
    assert _py_files(driver_repo) == []


@pytest.mark.asyncio
async def test_a_bundle_is_saved_under_its_declared_id_with_its_companions(driver_repo):
    bundle = _zip({
        "acme-widget-starter.py": _source("new"),
        "acme-widget-starter_sim.py": "SIM = 1\n",
        "acme-widget-starter_discovery.py": "DISCOVERY = 1\n",
    })
    result = await upload_driver_bundle(_request("acme_widget (7).zip", bundle))

    assert result["driver_id"] == "acme_widget"
    assert result["files"] == [
        "acme_widget.py", "acme_widget_discovery.py", "acme_widget_sim.py",
    ]
    assert _py_files(driver_repo) == result["files"]


@pytest.mark.asyncio
async def test_an_upload_replaces_a_renamed_copy_and_keeps_its_simulator(driver_repo):
    (driver_repo / "acme-widget-starter.py").write_text(_source("old"), encoding="utf-8")
    (driver_repo / "acme-widget-starter_sim.py").write_text("SIM = 1\n", encoding="utf-8")

    await upload_driver(_request("acme_widget.py", _source("new").encode()))

    assert _py_files(driver_repo) == ["acme_widget.py", "acme_widget_sim.py"]
    assert (driver_repo / "acme_widget_sim.py").read_text(encoding="utf-8") == "SIM = 1\n"


# --- an install made before uploads were named by id --------------------------


@pytest.mark.asyncio
async def test_a_renamed_install_opens_saves_exports_and_deletes_by_its_id(driver_repo):
    renamed = driver_repo / "acme-widget-starter.py"
    renamed.write_text(_source("old"), encoding="utf-8")
    (driver_repo / "acme-widget-starter_sim.py").write_text("SIM = 1\n", encoding="utf-8")

    opened = await get_python_driver_source("acme_widget")
    assert opened["filename"] == "acme-widget-starter.py"

    saved = await save_python_driver_source("acme_widget", {"source": _source("edited")})
    assert saved["status"] == "saved"
    assert "MARK = 'edited'" in renamed.read_text(encoding="utf-8")

    exported = await export_python_driver_bundle("acme_widget")
    names = sorted(zipfile.ZipFile(io.BytesIO(exported.body)).namelist())
    assert names == ["acme_widget.py", "acme_widget_sim.py"]

    deleted = await delete_python_driver("acme_widget")
    assert deleted["removed_companions"] == ["acme-widget-starter_sim.py"]
    assert _py_files(driver_repo) == []


@pytest.mark.asyncio
async def test_half_written_source_stays_the_driver_its_name_says(driver_repo):
    (driver_repo / "acme_widget.py").write_text("class AcmeWidget(:\n", encoding="utf-8")
    opened = await get_python_driver_source("acme_widget")
    assert opened["filename"] == "acme_widget.py"


@pytest.mark.asyncio
async def test_two_renamed_copies_open_the_one_that_loads_and_are_deleted_together(driver_repo):
    """Neither is named for the id, so the first by name is the copy that
    loads, lists and opens."""
    (driver_repo / "copy-one.py").write_text(_source("one"), encoding="utf-8")
    (driver_repo / "copy-two.py").write_text(_source("two"), encoding="utf-8")

    opened = await get_python_driver_source("acme_widget")
    assert opened["source"] == _source("one")

    await delete_python_driver("acme_widget")
    assert _py_files(driver_repo) == []


@pytest.mark.asyncio
async def test_uninstall_removes_every_copy(driver_repo):
    (driver_repo / "acme-widget-starter.py").write_text(_source("old"), encoding="utf-8")
    (driver_repo / "acme_widget.py").write_text(_source("new"), encoding="utf-8")
    (driver_repo / "acme_widget_sim.py").write_text("SIM = 1\n", encoding="utf-8")

    await uninstall_driver("acme_widget")
    assert _py_files(driver_repo) == []


# --- what loads ----------------------------------------------------------------


def test_the_copy_named_for_its_id_loads_and_lists(driver_repo):
    # "acme-widget-starter.py" sorts before "acme_widget.py", and the first
    # file alphabetically used to win.
    (driver_repo / "acme-widget-starter.py").write_text(_source("old"), encoding="utf-8")
    (driver_repo / "acme_widget.py").write_text(_source("new"), encoding="utf-8")

    assert load_python_drivers([driver_repo]) == 1
    assert get_driver_class("acme_widget").MARK == "new"

    listed = [d for d in list_python_drivers([driver_repo]) if d["id"] == "acme_widget"]
    assert [d["filename"] for d in listed] == ["acme_widget.py"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_id",
    ["..", "../acme_widget", "sub/acme_widget", "sub\\acme_widget", "D:acme_widget",
     "acme.widget", "acme_widget\n"],
)
async def test_an_id_that_is_not_a_plain_name_is_refused_by_every_door(
    driver_repo, tmp_path, bad_id
):
    """A Python driver's id becomes a file name in driver_repo/, so only
    letters, digits, ``_`` and ``-`` reach the disk; a driver sitting just
    outside the repo is neither read nor touched."""
    outside = tmp_path / "acme_widget.py"
    outside.write_text(_source("outside"), encoding="utf-8")

    for door in (
        lambda: get_python_driver_source(bad_id),
        lambda: save_python_driver_source(bad_id, {"source": _source("edited")}),
        lambda: export_python_driver_bundle(bad_id),
        lambda: delete_python_driver(bad_id),
    ):
        with pytest.raises(HTTPException) as refused:
            await door()
        assert refused.value.status_code == 400
    assert "MARK = 'outside'" in outside.read_text(encoding="utf-8")


# --- a removed file's module goes with it ---------------------------------------


@pytest.mark.asyncio
async def test_deleting_a_python_driver_drops_each_copy_s_module(driver_repo):
    import types

    (driver_repo / "copy-one.py").write_text(_source("one"), encoding="utf-8")
    (driver_repo / "copy-two.py").write_text(_source("two"), encoding="utf-8")
    names = ["openavc_driver_copy-one", "openavc_driver_copy-two", "openavc_driver_unrelated"]
    for name in names:
        sys.modules[name] = types.ModuleType(name)
    try:
        await delete_python_driver("acme_widget")
        assert [name for name in names if name in sys.modules] == ["openavc_driver_unrelated"]
    finally:
        for name in names:
            sys.modules.pop(name, None)


@pytest.mark.asyncio
async def test_an_upload_drops_the_replaced_copy_s_module(driver_repo):
    import types

    (driver_repo / "acme-widget-starter.py").write_text(_source("old"), encoding="utf-8")
    sys.modules["openavc_driver_acme-widget-starter"] = types.ModuleType("stale")
    try:
        await upload_driver(_request("acme_widget.py", _source("new").encode()))
        assert "openavc_driver_acme-widget-starter" not in sys.modules
        assert "MARK = 'new'" in sys.modules["openavc_driver_acme_widget"].__loader__.get_source(
            "openavc_driver_acme_widget"
        )
    finally:
        sys.modules.pop("openavc_driver_acme-widget-starter", None)


# --- a file the loader passes over is no driver ------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["acme_widget_discovery", "acme_widget_sim", "_acme_shared"])
@pytest.mark.parametrize(
    "door",
    [
        get_python_driver_source,
        lambda name: save_python_driver_source(name, {"source": "# replaced\n"}),
        reload_python_driver_endpoint,
        export_python_driver_bundle,
        delete_python_driver,
    ],
    ids=["read", "save", "reload", "export", "delete"],
)
async def test_a_companion_s_name_opens_nothing_in_the_code_view(driver_repo, door, name):
    """A driver's simulator, its discovery file and a shared helper are never
    drivers, so no Code view door reaches one by its name."""
    (driver_repo / "acme_widget.py").write_text(_source("main"), encoding="utf-8")
    (driver_repo / f"{name}.py").write_text("# as it was\n", encoding="utf-8")

    with pytest.raises(HTTPException) as refused:
        await door(name)

    assert (refused.value.status_code, refused.value.detail) == (
        404, f"Python driver '{name}' not found"
    )
    assert (driver_repo / f"{name}.py").read_text(encoding="utf-8") == "# as it was\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["acme_widget_discovery", "acme_widget_sim", "_acme_shared"])
@pytest.mark.parametrize("door", ["upload", "bundle", "create"])
async def test_a_python_driver_the_loader_would_pass_over_is_refused(driver_repo, door, name):
    """Saved under such an id, the driver would run until the next start, when
    the loader passes over its file, and take the place of the file that has
    the name."""
    (driver_repo / f"{name}.py").write_text("# as it was\n", encoding="utf-8")
    source = _source("new", name)

    with pytest.raises(HTTPException) as refused:
        if door == "upload":
            await upload_driver(_request("mine.py", source.encode()))
        elif door == "bundle":
            await upload_driver_bundle(_request("mine.zip", _zip({"mine.py": source})))
        else:
            await create_python_driver(PythonDriverCreateRequest(id=name, source=source))

    assert refused.value.status_code == (400 if door == "create" else 422)
    assert refused.value.detail.startswith(f"A Python driver cannot be saved as {name}.py: ")
    assert _py_files(driver_repo) == [f"{name}.py"]
    assert (driver_repo / f"{name}.py").read_text(encoding="utf-8") == "# as it was\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["acme_widget_sim", "_acme_widget"])
async def test_a_definition_may_have_a_name_a_python_driver_may_not(driver_repo, name):
    """The loader reads every definition, so Uninstall finds each one."""
    body = f"id: {name}\nname: Acme Widget\ntransport: tcp\n".encode()
    (driver_repo / f"{name}.avcdriver").write_bytes(body)
    assert [row["id"] for row in installed_drivers(driver_repo)] == [name]

    await uninstall_driver(name)

    assert list(driver_repo.iterdir()) == []


_YAML = "id: acme_widget\nname: Acme Widget\ntransport: tcp\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("served_by", ["acme_widget.avcdriver", "renamed.avcdriver", "renamed.py"])
@pytest.mark.parametrize("new_id", ["acme_widget", "acme_other"])
async def test_new_driver_never_takes_an_id_another_file_serves(driver_repo, served_by, new_id):
    """The new file would serve the id over the installed driver, whose devices
    would be on it from then on. The id in the source counts as well as the
    one typed."""
    body = _YAML if served_by.endswith(".avcdriver") else _source("installed")
    (driver_repo / served_by).write_text(body, encoding="utf-8")

    with pytest.raises(HTTPException) as refused:
        await create_python_driver(PythonDriverCreateRequest(id=new_id, source=_source("new")))

    assert (refused.value.status_code, refused.value.detail) == (
        409, 'Another driver named "acme_widget" already exists. Choose a different ID.'
    )
    assert [p.name for p in driver_repo.iterdir()] == [served_by]


@pytest.mark.asyncio
async def test_a_file_that_does_not_load_keeps_no_id_from_a_new_driver(driver_repo):
    (driver_repo / "acme_widget.avcdriver").write_text("id: acme_widget\n", encoding="utf-8")

    created = await create_python_driver(
        PythonDriverCreateRequest(id="acme_widget", source=_source("new"))
    )

    assert created == {"status": "created", "driver_id": "acme_widget"}
    assert _py_files(driver_repo) == ["acme_widget.py"]
