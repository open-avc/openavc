"""Why a connection that never opened failed, as the device card says it.

THE reading for a connection opened once rather than kept: the connection
test words a failed probe from it (core/device_reachability.py), and a
plugin's own connection to a device asks it
(``PluginAPI.describe_connection_failure``). It is the shared classifier
(core/connection_fault.py), plus what only the platform knows: a device at a
169.254 address that the adapter chosen in Settings > Network > Reach devices
through holds no 169.254 address to reach (``link_local_fault``), which the
device card says too. The classifier's fallbacks describe a connection that
dropped while in use, which this one never had, and an unanswered connect
that says no more than "timed out" lands in them, so all three can be that
device; any other fallback is nothing known beyond the error itself (None).
"""

from __future__ import annotations

from typing import Any, Callable

from openavc.core.connection_fault import (
    NO_RESPONSE,
    TRANSPORT_DISCONNECTED,
    UNREACHABLE,
    ConnectionFault,
    _endpoint,
    classify_connection_fault,
)


def link_local_fault(host: str, port: object = None) -> ConnectionFault | None:
    """Why ``host`` could not be reached, when it is a 169.254 address and
    the adapter chosen in Reach devices through holds no 169.254 address of
    its own; None otherwise.

    Asked only after a connection failed: by the device card
    (``DeviceManager._set_offline_reason``) for a failure classified
    ``unreachable``, and by :func:`failed_connect_fault`, so both say the
    same sentence. The code stays ``unreachable``: the device cannot be
    reached from the chosen adapter, and an address added to it later is
    picked up by the next retry.
    """
    from openavc import reach_devices

    choice = reach_devices.missing_link_local(host)
    if choice is None:
        return None
    return adapter_has_no_link_local(host, port, choice.adapter_name)


def adapter_has_no_link_local(host: str, port: object, adapter_name: str) -> ConnectionFault:
    """The sentence :func:`link_local_fault` says, for an adapter already
    known to hold no 169.254 address to reach ``host`` from ("" when its name
    is not known). The plugin test harness says it from what a test set."""
    where = _endpoint(host, port)
    name = (adapter_name or "").strip()
    if name:
        message = (
            f"Can't reach {where}. {name}, chosen in Settings > Network > Reach "
            f"devices through, has no 169.254 address to reach it from. Give "
            f"{name} one, or choose another adapter (or Every connected "
            f"adapter) there."
        )
    else:
        message = (
            f"Can't reach {where}. The adapter chosen in Settings > Network > "
            "Reach devices through has no 169.254 address to reach it from. "
            "Give it one, or choose another adapter (or Every connected "
            "adapter) there."
        )
    return ConnectionFault(UNREACHABLE, message)


def failed_connect_fault(
    exc: BaseException | None, host: str, port: object = None, transport: str = "",
) -> ConnectionFault | None:
    """The reading of a connection to ``host``:``port`` that raised ``exc``
    before it opened, or None when nothing is known beyond ``exc``."""
    fault = classify_connection_fault(
        last_error=None, exc=exc, host=host, port=port, transport=transport,
    )
    return read_failed_connect(fault, host, port)


def read_failed_connect(
    fault: ConnectionFault,
    host: str,
    port: object,
    link_local: Callable[[str, object], ConnectionFault | None] = link_local_fault,
) -> ConnectionFault | None:
    """The reading, from the classifier's ``fault``. ``link_local`` reads this
    computer's Settings unless a test hands it another."""
    if fault.code in (UNREACHABLE, NO_RESPONSE, TRANSPORT_DISCONNECTED):
        fault = link_local(host, port) or fault
    if fault.code in (NO_RESPONSE, TRANSPORT_DISCONNECTED):
        return None
    return fault


def plugin_answer(fault: ConnectionFault | None) -> dict[str, str] | None:
    """A reading as ``PluginAPI.describe_connection_failure`` answers it."""
    if fault is None:
        return None
    return {"code": fault.code, "message": fault.message}


def describe_connection_failure(host: Any, port: Any, exc: Any) -> dict[str, str] | None:
    """``PluginAPI.describe_connection_failure(host, port, exc)``: why a
    plugin's own connection to a device failed before it opened, as the device
    card says it, ``{"code": ..., "message": ...}``, or None when nothing is
    known beyond ``exc``. For what connecting raised (an ``OSError``, an
    ``asyncio.TimeoutError``, an httpx error). Some sentences name a device's
    settings (Verify SSL Certificate), so a plugin takes the codes whose words
    fit what it shows and keeps its own words for the rest."""
    return plugin_answer(failed_connect_fault(exc, str(host or ""), port))
