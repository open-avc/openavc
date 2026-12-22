"""The certificate authority a system makes for itself: devices trust it once,
and what the system keeps to go on using it can vouch for nothing outside the
room's own network.

What a device accepts is asked of a real TLS client (a handshake in memory),
never read off the certificates.
"""

from __future__ import annotations

import datetime as dt
import os
import ssl
import stat

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from openavc import local_authority, tls
from tests import earlier_release_certificate

HOME = (["localhost", "acme-room1", "acme-room1.local"], ["127.0.0.1", "192.168.1.50", "::1"])


def _at(monkeypatch, names, ips) -> None:
    monkeypatch.setattr(tls, "collect_local_identifiers", lambda _a: (list(names), list(ips)))


def _start(data_dir):
    return tls._load_or_generate_auto(data_dir, None)


def _clock(monkeypatch, **ahead) -> None:
    then = dt.datetime.now(dt.timezone.utc) + dt.timedelta(**ahead)
    monkeypatch.setattr(local_authority, "clock", lambda: then)


def _sans(cert_path) -> set[str]:
    return set(tls.read_cert_info(cert_path).sans)


def _root(data_dir) -> bytes:
    return (data_dir / "tls" / "ca.crt").read_bytes()


def _device(trusted: bytes, *, strict: bool) -> ssl.SSLContext:
    """A device that trusts ``trusted`` and nothing else."""
    device = ssl.create_default_context(cadata=trusted.decode())
    if not strict:
        device.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return device


def _opens(data_dir, host: str, trusted: bytes | None = None, *, strict: bool = True) -> bool:
    """Whether a device that trusts ``trusted`` (this system's authority)
    opens https://``host`` on this system without a warning. ``strict``
    keeps the extra checks Python makes by default from 3.13 on, which no
    certificate of an earlier release passes."""
    folder = data_dir / "tls"
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(folder / "server.crt", folder / "server.key")
    device = _device(trusted or _root(data_dir), strict=strict)
    to_server, to_device = ssl.MemoryBIO(), ssl.MemoryBIO()
    ends = [
        device.wrap_bio(to_device, to_server, server_hostname=host),
        server.wrap_bio(to_server, to_device, server_side=True),
    ]
    waiting = list(ends)
    for _ in range(10):
        for end in list(waiting):
            try:
                end.do_handshake()
                waiting.remove(end)
            except ssl.SSLWantReadError:
                pass
            except ssl.SSLCertVerificationError:
                return False
        if not waiting:
            return True
    raise AssertionError("the handshake never finished")


@pytest.fixture
def home(tmp_path, monkeypatch):
    _at(monkeypatch, *HOME)
    _start(tmp_path)
    return tmp_path


# ---------------------------------------------------------------------------
# A device trusts the system once
# ---------------------------------------------------------------------------


def test_a_device_goes_on_trusting_a_system_that_moved(home, monkeypatch):
    trusted = _root(home)
    assert _opens(home, "192.168.1.50", trusted)

    _at(monkeypatch, HOME[0], ["127.0.0.1", "10.4.0.9", "::1"])
    cert, _ = _start(home)

    assert _root(home) == trusted
    assert _opens(home, "10.4.0.9", trusted)
    assert "192.168.1.50" not in _sans(cert)


def test_a_device_goes_on_trusting_a_system_that_was_renamed(home, monkeypatch):
    trusted = _root(home)
    _at(monkeypatch, ["localhost", "acme-room2", "acme-room2.local"], HOME[1])
    _start(home)
    assert _opens(home, "acme-room2.local", trusted)
    assert _opens(home, "acme-room1.local", trusted) is False


def test_a_second_network_is_added_to_the_certificate(home, monkeypatch):
    """One address of the two is on the certificate already; the other is
    where the panel on the new network connects."""
    _at(monkeypatch, HOME[0], [*HOME[1], "10.4.0.9"])
    cert, _ = _start(home)
    assert {"192.168.1.50", "10.4.0.9"} <= _sans(cert)


def test_nothing_is_written_while_the_certificate_is_right(home):
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in (home / "tls").iterdir()}
    _start(home)
    assert before == {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in (home / "tls").iterdir()}


def test_the_certificate_is_short_enough_for_apple_devices(home):
    """An iPhone, iPad or Mac refuses a certificate made for more than 825
    days, whoever signed it and whatever the owner trusted."""
    leaf = x509.load_pem_x509_certificate((home / "tls" / "server.crt").read_bytes())
    assert (leaf.not_valid_after_utc - leaf.not_valid_before_utc).days <= 825


def test_it_is_renewed_long_before_it_expires(home, monkeypatch):
    trusted = _root(home)
    before = tls.read_cert_info(home / "tls" / "server.crt").expires_at
    _clock(monkeypatch, days=local_authority.CERTIFICATE_DAYS - local_authority.RENEW_BEFORE_DAYS + 1)
    cert, _ = _start(home)
    assert tls.read_cert_info(cert).expires_at > before
    assert _root(home) == trusted


