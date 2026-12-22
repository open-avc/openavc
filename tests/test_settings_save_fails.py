"""A setting that could not be saved is not left running until the restart.

A server that ran with it would answer one way now and another after the next
restart, with nobody told: a password somebody was told did not save, a login
reset that came undone, a system that went back to who can connect.
``SystemConfig.saved_or_put_back`` is the rule and these are its doors.
"""

import asyncio
import errno
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openavc import listen_safety_net, settings_file, tls
from openavc.cert_pair import key_matches
from openavc.api import auth
from openavc.main import app
from openavc.system_config import get_system_config
from openavc.utils.password_hash import hash_password, verify_password

PASSWORD = "the-first-password"


@pytest.fixture
def cfg(tmp_path, monkeypatch, isolated_auth_config):
    """The live settings, saved in a folder of their own, claimed."""
    cfg = get_system_config()
    monkeypatch.setattr(cfg, "_data_dir", tmp_path)
    monkeypatch.setattr(cfg, "_file_path", tmp_path / "system.json")
    before = cfg.layers()
    cfg.set("auth", "programmer_password", hash_password(PASSWORD))
    cfg.save(raise_errors=True)
    yield cfg
    cfg.put_layers_back(before)


@pytest.fixture
def client(cfg):
    return TestClient(app, headers={"Authorization": _basic(PASSWORD)}, raise_server_exceptions=False)


