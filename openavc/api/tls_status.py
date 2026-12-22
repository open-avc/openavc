"""What ``GET /api/system/tls-status`` says about HTTPS, beside its route
(``api/routes/tls.py``): the listener as it runs (``listen.running``, the
certificate it loaded at the start included), and your own certificate saved
since the start and not served yet (``waiting``), which HTTPS serves after
the restart and Settings > Security shows as "Used after the next restart".
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# Saving any of these changes which certificate HTTPS serves at the restart.
_CERTIFICATE_SETTINGS = {"tls.enabled", "tls.cert_file", "tls.key_file"}


def listener(serving, data_dir: Path) -> dict[str, Any]:
    """HTTPS as the listener runs it: ``{"enabled": false}``, or its port,
    redirect, certificate mode and the certificate's facts (``error`` when
    they cannot be read)."""
    if not serving.tls_enabled:
        return {"enabled": False}
    status: dict[str, Any] = {
        "enabled": True,
        "port": serving.tls_port,
        "redirect_http": serving.redirect_http,
        "mode": serving.certificate_mode,
        "cert": None,
        "authority": None,
    }
    _describe(status, *_served(serving, data_dir))
    if serving.certificate_mode == "auto":
        status["authority"] = _authority(serving, data_dir)
    return status


def _authority(serving, data_dir) -> dict[str, Any] | None:
    """What a device trusts to open this system without a warning, as that
    device shows it, read from the certificate being served. None when that
    does not say."""
    from openavc import local_authority
    from openavc import tls as tls_module

    try:
        pem = serving.certificate or (data_dir / "tls" / "server.crt").read_bytes()
        above = local_authority.served_authorities(pem)
    except (ValueError, OSError):
        return None
    if above is None:
        return None
    authority, signer = above
    facts = tls_module.cert_info(authority)
    return {
        "fingerprint": facts.fingerprint_sha256,
        "expires_at": facts.expires_at.isoformat(),
        "days_until_expiry": facts.days_until_expiry,
        "android_app_fingerprint": signer and tls_module.cert_info(signer).fingerprint_sha256,
    }


def _served(serving, data_dir) -> tuple[Any, str | None]:
    """The facts of the certificate the HTTPS listener serves, or None and
    why they could not be read: the one it loaded at the start, else (a
    server that did not load one here) the file it names."""
    from openavc import tls as tls_module

    if serving.certificate is not None:
        try:
            return tls_module.pem_cert_info(serving.certificate), None
        except ValueError as exc:
            return None, f"Could not read certificate: {exc}"
    if serving.certificate_mode == "provided":
        cert_path = Path(serving.cert_file)
    else:
        cert_path = data_dir / "tls" / "server.crt"
    return _read_certificate(cert_path)


def _read_certificate(cert_path) -> tuple[Any, str | None]:
    """A certificate file's facts, or None and why they could not be read."""
    from openavc import tls as tls_module

    if not cert_path.exists():
        return None, f"Certificate file not found: {cert_path}"
    try:
        return tls_module.read_cert_info(cert_path), None
    except (ValueError, OSError) as exc:
        return None, f"Could not read certificate: {exc}"


def waiting(sys_cfg) -> dict[str, Any] | None:
    """Your own certificate saved since the start and not served yet
    (HTTPS turned on with it, it chosen over the one made here, or its files
    replaced: ``SystemConfig.waiting_for_restart``), or None."""
    if not sys_cfg.get("tls", "enabled"):
        return None
    cert_file, key_file = _saved(sys_cfg, "cert_file"), _saved(sys_cfg, "key_file")
    if not (cert_file and key_file):
        return None
    if not set(sys_cfg.waiting_for_restart()) & _CERTIFICATE_SETTINGS:
        return None
    block: dict[str, Any] = {"mode": "provided", "cert": None}
    _describe(block, *_read_certificate(Path(cert_file)))
    return block


def _saved(sys_cfg, key: str) -> str:
    return str(sys_cfg.get("tls", key) or "").strip()


def _describe(block: dict[str, Any], info, error: str | None) -> None:
    """Put a certificate's facts in ``block["cert"]``, or why they could not
    be read in ``block["error"]``."""
    if info is None:
        block["error"] = error
        return
    warnings = list(info.warnings)
    if _names_none_of_this_servers_addresses(info.sans):
        warnings.append("hostname-mismatch")
    block["cert"] = {
        "subject": info.subject,
        "issuer": info.issuer,
        "expires_at": info.expires_at.isoformat(),
        "days_until_expiry": info.days_until_expiry,
        "fingerprint": info.fingerprint_sha256,
        "sans": info.sans,
        "warnings": warnings,
    }


def _names_none_of_this_servers_addresses(sans: list[str]) -> bool:
    """The certificate names none of the names and addresses this server is
    reached at now, loopback aside (the addresses listened on, not a choice
    saved since: a change waiting for a restart has not moved the listener).
    Diagnostic only: a failure to look them up says nothing."""
    from openavc import listen
    from openavc import tls as tls_module

    try:
        hostnames, ips = tls_module.collect_local_identifiers(
            listen.certificate_addresses(listen.current())
        )
    except Exception:  # noqa: BLE001 — diagnostic-only, never block the endpoint
        return False
    current = (set(hostnames) | set(ips)) - {"127.0.0.1", "localhost", "::1"}
    return bool(current) and not current.intersection(sans)
