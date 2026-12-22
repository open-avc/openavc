"""The names this system answers to (``openavc/utils/system_names.py``).

A site can make its own name resolve to this system's address, so a name is
on the list only from something no site can write: an address, this
computer's name, a certificate's names, or a name added in Settings.
"""

from __future__ import annotations

import datetime as _dt
import socket
import ssl

import pytest
from starlette.requests import Request

from openavc import tls
from tests import earlier_release_certificate
from openavc.utils.system_names import (
    addressed_by_own_name,
    answers_to,
    is_own_name,
    parse_host_names,
)


def _conn(headers: dict[str, str]) -> Request:
    return Request({
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
        "client": ("192.0.2.30", 50000),
    })


@pytest.fixture(autouse=True)
def _a_computer_named_boardroom(monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "boardroom-pi")


@pytest.fixture
def no_cloud_certificate():
    tls.cloud_cert_holder().clear()
    yield
    tls.cloud_cert_holder().clear()


class TestNamesNoSiteCanHold:
    @pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "192.0.2.10", "::1", "fe80::1"])
    def test_localhost_and_any_address_in_numbers(self, host):
        assert answers_to(host)

    def test_no_host_at_all_is_not_a_browser(self):
        assert answers_to(None)


class TestThisComputersOwnNames:
    @pytest.mark.parametrize("host", ["boardroom-pi", "boardroom-pi.local", "BOARDROOM-PI.local"])
    def test_its_name_and_its_mdns_name(self, host):
        assert answers_to(host.lower())

    def test_a_managed_box_s_domain_name_and_its_short_forms(self, monkeypatch):
        monkeypatch.setattr(socket, "gethostname", lambda: "av-box.corp.example.com")
        for host in ("av-box.corp.example.com", "av-box", "av-box.local"):
            assert answers_to(host), host

    def test_a_renamed_computer_answers_to_its_new_name(self, monkeypatch):
        assert answers_to("boardroom-pi.local")
        monkeypatch.setattr(socket, "gethostname", lambda: "lobby-pi")
        assert answers_to("lobby-pi.local")
        assert not answers_to("boardroom-pi.local")


class TestANameASiteHolds:
    @pytest.mark.parametrize("host", ["attacker.example", "boardroom-pi.attacker.example", "example.com"])
    def test_is_not_one(self, host, no_cloud_certificate):
        assert not answers_to(host)


class TestNamesAddedInSettings:
    def test_answer_once_added_and_stop_once_removed(self, host_names, no_cloud_certificate):
        assert not answers_to("av-room1.example.edu")
        host_names(["AV-Room1.example.edu."])
        assert answers_to("av-room1.example.edu")
        host_names([])
        assert not answers_to("av-room1.example.edu")

    def test_an_entry_that_is_not_a_name_is_dropped(self, host_names, no_cloud_certificate):
        host_names(["http://av-room1.example.edu", "av-room2.example.edu"])
        assert not answers_to("av-room1.example.edu")
        assert answers_to("av-room2.example.edu")

    def test_the_environment_s_comma_separated_form(self, host_names):
        host_names("av-room1.example.edu, av-room2.example.edu")
        assert answers_to("av-room2.example.edu")


class TestReadingTheSetting:
    def test_names_are_lower_cased_without_a_trailing_dot_and_once_each(self):
        assert parse_host_names(["AV.example.edu.", "av.example.edu", " "]) == (("av.example.edu",), [])

    @pytest.mark.parametrize("entry", [
        "http://av.example.edu", "av.example.edu:8080", "av example", "-av.example.edu",
        "av..example.edu", "*.example.edu", "a" * 64 + ".example.edu", 10,
    ])
    def test_what_is_not_a_name(self, entry):
        assert parse_host_names([entry]) == ((), [str(entry)])

    def test_nothing_is_no_names(self):
        assert parse_host_names(None) == ((), [])
        assert parse_host_names("") == ((), [])


class TestTheInstalledCertificatesNames:
    def _install(self, tmp_path, monkeypatch, names: list[str]) -> None:
        folder = earlier_release_certificate.make(tmp_path, names, ["127.0.0.1"])
        monkeypatch.setattr("openavc.config.TLS_CERT_FILE", str(folder / "server.crt"))

    def test_a_name_on_it_answers(self, tmp_path, monkeypatch, no_cloud_certificate):
        self._install(tmp_path, monkeypatch, ["av.example.edu"])
        assert is_own_name("av.example.edu")
        assert not is_own_name("other.example.edu")

    def test_a_star_name_covers_one_label(self, tmp_path, monkeypatch, no_cloud_certificate):
        self._install(tmp_path, monkeypatch, ["*.av.example.edu"])
        assert is_own_name("room1.av.example.edu")
        assert not is_own_name("a.room1.av.example.edu")
        assert not is_own_name("av.example.edu")

    def test_no_certificate_file_adds_nothing(self, tmp_path, monkeypatch, no_cloud_certificate):
        monkeypatch.setattr("openavc.config.TLS_CERT_FILE", str(tmp_path / "missing.crt"))
        assert not is_own_name("av.example.edu")


