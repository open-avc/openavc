"""Permanent faults stop auto-reconnect instead of retrying for an hour.

A rejected login can't heal by retrying — the same password just fails
again — and devices with brute-force lockouts block the offending source IP
after a handful of failures, locking the legitimate user out too. So an
``auth_failed`` classification must stop the reconnect machinery (one
attempt per user action) instead of feeding it.

The same holds, less urgently, for the other faults only a human can clear:
a rejected host key, an untrusted certificate, invalid connection settings,
or a missing client binary. Those get a couple of attempts (a device that
was mid-reboot can present one briefly) and then stop. Network faults —
unreachable, refused, no response — keep the normal retry loop, because
those do heal on their own.
"""

import asyncio
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from openavc.drivers.registry import _DRIVER_REGISTRY
from openavc.core.device_manager import DeviceManager
from openavc.core.device_reconnect import _MAX_PERMANENT_FAULT_ATTEMPTS
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver, ConnectionFaultError


class _AuthRejectDriver(BaseDriver):
    """Connect always fails like a device rejecting the login."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_auth", "name": "Acme Auth Widget", "transport": "tcp",
        "state_variables": {}, "commands": {},
    }

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self.connect_attempts = 0

    async def connect(self) -> None:
        self.connect_attempts += 1
        raise ConnectionFaultError("Login rejected", code="auth_failed")

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


class _UnreachableThenAuthDriver(_AuthRejectDriver):
    """Unreachable for the first N attempts, then rejects the login —
    a device that comes back online with changed credentials."""

    unreachable_attempts = 2

    async def connect(self) -> None:
        self.connect_attempts += 1
        if self.connect_attempts <= self.unreachable_attempts:
            raise ConnectionError("connection refused")
        raise ConnectionFaultError("Login rejected", code="auth_failed")


class _UnreachableDriver(_AuthRejectDriver):
    async def connect(self) -> None:
        self.connect_attempts += 1
        raise ConnectionError("connection refused")


class _PasswordChangedDriver(_AuthRejectDriver):
    """Connects, and every later login is refused: the password was changed
    on the device while the session was up."""

    async def connect(self) -> None:
        self.connect_attempts += 1
        if self.connect_attempts > 1:
            raise ConnectionFaultError("Login rejected", code="auth_failed")
        self._connected = True
        self.set_state("connected", True)


class _RefusedDuringStartupDriver(_AuthRejectDriver):
    """The link comes up, then the credential is refused while the driver is
    still starting up, so connect() returns with the device already dropped."""

    async def connect(self) -> None:
        self.connect_attempts += 1
        self._connected = True
        self.set_state("connected", True)
        self._force_disconnect("auth_failed", "Login rejected")


class _RefusedWhenPolledDriver(_AuthRejectDriver):
    """Connects and polls; every poll is refused (the password changed on a
    device that sends the credential with every request)."""

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self.poll_count = 0

    async def connect(self) -> None:
        self.connect_attempts += 1
        if self.connect_attempts > 1:
            raise ConnectionFaultError("Login rejected", code="auth_failed")
        self._connected = True
        self.set_state("connected", True)
        await self.start_polling(0.01)

    async def poll(self) -> None:
        self.poll_count += 1
        raise ConnectionFaultError("Login rejected", code="auth_failed")


class _OpenLink:
    """A transport that is up until closed."""

    connected = True

    async def close(self) -> None:
        self.connected = False


class _RefusedInInitialSyncDriver(_AuthRejectDriver):
    """BaseDriver's own connect(): the link comes up and is declared, then a
    start-up request in _initial_sync is refused the credential."""

    async def connect(self) -> None:
        self.connect_attempts += 1
        await BaseDriver.connect(self)

    async def _create_transport(self, transport_type: str) -> None:
        self.transport = _OpenLink()

    async def _initial_sync(self) -> None:
        raise ConnectionFaultError("Login rejected", code="auth_failed")


class _PermanentFaultDriver(_AuthRejectDriver):
    """Fails every attempt with a fault only a human can clear.

    ``fault`` is set per-subclass/per-test: either a typed code the driver
    declares itself, or a raw message the shared classifier resolves (the
    TLS case, which no driver may declare directly).
    """

    fault: Any = ConnectionFaultError("bad settings", code="invalid_config")

    async def connect(self) -> None:
        self.connect_attempts += 1
        raise self.fault


@pytest.fixture
def dm():
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    manager = DeviceManager(state, events)
    yield manager


def _register(driver_id: str, cls):
    _DRIVER_REGISTRY[driver_id] = cls


def _unregister(driver_id: str):
    _DRIVER_REGISTRY.pop(driver_id, None)


async def _settle_drop(driver: BaseDriver) -> None:
    """Run the drop's deferred cleanup, which emits device.disconnected and
    so runs the device manager's handler."""
    while driver._drop_cleanups:
        await asyncio.gather(*list(driver._drop_cleanups))


