"""The collections in a driver, through the doors a programmer uses, for a
driver of either kind: put in, listed, added, edited, renamed and taken out;
and where they go when the driver is installed, updated, exported, renamed,
imported with a project or removed."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile

import httpx
import pytest

from openavc.api import driver_catalog
from openavc.api.routes import drivers as doors
from openavc.audit.driver_choice import driver_files
from openavc.core import project_drivers, whole_project
from openavc.core.collection_file import open_file, write_file
from openavc.core.driver_collections_make import main as make_from_terminal
from openavc.drivers.check import check_driver_file
from openavc.drivers.driver_loader import load_driver_files, load_python_drivers
from openavc.drivers.python_modules import forget_module
from openavc.drivers.registry import unregister_driver
from tests import collections_running as running
from tests.collections_running import add, ok, page_in, save
from tests.collections_running import on_disk

folder, engine, client = running.folder, running.engine, running.client

ID = "acme_panel"
YAML = """id: {id}
name: {name}
manufacturer: Acme
category: display
version: {version}
transport: tcp
state_variables:
  power: {{type: string, label: Power}}
commands:
  power_on: {{label: Power On, send: "ON"}}
  power_off: {{label: Power Off, send: "OFF"}}
"""
PYTHON = '''"""Acme Panel."""
from openavc.drivers.base import BaseDriver


class AcmePanel(BaseDriver):
    DRIVER_INFO = {{
        "id": "{id}", "name": "{name}", "manufacturer": "Acme", "category": "display", "version": "{version}",
        "transport": "tcp",
        "state_variables": {{"power": {{"type": "string", "label": "Power"}}}},
        "commands": {{"power_on": {{"label": "Power On"}}, "power_off": {{"label": "Power Off"}}}},
    }}

    async def send_command(self, command, params=None):
        return None
'''
SOURCES = {".avcdriver": YAML, ".py": PYTHON}
CATALOG = "https://raw.githubusercontent.com/open-avc/openavc-drivers/main/displays/"


def source(kind: str, id_: str = ID, name: str = "Acme Panel", version: str = "1.0.0") -> bytes:
    return SOURCES[kind].format(id=id_, name=name, version=version).encode()


def load(path) -> None:
    """The driver as the file has it now, registered."""
    forget_module(path)
    assert (load_python_drivers if path.suffix == ".py" else load_driver_files)([path.parent])


class Catalog:
    """The driver library as an install reaches it: the files it has, and a list that names each with its hash."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.down: set[str] = set()

    async def get_drivers(self, force: bool = False) -> list[dict]:
        listed = {f"displays/{name}": hashlib.sha256(data).hexdigest() for name, data in self.files.items()}
        return [{"id": ID, "files": listed}]

    def answer(self, request: httpx.Request) -> httpx.Response:
        name = str(request.url).removeprefix(CATALOG)
        if name in self.down:
            raise httpx.ConnectError("no internet")
        return httpx.Response(200, content=self.files[name]) if name in self.files else httpx.Response(404)


@pytest.fixture
def catalog(monkeypatch) -> Catalog:
    held = Catalog()
    monkeypatch.setattr(driver_catalog, "_index_cache", held)
    monkeypatch.setattr(driver_catalog, "internet_client", lambda **_how: httpx.AsyncClient(transport=httpx.MockTransport(held.answer)))
    return held


@pytest.fixture(params=[".avcdriver", ".py"])
def kind(request) -> str:
    return request.param


@pytest.fixture
def repo(tmp_path, monkeypatch):
    here = tmp_path / "driver_repo"
    here.mkdir()
    monkeypatch.setattr("openavc.system_config.DRIVER_REPO_DIR", here)
    monkeypatch.setattr(doors, "_get_driver_repo_dir", lambda: here)
    yield here
    for id_ in (ID, "my_panel"):
        unregister_driver(id_)


@pytest.fixture
def driver(engine, repo, folder, kind):
    """The driver, installed, with a device of the running project on it."""
    path = repo / f"{ID}{kind}"
    path.write_bytes(source(kind))
    load(path)
    device = next(one for one in engine.project.devices if one.id == "display")
    device.driver = ID
    return path


