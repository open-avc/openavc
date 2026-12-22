"""THE check that one message to the cloud carries what it is given.

The wire takes ``MAX_MESSAGE_BYTES`` at most, and a larger message is refused
by whoever reads it. ``message_fits`` judges a message ready to be numbered and
signed (``CloudAgent._envelope``, which drops one that does not fit);
``payload_fits`` judges a payload before it is sent, so its sender can split it
(``state_relay``) or answer something shorter (``answer``, ``in_flight``).
"""

from __future__ import annotations

import json
from typing import Any

from openavc.cloud.protocol import MAX_EMBED_BYTES, MAX_MESSAGE_BYTES, MESSAGE_SIZE_MARGIN

#: What a message holds besides its payload (its type and time) and the
#: sender's margin does not already cover.
_ENVELOPE_BYTES = 256


def message_fits(message: dict[str, Any]) -> bool:
    """Whether the wire takes the message, the sender's margin added."""
    return len(json.dumps(message)) + MESSAGE_SIZE_MARGIN <= MAX_MESSAGE_BYTES


def payload_fits(payload: dict[str, Any]) -> bool:
    """Whether a message carries the payload whole."""
    return len(json.dumps(payload)) + _ENVELOPE_BYTES <= MAX_EMBED_BYTES
