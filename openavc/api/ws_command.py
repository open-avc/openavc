"""The socket's device command door: ``command``.

What a custom control, a plugin's panel or a custom integration sends to run
one device command. It answers the asking socket with ``command.ack``. From a
panel, a failure is the room's sentence rather than the integrator's, and is
told as ``ui.failed.<element_id>`` too when the frame names the control that
sent it (``core/failed_press.py``).
"""

from __future__ import annotations

from typing import Any

from fastapi import WebSocket

from openavc.api.error_messages import describe_command_failure
from openavc.api.ws_send import error_frame, log, send_ws
from openavc.core.failed_press import tell_failed, used
from openavc.core.ws_hub import PANEL


async def run_command(ws: WebSocket, engine: Any, msg: dict[str, Any], client_type: str) -> None:
    """Send the command and answer how it went."""
    device_id = msg.get("device_id", "")
    command = msg.get("command", "")
    if not device_id or not command:
        await send_ws(ws, error_frame("command", "Missing device_id or command"))
        return
    ack = {"type": "command.ack", "device_id": device_id, "command": command}
    try:
        await engine.devices.send_command(device_id, command, msg.get("params", {}))
        await send_ws(ws, {**ack, "success": True})
    except Exception as e:
        # Catch-all: driver command handlers can raise arbitrary exceptions
        log.error(f"Command failed: {e}")
        failure = describe_command_failure(
            e, device_id, command, state=engine.state, project=engine.project,
            driver=engine.devices.get_driver(device_id),
        )
        at_panel = client_type == PANEL
        await send_ws(ws, {**ack, "success": False, "error": failure.for_reader(at_panel=at_panel)})
        if at_panel:
            origin = used(engine.pressed_panel(ws), msg.get("element_id"), "command")
            await tell_failed(engine.events, origin, failure.panel, device_id)
