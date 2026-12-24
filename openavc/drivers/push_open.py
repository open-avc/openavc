"""What an open push channel says about itself, one function per shape.

``PushChannel`` (``push.py``) records one of these as it opens a channel: where
the device's events arrive, what to check when none does, both in a person's
words, and the traffic channel its deliveries are recorded under. The Device
Audit judges from that alone whether the device sent anything.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OpenPush:
    """One push channel a driver holds open, for a reader outside the driver."""

    #: The traffic channel its deliveries are recorded under (``channel`` of
    #: ``core.device_traffic.record_traffic``).
    channel: str
    #: Where the device's events arrive, as a sentence names it.
    where: str
    #: What to look at when none arrives, as a sentence.
    check: str
    #: What the driver did to get them, between its name and ``where``.
    asked: str = "listens for the device's events on"
    #: The address the device calls, for a shape that gives it one.
    url: str = ""
    #: The device sends only when something on it changes, so silence while
    #: nothing changes is no fault.
    on_change: bool = True


def multicast(group: str, port: int) -> OpenPush:
    return OpenPush(
        "multicast", f"multicast group {group}, port {port}",
        "If something on the device has changed, check that its notifications are "
        "turned on, and that the network carries multicast from it to this computer.",
    )


def tcp_listener(port: int) -> OpenPush:
    return OpenPush(
        "tcp_listener", f"TCP port {port}",
        "If something on the device has changed, a firewall on this computer, or "
        "between it and the device, may be blocking the device's connection.",
    )


def udp_listener(port: int) -> OpenPush:
    return OpenPush(
        "udp_listener", f"UDP port {port}",
        "If something on the device has changed, check that it is set to send to "
        "this computer, and that no firewall is blocking the port.",
    )


def sse(path: str) -> OpenPush:
    return OpenPush(
        "sse", f"its event stream {path}",
        "If something on the device has changed, check OpenAVC's log for whether "
        "the device opened the stream.",
    )


def http_listener(url: str) -> OpenPush:
    # Not on_change: a device that takes a callback usually answers it with
    # where it stands now, so none at all is worth saying at once.
    return OpenPush(
        "http_listener", url,
        "A firewall on this computer, or between it and the device, may be "
        "blocking the device's connection.",
        asked="asked the device to send its events to", url=url, on_change=False,
    )
