"""A device that serves several UPnP descriptions reads the same way every scan.

Each root device a box announces has a description of its own (a display's
media renderer on one port and its remote control on another), sent as the
LOCATION beside the type. Every one is read, and:

* the device's own fields come from one of them, chosen by a fixed order,
  never by which was heard last;
* each type's evidence carries what the description it was announced with
  says, so a driver's ``model:`` filter finds its description whichever
  arrived last;
* a device identified through one of them shows that one's model.
"""

from __future__ import annotations

import itertools
from unittest.mock import patch

import pytest

from openavc.audit.footprint import NetworkCheck
from openavc.discovery.engine import DiscoveryEngine
from openavc.discovery.result import merge_device_info
from openavc.discovery.ssdp_scanner import MAX_DESCRIPTIONS_PER_IP, SSDPScanner

IP = "10.77.0.60"
PLAYER_URN = "urn:acme-com:device:Player:1"
REMOTE_URN = "urn:acme-com:device:Remote:1"
ROOT = "upnp:rootdevice"

PLAYER = f"http://{IP}:9197/player.xml"
REMOTE = f"http://{IP}:7676/remote.xml"


def _xml(urn: str, *, model: str = "", number: str = "", maker: str = "Acme", name: str = "Lobby") -> str:
    return (
        '<root xmlns="urn:schemas-upnp-org:device-1-0"><device>'
        f"<deviceType>{urn}</deviceType><friendlyName>{name}</friendlyName>"
        f"<manufacturer>{maker}</manufacturer><modelName>{model}</modelName>"
        f"<modelNumber>{number}</modelNumber></device></root>"
    )


DOCUMENTS = {
    PLAYER: _xml(PLAYER_URN, model="Widget 3000", number="W3K", name="Lobby Player"),
    REMOTE: _xml(REMOTE_URN, model="Board-7", name="Lobby Remote"),
}


def _answer(st: str, location: str | None = None) -> bytes:
    where = f"LOCATION: {location}\r\n" if location else ""
    return f"HTTP/1.1 200 OK\r\nST: {st}\r\nUSN: uuid:1::{st}\r\n{where}\r\n".encode()


ANSWERS = (
    _answer(ROOT, PLAYER), _answer(PLAYER_URN, PLAYER),
    _answer(ROOT, REMOTE), _answer(REMOTE_URN, REMOTE),
)


def _serving(documents: dict[str, str]):
    asked: list[str] = []

    async def get(url, timeout=3.0, source_ip=""):
        asked.append(url)
        return documents.get(url)

    return asked, patch("openavc.discovery.ssdp_scanner._http_get", side_effect=get)


async def _scanned(answers=ANSWERS, documents=DOCUMENTS):
    scanner = SSDPScanner()
    for answer in answers:
        scanner._process_response(answer, IP)
    _asked, serving = _serving(documents)
    with serving:
        await scanner._fetch_descriptions()
    return scanner.results[IP]


def _record(result, engine: DiscoveryEngine) -> dict:
    """The record a scan sends for the device ``result`` heard."""
    device = engine._get_or_create(result.ip)
    device.evidence_log.extend(result.to_evidence_records())
    merge_device_info(device, result.to_device_info(), "ssdp")
    engine.identify(device)
    return device.to_dict()


def _driver(driver_id: str, ssdp: dict | str) -> dict:
    return {"id": driver_id, "name": driver_id.replace("_", " ").title(), "manufacturer": "Acme",
            "category": "utility", "transport": "tcp", "discovery": {"ssdp": [ssdp]}}


async def test_the_devices_fields_do_not_depend_on_which_description_was_heard_last():
    seen = set()
    for answers in itertools.permutations(ANSWERS):
        info = (await _scanned(answers)).to_device_info()
        seen.add((info["model"], info["device_name"], info["ssdp_info"]["location"]))
    assert seen == {("Widget 3000 W3K", "Lobby Player", PLAYER)}


async def test_a_description_that_names_a_model_leads_one_that_names_none():
    """Whatever its type sorts as: the card has a Model line to fill."""
    documents = {PLAYER: _xml(PLAYER_URN, name="Lobby Player"), REMOTE: DOCUMENTS[REMOTE]}
    result = await _scanned(documents=documents)
    assert result.to_device_info()["model"] == "Board-7"


async def test_each_type_carries_what_its_own_description_says():
    records = (await _scanned()).to_evidence_records()
    said = [(r.data["source_id"], r.data["model"], r.data["txt"]["friendly_name"]) for r in records]
    assert said == [
        (ROOT, "Widget 3000", "Lobby Player"),
        (PLAYER_URN, "Widget 3000", "Lobby Player"),
        (ROOT, "Board-7", "Lobby Remote"),
        (REMOTE_URN, "Board-7", "Lobby Remote"),
    ]


