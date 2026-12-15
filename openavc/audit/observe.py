"""What an audit collects while a driver runs: its traffic and its contract faults.

Two sources, both the platform's own, never a second parser:

- **Traffic**, from the device traffic recorder (``core/device_traffic.py``):
  a subscription for the audited device that also takes the raw receive
  chunks, held for the whole driver test, so the recorder's per-device ring
  does not limit the report. The session keeps at most ``TRAFFIC_CAP_BYTES``
  of payload; past that it stops keeping entries and says so, so a device
  that streams meter data cannot fill memory.
- **Contract events**, from the driver's ``contract_observer``
  (``drivers/base.py``): replies no response rule matched, writes to state the
  driver does not declare, values not of their declared type, values that did
  not convert, commands the driver does not have, status for a channel or zone
  not set up on the device, a reply whose channel or zone could not be found
  (``drivers/child_placement.py`` decides which of a reply's children are
  told), response rules that failed while reading a reply. Each one is
  counted; the first ``EVENT_DETAIL_KEPT`` of each kind keep their detail.
  ``CONTRACT_TEXT`` is the one set of words for each kind: the report, the
  wizard (the live view sends it beside the counts) and the Driver Builder's
  live test all read it, and ``contract_sentence`` says one event in them.

What the report keeps is not what a window judges from. The observer
numbers every traffic entry it hears (``heard``, raw chunks included) and
every contract event (``events_heard``), past both caps too, and hands each
one, kept or not, to every window that follows it while open
(:meth:`AuditObserver.follow`; ``audit/command_window.py``'s
:class:`~openavc.audit.command_window.WindowRecord`). An entry's number is its
place in the device's traffic, the one numbering every window marks and
places by; the kept traffic is the first entries heard, so entry ``n`` is
``traffic[n]`` while ``n < len(traffic)``. An event's number is its own:
events are kept per kind, so it is no index into ``events``. Two facts the
caps would hide are kept whole, each bounded by what it names: every channel
and direction heard (:meth:`AuditObserver.heard_on`) and each status value's
latest type mismatch (``mismatches``).

One fault is read from the traffic rather than reported by the driver:
:func:`replies_to_nobody`, a reply that arrived when no request had gone out
for a while. Many devices announce changes unprompted, so this is a hint,
never a verdict: a driver that takes such a message as the answer to its next
request attributes every reply after it to the wrong request. Whether a
window's own message went out (a command that returned success while no byte
left for the device, a declared command the driver's code never handles) is
the window record's (``audit/command_window.py``).

Secrets: the redaction set is snapshotted from the device's registered
credentials while the device exists (removing it forgets them), and the audit
adds the values the person typed. The traffic is masked with no word
boundaries (:func:`audit_traffic_redactor`): a PIN run into a frame
(``CODE1234``) is masked too, in UTF-8, Latin-1 and percent-encoded form.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from openavc.core.device_traffic import (
    TX,
    TrafficEntry,
    TrafficRedactor,
    TrafficSubscription,
    get_traffic_recorder,
    serialize_entry,
)
from openavc.core.device_info import PLATFORM_DEVICE_KEYS
from openavc.core.state_store import is_flat_primitive
from openavc.drivers.child_placement import placement_example
from openavc.drivers.contract_events import CHILD_UNPLACED, CHILD_UNREGISTERED
from openavc.utils.log_redaction import get_secret_registry
from openavc.utils.secret_audience import Exit

# Payload bytes an audit keeps (raw chunks included).
TRAFFIC_CAP_BYTES = 20 * 1024 * 1024
# The shortest secret an audit masks, in the traffic and in the report alike
# (the server log's own floor is higher: ``log_redaction.MIN_SECRET_LEN``).
MIN_SECRET_LENGTH = 3
# Contract events kept in full per kind; beyond it they are only counted.
EVENT_DETAIL_KEPT = 50
# How long after a request a reply still counts as its answer.
REPLY_WINDOW_SECONDS = 2.0

# Each contract event kind, in words (the wizard, its timeline, the report
# and the Driver Builder's live test).
CONTRACT_TEXT = {
    "unmatched_response": "A reply matched none of the driver's rules",
    "undeclared_state": "The driver wrote a status value it does not list",
    "type_mismatch": "A status value is not the type the driver says it is",
    "coercion_failure": "A reply's value could not be converted to the type the driver says it is",
    "unknown_command": "The driver was asked for a command it does not have",
    CHILD_UNREGISTERED: "Status for a channel or zone that is not set up on this device",
    CHILD_UNPLACED: "A reply's status could not be matched to a channel or zone",
    "rule_failed": "A response rule failed while reading a reply",
}


def contract_labels(counts: dict[str, int]) -> dict[str, str]:
    """The words for each contract event kind counted, which the wizard shows
    beside the count: the report's own."""
    return {kind: CONTRACT_TEXT.get(kind, kind) for kind in counts}


