"""Collections through the server's own doors: saved, added, connected and taken out of a running project."""

from __future__ import annotations

import errno
import json
import os
from pathlib import Path
from typing import Any

import pytest

from openavc.api import rest
from openavc.core.engine import Engine
from openavc.core.project_loader import ChildEntityConfig, load_project
from tests import collections_running as running
from tests.collection_helpers import MIXER, control, device, send
from tests.collections_running import ADD, PNG, SCRIPT, add, ok, on_disk, page_in, put, save

folder, engine, client = running.folder, running.engine, running.client


# --- Saving ---


def test_what_saving_would_hold_is_shown_first_and_nothing_is_kept(client):
    shown = ok(client.post("/api/collections/preview", json={"picked": {"page": "main", "controls": ["go"]}}))
    assert shown["counts"] == {"control": 1, "page": 0, "macro": 1, "script": 1, "variable": 0, "image": 1, "theme": 0}
    assert {(c["kind"], c["name"]) for c in shown["contents"]} == {("macro", "Start"), ("script", "room.py"), ("image", "go.png")}
    assert [d["name"] for d in shown["devices"]] == ["Display"] and shown["spans"].keys() == {"landscape", "portrait"}
    assert shown["images"].keys() == {"go.png"} and shown["pages"][0]["elements"][0]["id"] == "go"
    assert ok(client.get("/api/collections"))["collections"] == []


@pytest.mark.parametrize("label, said", [("Go", "Go"), ("Start", "the control Start")])
def test_a_control_of_the_same_name_as_the_macro_it_runs_is_said_to_be_one(client, engine, label, said):
    element = engine.project.ui.pages[0].elements[0]
    assert element.id == "go"
    element.label = label
    shown = ok(client.post("/api/collections/preview", json={"picked": {"page": "main", "controls": ["go"]}}))
    assert next(c["used_by"] for c in shown["contents"] if c["name"] == "Start") == [said]


def test_a_saved_one_is_listed_opened_renamed_and_deleted(client):
    kept = save(client, "level", description=" For the lobby ")
    listed, = ok(client.get("/api/collections"))["collections"]
    assert listed == kept and (kept["name"], kept["description"], kept["unread"]) == ("Piece", "For the lobby", False)
    assert ok(client.get(f"/api/collections/{kept['id']}"))["pages"][0]["elements"][0]["id"] == "level"
    assert ok(client.patch(f"/api/collections/{kept['id']}", json={"name": "Level"}))["name"] == "Level"
    ok(client.delete(f"/api/collections/{kept['id']}"))
    assert client.get(f"/api/collections/{kept['id']}").status_code == 404


def test_a_name_that_is_taken_is_asked_about(client):
    first = save(client, "level")
    body = {"picked": {"page": "main", "controls": ["go"]}, "name": "piece"}
    taken = client.post("/api/collections", json=body)
    assert (taken.status_code, taken.json()["code"], taken.json()["id"]) == (409, "name_taken", first["id"])
    assert ok(client.post("/api/collections", json={**body, "clash": "replace"}))["id"] == first["id"]
    assert ok(client.post("/api/collections", json={**body, "clash": "keep_both"}))["name"] == "piece 2"


def test_the_words_a_device_is_asked_for_by_and_a_zone_that_never_changes(client):
    kept = save(client, "level", devices={"mixer": "Room audio"}, fixed={"mixer": ["zone"]})
    assert kept["devices"][0]["name"] == "Room audio" and kept["devices"][0]["children"][0]["fixed"]
    assert ok(client.post(f"/api/collections/{kept['id']}/questions", json={}))["choices"][1]["ask"] is False


@pytest.mark.parametrize("picked, name", [({"page": "nope"}, "x"), ({"page": "main", "controls": ["nope"]}, "x")])
def test_nothing_to_save_is_said(client, picked, name):
    answer = client.post("/api/collections", json={"picked": picked, "name": name})
    assert (answer.status_code, answer.json()["code"]) == (422, "nothing_to_save")


def test_a_blank_name_is_refused(client):
    assert client.post("/api/collections", json={"picked": {"page": "main"}, "name": "   "}).status_code == 422


# --- As a file ---


