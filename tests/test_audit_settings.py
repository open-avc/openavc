"""Device settings: written the production way, read back, and put back.

Against a loopback fake device with two settings: a name it echoes back, and a
mode it silently keeps as it was. A write goes through the manager's own
setting gate and is confirmed by its read-back rule; the old value goes back
the same way. A setting the audit could not put back is never written, nor is
the value a setting already has; one left changed goes back when the driver
stops; and a setting and a command never run at once.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from openavc.api.models import (
    AuditConnectionRequest,
    AuditDriverRequest,
    AuditSettingRequest,
    AuditStartRequest,
)
from openavc.api.routes import audit as routes
from openavc.audit.commands import commands_for
from openavc.audit.driver_choice import DriverChoice
from openavc.audit.listen import start_listen
from openavc.audit.passes import DriverRun
from openavc.audit.report import build_report, render_summary
from openavc.audit.session import AuditError, AuditOptions, AuditSession, AuditTarget
from openavc.audit.settings import DONE, settings_for
from openavc.core.device_traffic import get_traffic_recorder
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.registry import _DRIVER_REGISTRY
from openavc.utils.log_redaction import get_secret_registry
from tests.test_audit_api import wired  # noqa: F401  (the fixture)

DRIVER = {
    "id": "acme_settings",
    "name": "Acme Settings",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "tcp",
    "default_config": {"port": 1, "poll_interval": 0.2},
    "state_variables": {
        "device_name": {"type": "string", "label": "Name"},
        "mode": {"type": "enum", "values": ["auto", "manual"], "label": "Mode"},
    },
    "commands": {
        "ping": {"label": "Ping", "send": "PING\\r"},
        "read_name": {"label": "Read name", "send": "NAME?\\r", "query_for": "device_name"},
    },
    "device_settings": {
        "device_name": {
            "type": "string", "label": "Device name", "state_key": "device_name",
            "write": {"send": "NAME {value}\\r"},
        },
        "mode": {
            "type": "enum", "values": ["auto", "manual"], "label": "Mode", "state_key": "mode",
            "write": {"send": "MODE {value}\\r"},
        },
        "hidden": {"type": "string", "label": "Hidden", "write": {"send": "HIDE {value}\\r"}},
    },
    "polling": {"queries": ["NAME?\\r", "MODE?\\r"]},
    "responses": [
        {"match": r"NAME=(.+)", "set": {"device_name": "$1"}},
        {"match": r"MODE=(\w+)", "set": {"mode": "$1"}},
    ],
}

FAST = {"min_seconds": 0.3, "min_cycles": 1, "max_seconds": 5.0, "flush_seconds": 0.05}


@pytest.fixture
def driver():
    _DRIVER_REGISTRY["acme_settings"] = create_configurable_driver_class(DRIVER)
    yield
    _DRIVER_REGISTRY.pop("acme_settings", None)
    get_traffic_recorder().clear()
    get_secret_registry().clear()


async def _fake_device(state: dict | None = None):
    """Keeps a name it will change and a mode it will not. A test that
    passes ``state`` can change the name at the device itself."""
    if state is None:
        state = {}
    state.setdefault("name", "Lobby")
    state.setdefault("mode", "auto")

    async def handle(reader, writer):
        try:
            while True:
                line = (await reader.readuntil(b"\r")).decode().strip()
                if line.startswith("NAME "):
                    state["name"] = line[5:]
                if not line.startswith(("NAME", "MODE")):
                    continue
                if state.get("silent"):
                    # Never reports the name, but still answers: a device
                    # that answers nothing at all goes offline, and this one
                    # is only keeping one value to itself.
                    writer.write(f"MODE={state['mode']}\r".encode())
                else:
                    writer.write(f"NAME={state['name']}\rMODE={state['mode']}\r".encode())
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def _until(predicate, timeout: float = 10.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


async def _connected(port: int, **config):
    session = AuditSession("set1", AuditTarget("127.0.0.1", "127.0.0.1"), AuditOptions())
    run = DriverRun(index=0, choice=DriverChoice(
        driver_id="acme_settings", identity={"name": "Acme Settings", "version": "1.0.0"},
    ))
    run.config = {"host": "127.0.0.1", "port": port, **config}
    session.runs.append(run)
    listen = await start_listen(session, run, **FAST)
    await _until(lambda: listen.sandbox.device_state().get("mode") is not None)
    return session, run


async def test_a_setting_is_written_read_back_and_put_back(driver):
    server, port = await _fake_device()
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run)
        catalog = {s["key"]: s for s in settings.catalog()}
        assert catalog["device_name"]["value"] == "Lobby" and catalog["device_name"]["can_write"]
        # No status value to read it by, so nothing to put it back to.
        assert not catalog["hidden"]["can_write"]
        assert "could not put it back" in catalog["hidden"]["reason"]

        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == DONE)
        assert trial.original == "Lobby" and trial.value == "Boardroom"
        assert trial.write["confirmed"] and trial.write["value"] == "Boardroom"
        assert trial.restore["confirmed"] and trial.restore["value"] == "Lobby"
        assert not trial.restore["automatic"]
        assert run.listen.sandbox.device_state()["device_name"] == "Lobby"
        texts = [e.text for e in session.timeline]
        assert any(t.startswith("Wrote Boardroom to Device name: the device reported it back")
                   for t in texts)
        assert any(t.startswith("Put Device name back to Lobby: the device reported it back")
                   for t in texts)
    finally:
        await run.stop()
        server.close()
    summary = render_summary(build_report(session))
    assert "Device settings written" in summary
    assert build_report(session)["drivers"][0]["settings"]["trials"][0]["key"] == "device_name"


async def test_a_setting_the_device_keeps_is_reported_as_not_taken(driver):
    server, port = await _fake_device()
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run)
        # A short read-back window: this device never changes its mode.
        run.listen.sandbox.manager._confirm_window = lambda _driver: 0.6
        trial = await settings.write("mode", "manual")
        await _until(lambda: trial.status == DONE)
        assert not trial.write["confirmed"] and trial.write["value"] == "auto"
        assert "the device still reports auto" in trial.to_dict()["summary"]
        # Its original never left, so putting it back reads back at once.
        assert trial.restore["confirmed"]
    finally:
        await run.stop()
        server.close()


async def test_what_is_never_written(driver):
    server, port = await _fake_device()
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run)
        with pytest.raises(AuditError, match="Device name is Lobby already"):
            await settings.write("device_name", "Lobby")
        with pytest.raises(AuditError, match="could not put it back"):
            await settings.write("hidden", "x")
        with pytest.raises(AuditError, match="has no device setting named volume"):
            await settings.write("volume", 3)
        with pytest.raises(AuditError, match="must be one of|not one of|allowed"):
            await settings.write("mode", "turbo")
        # A value the device reports that the setting would not accept back.
        run.listen.sandbox.state.set(
            f"device.{run.listen.sandbox.device_id}.mode", "eco",
        )
        with pytest.raises(AuditError, match="not a value OpenAVC can write back"):
            await settings.write("mode", "manual")
        assert settings.trials == []
    finally:
        await run.stop()
        server.close()


async def test_a_setting_and_a_command_never_run_at_once(driver):
    server, port = await _fake_device()
    session, run = await _connected(port)
    try:
        commands = commands_for(session, run, window_seconds=30.0, flush_seconds=0.05)
        settings = settings_for(session, run)
        trial = await commands.send("ping")
        with pytest.raises(AuditError, match="Wait for Ping to finish before changing a setting"):
            await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == "watching")
        commands.end_now()
        await _until(lambda: trial.status == "done")
        written = await settings.write("device_name", "Boardroom")
        with pytest.raises(AuditError, match="Wait for Device name to finish before sending"):
            await commands.send("ping")
        await _until(lambda: written.status == DONE)
    finally:
        await run.stop()
        server.close()


async def test_the_wizard_hears_what_the_device_reports_after_connecting(driver):
    """The settings list is made as the driver connects, before the device has
    reported anything. Each value it reports later reaches the wizard with no
    write in between, and so does a value moved at the device after a command
    ("what changed"). Found on the bench: every setting of a device that
    reports after connecting read "not reported" and could not be written."""
    device: dict = {}
    server, port = await _fake_device(device)
    session = AuditSession("set2", AuditTarget("127.0.0.1", "127.0.0.1"), AuditOptions())
    heard: list[dict] = []
    session.subscribe(heard.append)
    run = DriverRun(index=0, choice=DriverChoice(
        driver_id="acme_settings", identity={"name": "Acme Settings", "version": "1.0.0"},
    ))
    run.config = {"host": "127.0.0.1", "port": port}
    session.runs.append(run)

    def heard_settings() -> dict:
        lists = [m["settings"]["catalog"] for m in heard
                 if m["type"] == "audit.settings" and "catalog" in m["settings"]]
        return {s["key"]: s for s in lists[-1]} if lists else {}

    def heard_changed() -> list:
        lists = [m["commands"]["changed"] for m in heard
                 if m["type"] == "audit.commands" and "changed" in m["commands"]]
        return lists[-1] if lists else []

    try:
        await start_listen(session, run, **FAST)
        await _until(lambda: heard_settings().get("device_name", {}).get("can_write"))
        assert heard_settings()["device_name"]["value"] == "Lobby"
        assert all(m["type"] != "audit.settings" or not m["settings"].get("trials") for m in heard)

        commands = commands_for(session, run, window_seconds=0.3, flush_seconds=0.05)
        trial = await commands.send("ping")
        await _until(lambda: trial.status == DONE)
        device["name"] = "Changed at the device"
        await _until(lambda: any(c["key"] == "device_name" for c in heard_changed()))
        moved = next(c for c in heard_changed() if c["key"] == "device_name")
        assert moved["now"] == "Changed at the device" and moved["by"] is None
        assert heard_settings()["device_name"]["value"] == "Changed at the device"
    finally:
        await run.stop()
        server.close()


async def test_a_setting_left_changed_goes_back_when_the_driver_stops(driver):
    server, port = await _fake_device()
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run)
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.write.get("confirmed"))
    finally:
        # Stopping mid-way (before its own restore) still puts it back.
        await run.stop()
        server.close()
    assert trial.status == DONE and trial.restore is not None
    assert trial.restore["automatic"] and trial.restore["confirmed"]
    assert "as the driver stopped" in trial.to_dict()["summary"]


async def test_an_audit_that_ends_before_the_read_back_still_puts_it_back(driver):
    """Cancel, a closed tab or a shutdown while the device has not reported the
    new value yet: the write went out, so the old value goes back."""
    device: dict = {}
    server, port = await _fake_device(device)
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run, stop_readback_seconds=0.3)
        run.listen.sandbox.manager._confirm_window = lambda _driver: 30.0
        device["silent"] = True  # takes the write, never reports the name
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: device["name"] == "Boardroom")
    finally:
        await run.stop()
        server.close()
    assert device["name"] == "Lobby"
    assert trial.status == DONE and trial.write["interrupted"]
    assert trial.restore is not None and trial.restore["automatic"]
    summary = trial.to_dict()["summary"]
    assert "Wrote Boardroom to Device name: the audit ended before the device reported it" in summary
    # The device never reported Boardroom, so Lobby still showing after the
    # restore is not the device reporting it back.
    assert ("Put Device name back to Lobby as the driver stopped: the device reported nothing "
            "new, so OpenAVC still shows Lobby from before the write.") in summary
    assert trial.restore["unchanged"]


async def test_a_write_that_failed_after_sending_is_put_back(driver):
    device: dict = {}
    server, port = await _fake_device(device)
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run)
        drv = run.listen.sandbox.driver
        real = drv.set_device_setting
        calls: list = []

        async def sends_then_fails(key, value):
            calls.append(value)
            result = await real(key, value)
            if len(calls) == 1:
                raise TimeoutError("no acknowledgement")
            return result

        drv.set_device_setting = sends_then_fails
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == DONE)
        assert trial.write["error"] and trial.write["sent"]
        assert calls == ["Boardroom", "Lobby"] and trial.restore["confirmed"]
        assert device["name"] == "Lobby"
        assert "Bytes had already gone to the device." in trial.to_dict()["summary"]
    finally:
        await run.stop()
        server.close()


async def test_a_refused_write_whose_record_broke_is_still_put_back(driver, monkeypatch):
    """The record cannot say nothing went out, so the setting may have
    changed: it goes back."""
    from openavc.audit.command_window import WindowRecord

    def broken(self, _number, _entry):
        raise RuntimeError("the record broke")

    server, port = await _fake_device()
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run)
        drv = run.listen.sandbox.driver
        real = drv.set_device_setting
        calls: list = []

        async def sends_then_fails(key, value):
            calls.append(value)
            result = await real(key, value)
            if len(calls) == 1:
                raise TimeoutError("no acknowledgement")
            return result

        drv.set_device_setting = sends_then_fails
        monkeypatch.setattr(WindowRecord, "_hear_entry", broken)
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == DONE)
        assert trial.write["error"] and trial.write["sent"]
        assert calls == ["Boardroom", "Lobby"]
    finally:
        await run.stop()
        server.close()


async def test_past_the_traffic_cap_a_write_that_failed_after_sending_still_sent(driver):
    """The report keeps the first part of a long audit's traffic; whether a
    refused write's bytes went out is judged from all of it."""
    server, port = await _fake_device()
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run)
        observer = run.listen.sandbox.observer
        # Nothing heard from here on is kept for the report.
        observer._cap = observer.traffic_bytes
        drv = run.listen.sandbox.driver
        real = drv.set_device_setting
        calls: list = []

        async def sends_then_fails(key, value):
            calls.append(value)
            result = await real(key, value)
            if len(calls) == 1:
                raise TimeoutError("no acknowledgement")
            return result

        drv.set_device_setting = sends_then_fails
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == DONE)
        assert observer.truncated_at is not None
        assert trial.write["error"] and trial.write["sent"]
        assert calls == ["Boardroom", "Lobby"]
    finally:
        await run.stop()
        server.close()


