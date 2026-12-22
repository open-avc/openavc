"""A certificate and its private key as the pair they are: whether the two
belong together, and an uploaded pair put in place whole. ``tls.py`` is what
makes, checks and serves them."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from openavc.utils.fileio import atomic_write_bytes, replace_durably


def key_matches(cert_pem: bytes, key_pem: bytes) -> bool:
    """Whether the private key in ``key_pem`` is the one ``cert_pem``'s first
    certificate was made for. A pair is written one file at a time, so a power
    cut between them leaves two that do not belong together, and a server
    given those cannot start. Raises ValueError or TypeError when either does
    not parse."""
    ours = serialization.load_pem_private_key(key_pem, password=None).public_key()
    return _public_der(ours) == _public_der(x509.load_pem_x509_certificate(cert_pem).public_key())


def _public_der(key: Any) -> bytes:
    return key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def install_user_cert(data_dir: Path, cert_pem: bytes, key_pem: bytes) -> tuple[Path, Path]:
    """An uploaded certificate and its key in ``data_dir/tls/``, each written
    whole beside its place before either is moved into it, and the key readable
    by this account only from the start. Raises OSError with the pair that was
    there untouched when they cannot be written."""
    tls_dir = data_dir / "tls"
    tls_dir.mkdir(parents=True, exist_ok=True)
    cert_path, key_path = tls_dir / "user-cert.pem", tls_dir / "user-key.pem"
    cert_new, key_new = tls_dir / "user-cert.pem.tmp", tls_dir / "user-key.pem.tmp"
    try:
        atomic_write_bytes(cert_new, cert_pem, 0o644)
        atomic_write_bytes(key_new, key_pem, 0o600)
        replace_durably(cert_new, cert_path)
        replace_durably(key_new, key_path)
    finally:
        cert_new.unlink(missing_ok=True)
        key_new.unlink(missing_ok=True)
    return cert_path, key_path
