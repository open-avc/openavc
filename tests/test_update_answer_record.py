"""An update the cloud sent, for OpenAVC or for the panel software, answers
with the answer record: its sentence for the person who sent it, which on a
refusal is also its error, never a bare code or a code in front of the words.

The cloud keeps the record whole and the portal draws its sentence, as it does
for a device command and a config push.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openavc.cloud.answer import NOT_FINISHED, Answer, updater_answer
from openavc.cloud.command_handler import CommandHandler
from openavc.updater.host import get_firmware_host
from openavc.updater.panel_software import StageOutcome
from tests.test_update_check_failure import _fails_to_connect, _fails_with_status, _GitHub, _start

pytestmark = pytest.mark.usefixtures("under_its_service")

URL = "https://github.com/open-avc/openavc/releases/download/v9.9.9/openavc-9.9.9.tar.gz"
ALREADY = "Already on v0.40.0; a fleet update installs only a newer version"
UPDATES_NOT_RUNNING = (
    "Updates are not running on this system, so the update did not start. If it has just "
    "started, send the update again in a minute; if not, its Check for updates service says why."
)


class _Agent:
    def __init__(self):
        self.sent = []

    async def send_message(self, msg_type, payload):
        self.sent.append((msg_type, payload))


class _Events:
    async def emit(self, event, data):
        pass


def _update(target="9.9.9", *, auto_restart=True, url=URL):
    return {"type": "software_update", "payload": {
        "request_id": "req-1", "target_version": target, "update_url": url,
        "checksum_sha256": "ab" * 32, "auto_restart": auto_restart,
    }}


async def _answer_to(msg, *, update_manager=None, panel_software=None, self_updates=True):
    agent = _Agent()
    handler = CommandHandler(
        agent, MagicMock(), _Events(),
        update_manager=update_manager, panel_software=panel_software,
    )
    with patch("openavc.updater.platform.can_self_update", return_value=self_updates), \
         patch("openavc.updater.platform.detect_deployment_type", return_value="docker"), \
         patch("openavc.cloud.command_handler.__version__", "0.40.0"):
        await handler.handle(msg)
    [(msg_type, payload)] = agent.sent
    assert msg_type == "command_result"
    return payload


def _refused_with(payload, sentence):
    assert payload["success"] is False
    assert payload["sentence"] == sentence
    assert payload["error"] == sentence
    assert "code" not in payload


def _done_with(payload, sentence):
    assert payload["success"] is True
    assert payload["sentence"] == sentence
    assert payload["error"] is None


def _manager(**results):
    manager = AsyncMock()
    manager.busy_refusal = MagicMock(return_value=None)
    manager.stage_update = MagicMock(return_value=None)
    for name, value in results.items():
        setattr(manager, name, value)
    return manager


# --- OpenAVC's own update ---


async def test_a_target_that_is_not_newer_answers_the_updaters_sentence_not_its_code():
    payload = await _answer_to(_update("0.39.0"), update_manager=_manager())
    _refused_with(payload, ALREADY)


async def test_an_update_that_starts_answers_the_updaters_sentence():
    manager = _manager(apply_cloud_update=AsyncMock(
        return_value={"success": True, "message": "Update to v9.9.9 started"},
    ))
    _done_with(await _answer_to(_update(), update_manager=manager), "Update to v9.9.9 started")


async def test_a_staged_update_answers_what_the_system_will_do_with_it():
    payload = await _answer_to(_update(auto_restart=False), update_manager=_manager())
    _done_with(payload, "Update to 9.9.9 staged. Apply from the Programmer IDE when ready.")


async def test_an_update_refused_while_another_runs_answers_the_updaters_sentence():
    busy = {"success": False, "error": "An update to v9.9.8 is being installed. Try again once it has finished."}
    manager = _manager(apply_cloud_update=AsyncMock(return_value=busy))
    _refused_with(await _answer_to(_update(), update_manager=manager), busy["error"])


async def test_a_refusal_with_instructions_says_why_then_what_to_do():
    refusal = {
        "success": False,
        "error": "This deployment type does not support self-update.",
        "instructions": "Update this install with its own package manager.",
    }
    manager = _manager(apply_cloud_update=AsyncMock(return_value=refusal))
    _refused_with(
        await _answer_to(_update(), update_manager=manager),
        "This deployment type does not support self-update. "
        "Update this install with its own package manager.",
    )


async def test_a_deployment_that_cannot_update_itself_answers_in_words():
    payload = await _answer_to(_update(), update_manager=_manager(), self_updates=False)
    assert payload["success"] is False
    assert payload["error"] == payload["sentence"]
    assert payload["sentence"].startswith("Update to 9.9.9 cannot be applied")


async def test_a_system_already_up_to_date_says_so():
    manager = _manager(check_for_updates=AsyncMock(return_value={"update_available": False}))
    payload = await _answer_to(_update(url=""), update_manager=manager)
    _done_with(payload, "System is already up to date.")


async def test_an_update_that_raised_answers_in_words_never_the_exceptions_text():
    """What it raised can hold a path or a value on this system; the cause is in the log."""
    manager = _manager(apply_cloud_update=AsyncMock(
        side_effect=PermissionError(13, "Permission denied", "/var/lib/openavc/updates/acme"),
    ))
    _refused_with(await _answer_to(_update(), update_manager=manager), NOT_FINISHED)


@pytest.mark.parametrize(("auto_restart", "url"), [(True, URL), (True, ""), (False, URL)],
                         ids=["install from the cloud's file", "install from GitHub", "stage"])
async def test_a_system_whose_updates_are_not_running_says_the_update_did_not_start(auto_restart, url):
    """Before the updates start, after they failed to, or with only the
    Programmer's Updates page having made an updater: nothing installs it."""
    payload = await _answer_to(_update(auto_restart=auto_restart, url=url), update_manager=None)
    _refused_with(payload, UPDATES_NOT_RUNNING)


