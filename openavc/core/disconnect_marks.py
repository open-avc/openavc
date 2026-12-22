"""Which devices are disconnected on purpose, so their drop starts no retry.

A door that takes a device off the wire (Reconnect, a pause, a setup run, a
removal, the shutdown) marks it first. Doors overlap: a pause ends a Reconnect
that is still dialing, and that Reconnect then unwinds and takes its own mark
away. Each mark is therefore its door's: ``add`` returns it, and
``discard(device_id, mark)`` does nothing once another door has marked the
device since. ``discard(device_id)`` ends the mark whoever made it.
"""

from __future__ import annotations

from typing import Iterable


class DisconnectMarks:
    """The devices marked, each with its latest door's mark."""

    def __init__(self) -> None:
        self._marks: dict[str, object] = {}

    def __contains__(self, device_id: object) -> bool:
        return device_id in self._marks

    def add(self, device_id: str) -> object:
        mark = self._marks[device_id] = object()
        return mark

    def update(self, device_ids: Iterable[str]) -> None:
        for device_id in device_ids:
            self.add(device_id)

    def discard(self, device_id: str, mark: object | None = None) -> None:
        if mark is None or self._marks.get(device_id) is mark:
            self._marks.pop(device_id, None)
