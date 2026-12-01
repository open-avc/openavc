"""Regression guard for the plugin enable/config clobber bug.

Every server-side project persist must advance the project revision — whether
it goes through ``apply_project`` (plugin enable/disable, uninstall) or the
bookkeeping persist (``_save_plugin_config``, e.g. the Video Streams editor).
Otherwise an open editor's cached ETag still matches the server, so its next
full-project ``PUT /api/project`` silently overwrites the change — which is
how enabling the Video Panel plugin (and picking a stream) kept getting wiped
by the UI Builder's autosave.
"""

import pytest

from openavc.core.engine import Engine
from openavc.core.project_loader import PluginConfig, ProjectConfig, ProjectMeta


def _engine(tmp_path, monkeypatch):
    # Don't touch disk; we only care about the in-memory revision counter.
    monkeypatch.setattr("openavc.core.project_loader.save_project", lambda *a, **k: None)
    engine = Engine(str(tmp_path / "t.avc"))
    engine.project = ProjectConfig(
        project=ProjectMeta(id="t", name="Test"),
        devices=[],
        connections={},
        plugins={"video_panel": PluginConfig(enabled=True, config={})},
    )
    return engine


@pytest.mark.asyncio
async def test_save_plugin_config_persists_and_bumps_revision(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    before = engine._project_revision

    await engine._save_plugin_config(
        "video_panel", {"streams": [{"stream_id": "cam1"}]}
    )

    # Config persisted to the project...
    assert engine.project.plugins["video_panel"].config == {
        "streams": [{"stream_id": "cam1"}]
    }
    # ...and the revision advanced, so a stale editor PUT will 409 rather than
    # clobber this change.
    assert engine._project_revision != before


@pytest.mark.asyncio
async def test_save_plugin_config_unknown_plugin_does_not_bump(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    before = engine._project_revision

    await engine._save_plugin_config("not_installed", {"x": 1})

    # No matching plugin entry -> nothing saved -> revision unchanged.
    assert engine._project_revision == before


@pytest.mark.asyncio
async def test_save_plugin_config_reverts_on_save_failure(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    engine = _engine(tmp_path, monkeypatch)
    engine.project.plugins["video_panel"].config = {"keep": 1}
    before = engine._project_revision

    # Persisting fails (e.g. disk full). The in-memory config must revert so it
    # matches disk and doesn't poison the next save of anything.
    def _boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr("openavc.core.project_loader.save_project", _boom)
    engine.broadcast_ws = AsyncMock()

    with pytest.raises(OSError):
        await engine._save_plugin_config("video_panel", {"keep": 2})

    # Reverted to the last-good config; revision not bumped.
    assert engine.project.plugins["video_panel"].config == {"keep": 1}
    assert engine._project_revision == before
    engine.broadcast_ws.assert_awaited_once()


class _StubLoader:
    """Minimal plugin_loader stand-in for the uninstall endpoint (the seam's
    plugin reconcile also consults it)."""

    def is_running(self, plugin_id):
        return False

    async def stop_plugin(self, plugin_id, reason):
        return False

    def get_known_plugin_ids(self):
        return set()


@pytest.mark.asyncio
async def test_uninstall_endpoint_removes_plugin_and_bumps_revision(tmp_path, monkeypatch):
    """Uninstalling must bump the revision after scrubbing the plugin from the
    project. Otherwise a stale editor PUT /api/project (still holding the entry)
    is accepted and silently restores the plugin and its streams -- which is what
    left the Video Panel stream configured after an uninstall.
    """
    from openavc.api import plugins as plugins_api
    from openavc.core import plugin_installer

    # The endpoint persists via save_project_async -> to_thread(save_project);
    # patch the underlying sync save so nothing hits disk.
    monkeypatch.setattr("openavc.core.project_loader.save_project", lambda *a, **k: None)

    # Stand in for the installer's file removal (skip real files / enabled-guard).
    async def _fake_uninstall(plugin_id, project_plugins, *, remove_data=False):
        return {"status": "uninstalled", "plugin_id": plugin_id, "data_removed": remove_data}

    monkeypatch.setattr(plugin_installer, "uninstall_plugin", _fake_uninstall)
    # The door asks the installer's rule before it stops the plugin.
    monkeypatch.setattr(plugin_installer, "uninstall_refusal", lambda plugin_id, project_plugins: None)

    engine = _engine(tmp_path, monkeypatch)
    engine.plugin_loader = _StubLoader()
    engine.project.plugins["video_panel"] = PluginConfig(
        enabled=False, config={"streams": [{"stream_id": "cam1"}]}
    )
    before = engine._project_revision
    plugins_api.set_engine(engine)

    result = await plugins_api.uninstall_plugin_endpoint("video_panel")

    assert result["status"] == "uninstalled"
    # Entry scrubbed from the project...
    assert "video_panel" not in engine.project.plugins
    # ...and the revision advanced, so a stale editor PUT 409s rather than
    # restoring video_panel and its streams.
    assert engine._project_revision != before
