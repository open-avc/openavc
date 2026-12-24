"""A connection setting no connection can be built from: how it is read, refused
and worded, and whose it is to change.

The transport builders (``transport_ladder``) read a device's config here
before anything is dialed. THE rule: a setting that cannot be used is refused
as ``invalid_config`` naming it, so the device card says what to change and the
device manager stops retrying (retrying can never change the answer).

* A number a transport takes (a timeout, a delay between commands, a count of
  retries) is read by the usable-number rule through :func:`number_setting`:
  text that reads as a number is that number, blank or null is the default, and
  anything else is refused. A port, an OSC listen port and the HTTP headers
  have their own readings beside it; the serial line settings are
  ``transport_ladder.serial_line_settings``'.
* Each refusal is written once (:class:`SettingRefused`) and says where to
  change the setting in its reader's words: Edit Device on the device card, the
  draft's Connection tab in the Driver Builder (:func:`in_the_authors_words`),
  and the driver itself for a value only its ``default_config`` holds and Edit
  Device does not show (:func:`naming_the_drivers_own`). That one is marked as
  the driver's (``from_driver``), as its own line ending and framing are, and
  the device page offers Report a problem.
* An error raised on the way (a driver's own hook) is typed by
  :func:`refusing_unusable`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from openavc.core.connection_fault import INVALID_CONFIG, ConnectionFaultError
from openavc.drivers.param_labels import param_label
from openavc.drivers.transport_choice import declared_transport
from openavc.drivers.usable_number import usable_number

if TYPE_CHECKING:
    from openavc.drivers.transport_ladder import TransportLadder


def refused(message: str) -> ConnectionFaultError:
    """The typed refusal of a setting no connection can be built from."""
    return ConnectionFaultError(message, code=INVALID_CONFIG)


# Where each reader of a refusal changes the setting it names. The device card
# and Test Connection are read by someone who changes the device's own
# settings; the Driver Builder's Live Test by a driver's author, whose settings
# are the draft's, on its Connection tab, except the port a test dials, which
# is typed in Live Test itself. A value only the driver holds is changed in the
# driver.
_DEVICE_PLACES = {
    "settings": "in Edit Device",
    "line_ending": "on the device page",
    "framing": "in its settings or its driver",
    "driver_framing": "in its driver",
    "port": "in the device's Connection Settings",
}
_AUTHOR_PLACES = {
    **dict.fromkeys(_DEVICE_PLACES, "on the Connection tab"),
    "port": "in Live Test's Port field",
}
_DRIVER_PLACES = dict.fromkeys(_DEVICE_PLACES, "in the device's driver")


class SettingRefused(ConnectionFaultError):
    """A setting no connection can be built from (``invalid_config``), written
    once, as a template over the places a reader changes it, and worded for
    each reader: ``str()`` for the device card's, ``for_author`` for the
    Driver Builder's (:func:`in_the_authors_words`), ``as_the_drivers`` for
    the card of a device whose driver alone holds the value. ``setting`` is
    the config key refused, None when no one key is."""

    def __init__(
        self, template: str, *, setting: str | None = None,
        places: dict[str, str] = _DEVICE_PLACES, **fields: Any,
    ) -> None:
        super().__init__(template.format(**fields, **places), code=INVALID_CONFIG)
        self.setting = setting
        self.for_author = template.format(**fields, **_AUTHOR_PLACES)
        self._written = (template, fields)

    def as_the_drivers(self) -> ConnectionFaultError:
        template, fields = self._written
        return _the_drivers(SettingRefused(
            template, setting=self.setting, places=_DRIVER_PLACES, **fields,
        ))


def _the_drivers(refusal: ConnectionFaultError) -> ConnectionFaultError:
    """``refusal``, marked as a value the driver holds, which the device's
    settings cannot change: its page offers Report a problem."""
    refusal.from_driver = True
    return refusal


def driver_framing_refused(exc: BaseException) -> ConnectionFaultError:
    """The refusal of a ``frame_parser`` a driver file declares that cannot be
    built, ``exc`` saying why."""
    return _the_drivers(SettingRefused(
        "This device's message framing can't be used: {reason}. Check the "
        "packet framing {driver_framing}.",
        reason=_in_words(exc),
    ))


def in_the_authors_words(exc: BaseException) -> str:
    """``exc`` as the Driver Builder tells a driver's author: a setting
    refusal in its cause chain worded for them, anything else as it is."""
    node: BaseException | None = exc
    while node is not None:
        if isinstance(node, SettingRefused):
            return node.for_author
        node = node.__cause__ or node.__context__
    return str(exc)


def _in_words(exc: BaseException) -> str:
    return (str(exc).strip() or type(exc).__name__).rstrip(".")


@contextmanager
def refusing_unusable(sentence: str) -> Iterator[None]:
    """Run a step that reads settings, before anything is dialed, typing a
    ``ValueError`` or ``TypeError`` it raises as ``invalid_config``.

    ``sentence`` frames the error's own words (``{reason}``). A refusal that
    is already typed (an adapter with no address, a setting a check below
    worded) passes through as it is.
    """
    try:
        yield
    except (ValueError, TypeError) as exc:
        raise SettingRefused(sentence, reason=_in_words(exc)) from exc


@contextmanager
def naming_the_drivers_own(driver: TransportLadder) -> Iterator[None]:
    """Run a step that reads settings, turning the refusal of a value only
    the driver holds into the driver's: the card says so, and the device page
    offers Report a problem."""
    try:
        yield
    except SettingRefused as refusal:
        if refusal.setting is None or not _only_the_driver_holds(driver, refusal.setting):
            raise
        raise refusal.as_the_drivers() from refusal


def _only_the_driver_holds(driver: TransportLadder, key: str) -> bool:
    """Whether the device runs at its driver's own default for ``key`` and
    nobody can change it on the device. A device saved with a copy of the
    default is on it too: adding a device saves every default."""
    info = driver.DRIVER_INFO
    defaults = info.get("default_config") or {}
    if key not in defaults or _device_settings_show(info, key):
        return False
    return str(defaults[key]).strip() == str(driver.config.get(key)).strip()


def _device_settings_show(info: dict[str, Any], key: str) -> bool:
    """Whether the Programmer gives a device of this driver somewhere to
    change ``key``: a field the driver declares, the connection picker's own
    fields for a driver that takes a serial port, and the Line ending of a
    device that writes its own protocol."""
    from openavc.core.required_config import PICKER_OWNED_FIELDS

    if key in (info.get("config_schema") or {}):
        return True
    if key == "delimiter":
        return bool(info.get("inline_protocol"))
    transports = {declared_transport(info), *(str(t).lower() for t in info.get("transports") or [])}
    return "serial" in transports and key in PICKER_OWNED_FIELDS


FRAMING_UNUSABLE = (
    "This device's message framing can't be used: {reason}. Check the line "
    "ending and packet framing {framing}."
)
SETTINGS_UNUSABLE = (
    "This device's connection settings can't be used: {reason}. Check them "
    "{settings}."
)


def _as_port(value: object) -> int | None:
    """``value`` as the number a socket takes, or None."""
    try:
        number = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        return None
    return number if 0 <= number <= 65535 else None


def port_number(port: object) -> int:
    """``port`` as the number a socket takes, or the typed refusal naming it."""
    number = _as_port(port)
    if number is None:
        raise not_a_port(port)
    return number


def not_a_port(port: object) -> ConnectionFaultError:
    return SettingRefused(
        "This device's Port setting is {value!r}, which is not a port "
        "number. Enter a number from 1 to 65535 {port}.",
        setting="port", value=port,
    )


def _is_unset(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _setting_label(driver: TransportLadder, key: str) -> str:
    """The name Edit Device gives ``key``."""
    return param_label(key, (driver.DRIVER_INFO.get("config_schema") or {}).get(key))


def number_setting(driver: TransportLadder, key: str, default: float) -> float:
    """The number a setting reads as (``usable_number``), ``default`` when it
    is absent, blank or null, or the typed refusal naming it."""
    raw = driver.config.get(key)
    if _is_unset(raw):
        return default
    number = usable_number(raw)
    if number is None:
        raise SettingRefused(
            "This device's {label} setting is {value!r}, which is not a "
            "number. Enter a number {settings}.",
            setting=key, label=_setting_label(driver, key), value=raw,
        )
    return number


def connect_check_seconds(driver: Any) -> float:
    """How long the connect check waits for the device (``verify_timeout``),
    0 or less for no check. A true, a false or an infinity goes through as the
    number Python takes it for, as it always has (false skips the check); the
    author's doors refuse them in a driver."""
    written = driver.config.get("verify_timeout")
    if isinstance(written, (int, float)):
        return written
    with naming_the_drivers_own(driver):
        return number_setting(driver, "verify_timeout", 3.0)


