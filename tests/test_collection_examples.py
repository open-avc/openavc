"""A driver's whole page is made on a few child entities of no system in
particular. It takes the ones its device has, in order, with nobody asked: when
it is added, or once the device says which those are."""

from __future__ import annotations

import pytest

from openavc.core.collection.add import add
from openavc.core.collection.examples import keep_waiting, settle, waiting_in
from openavc.core.collection.match import match
from openavc.core.collection.names import CHILD
from openavc.core.collection.needs import needs_of
from openavc.core.collection.place import Spot
from openavc.core.collection.record import is_changed, parts_of, record_of
from openavc.core.collection.room import Installed, Room
from openavc.core.collection.save import Picked, save
from openavc.core.collection.take_out import take_out
from openavc.core.project_loader import UIElement, UIPage
from tests.collection_helpers import NO_FILES, page, project
from tests.collection_hub import having, hub, hub_page, on, says, source

NOTHING_YET = having()
ALL = ("aa1", "aa2"), ("bb1", "bb2")


def example(driver: str = "acme_hub", senders=ALL[0], receivers=ALL[1], **parts):
    """A page that came with the hub's driver."""
    room = project(hub_page(senders, receivers), devices=(hub(driver),), **parts)
    made = save(Room(room, having(" ".join(map(str, senders)), " ".join(map(str, receivers))), NO_FILES), Picked("hub_example", None), "Hub Example")
    for uses in made.collection.devices["hub"].children.values():
        uses.examples = True
    return made.collection


class Site:
    """A project with a hub in it, and what is known of the hub by now."""

    def __init__(self, knows: Installed = NOTHING_YET, driver: str = "acme_hub", **more):
        self.project, self.knows = project(page("main"), devices=(hub(driver, **more),)), knows

    @property
    def room(self) -> Room:
        return Room(self.project, self.knows, NO_FILES)

    def add(self, piece, id_: str = "one"):
        """Add it as the server does, and answer what there was to ask."""
        room = self.room
        found = match(piece, room, needs_of(piece))
        added = add(room, piece, found, Spot("main"))
        keep_waiting(room, piece.devices, found)
        self.project.added_collections.append(record_of(room, id_, piece, added))
        return [choice for key, choice in found.choices.items() if key.startswith(CHILD) and choice.ask]

    def hears(self, knows: Installed) -> bool:
        self.knows = knows
        return settle(self.room)

    def page(self, at: int = -1) -> UIPage:
        return self.project.ui.pages[at]

    def on(self, at: int = -1):
        return [says(element) for element in self.page(at).elements]

    @property
    def waits(self):
        return self.project.devices[0].examples


def four(senders, receivers):
    return [on(tx, rx) for rx in receivers for tx in senders]


# --- When it is added ---


def test_it_takes_the_ones_the_device_has_in_order_and_asks_nothing():
    site = Site(having("s9 s1 s5", "r2 r1"))
    assert site.add(example()) == []
    assert site.on() == four(("s1", "s5"), ("r1", "r2"))
    assert site.waits == {}


def test_those_the_device_has_itself_stay():
    site = Site(having("aa0 aa2", "bb1 bb2"))
    site.add(example())
    assert site.on() == four(("aa0", "aa2"), ALL[1])


def test_with_fewer_than_it_has_room_for_the_rest_wait_and_fill_in_as_more_appear():
    site = Site(having("s1", "r1"))
    site.add(example())
    assert site.on() == [on("s1", "r1"), on("aa2", "r1"), on("s1", "bb2"), on("aa2", "bb2")]
    assert site.waits == {"sender": {"aa1": "s1", "aa2": ""}, "receiver": {"bb1": "r1", "bb2": ""}}
    assert site.hears(having("s1 s0", "r1"))
    assert site.on() == [on("s1", "r1"), on("s0", "r1"), on("s1", "bb2"), on("s0", "bb2")]
    assert site.waits == {"receiver": {"bb1": "r1", "bb2": ""}}


def test_a_second_one_is_on_the_same_ones_while_the_first_waits():
    site = Site(having("s5", "r1 r2"))
    site.add(example())
    site.knows = having("s1 s5", "r1 r2")  # not settled yet
    site.add(example(), "two")
    assert site.on() == four(("s5", "s1"), ("r1", "r2"))


