"""A panel load whose files are cached asks for the page alone (``api/panel_files``).

Every file under /panel was revalidated, so a load with everything cached still
made one round trip per file, some fifty-five, and through Remote Access the
round trips are the load. The page now names its code under the stamp of the
files the server serves (``v/<stamp>/``), which the browser keeps for good;
only the page itself is asked for again.
"""

from __future__ import annotations

import importlib.util
import re

import pytest
from fastapi.testclient import TestClient

from openavc.api import panel_files
from openavc.api.host_policy import PolicyMount, reachable_routes
from openavc.api.panel_files import KEPT_FOR_GOOD, PanelFiles, page_naming, stamped
from openavc.core import panel_code as panel_code_module
from openavc.core.panel_code import panel_code
from openavc.main import app
from openavc.system_config import WEB_PANEL_DIR

INDEX = (WEB_PANEL_DIR / "index.html").read_text(encoding="utf-8")
OWN_CODE = re.findall(r'(?:href|src)="([^"]+\.(?:js|css))"', INDEX)


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_the_page_names_all_its_code_under_this_server_s_stamp(client):
    page = client.get("/panel/")
    stamp = panel_code()
    assert stamp and page.status_code == 200
    named = re.findall(r'(?:href|src)="([^"]+\.(?:js|css))"', page.text)
    assert named == [f"v/{stamp}/{ref}" for ref in OWN_CODE]
    assert len(named) == len(OWN_CODE) > 50


def test_the_page_changes_nothing_else():
    """Relative, so /tunnel/<id>/panel/ prefixes them as it does the page."""
    assert re.sub(r"v/[0-9a-f]+/", "", page_naming("abc123", INDEX)) == INDEX
    assert page_naming("", INDEX) == INDEX


def test_the_page_is_revalidated_and_answers_its_own_etag(client):
    page = client.get("/panel/")
    assert page.headers["cache-control"] == "no-cache"
    again = client.get("/panel/", headers={"If-None-Match": page.headers["etag"]})
    assert again.status_code == 304
    assert client.get("/panel/index.html").text == page.text


@pytest.mark.parametrize("ref", OWN_CODE)
def test_each_stamped_file_is_kept_for_good(client, ref):
    response = client.get(f"/panel/v/{panel_code()}/{ref}")
    assert response.status_code == 200
    assert response.headers["cache-control"] == KEPT_FOR_GOOD
    assert response.content == (WEB_PANEL_DIR / ref).read_bytes()


def test_a_stamped_file_answered_not_modified_is_still_kept_for_good(client):
    path = f"/panel/v/{panel_code()}/panel.js"
    etag = client.get(path).headers["etag"]
    again = client.get(path, headers={"If-None-Match": etag})
    assert again.status_code == 304
    assert again.headers["cache-control"] == KEPT_FOR_GOOD


def test_another_stamp_gets_this_server_s_file_revalidated(client):
    """A page loaded before an update asks for its old stamp until it loads
    itself again. Kept for good there, the newer file would be what a rollback
    to that code found."""
    response = client.get("/panel/v/0123456789abcdef/panel.js")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    assert response.content == (WEB_PANEL_DIR / "panel.js").read_bytes()


def test_the_plain_paths_are_still_served_revalidated(client):
    response = client.get("/panel/panel.js")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"


def test_a_stamped_path_to_nothing_is_not_found(client):
    assert client.get(f"/panel/v/{panel_code()}/not-there.js").status_code == 404


def test_a_stamped_path_cannot_leave_the_folder(client):
    assert client.get(f"/panel/v/{panel_code()}/../../main.py").status_code == 404


@pytest.mark.parametrize("path, expected", [
    ("v/abc/panel.js", ("abc", "panel.js")),
    ("v/abc/modules/words.js", ("abc", "modules/words.js")),
    ("v/abc", None),
    ("modules/words.js", None),
    ("panel.js", None),
])
def test_what_counts_as_a_stamped_path(path, expected):
    got = stamped(path)
    assert (got[0], got[1].replace("\\", "/")) == expected if expected else got is None


