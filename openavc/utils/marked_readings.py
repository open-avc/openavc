"""The status values each device's driver marks ``secret: false``: no secret,
whatever their names read like (a camera's token for a preset).

A driver's state writes teach it, name by name (``drivers/state_writes``), and
the exits that mask a state value by its name ask it by the value's whole key
(``utils/secret_exits.named_secret_state``). The secret registry holds the one
instance (``log_redaction.SecretRegistry.readings``), so a device that is
forgotten there takes its marks with it.
"""

from __future__ import annotations

from typing import Any


class MarkedReadings:
    """Which status values are marked, per device, by their name under the
    device (``session``, ``preset.1.token``)."""

    def __init__(self) -> None:
        self._names: dict[str, set[str]] = {}

    def learn(self, device_id: str, name: str, marked: bool) -> None:
        """Whether the driver marks the status value ``name`` as no secret."""
        if marked:
            self._names.setdefault(device_id, set()).add(name)
        elif device_id in self._names:
            self._names[device_id].discard(name)

    def holds(self, key: Any) -> bool:
        """Whether the state key ``device.<id>.<name>`` is a marked one."""
        namespace, _, rest = str(key).partition(".")
        device_id, _, name = rest.partition(".")
        return namespace == "device" and name in self._names.get(device_id, ())

    def forget(self, device_id: str) -> None:
        self._names.pop(device_id, None)

    def clear(self) -> None:
        self._names.clear()
