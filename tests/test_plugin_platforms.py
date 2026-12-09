"""The sentence for a plugin that does not run on this system
(core/plugin_platforms.py), for every way a ``platforms`` list can leave a
system out."""

import pytest

from openavc.core import plugin_loader
from openavc.core.plugin_declarations import PLATFORM_IDS
from openavc.core.plugin_platforms import SYSTEMS, not_for_this_system


def test_every_platform_id_has_a_system():
    assert set(SYSTEMS) == set(PLATFORM_IDS)


@pytest.mark.parametrize(
    ("platforms", "here"),
    [
        (["all"], "mac_arm64"),
        (["win_x64", "mac_arm64"], "mac_arm64"),
        (None, "linux_arm64"),
        # An id a later release knows is no reason to refuse it here.
        (["linux_x64", "unknown_future_id"], "linux_x64"),
    ],
)
def test_a_plugin_that_runs_here_has_no_sentence(platforms, here):
    assert not_for_this_system(platforms, here) is None


@pytest.mark.parametrize(
    ("platforms", "here", "said"),
    [
        (
            ["win_x64", "linux_x64", "linux_arm64"], "mac_arm64",
            "Runs on Windows and Linux; this system is macOS",
        ),
        (
            ["win_x64", "linux_x64"], "linux_arm64",
            "Runs on Windows and Linux (x64); this system is Linux (ARM64)",
        ),
        (
            ["mac_arm64"], "mac_x64",
            "Runs on macOS (Apple silicon); this system is macOS (Intel)",
        ),
        (
            ["linux_x64", "linux_arm64", "mac_arm64", "mac_x64"], "win_x64",
            "Runs on Linux and macOS; this system is Windows",
        ),
        (
            ["win_x64", "linux_arm64", "mac_x64"], "linux_x64",
            "Runs on Windows, Linux (ARM64) and macOS (Intel); this system is Linux (x64)",
        ),
        (["win_x64"], "unknown", "Runs on Windows; this system is none of these"),
        ([], "mac_arm64", "Does not run on macOS"),
        (["beos"], "unknown", "Does not run on this system"),
        ("win_x64", "linux_x64", "Does not run on Linux"),
    ],
)
def test_a_plugin_for_another_system_says_which(platforms, here, said):
    assert not_for_this_system(platforms, here) == said


def test_this_system_is_read_when_not_given(monkeypatch):
    monkeypatch.setattr(plugin_loader, "get_platform_id", lambda: "mac_arm64")

    assert not_for_this_system(["win_x64"]) == "Runs on Windows; this system is macOS"
