"""What a Color Picker can set the color of, for the Builder's "Device" list."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from openavc.api._engine import _get_engine
from openavc.api.host_policy import ProgrammerRoute
from openavc.api.routes.project import child_label
from openavc.drivers.registry import get_driver_class
from openavc.ui.color_lights import ColorDevice, color_lights

router = APIRouter(route_class=ProgrammerRoute)


@router.get("/ui/color-lights")
async def get_color_lights() -> dict[str, Any]:
    """Everything in the project a Color Picker can set the color of, each with
    the actions and readings that connect it (``ui/color_lights.py``).

    Read from the running driver, which knows the lights a bridge has listed.
    A device that is not running answers from its driver's own description, so
    a panel can be built before the equipment is there.
    """
    engine = _get_engine()
    devices = engine.project.devices if engine.project else []
    return color_lights(_described(engine, device.id, device.name, device.driver) for device in devices)


def _described(engine: Any, device_id: str, name: str, driver_id: str) -> ColorDevice:
    driver = engine.devices.get_driver(device_id)
    if driver is None:
        info = getattr(get_driver_class(driver_id), "DRIVER_INFO", None)
        return ColorDevice(device_id, name, info or {})
    children = {child_type: _children(engine, device_id, driver, child_type) for child_type in driver.get_child_entity_types()}
    return ColorDevice(device_id, name, driver.DRIVER_INFO or {}, children)


def _children(engine: Any, device_id: str, driver: Any, child_type: str) -> list[dict[str, Any]]:
    """Each child of a type the device has registered, named as the rest of the
    Programmer names it."""
    found = []
    for local_id in driver.list_children(child_type):
        padded = driver.format_child_id(child_type, local_id)
        found.append({
            "local_id": local_id,
            "padded": padded,
            "label": child_label(engine, device_id, child_type, padded, driver, local_id),
            "schema": driver.get_child_schema(child_type, local_id),
        })
    return found
