"""THE words for a discovery signal: what was seen, never a probe's own id.

Every evidence record carries its line (``Evidence.to_dict``'s ``text``, from
``evidence_text``), which the Discovery card and the device audit's network
check draw as it is sent; the audit's report says the same (``signal_text``).
The IDE words no signal itself. A manufacturer a driver's probe supplied
names that driver by the name put on the record as the device is identified
(``supplied_by_name``, ``DriverNames.name_suppliers``).
``tests/fixtures/signal_text_cases.json`` holds the lines and
``tests/test_audit_signal_text.py`` runs them; its banner cases also hold
``clean_banner`` to the IDE's ``cleanBannerText``, which the Discovery card's
replies are drawn with.

A record is said from its ``data``; one without (or of a kind not listed) is
said from its ``source`` (``mdns:_acme._tcp``, ``probe:custom_acme_tcp``).
"""

from __future__ import annotations

from typing import Any, Callable

from openavc.audit.report_text import hex_pairs

# A manufacturer the driver's own probe supplies when it matches
# (``extract_manufacturer``): the device did not say it.
DRIVER_NAMED = "by the driver when its probe matched"

_SIGNAL_PREFIXES = {
    "mdns": "mDNS announcement on {}",
    "ssdp": "SSDP announcement for {}",
    "ws_discovery": "WS-Discovery answer for {}",
    "oui": "MAC address prefix {} seen",
    "snmp_pen": "SNMP enterprise number {}",
    "hostname": "Hostname {} observed",
    "open_port": "Port {} is open",
}

_CHECK_ANSWERED = {
    "probe": "A TCP identification check answered",
    "broadcast": "A UDP identification check answered",
}

# Where a manufacturer string was read, by the probe that read it (with its
# port) and then by the kind of evidence it came in.
_PORT_WHERE = {
    "greeting": "in the greeting on port {}",
    "http_server": "by the web server on port {}",
}
_KIND_WHERE = {
    "ssdp": "in the SSDP description",
    "mdns": "in an mDNS announcement",
    "amx_ddp": "in the AMX DDP beacon",
    "ws_discovery": "in the WS-Discovery answer",
}


def signal_text(sig: dict[str, Any]) -> str:
    """A verdict's signal (its record's ``source``, its ``data`` under
    ``evidence``) as an evidence line says it."""
    return evidence_text(
        str(sig.get("source") or ""), (sig.get("evidence") or {}).get("data") or {},
    )


def evidence_text(source: str, data: Any) -> str:
    """The line an evidence record with this ``source`` and ``data`` carries.
    Any ``data`` reads, a reply that is not a mapping included: the line is
    worded each time a record is sent, and a record built from what a
    driver's discovery companion passed holds whatever it held."""
    if not isinstance(data, dict):
        return _from_source(source)
    kind = data.get("kind")
    say = _BY_KIND.get(kind) if isinstance(kind, str) else None
    if say is not None:
        return say(data)
    return _from_source(source)


def _from_source(source: str) -> str:
    prefix, _, rest = source.partition(":")
    if prefix in _SIGNAL_PREFIXES and rest:
        return _SIGNAL_PREFIXES[prefix].format(rest)
    return _CHECK_ANSWERED.get(prefix) or source or "A signal"


def _on_port(data: dict[str, Any]) -> str:
    port = data.get("port")
    return f" on port {port}" if isinstance(port, int) else ""


def _mdns(data: dict[str, Any]) -> str:
    return f"mDNS announcement on {data.get('source_id') or 'an unknown service'}"


def _ssdp(data: dict[str, Any]) -> str:
    return f"SSDP announcement for {data.get('source_id') or 'an unknown device type'}"


def _ws_discovery(data: dict[str, Any]) -> str:
    return f"WS-Discovery answer for {data.get('source_id') or 'an unknown type'}"


def _amx_ddp(data: dict[str, Any]) -> str:
    named = " ".join(str(v) for v in (data.get("make"), data.get("model")) if v)
    return f"AMX DDP beacon: {named}" if named else "AMX DDP beacon"


def _broadcast(data: dict[str, Any]) -> str:
    pattern = data.get("matched_pattern")
    return f"UDP probe{_on_port(data)} matched" + (f" {pattern}" if pattern else "")


