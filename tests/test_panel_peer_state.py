"""A panel draws a linked system's state.

A panel that asks for peer state (``isc`` in its namespaces) is sent the
``isc.`` keys its pages name and no other: a peer may share its whole device
state with this system, and a wall tablet that draws three of those values
is sent three. A client that asks for every peer key (an integration, the
Programmer) is sent every one. A page change that names a peer key a panel
was not sent before sends it that key's value at once.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.core.state_filter import KeyFilter, state_for
from openavc.ui.peer_keys import named_peer_keys

PANEL_NAMESPACES = ("device.", "var.", "ui.", "system.", "plugin.", "isc.")


def _label(element_id: str, key: str) -> dict:
    return {"id": element_id, "type": "label", "text": "",
            "bindings": {"show": {"value": {"key": key}}}}


def _write_project(path: Path, elements: list[dict]) -> None:
    placements = {e["id"]: {"x": 0, "y": 0, "w": 20, "h": 10} for e in elements}
    path.write_text(json.dumps({
        "openavc_version": "0.19.0",
        "project": {"id": "p", "name": "Division A"},
        "variables": [], "macros": [], "devices": [], "device_groups": [],
        "connections": {}, "scripts": [], "plugins": {},
        "ui": {"settings": {}, "master_elements": [], "page_groups": [], "pages": [{
            "id": "main", "name": "Main", "elements": elements,
            "layouts": [{"id": "landscape", "orientation": "landscape", "primary": True,
                         "placements": placements, "hidden": []}],
        }]},
    }), encoding="utf-8")


@pytest.fixture
def engine(tmp_path):
    path = tmp_path / "project.avc"
    _write_project(path, [_label("routed", "isc.core.device.matrix.output_3")])
    eng = Engine(str(path))
    eng.project = load_project(eng.project_path)
    eng._running = True
    return eng


class FakeWS:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))


def test_the_peer_keys_a_ui_names_are_every_whole_isc_string_in_it() -> None:
    ui = {"pages": [{"elements": [
        _label("a", "isc.core.var.mode"),
        {"id": "m", "type": "matrix", "matrix_config": {"destinations": [
            {"route_key": "isc.core.device.matrix.output_1"}]}},
        {"id": "v", "type": "label", "visible_when": {"all": [{"key": "isc.core.var.open"}]}},
        # A condition's value the panel reads from its own state.
        {"id": "w", "type": "label", "visible_when": {"all": [{"key": "var.mode", "value": "$isc.core.var.wanted"}]}},
        _label("b", "var.local"),
        {"id": "t", "type": "label", "text": "isc."},
    ]}], "settings": {"idle_page": None}}
    assert named_peer_keys(ui) == {
        "isc.core.var.mode", "isc.core.device.matrix.output_1", "isc.core.var.open", "isc.core.var.wanted",
    }
    assert named_peer_keys(None) == frozenset()


@pytest.mark.asyncio
async def test_a_panel_is_sent_the_peer_keys_its_pages_name_and_no_other(engine) -> None:
    engine.state.set("isc.core.device.matrix.output_3", "laptop", source="isc")
    engine.state.set("isc.core.device.dsp.meter_1", -20, source="isc")
    engine.state.set("var.local", 1)
    panel, integration = FakeWS(), FakeWS()
    engine.ws.add_client(panel, ns_prefixes=KeyFilter(PANEL_NAMESPACES, engine.panel_peer_keys))
    engine.ws.add_client(integration, ns_prefixes=("isc.",))

    every = engine.state.snapshot()
    assert state_for(engine.ws, panel, every) == {
        "isc.core.device.matrix.output_3": "laptop", "var.local": 1,
    }
    assert state_for(engine.ws, integration, every) == {
        "isc.core.device.matrix.output_3": "laptop", "isc.core.device.dsp.meter_1": -20,
    }
    engine.ws.remove_client(panel)
    engine.ws.remove_client(integration)


@pytest.mark.asyncio
async def test_a_panel_hears_only_the_peer_keys_its_pages_name_change(engine) -> None:
    panel, integration = FakeWS(), FakeWS()
    engine.ws.add_client(panel, ns_prefixes=KeyFilter(PANEL_NAMESPACES, engine.panel_peer_keys))
    engine.ws.add_client(integration, ns_prefixes=("isc.",))

    await engine.ws.broadcast({"type": "state.update", "changes": {
        "isc.core.device.matrix.output_3": "doc_cam", "isc.core.device.dsp.meter_1": -18}})
    await engine.ws.broadcast({"type": "state.delete", "keys": [
        "isc.core.device.matrix.output_3", "isc.core.device.dsp.meter_1"]})
    await engine.ws.flush_sends()

    assert panel.sent == [
        {"type": "state.update", "changes": {"isc.core.device.matrix.output_3": "doc_cam"}},
        {"type": "state.delete", "keys": ["isc.core.device.matrix.output_3"]},
    ]
    assert integration.sent == [
        {"type": "state.update", "changes": {
            "isc.core.device.matrix.output_3": "doc_cam", "isc.core.device.dsp.meter_1": -18}},
        {"type": "state.delete", "keys": [
            "isc.core.device.matrix.output_3", "isc.core.device.dsp.meter_1"]},
    ]
    engine.ws.remove_client(panel)
    engine.ws.remove_client(integration)


@pytest.mark.asyncio
async def test_a_page_change_naming_a_new_peer_key_sends_an_open_panel_its_value(engine) -> None:
    engine.state.set("isc.core.var.room_mode", "divided", source="isc")
    panel = FakeWS()
    engine.ws.add_client(panel, ns_prefixes=KeyFilter(PANEL_NAMESPACES, engine.panel_peer_keys))
    assert "isc.core.var.room_mode" not in engine.panel_peer_keys()

    _write_project(Path(engine.project_path), [
        _label("routed", "isc.core.device.matrix.output_3"),
        _label("mode", "isc.core.var.room_mode"),
    ])
    await engine.reload_project()
    await engine.ws.flush_sends()

    kinds = [m["type"] for m in panel.sent]
    assert "ui.definition" in kinds
    after = panel.sent[kinds.index("ui.definition") + 1:]
    assert {"type": "state.update", "changes": {"isc.core.var.room_mode": "divided"}} in after
    engine.ws.remove_client(panel)
    await engine.triggers.stop()


def _snapshot(client, query: str) -> dict:
    with client.websocket_connect(f"/ws?{query}") as sock:
        first = sock.receive_json()
        assert first["type"] == "state.snapshot"
        return first["state"]


def test_the_socket_narrows_only_a_client_that_asks_for_the_named_peer_keys(claimed_engine, tmp_path) -> None:
    """Through the real handler: a room panel asks for `peers=named`; a client
    that asks for `isc` without it is sent every peer key; one that does not
    ask for `isc` is sent none."""
    from tests.panel_access_helpers import loopback_client

    path = tmp_path / "peers.avc"
    _write_project(path, [_label("routed", "isc.core.device.matrix.output_3")])
    claimed_engine.project = load_project(str(path))
    claimed_engine.state.set("isc.core.device.matrix.output_3", "laptop", source="isc")
    claimed_engine.state.set("isc.core.device.dsp.meter_1", -20, source="isc")
    client = loopback_client()

    def peer_keys(query: str) -> set[str]:
        return {key for key in _snapshot(client, query) if key.startswith("isc.")}

    assert peer_keys("client=panel&peers=named&namespaces=var,isc") == {"isc.core.device.matrix.output_3"}
    assert peer_keys("client=panel&namespaces=var,isc") == {
        "isc.core.device.matrix.output_3", "isc.core.device.dsp.meter_1"}
    assert peer_keys("client=panel&peers=named&namespaces=var") == set()
