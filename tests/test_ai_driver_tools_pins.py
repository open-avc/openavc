"""The AI's driver tools, pinned where nothing else looked.

Each passes on the code as it is, so a restructure that changes an answer, a
write or a fetch fails here:

- The community catalog: how a free-text query scores an entry (each field's
  weight; several words found only when each one is, scored word by word and
  as a whole), the filters, the ranking, the limit and how a bad one is read, the
  lean entry a search answers with, every entry's download address (built
  into the answer, never written into the server's copy), one driver's full
  entry, and the exact manufacturer and model lookup over ``devices.json``
  (rows for the same model added together). The tools read the server's one
  copy of each file (``api/driver_catalog.py``), the copy Browse Drivers
  reads: kept for ten minutes, a failed fetch tried once more, a stale copy
  answered when that fails too, and a catalog that cannot be read, or holds
  no list, answered as one that could not be fetched.
- ``get_installed_drivers`` with no engine or no driver folder (its rows are
  Installed's, held in ``test_driver_file_identity.py``).
- ``create_driver_definition`` and ``update_driver_definition``: a definition
  with no id (every other outcome is the Driver Builder's, held door for door
  in ``test_driver_definition_routes_pins.py``; the checker's issue records
  they answer with are ``test_ai_driver_definition_issues.py``'s).
- ``test_driver_command``: the Builder's raw TCP probe, answered in the AI's
  shape: what it sends, answers and closes on each way out, and the port a
  connected device holds.

The network is never touched: ``httpx.AsyncClient.get`` and the TCP transport
are replaced. An invented device throughout.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from openavc.api import driver_catalog
from openavc.api.routes.drivers import get_community_drivers
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.cloud.tool_declarations import TOOLS
from openavc.cloud.tools.catalog_tools import _lean_driver_entry, _score_driver_match
from openavc.discovery import community_index
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import (
    list_registered_drivers,
    register_driver,
    unregister_driver,
)

BASE = "https://raw.githubusercontent.com/open-avc/openavc-drivers/main"


class _AcmePython(BaseDriver):
    """A Python-format driver: registered, with no definition file."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_other", "name": "Acme Other", "transport": "tcp",
        "commands": {}, "state_variables": {},
    }

    async def connect(self) -> None:
        return None

    async def disconnect(self) -> None:
        return None

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


def _handler() -> AIToolHandler:
    return AIToolHandler(MagicMock(), MagicMock(), MagicMock())


@pytest.fixture(autouse=True)
def _no_catalog_yet(monkeypatch):
    """Each test starts with no copy of the catalog on this server, and a
    failed fetch is tried again at once rather than after two seconds."""
    monkeypatch.setattr(driver_catalog, "_index_cache", None)
    monkeypatch.setattr(driver_catalog, "_devices_cache", None)
    monkeypatch.setattr(community_index, "_RETRY_DELAY_SECONDS", 0)


class _Web:
    """Stands in for GitHub: a body (or an exception) per path, every GET recorded."""

    def __init__(self, monkeypatch, bodies: dict[str, Any]) -> None:
        self.bodies = bodies
        self.fetched: list[str] = []
        web = self

        async def get(client, url, *args, **kwargs):
            web.fetched.append(str(url))
            body = web.bodies[str(url).rsplit("/", 1)[1]]
            if isinstance(body, BaseException):
                raise body
            request = httpx.Request("GET", url)
            if isinstance(body, tuple):
                status, content = body
                return httpx.Response(status, content=content, request=request)
            return httpx.Response(200, json=body, request=request)

        monkeypatch.setattr(httpx.AsyncClient, "get", get)


def _entry(driver_id: str, **fields: Any) -> dict[str, Any]:
    return {"id": driver_id, "file": f"utility/{driver_id}.avcdriver", **fields}


INDEX = {
    "drivers": [
        _entry(
            "acme_widget", name="Acme Widget Pro", manufacturer="Acme", category="switcher",
            transport="tcp", description="Controls the widget line", tags=["widget", "lan", 5],
            compatible_models=[{"models": ["WX-100", 7]}, {}], help={"overview": "x"},
            source_url="https://example.invalid/acme", files={"a": "b"}, version="1.0.0",
        ),
        _entry("acme_gadget", name="Acme Gadget", manufacturer="Acme", category="display", transport="http"),
        _entry("zeta_widget", name="Zeta", manufacturer="Zeta", category="switcher", transport="TCP"),
        {"id": "nofile_widget", "name": "No File", "manufacturer": "Nofile", "category": "utility"},
    ],
}


# --- scoring and the lean entry -----------------------------------------------------


