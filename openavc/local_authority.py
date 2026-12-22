"""The certificate authority a system makes for itself, so a device that
trusts it once goes on trusting it when the system's address changes.

Three certificates, each signed by the one before it, in ``data_dir/tls/``:

- ``ca.crt``, the authority: what a person installs on a device and a panel
  app trusts when it pairs. Its key signs the next one and is thrown away,
  never written anywhere.
- ``signer.crt`` and ``signer.key``: what the system keeps. It signs the
  system's own certificate again when that has to name a new address or is due
  for renewal. It is limited to local names and addresses, so a copy of the
  key cannot vouch for a site on the internet.
- ``server.crt`` and ``server.key``: the certificate HTTPS serves, with the
  two above it in the same file.

The limits sit on the signer and not on the authority itself because Android
and Java do not apply an authority's own limits, only those of what it signed.

A system that made its certificates in an earlier release has no signer: it
goes on as it is, and gets one when it next has to make a new authority.
``tls.py`` decides when any of this is called.
"""

from __future__ import annotations

import datetime as _dt
import ipaddress
import logging
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from openavc.cert_pair import key_matches
from openavc.utils.fileio import atomic_write_bytes

log = logging.getLogger(__name__)

# The realistic life of an AV install.
AUTHORITY_DAYS = 365 * 10
# Apple devices refuse a server certificate made for more than 825 days.
CERTIFICATE_DAYS = 397
RENEW_BEFORE_DAYS = 180

_RSA_KEY_SIZE = 2048
# A certificate is public: readable by every account.
_PUBLIC = 0o644
_UNREADABLE = (ValueError, TypeError, OSError)

# Names and networks that exist only on a local network, so every system's
# signer may vouch for them: the .local names, the name a ready-made OpenAVC
# image gives its computer, and the private, carrier or VPN, self-assigned and
# loopback ranges.
_LOCAL_DOMAINS = ("localhost", "local", "openavc")
_LOCAL_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
    "169.254.0.0/16", "127.0.0.0/8", "::1/128", "fc00::/7", "fe80::/10",
))


def clock() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


# ---------------------------------------------------------------------------
# What a signer may vouch for
# ---------------------------------------------------------------------------


def _covered(name: str, domains: tuple[str, ...] | list[str]) -> bool:
    return any(name == domain or name.endswith(f".{domain}") for domain in domains)


def _own_names(hostnames: list[str]) -> list[str]:
    """The computer's names a signer is allowed beside the local domains.

    Allowing a name allows every name that ends in it, so a bare one that
    could be an internet ending ("theater", "church") is left out. Those are
    letters alone or start "xn--"; one with a digit or a hyphen is safe.
    """
    return [
        name for name in (h.lower() for h in hostnames)
        if not _covered(name, _LOCAL_DOMAINS)
        and ("." in name or not (name.isalpha() or name.startswith("xn--")))
    ]


def _own_networks(ips: list[str]) -> list[Any]:
    """The computer's addresses outside the local ranges, each alone."""
    return [
        ipaddress.ip_network(ip) for ip in ips
        if _is_address(ip) and not _inside(ip, _LOCAL_NETWORKS)
    ]


def _is_address(ip: str) -> bool:
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        log.warning("Leaving an invalid address off the certificate: %r", ip)
        return False
    return True


def _inside(ip: str, networks: Any) -> bool:
    address = ipaddress.ip_address(ip)
    return any(address in network for network in networks)


@dataclass(frozen=True)
class Signer:
    """The signing certificate this system keeps, its key and its authority."""

    cert: x509.Certificate
    key: Any
    authority: x509.Certificate

    def _limits(self, kind: type) -> list[Any]:
        limits = self.cert.extensions.get_extension_for_class(x509.NameConstraints).value
        return [entry.value for entry in limits.permitted_subtrees or () if isinstance(entry, kind)]

    def names(self, hostnames: list[str]) -> list[str]:
        """Those of ``hostnames`` it may put on a certificate."""
        domains = self._limits(x509.DNSName)
        return [name for name in hostnames if _covered(name.lower(), domains)]

    def addresses(self, ips: list[str]) -> list[str]:
        """Those of ``ips`` it may put on a certificate."""
        networks = self._limits(x509.IPAddress)
        return [ip for ip in ips if _is_address(ip) and _inside(ip, networks)]

    def reaches(self, ips: list[str]) -> bool:
        """Whether it can vouch for this system where it is now: for one of
        its network addresses, or it has none."""
        network = [ip for ip in ips if not ipaddress.ip_address(ip).is_loopback]
        return not network or bool(self.addresses(network))

    def now(self) -> _dt.datetime:
        """The time, and never one before this was made: a computer with no
        clock battery reads years ago until the network sets it."""
        return max(clock(), self.cert.not_valid_before_utc)