# What the device did that the driver is right to skip: a channel or zone it
# named that is not set up on this device (``drivers/child_placement.py``). It
# is told so the audit can show it, and is no fault of the driver's; every
# other kind is.
BEYOND_SETUP: frozenset[str] = frozenset({CHILD_UNREGISTERED})


def beyond_setup(counts: dict[str, int]) -> list[str]:
    """The kinds counted that are the device's, not the driver's: what it
    reported beyond this device's setup (:data:`BEYOND_SETUP`). The wizard
    and the report list them apart from what the driver could not handle,
    and the suggested confidence leaves them out."""
    return [kind for kind in counts if kind in BEYOND_SETUP]


def driver_faults(counts: dict[str, int]) -> int:
    """How many times the driver could not handle something: every kind
    counted but what the device reported beyond this device's setup."""
    return sum(count for kind, count in counts.items() if kind not in BEYOND_SETUP)


def contract_example(detail: Any) -> str:
    """What one contract event is about, in a line: the rule that failed and
    its error, the channel or zone a reply named or why it could not be
    found, the value that did not convert and its declared type, the status
    value of the wrong type and what is wrong with it, else the reply, the
    state, the command or the address."""
    if not isinstance(detail, dict):
        return ""
    if detail.get("rule"):
        return f'"{detail["rule"]}" ({detail.get("error", "")})'
    if "child_type" in detail:
        return placement_example(detail)
    return _value_fault_example(detail) or _what_it_names(detail)


def _value_fault_example(detail: dict[str, Any]) -> str:
    """A value that did not convert, with its declared type, or a status
    value of the wrong type, with what is wrong with it; else ""."""
    if "raw" in detail and "type" in detail:
        return f'"{detail["raw"]}" (declared {detail["type"]})'
    if detail.get("state") and detail.get("problem"):
        return f'{detail["state"]} ({detail["problem"]})'
    return ""


def _what_it_names(detail: dict[str, Any]) -> str:
    """The reply, the state, the command or the address an event names."""
    return str(
        detail.get("text") or detail.get("state")
        or detail.get("command") or detail.get("address") or ""
    )


def contract_sentence(kind: str, detail: Any, *, limit: int | None = None) -> str:
    """One contract event as a sentence: its kind's words and what it is
    about (``contract_example``, cut to ``limit`` characters when given).
    The audit's timeline and the Builder's live test say each event so."""
    example = contract_example(detail)
    if limit is not None:
        example = example[:limit]
    words = CONTRACT_TEXT.get(kind, kind)
    return f"{words}: {example}." if example else f"{words}."

# Channels a reply-to-nobody check reads: request/response byte streams.
# HTTP pairs every response with its request by construction, MQTT is
# publish/subscribe, and the push channels exist to deliver unprompted.
_REQUEST_REPLY_CHANNELS = frozenset({"tcp", "serial", "udp", "osc", "snmp", "ssh"})


def audit_traffic_redactor(secrets: Iterable[str]) -> TrafficRedactor:
    """How an audit masks secrets in traffic: from three characters, and
    wherever they appear, run into other characters or not."""
    return TrafficRedactor(secrets, min_length=MIN_SECRET_LENGTH, bounded=False)