DRV = INDEX["drivers"][0]


@pytest.mark.parametrize(("query", "score"), [
    ("", 1),
    ("acme", 100 + 30 + 30 + 20),
    ("acme_widget", 100 + 30),
    ("widget", 30 + 20 + 15 + 5 + 3),
    ("wx-100", 25),
    ("lan", 15 + 5),
    ("pro", 20),
    ("line", 3),
    ("zzz", 0),
])
def test_how_a_query_scores_an_entry(query, score):
    assert _score_driver_match(DRV, query) == score


@pytest.mark.parametrize(("query", "score"), [
    # Every word found somewhere: each word's own score, plus the whole
    # query's, so the words written together outrank the same words apart.
    ("acme pro", 0 + (100 + 30 + 30 + 20) + 20),
    ("pro acme", 0 + 20 + (100 + 30 + 30 + 20)),
    ("acme widget", 20 + (100 + 30 + 30 + 20) + (30 + 20 + 15 + 5 + 3)),
    ("widget wx-100", 0 + (30 + 20 + 15 + 5 + 3) + 25),
    ("  acme \t pro ", 0 + (100 + 30 + 30 + 20) + 20),
    # One word in no field: no match at all.
    ("acme zzz", 0),
    ("zzz acme", 0),
])
def test_how_several_words_score_an_entry(query, score):
    assert _score_driver_match(DRV, query) == score


@pytest.mark.parametrize("word", ["acme_", "widget p", "acm", "the wid", "lan", "wx-1", "contro"])
def test_a_word_the_search_rule_finds_always_scores(word):
    """The rule decides what is found; the weights rank it. A field the rule
    reads and the weights do not would find an entry that then scores 0."""
    assert _score_driver_match(DRV, word) > 0


def test_an_entry_with_no_fields_scores_nothing():
    assert _score_driver_match({}, "acme") == 0
    assert _score_driver_match(
        {"id": None, "tags": None, "compatible_models": [{"models": None}]}, "acme",
    ) == 0


def test_the_lean_entry_keeps_what_picks_a_driver():
    lean = _lean_driver_entry({**DRV, "download_url": "u", "ports": [23], "deprecated": True})
    assert lean == {
        "id": "acme_widget", "name": "Acme Widget Pro", "manufacturer": "Acme", "category": "switcher",
        "version": "1.0.0", "transport": "tcp", "description": "Controls the widget line",
        "file": "utility/acme_widget.avcdriver", "ports": [23], "tags": ["widget", "lan", 5],
        "deprecated": True, "download_url": "u",
    }


# --- search_community_drivers ---------------------------------------------------------


async def test_search_with_no_catalog(monkeypatch):
    _Web(monkeypatch, {"index.json": httpx.ConnectError("offline")})
    assert await _handler()._search_community_drivers({"query": "acme"}) == {
        "drivers": [], "total": 0, "error": "Failed to fetch community index",
    }


async def test_search_with_no_query_lists_by_id(monkeypatch):
    _Web(monkeypatch, {"index.json": INDEX})

    answer = await _handler()._search_community_drivers({})

    assert [d["id"] for d in answer["drivers"]] == ["acme_gadget", "acme_widget", "nofile_widget", "zeta_widget"]
    assert (answer["total"], answer["returned"], answer["truncated"], answer["error"]) == (4, 4, False, None)
    assert answer["drivers"][1] == _lean_driver_entry(
        {**DRV, "download_url": f"{BASE}/utility/acme_widget.avcdriver"},
    )


async def test_search_ranks_by_score_then_id_and_drops_misses(monkeypatch):
    _Web(monkeypatch, {"index.json": INDEX})

    answer = await _handler()._search_community_drivers({"query": "  Widget "})

    # acme_widget 73; nofile_widget and zeta_widget 30 each (the id only), so
    # by id; acme_gadget never mentions it.
    assert [d["id"] for d in answer["drivers"]] == ["acme_widget", "nofile_widget", "zeta_widget"]


@pytest.mark.parametrize(("query", "ids"), [
    # The words are in the entry, never side by side: "Acme" (the
    # manufacturer) and "Pro" (the end of the name).
    ("acme pro", ["acme_widget"]),
    ("Pro Acme", ["acme_widget"]),
    # Two fields: the manufacturer, and a model.
    ("acme wx-100", ["acme_widget"]),
    # Every word in each entry found, the better match first.
    ("acme gadget", ["acme_gadget"]),
    ("widget acme", ["acme_widget"]),
    ("acme tuner", []),
])
async def test_search_finds_every_word_wherever_each_is(monkeypatch, query, ids):
    _Web(monkeypatch, {"index.json": INDEX})

    answer = await _handler()._search_community_drivers({"query": query})

    assert [d["id"] for d in answer["drivers"]] == ids
    assert answer["total"] == len(ids)


