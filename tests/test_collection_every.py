"""A matrix of every output and input a device has lists every one of the
device it is added for, with nobody asked about any of them."""

import pytest

from openavc.core.collection_every import NothingToList, chosen_in, list_all, list_every
from openavc.core.collection_add import add
from openavc.core.collection_place import Spot
from openavc.core.collection_problems import left_in
from openavc.core.collection_record import record_of
from tests.collection_helpers import Opened, Place, control, device, element, page, press, project, saved, send

ROUTE = send("router", "route", input="$input", output="$output")


def _router(outputs: int | None = 2, inputs: int | None = 2, id_: str = "router", driver: str = "acme_router"):
    return device(id_, driver, **({"outputs": outputs, "inputs": inputs} if outputs else {}))


def _sides(outputs, inputs, **row) -> dict:
    return {
        "sources": [{"value": n, **row} for n in inputs],
        "destinations": [{"value": n, "route_key": f"device.router.output.{n:02}.input", **row} for n in outputs],
    }


def _matrix(config: dict | None = None, **bindings) -> dict:
    return control("routes", "matrix", matrix_config=config or _sides((1, 2), (1, 2)), bindings={"do": {"route": [ROUTE]}, **bindings})


def _piece(*controls, outputs: int | None = 2, **room):
    controls = controls or (_matrix(),)
    return saved(project(page("main", *controls), devices=(_router(outputs),), **room), *(c["id"] for c in controls)).collection


class Here(Place):
    """A project that collections are added to as the server adds them."""

    def put(self, piece, id_: str = "one", **answers: str):
        given = {key.replace("__", ":"): value for key, value in answers.items()}
        found = chosen_in(self.room, piece, answers=given)
        added = add(self.room, piece, found, Spot("main"))
        list_every(self.room, piece, found, added)
        self.project.added_collections.append(record_of(self.room, id_, piece, added))
        return found

    def lists(self, axis: str = "destinations", id_: str = "routes"):
        return [row["value"] for row in element(self.project, id_).matrix_config[axis]]

    def lines(self):
        return [(one.id, one.fix) for one in left_in(self.room, self.project.added_collections[0]).to_check]


def _here(*devices) -> Here:
    return Here(project(devices=devices or (_router(4, 3),)))


@pytest.mark.parametrize("outputs, inputs", [(4, 3), (1, 1), (2, 2), (40, 1)])
def test_it_lists_every_one_of_the_device_it_is_added_for(outputs, inputs):
    here = _here(_router(outputs, inputs))
    found = here.put(_piece())
    assert (here.lists(), here.lists("sources")) == ([*range(1, outputs + 1)], [*range(1, inputs + 1)])
    assert element(here.project, "routes").matrix_config["destinations"][-1]["route_key"] == f"device.router.output.{outputs:02}.input"
    assert (found.questions, [choice.key for choice in found.to_see], here.lines()) == ([], ["device:router"], [])


def test_a_second_one_for_another_device_lists_what_that_one_has():
    here = _here(_router(4, 3), _router(1, 2, "annex"))
    here.put(_piece())
    here.put(_piece(), "two", device__router="annex")
    config = element(here.project, "routes_2").matrix_config
    assert config["destinations"] == [{"value": 1, "route_key": "device.annex.output.01.input"}]
    assert [row["value"] for row in config["sources"]] == [1, 2]


@pytest.mark.parametrize("config", [
    _sides((1, 2), (1, 2), label="Room"),
    {**_sides((1,), (1, 2))},
    {**_sides((1, 2), (1, 2)), "destinations": [{"value": 1, "route": [ROUTE]}, {"value": 2}]},
    {**_sides((1, 2), (1, 2)), "destinations": [{"value": 1, "label": "Lobby"}, {"value": 2}]},
], ids=["named", "some", "own_action", "one_named"])
def test_a_list_somebody_chose_stays_as_it_is(config):
    here = _here()
    here.put(_piece(_matrix(config)))
    assert here.lists() == [row["value"] for row in config["destinations"]]


