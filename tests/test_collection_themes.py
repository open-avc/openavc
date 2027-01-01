"""A page with a theme of its own brings it along in a collection, and it goes again with the page."""

import json

import pytest

from openavc.core.collection.file import CollectionUnusable, open_one, write_file
from openavc.core.collection.undo import Before, CannotUndo
from openavc.core.themes import find_theme
from tests import collections_running as running
from tests.collection_helpers import Opened, Place, control, files, page, project, saved, theme
from tests.collections_running import ADD, add, ok, on_disk, put, save

folder, engine, client = running.folder, running.engine, running.client

LOOK = theme(page_defaults={"background_image": "assets://wall.png"}, element_defaults={"button": {"border_radius": 1}})
WALL = {"wall.png": b"\x89PNG wall"}


def _home(own: str = "acme-look", **held) -> Place:
    return Place(project(page("main", control("go"), theme_id=own)), images=WALL, themes={"acme-look": LOOK, **held})


def _piece(home: Place | None = None):
    home = home or _home()
    return saved(home.project, held=home.room.files).collection


def _own(place: Place, id_: str = "main_2") -> str:
    return next(page.theme_id for page in place.project.ui.pages if page.id == id_)


def _empty(**held) -> Place:
    return Place(project(page("main")), **held)


# --- Saved ---


def test_a_page_brings_its_theme_and_the_picture_in_it():
    piece = _piece()
    assert piece.themes == {"acme-look": LOOK} and piece.images.keys() == {"wall.png"} and piece.pages[0].theme_id == "acme-look"
    assert open_one(write_file([piece])).model_dump() == piece.model_dump()


def test_a_dialog_it_opens_brings_its_own():
    go = control("go", bindings={"do": {"press": [{"action": "ui.navigate", "page": "ask"}]}})
    room = project(page("main", go), page("ask", control("yes"), page_type="overlay", theme_id="acme-look"))
    assert saved(room, "go", held=files(images=WALL, themes={"acme-look": LOOK})).collection.themes.keys() == {"acme-look"}


@pytest.mark.parametrize("own, themes", [("", {}), ("light-modern", {})], ids=["the_projects", "one_openavc_comes_with"])
def test_the_projects_theme_and_one_openavc_comes_with_are_not_in_it(own, themes):
    done = saved(_home(own).project, held=_home().room.files)
    assert done.collection.themes == themes and done.collection.pages[0].theme_id == own and done.left_out == []


@pytest.mark.parametrize("held, why", [
    ({}, "It is not in this project."),
    ({"acme-look": {}}, "Missing required fields"),
    ({"acme-look": theme("other")}, "Its id is other inside."),
    ({"acme-look": theme(accent="url(https://example.com/a)")}, "loads something from an address"),
    ({"acme-look": theme(accent="\\75rl(https://example.com/a)")}, "loads something from an address"),
])
def test_one_that_cannot_come_is_said_and_the_page_is_in_the_projects(held, why):
    done = saved(_home().project, held=files(themes=held))
    (left,) = done.left_out
    assert done.collection.themes == {} and done.collection.pages[0].theme_id == ""
    assert left.where == "Main" and left.why.startswith("Its theme acme-look stays behind, and it is drawn in the project's.") and why in left.why


def test_controls_alone_are_drawn_in_the_theme_of_the_page_they_go_on():
    home = _home()
    done = saved(home.project, "go", held=home.room.files)
    assert done.collection.themes == {} and done.collection.controls.theme_id == ""


@pytest.mark.parametrize("bad", [
    theme("other"), {**theme(), "variables": []}, {"id": "acme-look"}, theme(accent="IMAGE-SET('https://example.com/a' 1x)"),
])
def test_a_file_with_a_theme_that_cannot_be_used_is_refused(bad):
    piece = _piece()
    piece.themes["acme-look"] = bad
    with pytest.raises(CollectionUnusable, match="cannot be used"):
        open_one(write_file([piece]))


# --- Added ---


def test_added_the_page_has_its_theme_under_the_same_name():
    place = _empty()
    record = place.add(_piece())
    assert _own(place) == "acme-look" and place.themes == {"acme-look": LOOK} and place.images == WALL
    assert record.parts["theme"].keys() == {"acme-look"}


