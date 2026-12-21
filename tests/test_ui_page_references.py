"""Bindings that name something the project does not contain.

Six shapes came back clean from the AI write door: a macro, a page, a device, a
command, a state key's device, and a ``value_map`` matching none of the select's
own options. The Builder's ``validateProject`` had caught most of them for a
while; the write door had never looked at any.

Every device, command and macro here is invented. This tests a platform
capability, not a driver.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.core.project_loader import ProjectConfig
from openavc.ui.page_references import reference_findings
from openavc.ui.page_review import do_action_dicts

PAGES = {"main", "audio"}
DEVICES = {"acme_amp", "acme_switcher"}
MACROS = {"system_on"}
COMMANDS = {"acme_amp": {"mute_on", "mute_off", "set_level"}}


def _press(*actions) -> dict:
    return {"bindings": {"do": {"press": list(actions)}}}


def _page(elements) -> object:
    project = ProjectConfig.model_validate({
        "project": {"id": "refs", "name": "Refs", "description": ""},
        "ui": {"settings": {}, "pages": [{
            "id": "main", "name": "Main", "elements": elements, "layouts": [],
        }], "master_elements": []},
    })
    return project.ui.pages[0]


def _findings(elements, **kwargs) -> list:
    return reference_findings(
        _page(elements),
        page_ids=PAGES,
        device_ids=DEVICES,
        macro_ids=MACROS,
        device_commands=COMMANDS.get,
        **kwargs,
    )


def _messages(elements, **kwargs) -> list[str]:
    return [f.message for f in _findings(elements, **kwargs)]


@pytest.mark.parametrize(
    ("element", "expected"),
    [
        pytest.param(
            {"id": "nav_bad", "type": "page_nav", "target_page": "nowhere"},
            "navigates to page 'nowhere', which does not exist",
            id="page_nav target",
        ),
        pytest.param(
            {"id": "btn", "type": "button",
             **_press({"action": "ui.navigate", "page": "nowhere"})},
            "navigates to page 'nowhere', which does not exist",
            id="navigate action",
        ),
        pytest.param(
            {"id": "btn", "type": "button",
             **_press({"action": "macro", "macro": "nope"})},
            "runs macro 'nope', which does not exist",
            id="macro",
        ),
        pytest.param(
            {"id": "btn", "type": "button",
             **_press({"action": "device.command", "device": "ghost", "command": "mute_on"})},
            "commands device 'ghost', which is not in this project",
            id="device",
        ),
        pytest.param(
            {"id": "btn", "type": "button",
             **_press({"action": "device.command", "device": "acme_amp", "command": "explode"})},
            "sends 'explode' to 'acme_amp', which its driver does not have",
            id="command",
        ),
        pytest.param(
            {"id": "lbl", "type": "label",
             "bindings": {"show": {"value": {"key": "device.ghost.level"}}}},
            "no device 'ghost' is in this project",
            id="state key device",
        ),
    ],
)
def test_each_dangling_shape_is_named(element, expected) -> None:
    messages = _messages([element])
    assert len(messages) == 1, messages
    assert expected in messages[0]
    # The valid set is in the sentence, because the caller cannot see it.
    assert "acme" in messages[0] or "main" in messages[0] or "system_on" in messages[0]


def test_a_value_map_key_no_option_can_produce() -> None:
    """The select's own options are the only values the map will ever be handed."""
    messages = _messages([{
        "id": "sel", "type": "select",
        "options": [{"label": "A", "value": "a"}, {"label": "B", "value": "b"}],
        "bindings": {"do": {"change": [{"action": "value_map", "map": {
            "x": {"action": "device.command", "device": "acme_amp", "command": "mute_on"},
            "a": {"action": "device.command", "device": "acme_amp", "command": "mute_off"},
        }}]}},
    }])
    assert len(messages) == 1, messages
    assert "maps 'x'" in messages[0]
    assert "not among its options (a, b)" in messages[0]


def _value_map_select(options, keys) -> dict:
    return {
        "id": "sel", "type": "select",
        "options": [{"label": str(v), "value": v} for v in options],
        "bindings": {"do": {"change": [{"action": "value_map", "map": {
            key: {"action": "device.command", "device": "acme_amp", "command": "mute_on"}
            for key in keys
        }}]}},
    }


