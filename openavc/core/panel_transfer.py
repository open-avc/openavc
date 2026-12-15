"""Panel transfers: a tablet's approval carried to the system's certified name, once.

A tablet approved on the system's plain address holds its approval cookie for
that address only. With HTTPS on and a cloud certificate active, the plain
HTTP port sends a browser to the certificate's name (``openavc/redirects.py``),
which the browser treats as another site, so the cookie stays behind and the
tablet would wait to be approved a second time. A transfer carries it: the
redirect page mints one from the approved cookie its request carried and sends
the tablet to the certified name with the code, and that name redeems the code
for the same cookie. ``api/panel_access.py`` owns both doors; this module owns
the codes.

A code is 256 bits from ``secrets``, good once, for ``TRANSFER_TTL_SECONDS``,
at the one name it was minted for, and lives in memory only: a restart forgets
it and the tablet is approved again the usual way. The table is keyed by the
code's SHA-256, so the code itself is never held. At most ``MAX_PER_DEVICE``
codes are live for one device and ``MAX_LIVE`` in all; past either the oldest
goes. Redeeming one does not decide whether the device is still approved: the
caller asks the device store again, so a device revoked in the meantime gets
nothing.

Pure stdlib; no FastAPI and no engine.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import dataclass

# The query parameter that carries a code. The access log redacts it
# (api/plugin_ext.py).
TRANSFER_QUERY = "panel_transfer"

# Long enough for the redirect page's reachability probe (2.5 s at most) and a
# slow tablet; short enough that a code copied off a screen is worth nothing.
TRANSFER_TTL_SECONDS = 60
MAX_PER_DEVICE = 4
MAX_LIVE = 200


@dataclass(frozen=True)
class Transfer:
    """What one code carries."""

    cookie: str  # the approved cookie value to set at the certified name
    device_id: str
    host: str  # the certified name it may be redeemed at
    target: str  # where the tablet goes once it holds the cookie
    expires: float  # time.monotonic()


def _key(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


class PanelTransfers:
    """The live codes."""

    def __init__(self) -> None:
        self._live: dict[str, Transfer] = {}

    def __len__(self) -> int:
        return len(self._live)

    def mint(
        self, cookie: str, device_id: str, host: str, target: str,
        *, now: float | None = None,
    ) -> str:
        """A new code for ``cookie``, redeemable once at ``host``."""
        now = time.monotonic() if now is None else now
        self._drop_expired(now)
        mine = [k for k, t in self._live.items() if t.device_id == device_id]
        for key in mine[: max(0, len(mine) - MAX_PER_DEVICE + 1)]:
            del self._live[key]
        while len(self._live) >= MAX_LIVE:
            del self._live[next(iter(self._live))]
        code = secrets.token_urlsafe(32)
        self._live[_key(code)] = Transfer(
            cookie, device_id, host, target, now + TRANSFER_TTL_SECONDS
        )
        return code

    def redeem(self, code: str, host: str, *, now: float | None = None) -> Transfer | None:
        """What ``code`` carries, when it is live and minted for ``host``.

        Spent either way: a code presented at the wrong name is gone too, so
        one that leaked cannot be tried again somewhere else.
        """
        if not code:
            return None
        now = time.monotonic() if now is None else now
        transfer = self._live.pop(_key(code), None)
        if transfer is None or now >= transfer.expires or transfer.host != host:
            return None
        return transfer

    def _drop_expired(self, now: float) -> None:
        for key in [k for k, t in self._live.items() if now >= t.expires]:
            del self._live[key]
