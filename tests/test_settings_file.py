"""A system.json that is there and cannot be read never means default settings
(openavc/settings_file.py): the defaults hold no password."""

import json
import os

import pytest

from openavc import settings_file
from openavc.core import engine_lifecycle
from openavc.system_config import SystemConfig
from openavc.utils.password_hash import hash_password, looks_hashed

SETTINGS = {
    "auth": {"programmer_password": hash_password("correct horse"), "allow_anonymous": False},
    "panels": {"access": "approved"},
    "network": {"http_port": 8099},
}

GOOD = json.dumps(SETTINGS, indent=4)

UNREADABLE = {
    "a lost comma": GOOD.replace('},\n    "panels"', '}\n    "panels"').encode(),
    "an empty file": b"",
    "a file of zeros": b"\x00" * 400,
    "not text": b"\xff\xfe\x00\xd8 nonsense \x81",
    "a list": b"[]",
    "a section that is not one": b'{"auth": "admin"}',
}


@pytest.fixture
def folder(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.startswith("OPENAVC_"):
            monkeypatch.delenv(name)
    return tmp_path


def _loaded(folder) -> SystemConfig:
    cfg = SystemConfig()
    cfg._data_dir = folder
    cfg._file_path = folder / "system.json"
    cfg.load()
    return cfg


def _start(folder, monkeypatch) -> SystemConfig:
    """What a server start does with the settings, on this folder alone."""
    cfg = _loaded(folder)
    steps = {
        "_put_settings_file_right", "_settle_panel_access", "_hash_admin_password",
        "_hash_api_key", "_keep_good_settings_copy",
    }
    project = folder / "projects" / "default"
    project.mkdir(parents=True, exist_ok=True)
    (project / engine_lifecycle.INSTANCE_ID_FILE).write_text("a system that has run before")
    for group in (engine_lifecycle._BEFORE_SYSTEM_JSON, engine_lifecycle._AFTER_SYSTEM_JSON):
        chosen = [step for step in group if step[0].__name__ in steps]
        engine_lifecycle._run_steps(chosen, cfg, project)
        cfg.ensure_file()
    return cfg


def _claimed_and_started(folder, monkeypatch) -> None:
    (folder / "system.json").write_text(GOOD)
    _start(folder, monkeypatch)


def _answers_its_own_settings(cfg) -> bool:
    return (
        cfg.get("auth", "programmer_password") == SETTINGS["auth"]["programmer_password"]
        and cfg.get("panels", "access") == "approved"
        and cfg.get("network", "http_port") == 8099
    )


@pytest.mark.parametrize("content", UNREADABLE.values(), ids=UNREADABLE.keys())
def test_a_start_that_cannot_read_it_uses_the_last_saved_settings(folder, monkeypatch, content):
    _claimed_and_started(folder, monkeypatch)
    (folder / "system.json").write_bytes(content)

    cfg = _start(folder, monkeypatch)

    assert _answers_its_own_settings(cfg)
    assert cfg.file_problem.recovered
    # Put right on disk, and the file somebody edited is kept.
    assert _answers_its_own_settings(_loaded(folder))
    assert _loaded(folder).file_problem is None
    assert (folder / "system.json.unreadable").read_bytes() == content


@pytest.mark.parametrize("content", UNREADABLE.values(), ids=UNREADABLE.keys())
def test_with_no_copy_the_server_is_locked_and_the_file_is_left_alone(folder, monkeypatch, content):
    (folder / "system.json").write_bytes(content)

    cfg = _start(folder, monkeypatch)

    assert cfg.locked
    assert cfg.get("auth", "programmer_password")
    assert cfg.get("auth", "allow_anonymous") is False
    assert cfg.get("panels", "access") == "approved"
    cfg.save()
    with pytest.raises(settings_file.SettingsFileUnreadable):
        cfg.save(raise_errors=True)
    assert (folder / "system.json").read_bytes() == content
    assert sorted(p.name for p in folder.iterdir()) == ["projects", "system.json"]


def test_nobody_can_read_the_password_a_locked_server_runs_with(folder, monkeypatch):
    (folder / "system.json").write_bytes(b"{")
    first, second = (_loaded(folder).get("auth", "programmer_password") for _ in range(2))
    assert first != second and len(first) >= 32


def test_a_locked_server_still_takes_a_password_from_the_environment(folder, monkeypatch):
    (folder / "system.json").write_bytes(b"{")
    monkeypatch.setenv("OPENAVC_PROGRAMMER_PASSWORD", "from the service")
    assert _loaded(folder).get("auth", "programmer_password") == "from the service"


def test_a_system_with_no_file_is_a_new_one(folder, monkeypatch):
    cfg = _loaded(folder)
    assert cfg.file_problem is None and not cfg.locked
    assert cfg.get("auth", "programmer_password") == ""


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_a_file_saved_by_an_editor_that_marks_its_encoding_is_read(folder, encoding):
    (folder / "system.json").write_bytes(GOOD.encode(encoding))
    cfg = _loaded(folder)
    assert cfg.file_problem is None
    assert _answers_its_own_settings(cfg)


def test_loading_the_settings_writes_nothing(folder, monkeypatch):
    _claimed_and_started(folder, monkeypatch)
    (folder / "system.json").write_bytes(b"{")
    before = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    assert _answers_its_own_settings(_loaded(folder))
    assert {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()} == before


def test_a_hand_edit_that_reads_becomes_the_last_good_copy(folder, monkeypatch):
    _claimed_and_started(folder, monkeypatch)
    edited = json.loads((folder / "system.json").read_text())
    edited["network"]["http_port"] = 8123
    (folder / "system.json").write_text(json.dumps(edited))
    _start(folder, monkeypatch)

    (folder / "system.json").write_bytes(b"{")
    assert _loaded(folder).get("network", "http_port") == 8123


def test_the_copy_never_holds_a_login_as_typed(folder, monkeypatch):
    typed = {"auth": {"programmer_password": "typed-by-hand", "api_key": "typed-key"}}
    (folder / "system.json").write_text(json.dumps(typed))
    _start(folder, monkeypatch)
    copy = json.loads((folder / "system.json.last-good").read_text())
    assert looks_hashed(copy["auth"]["programmer_password"])
    assert looks_hashed(copy["auth"]["api_key"])


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_the_copies_are_readable_by_this_account_only(folder, monkeypatch):
    _claimed_and_started(folder, monkeypatch)
    (folder / "system.json").write_bytes(b"{")
    os.chmod(folder / "system.json", 0o644)
    _start(folder, monkeypatch)
    for name in ("system.json", "system.json.last-good", "system.json.unreadable"):
        assert (folder / name).stat().st_mode & 0o777 == 0o600, name


@pytest.mark.skipif(os.name != "posix" or not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs a file this account cannot read")
def test_a_file_this_account_cannot_read_is_moved_aside_whole(folder, monkeypatch):
    _claimed_and_started(folder, monkeypatch)
    os.chmod(folder / "system.json", 0)
    cfg = _start(folder, monkeypatch)
    assert _answers_its_own_settings(cfg)
    assert "permission" in cfg.file_problem.reason
    assert _loaded(folder).file_problem is None
    os.chmod(folder / "system.json.unreadable", 0o600)
    assert json.loads((folder / "system.json.unreadable").read_text())["network"]["http_port"] == 8099


def test_a_file_that_cannot_be_put_right_is_never_left_missing(folder, monkeypatch):
    """A missing file is a new system, open to whoever sets it up."""
    _claimed_and_started(folder, monkeypatch)
    (folder / "system.json").write_bytes(b"{")

    def full_disk(path, content):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(settings_file, "write", full_disk)
    cfg = _start(folder, monkeypatch)
    assert _answers_its_own_settings(cfg)
    assert (folder / "system.json").read_bytes() == b"{"
    assert _answers_its_own_settings(_loaded(folder))


def test_the_reset_file_is_the_way_out_of_a_lock(folder, monkeypatch):
    from openavc import host_control
    from openavc.api import auth

    monkeypatch.setattr(host_control, "sync_os_password", lambda pw: True)
    (folder / "system.json").write_bytes(b"{ broken")
    cfg = _start(folder, monkeypatch)
    monkeypatch.setattr(auth, "get_system_config", lambda: cfg)
    (folder / auth.RESET_REQUEST_NAMES[0]).write_text("")

    assert auth.apply_reset_request() is True
    assert not auth.is_claimed()
    assert not cfg.locked
    assert _loaded(folder).get("auth", "programmer_password") == ""
    assert (folder / "system.json.unreadable").read_bytes() == b"{ broken"


class TestSayingSo:
    """What the Programmer shows of it: a notice, and a sign-in that does not
    call the right password wrong."""

    def test_the_notice_says_which_and_why_and_a_put_right_one_can_be_dismissed(self, folder, monkeypatch):
        from openavc.core import settings_notice
        from openavc.core.state_store import StateStore

        state = StateStore()
        settings_notice.publish(state, _loaded(folder))
        assert state.get(settings_notice.KEY_STATE) == ""

        _claimed_and_started(folder, monkeypatch)
        (folder / "system.json").write_text("{\n  nope")
        cfg = _start(folder, monkeypatch)
        settings_notice.publish(state, cfg)
        assert state.get(settings_notice.KEY_STATE) == "recovered"
        assert state.get(settings_notice.KEY_REASON).startswith("line 2, column 3: ")

        assert settings_notice.dismiss(state, cfg) is True
        assert state.get(settings_notice.KEY_STATE) == ""
        assert settings_notice.dismiss(state, cfg) is False

    def test_a_locked_servers_notice_stays(self, folder):
        from openavc.core import settings_notice
        from openavc.core.state_store import StateStore

        (folder / "system.json").write_bytes(b"")
        cfg, state = _loaded(folder), StateStore()
        assert settings_notice.dismiss(state, cfg) is False
        assert state.get(settings_notice.KEY_STATE) == "unreadable"
        assert cfg.locked

    def test_signing_in_to_a_locked_server_says_why_nobody_can(self, folder, monkeypatch):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from openavc.api import auth
        from openavc.api.errors import StructuredApiError, structured_api_error_handler
        from openavc.api.routes import auth as auth_routes

        (folder / "system.json").write_bytes(b"{")
        cfg = _loaded(folder)
        for module in (auth, auth_routes):
            monkeypatch.setattr(module, "get_system_config", lambda: cfg)
        app = FastAPI()
        app.add_exception_handler(StructuredApiError, structured_api_error_handler)
        app.include_router(auth_routes.open_router, prefix="/api")
        client = TestClient(app)

        assert client.get("/api/auth/required").json()["state"] == "required"
        answer = client.post("/api/auth/session", auth=("admin", "correct horse"))
        assert answer.status_code == 503
        assert answer.json()["code"] == "settings_unreadable"
        assert "Correct the file" in answer.json()["detail"]
        assert client.post("/api/auth/setup", json={"password": "taking it over"}).status_code == 409
