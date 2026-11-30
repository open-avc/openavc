"""What a project pushed from the cloud answers: the answer record.

A push is applied, not applied, or refused. An applied push answers success
with the project it replaced (the cloud's rollback copy) and, when part of the
new project is not running, the code ``applied_in_part``, a sentence that
names those parts, and each one under ``not_running`` as Save lists them. A
push that was not applied or was refused answers a failure whose sentence is
its error. The answer always fits the cloud's message limit: the rollback copy
is checked before anything changes, and what is said about the parts gives way
before the copy does.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from openavc.api.error_messages import describe_not_running
from openavc.cloud.agent import _now_iso
from openavc.cloud.command_handler import CommandHandler
from openavc.cloud.protocol import (
    ANSWER_RESULT_MAX_BYTES,
    MAX_EMBED_BYTES,
    MAX_MESSAGE_BYTES,
    MESSAGE_SIZE_MARGIN,
)
from openavc.core.engine import Engine
from openavc.core.project_changes import ApplyOutcome
from openavc.core.project_loader import ProjectConfig, save_project
from openavc.core.project_migration import CURRENT_VERSION
from openavc.core.project_reconcile import FailedPart

APPLIED = "Applied. The new project is running."


def _project_dict(**extra) -> dict[str, Any]:
    return {"openavc_version": CURRENT_VERSION, "project": {"id": "hall", "name": "Hall"}, **extra}


def _pushed(**extra) -> dict[str, Any]:
    return {"openavc_version": CURRENT_VERSION, "project": {"id": "pushed", "name": "Pushed"}, **extra}


@pytest.fixture
def engine(tmp_path) -> Engine:
    eng = Engine(str(tmp_path / "project.avc"))
    eng.project = ProjectConfig(**_project_dict())
    save_project(eng.project_path, eng.project)
    eng.broadcast_ws = AsyncMock()
    return eng


class _Agent:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_message(self, msg_type, payload):
        self.sent.append(payload)
        return True


async def _push(engine: Engine, project_json: dict[str, Any], apply_fn=None) -> dict[str, Any]:
    agent = _Agent()
    handler = CommandHandler(
        agent, engine.devices, engine.events,
        apply_fn=apply_fn or engine.replace_project, read_fn=engine.read_saved_project,
        project_path=str(engine.project_path),
    )
    await handler._handle_config_push(
        {"project_json": project_json, "mode": "full_replace"}, "req-1", "tech@x.com",
    )
    return agent.sent[-1]


def _applied_with(*parts: FailedPart):
    """An apply that takes the push and answers these parts not running."""
    async def apply(project, *, keep, **_kwargs):
        keep.before()  # the rollback copy, taken as the push has its turn
        return ApplyOutcome("r-1", failed=parts)
    return apply


def _on_the_wire(payload: dict[str, Any]) -> bool:
    """Whether the agent's own send would take it (``CloudAgent._send_signed``)."""
    msg = {"type": "command_result", "ts": _now_iso(), "payload": payload}
    return len(json.dumps(msg)) + MESSAGE_SIZE_MARGIN <= MAX_MESSAGE_BYTES


# --- Applied ------------------------------------------------------------------


async def test_an_applied_push_with_every_part_running_says_so(engine):
    answer = await _push(engine, _pushed())

    assert answer["success"] is True, answer
    assert answer["sentence"] == APPLIED
    assert answer["error"] is None
    assert "code" not in answer
    assert set(answer["result"]) == {"previous_project_json"}
    assert answer["result"]["previous_project_json"]["project"]["name"] == "Hall"


