"""A panel approved on the system's plain address stays approved when HTTPS
sends it to the cloud certificate's name.

The browser scopes the approval cookie to the host it was set on, and the
certified name is another host. Each host here has its own client, so its own
cookie jar, the way a tablet's browser keeps them: one shared jar would carry
the cookie across and hide the very thing under test.
"""

from __future__ import annotations

import json
import logging
import re

import pytest
from fastapi.testclient import TestClient

from openavc import tls
from openavc.api.panel_access import cookie_name
from openavc.core import panel_transfer as pt
from openavc.redirects import build_redirect_app
from tests.helpers import make_cloud_cert_pem
from tests.panel_access_helpers import (
    TUNNEL_HEADERS,
    approve_a_device,
    cookie_header,
    lan_client,
    peer_app,
    set_cookie_of,
)

LABEL = "ab12cd34ef56ab78"
ZONE = "i.certtest.invalid"
PLAIN_HOST = "192.168.1.20"
CERTIFIED_HOST = f"192-168-1-20.{LABEL}.{ZONE}"
CERTIFIED_ORIGIN = f"https://{CERTIFIED_HOST}:8443"
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"


@pytest.fixture
def cloud_cert(tmp_path):
    tls.cloud_cert_holder().clear()
    cert_pem, key_pem = make_cloud_cert_pem(LABEL, ZONE)
    tls.install_cloud_cert(tmp_path / "tls", cert_pem, key_pem)
    yield
    tls.cloud_cert_holder().clear()


@pytest.fixture
def approved(claimed_engine, access_mode):
    """A tablet approved over plain HTTP on the system's address: the
    approved cookie value it holds for that address."""
    access_mode("approved")
    return approve_a_device(lan_client(base_url=f"http://{PLAIN_HOST}:8080"), claimed_engine)


def _plain_navigation(engine, value: str | None, path: str = "/panel/"):
    """The tablet loads the panel on the plain HTTP port, now redirecting."""
    headers = {"host": f"{PLAIN_HOST}:8080", "accept": BROWSER_ACCEPT}
    if value is not None:
        headers.update(cookie_header(engine, value))
    return TestClient(build_redirect_app(8443)).get(path, headers=headers, follow_redirects=False)


def _certified_target(page: str) -> str | None:
    """Where the redirect page's script sends the tablet once the certified
    name answers, or None when it builds the plain certified address."""
    match = re.search(r"var certTarget = (.*);", page)
    assert match, "the redirect page no longer names its certified target"
    return json.loads(match.group(1))


def _certified_client() -> TestClient:
    return lan_client(base_url=CERTIFIED_ORIGIN)


def _redeem(url: str, client: TestClient | None = None, **kwargs):
    client = client or _certified_client()
    return client.get(url.removeprefix(CERTIFIED_ORIGIN), follow_redirects=False, **kwargs)


def _transfer_url(engine, value: str) -> str:
    url = _certified_target(_plain_navigation(engine, value).text)
    assert url, "an approved tablet's redirect page carries no transfer"
    return url


# --- the whole move ---


def test_an_approved_tablet_arrives_at_the_certified_name_still_approved(
    claimed_engine, cloud_cert, approved
):
    url = _transfer_url(claimed_engine, approved)
    assert url.startswith(f"{CERTIFIED_ORIGIN}/api/panel/access/transfer?{pt.TRANSFER_QUERY}=")

    certified = _certified_client()
    moved = _redeem(url, certified)
    assert moved.status_code == 302
    assert moved.headers["location"] == f"{CERTIFIED_ORIGIN}/panel/"
    assert moved.headers["cache-control"] == "no-store"
    morsel = set_cookie_of(moved)[cookie_name(claimed_engine.instance_id)]
    assert morsel.value == approved
    assert morsel["secure"]

    check_in = certified.get("/api/panel/access")
    assert check_in.json()["status"] == "approved", check_in.json()
    assert not claimed_engine.panel_devices.list_devices()["pending"]


def test_without_the_transfer_the_certified_name_asks_again(claimed_engine, cloud_cert, approved):
    """The bug itself: the cookie never reaches the certified name."""
    check_in = _certified_client().get("/api/panel/access")
    assert check_in.json()["status"] == "pending"


