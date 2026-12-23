"""A panel finding its own software update: who is asked, what is published,
what an Install does, and the switch that installs with nobody asking."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from openavc.cloud import whole_copy
from openavc.cloud.whole_copy import Signer
from openavc.updater import panel_software as ps
from openavc.updater import panel_software_offer as pso
from tests.test_panel_software_updates import NEW_SHA, SIGNER, URL, _declare, _files, _ns, _panel, _Updates

KEY = "oavcpanel_0123456789ab_" + "s" * 43
RELEASE = {
    "version": "0.3.28", "version_code": 31, "checksum_sha256": NEW_SHA, "signer_sha256": SIGNER,
    "file_size": 23, "update_url": URL,
}


class _Cloud:
    """OpenAVC Cloud's one door here, and what it was asked with."""

    def __init__(self, monkeypatch):
        self.asked: list[httpx.Request] = []
        self.answer = httpx.Response(200, json={"release": RELEASE})
        self.fault: Exception | None = None
        self.meanwhile = AsyncMock()
        monkeypatch.setattr(pso, "internet_client", lambda **kw: httpx.AsyncClient(
            transport=httpx.MockTransport(self._reply)))

    async def _reply(self, request):
        self.asked.append(request)
        await self.meanwhile()
        if self.fault is not None:
            raise self.fault
        return httpx.Response(self.answer.status_code, content=self.answer.content)

    def offers(self, release):
        self.answer = httpx.Response(200, json={"release": release})


@pytest.fixture(autouse=True)
def _no_firmware_host(monkeypatch):
    monkeypatch.setattr(ps, "_firmware_host", lambda: None)


@pytest.fixture
def config(monkeypatch):
    """The system settings the check reads, on the default cloud."""
    from openavc import system_config
    from openavc.cloud import config as cloud_config

    values = {("cloud", "endpoint"): "wss://cloud.example.test/agent/v1"}
    for module in (system_config, cloud_config):
        monkeypatch.setattr(module, "get_system_config", lambda: SimpleNamespace(
            get=lambda section, key, default=None: values.get((section, key), default)))
    return values


@pytest.fixture
def cloud(monkeypatch, config):
    monkeypatch.setattr(whole_copy, "held_signer", lambda: None)
    return _Cloud(monkeypatch)


@pytest.fixture
def paired(monkeypatch, cloud):
    monkeypatch.setattr(whole_copy, "held_signer", lambda: Signer("https://cloud.example.test", "sys-1", b"k" * 32))


def _give_key(tmp_path, text=KEY + "\n"):
    (tmp_path / pso.KEY_NAME).write_text(text, encoding="utf-8")


# ── who is asked ─────────────────────────────────────────────────────────


async def test_a_panel_with_a_key_shows_it_and_publishes_what_is_offered(tmp_path, cloud):
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, state, updates = _panel(tmp_path)
    assert await panel.check() == "0.3.28"
    [request] = cloud.asked
    assert str(request.url) == "https://cloud.example.test/api/v1/panel-software/offered"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert (_ns(state)["available_version"], _ns(state)["available_version_code"]) == ("0.3.28", 31)
    assert updates.calls == [], "a check downloads nothing"


async def test_a_paired_panel_signs_the_request_and_keeps_its_key_to_itself(tmp_path, cloud, paired):
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, _, _ = _panel(tmp_path)
    assert await panel.check() == "0.3.28"
    [request] = cloud.asked
    assert request.headers["X-System-ID"] == "sys-1"
    assert request.headers["X-Request-Signature"]
    assert "Authorization" not in request.headers


async def test_nobody_is_asked_without_panel_software_a_pairing_or_a_key(tmp_path, cloud):
    panel, state, _ = _panel(tmp_path)
    _give_key(tmp_path)
    assert await panel.check() == "", "no panel software"
    assert _ns(state) == {}

    (tmp_path / pso.KEY_NAME).unlink()
    _declare(tmp_path)
    assert await panel.check() == "", "neither a pairing nor a key"
    assert _ns(state)["check_error"] == ""
    assert cloud.asked == []


@pytest.mark.parametrize("text", ["", "not a key", KEY + "\r\nX-Other: 1", "oavc_0123456789ab_" + "s" * 43])
async def test_a_file_that_holds_no_panel_key_is_never_sent(tmp_path, cloud, text):
    _declare(tmp_path)
    _give_key(tmp_path, text)
    panel, _, _ = _panel(tmp_path)
    assert await panel.check() == ""
    assert cloud.asked == []


async def test_the_key_never_goes_to_a_cloud_that_is_not_encrypted(tmp_path, cloud, config):
    config[("cloud", "endpoint")] = "ws://cloud.example.test/agent/v1"
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, _, _ = _panel(tmp_path)
    assert await panel.check() == ""
    assert cloud.asked == []


