"""THE reader of a driver's ``discovery:`` block: what it declares, and every
problem in it.

``read_discovery_block`` reads one driver's block (a YAML definition, or a
Python driver's ``DRIVER_INFO``) into a ``DiscoveryHint`` (``discovery_hint``),
the fingerprints and hints the discovery engine matches devices with, and collects what is wrong
with it on the way instead of stopping at the first problem. Every door that
judges a block asks it: the definition walk (``avcdriver_semantic``), a Python
driver's verdict (``python_info``), the runtime parser
(``discovery/hints.py`` ``parse_driver_discovery``, which raises the first
error), and the community catalog's build, which runs a vendored copy.

What it finds comes in three kinds:

* ``errors``: a block no door accepts. The runtime parser has always raised on
  these, so a YAML driver carrying one is refused wherever it is loaded.
* ``authored``: what the author's doors refuse and a loading door reports
  (a ``requires`` that is no version, an empty mDNS or SSDP string, a key an
  mDNS, SSDP, AMX or WS-Discovery entry does not read, a WS-Discovery type
  written with a prefix, a hostname pattern that does not compile). The
  runtime reads past each of these as it always has, leaving a prefixed
  WS-Discovery type's entry out.
* ``warnings``: an OUI entry that names no prefix (left out), and a declared
  block with nothing in it to match on. Never a refusal.

An optional key inside a probe, a ``then:`` step or an entry written with a
null value reads as not declared (a null ``timeout_ms`` is its default). A null
``tcp_probe``, ``udp_probe``, ``python``, ``snmp_pen`` or ``model_pattern`` is
refused, as it always has been.

The warnings reach the server log (``discovery/hints.py``) and the catalog's
build; the definition walk does not carry them.

``platform_version`` is the release doing the reading. A block whose
``requires:`` names a newer one is written for a parser this one predates, so
it is not read (``skipped``); one whose ``requires:`` is no version at all is
reported and not read either. With no ``platform_version`` (the catalog, which
judges with the newest parser) every block is read.

Which release a block's ``requires:`` should name is ``discovery_release``'s
(the driver file writes it where the block needs more than the driver's floor,
and the catalog's index for every block; this reader honors it).

How a part is read and its problem recorded is ``discovery_reading``'s; a
probe's reading (``tcp_probe``, ``udp_probe``, their ``then:`` step,
``python:``) is ``discovery_probes``'.

Standard library, the contract's own ``spec``, the reading
(``discovery_reading``, ``discovery_probes``), the transport rule (``transport_choice``) and the
version rule (``utils/version_rule.py``) only: the catalog runs this in a job
with no ``openavc`` package installed.
"""

from __future__ import annotations

import re
from typing import Any

from openavc.drivers.discovery_hint import (
    AmxDdpFingerprint,
    DiscoveryHint,
    MdnsFingerprint,
    SsdpFingerprint,
    WsDiscoveryFingerprint,
    normalize_oui_prefix,
)
from openavc.drivers.discovery_probes import read_probe, read_python_probe
from openavc.drivers.discovery_reading import (
    DiscoveryRead,
    Failed as _Failed,
    Reader as _Reader,
    all_read as _all_read,
    as_list as _as_list,
    is_int as _is_int,
    is_text as _is_text,
)
from openavc.drivers.spec import (
    DEFS,
    DISALLOWED_OPEN_PORTS as _DISALLOWED_OPEN_PORTS,
    GENERIC_ID_PREFIXES,
)
from openavc.drivers.transport_choice import declared_transport
from openavc.utils.version_rule import read_version

# Ports too generic to use as a hint: every web / admin / SSH device on the
# network would match. AV-specific ports (1710, 4352, ...) are fine. The list
# lives in the driver contract (spec), so the published schema and the Builder
# refuse the same ports this reader does.
DISALLOWED_OPEN_PORTS: frozenset[int] = frozenset(_DISALLOWED_OPEN_PORTS)