# ---------------------------------------------------------------------------
# Making an authority
# ---------------------------------------------------------------------------


def _new_key() -> Any:
    return rsa.generate_private_key(public_exponent=65537, key_size=_RSA_KEY_SIZE)


def _subject(common_name: str) -> x509.Name:
    return x509.Name([
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "OpenAVC"),
        x509.NameAttribute(NameOID.COMMON_NAME, common_name),
    ])


def _key_usage(*, signs_certificates: bool) -> x509.KeyUsage:
    return x509.KeyUsage(
        digital_signature=True,
        content_commitment=False,
        key_encipherment=not signs_certificates,
        data_encipherment=False,
        key_agreement=False,
        key_cert_sign=signs_certificates,
        crl_sign=signs_certificates,
        encipher_only=False,
        decipher_only=False,
    )


def _builder(
    subject: x509.Name, issuer: x509.Name, key: Any, valid: tuple[_dt.datetime, _dt.datetime],
) -> x509.CertificateBuilder:
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(valid[0])
        .not_valid_after(valid[1])
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
    )


def _signs(builder: x509.CertificateBuilder, *, levels_below: int) -> x509.CertificateBuilder:
    return builder.add_extension(
        x509.BasicConstraints(ca=True, path_length=levels_below), critical=True,
    ).add_extension(_key_usage(signs_certificates=True), critical=True)


def _signed_by(builder: x509.CertificateBuilder, issuer_key: Any) -> x509.Certificate:
    """The finished certificate, for proving a server and nothing else."""
    return builder.add_extension(
        x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False,
    ).add_extension(
        x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()), critical=False,
    ).sign(issuer_key, hashes.SHA256())


def make(tls_dir: Path, hostnames: list[str], ips: list[str]) -> Signer:
    """A new authority, the signer under it and the certificate HTTPS serves,
    over any that were there. Every device has to trust the new authority.

    The signer goes down first and the served certificate last, so a power cut
    between two of the files leaves a mix :func:`load_signer` and
    :func:`why_sign_again` tell apart and the next start puts right.
    """
    start = clock() - _dt.timedelta(minutes=5)
    valid = (start, start + _dt.timedelta(days=AUTHORITY_DAYS))
    authority_name = _subject("OpenAVC Local Root CA")
    authority_key, signer_key = _new_key(), _new_key()
    authority = _signs(
        _builder(authority_name, authority_name, authority_key, valid), levels_below=1,
    ).sign(authority_key, hashes.SHA256())
    limits = x509.NameConstraints(
        permitted_subtrees=[
            *(x509.DNSName(name) for name in (*_LOCAL_DOMAINS, *_own_names(hostnames))),
            *(x509.IPAddress(network) for network in (*_LOCAL_NETWORKS, *_own_networks(ips))),
        ],
        excluded_subtrees=None,
    )
    signer_cert = _signed_by(
        _signs(
            _builder(_subject("OpenAVC Local Signing CA"), authority_name, signer_key, valid),
            levels_below=0,
        ).add_extension(limits, critical=True),
        authority_key,
    )
    _write_key(signer_key, tls_dir / "signer.key")
    atomic_write_bytes(tls_dir / "signer.crt", _pem(signer_cert), _PUBLIC)
    atomic_write_bytes(tls_dir / "ca.crt", _pem(authority), _PUBLIC)
    signer = Signer(signer_cert, signer_key, authority)
    _write_key(_new_key(), tls_dir / "server.key")
    sign_server_certificate(tls_dir, signer, hostnames, ips)
    return signer


# ---------------------------------------------------------------------------
# Using the one there is
# ---------------------------------------------------------------------------


def load_signer(tls_dir: Path) -> Signer | None:
    """The signer this system kept, or None when it has none it can use: made
    by an earlier release, expired, or files that do not belong together."""
    try:
        cert_pem, key_pem = (tls_dir / "signer.crt").read_bytes(), (tls_dir / "signer.key").read_bytes()
        cert = x509.load_pem_x509_certificate(cert_pem)
        authority = x509.load_pem_x509_certificate((tls_dir / "ca.crt").read_bytes())
        cert.verify_directly_issued_by(authority)
        if not key_matches(cert_pem, key_pem) or cert.not_valid_after_utc < clock():
            return None
        return Signer(cert, serialization.load_pem_private_key(key_pem, password=None), authority)
    except (*_UNREADABLE, InvalidSignature) as exc:
        log.debug("No signing certificate to use in %s: %s", tls_dir, exc)
        return None