def test_a_name_the_set_up_wrote_is_the_one_the_device_here_has():
    config = _sides((1, 2), (1, 2))
    for n, row in enumerate(config["destinations"], 1):
        row["label"] = ["Lobby", "output 2"][n - 1]
    router = {**_router(), "child_entities": {"output": {"1": {"label": "Lobby"}}}}
    piece = saved(project(page("main", _matrix(config)), devices=(router,)), "routes").collection
    here = _here({**_router(3, 1), "child_entities": {"output": {"2": {"label": "Bar"}}}})
    here.put(piece)
    assert [row["label"] for row in element(here.project, "routes").matrix_config["destinations"]] == ["output 1", "Bar", "output 3"]


@pytest.mark.parametrize("write", [str, "{:02}".format], ids=["plain", "padded"])
def test_an_id_is_written_as_the_rows_had_it(write):
    config = _sides((1, 2), (1, 2))
    for row in (*config["destinations"], *config["sources"]):
        row["value"] = write(row["value"])
    here = _here(_router(11, 1))
    here.put(_piece(_matrix(config)))
    assert here.lists() == [write(n) for n in range(1, 12)]


def test_a_row_that_is_no_input_stays_where_it_was():
    for off in (0, 2):
        config = _sides((1, 2), (1, 2))
        config["sources"].insert(off, {"value": 0, "label": "Off"})
        here = _here()
        here.put(_piece(_matrix(config)))
        assert here.lists("sources") == ([0, 1, 2, 3] if off == 0 else [1, 2, 3, 0])


def test_the_order_it_was_put_in_stays_for_the_same_ones():
    here = _here(_router(2, 2))
    here.put(_piece(_matrix(_sides((2, 1), (1, 2)))))
    assert here.lists() == [2, 1]


def test_one_that_a_button_uses_too_is_still_asked():
    here = _here()
    mute = control("mute", bindings=press(send("router", "mute_output", output_id=2, audio_level=1)))
    found = here.put(_piece(_matrix(), mute), child__router__output__02="04")
    assert [choice.key for choice in found.to_see] == ["device:router", "child:router:output:02"]
    assert element(here.project, "mute").bindings["do"]["press"][0]["params"]["output_id"] == 4
    assert here.lists() == [1, 2, 3, 4]


@pytest.mark.parametrize("outputs, lines", [(4, []), (None, [("routes", "")])])
def test_only_the_list_of_every_one_is_spoken_of_when_somebody_chose_the_other(outputs, lines):
    """Made on a router with more outputs than the two it lists, and the two inputs it has."""
    here = _here(_router(outputs, 3))
    here.put(_piece(_matrix(_sides((1, 2), (1, 2))), outputs=6))

    def about_it():
        return [line for line in here.lines() if line[0]]

    assert (here.lists(), about_it()) == ([1, 2], lines)
    here.project.devices[0].config = {"outputs": 9, "inputs": 5}
    assert about_it() == [("routes", "list")]
    list_all(here.room, here.project.added_collections[0], "routes")
    assert (here.lists(), here.lists("sources"), about_it()) == ([1, 2], [1, 2, 3, 4, 5], [])


def test_kinds_that_always_stay_the_same_do():
    piece, here = _piece(), _here()
    piece.devices["router"].children["output"].fixed = "It always uses the one it was saved with."
    here.put(piece)
    assert (here.lists(), here.lists("sources")) == ([1, 2], [1, 2, 3])


@pytest.mark.parametrize("router", [_router(9, 9), _router(1, 1), _router(None)], ids=["bigger", "smaller", "not_said"])
def test_when_all_of_them_do_nothing_is_asked_or_left_to_do(router):
    piece, here = _piece(), _here(router)
    for uses in piece.devices["router"].children.values():
        uses.fixed = "It always uses the one it was saved with."
    assert here.put(piece).questions == []
    assert (here.lists(), here.lists("sources"), here.lines()) == ([1, 2], [1, 2], [])


