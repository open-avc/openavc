"""THE connection settings besides the serial line's: which each transport
reads, and what each reads as.

Two readers ask here, so a value one refuses the other refuses:

* the connect (``setting_refusals.py``, which words each refusal for the
  device card) reads a device's config with ``is_unset``, ``as_port`` and
  ``as_headers``, and a number with ``usable_number``;
* the checker refuses, at the author's doors, a ``default_config`` value the
  connect would refuse on every device added on the driver
  (``connection_setting_errors``, asked by ``avcdriver_semantic`` and
  ``python_info``), and names it where such a driver loads.

``NUMBER_SETTINGS`` is what the transports' builders read as a number
(``transport_ladder.py``), and the connect check's timeout, which every
connect reads. Only the settings a device of the driver would read are judged,
on any transport it can be set to: a driver may keep a setting of its own
under a name another transport reads (a ``keepalive`` switch on UDP).

Blank and null are never refused: they leave the setting at its default, or
the port for the integrator to fill in. Two values are left to the driver: a
``port`` where a serial connection is offered, which may be a device path, and
port 0, which a Python driver that opens its own session may read as "work it
out". The serial line settings are ``serial_line``'s.

Purity contract, as ``spec``: standard library and the contract modules it
imports. The community catalog vendors it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from openavc.drivers.line_ending import LineEndingNotText, line_ending
from openavc.drivers.spec import TRANSPORT_TRAITS, transports_where
from openavc.drivers.transport_choice import (
    configured_transport,
    offered_transports,
    transport_declarations,
)
from openavc.drivers.usable_number import usable_number

#: The settings each transport reads as a number.
NUMBER_SETTINGS: dict[str, tuple[str, ...]] = {
    "tcp": ("timeout", "inter_command_delay", "verify_timeout"),
    "serial": ("inter_command_delay", "verify_timeout"),
    "udp": ("inter_command_delay", "verify_timeout"),
    "osc": ("inter_command_delay", "verify_timeout"),
    "http": ("timeout", "inter_command_delay", "verify_timeout"),
    "ssh": ("connect_timeout", "inter_command_delay", "verify_timeout"),
    "mqtt": ("keepalive", "verify_timeout"),
    "snmp": ("timeout", "retries", "inter_command_delay", "verify_timeout"),
    "gpio": ("verify_timeout",),
}

#: What a refusal says to write for each of them.
_WRITE = {
    "timeout": "the seconds as a number, such as 5",
    "connect_timeout": "the seconds as a number, such as 15",
    "verify_timeout": "the seconds as a number, such as 3, or 0 to skip the check",
    "inter_command_delay": "the seconds as a number, such as 0.1",
    "keepalive": "the seconds as a number, such as 60",
    "retries": "a whole number, such as 1",
}


# --- what a value reads as -----------------------------------------------------


def is_unset(value: object) -> bool:
    """Whether a setting is left at its default: absent, null or blank."""
    return value is None or (isinstance(value, str) and not value.strip())


def as_port(value: object) -> int | None:
    """``value`` as the number a socket takes, or None."""
    try:
        number = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        return None
    return number if 0 <= number <= 65535 else None


def as_headers(value: Any) -> dict[str, Any] | None:
    """``value`` as the headers a request carries (none for one left out), or
    None when it is no set of headers."""
    try:
        return dict(value or {})
    except (TypeError, ValueError):
        return None


# --- what the author's doors refuse ----------------------------------------------
# Each says why a value cannot be used and what to write, or None for one that can.


def _number_refusal(key: str, value: Any) -> str | None:
    if is_unset(value) or usable_number(value) is not None:
        return None
    return f"{value!r} is not a number; write {_WRITE[key]}"


def _port_refusal(value: Any) -> str | None:
    if value in (None, "") or as_port(value) is not None:
        return None
    return f"{value!r} is not a port number; write a number from 1 to 65535"


def _listen_port_refusal(value: Any) -> str | None:
    if is_unset(value) or as_port(value) is not None:
        return None
    return (
        f"{value!r} is not a port number; write a number from 1 to 65535, or 0 "
        f"for the port it sends from"
    )


def _headers_refusal(value: Any) -> str | None:
    if as_headers(value) is not None:
        return None
    return f"{value!r} is not a set of headers; write each header as a name and a value"


def _line_ending_refusal(info: Mapping[str, Any], value: Any) -> str | None:
    """The driver's own ``delimiter`` wins over this one, which is then never
    read; one of its own that is not text is the shape walk's to refuse."""
    try:
        line_ending(info, {"delimiter": value})
    except LineEndingNotText as unusable:
        if not unusable.from_driver:
            return f'{value!r} is not text; write the line ending as text, such as "\\r" or "\\r\\n"'
    return None


def _transport_refusal(value: Any) -> str | None:
    name = configured_transport({"transport": value})
    if not name or name in TRANSPORT_TRAITS:
        return None
    *names, last = NUMBER_SETTINGS
    return f"{value!r} is not a transport; write {', '.join(names)} or {last}"


_EVERY = frozenset(NUMBER_SETTINGS)
#: Each setting read as something other than a number: the transports that
#: read it, and how it is judged.
_OTHER_SETTINGS: dict[str, tuple[frozenset[str], Callable[[Mapping[str, Any], Any], str | None]]] = {
    "port": (_EVERY & frozenset(transports_where("addressed")), lambda _info, value: _port_refusal(value)),
    "listen_port": (frozenset({"osc"}), lambda _info, value: _listen_port_refusal(value)),
    "default_headers": (frozenset({"http"}), lambda _info, value: _headers_refusal(value)),
    "delimiter": (_EVERY, _line_ending_refusal),
    "transport": (_EVERY, lambda _info, value: _transport_refusal(value)),
}


def _keys_read(info: Mapping[str, Any], defaults: Mapping[str, Any]) -> list[str]:
    """The connection settings a device of this driver reads, on any
    transport it can be set to."""
    named = (*offered_transports(info), configured_transport(defaults))
    built = [name for name in named if name in NUMBER_SETTINGS]
    numbers = [key for name in built for key in NUMBER_SETTINGS[name]]
    others = [key for key, (readers, _) in _OTHER_SETTINGS.items() if readers.intersection(built)]
    if "serial" in built and "port" in others:
        others.remove("port")  # it may be a device path
    return list(dict.fromkeys([*numbers, *others]))


def _why_refused(info: Mapping[str, Any], key: str, value: Any) -> str | None:
    if key in _WRITE:
        return _number_refusal(key, value)
    return _OTHER_SETTINGS[key][1](info, value)


def _all_seen(_place: str, _value: Any) -> bool:
    return True


def connection_setting_errors(
    info: Mapping[str, Any], judged: Callable[[str, Any], bool] = _all_seen,
) -> list[tuple[str, str]]:
    """Each connection setting in a driver's ``default_config`` no device can
    connect with, as ``(key, message)``: what the author's doors refuse.
    ``info`` is the definition, or a Python driver's ``DRIVER_INFO``, whose
    ``judged`` says whether a value could be read from its source
    (``python_info``)."""
    defaults = info.get("default_config")
    if not isinstance(defaults, Mapping):
        return []
    declared = transport_declarations(info)
    if not all([judged(place, written) for place, written in declared.items()]):
        return []
    refused = {
        key: _why_refused(info, key, defaults[key])
        for key in _keys_read(info, defaults)
        if key in defaults and judged(f"default_config.{key}", defaults[key])
    }
    return [(key, f"default_config.{key}: {why}") for key, why in refused.items() if why]