def why_sign_again(tls_dir: Path, signer: Signer, hostnames: list[str], ips: list[str]) -> str | None:
    """Why the served certificate has to be signed again, or None when it is
    right as it stands."""
    try:
        pem = (tls_dir / "server.crt").read_bytes()
        cert, *above = x509.load_pem_x509_certificates(pem)
        if not key_matches(pem, (tls_dir / "server.key").read_bytes()):
            return "it has another one's key"
        cert.verify_directly_issued_by(signer.cert)
    except InvalidSignature:
        return "another authority signed it"
    except _UNREADABLE as exc:
        return f"it cannot be read ({exc})"
    if above != [signer.cert, signer.authority]:
        return "the certificates above it are missing"
    return _why_out_of_date(cert, signer) or _what_it_leaves_out(cert, signer, hostnames, ips)


def _why_out_of_date(cert: x509.Certificate, signer: Signer) -> str | None:
    if clock() < signer.cert.not_valid_before_utc:
        return None  # a clock not set yet says nothing about any date
    if cert.not_valid_before_utc > signer.now():
        return "its dates are in the future"
    # One that ends with its authority has nothing later to be renewed to.
    renewable = cert.not_valid_after_utc < signer.cert.not_valid_after_utc
    left = cert.not_valid_after_utc - signer.now()
    if renewable and left < _dt.timedelta(days=RENEW_BEFORE_DAYS):
        return "it is due for renewal"
    return None


def _what_it_leaves_out(
    cert: x509.Certificate, signer: Signer, hostnames: list[str], ips: list[str],
) -> str | None:
    named = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    there = {str(entry.value) for entry in named}
    missing = [n for n in (*signer.names(hostnames), *signer.addresses(ips)) if n not in there]
    return f"it does not name {', '.join(missing)}" if missing else None


def sign_server_certificate(tls_dir: Path, signer: Signer, hostnames: list[str], ips: list[str]) -> None:
    """The certificate HTTPS serves, for this system's names and addresses as
    far as the signer's limits go."""
    _write_server_certificate(tls_dir, signer, signer.names(hostnames), signer.addresses(ips))


def _write_server_certificate(tls_dir: Path, signer: Signer, names: list[str], ips: list[str]) -> None:
    key = _server_key(tls_dir)
    # The start is backdated for a device whose clock runs a little slow.
    start = max(signer.now() - _dt.timedelta(minutes=5), signer.cert.not_valid_before_utc)
    end = min(start + _dt.timedelta(days=CERTIFICATE_DAYS), signer.cert.not_valid_after_utc)
    cert = _signed_by(
        _builder(_subject(names[0] if names else "openavc"), signer.cert.subject, key, (start, end))
        .add_extension(x509.SubjectAlternativeName([
            *(x509.DNSName(name) for name in names),
            *(x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips),
        ]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(_key_usage(signs_certificates=False), critical=True),
        signer.key,
    )
    # HTTPS serves this file as it is. Both above it belong in it: a device
    # that installed the authority builds the chain from them, and a panel app
    # looks for the one it trusts among them.
    atomic_write_bytes(
        tls_dir / "server.crt", _pem(cert) + _pem(signer.cert) + _pem(signer.authority), _PUBLIC,
    )
    log.info(
        "HTTPS certificate for %s, valid until %s", ", ".join([*names, *ips]), end.date().isoformat(),
    )


def _server_key(tls_dir: Path) -> Any:
    """The served certificate's key, kept from one signing to the next so
    that only one file changes; a new one when it cannot be read."""
    path = tls_dir / "server.key"
    try:
        return serialization.load_pem_private_key(path.read_bytes(), password=None)
    except _UNREADABLE:
        key = _new_key()
        _write_key(key, path)
        return key


# ---------------------------------------------------------------------------
# What is served
# ---------------------------------------------------------------------------


def certificate_to_trust(tls_dir: Path, user_agent: str) -> Path:
    """The file a device is given to trust: the authority.

    The Android panel app is given the signer instead where there is one,
    because it opens the panel only when what it was given signed the server's
    own certificate. It asks with Android's own HTTP client, which no browser
    names itself.
    """
    if user_agent.startswith("Dalvik/") and load_signer(tls_dir) is not None:
        return tls_dir / "signer.crt"
    return tls_dir / "ca.crt"


def served_authorities(pem: bytes) -> tuple[x509.Certificate, x509.Certificate | None] | None:
    """The authority above a served certificate made here, and the signer
    between the two (None for one from an earlier release). None when the
    file holds the certificate alone. Raises ValueError when it does not parse."""
    above = x509.load_pem_x509_certificates(pem)[1:]
    if not above:
        return None
    return above[-1], above[0] if len(above) > 1 else None


def _pem(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


def _write_key(key: Any, path: Path) -> None:
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
    # POSIX: restrict to owner-only. Windows: the key inherits the data
    # folder's ACL, which the installer restricts to SYSTEM and Administrators
    # (installer/secure-data-dir.bat); chmod cannot change an ACL.
    owner_only = stat.S_IRUSR | stat.S_IWUSR if os.name == "posix" else None
    atomic_write_bytes(path, pem, owner_only)
