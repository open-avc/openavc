"""Changing a collection: opened on a page of its own in a project, and kept again as that page then is."""

import pytest

from openavc.core.collection_edit import changed, open_apart, waited
from openavc.core.collection_file import Collection
from openavc.core.collection_room import Room
from openavc.core.project_loader import MacroConfig, PageBackground, UIElement
from tests.collection_helpers import (
    INSTALLED, Place, control, device, element, files, page, press, project, saved, send, shows,
)

EDIT = "edit-0001"
HEAR = """from openavc import devices, on_event, state


@on_event("custom.ready")
async def hear(event):
    state.set("var.status", "on")
    await devices.send("display", "power_on")
"""


class Opened(Place):
    """A project with one collection open in it."""

    def open(self, piece: Collection):
        added, self.record = open_apart(self.room, piece, EDIT)
        self.scripts |= {name.removesuffix(".py"): source for name, source in added.scripts.items()}
        self.images |= added.images
        self.project.added_collections.append(self.record)
        return self

    @property
    def page(self):
        return next(page for page in self.project.ui.pages if page.id == self.record.editing.page)

    def put_on(self, *controls: dict):
        self.page.elements += [UIElement.model_validate(one) for one in controls]

    def kept(self):
        """What it is now, and what would stay behind."""
        done = self._now()
        return done.collection, done.left_out

    def news(self):
        return [tuple(one) for one in self._now().news]

    def _now(self):
        return changed(Room(self.project, INSTALLED, files(self.scripts, self.images), waited(self.record)), self.record)


def _home() -> Place:
    """A control with a macro, a trigger, a variable, a script, a picture, a dialog, a zone, a link and a group behind it."""
    ready = {"action": "event.emit", "event": "custom.ready"}
    level = send("mixer", "set_level", zone=2, level=5)
    go = control("go", parent="box", icon="assets://go.png", bindings=press(
        {"action": "macro", "macro": "start"}, {"action": "ui.navigate", "page": "ask"}, {"action": "ui.navigate", "page": "other"},
    ) | shows("var.status"))
    macro = {
        "id": "start", "name": "Start", "steps": [send("display", "power_on"), ready, level, {"action": "group.command", "group": "all", "command": "power_on"}],
        "triggers": [{"id": "follow", "type": "state_change", "state_key": "var.status"}],
    }
    return Place(project(
        page("main", control("box", "group"), go), page("other"), page("ask", control("yes"), page_type="overlay"),
        devices=(device("display", "acme_display", "Projector"), device("mixer", "acme_mixer", zones=4)),
        variables=[{"id": "status", "type": "string", "label": "Status"}], scripts=[{"id": "room", "file": "room.py", "description": "Hears"}],
        macros=[macro], device_groups=[{"id": "all", "name": "All displays", "device_ids": ["display"]}],
    ), {"room": HEAR}, {"go.png": b"\x89PNG one"})


def _piece(**picked) -> Collection:
    home = _home()
    return saved(home.project, "box", held=home.room.files, **picked).collection


def _alike(piece: Collection) -> dict:
    return {**piece.model_dump(mode="json"), "id": ""}


# --- Kept with nothing done to it ---


@pytest.mark.parametrize("place", [
    _home, lambda: Place(project()), lambda: Place(project(devices=(device("screen", "acme_display"), device("amp", "acme_mixer")))),
    lambda: Place(project(devices=(device("display", "rival_display"),))),
], ids=["where_it_was_made", "nothing_here", "devices_of_other_names", "another_make"])
def test_kept_with_nothing_done_to_it_it_is_the_same(place):
    piece, held = _piece(), place()
    kept, left_out = Opened(held.project, held.scripts, held.images).open(piece).kept()
    assert _alike(kept) == _alike(piece) and left_out == []


@pytest.mark.parametrize("picked", [{"page_id": "main"}, {"page_id": "", "macros": ("start",)}, {"page_id": "", "scripts": ("room",)}],
                         ids=["a_page", "a_macro", "a_script"])
def test_a_page_a_macro_or_a_script_alone_is_the_same_too(picked):
    home = _home()
    piece = saved(home.project, held=home.room.files, **picked).collection
    kept, _ = Opened(home.project, home.scripts, home.images).open(piece).kept()
    assert _alike(kept) == _alike(piece)


def test_what_the_programmer_said_of_a_device_and_a_zone_stays_said():
    piece, home = _piece(), _home()
    piece.devices["display"].name, piece.devices["mixer"].children["zone"].fixed = "Any projector", "It always uses the one it was saved with."
    kept, _ = Opened(home.project, home.scripts, home.images).open(piece).kept()
    assert _alike(kept) == _alike(piece)


# --- Opened ---


def test_it_is_all_its_own_and_the_project_is_as_it_was():
    home = _home()
    before = home.dump()
    place = Opened(home.project, home.scripts, home.images).open(_piece())
    assert place.record.parts["script"].keys() == {"room_2"} and place.scripts["room"] == HEAR
    assert place.page.name == "Piece" and {e.id for e in place.page.elements} == {"box_2", "go_2"}
    place.project.ui.pages = place.project.ui.pages[:3]
    now = place.dump()
    assert now["ui"] == before["ui"] and now["macros"][0] == before["macros"][0] and now["devices"] == before["devices"]


def test_one_with_no_controls_has_an_empty_page_to_put_some_on():
    home = _home()
    piece = saved(home.project, page_id="", held=home.room.files, macros=("start",)).collection
    place = Opened(home.project, home.scripts, home.images).open(piece)
    assert place.page.elements == [] and place.record.editing.names["macro"] == {"start_2": "start"}
    place.put_on(control("run", bindings=press({"action": "macro", "macro": "start_2"})))
    kept, _ = place.kept()
    assert kept.controls.elements[0].bindings["do"]["press"][0]["macro"] == "start"


