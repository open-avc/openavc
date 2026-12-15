"""A page at another address is not this system's own screen.

The console rule (``is_local_console_request``) hands a request from this
computer the panel without approval, the host's network settings without a
password, and the server's clock. A browser on this computer also runs every
other page it opens, and its requests arrive from loopback too. The browser
says which page made a request in two headers no page can change, ``Origin``
and ``Sec-Fetch-Site``, and ``made_by_another_page`` reads them.
"""

from __future__ import annotations

import pytest
from starlette.requests import Request

from openavc.utils.request_origin import is_local_console_request, made_by_another_page


def _conn(headers: dict[str, str], peer: str = "127.0.0.1") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({
        "type": "http", "method": "GET", "path": "/api/panel/access", "headers": raw,
        "client": (peer, 50000), "query_string": b"",
    })


class TestMadeByAnotherPage:
    @pytest.mark.parametrize("headers", [
        {"host": "localhost:8080"},
        {"host": "localhost:8080", "origin": "http://localhost:8080"},
        {"host": "localhost:8080", "origin": "HTTP://LOCALHOST:8080"},
        {"host": "192.168.1.50:8080", "origin": "http://192.168.1.50:8080"},
        {"host": "box.local:8443", "origin": "https://box.local:8443"},
        {"host": "av.example.edu", "origin": "https://av.example.edu"},
        {"host": "localhost:8080", "sec-fetch-site": "same-origin"},
        {"host": "localhost:8080", "sec-fetch-site": "none"},
    ])
    def test_this_system_s_own_page_or_no_page(self, headers):
        assert not made_by_another_page(_conn(headers))

    @pytest.mark.parametrize("headers", [
        {"host": "localhost:8080", "origin": "http://example.com"},
        {"host": "localhost:8080", "origin": "https://example.com"},
        {"host": "localhost:8080", "origin": "http://localhost:3000"},
        {"host": "localhost:8080", "origin": "http://127.0.0.1:8080"},
        {"host": "localhost:8080", "origin": "null"},
        {"host": "localhost:8080", "sec-fetch-site": "cross-site"},
        {"host": "localhost:8080", "sec-fetch-site": "same-site"},
        {"host": "localhost:8080", "origin": "http://localhost:8080", "sec-fetch-site": "cross-site"},
    ])
    def test_another_address_a_sandboxed_frame_or_the_browser_saying_so(self, headers):
        assert made_by_another_page(_conn(headers))

    def test_a_page_the_operator_listed_is_this_system_s_own(self, monkeypatch):
        """OPENAVC_CORS_ORIGINS names pages at other addresses an operator
        lets use the API; they are not another page's."""
        headers = {"host": "localhost:8080", "origin": "http://Dash.example:3000",
                   "sec-fetch-site": "cross-site"}
        assert made_by_another_page(_conn(headers))
        monkeypatch.setattr("openavc.config.CORS_ORIGINS", ("http://dash.example:3000",))
        assert not made_by_another_page(_conn(headers))

    def test_a_proxy_s_forwarded_host_counts_once_a_proxy_is_trusted(self, monkeypatch):
        headers = {
            "host": "127.0.0.1:8080",
            "origin": "https://av.example.edu",
            "x-forwarded-host": "av.example.edu",
        }
        monkeypatch.setattr("openavc.config.TRUST_FORWARDED_FOR", False)
        assert made_by_another_page(_conn(headers))
        monkeypatch.setattr("openavc.config.TRUST_FORWARDED_FOR", True)
        assert not made_by_another_page(_conn(headers))


class TestTheConsoleIsThisSystemsOwnPage:
    def test_this_system_s_own_page_on_this_computer_is_the_console(self):
        assert is_local_console_request(
            _conn({"host": "localhost:8080", "origin": "http://localhost:8080"})
        )

    def test_another_page_on_this_computer_is_not(self):
        assert not is_local_console_request(
            _conn({"host": "localhost:8080", "origin": "http://example.com"})
        )

    def test_a_plain_get_another_page_made_is_not(self):
        """A GET from another page carries no Origin, and the browser says
        where it came from in Sec-Fetch-Site: the check-in's time zone is
        one such request."""
        assert not is_local_console_request(
            _conn({"host": "localhost:8080", "sec-fetch-site": "cross-site"})
        )

    def test_a_program_on_this_computer_still_is(self):
        assert is_local_console_request(_conn({"host": "localhost:8080"}))


class TestARenamedAddressIsNotTheConsole:
    """A page can make its own name resolve to this computer (DNS rebinding).
    Its requests then come from loopback, at its own address, so the Origin
    matches; the Host names the page's site, which no browser on this
    computer's screen uses for this system."""

    def test_a_page_whose_name_was_made_to_resolve_here_is_not(self):
        assert not is_local_console_request(_conn({
            "host": "attacker.example:8080", "origin": "http://attacker.example:8080",
        }))

    @pytest.mark.parametrize("host", ["localhost:8080", "127.0.0.1:8080", "[::1]:8080"])
    def test_this_computer_s_own_names_are(self, host):
        assert is_local_console_request(_conn({"host": host, "origin": f"http://{host}"}))


class TestAPluginFrameOnThisComputersScreen:
    """A plugin's panel element gets its token through the panel page and
    presents it on its own requests, each judged again (``still_admits``)."""

    def _console(self):
        from openavc.api.panel_access import Admission

        return Admission(True, "console")

    def test_a_frame_that_keeps_this_system_s_origin_still_counts(self):
        from openavc.api.panel_access import still_admits

        frame = _conn({"host": "localhost:8080", "origin": "http://localhost:8080",
                       "sec-fetch-site": "same-origin"})
        assert still_admits(frame, self._console())

    def test_a_sandboxed_frame_does_not(self):
        """It never could use the token: the browser holds back the answer,
        and a request with the token's header, from a page with no origin."""
        from openavc.api.panel_access import still_admits

        frame = _conn({"host": "localhost:8080", "origin": "null", "sec-fetch-site": "cross-site"})
        assert not still_admits(frame, self._console())
