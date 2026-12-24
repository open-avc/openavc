"""Cloud config persistence (the pairing saved in cloud.json, so it survives a
restart), THE pairing this system holds, THE pairing state, and what an unpair
leaves on disk.

``held_pairing()`` is the one answer to which pairing this system holds (its
system id, its key and the endpoint its agent connects to), read where it is
kept each time it is asked: cloud.json, else a pairing in the system config.
The engine starts the agent from it (``pairing_to_start``), and a re-pair,
the unpair, the AI assistant's proxy, a signed problem report and the log
masking all ask it. Nothing keeps a copy: a pairing saved is a pairing every
reader sees.

``pairing_state(agent)`` is the one answer to whether this system is paired
with OpenAVC Cloud, connected, or stopped and why, with the words a screen
shows for it. ``/api/cloud/status`` serves it, and the Cloud Connection page,
the Dashboard's Cloud tile, the trusted certificate card, the listen preview's
remote-access check and the AI assistant's availability all ask it rather than
deciding "paired" from a field of their own.

A stop is a reason the agent gave up (``CloudAgent._give_up``), or a pairing
whose agent never started. ``STOP_REASONS`` holds each one's words, which the
agent fills in when it stops.

An unpair (``cloud/unpair.unpair``, the only caller of ``forget_pairing``)
leaves cloud.json holding no pairing and a marker: why the pairing was let go,
which the not-paired state words when nobody here chose it
(``UNPAIRED_WORDS``), and a fingerprint of the system config's own pairing
key, so a pairing given through ``OPENAVC_CLOUD_*`` with that key is not held
again (``pairing_to_start`` logs which variables to change). Every change to
the pairing takes ``pairing_lock()``.
"""

import asyncio
import hashlib
import json
import logging
import os
import stat
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openavc.config as cfg
from openavc.cloud.address import api_url, endpoint_is_encrypted
from openavc.core.project_unit import CLOUD_PAIRING_FILE
from openavc.system_config import get_system_config
from openavc.utils.fileio import atomic_write_text, TempName

log = logging.getLogger(__name__)

CLOUD_CONFIG_FILE = CLOUD_PAIRING_FILE

# The five pairing states.
NOT_PAIRED = "not_paired"
CONNECTING = "connecting"  # paired, the first try still under way: nothing has failed
RETRYING = "retrying"  # paired, a try failed or the connection dropped: trying again
CONNECTED = "connected"
STOPPED = "stopped"  # paired, nothing trying: STOP_REASONS says why


@dataclass(frozen=True)
class StopReason:
    """What a screen says for one stop: a short label and a sentence naming
    what happened and what to do. The sentence is a ``str.format`` template
    the agent fills in when it stops."""

    label: str
    sentence: str


STOP_REASONS: dict[str, StopReason] = {
    "version_mismatch": StopReason(
        "Needs update",
        "This system speaks cloud protocol {supported}, but the cloud requires "
        "{required}. Update OpenAVC on this system to reconnect.",
    ),
    "insecure_endpoint": StopReason(
        "Not encrypted",
        "This cloud address is not encrypted, so this system will not connect "
        "to it ({endpoint}). Unpair, then pair again with the cloud's https:// "
        "address, or ask the cloud's operator to serve it over https.",
    ),
    # Paired on disk, with no agent running.
    "not_started": StopReason(
        "Not running",
        "The connection to OpenAVC Cloud did not start. Check the server log "
        "for the reason, then restart OpenAVC to try again.",
    ),
}

# Why a pairing was let go (cloud/unpair.unpair).
UNPAIRED_HERE = "unpaired"  # somebody pressed Unpair on this system
REPAIRED = "repaired"  # a new pairing took its place
KEY_REFUSED = "key_refused"  # the cloud refused the key: every stops_agent refusal
UNPAIR_REASONS = (UNPAIRED_HERE, REPAIRED, KEY_REFUSED)

# What the not-paired state says after an unpair nobody here chose. The
# cloud's refusal cannot tell a portal unpair from a closed account or a space
# paired again elsewhere, so the sentence names all three.
UNPAIRED_WORDS: dict[str, StopReason] = {
    KEY_REFUSED: StopReason(
        "Not paired",
        "The cloud no longer accepts this system's key (it was unpaired in the "
        "portal, its account was closed, or the space was paired to another "
        "system). Pair it again to reconnect; to keep its history, use a "
        "reconnect token for this space.",
    ),
}