def _probe(data: dict[str, Any]) -> str:
    """A TCP probe's reply when it reads as text, else the pattern it
    matched, else its bytes, else only that it answered."""
    on = _on_port(data)
    response = data.get("response")
    response = response if isinstance(response, dict) else {}
    text = _banner(str(response.get("text") or ""))
    if text is not None:
        return f"TCP probe{on} returned " + (f"'{text}'" if '"' in text else f'"{text}"')
    if data.get("matched_pattern"):
        return f"TCP probe{on} matched {data['matched_pattern']}"
    if response.get("hex"):
        return f"TCP probe{on} returned hex {hex_pairs(str(response['hex'])[:80])}"
    return f"TCP probe{on} answered"


def _oui(data: dict[str, Any]) -> str:
    value, vendor = data.get("value"), data.get("vendor")
    return (f"MAC address prefix {value} belongs to {vendor}" if vendor
            else f"MAC address prefix {value} seen")


def _hostname(data: dict[str, Any]) -> str:
    value, pattern = data.get("value"), data.get("matched_pattern")
    return (f"Hostname pattern {pattern} matched {value}" if pattern
            else f"Hostname {value} observed")


def _snmp_pen(data: dict[str, Any]) -> str:
    return f"SNMP enterprise number {data.get('value')}"


def _vendor_string(data: dict[str, Any]) -> str:
    return f'Manufacturer "{data.get("value")}" named {vendor_where(data)}'


def _open_port(data: dict[str, Any]) -> str:
    return f"Port {data.get('value')} is open"


def _connected(data: dict[str, Any]) -> str:
    """A device in the project whose driver is connected here: the scan left
    that port alone, so this stands in for the probe it skipped."""
    name = data.get("device_name")
    named = name if isinstance(name, str) else "a device"
    return f"In the project as {named}, connected on port {data.get('port')}"


_BY_KIND: dict[Any, Callable[[dict[str, Any]], str]] = {
    "mdns": _mdns,
    "ssdp": _ssdp,
    "amx_ddp": _amx_ddp,
    "ws_discovery": _ws_discovery,
    "broadcast": _broadcast,
    "probe": _probe,
    "oui": _oui,
    "hostname": _hostname,
    "snmp_pen": _snmp_pen,
    "vendor_string": _vendor_string,
    "open_port": _open_port,
    "connected": _connected,
}


def vendor_where(data: dict[str, Any]) -> str:
    """Where a manufacturer string came from. A probe's own id is internal
    and never shown. One a driver's probe supplied names that driver when the
    record carries its name: the line lists every driver the manufacturer
    points at, and only that one's probe matched."""
    if data.get("from_driver"):
        name = data.get("supplied_by_name")
        return f"by the {name} driver when its probe matched" if isinstance(name, str) and name else DRIVER_NAMED
    source = str(data.get("source_probe_id") or "")
    what, _, port = source.partition(":")
    if port and what in _PORT_WHERE:
        return _PORT_WHERE[what].format(port)
    if source == "ssdp_server":
        return "in the SSDP server name"
    return _KIND_WHERE.get(str(data.get("from_kind") or ""), "in a probe reply")


def _banner(raw: str) -> str | None:
    """A reply's readable part, its first 80 characters, when the reply
    reads as text: two readable characters and no more than half as many
    unprintable ones. None when it does not."""
    text, noise = clean_banner(raw)
    readable = len("".join(text.split()))
    if readable >= 2 and noise * 2 <= readable:
        return text[:80]
    return None


def clean_banner(raw: str) -> tuple[str, int]:
    """A reply's readable part and how many unprintable characters sit
    inside it (``cleanBannerText``, the same rule): the preamble before the
    first printable character goes, a run of four unprintable ones ends the
    message, shorter runs read as a space. Tab, CR and LF are neither."""
    start = next((i for i, ch in enumerate(raw) if _printable(ch)), len(raw))
    kept = raw[start:_message_end(raw, start)]
    text = " ".join("".join(ch if _printable(ch) else " " for ch in kept).split())
    noise = sum(1 for ch in kept if not _printable(ch) and ch not in "\t\r\n")
    return text, noise


def _printable(ch: str) -> bool:
    return 0x20 <= ord(ch) <= 0x7E


def _message_end(raw: str, start: int) -> int:
    """Where the first run of four unprintable characters after ``start``
    begins (tab, CR and LF neither count nor break a run), else the end."""
    run_start, run = -1, 0
    for i in range(start, len(raw)):
        ch = raw[i]
        if _printable(ch):
            run_start, run = -1, 0
            continue
        if ch in "\t\r\n":
            continue
        run_start = i if run_start < 0 else run_start
        run += 1
        if run >= 4:
            return run_start
    return len(raw)
