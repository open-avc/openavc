"""Which devices are simulated together: an IR device and the bridge it sends through.

An IR device has no connection of its own. It sends its codes through the live
bridge it is bound to (an emitter binding, ``bridge_binding(...).emits``), so
what simulating it means is simulating that bridge. THE rule, asked through
:func:`choose` by the simulation's start, its comeback after a restart and
every sync while it runs (``core/simulation.py``), and handed to the start
dialog through the simulation status (:func:`simulated_with`):

- An IR device is simulated exactly when its bridge is. A selection that names
  either names both, and the bridge's other IR devices with it
  (:func:`together`).
- A device whose transport has no simulator server (the transport table's
  ``simulator`` column, ``drivers/spec.py``: a ``bridge`` device) is never
  given a simulator of its own, since nothing would ever dial it
  (:func:`has_own_simulator`). Its codes reach the bridge's simulator through
  the bridge. One whose binding did not resolve has no bridge to go with, so
  it is not simulated at all and keeps its own reason for not connecting.
- A serial device on a bridge's pass-through port is not one of these. It
  dials the pass-through itself, so it keeps a simulator of its own and is
  chosen on its own.

Pure functions over the resolved device records (``get_device_configs``), so
a disabled or waiting device counts as much as a running one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from openavc.core.bridge_binding import bridge_binding
from openavc.drivers.registry import get_device_transport
from openavc.drivers.spec import transport_traits


def simulated_with(device_configs: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """Each IR device's id, with the id of the bridge it is simulated with."""
    partners: dict[str, str] = {}
    for device_id, record in device_configs.items():
        binding = bridge_binding(record.get("config"))
        if binding.emits:
            partners[device_id] = binding.bridge
    return partners


def together(selection: Iterable[str], partners: Mapping[str, str]) -> list[str]:
    """``selection`` with each IR device's bridge, and each chosen bridge's IR
    devices, added after what it names, in ``partners``' order."""
    chosen = list(dict.fromkeys(selection))
    for device_id in list(chosen):
        bridge = partners.get(device_id)
        if bridge is not None and bridge not in chosen:
            chosen.append(bridge)
    named = set(chosen)
    chosen += [d for d, bridge in partners.items() if bridge in named and d not in named]
    return chosen


def has_own_simulator(record: Mapping[str, Any]) -> bool:
    """Whether a device opens a connection of its own that a simulator can
    stand in for. False for one whose transport has no simulator server (an
    IR device). A transport the table does not know is left to the simulator
    to answer."""
    transport = get_device_transport(str(record.get("driver") or ""), record.get("config"))
    row = transport_traits(transport)
    return row is None or row.simulator is not None


@dataclass(frozen=True)
class Choice:
    """What a simulation's selection comes to against the project now."""

    #: The selection with each IR device's bridge and each bridge's IR devices
    #: added, ids with no device now kept (they join when one comes); None for
    #: every device. What the run records.
    recorded: list[str] | None
    #: IR device id -> bridge id, for each chosen IR device the project has.
    partners: dict[str, str]
    #: The chosen devices the project has that get a simulator of their own.
    own: list[str]


def choose(selection: Iterable[str] | None, device_configs: Mapping[str, Mapping[str, Any]]) -> Choice:
    """What ``selection`` (None for every device) simulates in a project whose
    resolved device records are ``device_configs``."""
    partners = simulated_with(device_configs)
    recorded = None if selection is None else together(selection, partners)
    present = list(device_configs) if recorded is None else [d for d in recorded if d in device_configs]
    here = set(present)
    return Choice(
        recorded=recorded,
        partners={d: bridge for d, bridge in partners.items() if d in here},
        own=[d for d in present if has_own_simulator(device_configs[d])],
    )