@pytest.mark.parametrize(
    ("options", "keys"),
    [
        pytest.param(["hdmi1", "hdmi2"], ["HDMI1", "HDMI2"], id="apart from case"),
        pytest.param([True, False], ["true", "False"], id="a boolean as the panel sends it"),
        pytest.param([1.0, 2.5], ["1", "2.5"], id="a number as the panel sends it"),
    ],
)
def test_a_value_map_key_an_option_picks_the_way_the_server_does_is_reached(options, keys) -> None:
    """The panel sends an option's value as JavaScript spells it, and the
    server picks a value map's key for it as it picks every authored map's:
    the exact key, then one apart from case. Each such key is reached."""
    assert _messages([_value_map_select(options, keys)]) == []


def test_a_value_map_key_an_exact_key_shadows_is_still_stray() -> None:
    """An option picks its exact key first, so a key that differs from it only
    in case is never reached while the exact one is there."""
    messages = _messages([_value_map_select(["hdmi1"], ["hdmi1", "HDMI1"])])
    assert len(messages) == 1, messages
    assert "maps 'HDMI1', which is not among its options (hdmi1)" in messages[0]


def test_a_value_map_key_spelled_as_another_number_is_still_stray() -> None:
    """The panel sends 1 as the text "1", which the server compares as text:
    a key written "1.0" is never picked."""
    messages = _messages([_value_map_select([1], ["1.0"])])
    assert len(messages) == 1, messages
    assert "maps '1.0', which is not among its options (1)" in messages[0]


def test_a_value_map_is_checked_one_level_down() -> None:
    """The engine runs each mapped entry as an action, so each one answers too."""
    messages = _messages([{
        "id": "sel", "type": "select",
        "options": [{"label": "A", "value": "a"}],
        "bindings": {"do": {"change": [{"action": "value_map", "map": {
            "a": {"action": "device.command", "device": "acme_amp", "command": "explode"},
        }}]}},
    }])
    assert len(messages) == 1, messages
    assert "sends 'explode'" in messages[0]
    assert "['a']" in messages[0], "the mapped option is named, or it cannot be found"


def test_an_object_shaped_action_list_is_checked_too() -> None:
    """`ui_events` wraps a bare object before executing it, so this must too.

    A dict-shaped `do.press` runs -- `ui_events.py` normalises a non-list into a
    one-element one. Skipping it here would leave the shape that executes as the
    shape nothing checks.
    """
    findings = _findings([{
        "id": "btn", "type": "button",
        "bindings": {"do": {"press": {"action": "macro", "macro": "nope"}}},
    }])
    kinds = sorted(f.kind for f in findings)
    assert kinds == ["dangling_reference", "object_action_list"], kinds
    assert any("runs macro 'nope'" in f.message for f in findings)


def test_the_object_shape_warns_and_does_not_claim_it_is_broken() -> None:
    """It runs. Saying otherwise would be the review inventing a rule.

    `ui_events.py` wraps a non-list before executing, and handles the dict form
    explicitly for off_action and hold_action. What the shape costs is that it
    holds exactly one action -- worth a warning, not a rejection.
    """
    findings = _findings([{
        "id": "btn", "type": "button",
        "bindings": {"do": {"press": {
            "action": "device.command", "device": "acme_amp", "command": "mute_on",
        }}},
    }])
    assert [f.kind for f in findings] == ["object_action_list"]
    message = findings[0].message
    assert "does run it" in message
    assert "holds exactly one" in message


def test_an_array_of_one_is_not_the_object_shape() -> None:
    assert _findings([{
        "id": "btn", "type": "button",
        "bindings": {"do": {"press": [
            {"action": "device.command", "device": "acme_amp", "command": "mute_on"},
        ]}},
    }]) == []


def test_a_driver_with_no_opinion_produces_no_warning() -> None:
    """`None` commands means "not connected yet", which is not a mistake.

    This is the difference that decides whether the check is usable at all: a
    device that is disabled, unloaded, or backed by a driver that enumerates
    nothing must be silent, or every page written before commissioning warns
    about every button on it.
    """
    element = {
        "id": "btn", "type": "button",
        **_press({"action": "device.command", "device": "acme_switcher", "command": "whatever"}),
    }
    assert _messages([element]) == []
    assert reference_findings(
        _page([element]),
        page_ids=PAGES, device_ids=DEVICES, macro_ids=MACROS, device_commands=None,
    ) == []