@pytest.mark.parametrize("model", ["Widget 3000", "Board-7"])
async def test_a_model_filter_finds_its_description_whichever_was_heard_last(model):
    engine = DiscoveryEngine()
    engine.load_driver_hints_from_registry([
        _driver("acme_widget", {"device_type": ROOT, "model": model}),
    ])
    for answers in (ANSWERS, tuple(reversed(ANSWERS))):
        engine.results.clear()
        record = _record(await _scanned(answers), engine)
        assert record["identification"]["driver_id"] == "acme_widget"


async def test_a_device_identified_through_one_description_shows_that_ones_model():
    engine = DiscoveryEngine()
    engine.load_driver_hints_from_registry([_driver("acme_remote", REMOTE_URN)])
    record = _record(await _scanned(), engine)
    assert record["identification"]["driver_id"] == "acme_remote"
    assert record["model"] == "Board-7"

    engine.load_driver_hints_from_registry([_driver("acme_player", PLAYER_URN)])
    [record] = engine.rematch()
    assert record["model"] == "Widget 3000 W3K"


async def test_a_type_whose_description_could_not_be_read_names_no_model():
    """Another description's model is not that type's."""
    result = await _scanned(documents={PLAYER: DOCUMENTS[PLAYER]})
    by_type = {r.data["source_id"]: r.data for r in result.to_evidence_records()}
    assert "model" not in by_type[REMOTE_URN] and "txt" not in by_type[REMOTE_URN]
    assert by_type[PLAYER_URN]["model"] == "Widget 3000"


async def test_a_type_announced_with_no_address_takes_the_devices_fields():
    result = await _scanned([_answer(PLAYER_URN, PLAYER), _answer("urn:acme-com:service:Volume:1")])
    by_type = {r.data["source_id"]: r.data for r in result.to_evidence_records()}
    assert by_type["urn:acme-com:service:Volume:1"]["model"] == "Widget 3000"


async def test_two_descriptions_that_say_the_same_are_one_record():
    again = f"http://{IP}:9198/player.xml"
    result = await _scanned(
        [_answer(PLAYER_URN, PLAYER), _answer(PLAYER_URN, again)],
        {PLAYER: DOCUMENTS[PLAYER], again: DOCUMENTS[PLAYER]},
    )
    assert len(result.to_evidence_records()) == 1


async def test_the_addresses_one_device_may_announce_are_capped():
    scanner = SSDPScanner()
    for n in range(MAX_DESCRIPTIONS_PER_IP * 4):
        scanner._process_response(_answer(PLAYER_URN, f"http://{IP}:{9000 + n}/d.xml"), IP)
    asked, serving = _serving({})
    with serving:
        await scanner._fetch_descriptions()
    assert len(asked) == MAX_DESCRIPTIONS_PER_IP


async def test_every_devices_first_description_is_asked_for_before_any_second():
    """A device that announces several must not use up the time another's
    only one needed."""
    scanner = SSDPScanner()
    for answer in ANSWERS:
        scanner._process_response(answer, IP)
    other = "http://10.77.0.61:80/only.xml"
    scanner._process_response(_answer(PLAYER_URN, other), "10.77.0.61")
    asked, serving = _serving({})
    with serving:
        await scanner._fetch_descriptions()
    assert asked == [REMOTE, other, PLAYER]


async def test_the_audit_reads_each_description_and_asks_each_ones_web_server():
    ssdp = SSDPScanner(capture=True)
    for answer in ANSWERS:
        ssdp._process_response(answer, IP)
    check = NetworkCheck(DiscoveryEngine(), IP, IP, source_ip="")
    check._ssdp = ssdp
    web, _tls = check._web_targets()
    assert {7676: "http", 9197: "http"}.items() <= web.items()

    async def fetch(url, **_kwargs):
        return "HTTP/1.1 200 OK", DOCUMENTS[url]

    with patch("openavc.discovery.ssdp_scanner._http_fetch", side_effect=fetch):
        assert await ssdp.fetch_description(IP) is True
    check._read_listeners()
    said = check.footprint.ssdp
    assert (said["model_name"], said["location"]) == ("Widget 3000", PLAYER)
    assert [(d["location"], d["model_name"], d["device_types"]) for d in said["descriptions"]] == [
        (PLAYER, "Widget 3000", [ROOT, PLAYER_URN]),
        (REMOTE, "Board-7", [ROOT, REMOTE_URN]),
    ]
    assert said["descriptions"][1]["description_xml"] == DOCUMENTS[REMOTE]
