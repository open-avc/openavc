"""A saved collection opened to be changed in a running project, through the server's own doors."""

from __future__ import annotations

from pathlib import Path

import pytest

from openavc.core.script_engine import ScriptEngine
from tests import collections_running as running
from tests.collection_helpers import control, page, press
from tests.collections_running import ADD, SCRIPT, add, ok, on_disk, page_in, put, save

folder, engine, client = running.folder, running.engine, running.client


EDIT = "edit-0001"


def _open(client, collection: dict, id_: str = EDIT, headers: dict | None = None):
    return client.post(f"/api/collections/{collection['id']}/open", json={"id": id_, "version": collection["version"]}, headers=headers or {})


def _keep(client, headers: dict | None = None, **how):
    return client.post(f"/api/project/collections/{EDIT}/keep", json=how, headers=headers or {})


def _seen(refused) -> list[list[str]]:
    """Every line of what one was refused with, as somebody who looked at it sends it."""
    said = refused.json()
    return [*([one["where"], one["why"]] for one in said["left_out"]), *([one["kind"], one["id"]] for one in said["offers"]),
            *([one["name"], one["why"]] for one in said["stays"])]


def _relabel(page: str, label: str):
    def change(document: dict) -> None:
        next(p for p in document["ui"]["pages"] if p["id"] == page)["elements"][0]["label"] = label

    return change


def test_opened_changed_and_kept_it_is_changed_and_the_project_is_as_it_was(client, folder):
    kept = save(client, "go", description="Mine")
    added = ok(add(client, kept))
    before = on_disk(folder)
    opened = ok(_open(client, kept))
    assert opened["name"] == "Piece" and [one["id"] for one in ok(client.get("/api/project/collections"))["added"]] == [ADD]
    put(client, folder, _relabel(opened["page"], "Start it"))
    answer = _keep(client)
    done = ok(answer)
    assert (done["stays"], done["collection"]["id"], done["collection"]["description"]) == ([], kept["id"], "Mine")
    assert done["collection"]["version"] != kept["version"] and answer.headers["etag"].strip('"') == done["revision"]
    now, contents = on_disk(folder), ok(client.get(f"/api/collections/{kept['id']}"))
    assert now["files"] == before["files"] and now["project"]["added_collections"] == before["project"]["added_collections"]
    assert now["project"]["ui"]["pages"] == before["project"]["ui"]["pages"] and now["project"]["macros"] == before["project"]["macros"]
    element = contents["pages"][0]["elements"][0]
    assert (element["id"], element["label"], element["bindings"]["do"]["press"][0]["macro"]) == ("go", "Start it", "start")
    assert contents["scripts"] == {"room": SCRIPT} and added["parts"]["control"] == ["go_2"]


def test_its_changes_dropped_nothing_is_changed(client, folder):
    kept = save(client, "go")
    before = on_disk(folder)
    opened = ok(_open(client, kept))
    out = f"/api/project/collections/{EDIT}/take-out"
    assert ok(client.get(out))["changed"] == 0
    put(client, folder, _relabel(opened["page"], "Start it"))
    assert ok(client.get(out))["changed"] == 1
    assert ok(client.post(f"{out}?changed=true"))["stays"] == []
    after = on_disk(folder)
    assert after["files"] == before["files"] and after["project"]["ui"] == before["project"]["ui"]
    assert ok(client.get("/api/collections"))["collections"] == [kept]


def test_opened_again_it_is_where_it_was(client, folder):
    kept = save(client, "go")
    first = ok(_open(client, kept))
    once = on_disk(folder)
    again = _open(client, kept, "edit-other")
    assert {**ok(again), "revision": ""} == {**first, "revision": ""} and on_disk(folder) == once and again.headers["etag"]


def _delete_page(client, folder: Path, id_: str) -> None:
    put(client, folder, lambda d: d["ui"].update(pages=[p for p in d["ui"]["pages"] if p["id"] != id_]))