def from_driver(client) -> dict:
    """A collection of the project's own, saved from a page whose device is on the driver."""
    picked = {"page": "other", "controls": ["lamp"]}
    return ok(client.post("/api/collections", json={"picked": picked, "name": "Lamp"}))


def copy(client, collection: dict, driver: str = ID, **more):
    return client.post(f"/api/collections/{collection['id']}/copy", json={"driver": driver, **more})


def listed(client) -> dict:
    return {one["driver"]: one for one in ok(client.get("/api/collections"))["drivers"]}


def names(client, driver: str = ID) -> list[str]:
    return [one["name"] for one in listed(client).get(driver, {"collections": []})["collections"]]


def renamed(file: bytes, **names: str) -> bytes:
    """The same file with a collection under another name, as somebody else changed it."""
    held = open_file(file).collections
    return write_file([one.model_copy(update={"name": names.get(one.name, one.name)}) for one in held])


# --- Putting one in, and using it ---


def test_one_put_in_a_driver_is_listed_with_it_and_works_as_any_other(client, engine, driver, folder):
    mine = from_driver(client)
    put = ok(copy(client, mine))
    assert put["id"].startswith(f"{ID}.") and put["unread"] is False
    held = listed(client)[ID]
    assert (held["name"], held["can_change"], held["changed_here"]) == ("Acme Panel", True, [])
    assert [(one["name"], one["misfits"]) for one in held["collections"]] == [("Lamp", [])]
    assert (driver.parent / f"{ID}_collections.json").is_file()

    contents = ok(client.get(f"/api/collections/{put['id']}"))
    assert contents["devices"][0]["driver"] == ID and contents["pages"]
    assert client.get(f"/api/collections/{put['id']}/file").content
    asked = ok(client.post(f"/api/collections/{put['id']}/questions", json={}))
    assert [choice["chosen"] for choice in asked["choices"]] == ["display"]
    ok(add(client, put, page="main"))
    assert [one["label"] for one in page_in(on_disk(folder)["project"], "main")["elements"]][-1] == "Lamp"
    ok(add(client, mine, "add-0002", page="main"))
    here = ok(client.get("/api/project/collections"))["added"]
    assert [(one["collection"], one["driver"], one["devices"]) for one in here] == [
        (put["id"], "Acme Panel", ["display"]), (mine["id"], "", ["display"])]


def test_one_made_from_a_terminal_is_the_one_the_programmer_makes(client, engine, driver, folder):
    running.put(client, folder, lambda held: next(one for one in held["devices"] if one["id"] == "display").update(driver=ID))
    ok(copy(client, from_driver(client)))
    beside = driver.with_name(f"{ID}_collections.json")
    by_hand = open_file(beside.read_bytes()).collections[0]
    beside.unlink()
    assert make_from_terminal(["save", str(driver), str(folder / "project.avc"), "--controls", "other", "Lamp", ""]) == 0
    made = open_file(beside.read_bytes()).collections[0]
    assert made.model_copy(update={"id": by_hand.id}).model_dump() == by_hand.model_dump()


def test_one_in_a_driver_is_renamed_edited_and_taken_out(client, engine, driver, folder):
    put = ok(copy(client, from_driver(client)))
    where = f"/api/collections/{put['id']}"
    ok(client.patch(where, json={"name": "Power light", "description": "Lit while it is on."}))
    assert names(client) == ["Power light"]

    opened = ok(client.post(f"{where}/open", json={"id": "edit-0001"}))
    document = on_disk(folder)["project"]
    page_in(document, opened["page"])["elements"][0]["label"] = "Is it on?"
    ok(client.put("/api/project", json=document))
    done = ok(client.post("/api/project/collections/edit-0001/keep", json={}))
    assert done["collection"]["id"] == put["id"]
    assert ok(client.get(where))["pages"][0]["elements"][0]["label"] == "Is it on?"

    ok(client.delete(where))
    assert listed(client) == {} and not (driver.parent / f"{ID}_collections.json").exists()
    assert client.get(where).status_code == 404


def test_one_in_a_driver_is_saved_as_your_own(client, engine, driver):
    mine = from_driver(client)
    put = ok(copy(client, mine))
    assert copy(client, put, driver="").json()["code"] == "name_taken"
    ok(client.delete(f"/api/collections/{mine['id']}"))
    again = ok(copy(client, put, driver=""))
    assert "." not in again["id"] and again["name"] == "Lamp"


