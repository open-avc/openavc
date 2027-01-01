"""The test helper's port that refuses every connection, and the one way it did not."""

from __future__ import annotations

import socket
import sys

import pytest

from tests.helpers import refusing_tcp_port

IP_LOCAL_PORT_RANGE = 51  # Linux 6.3 and newer; the socket module has no name for it


def test_a_connection_to_it_is_refused():
    with refusing_tcp_port() as port, socket.socket() as dialer:
        with pytest.raises(ConnectionRefusedError):
            dialer.connect(("127.0.0.1", port))


@pytest.mark.skipif(sys.platform != "linux", reason="Only Linux shares a source port between connections")
def test_a_connection_to_it_is_not_given_its_number_to_call_from():
    """It would be connected to itself, which a caller takes for an answer."""
    with refusing_tcp_port() as port, socket.socket() as dialer:
        only = port << 16 | port  # the highest it may have, and the lowest
        try:
            dialer.setsockopt(socket.IPPROTO_IP, IP_LOCAL_PORT_RANGE, only.to_bytes(4, sys.byteorder))
        except OSError:
            pytest.skip("This kernel cannot say which source port a connection may have")
        with pytest.raises(OSError):
            dialer.connect(("127.0.0.1", port))