def test_downloaded_and_opened_it_is_the_same_and_its_scripts_are_new_here(client):
    kept = save(client, "go")
    download = client.get(f"/api/collections/{kept['id']}/file")
    assert 'filename="Piece.json"' in download.headers["content-disposition"]
    assert client.post("/api/collections/file", content=download.content).json()["code"] == "name_taken"
    opened = ok(client.post("/api/collections/file?clash=keep_both", content=download.content))
    assert (opened["name"], opened["unread"]) == ("Piece 2", True)
    assert ok(client.get(f"/api/collections/{opened['id']}"))["runs"] == {"room": ["hear runs by itself on the event custom.ready."]}
    ok(add(client, opened))
    assert ok(client.get(f"/api/collections/{opened['id']}"))["unread"] is False


@pytest.mark.parametrize("raw, status", [(b"{}", 422), (b"not a file", 422), (b"x" * (4 * 1024 * 1024 + 1), 413)],
                         ids=["empty", "not_json", "too_large"])
def test_a_file_that_is_not_a_collection_is_refused_with_why(client, raw, status):
    answer = client.post("/api/collections/file", content=raw)
    assert answer.status_code == status and answer.json()["detail"]
    assert ok(client.get("/api/collections"))["collections"] == []


# --- Adding ---


def test_added_with_its_files_and_taken_out_again(client, engine, folder):
    kept = save(client, "go")
    (folder / "scripts" / "room.py").write_bytes(SCRIPT.replace("power_on", "power_off").encode())
    (folder / "assets" / "go.png").write_bytes(PNG + b" two")
    before = on_disk(folder)
    answer = add(client, kept)
    added = ok(answer)
    assert added["parts"] == {"control": ["go_2"], "macro": ["start_2"], "script": ["room_2"], "image": ["go_2.png"]}
    assert answer.headers["etag"] == f'"{engine._project_revision}"' and added["not_running"] == [] and added["waiting"] == []
    now = on_disk(folder)
    assert now["files"]["assets/go_2.png"] == PNG and "scripts/room_2.py" in now["files"]
    assert now["project"]["added_collections"][0]["id"] == ADD
    _taken_out(client, folder)
    after = on_disk(folder)
    assert after["files"] == before["files"] and after["project"]["ui"] == before["project"]["ui"]
    assert after["project"]["macros"] == before["project"]["macros"] and after["project"]["added_collections"] == []


def _taken_out(client, folder):
    """Asked what that would do, nothing is changed."""
    now = on_disk(folder)
    plan = ok(client.get(f"/api/project/collections/{ADD}/take-out"))
    assert plan["stays"] == [] and {(one["kind"], one["name"]) for one in plan["goes"]} == {
        ("control", "Go"), ("macro", "Start 2"), ("script", "room_2.py"), ("image", "go_2.png")} and on_disk(folder) == now
    ok(client.post(f"/api/project/collections/{ADD}/take-out"))


def test_a_script_with_windows_line_endings_is_added_with_each_line_ending_once(client, folder):
    script = folder / "scripts" / "room.py"
    script.write_bytes(script.read_bytes().replace(b"\n", b"\r\n"))
    ok(add(client, save(client, "go")))
    added = (folder / "scripts" / "room_2.py").read_bytes()
    assert b"\r" not in added.replace(os.linesep.encode(), b"\n") and added.count(b"\n") == script.read_bytes().count(b"\n")


def _undo(client, answer):
    return client.post(f"/api/project/collections/undo/{answer['undo']}")


def test_taking_one_out_can_be_undone_and_done_again(client, engine, folder):
    ok(add(client, save(client, "go")))
    before = on_disk(folder)
    out = ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    assert on_disk(folder)["files"] != before["files"]
    # What was made meanwhile stays.
    put(client, folder, lambda document: document["macros"].append({"id": "later", "name": "Later", "steps": []}))
    ok(_undo(client, out))
    now = on_disk(folder)
    assert now["files"] == before["files"] and now["project"]["ui"] == before["project"]["ui"]
    assert [macro["id"] for macro in now["project"]["macros"]] == ["start", "start_2", "later"]
    assert now["project"]["added_collections"] == before["project"]["added_collections"]
    # Asked again, because the answer was lost, and then once something else was changed.
    assert _undo(client, out).status_code == 200 and on_disk(folder) == now
    put(client, folder, lambda document: document["macros"].pop())
    now = on_disk(folder)
    assert _undo(client, out).status_code == 404 and on_disk(folder) == now
    assert _undo(client, {"undo": "nothing"}).status_code == 404
    again = ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    assert on_disk(folder)["project"]["added_collections"] == [] and again["undo"] != out["undo"]