async def test_the_value_put_back_is_read_fresh_first(driver):
    """Changed at the device since the last poll: that is what goes back."""
    device: dict = {}
    server, port = await _fake_device(device)
    session, run = await _connected(port, poll_interval=60)
    try:
        settings = settings_for(session, run)
        device["name"] = "Changed at the device"
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == DONE)
        assert trial.original == "Changed at the device"
        assert trial.write["confirmed"] and trial.restore["confirmed"]
        assert device["name"] == "Changed at the device"
        assert ("Asked the device for Device name before writing it (Read name): it reports "
                "Changed at the device.") in [e.text for e in session.timeline]
    finally:
        await run.stop()
        server.close()


@pytest.mark.parametrize("asks", [
    {"confirm": "Reading the name closes the front-panel menu."},
    {"restarts_device_for": 30},
])
async def test_the_value_put_back_is_not_read_by_a_query_that_asks_first(asks):
    """A status query a single Send warns about is not sent on the person's
    behalf before a write: the value to put back is the one last reported."""
    commands = {**DRIVER["commands"], "read_name": {**DRIVER["commands"]["read_name"], **asks}}
    _DRIVER_REGISTRY["acme_settings"] = create_configurable_driver_class({**DRIVER, "commands": commands})
    device: dict = {}
    server, port = await _fake_device(device)
    session, run = await _connected(port, poll_interval=60)
    try:
        settings = settings_for(session, run)
        device["name"] = "Changed at the device"
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == DONE)
        assert trial.original == "Lobby"
        assert "setting.read" not in [e.kind for e in session.timeline]
    finally:
        await run.stop()
        server.close()
        _DRIVER_REGISTRY.pop("acme_settings", None)
        get_traffic_recorder().clear()
        get_secret_registry().clear()


