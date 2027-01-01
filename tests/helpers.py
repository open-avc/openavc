"""
Test helper utilities for OpenAVC tests.

Provides event-driven assertion helpers to replace raw asyncio.sleep() calls
with condition-based waiting, improving test reliability on slow systems.
"""

import asyncio
import contextlib
import socket
from pathlib import Path
from typing import Any, Callable, Iterator

# Where a browser on the network finds this system: its address, which it
# answers to whatever names it has (openavc/utils/system_names.py). A test
# that gives the system a fresh configuration of its own, with nothing under
# Names for this system, reaches it here: the test client's own name,
# ``testserver``, is one of its names only in the session's configuration
# (tests/conftest.py), and with no password the system admits a caller only
# at one of its names.
SYSTEM_URL = "http://192.0.2.10:8080"


async def wait_for_state(
    state,
    key: str,
    expected: Any = None,
    timeout: float = 5.0,
    interval: float = 0.05,
) -> Any:
    """Wait until a state key has the expected value, or any value if expected is None.

    Returns the value when matched. Raises TimeoutError if not matched within
    timeout, counted in looks as ``wait_for_condition`` counts it.
    """
    for _ in range(max(1, round(timeout / interval))):
        value = state.get(key)
        if expected is None and value is not None:
            return value
        if value == expected:
            return value
        await asyncio.sleep(interval)
    raise TimeoutError(f"State key '{key}' did not reach {expected!r} within {timeout}s (current: {state.get(key)!r})")


async def wait_for_condition(
    condition: Callable[[], Any],
    timeout: float = 20.0,
    interval: float = 0.02,
    message: str = "Condition not met",
) -> None:
    """Wait until a callable returns something true. Raises TimeoutError
    otherwise.

    The time allowed is counted in looks, never read off a clock: a computer
    that stalls for minutes (asleep, or busy with other work) stalls the code
    under test as well, and spends one look here rather than the whole wait.
    """
    for _ in range(max(1, round(timeout / interval))):
        if condition():
            return
        await asyncio.sleep(interval)
    if not condition():
        raise TimeoutError(f"{message} within {timeout}s")


def folder_link_kinds() -> list:
    """The two kinds of folder link, as parameters for a test that makes one.

    A symlink needs permission (the SYMLINKS gate); a junction exists only on
    Windows and needs none there. Built when a test module asks, so a broken
    SYMLINKS promise fails that module and not every importer of this file.
    """
    import os

    import pytest

    from tests import gates

    return [
        pytest.param("symlink", marks=gates.skipif_missing(gates.SYMLINKS, gates.symlink_reason())),
        pytest.param("junction", marks=pytest.mark.skipif(os.name != "nt", reason="junctions are Windows-only")),
    ]


def make_folder_link(kind: str, link, target) -> None:
    """Make the folder ``link`` point at the folder ``target``."""
    if kind == "junction":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def tunnel_stream_client(response) -> Any:
    """A stand-in httpx client whose ``.stream()`` hands back ``response``.

    The tunnel proxies every request with ``client.stream(...)``, which returns
    an async context manager rather than a coroutine -- so a bare AsyncMock
    does not stand in for it. Any attribute the caller doesn't set on
    ``response`` (``aread``, ``aiter_bytes``) gets a default here, so a test
    that only cares about request headers can pass a two-field MagicMock.
    """
    from unittest.mock import AsyncMock, MagicMock

    if not isinstance(getattr(response, "aread", None), AsyncMock):
        response.aread = AsyncMock()

    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=response)
    context.__aexit__ = AsyncMock(return_value=False)

    client = MagicMock()
    client.stream = MagicMock(return_value=context)
    # stop() closes whatever client it was handed.
    client.aclose = AsyncMock()
    return client


def make_cloud_cert_pem(
    label: str,
    zone: str,
    *,
    expired: bool = False,
    dns_sans: list[str] | None = None,
    age_days: int = 0,
    lifetime_days: int = 60,
) -> tuple[bytes, bytes]:
    """Build a cloud-style wildcard cert + key PEM pair for TLS tests.

    Self-signed stand-in for a cloud-issued certificate: SANs default to
    exactly ``{*.label.zone, label.zone}``, overridable via ``dns_sans``.
    ``age_days``/``lifetime_days`` position the validity window (e.g. an old
    cert deep in its renewal window). Returns ``(cert_pem, key_pem)`` bytes.
    """
    import datetime as dt

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    if dns_sans is None:
        dns_sans = [f"*.{label}.{zone}", f"{label}.{zone}"]

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = dt.datetime.now(dt.timezone.utc)
    if expired:
        not_before = now - dt.timedelta(days=90, minutes=5)
        not_after = now - dt.timedelta(days=1)
    else:
        not_before = now - dt.timedelta(days=age_days, minutes=5)
        not_after = not_before + dt.timedelta(days=lifetime_days)
    subject = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, f"{label}.{zone}")]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(n) for n in dns_sans]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return cert_pem, key_pem


