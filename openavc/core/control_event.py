"""THE values a control's event hands to what it runs.

A touch on a control runs a command, a variable write or a macro, and each can
read what was touched: the value, the route, the picked color. ``event_values``
is what a binding reads as ``$value`` and the rest, and ``press_context`` is the
same for a macro, which reads them as ``$trigger.<field>``. The names and what
each one means are ``value_resolver.FIRING_CONTEXTS["press"]``.
"""

from __future__ import annotations

from typing import Any

from openavc.core.picked_color import color_fields


def event_values(data: dict[str, Any], value: Any) -> dict[str, Any]:
    """The UI-event tokens a binding can reference: $value (``value``, already
    scaled to the element's output range), $input and $output from a matrix
    route, $mute from a mute, and $red and the rest for a picked color in its
    other forms (picked_color.py). Always every key, so each resolves from the
    event and never from the state store; any other $ reference falls through to
    the store (the same shared resolver the macro engine uses)."""
    tokens = {"value": value, **{name: data.get(name) for name in ("input", "output", "mute")}}
    return {**tokens, **color_fields(data.get("value"))}


def press_context(element: Any, event_ctx: dict[str, Any]) -> dict[str, Any]:
    """What a macro run from a control can read about the press.

    Reaches the steps as ``$trigger.<field>``, the same namespace a triggered
    macro reads, because a press IS what fired this run and a second namespace
    for the same idea would be two things to learn instead of one.

    ``tag`` is the author's own word for this control (element.tag); ``element``
    is its id, which every control has whether or not anybody tagged it. The
    event tokens ride along unchanged, so ``$trigger.value`` is the same
    already-scaled reading ``$value`` hands a device command on the same press,
    rather than a second, rawer answer to the same question.
    """
    return {
        **event_ctx,
        "tag": getattr(element, "tag", None),
        "element": getattr(element, "id", None),
    }