def test_a_name_the_driver_has_is_asked_about(client, engine, driver):
    mine = from_driver(client)
    first = ok(copy(client, mine))
    assert copy(client, mine).json()["code"] == "name_taken"
    assert ok(copy(client, mine, clash="replace"))["id"] == first["id"]
    ok(copy(client, mine, clash="keep_both"))
    assert names(client) == ["Lamp", "Lamp 2"]


def test_one_that_uses_another_device_says_what_does_and_is_not_put_in(client, engine, driver):
    both = save(client, name="Both")
    refused = copy(client, both)
    assert (refused.status_code, refused.json()["code"]) == (422, "not_for_driver")
    assert refused.json()["others"]
    assert listed(client) == {}


def test_one_the_driver_cannot_do_says_what(client, engine, driver):
    level = save(client, "level", name="Level")
    refused = copy(client, level).json()
    assert refused["code"] == "not_for_driver" and {one["name"] for one in refused["others"]} == {"Level"}


def test_an_edited_one_that_uses_another_device_now_can_be_kept_as_your_own(client, engine, driver, folder):
    put = ok(copy(client, from_driver(client)))
    opened = ok(client.post(f"/api/collections/{put['id']}/open", json={"id": "edit-0001"}))
    document = on_disk(folder)["project"]
    page = page_in(document, opened["page"])
    page["elements"].append({**page["elements"][0], "id": "mute", "bindings": {"show": {"value": {"key": "device.mixer.zone.01.level"}}}})
    for layout in page["layouts"]:
        layout["placements"]["mute"] = {"x": 1, "y": 1, "w": 5, "h": 5}
    ok(client.put("/api/project", json=document))
    keep = "/api/project/collections/edit-0001/keep"
    refused = client.post(keep, json={})
    assert refused.json()["code"] == "not_for_driver", refused.text
    kept = ok(client.post(keep, json={"as_mine": True}))["collection"]
    assert "." not in kept["id"] and names(client) == ["Lamp"]


def test_a_driver_that_changed_says_what_no_longer_fits(client, engine, driver, kind):
    ok(copy(client, from_driver(client)))
    driver.write_bytes(source(kind).replace(b"power:", b"lit:").replace(b'"power":', b'"lit":'))
    load(driver)
    held = listed(client)[ID]["collections"][0]
    assert [one["name"] for one in held["misfits"]] == ["Lamp"]


def test_a_broken_file_is_listed_and_can_be_removed(client, engine, driver):
    beside = driver.parent / f"{ID}_collections.json"
    beside.write_bytes(b"{")
    held = listed(client)[ID]
    assert held["collections"] == [] and "damaged" in held["unusable"][0]["why"]
    assert copy(client, from_driver(client)).json()["code"] == "unusable"
    ok(client.delete(f"/api/collections/{held['unusable'][0]['id']}"))
    assert not beside.exists()


def test_a_driver_that_comes_with_openavc_is_read_and_not_changed(client, engine, repo, tmp_path, monkeypatch, kind):
    shipped = tmp_path / "shipped"
    shipped.mkdir()
    monkeypatch.setattr("openavc.system_config.DRIVER_DEFINITIONS_DIR", shipped)
    (shipped / f"{ID}{kind}").write_bytes(source(kind))
    load(shipped / f"{ID}{kind}")
    engine.project.devices[0].driver = ID
    mine = from_driver(client)
    refused = copy(client, mine)
    assert (refused.status_code, refused.json()["code"]) == (409, "cannot_change")
    (shipped / f"{ID}_collections.json").write_bytes(client.get(f"/api/collections/{mine['id']}/file").content)
    held = listed(client)[ID]
    assert held["can_change"] is False
    assert client.delete(f"/api/collections/{held['collections'][0]['id']}").json()["code"] == "cannot_change"
    ok(add(client, held["collections"][0]))


# --- Where they go with the driver ---


@pytest.fixture
def file(client, driver) -> bytes:
    """The driver's file of collections, with one in it."""
    ok(copy(client, from_driver(client)))
    return (driver.parent / f"{ID}_collections.json").read_bytes()