def test_with_its_page_deleted_it_is_still_open_and_only_dropping_it_closes_it(client, folder):
    """Nothing of the collection, nor of what is left of it here, goes without being asked for."""
    kept, before = save(client, "go"), on_disk(folder)
    _delete_page(client, folder, ok(_open(client, kept))["page"])
    assert ok(_open(client, kept, "edit-other"))["id"] == EDIT
    refused = _keep(client)
    assert (refused.status_code, refused.json()["code"]) == (422, "nothing_to_save") and "was deleted" in refused.json()["detail"]
    assert ok(client.get("/api/collections"))["collections"] == [kept]
    assert ok(client.post(f"/api/project/collections/{EDIT}/take-out?changed=true"))["stays"] == []
    assert on_disk(folder)["files"] == before["files"]
    ok(_open(client, kept, "edit-other"))
    assert "scripts/room_2.py" in on_disk(folder)["files"]


def test_one_of_several_whole_pages_deleted_is_a_change_like_any_other(client, folder):
    picked = {"page": "main", "also": [["page", "other"]]}
    kept = ok(client.post("/api/collections", json={"picked": picked, "name": "Piece"}))
    first = ok(_open(client, kept))["page"]
    second = next(page["id"] for page in on_disk(folder)["project"]["ui"]["pages"] if page["id"] not in ("main", "other", first))
    put(client, folder, _relabel(second, "Changed"))
    _delete_page(client, folder, first)
    once = on_disk(folder)
    assert ok(_open(client, kept, "edit-other"))["id"] == EDIT and on_disk(folder) == once
    contents = ok(client.get(f"/api/collections/{ok(_keep(client))['collection']['id']}"))
    assert [page["elements"][0]["label"] for page in contents["pages"]] == ["Changed"]


EXTRA = 'from openavc import on_event, state\n\n\n@on_event("custom.extra")\ndef heard(event):\n    state.set("var.many", 1)\n\n\ndef more():\n    state.set("var.many", 2)\n'


def _make_more(own: str, folder: Path):
    """A button for a macro that is new, started by itself too, which opens a new dialog with a new script behind it."""
    (folder / "scripts" / "extra.py").write_text(EXTRA)

    def change(document: dict) -> None:
        extra = {"id": "extra", "name": "Extra", "steps": [{"action": "macro", "macro": "start_2"}, {"action": "ui.navigate", "page": "ask"}],
                 "triggers": [{"id": "nightly", "type": "schedule", "cron": "0 1 * * *"}]}
        document["macros"].append(extra)
        document["variables"].append({"id": "many", "type": "number"})
        document["scripts"].append({"id": "extra", "file": "extra.py"})
        ask = page("ask", control("yes", bindings=press({"action": "script.call", "function": "more", "script": "extra"})), page_type="overlay")
        document["ui"]["pages"].append(ask)
        page_in(document, own)["elements"].append(control("more", bindings=press({"action": "macro", "macro": "extra"})))

    return change


def _starting(client) -> dict[str, bool]:
    return {trigger["id"]: trigger["enabled"] for trigger in ok(client.get("/api/triggers"))["triggers"]}


def test_what_is_made_for_an_open_one_rests_with_it_is_saved_with_it_and_goes_with_it(client, engine, folder):
    kept, before = save(client, "go"), on_disk(folder)
    opened = ok(_open(client, kept))
    put(client, folder, _make_more(opened["page"], folder))
    assert _starting(client) == {"nightly": False} and engine.collections.at_rest()["script"] == {"room_2", "extra"}
    now, = ok(client.get("/api/project/collections"))["open"]
    assert (now["id"], sorted(now["parts"]["macro"]), sorted(now["parts"]["script"])) == (EDIT, ["extra", "start_2"], ["extra", "room_2"])
    done = ok(_keep(client))
    after, contents = on_disk(folder), ok(client.get(f"/api/collections/{kept['id']}"))
    assert done["stays"] == [] and after["files"] == before["files"] and after["project"]["macros"] == before["project"]["macros"]
    assert [page["id"] for page in after["project"]["ui"]["pages"]] == ["main", "other"] and after["project"]["variables"] == []
    assert contents["scripts"]["extra"] == EXTRA and _starting(client) == {}
    assert done["collection"]["counts"] == {"control": 2, "page": 1, "macro": 2, "script": 2, "variable": 1, "image": 1, "theme": 0}