def test_the_target_keeps_the_path_and_query_the_tablet_asked_for(
    claimed_engine, cloud_cert, approved
):
    page = _plain_navigation(claimed_engine, approved, "/panel/?page=lobby").text
    moved = _redeem(_certified_target(page))
    assert moved.headers["location"] == f"{CERTIFIED_ORIGIN}/panel/?page=lobby"


def test_the_code_goes_only_to_the_certified_name(claimed_engine, cloud_cert, approved):
    """The bare-address fallback already gets the cookie (same host), and the
    reachability probe has nothing to carry."""
    page = _plain_navigation(claimed_engine, approved).text
    code = _certified_target(page).split("=", 1)[1]
    assert page.count(code) == 2  # the script's target and the noscript link
    assert 'fetch(certOrigin + "/api/health"' in page
    assert json.dumps(f"https://{PLAIN_HOST}:8443") in page


# --- what mints nothing ---


def test_no_cookie_mints_nothing(claimed_engine, cloud_cert, approved):
    assert _certified_target(_plain_navigation(claimed_engine, None).text) is None
    assert len(claimed_engine.panel_devices.transfers) == 0


def test_a_pending_cookie_mints_nothing(claimed_engine, cloud_cert, access_mode):
    access_mode("approved")
    first = lan_client(base_url=f"http://{PLAIN_HOST}:8080").get("/api/panel/access")
    pending = set_cookie_of(first)[cookie_name(claimed_engine.instance_id)].value
    assert _certified_target(_plain_navigation(claimed_engine, pending).text) is None