@pytest.mark.parametrize(("sent", "ids"), [
    ({"category": " SWITCHER "}, ["acme_widget", "zeta_widget"]),
    ({"manufacturer": "acme"}, ["acme_gadget", "acme_widget"]),
    ({"transport": "tcp"}, ["acme_widget", "zeta_widget"]),
    ({"category": "switcher", "manufacturer": "Zeta"}, ["zeta_widget"]),
    ({"category": None, "manufacturer": None, "transport": None, "query": None}, [
        "acme_gadget", "acme_widget", "nofile_widget", "zeta_widget",
    ]),
    ({"transport": "serial"}, []),
    ({"query": "acme", "category": "display"}, ["acme_gadget"]),
])
async def test_search_filters(monkeypatch, sent, ids):
    _Web(monkeypatch, {"index.json": INDEX})
    answer = await _handler()._search_community_drivers(sent)
    assert [d["id"] for d in answer["drivers"]] == ids


@pytest.mark.parametrize(("limit", "returned"), [
    (2, 2), ("3", 3), (0, 1), (-5, 1), (500, 4), ("many", 4), (None, 4), (2.9, 2),
])
async def test_search_limit(monkeypatch, limit, returned):
    _Web(monkeypatch, {"index.json": INDEX})

    answer = await _handler()._search_community_drivers({"limit": limit})

    assert (answer["returned"], answer["total"], answer["truncated"]) == (returned, 4, returned < 4)


async def test_search_limit_defaults_to_twenty_five(monkeypatch):
    many = {"drivers": [_entry(f"acme_{n:02d}") for n in range(30)]}
    _Web(monkeypatch, {"index.json": many})

    answer = await _handler()._search_community_drivers({})

    assert (answer["returned"], answer["total"], answer["truncated"]) == (25, 30, True)


async def test_search_answers_at_most_a_hundred(monkeypatch):
    _Web(monkeypatch, {"index.json": {"drivers": [_entry(f"acme_{n:03d}") for n in range(130)]}})
    assert (await _handler()._search_community_drivers({"limit": 1000}))["returned"] == 100


# --- the server's copy of the index ------------------------------------------------------


def _search_ids(answer: dict) -> list:
    return [d["id"] for d in answer["drivers"]]


async def test_every_entry_with_a_file_answers_its_download_address(monkeypatch):
    _Web(monkeypatch, {"index.json": INDEX})

    answer = await _handler()._search_community_drivers({})

    assert {d["id"]: d.get("download_url") for d in answer["drivers"]} == {
        "acme_widget": f"{BASE}/utility/acme_widget.avcdriver",
        "acme_gadget": f"{BASE}/utility/acme_gadget.avcdriver",
        "zeta_widget": f"{BASE}/utility/zeta_widget.avcdriver",
        "nofile_widget": None,
    }
    # Built into the answer: the copy Browse Drivers lists is as fetched.
    assert [d.get("download_url") for d in driver_catalog.index_cache().cached()] == [None] * 4


async def test_a_list_shaped_index_is_read_too(monkeypatch):
    web = _Web(monkeypatch, {"index.json": [_entry("acme_widget")]})

    assert _search_ids(await _handler()._search_community_drivers({})) == ["acme_widget"]
    assert web.fetched == [f"{BASE}/index.json"]


async def test_the_ai_answers_the_catalog_browse_drivers_just_fetched(monkeypatch):
    web = _Web(monkeypatch, {"index.json": INDEX})
    handler = _handler()
    assert await handler._get_community_driver_detail({"driver_id": "acme_new"}) == {
        "error": "Driver 'acme_new' not found in community catalog",
    }

    web.bodies["index.json"] = {"drivers": [*INDEX["drivers"], _entry("acme_new")]}
    await get_community_drivers(refresh=True)

    assert (await handler._get_community_driver_detail({"driver_id": "acme_new"}))["id"] == "acme_new"
    assert len(web.fetched) == 2


async def test_browse_drivers_and_the_ai_share_one_fetch(monkeypatch):
    web = _Web(monkeypatch, {"index.json": INDEX})

    await get_community_drivers()
    await _handler()._search_community_drivers({"query": "acme"})
    await _handler()._get_community_driver_detail({"driver_id": "acme_widget"})

    assert len(web.fetched) == 1


