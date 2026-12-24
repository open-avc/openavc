"""How a driver's ``discovery:`` block reads its probes: a ``tcp_probe`` or
``udp_probe`` (``read_probe``), with its ``then:`` step, and the ``python:``
companion entry (``read_python_probe``). ``discovery_block`` reads the rest of
the block and asks this for those parts; each records its problems on the
block's ``Reader`` (``discovery_reading``) and goes on, so every problem in a
probe is found.

Standard library, the contract's own ``spec``, the discovery shapes
(``discovery_hint``), the reading (``discovery_reading``) and the companion's
naming rule (``driver_file_kind``) only: vendored into the community catalog
with ``discovery_block``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from openavc.drivers.discovery_hint import (
    CustomProbeSpec,
    ExtractRule,
    ProbeFollowUp,
    PythonProbe,
    ResponseMatch,
)
from openavc.drivers.discovery_reading import (
    NOT_READ as _NOT_READ,
    Failed as _Failed,
    Reader as _Reader,
    all_read as _all_read,
    is_count as _is_count,
    is_text as _is_text,
)
from openavc.drivers.driver_file_kind import companion_misnamed
from openavc.drivers.spec import (
    DEFS,
    TCP_PROBE_TIMEOUT_MS,
    TLS_ONLY_PROBE_KEYS,
    UDP_PROBE_TIMEOUT_MS,
)

# The keys a probe and a probe's ``then:`` step may hold: the contract's
# schema for each (spec.DEFS), so the schema, this reader and the Builder
# (types.gen.ts DISCOVERY_BLOCK_KEYS) name the same keys. A key one kind of
# probe does not take (tls on a udp_probe, reply_port on a tcp_probe) is
# refused in its own words, not as unknown.
_KNOWN_PROBE_KEYS = frozenset(DEFS["tcpProbe"]["fields"]) | frozenset(DEFS["udpProbe"]["fields"])
_KNOWN_FOLLOW_UP_KEYS = frozenset(DEFS["tcpProbe"]["fields"]["then"]["fields"])
_KNOWN_PYTHON_KEYS = frozenset({"file", "cross_vendor"})
_MATCHER_KEYS = ("expect", "expect_regex", "expect_hex")
_PYTHON_FORMS = "a path string or a {file, cross_vendor} mapping"


@dataclass
class _Probe:
    """The probe being read: where its messages are placed, its kind, its
    block, and its timeout once read (the ``then:`` step's default)."""

    where: str
    kind: str
    block: dict[str, Any]
    timeout_ms: int | None = None


def _send(r: _Reader, where: str, raw: dict[str, Any]) -> bytes:
    """``send_hex:`` or ``send_ascii:``; empty bytes when neither (a
    connect-only TCP probe)."""
    key = _send_key(r, where, raw)
    if key is None:
        return b""
    value = raw[key]
    if not isinstance(value, str):
        raise r.fail(f"discovery.{where}.{key} must be a string")
    if key == "send_ascii":
        return value.encode("utf-8")
    return r.hex_bytes(f"{where}.send_hex", value)


def _send_key(r: _Reader, where: str, raw: dict[str, Any]) -> str | None:
    """The one send key written, or None for neither."""
    declared = [key for key in ("send_hex", "send_ascii") if raw.get(key) is not None]
    if len(declared) > 1:
        raise r.fail(f"discovery.{where} declares both send_hex and send_ascii; pick one")
    return declared[0] if declared else None


def _declares_a_matcher(raw: dict[str, Any]) -> bool:
    return any(raw.get(key) is not None for key in _MATCHER_KEYS)


def _contains(r: _Reader, at: str, value: Any) -> ResponseMatch:
    return ResponseMatch(contains=r.text(at, value))


def _regex(r: _Reader, at: str, value: Any) -> ResponseMatch:
    source = r.text(at, value)
    return ResponseMatch(regex=r.pattern(at, source), regex_source=source)


def _starts_with(r: _Reader, at: str, value: Any) -> ResponseMatch:
    if not isinstance(value, str):
        raise r.fail(f"discovery.{at} must be a string")
    return ResponseMatch(starts_with=r.hex_bytes(at, value))


# What each matcher key reads its value as.
_MATCHERS = {"expect": _contains, "expect_regex": _regex, "expect_hex": _starts_with}


def _response_match(r: _Reader, where: str, raw: dict[str, Any], *, require_match: bool) -> ResponseMatch:
    """``expect:``, ``expect_regex:`` or ``expect_hex:``: exactly one.

    Mixing them silently AND-matches both, which is almost never the
    author's intent. With ``require_match`` exactly one must be present (a
    UDP probe needs a matcher to filter junk). A TCP probe may declare none
    (a "banner-read" probe for server-speaks-first protocols), but that is
    NOT a pure connect test: the probe runner still requires the device to
    send at least one byte, so a silent open port never matches.
    """
    key = _matcher_key(r, where, raw)
    if key is None:
        if require_match:
            raise r.fail(f"discovery.{where} needs exactly one of expect, expect_regex, expect_hex")
        return ResponseMatch()
    return _MATCHERS[key](r, f"{where}.{key}", raw[key])


def _matcher_key(r: _Reader, where: str, raw: dict[str, Any]) -> str | None:
    """The one matcher key written, or None for none."""
    declared = [key for key in _MATCHER_KEYS if raw.get(key) is not None]
    if len(declared) > 1:
        raise r.fail(
            f"discovery.{where} declares multiple matchers "
            f"({', '.join(declared)}); pick exactly one of expect, "
            "expect_regex, or expect_hex"
        )
    return declared[0] if declared else None


def _extract(r: _Reader, where: str, raw: Any) -> list[ExtractRule]:
    """An ``extract:`` block: each field a literal string (a static value) or
    a ``{regex, group}`` mapping (a capture)."""
    if raw is None:
        return []
    if not isinstance(raw, dict):
        raise r.fail(f"discovery.{where}.extract must be a mapping")
    rules = [r.part(_extract_field, r, where, name, spec) for name, spec in raw.items()]
    if not _all_read(*rules):
        raise _Failed()
    return rules


def _extract_field(r: _Reader, where: str, field_name: Any, spec: Any) -> ExtractRule:
    if not _is_text(field_name):
        raise r.fail(f"discovery.{where}.extract field names must be non-empty strings")
    if isinstance(spec, str):
        return ExtractRule(field_name=field_name, value=spec)
    if not isinstance(spec, dict):
        raise r.fail(
            f"discovery.{where}.extract.{field_name} must be a "
            "literal string or a {regex, group} mapping"
        )
    return _extract_capture(r, f"{where}.extract.{field_name}", field_name, spec)


def _extract_capture(r: _Reader, at: str, field_name: str, spec: dict[str, Any]) -> ExtractRule:
    """A ``{regex, group}`` capture: a pattern that compiles, and a group number."""
    pattern_str = spec.get("regex")
    if not _is_text(pattern_str):
        raise r.fail(f"discovery.{at} mapping requires a non-empty 'regex' string")
    pattern = r.pattern(f"{at}.regex", pattern_str)
    group = spec.get("group", 1)
    if not _is_count(group):
        raise r.fail(f"discovery.{at}.group must be a non-negative integer")
    return ExtractRule(field_name=field_name, regex=pattern, regex_source=pattern_str, group=group)


def _follow_up(r: _Reader, probe: _Probe) -> ProbeFollowUp | None:
    """A probe's optional ``then:`` step:

        then:
          send_hex: "B0 63 00 B0 62 27 B0 60 7F"   # or send_ascii
          expect_silence: true                      # this device must NOT answer
          timeout_ms: 1000                          # optional; how long silence
                                                    # has to hold to count

    ...or, for a second POSITIVE step, ``expect`` / ``expect_regex`` /
    ``expect_hex`` in place of ``expect_silence``.
    """
    raw = probe.block.get("then")
    if raw is None:
        return None
    at = f"{probe.where}.then"
    if probe.kind != "tcp":
        # A follow-up is a second exchange on an established connection. UDP
        # probes are fire-and-forget broadcasts with no connection to reuse.
        raise r.fail(f"discovery.{at} is only valid on a tcp_probe")
    block = r.mapping(at, raw)
    send = r.part(_step_send, r, at, block)
    expect_silence = r.part(r.flag, f"{at}.expect_silence", block.get("expect_silence"))
    match = r.part(_step_expectation, r, at, block, expect_silence)
    timeout_ms = r.part(r.timeout, at, block, probe.timeout_ms or TCP_PROBE_TIMEOUT_MS)
    r.unknown_keys(at, block, _KNOWN_FOLLOW_UP_KEYS)
    if not _all_read(send, match, timeout_ms):
        raise _Failed()
    return ProbeFollowUp(
        send=send, expect_silence=expect_silence, response_match=match, timeout_ms=timeout_ms,
    )


def _step_send(r: _Reader, at: str, block: dict[str, Any]) -> bytes:
    send = _send(r, at, block)
    if not send:
        raise r.fail(
            f"discovery.{at} must declare send_ascii or send_hex "
            "(a follow-up step has to ask something)"
        )
    return send


def _step_expectation(r: _Reader, at: str, block: dict[str, Any], expect_silence: bool | None) -> ResponseMatch:
    """A ``then:`` step expects silence or a match, never both and never neither."""
    if expect_silence is None:
        # The flag did not read, so what the step expects cannot be said.
        raise _Failed()
    problem = _expectation_problem(expect_silence, _declares_a_matcher(block))
    if problem:
        raise r.fail(f"discovery.{at} {problem}")
    return _response_match(r, at, block, require_match=not expect_silence)


def _expectation_problem(expect_silence: bool, has_match: bool) -> str:
    if expect_silence and has_match:
        return (
            "declares both expect_silence and a matcher; a step that "
            "expects no answer cannot also match one"
        )
    if not (expect_silence or has_match):
        return (
            "declares no expectation; add expect_silence: true, "
            "or expect / expect_regex / expect_hex"
        )
    return ""


def read_probe(r: _Reader, kind: str, raw: Any) -> CustomProbeSpec:
    """One ``udp_probe:`` / ``tcp_probe:`` block:

        tcp_probe:
          port: 12345
          tls: false                        # optional (tcp only): TLS-wrap the
                                            # socket before send/read, for an
                                            # HTTPS-only device. Default false.
          send_ascii: "QUERY\\r"            # exactly one of send_ascii, send_hex
          expect: "RESPONSE_PREFIX"         # one of expect, expect_regex, expect_hex
          telnet: false                     # optional (tcp only): refuse every
                                            # Telnet option the device offers,
                                            # for one that holds its banner
                                            # until each is answered.
          cross_vendor: false               # optional, default false
          timeout_ms: 3000                  # optional
          extract_manufacturer: "AcmeCorp"  # optional sugar for extract.manufacturer
          extract:                          # optional metadata extraction
            model: { regex: "model=(.+)", group: 1 }

    A ``udp_probe`` may also declare ``reply_port``: the port the device's
    answer arrives on when it is not the port the probe was sent from (a
    device that answers by broadcast to a fixed port).

    Banner-read TCP probes may omit ``send_*`` and ``expect*`` entirely —
    the device must still speak first (at least one byte is required; a
    silent open port never matches). UDP probes must declare both (no
    responder filter would match every UDP-noisy host).
    """
    where = f"{kind}_probe"
    probe = _Probe(where, kind, r.mapping(where, raw))
    block = probe.block
    port = r.part(r.integer, f"{where}.port", block.get("port"), minimum=1, maximum=65535)
    send = r.part(_send, r, where, block)
    match = _probe_match(r, probe, send)
    wait = TCP_PROBE_TIMEOUT_MS if kind == "tcp" else UDP_PROBE_TIMEOUT_MS
    probe.timeout_ms = r.part(r.timeout, where, block, wait)
    cross_vendor = r.part(r.flag, f"{where}.cross_vendor", block.get("cross_vendor"))
    tls = r.part(_tls, r, probe)
    _needs_tls(r, probe, tls)
    cert_subject = r.part(_cert_subject, r, probe, tls, default=_NOT_READ)
    extract = r.part(_probe_extract, r, probe)
    follow_up = r.part(_follow_up, r, probe, default=_NOT_READ)
    reply_port = r.part(_reply_port, r, probe, default=_NOT_READ)
    telnet = r.part(_telnet, r, probe)
    # Keys the reader does not know, so typos surface.
    r.unknown_keys(where, block, _KNOWN_PROBE_KEYS)
    read_whole = _all_read(port, send, match, probe.timeout_ms, cross_vendor, tls, extract, telnet)
    if not read_whole or _NOT_READ in (cert_subject, follow_up, reply_port):
        raise _Failed()
    pattern, source = cert_subject
    return CustomProbeSpec(
        driver_id=r.driver_id, kind=kind, port=port, send=send, response_match=match,
        timeout_ms=probe.timeout_ms, follow_up=follow_up, cross_vendor=cross_vendor,
        extract=tuple(extract), tls=tls, cert_subject=pattern,
        cert_subject_source=source, reply_port=reply_port, telnet=telnet,
    )


def _probe_match(r: _Reader, probe: _Probe, send: bytes | None) -> ResponseMatch | None:
    """The probe's matcher, after what its send asks of it: a TCP probe that
    sends needs one, and a UDP probe has to send."""
    if send is not None:
        missing = _what_the_send_needs(probe, send)
        if missing:
            r.error(missing)
            return None
    return r.part(_response_match, r, probe.where, probe.block, require_match=probe.kind == "udp")


def _what_the_send_needs(probe: _Probe, send: bytes) -> str:
    if probe.kind == "udp":
        if send:
            return ""
        return (
            f"discovery.{probe.where} must declare send_ascii or send_hex "
            "(UDP probes need a query payload)"
        )
    if send and not _declares_a_matcher(probe.block):
        # A TCP probe that sends bytes but declares no matcher would emit
        # evidence for any responding host, which is too noisy to be useful.
        return (
            f"discovery.{probe.where} sends bytes but declares no "
            "matcher; add expect, expect_regex, or expect_hex"
        )
    return ""


def _tls(r: _Reader, probe: _Probe) -> bool:
    tls = r.flag(f"{probe.where}.tls", probe.block.get("tls"))
    if tls and probe.kind != "tcp":
        # TLS over UDP would be DTLS, which the probe runner doesn't speak.
        raise r.fail(f"discovery.{probe.where}.tls is only valid on a tcp_probe")
    return tls


def _telnet(r: _Reader, probe: _Probe) -> bool:
    telnet = r.flag(f"{probe.where}.telnet", probe.block.get("telnet"))
    if telnet and probe.kind != "tcp":
        # A UDP probe has no session for a Telnet server to negotiate.
        raise r.fail(f"discovery.{probe.where}.telnet is only valid on a tcp_probe")
    return telnet


def _needs_tls(r: _Reader, probe: _Probe, tls: bool | None) -> None:
    """Each key only TLS reads (spec.TLS_ONLY_PROBE_KEYS) on a probe whose tls is false."""
    for key in TLS_ONLY_PROBE_KEYS if tls is False else ():
        if probe.block.get(key) is not None:
            r.error(f"discovery.{probe.where}.{key} requires tls: true "
                    "(the certificate is only read on a TLS probe)")


def _cert_subject(r: _Reader, probe: _Probe, tls: bool | None) -> tuple[re.Pattern | None, str]:
    raw = probe.block.get("cert_subject")
    if raw is None:
        return None, ""
    if not tls:
        # Refused by _needs_tls, or the tls flag did not read, so whether
        # this needs it cannot be said.
        raise _Failed()
    source = r.text(f"{probe.where}.cert_subject", raw)
    return r.pattern(f"{probe.where}.cert_subject", source), source


def _probe_extract(r: _Reader, probe: _Probe) -> list[ExtractRule]:
    """``extract:``, with ``extract_manufacturer: "AcmeCorp"`` as sugar for the
    reserved ``manufacturer`` key."""
    extract = r.part(_extract, r, probe.where, probe.block.get("extract"))
    sugar = r.part(_extract_manufacturer, r, probe, extract, default=_NOT_READ)
    if extract is None or sugar is _NOT_READ:
        raise _Failed()
    return extract + ([sugar] if sugar else [])


def _extract_manufacturer(r: _Reader, probe: _Probe, extract: list[ExtractRule] | None) -> ExtractRule | None:
    mfg = probe.block.get("extract_manufacturer")
    if mfg is None:
        return None
    if not _is_text(mfg):
        raise r.fail(f"discovery.{probe.where}.extract_manufacturer must be a non-empty string")
    if _extracts_manufacturer(extract):
        raise r.fail(
            f"discovery.{probe.where}.extract_manufacturer collides "
            "with extract.manufacturer; pick one"
        )
    return ExtractRule(field_name="manufacturer", value=mfg)


def _extracts_manufacturer(extract: list[ExtractRule] | None) -> bool:
    return any(rule.field_name == "manufacturer" for rule in extract or ())


def _reply_port(r: _Reader, probe: _Probe) -> int | None:
    raw = probe.block.get("reply_port")
    if raw is None:
        return None
    if probe.kind != "udp":
        # A TCP answer comes back on the connection the probe opened.
        raise r.fail(
            f"discovery.{probe.where}.reply_port is only valid on a "
            "udp_probe (a tcp_probe's answer comes back on its own connection)"
        )
    return r.integer(f"{probe.where}.reply_port", raw, minimum=1, maximum=65535)


def read_python_probe(r: _Reader, raw: Any) -> PythonProbe:
    """``python:``: a bare path string or a ``{file, cross_vendor}`` mapping.
    The path is kept as written; the runtime resolves it relative to the
    driver file. A name the scan never runs is the author's doors' to refuse
    (``companion_misnamed``)."""
    if isinstance(raw, str):
        if not raw:
            raise r.fail("discovery.python path must be a non-empty string")
        return _python_probe(r, raw, False)
    block = r.form("python", raw, _PYTHON_FORMS)
    file_path = r.part(r.text, "python.file", block.get("file"))
    cross_vendor = r.part(r.flag, "python.cross_vendor", block.get("cross_vendor"))
    r.unknown_keys("python", block, _KNOWN_PYTHON_KEYS)
    if not _all_read(file_path, cross_vendor):
        raise _Failed()
    return _python_probe(r, file_path, cross_vendor)


def _python_probe(r: _Reader, file_path: str, cross_vendor: bool) -> PythonProbe:
    misnamed = companion_misnamed(file_path, r.driver_id)
    if misnamed:
        r.authored(misnamed)
    return PythonProbe(driver_id=r.driver_id, file_path=file_path, cross_vendor=cross_vendor)