def listen_port_setting(driver: TransportLadder) -> int:
    """The port an OSC device's replies are heard on, 0 (the port it sends
    from) when none is set."""
    raw = driver.config.get("listen_port")
    if _is_unset(raw):
        return 0
    number = _as_port(raw)
    if number is None:
        raise SettingRefused(
            "This device's {label} setting is {value!r}, which is not a port "
            "number. Enter a number from 0 to 65535 {settings}.",
            setting="listen_port", label=_setting_label(driver, "listen_port"), value=raw,
        )
    return number


def default_headers_setting(driver: TransportLadder) -> dict[str, Any]:
    """The headers every HTTP request carries."""
    raw = driver.config.get("default_headers") or {}
    try:
        return dict(raw)
    except (TypeError, ValueError):
        raise SettingRefused(
            "This device's {label} setting is {value!r}, which is not a set of "
            "headers. Enter each header as a name and a value {settings}.",
            setting="default_headers", label=_setting_label(driver, "default_headers"), value=raw,
        ) from None


def delimiter_not_text(delimiter: object, from_driver: bool) -> ConnectionFaultError:
    if from_driver:
        return _the_drivers(refused(
            f"This device's driver sets its line ending to {delimiter!r}, which "
            f"is not text, so the device can't be connected. The driver's "
            f"delimiter must be text, such as \\r or \\r\\n."
        ))
    return SettingRefused(
        "This device's line ending is set to {value!r}, which is not "
        "text. Choose a line ending {line_ending}.",
        setting="delimiter", value=delimiter,
    )