def test_everything_that_resolves_stays_quiet() -> None:
    assert _messages([
        {"id": "nav", "type": "page_nav", "target_page": "audio"},
        {"id": "btn", "type": "button", **_press(
            {"action": "macro", "macro": "system_on"},
            {"action": "device.command", "device": "acme_amp", "command": "set_level"},
            {"action": "ui.navigate", "page": "main"},
        )},
        {"id": "lbl", "type": "label",
         "bindings": {"show": {"value": {"key": "device.acme_amp.channel.01.fader"}}}},
        # A var key is not checkable: a script or macro can create one.
        {"id": "lbl2", "type": "label",
         "bindings": {"show": {"value": {"key": "var.anything"}}}},
        # A select with no options has nothing to compare a map against.
        {"id": "sel", "type": "select",
         "bindings": {"do": {"change": [{"action": "value_map", "map": {
             "a": {"action": "macro", "macro": "system_on"},
         }}]}}},
    ]) == []


# --- Matrix key patterns ---------------------------------------------------
#
# A matrix is the one control that reads state from somewhere other than
# `bindings.show`: its keys are globs inside `matrix_config`. So the property
# check that catches a typo everywhere else had never seen them, and a build
# shipped `input.*.label` against a driver declaring no `label` on its inputs.
# Nothing failed -- the renderer only writes a header when the key resolves, so
# the columns keep their default captions and the labels look wired.

#: What acme_switcher's children declare, for the stub below.
_CHILD_SCHEMA = {
    "output": {"input", "audio_input", "signal"},
    "input": {"signal", "edid"},
}


def _child_property(key: str) -> set[str] | None:
    """Stand-in for the driver lookup: the same answers, without a registry."""
    prefix = "device.acme_switcher."
    if not key.startswith(prefix):
        return None
    parts = key[len(prefix):].split(".")
    if len(parts) < 3:
        return None
    schema = _CHILD_SCHEMA.get(parts[0])
    prop = ".".join(parts[2:])
    if schema is None or prop in schema:
        return None
    return schema


def _matrix(**config) -> dict:
    return {"id": "mtx", "type": "matrix", "matrix_config": config}


def test_a_matrix_pattern_naming_an_undeclared_property_is_caught() -> None:
    messages = _messages(
        [_matrix(
            route_key_pattern="device.acme_switcher.output.*.input",
            input_key_pattern="device.acme_switcher.input.*.label",
        )],
        undeclared_property=_child_property,
    )
    assert len(messages) == 1
    assert "matrix_config.input_key_pattern" in messages[0]
    assert "does not declare that" in messages[0]


def test_a_correct_matrix_pattern_says_nothing() -> None:
    """The half that matters: a warning here would fire on working panels."""
    assert _messages(
        [_matrix(
            route_key_pattern="device.acme_switcher.output.*.input",
            audio_route_key_pattern="device.acme_switcher.output.*.audio_input",
            input_count=8,
            output_count=8,
        )],
        undeclared_property=_child_property,
    ) == []


def test_a_matrix_pattern_naming_a_missing_device_is_caught() -> None:
    messages = _messages(
        [_matrix(route_key_pattern="device.nope.output.*.input")],
        undeclared_property=_child_property,
    )
    assert len(messages) == 1
    assert "no device 'nope' is in this project" in messages[0]


def test_a_matrix_with_no_driver_opinion_stays_quiet() -> None:
    """No driver loaded is a deployment fact, not an authoring mistake."""
    assert _messages(
        [_matrix(route_key_pattern="device.acme_switcher.output.*.whatever")],
    ) == []


def test_the_navigation_sentinels_are_not_dangling_pages() -> None:
    """`$back` and `$dismiss` are targets the panel resolves, not page ids.

    They shipped in the panel and the macro engine whitelisted them from the
    start; this module did not, so the one validator an authoring client reads
    called the documented spelling a dangling page. The cost is not the false
    warning -- it is that obeying it means hardcoding a page id into a confirm
    dialog's Cancel button, which makes the dialog usable from exactly one page.
    """
    assert _messages([
        {"id": "cancel", "type": "button", **_press(
            {"action": "ui.navigate", "page": "$back"},
        )},
        {"id": "close", "type": "button", **_press(
            {"action": "ui.navigate", "page": "$dismiss"},
        )},
        {"id": "nav_back", "type": "page_nav", "target_page": "$back"},
    ]) == []


def test_an_invented_sentinel_is_still_dangling() -> None:
    """Only the two the panel implements. The prompt used to advertise more."""
    assert len(_messages([
        {"id": "btn", "type": "button", **_press(
            {"action": "ui.navigate", "page": "__next_page__"},
        )},
    ])) == 1


