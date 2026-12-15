"""Reading a Telnet port as a raw control client does.

What the device said with its option negotiation left out, and the refusals
a client owes the offers: DONT to a WILL, WONT to a DO, nothing to a DONT or
a WONT, a command split across reads answered once it is whole.
"""

from __future__ import annotations

from openavc.discovery.port_guard import is_login_prompt
from openavc.discovery.telnet_options import (
    MAX_REFUSALS,
    OptionRefusal,
    strip_negotiation,
)


class TestWhatTheDeviceSaid:
    def test_option_commands_and_subnegotiation_are_left_out(self):
        data = (
            b"\xff\xfd\x18\xff\xfb\x01\xff\xfa\x18\x01\xff\xf0"
            b"\r\nAcme Widget ready\r\n\xff\xf1"
        )
        assert strip_negotiation(data) == b"\r\nAcme Widget ready\r\n"

    def test_an_option_whose_byte_is_a_line_feed_is_left_out(self):
        assert strip_negotiation(b"\xff\xfd\x0a\r\nAcme\r\n") == b"\r\nAcme\r\n"

    def test_a_command_cut_off_at_the_end_is_left_out(self):
        assert strip_negotiation(b"Acme\xff") == b"Acme"
        assert strip_negotiation(b"Acme\xff\xfd") == b"Acme"

    def test_negotiation_alone_said_nothing(self):
        assert strip_negotiation(b"\xff\xfd\x18\xff\xfd\x20\xff\xfd\x23\xff\xfd\x27") == b""

    def test_a_login_prompt_after_a_line_feed_option_is_still_one(self):
        assert is_login_prompt(b"\xff\xfd\x01\xff\xfd\x0a\r\nAcme Widget\r\nlogin: ")


class TestTheRefusalsOwed:
    def test_each_offer_is_refused_with_its_option_returned(self):
        refusal = OptionRefusal()
        owed = refusal.owed(b"\xff\xfd\x18\xff\xfb\x03\xff\xfd\x01")
        assert owed == b"\xff\xfc\x18\xff\xfe\x03\xff\xfc\x01"
        assert refusal.count == 3

    def test_a_refusal_from_the_device_is_not_answered(self):
        assert OptionRefusal().owed(b"\xff\xfe\x01\xff\xfc\x03Acme\r\n") == b""

    def test_only_what_arrived_since_the_last_read_is_answered(self):
        refusal = OptionRefusal()
        first = b"\xff\xfd\x18"
        assert refusal.owed(first) == b"\xff\xfc\x18"
        assert refusal.owed(first + b"\xff\xfb\x01") == b"\xff\xfe\x01"
        assert refusal.owed(first + b"\xff\xfb\x01") == b""

    def test_a_command_split_across_reads_is_answered_once_whole(self):
        refusal = OptionRefusal()
        assert refusal.owed(b"Acme\xff") == b""
        assert refusal.owed(b"Acme\xff\xfd") == b""
        assert refusal.owed(b"Acme\xff\xfd\x20") == b"\xff\xfc\x20"

    def test_subnegotiation_and_an_escaped_data_byte_are_passed_over(self):
        refusal = OptionRefusal()
        data = b"\xff\xfa\x18\xff\xff\x01\xff\xf0\xff\xff\xff\xfd\x05"
        assert refusal.owed(data) == b"\xff\xfc\x05"

    def test_an_unfinished_subnegotiation_waits_for_its_end(self):
        refusal = OptionRefusal()
        assert refusal.owed(b"\xff\xfa\x18\x01") == b""
        assert refusal.owed(b"\xff\xfa\x18\x01\xff\xf0\xff\xfd\x05") == b"\xff\xfc\x05"

    def test_a_peer_that_keeps_offering_is_answered_only_so_often(self):
        refusal = OptionRefusal()
        owed = refusal.owed(b"\xff\xfd\x01" * (MAX_REFUSALS + 10))
        assert owed == b"\xff\xfc\x01" * MAX_REFUSALS
        assert refusal.count == MAX_REFUSALS
