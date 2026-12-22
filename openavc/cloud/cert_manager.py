"""
OpenAVC Cloud — Trusted-certificate manager.

Drives the cloud-issued certificate flow over the agent's WebSocket:

    cert_request {}          -> cert_result {status:"enrollment", label, zone}
    cert_request {csr_pem}   -> cert_result {status:"issued", certificate_chain, ...}
                              | cert_result {status:"error", error, detail}

The private key is generated here and never leaves the instance — only the
CSR (SANs exactly ``{*.<label>.<zone>, <label>.<zone>}``) goes up. On an
issued result the chain + key are installed via ``openavc.tls`` and the
running TLS listener hot-swaps to the new certificate on its next handshake.

Renewals arrive two ways: the cloud sends ``cert_renew_due`` to connected
agents whose certs entered the renewal window, and the manager self-checks
on every connect (covers instances that were offline through the window).
Each renewal uses a fresh key.

Failed issuance retries once per day — never a tight loop (Let's Encrypt
integration guidance) — with a user-initiated request as the early-retry
override. The cloud's own nudges bypass the local backoff; its renewal loop
is failure-aware and already paces them.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any

from openavc.cloud.protocol import (
    CERT_RENEW_DUE, CERT_REQUEST, CERT_RESULT, CERT_STATUS, CERTIFICATE_NAMES,
    build_cert_request_payload, build_cert_status_payload, read_as,
)
from openavc.cert_pair import key_matches
from openavc.core.runtime_services import OFF
from openavc.core.supervision import RETRYING, RUNNING, Fault, Listener, Schedule, Supervisor
from openavc.utils.background import in_background
from openavc.utils.logger import get_logger

log = get_logger(__name__)

# The cloud aborts an ACME order at 180s; if no cert_result lands well past
# that, the request is lost (dropped connection mid-flow) and must be retried.
RESULT_TIMEOUT = 300

# Client-side backoff after a failed issuance: retry daily, moved by up to a
# tenth either way, so systems whose issuance failed together (the cloud's
# certificate authority down) do not all ask again in the same second. The
# Settings card's manual action clears this for an early retry. (The tries
# run on a supervisor, core/supervision.py.)
RETRY = Schedule(first=24 * 3600, jitter=0.1)

# "busy" is not an issuance failure — a prior order (e.g. from before a
# reconnect) is still running cloud-side and will finish on its own. Retry
# soon rather than burning a day.
BUSY_RETRY = Schedule(first=300)

# What a failed issuance says, by its code: the Settings card's words and the
# service record's reason (core/runtime_services.py). A code the cloud names in
# a word of its own reads "Issuance failed (<code>)."; anything else it sends
# is not repeated.
ISSUANCE_WORDS = {
    "rate_limited": "Too many certificate requests today. An automatic retry is scheduled.",
    "acme_failed": "The certificate authority could not complete issuance. "
                   "An automatic retry is scheduled.",
    "dns_failed": "Certificate validation failed at the DNS step. An automatic retry is scheduled.",
    "not_available": "The cloud service does not offer trusted certificates for this system.",
    "busy": "A certificate request is already in progress.",
    "timeout": "No response from the cloud. An automatic retry is scheduled.",
    "install_failed": "The issued certificate could not be installed on this system.",
    "invalid_csr": "The cloud rejected the certificate request.",
    "invalid_enrollment": "The cloud sent an unexpected enrollment response.",
    "internal": "The cloud hit an internal error during issuance. An automatic retry is scheduled.",
}
_CODE_WORD = re.compile(r"^[a-z0-9_]{1,40}$")

# The record's reason while a certificate is wanted and none is good yet:
# before the cloud connects, and while a request is under way.
WAITING_FOR_CLOUD = "Waiting for the connection to OpenAVC Cloud to ask for a certificate."
ASKING_FOR_ONE = "Asking OpenAVC Cloud for a certificate."


def issuance_words(code: str) -> str:
    """What a failed issuance with ``code`` says (ISSUANCE_WORDS)."""
    if code in ISSUANCE_WORDS:
        return ISSUANCE_WORDS[code]
    return f"Issuance failed ({code})." if _CODE_WORD.match(code) else "Issuance failed."


# The enrollment label/zone cross the cloud trust boundary and become both
# CSR names and served hostnames — accept only plain lowercase DNS labels.
_DNS_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


def _valid_dns_name(name: str, max_labels: int = 10) -> bool:
    if not isinstance(name, str) or not 0 < len(name) <= 253:
        return False
    parts = name.split(".")
    if len(parts) > max_labels:
        return False
    return all(_DNS_LABEL_RE.fullmatch(part) for part in parts)


def generate_key_and_csr(label: str, zone: str) -> tuple[bytes, str]:
    """Fresh EC P-256 key + CSR whose SANs are exactly the wire contract's
    certificate names (``*.label.zone`` and ``label.zone``).

    Returns ``(key_pem_bytes, csr_pem_str)``. The subject is empty — the
    names live in the SAN extension, which is all the issuance path reads.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([]))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName(name.format(label=label, zone=zone))
                    for name in CERTIFICATE_NAMES
                ]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    csr_pem = csr.public_bytes(serialization.Encoding.PEM).decode("ascii")
    return key_pem, csr_pem