def test_a_write_answers_only_for_what_it_touched() -> None:
    """Re-reporting the rest of the page on every call is how the field gets skipped."""
    elements = [
        {"id": "mine", "type": "button", **_press({"action": "macro", "macro": "nope"})},
        {"id": "theirs", "type": "button", **_press({"action": "macro", "macro": "also_nope"})},
    ]
    findings = _findings(elements, touched={"mine"})
    assert [f.element_id for f in findings] == ["mine"]


# --- Plugin elements ------------------------------------------------------
#
# `plugin` is a real type, so the type check passes it and nothing looked
# inside. The renderer needs both ids, both matching [A-Za-z0-9_-]+, and builds
# /api/plugins/<id>/panel/<type>.html from them -- so a miss draws a dashed grey
# box that reads as a loading state rather than a mistake.

PLUGIN_ELEMENTS = {"acme": {"meter", "fader"}}


def _plugin(**fields) -> list[str]:
    return _messages(
        [{"id": "widget", "type": "plugin", **fields}],
        plugin_elements=PLUGIN_ELEMENTS.get,
    )


def test_a_plugin_element_with_neither_id_is_named() -> None:
    messages = _plugin()
    assert len(messages) == 1, messages
    assert "no plugin_id and no plugin_type" in messages[0]


def test_a_plugin_element_missing_one_id_is_named() -> None:
    messages = _plugin(plugin_id="acme")
    assert len(messages) == 1, messages
    assert "no plugin_type" in messages[0]
    assert "plugin_id" not in messages[0].split("has no")[1].split(",")[0]


def test_an_invented_plugin_type_is_caught_against_what_it_declares() -> None:
    messages = _plugin(plugin_id="acme", plugin_type="invented_widget")
    assert len(messages) == 1, messages
    assert "does not declare" in messages[0]
    assert "fader, meter" in messages[0], "the real ones are named"


def test_a_name_the_renderer_cannot_put_in_a_url_is_caught() -> None:
    """The panel tests both ids against [A-Za-z0-9_-]+ before building the URL."""
    messages = _plugin(plugin_id="acme", plugin_type="a/b")
    assert len(messages) == 1, messages
    assert "not a name the panel accepts" in messages[0]


def test_a_plugin_that_is_not_loaded_here_says_nothing() -> None:
    """Not installed yet is a deployment fact, not an authoring mistake.

    Warning would fire on every page written before commissioning, which is
    when panels are usually built.
    """
    assert _plugin(plugin_id="not_installed", plugin_type="whatever") == []
    assert _messages([{"id": "widget", "type": "plugin",
                       "plugin_id": "acme", "plugin_type": "meter"}]) == []


def test_a_correctly_configured_plugin_element_is_silent() -> None:
    assert _plugin(plugin_id="acme", plugin_type="meter") == []


# --- A child id that is not on the driver's roster -------------------------


def _roster(key: str) -> set[str] | None:
    """Stand-in for the driver lookup: a four-output switcher, nothing else."""
    prefix = "device.acme_switcher."
    if not key.startswith(prefix):
        return None
    parts = key[len(prefix):].split(".")
    if len(parts) < 3 or parts[0] != "output":
        return None
    declared = {"1", "2", "3", "4"}
    return None if parts[1] in declared else declared


def _bound(key: str) -> list[dict]:
    return [{"id": "out", "type": "label",
             "bindings": {"show": {"value": {"key": key}}}}]


def test_a_child_id_past_the_declared_roster_is_caught() -> None:
    """The mistake a page repeating one block per output actually makes.

    Eight blocks hand-written off a four-output frame, and the fifth binds to a
    child that will never register. It draws, the key never resolves, and the
    control sits blank -- found by a customer rather than by a build log.
    """
    messages = _messages(
        _bound("device.acme_switcher.output.7.signal"), unknown_child_id=_roster,
    )
    assert len(messages) == 1, messages
    assert "declares no such child" in messages[0]
    assert "output.7" in messages[0]


def test_a_child_id_on_the_roster_says_nothing() -> None:
    assert _messages(
        _bound("device.acme_switcher.output.3.signal"), unknown_child_id=_roster,
    ) == []


def test_a_roster_with_no_opinion_says_nothing() -> None:
    """None is the answer far more often than a set, and must stay silent.

    A Python driver registering children in code, a config field nobody has
    filled in, a device that resizes its own roster -- none of those is an
    authoring mistake, and warning on them would fire on most pages.
    """
    assert _messages(
        _bound("device.acme_switcher.input.99.signal"), unknown_child_id=_roster,
    ) == []
    assert _messages(_bound("device.acme_switcher.output.7.signal")) == []


