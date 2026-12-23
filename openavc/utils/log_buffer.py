"""
OpenAVC log buffer — captures Python logging output for streaming.

Provides a circular buffer that captures all log records and makes them
available via subscribe/unsubscribe for real-time WebSocket streaming,
plus a get_recent() method for REST access.

Each device's own lines are also kept on their own (DEVICE_LINES_KEPT a
device), so a device page can show what a device said a while ago: with a few
devices polling, the shared ring turns over in about a minute, and a device
page is opened to see why that device went offline, a minute or more after it
said so.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass, asdict
from typing import Any

from openavc.utils.log_redaction import get_secret_registry
from openavc.utils.secret_audience import Exit


@dataclass
class LogEntry:
    """A single captured log entry."""
    timestamp: float
    level: str
    source: str
    category: str  # "system", "device", "script", "macro"
    message: str
    device: str = ""  # device id for device-category entries, "" otherwise

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Drivers, transports, and BaseDriver all prefix their log lines with
# "[<device_id>] " — the one place a device id reliably appears in a record.
_DEVICE_PREFIX = re.compile(r"^\[([^\]\s]+)\]")


def _extract_device(category: str, message: str) -> str:
    if category != "device":
        return ""
    m = _DEVICE_PREFIX.match(message)
    return m.group(1) if m else ""


#: Lines kept for each device on its own, beside the shared ring.
DEVICE_LINES_KEPT = 100
#: Devices whose lines are kept; the one heard from least recently goes first.
DEVICES_KEPT = 256


def _names_device(entry: LogEntry, device_id: str, mention: re.Pattern[str]) -> bool:
    """A line about ``device_id`` (lower case): its own, or a platform line that
    names it as a whole word. The rule of the System Log's Device filter
    (``deviceFilterPredicate``, views/logViewHelpers.ts), so a device page
    shows the same lines from the server as from the live stream."""
    return entry.device.lower() == device_id or (
        entry.source.startswith("openavc") and mention.search(entry.message) is not None
    )


#: The module namespace a loaded user script is given (``ScriptEngine._load_script``
#: builds ``<this>.<script_id>``). It lives here, in a leaf, because the two things
#: that must agree on it are the script engine and the categoriser below, and
#: importing script_api from here would close the loop logger -> log_buffer ->
#: script_api -> logger.
#:
#: It is deliberately NOT ``openavc.*``. That was the old spelling, back when
#: ``openavc`` was a name conjured at runtime rather than the shipped package;
#: keeping it would park user code inside the platform package and, worse, make
#: every platform log line below indistinguishable from a script's.
USER_SCRIPT_NAMESPACE = "openavc_user_scripts"


#: What an installed ``.py`` driver is imported under: this and its file's name
#: (drivers/python_modules.py), so what a driver that calls
#: ``get_logger(__name__)`` logs under. Here for the reason above.
PYTHON_DRIVER_PREFIX = "openavc_driver_"

_DEVICE_SOURCES = (
    "openavc.drivers",
    PYTHON_DRIVER_PREFIX,
    "openavc.core.device_manager",
    "openavc.transport",
    "openavc.simulator",
)


def is_device_source(name: str) -> bool:
    """Whether a logger's lines are a device's own: its driver's, its
    connection's (what it sent and received), the device manager's and a
    simulated device's (which commands it was sent that it did not know). THE
    rule, for the log's Device category and for what the log file may hold
    (utils/logger.py)."""
    # error_messages: a failed device command, worded for the reader; the raw
    # text is logged there under the device's id, and the answer points here.
    return name.startswith(_DEVICE_SOURCES) or name == "openavc.api.error_messages"


def _categorize_source(name: str, message: str) -> str:
    """Derive a category from the logger name and message content."""
    if name.startswith("openavc.core.macro_engine"):
        return "macro"
    if is_device_source(name):
        return "device"
    # Order matters: every platform logger now starts with "openavc" too, so the
    # script test has to be the user-script namespace and the script_api module,
    # never the bare package prefix. A script that calls getLogger(__name__)
    # itself lands in the first branch; one that uses the `log` proxy logs
    # through script_api and lands in the second.
    if name.startswith(USER_SCRIPT_NAMESPACE) or name.startswith("openavc.core.script"):
        return "script"
    return "system"


class LogBuffer:
    """Thread-safe circular buffer for log entries with pub/sub support."""

    def __init__(
        self,
        maxlen: int = 500,
        device_maxlen: int = DEVICE_LINES_KEPT,
        max_devices: int = DEVICES_KEPT,
    ):
        self._entries: deque[LogEntry] = deque(maxlen=maxlen)
        self._subscribers: dict[str, asyncio.Queue[LogEntry]] = {}
        # Each device's own lines (entry.device), keyed lower case. Lines come
        # from any thread that logs, so the map has a lock; the deques are
        # appended under it too.
        self._device_entries: OrderedDict[str, deque[LogEntry]] = OrderedDict()
        self._device_maxlen = device_maxlen
        self._max_devices = max_devices
        self._device_lock = threading.Lock()

    def append(self, entry: LogEntry) -> None:
        """Add an entry and push to all subscribers."""
        self._entries.append(entry)
        if entry.device:
            self._keep_for_device(entry)
        for queue in self._subscribers.values():
            try:
                queue.put_nowait(entry)
            except asyncio.QueueFull:
                # Drop oldest if subscriber is slow
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    queue.put_nowait(entry)
                except asyncio.QueueFull:
                    pass

    def subscribe(self) -> tuple[str, asyncio.Queue[LogEntry]]:
        """Create a new subscription. Returns (sub_id, queue)."""
        sub_id = str(uuid.uuid4())
        queue: asyncio.Queue[LogEntry] = asyncio.Queue(maxsize=200)
        self._subscribers[sub_id] = queue
        return sub_id, queue

    def unsubscribe(self, sub_id: str) -> None:
        """Remove a subscription."""
        self._subscribers.pop(sub_id, None)

    def _keep_for_device(self, entry: LogEntry) -> None:
        key = entry.device.lower()
        with self._device_lock:
            lines = self._device_entries.get(key)
            if lines is None:
                lines = deque(maxlen=self._device_maxlen)
                self._device_entries[key] = lines
                while len(self._device_entries) > self._max_devices:
                    self._device_entries.popitem(last=False)
            else:
                self._device_entries.move_to_end(key)
            lines.append(entry)

    def _device_lines(self, device: str) -> list[LogEntry]:
        """This device's own kept lines, with the shared ring's lines that name
        it, oldest first."""
        key = device.lower()
        with self._device_lock:
            own = list(self._device_entries.get(key, ()))
        mention = re.compile(
            rf"(^|[^a-z0-9_-]){re.escape(key)}([^a-z0-9_-]|$)", re.IGNORECASE,
        )
        kept = {id(e) for e in own}
        named = [
            e for e in list(self._entries)
            if id(e) not in kept and _names_device(e, key, mention)
        ]
        return sorted(own + named, key=lambda e: e.timestamp)

    def get_recent(
        self, count: int = 100, category: str = "", device: str = "",
    ) -> list[dict[str, Any]]:
        """Get the ``count`` most recent entries as dicts, optionally
        filtered to one category, or to the lines about one device (its own
        kept lines, which outlast the shared ring, and the platform lines that
        name it).

        The category filter runs over the whole buffer BEFORE the count
        slice — slicing first would return only the matches that happen to
        fall in the newest ``count`` entries (too few, or none, on a busy
        log) instead of the newest ``count`` matching entries.

        A count of 0 (or negative) returns an empty list — the ``[-count:]``
        slice would otherwise turn 0 into the whole buffer and a negative
        count into a wrong window (same trap as StateStore.get_history).
        """
        if count <= 0:
            return []
        entries = self._device_lines(device) if device else list(self._entries)
        if category:
            entries = [e for e in entries if e.category == category]
        if count < len(entries):
            entries = entries[-count:]

        # Redact again on the way out, not only on the way in. A secret the
        # DEVICE issues — a session token from a login — arrives in a frame that
        # the transport logs *before* the driver has seen it and could call
        # redact_in_log(). That one line is already in the buffer by the time the
        # value is known to be a credential, and this is the door that serves it
        # (GET /api/logs/recent, and the Log view's Download). Cheap: at most
        # `count` entries, and a no-op when nothing is registered.
        registry = get_secret_registry()
        if not registry.has_secrets():
            return [e.to_dict() for e in entries]
        out = []
        for entry in entries:
            data = entry.to_dict()
            data["message"] = registry.masked(Exit.LOG, data.get("message", ""))
            out.append(data)
        return out


class BufferHandler(logging.Handler):
    """Logging handler that feeds records into a LogBuffer."""

    def __init__(self, buffer: LogBuffer):
        super().__init__()
        self._buffer = buffer

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = self.format(record) if self.formatter else record.getMessage()
            category = _categorize_source(record.name, message)
            entry = LogEntry(
                timestamp=time.time(),
                level=record.levelname,
                source=record.name,
                category=category,
                message=message,
                device=_extract_device(category, record.getMessage()),
            )
            self._buffer.append(entry)
        except Exception:
            # Catch-all: follows logging.Handler convention — emit() must never propagate
            self.handleError(record)


# Singleton
_log_buffer: LogBuffer | None = None


def get_log_buffer() -> LogBuffer:
    """Get or create the global LogBuffer singleton."""
    global _log_buffer
    if _log_buffer is None:
        _log_buffer = LogBuffer()
    return _log_buffer