@dataclass
class ContractEvent:
    """One contract fault as the driver reported it."""

    t: float
    kind: str
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"t": self.t, "kind": self.kind, "detail": dict(self.detail)}


class AuditObserver:
    """Collects one audited device's traffic and contract events."""

    def __init__(
        self,
        device_id: str,
        *,
        cap_bytes: int = TRAFFIC_CAP_BYTES,
        on_entry: Callable[[TrafficEntry], None] | None = None,
        on_event: Callable[[ContractEvent], None] | None = None,
    ) -> None:
        self.device_id = device_id
        # The report's copy: the first entries heard, up to the cap.
        self.traffic: list[TrafficEntry] = []
        self.traffic_bytes = 0
        self.truncated_at: float | None = None
        self.dropped_entries = 0
        self.events: list[ContractEvent] = []
        self.event_counts: dict[str, int] = {}
        # Every entry and event heard, kept or not: the next one's number.
        self.heard = 0
        self.events_heard = 0
        # Each (channel, direction) heard, and each status value's latest
        # type mismatch: whole, past the caps.
        self._channels: set[tuple[str, str]] = set()
        self.mismatches: dict[str, str] = {}
        # The open windows (``hear_entry``, ``hear_event``).
        self._followers: list[Any] = []
        self._cap = cap_bytes
        self._on_entry = on_entry
        self._on_event = on_event
        self._subscription: TrafficSubscription | None = None
        self._secrets: set[str] = set()
        # The redactor for the secrets as they stood when it was built.
        self._redactor: tuple[frozenset[str], TrafficRedactor] | None = None

    # -- wiring ---------------------------------------------------------------

    def start(self) -> None:
        """Subscribe to the device's traffic, raw chunks included."""
        if self._subscription is None:
            self._subscription = get_traffic_recorder().subscribe(
                self.device_id, callback=self._on_traffic, chunks=True,
            )

    def stop(self) -> None:
        """Stop collecting (the secrets snapshot is kept for the report)."""
        self.snapshot_secrets()
        if self._subscription is not None:
            get_traffic_recorder().unsubscribe(self._subscription)
            self._subscription = None

    def attach(self, driver: Any) -> None:
        """Make this the driver's contract observer."""
        driver.contract_observer = self._on_contract

    def follow(self, window: Any) -> None:
        """Hand ``window`` every entry and event heard from now on, each with
        its number (``window.hear_entry(n, entry)``,
        ``window.hear_event(n, event)``), until :meth:`unfollow`."""
        if window not in self._followers:
            self._followers.append(window)

    def unfollow(self, window: Any) -> None:
        if window in self._followers:
            self._followers.remove(window)

    # -- collection -----------------------------------------------------------

    def _on_traffic(self, entry: TrafficEntry) -> None:
        number = self.heard
        self.heard += 1
        self._channels.add((entry.channel, entry.direction))
        for window in tuple(self._followers):
            window.hear_entry(number, entry)
        self._keep(entry)

    def _keep(self, entry: TrafficEntry) -> None:
        """The report's copy: every entry until the cap, then none."""
        if self.truncated_at is not None:
            self.dropped_entries += 1
            return
        if self.traffic_bytes + len(entry.data) > self._cap:
            self.truncated_at = entry.t
            self.dropped_entries += 1
            return
        self.traffic.append(entry)
        self.traffic_bytes += len(entry.data)
        if self._on_entry is not None:
            self._on_entry(entry)

    def _on_contract(self, kind: str, detail: dict[str, Any]) -> None:
        number = self.events_heard
        self.events_heard += 1
        event = ContractEvent(t=time.time(), kind=kind, detail=dict(detail))
        if kind == "type_mismatch":
            self.mismatches[str(detail.get("state"))] = str(detail.get("problem", ""))
        for window in tuple(self._followers):
            window.hear_event(number, event)
        count = self.event_counts.get(kind, 0) + 1
        self.event_counts[kind] = count
        if count > EVENT_DETAIL_KEPT:
            return
        self.events.append(event)
        if self._on_event is not None:
            self._on_event(event)

    # -- secrets --------------------------------------------------------------

    def snapshot_secrets(self) -> None:
        """Take the device's registered credentials while it still exists."""
        self._secrets |= get_secret_registry().to_mask(Exit.REPORT, self.device_id)

    def add_secrets(self, values: Iterable[str]) -> None:
        self._secrets |= {v for v in values if isinstance(v, str) and v}

    @property
    def secrets(self) -> set[str]:
        return set(self._secrets)

    def redactor(self) -> TrafficRedactor:
        """The masking for every secret known now, the registry's included:
        one learned since the driver connected (a typed parameter, a value
        the device reported for a secret setting) is masked from then on, in
        the live traffic as in the report. Built again only when the secrets
        changed."""
        self.snapshot_secrets()
        kept = self._redactor
        if kept is None or kept[0] != self._secrets:
            kept = (frozenset(self._secrets), audit_traffic_redactor(self._secrets))
            self._redactor = kept
        return kept[1]

    # -- reading ----------------------------------------------------------------

    def frames(self) -> list[TrafficEntry]:
        """The kept traffic without the raw chunks (what the driver was handed)."""
        return [e for e in self.traffic if not e.chunk]

    def heard_on(self, channel: str, direction: str) -> bool:
        """Was anything heard on ``channel`` in ``direction``, kept or not?"""
        return (channel, direction) in self._channels

    def kept(self, start: int, end: int | None = None) -> list[TrafficEntry]:
        """The kept entries numbered ``start`` up to ``end`` (to the last one
        kept when None): the report's copy of that stretch, empty past the
        cap."""
        return self.traffic[start:end]

    def serialized(self) -> list[dict[str, Any]]:
        redactor = self.redactor()
        return [serialize_entry(e, redactor) for e in self.traffic]