def test_the_child_id_is_reported_instead_of_the_property_not_as_well() -> None:
    """One binding, one thing to fix.

    The property is spelled right; it is the child that does not exist. Saying
    both would send the author renaming a correct property.
    """
    messages = _messages(
        _bound("device.acme_switcher.output.7.gain"),
        unknown_child_id=_roster,
        undeclared_property=_child_property,
    )
    assert len(messages) == 1, messages
    assert "declares no such child" in messages[0]


def test_a_grant_naming_a_missing_device_is_reported() -> None:
    """A grant that matches nothing is invisible at runtime.

    The control renders, the panel pushes it no state, and nothing anywhere
    says why -- it looks identical to a control nobody granted anything. The
    author who renamed the device is the one who needs to hear about it.
    """
    messages = _messages([{
        "id": "map", "type": "custom", "custom_file": "map/index.html",
        "grant": {"devices": ["acme_amp", "ghost"], "variables": ["anything"]},
    }])
    assert len(messages) == 1, messages
    assert "is granted device 'ghost', which is not in this project" in messages[0]
    assert "acme_amp" not in messages[0].split("The devices are")[0]


def _custom_page(**page_fields) -> object:
    project = ProjectConfig.model_validate({
        "project": {"id": "refs", "name": "Refs", "description": ""},
        "ui": {"settings": {}, "pages": [{
            "id": "main", "name": "Main", "elements": [], "layouts": [],
            "render_mode": "custom", "custom_file": "room/index.html", **page_fields,
        }], "master_elements": []},
    })
    return project.ui.pages[0]


def test_a_page_grant_naming_a_missing_device_is_reported() -> None:
    """A custom page holds the same grant an element does, and loses a renamed
    device just as silently -- the page renders, it is pushed no state, and
    nothing says why."""
    findings = reference_findings(
        _custom_page(grant={"devices": ["acme_amp", "ghost"], "variables": ["anything"]}),
        page_ids=PAGES, device_ids=DEVICES, macro_ids=MACROS, device_commands=COMMANDS.get,
    )
    assert len(findings) == 1, [f.message for f in findings]
    assert findings[0].element_id == "main"
    assert "main (page) is granted device 'ghost', which is not in this project" in findings[0].message


def test_a_page_grant_on_a_device_that_exists_is_silent() -> None:
    assert reference_findings(
        _custom_page(grant={"devices": ["acme_amp"], "variables": ["invented_later"], "macros": True}),
        page_ids=PAGES, device_ids=DEVICES, macro_ids=MACROS, device_commands=COMMANDS.get,
    ) == []


def test_a_page_with_no_grant_is_silent() -> None:
    assert reference_findings(
        _custom_page(),
        page_ids=PAGES, device_ids=DEVICES, macro_ids=MACROS, device_commands=COMMANDS.get,
    ) == []


def test_a_grant_on_a_device_that_exists_is_silent() -> None:
    """Including its variables: a script can create a variable at runtime, so
    an unknown one is not an authoring mistake -- the same rule bound var. keys
    already follow."""
    assert _messages([{
        "id": "map", "type": "custom", "custom_file": "map/index.html",
        "grant": {"devices": ["acme_amp"], "variables": ["invented_later"], "macros": True},
    }]) == []


# --- A custom control pointed at a file that is not there -------------------


def test_a_custom_control_naming_a_missing_file_is_reported():
    """The Builder's picker shows `(missing)`; nothing told the write door.

    Now that a file can be renamed out from under an element the AI placed,
    silence here is an empty box on a wall with nothing anywhere saying why.
    """
    messages = _messages(
        [{"id": "map", "type": "custom", "custom_file": "room_map/index.html"}],
        ui_files={"wall/index.html"},
    )
    assert any(
        "map (custom control) shows 'room_map/index.html', which is not in the "
        "project's ui/ folder, so it draws an empty box." in m
        for m in messages
    ), messages
    # It names what IS there, so the fix does not need a second call.
    assert any("wall/index.html" in m for m in messages)


def test_a_custom_control_whose_file_is_there_is_silent():
    assert _messages(
        [{"id": "map", "type": "custom", "custom_file": "room_map/index.html"}],
        ui_files={"room_map/index.html"},
    ) == []