async def test_an_applied_push_names_the_device_whose_driver_is_not_installed(engine):
    """Through the running system: the push is taken in, and the one part
    it could not start is named, as Save names it."""
    answer = await _push(engine, _pushed(
        devices=[{"id": "proj", "driver": "acme_not_installed", "name": "Proj", "config": {}}],
        connections={"proj": {"host": "192.0.2.5", "port": 23}},
    ))
    try:
        assert answer["success"] is True, answer
        assert answer["code"] == "applied_in_part"
        assert answer["sentence"] == (
            "Applied, but 1 part of the new project is not running. "
            "Device 'proj': Driver 'acme_not_installed' is not installed."
        )
        assert answer["result"]["not_running"] == [{
            "kind": "device", "id": "proj", "reason": "orphaned",
            "detail": "Driver 'acme_not_installed' is not installed",
        }]
        assert answer["result"]["previous_project_json"]["project"]["name"] == "Hall"
        assert engine.project.project.name == "Pushed"
    finally:
        await engine.devices.remove_device("proj")


async def test_an_applied_push_names_the_first_parts_and_counts_the_rest(engine):
    parts = tuple(
        FailedPart("device", f"d{i}", "orphaned", f"Driver 'acme_{i}' is not installed")
        for i in range(4)
    ) + (FailedPart("plugin", "acme_lights", "missing", "Plugin 'acme_lights' is not installed."),)

    answer = await _push(engine, _pushed(), apply_fn=_applied_with(*parts))

    assert answer["success"] is True
    assert answer["code"] == "applied_in_part"
    assert answer["sentence"] == (
        "Applied, but 5 parts of the new project are not running. "
        "Device 'd0': Driver 'acme_0' is not installed. "
        "Device 'd1': Driver 'acme_1' is not installed. "
        "Device 'd2': Driver 'acme_2' is not installed. "
        "Open this system's Programmer to see the other 2."
    )
    assert answer["result"]["not_running"] == describe_not_running(parts)


async def test_a_rollback_copy_past_the_result_bound_still_goes_back_whole(engine):
    """The result bound is for what a request produced; the copy a push
    sends back is filed by the cloud on its own, and is never left out."""
    big = _project_dict(padding="x" * (ANSWER_RESULT_MAX_BYTES * 2))
    engine.project_path.write_text(json.dumps(big), encoding="utf-8")

    answer = await _push(engine, _pushed())

    assert answer["success"] is True, answer
    assert answer["result"]["previous_project_json"] == big


async def test_an_applied_push_always_fits_the_message_limit_and_keeps_its_copy(engine):
    """The largest copy a push accepts, and more parts not running than any
    answer could list: the list gives way, then the names, never the copy."""
    from openavc.cloud.answer import PUSH_ANSWER_ROOM

    base = len(json.dumps(_project_dict(padding="")))
    largest = _project_dict(padding="x" * (MAX_EMBED_BYTES - PUSH_ANSWER_ROOM - base))
    assert len(json.dumps(largest)) == MAX_EMBED_BYTES - PUSH_ANSWER_ROOM
    engine.project_path.write_text(json.dumps(largest), encoding="utf-8")
    parts = tuple(
        FailedPart("device", f"device_{i:03}", "orphaned", "Driver 'acme_" + "y" * 2000 + "' is not installed")
        for i in range(300)
    )

    answer = await _push(engine, _pushed(), apply_fn=_applied_with(*parts))

    assert _on_the_wire(answer)
    assert answer["success"] is True
    assert answer["code"] == "applied_in_part"
    assert answer["result"]["previous_project_json"] == largest
    assert "not_running" not in answer["result"]
    assert answer["sentence"] == (
        "Applied, but 300 parts of the new project are not running. "
        "Open this system's Programmer to see each one."
    )


async def test_a_rollback_copy_too_large_to_answer_with_is_refused_before_anything_changes(engine):
    """A copy just under the embed limit leaves no room for the answer around
    it: applied, its answer would be dropped on the way out and the cloud
    left with neither the answer nor the copy. Refused first instead."""
    base = len(json.dumps(_project_dict(padding="")))
    near = _project_dict(padding="x" * (MAX_EMBED_BYTES - 100 - base))
    engine.project_path.write_text(json.dumps(near), encoding="utf-8")
    before = engine.project_path.read_bytes()

    answer = await _push(engine, _pushed())

    assert answer["success"] is False
    assert answer["sentence"] == answer["error"] == (
        "Not applied: the project this system runs now is too large to send back to "
        "the cloud for a rollback. Make this change in this system's Programmer instead. "
        "The previous project is still running."
    )
    assert engine.project_path.read_bytes() == before
    assert engine.project.project.name == "Hall"