# The keys the block may hold: the contract's schema (spec.DEFS), so the
# schema, this reader and the Builder (types.gen.ts DISCOVERY_BLOCK_KEYS) name
# the same keys. A probe's are ``discovery_probes``'.
KNOWN_DISCOVERY_KEYS: frozenset[str] = frozenset(DEFS["discoveryBlock"]["fields"])
_SSDP_FILTER_KEYS = ("model", "manufacturer", "friendly_name")
_KNOWN_MDNS_KEYS = frozenset({"service", "txt", "cross_vendor", "instance_pattern"})
_KNOWN_SSDP_KEYS = frozenset({"device_type", "cross_vendor", *_SSDP_FILTER_KEYS})
_KNOWN_AMX_DDP_KEYS = frozenset({"make", "model_pattern", "cross_vendor"})
# The scope categories a WS-Discovery entry may filter on.
WS_DISCOVERY_FILTER_KEYS = ("manufacturer", "hardware", "name")
_KNOWN_WS_DISCOVERY_KEYS = frozenset(
    {"type", "namespace", "cross_vendor", *WS_DISCOVERY_FILTER_KEYS}
)

NO_SIGNAL_WARNING = (
    "discovery block declares no fingerprints or hints; "
    "this driver will never participate in matching."
)


# A ``requires:`` that names no version: reported, and the block not read.
_NO_VERSION = object()

_MDNS_FORMS = "a service-type string or a {service, txt, instance_pattern, cross_vendor} mapping"
_SSDP_FORMS = (
    "a device-type string or a {device_type, model, manufacturer, friendly_name, "
    "cross_vendor} mapping"
)


def _service(service: str) -> str:
    s = service.strip()
    if not s.endswith("."):
        s = s + "."
    return s.lower()


# --- Fingerprint entries ----------------------------------------------------


def _mdns_entry(r: _Reader, raw: Any) -> MdnsFingerprint:
    """A bare service-type string or a ``{service, txt, instance_pattern,
    cross_vendor}`` mapping."""
    if isinstance(raw, str):
        if not raw:
            r.authored("discovery.mdns service must be a non-empty string")
        return MdnsFingerprint(service=_service(raw))
    mapping = r.form("mdns entry", raw, _MDNS_FORMS)
    r.entry_keys("mdns", mapping, _KNOWN_MDNS_KEYS)
    service = r.part(r.text, "mdns.service", mapping.get("service"))
    txt = r.part(_txt, r, mapping.get("txt"))
    cross_vendor = r.part(r.flag, "mdns.cross_vendor", mapping.get("cross_vendor"))
    instance_pattern = r.part(_instance_pattern, r, mapping, default=_NOT_READ)
    if not _all_read(service, txt, cross_vendor) or instance_pattern is _NOT_READ:
        raise _Failed()
    return MdnsFingerprint(
        service=_service(service), txt=txt, cross_vendor=cross_vendor,
        instance_pattern=instance_pattern,
    )


# An optional value that failed to read, where None means "not written".
_NOT_READ = object()


def _instance_pattern(r: _Reader, mapping: dict[str, Any]) -> str | None:
    """The regex an entry scopes its service by, searched in the instance's
    name without regard to case; None when the entry names none."""
    if "instance_pattern" not in mapping:
        return None
    source = r.text("mdns.instance_pattern", mapping["instance_pattern"])
    try:
        re.compile(source, re.IGNORECASE)
    except re.error as exc:
        raise r.fail(f"discovery.mdns.instance_pattern failed to compile: {exc}") from exc
    return source


def _txt(r: _Reader, raw: Any) -> tuple[tuple[str, str], ...]:
    """The TXT pairs an mDNS entry requires, keys lower-cased."""
    txt = raw or {}
    if not isinstance(txt, dict):
        raise r.fail("discovery.mdns.txt must be a mapping")
    return tuple(sorted((str(k).lower(), str(v)) for k, v in txt.items()))


def _ssdp_entry(r: _Reader, raw: Any) -> SsdpFingerprint:
    """A bare device-type string or a mapping.

    The mapping form takes ``device_type`` plus optional ``model`` /
    ``manufacturer`` / ``friendly_name`` filters matched exactly
    (case-insensitive) against the responder's UPnP device description,
    and ``cross_vendor``.
    """
    if isinstance(raw, str):
        if not raw:
            r.authored("discovery.ssdp device_type must be a non-empty string")
        return SsdpFingerprint(device_type=raw)
    mapping = r.form("ssdp entry", raw, _SSDP_FORMS)
    r.entry_keys("ssdp", mapping, _KNOWN_SSDP_KEYS)
    device_type = r.part(r.text, "ssdp.device_type", mapping.get("device_type"))
    filters = r.part(_filters, r, "ssdp", mapping, _SSDP_FILTER_KEYS)
    cross_vendor = r.part(r.flag, "ssdp.cross_vendor", mapping.get("cross_vendor"))
    if not _all_read(device_type, filters, cross_vendor):
        raise _Failed()
    return SsdpFingerprint(device_type=device_type, fields=filters, cross_vendor=cross_vendor)