def test_no_file_list_means_no_opinion():
    """The rule every injected lookup here follows. A caller that cannot
    enumerate the folder must not turn every custom control into a warning."""
    assert _messages(
        [{"id": "map", "type": "custom", "custom_file": "room_map/index.html"}],
    ) == []


def test_an_empty_ui_folder_still_reports_it():
    """Distinct from "no opinion": an empty folder is an answer, and the
    control is definitely not going to draw."""
    messages = _messages(
        [{"id": "map", "type": "custom", "custom_file": "room_map/index.html"}],
        ui_files=set(),
    )
    assert any("none yet" in m for m in messages), messages


def test_a_custom_page_naming_a_missing_file_is_reported():
    """The page carries the same field and is missing it the same way."""
    project = ProjectConfig.model_validate({
        "project": {"id": "refs", "name": "Refs", "description": ""},
        "ui": {"settings": {}, "pages": [{
            "id": "lobby", "name": "Lobby", "elements": [], "layouts": [],
            "render_mode": "custom", "custom_file": "wall/index.html",
        }], "master_elements": []},
    })
    findings = reference_findings(
        project.ui.pages[0],
        page_ids=PAGES, device_ids=DEVICES, macro_ids=MACROS,
        ui_files={"room_map/index.html"},
    )
    assert any(
        "lobby (page) shows 'wall/index.html', which is not in the project's ui/ folder"
        in f.message for f in findings
    ), [f.message for f in findings]


def test_a_page_that_draws_its_own_controls_is_not_asked_about_a_file():
    """`custom_file` is only read when render_mode is custom, so a leftover
    value on a normal page is not a dangling reference."""
    project = ProjectConfig.model_validate({
        "project": {"id": "refs", "name": "Refs", "description": ""},
        "ui": {"settings": {}, "pages": [{
            "id": "lobby", "name": "Lobby", "elements": [], "layouts": [],
            "custom_file": "wall/index.html",
        }], "master_elements": []},
    })
    assert reference_findings(
        project.ui.pages[0],
        page_ids=PAGES, device_ids=DEVICES, macro_ids=MACROS,
        ui_files={"room_map/index.html"},
    ) == []


_CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "action_reference_cases.json").read_text(encoding="utf-8")
)


def test_an_action_off_a_slot_list_is_checked_like_one_on_it() -> None:
    """A toggle's off action, a long press's action and a matrix row's own route.

    The panel runs each of them as surely as the slot's own list, so a deleted
    macro there is as silent at the wall. The same elements are Validate's in
    validateProject.test.ts, each side in its own words.
    """
    types = {el["id"]: el["type"] for el in _CASES["elements"]}
    findings = reference_findings(
        _page(_CASES["elements"]),
        page_ids=PAGES, device_ids=DEVICES, macro_ids=set(_CASES["macros"]),
    )
    assert [f.message for f in findings] == [
        f"{el_id} ({types[el_id]}) {where} {said}"
        for el_id, where, said in _CASES["page_references"]
    ]


def test_every_action_the_page_review_walks_is_asked_about_its_references() -> None:
    """The page review's walk is the list of places an action lives
    (``do_action_dicts``); the reference check reaches every one of them.

    Each macro action here names a macro that is not there, so the check owes
    one finding per macro action the walk hands out. A place added to the walk
    and not to the check fails this count. An off action inside a value_map's
    entry is run by nothing, so neither walks it.
    """
    gone = {"action": "macro", "macro": "gone"}
    elements = [
        {"id": "t1", "type": "button", "bindings": {"do": {
            "press": [{**gone, "off_action": dict(gone), "hold_action": dict(gone)}],
            "release": [dict(gone)],
        }}},
        {"id": "s1", "type": "select", "options": [{"label": "A", "value": "a"}],
         "bindings": {"do": {"change": [{"action": "value_map", "map": {
             "a": {**gone, "off_action": dict(gone)},
         }}]}}},
        {"id": "mx", "type": "matrix", "matrix_config": {
            "sources": [{"value": 1}],
            "destinations": [{"value": 1, "route": [dict(gone), dict(gone)]}],
        }, "bindings": {"do": {"route": [dict(gone)]}}},
    ]
    page = _page(elements)
    walked = [
        action for el in page.elements for action in do_action_dicts(el.model_dump())
        if action.get("action") == "macro"
    ]
    findings = reference_findings(page, page_ids=PAGES, device_ids=DEVICES, macro_ids=MACROS)
    assert len(walked) == 8
    assert [f.kind for f in findings] == ["dangling_reference"] * len(walked)
