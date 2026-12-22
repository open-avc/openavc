"""The safety net under a static address set from another computer
(openavc/system/address_safety_net.py): when it is offered, what keeps the
address, what goes back and when, and the two routes in front of it.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from openavc.system import address_safety_net as net
from openavc.system import network as netmod
from openavc.system.network import NetworkBackend

WIRED = "Wired connection 1"
DHCP = {"method": "auto", "addresses": [], "gateway": None, "dns": []}
STATIC = {"method": "manual", "addresses": ["192.168.1.20/24"], "gateway": "192.168.1.1", "dns": ["8.8.8.8"]}
NEW = "192.168.1.50/24"
WINDOW = net.DEADLINE_SECONDS


class Host(NetworkBackend):
    """A host whose one connection holds what it was last given."""

    name = "stand-in"
    can_restore_ipv4 = True

    def __init__(self, config=DHCP):
        self.config = dict(config)
        self.restored: list[dict] = []
        self.answer = {"ok": True, "rolled_back": False}
        self.restore_answer = {"ok": True}
        self.while_applying = None

    async def ipv4_config(self, connection):
        return dict(self.config) if connection == WIRED else None

    async def set_ipv4(self, connection, method, address=None, gateway=None, dns=None):
        if self.while_applying:
            await self.while_applying()
        if self.answer["ok"]:
            self.config = {"method": method, "addresses": [address] if address else [],
                           "gateway": gateway, "dns": list(dns or [])}
        return dict(self.answer)

    async def restore_ipv4(self, connection, config):
        self.restored.append(config)
        if self.restore_answer["ok"]:
            self.config = dict(config)
        return dict(self.restore_answer)

    async def wifi_connect(self, ssid, psk=None):
        return {"ok": True}


@pytest.fixture(autouse=True)
def _fresh_process():
    net.reset()
    yield
    net.reset()


async def _changed(tmp_path, host: Host, address=NEW):
    """The address changed from another computer, watched."""
    return await net.apply_watched(
        tmp_path, host, WIRED,
        {"method": "manual", "address": address, "gateway": "192.168.1.1", "dns": []},
    )


async def _tick(tmp_path, host, now):
    return await net.tick(tmp_path, lambda: host, now=now)


# --- Going back ---------------------------------------------------------------


@pytest.mark.parametrize("before, words", [
    (DHCP, "This device went back to an automatic (DHCP) address because nobody opened "
           "the Programmer at 192.168.1.50 within 10 minutes."),
    (STATIC, "This device went back to 192.168.1.20 because nobody opened "
             "the Programmer at 192.168.1.50 within 10 minutes."),
])
async def test_an_address_nobody_opened_goes_back_to_what_was_there(tmp_path, before, words):
    host = Host(before)
    assert (await _changed(tmp_path, host))["ok"]
    assert not await _tick(tmp_path, host, 1000)
    assert not await _tick(tmp_path, host, 1000 + WINDOW - 1)
    assert host.config["addresses"] == [NEW]
    assert await _tick(tmp_path, host, 1000 + WINDOW)
    assert host.config == before
    assert net.take_notice(tmp_path) == words
    assert net.take_notice(tmp_path) is None  # said once
    assert not await _tick(tmp_path, host, 1000 + 5 * WINDOW)
    assert len(host.restored) == 1


async def test_a_gateway_change_that_kept_the_address_says_it_went_back_to_the_settings(tmp_path):
    host = Host({**STATIC, "addresses": [NEW]})
    await _changed(tmp_path, host)
    await _tick(tmp_path, host, 0)
    await _tick(tmp_path, host, WINDOW)
    assert net.take_notice(tmp_path) == (
        "This device went back to its previous network settings because nobody opened "
        "the Programmer at 192.168.1.50 within 10 minutes."
    )


async def test_the_window_is_counted_again_from_a_restart_or_a_power_cycle(tmp_path):
    """The address is as unproven after the restart as before it, and a
    person fetching a laptop is not cut short by one."""
    host = Host()
    await _changed(tmp_path, host)
    await _tick(tmp_path, host, 1000)
    net.reset()  # the process ended; its clock starts again from anywhere
    assert not await _tick(tmp_path, host, 5)
    assert not await _tick(tmp_path, host, 5 + WINDOW - 1)
    assert await _tick(tmp_path, host, 5 + WINDOW)


def test_the_window_is_counted_in_running_time():
    """A device that takes its time from the network can jump weeks ahead the
    moment its new address works, which must not use the window up."""
    import time

    assert net._now is time.monotonic


async def test_a_change_the_process_died_in_the_middle_of_goes_back(tmp_path):
    host = Host()

    async def die():
        host.config = {**STATIC, "addresses": [NEW]}
        raise KeyboardInterrupt

    host.while_applying = die
    with pytest.raises(KeyboardInterrupt):
        await _changed(tmp_path, host)
    net.reset()
    await _tick(tmp_path, host, 0)
    assert await _tick(tmp_path, host, WINDOW)
    assert host.config == DHCP


@pytest.mark.parametrize("raises", [False, True])
async def test_going_back_that_fails_is_tried_again_a_minute_later(tmp_path, raises):
    host = Host()
    await _changed(tmp_path, host)
    host.restore_answer = {"ok": False, "error": "busy"}
    await _tick(tmp_path, host, 0)
    if raises:
        put_back = host.restore_ipv4

        async def broken(connection, config):
            await put_back(connection, config)
            raise OSError("no nmcli")

        host.restore_ipv4 = broken
        with pytest.raises(OSError):
            await _tick(tmp_path, host, WINDOW)
        host.restore_ipv4 = put_back
    else:
        assert not await _tick(tmp_path, host, WINDOW)
    assert net.take_notice(tmp_path) is None
    host.restore_answer = {"ok": True}
    assert not await _tick(tmp_path, host, WINDOW + 10)
    assert len(host.restored) == 1
    assert await _tick(tmp_path, host, WINDOW + net.RETRY_SECONDS)
    assert host.config == DHCP


# --- What ends it with the address kept ----------------------------------------


async def test_opening_the_programmer_keeps_the_address(tmp_path):
    host = Host()
    await _changed(tmp_path, host)
    assert net.confirm(tmp_path) == "Kept: this device's address is 192.168.1.50."
    assert net.confirm(tmp_path) is None
    await _tick(tmp_path, host, 0)
    assert not await _tick(tmp_path, host, WINDOW)
    assert host.restored == []


async def test_a_page_heard_while_the_change_is_being_made_keeps_nothing(tmp_path):
    """It came in at the old address."""
    host = Host()
    said = []

    async def old_page_loads():
        said.append((net.confirm(tmp_path), net.changing()))
        assert not await _tick(tmp_path, host, 0)

    host.while_applying = old_page_loads
    await _changed(tmp_path, host)
    assert said == [(None, True)]
    assert net.read(tmp_path) is not None and not net.changing()


@pytest.mark.parametrize("answer", [
    {"ok": False, "rolled_back": True, "error": "no link"},
    {"ok": False, "error": "refused"},
])
async def test_a_change_that_was_not_made_is_not_watched(tmp_path, answer):
    host = Host()
    host.answer = answer
    assert await _changed(tmp_path, host) == answer
    assert net.read(tmp_path) is None


async def test_a_change_whose_earlier_settings_cannot_be_read_is_not_made(tmp_path):
    """The person was told it would go back, and there is nothing to go back to."""
    host = Host()

    async def unreadable(connection):
        return None

    host.ipv4_config = unreadable
    result = await _changed(tmp_path, host)
    assert result == {"ok": False, "error": "The current settings of 'Wired connection 1' could not be read."}
    assert host.config == DHCP
    assert net.read(tmp_path) is None


async def test_a_connection_changed_again_by_other_means_is_left_alone(tmp_path):
    host = Host()
    await _changed(tmp_path, host)
    await _tick(tmp_path, host, 0)
    host.config = {**STATIC, "addresses": ["10.0.0.9/24"]}
    assert not await _tick(tmp_path, host, WINDOW)
    assert host.restored == [] and net.read(tmp_path) is None
    assert net.take_notice(tmp_path) is None


async def test_a_host_that_can_no_longer_be_configured_drops_it(tmp_path):
    await _changed(tmp_path, Host())
    assert not await _tick(tmp_path, None, 0)
    assert not await _tick(tmp_path, None, WINDOW)
    assert net.read(tmp_path) is None


# --- The routes ----------------------------------------------------------------


@pytest.fixture
def api(tmp_path, monkeypatch, isolated_auth_config):
    from openavc.main import app
    from openavc.system_config import get_system_config, reset_system_config

    reset_system_config()
    cfg = get_system_config()
    cfg._data_dir = tmp_path
    cfg._file_path = tmp_path / "system.json"
    host = Host()
    monkeypatch.setattr(netmod, "get_backend", lambda: host)
    clients = {
        "network": TestClient(app, base_url="http://192.168.1.20:8080"),
        "own screen": TestClient(app, base_url="http://localhost:8080", client=("127.0.0.1", 5000)),
    }
    yield clients, host
    reset_system_config()


def _ask(client, **more):
    body = {"connection": WIRED, "method": "manual", "address": NEW, "confirmed": True,
            "go_back_unless_opened": True, **more}
    return client.post("/api/system/network/ipv4", json=body)


def test_the_dry_run_says_how_long_the_programmer_has(api):
    clients, host = api
    assert _ask(clients["network"], confirmed=False).json()["goes_back_after_minutes"] == 10
    # An automatic address cannot be mistyped, and one with no lease is
    # already rolled back.
    assert _ask(clients["network"], confirmed=False, method="auto").json()["goes_back_after_minutes"] is None
    # At the device's own screen the person is beside it.
    assert _ask(clients["own screen"], confirmed=False).json()["goes_back_after_minutes"] is None
    host.can_restore_ipv4 = False
    assert _ask(clients["network"], confirmed=False).json()["goes_back_after_minutes"] is None


def test_a_change_from_the_network_is_watched_and_the_programmer_keeps_it(api, tmp_path):
    clients, _ = api
    body = _ask(clients["network"]).json()
    assert body["success"] and body["goes_back_after_minutes"] == 10
    assert net.read(tmp_path)["previous"] == DHCP
    confirm = clients["network"].post("/api/system/network/confirm")
    assert confirm.json() == {"kept": "Kept: this device's address is 192.168.1.50.", "went_back": None,
                              "changing": False}
    assert net.read(tmp_path) is None
    assert clients["network"].post("/api/system/network/confirm").json()["kept"] is None


@pytest.mark.parametrize("who, more", [
    ("own screen", {}),
    ("network", {"go_back_unless_opened": False}),
    ("network", {"method": "auto"}),
])
def test_a_change_nobody_asked_to_watch_stays(api, tmp_path, who, more):
    clients, _ = api
    body = _ask(clients[who], **more).json()
    assert body["success"] and body["goes_back_after_minutes"] is None
    assert net.read(tmp_path) is None


def test_a_client_that_says_nothing_about_it_gets_the_change_it_always_got(api, tmp_path):
    clients, _ = api
    assert clients["network"].post("/api/system/network/ipv4", json={
        "connection": WIRED, "method": "manual", "address": NEW, "confirmed": True,
    }).json()["success"]
    assert net.read(tmp_path) is None


@pytest.mark.parametrize("path, body", [
    ("ipv4", {"connection": WIRED, "method": "auto", "confirmed": True}),
    ("wifi/connect", {"ssid": "Acme Lab"}),
])
def test_another_network_change_keeps_the_one_before_it(api, tmp_path, path, body):
    """Whoever asked for it can reach the device, and going back afterwards
    would undo it."""
    clients, _ = api
    _ask(clients["network"])
    assert net.read(tmp_path)
    assert clients["own screen"].post(f"/api/system/network/{path}", json=body).json()["success"]
    assert net.read(tmp_path) is None


def test_checking_another_change_keeps_nothing(api, tmp_path):
    clients, _ = api
    _ask(clients["network"])
    _ask(clients["network"], confirmed=False)
    assert net.read(tmp_path)


def test_a_change_that_could_not_be_promised_is_not_made(api, tmp_path, monkeypatch):
    clients, host = api

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("openavc.utils.fileio.atomic_write_text", full)
    answer = _ask(clients["network"])
    assert answer.status_code == 500
    assert answer.json()["detail"].startswith("The network was not changed.")
    assert host.config == DHCP


def test_the_went_back_sentence_is_handed_over_once_with_no_network_to_configure(api, tmp_path, monkeypatch):
    """The Programmer asks on every load, on every kind of install."""
    clients, _ = api
    monkeypatch.setattr(netmod, "get_backend", lambda: None)
    (tmp_path / net.FILES.notice_name).write_text(json.dumps({"message": "Went back."}), encoding="utf-8")
    assert clients["network"].post("/api/system/network/confirm").json()["went_back"] == "Went back."
    assert clients["network"].post("/api/system/network/confirm").json()["went_back"] is None
