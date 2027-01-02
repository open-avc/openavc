"""An invented room to save collections from and add them to: an Acme mixer
with zones, an Acme display, and the files a project keeps beside it."""

from __future__ import annotations

from typing import Any

from openavc.core.collection.add import Added, add
from openavc.core.collection.edit import changed, open_apart, waited
from openavc.core.collection.file import Collection
from openavc.core.collection.needs import needs_of
from openavc.core.collection.match import Match, match
from openavc.core.collection.place import Spot
from openavc.core.collection.connect import connect
from openavc.core.collection.names import IMAGE, SCRIPT, THEME
from openavc.core.collection.record import record_of
from openavc.core.collection.room import Files, Installed, Room
from openavc.core.collection.save import Picked, Saved, save
from openavc.core.collection.take_out import take_out
from openavc.core.project_loader import ProjectConfig, UIElement

ZONE = {"type": "child_id", "child_type": "zone"}
MIXER = {
    "name": "Acme Mixer",
    "commands": {
        "set_level": {"params": {"zone": ZONE, "level": {"type": "number"}}},
        "set_mute": {"params": {"zone": ZONE, "muted": {"type": "boolean"}}},
        "sign_in": {"params": {"pin": {"type": "string", "secret": True}}},
    },
    "state_variables": {"power": {"type": "boolean"}},
    "child_entity_types": {"zone": {
        "id_format": {"type": "integer", "pad_width": 2}, "instances": {"count_from": "zones"},
        "state_variables": {"level": {"type": "number"}, "muted": {"type": "boolean"}},
    }},
}
DISPLAY = {
    "name": "Acme Display",
    "commands": {"power_on": {}, "power_off": {}, "set_input": {"params": {"input": {"type": "string"}}}},
    "state_variables": {"power": {"type": "string"}},
}
#: Its route command takes plain numbers, called what it calls its children.
ROUTER = {
    "name": "Acme Router",
    "commands": {
        "route": {"params": {"input": {"type": "integer"}, "output": {"type": "integer"}}},
        "route_all": {"params": {"input": {"type": "integer"}}},
        "mute_output": {"params": {"output_id": {"type": "integer"}, "audio_level": {"type": "integer"}}},
    },
    "child_entity_types": {
        side: {"id_format": {"type": "integer", "pad_width": 2}, "instances": {"count_from": f"{side}s"},
               "state_variables": {"input": {"type": "integer"}}} for side in ("input", "output")
    },
}
RIVAL = {**DISPLAY, "name": "Rival Display"}
DRIVERS = {"acme_mixer": MIXER, "acme_display": DISPLAY, "rival_display": RIVAL, "acme_router": ROUTER}

INSTALLED = Installed(lambda device: DRIVERS.get(device.driver, {}))


def device(id_: str, driver: str, name: str = "", **config: Any) -> dict[str, Any]:
    return {"id": id_, "driver": driver, "name": name or id_.title(), "config": config}


def control(id_: str, type_: str = "button", **fields: Any) -> dict[str, Any]:
    return {"id": id_, "type": type_, "label": id_.replace("_", " ").title(), **fields}


def press(*actions: dict[str, Any], **show: Any) -> dict[str, Any]:
    return {"do": {"press": list(actions)}, "show": show}


def send(device_id: str, command: str, **params: Any) -> dict[str, Any]:
    return {"action": "device.command", "device": device_id, "command": command, "params": params}


def shows(key: str) -> dict[str, Any]:
    return {"show": {"value": {"key": key}}}


def page(id_: str, *controls: dict[str, Any], **fields: Any) -> dict[str, Any]:
    """A page with its controls in a column, in both arrangements."""
    def column(width: int) -> dict[str, Any]:
        return {c["id"]: {"x": 10, "y": 10 + 12 * n, "w": width, "h": 10} for n, c in enumerate(controls)}

    return {"id": id_, "name": id_.title(), "elements": list(controls), "layouts": [
        {"id": "wide", "orientation": "landscape", "primary": True, "placements": column(20)},
        {"id": "tall", "orientation": "portrait", "placements": column(60)},
    ], **fields}