def test_it_never_outlives_its_authority_and_is_not_made_over_and_over(home, monkeypatch):
    _clock(monkeypatch, days=local_authority.AUTHORITY_DAYS - 30)
    cert, _ = _start(home)
    made = cert.read_bytes()
    chain = x509.load_pem_x509_certificates(made)
    assert chain[0].not_valid_after_utc == chain[-1].not_valid_after_utc
    assert _start(home)[0].read_bytes() == made


# ---------------------------------------------------------------------------
# A clock that is wrong for a while
# ---------------------------------------------------------------------------


def test_a_clock_not_set_yet_costs_nothing(home, monkeypatch):
    """A computer with no clock battery starts years in the past until the
    network sets the time."""
    made = (home / "tls" / "server.crt").read_bytes()
    _clock(monkeypatch, days=-9000)
    assert _start(home)[0].read_bytes() == made


def test_nor_after_the_certificate_was_signed_again(home, monkeypatch):
    """Its dates then start later than its authority's."""
    with monkeypatch.context() as later:
        _clock(later, days=30)
        _at(later, HOME[0], [*HOME[1], "10.4.0.9"])
        _start(home)
    made = (home / "tls" / "server.crt").read_bytes()
    _clock(monkeypatch, days=-9000)
    assert _start(home)[0].read_bytes() == made


def test_a_move_under_a_clock_not_set_yet_still_opens(home, monkeypatch):
    trusted = _root(home)
    _clock(monkeypatch, days=-9000)
    _at(monkeypatch, HOME[0], ["127.0.0.1", "10.4.0.9"])
    _start(home)
    assert _opens(home, "10.4.0.9", trusted)


def test_a_certificate_made_by_a_fast_clock_is_made_again(home, monkeypatch):
    trusted = _root(home)
    with monkeypatch.context() as fast:
        _clock(fast, days=700)
        _start(home)
    assert _opens(home, "192.168.1.50", trusted) is False
    _start(home)
    assert _opens(home, "192.168.1.50", trusted)


# ---------------------------------------------------------------------------
# What is kept cannot vouch for anything else
# ---------------------------------------------------------------------------


def _forge(data_dir, name: str | None = None, ip: str | None = None) -> None:
    """The certificate someone holding every file this system keeps would
    make for ``name`` or ``ip``, put where the system serves it."""
    signer = local_authority.load_signer(data_dir / "tls")
    local_authority._write_server_certificate(
        data_dir / "tls", signer, [name] if name else [], [ip] if ip else [],
    )


@pytest.mark.parametrize("name", ["www.example.com", "local.example.com", "acme-room1.example.com", "intranet"])
def test_the_kept_key_cannot_vouch_for_another_name(home, name):
    _forge(home, name=name)
    assert _opens(home, name) is False


@pytest.mark.parametrize("ip", ["1.1.1.1", "172.32.0.1", "2606:4700::1111"])
def test_the_kept_key_cannot_vouch_for_a_public_address(home, ip):
    _forge(home, ip=ip)
    assert _opens(home, ip) is False


def test_the_forger_would_be_believed_without_the_limits(home):
    """The two tests above mean something: the same forger inside the limits
    is believed."""
    _forge(home, name="acme-other.local", ip="192.168.7.7")
    assert _opens(home, "acme-other.local")
    assert _opens(home, "192.168.7.7")


@pytest.mark.parametrize("name", ["theater", "church", "xn--p1ai"])
def test_a_computer_named_like_an_internet_ending_does_not_open_it_up(tmp_path, monkeypatch, name):
    """Allowing the bare name allows every name that ends in it."""
    _at(monkeypatch, ["localhost", name, f"{name}.local"], HOME[1])
    cert, _ = _start(tmp_path)
    assert name not in _sans(cert)
    assert _opens(tmp_path, f"{name}.local")
    _forge(tmp_path, name=f"www.{name}")
    assert _opens(tmp_path, f"www.{name}") is False


def test_the_master_key_is_never_written(home):
    root = x509.load_pem_x509_certificate(_root(home)).public_key()
    kept = [
        serialization.load_pem_private_key(path.read_bytes(), password=None).public_key()
        for path in (home / "tls").glob("*.key")
    ]
    assert len(kept) == 2
    assert root not in kept


@pytest.mark.skipif(os.name != "posix", reason="Windows uses the data folder's own permissions")
def test_the_kept_key_is_the_owners_alone(home):
    for path in (home / "tls").glob("*.key"):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, path.name


# ---------------------------------------------------------------------------
# When a new authority is still the only way
# ---------------------------------------------------------------------------


def test_a_system_on_a_public_address_is_covered(tmp_path, monkeypatch):
    _at(monkeypatch, HOME[0], ["127.0.0.1", "203.0.113.9"])
    _start(tmp_path)
    assert _opens(tmp_path, "203.0.113.9")


def test_moving_to_an_address_outside_the_limits_makes_a_new_authority(home, monkeypatch):
    trusted = _root(home)
    _at(monkeypatch, HOME[0], ["127.0.0.1", "203.0.113.9"])
    _start(home)
    assert _root(home) != trusted
    assert _opens(home, "203.0.113.9")