def empty(repo) -> None:
    """Another system: nothing of the driver is there."""
    unregister_driver(ID)
    for path in sorted(repo.rglob("*"), reverse=True):
        path.rmdir() if path.is_dir() else path.unlink()


def test_a_driver_zip_takes_them_to_another_system(client, engine, driver, file, repo):
    bundle = client.get(f"/api/drivers/{ID}/bundle")
    assert bundle.headers["content-disposition"].endswith(f'"{ID}.zip"')
    empty(repo)
    assert listed(client) == {}
    done = ok(client.post("/api/drivers/upload-bundle", files={"file": ("somebody.zip", bundle.content)}))
    assert done["collections"] == {"stayed": [], "problem": "", "new": ["Lamp"]}
    assert names(client) == ["Lamp"]
    ok(add(client, listed(client)[ID]["collections"][0]))


def test_a_driver_zip_can_leave_them_out(client, engine, driver, file):
    held = client.get(f"/api/drivers/{ID}/bundle", params={"collections": False}).content
    assert zipfile.ZipFile(io.BytesIO(held)).namelist() == [driver.name]


def test_a_newer_zip_keeps_what_was_changed_here_and_says_so(client, engine, driver, file, repo, kind):
    bundle = client.get(f"/api/drivers/{ID}/bundle").content
    empty(repo)
    ok(client.post("/api/drivers/upload-bundle", files={"file": ("a.zip", bundle)}))
    held = listed(client)[ID]["collections"][0]
    ok(client.patch(f"/api/collections/{held['id']}", json={"name": "My lamp"}))
    assert listed(client)[ID]["changed_here"] == ["Lamp"] and listed(client)[ID]["collections"][0]["changed_here"]
    newer = io.BytesIO()
    with zipfile.ZipFile(newer, "w") as made:
        made.writestr(driver.name, source(kind, version="1.1.0"))
        made.writestr(f"{ID}_collections.json", renamed(file, Lamp="Their lamp"))
    done = ok(client.post("/api/drivers/upload-bundle", files={"file": ("b.zip", newer.getvalue())}))
    assert done["collections"]["stayed"] == ["My lamp"] and names(client) == ["My lamp"]
    ok(client.post(f"/api/drivers/installed/{ID}/collections/as-they-came"))
    assert names(client) == ["Their lamp"] and listed(client)[ID]["changed_here"] == []


def test_the_ones_it_came_with_can_be_had_again_once_all_are_removed(client, engine, driver, file, repo):
    bundle = client.get(f"/api/drivers/{ID}/bundle").content
    empty(repo)
    ok(client.post("/api/drivers/upload-bundle", files={"file": ("a.zip", bundle)}))
    held = listed(client)[ID]
    # One that was added here is no reason to put anything back.
    ok(copy(client, held["collections"][0], clash="keep_both"))
    assert listed(client)[ID]["changed_here"] == []
    for one in listed(client)[ID]["collections"]:
        ok(client.delete(f"/api/collections/{one['id']}"))
    assert listed(client)[ID]["collections"] == [] and listed(client)[ID]["changed_here"] == ["Lamp"]
    ok(client.post(f"/api/drivers/installed/{ID}/collections/as-they-came"))
    assert names(client) == ["Lamp"]


def test_one_can_be_had_again_as_it_came_and_not_one_that_was_added_here(client, engine, driver, file, repo):
    bundle = client.get(f"/api/drivers/{ID}/bundle").content
    empty(repo)
    ok(client.post("/api/drivers/upload-bundle", files={"file": ("a.zip", bundle)}))
    came = listed(client)[ID]["collections"][0]["id"]
    added = ok(copy(client, listed(client)[ID]["collections"][0], clash="keep_both"))["id"]
    ok(client.patch(f"/api/collections/{came}", json={"name": "My lamp"}))
    again = f"/api/drivers/installed/{ID}/collections/as-they-came"
    assert ok(client.post(again, params={"collection": came}))["new"] == ["Lamp"]
    assert "Lamp" in names(client) and "My lamp" not in names(client)
    assert client.post(again, params={"collection": added}).status_code == 404


