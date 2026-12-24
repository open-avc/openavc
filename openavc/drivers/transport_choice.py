"""THE rule for which transport a device connects over.

The device's own choice comes first: its config's ``transport``, picked from
its driver's ``transports`` in Edit Device, or the simulation's TCP stand-in
for a serial device. Else its driver's declared ``transport`` (``DRIVER_INFO``
for a Python driver, the definition for a YAML one, which carries the same
key). Else tcp.

A null, a blank or a missing value is no choice, at either level: a driver
file that writes ``transport: null`` reads as tcp everywhere, as it would with
the key left out. The driver checker refuses a YAML file written that way at
the doors where a driver is written; this is how one already installed is
read. A name is read lower-cased, as the transports are lower-case words and
every transport builder is keyed by one, so ``Serial`` in a hand-written
project connects as serial, the way Edit Device shows it.

``offered_transports`` is every transport a driver's devices can be set to:
the declared one, then its ``transports`` and the choices of a ``transport``
field in its own config schema.

Every reader asks this: the connect, the YAML runtime's choice of wire form,
a device's connection record (``core/device_config.connection_of``), the
connection test, the audit, the web page probe, discovery's hints and the
driver listing the Programmer reads. Standard library only, with no package
import, so any layer can ask it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: The transport of a driver that declares none.
DEFAULT_TRANSPORT = "tcp"


def _named(value: Any) -> str:
    """A transport name as the builders key it; "" for no name."""
    if not value:
        return ""
    return str(value).strip().lower()


def configured_transport(config: Mapping[str, Any] | None) -> str:
    """The transport a device's config picks, or "" when it picks none."""
    if not isinstance(config, Mapping):
        return ""
    return _named(config.get("transport"))


def declared_transport(info: Mapping[str, Any] | None) -> str:
    """The transport a driver declares (its ``DRIVER_INFO`` or definition),
    tcp when it declares none."""
    if not isinstance(info, Mapping):
        return DEFAULT_TRANSPORT
    return _named(info.get("transport")) or DEFAULT_TRANSPORT


def transport_declarations(info: Mapping[str, Any]) -> dict[str, Any]:
    """What a driver declares its transports with, as written, by its place:
    all that ``offered_transports`` reads."""
    schema = info.get("config_schema")
    return {
        "transport": info.get("transport"),
        "transports": info.get("transports"),
        "config_schema.transport": schema.get("transport") if isinstance(schema, Mapping) else None,
    }


def offered_transports(info: Mapping[str, Any]) -> tuple[str, ...]:
    """Each transport a device on this driver can connect over, the declared
    one first: the driver's ``transports``, and the choices of a
    ``transport`` field in its config schema (a device's Connection
    setting). A name it cannot read is no choice."""
    declared = transport_declarations(info)
    field = declared["config_schema.transport"]
    choices = field.get("values") if isinstance(field, Mapping) else None
    names = [declared_transport(info)]
    for choice in [*_entries(declared["transports"]), *_entries(choices)]:
        names.append(_named(choice.get("value") if isinstance(choice, Mapping) else choice))
    return tuple(dict.fromkeys(name for name in names if name))


def _entries(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


def effective_transport(
    config: Mapping[str, Any] | None, info: Mapping[str, Any] | None
) -> str:
    """The transport a device with this config connects over, on a driver
    that declares ``info``."""
    return configured_transport(config) or declared_transport(info)
