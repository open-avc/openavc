"""THE unpair: whatever lets a pairing go (the Programmer's Unpair, a pairing
made over this one, the cloud refusing this system's key) clears it through
``cloud/config.forget_pairing``, stops the agent with its tunnels, and sets
the cloud certificate aside (``CertificateManager.set_aside``), the
trusted-certificate setting left as it was so the next pairing asks for a new
one on its own.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from openavc.cloud.config import NOT_PAIRED, forget_pairing, held_pairing, unpaired_sentence
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.cloud.agent import CloudAgent

log = get_logger(__name__)


async def unpair(reason: str, agent: CloudAgent | None = None) -> None:
    """THE unpair: let the pairing go, with ``agent`` the one running it (None
    when none is, as for a pairing whose agent never started).

    ``reason`` is one of cloud/config's ``UNPAIR_REASONS``. The pairing is
    forgotten first (cloud.json, with the marker that keeps an
    ``OPENAVC_CLOUD_*`` pairing from coming back), and the engine told, before anything waits, so no screen sees a half-unpaired system. Then
    the agent stops, its tunnels with it, and the cloud certificate is set
    aside. ``system.cloud.status`` reads ``not_paired`` after, its detail the
    sentence the not-paired state says. The caller holds ``pairing_lock()``
    and tells the cloud, when the cloud is to be told, before this.

    The agent stops whatever happens. A newer pairing holding the system (an
    old agent refused late) is left with its certificate and its status; a
    cloud.json that cannot be written raises OSError with the pairing still
    held, the certificate kept, so the unpair can be tried again.
    """
    key = agent._system_key if agent is not None else _held_key()
    if agent is not None and agent._unpaired_hook is not None:
        agent._unpaired_hook(agent)
    try:
        let_go = forget_pairing(reason, key)
    finally:
        if agent is not None:
            await agent.stop()
    if let_go:
        await _after_letting_go(reason, agent)
        log.info("Cloud agent: unpaired (%s)", reason)


def _held_key() -> bytes:
    """The key of the pairing this system holds, with no agent running it."""
    held = held_pairing()
    return held.key_bytes if held is not None else b""


async def _after_letting_go(reason: str, agent: CloudAgent | None) -> None:
    """The status a pairing let go leaves, and its certificate set aside."""
    manager = None
    if agent is not None:
        agent.state.set("system.cloud.status", NOT_PAIRED, source="cloud")
        agent.state.set("system.cloud.status_detail", unpaired_sentence(reason), source="cloud")
        manager = agent.cert_manager
    if manager is not None:
        await manager.set_aside()
        return
    from openavc import tls
    from openavc.system_config import get_system_config

    tls.remove_cloud_cert(get_system_config().data_dir)