def test_a_request_that_is_not_a_page_load_mints_nothing(claimed_engine, cloud_cert, approved):
    headers = {"host": f"{PLAIN_HOST}:8080", **cookie_header(claimed_engine, approved)}
    resp = TestClient(build_redirect_app(8443)).get(
        "/api/panel/access", headers=headers, follow_redirects=False
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == f"{CERTIFIED_ORIGIN}/api/panel/access"
    assert len(claimed_engine.panel_devices.transfers) == 0


def test_a_failure_to_mint_leaves_the_redirect_as_it_was(
    claimed_engine, cloud_cert, approved, monkeypatch
):
    def broken(*args, **kwargs):
        raise RuntimeError("store unavailable")

    monkeypatch.setattr(claimed_engine.panel_devices.transfers, "mint", broken)
    resp = _plain_navigation(claimed_engine, approved)
    assert resp.status_code == 200
    assert _certified_target(resp.text) is None
    assert json.dumps(CERTIFIED_ORIGIN) in resp.text


def test_without_an_engine_the_redirect_is_as_it_was(cloud_cert):
    from openavc.api import rest

    rest.set_engine(None)
    resp = TestClient(build_redirect_app(8443)).get(
        "/panel/", headers={"host": f"{PLAIN_HOST}:8080", "accept": BROWSER_ACCEPT}
    )
    assert resp.status_code == 200
    assert _certified_target(resp.text) is None


# --- what a code is good for ---


def _assert_no_cookie_and_back_to_the_panel(resp):
    assert resp.status_code == 302
    assert resp.headers["location"] == "/panel/"
    assert resp.headers.get("set-cookie") is None


def test_a_code_is_good_once(claimed_engine, cloud_cert, approved):
    url = _transfer_url(claimed_engine, approved)
    assert set_cookie_of(_redeem(url)) is not None
    _assert_no_cookie_and_back_to_the_panel(_redeem(url))


def test_an_unknown_code_gets_nothing(claimed_engine, cloud_cert, approved):
    _assert_no_cookie_and_back_to_the_panel(
        _redeem(f"/api/panel/access/transfer?{pt.TRANSFER_QUERY}=not-a-code")
    )
    _assert_no_cookie_and_back_to_the_panel(_redeem("/api/panel/access/transfer"))


def test_an_expired_code_gets_nothing(claimed_engine, cloud_cert, approved, monkeypatch):
    url = _transfer_url(claimed_engine, approved)
    later = pt.time.monotonic() + pt.TRANSFER_TTL_SECONDS
    monkeypatch.setattr(pt.time, "monotonic", lambda: later)
    _assert_no_cookie_and_back_to_the_panel(_redeem(url))


def test_a_device_revoked_in_between_gets_nothing(claimed_engine, cloud_cert, approved):
    url = _transfer_url(claimed_engine, approved)
    claimed_engine.panel_devices.revoke(approved.split(".", 1)[0])
    _assert_no_cookie_and_back_to_the_panel(_redeem(url))


def test_a_code_is_good_only_at_the_name_it_was_minted_for(claimed_engine, cloud_cert, approved):
    url = _transfer_url(claimed_engine, approved)
    elsewhere = lan_client(base_url=f"https://{PLAIN_HOST}:8443")
    _assert_no_cookie_and_back_to_the_panel(_redeem(url, elsewhere))
    # Spent by the wrong name too: a code that leaked is not tried twice.
    _assert_no_cookie_and_back_to_the_panel(_redeem(url))


def test_a_code_is_good_only_over_https(claimed_engine, cloud_cert, approved):
    url = _transfer_url(claimed_engine, approved)
    plain = lan_client(base_url=f"http://{CERTIFIED_HOST}:8080")
    _assert_no_cookie_and_back_to_the_panel(_redeem(url, plain))


def test_nothing_is_set_through_a_cloud_tunnel(claimed_engine, cloud_cert, approved):
    """The tunnel arrives from loopback with its header; nothing is ever set
    on the cloud's origin."""
    url = _transfer_url(claimed_engine, approved)
    tunnel = TestClient(peer_app("127.0.0.1"), base_url=CERTIFIED_ORIGIN)
    _assert_no_cookie_and_back_to_the_panel(_redeem(url, tunnel, headers=TUNNEL_HEADERS))


def test_the_access_log_never_holds_a_code():
    from openavc.api.plugin_ext import _redact_query_secrets

    path = f"/api/panel/access/transfer?{pt.TRANSFER_QUERY}=abc123secret"
    assert "abc123secret" not in _redact_query_secrets(path)


def test_the_access_log_filter_redacts_a_live_record():
    from openavc.api.plugin_ext import _AccessLogRedactionFilter

    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
        ("10.0.0.9:5000", "GET", f"/api/panel/access/transfer?{pt.TRANSFER_QUERY}=s3cr3t", "1.1", 302),
        None,
    )
    _AccessLogRedactionFilter().filter(record)
    assert "s3cr3t" not in record.getMessage()


# --- the codes themselves ---


@pytest.fixture
def clock(monkeypatch):
    """The codes' clock, set by the test."""
    now = {"t": 1000.0}
    monkeypatch.setattr(pt.time, "monotonic", lambda: now["t"])
    return now


def test_a_code_is_never_held_in_the_clear():
    transfers = pt.PanelTransfers()
    code = transfers.mint("pd_x.secret", "pd_x", "h", "https://h/panel/")
    assert code not in repr(transfers._live)


def test_one_device_holds_at_most_a_few_live_codes(clock):
    transfers = pt.PanelTransfers()
    codes = []
    for _ in range(pt.MAX_PER_DEVICE + 2):
        clock["t"] += 1
        codes.append(transfers.mint("v", "pd_a", "h", "t"))
    assert len(transfers) == pt.MAX_PER_DEVICE
    assert transfers.redeem(codes[0], "h") is None  # the oldest went
    assert transfers.redeem(codes[-1], "h") is not None


def test_the_table_is_bounded():
    transfers = pt.PanelTransfers()
    for i in range(pt.MAX_LIVE + 5):
        transfers.mint("v", f"pd_{i}", "h", "t")
    assert len(transfers) == pt.MAX_LIVE


def test_expired_codes_are_dropped_on_the_next_mint(clock):
    transfers = pt.PanelTransfers()
    transfers.mint("v", "pd_a", "h", "t")
    clock["t"] += pt.TRANSFER_TTL_SECONDS
    transfers.mint("v", "pd_b", "h", "t")
    assert len(transfers) == 1