def test_one_that_draws_the_same_is_used_again_whatever_it_is_called():
    place = _empty(images=WALL, themes={"acme-look": {**LOOK, "name": "Ours"}})
    record = place.add(_piece())
    assert _own(place) == "acme-look" and place.themes == {"acme-look": {**LOOK, "name": "Ours"}} and "theme" not in record.parts


@pytest.mark.parametrize("there", [{"acme-look": theme(accent="#ff0000")}, {"Acme-Look": theme(accent="#ff0000")}, {"acme-look": {}}],
                         ids=["another", "one_whose_file_is_the_same", "one_that_cannot_be_read"])
def test_where_the_project_has_another_of_that_name_it_gets_a_name_of_its_own(there):
    place = _empty(themes=there)
    place.add(_piece())
    assert _own(place) == "acme-look-2" and place.themes["acme-look-2"]["id"] == "acme-look-2"
    assert {name: place.themes[name] for name in there} == there
    names = [held.get("name") for held in place.themes.values()]
    assert len(set(names)) == len(names)


def test_a_name_the_project_uses_for_a_theme_it_does_not_have_is_not_taken():
    place = Place(project(page("main", theme_id="acme-look")))
    place.add(_piece())
    assert (_own(place, "main"), _own(place)) == ("acme-look", "acme-look-2")


def test_a_long_name_with_a_number_is_still_one_a_theme_can_have():
    long = "a" * 64
    home = _home(long, **{long: {**LOOK, "id": long}})
    place = _empty(themes={long: theme(long)})
    place.add(_piece(home))
    assert _own(place) != long and len(_own(place)) <= 64 and _own(place) in place.themes


def test_its_picture_is_found_where_that_has_another_name():
    place = _empty(images={"wall.png": b"\x89PNG another"})
    place.add(_piece())
    assert place.themes["acme-look"]["page_defaults"] == {"background_image": "assets://wall_2.png"}


def test_a_theme_named_and_not_held_is_not_the_projects_own_of_that_name():
    piece = _piece()
    piece.themes.clear()
    place = _empty(themes={"acme-look": theme()})
    place.add(piece)
    assert _own(place) == ""


# --- Taken out, and put back ---


def test_taken_out_its_theme_goes_with_it():
    place = _empty()
    done = place.take_out(place.add(_piece()))
    assert done.stays == [] and place.themes == {} and place.images == {} and "Acme look" in done.names.values()


@pytest.mark.parametrize("use, who", [
    (lambda place: setattr(place.project.ui.pages[0], "theme_id", "acme-look"), "Main uses it."),
    (lambda place: setattr(place.project.ui.settings, "theme_id", "acme-look"), "Panel Settings uses it."),
])
def test_one_something_else_uses_stays_with_its_picture(use, who):
    place = _empty()
    record = place.add(_piece())
    use(place)
    done = place.take_out(record)
    assert {(stay.name, stay.why) for stay in done.stays} == {("Acme look", who), ("wall.png", "The theme Acme look uses it.")}
    assert place.themes.keys() == {"acme-look"} and place.images == WALL


def test_one_somebody_has_changed_stays():
    place = _empty()
    record = place.add(_piece())
    place.themes["acme-look"] = {**LOOK, "variables": {"accent": "#ffffff"}}
    assert ("Acme look", "It has been changed since it was added.") in {(s.name, s.why) for s in place.take_out(record).stays}


def test_a_picture_another_theme_uses_stays():
    place = _empty()
    record = place.add(_piece())
    place.themes["mine"] = {**LOOK, "id": "mine", "name": "Mine"}
    assert [tuple(stay)[:2] for stay in place.take_out(record).stays] == [("wall.png", "The theme Mine uses it.")]


def test_taking_it_out_is_undone_with_its_theme():
    place = _empty()
    record = place.add(_piece())
    before = Before.of(place.room, record)
    undo = before.without(place.take_out(record).goes)
    assert undo.files() == ({}, WALL, {"acme-look": LOOK})
    place.themes["acme-look"] = theme()
    with pytest.raises(CannotUndo):
        undo.put_back(place.room)