async def test_put_it_back_retries_a_restore_that_did_not_read_back(driver):
    server, port = await _fake_device()
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run)
        with pytest.raises(AuditError, match="nothing to put back"):
            await settings.put_back("device_name")
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == DONE)
        trial.restore["confirmed"] = False  # as though it had not read back
        again = await settings.put_back("device_name")
        await _until(lambda: again.status == DONE)
        assert again.restore["confirmed"]
    finally:
        await run.stop()
        server.close()


def _half(**fields):
    """One half of a trial (the write or the put-back) as the audit records it."""
    return {"at": 1.0, "error": "", "confirmed": False, "value": None, "after": 0.4, **fields}


@pytest.mark.parametrize(("status", "write", "restore", "offered"), [
    # Written and put back: nothing to offer.
    (DONE, _half(confirmed=True), _half(confirmed=True), False),
    # The original did not read back, or was never written back.
    (DONE, _half(confirmed=True), _half(), True),
    (DONE, _half(confirmed=True), None, True),
    # A write that never reached the device has nothing to put back.
    (DONE, _half(error="The device is not connected."), None, False),
    # One that failed after sending bytes, or that the audit ended mid
    # read-back, may have changed it.
    (DONE, _half(error="Timed out.", sent=True), None, True),
    (DONE, _half(interrupted=True), None, True),
    # Nothing written yet.
    (DONE, {}, None, False),
    # Still writing or putting back: the setting is busy.
    ("writing", _half(), None, False),
    ("restoring", _half(confirmed=True), None, False),
])
def test_the_trial_says_whether_put_it_back_is_offered(status, write, restore, offered):
    """The wizard shows "Put it back" by the trial's own answer, the one the
    route asks before it accepts the request."""
    from openavc.audit.settings import SettingTrial

    trial = SettingTrial(1, "device_name", "Device name", "Lobby", "Boardroom", 1.0,
                         status=status, write=write, restore=restore)
    assert trial.to_dict()["can_put_back"] is offered


