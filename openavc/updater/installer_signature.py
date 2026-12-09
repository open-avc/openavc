"""
THE check of a Windows installer's signature, made before an update or a
rollback runs it.

A Windows update runs the downloaded installer as SYSTEM through Task Scheduler
(``rollback._launch_installer_via_scheduler``), and a rollback runs the
installer kept in the data folder's ``update-cache`` the same way. Windows
checks nothing on that path: SmartScreen and the publisher prompt protect a
person opening a download, not a service handing a file to the scheduler. The
SHA-256 the update is checked against comes from the same place as the file
(the cloud's message, or the release's SHA256SUMS.txt), so it proves the
download is complete, not who made it, and a kept installer has no checksum at
all. This module is the check that does: ``manager._apply_windows`` and
``rollback._rollback_windows`` call ``check_installer`` before anything is
scheduled, the automatic rollback asks it before it puts any project back, and
a refusal runs nothing.

Two questions, and both must pass:

1. Does Windows trust the signature? ``Get-AuthenticodeSignature`` (which is
   WinVerifyTrust) answers: the file is byte-for-byte what was signed, the
   certificate chains to a root Windows trusts, and a timestamp vouches for
   when it was signed. The timestamp matters: the signing certificates live
   three days, so every installer older than that is valid only through it.
   This is why the chain is never rebuilt here: an X509Chain built on the
   signer certificate today reports it expired.
2. Is it OpenAVC's signature? Anyone can buy a valid one, so the signer must be
   OpenAVC LLC's identity as issued by Microsoft's code signing service (Azure
   Artifact Signing, the account release.yml signs with). What is pinned is
   chosen for what stays the same across releases:
   - the subject's CN, O, S (state) and C. L (the city) is left out: a move
     changes it, and an NC entity name is unique within the state already.
   - the issuer's O, and a CN that names one of Microsoft's "ID Verified CS"
     issuing CAs. The CA itself is not pinned: releases alternate between
     AOC CA 03 and AOC CA 04.
   Not pinned: the leaf thumbprint (a new certificate every few days), and the
   durable identity EKU (1.3.6.1.4.1.311.97.<n>.<n>.<n>.<n>). That EKU is
   Microsoft's suggested pin, but it belongs to the identity validation, and a
   validation that lapses is replaced by one with a new EKU, which would make
   every Windows install refuse every update at once.

Changing the signer (a new legal name, another state): ship a release that
accepts both identities, signed with the current one, before signing with the
new one. An install only ever trusts the identity its own code names.

The check runs Windows PowerShell 5.1 by absolute path (always present; a
PATH lookup as SYSTEM is a hijack risk), passes the file through an environment
variable so no path is ever parsed as script, and emits one JSON object that
the Python here judges. The script uses only a cmdlet and property reads, so it
also runs under Constrained Language Mode on locked-down machines.

``python -m openavc.updater.installer_signature <file>`` runs the same check
from a shell. release.yml runs it on every installer it signs, and CI's Windows
leg runs it on the latest release's installer and a tampered copy of it.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from openavc.utils.spawn import CREATE_NO_WINDOW

log = logging.getLogger(__name__)

# Who signs OpenAVC's Windows installer (the leaf certificate's subject), and
# who issues that certificate. Field names as Windows writes them: "S" is the
# state, which OpenSSL calls "ST".
SIGNER = {
    "CN": "OpenAVC LLC",
    "O": "OpenAVC LLC",
    "S": "North Carolina",
    "C": "US",
}
ISSUER_ORGANIZATION = "Microsoft Corporation"
ISSUER_NAME_PREFIX = "Microsoft ID Verified CS "

RELEASES_URL = "https://github.com/open-avc/openavc/releases"

# Long enough for a chain check that waits on revocation lists an isolated
# network never answers; the hash of the installer itself takes a second.
TIMEOUT_SECONDS = 120

# One line, single quotes only: it goes on the command line as one argument,
# and -EncodedCommand is what endpoint protection flags as malware.
_SCRIPT = (
    "$ErrorActionPreference = 'Stop'; "
    "$s = Get-AuthenticodeSignature -LiteralPath $env:OPENAVC_INSTALLER_PATH; "
    "$c = $s.SignerCertificate; "
    "@{status = [string]$s.Status; message = [string]$s.StatusMessage; "
    "subject = [string]$c.Subject; issuer = [string]$c.Issuer; "
    "thumbprint = [string]$c.Thumbprint} | ConvertTo-Json -Compress"
)

_REPORT_FIELDS = ("status", "message", "subject", "issuer", "thumbprint")


#: How a refusal names the installer an update downloaded.
DOWNLOADED = "the downloaded installer"

#: Windows' answers that are about the file itself, whichever machine asks.
#: Any other status (NotTrusted, UnknownError, ...) can be this machine's own
#: verdict: its trusted roots, its clock.
_FILE_STATUSES = ("Valid", "NotSigned", "HashMismatch")


def kept(version: str) -> str:
    """How a refusal names the installer a rollback to ``version`` runs."""
    return f"the kept v{version} installer"


class InstallerSignatureError(RuntimeError):
    """The installer was refused. The message is the sentence the user sees.

    ``problem`` is what is wrong, alone, for a sentence of the caller's own.
    ``of_the_file`` is True when the file itself is the answer (not signed,
    changed since it was signed, signed by someone else), False when this
    machine could not confirm it (the check did not run, or Windows did not
    trust the signature): a kept installer refused for what it is can be
    deleted, one this machine could not confirm is the only copy."""

    def __init__(self, message: str, problem: str = "", of_the_file: bool = False):
        super().__init__(message)
        self.problem = problem or message
        self.of_the_file = of_the_file


class SignatureUnreadable(RuntimeError):
    """Windows could not be asked about the signature at all."""


def _powershell() -> Path:
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    return Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def read_signature(path: Path) -> dict[str, str]:
    """Ask Windows about ``path``'s Authenticode signature.

    Returns the report as strings: ``status`` (Valid, NotSigned, HashMismatch,
    NotTrusted, ...), ``message`` (Windows' sentence for it), and the signer
    certificate's ``subject``, ``issuer`` and ``thumbprint`` (empty when there
    is no signer). Raises ``SignatureUnreadable`` when there is no answer.
    """
    return _report_from(_ask_windows(path))


def _ask_windows(path: Path) -> subprocess.CompletedProcess:
    """Run the check script on ``path``; ``SignatureUnreadable`` when it cannot run."""
    # PSModulePath is left out: started from PowerShell 7 (a terminal, a CI
    # step), 5.1 would inherit 7's module folders, find 7's copy of the module
    # Get-AuthenticodeSignature lives in, and fail to load it. Without it, 5.1
    # builds its own.
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    env["OPENAVC_INSTALLER_PATH"] = str(path)
    try:
        return subprocess.run(
            [str(_powershell()), "-NoLogo", "-NoProfile", "-NonInteractive",
             "-Command", _SCRIPT],
            capture_output=True, timeout=TIMEOUT_SECONDS, env=env,
            creationflags=CREATE_NO_WINDOW,
        )
    except FileNotFoundError:
        raise SignatureUnreadable("Windows PowerShell was not found") from None
    except subprocess.TimeoutExpired:
        raise SignatureUnreadable(
            f"the check did not finish within {TIMEOUT_SECONDS} seconds"
        ) from None
    except OSError as e:
        raise SignatureUnreadable(f"Windows PowerShell could not be started: {e}") from None


def _report_from(result: subprocess.CompletedProcess) -> dict[str, str]:
    """The report the check script printed; ``SignatureUnreadable`` when it
    failed or printed none."""
    if result.returncode != 0:
        raise SignatureUnreadable(
            _error_text(result.stderr)
            or f"Windows PowerShell exited with code {result.returncode}"
        )
    data = _last_json_line(result.stdout)
    if not isinstance(data, dict):
        raise SignatureUnreadable("Windows PowerShell returned no signature report")
    return {field: str(data.get(field) or "") for field in _REPORT_FIELDS}


def _last_json_line(stdout: bytes):
    """The script's last line read as JSON; None when there is none to read."""
    out = stdout.decode("utf-8", errors="replace").strip()
    if not out:
        return None
    try:
        return json.loads(out.splitlines()[-1])
    except json.JSONDecodeError:
        return None