# --- Open to be changed ---


def test_open_it_has_a_theme_of_its_own_and_is_the_same_when_it_is_kept():
    home = _home()
    piece = _piece(home)
    opened = Opened(home.project, images=home.images, themes=home.themes).open(piece)
    assert opened.page.theme_id == "acme-look-2" and opened.themes["acme-look-2"]["name"] == "Acme look"
    kept, left_out = opened.kept()
    assert {**kept.model_dump(), "id": ""} == {**piece.model_dump(), "id": ""} and left_out == []


def test_open_its_theme_is_changed_and_the_projects_is_not():
    home = _home()
    opened = Opened(home.project, images=home.images, themes=home.themes).open(_piece(home))
    opened.themes["acme-look-2"] = {**opened.themes["acme-look-2"], "variables": {"accent": "#123456"}}
    assert opened.kept()[0].themes["acme-look"]["variables"] == {"accent": "#123456"} and opened.themes["acme-look"] == LOOK


# --- In the running project ---


@pytest.fixture
def themed(client, folder):
    """The first page with a theme of its own, which has a picture."""
    (folder / "themes").mkdir(exist_ok=True)
    (folder / "themes" / "acme-look.json").write_text(json.dumps({**LOOK, "page_defaults": {"background_image": "assets://go.png"}}), encoding="utf-8")
    put(client, folder, lambda document: document["ui"]["pages"][0].update(theme_id="acme-look"))


def test_what_saving_would_hold_names_the_theme_and_draws_with_it(client, themed):
    shown = ok(client.post("/api/collections/preview", json={"picked": {"page": "main", "controls": None}}))
    assert shown["counts"]["theme"] == 1 and shown["themes"]["acme-look"]["name"] == "Acme look"
    assert {"kind": "theme", "id": "acme-look", "name": "Acme look", "used_by": ["Main"], "without": []} in shown["contents"]


def test_added_taken_out_and_put_back_its_file_comes_and_goes(client, engine, folder, themed):
    sent = []

    async def told(message):
        sent.append(message["type"])

    kept = save(client)
    engine.broadcast_ws = told
    (folder / "themes" / "acme-look.json").write_text(json.dumps(theme()), encoding="utf-8")
    before = on_disk(folder)
    ok(add(client, kept, answers={"child:mixer:zone:02": "01"}))
    after, own = on_disk(folder), find_theme("acme-look-2", folder / "themes")
    assert own["name"] == "Acme look 2" and own["page_defaults"] == {"background_image": "assets://go.png"}
    assert after["files"].keys() - before["files"].keys() >= {"themes/acme-look-2.json"} and sent.count("themes.changed") == 1
    gone = ok(client.post(f"/api/project/collections/{ADD}/take-out", json={"changed": False}))
    assert on_disk(folder)["files"] == before["files"] and sent.count("themes.changed") == 2
    ok(client.post(f"/api/project/collections/undo/{gone['undo']}"))
    assert on_disk(folder)["files"] == after["files"] and sent.count("themes.changed") == 3


def test_a_theme_made_for_an_open_one_goes_with_it(client, folder):
    kept = save(client)
    before = on_disk(folder)
    ok(client.post(f"/api/collections/{kept['id']}/open", json={"id": "edit-0001"}))
    page_id = on_disk(folder)["project"]["added_collections"][0]["editing"]["page"]
    (folder / "themes").mkdir(exist_ok=True)
    (folder / "themes" / "made.json").write_text(json.dumps(theme("made")), encoding="utf-8")
    (folder / "themes" / "apart.json").write_text(json.dumps(theme("apart")), encoding="utf-8")
    put(client, folder, lambda document: next(p for p in document["ui"]["pages"] if p["id"] == page_id).update(theme_id="made"))
    done = ok(client.post("/api/project/collections/edit-0001/keep", json={}))
    assert done["collection"]["counts"]["theme"] == 1
    assert on_disk(folder)["files"].keys() == {*before["files"], "themes/apart.json"}
