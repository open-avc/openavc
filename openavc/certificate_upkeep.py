"""Keeps the HTTPS certificate made here right while the server runs: a new
address, a new name or a renewal is served without a restart.

``tls.refresh_made_here`` decides whether the certificate has to change and
signs it under the authority devices already trust. This is the loop around
it, and the swap into the listeners that are up: a new connection gets the new
certificate, one already open goes on as it is.
"""

from __future__ import annotations

import asyncio
import logging
import ssl
from collections.abc import Callable, Iterable
from pathlib import Path

from openavc import listen, tls

log = logging.getLogger(__name__)

CHECK_SECONDS = 60


async def keep_current(
    data_dir: Path, contexts: Callable[[], Iterable[ssl.SSLContext]],
) -> None:
    """Check every ``CHECK_SECONDS`` until cancelled. ``contexts`` are the
    ones the HTTPS listeners answer with now."""
    failing = False
    while True:
        await asyncio.sleep(CHECK_SECONDS)
        try:
            await check(data_dir, contexts())
            failing = False
        except Exception as exc:  # noqa: BLE001 -- a full disk now is no reason to stop looking
            # Said once, not every minute it lasts.
            log.log(logging.DEBUG if failing else logging.WARNING,
                    "Could not update the HTTPS certificate: %s", exc)
            failing = True


async def check(data_dir: Path, contexts: Iterable[ssl.SSLContext]) -> None:
    """Sign the certificate again if it has to change, and serve what the
    file holds."""
    addresses = listen.certificate_addresses(listen.current())
    await asyncio.to_thread(tls.refresh_made_here, data_dir, addresses)
    cert, key = data_dir / "tls" / "server.crt", data_dir / "tls" / "server.key"
    if cert.read_bytes() == listen.running().certificate:
        return
    for context in contexts:
        context.load_cert_chain(cert, key)
    listen.note_certificate(cert)
    log.info("HTTPS now serves the certificate signed again")
