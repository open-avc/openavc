"""Collections through the server's own doors: saved, added, connected and taken out of a running project."""

from __future__ import annotations

import base64
import errno
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openavc.api import rest
from openavc.core.collection_library import Library
from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.core.script_engine import ScriptEngine
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import register_driver
from openavc.main import app
from tests.collection_helpers import DISPLAY, MIXER, control, device, page, press, project, send, shows

PNG = b"\x89PNG\r\n\x1a\n one"
SCRIPT = 'from openavc import devices, on_event\n\n\n@on_event("custom.ready")\nasync def hear(event):\n    await devices.send("display", "power_on")\n'
ADD = "add-0001"


def _driver(id_: str, info: dict) -> type[BaseDriver]:
    async def send_command(self, command, params=None):
        return None

    return type(id_, (BaseDriver,), {"DRIVER_INFO": {"id": id_, "transport": "tcp", **info}, "send_command": send_command})


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A page whose button starts a macro of its own, which sets off a script; a fader on a zone."""
    room = tmp_path / "room"
    go = control("go", icon="assets://go.png", bindings=press({"action": "macro", "macro": "start"}))
    level = control("level", "fader", bindings={
        "do": {"change": [send("mixer", "set_level", zone=2, level="$value")]}, "show": {"value": {"key": "device.mixer.zone.02.level"}}})
    held = project(
        page("main", go, level), page("other", control("lamp", "label", bindings=shows("device.display.power"))),
        devices=(device("display", "acme_display"), device("mixer", "acme_mixer", zones=4)),
        macros=[{"id": "start", "name": "Start", "steps": [send("display", "power_on"), {"action": "event.emit", "event": "custom.ready"}]}],
        scripts=[{"id": "room", "file": "room.py"}],
    )
    for path, data in {"project.avc": json.dumps(held.model_dump(mode="json")).encode(), "scripts/room.py": SCRIPT.encode(),
                       "assets/go.png": PNG}.items():
        (room / path).parent.mkdir(parents=True, exist_ok=True)
        (room / path).write_bytes(data)
    return room


@pytest.fixture
def engine(folder: Path, tmp_path: Path):
    register_driver(_driver("acme_display", DISPLAY))
    register_driver(_driver("acme_mixer", MIXER))
    running = Engine(str(folder / "project.avc"))
    running.project = load_project(running.project_path)
    running._start_variables()
    running.collections._library = Library(tmp_path)
    rest.set_engine(running)
    yield running
    rest.set_engine(None)
    running.persister.stop()


@pytest.fixture
def client(engine: Engine, isolated_auth_config) -> TestClient:
    isolated_auth_config.set("auth", "programmer_password", "commission123")
    login = base64.b64encode(b"admin:commission123").decode()
    return TestClient(app, headers={"Authorization": f"Basic {login}"})


def _ok(answer):
    assert answer.status_code == 200, answer.text
    return answer.json()


def _save(client, *controls: str, name: str = "Piece", **more) -> dict:
    picked = {"page": "main", "controls": list(controls) or None}
    return _ok(client.post("/api/collections", json={"picked": picked, "name": name, **more}))


def _add(client, collection: dict, id_: str = ADD, headers: dict | None = None, **more):
    return client.post(f"/api/collections/{collection['id']}/add", json={"id": id_, "page": "other", **more}, headers=headers or {})


def _on_disk(folder: Path) -> dict:
    """The project and every file beside it, as they are on disk."""
    return {
        "project": json.loads((folder / "project.avc").read_text(encoding="utf-8")),
        "files": {str(p.relative_to(folder)): p.read_bytes() for d in ("scripts", "assets") for p in (folder / d).glob("*") if p.is_file()},
    }


# --- Saving ---


def test_what_saving_would_hold_is_shown_first_and_nothing_is_kept(client):
    shown = _ok(client.post("/api/collections/preview", json={"picked": {"page": "main", "controls": ["go"]}}))
    assert shown["counts"] == {"control": 1, "page": 0, "macro": 1, "script": 1, "variable": 0, "image": 1}
    assert {(c["kind"], c["name"]) for c in shown["contents"]} == {("macro", "Start"), ("script", "room.py"), ("image", "go.png")}
    assert [d["name"] for d in shown["devices"]] == ["Display"] and shown["spans"].keys() == {"landscape", "portrait"}
    assert shown["images"].keys() == {"go.png"} and shown["pages"][0]["elements"][0]["id"] == "go"
    assert _ok(client.get("/api/collections"))["collections"] == []


def test_a_saved_one_is_listed_opened_renamed_and_deleted(client):
    kept = _save(client, "level", description=" For the lobby ")
    listed, = _ok(client.get("/api/collections"))["collections"]
    assert listed == kept and (kept["name"], kept["description"], kept["unread"]) == ("Piece", "For the lobby", False)
    assert _ok(client.get(f"/api/collections/{kept['id']}"))["pages"][0]["elements"][0]["id"] == "level"
    assert _ok(client.patch(f"/api/collections/{kept['id']}", json={"name": "Level"}))["name"] == "Level"
    _ok(client.delete(f"/api/collections/{kept['id']}"))
    assert client.get(f"/api/collections/{kept['id']}").status_code == 404


def test_a_name_that_is_taken_is_asked_about(client):
    first = _save(client, "level")
    body = {"picked": {"page": "main", "controls": ["go"]}, "name": "piece"}
    taken = client.post("/api/collections", json=body)
    assert (taken.status_code, taken.json()["code"], taken.json()["id"]) == (409, "name_taken", first["id"])
    assert _ok(client.post("/api/collections", json={**body, "clash": "replace"}))["id"] == first["id"]
    assert _ok(client.post("/api/collections", json={**body, "clash": "keep_both"}))["name"] == "piece 2"


def test_the_words_a_device_is_asked_for_by_and_a_zone_that_never_changes(client):
    kept = _save(client, "level", devices={"mixer": "Room audio"}, fixed={"mixer": ["zone"]})
    assert kept["devices"][0]["name"] == "Room audio" and kept["devices"][0]["children"][0]["fixed"]
    assert _ok(client.post(f"/api/collections/{kept['id']}/questions", json={}))["choices"][1]["ask"] is False


@pytest.mark.parametrize("picked, name", [({"page": "nope"}, "x"), ({"page": "main", "controls": ["nope"]}, "x")])
def test_nothing_to_save_is_said(client, picked, name):
    answer = client.post("/api/collections", json={"picked": picked, "name": name})
    assert (answer.status_code, answer.json()["code"]) == (422, "nothing_to_save")


def test_a_blank_name_is_refused(client):
    assert client.post("/api/collections", json={"picked": {"page": "main"}, "name": "   "}).status_code == 422


# --- As a file ---


def test_downloaded_and_opened_it_is_the_same_and_its_scripts_are_new_here(client):
    kept = _save(client, "go")
    download = client.get(f"/api/collections/{kept['id']}/file")
    assert 'filename="Piece.json"' in download.headers["content-disposition"]
    assert client.post("/api/collections/file", content=download.content).json()["code"] == "name_taken"
    opened = _ok(client.post("/api/collections/file?clash=keep_both", content=download.content))
    assert (opened["name"], opened["unread"]) == ("Piece 2", True)
    assert _ok(client.get(f"/api/collections/{opened['id']}"))["runs"] == {"room": ["hear runs by itself on the event custom.ready."]}
    _ok(_add(client, opened))
    assert _ok(client.get(f"/api/collections/{opened['id']}"))["unread"] is False


@pytest.mark.parametrize("raw, status", [(b"{}", 422), (b"not a file", 422), (b"x" * (4 * 1024 * 1024 + 1), 413)],
                         ids=["empty", "not_json", "too_large"])
def test_a_file_that_is_not_a_collection_is_refused_with_why(client, raw, status):
    answer = client.post("/api/collections/file", content=raw)
    assert answer.status_code == status and answer.json()["detail"]
    assert _ok(client.get("/api/collections"))["collections"] == []


# --- Adding ---


def test_added_with_its_files_and_taken_out_again(client, engine, folder):
    kept = _save(client, "go")
    (folder / "scripts" / "room.py").write_bytes(SCRIPT.replace("power_on", "power_off").encode())
    (folder / "assets" / "go.png").write_bytes(PNG + b" two")
    before = _on_disk(folder)
    answer = _add(client, kept)
    added = _ok(answer)
    assert added["parts"] == {"control": ["go_2"], "macro": ["start_2"], "script": ["room_2"], "image": ["go_2.png"]}
    assert answer.headers["etag"] == f'"{engine._project_revision}"' and added["not_running"] == [] and added["waiting"] == []
    now = _on_disk(folder)
    assert now["files"]["assets/go_2.png"] == PNG and "scripts/room_2.py" in now["files"]
    assert now["project"]["added_collections"][0]["id"] == ADD
    plan = _ok(client.get(f"/api/project/collections/{ADD}/take-out"))
    assert plan["stays"] == [] and set(plan["goes"]) == {"Go", "Start 2", "room_2.py", "go_2.png"} and _on_disk(folder) == now
    _ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    after = _on_disk(folder)
    assert after["files"] == before["files"] and after["project"]["ui"] == before["project"]["ui"]
    assert after["project"]["macros"] == before["project"]["macros"] and after["project"]["added_collections"] == []


def test_what_somebody_changed_goes_only_when_that_is_asked_for(client, folder):
    kept = _save(client, "go")
    parts = _ok(_add(client, kept))["parts"]
    document = _on_disk(folder)["project"]
    next(m for m in document["macros"] if m["id"] in parts["macro"])["name"] = "Mine"
    _ok(client.put("/api/project", json=document))
    out = f"/api/project/collections/{ADD}/take-out"
    plan, whole = _ok(client.get(out)), _ok(client.get(f"{out}?changed=true"))
    assert "Mine" in {one["name"] for one in plan["stays"]} and (plan["changed"], whole["changed"]) == (1, 1)
    assert whole["stays"] == [] and "Mine" in whole["goes"]
    assert _ok(client.post(f"{out}?changed=true"))["stays"] == []
    left = _on_disk(folder)["project"]
    assert left["added_collections"] == [] and not {m["id"] for m in left["macros"]} & set(parts["macro"])


def test_a_question_is_asked_and_nothing_is_changed(client, folder):
    kept = _save(client, "level")
    before = _on_disk(folder)
    answer = _add(client, kept)
    question, = (one for one in answer.json()["choices"] if one["ask"])
    assert question["used_by"] == ["Level"]
    assert (answer.status_code, answer.json()["code"], question["key"]) == (409, "needs_answer", "child:mixer:zone:02")
    assert _on_disk(folder) == before
    _ok(_add(client, kept, answers={question["key"]: "03"}))
    element = _on_disk(folder)["project"]["ui"]["pages"][1]["elements"][-1]
    assert element["bindings"]["show"]["value"]["key"] == "device.mixer.zone.03.level"


def test_sent_again_after_a_lost_reply_it_is_added_once(client, engine, folder):
    kept, revision = _save(client, "go"), f'"{engine._project_revision}"'
    first = _add(client, kept, headers={"If-Match": revision})
    once = _on_disk(folder)
    again = _add(client, kept, headers={"If-Match": revision})
    assert _ok(first)["revision"] == engine._project_revision and _ok(again) == _ok(first)
    assert again.headers["etag"] == first.headers["etag"] and _on_disk(folder) == once


def test_sent_again_once_the_project_has_changed_it_does_not_say_what_the_project_is_now(client, engine):
    kept = _save(client, "go")
    first = _ok(_add(client, kept))
    _ok(_add(client, kept, "add-other"))
    again = _ok(_add(client, kept))
    assert again == {**first, "revision": "", "connected": None}


def test_the_answer_says_what_everything_was_connected_to_and_those_answers_make_it_again(client, folder):
    """Undone, connected to the zones chosen, and made again it is on those zones."""
    kept = _save(client, "level")
    first = _ok(_add(client, kept, answers={"child:mixer:zone:02": "04"}))
    assert first["connected"] == {"device:mixer": "mixer", "child:mixer:zone:02": "04"}
    once = _on_disk(folder)
    _ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    assert _ok(_add(client, kept, answers=first["connected"]))["parts"] == first["parts"]
    assert _on_disk(folder) == once


def test_what_waited_waits_again_in_an_add_made_again_with_the_device_there_now(client, folder):
    """The device was left open, so it is not guessed, and what is on it is asked once it is chosen."""
    kept = _save(client, "level")
    bare = {**_on_disk(folder)["project"], "devices": []}
    _ok(client.put("/api/project", json=bare))
    first = _ok(_add(client, kept))
    assert first["connected"] == {"device:mixer": ""}
    _ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    _ok(client.put("/api/project", json={**bare, "devices": [device("mixer", "acme_mixer", zones=4)]}))
    again = _ok(_add(client, kept, answers=first["connected"]))
    assert [w["key"] for w in again["waiting"]] == ["device:not_connected_mixer"] and again["can_connect"]


def test_a_project_changed_underneath_is_left_as_it_is(client, engine, folder):
    kept, revision = _save(client, "go"), f'"{engine._project_revision}"'
    _ok(_add(client, kept, "add-other"))
    before = _on_disk(folder)
    answer = _add(client, kept, headers={"If-Match": revision})
    assert (answer.status_code, answer.json()["code"]) == (409, "conflict") and _on_disk(folder) == before


def test_a_collection_saved_over_since_is_not_added_in_place_of_the_one_asked_for(client, folder):
    kept = _save(client, "go")
    _save(client, "level", clash="replace")
    before = _on_disk(folder)
    answer = _add(client, kept, version=kept["version"])
    assert (answer.status_code, answer.json()["code"]) == (409, "changed") and _on_disk(folder) == before


@pytest.mark.parametrize("fails", ["project_file", "beside"])
def test_a_disk_that_fills_leaves_the_project_whole(client, engine, folder, monkeypatch, fails):
    kept = _save(client, "go")
    (folder / "assets" / "go.png").write_bytes(PNG + b" two")
    (folder / "scripts" / "room.py").write_bytes(SCRIPT.replace("power_on", "power_off").encode())
    before, held = _on_disk(folder), engine.project.model_dump()

    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    if fails == "beside":
        monkeypatch.setattr("openavc.core.change_files.atomic_write_bytes", full)
    else:
        monkeypatch.setattr("openavc.core.project_loader.atomic_write_bytes", full)
    answer = _add(client, kept)
    assert answer.status_code == 500 and "full" in answer.json()["detail"]
    assert _on_disk(folder) == before and engine.project.model_dump() == held


def test_a_file_that_cannot_be_used_is_listed_by_the_name_it_gives(client, engine):
    kept = _save(client, "go")
    path = engine.collections.library.folder / f"{kept['id']}.json"
    newer = json.loads(path.read_text(encoding="utf-8")) | {"project_format_version": "99.0.0", "saved_with": "99.0.0"}
    path.write_text(json.dumps(newer), encoding="utf-8")
    listed = _ok(client.get("/api/collections"))
    assert listed["collections"] == []
    [one] = listed["unusable"]
    assert (one["id"], one["name"]) == (kept["id"], kept["name"]) and "99.0.0" in one["why"]


def test_controls_need_a_page(client):
    kept = _save(client, "go")
    answer = _add(client, kept, page="gone")
    assert answer.status_code == 422 and "page" in answer.json()["detail"]


def test_a_script_is_new_code_and_needs_a_programmer_password(client, folder, isolated_auth_config):
    with_script, without = _save(client, "go"), _save(client, "level", name="Level")
    isolated_auth_config.set("auth", "programmer_password", "")
    refused = _add(client, with_script)
    assert refused.status_code == 403 and refused.json()["detail"].startswith("Adding a collection that has a script needs a Programmer password.")
    assert _on_disk(folder)["project"]["added_collections"] == []
    _ok(_add(client, without, answers={"child:mixer:zone:02": "03"}))


@pytest.mark.parametrize("theirs", [b"# caf\xe9\n", "a folder"])
def test_a_script_file_that_cannot_be_read_is_never_written_over(client, folder, theirs):
    kept = _save(client, "go")
    _ok(client.delete("/api/scripts/room"))
    (folder / "scripts/room.py").mkdir() if theirs == "a folder" else (folder / "scripts/room.py").write_bytes(theirs)
    _ok(_add(client, kept))
    assert [s["file"] for s in _on_disk(folder)["project"]["scripts"]] == ["room_2.py"]
    _ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    assert (folder / "scripts/room.py").is_dir() or (folder / "scripts/room.py").read_bytes() == theirs


def test_a_link_among_the_images_is_never_written_over(client, folder, tmp_path):
    kept, picture = _save(client, "go"), folder / "assets/go.png"
    (tmp_path / "theirs.png").write_bytes(PNG)
    picture.unlink()
    picture.symlink_to(tmp_path / "theirs.png")
    _ok(_add(client, kept))
    assert picture.is_symlink() and (folder / "assets/go_2.png").read_bytes() == PNG


def test_a_script_file_nothing_runs_from_is_never_written_over(client, engine, folder):
    kept = _save(client, "go")
    _ok(client.delete("/api/scripts/room"))
    (folder / "scripts" / "room.py").write_text("# somebody's notes\n", encoding="utf-8")
    assert _ok(_add(client, kept))["parts"]["script"] == ["room_2"]
    assert (folder / "scripts" / "room.py").read_text(encoding="utf-8") == "# somebody's notes\n"


def test_the_zones_a_running_device_has_are_offered_by_their_own_names(client, engine):
    kept = _save(client, "level")

    class Live:
        def get_child_entity_types(self):
            return MIXER["child_entity_types"]

        def list_children(self, child_type):
            return [7, 8]

        def format_child_id(self, child_type, id_):
            return f"{id_:02d}"

        def get_child_state(self, child_type, id_):
            return {"label": "Balcony"} if id_ == 7 else {}

    engine.devices._devices["mixer"] = Live()
    choice = _ok(client.post(f"/api/collections/{kept['id']}/questions", json={}))["choices"][1]
    del engine.devices._devices["mixer"]
    assert {("07", "Balcony (zone 07)"), ("08", "Zone 08")} <= {(o["id"], o["name"]) for o in choice["options"]}


# --- Connecting later ---


def test_what_was_not_here_is_listed_and_connected_when_it_is(client, engine, folder):
    kept = _save(client, "go")
    bare = {**_on_disk(folder)["project"], "devices": []}
    _ok(client.put("/api/project", json=bare))
    assert [w["key"] for w in _ok(_add(client, kept))["waiting"]] == ["device:not_connected_display"]
    listed, = _ok(client.get("/api/project/collections"))["added"]
    assert (listed["id"], listed["name"], listed["waiting"][0]["options"]) == (ADD, "Piece", [])
    assert (listed["pages"], listed["uses"]) == (["Other"], [])
    document = _on_disk(folder)["project"]
    document["devices"] = [device("lobby", "acme_display")]
    _ok(client.put("/api/project", json=document))
    asked = _ok(client.post(f"/api/project/collections/{ADD}/questions", json={}))["choices"]
    assert (asked[0]["chosen"], asked[0]["ask"]) == ("lobby", True)
    here, = listed["waiting"][0]["controls"]
    for control_, same in ((here, asked), ("another", [])):
        assert _ok(client.post(f"/api/project/collections/{ADD}/questions", json={"control": control_}))["choices"] == same
    done = _ok(client.post(f"/api/project/collections/{ADD}/connect", json={"answers": {"device:not_connected_display": "lobby"}}))
    assert done["waiting"] == []
    now = _on_disk(folder)
    script = next(name for name in _record(now)["script"])
    assert b'send("lobby"' in now["files"][f"scripts/{script}.py"]
    assert next(m for m in now["project"]["macros"] if m["id"] in _record(now)["macro"])["steps"][0]["device"] == "lobby"


def _record(now: dict) -> dict:
    return now["project"]["added_collections"][0]["parts"]


@pytest.mark.parametrize("path, method", [("take-out", "get"), ("take-out", "post"), ("connect", "post"), ("questions", "post")])
def test_one_that_is_no_longer_in_the_project(client, path, method):
    how = {"json": {}} if path != "take-out" else {}
    assert getattr(client, method)(f"/api/project/collections/gone/{path}", **how).status_code == 404


def test_two_of_the_same_are_listed_by_where_each_is_and_what_it_controls(client):
    kept = _save(client, "level")
    _ok(_add(client, kept, "add-0001", answers={"child:mixer:zone:02": "03"}))
    _ok(_add(client, kept, "add-0002", page="main", answers={"child:mixer:zone:02": "04"}))
    listed = _ok(client.get("/api/project/collections"))["added"]
    assert [(one["pages"], one["uses"]) for one in listed] == [
        (["Other"], ["Mixer", "Zone 03"]), (["Main"], ["Mixer", "Zone 04"])]
    assert listed[0]["parts"].keys() == {"control"}


def test_zones_kept_without_a_device_to_check_them_against_are_said_on_adding(client, engine):
    kept = _save(client, "level")
    engine.project.devices[1].config = {}
    added = _ok(_add(client, kept))
    assert added["waiting"] == []
    kept_as_saved = {"name": "Zone 02", "note": "Kept as saved. Check it once Mixer is online.", "kind": "", "id": "", "choose": False, "controls": []}
    assert added["to_check"] == [kept_as_saved]
    _ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    assert _ok(_add(client, kept, answers=added["connected"]))["to_check"] == added["to_check"]


def test_what_was_looked_at_goes_off_the_list_and_stays_off(client, engine):
    kept = _save(client, "level")
    engine.project.devices[1].config = {}
    note = _ok(_add(client, kept))["to_check"][0]["note"]
    for names, left in ([["Zone 03"], 1], [["Zone 02"], 0]):
        done = client.post(f"/api/project/collections/{ADD}/checked", json={"note": note, "names": names})
        assert done.headers["etag"] == f'"{_ok(done)["revision"]}"'
        listed, = _ok(client.get("/api/project/collections"))["added"]
        assert len(listed["to_check"]) == left
    # Said by mistake, it is put back.
    again = {"note": note, "names": ["Zone 02"], "done": False}
    _ok(client.post(f"/api/project/collections/{ADD}/checked", json=again))
    assert len(_ok(client.get("/api/project/collections"))["added"][0]["to_check"]) == 1
    gone = client.post("/api/project/collections/gone/checked", json={"note": note, "names": []})
    assert gone.status_code == 404


def test_what_does_not_work_is_listed_until_it_is_put_right(client, folder, monkeypatch):
    kept = _save(client, "go")
    one = _ok(_add(client, kept))
    assert one["problems"] == []
    document = _on_disk(folder)["project"]
    document["added_collections"][0]["made_for"] = {"display": {"role": {"name": "Display", "driver": "rival_display"}}}
    macro = next(m for m in document["macros"] if m["id"] in one["parts"]["macro"])
    was, macro["steps"][0]["command"] = macro["steps"][0]["command"], "gone"
    _ok(client.put("/api/project", json=document))
    listed, = _ok(client.get("/api/project/collections"))["added"]
    assert [(p["note"], p["kind"], p["id"]) for p in listed["problems"]] == [
        ("Display has no Gone. Choose another command for it.", "macro", macro["id"])]
    macro["steps"][0]["command"] = was
    _ok(client.put("/api/project", json=document))
    assert _ok(client.get("/api/project/collections"))["added"][0]["problems"] == []


def test_taking_out_asked_again_after_a_lost_answer_says_what_it_did_and_later_that_it_is_gone(client):
    kept = _save(client, "go")
    added = _add(client, kept)
    before = {"If-Match": added.headers["etag"]}
    first = _ok(client.post(f"/api/project/collections/{ADD}/take-out", headers=before))
    assert _ok(client.post(f"/api/project/collections/{ADD}/take-out", headers=before)) == first
    _ok(_add(client, kept, "add-other"))
    assert client.post(f"/api/project/collections/{ADD}/take-out", headers=before).status_code == 404


def test_connecting_asked_again_after_a_lost_answer_says_what_it_did(client, folder):
    kept = _save(client, "level")
    bare = {**_on_disk(folder)["project"], "devices": []}
    _ok(client.put("/api/project", json=bare))
    _ok(_add(client, kept))
    changed = client.put("/api/project", json={**_on_disk(folder)["project"], "devices": [device("mixer", "acme_mixer", zones=4)]})
    before = {"If-Match": changed.headers["etag"]}
    asked = {"answers": {"device:not_connected_mixer": "mixer", "child:not_connected_mixer:zone:02": "03"}}
    first = _ok(client.post(f"/api/project/collections/{ADD}/connect", json=asked, headers=before))
    assert _ok(client.post(f"/api/project/collections/{ADD}/connect", json=asked, headers=before)) == first
    other = {"answers": {"device:not_connected_mixer": ""}}
    assert client.post(f"/api/project/collections/{ADD}/connect", json=other, headers=before).status_code == 409


def test_a_kind_of_thing_there_is_not_is_refused(client):
    picked = {"page": "main", "controls": ["go"], "also": [["device", "mixer"]]}
    assert client.post("/api/collections/preview", json={"picked": picked}).status_code == 422


def test_saved_reopened_and_restarted_an_add_can_still_be_taken_out(client, folder):
    _ok(_add(client, _save(client, "go")))
    again = Engine(str(folder / "project.avc"))
    again.project = load_project(again.project_path)
    again._start_variables()
    rest.set_engine(again)
    assert _ok(client.post(f"/api/project/collections/{ADD}/take-out"))["stays"] == []
    again.persister.stop()


# --- Changing one ---

EDIT = "edit-0001"


def _open(client, collection: dict, id_: str = EDIT, headers: dict | None = None):
    return client.post(f"/api/collections/{collection['id']}/open", json={"id": id_, "version": collection["version"]}, headers=headers or {})


def _put(client, folder: Path, change) -> dict:
    """The project saved again, as the Programmer does, with ``change`` made to it."""
    document = _on_disk(folder)["project"]
    change(document)
    _ok(client.put("/api/project", json=document))
    return document


def _relabel(page: str, label: str):
    def change(document: dict) -> None:
        next(p for p in document["ui"]["pages"] if p["id"] == page)["elements"][0]["label"] = label

    return change


def test_opened_changed_and_kept_it_is_changed_and_the_project_is_as_it_was(client, folder):
    kept = _save(client, "go", description="Mine")
    added = _ok(_add(client, kept))
    before = _on_disk(folder)
    opened = _ok(_open(client, kept))
    assert opened["name"] == "Piece" and [one["id"] for one in _ok(client.get("/api/project/collections"))["added"]] == [ADD]
    _put(client, folder, _relabel(opened["page"], "Start it"))
    answer = client.post(f"/api/project/collections/{EDIT}/keep")
    done = _ok(answer)
    assert (done["stays"], done["collection"]["id"], done["collection"]["description"]) == ([], kept["id"], "Mine")
    assert done["collection"]["version"] != kept["version"] and answer.headers["etag"].strip('"') == done["revision"]
    now, contents = _on_disk(folder), _ok(client.get(f"/api/collections/{kept['id']}"))
    assert now["files"] == before["files"] and now["project"]["added_collections"] == before["project"]["added_collections"]
    assert now["project"]["ui"]["pages"] == before["project"]["ui"]["pages"] and now["project"]["macros"] == before["project"]["macros"]
    element = contents["pages"][0]["elements"][0]
    assert (element["id"], element["label"], element["bindings"]["do"]["press"][0]["macro"]) == ("go", "Start it", "start")
    assert contents["scripts"] == {"room": SCRIPT} and added["parts"]["control"] == ["go_2"]


def test_its_changes_dropped_nothing_is_changed(client, folder):
    kept = _save(client, "go")
    before = _on_disk(folder)
    opened = _ok(_open(client, kept))
    out = f"/api/project/collections/{EDIT}/take-out"
    assert _ok(client.get(out))["changed"] == 0
    _put(client, folder, _relabel(opened["page"], "Start it"))
    assert _ok(client.get(out))["changed"] == 1
    assert _ok(client.post(f"{out}?changed=true"))["stays"] == []
    after = _on_disk(folder)
    assert after["files"] == before["files"] and after["project"]["ui"] == before["project"]["ui"]
    assert _ok(client.get("/api/collections"))["collections"] == [kept]


def test_opened_again_it_is_where_it_was(client, folder):
    kept = _save(client, "go")
    first = _ok(_open(client, kept))
    once = _on_disk(folder)
    again = _open(client, kept, "edit-other")
    assert {**_ok(again), "revision": ""} == {**first, "revision": ""} and _on_disk(folder) == once and again.headers["etag"]


def test_with_its_page_deleted_it_is_opened_afresh(client, folder):
    kept = _save(client, "go")
    before, opened = _on_disk(folder), _ok(_open(client, kept))
    _put(client, folder, lambda d: d["ui"].update(pages=[p for p in d["ui"]["pages"] if p["id"] != opened["page"]]))
    again = _ok(_open(client, kept, "edit-other"))
    now = _on_disk(folder)
    assert again["id"] == "edit-other" and len(now["project"]["added_collections"]) == 1
    assert len(now["project"]["macros"]) == len(before["project"]["macros"]) + 1


def test_what_a_collection_cannot_hold_is_said_before_it_is_kept_without(client, folder):
    kept = _save(client, "level")
    opened = _ok(_open(client, kept))
    own = {"id": "own", "type": "custom", "label": "Own"}
    _put(client, folder, lambda d: next(p for p in d["ui"]["pages"] if p["id"] == opened["page"])["elements"].append(own))
    before = _on_disk(folder)
    refused = client.post(f"/api/project/collections/{EDIT}/keep")
    assert (refused.status_code, refused.json()["code"], [one["where"] for one in refused.json()["left_out"]]) == (409, "stays_behind", ["Own"])
    assert _on_disk(folder) == before and _ok(client.get("/api/collections"))["collections"] == [kept]
    assert _ok(client.post(f"/api/project/collections/{EDIT}/keep?anyway=true"))["collection"]["counts"]["control"] == 1
    assert _on_disk(folder)["project"]["added_collections"] == []


def test_an_empty_one_is_not_kept_and_stays_open(client, folder):
    kept = _save(client, "level")
    opened = _ok(_open(client, kept))
    _put(client, folder, lambda d: next(p for p in d["ui"]["pages"] if p["id"] == opened["page"]).update(elements=[]))
    refused = client.post(f"/api/project/collections/{EDIT}/keep")
    assert (refused.status_code, refused.json()["code"]) == (422, "nothing_to_save")
    assert len(_on_disk(folder)["project"]["added_collections"]) == 1


def test_renamed_or_deleted_while_it_was_open_nothing_is_lost(client):
    kept = _save(client, "level")
    _ok(_open(client, kept))
    _ok(client.patch(f"/api/collections/{kept['id']}", json={"name": "Lobby level"}))
    assert _ok(client.post(f"/api/project/collections/{EDIT}/keep"))["collection"]["name"] == "Lobby level"
    now, = _ok(client.get("/api/collections"))["collections"]
    _ok(_open(client, now))
    _ok(client.delete(f"/api/collections/{kept['id']}"))
    again = _ok(client.post(f"/api/project/collections/{EDIT}/keep"))["collection"]
    assert again["name"] == "Lobby level" and again["id"] != kept["id"]


def test_kept_again_after_a_lost_answer_it_says_what_it_did(client, engine):
    kept, keep = _save(client, "level"), f"/api/project/collections/{EDIT}/keep"
    _ok(_open(client, kept))
    revision = {"If-Match": f'"{engine._project_revision}"'}
    first = client.post(keep, headers=revision)
    assert _ok(client.post(keep, headers=revision)) == _ok(first)
    _ok(_open(client, _ok(first)["collection"], "edit-other"))
    assert client.post(keep).status_code == 404


def test_a_project_changed_underneath_leaves_it_open(client, engine, folder):
    kept = _save(client, "level")
    _ok(_open(client, kept))
    revision = f'"{engine._project_revision}"'
    _put(client, folder, lambda d: d["project"].update(description="Theirs"))
    refused = client.post(f"/api/project/collections/{EDIT}/keep", headers={"If-Match": revision})
    assert (refused.status_code, refused.json()["code"]) == (409, "conflict")
    assert _ok(client.get("/api/collections"))["collections"] == [kept]


def test_nothing_in_an_open_one_starts_by_itself(client, engine, folder):
    follow = {"id": "follow", "type": "state_change", "state_key": "device.display.power"}
    _put(client, folder, lambda d: d["macros"][0].update(triggers=[follow]))
    kept = _ok(client.post("/api/collections", json={"picked": {"page": "main", "controls": ["go"], "macros": ["start"]}, "name": "Piece"}))
    _ok(_open(client, kept))
    fires = {t["id"]: t["enabled"] for t in _ok(client.get("/api/triggers"))["triggers"]}
    assert fires == {"follow": True, "follow_2": False}
    held = next(m for m in _on_disk(folder)["project"]["macros"] if m["id"] == "start_2")
    assert held["triggers"][0]["enabled"] is True
    scripts = ScriptEngine(engine.state, engine.events, engine.devices, folder, project_provider=lambda: engine.project)
    scripts.install()
    scripts.load_scripts([script.model_dump() for script in engine.project.scripts])
    assert {id_: script.handler_count() for id_, script in scripts._scripts.items()} == {"room": 1, "room_2": 0}
    scripts.unload_all()


def test_opening_one_with_a_script_needs_a_programmer_password(client, isolated_auth_config):
    kept = _save(client, "go")
    isolated_auth_config.set("auth", "programmer_password", "")
    refused = _open(client, kept)
    assert refused.status_code == 403 and refused.json()["detail"].startswith("Editing a collection that has a script needs a Programmer password.")