def test_an_edited_file_moves_the_stamp_and_the_page_without_a_restart(tmp_path, monkeypatch):
    """A source checkout's edit shows at the next load: the page names new
    paths, so the copy the browser kept for the old ones is never asked for."""
    folder = tmp_path / "panel"
    folder.mkdir()
    (folder / "index.html").write_text('<script type="module" src="panel.js"></script>', encoding="utf-8")
    (folder / "panel.js").write_text("first", encoding="utf-8")
    import openavc.system_config as system_config
    monkeypatch.setattr(system_config, "WEB_PANEL_DIR", folder)
    panel_code_module._stamp_while.cache_clear()

    files = TestClient(PanelFiles(directory=str(folder), html=True))
    before = files.get("/").text
    (folder / "panel.js").write_text("second, and longer", encoding="utf-8")
    after = files.get("/").text

    assert before != after
    assert re.search(r'src="v/([0-9a-f]+)/panel.js"', after).group(1) == panel_code()
    assert files.get(re.search(r'src="(v/[0-9a-f]+/panel.js)"', after).group(1)).text == "second, and longer"
    panel_code_module._stamp_while.cache_clear()


def test_a_page_load_s_code_files_walk_the_panel_folder_once(monkeypatch):
    """The code files a page asks for together are held to one stamp worked
    out for them, not a walk of the folder each (a walk held the server about
    6 ms on a Raspberry Pi, 55 files at once)."""
    walks = []
    real_listing = panel_code_module._listing
    monkeypatch.setattr(panel_code_module, "_listing", lambda folder: walks.append(1) or real_listing(folder))
    monkeypatch.setattr(panel_code_module, "_last", None)
    client = TestClient(PanelFiles(directory=str(WEB_PANEL_DIR), html=True))

    page = client.get("/").text
    refs = re.findall(r'(?:src|href)="(v/[0-9a-f]+/[^"]+)"', page)
    walks.clear()
    answers = [client.get(ref) for ref in refs]

    assert len(refs) > 20
    assert all(a.headers["cache-control"] == panel_files.KEPT_FOR_GOOD for a in answers)
    assert len(walks) <= 1


def test_the_cache_header_rule_leaves_a_stamped_path_to_this_module():
    from openavc.main import revalidate_header
    assert revalidate_header(f"/panel/{panel_files.STAMPED}/abc/panel.js", "text/javascript") is None


# --- What each of a page's files costs the server ------------------------------


def _mounts() -> list[str]:
    """The folders of page files this checkout serves (the Programmer's is
    there only once it is built)."""
    return [route.path for route in app.router.routes if isinstance(route, PolicyMount)]


def test_a_page_s_files_are_matched_before_the_api_s_routes():
    """Each request is matched against the routes in order, twice, and a page
    asks for its files by the dozen: behind the API's routes, matching was a
    third of what a panel file cost a Raspberry Pi."""
    mounts = _mounts()
    assert "/panel" in mounts
    first = [getattr(route, "path", None) for route in app.router.routes[:len(mounts)]]
    assert sorted(first) == sorted(mounts)


def test_no_route_is_hidden_behind_a_page_s_files():
    """A mount matched first takes every path under it, so a route there would never be reached."""
    mounts = _mounts()
    hidden = [
        view.path for route, view in reachable_routes(app.router.routes)
        if not isinstance(route, PolicyMount) and any(f"{view.path}/".startswith(f"{mount}/") for mount in mounts)
    ]
    assert hidden == []


def test_the_module_the_http_client_asks_for_on_every_request_is_installed():
    """httpx's connection pool tries ``import sniffio`` several times a request.
    Missing, Python searches every folder on its path for it each time: about
    2 ms for each file that goes through Remote Access on a Raspberry Pi."""
    assert importlib.util.find_spec("sniffio") is not None
