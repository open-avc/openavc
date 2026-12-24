"""Building a device's platform transport from its config.

``connect()`` resolves the transport a device talks over ("tcp", "serial",
"udp", "osc", "http", "ssh", "mqtt", "snmp" or "gpio") and ``_create_transport``
builds ``self.transport`` for it, reading the settings that transport takes
from the device's config. One builder per transport, below.

The rules worth knowing before changing anything here:

* Every builder hands its keyword arguments to the driver's
  ``_transport_kwargs(transport_type, kwargs)`` hook just before the
  transport is built, so a driver can adjust them (drop the delimiter for a
  raw byte stream, raise a timeout) and keep the rest. The ``open()`` call
  that udp, osc, snmp and http make after construction is not part of the
  hook: a driver that needs it changed overrides ``_create_transport``.
* The framing hooks and ``local_address()`` are asked first, for every
  transport and in that order, so an adapter with no address fails the
  connect before anything is built.
* THE rule for a setting a transport cannot be built from: it is refused
  as ``invalid_config`` (a :class:`ConnectionFaultError`) before anything
  is dialed, naming the setting, so the device card says what to change and
  the device manager stops retrying (retrying can never change the answer).
  Each builder runs in two halves, its settings and its dial: the framing
  hooks and the settings half (the builder's own reads and the driver's
  ``_transport_kwargs`` hook) run under :func:`_refusing_unusable`, which
  types any ``ValueError`` or ``TypeError`` they raise; the checks below that
  know the setting raise the typed refusal themselves, in words. The dial is
  outside it: a failure once a transport opens is the transport's to word.
  Each refusal is written once (:class:`SettingRefused`) and says where to
  change the setting in its reader's words: Edit Device on the device card,
  the draft's Connection tab in the Driver Builder (``in_the_authors_words``),
  and the driver itself for a value only its ``default_config`` holds, which
  Edit Device does not show (:func:`_naming_the_driver_s_own`): that one is
  marked as the driver's, and the device page offers Report a problem.
* A number a transport takes (a timeout, a delay between commands, a count of
  retries) is read by the usable-number rule through :func:`_number`: text
  that reads as a number is that number, blank or null is the default, and
  anything else is refused as above.
* THE line settings a serial port opens with are
  :func:`serial_line_settings`' (read by the contract's table in
  ``serial_line.py``, refused as above). The tests that open a port without
  the driver, the Driver Builder's raw Send and Test Connection, ask it too,
  so a test opens and refuses what the connect does.
* Each transport class, and ``transport/endpoint.py``, is imported when a
  connection is built, not when this module loads: a test that replaces one
  of those module attributes reaches the connect.
* The settings each transport reads, their defaults, their coercions and
  which wins when two are set are pinned key by key in
  tests/test_transport_construction.py.

``TransportLadder`` is a mixin that ``BaseDriver`` inherits, so every name
stays on the driver object: drivers override ``_create_transport``,
``_transport_kwargs``, ``_create_frame_parser`` and ``_resolve_delimiter``,
and call ``local_address()``. The builders are module functions rather than
methods, so they put no new names on the driver for a driver's own method
to shadow. From its host this needs ``device_id``, ``config``,
``DRIVER_INFO``, ``on_data_received()``, ``on_mqtt_message()`` and
``_handle_transport_disconnect()`` (BaseDriver).
"""

from __future__ import annotations

import asyncio
import importlib
import weakref
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from openavc.core.connection_fault import (
    INVALID_CONFIG,
    ConnectionFaultError,
    no_port_message,
    no_serial_port_message,
)
from openavc.drivers.param_labels import param_label
from openavc.drivers.serial_line import SERIAL_LINE_SETTINGS, read_line_setting
from openavc.drivers.spec import transport_has
from openavc.drivers.transport_choice import declared_transport
from openavc.drivers.truth_words import read_truth
from openavc.drivers.usable_number import usable_number
from openavc.transport.frame_parsers import FrameParser
from openavc.utils.logger import get_logger

# These lines have always logged under the driver runtime's name, which the
# IDE's log view shows as their source.
log = get_logger("openavc.drivers.base")


