"""The trial build of the Windows installer runs what the release runs.

windows-installer-trial.yml builds and signs the installer without publishing
anything, so a change to the installer or to how it is signed can be tried on a
real PC before a release carries it. That only tells the truth about the
release while both run the same steps on the same Python and Node. So the
trial's Windows job is held equal to release.yml's, step for step. A step
either one adds has to be added to both.
"""

from __future__ import annotations

from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


RELEASE = _workflow("release.yml")
TRIAL = _workflow("windows-installer-trial.yml")


def _label(step: dict) -> str:
    return step.get("name", step.get("uses"))


def test_the_trial_runs_the_release_steps():
    release, trial = RELEASE["jobs"]["windows"]["steps"], TRIAL["jobs"]["windows"]["steps"]
    assert [_label(s) for s in trial] == [_label(s) for s in release]
    for ours, theirs in zip(trial, release):
        assert ours == theirs, f"the trial's '{_label(ours)}' step differs from release.yml's"


def test_the_trial_builds_on_the_release_runner_and_versions():
    assert TRIAL["jobs"]["windows"]["runs-on"] == RELEASE["jobs"]["windows"]["runs-on"]
    assert TRIAL["env"] == RELEASE["env"]


def test_the_trial_signs_when_the_release_signs():
    release, trial = RELEASE["jobs"]["windows"]["env"], TRIAL["jobs"]["windows"]["env"]
    assert trial["SIGNING_ENABLED"] == release["SIGNING_ENABLED"]
    assert set(trial) == set(release)


def test_the_trial_publishes_nothing():
    # PyYAML reads the key `on` as True.
    assert set(TRIAL[True]) == {"workflow_dispatch"}
    assert TRIAL["permissions"] == {"contents": "read"}
    assert set(TRIAL["jobs"]) == {"version", "windows"}