@pytest.fixture
def full_disk(monkeypatch):
    def write(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(settings_file, "atomic_write_bytes", write)


def _basic(password: str) -> str:
    import base64

    return "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()


def _saved(cfg) -> dict:
    return json.loads(cfg.file_path.read_text())


def test_a_change_that_saves_is_kept(cfg):
    with cfg.saved_or_put_back():
        cfg.set("logging", "level", "debug")
    assert cfg.get("logging", "level") == "debug"
    assert _saved(cfg)["logging"]["level"] == "debug"


def test_a_change_that_cannot_be_saved_leaves_every_layer_as_it_was(cfg, full_disk):
    before = cfg.layers()
    with pytest.raises(OSError):
        with cfg.saved_or_put_back():
            cfg.set("logging", "level", "debug")
            cfg.set("a new section", "key", 1)
            cfg.persist_default("network", "accept_connections_from", "adapter")
            cfg.replaced_in_place("tls", "cert_file", cfg.get("tls", "cert_file"))
    assert cfg.layers() == before


def test_settings_that_did_not_save_are_not_in_use(client, cfg, full_disk):
    level = cfg.get("logging", "level")
    answer = client.patch("/api/system/config", json={
        "logging": {"level": "debug"},
        "auth": {"programmer_password": "the-second-password"},
    })
    assert answer.status_code == 500
    assert answer.json()["detail"] == (
        "The settings could not be saved, so nothing was changed. "
        "The disk is full. Free up disk space and try again."
    )
    assert cfg.get("logging", "level") == level
    assert verify_password(PASSWORD, cfg.get("auth", "programmer_password"))


def test_who_can_connect_that_did_not_save_arms_nothing(client, cfg, full_disk, tmp_path):
    answer = client.patch("/api/system/config", json={
        "network": {"accept_connections_from": "this_computer"},
    })
    assert answer.status_code == 500
    assert listen_safety_net.read(tmp_path) is None


def test_a_login_reset_that_could_not_be_saved_leaves_the_login(cfg, full_disk, tmp_path):
    request = tmp_path / auth.RESET_REQUEST_NAMES[0]
    request.write_text("")
    assert auth.apply_reset_request() is False
    assert auth.is_claimed()
    assert verify_password(PASSWORD, cfg.get("auth", "programmer_password"))
    assert request.exists()  # tried again at the next start


def test_the_safety_net_tries_again_when_it_cannot_save(cfg, full_disk, tmp_path):
    """Restarting on the file as it is would come back on the choice nobody
    can reach, with the net already put away."""
    from types import SimpleNamespace

    any_network = SimpleNamespace(mode="any", adapter={}, held_by=None)
    this_computer = SimpleNamespace(mode="this_computer", adapter={}, held_by=None)
    listen_safety_net.arm(tmp_path, any_network, this_computer, now=1000.0)
    listen_safety_net.note_listening(tmp_path, this_computer, now=1000.0)
    restarts = []

    async def restart(reason):
        restarts.append(reason)

    assert asyncio.run(listen_safety_net.tick(cfg, restart, now=99999.0)) is False
    assert restarts == []
    assert listen_safety_net.due(tmp_path, now=99999.0) is not None


def test_the_trusted_certificate_switch_that_did_not_save_is_unchanged(client, cfg, full_disk, monkeypatch):
    from openavc.api import _engine as engine_state

    monkeypatch.setattr(engine_state, "_engine", None)
    monkeypatch.setitem(cfg._data["tls"], "cloud_cert", True)
    removed = []
    monkeypatch.setattr(tls, "remove_cloud_cert", removed.append)
    answer = client.post("/api/system/tls/cloud-cert/disable")
    assert answer.status_code == 500
    assert "could not be saved" in answer.json()["detail"]
    assert cfg.get("tls", "cloud_cert") is True
    assert removed == []


def test_the_certificate_manager_does_not_switch_what_it_cannot_save(cfg, full_disk):
    from openavc.cloud.cert_manager import CertificateManager
    from tests.test_cloud_cert_manager import FakeAgent

    manager = CertificateManager(FakeAgent(), cfg)
    for switch, held in ((manager.enable, False), (manager.disable, True)):
        cfg._data["tls"]["cloud_cert"] = held
        with pytest.raises(OSError):
            asyncio.run(switch())
        assert manager.enabled() is held


def _pair(tmp_path, name):
    folder = tmp_path / name
    folder.mkdir()
    paths = tls.generate_self_signed(folder, hostnames=["box.local"], ips=["127.0.0.1"])
    return paths.cert_path.read_bytes(), paths.key_path.read_bytes()


@pytest.mark.parametrize("mode", ["provided", "generated"])
def test_a_certificate_with_another_ones_key_is_never_served(tmp_path, monkeypatch, mode):
    """What a power cut between the two files leaves. The server would not
    start on it."""
    import types

    from openavc import listen

    monkeypatch.setattr(listen, "certificate_addresses", lambda plan: ["127.0.0.1"])
    cert, _ = _pair(tmp_path, "one")
    _, key = _pair(tmp_path, "two")
    folder = tmp_path / "data" / "tls"
    folder.mkdir(parents=True)
    names = ("server.crt", "server.key") if mode == "generated" else ("user-cert.pem", "user-key.pem")
    for name, content in zip(names, (cert, key)):
        (folder / name).write_bytes(content)
    config = types.SimpleNamespace(
        TLS_CERT_FILE=str(folder / names[0]) if mode == "provided" else "",
        TLS_KEY_FILE=str(folder / names[1]) if mode == "provided" else "",
        TLS_AUTO_GENERATE=mode == "generated",
    )
    if mode == "provided":
        with pytest.raises(tls.TLSConfigError, match="does not belong to"):
            tls.load_or_generate(config, folder.parent)
        return
    cert_path, key_path = tls.load_or_generate(config, folder.parent)
    assert key_matches(cert_path.read_bytes(), key_path.read_bytes())


def test_an_uploaded_key_is_never_readable_by_another_account(client, cfg, tmp_path, monkeypatch):
    import os

    if os.name != "posix":
        pytest.skip("POSIX file modes")
    cert, key = _pair(tmp_path, "mine")
    seen = []
    real = os.replace

    def watching(source, target):
        if Path(target).name.startswith("user-key"):
            seen.append(os.stat(source).st_mode & 0o777)
        real(source, target)

    monkeypatch.setattr(os, "replace", watching)
    previous = os.umask(0o022)
    try:
        answer = client.post("/api/system/tls/upload-cert", files={"cert": ("c.pem", cert), "key": ("k.pem", key)})
    finally:
        os.umask(previous)
    assert answer.status_code == 200
    assert seen and set(seen) == {0o600}
    assert (tmp_path / "tls" / "user-key.pem").stat().st_mode & 0o777 == 0o600


def test_a_cloud_certificate_with_another_ones_key_is_asked_for_again(cfg, tmp_path):
    from openavc.cloud.cert_manager import CertificateManager
    from tests.helpers import make_cloud_cert_pem
    from tests.test_cloud_cert_manager import LABEL, ZONE, FakeAgent

    cert, _ = make_cloud_cert_pem(LABEL, ZONE)
    _, key = make_cloud_cert_pem(LABEL, ZONE)
    cert_path, key_path = tls.cloud_cert_paths(tmp_path)
    cert_path.parent.mkdir(parents=True)
    cert_path.write_bytes(cert)
    key_path.write_bytes(key)
    due, reason = CertificateManager(FakeAgent(), cfg)._renewal_due()
    assert due and "key" in reason