def project(*pages: dict[str, Any], devices: tuple = (), **parts: Any) -> ProjectConfig:
    ui = {"pages": list(pages) or [page("main")], **parts.pop("ui", {})}
    return ProjectConfig.model_validate({
        "openavc_version": "0.19.0", "project": {"id": "room", "name": "Room"},
        "devices": list(devices), "ui": ui, **parts,
    })


def theme(id_: str = "acme-look", accent: str = "#00aa88", **fields: Any) -> dict[str, Any]:
    return {"id": id_, "name": "Acme look", "version": "1.0.0", "variables": {"accent": accent, "panel_bg": "#102030"}, **fields}


def files(
    scripts: dict[str, str] | None = None, images: dict[str, bytes] | None = None, code: str = "",
    themes: dict[str, dict[str, Any]] | None = None,
) -> Files:
    return Files((scripts or {}).get, (images or {}).get, code=lambda file: code, themes=lambda: dict(themes or {}))


NO_FILES = files()


def saved(room: ProjectConfig, *controls: str, page_id: str = "main", held: Files = NO_FILES, **picked: Any) -> Saved:
    """The controls of a page, or the whole page when none are named."""
    return save(Room(room, INSTALLED, held), Picked(page_id, controls or None, **picked), "Piece")


def matched(piece: Collection, room: ProjectConfig, installed: Installed = INSTALLED, **how: Any) -> Match:
    return match(piece, Room(room, installed, NO_FILES), needs_of(piece), **how)


def added(piece: Collection, room: ProjectConfig, held: Files = NO_FILES, spot: Spot | None = None, **how: Any) -> Added:
    """The piece in ``room``, on its first page."""
    return add(Room(room, INSTALLED, held), piece, matched(piece, room, **how), spot or Spot(room.ui.pages[0].id))


def element(room: ProjectConfig, id_: str) -> Any:
    return next(e for p in room.ui.pages for e in p.elements if e.id == id_)


class Place:
    """A project and the files beside it, added to and taken from as the server does."""

    def __init__(self, room: ProjectConfig, scripts=None, images=None, themes=None):
        self.project, self.scripts, self.images, self.code = room, dict(scripts or {}), dict(images or {}), ""
        self.themes = dict(themes or {})

    @property
    def room(self) -> Room:
        return Room(self.project, INSTALLED, files(self.scripts, self.images, self.code, self.themes))

    def add(self, piece, id_: str = "one", spot: Spot | None = None, **answers: str):
        given = {key.replace("__", ":"): value for key, value in answers.items()}
        added = add(self.room, piece, match(piece, self.room, needs_of(piece), answers=given), spot or Spot("main"))
        self.scripts |= {name.removesuffix(".py"): source for name, source in added.scripts.items()}
        self.images |= added.images
        self.themes |= added.themes
        record = record_of(self.room, id_, piece, added)
        self.project.added_collections.append(record)
        return record

    def take_out(self, record):
        done = take_out(self.room, record)
        for part in done.goes:
            {SCRIPT: self.scripts, IMAGE: self.images, THEME: self.themes}.get(part.kind, {}).pop(part.id, None)
        return done

    def connect(self, record, **answers: str):
        done = connect(self.room, record, {key.replace("__", ":"): value for key, value in answers.items()})
        self.scripts |= done.scripts
        return done.answers

    def dump(self) -> dict:
        return self.project.model_dump(mode="json")


class Opened(Place):
    """A project with one collection open in it."""

    def open(self, piece: Collection):
        added, self.record = open_apart(self.room, piece, "edit-0001")
        self.scripts |= {name.removesuffix(".py"): source for name, source in added.scripts.items()}
        self.images |= added.images
        self.themes |= added.themes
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
        return changed(Room(self.project, INSTALLED, files(self.scripts, self.images, themes=self.themes), waited(self.record)), self.record)
