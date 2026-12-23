"""
OpenAVC Cloud — Sequence number tracking and delivery guarantees.

Manages upstream sequence numbering, downstream sequence validation,
the send buffer (for replay after reconnection), and ack processing.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any

from openavc.cloud.protocol import ACK, MESSAGE_PRIORITY, read_as
from openavc.utils.logger import get_logger

log = get_logger(__name__)

# Default max buffer size
DEFAULT_BUFFER_SIZE = 1000


class Sequencer:
    """
    Manages sequence numbers and the send buffer for reliable delivery.

    Upstream (agent → cloud):
    - Assigns monotonically increasing sequence numbers starting at 1.
    - Retains sent messages in a buffer until acknowledged by the server.
    - On buffer overflow, drops lowest-priority messages first.
    - A message dropped before the cloud acknowledged it (an eviction, one
      its sender withdrew, or the whole buffer when a resume is refused) keeps
      its number as a hole
      until an ack passes it. A new session renumbers what is held from 1 in
      its old order with each hole in its place, so the cloud, which counts
      each connection from 1, logs the gap. A number ``number`` gave a
      message its owner keeps, or one ``take`` dropped on the cloud's word,
      is no hole: neither leaves a gap.

    Downstream (cloud → agent):
    - Tracks the last seen downstream sequence number.
    - Detects gaps and duplicates.
    """

    def __init__(self, max_buffer_size: int = DEFAULT_BUFFER_SIZE):
        self._max_buffer_size = max_buffer_size

        # Upstream
        self._next_seq: int = 1
        # Ordered dict: seq -> (message_dict, priority)
        self._send_buffer: OrderedDict[int, tuple[dict[str, Any], int]] = OrderedDict()
        self._last_ack_seq: int = 0
        # The numbers of messages dropped before the cloud acknowledged them,
        # at most max_buffer_size (the newest kept).
        self._holes: set[int] = set()

        # Downstream
        self._last_downstream_seq: int = 0
        self._last_gap: tuple[int, int] | None = None

        # Use threading.Lock for sync methods (all operations are microsecond-fast
        # dict mutations, never held across await points). Safe for event loop usage.
        self._lock = threading.Lock()

    @property
    def next_seq(self) -> int:
        """The next upstream sequence number to assign."""
        return self._next_seq

    @property
    def last_ack_seq(self) -> int:
        """The last upstream sequence number acknowledged by the server."""
        return self._last_ack_seq

    @property
    def last_downstream_seq(self) -> int:
        """The last downstream sequence number processed."""
        return self._last_downstream_seq

    @property
    def buffer_count(self) -> int:
        """Number of un-acknowledged messages in the send buffer."""
        with self._lock:
            return len(self._send_buffer)

    def assign_seq(self, msg: dict[str, Any]) -> int:
        """
        Assign the next upstream sequence number to a message and buffer it.

        The message is modified in-place to include the 'seq' field and
        added to the send buffer for replay if needed.

        Args:
            msg: The message dict (must have 'type' field).

        Returns:
            The assigned sequence number.
        """
        msg_type = msg.get("type", "")
        priority = MESSAGE_PRIORITY.get(msg_type, 3)

        with self._lock:
            seq = self._next_seq
            self._next_seq += 1
            msg["seq"] = seq

            # Add to buffer
            self._send_buffer[seq] = (msg, priority)

            # Handle overflow
            if len(self._send_buffer) > self._max_buffer_size:
                self._evict_lowest_priority()

        return seq

    def number(self, msg: dict[str, Any]) -> int:
        """Assign the next upstream sequence number to a message whose owner
        keeps it until it is acked (``cloud/alert_outbox.py``): nothing is
        buffered here, so it is never held twice."""
        with self._lock:
            seq = self._next_seq
            self._next_seq += 1
            msg["seq"] = seq
        return seq

    def take(self, seq: int) -> dict[str, Any] | None:
        """Remove the buffered message sent under ``seq``, which the cloud
        did not take, and answer it; None when none is buffered under it.
        The cloud named it, so it leaves no gap either way."""
        with self._lock:
            entry = self._send_buffer.pop(seq, None)
            self._holes.discard(seq)
        return entry[0] if entry else None

    def withdraw(self, seq: int) -> None:
        """Drop the buffered message sent under ``seq``, which its sender no
        longer wants delivered, leaving its number as a hole."""
        with self._lock:
            if self._send_buffer.pop(seq, None) is not None:
                self._add_hole(seq)

    def handle_ack(self, msg: dict[str, Any]) -> list[dict[str, Any]]:
        """
        Process an ack message from the server.

        Removes all messages up to and including the acknowledged
        sequence number from the send buffer.

        Args:
            msg: The ack message dict.

        Returns:
            The messages removed, which the cloud now has.
        """
        payload = read_as(ACK, msg)
        acked_seq = payload["last_seq"]

        if acked_seq <= self._last_ack_seq:
            return []  # Already processed this ack or older

        with self._lock:
            self._last_ack_seq = acked_seq

            # Remove acked messages from buffer
            seqs_to_remove = [s for s in self._send_buffer if s <= acked_seq]
            taken = [self._send_buffer.pop(s)[0] for s in seqs_to_remove]
            # The cloud has taken a message past each of these, so it has
            # seen the gap, or taken the one dropped here before the drop.
            self._holes = {s for s in self._holes if s > acked_seq}

        if seqs_to_remove:
            log.debug(
                f"Sequencer: ack'd through seq {acked_seq}, "
                f"removed {len(seqs_to_remove)} from buffer, "
                f"{len(self._send_buffer)} remaining"
            )
        return taken

    def validate_downstream_seq(self, seq: int) -> bool:
        """
        Validate a downstream sequence number.

        Checks for duplicates and out-of-order messages.

        Args:
            seq: The downstream sequence number.

        Returns:
            True if the sequence is valid (new, sequential).
        """
        if seq <= self._last_downstream_seq:
            log.warning(
                f"Sequencer: duplicate/old downstream seq {seq} "
                f"(last seen: {self._last_downstream_seq})"
            )
            return False

        if seq != self._last_downstream_seq + 1:
            # Gap detected — log and record for reporting, but still accept
            expected = self._last_downstream_seq + 1
            log.warning(
                f"Sequencer: downstream seq gap — expected "
                f"{expected}, got {seq}"
            )
            self._last_gap = (expected, seq - 1)

        self._last_downstream_seq = seq
        return True

    def pop_gap(self) -> tuple[int, int] | None:
        """Return and clear the last detected downstream gap, if any.

        Returns:
            (expected_start, missing_end) tuple, or None if no gap.
        """
        gap = self._last_gap
        self._last_gap = None
        return gap

    def get_unacked_messages(self) -> list[dict[str, Any]]:
        """
        Get all un-acknowledged messages for replay after reconnection.

        Returns messages sorted by sequence number. The caller should
        re-sign these with the new session before sending.

        Returns:
            List of message dicts, ordered by sequence number.
        """
        with self._lock:
            return [msg for msg, _priority in self._send_buffer.values()]

    def get_replay_messages(self, replay_from_seq: int) -> list[dict[str, Any]]:
        """
        Get messages to replay from a specific sequence number.

        Called after receiving resume_from from the server.

        Args:
            replay_from_seq: Replay messages with seq >= this value.

        Returns:
            List of message dicts to replay, ordered by sequence number.
        """
        with self._lock:
            return [
                msg
                for seq, (msg, _priority) in self._send_buffer.items()
                if seq >= replay_from_seq
            ]

    def reset_for_new_session(self) -> None:
        """
        Reset sequence counters for a new session.

        Called after a fresh handshake. The send buffer is preserved and
        renumbered into the new session from 1, in its old order, each hole
        taking a number of its own that nothing is sent under: the cloud
        counts the new connection from 1, so a dropped message shows it a
        gap, and the next number assigned is above every one kept. A hole
        stays a hole through every renumbering until an ack passes it.

        The caller must read ``last_ack_seq`` for the resume message *before*
        calling this: the new session numbers its upstream from seq 1, and the
        cloud acks from 1, so the ack accounting has to restart too. Left
        un-reset, ``handle_ack`` would early-return on every new-session ack
        (``acked_seq`` <= the stale prior-session ``last_ack_seq``), the buffer
        would never drain, and priority eviction would start dropping real
        messages.
        """
        with self._lock:
            self._renumber_from_one()
            self._last_downstream_seq = 0
            self._last_ack_seq = 0
        if self._holes:
            log.info(
                f"Sequencer: {len(self._holes)} message(s) dropped before OpenAVC "
                f"Cloud acknowledged them are not sent again; the new session "
                f"leaves their numbers out, so the cloud sees them missing"
            )

    def _renumber_from_one(self) -> None:
        """Number the buffer and the holes from 1 in their old order, and the
        next message after them.

        Must be called while holding self._lock.
        """
        buffer: OrderedDict[int, tuple[dict[str, Any], int]] = OrderedDict()
        holes: set[int] = set()
        for new_seq, old_seq in enumerate(sorted(self._send_buffer.keys() | self._holes), 1):
            entry = self._send_buffer.get(old_seq)
            if entry is None:
                holes.add(new_seq)
                continue
            entry[0]["seq"] = new_seq
            buffer[new_seq] = entry
        self._send_buffer, self._holes = buffer, holes
        self._next_seq = len(buffer) + len(holes) + 1

    def clear_buffer(self) -> None:
        """Drop every buffered message, each leaving its number as a hole:
        the cloud never acknowledged them, so the next message shows it the
        gap (a refused resume)."""
        with self._lock:
            for seq in self._send_buffer:
                self._add_hole(seq)
            self._send_buffer.clear()

    def _add_hole(self, seq: int) -> None:
        """Keep ``seq`` as a hole, dropping the oldest past the bound.

        Must be called while holding self._lock.
        """
        self._holes.add(seq)
        if len(self._holes) > self._max_buffer_size:
            self._holes.remove(min(self._holes))

    def _evict_lowest_priority(self) -> None:
        """
        Evict the lowest-priority message from the buffer.

        Priority order (lowest = evicted first):
        state_batch (0) < log (1) < heartbeat (2) < alert_resolved (3) <
        alert (4) < command_result (5) < pong (6)

        Must be called while holding self._lock.
        """
        if not self._send_buffer:
            return

        # Find the entry with the lowest priority
        min_seq = None
        min_priority = float("inf")
        for seq, (_msg, priority) in self._send_buffer.items():
            if priority < min_priority:
                min_priority = priority
                min_seq = seq

        if min_seq is not None:
            evicted_msg = self._send_buffer[min_seq][0]
            del self._send_buffer[min_seq]
            self._add_hole(min_seq)
            log.debug(
                f"Sequencer: buffer overflow — evicted {evicted_msg.get('type')} "
                f"seq {min_seq} (priority {min_priority})"
            )