def _error_text(stderr: bytes) -> str:
    """PowerShell's error message, which it wraps across lines, as one line.

    The message comes first; the "At line:" position report after it is cut.
    """
    words: list[str] = []
    for line in stderr.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if line.startswith(("At line:", "+ ")):
            break
        if line:
            words.append(line)
    return " ".join(words)[:300]


def _dn_fields(dn: str) -> dict[str, list[str]]:
    """A distinguished name as Windows writes it, field by field.

    ``CN=OpenAVC LLC, O=OpenAVC LLC, S=North Carolina, C=US``. A value holding
    a comma is quoted (``O="Acme, Inc."``), so the split honors quotes; a field
    may repeat, so each maps to every value it has.
    """
    fields: dict[str, list[str]] = {}
    for part in _dn_parts(dn):
        key, sep, value = part.partition("=")
        if not sep:
            continue
        key = key.strip().upper()
        if key == "ST":
            key = "S"
        fields.setdefault(key, []).append(_unquoted(value.strip()))
    return fields


def _dn_parts(dn: str) -> list[str]:
    """``dn`` split at each comma outside quotes."""
    parts: list[str] = []
    current: list[str] = []
    in_quotes = False
    for ch in dn:
        if ch == '"':
            in_quotes = not in_quotes
        if ch == "," and not in_quotes:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    parts.append("".join(current))
    return parts


def _unquoted(value: str) -> str:
    """A quoted value without its quotes, a doubled quote inside it made one."""
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1].replace('""', '"')
    return value