class CertificateManager:
    """Agent subsystem for the trusted-certificate flow.

    Wired like the other agent subsystems (constructed by the engine, attached
    via ``agent.set_cert_manager``). The agent calls :meth:`start` once a
    session is established and :meth:`stop` on disconnect/shutdown; downstream
    ``cert_result`` / ``cert_renew_due`` messages are dispatched to the
    ``handle_*`` methods. ``enable`` / ``disable`` / ``request_certificate``
    are the surface the REST layer drives, and ``set_aside`` is the unpair's
    (``cloud/unpair.unpair``).

    Single-flight by design: ``_phase`` walks idle -> enrolling -> issuing ->
    idle, and the pending private key exists only in memory between the CSR
    going up and the chain coming down. An unsolicited "issued" result can
    never install anything — there is no key to pair it with.
    """

    def __init__(self, agent: Any, system_config: Any, *, tell: Listener | None = None) -> None:
        self._agent = agent
        self._syscfg = system_config
        # Who hears how the certificate is (its service record): running
        # while a good one is served, retrying or given up with why, off.
        self._tell = tell

        self._phase = "idle"  # idle | enrolling | issuing
        self._pending_key_pem: bytes | None = None
        self._hostname_suffix = ""  # "<label>.<zone>" once known

        self._watchdog_task: asyncio.Task | None = None
        self._retry_task: asyncio.Task | None = None
        self._self_check_task: asyncio.Task | None = None

        # The issuance's tries: every failure is waited out on RETRY (busy on
        # BUSY_RETRY), but a session that does not offer trusted certificates
        # is a permanent fault, given up on until someone asks again. It also
        # holds when the next automatic try is due, the gate on self-initiated
        # attempts, which outlives a dropped connection (stop cancels only the
        # timer; start arms it again for the time left).
        self._supervisor = Supervisor(RETRY, tell=tell)
        self._last_error = ""
        self._last_error_detail = ""
        self._last_attempt_at = ""

    # --- Lifecycle (driven by the agent) ---

    async def start(self) -> None:
        """Session established — run the connect-time self-check."""
        self._self_check_task = in_background(
            self._connect_self_check(), log, "Trusted certificate: the connect-time self-check failed",
        )

    async def stop(self) -> None:
        """Disconnect/shutdown — drop any in-flight request.

        The pending key (if any) is discarded; a half-finished flow simply
        restarts from enrollment on the next connect. Idempotent — the agent
        calls this from both its per-connection cleanup and full stop.
        """
        for attr in ("_self_check_task", "_watchdog_task", "_retry_task"):
            task: asyncio.Task | None = getattr(self, attr)
            setattr(self, attr, None)
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._phase = "idle"
        self._pending_key_pem = None

    def tell_how_it_is(self) -> None:
        """Say how the certificate is before the cloud connects: off when
        the setting is, running while an installed one is still good, else
        waiting for the connection to ask for one."""
        if not self.enabled():
            self._say(OFF)
        else:
            self._say_installed_or(WAITING_FOR_CLOUD)

    def _say_installed_or(self, reason: str) -> None:
        """Running while an installed certificate is still good, else
        retrying with ``reason``."""
        from openavc import tls

        facts = tls.read_cloud_cert_facts(self._syscfg.data_dir)
        if facts and not facts["expired"]:
            self._say(RUNNING)
        else:
            self._say(RETRYING, reason)

    # --- Public surface (REST endpoints / Settings) ---

    def enabled(self) -> bool:
        return bool(self._syscfg.get("tls", "cloud_cert", False))

    async def enable(self) -> tuple[bool, str]:
        """Turn the feature on and request a certificate (user-initiated).
        Raises OSError, still off, when the setting cannot be saved."""
        with self._syscfg.saved_or_put_back():
            self._syscfg.set("tls", "cloud_cert", True)
        return await self.request_certificate(manual=True)

    async def disable(self) -> None:
        """Turn the feature off: stop serving, delete files, tell the cloud.

        The cloud notification is best-effort — disable never blocks on cloud
        reachability. Certs are short-lived; the label simply stops renewing.
        Raises OSError, still on, when the setting cannot be saved.
        """
        with self._syscfg.saved_or_put_back():
            self._syscfg.set("tls", "cloud_cert", False)
        await self._put_away()
        self._set_state("disabled", "")
        log.info("Trusted certificate disabled — serving self-signed only")
        await self._send_status("disabled")

    async def set_aside(self) -> None:
        """The pairing was let go (cloud/unpair.unpair): stop serving the
        certificate and delete it, its name belonging to that pairing, and
        leave the trusted-certificate setting as it is, so the next pairing's
        connect-time self-check asks for a new one without anyone asking.
        Nothing is sent: the pairing this would tell is gone."""
        await self._put_away()
        self._set_state("unpaired", "")
        log.info("Trusted certificate set aside with the pairing — serving self-signed only")

    async def _put_away(self) -> None:
        """Drop any request in flight, stop serving the certificate and
        delete its files, and forget its name, failures and backoff."""
        from openavc import tls

        await self.stop()
        tls.remove_cloud_cert(self._syscfg.data_dir)
        self._hostname_suffix = ""
        self._last_error = ""
        self._last_error_detail = ""
        self._supervisor.start_over()

    async def request_certificate(self, *, manual: bool = False) -> tuple[bool, str]:
        """Start an issuance attempt. Returns (started, reason_if_not).

        ``manual=True`` (a user clicking the Settings action) clears the
        daily failure backoff; automatic callers respect it.
        """
        if self._phase != "idle":
            return False, "busy"
        if not getattr(self._agent, "connected", False):
            return False, "not_connected"
        if manual:
            # A person asking is a fresh start, whatever came before.
            self._supervisor.start_over()
            self._cancel_retry()
        if not self._agent.has_capability("trusted_certs"):
            self._fail(
                "not_available",
                "The cloud session does not offer trusted certificates",
                cause=Fault.PERMANENT,
            )
            return False, "not_available"
        if self._supervisor.left():
            return False, "backoff"
        await self._begin_request()
        return True, ""

    def get_status(self) -> dict[str, Any]:
        """Manager-side facts for the tls-status endpoint."""
        return {
            "enabled": self.enabled(),
            "phase": self._phase,
            "hostname_suffix": self._hostname_suffix,
            "last_error": self._last_error,
            "last_error_detail": self._last_error_detail,
            "last_error_words": issuance_words(self._last_error) if self._last_error else "",
            "last_attempt_at": self._last_attempt_at,
            "retry_pending": self._phase == "idle" and self._supervisor.left() is not None,
        }

    # --- Downstream message handlers (dispatched by the agent) ---

    async def handle_cert_result(self, msg: dict[str, Any]) -> None:
        payload = read_as(CERT_RESULT, msg)
        status = payload["status"]

        if status == "enrollment":
            await self._on_enrollment(payload)
        elif status == "issued":
            await self._on_issued(payload)
        elif status == "error":
            if self._phase == "idle":
                # e.g. the tail of a request from before a reconnect
                log.info(
                    "Trusted certificate: ignoring stray error result — %s",
                    payload["error"],
                )
                return
            self._clear_pending()
            code = str(payload["error"])
            detail = str(payload["detail"])
            self._fail(code, detail, schedule=BUSY_RETRY if code == "busy" else None)
        else:
            log.warning("Trusted certificate: unknown cert_result status %r", status)

    async def handle_renew_due(self, msg: dict[str, Any]) -> None:
        payload = read_as(CERT_RENEW_DUE, msg)
        if not self.enabled():
            # Disabled locally (possibly while offline) — remind the cloud so
            # it can stop nudging and tombstone the label.
            log.info("Trusted certificate: cert_renew_due ignored — feature disabled")
            await self._send_status("disabled")
            return
        if self._phase != "idle":
            return
        log.info(
            "Trusted certificate: cloud reports renewal due (expires %s) — renewing",
            payload["expires_at"],
        )
        # The cloud paces these nudges (its renewal loop is failure-aware),
        # so they intentionally bypass the local daily backoff.
        await self._begin_request()

    # --- Flow internals ---

    async def _begin_request(self) -> None:
        self._phase = "enrolling"
        self._pending_key_pem = None
        self._last_attempt_at = datetime.now(timezone.utc).isoformat()
        self._set_state("requesting", "")
        self._arm_watchdog()
        await self._agent.send_message(CERT_REQUEST, build_cert_request_payload())

    async def _on_enrollment(self, payload: dict[str, Any]) -> None:
        if self._phase != "enrolling":
            log.info("Trusted certificate: ignoring unexpected enrollment result")
            return
        label = payload["label"]
        zone = payload["zone"]
        if not (_valid_dns_name(label, max_labels=1) and _valid_dns_name(zone)):
            self._clear_pending()
            self._fail(
                "invalid_enrollment",
                f"Cloud sent an invalid label/zone ({label!r}, {zone!r})",
            )
            return
        key_pem, csr_pem = generate_key_and_csr(label, zone)
        self._pending_key_pem = key_pem
        self._hostname_suffix = f"{label}.{zone}"
        self._phase = "issuing"
        self._arm_watchdog()  # fresh window for the ACME round-trip
        log.info("Trusted certificate: requesting issuance for *.%s", self._hostname_suffix)
        await self._agent.send_message(CERT_REQUEST, build_cert_request_payload(csr_pem))

    async def _on_issued(self, payload: dict[str, Any]) -> None:
        if self._phase != "issuing" or not self._pending_key_pem:
            # Without the matching in-memory key a pushed chain is unusable,
            # so unsolicited "issued" results are inert by construction.
            log.info("Trusted certificate: ignoring cert_result with no request pending")
            return
        key_pem = self._pending_key_pem
        chain_pem = payload["certificate_chain"]
        self._clear_pending()

        from openavc import tls

        try:
            state = tls.install_cloud_cert(self._syscfg.data_dir, chain_pem, key_pem)
        except tls.TLSConfigError as exc:
            self._fail("install_failed", str(exc))
            return

        self._hostname_suffix = state.hostname_suffix
        self._last_error = ""
        self._last_error_detail = ""
        self._cancel_retry()
        self._supervisor.succeeded()
        self._set_state("installed", "")
        if self._agent.state:
            self._agent.state.set(
                "system.cloud.cert_hostname", state.hostname_suffix, source="cloud"
            )
        log.info(
            "Trusted certificate installed for *.%s (expires %s)",
            state.hostname_suffix,
            state.expires_at.date().isoformat(),
        )
        await self._send_status("installed")

    async def _connect_self_check(self) -> None:
        """On connect: request a cert if enrolled and missing/expired/due.

        Covers instances that slept through their renewal window (the cloud
        only nudges connected agents) and first issuances that failed before
        a restart.
        """
        try:
            if not self.enabled():
                self._set_state("disabled", "")
                return
            if not self._agent.has_capability("trusted_certs"):
                self._fail(
                    "not_available",
                    "The cloud session does not offer trusted certificates",
                    cause=Fault.PERMANENT,
                )
                return
            due, reason = self._renewal_due()
            if not due:
                self._set_state("installed", "")
                return
            if self._supervisor.left():
                # The retry pending when the connection dropped comes back
                # with it, for the time left.
                log.info("Trusted certificate: %s, but in failure backoff", reason)
                self._schedule_retry()
                return
            if self._phase != "idle":
                return
            log.info("Trusted certificate: %s — requesting", reason)
            await self._begin_request()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Trusted certificate: connect-time self-check failed")

    def _renewal_due(self) -> tuple[bool, str]:
        """Check the installed cert against the 2/3-lifetime renewal point."""
        from cryptography import x509

        from openavc import tls

        cert_path, key_path = tls.cloud_cert_paths(self._syscfg.data_dir)
        if not cert_path.exists() or not key_path.exists():
            return True, "no certificate installed"
        try:
            cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
            if not key_matches(cert_path.read_bytes(), key_path.read_bytes()):
                return True, "installed certificate has another one's key"
        except (ValueError, OSError) as exc:
            return True, f"installed certificate unreadable ({exc})"
        not_before = cert.not_valid_before_utc
        not_after = cert.not_valid_after_utc
        now = datetime.now(timezone.utc)
        if not_after <= now:
            return True, "installed certificate expired"
        renew_at = not_before + (not_after - not_before) * tls.CLOUD_RENEWAL_FRACTION
        if now >= renew_at:
            return True, "renewal window open"
        return False, ""

    # --- Failure handling / backoff ---

    def _fail(
        self,
        code: str,
        detail: str,
        *,
        cause: object = Fault.TRANSIENT,
        schedule: Schedule | None = None,
    ) -> None:
        """A try failed: say so, and ask the supervisor for the next one
        (``schedule`` for a cause that names its own wait). A permanent
        ``cause`` is its give-up: no retry until someone asks again."""
        self._last_error = code
        self._last_error_detail = detail
        self._set_state("error", code)
        log.warning("Trusted certificate: issuance failed — %s: %s", code, detail)
        wait = self._supervisor.failed(cause, issuance_words(code), schedule=schedule)
        if wait is not None and self.enabled():
            self._schedule_retry()

    def _schedule_retry(self) -> None:
        """Arm the timer for the supervisor's next try."""
        self._cancel_retry()
        self._retry_task = in_background(
            self._retry_when_due(), log, "Trusted certificate: the retry timer failed",
        )
        log.info(
            "Trusted certificate: next automatic attempt in %.0f s", self._supervisor.left() or 0,
        )

    def _cancel_retry(self) -> None:
        task = self._retry_task
        self._retry_task = None
        if task and not task.done():
            task.cancel()

    async def _retry_when_due(self) -> None:
        try:
            # A timer can wake a hair before the time it was set for.
            while left := self._supervisor.left():
                await asyncio.sleep(left)
        except asyncio.CancelledError:
            return
        self._retry_task = None
        try:
            await self.request_certificate()
        except Exception:
            log.exception("Trusted certificate: scheduled retry failed")

    # --- Watchdog ---

    def _arm_watchdog(self) -> None:
        task = self._watchdog_task
        if task and not task.done():
            task.cancel()
        self._watchdog_task = in_background(
            self._watchdog(), log, "Trusted certificate: the answer watchdog failed",
        )

    async def _watchdog(self) -> None:
        try:
            await asyncio.sleep(RESULT_TIMEOUT)
        except asyncio.CancelledError:
            return
        self._watchdog_task = None
        if self._phase == "idle":
            return
        phase = self._phase
        self._phase = "idle"
        self._pending_key_pem = None
        self._fail(
            "timeout",
            f"No cert_result received within {RESULT_TIMEOUT}s (phase: {phase})",
        )

    def _clear_pending(self) -> None:
        self._phase = "idle"
        self._pending_key_pem = None
        task = self._watchdog_task
        self._watchdog_task = None
        if task and not task.done():
            task.cancel()

    # --- Reporting ---

    def _set_state(self, status: str, error_code: str) -> None:
        state = getattr(self._agent, "state", None)
        if state:
            state.set("system.cloud.cert_status", status, source="cloud")
            state.set("system.cloud.cert_error", error_code, source="cloud")
            if status in ("disabled", "unpaired"):
                state.set("system.cloud.cert_hostname", "", source="cloud")
        # The record follows the status it reaches without a try (a failed
        # try is the supervisor's to tell).
        if status == "installed":
            self._say(RUNNING)
        elif status in ("disabled", "unpaired"):
            self._say(OFF)
        elif status == "requesting":
            self._say_installed_or(ASKING_FOR_ONE)

    def _say(self, state: str, reason: str = "") -> None:
        if self._tell is not None:
            self._tell(state, reason)

    async def _send_status(self, state_str: str) -> None:
        try:
            await self._agent.send_message(
                CERT_STATUS, build_cert_status_payload(state_str)
            )
        except Exception:
            log.debug("Trusted certificate: cert_status send failed", exc_info=True)