_CONNECTED_LABEL = "Connected"
_CONNECTING_LABEL = "Connecting…"
# Also the cloud agent's service record until its first try ends (cloud/agent.py).
CONNECTING_SENTENCE = "Connecting to OpenAVC Cloud. This usually takes a few seconds."
_RETRYING_LABEL = "Disconnected"
RETRYING_SENTENCE = (
    "This system is trying to reach the cloud and reconnects on its own once "
    "the cloud answers."
)
_NOT_PAIRED_LABEL = "Not set up"


def stop_sentence(reason: str, **facts: Any) -> str:
    """The sentence a stop shows, its facts filled in. KeyError for a reason
    with no words, so a new stop cannot reach a screen unworded."""
    return STOP_REASONS[reason].sentence.format(**facts)


@dataclass(frozen=True)
class PairingState:
    """Whether this system is paired, connected, or stopped and why."""

    state: str
    label: str
    sentence: str = ""
    reason: str = ""
    system_id: str = ""
    endpoint: str = ""

    @property
    def paired(self) -> bool:
        return self.state != NOT_PAIRED


@dataclass(frozen=True)
class HeldPairing:
    """A pairing as it is kept: the system id, the endpoint its agent connects
    to, and the key as stored (hex, or text: ``key_bytes`` reads it)."""

    system_id: str
    endpoint: str
    system_key: str

    @property
    def whole(self) -> bool:
        """Whether it holds its id and its key: only a whole pairing is held."""
        return bool(self.system_id and self.system_key)

    @property
    def key_bytes(self) -> bytes:
        return system_key_bytes(self.system_key)


def held_pairing() -> HeldPairing | None:
    """THE pairing this system holds, or None, read where it is kept each
    time it is asked (``_pairing_turned_on`` says where). Only a whole one,
    its system id and its key, is held: an id with no key starts nothing and
    pairs nothing, wherever it is set."""
    pairing = _pairing_turned_on()
    return pairing if pairing is not None and pairing.whole else None


def pairing_to_start() -> HeldPairing | None:
    """The pairing the engine starts the agent from (``held_pairing``), or
    None. A pairing turned on that starts none says why in the log: one
    missing its id or key, or one in the system config an unpair let go,
    naming what to change."""
    pairing = _pairing_turned_on()
    if pairing is None:
        if _configured_pairing_let_go():
            log.warning(_let_go_words())
        return None
    if not pairing.whole:
        log.warning("Cloud agent: enabled but missing system_key or system_id, skipping")
        return None
    log.info("Cloud agent: starting (system_id=%s)", pairing.system_id)
    return pairing


def _pairing_turned_on() -> HeldPairing | None:
    """The pairing turned on, whole or not, or None when none is.

    cloud.json's when it turns one on there, which the pair route writes and
    which outranks the system config, whole or not; its endpoint, when it
    names none, is the system config's. Else the system config's cloud
    section (``OPENAVC_CLOUD_*``, or system.json's), unless an unpair let its
    key go."""
    saved = load_cloud_config()
    if saved.get("enabled"):
        return HeldPairing(
            str(saved.get("system_id") or ""),
            str(saved.get("endpoint") or get_system_config().get("cloud", "endpoint") or ""),
            str(saved.get("system_key") or ""),
        )
    configured = _configured_pairing()
    if configured is None or _let_go(saved, configured.system_key):
        return None
    return configured


def _configured_pairing() -> HeldPairing | None:
    """The pairing the system config's cloud section turns on
    (``OPENAVC_CLOUD_*``, or system.json's), whole or not, or None. Pairing
    and unpairing never write the system config, so this is the pairing a
    restart would read again."""
    syscfg = get_system_config()
    if not syscfg.get("cloud", "enabled"):
        return None
    return HeldPairing(*(
        str(syscfg.get("cloud", key) or "") for key in ("system_id", "endpoint", "system_key")
    ))


def configured_cloud_url() -> str:
    """The HTTP address of the cloud the system config names, paired or not,
    or "" for one that is not encrypted, where no key may be sent."""
    endpoint = str(get_system_config().get("cloud", "endpoint") or "")
    return api_url(endpoint).rstrip("/") if endpoint_is_encrypted(endpoint) else ""