def test_connecting_can_be_undone_and_leaves_it_as_it_was_added(client, folder):
    kept = save(client, "go", "level")
    put(client, folder, lambda document: document.update(devices=[]))
    added = ok(add(client, kept))
    put(client, folder, lambda document: document.update(devices=[device("screen", "acme_display")]))
    before = on_disk(folder)
    key, = [one["key"] for one in added["waiting"] if "display" in one["key"]]
    done = ok(client.post(f"/api/project/collections/{ADD}/connect", json={"answers": {key: "screen"}}))
    assert on_disk(folder)["project"]["macros"] != before["project"]["macros"]
    put(client, folder, lambda document: page_in(document, "other").update(name="Second"))
    ok(_undo(client, done))
    now = on_disk(folder)
    assert now["files"] == before["files"] and now["project"]["ui"]["pages"][1]["name"] == "Second"
    assert [now["project"][part] for part in ("macros", "added_collections")] == [before["project"][part] for part in ("macros", "added_collections")]


def test_what_somebody_changed_goes_only_when_that_is_asked_for(client, folder):
    kept = save(client, "go")
    parts = ok(add(client, kept))["parts"]
    document = on_disk(folder)["project"]
    next(m for m in document["macros"] if m["id"] in parts["macro"])["name"] = "Mine"
    ok(client.put("/api/project", json=document))
    out = f"/api/project/collections/{ADD}/take-out"
    plan, whole = ok(client.get(out)), ok(client.get(f"{out}?changed=true"))
    assert "Mine" in {one["name"] for one in plan["stays"]} and (plan["changed"], whole["changed"]) == (1, 1)
    assert whole["stays"] == [] and "Mine" in [one["name"] for one in whole["goes"]]
    assert ok(client.post(f"{out}?changed=true"))["stays"] == []
    left = on_disk(folder)["project"]
    assert left["added_collections"] == [] and not {m["id"] for m in left["macros"]} & set(parts["macro"])


def test_a_question_is_asked_and_nothing_is_changed(client, folder):
    kept = save(client, "level")
    before = on_disk(folder)
    answer = add(client, kept)
    question, = (one for one in answer.json()["choices"] if one["ask"])
    assert question["used_by"] == ["Level"]
    assert (answer.status_code, answer.json()["code"], question["key"]) == (409, "needs_answer", "child:mixer:zone:02")
    assert on_disk(folder) == before
    ok(add(client, kept, answers={question["key"]: "03"}))
    element = on_disk(folder)["project"]["ui"]["pages"][1]["elements"][-1]
    assert element["bindings"]["show"]["value"]["key"] == "device.mixer.zone.03.level"


def test_sent_again_after_a_lost_reply_it_is_added_once(client, engine, folder):
    kept, revision = save(client, "go"), f'"{engine._project_revision}"'
    first = add(client, kept, headers={"If-Match": revision})
    once = on_disk(folder)
    again = add(client, kept, headers={"If-Match": revision})
    assert ok(first)["revision"] == engine._project_revision and ok(again) == ok(first)
    assert again.headers["etag"] == first.headers["etag"] and on_disk(folder) == once


def test_sent_again_once_the_project_has_changed_it_does_not_say_what_the_project_is_now(client, engine):
    kept = save(client, "go")
    first = ok(add(client, kept))
    ok(add(client, kept, "add-other"))
    again = ok(add(client, kept))
    assert again == {**first, "revision": "", "connected": None}


def test_the_answer_says_what_everything_was_connected_to_and_those_answers_make_it_again(client, folder):
    """Undone, connected to the zones chosen, and made again it is on those zones."""
    kept = save(client, "level")
    first = ok(add(client, kept, answers={"child:mixer:zone:02": "04"}))
    assert first["connected"] == {"device:mixer": "mixer", "child:mixer:zone:02": "04"}
    once = on_disk(folder)
    ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    assert ok(add(client, kept, answers=first["connected"]))["parts"] == first["parts"]
    assert on_disk(folder) == once