def test_somebody_elses_collections_in_a_zip_are_refused(client, repo, engine, kind, file):
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as bundle:
        bundle.writestr(f"{ID}{kind}", source(kind))
        bundle.writestr("other_collections.json", file)
    refused = client.post("/api/drivers/upload-bundle", files={"file": ("a.zip", made.getvalue())})
    assert refused.status_code == 422 and f"{ID}_collections.json" in refused.json()["detail"]


def test_an_install_and_an_update_bring_them_and_keep_what_is_yours(client, engine, driver, file, repo, catalog, kind):
    empty(repo)
    url = f"{CATALOG}{ID}{kind}"
    catalog.files = {f"{ID}{kind}": source(kind), f"{ID}_collections.json": file}
    assert ok(client.post("/api/drivers/install", json={"driver_id": ID, "file_url": url}))["collections"]["problem"] == ""
    assert names(client) == ["Lamp"]
    assert installed(client)["collections_hash"] == hashlib.sha256(file).hexdigest()

    mine = listed(client)[ID]["collections"][0]
    ok(client.patch(f"/api/collections/{mine['id']}", json={"name": "My lamp"}))
    theirs = open_file(renamed(file, Lamp="Their lamp")).collections[0]
    catalog.files = {
        f"{ID}{kind}": source(kind, version="1.1.0"),
        f"{ID}_collections.json": write_file([theirs, theirs.model_copy(update={"id": "e" * 32, "name": "New"})]),
    }
    done = ok(client.post(f"/api/drivers/installed/{ID}/update", json={"file_url": url}))
    assert done["collections"]["stayed"] == ["My lamp"] and names(client) == ["My lamp", "New"]
    assert installed(client)["version"] == "1.1.0"
    # Asked by hash, so that what stayed is not offered over and over.
    assert installed(client)["collections_hash"] == hashlib.sha256(catalog.files[f"{ID}_collections.json"]).hexdigest()


def test_only_the_collections_are_got_and_the_driver_is_left_as_it_is(client, engine, driver, file, catalog, kind):
    before = driver.read_bytes()
    catalog.files = {f"{ID}{kind}": source(kind, name="Not this"), f"{ID}_collections.json": renamed(file, Lamp="Light")}
    (driver.parent / f"{ID}_collections.json").unlink()
    assert ok(client.post(f"/api/drivers/installed/{ID}/collections", json={"file_url": f"{CATALOG}{ID}{kind}"})) == {"stayed": [], "problem": "", "new": ["Light"]}
    assert names(client) == ["Light"] and driver.read_bytes() == before


def test_a_driver_goes_in_when_its_collections_cannot_be_got(client, engine, driver, file, repo, catalog, kind):
    empty(repo)
    catalog.files = {f"{ID}{kind}": source(kind), f"{ID}_collections.json": file}
    catalog.down = {f"{ID}_collections.json"}
    done = ok(client.post("/api/drivers/install", json={"driver_id": ID, "file_url": f"{CATALOG}{ID}{kind}"}))
    assert "could not be downloaded" in done["collections"]["problem"] and installed(client)["id"] == ID
    refused = client.post(f"/api/drivers/installed/{ID}/collections", json={"file_url": f"{CATALOG}{ID}{kind}"})
    assert refused.status_code == 502


def test_a_driver_that_becomes_the_other_kind_keeps_them(client, engine, driver, file, catalog, kind):
    other = ".py" if kind == ".avcdriver" else ".avcdriver"
    catalog.files = {f"{ID}{other}": source(other), f"{ID}_collections.json": file}
    ok(client.post(f"/api/drivers/installed/{ID}/update", json={"file_url": f"{CATALOG}{ID}{other}"}))
    assert not driver.exists() and names(client) == ["Lamp"]


def installed(client) -> dict:
    return next(one for one in ok(client.get("/api/drivers/installed"))["drivers"] if one["id"] == ID)


def test_a_project_takes_them_along(client, engine, driver, file, repo):
    found = dict(whole_project.driver_files([{"driver_id": ID, "source": "community"}], repo))
    assert set(found) == {driver.name, f"{ID}_collections.json"}
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as bundle:
        for name, path in found.items():
            bundle.write(path, f"drivers/{name}")
    empty(repo)
    assert project_drivers.install(zipfile.ZipFile(held), repo).installed == [ID]
    assert names(client) == ["Lamp"]