def _filters(
    r: _Reader, at: str, mapping: dict[str, Any], keys: tuple[str, ...],
) -> tuple[tuple[str, str], ...]:
    """The filters an entry at ``at`` writes, of ``keys``, sorted by key."""
    written = [key for key in keys if mapping.get(key) is not None]
    values = [r.part(r.text, f"{at}.{key}", mapping[key]) for key in written]
    if not _all_read(*values):
        raise _Failed()
    return tuple(sorted(zip(written, values)))


def _amx_ddp_entry(r: _Reader, raw: Any) -> AmxDdpFingerprint:
    """A ``{make, model_pattern, cross_vendor}`` mapping."""
    mapping = r.mapping("amx_ddp entry", raw)
    r.entry_keys("amx_ddp", mapping, _KNOWN_AMX_DDP_KEYS)
    make = r.part(r.text, "amx_ddp.make", mapping.get("make"))
    model_pattern = r.part(_model_pattern, r, mapping)
    cross_vendor = r.part(r.flag, "amx_ddp.cross_vendor", mapping.get("cross_vendor"))
    if not _all_read(make, model_pattern, cross_vendor):
        raise _Failed()
    return AmxDdpFingerprint(make=make, model_pattern=model_pattern, cross_vendor=cross_vendor)


def _ws_discovery_entry(r: _Reader, raw: Any) -> WsDiscoveryFingerprint:
    """A ``{type, namespace, manufacturer, hardware, name, cross_vendor}``
    mapping. ``type`` is a local name: a prefixed one (``dn:Camera``) is
    refused where it is written and left out where it is loaded, since a
    device's answer is matched on the local name and could never match it."""
    mapping = r.mapping("ws_discovery entry", raw)
    r.entry_keys("ws_discovery", mapping, _KNOWN_WS_DISCOVERY_KEYS)
    type_name = r.part(_ws_type, r, mapping.get("type"))
    namespace = r.part(r.text, "ws_discovery.namespace", mapping.get("namespace"))
    filters = r.part(_filters, r, "ws_discovery", mapping, WS_DISCOVERY_FILTER_KEYS)
    cross_vendor = r.part(r.flag, "ws_discovery.cross_vendor", mapping.get("cross_vendor"))
    if not _all_read(type_name, namespace, filters, cross_vendor):
        raise _Failed()
    return WsDiscoveryFingerprint(
        type=type_name, namespace=namespace, fields=filters, cross_vendor=cross_vendor,
    )


def _ws_type(r: _Reader, raw: Any) -> str:
    type_name = r.text("ws_discovery.type", raw)
    if ":" in type_name:
        local = type_name.rsplit(":", 1)[1]
        r.authored(
            "discovery.ws_discovery.type must be the type's local name, without a "
            f"prefix: write {local} (got {type_name!r})"
        )
        raise _Failed()
    return type_name


def _model_pattern(r: _Reader, mapping: dict[str, Any]) -> str:
    pattern = mapping.get("model_pattern", "*")
    if not isinstance(pattern, str):
        raise r.fail("discovery.amx_ddp.model_pattern must be a string")
    return pattern


# --- Hints ------------------------------------------------------------------


def _hint_list(r: _Reader, discovery: dict[str, Any], key: str) -> list[Any]:
    entries = discovery.get(key) or []
    if not isinstance(entries, list):
        raise r.fail(f"discovery.{key} must be a list")
    return entries


def _oui(r: _Reader, discovery: dict[str, Any]) -> list[str]:
    prefixes = []
    for prefix in _hint_list(r, discovery, "oui"):
        if not _is_text(prefix):
            r.error("discovery.oui entries must be non-empty strings")
        elif normalize_oui_prefix(prefix) is None:
            # An entry that can't yield at least 3 octets of hex would register
            # a key no observed MAC ever resolves to: it is left out, and said.
            r.read.warnings.append(
                f"discovery.oui entry {prefix!r} is not a valid OUI prefix "
                "(it needs at least 3 octets of hex, e.g. 00:11:22), so it is left out"
            )
        else:
            prefixes.append(prefix)
    return prefixes