def sign_csr_like_cloud(csr_pem: str, *, lifetime_days: int = 90) -> bytes:
    """Issue a cert for a CSR the way the cloud would (test stand-in).

    Self-signs with a throwaway CA key over the CSR's public key and SANs.
    Returns the certificate PEM bytes — pair it with the CSR's private key.
    """
    import datetime as dt

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    csr = x509.load_pem_x509_csr(csr_pem.encode())
    san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test Issuing CA")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(csr.subject)
        .issuer_name(issuer)
        .public_key(csr.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=lifetime_days))
        .add_extension(san, critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM)


@contextlib.contextmanager
def refusing_tcp_port() -> Iterator[int]:
    """A loopback TCP port that refuses every connection for as long as it is held.

    For a test that needs "nothing is listening here". Binding a port, reading
    the number and letting go leaves it free for anything on the machine to
    take before the test is done with it, and on Linux a connection to it can
    even land on itself when the kernel picks that same number as the source
    port. Holding a socket that is only bound does not do it either: macOS
    drops a connection attempt to one instead of refusing it, so the refusal
    under test turns into a timeout.

    A socket connected to something else owns the number without listening on
    it, so a new connection is refused at once. It is bound before it connects:
    Linux gives a number that only ``connect`` picked to other connections as
    their source port too, the one dialing it included.
    """
    listener = socket.create_server(("127.0.0.1", 0))
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        holder.bind(("127.0.0.1", 0))
        holder.connect(listener.getsockname())
        peer, _ = listener.accept()
        try:
            yield holder.getsockname()[1]
        finally:
            peer.close()
    finally:
        holder.close()
        listener.close()


def settled_applied(data_dir, running: str):
    """The update manager as ``confirm_startup`` asks it: whether the start
    settled the update the pending-update marker names as applied, on a system
    running ``running`` (``update_run.settle``, which the manager asks at start)."""
    from types import SimpleNamespace

    from openavc.updater import update_run
    from openavc.updater.rollback import read_pending_marker

    marker = read_pending_marker(data_dir) or {}
    run = update_run.UpdateRun(
        str(marker.get("to_version", "")), update_run.CHECKED, update_run.RESTARTING,
        from_version=str(marker.get("from_version", "")),
    )
    return SimpleNamespace(last_update_applied=update_run.settle(run, running).end == update_run.SUCCESS)


def pair_this_system(
    monkeypatch,
    folder,
    *,
    system_id: str = "acme-system",
    system_key: str = "a" * 64,
    endpoint: str = "wss://cloud.example.invalid/agent",
    **changes: Any,
) -> None:
    """This system paired: the project path pointed into ``folder``, and
    cloud.json beside it as the pair route leaves it (``changes`` overrides
    a field). Every reader of the pairing takes it from there."""
    import openavc.config as runtime
    from openavc.cloud.config import save_cloud_config

    monkeypatch.setattr(runtime, "PROJECT_PATH", str(folder / "project.avc"))
    save_cloud_config({
        "enabled": True, "endpoint": endpoint, "system_key": system_key,
        "system_id": system_id, **changes,
    })


def multipart_upload(filename: str, content: bytes, fields: dict[str, str] | None = None) -> Any:
    """A request carrying one file in the ``file`` field of a multipart form,
    and any text ``fields``, as a browser sends it to an upload door: for
    calling a route function directly, without a test client."""
    from starlette.requests import Request

    boundary = "acmeboundary"
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in (fields or {}).items()
    ]
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode() + content + b"\r\n"
    )
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    scope = {
        "type": "http", "method": "POST", "path": "/",
        "headers": [
            (b"content-type", f"multipart/form-data; boundary={boundary}".encode()),
            (b"content-length", str(len(body)).encode()),
        ],
    }
    messages = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive() -> dict:
        return messages.pop(0) if messages else {"type": "http.disconnect"}

    return Request(scope, receive)


def save_driver_definition(driver_def: dict[str, Any], directory: Path | str) -> Path:
    """Put a driver definition in ``directory`` as the file the Driver Builder
    would save it as (``driver_loader.definition_file``), for a test that
    starts with it there. No check is made: a door that saves one is
    ``driver_change.admit``."""
    from openavc.drivers.driver_loader import definition_file

    name, data = definition_file(driver_def)
    path = Path(directory) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path