async def test_add_device_auth_failure_does_not_start_reconnect(dm):
    _register("acme_auth", _AuthRejectDriver)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_auth", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        driver = dm._devices["d1"]
        assert driver.connect_attempts == 1  # the one try (may carry defaults)
        assert "d1" not in dm._reconnect_tasks  # no retry loop started
        assert dm.state.get("device.d1.offline_reason") == "auth_failed"
        assert dm.state.get("device.d1.reconnect_failed") is True
    finally:
        _unregister("acme_auth")


async def test_non_auth_failure_still_starts_reconnect(dm):
    _register("acme_dead", _UnreachableDriver)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_dead", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        assert dm.state.get("device.d1.offline_reason") == "connection_refused"
        assert "d1" in dm._reconnect_tasks  # normal failures keep retrying
    finally:
        await dm._cancel_reconnect("d1")
        _unregister("acme_dead")


async def test_reconnect_loop_stops_when_auth_failure_appears(dm):
    """An unreachable device that comes back rejecting the login: the loop
    stops on the attempt that discovers the auth failure instead of burning
    the remaining attempts as failed logins."""
    driver = _UnreachableThenAuthDriver(
        "d1", {"host": "192.0.2.1"}, dm.state, dm.events
    )
    dm._devices["d1"] = driver
    dm._device_configs["d1"] = {"id": "d1", "driver": "acme_auth", "config": {}}

    with patch("openavc.core.device_manager.asyncio.sleep", new=AsyncMock()):
        await dm._reconnect_loop("d1")

    # 2 unreachable attempts + the 1 that discovered the rejection — not 10.
    assert driver.connect_attempts == 3
    assert dm.state.get("device.d1.offline_reason") == "auth_failed"
    assert dm.state.get("device.d1.reconnect_failed") is True


async def test_manual_reconnect_tries_once_then_pauses_again(dm):
    _register("acme_auth", _AuthRejectDriver)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_auth", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        driver = dm._devices["d1"]
        assert driver.connect_attempts == 1

        # The Reconnect button forces exactly one more attempt, then holds.
        await dm.reconnect_device("d1")
        await asyncio.sleep(0)  # let any (wrongly) spawned loop task start
        assert driver.connect_attempts == 2
        assert "d1" not in dm._reconnect_tasks
        assert dm.state.get("device.d1.reconnect_failed") is True
    finally:
        _unregister("acme_auth")


async def test_connected_device_refused_mid_session_pauses_without_another_login(
    dm, monkeypatch
):
    """A connected driver whose credential is refused drops with auth_failed
    stashed. Its own re-login was the one attempt, so the drop pauses
    instead of reconnecting into the same refusal."""
    _register("acme_auth", _PasswordChangedDriver)
    # A reconnect loop started by mistake retries at once instead of in 1 s.
    monkeypatch.setattr(dm, "_reconnect_delay", lambda device_id, attempt: 0.0)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_auth", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        driver = dm._devices["d1"]
        assert dm.state.get("device.d1.connected") is True

        driver._force_disconnect("auth_failed", "Login rejected")
        await _settle_drop(driver)
        await asyncio.sleep(0.05)

        assert driver.connect_attempts == 1  # no login after the refusal
        assert "d1" not in dm._reconnect_tasks
        assert dm.state.get("device.d1.offline_reason") == "auth_failed"
        assert dm.state.get("device.d1.offline_detail") == "Login rejected"
        assert dm.state.get("device.d1.reconnect_failed") is True
    finally:
        await dm._cancel_reconnect("d1")
        _unregister("acme_auth")


async def test_connected_device_dropping_for_another_reason_still_reconnects(dm):
    _register("acme_auth", _PasswordChangedDriver)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_auth", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        driver = dm._devices["d1"]

        driver._force_disconnect("no_response")
        await _settle_drop(driver)

        assert dm.state.get("device.d1.offline_reason") == "no_response"
        assert "d1" in dm._reconnect_tasks
        assert dm.state.get("device.d1.reconnect_failed") is None
    finally:
        await dm._cancel_reconnect("d1")
        _unregister("acme_auth")


