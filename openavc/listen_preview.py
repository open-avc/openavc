"""What saving a change to who can connect would do, said to the person
about to save it (Settings > Network > Accept connections from asks before
saving): whether the browser asking keeps its connection, which approved
panels and Inter-System peers are cut off, and so whether the safety net
arms. The plan a choice resolves to is :mod:`openavc.listen`'s.
"""

from __future__ import annotations

import ipaddress
from typing import Any, Iterable

from openavc.listen import (
    MODE_ADAPTER,
    MODE_THIS_COMPUTER,
    Adapter,
    ListenChoice,
    ListenPlan,
    panel_addresses,
    resolve,
)


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _plural(count: int, one: str, many: str) -> str:
    return one if count == 1 else many


def _in_subnets(address: str, subnets: Iterable[str]) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    for subnet in subnets:
        try:
            if ip in ipaddress.ip_network(subnet, strict=False):
                return True
        except ValueError:
            continue
    return False


def keeps_connection(plan: ListenPlan, through: str, from_this_computer: bool) -> bool:
    """Whether the person on a connection that reached this computer at
    ``through`` can keep working under ``plan`` without walking anywhere: the
    address still answers, or they are on this computer (its own screen, any
    loopback address, the cloud tunnel), which always reaches ``127.0.0.1``.
    The safety net is armed exactly when this is False."""
    through = (through or "").strip().strip("[]")
    return from_this_computer or _is_loopback(through) or plan.serves(through)


def preview(
    candidate: ListenChoice,
    adapters: Iterable[Adapter],
    *,
    connected_through: str,
    from_this_computer: bool,
    approved_panel_addresses: Iterable[str] = (),
    isc_enabled: bool = False,
    own_screen_opens_programmer: bool = True,
    cloud_remote_access: bool = False,
) -> dict[str, Any]:
    """What saving ``candidate`` would do, for the person about to save it.

    ``connected_through`` is this computer's address the asking browser
    reached (the request's server-side address); ``from_this_computer`` is
    True for the computer's own screen and the cloud tunnel, which arrive on
    loopback and keep working under every choice. One rule, here, for the
    Settings screen and anything else that asks.

    ``own_screen_opens_programmer`` is False on hardware whose own screen
    shows only the panel (the appliance: no address bar, nothing that opens
    another page). There, this computer only leaves remote access through
    OpenAVC Cloud as the one way into the Programmer, and none at all when
    ``cloud_remote_access`` is False.
    """
    plan = resolve(candidate, adapters)
    through = (connected_through or "").strip().strip("[]")
    keeps = keeps_connection(plan, through, from_this_computer)
    consequences = _consequences(
        plan,
        approved_panel_addresses,
        isc_enabled,
        programmer_reachable=own_screen_opens_programmer or cloud_remote_access,
    )

    return {
        "mode": plan.mode,
        "adapter_name": plan.adapter_name,
        "label": plan.label,
        "panel_addresses": panel_addresses(plan),
        "connected_through": through,
        # Whether the address this browser opened still answers. Can be false
        # while the connection is kept: a browser on this computer at a
        # loopback address the choice leaves out moves to 127.0.0.1.
        "serves_this_address": plan.serves(through),
        "keeps_this_connection": keeps,
        "safety_net": not keeps,
        "problem": plan.problem.to_dict() if plan.problem else None,
        "consequences": consequences,
        "cloud_remote_access": cloud_remote_access,
    }


def _consequence(code: str, count: int, message: str) -> dict[str, Any]:
    return {"code": code, "count": count, "message": message}


def _stranded_panels(plan: ListenPlan, approved_panel_addresses: Iterable[str]) -> int:
    """How many approved panels ``plan`` leaves unable to connect."""
    approved = [a for a in approved_panel_addresses if a]
    if plan.local_only:
        return len(approved)
    if plan.mode != MODE_ADAPTER:
        return 0
    return sum(
        1 for a in approved
        if not _is_loopback(a) and not _in_subnets(a, plan.network_subnets)
    )


def _consequences(
    plan: ListenPlan,
    approved_panel_addresses: Iterable[str],
    isc_enabled: bool,
    *,
    programmer_reachable: bool,
) -> list[dict[str, Any]]:
    """What else stops working under ``plan``, one sentence each."""
    consequences: list[dict[str, Any]] = []
    stranded = _stranded_panels(plan, approved_panel_addresses)
    if stranded:
        consequences.append(_consequence(
            "approved_panels", stranded,
            f"{stranded} approved touch {_plural(stranded, 'panel', 'panels')} "
            f"will stop connecting.",
        ))
    if plan.local_only and isc_enabled:
        consequences.append(_consequence(
            "inter_system", 1,
            "Other OpenAVC systems can't reach this one (Inter-System is on).",
        ))
    # An adapter that is only missing for now is the problem sentence's job:
    # the Programmer opens through it again once it is back.
    if plan.mode == MODE_THIS_COMPUTER and not programmer_reachable:
        consequences.append(_consequence(
            "no_programmer", 1,
            "Nobody can open the Programmer (remote access through OpenAVC Cloud isn't set up).",
        ))
    return consequences