def _sentence_start(installer: str) -> str:
    return installer[:1].upper() + installer[1:]


def signature_problem(report: dict[str, str], installer: str = DOWNLOADED) -> str | None:
    """What is wrong with a signature report, as one sentence; None if nothing.
    ``installer`` is how the sentence names the file (``DOWNLOADED``, ``kept``)."""
    return _status_problem(report, installer) or _signer_problem(report, installer)


def _status_problem(report: dict[str, str], installer: str) -> str | None:
    """What Windows' status says is wrong; None when it says Valid."""
    status = report.get("status", "")
    if status == "NotSigned":
        return f"{_sentence_start(installer)} is not signed."
    if status == "HashMismatch":
        return f"{_sentence_start(installer)} was changed after it was signed."
    if status != "Valid":
        detail = report.get("message") or status or "no reason given"
        return f"Windows does not trust {installer}'s signature ({detail})."
    return None


def _signer_problem(report: dict[str, str], installer: str) -> str | None:
    """A valid signature that is not OpenAVC LLC's, as Microsoft issues it;
    None when it is."""
    named = _sentence_start(installer)
    subject = _dn_fields(report.get("subject", ""))
    if any(subject.get(key) != [value] for key, value in SIGNER.items()):
        signer = report.get("subject") or "an unnamed publisher"
        return f"{named} is signed by {signer}, not by OpenAVC LLC."
    if not _issued_by_microsoft(_dn_fields(report.get("issuer", ""))):
        return (
            f"{named}'s OpenAVC LLC certificate was issued by "
            f"{report.get('issuer') or 'an unnamed authority'}, not by Microsoft."
        )
    return None


def _issued_by_microsoft(issuer: dict[str, list[str]]) -> bool:
    """The issuer is one of Microsoft's "ID Verified CS" issuing CAs, named once."""
    names = issuer.get("CN", [""])
    return (
        issuer.get("O") == [ISSUER_ORGANIZATION]
        and len(names) == 1
        and names[0].startswith(ISSUER_NAME_PREFIX)
    )


@dataclass(frozen=True)
class _Refusal:
    """How a refusal names the installer (``named``), and the two ways on it
    offers: trying again (``again``) and running it by hand (``by_hand``,
    then ``download``)."""

    named: str
    again: str
    by_hand: str
    download: str

    @classmethod
    def worded(cls, version: str, rollback: bool) -> _Refusal:
        installer = f"OpenAVC-Setup-{version}.exe" if version else "the OpenAVC installer"
        download = f"download {installer} from {RELEASES_URL} and run it on this computer."
        if rollback:
            return cls(kept(version), "Try the rollback again", f"To go back to v{version}", download)
        return cls(DOWNLOADED, "Try the update again", "To update", download)

    def not_checked(self, reason: SignatureUnreadable) -> InstallerSignatureError:
        problem = f"{_sentence_start(self.named)}'s signature could not be checked ({reason})."
        return InstallerSignatureError(
            f"{problem} Nothing was installed. {self.again}, or {self.download}", problem,
        )

    def refused(self, problem: str, report: dict[str, str]) -> InstallerSignatureError:
        return InstallerSignatureError(
            f"{problem} Nothing was installed. {self.by_hand}, {self.download}",
            problem, of_the_file=report["status"] in _FILE_STATUSES,
        )


def check_installer(path: Path, version: str = "", *, rollback: bool = False) -> dict[str, str]:
    """Refuse ``path`` unless it carries OpenAVC LLC's valid signature.

    Returns the signature report when the installer may run. Raises
    ``InstallerSignatureError`` with the sentence for ``system.update_error``
    otherwise, and the caller runs nothing. ``rollback`` is a rollback to
    ``version`` running the installer kept for it, which the sentence names
    as kept rather than downloaded.
    """
    refusal = _Refusal.worded(version, rollback)
    try:
        report = read_signature(path)
    except SignatureUnreadable as e:
        log.error("Installer signature check could not run for %s: %s", path.name, e)
        raise refusal.not_checked(e) from None

    problem = signature_problem(report, refusal.named)
    if problem:
        _log_refusal(path, problem, report)
        raise refusal.refused(problem, report)

    log.info(
        "Installer signature verified for %s: %s (certificate %s)",
        path.name, report["subject"], report["thumbprint"],
    )
    return report


def _log_refusal(path: Path, problem: str, report: dict[str, str]) -> None:
    log.error(
        "Refusing installer %s: %s (status %s, signer %r, issuer %r, certificate %s)",
        path.name, problem, report["status"], report["subject"],
        report["issuer"], report["thumbprint"] or "none",
    )


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if len(sys.argv) != 2:
        print("usage: python -m openavc.updater.installer_signature <installer.exe>")
        sys.exit(2)
    try:
        found = check_installer(Path(sys.argv[1]))
    except InstallerSignatureError as e:
        print(f"REFUSED: {e}")
        sys.exit(1)
    print(f"ACCEPTED: signed by {found['subject']}")