@pytest.mark.parametrize("when", ["starting up", "applying queued settings"])
async def test_reconnect_loop_pauses_when_the_new_session_is_refused(
    dm, monkeypatch, when
):
    """A reconnect whose session comes up and then drops with auth_failed
    (the credential refused during start-up, or while queued settings are
    applied) pauses there instead of logging in again on the next attempt."""
    if when == "starting up":
        driver = _RefusedDuringStartupDriver(
            "d1", {"host": "192.0.2.1"}, dm.state, dm.events
        )
    else:
        driver = _PasswordChangedDriver(
            "d1", {"host": "192.0.2.1"}, dm.state, dm.events
        )

        async def refused_while_applying(device_id: str) -> None:
            driver._force_disconnect("auth_failed", "Login rejected")

        monkeypatch.setattr(dm, "_apply_pending_settings", refused_while_applying)
    dm._devices["d1"] = driver
    dm._device_configs["d1"] = {"id": "d1", "driver": "acme_auth", "config": {}}

    async def stop_at_3(delay):
        if driver.connect_attempts >= 3:
            raise asyncio.CancelledError

    try:
        with patch("openavc.core.device_manager.asyncio.sleep", side_effect=stop_at_3):
            await dm._reconnect_loop("d1")
        await _settle_drop(driver)

        assert driver.connect_attempts == 1
        assert dm.state.get("device.d1.offline_reason") == "auth_failed"
        assert dm.state.get("device.d1.reconnect_failed") is True
    finally:
        await dm._cancel_reconnect("d1")


async def test_a_refused_poll_pauses_after_one_refusal(dm, monkeypatch):
    """A device that starts refusing the credential its polls carry: one
    refused poll, then offline as auth_failed and paused. No second poll and
    no reconnect sends it again."""
    _register("acme_auth", _RefusedWhenPolledDriver)
    monkeypatch.setattr(dm, "_reconnect_delay", lambda device_id, attempt: 0.0)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_auth", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        driver = dm._devices["d1"]
        for _ in range(100):
            if dm.state.get("device.d1.reconnect_failed"):
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)

        assert driver.poll_count == 1
        assert driver.connect_attempts == 1
        assert dm.state.get("device.d1.offline_reason") == "auth_failed"
        assert dm.state.get("device.d1.reconnect_failed") is True
        assert "d1" not in dm._reconnect_tasks
    finally:
        await dm._cancel_reconnect("d1")
        _unregister("acme_auth")


async def test_a_credential_refused_in_initial_sync_pauses_after_one_attempt(
    dm, monkeypatch
):
    """A refusal raised from _initial_sync fails the attempt after the device
    was declared, so the teardown also emits device.disconnected. The handler
    of that event has no exception to read, and must still see auth_failed
    and hold, not start a reconnect that sends the password again."""
    _register("acme_auth", _RefusedInInitialSyncDriver)
    monkeypatch.setattr(dm, "_reconnect_delay", lambda device_id, attempt: 0.0)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_auth", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        driver = dm._devices["d1"]
        await asyncio.sleep(0.05)

        assert driver.connect_attempts == 1
        assert "d1" not in dm._reconnect_tasks
        assert dm.state.get("device.d1.offline_reason") == "auth_failed"
        assert dm.state.get("device.d1.offline_detail") == "Login rejected"
        assert dm.state.get("device.d1.reconnect_failed") is True
    finally:
        await dm._cancel_reconnect("d1")
        _unregister("acme_auth")


@pytest.mark.parametrize(
    "fault, expected_code",
    [
        (
            ConnectionFaultError("bad baud rate", code="invalid_config"),
            "invalid_config",
        ),
        (
            ConnectionFaultError("host key changed", code="host_key_rejected"),
            "host_key_rejected",
        ),
        (
            ConnectionFaultError("no ssh on PATH", code="client_missing"),
            "client_missing",
        ),
        # tls_cert_untrusted isn't a code a driver may declare — it comes out
        # of the shared classifier's string matching, so drive it that way.
        (
            ConnectionError("certificate verify failed: self-signed certificate"),
            "tls_cert_untrusted",
        ),
    ],
)
async def test_reconnect_loop_stops_early_on_permanent_fault(
    dm, fault, expected_code
):
    """Retrying can't clear these, so the loop stops after a couple of
    attempts rather than grinding through the full 120."""
    driver = _PermanentFaultDriver("d1", {"host": "192.0.2.1"}, dm.state, dm.events)
    driver.fault = fault
    dm._devices["d1"] = driver
    dm._device_configs["d1"] = {"id": "d1", "driver": "acme_perm", "config": {}}

    with patch("openavc.core.device_manager.asyncio.sleep", new=AsyncMock()):
        await dm._reconnect_loop("d1")

    assert driver.connect_attempts == _MAX_PERMANENT_FAULT_ATTEMPTS
    assert dm.state.get("device.d1.offline_reason") == expected_code
    assert dm.state.get("device.d1.reconnect_failed") is True


