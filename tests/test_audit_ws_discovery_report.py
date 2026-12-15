"""The device audit report shows what a device answered the WS-Discovery
question with, and names that answer as where a model or name came from."""

from __future__ import annotations

import html

from openavc.audit.identity_sources import identity_sources
from openavc.audit.report import render_summary


def test_the_summary_shows_the_ws_discovery_answer_and_what_it_named():
    fp = {"ws_discovery": {
        "types": ["AcmeCamera", "Device"],
        "fields": {"hardware": "Widget3000", "name": "Lobby Widget"},
        "scopes": ["onvif://www.onvif.org/hardware/Widget3000",
                   "onvif://www.onvif.org/name/Lobby%20Widget"],
        "xaddrs": ["http://10.0.0.50/acme/device_service"],
        "endpoint_reference": "urn:uuid:aw3-0042",
    }}
    reported = {"model": "Widget3000", "device_name": "Lobby Widget"}
    sources = identity_sources(fp, reported)
    assert sources == {"model": "the WS-Discovery answer", "device_name": "the WS-Discovery answer"}

    report = {
        "generator": {}, "session": {"started_at": 1_700_000_000.0, "tester": {}},
        "target": {"address": "10.0.0.50"}, "catalog": {"used": "none"},
        "complete": True, "limits": [], "footprint": fp,
        "device": {"reported": reported, "reported_sources": sources},
        "verdict": {"sentence": "OpenAVC recognizes this device: Acme Camera."},
        "drivers": [],
    }
    page = html.unescape(render_summary(report))
    assert "<h3>WS-Discovery answer</h3>" in page
    assert "<th>Types</th><td>AcmeCamera, Device</td>" in page
    assert "<th>Endpoint</th><td>urn:uuid:aw3-0042</td>" in page
    assert "announced nothing" not in page