# --- Before the device has said which it has ---


def test_examples_are_listed_until_the_device_says_what_it_has():
    here = _here(_router(None))
    here.put(_piece())
    assert (here.lists(), here.lines()) == ([1, 2], [("routes", "")])
    record = here.project.added_collections[0]
    with pytest.raises(NothingToList):
        list_all(here.room, record, "routes")
    here.project.devices[0].config = {"outputs": 3, "inputs": 1}
    assert here.lines() == [("routes", "list")]
    list_all(here.room, record, "routes")
    assert (here.lists(), here.lists("sources"), here.lines()) == ([1, 2, 3], [1], [])


def test_a_device_that_has_more_later_is_listed_when_somebody_says_so():
    here = _here(_router(2, 2))
    here.put(_piece())
    for outputs in (3, 5):
        assert here.lines() == []
        here.project.devices[0].config["outputs"] = outputs
        assert (here.lists()[-1] < outputs, here.lines()) == (True, [("routes", "list")])
        list_all(here.room, here.project.added_collections[0], "routes")
        assert here.lists() == [*range(1, outputs + 1)]
    for outputs in (4, 0):  # some went, or it is away
        here.project.devices[0].config["outputs"] = outputs
        assert here.lines() == []


def test_one_side_is_listed_when_only_that_is_known():
    here = _here(_router(None))
    here.put(_piece())
    here.project.devices[0].config = {"outputs": 3}
    list_all(here.room, here.project.added_collections[0], "routes")
    assert (here.lists(), here.lists("sources"), here.lines()) == ([1, 2, 3], [1, 2], [("routes", "")])
    here.project.devices[0].config["inputs"] = 1
    list_all(here.room, here.project.added_collections[0], "routes")
    assert (here.lists("sources"), here.lines()) == ([1], [])


def test_there_is_nothing_to_say_once_it_has_those_or_somebody_changed_the_list():
    for change in ("same", "changed"):
        here = _here(_router(None))
        here.put(_piece())
        here.project.devices[0].config = {"outputs": 2, "inputs": 2} if change == "same" else {"outputs": 3, "inputs": 3}
        if change == "changed":
            config = element(here.project, "routes").matrix_config
            config["destinations"] = config["destinations"][:1]
        assert here.lines() == []


def test_added_with_no_device_it_lists_all_of_the_one_it_is_connected_to():
    here = Here(project())
    here.put(_piece())
    record = here.project.added_collections[0]
    assert here.lines() == []  # what it waits for is the device
    here.project.devices.append(project(devices=(_router(4, 3, "annex"),)).devices[0])
    here.connect(record, device__not_connected_router="annex")
    assert here.lines() == [("routes", "list")]
    list_all(here.room, record, "routes")
    assert here.lists() == [1, 2, 3, 4]


# --- Keeping what it knows ---


@pytest.mark.parametrize("devices", [(), (_router(9, 9),)], ids=["no_device", "a_bigger_one"])
def test_opened_and_kept_it_still_lists_every_one(devices):
    piece = _piece()
    opened = Opened(project(page("main", control("routes")), devices=devices), {}).open(piece)
    kept, _ = opened.kept()
    assert kept.devices == piece.devices and kept.devices["router"].children["output"].every.keys() == {"routes"}


def test_a_row_taken_out_while_it_is_open_ends_that():
    opened = Opened(project(devices=()), {}).open(_piece())
    config = opened.page.elements[0].matrix_config
    config["destinations"] = config["destinations"][:1]
    children = opened.kept()[0].devices["router"].children
    assert (children["output"].every, children["input"].every.keys()) == ({}, {"routes"})


def test_a_device_that_has_not_said_what_it_has_is_not_known_to_have_every_one():
    children = _piece(outputs=None).devices["router"].children
    assert [uses.every for uses in children.values()] == [{}, {}]