async def test_network_faults_keep_retrying_indefinitely(dm):
    """The early stop must not leak into faults that do heal on their own.

    These have no ceiling at all now, so the test bounds the loop itself and
    asserts it was still going when it did — a device nobody has fixed is a
    device we are still trying to reach.
    """
    driver = _UnreachableDriver("d1", {"host": "192.0.2.1"}, dm.state, dm.events)
    dm._devices["d1"] = driver
    dm._device_configs["d1"] = {"id": "d1", "driver": "acme_dead", "config": {}}

    async def stop_at_150(delay):
        if driver.connect_attempts >= 150:
            raise asyncio.CancelledError

    with patch("openavc.core.device_manager.asyncio.sleep", side_effect=stop_at_150):
        await dm._reconnect_loop("d1")

    assert driver.connect_attempts >= 150
    assert dm.state.get("device.d1.offline_reason") == "connection_refused"
    assert dm.state.get("device.d1.reconnect_failed") is None


async def test_transient_permanent_fault_does_not_stop_a_recovering_device(dm):
    """A device that presents a permanent-looking fault once (mid-reboot) and
    then just needs the network to come back keeps retrying — the early-stop
    counter only fires on consecutive permanent classifications."""

    class _FlipFlopDriver(_AuthRejectDriver):
        async def connect(self) -> None:
            self.connect_attempts += 1
            if self.connect_attempts % 2 == 1:
                raise ConnectionFaultError("bad settings", code="invalid_config")
            raise ConnectionError("connection refused")

    driver = _FlipFlopDriver("d1", {"host": "192.0.2.1"}, dm.state, dm.events)
    dm._devices["d1"] = driver
    dm._device_configs["d1"] = {"id": "d1", "driver": "acme_flip", "config": {}}

    async def stop_at_6(delay):
        if driver.connect_attempts >= 6:
            raise asyncio.CancelledError

    with patch("openavc.core.device_manager.asyncio.sleep", side_effect=stop_at_6):
        await dm._reconnect_loop("d1")

    assert driver.connect_attempts == 6
    assert dm.state.get("device.d1.reconnect_failed") is None


# --- A setup action on a device that refused its login ----------------------


async def _let_a_started_loop_dial() -> None:
    """Long enough for a retry loop started by mistake (its wait zeroed) to
    send its first login."""
    for _ in range(10):
        await asyncio.sleep(0)


async def test_a_setup_run_handed_back_unconnected_sends_no_further_login(
    dm, monkeypatch
):
    """The device's first login was refused, and a setup action ran on it
    without bringing it up (the handler failed, or never reconnected). The
    run was a person's action, not a new login: handing the connection back
    leaves the retry paused instead of sending the refused login again."""
    _register("acme_auth", _AuthRejectDriver)
    monkeypatch.setattr(dm, "_reconnect_delay", lambda device_id, attempt: 0.0)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_auth", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        driver = dm._devices["d1"]
        assert driver.connect_attempts == 1

        await dm.begin_setup("d1", driver)
        await dm.end_setup("d1", driver)
        await _let_a_started_loop_dial()

        assert driver.connect_attempts == 1
        assert "d1" not in dm._reconnect_tasks
        assert "d1" not in dm._intentional_disconnect
        assert dm.state.get("device.d1.offline_reason") == "auth_failed"
        assert dm.state.get("device.d1.reconnect_failed") is True
    finally:
        await dm._cancel_reconnect("d1")
        _unregister("acme_auth")


async def test_a_setup_run_on_an_unreachable_device_hands_it_back_to_the_retry(dm):
    """Only a refused login holds the retry: a device that is just not
    answering goes back to retrying when the run ends."""
    _register("acme_dead", _UnreachableDriver)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_dead", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        driver = dm._devices["d1"]

        await dm.begin_setup("d1", driver)
        assert "d1" not in dm._reconnect_tasks
        await dm.end_setup("d1", driver)

        assert "d1" in dm._reconnect_tasks
        assert dm.state.get("device.d1.reconnect_failed") is None
    finally:
        await dm._cancel_reconnect("d1")
        _unregister("acme_dead")