def pairing_state(agent: Any | None) -> PairingState:
    """THE pairing state, from the running agent when there is one, else from
    the pairing this system holds (``held_pairing``).

    A running agent decides it, whatever cloud.json says: a system paired
    through ``OPENAVC_CLOUD_*`` has no file. With no agent, a held pairing is
    stopped as ``not_started``, and no pairing is not paired, with the words
    of the unpair that left it so when nobody here chose it.
    """
    if agent is not None:
        return _agent_pairing(agent.get_status())
    held = held_pairing()
    if held is None:
        return _not_paired()
    return PairingState(
        STOPPED, STOP_REASONS["not_started"].label, stop_sentence("not_started"),
        "not_started", held.system_id, held.endpoint,
    )


def _agent_pairing(status: dict[str, Any]) -> PairingState:
    """The pairing state a running agent's ``get_status()`` says."""
    ids = {
        "system_id": status.get("system_id") or "",
        "endpoint": status.get("endpoint") or "",
    }
    if status.get("connected"):
        return PairingState(CONNECTED, _CONNECTED_LABEL, **ids)
    reason = status.get("stop_reason")
    if reason:
        return PairingState(
            STOPPED, STOP_REASONS[reason].label, status.get("stop_detail") or "", reason, **ids,
        )
    if status.get("tries_failed"):
        return PairingState(RETRYING, _RETRYING_LABEL, RETRYING_SENTENCE, **ids)
    return PairingState(CONNECTING, _CONNECTING_LABEL, CONNECTING_SENTENCE, **ids)


def _not_paired() -> PairingState:
    """Not paired, said in the words of the unpair that left it so when they
    are an unpair nobody here chose (``UNPAIRED_WORDS``)."""
    reason = unpaired_reason()
    words = UNPAIRED_WORDS.get(reason)
    if words is None:
        return PairingState(NOT_PAIRED, _NOT_PAIRED_LABEL, reason=reason)
    return PairingState(NOT_PAIRED, words.label, words.sentence, reason)


def unpaired_reason() -> str:
    """Why the last pairing was let go (one of ``UNPAIR_REASONS``), from
    cloud.json's marker, or "" when it holds none or holds a pairing."""
    saved = load_cloud_config()
    marker = saved.get("unpaired")
    if saved.get("enabled") or not isinstance(marker, dict):
        return ""
    reason = marker.get("reason")
    return reason if reason in UNPAIR_REASONS else ""


def unpaired_sentence(reason: str) -> str:
    """What the not-paired state says after an unpair for ``reason``, or ""."""
    words = UNPAIRED_WORDS.get(reason)
    return words.sentence if words else ""