@pytest.mark.parametrize("events, joins", [
    (("custom.new", "custom.new"), True),    # what its new button sends, the macro waits for
    (("custom.new", ""), False),             # both send it, which connects neither to the other
    (("custom.ready", "custom.ready"), False),  # the project's own script waits for it too, so it is asked about
])
def test_an_event_makes_one_part_of_it_only_where_it_can_be_no_one_elses(client, folder, events, joins):
    sends, waits_for = events
    kept = save(client, "level")
    own = ok(_open(client, kept))["page"]
    emit = {"action": "event.emit", "event": sends}
    waits = [{"id": "on_it", "type": "event", "event_pattern": waits_for}] if waits_for else []

    def change(document: dict) -> None:
        page_in(document, own)["elements"].append(control("send", bindings=press({"action": "macro", "macro": "sender"})))
        document["macros"] += [{"id": "sender", "name": "Sender", "steps": [emit]},
                               {"id": "mine", "name": "Mine", "steps": [] if waits else [emit], "triggers": waits}]

    put(client, folder, change)
    now, = ok(client.get("/api/project/collections"))["open"]
    assert sorted(now["parts"]["macro"]) == (["mine", "sender"] if joins else ["sender"])
    if not joins:
        assert [one["id"] for one in _keep(client).json()["offers"]] == ["mine"]


def test_an_open_one_says_which_of_its_devices_are_not_in_the_project(client, folder):
    kept = save(client, "level")

    def lacked() -> list[str]:
        ok(_open(client, kept))
        now, = ok(client.get("/api/project/collections"))["open"]
        ok(client.post(f"/api/project/collections/{EDIT}/take-out?changed=true"))
        return now["lacks"]

    first = lacked()
    put(client, folder, lambda document: document.update(devices=[]))
    assert (first, lacked()) == ([], ["Mixer (Acme Mixer)"])


def test_another_one_added_to_its_page_is_part_of_it(client, engine, folder):
    kept, other, plain = save(client, "level"), save(client, "go", name="Other"), save(client, "level", name="Plain")
    before, own = on_disk(folder), ok(_open(client, kept))["page"]
    ok(add(client, other, page=own))
    ok(add(client, plain, "add-0002", page=own, answers={"child:mixer:zone:02": "02"}))
    assert engine.collections.at_rest()["macro"] == {"start_2"}
    done = ok(_keep(client))
    after = on_disk(folder)
    assert (done["stays"], done["collection"]["counts"]["control"], done["collection"]["counts"]["macro"]) == ([], 3, 1)
    assert after["files"] == before["files"] and after["project"]["added_collections"] == [] and len(after["project"]["macros"]) == 1


def test_what_could_be_saved_with_it_is_offered_first(client, folder):
    """A page of the project's own that it goes to, and a macro made meanwhile that nothing in it uses."""
    kept = save(client, "level")
    own = ok(_open(client, kept))["page"]

    def change(document: dict) -> None:
        document["macros"].append({"id": "loose", "name": "Loose", "steps": []})
        page_in(document, own)["elements"].append(control("link", bindings=press({"action": "ui.navigate", "page": "other"})))

    put(client, folder, change)
    refused = _keep(client)
    assert (refused.status_code, refused.json()["code"], refused.json()["left_out"], refused.json()["stays"]) == (409, "look_first", [], [])
    assert [(one["kind"], one["id"]) for one in refused.json()["offers"]] == [("page", "other"), ("macro", "loose")]
    counts = ok(_keep(client, seen=_seen(refused), also=[["page", "other"], ["macro", "loose"]]))["collection"]["counts"]
    now = on_disk(folder)["project"]
    assert (counts["page"], counts["macro"]) == (1, 1) and [macro["id"] for macro in now["macros"]] == ["start"]
    assert [page["id"] for page in now["ui"]["pages"]] == ["main", "other"]


def test_what_another_collection_brought_to_another_page_is_not_offered(client, folder):
    plain, other = save(client, "level"), save(client, "go", name="Other")
    before = on_disk(folder)["project"]["macros"]
    own = ok(_open(client, plain))["page"]
    ok(add(client, other, "add-0002"))
    put(client, folder, _relabel(own, "Louder"))
    ok(_keep(client))
    now = on_disk(folder)["project"]
    assert [one["id"] for one in now["added_collections"]] == ["add-0002"] and len(now["macros"]) == len(before) + 1