def test_removing_the_driver_removes_them(client, engine, driver, file, repo, catalog, kind):
    catalog.files = {f"{ID}{kind}": source(kind), f"{ID}_collections.json": file}
    ok(client.post(f"/api/drivers/installed/{ID}/update", json={"file_url": f"{CATALOG}{ID}{kind}"}))
    for one in engine.project.devices:
        one.driver = "acme_mixer"
    ok(client.delete(f"/api/drivers/installed/{ID}"))
    assert [path.name for path in repo.rglob("*") if path.is_file() and path.suffix != ".pyc"] == []


def test_the_builder_takes_them_to_a_new_name_and_to_a_copy(client, engine, driver, file, repo, kind):
    if kind == ".py":
        pytest.skip("a Python driver is not edited in the Driver Builder")
    held = next(one for one in ok(client.get("/api/driver-definitions"))["definitions"] if one["id"] == ID)
    ok(client.post("/api/driver-definitions", params={"copy_of": ID}, json={**held, "id": "my_panel", "name": "Mine"}))
    assert names(client, "my_panel") == ["Lamp"] and names(client) == ["Lamp"]
    ok(client.delete("/api/driver-definitions/my_panel"))
    assert not list(repo.rglob("my_panel*"))
    ok(client.put(f"/api/driver-definitions/{ID}", json={**held, "id": "my_panel"}))
    assert names(client, "my_panel") == ["Lamp"] and ID not in listed(client)
    assert listed(client)["my_panel"]["collections"][0]["devices"][0]["driver"] == "my_panel"


def test_a_device_audit_leaves_them_out(client, driver, file):
    assert driver_files(driver) == [driver]


def test_one_with_a_script_is_read_before_it_is_added_and_only_once(client, engine, driver, file, repo):
    raw = json.loads(file)
    raw["collections"][0]["scripts"] = {"room": {"source": 'from openavc import devices\n'}}
    (repo / f"{ID}_collections.json").write_text(json.dumps(raw), encoding="utf-8")
    held = listed(client)[ID]["collections"][0]
    assert held["unread"] is True
    ok(add(client, held))
    assert listed(client)[ID]["collections"][0]["unread"] is False


# --- The check of a driver file, for its author ---


def checked(driver) -> list[str]:
    return [error.partition("_collections.json: ")[2] for error in check_driver_file(driver).errors]


def test_the_check_of_a_driver_file_takes_its_collections(driver, file):
    assert check_driver_file(driver).ok and checked(driver) == []


def test_the_check_says_what_the_driver_does_not_have(driver, file, kind):
    driver.write_bytes(source(kind).replace(b"power:", b"lit:").replace(b'"power":', b'"lit":'))
    assert checked(driver) == ["Lamp: Lamp: Acme Panel has no Power to show."]


def test_the_check_says_what_uses_another_device(driver, file):
    [collection] = open_file(file).collections
    [role] = collection.devices.values()
    other = {**collection.devices, "lamp": role.model_copy(update={"driver": "rival_lamp", "name": "Lamp"})}
    driver.with_name(f"{ID}_collections.json").write_bytes(write_file([collection.model_copy(update={"devices": other})]))
    said = checked(driver)
    assert said[0] == "Lamp: What a driver has can use only that driver's own device, and this collection uses others too."
    assert len(said) == 2


@pytest.mark.parametrize(("held", "said"), [
    (b"{", "This is not a collections file, or it is damaged."),
    (write_file([]), "There is no collection in it. Remove the file."),
])
def test_the_check_says_why_the_file_cannot_be_used(driver, held, said):
    driver.with_name(f"{ID}_collections.json").write_bytes(held)
    assert checked(driver) == [said]


@pytest.mark.parametrize("kind", [".py"], indirect=True)
def test_what_cannot_be_read_from_a_python_driver_is_named_and_not_refused(driver, file, kind):
    driver.write_bytes(source(kind).replace(b'"power": {"type": "string", "label": "Power"}', b"**MORE"))
    result = check_driver_file(driver)
    assert result.errors == []
    assert "not checked: that the driver has what acme_panel_collections.json uses" in " ".join(result.notes)