def _key_fingerprint(key: str) -> str:
    """What the unpair marker keeps of a key: never the key itself."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _let_go(saved: dict, key: str) -> bool:
    """Whether cloud.json's unpair marker names the system config's pairing
    with ``key`` as let go."""
    marker = saved.get("unpaired")
    if saved.get("enabled") or not isinstance(marker, dict):
        return False
    return bool(key) and marker.get("config_key_sha256") == _key_fingerprint(key)


def _configured_pairing_key() -> str:
    """The key of a whole pairing in the system config, or ""."""
    configured = _configured_pairing()
    return configured.system_key if configured is not None and configured.whole else ""


def system_key_bytes(key: str | bytes) -> bytes:
    """A system key as bytes: stored as hex, else taken as text."""
    if not key:
        return b""
    if isinstance(key, bytes):
        return key
    try:
        return bytes.fromhex(key)
    except ValueError:
        return key.encode("utf-8")


def forget_pairing(reason: str, system_key: bytes) -> bool:
    """Let go of the pairing that holds ``system_key``: cloud.json keeps no
    pairing, only the marker (why, and the fingerprint of the system
    config's own pairing key, if it holds one), so ``held_pairing`` answers
    none. ``cloud/unpair.unpair`` is the only caller.

    False, and nothing changed, when a newer pairing (another key, saved
    since this one) holds the system: an old agent's late refusal never
    clears what replaced it. A cloud.json that cannot be written raises
    OSError with the pairing still held, so the unpair can be tried again.
    """
    saved = load_cloud_config()
    if saved.get("enabled") and system_key_bytes(saved.get("system_key", "")) != system_key:
        log.info("Cloud pairing: a newer pairing is saved; leaving it in place")
        return False
    marker: dict[str, str] = {"reason": reason}
    configured = _configured_pairing_key()
    if configured:
        marker["config_key_sha256"] = _key_fingerprint(configured)
    save_cloud_config({
        "enabled": False, "system_key": "", "system_id": "", "endpoint": "",
        "unpaired": marker,
    })
    return True


_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


def pairing_lock() -> asyncio.Lock:
    """The lock every change to the pairing holds (a pair, a re-pair, an
    unpair, the agent's own unpair on a refused key), so two never interleave:
    a refusal arriving during a re-pair cannot clear the pairing that replaced
    it. One per event loop; a server runs one."""
    loop = asyncio.get_running_loop()
    lock = _locks.get(loop)
    if lock is None:
        lock = _locks[loop] = asyncio.Lock()
    return lock


def _config_path() -> Path:
    """Get the cloud config file path (next to the project file)."""
    project_path = Path(cfg.PROJECT_PATH)
    return project_path.parent / CLOUD_CONFIG_FILE


def load_cloud_config() -> dict:
    """Load cloud config from disk. Returns empty dict if not found."""
    path = _config_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        log.warning("Failed to load cloud config from %s: %s", path, e)
        return {}


def remote_access_set_up(agent: object | None) -> bool:
    """Whether this system is paired with OpenAVC Cloud, so remote access
    through it works: ``pairing_state(agent).paired``, what
    ``/api/cloud/status`` reports as ``enabled``.

    system.json's ``cloud`` section reading ``enabled: false`` never makes a
    system unpaired: pairing writes cloud.json, and a paired, connected system
    can read ``enabled: false`` there. Only a whole pairing in that section
    (an ``OPENAVC_CLOUD_*`` one) counts."""
    return pairing_state(agent).paired


def save_cloud_config(config: dict) -> None:
    """Save cloud config to disk (atomic write to prevent corruption).

    The file holds the system master key — the root credential for the cloud
    trust boundary — so it is written owner read/write only (0600) on POSIX,
    matching how TLS private keys are persisted (``openavc/tls.py``). ``mkstemp``
    already creates the temp file 0600 and ``os.replace`` preserves that, but
    the mode is set explicitly, on the temp file before it is put in place, so
    the guarantee doesn't silently rest on that implementation detail (a
    future switch to a plain write would default to 0644 under a typical
    umask). On Windows the data dir's ACL is user-only by
    inheritance, as for the TLS keys, so no chmod is applied.
    """
    path = _config_path()
    owner_only = stat.S_IRUSR | stat.S_IWUSR if os.name == "posix" else None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # On disk whole before this returns (utils/fileio): a power cut
        # never leaves an empty file, which would read as unpaired.
        atomic_write_text(path, json.dumps(config, indent=2), owner_only, temp=TempName("cloud_"))
        log.info("Saved cloud config to %s", path)
    except OSError as e:
        log.error("Failed to save cloud config to %s: %s", path, e)
        raise


def _configured_pairing_let_go() -> bool:
    """Whether the system config holds a whole pairing whose key an unpair
    let go, with no pairing in cloud.json in its place."""
    saved = load_cloud_config()
    return not saved.get("enabled") and _let_go(saved, _configured_pairing_key())


def _let_go_words() -> str:
    """The log line for a configured pairing an unpair let go, at the agent's
    start: where it is set, and what to change."""
    syscfg = get_system_config()
    held = [
        var for var in (
            syscfg.env_override("cloud", key) for key in ("enabled", "system_id", "system_key")
        ) if var
    ]
    if not held:
        return (
            "OpenAVC Cloud: this system was unpaired, so the pairing in the cloud "
            "section of system.json is not used. To pair it again, pair it on the "
            "Programmer's Cloud Connection page, or put a new pairing's system_id "
            "and system_key in that section."
        )
    named = ", ".join(held[:-1]) + f" and {held[-1]}" if len(held) > 1 else held[0]
    return (
        f"OpenAVC Cloud: this system was unpaired, so the pairing set in {named} "
        "is not used. To pair it again, remove those variables and pair it on the "
        "Programmer's Cloud Connection page, or set them to a new pairing's "
        "system id and key."
    )
