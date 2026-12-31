"""Two makes of the same sort of device that do the same things in other ways,
for the tests of a collection made with one and added to the other."""

from typing import Any

from openavc.core.collection_add import Added, add
from openavc.core.collection_file import Collection
from openavc.core.collection_match import Match, match
from openavc.core.collection_needs import needs_of
from openavc.core.collection_place import Spot
from openavc.core.collection_problems import problems_in
from openavc.core.collection_record import record_of
from openavc.core.collection_room import Installed, Room
from openavc.core.collection_save import Picked, save
from openavc.core.project_loader import AddedCollection, ProjectConfig
from tests.collection_helpers import NO_FILES, control, device, element, files, page, press, project, send


def listing(*values: Any, **more: Any) -> dict[str, Any]:
    """A setting or a reading that lists its values, each alone or with its label."""
    each = [{"value": v[0], "label": v[1]} if isinstance(v, tuple) else v for v in values]
    return {"type": "enum", "values": each, **more}


def number(low: float, high: float, **more: Any) -> dict[str, Any]:
    return {"type": "integer", "min": low, "max": high, **more}


def child(type_: str) -> dict[str, Any]:
    return {"type": "child_id", "child_type": type_, "required": True}


def command(label: str, **params: Any) -> dict[str, Any]:
    return {"label": label, "params": params}


def children(**readings: Any) -> dict[str, Any]:
    return {"id_format": {"type": "integer", "pad_width": 2}, "instances": {"count_from": "count"}, "state_variables": readings}


ACME = {
    "name": "Acme Dimmer", "category": "lighting",
    "commands": {
        "power_on": command("Power On"),
        "set_blackout": command("Set Blackout", state=listing(("1", "On"), ("0", "Off"), required=True)),
        "recall_scene": command("Recall Scene", scene=listing(("1", "Show"), ("2", "Bright"), required=True)),
        "recall_look": command("Recall Look", look=number(1, 50, required=True)),
        "select_source": command("Select Source", source=listing(("1", "HDMI 1"), ("2", "VGA"), required=True)),
        "set_area_level": command("Set Area Level", area=child("area"), level=number(0, 100, required=True)),
        "set_master": command("Set Master", level=number(0, 100, required=True)),
        "fade": command("Fade", seconds=number(0, 60)),
        "send_raw": command("Send Raw", text={"type": "string"}),
        "set_volume": command("Set Volume", volume={"type": "string"}),
    },
    "state_variables": {
        "power": listing("on", "off"), "blackout": {"type": "boolean"}, "source": listing(("1", "HDMI 1"), ("2", "VGA")),
        "scene": listing(("1", "Show"), ("2", "Bright")), "lamp_hours": {"type": "integer"}, "name": {"type": "string"},
    },
    "child_entity_types": {"area": children(level={"type": "integer"}, mode=listing("auto", "manual"))},
}
RIVAL = {
    "name": "Rival Lights", "category": "lighting",
    "commands": {
        "power_on": command("Power On"),
        "blackout_on": command("Blackout On"), "blackout_off": command("Blackout Off"),
        "activate_preset": command("Activate Preset", preset=listing(("10", "Movie"), ("11", "Bright"), required=True)),
        "look_recall": command("Look Recall", number=number(1, 20, required=True)),
        "select_source": command("Select Source", input=listing(("1", "VGA"), ("2", "HDMI 1"), ("3", "USB"), required=True)),
        "set_zone_level": command("Set Zone Level", zone=child("zone"), value=number(0, 255, required=True)),
        "set_master": command("Set Master", level=number(0, 255, required=True)),
        "fade": command("Fade", curve=number(0, 60)),
        "send_raw": command("Send Raw", text={"type": "string"}),
        "set_volume": command("Set Volume", volume=number(0, 100, required=True)),
    },
    "state_variables": {
        "power": listing(("active", "On"), ("cooling", "Cooling"), ("standby", "Off")), "blackout": listing("dark", "lit"),
        "source": listing(("1", "VGA"), ("2", "HDMI 1"), ("3", "USB")), "preset": listing(("10", "Movie"), ("11", "Bright")),
        "lamp_time": {"type": "integer"}, "name": {"type": "string"},
    },
    "child_entity_types": {"zone": children(level={"type": "integer"}, control=listing("scheduled", "by_hand"))},
}
INSTALLED = Installed(lambda one: {"acme_dimmer": ACME, "rival_lights": RIVAL}.get(one.driver, {}))
LIGHTS = "device:lights"


def go(*actions: Any, id_: str = "go", **show: Any) -> dict[str, Any]:
    """A button that does each of ``actions``."""
    return control(id_, bindings=press(*actions, **show))


def tell(name: str, **params: Any) -> dict[str, Any]:
    return send("lights", name, **params)


def piece_of(*controls: dict[str, Any], scripts: dict[str, str] | None = None, **parts: Any) -> Collection:
    """The controls, saved from a project whose lights are an Acme."""
    listed = [{"id": id_, "file": f"{id_}.py"} for id_ in scripts or {}]
    room = project(page("main", *controls), devices=(device("lights", "acme_dimmer", "Lights", count=4),), scripts=listed, **parts)
    return save(Room(room, INSTALLED, files(scripts or {})), Picked("main"), "Piece").collection


def rival_room(*devices: dict[str, Any]) -> ProjectConfig:
    return project(devices=devices or (device("hall", "rival_lights", "Hall Lights", count=4),))


def in_room(room: ProjectConfig, installed: Installed = INSTALLED) -> Room:
    return Room(room, installed, NO_FILES)


def asked(piece: Collection, room: ProjectConfig, answers: dict[str, str] | None = None, installed: Installed = INSTALLED) -> Match:
    return match(piece, in_room(room, installed), needs_of(piece), answers={LIGHTS: "hall", **(answers or {})})


def questions(piece: Collection, answers: dict[str, str] | None = None) -> dict[str, tuple[str, str]]:
    """What is asked on the Rival, by key: what it is called, and what is chosen."""
    return {one.key: (one.name, one.chosen) for one in asked(piece, rival_room(), answers).questions}


def put_in(piece: Collection, room: ProjectConfig, answers: dict[str, str] | None = None) -> Added:
    return add(in_room(room), piece, asked(piece, room, answers), Spot("main"))


def recorded(piece: Collection, room: ProjectConfig, answers: dict[str, str] | None = None) -> AddedCollection:
    """Added, with its record kept in the project as the running system does."""
    record = record_of(in_room(room), "one", piece.name, put_in(piece, room, answers))
    room.added_collections.append(record)
    return record


def problems(piece: Collection, room: ProjectConfig, answers: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """What does not work once it is added."""
    return [one[:2] for one in problems_in(in_room(room), recorded(piece, room, answers))]


def does(room: ProjectConfig, id_: str = "go", slot: str = "press") -> list[tuple[str, dict[str, Any]]]:
    """What a control sends now."""
    return [(one["command"], one["params"]) for one in element(room, id_).bindings["do"][slot]]


