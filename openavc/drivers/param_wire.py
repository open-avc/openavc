"""A command parameter's value as it goes on the wire.

``param_to_wire`` is THE rule, by what the parameter declares: its ``map:``
word, else the device's own number through its ``scale`` / ``offset``, else
the value as it is. The running driver asks it for each value a call passes
(``ConfigurableDriver._apply_param_wire_maps``), and the simulator check for
the sample it puts in a command's line (``simulator/driver_sends``), so the
check looks for the line the device would get.

Pure, over ``compiled_protocol``'s map lookup and conversion: the simulator is
its own process and imports this directly.
"""

from __future__ import annotations

from typing import Any

from openavc.drivers.compiled_protocol import map_word, param_conversion, value_to_wire


def param_to_wire(value: Any, param_def: Any) -> Any:
    """``value`` as ``param_def`` sends it; ``value`` itself when nothing
    translates it. A parameter has no ``unknown`` (``param_conversion``), so a
    None goes out as it would with no conversion."""
    if not isinstance(param_def, dict):
        return value
    mapped = map_word(value, param_def.get("map"))
    if mapped is not None:
        return mapped
    conversion = param_conversion(param_def)
    return value if conversion is None else value_to_wire(value, conversion)