def _ssh_option_list(value: object) -> list[str]:
    """Normalise a device's ``extra_ssh_options`` into ssh ``-o`` arguments.

    A driver can declare a list; the SSH options field every SSH device gets
    (drivers/registry.py) is text, one option per line. Both reach here: a
    string splits on line breaks only, and blanks drop out. Never on commas,
    which separate the entries of an algorithm list inside ONE option
    (``Ciphers=+aes128-cbc,3des-cbc``). Nothing is validated beyond that --
    an option ssh will not take is ssh's to report (connection_fault.py
    reads its words), and an allowlist of our own would be a second thing
    to keep current.
    """
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [line.strip() for line in str(value).splitlines() if line.strip()]


# --- Settings a transport cannot be built from --------------------------------


def _refused(message: str) -> ConnectionFaultError:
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
def _refusing_unusable(sentence: str) -> Iterator[None]:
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
def _naming_the_driver_s_own(driver: TransportLadder) -> Iterator[None]:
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


_FRAMING_UNUSABLE = (
    "This device's message framing can't be used: {reason}. Check the line "
    "ending and packet framing {framing}."
)
_SETTINGS_UNUSABLE = (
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


def _port_number(port: object) -> int:
    """``port`` as the number a socket takes, or the typed refusal naming it."""
    number = _as_port(port)
    if number is None:
        raise _not_a_port(port)
    return number


def _not_a_port(port: object) -> ConnectionFaultError:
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


def _number(driver: TransportLadder, key: str, default: float) -> float:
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


def _listen_port(driver: TransportLadder) -> int:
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


def _default_headers(driver: TransportLadder) -> dict[str, Any]:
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


def _delimiter_not_text(delimiter: object, from_driver: bool) -> ConnectionFaultError:
    if from_driver:
        return _the_drivers(_refused(
            f"This device's driver sets its line ending to {delimiter!r}, which "
            f"is not text, so the device can't be connected. The driver's "
            f"delimiter must be text, such as \\r or \\r\\n."
        ))
    return SettingRefused(
        "This device's line ending is set to {value!r}, which is not "
        "text. Choose a line ending {line_ending}.",
        setting="delimiter", value=delimiter,
    )


# --- Serial line settings -----------------------------------------------------
# What each setting may be, and how each way of writing one reads, is the
# driver contract's one table (serial_line.SERIAL_LINE_SETTINGS, read_line_setting):
# the refusal names the setting as the device form does and says what it must
# be in the table's words.


def _serial_refused(key: str, value: object) -> ConnectionFaultError:
    setting = SERIAL_LINE_SETTINGS[key]
    return SettingRefused(
        "This device's {label} setting is {value!r}, which a serial port "
        "can't use. {label} must be {allowed}. Set it {settings}.",
        setting=key, label=setting["label"], value=value, allowed=setting["allowed"],
    )


def _serial_setting(config: dict[str, Any], key: str) -> Any:
    """The reading of one line setting, absent read as the table's default,
    or the typed refusal naming it."""
    raw = config.get(key, SERIAL_LINE_SETTINGS[key]["default"])
    value = read_line_setting(key, raw)
    if value is None:
        raise _serial_refused(key, raw)
    return value


def _serial_port(config: dict[str, Any]) -> Any:
    """The serial port to open; blank is refused before anything is opened.
    Anything else goes to the transport as it is: it refuses a value that is
    not a device path in words of its own."""
    port = config.get("port", "")
    if not str(port or "").strip():
        raise _refused(no_serial_port_message())
    return port


def _serial_flow(config: dict[str, Any]) -> tuple[bool, bool]:
    """``(rtscts, xonxoff)``. A value with no reading opens with no flow
    control rather than refusing, so a device that connected before still
    does (``_note_unread_flow`` says so); the author's doors refuse it in a
    driver."""
    flow = read_line_setting("flow_control", _flow_written(config))
    return flow == "hardware", flow == "software"


def _flow_written(config: dict[str, Any]) -> Any:
    return config.get("flow_control", SERIAL_LINE_SETTINGS["flow_control"]["default"])


# Each driver whose flow control has no reading, with the value the log last
# named, so a device retrying its connection says so once, not every retry.
_UNREAD_FLOW: weakref.WeakKeyDictionary[Any, Any] = weakref.WeakKeyDictionary()


def _note_unread_flow(driver: TransportLadder) -> None:
    """Log, once per driver and value, a flow control the port opens without."""
    written = _flow_written(driver.config)
    if read_line_setting("flow_control", written) is not None:
        _UNREAD_FLOW.pop(driver, None)
        return
    if driver in _UNREAD_FLOW and _UNREAD_FLOW[driver] == written:
        return
    _UNREAD_FLOW[driver] = written
    log.warning(
        "[%s] %s It opens with no flow control.",
        driver.device_id, _serial_refused("flow_control", written),
    )


def serial_line_settings(config: dict[str, Any]) -> dict[str, Any]:
    """THE line settings a serial port is opened with for ``config``: the
    ``baudrate``, ``bytesize``, ``parity``, ``stopbits``, ``rtscts`` and
    ``xonxoff`` keyword arguments the transport and pyserial take.

    Each setting is read by the contract's one table
    (``serial_line.read_line_setting``), an absent one as the table's
    default, and one with no reading is refused as ``invalid_config``, naming
    the setting as the device form does, checked in the order above; flow
    control with no reading opens with none (``_serial_flow``). The connect
    asks this, and so does every test that opens a port without the driver:
    the Driver Builder's raw Send (from the draft's ``default_config``) and
    Test Connection (from the device's resolved config).
    """
    baudrate, bytesize, parity, stopbits = (
        _serial_setting(config, key)
        for key in ("baudrate", "bytesize", "parity", "stopbits")
    )
    rtscts, xonxoff = _serial_flow(config)
    return dict(
        baudrate=baudrate, bytesize=bytesize, parity=parity,
        stopbits=stopbits, rtscts=rtscts, xonxoff=xonxoff,
    )


def _set_or_none(config: dict[str, Any], key: str) -> Any:
    """A setting's value, or None when it is unset or blank."""
    return config.get(key) or None


# --- HTTP ---------------------------------------------------------------------


def _http_credentials(config: dict[str, Any], auth_type: str) -> dict[str, Any]:
    """The credentials an HTTP device's ``auth_type`` signs in with; none for
    a type that takes none (or one this does not know)."""
    if auth_type in ("basic", "digest"):
        return {"username": config.get("username", ""), "password": config.get("password", "")}
    if auth_type == "bearer":
        return {"token": config.get("token", "")}
    if auth_type == "api_key":
        return {
            "header": config.get("api_key_header", "X-API-Key"),
            "key": config.get("api_key", ""),
        }
    return {}


# --- The builders -------------------------------------------------------------


@dataclass(frozen=True)
class _Asked:
    """What ``_create_transport`` asks the driver before any builder runs: its
    framing hooks' answers and the local address its connection leaves from
    (None to let the operating system choose)."""

    frame_parser: FrameParser | None
    delimiter: bytes | None
    control_ip: str | None


# Each settings half reads the device's config into the keyword arguments its
# transport is built with, and dials nothing (_create_transport hands them to
# the driver's _transport_kwargs hook, then to the dial).

async def _tcp(driver: TransportLadder, asked: _Asked) -> dict[str, Any]:
    config = driver.config
    # TLS-wrapped TCP with `ssl: true`, in the same vocabulary as the http
    # branch (`ssl` to enable, `verify_ssl` for cert checking). The defaults
    # match TCPTransport.create(), so a plain-TCP device that sets none of
    # these is unaffected.
    kwargs = dict(
        host=config.get("host", ""),
        port=driver._required_port(),
        on_data=driver.on_data_received,
        on_disconnect=driver._handle_transport_disconnect,
        delimiter=asked.delimiter,
        frame_parser=asked.frame_parser,
        inter_command_delay=_number(driver, "inter_command_delay", 0.0),
        name=driver.device_id,
        local_addr=(asked.control_ip, 0) if asked.control_ip else None,
        timeout=_number(driver, "timeout", 5.0),
        ssl=config.get("ssl", False),
        ssl_verify=config.get("verify_ssl", True),
        # On unless the device or driver says a false word (truth_words): a
        # device only ever told things has no other way to see its network die.
        keepalive=read_truth(config.get("tcp_keepalive")) is not False,
    )
    return kwargs


async def _serial(driver: TransportLadder, asked: _Asked) -> dict[str, Any]:
    config = driver.config
    baudrate, bytesize, parity, stopbits, rtscts, xonxoff = (
        driver._coerce_serial_params(config)
    )
    _note_unread_flow(driver)
    kwargs = dict(
        port=_serial_port(config),
        baudrate=baudrate,
        on_data=driver.on_data_received,
        on_disconnect=driver._handle_transport_disconnect,
        delimiter=asked.delimiter,
        frame_parser=asked.frame_parser,
        inter_command_delay=_number(driver, "inter_command_delay", 0.0),
        bytesize=bytesize,
        parity=parity,
        stopbits=stopbits,
        rtscts=rtscts,
        xonxoff=xonxoff,
        name=driver.device_id,
    )
    return kwargs


async def _udp(driver: TransportLadder, asked: _Asked) -> dict[str, Any]:
    config = driver.config
    kwargs = dict(
        host=config.get("host", ""),
        port=driver._required_port(),
        on_data=driver.on_data_received,
        on_disconnect=driver._handle_transport_disconnect,
        inter_command_delay=_number(driver, "inter_command_delay", 0.0),
        name=driver.device_id,
    )
    return kwargs


async def _osc(driver: TransportLadder, asked: _Asked) -> dict[str, Any]:
    config = driver.config
    host = config.get("host", "")
    port = driver._required_port()
    # OSC over TCP+SLIP when the device opts in (a large reply that must
    # arrive whole); UDP otherwise.
    osc_tcp = str(config.get("transport_mode", "udp")).lower() == "tcp"
    kwargs = dict(
        host=host,
        port=port,
        listen_port=_listen_port(driver),
        on_data=driver.on_data_received,
        on_disconnect=driver._handle_transport_disconnect,
        inter_command_delay=_number(driver, "inter_command_delay", 0.0),
        name=driver.device_id,
        tcp=osc_tcp,
    )
    return kwargs


async def _http(driver: TransportLadder, asked: _Asked) -> dict[str, Any]:
    from openavc.transport.endpoint import UnusablePort, http_endpoint

    config = driver.config
    try:
        endpoint = http_endpoint(config.get("host", ""), config)
    except UnusablePort as unusable:
        raise _not_a_port(unusable.port) from unusable
    auth_type = config.get("auth_type", "none")
    kwargs = dict(
        base_url=endpoint.base_url,
        auth_type=auth_type,
        credentials=_http_credentials(config, auth_type),
        verify_ssl=endpoint.verify,
        default_headers=_default_headers(driver),
        timeout=_number(driver, "timeout", 10.0),
        name=driver.device_id,
        local_address=asked.control_ip,
        max_response_bytes=driver._http_max_response_bytes(),
        inter_command_delay=_number(driver, "inter_command_delay", 0.0),
    )
    return kwargs


def _known_hosts_path(config: dict[str, Any]) -> str:
    """The device's own known_hosts file, else OpenAVC's in its data folder."""
    known_hosts = config.get("known_hosts_path")
    if known_hosts:
        return known_hosts
    from openavc.system_config import get_data_dir

    return str(get_data_dir() / "ssh" / "known_hosts")


async def _ssh(driver: TransportLadder, asked: _Asked) -> dict[str, Any]:
    from openavc.transport.endpoint import implied_port

    config = driver.config
    host = config.get("host", "")
    # Parsed before the key is asked for: a port that is not a number fails
    # the connect without making OpenAVC's key.
    port = _port_number(config.get("port") or implied_port("ssh", config))
    username = config.get("username", "")
    auth_method = config.get("ssh_auth_method", "key")
    known_hosts = _known_hosts_path(config)
    key_path = await driver._ssh_key_path(auth_method)
    kwargs = dict(
        host=host,
        port=port,
        username=username,
        on_data=driver.on_data_received,
        on_disconnect=driver._handle_transport_disconnect,
        auth_method=auth_method,
        password=_set_or_none(config, "password"),
        key_path=key_path,
        known_hosts_path=known_hosts,
        host_key_policy=config.get("host_key_policy", "accept-new"),
        connect_timeout=_number(driver, "connect_timeout", 15.0),
        inter_command_delay=_number(driver, "inter_command_delay", 0.0),
        name=driver.device_id,
        extra_ssh_options=_ssh_option_list(config.get("extra_ssh_options")),
        legacy_algorithms=config.get("ssh_legacy_algorithms", True) is not False,
        local_address=asked.control_ip,
    )
    return kwargs


async def _mqtt(driver: TransportLadder, asked: _Asked) -> dict[str, Any]:
    from openavc.transport.endpoint import implied_port

    config = driver.config
    # Pub/sub, not a byte stream: inbound messages arrive topic-tagged via
    # on_mqtt_message (subscribe in _post_connect). TLS vocabulary matches the
    # tcp/http branches (`ssl`, `verify_ssl`); MQTT also accepts a client
    # certificate for devices that require one.
    kwargs = dict(
        host=config.get("host", ""),
        port=_port_number(config.get("port") or implied_port("mqtt", config)),
        client_id=_set_or_none(config, "client_id"),
        username=_set_or_none(config, "username"),
        password=_set_or_none(config, "password"),
        use_tls=bool(config.get("ssl", config.get("use_tls", False))),
        verify_ssl=bool(config.get("verify_ssl", True)),
        client_cert=_set_or_none(config, "client_cert"),
        client_key=_set_or_none(config, "client_key"),
        ca_cert=_set_or_none(config, "ca_cert"),
        ciphers=_set_or_none(config, "ciphers"),
        keepalive=int(_number(driver, "keepalive", 60)) or 60,
        protocol_version=str(config.get("mqtt_version", "3.1.1")),
        on_message=driver.on_mqtt_message,
        on_disconnect=driver._handle_transport_disconnect,
        name=driver.device_id,
        local_address=asked.control_ip,
    )
    return kwargs


async def _snmp(driver: TransportLadder, asked: _Asked) -> dict[str, Any]:
    from openavc.transport.endpoint import implied_port

    config = driver.config
    # Request/response only: SNMP has no inbound byte stream, so there is no
    # on_data. A device that also sends traps needs a push listener, which is
    # a separate channel from this one. `write_community` defaults to the read
    # community inside the transport, because most agents ship them separate
    # and a driver that only reads should not have to declare both.
    kwargs = dict(
        host=config.get("host", ""),
        port=_port_number(config.get("port") or implied_port("snmp", config)),
        community=config.get("community", "public"),
        write_community=_set_or_none(config, "write_community"),
        timeout=_number(driver, "timeout", 2.0) or 2.0,
        retries=int(_number(driver, "retries", 1)),
        on_disconnect=driver._handle_transport_disconnect,
        inter_command_delay=_number(driver, "inter_command_delay", 0.0),
        name=driver.device_id,
    )
    return kwargs


async def _gpio(driver: TransportLadder, asked: _Asked) -> dict[str, Any]:
    from openavc.transport.endpoint import gpio_chip

    config = driver.config
    # The transport needs only the chip: the lines are the driver's to claim
    # from its own settings once the chip is open. A host and port are set
    # only while the device is simulated (simulation points every device at
    # the simulator that way), and the device then claims the simulator's
    # lines instead of the computer's.
    simulated = bool(config.get("host")) and bool(config.get("port"))
    return dict(
        chip=gpio_chip(config),
        host=config.get("host") if simulated else None,
        port=_port_number(config.get("port")) if simulated else None,
        on_disconnect=driver._handle_transport_disconnect,
        name=driver.device_id,
    )


# --- The dials ----------------------------------------------------------------
# Where the first socket (or port, or process) opens. The transport class is
# looked up here, at connect, so a test that replaces it reaches the connect.

_Settings = Callable[["TransportLadder", _Asked], Awaitable[dict[str, Any]]]
_Dial = Callable[["TransportLadder", dict[str, Any], _Asked], Awaitable[None]]


def _transport_class(path: str) -> Any:
    module, name = path.rsplit(".", 1)
    return getattr(importlib.import_module(module), name)


def _created(path: str) -> _Dial:
    """A transport whose ``create()`` builds it and opens it."""

    async def dial(driver: TransportLadder, kwargs: dict[str, Any], asked: _Asked) -> None:
        driver.transport = await _transport_class(path).create(**kwargs)

    return dial


def _opened(path: str, *, local_addr: bool) -> _Dial:
    """A transport built by its constructor, then opened (from the chosen
    adapter's address, for a datagram socket)."""

    async def dial(driver: TransportLadder, kwargs: dict[str, Any], asked: _Asked) -> None:
        driver.transport = _transport_class(path)(**kwargs)
        if local_addr:
            await driver.transport.open(local_addr=asked.control_ip)
        else:
            await driver.transport.open()

    return dial


_BUILDERS: dict[str, tuple[_Settings, _Dial]] = {
    "tcp": (_tcp, _created("openavc.transport.tcp.TCPTransport")),
    "serial": (_serial, _created("openavc.transport.serial_transport.SerialTransport")),
    "udp": (_udp, _opened("openavc.transport.udp.UDPTransport", local_addr=True)),
    "osc": (_osc, _opened("openavc.transport.osc.OSCTransport", local_addr=True)),
    "http": (_http, _opened("openavc.transport.http_client.HTTPClientTransport", local_addr=False)),
    "ssh": (_ssh, _created("openavc.transport.ssh.SSHTransport")),
    "mqtt": (_mqtt, _created("openavc.transport.mqtt.MQTTTransport")),
    "snmp": (_snmp, _opened("openavc.transport.snmp.SNMPTransport", local_addr=True)),
    "gpio": (_gpio, _created("openavc.transport.gpio.GPIOTransport")),
}


async def transport_settings(driver: TransportLadder, transport_type: str) -> dict[str, Any]:
    """The keyword arguments ``driver``'s transport of ``transport_type`` is
    built with now, after the driver's ``_transport_kwargs`` hook and refused
    as a connect refuses them, with nothing dialled and no adapter asked: what
    a stand-in that records instead of sending is built from
    (``drivers/dry_run.py``), so it carries what the device will get (an HTTP
    request's headers and sign-in, an OSC connect's mode and listen port)."""
    asked = _Asked(frame_parser=None, delimiter=None, control_ip=None)
    return await _built_settings(driver, transport_type, asked)


async def _built_settings(
    driver: TransportLadder, transport_type: str, asked: _Asked,
) -> dict[str, Any]:
    """The settings half of a transport: its builder's reads, then the
    driver's ``_transport_kwargs`` hook, refused as the module docstring says."""
    settings = _BUILDERS[transport_type][0]
    with _naming_the_driver_s_own(driver), _refusing_unusable(_SETTINGS_UNUSABLE):
        return driver._transport_kwargs(transport_type, await settings(driver, asked))


async def http_settings(driver: TransportLadder) -> dict[str, Any]:
    """``transport_settings`` for HTTP."""
    return await transport_settings(driver, "http")


class TransportLadder:
    """The transport a device's config builds, and the hooks a driver adjusts
    it with. A mixin ``BaseDriver`` inherits (see the module docstring)."""

    # Supplied by BaseDriver; declared here for the methods and builders.
    DRIVER_INFO: dict[str, Any]
    device_id: str
    config: dict[str, Any]
    transport: Any
    on_data_received: Callable[[bytes], Awaitable[None]]
    on_mqtt_message: Callable[[str, bytes], Awaitable[None]]
    _handle_transport_disconnect: Callable[[], None]

    async def _create_transport(self, transport_type: str) -> None:
        """Build ``self.transport`` for the resolved transport type.

        The platform ladder covers every declarative transport; each
        constructor's keyword arguments pass through _transport_kwargs()
        so a driver can adjust them (drop the delimiter for a raw byte
        stream, raise a timeout) without re-implementing the ladder.
        Override this method wholesale only when the driver owns its
        session outright (a raw httpx client, a websocket library) —
        set up the session here and leave ``self.transport`` as None,
        then override _link_alive() and _close_session() so the
        connected property, the health loop, and every teardown path
        see the driver-owned session instead of a platform transport.

        A setting no connection can be built from is refused as
        ``invalid_config`` before the dial (the module docstring has the
        rule); a failure in the dial itself is left as the transport raised it.
        """
        with _naming_the_driver_s_own(self), _refusing_unusable(_FRAMING_UNUSABLE):
            frame_parser = self._create_frame_parser()
            delimiter = self._resolve_delimiter()
        asked = _Asked(
            frame_parser=frame_parser,
            delimiter=delimiter,
            # Reach devices through (if an adapter is chosen), for a transport
            # that dials an address (a serial line has none to bind); never for
            # a loopback host. The rule, and each transport's fallback port,
            # are in transport/endpoint.py so a connection test dials the same
            # way.
            control_ip=self._bind_address(transport_type),
        )
        build = _BUILDERS.get(transport_type) if isinstance(transport_type, str) else None
        if build is None:
            raise SettingRefused(
                "This device's Connection is set to {value!r}, which "
                "OpenAVC can't connect over. Choose another {settings}.",
                value=transport_type,
            )
        kwargs = await _built_settings(self, transport_type, asked)
        await build[1](self, kwargs, asked)

    def _bind_address(self, transport_type: str) -> str | None:
        """The local IP this connection leaves from (:meth:`local_address`),
        asked only of a transport that dials an address."""
        if not transport_has(transport_type, "addressed"):
            return None
        return self.local_address() or None

    def local_address(self, host: str | None = None) -> str | None:
        """The local IP a connection this driver opens to ``host`` leaves
        from, or None to let the operating system choose.

        Settings > Network > Reach devices through can pin device traffic to
        one network adapter. Every connection the platform builds for a driver
        follows it, and so does an ``httpx.AsyncClient`` the driver builds
        itself. A socket, WebSocket or datagram endpoint the driver opens
        itself asks here and binds to the answer::

            ip = self.local_address()
            local_addr = (ip, 0) if ip else None
            await asyncio.open_connection(host, port, local_addr=local_addr)
            await websockets.connect(url, local_addr=local_addr)
            await loop.create_datagram_endpoint(
                factory, remote_addr=(host, port), local_addr=local_addr)
            sock.bind((ip, 0))  # a raw socket, only when ip is not None

        ``host`` defaults to this device's host; pass another when the
        driver also talks to a second address. None when no adapter is
        chosen, and for a host on this computer (a simulator, a local
        service), which a socket bound to an adapter cannot reach. Raises
        :class:`ConnectionFaultError` (``unreachable``) while the chosen
        adapter has no address at all: let it fail the connect, and the
        device card says which adapter and where to change it.

        A name is answered for the addresses it was last found to have: the
        device's own is looked up before each connect, and another one by
        :meth:`_verify_reachable`. One never looked up is answered as an IPv4
        device is.
        """
        from openavc.transport.endpoint import control_bind_address

        return control_bind_address(self.config.get("host", "") if host is None else host)

    def _transport_kwargs(
        self, transport_type: str, kwargs: dict[str, Any]
    ) -> dict[str, Any]:
        """Hook: adjust the platform transport's constructor arguments.

        Called by _create_transport() with the resolved transport type and the
        fully-assembled keyword arguments just before the transport is built.
        Override to tweak them — drop the delimiter for a raw byte-stream
        protocol (``kwargs["delimiter"] = None``), raise a timeout, force a
        frame parser — while keeping the rest of the platform's construction
        (disconnect wiring, control-interface binding, TLS vocabulary) intact.
        Mutate and return ``kwargs``. Covers constructor arguments only; the
        udp/osc ``open(local_addr=...)`` call is fixed — override
        _create_transport() wholesale if you need to change that. Default:
        returns ``kwargs`` unchanged.
        """
        return kwargs

    def _create_frame_parser(self) -> FrameParser | None:
        """
        Hook: return a custom FrameParser for this driver.

        Override for binary protocols that need length-prefix or callable
        parsing. Return None to use delimiter-based framing (the default).
        """
        return None

    def _resolve_delimiter(self) -> bytes | None:
        """
        Hook: resolve the message delimiter for this driver.

        The device's line ending, as ``drivers/line_ending.py`` reads it for
        every reader (the simulator and the validator too): DRIVER_INFO's
        delimiter, then self.config's, then b"\\r". Override for custom logic.

        An **empty** delimiter means "no delimiter", not "a delimiter of zero
        bytes", and resolves to None like any other raw byte-stream protocol.
        The device page's Line ending control stores its None option as "",
        and a YAML driver may declare ``delimiter: ""`` for the same reason;
        both used to reach the transport as b"", which is not None, so the
        transport built a DelimiterFrameParser on it and that constructor
        rejects an empty delimiter. The device then failed at transport
        construction on every attempt, before any socket work.

        A delimiter that is not text (a number, a list) is refused as
        ``invalid_config``, saying whether the driver or the device set it:
        the driver's wins, so the device page cannot change it.
        """
        from openavc.drivers.line_ending import LineEndingNotText, effective_delimiter

        try:
            return effective_delimiter(self.DRIVER_INFO, self.config)
        except LineEndingNotText as e:
            raise _delimiter_not_text(e.value, e.from_driver) from None

    async def _ssh_key_path(self, auth_method: str) -> str | None:
        """The private key an SSH connection signs in with.

        The device's own Key Path when it has one. Otherwise, for key sign-in,
        OpenAVC's own key (``transport/ssh_identity.py``), made on first use,
        so key sign-in works on an install where nobody can place a key file.
        Password sign-in takes no key. If the key cannot be made (a read-only
        data folder), the connection goes ahead without one and the device's
        refusal names the sign-in problem.
        """
        configured = str(self.config.get("key_path") or "").strip()
        if configured:
            return configured
        if str(auth_method or "key").lower() == "password":
            return None
        from openavc.transport import ssh_identity

        try:
            key = await asyncio.to_thread(ssh_identity.ensure_platform_key)
        except Exception as exc:  # any failure falls back to signing in without it
            log.warning(
                "[%s] Could not prepare OpenAVC's SSH key: %s", self.device_id, exc,
            )
            return None
        return str(key.path)

    @staticmethod
    def _coerce_serial_params(
        config: dict[str, Any],
    ) -> tuple[int, int, str, int | float, bool, bool]:
        """Read the serial line settings from untyped project config.

        Project config is untyped JSON, so an integrator, the AI or a
        hand-edit can store ``bytesize: "8"``, ``parity: "Even"`` or a value
        no port takes, and pyserial does exact membership tests. The reading
        and its refusals are :func:`serial_line_settings`'.

        Returns ``(baudrate, bytesize, parity, stopbits, rtscts, xonxoff)``.
        """
        return tuple(serial_line_settings(config).values())  # type: ignore[return-value]

    def _required_port(self) -> int:
        """Return ``config['port']`` for TCP/UDP/OSC, or refuse it.

        Driver ``default_config.port`` is layered in by
        ``Engine.resolved_device_config`` before instantiation, so a
        properly-declared driver always has a port here. A missing port
        means the driver definition skipped declaring one; it is refused as
        ``invalid_config`` in the connection test's words instead of
        silently dialing port 23, and so is a port that is not a number.
        """
        port = self.config.get("port")
        if port is None or port == "":
            raise _refused(no_port_message())
        return _port_number(port)

    def _http_max_response_bytes(self) -> int:
        """Resolve the HTTP response-body cap from config.

        The 32 MB default clears any realistic device payload; a driver whose
        device legitimately returns a larger body (a firmware or log export)
        raises it via the ``max_response_bytes`` config key. A missing,
        non-numeric, or non-positive value falls back to the default rather
        than handing the transport a nonsense cap.
        """
        from openavc.transport.http_client import DEFAULT_MAX_RESPONSE_BYTES

        raw = self.config.get("max_response_bytes")
        if raw is None:
            return DEFAULT_MAX_RESPONSE_BYTES
        try:
            value = int(raw)
        except (TypeError, ValueError):
            log.warning(
                f"[{self.device_id}] Ignoring invalid max_response_bytes "
                f"{raw!r}; using default {DEFAULT_MAX_RESPONSE_BYTES}"
            )
            return DEFAULT_MAX_RESPONSE_BYTES
        if value <= 0:
            log.warning(
                f"[{self.device_id}] Ignoring non-positive max_response_bytes "
                f"{raw!r}; using default {DEFAULT_MAX_RESPONSE_BYTES}"
            )
            return DEFAULT_MAX_RESPONSE_BYTES
        return value