def test_what_waited_waits_again_in_an_add_made_again_with_the_device_there_now(client, folder):
    """The device was left open, so it is not guessed, and what is on it is asked once it is chosen."""
    kept = save(client, "level")
    bare = {**on_disk(folder)["project"], "devices": []}
    ok(client.put("/api/project", json=bare))
    first = ok(add(client, kept))
    assert first["connected"] == {"device:mixer": ""}
    ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    ok(client.put("/api/project", json={**bare, "devices": [device("mixer", "acme_mixer", zones=4)]}))
    again = ok(add(client, kept, answers=first["connected"]))
    assert [w["key"] for w in again["waiting"]] == ["device:not_connected_mixer"] and again["can_connect"]


def test_a_project_changed_underneath_is_left_as_it_is(client, engine, folder):
    kept, revision = save(client, "go"), f'"{engine._project_revision}"'
    ok(add(client, kept, "add-other"))
    before = on_disk(folder)
    answer = add(client, kept, headers={"If-Match": revision})
    assert (answer.status_code, answer.json()["code"]) == (409, "conflict") and on_disk(folder) == before


def test_a_collection_saved_over_since_is_not_added_in_place_of_the_one_asked_for(client, folder):
    kept = save(client, "go")
    save(client, "level", clash="replace")
    before = on_disk(folder)
    answer = add(client, kept, version=kept["version"])
    assert (answer.status_code, answer.json()["code"]) == (409, "changed") and on_disk(folder) == before


@pytest.mark.parametrize("fails", ["project_file", "beside"])
def test_a_disk_that_fills_leaves_the_project_whole(client, engine, monkeypatch, fails):
    folder = Path(engine.project_path).parent
    kept = save(client, "go")
    (folder / "assets" / "go.png").write_bytes(PNG + b" two")
    (folder / "scripts" / "room.py").write_bytes(SCRIPT.replace("power_on", "power_off").encode())
    before, held = on_disk(folder), engine.project.model_dump()

    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    if fails == "beside":
        monkeypatch.setattr("openavc.core.change_files.atomic_write_bytes", full)
    else:
        monkeypatch.setattr("openavc.core.project_loader.atomic_write_bytes", full)
    answer = add(client, kept)
    assert answer.status_code == 500 and "full" in answer.json()["detail"]
    assert on_disk(folder) == before and engine.project.model_dump() == held


def test_a_file_that_cannot_be_used_is_listed_by_the_name_it_gives(client, engine):
    kept = save(client, "go")
    path = engine.collections.library.folder / f"{kept['id']}.json"
    newer = json.loads(path.read_text(encoding="utf-8")) | {"project_format_version": "99.0.0", "saved_with": "99.0.0"}
    path.write_text(json.dumps(newer), encoding="utf-8")
    listed = ok(client.get("/api/collections"))
    assert listed["collections"] == []
    [one] = listed["unusable"]
    assert (one["id"], one["name"]) == (kept["id"], kept["name"]) and "99.0.0" in one["why"]


def test_controls_need_a_page(client):
    kept = save(client, "go")
    answer = add(client, kept, page="gone")
    assert answer.status_code == 422 and "page" in answer.json()["detail"]


def test_a_script_is_new_code_and_needs_a_programmer_password(client, folder, isolated_auth_config):
    with_script, without = save(client, "go"), save(client, "level", name="Level")
    isolated_auth_config.set("auth", "programmer_password", "")
    refused = add(client, with_script)
    assert refused.status_code == 403 and refused.json()["detail"].startswith("Adding a collection that has a script needs a Programmer password.")
    assert on_disk(folder)["project"]["added_collections"] == []
    ok(add(client, without, answers={"child:mixer:zone:02": "03"}))


@pytest.mark.parametrize("theirs", [b"# caf\xe9\n", "a folder"])
def test_a_script_file_that_cannot_be_read_is_never_written_over(client, folder, theirs):
    kept = save(client, "go")
    ok(client.delete("/api/scripts/room"))
    (folder / "scripts/room.py").mkdir() if theirs == "a folder" else (folder / "scripts/room.py").write_bytes(theirs)
    ok(add(client, kept))
    assert [s["file"] for s in on_disk(folder)["project"]["scripts"]] == ["room_2.py"]
    ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    assert (folder / "scripts/room.py").is_dir() or (folder / "scripts/room.py").read_bytes() == theirs


def test_a_link_among_the_images_is_never_written_over(client, folder, tmp_path):
    kept, picture = save(client, "go"), folder / "assets/go.png"
    (tmp_path / "theirs.png").write_bytes(PNG)
    picture.unlink()
    picture.symlink_to(tmp_path / "theirs.png")
    ok(add(client, kept))
    assert picture.is_symlink() and (folder / "assets/go_2.png").read_bytes() == PNG


