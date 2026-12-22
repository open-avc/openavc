"""A computer whose system gives it no name (appliance hardware answers
"localhost") goes by one made from its own id.

It used to announce itself as ``localhost.local``, and so did every other one
on the network, each with its own address: a tablet that looked the name up
could reach the other room's system.
"""

from __future__ import annotations

import socket

import pytest

from openavc import tls
from openavc.core.isc import get_or_create_instance_id
from openavc.discovery.mdns_advertiser import MDNSAdvertiser
from openavc.utils import system_names
from openavc.utils.hostnames import named_by_id, resolvable_hostname
from tests import earlier_release_certificate

ONE = "475386f9-9467-4d26-b21b-913e060d3e62"
OTHER = "d25994e4-898a-4d92-b387-322d006c73ad"
NO_NAME = ["", "localhost", "localhost.localdomain", "LOCALHOST"]


@pytest.fixture
def system(tmp_path, monkeypatch):
    """A system that has run before, on a computer named ``localhost``."""
    monkeypatch.setattr(socket, "gethostname", lambda: "localhost")
    monkeypatch.setattr(system_names.config, "PROJECT_PATH", str(tmp_path / "project.avc"))
    (tmp_path / ".instance_id").write_text(ONE, encoding="utf-8")
    return tmp_path


# --- the name --------------------------------------------------------------------


@pytest.mark.parametrize("given", NO_NAME)
def test_the_name_is_made_from_the_id_where_the_system_gives_none(given):
    assert named_by_id(given, ONE) == "openavc-475386f9"
    assert named_by_id(given, ONE) != named_by_id(given, OTHER)


@pytest.mark.parametrize("given", ["openavc", "Sams-MacBook-Air.local", "box.corp.example.com"])
def test_a_name_the_system_gives_is_kept(given):
    assert named_by_id(given, ONE) == given


def test_with_no_id_either_there_is_no_name():
    assert named_by_id("localhost", "") == ""


# --- what the network is told ------------------------------------------------------


async def _announced(monkeypatch, instance_id: str) -> str:
    adv = MDNSAdvertiser("Acme Room", instance_id, 8080, "1.0")
    monkeypatch.setattr(
        "openavc.discovery.mdns_advertiser._create_advertiser_socket",
        lambda _ips: (_ for _ in ()).throw(OSError("no network in this test")),
    )
    with pytest.raises(OSError):
        await adv._open_and_announce()
    return adv._hostname


async def test_two_systems_on_one_network_announce_two_names(monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "localhost")
    assert await _announced(monkeypatch, ONE) == "openavc-475386f9"
    assert await _announced(monkeypatch, OTHER) == "openavc-d25994e4"


async def test_a_computer_with_a_name_announces_it(monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "boardroom-pi")
    assert await _announced(monkeypatch, ONE) == "boardroom-pi"


# --- the system knows it as its own --------------------------------------------------


def test_a_browser_that_used_the_announced_name_reached_this_system(system):
    assert system_names.answers_to("openavc-475386f9.local")
    assert not system_names.answers_to("openavc-d25994e4.local")


def test_the_certificate_covers_the_announced_name(system):
    hostnames, _ = tls.collect_local_identifiers([])
    assert "openavc-475386f9.local" in hostnames


def test_an_earlier_releases_certificate_is_left_without_the_name(system):
    """Making it again makes a new authority with it, and every tablet that
    trusts the old one would refuse this system. The name goes in when the
    certificate is next made for its own reasons."""
    cert = earlier_release_certificate.make(system, ["localhost"], ["127.0.0.1"]) / "server.crt"
    made = cert.read_bytes()
    assert tls._load_or_generate_auto(system, [])[0].read_bytes() == made


def test_a_certificate_made_before_the_name_gains_it(system, monkeypatch):
    with monkeypatch.context() as before:
        before.setattr(tls, "collect_local_identifiers", lambda _a: (["localhost"], ["127.0.0.1"]))
        tls._load_or_generate_auto(system, [])
    trusted = (system / "tls" / "ca.crt").read_bytes()
    cert, _ = tls._load_or_generate_auto(system, [])
    assert "openavc-475386f9.local" in tls.read_cert_info(cert).sans
    assert (system / "tls" / "ca.crt").read_bytes() == trusted


def test_asking_the_name_never_makes_the_id(tmp_path, monkeypatch):
    """The first start decides who may open the panel by whether the id is
    there: a system that has never run must still read as one."""
    monkeypatch.setattr(socket, "gethostname", lambda: "localhost")
    monkeypatch.setattr(system_names.config, "PROJECT_PATH", str(tmp_path / "project.avc"))
    assert system_names.computer_name() == ""
    assert tls.collect_local_identifiers([])[0] == ["localhost"]
    assert list(tmp_path.iterdir()) == []


def test_the_id_is_kept_whole_and_read_back(tmp_path):
    made = get_or_create_instance_id(tmp_path / "project.avc")
    assert (tmp_path / ".instance_id").read_text(encoding="utf-8") == made
    assert get_or_create_instance_id(tmp_path / "project.avc") == made


def test_no_screen_offers_the_made_name():
    """It is for programs: a person is shown the address."""
    assert resolvable_hostname("localhost") == ""
