"""An invented hub for the tests of what a device says it has: it sends senders
to receivers, each known by an address of its own that no other system has, and
it says what each receiver is on."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from tests.collection_helpers import DRIVERS, Installed, control, device, page, press, send

ADDRESSES = {"type": "string"}


def hub_driver(ids: dict[str, Any] = ADDRESSES, **more: Any) -> dict[str, Any]:
    sides = {"sender": {"name": {"type": "string"}}, "receiver": {"name": {"type": "string"}, "source": {"type": "string"}}}
    return {
        "name": "Acme Hub",
        "commands": {"route": {"params": {
            "tx": {"type": "child_id", "child_type": "sender"}, "rx": {"type": "child_id", "child_type": "receiver"}}}},
        "child_entity_types": {side: {"label_field": "name", "id_format": ids, "state_variables": reads} for side, reads in sides.items()},
        "routing": {"destination_child_type": "receiver", "source_child_type": "sender", "command": "route",
                    "planes": [{"route_property": "source"}]},
        **more,
    }


HUBS = {"acme_hub": hub_driver(), "numbered_hub": hub_driver({"type": "integer", "pad_width": 2})}


def hub(driver: str = "acme_hub", **more: Any) -> dict[str, Any]:
    return {**device("hub", driver), **more}


def having(senders: str = "", receivers: str = "", own: bool = True) -> Installed:
    """What is known of a hub that has these, ``own`` when it has said so itself."""
    has = {"sender": senders.split(), "receiver": receivers.split()}
    return Installed(
        lambda one: (HUBS | DRIVERS).get(one.driver, {}), lambda _device, type_: {id_: f"Room {id_}" for id_ in has.get(type_, ())},
        own_children=lambda _device, type_: has.get(type_, ()) if own else (),
    )


Id = str | int


def spelled(id_: Id) -> str:
    """One as a state key has it: ``02`` for a number."""
    return id_ if isinstance(id_, str) else f"{id_:02}"


def source(sender: Id, receiver: Id, number: int = 1, id_: str = "", **look: Any) -> dict[str, Any]:
    """A button that sends one to the other, says its name, and lights while it is there."""
    return control(
        id_ or f"s_{sender}_{receiver}", label=f"Source {number}",
        bindings=press(
            send("hub", "route", tx=sender, rx=receiver), label={"key": f"device.hub.sender.{spelled(sender)}.name"},
            look={"key": f"device.hub.receiver.{spelled(receiver)}.source", "states": {str(sender): {"bg_color": "#00aa88"}}, **look},
        ),
    )


def hub_page(senders: Iterable[Id] = ("aa1", "aa2"), receivers: Iterable[Id] = ("bb1", "bb2"), id_: str = "hub_example") -> dict[str, Any]:
    """Each of its senders for each of its receivers."""
    return page(id_, *(source(tx, rx, n + 1) for rx in receivers for n, tx in enumerate(senders)))


On = tuple[Id, Id, str, str, tuple[str, ...]]


def says(element: Any) -> On:
    """What a ``source`` button is on now: its sender and receiver, whose name
    it shows, and the receiver it looks at with what it lights for."""
    do, show = element.bindings["do"]["press"][0]["params"], element.bindings["show"]
    return do["tx"], do["rx"], show["label"]["key"].split(".")[3], show["look"]["key"].split(".")[3], tuple(show["look"]["states"])


def on(sender: Id, receiver: Id) -> On:
    """A ``source`` button that is all on one sender and one receiver."""
    return sender, receiver, spelled(sender), spelled(receiver), (str(sender),)
