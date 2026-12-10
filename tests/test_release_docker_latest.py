"""The Docker image's ``latest`` moves only once the GitHub Release exists.

The release workflow's build jobs run side by side, and the job that creates
the GitHub Release needs every one of them. An image pushed as ``latest`` by
its own build job would reach every ``docker compose pull`` even when another
build failed and no release, notes or installers exist for that version. So
the docker job pushes the version's tag only, and the release job points
``latest`` at that image after it has created the release, for a stable
release only.
"""

from __future__ import annotations

from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml"
JOBS = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
STABLE_ONLY = "needs.version.outputs.prerelease == 'false'"


def _names(job: dict) -> list[str]:
    return [step.get("name", step.get("uses", "")) for step in job["steps"]]


def _moves_latest(step: dict) -> bool:
    return ":latest" in str(step.get("run", "")) or ":latest" in str(step.get("with", ""))


def test_no_job_but_the_release_job_tags_latest():
    for name, job in JOBS.items():
        if name == "release":
            continue
        assert not [step for step in job.get("steps", []) if _moves_latest(step)], (
            f"the {name} job tags an image latest; only the release job may, after the release exists"
        )


def test_the_release_job_moves_latest_after_it_creates_the_release():
    job = JOBS["release"]
    steps = job["steps"]
    moves = [i for i, step in enumerate(steps) if _moves_latest(step)]
    assert moves, "the release job never moves latest"
    created = _names(job).index("Create GitHub Release")
    assert all(i > created for i in moves)
    for i in moves:
        assert STABLE_ONLY in steps[i]["if"]
        assert "imagetools create" in steps[i]["run"]


def test_the_release_job_can_move_it():
    job = JOBS["release"]
    assert "docker" in job["needs"]
    assert job["permissions"]["packages"] == "write"
    logins = [step for step in job["steps"] if "docker/login-action" in str(step.get("uses", ""))]
    assert any(step["with"].get("registry") == "ghcr.io" for step in logins)
    assert all(STABLE_ONLY in step["if"] for step in logins)


def test_latest_moves_last_and_whenever_the_release_was_created():
    """A registry that refuses must not skip the Pi image, the site or the
    announcement, and one of those failing must not leave :latest behind."""
    job = JOBS["release"]
    steps = job["steps"]
    names = _names(job)
    docker = [i for i, step in enumerate(steps)
              if _moves_latest(step) or "docker/login-action" in str(step.get("uses", ""))
              or "docker/setup-buildx-action" in str(step.get("uses", ""))]
    others = [names.index(name) for name in
              ("Trigger Pi image build", "Trigger marketing site rebuild", "Notify Discord")]
    assert min(docker) > max(others)
    assert steps[names.index("Create GitHub Release")]["id"] == "create_release"
    for i in docker:
        assert "!cancelled()" in steps[i]["if"]
        assert "steps.create_release.outcome == 'success'" in steps[i]["if"]