async def test_a_deployment_that_cannot_update_itself_says_so_whether_or_not_updates_run():
    payload = await _answer_to(_update(), update_manager=None, self_updates=False)
    assert payload["success"] is False
    assert payload["sentence"].startswith("Update to 9.9.9 cannot be applied")


async def test_a_target_that_is_not_newer_says_so_whether_or_not_updates_run():
    _refused_with(await _answer_to(_update("0.39.0"), update_manager=None), ALREADY)


@pytest.mark.parametrize("fails", [_fails_with_status, _fails_to_connect],
                         ids=["error status", "unreachable"])
async def test_a_check_that_failed_says_the_update_did_not_start_and_why(fails, tmp_path):
    manager = _start(tmp_path)
    with _GitHub() as github:
        github.answer = fails
        payload = await _answer_to(_update(url=""), update_manager=manager)
    why = manager._checker.last_error
    assert why
    _refused_with(payload, f"The check for updates failed, so the update did not start. {why}.")


@pytest.fixture
def firmware_host(tmp_path, monkeypatch):
    from tests.test_firmware_host import provision

    get_firmware_host.cache_clear()
    provision(tmp_path, monkeypatch)
    yield get_firmware_host()
    get_firmware_host.cache_clear()


async def test_firmware_managed_updates_answer_the_products_guidance(firmware_host):
    payload = await _answer_to(_update(), update_manager=_manager())
    _refused_with(payload, firmware_host.guidance)


@pytest.mark.parametrize(("result", "sentence"), [
    ({"success": True, "message": "Update to v1.2.3 started"}, "Update to v1.2.3 started"),
    ({"success": False, "error": "not_newer", "message": ALREADY}, ALREADY),
    ({"success": False, "error": "Checksum mismatch."}, "Checksum mismatch."),
    ({"success": False, "error": "Start it as a service.", "instructions": "Start it as a service."},
     "Start it as a service."),
    ({"success": False}, "The update did not start."),
])
def test_the_updaters_result_is_one_sentence(result, sentence):
    assert updater_answer(result) == Answer(result.get("success") is True, sentence)


# --- The panel software ---


def _panel_update():
    return {"type": "panel_software_update", "payload": {
        "request_id": "req-1", "target_version": "0.3.28", "target_version_code": 31,
        "update_url": "https://cloud.example.test/panel/0.3.28.apk",
        "checksum_sha256": "cd" * 32, "signer_sha256": "ef" * 32,
        "install": "when_idle", "user_id": "u-1", "user_name": "tech@example.test",
    }}


def _panel(outcome):
    panel = MagicMock()
    panel.stage = AsyncMock(return_value=outcome)
    return panel


async def test_a_staged_panel_update_answers_its_sentence():
    ready = "Panel software 0.3.28 is ready on this panel."
    payload = await _answer_to(_panel_update(), panel_software=_panel(StageOutcome(True, ready)))
    _done_with(payload, ready)


async def test_a_refused_panel_update_answers_its_sentence_without_its_code():
    said = "This panel already has panel software 0.3.28, which is the same as 0.3.28 or newer."
    payload = await _answer_to(
        _panel_update(), panel_software=_panel(StageOutcome(False, said, "not_newer")),
    )
    _refused_with(payload, said)


async def test_a_system_without_panel_software_updates_says_so_in_words():
    payload = await _answer_to(_panel_update(), panel_software=None)
    _refused_with(payload, "Panel software updates are not running on this system.")