def test_what_was_to_be_kept_is_kept_and_does_not_wait():
    piece = example()
    for uses in piece.devices["hub"].children.values():
        uses.fixed, uses.examples = "It always uses the one it was saved with.", False
    site = Site()
    site.add(piece)
    assert site.on() == four(*ALL) and site.waits == {}


# --- Once the device says which it has ---


def test_added_before_the_device_has_answered_it_is_settled_once_it_has():
    site = Site()
    assert site.add(example()) == []
    assert site.on() == four(*ALL) and waiting_in(site.project) == {("hub", "sender"), ("hub", "receiver")}
    assert not site.hears(NOTHING_YET)
    assert site.hears(having("s1 s2 s3", "r1 r2"))
    assert site.on() == four(("s1", "s2"), ("r1", "r2"))
    assert site.waits == {} and not waiting_in(site.project)


def test_nothing_changes_again_once_it_is_settled():
    site = Site()
    site.add(example())
    site.hears(having("s1 s2", "r1 r2"))
    before = site.project.model_dump()
    assert not site.hears(having("s0 s7", "r5"))
    assert site.project.model_dump() == before


def test_what_only_a_simulator_or_the_project_has_settles_nothing():
    site = Site(having("s1 s2", "r1 r2", own=False), child_entities={"sender": {"s8": {"label": "Lectern"}}})
    assert site.add(example()) == []
    assert site.on() == four(*ALL) and site.waits["sender"] == {"aa1": "", "aa2": ""}
    assert not site.hears(site.knows)


def test_a_copy_on_another_page_a_macro_and_a_control_on_every_page_follow():
    site = Site()
    site.add(example())
    site.page(0).elements.append(UIElement.model_validate(source("aa2", "bb1", 2, "copied")))
    site.project = type(site.project).model_validate({
        **site.project.model_dump(mode="json"),
        "macros": [{"id": "start", "name": "Start", "steps": [source("aa1", "bb2")["bindings"]["do"]["press"][0]]}],
    })
    site.project.ui.master_elements = [site.project.ui.__class__.model_validate({"master_elements": [{**source("aa1", "bb1", 1, "everywhere"), "pages": ["*"]}]}).master_elements[0]]
    site.hears(having("s1 s2", "r1 r2"))
    assert site.on(0) == [on("s2", "r1")]
    assert site.project.macros[0].steps[0].params == {"tx": "s1", "rx": "r2"}
    assert says(site.project.ui.master_elements[0]) == on("s1", "r1")


def test_what_came_in_is_still_as_it_came_in():
    site = Site()
    site.add(example())
    site.hears(having("s1 s2", "r1 r2"))
    (record,) = site.project.added_collections
    assert not [part for part in parts_of(record) if is_changed(site.room, record, part)]
    take_out(site.room, record)
    assert [page.id for page in site.project.ui.pages] == ["main"]


def test_what_somebody_has_changed_is_still_their_change():
    site = Site()
    site.add(example())
    site.page().elements[0].label = "Lectern"
    site.hears(having("s1 s2", "r1 r2"))
    (record,) = site.project.added_collections
    assert site.page().elements[0].label == "Lectern" and site.on() == four(("s1", "s2"), ("r1", "r2"))
    assert [is_changed(site.room, record, part) for part in parts_of(record)] == [True]


# --- Known by a number ---


def numbered(**parts):
    return example("numbered_hub", (1, 2), (1, 2), **parts)


@pytest.mark.parametrize("is_late", [False, True])
def test_a_number_the_device_does_not_have_is_the_next_one_it_has(is_late):
    knows = having("01 07", "01 02")
    site = Site(NOTHING_YET if is_late else knows, "numbered_hub")
    site.add(numbered())
    assert site.hears(knows) == is_late
    assert site.on() == four((1, 7), (1, 2)) and site.waits == {}
    assert [element.label for element in site.page().elements] == ["Source 1", "Source 7"] * 2


def test_a_number_on_a_page_of_the_projects_own_was_chosen_and_stays():
    site = Site(driver="numbered_hub")
    site.add(numbered())
    site.page(0).elements.append(UIElement.model_validate(source(2, 1, 2, "chosen")))
    site.hears(having("01 07", "01 02"))
    assert site.on(0) == [on(2, 1)]
    assert site.page(0).elements[0].label == "Source 2"