# The keys the platform writes for every device: not status values a driver
# reports, so never something a command changed or a value the device reported.
PLATFORM_KEYS = PLATFORM_DEVICE_KEYS

# What the platform writes for every child beside the driver's own values: its
# label, and the fault pair it carries while its parent is unreachable. A
# child's ``online`` stays the driver's: a roster with ``presence: reported``
# writes it from the device.
CHILD_PLATFORM_KEYS = frozenset({"label", "offline_reason", "offline_detail"})


def recorded(value: Any) -> Any:
    """A value as an audit record keeps it: as is when the state store could
    hold it (a flat primitive), else its repr (a driver's ``send_command`` may
    return anything)."""
    return value if is_flat_primitive(value) else repr(value)


def is_platform_key(key: str) -> bool:
    """Is this state key (the part after ``device.<id>.``) one the platform
    writes rather than a status value the driver reports? A child's key
    (``<type>.<id>.<prop>``) is judged by what the platform writes for a child,
    so a channel's own ``name`` or ``enabled`` is the driver's even though the
    device's are not."""
    if "." not in key:
        return key in PLATFORM_KEYS
    return key.rsplit(".", 1)[-1] in CHILD_PLATFORM_KEYS


def replies_to_nobody(
    entries: Iterable[TrafficEntry],
    *,
    window: float = REPLY_WINDOW_SECONDS,
) -> list[TrafficEntry]:
    """Replies on a request/response channel with no request in the
    ``window`` seconds before them (the first ones before any request
    included: a greeting, a banner, an unprompted status line)."""
    out: list[TrafficEntry] = []
    last_tx: dict[str, float] = {}
    for entry in sorted(entries, key=lambda e: (e.t, e.seq)):
        if entry.chunk or entry.channel not in _REQUEST_REPLY_CHANNELS:
            continue
        if entry.direction == TX:
            last_tx[entry.channel] = entry.t
            continue
        sent = last_tx.get(entry.channel)
        if sent is None or entry.t - sent > window:
            out.append(entry)
    return out
