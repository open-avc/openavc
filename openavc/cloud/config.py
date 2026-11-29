"""Cloud config persistence (the pairing saved in cloud.json, so it survives a
restart) and THE pairing state.

``pairing_state(agent)`` is the one answer to whether this system is paired
with OpenAVC Cloud, connected, or stopped and why, with the words a screen
shows for it. ``/api/cloud/status`` serves it, and the Cloud Connection page,
the Dashboard's Cloud tile, the trusted certificate card, the listen preview's
remote-access check and the AI assistant's availability all ask it rather than
deciding "paired" from a field of their own.

A stop is a reason the agent gave up (``CloudAgent._give_up``), or a pairing
whose agent never started. ``STOP_REASONS`` holds each one's words, which the
agent fills in when it stops; ``REFUSAL_STOPS`` names the stop each handshake
refusal that stops the agent shows (the wire contract's ``stops_agent``).
"""

import json
import logging
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openavc.config as cfg
from openavc.core.project_unit import CLOUD_PAIRING_FILE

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
    # no_key, unknown_system, bad_system_id: the cloud removed the key.
    "auth_failed": StopReason(
        "Needs pairing",
        "This system's cloud key was revoked or is no longer recognized. "
        "To reconnect, unpair this system and pair it with the cloud again.",
    ),
    # The cloud holds another key for this system's space.
    "bad_proof": StopReason(
        "Needs pairing",
        "The cloud no longer accepts this system's key. This happens when its "
        "space is paired again from another system. To reconnect this system, "
        "unpair it and pair it again.",
    ),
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

# The stop each refusal that stops the agent shows. Its keys are the wire
# contract's stops_agent refusals (tests/test_cloud_pairing_state.py).
REFUSAL_STOPS: dict[str, str] = {
    "bad_system_id": "auth_failed",
    "unknown_system": "auth_failed",
    "no_key": "auth_failed",
    "bad_proof": "bad_proof",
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
    pairing is stopped as ``not_started``.
    """
    if agent is not None:
        return _agent_pairing(agent.get_status())
    saved = _saved_pairing()
    if saved is None:
        return PairingState(NOT_PAIRED, _NOT_PAIRED_LABEL)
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


def _saved_pairing() -> tuple[str, str] | None:
    """The (system id, endpoint) of the pairing this system is configured
    with, or None: cloud.json, else a whole pairing in the system config
    (enabled, a system id and a key), which is where a pairing given through
    ``OPENAVC_CLOUD_*`` (no cloud.json) is read from, and what the engine
    starts an agent from. A cloud section missing its key starts nothing and
    pairs nothing."""
    saved = load_cloud_config()
    if saved.get("enabled") and saved.get("system_id"):
        return saved["system_id"], saved.get("endpoint", "")
    if all((cfg.CLOUD_ENABLED, cfg.CLOUD_SYSTEM_ID, cfg.CLOUD_SYSTEM_KEY)):
        return cfg.CLOUD_SYSTEM_ID, cfg.CLOUD_ENDPOINT
    return None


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
    """Apply saved cloud config to runtime config (called at startup)."""
    saved = load_cloud_config()
    if saved.get("enabled"):
        cfg.CLOUD_ENABLED = True
        cfg.CLOUD_ENDPOINT = saved.get("endpoint", cfg.CLOUD_ENDPOINT)
        cfg.CLOUD_SYSTEM_KEY = saved.get("system_key", "")
        cfg.CLOUD_SYSTEM_ID = saved.get("system_id", "")
        log.info("Applied saved cloud config (system_id=%s)", cfg.CLOUD_SYSTEM_ID)
