"""A driver file is read once for as long as it stays the same, off the event
loop, and never answered from an older copy of itself.

The case this holds closed: opening Drivers > Installed, or installing one
driver with the Programmer open, parsed every driver file installed, several
times each, on the server's event loop. No press reached a device until it was
done, and with the whole catalog installed an appliance panel took the server
for hung and restarted it.

Three things are held here. One reading per content (``driver_readings``),
whatever asks. No reading of the library on the event loop's own thread, at
the lists, the doors and a project's load. And no stale answer: what is kept
goes by the file's bytes, so an edit that keeps the size and the date is seen.
"""

# The route tests' fixtures (env) are shared, so each test that takes one
# names the import again.
# ruff: noqa: F811

from __future__ import annotations

import os
import sys
import threading
from types import SimpleNamespace

import pytest

from openavc import system_config
from openavc.api.models import DriverDefinitionRequest
from openavc.api.routes import driver_definitions as DEFINITIONS
from openavc.api.routes import drivers as DRIVERS
from openavc.api.routes import python_drivers as PYTHON
from openavc.cloud.tools.driver_tools import _issues
from openavc.core import whole_project
from openavc.core.project_reconcile import ProjectReconcileMixin
from openavc.drivers import (
    driver_loader,
    driver_readings,
    plugin_drivers,
    python_modules,
    refused_files,
    registry,
)
from tests.test_driver_definition_routes_pins import WIDGET, Env, env  # noqa: F401  (fixtures)

DEFINITION = "id: {id}\nname: {name}\ntransport: tcp\nversion: 1.0.0\n"
PYTHON_DRIVER = (
    "from openavc.drivers.base import BaseDriver\n\n\n"
    "class AcmeWidget(BaseDriver):\n"
    "    async def send_command(self, command, params=None): ...\n"
    "    DRIVER_INFO = {{'id': {id!r}, 'name': {name!r}, 'transport': 'tcp', 'version': '1.0.0'}}\n"
)


@pytest.fixture
def library(env: Env, monkeypatch) -> Env:
    """Two definitions and two Python drivers in the driver folder, none of
    them read yet."""
    monkeypatch.setattr(system_config, "DRIVER_REPO_DIR", env.repo)
    for driver_id in ("acme_one", "acme_two"):
        (env.repo / f"{driver_id}.avcdriver").write_text(DEFINITION.format(id=driver_id, name=driver_id))
        (env.repo / f"{driver_id}_py.py").write_text(
            PYTHON_DRIVER.format(id=f"{driver_id}_py", name=driver_id)
        )
    return env


@pytest.fixture
def parses(monkeypatch) -> list[bool]:
    """Every parse of a driver file from here on: whether it was made on the
    event loop's thread."""
    here = threading.get_ident()
    made: list[bool] = []

    def noted(real):
        def parse(*args):
            made.append(threading.get_ident() == here)
            return real(*args)
        return parse

    for name in ("_yaml_value", "extract_python_driver_info_from_source"):
        monkeypatch.setattr(driver_loader, name, noted(getattr(driver_loader, name)))
    return made


async def _every_list() -> list[dict[str, dict]]:
    """Installed, the Builder's definitions and the Code view's list, by id."""
    answers = (
        (await DRIVERS.list_installed_community_drivers())["drivers"],
        (await DEFINITIONS.list_driver_definitions())["definitions"],
        (await PYTHON.list_python_drivers())["drivers"],
    )
    return [{row["id"]: row for row in answer} for answer in answers]


# --- one reading per content ---------------------------------------------------------------------


async def test_the_lists_parse_each_file_once_between_them(library, parses):
    await _every_list()
    assert len(parses) == 4

    await _every_list()
    assert len(parses) == 4


async def test_a_file_staged_moved_or_renamed_is_not_read_again(library, parses):
    await _every_list()
    (library.repo / "acme_one.avcdriver").rename(library.repo / "another_name.avcdriver")

    assert (await _every_list())[0]["acme_one"]["filename"] == "another_name.avcdriver"
    assert len(parses) == 4


def test_a_reading_that_raises_is_not_kept():
    asked = []

    def read(data: bytes) -> str:
        asked.append(data)
        if len(asked) == 1:
            raise RuntimeError("broke here")
        return data.decode()

    with pytest.raises(RuntimeError):
        driver_readings.remembered(read, b"acme")
    assert driver_readings.remembered(read, b"acme") == "acme"
    assert driver_readings.remembered(read, b"acme") == "acme"
    assert len(asked) == 2


