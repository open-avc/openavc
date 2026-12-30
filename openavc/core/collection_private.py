"""What is taken out of some content before it is saved in a collection, since
a collection is handed on: a value a command keeps private, and a login or a
key written into a web address."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from openavc.core.collection_room import Room
from openavc.core.saved_markers import ANY, is_marker
from openavc.drivers.secret_params import secret_params
from openavc.utils.log_redaction import is_secret_key
from openavc.utils.typed_login import without_url_login

#: One value in a web address's query: its name with what is before it, and the value.
_IN_QUERY = re.compile(r"(?P<before>[?&#;](?P<name>[^\s=?&#;]+)=)(?P<value>[^\s&#;]+)")


def take_private_out(room: Room, node: Any) -> Iterator[str]:
    """Take each one out of ``node``, however deep, and say so."""
    if isinstance(node, dict):
        yield from _params(room, node)
    held = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
    for name, value in list(held):
        clean = _without_login(value) if isinstance(value, str) else value
        if clean != value:
            node[name] = clean
            yield "The login in its web address is not saved. Enter it after adding."
        yield from take_private_out(room, value)


def _without_login(text: str) -> str:
    """A text with no login in a web address, nor a value its query calls a
    password, a token or a key."""
    return _IN_QUERY.sub(lambda m: m["before"] if is_secret_key(m["name"]) else m[0], without_url_login(text))


def _params(room: Room, node: Mapping[str, Any]) -> Iterator[str]:
    params = node.get("params")
    if not isinstance(params, dict):
        return
    secret = {name for device in _devices(room, node) for name in _secret(room, device, node.get("command"), params)}
    for name in [name for name, value in params.items() if name in secret or is_marker(value, ANY)]:
        del params[name]
        yield f"The private value of {name} is not saved. Enter it after adding."


def _devices(room: Room, node: Mapping[str, Any]) -> list[str]:
    """The devices a command goes to, each of a group's when it goes to one."""
    group = next((g for g in room.project.device_groups if g.id == node.get("group")), None)
    return [str(node.get("device") or ""), *(group.device_ids if group else ())]


def _secret(room: Room, device: str, command: Any, params: Mapping[str, Any]) -> Iterator[str]:
    if command:
        yield from secret_params(room.info(device).get("commands") or {}, command, params)
