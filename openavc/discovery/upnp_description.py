"""One UPnP description a device serves: what it says, and which of several leads.

A device announces each root device it holds with its own LOCATION (a TV's
media renderer on one port and its remote control on another), so one address
can serve several descriptions. ``ssdp_scanner`` fetches them; this module
reads one (``parse_description``), and owns the two fixed orders a device with
several is read by: ``location_order``, which is fetched first, and
``description_order``, which one the device's own fields are taken from.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, fields
from xml.etree import ElementTree

from defusedxml.ElementTree import fromstring as _safe_xml_fromstring

log = logging.getLogger("discovery.ssdp")

# UPnP XML namespaces
UPNP_NS = {"upnp": "urn:schemas-upnp-org:device-1-0"}


@dataclass
class UPnPDescription:
    """One UPnP description a device serves, read from ``location``: what its
    root device says the device is."""
    location: str
    device_type: str | None = None
    friendly_name: str | None = None
    manufacturer: str | None = None
    model_name: str | None = None
    model_number: str | None = None
    serial_number: str | None = None
    udn: str | None = None         # Unique Device Name
    # Capture mode only: the document as fetched.
    description_head: str | None = None
    description_xml: str | None = None


# What a description says of its device, by the name a scan result holds it
# under too. Its address and its type are kept apart there.
SAID_FIELDS = tuple(
    f.name for f in fields(UPnPDescription) if f.name not in ("location", "device_type")
)


def port_in(url: str) -> int | None:
    """The port number in a URL like 'http://192.168.1.50:8080/desc.xml'."""
    match = re.search(r"https?://[^/:]+:(\d+)", url)
    if match:
        return int(match.group(1))
    return None


def location_order(location: str) -> tuple[int, str]:
    """Which of a device's descriptions is fetched first: by port, then address."""
    return port_in(location) or 80, location


def description_order(description: UPnPDescription) -> tuple[bool, bool, bool, str, str, tuple[int, str]]:
    """Which of a device's descriptions the device's fields are taken from:
    one that names a model, then one that names a maker, then by device type,
    the unit's own id and the address. Never by which was heard last, so a
    scan reads a device the same way each time."""
    return (
        not (description.model_name or description.model_number),
        not description.manufacturer,
        description.device_type is None,
        (description.device_type or "").lower(),
        description.udn or "",
        location_order(description.location),
    )


def upnp_model(model_name: str | None, model_number: str | None) -> str | None:
    """A description's model as a Discovery card shows it: its modelName, with
    its modelNumber after it unless the name already holds it."""
    number = model_number or ""
    if model_name and number not in model_name:
        return f"{model_name} {number}"
    return model_name


def parse_description(location: str, xml_text: str) -> UPnPDescription | None:
    """What the UPnP device description read from ``location`` says; None when
    it is no description.

    Expected format (simplified):
        <root xmlns="urn:schemas-upnp-org:device-1-0">
          <device>
            <friendlyName>Living Room TV</friendlyName>
            <manufacturer>Acme Display Co</manufacturer>
            <modelName>Foo-55</modelName>
            <modelNumber>FOO-55-1000</modelNumber>
            <serialNumber>ABC123</serialNumber>
            <UDN>uuid:abc-def-123</UDN>
          </device>
        </root>
    """
    try:
        root = _safe_xml_fromstring(xml_text)
    except Exception:  # not XML, or a hostile document defusedxml refuses
        log.debug("Failed to parse UPnP XML")
        return None

    # Find device element — try with namespace first, then without
    device = root.find("upnp:device", UPNP_NS)
    if device is None:
        device = root.find("device")
    if device is None:
        # Try searching all descendants
        for elem in root.iter():
            tag = elem.tag
            if isinstance(tag, str) and tag.endswith("}device"):
                device = elem
                break
    if device is None:
        return None

    # Extract fields — try with namespace, then without
    return UPnPDescription(
        location=location,
        # The description's deviceType is the definitive device-type URN —
        # present even when the matching M-SEARCH response was lost or
        # arrived under a generic ST like upnp:rootdevice.
        device_type=_get_xml_text(device, "deviceType"),
        friendly_name=_get_xml_text(device, "friendlyName"),
        manufacturer=_get_xml_text(device, "manufacturer"),
        model_name=_get_xml_text(device, "modelName"),
        model_number=_get_xml_text(device, "modelNumber"),
        serial_number=_get_xml_text(device, "serialNumber"),
        udn=_get_xml_text(device, "UDN"),
    )


def _get_xml_text(parent: ElementTree.Element, tag: str) -> str | None:
    """Get text content of a child element, handling namespaces."""
    # Try with UPnP namespace
    elem = parent.find(f"upnp:{tag}", UPNP_NS)
    if elem is None:
        # Try without namespace
        elem = parent.find(tag)
    if elem is None:
        # Try with wildcard namespace
        for child in parent:
            child_tag = child.tag
            if isinstance(child_tag, str) and child_tag.endswith(f"}}{tag}"):
                elem = child
                break
    if elem is not None and elem.text:
        return elem.text.strip()
    return None