async def test_the_audit_reads_a_setting_through_the_variable_the_device_page_does(driver):
    """Which status value a setting reads back through is the platform's one
    answer (``readback_state_key``): the device page's, the settings step's
    and the status table's alike. A setting naming a value the driver does
    not declare reads back through none, even when something has put a value
    under that name, so the status table never calls it read back while the
    settings step says it cannot be read."""
    server, port = await _fake_device()
    session, run = await _connected(port)
    try:
        sandbox = run.listen.sandbox
        sandbox.state.set(f"device.{sandbox.device_id}.hidden", "stray")
        page = sandbox.manager.get_device_settings(sandbox.device_id)
        catalog = {s["key"]: s for s in settings_for(session, run).catalog()}
        table = {s["key"]: s for s in run.listen.status_table()["settings"]}
        for key in ("device_name", "mode", "hidden"):
            assert catalog[key]["state_key"] == table[key]["state_key"] == page[key]["state_key"]
        assert page["hidden"]["state_key"] is None
        assert not catalog["hidden"]["can_write"]
        assert not table["hidden"]["populated"] and table["hidden"]["value"] is None
        assert table["device_name"]["populated"] and table["device_name"]["value"] == "Lobby"
    finally:
        await run.stop()
        server.close()


def test_the_request_declares_every_field():
    assert set(AuditSettingRequest.model_fields) == {"value"}
    with pytest.raises(ValidationError):
        AuditSettingRequest(value=1, restore=True)