def test_the_page_one_is_open_on_is_never_offered(client, folder):
    """Also when a page that is taken goes back to it."""
    kept = save(client, "level")
    own = ok(_open(client, kept))["page"]

    def change(document: dict) -> None:
        for on, to in ((own, "other"), ("other", own)):
            page_in(document, on)["elements"].append(control(f"to_{to}", bindings=press({"action": "ui.navigate", "page": to})))

    put(client, folder, change)
    offers = _keep(client, also=[["page", "other"]]).json()["offers"]
    assert [own] not in [[one["id"]] for one in offers]


@pytest.mark.parametrize("clash, names, controls", [("replace", ["Piece"], [1]), ("keep_both", ["Piece", "Piece 2"], [2, 1])])
def test_one_changed_since_it_was_opened_is_not_written_over_unasked(client, clash, names, controls):
    kept = save(client, "level")
    ok(_open(client, kept))
    newer = save(client, "level", "go", clash="replace")
    refused = _keep(client)
    assert (refused.status_code, refused.json()["code"], refused.json()["changed_since"]) == (409, "look_first", True)
    assert newer["id"] == kept["id"] and ok(client.get("/api/collections"))["collections"] == [newer]
    ok(_keep(client, clash=clash))
    held = sorted(ok(client.get("/api/collections"))["collections"], key=lambda one: one["name"])
    assert ([one["name"] for one in held], [one["counts"]["control"] for one in held]) == (names, controls)


def test_what_the_project_uses_of_it_is_said_first_and_is_an_add_from_then_on(client, engine, folder):
    follow = {"id": "follow", "type": "state_change", "state_key": "device.display.power"}
    put(client, folder, lambda d: d["macros"][0].update(triggers=[follow]))
    kept = ok(client.post("/api/collections", json={"picked": {"page": "main", "controls": ["go"], "macros": ["start"]}, "name": "Piece"}))
    own = ok(_open(client, kept))["page"]
    link = control("link", bindings=press({"action": "ui.navigate", "page": own}))
    put(client, folder, lambda d: page_in(d, "other")["elements"].append(link))
    planned = ok(client.get(f"/api/project/collections/{EDIT}/take-out?changed=true"))["stays"]
    refused = _keep(client)
    assert refused.json()["code"] == "look_first" and refused.json()["stays"] == planned
    assert ("Piece", "Link uses it.") in [(one["name"], one["why"]) for one in planned]
    assert _starting(client) == {"follow": True, "follow_2": False}
    ok(_keep(client, seen=_seen(refused)))
    left, = ok(client.get("/api/project/collections"))["added"]
    assert _starting(client) == {"follow": True, "follow_2": True} and engine.collections.at_rest()["script"] == set()
    put(client, folder, lambda d: page_in(d, "other")["elements"].pop())
    assert ok(client.post(f"/api/project/collections/{left['id']}/take-out"))["stays"] == []
    assert [macro["id"] for macro in on_disk(folder)["project"]["macros"]] == ["start"]


def test_the_projects_own_calls_are_as_they_were_once_it_is_closed(client, folder):
    """A call with no script named reaches the only one that has the function, and there are two while it is open."""
    (folder / "scripts" / "room.py").write_text(EXTRA)
    call = control("call", bindings=press({"action": "script.call", "function": "more"}))
    put(client, folder, lambda d: page_in(d, "main")["elements"].append(call))
    kept, before = save(client, "call"), on_disk(folder)
    ok(_open(client, kept))
    assert page_in(on_disk(folder)["project"], "main")["elements"][-1]["bindings"]["do"]["press"][0]["script"] == "room"
    ok(client.post(f"/api/project/collections/{EDIT}/take-out?changed=true"))
    after = on_disk(folder)
    assert after["project"]["ui"] == before["project"]["ui"] and after["files"] == before["files"]


def test_a_word_in_a_script_of_the_projects_own_keeps_nothing_of_it_here(client, folder):
    kept = save(client, "go")
    (folder / "scripts" / "room.py").write_text('WORDS = ["start_2", "go_2"]\n')
    put(client, folder, lambda d: None)
    ok(_open(client, kept))
    assert ok(_keep(client))["stays"] == []


def test_one_too_big_to_save_says_so(client, folder):
    own = ok(_open(client, save(client, "level")))["page"]
    put(client, folder, lambda d: page_in(d, own)["elements"].extend(control(f"n{i}") for i in range(512)))
    refused = _keep(client)
    assert (refused.status_code, refused.json()["detail"]) == (422, "It holds more than 512 controls.")


