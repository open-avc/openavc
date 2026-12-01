"""A plugin's own device: what ``PluginAPI.add_device`` does.

A plugin whose controls belong on a device brings the driver for it in its
own ``drivers`` folder (drivers/plugin_drivers.py) and adds a device of that
driver to the project with one call. The device is a project change like any
other: it is checked, added to the running system, saved and announced by
the change door, and from then on it is an ordinary device that the
integrator names, binds, edits and deletes.

``add`` is that call's work, which the engine hands to the plugin loader when
it starts (``engine_lifecycle``). ``PluginAPI.add_device`` has already held
the driver to the plugin's own.
"""

from __future__ import annotations

from typing import Any

from openavc.core.device_config import split_connection_fields
from openavc.core.project_loader import DeviceConfig, ProjectConfig


def append(
    project: ProjectConfig, driver_id: str, device_id: str, name: str, config: dict[str, Any],
) -> None:
    """Add the device to ``project`` (a copy), its connection fields in the
    connections table as every device's are. ``ValueError`` when a device
    has the id."""
    if any(device.id == device_id for device in project.devices):
        raise ValueError(f"A device with the ID '{device_id}' is already in the project.")
    protocol, connection = split_connection_fields(dict(config))
    project.devices.append(
        DeviceConfig(id=device_id, driver=driver_id, name=name or device_id, config=protocol),
    )
    if connection:
        project.connections[device_id] = connection


async def add(
    engine: Any, plugin_id: str, driver_id: str, device_id: str, name: str, config: dict[str, Any],
) -> None:
    """Add a device of ``driver_id`` to the running project for ``plugin_id``.

    Added before this returns, raising what the change door raises, unless
    the plugin calls from inside a change the platform is applying (its
    ``start()`` among them): then the device is added right after that
    change, and a refusal shows in the log
    (``apply_or_defer_project_edit``)."""
    await engine.apply_or_defer_project_edit(
        lambda project: append(project, driver_id, device_id, name, config),
        failed=f"Plugin '{plugin_id}' could not add the device '{device_id}'",
    )