async def test_a_push_whose_parts_cannot_be_described_still_answers_applied(engine):
    """Nothing said about the parts may turn an applied push into a failure:
    the cloud would count it failed and have no copy to roll back to."""
    parts = (FailedPart("device", "proj", "orphaned", "Driver 'acme_x' is not installed"),)

    def broken(_failed):
        raise RuntimeError("describer fault")

    with patch("openavc.api.error_messages.describe_not_running", broken):
        answer = await _push(engine, _pushed(), apply_fn=_applied_with(*parts))

    assert answer["success"] is True, answer
    assert answer["sentence"] == APPLIED
    assert answer["result"]["previous_project_json"]["project"]["name"] == "Hall"


# --- Not applied and refused ---------------------------------------------------


async def test_a_push_the_system_could_not_take_answers_its_sentence_as_the_error(engine):
    async def fails(*_a, **_k):
        from openavc.core.project_changes import ProjectNotAppliedError
        raise ProjectNotAppliedError(RuntimeError("acme inner 4412"))

    answer = await _push(engine, _pushed(), apply_fn=fails)

    assert answer["success"] is False
    assert answer["sentence"] == answer["error"]
    assert answer["sentence"].startswith("Not applied: ")
    assert answer["sentence"].endswith(" The previous project is still running.")
    assert "4412" not in json.dumps(answer)


async def test_a_refused_push_answers_its_sentence_as_the_error(engine):
    body = _pushed()
    del body["openavc_version"]

    answer = await _push(engine, body)

    assert answer["success"] is False
    assert answer["sentence"] == answer["error"]
    assert answer["sentence"].startswith("Not applied: the project has no openavc_version")


async def test_a_push_with_no_project_answers_its_sentence_as_the_error(engine):
    answer = await _push(engine, {})

    assert answer["success"] is False
    assert answer["sentence"] == answer["error"] == (
        "Not applied: the push carried no project. The previous project is still running."
    )


async def test_a_system_with_nothing_to_apply_a_push_with_answers_in_words(engine):
    agent = _Agent()
    handler = CommandHandler(agent, engine.devices, engine.events)

    await handler._handle_config_push(
        {"project_json": _pushed(), "mode": "full_replace"}, "req-1", "tech@x.com",
    )

    answer = agent.sent[-1]
    assert answer["success"] is False
    assert answer["sentence"] == answer["error"] == (
        "Not applied: this system cannot take a pushed project. "
        "The previous project is still running."
    )


async def test_what_an_applied_push_says_of_its_parts_leaves_as_the_cloud_may_carry_it(engine):
    """A part's sentence can quote what its driver or script raised, and the
    cloud keeps the answer: every secret this system knows is masked in it,
    as the relay masks the device card's same sentence."""
    from openavc.utils.log_redaction import get_secret_registry

    secret = "Hunter2-Acme-Push"
    registry = get_secret_registry()
    registry.add_runtime_secret("acme_push_dev", secret)
    parts = (
        FailedPart("device", "proj", "driver_failed",
                   f"The driver 'acme_x' could not set up this device (RuntimeError: login {secret} refused)."),
        FailedPart("script", "s_boom", "load_failed", f"rtsp://admin:{secret}@192.0.2.9/stream refused"),
    )
    try:
        answer = await _push(engine, _pushed(), apply_fn=_applied_with(*parts))
    finally:
        registry.forget("acme_push_dev")

    assert answer["success"] is True
    assert answer["code"] == "applied_in_part"
    assert secret not in json.dumps(answer)
    assert "Device 'proj': The driver 'acme_x' could not set up this device" in answer["sentence"]
    assert [part["id"] for part in answer["result"]["not_running"]] == ["proj", "s_boom"]
