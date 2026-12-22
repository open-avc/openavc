"""A running server follows its address: the next connection gets a
certificate that names it, with no restart and nothing to trust again."""

from __future__ import annotations

import asyncio
import logging
import socket
import ssl

import pytest

from openavc import certificate_upkeep, listen, tls
from tests import earlier_release_certificate
from tests.listen_helpers import plan_for

NAMES = ["localhost", "acme-room1.local"]


@pytest.fixture
def moved(tmp_path, monkeypatch):
    """Start at 192.168.1.50; calling it moves the system to an address."""
    def to(ip: str) -> None:
        monkeypatch.setattr(tls, "collect_local_identifiers", lambda _a: (list(NAMES), ["127.0.0.1", ip]))

    monkeypatch.setattr(listen, "current", lambda: plan_for("any"))
    monkeypatch.setattr(listen, "_certificate", None)
    to("192.168.1.50")
    return to


def _context(folder) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "server.crt", folder / "server.key")
    listen.note_certificate(folder / "server.crt")
    return context


async def _opens(port: int, name: str, trusted: str) -> bool:
    try:
        _, writer = await asyncio.open_connection(
            "127.0.0.1", port, ssl=ssl.create_default_context(cadata=trusted), server_hostname=name,
        )
    except ssl.SSLCertVerificationError:
        return False
    writer.close()
    return True


async def test_a_listener_that_is_up_serves_the_new_address(tmp_path, moved):
    tls._load_or_generate_auto(tmp_path, None)
    folder = tmp_path / "tls"
    context, trusted = _context(folder), (folder / "ca.crt").read_text()
    server = await asyncio.start_server(lambda _r, w: w.close(), "127.0.0.1", 0, ssl=context, family=socket.AF_INET)
    port = server.sockets[0].getsockname()[1]
    try:
        assert await _opens(port, "10.4.0.9", trusted) is False
        moved("10.4.0.9")
        await certificate_upkeep.check(tmp_path, [context])
        assert await _opens(port, "10.4.0.9", trusted)
        assert listen.running().certificate == (folder / "server.crt").read_bytes()
    finally:
        server.close()


async def test_an_earlier_releases_certificate_waits_for_a_start(tmp_path, moved):
    folder = earlier_release_certificate.make(tmp_path, NAMES, ["127.0.0.1", "192.168.1.50"])
    _context(folder)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    moved("10.4.0.9")
    await certificate_upkeep.check(tmp_path, [])
    assert before == {p.name: p.read_bytes() for p in folder.iterdir()}


async def test_a_full_disk_is_said_once_and_the_next_check_still_runs(tmp_path, moved, monkeypatch, caplog):
    checks, done = [], asyncio.Event()

    async def full(*_a) -> None:
        checks.append(1)
        if len(checks) == 3:
            done.set()
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(certificate_upkeep, "CHECK_SECONDS", 0)
    monkeypatch.setattr(certificate_upkeep, "check", full)
    with caplog.at_level(logging.WARNING, logger="openavc.certificate_upkeep"):
        task = asyncio.create_task(certificate_upkeep.keep_current(tmp_path, list))
        await asyncio.wait_for(done.wait(), 5)
        task.cancel()
    assert len([r for r in caplog.records if "No space left" in r.getMessage()]) == 1