async def test_the_routes(wired, driver):  # noqa: F811
    server, port = await _fake_device()
    try:
        started = await routes.start_session(AuditStartRequest(address="127.0.0.1", pause=["lobby"]))
        session_id = started["session"]["session_id"]
        await routes.run_network_check(session_id)
        await _until(lambda: wired.manager.current().footprint is not None)
        await routes.set_driver(session_id, AuditDriverRequest(driver_id="acme_settings"))
        await routes.set_session_connection(session_id, AuditConnectionRequest(
            config={"host": "127.0.0.1", "port": port, "poll_interval": 0.2},
        ))
        await routes.connect_and_listen(session_id)
        session = wired.manager.current()
        run = session.runs[0]
        await _until(lambda: run.listen.sandbox.device_state().get("device_name") is not None)

        result = await routes.write_setting(
            session_id, "device_name", AuditSettingRequest(value="Boardroom"),
        )
        assert result["session"]["runs"][0]["settings"]["trials"][0]["value"] == "Boardroom"
        await _until(lambda: run.settings.trials[0].status == DONE)
        with pytest.raises(HTTPException) as exc:
            await routes.put_setting_back(session_id, "device_name")
        assert exc.value.status_code == 409
        with pytest.raises(HTTPException) as exc:
            await routes.write_setting(session_id, "hidden", AuditSettingRequest(value="x"))
        assert exc.value.status_code == 409
        await routes.end_session(session_id, cancel=True)
    finally:
        server.close()
        await wired.manager.shutdown()


