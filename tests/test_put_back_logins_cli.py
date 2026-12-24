"""`python -m openavc.main --put-back-logins`, the way back where the app has
no Rollback (Docker: the image tag changed back by hand).

Run as the container runs it, in a process of its own: it writes each saved
login back into the project and the Project Library copies, starts no server,
and refuses while OpenAVC answers on its port.

The update helper runs it with the project file named, before it puts an
earlier version in place.
"""

import json
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

from openavc import cli_put_back
from openavc.core import saved_params
from openavc.core.device_logins import PARAM, SAVED_LOGIN, DeviceLogins, FoundLogin

REPO = Path(__file__).resolve().parents[1]
DRIVER = "acme_widget"


def _document(password, devices=None, connections=None):
    return {
        "openavc_version": "0.16.0",
        "project": {"id": "hall", "name": "Hall"},
        "devices": devices or [{"id": "proj1", "driver": DRIVER, "name": "Projector", "config": {}}],
        "connections": connections or {"proj1": {"host": "192.0.2.10", "password": password}},
    }


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _run(data: Path, project: Path, port: int, *named: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "OPENAVC_DATA_DIR": str(data), "OPENAVC_PROJECT": str(project),
           "OPENAVC_PORT": str(port)}
    return subprocess.run(
        [sys.executable, "-m", "openavc.main", "--put-back-logins", *named],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=120,
    )


def _setup(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    DeviceLogins(data).save("proj1", DRIVER, {"password": "Running-Pass"})
    DeviceLogins(data).save("proj1", DRIVER, {"password": "Copy-Pass"}, library="room_b")
    project = data / "projects" / "default" / "project.avc"
    project.parent.mkdir(parents=True)
    project.write_text(json.dumps(_document(SAVED_LOGIN)), encoding="utf-8")
    copy = data / "saved_projects" / "room_b" / "project.avc"
    copy.parent.mkdir(parents=True)
    copy.write_text(json.dumps(_document(SAVED_LOGIN)), encoding="utf-8")
    return data, project, copy


def test_it_writes_every_saved_login_back_and_starts_nothing(tmp_path):
    data, project, copy = _setup(tmp_path)

    done = _run(data, project, _free_port())

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Put back 2 logins" in done.stdout
    assert json.loads(project.read_text())["connections"]["proj1"]["password"] == "Running-Pass"
    # A library copy gets the running project's login first, as opening it would.
    assert json.loads(copy.read_text())["connections"]["proj1"]["password"] == "Running-Pass"
    assert "Uvicorn running" not in done.stderr


def test_it_refuses_while_openavc_is_running(tmp_path):
    data, project, _copy = _setup(tmp_path)
    before = project.read_bytes()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]

        done = _run(data, project, port)

    assert done.returncode == 1
    assert "OpenAVC is still running" in done.stdout
    assert project.read_bytes() == before


def test_a_login_nothing_saved_stands_for_is_named(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    DeviceLogins(data).save("proj1", DRIVER, {"password": "Running-Pass"})
    project = data / "projects" / "default" / "project.avc"
    project.parent.mkdir(parents=True)
    project.write_text(json.dumps(_document(
        SAVED_LOGIN,
        devices=[
            {"id": "proj1", "driver": DRIVER, "name": "Projector", "config": {}},
            {"id": "proj2", "driver": DRIVER, "name": "Second", "config": {}},
        ],
        connections={"proj1": {"host": "192.0.2.10", "password": SAVED_LOGIN},
                     "proj2": {"host": "192.0.2.11", "password": SAVED_LOGIN}},
    )), encoding="utf-8")

    done = _run(data, project, _free_port())

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Put back 1 of 2 logins" in done.stdout
    assert "1 has nothing saved on this system and still says saved" in done.stdout
    assert "enter it again" in done.stdout



def test_the_helper_names_the_project_file(tmp_path):
    """The helper can run without the server's environment, so the project is
    the one it names. Nothing of OpenAVC runs then, so a program that answers
    on the port is another one, and does not stop it."""
    data, project, copy = _setup(tmp_path)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()

        done = _run(data, tmp_path / "not-this-one.avc", listener.getsockname()[1], str(project))

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Put back 2 of 2 logins for the earlier version." in done.stdout
    assert json.loads(project.read_text())["connections"]["proj1"]["password"] == "Running-Pass"
    assert json.loads(copy.read_text())["connections"]["proj1"]["password"] == "Running-Pass"


def test_the_helper_is_told_when_none_could_be_put_back(tmp_path):
    data, project, _copy = _setup(tmp_path)
    (data / "device_logins.json").write_text("not a login file", encoding="utf-8")

    done = _run(data, project, _free_port(), str(project))

    assert done.returncode == 1


def test_the_helper_is_never_held_up(monkeypatch, capsys):
    """The server, whichever version, starts after the helper."""
    ended = threading.Event()
    monkeypatch.setattr(cli_put_back, "HELPER_SECONDS", 0.05)
    monkeypatch.setattr(cli_put_back.os, "_exit", lambda code: ended.set() if code == 1 else None)
    monkeypatch.setattr(cli_put_back, "_put_back", lambda _project: (ended.wait(10), (0, 0))[1])

    cli_put_back.put_back_for_helper("project.avc")

    assert ended.is_set()
    assert "not put back within" in capsys.readouterr().out


def test_a_stream_key_saved_in_a_macro_step_is_counted(tmp_path):
    """It is put back like a device's login. Alone in the project, it was
    written back and the command said there was nothing to put back."""
    data = tmp_path / "data"
    data.mkdir()
    name = saved_params.new_name()
    DeviceLogins(data).store([FoundLogin(name, "", {saved_params.FIELD: "live-key"}, PARAM)], typed=True)
    step = {"action": "device.command", "device": "proj1", "command": "stream",
            "params": {"key": saved_params.marker(name)}}
    project = data / "projects" / "default" / "project.avc"
    project.parent.mkdir(parents=True)
    document = _document("Typed-Pass")
    document["macros"] = [{"id": "live", "name": "Live", "steps": [step]}]
    project.write_text(json.dumps(document), encoding="utf-8")

    done = _run(data, project, _free_port())

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Put back 1 login into the project files." in done.stdout
    assert json.loads(project.read_text())["macros"][0]["steps"][0]["params"] == {"key": "live-key"}