def test_a_script_file_nothing_runs_from_is_never_written_over(client, engine, folder):
    kept = save(client, "go")
    ok(client.delete("/api/scripts/room"))
    (folder / "scripts" / "room.py").write_text("# somebody's notes\n", encoding="utf-8")
    assert ok(add(client, kept))["parts"]["script"] == ["room_2"]
    assert (folder / "scripts" / "room.py").read_text(encoding="utf-8") == "# somebody's notes\n"


def test_the_zones_a_running_device_has_are_offered_by_their_own_names(client, engine):
    kept = save(client, "level")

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
    choice = ok(client.post(f"/api/collections/{kept['id']}/questions", json={}))["choices"][1]
    del engine.devices._devices["mixer"]
    assert {("07", "Balcony (zone 07)"), ("08", "Zone 08")} <= {(o["id"], o["name"]) for o in choice["options"]}


# --- Connecting later ---


def test_what_was_not_here_is_listed_and_connected_when_it_is(client, engine, folder):
    kept = save(client, "go")
    bare = {**on_disk(folder)["project"], "devices": []}
    ok(client.put("/api/project", json=bare))
    assert [w["key"] for w in ok(add(client, kept))["waiting"]] == ["device:not_connected_display"]
    listed, = ok(client.get("/api/project/collections"))["added"]
    assert (listed["id"], listed["name"], listed["waiting"][0]["options"]) == (ADD, "Piece", [])
    assert (listed["pages"], listed["uses"]) == (["Other"], [])
    document = on_disk(folder)["project"]
    document["devices"] = [device("lobby", "acme_display")]
    ok(client.put("/api/project", json=document))
    asked = ok(client.post(f"/api/project/collections/{ADD}/questions", json={}))["choices"]
    assert (asked[0]["chosen"], asked[0]["ask"]) == ("lobby", True)
    here, = listed["waiting"][0]["controls"]
    for control_, same in ((here, asked), ("another", [])):
        assert ok(client.post(f"/api/project/collections/{ADD}/questions", json={"control": control_}))["choices"] == same
    done = ok(client.post(f"/api/project/collections/{ADD}/connect", json={"answers": {"device:not_connected_display": "lobby"}}))
    assert done["waiting"] == []
    now = on_disk(folder)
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
    kept = save(client, "level")
    ok(add(client, kept, "add-0001", answers={"child:mixer:zone:02": "03"}))
    ok(add(client, kept, "add-0002", page="main", answers={"child:mixer:zone:02": "04"}))
    listed = ok(client.get("/api/project/collections"))["added"]
    assert [(one["pages"], one["uses"]) for one in listed] == [
        (["Other"], ["Mixer", "Zone 03"]), (["Main"], ["Mixer", "Zone 04"])]
    assert listed[0]["parts"].keys() == {"control"}


def test_zones_kept_without_a_device_to_check_them_against_are_said_on_adding(client, engine):
    kept = save(client, "level")
    engine.project.devices[1].config = {}
    added = ok(add(client, kept))
    assert added["waiting"] == []
    kept_as_saved = {"name": "Zone 02", "note": "Mixer has not reported any zone yet. Check that this is the right one.", "kind": "", "id": "", "choose": False, "list": False, "controls": ["level_2"]}
    assert added["to_check"] == [kept_as_saved]
    ok(client.post(f"/api/project/collections/{ADD}/take-out"))
    assert ok(add(client, kept, answers=added["connected"]))["to_check"] == added["to_check"]
    # What is said of them follows what the device says it has.
    for zones, problems in ((1, ["Mixer has no zone 02. Choose another zone for it."]), (4, [])):
        engine.project.devices[1].config = {"zones": zones}
        listed, = ok(client.get("/api/project/collections"))["added"]
        assert (listed["to_check"], [one["note"] for one in listed["problems"]]) == ([], problems)