async def test_the_fresh_read_waits_for_a_write_after_the_question_on_one_clock_tick(
    driver, monkeypatch,
):
    """Windows before Python 3.13 ticks time.time() every 15.6 ms, so the
    connect-time poll's write and the moment the audit asks can share a
    timestamp. The fresh read waits for a write that came after the question,
    by order, not by clock."""
    import time
    from types import SimpleNamespace

    import openavc.audit.sandbox as sandbox_mod
    import openavc.audit.settings as settings_mod

    frozen = SimpleNamespace(time=lambda: 1_700_000_000.0, monotonic=time.monotonic)
    monkeypatch.setattr(sandbox_mod, "time", frozen)
    monkeypatch.setattr(settings_mod, "time", frozen)
    device: dict = {}
    server, port = await _fake_device(device)
    session, run = await _connected(port, poll_interval=60)
    try:
        settings = settings_for(session, run)
        device["name"] = "Changed at the device"
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == DONE)
        assert trial.original == "Changed at the device"
    finally:
        await run.stop()
        server.close()


async def test_a_refused_write_does_not_count_a_poll_sent_just_before_it_on_one_clock_tick(
    driver, monkeypatch,
):
    """Windows before Python 3.13 ticks time.time() every 15.6 ms, so a poll
    sent just before the write can carry the moment the write began. What a
    refused write sent is what went out after its call began, by order, not
    by clock."""
    import time
    from types import SimpleNamespace

    import openavc.audit.settings as settings_mod
    import openavc.core.device_traffic as traffic_mod
    from openavc.core.device_traffic import TX

    frozen = SimpleNamespace(time=lambda: 1_700_000_000.0, monotonic=time.monotonic)
    server, port = await _fake_device()
    session, run = await _connected(port, poll_interval=60)
    try:
        settings = settings_for(session, run)
        sandbox = run.listen.sandbox

        async def refuses(key, value):
            raise ConnectionError("not connected")

        sandbox.driver.set_device_setting = refuses
        monkeypatch.setattr(settings_mod, "time", frozen)
        monkeypatch.setattr(traffic_mod, "time", frozen)
        get_traffic_recorder().record(sandbox.device_id, TX, b"NAME?\r", channel="tcp")
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == DONE)
        assert trial.write["error"] and trial.write["sent"] is False
        assert trial.restore is None
    finally:
        await run.stop()
        server.close()


async def test_a_read_back_that_raises_says_so_and_the_setting_still_goes_back(driver):
    """Something the audit raises while it waits for the device (not the
    driver's write) is said on the setting, and the write, which went out,
    is still put back when the driver stops."""
    device: dict = {}
    server, port = await _fake_device(device)
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run)
        manager = run.listen.sandbox.manager
        real = manager.await_setting_readback
        calls: list = []

        async def raises_once(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                raise RuntimeError("the read-back broke")
            return await real(*args, **kwargs)

        manager.await_setting_readback = raises_once
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: "stopped" in trial.write)
        assert trial.status == DONE and trial.write["stopped"] == "the read-back broke"
        assert trial.needs_putting_back() and settings.current() is None
        summary = trial.to_dict()["summary"]
        assert summary == (
            "Wrote Boardroom to Device name: the audit stopped waiting for the device to "
            "report it back: the read-back broke. It was not put back."
        )
        assert [e.text for e in session.timeline if e.kind == "setting.failed"] == [summary]
        await _until(lambda: device["name"] == "Boardroom")
    finally:
        await run.stop()
        server.close()
    assert device["name"] == "Lobby" and trial.restore["automatic"]