def test_an_extra_address_outside_the_limits_does_not_cost_the_trust(home, monkeypatch):
    trusted = _root(home)
    _at(monkeypatch, HOME[0], [*HOME[1], "203.0.113.9"])
    _start(home)
    assert _opens(home, "192.168.1.50", trusted)


def test_an_expired_authority_is_replaced(home, monkeypatch):
    trusted = _root(home)
    _clock(monkeypatch, days=local_authority.AUTHORITY_DAYS + 1)
    _start(home)
    assert _root(home) != trusted


# ---------------------------------------------------------------------------
# A system from an earlier release
# ---------------------------------------------------------------------------


@pytest.fixture
def earlier(tmp_path, monkeypatch):
    """A system whose certificate an earlier release made, updated since."""
    _at(monkeypatch, *HOME)
    earlier_release_certificate.make(tmp_path, *HOME)
    return tmp_path


def test_an_update_leaves_an_earlier_releases_certificate_alone(earlier):
    before = {p.name: p.read_bytes() for p in (earlier / "tls").iterdir()}
    _start(earlier)
    assert before == {p.name: p.read_bytes() for p in (earlier / "tls").iterdir()}


def test_a_rollback_and_a_move_there_do_not_revive_the_old_signer(home, monkeypatch):
    """The release before this one leaves the signing files where they are and
    writes its own authority over the other three."""
    _start(home)
    earlier_release_certificate.make(home, HOME[0], ["127.0.0.1", "10.4.0.9"])
    trusted = _root(home)
    _at(monkeypatch, HOME[0], ["127.0.0.1", "10.4.0.9"])
    _start(home)
    assert _root(home) == trusted
    assert _opens(home, "10.4.0.9", trusted, strict=False)


def test_an_earlier_releases_system_changes_authority_once_more_and_never_again(earlier, monkeypatch):
    old = _root(earlier)
    _at(monkeypatch, HOME[0], ["127.0.0.1", "10.4.0.9"])
    _start(earlier)
    trusted = _root(earlier)
    assert trusted != old
    _at(monkeypatch, HOME[0], ["127.0.0.1", "10.4.0.77"])
    _start(earlier)
    assert _opens(earlier, "10.4.0.77", trusted)


# ---------------------------------------------------------------------------
# Files that do not belong together
# ---------------------------------------------------------------------------


def _another(tmp_path_factory):
    folder = tmp_path_factory.mktemp("another")
    tls.generate_self_signed(folder, hostnames=HOME[0], ips=HOME[1])
    return folder


@pytest.mark.parametrize("name", ["server.crt", "server.key"])
@pytest.mark.parametrize("damage", ["another one's", "nonsense", "gone"])
def test_a_damaged_certificate_is_made_again_under_the_same_authority(home, tmp_path_factory, name, damage):
    trusted, path = _root(home), home / "tls" / name
    if damage == "gone":
        path.unlink()
    else:
        path.write_bytes(
            b"nonsense" if damage == "nonsense" else (_another(tmp_path_factory) / "tls" / name).read_bytes()
        )
    _start(home)
    assert _opens(home, "192.168.1.50", trusted)


def test_a_power_cut_at_any_write_of_a_new_authority_heals_at_the_next_start(tmp_path, monkeypatch, tmp_path_factory):
    """Each of the five files is written whole, so a cut leaves the first few
    new and the rest old. Whatever the mix, the next start serves a
    certificate the downloadable authority vouches for."""
    _at(monkeypatch, *HOME)
    written: list[str] = []
    real = local_authority.atomic_write_bytes
    monkeypatch.setattr(
        local_authority, "atomic_write_bytes",
        lambda path, *a: (written.append(path.name), real(path, *a))[1],
    )
    _start(tmp_path)
    assert len(written) == 5
    new = {p.name: p.read_bytes() for p in (tmp_path / "tls").iterdir()}
    for cut in range(1, 5):
        folder = _another(tmp_path_factory)
        for name in written[:cut]:
            (folder / "tls" / name).write_bytes(new[name])
        _start(folder)
        assert _opens(folder, "192.168.1.50"), written[:cut]


# ---------------------------------------------------------------------------
# While the server runs
# ---------------------------------------------------------------------------


def test_a_running_server_only_ever_uses_the_authority_it_has(earlier, monkeypatch):
    """A new authority would leave every device in the room refusing the
    system, in the middle of a day: that waits for a start."""
    trusted = _root(earlier)
    _at(monkeypatch, HOME[0], ["127.0.0.1", "10.4.0.9"])
    assert tls.refresh_made_here(earlier, None) is False
    assert _root(earlier) == trusted


def test_a_running_server_names_its_new_address(home, monkeypatch):
    trusted = _root(home)
    assert tls.refresh_made_here(home, None) is False
    _at(monkeypatch, HOME[0], ["127.0.0.1", "10.4.0.9"])
    assert tls.refresh_made_here(home, None) is True
    assert _opens(home, "10.4.0.9", trusted)
    assert tls.refresh_made_here(home, None) is False