def test_what_a_collection_cannot_hold_is_said_before_it_is_kept_without(client, folder):
    kept = save(client, "level")
    opened = ok(_open(client, kept))
    own = {"id": "own", "type": "custom", "label": "Own"}
    put(client, folder, lambda d: next(p for p in d["ui"]["pages"] if p["id"] == opened["page"])["elements"].append(own))
    before = on_disk(folder)
    refused = _keep(client)
    assert (refused.status_code, refused.json()["code"], [one["where"] for one in refused.json()["left_out"]]) == (409, "look_first", ["Own"])
    assert on_disk(folder) == before and ok(client.get("/api/collections"))["collections"] == [kept]
    assert ok(_keep(client, seen=_seen(refused)))["collection"]["counts"]["control"] == 1
    assert on_disk(folder)["project"]["added_collections"] == []


def test_an_empty_one_is_not_kept_and_stays_open(client, folder):
    kept = save(client, "level")
    opened = ok(_open(client, kept))
    put(client, folder, lambda d: next(p for p in d["ui"]["pages"] if p["id"] == opened["page"]).update(elements=[]))
    refused = _keep(client)
    assert (refused.status_code, refused.json()["code"]) == (422, "nothing_to_save")
    assert len(on_disk(folder)["project"]["added_collections"]) == 1


def test_renamed_or_deleted_while_it_was_open_nothing_is_lost(client):
    kept = save(client, "level")
    ok(_open(client, kept))
    ok(client.patch(f"/api/collections/{kept['id']}", json={"name": "Lobby level"}))
    assert ok(_keep(client))["collection"]["name"] == "Lobby level"
    now, = ok(client.get("/api/collections"))["collections"]
    ok(_open(client, now))
    ok(client.delete(f"/api/collections/{kept['id']}"))
    again = ok(_keep(client))["collection"]
    assert again["name"] == "Lobby level" and again["id"] != kept["id"]


def test_kept_again_after_a_lost_answer_it_says_what_it_did(client, engine):
    ok(_open(client, save(client, "level")))
    revision = {"If-Match": f'"{engine._project_revision}"'}
    first = _keep(client, revision)
    assert ok(_keep(client, revision)) == ok(first)
    ok(_open(client, ok(first)["collection"], "edit-other"))
    assert _keep(client).status_code == 404


def test_a_project_changed_underneath_leaves_it_open(client, engine, folder):
    kept = save(client, "level")
    ok(_open(client, kept))
    revision = f'"{engine._project_revision}"'
    put(client, folder, lambda d: d["project"].update(description="Theirs"))
    refused = _keep(client, {"If-Match": revision})
    assert (refused.status_code, refused.json()["code"]) == (409, "conflict")
    assert ok(client.get("/api/collections"))["collections"] == [kept]


def test_nothing_in_an_open_one_starts_by_itself(client, engine, folder):
    follow = {"id": "follow", "type": "state_change", "state_key": "device.display.power"}
    put(client, folder, lambda d: d["macros"][0].update(triggers=[follow]))
    kept = ok(client.post("/api/collections", json={"picked": {"page": "main", "controls": ["go"], "macros": ["start"]}, "name": "Piece"}))
    ok(_open(client, kept))
    fires = {t["id"]: t["enabled"] for t in ok(client.get("/api/triggers"))["triggers"]}
    assert fires == {"follow": True, "follow_2": False}
    held = next(m for m in on_disk(folder)["project"]["macros"] if m["id"] == "start_2")
    assert held["triggers"][0]["enabled"] is True
    scripts = ScriptEngine(engine.state, engine.events, engine.devices, folder)
    scripts.at_rest = lambda: engine.collections.at_rest()["script"]
    scripts.install()
    scripts.load_scripts([script.model_dump() for script in engine.project.scripts])
    assert {id_: script.handler_count() for id_, script in scripts._scripts.items()} == {"room": 1, "room_2": 0}
    scripts.unload_all()


def test_opening_one_with_a_script_needs_a_programmer_password(client, isolated_auth_config):
    kept = save(client, "go")
    isolated_auth_config.set("auth", "programmer_password", "")
    refused = _open(client, kept)
    assert refused.status_code == 403 and refused.json()["detail"].startswith("Editing a collection that has a script needs a Programmer password.")