# ── what is published ────────────────────────────────────────────────────


@pytest.mark.parametrize("release", [None, {**RELEASE, "version": "0.3.27", "version_code": 30}])
async def test_nothing_newer_is_not_available(tmp_path, cloud, release):
    cloud.offers(release)
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, state, _ = _panel(tmp_path)
    assert await panel.check() == ""
    assert (_ns(state)["available_version"], _ns(state)["available_version_code"]) == ("", None)


@pytest.mark.parametrize("answer, said", [
    (httpx.Response(401, json={"detail": "This panel's key was not accepted."}), pso.KEY_REFUSED),
    (httpx.Response(429, json={"detail": "Too many checks for panel software. Try again later."}),
     "OpenAVC Cloud could not check for panel software: Too many checks for panel software. Try again later."),
    (httpx.Response(502, text="<html>"), "OpenAVC Cloud could not check for panel software (error 502). Try again later."),
    (httpx.Response(200, text="<html>"), pso.UNREADABLE),
    (httpx.Response(200, json={"release": {"version": "0.3.28"}}), pso.UNREADABLE),
])
async def test_a_check_with_no_answer_says_why(tmp_path, cloud, answer, said):
    cloud.answer = answer
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, state, _ = _panel(tmp_path)
    assert await panel.check() == ""
    assert _ns(state)["check_error"] == said


async def test_an_unreachable_cloud_keeps_what_was_found_until_the_next_answer(tmp_path, cloud):
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, state, _ = _panel(tmp_path)
    await panel.check()
    cloud.fault = httpx.ConnectError("no route")
    assert await panel.check() == "0.3.28"
    assert _ns(state)["check_error"] == pso.UNREACHABLE
    cloud.fault = None
    cloud.offers(None)
    assert await panel.check() == "", "withdrawn since"
    assert _ns(state)["check_error"] == ""


async def test_a_paired_system_is_told_the_clouds_own_reason(tmp_path, cloud, paired):
    cloud.answer = httpx.Response(401, json={"detail": "Pair it again."})
    _declare(tmp_path)
    panel, state, _ = _panel(tmp_path)
    await panel.check()
    assert _ns(state)["check_error"] == "OpenAVC Cloud could not check for panel software: Pair it again."


# ── Install ──────────────────────────────────────────────────────────────


async def test_install_asks_again_and_installs_once_nobody_is_using_the_panel(tmp_path, cloud):
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, state, updates = _panel(tmp_path)
    await panel.check()
    cloud.offers({**RELEASE, "update_url": URL + "?fresh"})
    outcome = await panel.install_available()
    assert outcome.success, outcome.message
    assert [call[0] for call in updates.calls] == [URL + "?fresh"], "the link from this answer, not the check's"
    update_file, request_file = _files(tmp_path)
    assert update_file.exists() and request_file.read_text() == f"sha256={NEW_SHA}\n"
    ns = _ns(state)
    assert (ns["pending_version"], ns["pending_install"]) == ("0.3.28", "when_idle")
    assert ns["available_version"] == "", "it is on the panel now, waiting"


async def test_install_is_still_offered_for_one_waiting_for_somebody_at_the_panel(tmp_path, cloud):
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, state, updates = _panel(tmp_path)
    await panel.stage(update_url=URL, checksum_sha256=NEW_SHA, target_version="0.3.28", target_version_code=31,
                      signer_sha256=SIGNER, install="at_panel")
    assert await panel.check() == "0.3.28"
    assert (await panel.install_available()).success
    assert _ns(state)["pending_install"] == "when_idle"
    assert len(updates.calls) == 1, "the same file is not downloaded twice"


async def test_install_says_why_there_is_nothing_to_install(tmp_path, cloud):
    panel, _, _ = _panel(tmp_path)
    assert (await panel.install_available()).code == "no_panel_software"
    _declare(tmp_path)
    _give_key(tmp_path)
    cloud.offers(None)
    outcome = await panel.install_available()
    assert (outcome.code, outcome.message) == ("nothing_offered", "There is no newer panel software to install.")
    cloud.fault = httpx.ConnectError("no route")
    outcome = await panel.install_available()
    assert (outcome.code, outcome.message) == ("offer_failed", pso.UNREACHABLE)


# ── the automatic switch ─────────────────────────────────────────────────


async def _after_check(panel):
    await panel.check()
    if panel._found._installing is not None:
        await panel._found._installing


async def test_a_check_installs_nothing_until_the_switch_is_on(tmp_path, cloud, config):
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, state, updates = _panel(tmp_path)
    await _after_check(panel)
    assert updates.calls == []
    config[("updates", "panel_software_auto_install")] = True
    config[("updates", "notify_only")] = True
    await _after_check(panel)
    assert updates.calls == [], "notify only means nothing installs on its own"
    config[("updates", "notify_only")] = False
    await _after_check(panel)
    assert len(updates.calls) == 1
    assert _ns(state)["pending_install"] == "when_idle"