def _hostnames(r: _Reader, discovery: dict[str, Any]) -> list[str]:
    patterns = []
    for pattern in _hint_list(r, discovery, "hostname"):
        if not _is_text(pattern):
            r.error("discovery.hostname entries must be non-empty strings")
            continue
        # The scan matches a host name case-insensitively; a pattern that does
        # not compile is dropped from the index when the scan builds it.
        try:
            re.compile(pattern, re.IGNORECASE)
        except re.error as exc:
            r.authored(f"discovery.hostname entry {pattern!r} failed to compile: {exc}")
        patterns.append(pattern)
    return patterns


def _port_problem(port: Any) -> str:
    """What is wrong with one ``port_open`` entry, or ""."""
    if not _is_int(port):
        return f"discovery.port_open entries must be integers, got {port!r}"
    if port < 1 or port > 65535:
        return f"discovery.port_open entry {port} out of range [1, 65535]"
    if port in DISALLOWED_OPEN_PORTS:
        return (
            f"discovery.port_open entry {port} is too generic: "
            f"it would match every web/SSH device. Disallowed: {sorted(DISALLOWED_OPEN_PORTS)}"
        )
    return ""


def _open_ports(r: _Reader, discovery: dict[str, Any]) -> list[int]:
    ports = []
    for port in _hint_list(r, discovery, "port_open"):
        problem = _port_problem(port)
        if problem:
            r.error(problem)
        else:
            ports.append(port)
    return ports


def _aliases(r: _Reader, discovery: dict[str, Any]) -> list[str]:
    aliases: list[str] = []
    for alias in _hint_list(r, discovery, "manufacturer_alias"):
        normalized = _alias(r, alias)
        if normalized and normalized not in aliases:
            aliases.append(normalized)
    return aliases


def _alias(r: _Reader, alias: Any) -> str:
    """One manufacturer alias as the matcher compares it; "" for one that is
    refused (said)."""
    if not isinstance(alias, str):
        r.error(f"discovery.manufacturer_alias entries must be strings, got {alias!r}")
        return ""
    normalized = alias.strip().lower()
    if not normalized:
        r.error("discovery.manufacturer_alias entries must be non-empty")
    return normalized


# --- One driver's block -----------------------------------------------------


def read_discovery_block(
    driver_info: dict[str, Any], *, platform_version: str | None = None,
) -> DiscoveryRead:
    """Read one driver's ``discovery:`` block: what it declares and every
    problem in it (the module docstring has the three kinds).

    A template (an id starting ``generic_``) takes no part in discovery and
    is not read. A driver that declares no block reads as a hint with nothing
    in it and nothing to say: not being discoverable is the normal state for
    a serial device, a software endpoint, or anything an integrator builds in
    the Driver Builder without hints. The id is not judged here (the
    definition walk owns that); the runtime parser refuses a driver with none.
    """
    reader = _Reader(str(driver_info.get("id") or "").strip())
    discovery = _block_to_read(reader, driver_info, platform_version)
    if discovery is not None:
        reader.read.hint = _read_block(reader, driver_info, discovery)
    return reader.read


def discovery_refusals(driver_info: dict[str, Any]) -> list[str]:
    """Everything the author's doors refuse in a block (``errors``, then
    ``authored``), every block read whatever its ``requires:``: a Python
    driver's verdict, which never refuses a driver where it loads."""
    read = read_discovery_block(driver_info)
    return read.errors + read.authored


def _block_to_read(r: _Reader, driver_info: dict[str, Any], platform_version: str | None) -> dict[str, Any] | None:
    """The block, or None when it is not read: a template's, one that is not
    a mapping (said), or one this release does not read (``skipped``)."""
    if r.driver_id.startswith(GENERIC_ID_PREFIXES):
        return None
    discovery = driver_info.get("discovery") or {}
    if not isinstance(discovery, dict):
        r.error(f"'discovery' must be a mapping, got {type(discovery).__name__}")
        return None
    if _not_read_here(r, discovery.get("requires"), platform_version):
        r.read.skipped = True
        return None
    return discovery