async def test_a_setup_runs_own_refused_reconnect_is_its_one_login(dm, monkeypatch):
    """The setup action reconnects the device and the login is refused: that
    was the run's login. The device says so straight away, and handing the
    connection back sends no other."""
    _register("acme_auth", _AuthRejectDriver)
    monkeypatch.setattr(dm, "_reconnect_delay", lambda device_id, attempt: 0.0)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_auth", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        driver = dm._devices["d1"]

        await dm.begin_setup("d1", driver)
        with pytest.raises(ConnectionFaultError):
            await dm.reconnect_in_place("d1", driver)
        assert driver.connect_attempts == 2
        assert dm.state.get("device.d1.connected") is False
        assert dm.state.get("device.d1.offline_reason") == "auth_failed"

        await dm.end_setup("d1", driver)
        await _let_a_started_loop_dial()

        assert driver.connect_attempts == 2
        assert "d1" not in dm._reconnect_tasks
        assert dm.state.get("device.d1.reconnect_failed") is True
    finally:
        await dm._cancel_reconnect("d1")
        _unregister("acme_auth")


async def test_a_setup_runs_own_failed_reconnect_names_why(dm):
    """A setup action's reconnect that fails for another reason says why on
    the card at once, and the run's end hands the device back to retrying."""
    _register("acme_dead", _UnreachableDriver)
    try:
        await dm.add_device({
            "id": "d1", "driver": "acme_dead", "name": "D1",
            "config": {"host": "192.0.2.1"},
        })
        driver = dm._devices["d1"]

        await dm.begin_setup("d1", driver)
        with pytest.raises(ConnectionError):
            await dm.reconnect_in_place("d1", driver)
        assert dm.state.get("device.d1.offline_reason") == "connection_refused"

        await dm.end_setup("d1", driver)
        assert "d1" in dm._reconnect_tasks
    finally:
        await dm._cancel_reconnect("d1")
        _unregister("acme_dead")


class _RefusedUntilFixedDriver(_AuthRejectDriver):
    """Refuses the login until ``fixed`` (a pairing accepted, the password
    corrected on the device), then connects; ``unreachable`` makes every
    later attempt find nothing at the address."""

    fixed = False
    unreachable = False

    async def connect(self) -> None:
        self.connect_attempts += 1
        if self.unreachable:
            raise ConnectionError("connection refused")
        if not self.fixed:
            raise ConnectionFaultError("Login rejected", code="auth_failed")
        self._connected = True
        self.set_state("connected", True)


async def _refused_device(dm) -> _RefusedUntilFixedDriver:
    await dm.add_device({
        "id": "d1", "driver": "acme_fixed", "name": "D1",
        "config": {"host": "192.0.2.1"},
    })
    driver = dm._devices["d1"]
    assert dm.state.get("device.d1.reconnect_failed") is True
    return driver


@pytest.fixture
def refused_until_fixed():
    _register("acme_fixed", _RefusedUntilFixedDriver)
    yield
    _unregister("acme_fixed")


async def test_a_setup_run_that_signs_a_refused_device_in_clears_its_stopped_mark(
    dm, refused_until_fixed
):
    """A pairing wizard reconnects the device and the login is accepted: the
    device no longer reads "not retrying", so a later drop says it is
    retrying, as it is."""
    try:
        driver = await _refused_device(dm)
        await dm.begin_setup("d1", driver)
        driver.fixed = True
        await dm.reconnect_in_place("d1", driver)
        await dm.end_setup("d1", driver)

        assert dm.state.get("device.d1.connected") is True
        assert dm.state.get("device.d1.reconnect_failed") is None
        assert "d1" not in dm._reconnect_tasks
    finally:
        await dm._cancel_reconnect("d1")


async def test_a_resume_that_signs_a_refused_device_in_clears_its_stopped_mark(
    dm, refused_until_fixed
):
    driver = await _refused_device(dm)
    await dm.pause_device("d1")
    driver.fixed = True
    await dm.resume_device("d1")

    assert dm.state.get("device.d1.connected") is True
    assert dm.state.get("device.d1.reconnect_failed") is None


async def test_a_resume_that_goes_back_to_retrying_does_not_read_not_retrying(
    dm, refused_until_fixed
):
    """A resume that finds the device gone hands it to the retry loop, and the
    device says it is retrying."""
    try:
        driver = await _refused_device(dm)
        await dm.pause_device("d1")
        driver.unreachable = True
        await dm.resume_device("d1")

        assert "d1" in dm._reconnect_tasks
        assert dm.state.get("device.d1.reconnect_failed") is None
    finally:
        await dm._cancel_reconnect("d1")