# --- Changed ---


def test_a_control_put_on_the_same_device_asks_for_no_other_device():
    place = Opened(project(devices=(device("screen", "acme_display", "Side"),))).open(_piece())
    place.put_on(control("off", bindings=press(send("screen", "power_off"))))
    kept, _ = place.kept()
    assert kept.devices.keys() == {"display", "mixer"} and kept.devices["display"].name == "Projector"
    assert set(kept.devices["display"].commands) == {"power_on", "power_off"}
    assert kept.controls.elements[-1].bindings["do"]["press"][0]["device"] == "display"


def test_what_is_new_never_takes_the_name_of_what_was_there():
    """The project's own start and display, used beside the collection's own."""
    home = _home()
    home.project.devices[0].driver = "rival_display"
    place = Opened(home.project, home.scripts, home.images).open(_piece())
    place.put_on(control("mine", bindings=press({"action": "macro", "macro": "start"}, send("display", "power_off"))))
    kept, _ = place.kept()
    run, off = kept.controls.elements[-1].bindings["do"]["press"]
    assert (run["macro"], off["device"]) == ("start_2", "display_2")
    assert {m.id for m in kept.macros} == {"start", "start_2"} and kept.devices["display_2"].driver == "rival_display"
    assert kept.devices["display"].driver == "acme_display" and kept.devices["display"].name == "Projector"


def test_a_page_and_a_macro_called_something_else_stay_so():
    home = _home()
    place = Opened(home.project, home.scripts, home.images).open(_piece())
    next(m for m in place.project.macros if m.id == "start_2").name = "Begin"
    next(p for p in place.project.ui.pages if p.id == "ask_2").name = "Really"
    kept, _ = place.kept()
    assert (kept.macros[0].name, kept.pages[0].name, kept.name) == ("Begin", "Really", "Piece")


def test_its_page_is_called_what_the_collection_is_while_it_is_open_where_its_own_name_is_taken():
    piece = saved(project(page("main", control("go"), name="Main"))).collection
    place = Opened(project(page("main", name="Main"))).open(piece)
    assert [p.name for p in place.project.ui.pages] == ["Main", "Piece"]
    assert place.kept()[0].pages[0].name == "Main"


def test_its_page_has_the_name_of_the_collection_beside_one_that_has_it_too():
    place = Opened(project(page("main", name="Piece"))).open(saved(project(page("main", control("go"))), "go").collection)
    assert [p.name for p in place.project.ui.pages] == ["Piece", "Piece"]
    assert place.kept()[0].name == "Piece"


def test_what_was_deleted_is_gone_and_what_it_used_is_not_asked_for():
    home = _home()
    place = Opened(home.project, home.scripts, home.images).open(_piece())
    element(place.project, "go_2").bindings = {}
    place.project.macros = [m for m in place.project.macros if m.id != "start_2"]
    kept, _ = place.kept()
    assert kept.macros == [] and kept.groups == {} and kept.outside == {} and "mixer" not in kept.devices


def test_only_what_newly_stays_behind_is_said():
    moves = {"action": "macro", "macro": "gone"}
    piece = saved(project(page("main", control("go", bindings=press(moves)))), "go").collection
    place = Opened(project()).open(piece)
    assert place.kept()[1] == []
    place.put_on({"id": "own", "type": "custom", "label": "Own"})
    kept, left_out = place.kept()
    assert [one.where for one in left_out] == ["Own"] and [e.id for e in kept.controls.elements] == ["go"]


def test_what_is_set_for_the_page_its_controls_are_on_is_said_to_stay_behind():
    place = Opened(project()).open(saved(project(page("main", control("go"))), "go").collection)
    place.page.snap.columns, place.page.name = 24, "Other"
    assert place.kept()[1] == []
    place.page.background = PageBackground(color="#112233")
    assert [one.where for one in place.kept()[1]] == ["Other"]


def test_what_a_person_may_not_have_meant_is_said_first():
    place = Opened(project(devices=(device("bar", "rival_display", "Bar Display"), device("mixer", "acme_mixer", zones=4)))).open(_piece())
    assert place.news() == []
    place.put_on(control("off", bindings=press(send("bar", "power_off"))))
    assert place.news() == [
        ("Bar Display (Rival Display)", "What you added uses this device, and the rest uses Projector (Acme Display). When you add the collection to a project, it asks for both.")]
    for one in place.project.ui.pages:
        one.elements = []
    assert place.news() == [("Piece", "All of its controls were deleted. Only what is not on a page is left in it.")]


def test_a_device_of_another_sort_is_nothing_to_look_at():
    piece = _piece()
    piece.devices["display"].category = "display"
    place = Opened(project(devices=(device("bar", "rival_display"), device("mixer", "acme_mixer", zones=4)))).open(piece)
    place.put_on(control("off", bindings=press(send("bar", "power_off"))))
    assert place.news() == []


def test_with_nothing_left_there_is_nothing_to_keep():
    place = Opened(project()).open(saved(project(page("main", control("go"))), "go").collection)
    place.page.elements = []
    with pytest.raises(ValueError):
        place.kept()


def test_a_macro_of_the_projects_own_stays_out_until_something_here_runs_it():
    place = Opened(project(macros=[{"id": "night", "name": "Night"}])).open(saved(project(page("main", control("go"))), "go").collection)
    assert place.kept()[0].macros == []
    element(place.project, "go").bindings = press({"action": "macro", "macro": "night"})
    assert [type(m) for m in place.kept()[0].macros] == [MacroConfig]
