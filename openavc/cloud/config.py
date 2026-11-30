"""Cloud config persistence (the pairing saved in cloud.json, so it survives a
restart), THE pairing state, and what an unpair leaves on disk.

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
key, so a pairing given through ``OPENAVC_CLOUD_*`` with that key is not used
again at a restart (``apply_saved_cloud_config`` logs which variables to
change). Every change to the pairing takes ``pairing_lock()``.
"""

import asyncio
import hashlib
import json
import logging
import os
import stat
import tempfile
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openavc.config as cfg
from openavc.core.project_unit import CLOUD_PAIRING_FILE
from openavc.system_config import get_system_config

log = logging.getLogger(__name__)

CLOUD_CONFIG_FILE = CLOUD_PAIRING_FILE

# The four pairing states.
NOT_PAIRED = "not_paired"
CONNECTING = "connecting"  # paired, the agent trying to reach the cloud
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
_CONNECTING_LABEL = "Disconnected"
_CONNECTING_SENTENCE = (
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


def pairing_state(agent: Any | None) -> PairingState:
    """THE pairing state, from the running agent when there is one, else from
    the pairing this system is configured with (``_saved_pairing``).

    A running agent decides it, whatever cloud.json says: a system paired
    through ``OPENAVC_CLOUD_*`` has no file. With no agent, a configured
    pairing is stopped as ``not_started``, and no pairing is not paired, with
    the words of the unpair that left it so when nobody here chose it.
    """
    if agent is not None:
        return _agent_pairing(agent.get_status())
    saved = _saved_pairing()
    if saved is None:
        return _not_paired()
    return PairingState(
        STOPPED, STOP_REASONS["not_started"].label, stop_sentence("not_started"),
        "not_started", *saved,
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
    return PairingState(CONNECTING, _CONNECTING_LABEL, _CONNECTING_SENTENCE, **ids)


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


def _saved_pairing() -> tuple[str, str] | None:
    """The (system id, endpoint) of the pairing this system is configured
    with, or None: cloud.json, else a whole pairing in the system config
    (enabled, a system id and a key), which is where a pairing given through
    ``OPENAVC_CLOUD_*`` (no cloud.json) is read from, and what the engine
    starts an agent from. A cloud section missing its key starts nothing and
    pairs nothing, and one whose key an unpair let go pairs nothing either."""
    saved = load_cloud_config()
    if saved.get("enabled") and saved.get("system_id"):
        return saved["system_id"], saved.get("endpoint", "")
    if _mirror_holds_a_pairing() and not _let_go(saved, cfg.CLOUD_SYSTEM_KEY):
        return cfg.CLOUD_SYSTEM_ID, cfg.CLOUD_ENDPOINT
    return None


def _mirror_holds_a_pairing() -> bool:
    return all((cfg.CLOUD_ENABLED, cfg.CLOUD_SYSTEM_ID, cfg.CLOUD_SYSTEM_KEY))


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
    """The key of a whole pairing in the system config (``OPENAVC_CLOUD_*``,
    or system.json's cloud section), or "". Pairing and unpairing never write
    the system config, so this is the pairing a restart would read again."""
    syscfg = get_system_config()
    if not all(syscfg.get("cloud", key) for key in ("enabled", "system_id", "system_key")):
        return ""
    return str(syscfg.get("cloud", "system_key"))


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
    config's own pairing key, if it holds one), and the runtime mirror is
    cleared. ``cloud/unpair.unpair`` is the only caller.

    False, and nothing changed, when a newer pairing (another key, saved
    since this one) holds the system: an old agent's late refusal never
    clears what replaced it. A cloud.json that cannot be written raises
    OSError before the mirror is touched, so the unpair can be tried again.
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
    if system_key_bytes(cfg.CLOUD_SYSTEM_KEY) in (system_key, b""):
        cfg.CLOUD_ENABLED = False
        cfg.CLOUD_SYSTEM_KEY = ""
        cfg.CLOUD_SYSTEM_ID = ""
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
    the mode is set explicitly so the guarantee doesn't silently rest on that
    implementation detail (a future switch to a plain write would default to
    0644 under a typical umask). On Windows the data dir's ACL is user-only by
    inheritance, as for the TLS keys, so no chmod is applied.
    """
    path = _config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            dir=str(path.parent), suffix=".tmp", prefix="cloud_"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=2)
            os.replace(tmp_path, str(path))
        except BaseException:
            os.unlink(tmp_path)
            raise
        if os.name == "posix":
            try:
                os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
            except OSError as exc:
                log.warning("Could not set 0600 mode on %s: %s", path, exc)
        log.info("Saved cloud config to %s", path)
    except OSError as e:
        log.error("Failed to save cloud config to %s: %s", path, e)
        raise


def apply_saved_cloud_config() -> None:
    """Apply saved cloud config to runtime config (called at startup).

    A pairing in cloud.json outranks the system config's. With none, a whole
    pairing in the system config whose key an unpair let go is cleared from
    the runtime, so it starts no agent, and the log names what to change."""
    saved = load_cloud_config()
    if saved.get("enabled"):
        cfg.CLOUD_ENABLED = True
        cfg.CLOUD_ENDPOINT = saved.get("endpoint", cfg.CLOUD_ENDPOINT)
        cfg.CLOUD_SYSTEM_KEY = saved.get("system_key", "")
        cfg.CLOUD_SYSTEM_ID = saved.get("system_id", "")
        log.info("Applied saved cloud config (system_id=%s)", cfg.CLOUD_SYSTEM_ID)
        return
    if _mirror_holds_a_pairing() and _let_go(saved, cfg.CLOUD_SYSTEM_KEY):
        cfg.CLOUD_ENABLED = False
        cfg.CLOUD_SYSTEM_KEY = ""
        cfg.CLOUD_SYSTEM_ID = ""
        log.warning(_let_go_words())


def _let_go_words() -> str:
    """The log line for a configured pairing an unpair let go: where it is
    set, and what to change."""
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