@pytest.mark.parametrize("result", ["failed", "refused"])
async def test_the_switch_never_tries_a_release_this_panel_could_not_install(tmp_path, cloud, config, result):
    config[("updates", "panel_software_auto_install")] = True
    _declare(tmp_path, last_result=result, last_result_version="0.3.28")
    _give_key(tmp_path)
    panel, state, updates = _panel(tmp_path)
    await _after_check(panel)
    assert updates.calls == []
    assert _ns(state)["available_version"] == "0.3.28", "a person can still install it"
    cloud.offers({**RELEASE, "version": "0.3.29", "version_code": 32})
    await _after_check(panel)
    assert len(updates.calls) == 1


async def test_the_switch_leaves_one_waiting_for_somebody_at_the_panel(tmp_path, cloud, config):
    config[("updates", "panel_software_auto_install")] = True
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, state, _ = _panel(tmp_path)
    await panel.stage(update_url=URL, checksum_sha256=NEW_SHA, target_version="0.3.28", target_version_code=31,
                      signer_sha256=SIGNER, install="at_panel")
    await _after_check(panel)
    assert _ns(state)["pending_install"] == "at_panel"


async def test_the_switch_sees_an_update_that_arrived_while_the_check_was_asking(tmp_path, cloud, config):
    config[("updates", "panel_software_auto_install")] = True
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, state, updates = _panel(tmp_path)

    async def sent_from_the_cloud():
        await panel.stage(update_url=URL, checksum_sha256=NEW_SHA, target_version="0.3.28", target_version_code=31,
                          signer_sha256=SIGNER, install="at_panel")

    cloud.meanwhile = sent_from_the_cloud
    await _after_check(panel)
    assert _ns(state)["pending_install"] == "at_panel"
    assert len(updates.calls) == 1


async def test_an_automatic_install_that_fails_says_why(tmp_path, cloud, config):
    config[("updates", "panel_software_auto_install")] = True
    _declare(tmp_path)
    _give_key(tmp_path)
    panel, state, _ = _panel(tmp_path, _Updates(fail=RuntimeError("connection lost")))
    await _after_check(panel)
    assert _ns(state)["check_error"] == "Panel software 0.3.28 could not be downloaded: connection lost"
    assert _ns(state)["available_version"] == "0.3.28"


async def test_stopping_ends_an_automatic_install(tmp_path, cloud, config):
    config[("updates", "panel_software_auto_install")] = True
    _declare(tmp_path)
    _give_key(tmp_path)
    updates = _Updates()
    updates.gate = asyncio.Event()
    panel, _, _ = _panel(tmp_path, updates)
    await panel.check()
    await asyncio.sleep(0)
    task = panel._found._installing
    await panel.stop()
    assert task.done()


# ── the schedule and the routes ──────────────────────────────────────────


async def test_the_updates_check_looks_for_panel_software_too(tmp_path, monkeypatch):
    from openavc.updater.manager import UpdateManager

    manager = UpdateManager(data_dir=tmp_path, project_path=tmp_path / "project.avc")
    manager.check_for_updates = AsyncMock(return_value={"update_available": False})
    assert (await manager.check_everything())["panel_software_available"] == ""
    manager.check_panel_software = AsyncMock(return_value="0.3.28")
    assert await manager.check_everything() == {"update_available": False, "panel_software_available": "0.3.28"}
    manager.check_panel_software = AsyncMock(side_effect=RuntimeError("broken"))
    assert (await manager.check_everything())["panel_software_available"] == "", "never fails OpenAVC's own check"


async def test_the_install_route_answers_as_the_other_update_routes_do(monkeypatch):
    from fastapi import HTTPException

    from openavc.api.routes import updates as routes

    panel = SimpleNamespace(install_available=AsyncMock(return_value=ps.StageOutcome(True, "Ready.")))
    engine = SimpleNamespace(update_manager=object(), panel_software=panel)
    monkeypatch.setattr(routes, "_get_engine", lambda: engine)
    assert await routes.install_panel_software() == {"success": True, "message": "Ready."}
    panel.install_available.return_value = ps.StageOutcome(False, "Nothing.", "nothing_offered")
    assert await routes.install_panel_software() == {"success": False, "error": "Nothing."}
    engine.panel_software = None
    with pytest.raises(HTTPException) as refused:
        await routes.install_panel_software()
    assert refused.value.status_code == 503


def test_the_offer_is_never_logged_with_the_key(tmp_path, caplog):
    _give_key(tmp_path, KEY + " extra")
    assert pso.panel_key(tmp_path) == ""
    assert KEY not in caplog.text and json.dumps(KEY) not in caplog.text