async def test_the_index_is_kept_for_ten_minutes(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    web = _Web(monkeypatch, {"index.json": INDEX})
    handler = _handler()

    await handler._search_community_drivers({})
    now[0] += 599
    assert len(_search_ids(await handler._search_community_drivers({}))) == 4
    assert len(web.fetched) == 1

    now[0] += 2
    web.bodies["index.json"] = {"drivers": [_entry("acme_new")]}
    assert _search_ids(await handler._search_community_drivers({})) == ["acme_new"]
    assert len(web.fetched) == 2


# A request that fails is tried once more; an answer that arrives but is not
# JSON is not asked for again.
FAILED_FETCHES = [
    (httpx.ConnectError("offline"), 2), (OSError("no route"), 2), ((503, b"down"), 2),
    ((200, b"<html>"), 1),
]


@pytest.mark.parametrize(("failure", "requests"), FAILED_FETCHES)
async def test_a_failed_fetch_answers_the_stale_copy(monkeypatch, failure, requests):
    now = [1_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    web = _Web(monkeypatch, {"index.json": INDEX})
    handler = _handler()
    await handler._search_community_drivers({})

    now[0] += 3600
    web.bodies["index.json"] = failure
    answer = await handler._search_community_drivers({})
    assert (len(answer["drivers"]), answer["error"]) == (4, None)
    assert len(web.fetched) == 1 + requests
    # The stale copy keeps its age: the next call tries again.
    await handler._search_community_drivers({})
    assert len(web.fetched) == 1 + 2 * requests


@pytest.mark.parametrize(("failure", "requests"), FAILED_FETCHES)
async def test_a_failed_fetch_with_no_copy_is_answered_as_one(monkeypatch, failure, requests):
    web = _Web(monkeypatch, {"index.json": failure})

    assert await _handler()._search_community_drivers({}) == {
        "drivers": [], "total": 0, "error": "Failed to fetch community index",
    }
    assert len(web.fetched) == requests


async def test_an_empty_catalog_is_answered_as_empty(monkeypatch):
    _Web(monkeypatch, {"index.json": {"drivers": []}})

    answer = await _handler()._search_community_drivers({"query": "acme"})

    assert (answer["drivers"], answer["total"], answer["error"]) == ([], 0, None)


# --- get_community_driver_detail ------------------------------------------------------------


async def test_detail_answers_the_whole_entry(monkeypatch):
    _Web(monkeypatch, {"index.json": INDEX})

    answer = await _handler()._get_community_driver_detail({"driver_id": " acme_widget "})

    assert answer == {**DRV, "download_url": f"{BASE}/utility/acme_widget.avcdriver"}


async def test_detail_of_an_entry_with_no_file(monkeypatch):
    _Web(monkeypatch, {"index.json": INDEX})

    answer = await _handler()._get_community_driver_detail({"driver_id": "nofile_widget"})

    assert answer == INDEX["drivers"][3]


async def test_detail_refusals(monkeypatch):
    web = _Web(monkeypatch, {"index.json": INDEX})
    handler = _handler()
    assert await handler._get_community_driver_detail({}) == {"error": "driver_id is required"}
    assert await handler._get_community_driver_detail({"driver_id": "  "}) == {"error": "driver_id is required"}
    assert web.fetched == []
    assert await handler._get_community_driver_detail({"driver_id": "acme_ghost"}) == {
        "error": "Driver 'acme_ghost' not found in community catalog",
    }


async def test_detail_with_no_catalog(monkeypatch):
    _Web(monkeypatch, {"index.json": httpx.ConnectError("offline")})
    assert await _handler()._get_community_driver_detail({"driver_id": "acme_widget"}) == {
        "error": "Failed to fetch community index",
    }


async def test_detail_answers_a_copy_of_the_entry(monkeypatch):
    _Web(monkeypatch, {"index.json": INDEX})
    handler = _handler()

    answer = await handler._get_community_driver_detail({"driver_id": "nofile_widget"})
    answer["name"] = "Changed"

    assert (await handler._get_community_driver_detail({"driver_id": "nofile_widget"}))["name"] == "No File"


# --- find_driver_for_device ------------------------------------------------------------------


DEVICES = {
    "devices": [
        {"manufacturer": "Acme", "model": "WX-100", "drivers": [
            {"id": "acme_widget", "confidence": "verified", "notes": "Firmware 2+"},
        ]},
        {"manufacturer": "ACME", "model": "wx-100", "drivers": [{"id": "acme_generic"}]},
        {"manufacturer": "Acme", "model": "WX-200", "drivers": [{"id": "acme_widget"}]},
        {"manufacturer": "Acme", "model": "WX-300", "drivers": None},
        {"model": "WX-100", "drivers": [{"id": "orphan"}]},
    ],
}


async def test_find_adds_up_every_row_for_the_model(monkeypatch):
    web = _Web(monkeypatch, {"devices.json": DEVICES})

    answer = await _handler()._find_driver_for_device({"manufacturer": " acme ", "model": "Wx-100 "})

    assert answer == {
        "manufacturer": "acme",
        "model": "Wx-100",
        "matches": [
            {"driver_id": "acme_widget", "confidence": "verified", "notes": "Firmware 2+"},
            {"driver_id": "acme_generic", "confidence": "untested", "notes": None},
        ],
        "error": None,
    }
    assert web.fetched == [f"{BASE}/devices.json"]


async def test_find_reads_one_copy_for_ten_minutes(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    web = _Web(monkeypatch, {"devices.json": DEVICES["devices"]})
    handler = _handler()

    await handler._find_driver_for_device({"manufacturer": "Acme", "model": "WX-300"})
    now[0] += 599
    answer = await _handler()._find_driver_for_device({"manufacturer": "Acme", "model": "WX-200"})
    assert answer["matches"] == [{"driver_id": "acme_widget", "confidence": "untested", "notes": None}]
    assert len(web.fetched) == 1

    now[0] += 2
    web.bodies["devices.json"] = [{"manufacturer": "Acme", "model": "WX-200", "drivers": [{"id": "acme_new"}]}]
    answer = await handler._find_driver_for_device({"manufacturer": "Acme", "model": "WX-200"})
    assert [m["driver_id"] for m in answer["matches"]] == ["acme_new"]
    assert len(web.fetched) == 2


@pytest.mark.parametrize(("failure", "requests"), FAILED_FETCHES)
async def test_find_answers_the_stale_copy_when_a_fetch_fails(monkeypatch, failure, requests):
    now = [1_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    web = _Web(monkeypatch, {"devices.json": DEVICES})
    handler = _handler()
    await handler._find_driver_for_device({"manufacturer": "Acme", "model": "WX-200"})

    now[0] += 3600
    web.bodies["devices.json"] = failure
    answer = await handler._find_driver_for_device({"manufacturer": "Acme", "model": "WX-200"})

    assert (answer["matches"], answer["error"]) == (
        [{"driver_id": "acme_widget", "confidence": "untested", "notes": None}], None,
    )
    assert len(web.fetched) == 1 + requests


async def test_find_with_no_match(monkeypatch):
    _Web(monkeypatch, {"devices.json": DEVICES})
    answer = await _handler()._find_driver_for_device({"manufacturer": "Acme", "model": "WX-300"})
    assert answer == {"manufacturer": "Acme", "model": "WX-300", "matches": [], "error": None}


@pytest.mark.parametrize("sent", [{}, {"manufacturer": "Acme"}, {"model": "WX-100"}, {"manufacturer": " ", "model": "x"}])
async def test_find_needs_both(monkeypatch, sent):
    web = _Web(monkeypatch, {"devices.json": DEVICES})
    assert await _handler()._find_driver_for_device(sent) == {
        "matches": [], "error": "manufacturer and model are required",
    }
    assert web.fetched == []


@pytest.mark.parametrize(("failure", "requests"), FAILED_FETCHES)
async def test_find_with_no_catalog(monkeypatch, caplog, failure, requests):
    caplog.set_level(logging.WARNING)
    web = _Web(monkeypatch, {"devices.json": failure})

    answer = await _handler()._find_driver_for_device({"manufacturer": "Acme", "model": "WX-100"})

    assert answer == {"matches": [], "error": "Failed to fetch the community device catalog"}
    assert len(web.fetched) == requests
    # Why goes to the log, never into the answer.
    assert [r.getMessage() for r in caplog.records if "devices.json" in r.getMessage()]


# --- get_installed_drivers ---------------------------------------------------------------------


async def test_installed_drivers_without_an_engine_or_a_folder(tmp_path):
    handler = _handler()
    handler._get_engine = lambda: None
    assert await handler._get_installed_drivers({}) == {"drivers": []}
    handler._get_engine = lambda: object()
    handler._get_driver_repo_dir = lambda: tmp_path / "absent"
    assert await handler._get_installed_drivers({}) == {"drivers": []}


# --- driver definitions ----------------------------------------------------------------------------


@pytest.mark.parametrize("tool", ["_create_driver_definition", "_update_driver_definition"])
@pytest.mark.parametrize(
    "sent",
    [{}, {"definition": {"name": "x"}}, {"definition": {"id": ""}}, {"definition": {"id": 7}},
     {"definition": ["id"]}],
    ids=["no definition", "no id", "an empty id", "an id that is not text", "not a mapping"],
)
async def test_a_definition_with_no_id_is_refused_before_anything_is_read(tool, sent, monkeypatch):
    def unread():
        raise AssertionError("the driver library was read")

    monkeypatch.setattr("openavc.api.routes.driver_definitions._get_driver_dirs", unread)

    assert await getattr(_handler(), tool)({"driver_id": "acme_yaml", **sent}) == {
        "error": "Driver definition must have an 'id' field",
    }


# --- test_driver_command ------------------------------------------------------------------------


class _Transport:
    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.sent: list[tuple[bytes, Any]] = []
        self.closed = 0

    async def send_and_wait(self, data: bytes, timeout: Any = None) -> bytes:
        self.sent.append((data, timeout))
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply

    async def close(self) -> None:
        self.closed += 1


@pytest.fixture
def tcp(monkeypatch):
    made: list[dict[str, Any]] = []
    holder: dict[str, Any] = {"transport": _Transport(b"PWR=1\xff")}

    async def create(**kwargs: Any):
        made.append(kwargs)
        if isinstance(holder["transport"], BaseException):
            raise holder["transport"]
        return holder["transport"]

    monkeypatch.setattr("openavc.transport.tcp.TCPTransport.create", create)
    return made, holder


async def test_raw_command_sends_the_decoded_text(tcp):
    """At the Builder probe's defaults (port 23, a carriage return ending the
    reply, 5 seconds), and a reply that is not text answered in hex, as the
    Builder's test panel shows it."""
    made, holder = tcp

    answer = await _handler()._test_driver_command({"host": "192.0.2.50", "command_string": "PWR?\\r"})

    assert answer == {"success": True, "error": None, "response": "5057523d31ff"}
    assert [(k["host"], k["port"], k["delimiter"], k["timeout"]) for k in made] == [
        ("192.0.2.50", 23, b"\r", 5),
    ]
    assert holder["transport"].sent == [(b"PWR?\r", 5)]
    assert holder["transport"].closed == 1


async def test_raw_command_takes_its_port_delimiter_and_timeout(tcp):
    made, holder = tcp

    await _handler()._test_driver_command({
        "host": "192.0.2.50", "port": 4000, "command_string": "X", "delimiter": "\\x03", "timeout": 2,
    })

    assert [(k["port"], k["delimiter"], k["timeout"]) for k in made] == [(4000, b"\x03", 2)]
    assert holder["transport"].sent == [(b"X", 2)]


async def test_raw_command_reads_a_timeout_sent_as_text(tcp):
    made, _holder = tcp

    await _handler()._test_driver_command({"host": "192.0.2.50", "command_string": "X", "timeout": "3"})

    assert [k["timeout"] for k in made] == [3.0]


@pytest.mark.parametrize(("timeout", "error"), [
    ("soon", "timeout: Input should be a valid number, unable to parse string as a number"),
    (0, "timeout: Input should be greater than 0"),
    (61, "timeout: Input should be less than or equal to 60"),
    (float("nan"), "timeout: Input should be less than or equal to 60"),
])
async def test_raw_command_takes_the_probe_s_timeouts_only(tcp, timeout, error):
    """The Builder's probe waits more than 0 and at most 60 seconds; any
    other wait is refused, naming the field, and nothing is dialled."""
    made, _holder = tcp

    answer = await _handler()._test_driver_command(
        {"host": "192.0.2.50", "command_string": "X", "timeout": timeout},
    )

    assert answer == {"success": False, "error": error, "response": None}
    assert made == []


@pytest.mark.parametrize(("reply", "error"), [
    (TimeoutError(), "Timeout waiting for response"),
    (ConnectionError("reset by peer"), "reset by peer"),
    (OSError("broken pipe"), "broken pipe"),
])
async def test_raw_command_failures_still_close(tcp, reply, error):
    _made, holder = tcp
    holder["transport"] = _Transport(reply)

    answer = await _handler()._test_driver_command({"host": "192.0.2.50", "command_string": "X"})

    assert answer == {"success": False, "error": error, "response": None}
    assert holder["transport"].closed == 1


async def test_raw_command_answers_within_what_its_row_declares(tcp, monkeypatch):
    """The timeout bounds the connect and the reply each, so a device slow to
    do both could take twice the declared time. The cloud waits only that
    long, so the whole test ends inside it, with the connection closed."""
    row = TOOLS["test_driver_command"]
    monkeypatch.setitem(TOOLS, "test_driver_command", replace(row, answer_within_seconds=0.1))
    _made, holder = tcp
    slow = holder["transport"] = _Transport(b"")

    async def answers_too_late(data: bytes, timeout: Any = None) -> bytes:
        await asyncio.sleep(timeout)
        return b"LATE"

    slow.send_and_wait = answers_too_late

    answer = await _handler()._test_driver_command(
        {"host": "192.0.2.50", "command_string": "X", "timeout": 1},
    )

    assert answer == {"success": False, "error": "Timeout waiting for response", "response": None}
    assert slow.closed == 1


async def test_raw_command_that_cannot_connect(tcp):
    _made, holder = tcp
    holder["transport"] = ConnectionError("Connection refused")

    answer = await _handler()._test_driver_command({"host": "192.0.2.50", "command_string": "X"})

    assert answer == {"success": False, "error": "Connection refused", "response": None}


@pytest.mark.parametrize(("field", "named"), [
    ("command_string", "command"), ("delimiter", "message delimiter"),
])
async def test_raw_command_with_a_truncated_escape_is_refused_before_dialing(tcp, field, named):
    """A truncated escape is refused in the probe's words, naming which text
    it is in, and nothing is dialled."""
    made, _holder = tcp
    sent = {"host": "192.0.2.50", "command_string": "PWR?", field: "PWR\\x"}

    answer = await _handler()._test_driver_command(sent)

    assert answer == {
        "success": False,
        "error": (
            f"The {named} 'PWR\\x' has an incomplete backslash escape. Write a byte as \\x "
            "and two hex digits, such as \\x0D, and a backslash itself as \\\\."
        ),
        "response": None,
    }
    assert made == []


@pytest.mark.parametrize("sent", [{"host": "192.0.2.50"}, {"command_string": "X"}, {"host": "", "command_string": "X"}])
async def test_raw_command_needs_a_host_and_text(tcp, sent):
    made, _holder = tcp
    assert await _handler()._test_driver_command(sent) == {
        "success": False, "error": "host and command_string are required", "response": None,
    }
    assert made == []


class _Devices:
    """A device manager whose ``network_connections`` (the ports held on the
    network, which the raw command asks) is ``connections``."""

    def __init__(self, connections: Any) -> None:
        self.network_connections = connections


class _Engine:
    def __init__(self, devices: Any) -> None:
        self.devices = devices


@pytest.mark.parametrize("devices", [object(), _Devices(None)])
async def test_raw_command_with_no_connected_list_dials(tcp, devices):
    made, _holder = tcp
    handler = _handler()
    handler._get_engine = lambda: _Engine(devices)

    answer = await handler._test_driver_command({"host": "192.0.2.50", "command_string": "X"})

    assert answer["success"] is True
    assert len(made) == 1


async def test_raw_command_dials_when_the_connected_list_cannot_be_read(tcp, caplog):
    made, _holder = tcp

    def broken():
        raise RuntimeError("manager gone")

    handler = _handler()
    handler._get_engine = lambda: _Engine(_Devices(broken))

    answer = await handler._test_driver_command({"host": "192.0.2.50", "command_string": "X"})

    assert answer["success"] is True
    assert len(made) == 1
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR] == [
        "Could not read the project's connected devices",
    ]


async def test_raw_command_with_a_port_that_is_not_a_number_is_refused(tcp):
    made, _holder = tcp
    asked: list[Any] = []

    def live():
        asked.append(True)
        return []

    handler = _handler()
    handler._get_engine = lambda: _Engine(_Devices(live))

    answer = await handler._test_driver_command(
        {"host": "192.0.2.50", "port": "telnet", "command_string": "X"},
    )

    assert answer == {"success": False, "error": "Invalid TCP port: 'telnet'", "response": None}
    assert asked == []
    assert made == []


async def test_raw_command_with_nothing_connected_dials(tcp):
    made, _holder = tcp
    handler = _handler()
    handler._get_engine = lambda: _Engine(_Devices(lambda: []))

    answer = await handler._test_driver_command({"host": "192.0.2.50", "port": "4000", "command_string": "X"})

    assert answer["success"] is True
    assert [k["port"] for k in made] == [4000]


# --- the simple reads -----------------------------------------------------------------------------


async def test_list_drivers_answers_the_registry():
    register_driver(_AcmePython)
    try:
        answer = await _handler()._list_drivers({})
        assert answer == list_registered_drivers()
        assert "acme_other" in [d["id"] for d in answer]
    finally:
        unregister_driver("acme_other")


def test_tags_and_models_that_are_not_text_never_match():
    assert _score_driver_match(DRV, "5") == 0
    assert _score_driver_match(DRV, "7") == 0


async def test_search_filters_compare_whole_values_in_any_case(monkeypatch):
    _Web(monkeypatch, {"index.json": {"drivers": [
        _entry("acme_one", category="Switcher", manufacturer="ACME", transport="Tcp"),
        _entry("acme_two", category="switcher-pro", manufacturer="AcmePro", transport="tcp+tls"),
        _entry("acme_three"),
    ]}})
    handler = _handler()

    for sent in ({"category": "switcher"}, {"manufacturer": "acme"}, {"transport": "TCP"}):
        answer = await handler._search_community_drivers(sent)
        assert [d["id"] for d in answer["drivers"]] == ["acme_one"], sent


@pytest.mark.parametrize("limit", ["many", None, [3], {}])
async def test_search_reads_a_limit_it_cannot_parse_as_twenty_five(monkeypatch, limit):
    _Web(monkeypatch, {"index.json": {"drivers": [_entry(f"acme_{n:02d}") for n in range(30)]}})

    answer = await _handler()._search_community_drivers({"limit": limit})

    assert (answer["returned"], answer["truncated"]) == (25, True)


# --- a catalog of the wrong shape ------------------------------------------------------
#
# The catalog is published data: an entry of the wrong shape is skipped, and a
# file whose list is not a list answers as a catalog that could not be fetched.


@pytest.mark.parametrize("index", [{"drivers": 5}, "abc", {"drivers": {"id": "acme_widget"}}])
async def test_an_index_whose_list_is_not_a_list_is_a_failed_fetch(monkeypatch, index):
    _Web(monkeypatch, {"index.json": index})
    handler = _handler()

    assert await handler._search_community_drivers({"query": "acme"}) == {
        "drivers": [], "total": 0, "error": "Failed to fetch community index",
    }
    assert await handler._get_community_driver_detail({"driver_id": "acme_widget"}) == {
        "error": "Failed to fetch community index",
    }


async def test_index_entries_of_the_wrong_shape_are_skipped(monkeypatch):
    _Web(monkeypatch, {"index.json": {"drivers": [
        "abc", 5, None, ["acme_list"],
        _entry("acme_named", name=5, manufacturer=["Acme"], file=["x"]),
        _entry(["acme_listed_id"], name="Acme Listed"),
        _entry("acme_models", compatible_models="WX-1", tags="widget"),
        _entry("acme_rows", compatible_models=["WX-2", {"models": "WX-3"}, {"models": ["WX-4"]}]),
        _entry("acme_widget", name="Acme Widget"),
    ]}})
    handler = _handler()

    answer = await handler._search_community_drivers({"query": "acme"})
    # acme_widget's name matches too; the listed id matches only by its name.
    assert [d["id"] for d in answer["drivers"]] == [
        "acme_widget", "acme_models", "acme_named", "acme_rows", ["acme_listed_id"],
    ]
    assert "download_url" not in answer["drivers"][2]
    found = await handler._search_community_drivers({"query": "wx-4"})
    assert [d["id"] for d in found["drivers"]] == ["acme_rows"]
    assert (await handler._get_community_driver_detail({"driver_id": "acme_widget"}))["name"] == "Acme Widget"


@pytest.mark.parametrize("devices", [{"devices": 5}, "abc", {"devices": {"model": "WX-100"}}])
async def test_a_device_list_that_is_not_a_list_is_a_failed_fetch(monkeypatch, devices):
    _Web(monkeypatch, {"devices.json": devices})

    answer = await _handler()._find_driver_for_device({"manufacturer": "Acme", "model": "WX-100"})

    assert answer == {"matches": [], "error": "Failed to fetch the community device catalog"}


async def test_device_rows_of_the_wrong_shape_are_skipped(monkeypatch):
    _Web(monkeypatch, {"devices.json": {"devices": [
        "abc", 5,
        {"manufacturer": "Acme", "model": 100, "drivers": [{"id": "acme_number"}]},
        {"manufacturer": "Acme", "model": "WX-100", "drivers": "acme_text"},
        {"manufacturer": "Acme", "model": "WX-100", "drivers": ["acme_text", {"id": "acme_widget"}]},
    ]}})

    answer = await _handler()._find_driver_for_device({"manufacturer": "Acme", "model": "WX-100"})

    assert answer["matches"] == [{"driver_id": "acme_widget", "confidence": "untested", "notes": None}]