def test_what_was_looked_at_goes_off_the_list_and_stays_off(client, engine):
    mixer = engine.project.devices[1]
    mixer.child_entities = {"zone": {"02": ChildEntityConfig(label="Bar")}}
    kept = save(client, "level")
    mixer.config, mixer.child_entities = {}, {}
    note = ok(add(client, kept))["to_check"][0]["note"]
    for names, left in ([["Bar (zone 03)"], 1], [["Bar (zone 02)"], 0]):
        done = client.post(f"/api/project/collections/{ADD}/checked", json={"note": note, "names": names})
        assert done.headers["etag"] == f'"{ok(done)["revision"]}"'
        listed, = ok(client.get("/api/project/collections"))["added"]
        assert len(listed["to_check"]) == left
    # Said by mistake, it is put back.
    again = {"note": note, "names": ["Bar (zone 02)"], "done": False}
    ok(client.post(f"/api/project/collections/{ADD}/checked", json=again))
    assert len(ok(client.get("/api/project/collections"))["added"][0]["to_check"]) == 1
    # Said in other words since, that is what was looked at.
    engine.project.devices[1].child_entities = {"zone": {"02": ChildEntityConfig(label="Patio")}}
    listed, = ok(client.get("/api/project/collections"))["added"]
    now = [{"note": line["note"], "names": [line["name"]]} for line in listed["to_check"]]
    assert [one["note"] for one in now] == ["Bar (zone 02) is Patio (zone 02) on Mixer. Check that this is the right one."]
    ok(client.post(f"/api/project/collections/{ADD}/checked", json=now[0]))
    assert ok(client.get("/api/project/collections"))["added"][0]["to_check"] == []
    gone = client.post("/api/project/collections/gone/checked", json={"note": note, "names": []})
    assert gone.status_code == 404


def test_a_matrix_lists_all_a_device_has_once_it_has_said(client, engine, folder):
    zones = [{"value": n, "route_key": f"device.mixer.zone.{n:02}.level"} for n in range(1, 5)]
    matrix = control("routes", "matrix", matrix_config={"sources": [{"value": 1}], "destinations": zones}, bindings={
        "do": {"route": [send("mixer", "set_level", zone="$output", level="$input")]}})
    put(client, folder, lambda document: page_in(document, "main")["elements"].append(matrix))
    kept = save(client, "routes")
    put(client, folder, lambda document: document["devices"][1].update(config={}))

    def rows():
        return [row["value"] for page in engine.project.ui.pages for e in page.elements if e.id == "routes_2" for row in e.matrix_config["destinations"]]

    def lists():
        return client.post(f"/api/project/collections/{ADD}/list", json={"control": "routes_2"})

    line, = ok(add(client, kept))["to_check"]
    assert (line["kind"], line["id"], line["list"], line["controls"], lists().status_code) == ("control", "routes_2", False, ["routes_2"], 404)
    put(client, folder, lambda document: document["devices"][1].update(config={"zones": 6}))
    assert ok(client.get("/api/project/collections"))["added"][0]["to_check"][0]["list"]
    done = ok(lists())
    # Asked again, as after an answer that was lost, it says what it did.
    assert (rows(), done["to_check"], ok(lists())) == ([1, 2, 3, 4, 5, 6], [], done)
    ok(_undo(client, done))
    assert rows() == [1, 2, 3, 4] and ok(client.get("/api/project/collections"))["added"][0]["to_check"][0]["list"]


def test_what_does_not_work_is_listed_until_it_is_put_right(client, folder, monkeypatch):
    kept = save(client, "go")
    one = ok(add(client, kept))
    assert one["problems"] == []
    document = on_disk(folder)["project"]
    document["added_collections"][0]["made_for"] = {"display": {"role": {"name": "Display", "driver": "rival_display"}}}
    macro = next(m for m in document["macros"] if m["id"] in one["parts"]["macro"])
    was, macro["steps"][0]["command"] = macro["steps"][0]["command"], "gone"
    ok(client.put("/api/project", json=document))
    listed, = ok(client.get("/api/project/collections"))["added"]
    assert [(p["note"], p["kind"], p["id"]) for p in listed["problems"]] == [
        ("Display has no Gone. Choose another command for it.", "macro", macro["id"])]
    macro["steps"][0]["command"] = was
    ok(client.put("/api/project", json=document))
    assert ok(client.get("/api/project/collections"))["added"][0]["problems"] == []


def test_taking_out_asked_again_after_a_lost_answer_says_what_it_did_and_later_that_it_is_gone(client):
    kept = save(client, "go")
    added = add(client, kept)
    before = {"If-Match": added.headers["etag"]}
    first = ok(client.post(f"/api/project/collections/{ADD}/take-out", headers=before))
    assert ok(client.post(f"/api/project/collections/{ADD}/take-out", headers=before)) == first
    ok(add(client, kept, "add-other"))
    assert client.post(f"/api/project/collections/{ADD}/take-out", headers=before).status_code == 404


