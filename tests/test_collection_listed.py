"""The zones and channels a control lists for a person to pick from follow the
ones the control was connected to: a matrix's outputs, a dropdown's choices."""

from tests.collection_helpers import added, control, device, element, matched, page, press, project, saved, send


def _matrix(*outputs: int, **bindings):
    rows = [{"value": n, "label": f"Room {n}", "route_key": f"device.router.output.{n:02}.input"} for n in outputs]
    return control("routes", "matrix", matrix_config={
        "sources": [{"value": 1, "label": "PC"}, {"value": 0, "label": "Off"}], "destinations": rows,
    }, bindings={"do": {"route": [send("router", "route", output="$output", input="$input")]}, **bindings})


def _router(outputs: int = 8, inputs: int = 8):
    return device("router", "acme_router", outputs=outputs, inputs=inputs)


def _rows(room, id_: str = "routes") -> list[tuple]:
    return [(row["value"], row["route_key"]) for row in element(room, id_).matrix_config["destinations"]]


def _piece(*controls):
    return saved(project(page("main", *controls), devices=(_router(),)), *(c["id"] for c in controls)).collection


def test_a_matrix_sends_to_the_outputs_it_was_connected_to():
    room = project(devices=(_router(),))
    added(_piece(_matrix(1, 2)), room, answers={"child:router:output:01": "03", "child:router:output:02": "04"})
    assert _rows(room) == [(3, "device.router.output.03.input"), (4, "device.router.output.04.input")]
    assert [row["value"] for row in element(room, "routes").matrix_config["sources"]] == [1, 0]


def test_a_second_matrix_lists_the_same_outputs():
    room = project(devices=(_router(2),))
    for id_ in ("routes", "routes_2"):
        assert [choice.key for choice in matched(_piece(_matrix(1, 2)), room).questions] == ["child:router:input:01"]
        added(_piece(_matrix(1, 2)), room)
        assert [value for value, _key in _rows(room, id_)] == [1, 2]


def test_a_row_with_its_own_action_follows_that_one():
    mixer = device("mixer", "acme_mixer", zones=4)
    matrix = _matrix(1)
    matrix["matrix_config"]["destinations"][0]["route"] = [send("mixer", "set_mute", zone="$output", muted=False)]
    room = project(devices=(_router(), mixer))
    piece = saved(project(page("main", matrix), devices=(_router(), mixer)), "routes").collection
    added(piece, room, answers={"child:mixer:zone:01": "03"})
    assert element(room, "routes").matrix_config["destinations"][0]["value"] == 3


def test_a_dropdown_sends_the_zone_each_choice_was_connected_to():
    choices = control("pick", "select", options=[{"label": "Bar", "value": "1"}, {"label": "Patio", "value": "2"}, {"label": "None", "value": "none"}],
                      bindings={"do": {"change": [send("router", "mute_output", output_id="$value", audio_level=1)]}})
    room = project(devices=(_router(),))
    added(_piece(choices), room, answers={"child:router:output:02": "05"})
    assert [option["value"] for option in element(room, "pick").options] == ["1", "5", "none"]


def test_a_route_uses_up_its_output_and_not_its_input():
    room = project(page("main", control("own", bindings=press(send("router", "route", output=1, input=1)))), devices=(_router(),))
    choices = matched(_piece(control("go", bindings=press(send("router", "route", output=1, input=1)))), room).choices
    assert (choices["child:router:output:01"].chosen, choices["child:router:input:01"].chosen) == ("02", "01")


def _to_all(id_: str, n: int, reading: str):
    return control(id_, bindings=press(send("router", "route_all", input=n), label={"source": "state", "key": f"device.router.input.{n:02}.{reading}"}))


def test_an_input_sent_everywhere_is_picked_like_any_source_and_stays_when_it_is_added_again():
    room = project(page("main", *(_to_all(f"own_{n}", n, "label") for n in (1, 2))), devices=(_router(),))
    found = matched(_piece(*(_to_all(f"all_{n}", n, "label") for n in (1, 2))), room)
    assert [found.choices[f"child:router:input:0{n}"].chosen for n in (1, 2)] == ["01", "02"]
    assert not found.questions


def test_an_input_that_more_is_shown_of_than_its_name_is_worked_and_the_next_one_is_suggested():
    room = project(page("main", _to_all("own", 1, "input")), devices=(_router(),))
    assert matched(_piece(_to_all("all", 1, "input")), room).choices["child:router:input:01"].chosen == "02"


def test_a_parameter_that_only_looks_like_one_stays_as_it_is():
    room = project(devices=(_router(),))
    added(_piece(control("go", bindings=press(send("router", "mute_output", output_id=2, audio_level=7)))), room,
          answers={"child:router:output:02": "04"})
    assert element(room, "go").bindings["do"]["press"][0]["params"] == {"output_id": 4, "audio_level": 7}


def test_taking_a_route_off_an_output_is_no_input_to_connect():
    piece = _piece(control("off", bindings=press(send("router", "route", output=1, input=0))))
    assert piece.devices["router"].children.keys() == {"output"}