def test_a_reading_no_file_has_had_for_two_passes_is_forgotten():
    asked = []

    def read(data: bytes) -> bytes:
        asked.append(data)
        return data

    def a_pass_over(*contents: bytes) -> None:
        with driver_readings.library_pass():
            for content in contents:
                driver_readings.remembered(read, content)

    a_pass_over(b"kept", b"draft")
    a_pass_over(b"kept")
    a_pass_over(b"kept")
    assert asked == [b"kept", b"draft"]

    driver_readings.remembered(read, b"draft")
    assert asked == [b"kept", b"draft", b"draft"]


def test_two_threads_that_ask_together_get_one_reading():
    """Both make it, and both answer the one that was kept."""
    together = threading.Barrier(2, timeout=10)

    def read(data: bytes) -> object:
        together.wait()
        return object()

    answers: list[object] = []
    threads = [
        threading.Thread(target=lambda: answers.append(driver_readings.remembered(read, b"acme")))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert len(answers) == 2 and answers[0] is answers[1]


async def test_a_file_the_reading_cannot_take_never_stops_a_list(library, monkeypatch):
    def broke(_definition):
        raise RuntimeError("broke here")

    monkeypatch.setattr(driver_loader, "check_driver_definition", broke)
    installed, definitions, _python = await _every_list()
    assert installed["acme_one"]["id"] == "acme_one"
    assert definitions == {}


# --- never an older copy -------------------------------------------------------------------------


async def test_an_edit_that_keeps_the_size_and_the_date_shows_in_every_list(library):
    before = await _every_list()
    assert before[0]["acme_one"]["name"] == before[1]["acme_one"]["name"] == "acme_one"

    for name in ("acme_one.avcdriver", "acme_one_py.py"):
        path = library.repo / name
        was = path.stat()
        path.write_text(
            path.read_text().replace("name: acme_one", "name: Acme 1.0")
            .replace("'name': 'acme_one'", "'name': 'Acme 1.0'")
        )
        os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns))
        assert path.stat().st_size == was.st_size

    installed, definitions, python = await _every_list()
    assert installed["acme_one"]["name"] == definitions["acme_one"]["name"] == "Acme 1.0"
    assert installed["acme_one_py"]["name"] == python["acme_one_py"]["name"] == "Acme 1.0"


async def test_a_discovery_file_that_arrives_or_goes_is_seen_though_the_definition_is_the_same(library):
    main = library.repo / "acme_one.avcdriver"
    main.write_text(
        DEFINITION.format(id="acme_one", name="acme_one") + "discovery:\n  python: ./acme_one_discovery.py\n"
    )
    assert driver_loader.read_driver_file(main).definition is None

    companion = library.repo / "acme_one_discovery.py"
    companion.write_text("async def probe(ctx):\n    return None\n")
    assert driver_loader.read_driver_file(main).definition is not None

    companion.unlink()
    assert driver_loader.read_driver_file(main).definition is None


async def test_a_definition_handed_out_is_the_caller_s_own(library):
    path = library.repo / "acme_one.avcdriver"
    path.write_text(DEFINITION.format(id="acme_one", name="acme_one") + "default_config:\n  port: 23\n")

    driver_loader.read_driver_file(path).definition["default_config"]["port"] = 99
    (await DEFINITIONS.get_driver_definition("acme_one"))["default_config"]["port"] = 99

    assert driver_loader.read_driver_file(path).definition["default_config"] == {"port": 23}
    assert (await DEFINITIONS.get_driver_definition("acme_one"))["default_config"] == {"port": 23}


# --- off the event loop --------------------------------------------------------------------------


async def _load_a_project() -> None:
    engine = SimpleNamespace(_found_drivers=[], _load_project_drivers=lambda: None)
    await ProjectReconcileMixin._rescan_driver_library(engine, None)
    driver_loader.load_all_drivers([DRIVERS._get_driver_repo_dir()])


