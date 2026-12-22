"""Unread replies: something answers every poll, and the driver reads none of it.

Something that answers in its own language is not silent (a telnet login
prompt on the port a driver was pointed at, another product at the address),
so the poll loop's silence check never fires and the device reads connected
with every value blank. ``max_missed_polls`` cycles in a row that sent
something, brought replies and had none read (``_parsed_count``) put a
warning in the log and a sentence in ``last_error``, and nothing else: the
connection stays up, since many drivers leave some replies unread by design.
The poll loop (drivers/polling.py) keeps each cycle's counts and asks
``_judge_last_reading`` as the next poll is due.

``UnreadReplies`` is a mixin that ``BaseDriver`` inherits, so every name stays
on the driver object: drivers override ``_parsed_count``, ``_framed_count``
and ``_unread_sample``. ``BaseDriver.__init__`` calls
``_init_unread_replies()``. From its host this needs ``DRIVER_INFO``,
``LAST_ERROR_PROPERTY``, ``device_id``, ``set_state()`` and ``get_state()``
(BaseDriver), and ``_io_counts()`` and ``_clear_stale_last_error()``
(drivers/polling.py).
"""

from __future__ import annotations

from typing import Any

from openavc.drivers.polling import _heard_since, _polls_in_a_row, _PollWatch
from openavc.utils.logger import get_logger

# These lines have always logged under the driver runtime's name, which the
# IDE's log view shows as their source.
log = get_logger("openavc.drivers.base")


class UnreadReplies:
    """The unread-replies check (see the module docstring)."""

    def _init_unread_replies(self) -> None:
        # True while the unread-replies check holds: polls in a row brought
        # replies and the driver's rules read none of them (_parsed_count).
        # The loop owns `last_error` meanwhile, so the stale-error clear
        # leaves its sentence alone.
        self._unread_replies_hold: bool = False
        # The sentence the check last wrote (it clears only its own), and the
        # framed-message count when the current run of unread cycles began.
        self._unread_sentence: str = ""
        self._unread_run_framed_from: int | None = None

    def _parsed_count(self) -> int | None:
        """How many received messages this driver's own rules have read on
        this connection, or None when the platform cannot tell (the default:
        a Python driver parses in its own code).

        The poll loop compares it with the transport's receive count
        (_io_counts): polls in a row that brought replies and moved this
        count not at all mean something answers that the driver does not
        understand, the wrong port or the wrong driver. Never a disconnect:
        many drivers leave some replies unread by design (an acknowledgement,
        a reply a rule does not need), so only "none at all" is a finding,
        and it is reported, not acted on.
        """
        return None

    def _framed_count(self) -> int | None:
        """How many complete messages have reached this driver's response
        rules on this connection, read or not; None when the platform cannot
        tell. Bytes that arrive and never end the way the driver frames a
        message (the wrong line ending, another protocol) count as received
        but never as a message, which is how the unread-replies check tells
        its two findings apart."""
        return None

    def _unread_sample(self) -> str:
        """The last reply no rule read, for the log line (empty: none kept)."""
        return ""

    def _unread_replies_message(self, cycles: int, framed: bool = True) -> str:
        """The ``last_error`` sentence while the unread-replies check holds:
        ``framed`` False when no reply in the run ended the way this driver
        frames a message."""
        if not framed:
            return (
                f"Something is answering on this connection, but none of its "
                f"replies ends the way this driver expects: "
                f"{_polls_in_a_row(cycles)}. Check the port, and that this "
                f"driver matches the device."
            )
        return (
            f"Something is answering on this connection, but this driver reads "
            f"none of it: {_polls_in_a_row(cycles)}. Check the port, and "
            f"that this driver matches the device."
        )

    def _unread_replies_explain(self) -> str:
        """The check's sentence while it holds on a connection that did
        receive replies, else "". A device that stops answering a liveness
        probe then is answering in a language this driver does not read (the
        wrong port or the wrong driver), which the sentence names better than
        "stopped answering" does (_probe_fault_message)."""
        if not (self._unread_replies_hold and self._unread_sentence):
            return ""
        counts = self._io_counts()
        if counts is None or counts.received <= 0:
            return ""
        return self._unread_sentence

    def _judge_last_reading(self, watch: _PollWatch) -> None:
        """The unread-replies check on the poll before this one (_judge_reading)."""
        if watch.parse_pending is None:
            return
        watch.unread_cycles = self._judge_reading(
            watch.parse_pending, watch.unread_cycles, watch.max_missed,
        )
        watch.parse_pending = None

    def _judge_reading(
        self, parse_pending: tuple[Any, int, int, int | None], cycles: int,
        limit: int,
    ) -> int:
        """Judge one poll cycle for the unread-replies check and return the
        new count of cycles in a row that heard replies and read none.

        A cycle that heard nothing says nothing about reading (that is the
        silence check's business) and leaves the count as it was. At
        ``limit`` the check holds (_hold_unread_replies); the first cycle
        that reads anything ends it (_end_unread_replies_hold).
        """
        transport, heard_before, parsed_before, framed_before = parse_pending
        now = self._io_counts()
        parsed = self._parsed_count()
        if parsed is None or not _heard_since(now, transport, heard_before):
            return cycles
        if parsed > parsed_before:
            self._end_unread_replies_hold()
            return 0
        if cycles == 0:
            self._unread_run_framed_from = framed_before
        cycles += 1
        if cycles >= limit:
            self._hold_unread_replies(cycles, limit)
        return cycles

    def _end_unread_replies_hold(self) -> None:
        """A cycle read a reply: the hold ends, and its sentence clears from
        ``last_error`` unless something else was written there since."""
        if not self._unread_replies_hold:
            return
        self._unread_replies_hold = False
        log.info(f"[{self.device_id}] The device's replies are read again")
        if self.get_state(self.LAST_ERROR_PROPERTY) == self._unread_sentence:
            self._clear_stale_last_error()

    def _hold_unread_replies(self, cycles: int, limit: int) -> None:
        """``cycles`` in a row, at least ``limit``, heard replies and read
        none: a warning in the log once, the sentence in ``last_error`` every
        cycle while it holds (when the driver declares the property)."""
        framed = self._unread_run_framed()
        self._unread_sentence = self._unread_replies_message(limit, framed)
        if not self._unread_replies_hold:
            self._unread_replies_hold = True
            self._warn_unread_replies(cycles, framed)
        if self.LAST_ERROR_PROPERTY in self.DRIVER_INFO.get("state_variables", {}):
            self.set_state(self.LAST_ERROR_PROPERTY, self._unread_sentence)

    def _unread_run_framed(self) -> bool:
        """False when no reply in this run of unread cycles ended the way the
        driver frames a message: the framed count has not moved since the
        run began. True when it moved, or the platform cannot tell."""
        framed_now = self._framed_count()
        since = self._unread_run_framed_from
        return framed_now is None or since is None or framed_now > since

    def _warn_unread_replies(self, cycles: int, framed: bool) -> None:
        """The one log warning a hold gives, with the last unread reply when
        the replies were framed messages."""
        if framed:
            sample = self._unread_sample()
            finding = "no response rule reads any of them"
        else:
            sample = ""
            finding = (
                "none of them ends the way this driver expects, so no "
                "response rule can read them"
            )
        log.warning(
            f"[{self.device_id}] Replies arrive but {finding} "
            f"({_polls_in_a_row(cycles)})"
            + (f"; the last one was {sample!r}" if sample else "")
            + ". Check the port, and that this driver matches the "
            "device."
        )