def _read_block(r: _Reader, driver_info: dict[str, Any], discovery: dict[str, Any]) -> DiscoveryHint:
    unknown = set(discovery.keys()) - KNOWN_DISCOVERY_KEYS
    if unknown:
        r.error(
            f"discovery has unknown keys: {sorted(unknown)}. "
            f"Known keys: {sorted(KNOWN_DISCOVERY_KEYS)}"
        )
    hint = DiscoveryHint(
        driver_id=r.driver_id,
        driver_name=str(driver_info.get("name") or r.driver_id),
        manufacturer=str(driver_info.get("manufacturer") or ""),
        category=str(driver_info.get("category") or ""),
        transport=declared_transport(driver_info),
    )
    _read_fingerprints(r, discovery, hint)
    _read_hints(r, discovery, hint)
    if _declares_nothing(r, driver_info, hint):
        r.read.warnings.append(NO_SIGNAL_WARNING)
    return hint


def _declares_nothing(r: _Reader, driver_info: dict[str, Any], hint: DiscoveryHint) -> bool:
    """Only a declared block can "declare no fingerprints": without one the
    sentence would not even be true, and the driver never asked to match. A
    block with an error declares something, wrongly, and says so already."""
    if r.read.errors or "discovery" not in driver_info:
        return False
    return not hint.has_any_signal()


def _not_read_here(r: _Reader, requires: Any, platform_version: str | None) -> bool:
    """Whether ``requires:`` keeps this release from reading the block.

    A block that gates a future feature reads as "needs a newer platform", not
    as a structural error about the feature's (unknown) key, so this is asked
    before anything else in it. Both versions are read by the version rule
    (``utils/version_rule.py``), so a release candidate is older than its
    release and its frozen build's spelling (``0.40.0rc2``) is read; a running
    version the rule cannot read reads no gated block.
    """
    required = r.part(_required_version, r, requires)
    if required is None or platform_version is None:
        return False
    running = read_version(platform_version)
    return required is _NO_VERSION or running is None or required > running


def _required_version(r: _Reader, requires: Any) -> Any:
    """The version ``requires:`` names, None for none, ``_NO_VERSION`` for one
    that is no version (said)."""
    if requires is None:
        return None
    if not isinstance(requires, str) or not requires.strip():
        raise r.fail("discovery.requires must be a version string")
    required = read_version(requires)
    if required is None:
        r.authored(f'discovery.requires must be a version string like "0.23.0", got {requires!r}')
        return _NO_VERSION
    return required


def _read_fingerprints(r: _Reader, discovery: dict[str, Any], hint: DiscoveryHint) -> None:
    hint.mdns = _entries(r, discovery, "mdns", _mdns_entry)
    hint.ssdp = _entries(r, discovery, "ssdp", _ssdp_entry)
    hint.amx_ddp = _entries(r, discovery, "amx_ddp", _amx_ddp_entry)
    hint.ws_discovery = _entries(r, discovery, "ws_discovery", _ws_discovery_entry)
    _read_probes(r, discovery, hint)


def _entries(r: _Reader, discovery: dict[str, Any], key: str, entry_reader) -> list[Any]:
    """Each entry of one fingerprint key that reads."""
    read = (r.part(entry_reader, r, entry) for entry in _as_list(discovery.get(key)))
    return [fingerprint for fingerprint in read if fingerprint is not None]


def _read_probes(r: _Reader, discovery: dict[str, Any], hint: DiscoveryHint) -> None:
    if "tcp_probe" in discovery:
        hint.tcp_probe = r.part(read_probe, r, "tcp", discovery["tcp_probe"])
    if "udp_probe" in discovery:
        hint.udp_probe = r.part(read_probe, r, "udp", discovery["udp_probe"])
    if "python" in discovery:
        hint.python_probe = r.part(read_python_probe, r, discovery["python"])


def _read_hints(r: _Reader, discovery: dict[str, Any], hint: DiscoveryHint) -> None:
    if "snmp_pen" in discovery:
        hint.snmp_pen = r.part(r.integer, "snmp_pen", discovery["snmp_pen"], minimum=1)
    hint.oui = r.part(_oui, r, discovery, default=[])
    hint.hostname = r.part(_hostnames, r, discovery, default=[])
    hint.port_open = r.part(_open_ports, r, discovery, default=[])
    hint.manufacturer_alias = r.part(_aliases, r, discovery, default=[])