class TestTheCloudCertificatesNames:
    def _set(self, *, expires_in_days: int) -> None:
        tls.cloud_cert_holder().set(tls.CloudCertState(
            context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER),
            exact_names=frozenset(),
            wildcard_bases=frozenset({"abc123.certs.example"}),
            hostname_suffix="abc123.certs.example",
            expires_at=_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(days=expires_in_days),
        ))

    def test_its_name_for_an_address_answers_while_it_is_live(self, no_cloud_certificate):
        self._set(expires_in_days=30)
        assert is_own_name("192-0-2-10.abc123.certs.example")
        assert not is_own_name("192-0-2-10.other.certs.example")

    def test_another_name_under_it_does_not(self, no_cloud_certificate):
        """Only the address form the plain port sends a browser to."""
        self._set(expires_in_days=30)
        assert not is_own_name("attacker.abc123.certs.example")
        assert not is_own_name("192-0-2.abc123.certs.example")

    def test_an_expired_one_covers_nothing(self, no_cloud_certificate):
        self._set(expires_in_days=-1)
        assert not is_own_name("192-0-2-10.abc123.certs.example")


class TestEveryNameTheBrowserAddressed:
    def test_the_host_header(self, no_cloud_certificate):
        assert addressed_by_own_name(_conn({"host": "192.0.2.10:8080"}))
        assert not addressed_by_own_name(_conn({"host": "attacker.example:8080"}))

    def test_a_proxy_s_forwarded_name_is_judged_while_a_proxy_is_trusted(
        self, monkeypatch, host_names, no_cloud_certificate,
    ):
        """A proxy that rewrites the Host to its upstream passes the name the
        browser used on in X-Forwarded-Host."""
        conn = _conn({"host": "localhost:8080", "x-forwarded-host": "attacker.example"})
        assert addressed_by_own_name(conn)  # no proxy trusted: the header is anyone's
        monkeypatch.setattr("openavc.config.TRUST_FORWARDED_FOR", True)
        assert not addressed_by_own_name(conn)
        host_names(["attacker.example"])
        assert addressed_by_own_name(conn)


def test_the_startup_status_reads_the_same_list(host_names, no_cloud_certificate):
    from openavc.middleware.startup_splash import readable_from

    assert not readable_from("http://av-room1.example.edu", "192.0.2.10:8080")
    host_names(["av-room1.example.edu"])
    assert readable_from("http://av-room1.example.edu", "192.0.2.10:8080")
    assert readable_from("http://localhost:3000", "192.0.2.10:8080")



class TestSavingTheNamesInSettings:
    """``PATCH /api/system/config`` refuses an entry that is not a name,
    naming it, so a panel at the name the integrator meant never waits for
    approval with nothing said."""

    def _patch(self, value):
        from tests.panel_access_helpers import PASSWORD, lan_client

        return lan_client().patch(
            "/api/system/config", json={"network": {"host_names": value}}, auth=("admin", PASSWORD),
        )

    def test_names_save_as_names(self, claimed_engine, host_names):
        from openavc.system_config import get_system_config

        host_names([])
        resp = self._patch(["AV-Room1.example.edu."])
        assert resp.status_code == 200, resp.text
        assert get_system_config().get("network", "host_names") == ["av-room1.example.edu"]

    @pytest.mark.parametrize("value, named", [
        (["av-room1.example.edu", "http://av-room2.example.edu"], "http://av-room2.example.edu"),
        (["av-room1.example.edu:8080"], "av-room1.example.edu:8080"),
        ("av-room1.example.edu", None),
    ])
    def test_anything_else_is_refused_and_nothing_is_written(self, claimed_engine, host_names, value, named):
        from openavc.system_config import get_system_config

        host_names([])
        resp = self._patch(value)
        assert resp.status_code == 422
        detail = resp.json()["detail"]
        assert detail.startswith("Names for this system is a list of names")
        if named:
            assert f"Not a name: {named}." in detail
        assert get_system_config().get("network", "host_names") == []