def test_connecting_asked_again_after_a_lost_answer_says_what_it_did(client, folder):
    kept = save(client, "level")
    bare = {**on_disk(folder)["project"], "devices": []}
    ok(client.put("/api/project", json=bare))
    ok(add(client, kept))
    changed = client.put("/api/project", json={**on_disk(folder)["project"], "devices": [device("mixer", "acme_mixer", zones=4)]})
    before = {"If-Match": changed.headers["etag"]}
    asked = {"answers": {"device:not_connected_mixer": "mixer", "child:not_connected_mixer:zone:02": "03"}}
    first = ok(client.post(f"/api/project/collections/{ADD}/connect", json=asked, headers=before))
    assert ok(client.post(f"/api/project/collections/{ADD}/connect", json=asked, headers=before)) == first
    other = {"answers": {"device:not_connected_mixer": ""}}
    assert client.post(f"/api/project/collections/{ADD}/connect", json=other, headers=before).status_code == 409


def test_a_kind_of_thing_there_is_not_is_refused(client):
    picked = {"page": "main", "controls": ["go"], "also": [["device", "mixer"]]}
    assert client.post("/api/collections/preview", json={"picked": picked}).status_code == 422


def test_saved_reopened_and_restarted_an_add_can_still_be_taken_out(client, folder):
    ok(add(client, save(client, "go")))
    again = Engine(str(folder / "project.avc"))
    again.project = load_project(again.project_path)
    again._start_variables()
    rest.set_engine(again)
    assert ok(client.post(f"/api/project/collections/{ADD}/take-out"))["stays"] == []
    again.persister.stop()


def test_a_picture_looks_as_it_does_in_use(client, folder):
    """One of a row of sources is on, a list has its rows, a switch on its own stays off."""
    def lit(id_: str, key: str, value: Any) -> dict[str, Any]:
        return control(id_, bindings={"show": {"look": {"key": key, "condition": {"equals": value}, "style_active": {}, "style_inactive": {}}}})

    zone = "device.mixer.zone.{}".format
    controls = [
        lit("east", zone("01.level"), 0), lit("west", zone("01.level"), -10), lit("mute", zone("01.mute"), True),
        control("online", "status_led", bindings={"show": {"look": {"key": "device.mixer.connected", "map": {"true": "#00ff00"}}}}),
        control("zones", "list", bindings={"show": {"items": {"key_pattern": zone("*.name")}, "value": {"key": "var.zone"}}}),
        control("go_2", bindings={"do": {"press": [send("mixer", "set_level", zone=2, level=0)]}}),
    ]

    def change(document):
        page_in(document, "main")["elements"] += controls
        document["variables"].append({"id": "zone", "type": "string", "default": ""})
        document["devices"][1]["child_entities"] = {"zone": {"2": {"label": "Bar"}}}

    put(client, folder, change)
    assert ok(client.get(f"/api/collections/{save(client, *(one['id'] for one in controls))['id']}"))["state"] == {
        zone("01.level"): 0, "device.mixer.connected": True, zone("01.name"): "Zone 01", zone("02.name"): "Bar", "var.zone": "01"}


def test_a_picture_has_a_source_on_each_output_by_the_names_they_had(client, folder):
    sides = {side: [{"value": n, "label_key": f"device.mixer.zone.{n:02}.name", "route_key": f"device.mixer.zone.{n:02}.level"} for n in of]
             for side, of in (("sources", (1, 2)), ("destinations", (2, 3, 4)))}
    matrix = control("routes", "matrix", matrix_config=sides, bindings={"do": {"route": [send("mixer", "set_level", zone="$output", level="$input")]}})

    def change(document):
        page_in(document, "main")["elements"].append(matrix)
        document["devices"][1]["child_entities"] = {"zone": {"2": {"label": "Bar"}}}

    put(client, folder, change)
    zone = "device.mixer.zone.{}".format
    assert ok(client.get(f"/api/collections/{save(client, 'routes')['id']}"))["state"] == {
        zone("01.name"): "Zone 01", zone("02.name"): "Bar", zone("03.name"): "Zone 03", zone("04.name"): "Zone 04",
        zone("02.level"): 1, zone("03.level"): 2, zone("04.level"): 1}
