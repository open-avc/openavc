"""Every loop that keeps a service beside the project going runs on the
supervisor (core/supervision.py): what ends its run is the supervisor's
give-up, asked of the loop's own fault class, and a loop whose retries meet
other systems' at one place spreads them with jitter.

The loops, one group each: the cloud agent's connection, an Inter-System
peer, a device's event stream, the trusted certificate's retry and the
network announcement's start. (Their waits are pinned by
tests/test_supervised_waits.py.) No network: every connection is a fake that
fails on cue, and every wait is recorded rather than slept.
"""

from __future__ import annotations

import asyncio
import random
from typing import Any

import pytest

from openavc.cloud import agent as agent_module
from openavc.cloud.agent import CloudAgent
from openavc.cloud.handshake import HandshakeError
from openavc.cloud.protocol import FATAL_REFUSAL_REASONS


class _Asyncio:
    """A module's ``asyncio`` with one call swapped, every other name the
    real module's."""

    def __init__(self, **swapped: Any) -> None:
        self.__dict__.update(swapped)

    def __getattr__(self, name: str) -> Any:
        return getattr(asyncio, name)


def _recording_sleep(waits: list[float], stop_after: int, stop):
    """An ``asyncio.sleep`` that records each wait, and calls ``stop`` once
    ``stop_after`` have been taken."""

    async def sleep(delay: float, *args: Any, **kwargs: Any) -> None:
        waits.append(delay)
        if len(waits) >= stop_after:
            stop()
        await asyncio.sleep(0)

    return sleep


@pytest.fixture
def widest_jitter(monkeypatch):
    """Every jitter draw is its upper bound: a loop that jitters waits its
    wait times (1 + jitter)."""
    monkeypatch.setattr(random, "uniform", lambda low, high: high)


# --- The cloud agent's connection -------------------------------------------


class _State:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    def set(self, key: str, value: Any, source: str | None = None) -> None:
        self.values[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)


def _agent() -> CloudAgent:
    agent = CloudAgent.__new__(CloudAgent)
    agent._running = True
    agent._stopping = False
    agent._connected = False
    agent._disconnect_time = None
    agent._reconnect_count = 0
    agent._stop_reason = ""
    agent._stop_detail = ""
    agent._enabled_capabilities = []
    agent._endpoint = "wss://cloud.example.test/agent/v1"
    agent.state = _State()
    return agent


@pytest.mark.usefixtures("widest_jitter")
async def test_the_cloud_agent_spreads_its_reconnects(monkeypatch):
    """A cloud restart drops every paired system at once; each one's waits
    are moved so they do not all knock again in the same second."""
    agent = _agent()

    async def refused() -> None:
        raise OSError("connection refused")

    agent._connect_and_run = refused
    waits: list[float] = []

    def stop() -> None:
        agent._running = False

    monkeypatch.setattr(
        agent_module, "asyncio", _Asyncio(sleep=_recording_sleep(waits, 3, stop)),
    )
    await asyncio.wait_for(agent._connection_loop(), timeout=5)
    assert waits == pytest.approx([6.0, 12.0, 24.0])


def _refusal(reason: str) -> HandshakeError:
    return HandshakeError("refused", reason=reason, detail_versions=[9])


@pytest.mark.parametrize(
    "ending",
    [
        pytest.param(lambda agent: _refusal(sorted(FATAL_REFUSAL_REASONS)[0]), id="key_refused"),
        pytest.param(lambda agent: _refusal("version_mismatch"), id="version_mismatch"),
        pytest.param(None, id="insecure_endpoint"),
    ],
)
async def test_a_refusal_no_retry_can_win_is_the_supervisors_give_up(ending):
    agent = _agent()
    tries = 0
    unpaired: list[bool] = []

    if ending is None:
        # The real connect, to an address that is not encrypted.
        agent._endpoint = "ws://cloud.example.test/agent/v1"
        real = agent._connect_and_run

        async def connect() -> None:
            nonlocal tries
            tries += 1
            await real()
    else:
        async def connect() -> None:
            nonlocal tries
            tries += 1
            raise ending(agent)

    async def unpair() -> None:
        unpaired.append(True)

    agent._connect_and_run = connect
    agent._unpair_refused_key = unpair
    await asyncio.wait_for(agent._connection_loop(), timeout=5)

    assert tries == 1
    assert agent._reconnect.given_up is True
    if unpaired:
        assert agent._stop_reason == ""
    else:
        assert agent._running is False
        assert agent._stop_reason in ("version_mismatch", "insecure_endpoint")


async def test_a_dropped_connection_is_waited_out_from_the_first_wait(monkeypatch):
    """A connection that ended on its own (no error) is a transient fault:
    the run goes on, from the schedule's first wait."""
    agent = _agent()
    waits: list[float] = []

    async def closed() -> None:
        return None

    def stop() -> None:
        agent._running = False

    agent._connect_and_run = closed
    monkeypatch.setattr(agent_module, "RECONNECT", agent_module.Schedule(first=0.5, factor=2, cap=4))
    monkeypatch.setattr(
        agent_module, "asyncio", _Asyncio(sleep=_recording_sleep(waits, 2, stop)),
    )
    await asyncio.wait_for(agent._connection_loop(), timeout=5)
    assert waits == [0.5, 1.0]
    assert agent._reconnect.given_up is False
