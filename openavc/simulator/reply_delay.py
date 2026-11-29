"""THE reply delay rule: how long a simulated device waits before it answers.

A simulator's ``delays.command_response`` is the seconds its device waits
between receiving a message and answering it; 0 is an instant reply. When the
simulator does not say, the device waits :data:`DEFAULT_REPLY_DELAY`, whoever
wrote the simulator: the device a definition generates (``yaml_auto``), each
server that waits before a reply (TCP, which a serial device is simulated
on, UDP and OSC, HTTP, WebSocket), the skeleton ``scaffold`` writes, and the
sentence the Driver Builder shows beside a blank Response Delay (the constant
is generated into the Programmer's ``types.gen.ts``). The MQTT and SNMP
servers answer at once and read no delay.

The device answers one message at a time, so a driver that sends many lines
faster than the reply delay falls behind it; a simulator for such a device
declares how fast the device answers.

A driver's ``inter_command_delay`` is how far apart the driver sends, not how
fast the device answers, so it never sets the reply delay. Nor is the reply
delay ``capacity.process_ms``, how long the device spends on each message
before it takes the next (``capacity``).

``request_response`` is an older name for the same delay, read only when
``command_response`` is unset. A null, or a value that is not a number, reads
as unset; a negative one waits nothing. Pure, no imports beyond the
usable-number rule.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from openavc.drivers.usable_number import number_value

#: Seconds a simulated device waits before each reply when its simulator does
#: not say.
DEFAULT_REPLY_DELAY = 0.005

#: The simulator servers (the transport table's ``simulator`` column) that
#: answer at once and read no reply delay; ``scaffold`` writes them no delays.
ANSWERS_AT_ONCE = frozenset({"mqtt", "snmp"})

#: The delays key that sets it, then the older name read in its place.
REPLY_DELAY_KEY = "command_response"
_OLDER_KEY = "request_response"


def seconds_before_reply(delays: Mapping[str, Any]) -> float:
    """How long the device waits before it answers a message, from its
    simulator's ``delays``."""
    for key in (REPLY_DELAY_KEY, _OLDER_KEY):
        seconds = number_value(delays.get(key))
        if seconds is not None:
            return max(seconds, 0.0)
    return DEFAULT_REPLY_DELAY