async def test_a_setting_that_fails_before_it_is_written_says_why(driver):
    server, port = await _fake_device()
    session, run = await _connected(port)
    try:
        settings = settings_for(session, run)

        async def broken(_trial):
            raise RuntimeError("no fresh value")

        settings._refresh_original = broken
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: "error" in trial.write)
        assert trial.status == DONE and not trial.needs_putting_back()
        assert trial.to_dict()["summary"] == (
            "Could not write Boardroom to Device name: no fresh value"
        )
    finally:
        await run.stop()
        server.close()


async def test_a_listen_that_fails_puts_every_changed_setting_back_first(driver):
    """A failed listen ends the attempt as Connect again does: a setting the
    audit changed goes back while the connection is still up, then the
    driver stops. A window that had already ended keeps when it did."""
    from openavc.audit.listen import DONE as LISTEN_DONE, FAILED

    device: dict = {}
    server, port = await _fake_device(device)
    session, run = await _connected(port)
    try:
        listen = run.listen
        await _until(lambda: listen.status == LISTEN_DONE)
        window_ended = listen.finished_at
        settings = settings_for(session, run)
        manager = listen.sandbox.manager
        real = manager.await_setting_readback
        calls: list = []

        async def raises_once(*args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                raise RuntimeError("the read-back broke")
            return await real(*args, **kwargs)

        manager.await_setting_readback = raises_once
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: "stopped" in trial.write)
        await _until(lambda: device["name"] == "Boardroom")

        listen.failed(RuntimeError("a handler broke"))
        await _until(lambda: not listen.sandbox.started)
        assert device["name"] == "Lobby" and trial.restore["automatic"]
        assert listen.status == FAILED and listen.finished_at == window_ended
        assert listen.error.startswith("The audit stopped listening: a handler broke.")
    finally:
        await run.stop()
        server.close()


async def test_a_structured_value_the_store_refuses_is_not_the_device_reporting(
    driver, monkeypatch,
):
    """A driver whose reply handler writes an object or a list to state has
    written nothing: the store refuses it. The fresh read before the write
    then heard no reply, and putting the setting back, to the value OpenAVC
    already shows, proves nothing."""
    import openavc.audit.settings as settings_mod

    monkeypatch.setattr(settings_mod, "QUERY_WINDOW_SECONDS", 0.3)
    server, port = await _fake_device()
    session, run = await _connected(port, poll_interval=60)
    try:
        settings = settings_for(session, run)
        sandbox = run.listen.sandbox
        # The connect-time poll is over (the device answers each of its two
        # queries with both values), so nothing reports the name again.
        await _until(lambda: sum(e.direction == "rx" for e in sandbox.observer.frames()) >= 4)
        sandbox.manager._confirm_window = lambda _driver: 0.6
        drv = sandbox.driver

        async def reply_is_structured(_device_id, _command, _params):
            drv.set_state("device_name", {"text": "Lobby"})

        async def ack_is_structured(_key, value):
            drv.set_states({"device_name": [value]})

        sandbox.manager.send_command = reply_is_structured
        drv.set_device_setting = ack_is_structured
        trial = await settings.write("device_name", "Boardroom")
        await _until(lambda: trial.status == DONE)

        read = [e.text for e in session.timeline if e.kind == "setting.read"]
        assert len(read) == 1 and "no reply" in read[0]
        assert not trial.write["confirmed"]
        assert trial.restore["confirmed"] and trial.restore["unchanged"]
        assert sandbox.device_state()["device_name"] == "Lobby"
    finally:
        await run.stop()
        server.close()