@pytest.mark.parametrize("ask", [
    DRIVERS.list_installed_community_drivers,
    DEFINITIONS.list_driver_definitions,
    PYTHON.list_python_drivers,
    lambda: DEFINITIONS.get_driver_definition("acme_one"),
    lambda: PYTHON.get_python_driver_source("acme_one_py"),
    lambda: DRIVERS.uninstall_driver("acme_two"),
    lambda: DEFINITIONS.create_driver_definition(DriverDefinitionRequest(**WIDGET)),
    lambda: DEFINITIONS.validate_driver_definition_draft({**WIDGET, "id": "Acme Widget"}),
    lambda: _issues({**WIDGET, "id": "Acme Widget"}),
    _load_a_project,
], ids=["installed", "definitions", "code view", "one definition", "source", "uninstall", "create",
        "validate", "the assistant's draft", "project load"])
async def test_the_library_is_never_read_on_the_event_loop(library, parses, ask):
    await ask()
    assert len(parses) >= 4  # it did ask the library
    assert not any(parses)


async def test_a_plugin_s_own_drivers_are_read_ahead_too(library, parses, monkeypatch, tmp_path):
    folder = tmp_path / "plugins" / "acme" / "drivers"
    folder.mkdir(parents=True)
    (folder / "acme_theirs.avcdriver").write_text(DEFINITION.format(id="acme_theirs", name="Theirs"))
    monkeypatch.setattr(plugin_drivers, "folders", lambda: [folder])

    await driver_loader.read_library_ahead()
    assert len(parses) == 5
    assert driver_loader.serving_file([folder], "acme_theirs").name == "acme_theirs.avcdriver"
    assert len(parses) == 5


async def test_a_folder_that_cannot_be_listed_never_stops_a_list(library, monkeypatch):
    def refused():
        raise PermissionError("not ours")

    monkeypatch.setattr(plugin_drivers, "folders", refused)
    assert "acme_one" in (await _every_list())[0]


async def test_a_driver_file_that_arrives_is_read_off_the_event_loop(library, parses):
    content = DEFINITION.format(id="acme_new", name="New").encode()

    async def form():
        async def read():
            return content
        return {"file": SimpleNamespace(filename="acme_new.avcdriver", read=read)}

    answer = await DRIVERS.upload_driver(SimpleNamespace(form=form))

    assert answer["driver_id"] == "acme_new"
    assert len(parses) == 5 and not any(parses)


# --- a project's load runs no driver a second time -----------------------------------------------


def _load(library: Env) -> type:
    driver_loader.load_python_drivers([library.repo])
    return registry.get_driver_class("acme_one_py")


def test_a_library_pass_runs_an_unchanged_python_driver_once(library):
    first = _load(library)
    assert _load(library) is first


def test_a_library_pass_runs_an_edited_python_driver_again(library):
    first = _load(library)
    path = library.repo / "acme_one_py.py"
    path.write_text(path.read_text().replace("'1.0.0'", "'1.0.10'"))

    again = _load(library)
    assert again is not first and again.DRIVER_INFO["version"] == "1.0.10"


def test_a_library_pass_tries_a_python_driver_that_did_not_load_again(library, monkeypatch):
    path = library.repo / "acme_one_py.py"
    path.write_text("import acme_helper\n" + path.read_text())
    assert _load(library) is None
    assert "acme_helper" in refused_files.load_error(path)

    monkeypatch.setitem(sys.modules, "acme_helper", SimpleNamespace())
    assert _load(library) is not None
    assert refused_files.load_error(path) is None


def test_a_module_dropped_or_from_another_file_is_not_taken_for_this_one(library, tmp_path):
    path = library.repo / "acme_one_py.py"
    _load(library)
    assert python_modules.kept_import(path) is not None

    elsewhere = tmp_path / "elsewhere" / path.name
    elsewhere.parent.mkdir()
    elsewhere.write_bytes(path.read_bytes())
    assert python_modules.kept_import(elsewhere) is None

    python_modules.forget_module(path)
    assert python_modules.kept_import(path) is None


# --- a project's export asks the library once ----------------------------------------------------


def test_the_files_a_project_carries_take_one_walk_over_the_library(library, monkeypatch):
    walks = []
    real = driver_loader._library_copies
    monkeypatch.setattr(driver_loader, "_library_copies", lambda dirs: walks.append(dirs) or real(dirs))

    found = whole_project.driver_files(
        [{"driver_id": "acme_one"}, {"driver_id": "acme_two_py"}, {"driver_id": "acme-two"}], library.repo,
    )

    assert [name for name, _path in found] == ["acme_one.avcdriver", "acme_two_py.py"]
    assert len(walks) == 1
