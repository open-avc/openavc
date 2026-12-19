"""Regression tests for PUT /api/project optimistic concurrency.

The revision compare and the save+reload must be atomic. Checked at the
route (outside the engine's reload lock), two concurrent PUTs carrying the
same If-Match can both pass the compare — both save, and the first
writer's edit is silently overwritten despite the 409 contract that exists
to prevent exactly that.
"""

import asyncio
import json

import pytest
from httpx import ASGITransport, AsyncClient

from openavc.api import rest, ws
from openavc.core.engine import Engine
from openavc.main import app

from tests.helpers import SYSTEM_URL

# A body always carries its format version: the route refuses one without it,
# because the migration chain would treat the body as the oldest format and
# destructively re-migrate it (see test at the bottom).
BODY = {"openavc_version": "0.8.0", "project": {"id": "t", "name": "Test"}}


@pytest.fixture
def engine(tmp_path):
    eng = Engine(str(tmp_path / "t.avc"))
    rest.set_engine(eng)
    ws.set_engine(eng)
    yield eng
    rest.set_engine(None)
    ws.set_engine(None)


def _client() -> AsyncClient:
    transport = ASGITransport(app=app, client=("127.0.0.1", 50000))
    return AsyncClient(transport=transport, base_url=SYSTEM_URL)


def _stub_persistence(engine, monkeypatch, save_delay: float = 0.0):
    """Replace disk save + subsystem reconcile with counters.

    The revision compare-and-bump itself stays REAL — it runs in
    apply_project under the reload lock, which is exactly the contract
    these tests pin.
    """
    saves = []

    async def fake_save(path, project):
        saves.append(project)
        if save_delay:
            # Hold the save window open so concurrent PUTs genuinely overlap.
            await asyncio.sleep(save_delay)

    monkeypatch.setattr("openavc.core.project_changes.save_project_async", fake_save)

    async def fake_reconcile(run):
        pass

    monkeypatch.setattr(engine, "_reconcile", fake_reconcile)
    return saves


@pytest.mark.asyncio
async def test_put_project_stale_if_match_rejected(engine, monkeypatch):
    saves = _stub_persistence(engine, monkeypatch)
    current = engine._project_revision

    async with _client() as c:
        resp = await c.put(
            "/api/project", json=BODY, headers={"If-Match": '"not-the-one"'}
        )

    assert resp.status_code == 409
    assert saves == []
    assert engine._project_revision == current


@pytest.mark.asyncio
async def test_put_project_match_saves_and_returns_new_etag(engine, monkeypatch):
    saves = _stub_persistence(engine, monkeypatch)
    current = engine._project_revision

    async with _client() as c:
        resp = await c.put(
            "/api/project", json=BODY, headers={"If-Match": f'"{current}"'}
        )

    assert resp.status_code == 200
    assert len(saves) == 1
    # A new token, and the one the engine now holds — the ETag is opaque, so
    # what matters is that it moved and that the server agrees with it.
    assert resp.headers["etag"] == f'"{engine._project_revision}"'
    assert engine._project_revision != current


@pytest.mark.asyncio
async def test_put_project_concurrent_same_revision_one_loses(engine, monkeypatch):
    saves = _stub_persistence(engine, monkeypatch, save_delay=0.05)
    current = engine._project_revision

    async with _client() as c:
        r1, r2 = await asyncio.gather(
            c.put("/api/project", json=BODY, headers={"If-Match": f'"{current}"'}),
            c.put("/api/project", json=BODY, headers={"If-Match": f'"{current}"'}),
        )

    # One writer wins, the other must get 409 — not a silent overwrite.
    assert sorted([r1.status_code, r2.status_code]) == [200, 409]
    assert len(saves) == 1
    assert engine._project_revision != current


@pytest.mark.asyncio
async def test_put_project_legacy_revision_body_field_refused(engine, monkeypatch):
    """The removed `_revision` body field is refused, never quietly dropped.

    It used to be an alternative to If-Match. Ignoring it would be the worst
    outcome: the caller thinks it is protected from a concurrent save and
    isn't, which is the silent lost update the 409 contract exists to stop.
    Letting it through would be almost as bad — the project model allows
    extra fields, so it would be persisted into the saved project.
    """
    saves = _stub_persistence(engine, monkeypatch)
    current = engine._project_revision

    async with _client() as c:
        resp = await c.put("/api/project", json={**BODY, "_revision": 5})

    assert resp.status_code == 400
    assert "If-Match" in resp.json()["detail"]
    assert saves == []
    assert engine._project_revision == current


@pytest.mark.asyncio
async def test_put_project_legacy_revision_refused_even_alongside_if_match(
    engine, monkeypatch
):
    """A correct If-Match does not excuse the dead field.

    Accepting the header and silently swallowing the body field would let it
    ride along into the saved project via the model's extra="allow".
    """
    saves = _stub_persistence(engine, monkeypatch)
    current = engine._project_revision

    async with _client() as c:
        resp = await c.put(
            "/api/project",
            json={**BODY, "_revision": 5},
            headers={"If-Match": f'"{current}"'},
        )

    assert resp.status_code == 400
    assert saves == []
    assert engine._project_revision == current


@pytest.mark.asyncio
async def test_put_project_without_a_version_is_refused(engine, monkeypatch):
    """No version field, no save.

    The migration chain keys on `openavc_version` and assumes the OLDEST
    format when it is absent -- which runs the whole chain over a
    current-format body, collapses every placement to the 1x1 grid cell,
    re-divides every rem value by 14, and stamps the wreckage current. Every
    legitimate producer includes the field, so absence is refused rather
    than guessed at.
    """
    saves = _stub_persistence(engine, monkeypatch)
    current = engine._project_revision
    body = {k: v for k, v in BODY.items() if k != "openavc_version"}

    async with _client() as c:
        resp = await c.put(
            "/api/project", json=body, headers={"If-Match": f'"{current}"'}
        )

    assert resp.status_code == 422
    assert "openavc_version" in resp.json()["detail"]
    assert saves == []
    assert engine._project_revision == current


# ── a restart must not revalidate a stale tab's ETag ─────────────────


async def _nothing(*_a, **_k):
    return None


async def _started(path: str, monkeypatch) -> Engine:
    """An engine through a real start (no network services, no update
    checks): the start is what settles the revision a restart runs on."""
    from openavc.updater.manager import UpdateManager

    monkeypatch.setattr(UpdateManager, "start_auto_check", _nothing)
    monkeypatch.setattr(UpdateManager, "stop_auto_check", _nothing)
    for name in ("_start_isc", "_start_mdns_advertiser", "_start_cloud_agent"):
        monkeypatch.setattr(Engine, name, _nothing)
    engine = Engine(path)
    await engine.start()
    rest.set_engine(engine)
    ws.set_engine(engine)
    return engine


async def _stopped(engine: Engine) -> None:
    rest.set_engine(None)
    ws.set_engine(None)
    await engine.stop()


@pytest.mark.asyncio
async def test_a_restart_reissues_only_the_etag_the_file_still_holds(tmp_path, monkeypatch):
    """A Builder tab left open overnight holds the ETag it last saw. The box
    restarts for an update, and that tab's next autosave must be refused
    when anything was saved after the tab loaded: accepted, it would save
    over everything anyone did since.

    Measured shape (before the revision had a run id): the stale PUT
    correctly 409'd before the restart and returned 200 "saved" after it,
    with the newer edit gone and nothing in the log calling it a conflict.

    The ETag of the project as the file still holds it is the one taken back:
    nothing was saved after it, so a tab holding it overwrites nothing, and
    an edit the Programmer kept across the restart is saved.
    """
    path = tmp_path / "t.avc"
    path.write_text(json.dumps(BODY), encoding="utf-8")
    first = await _started(str(path), monkeypatch)
    try:
        handed_out = [str(first._project_revision)]
        async with _client() as c:
            for name in ("Test A", "Test B"):
                body = {**BODY, "project": {**BODY["project"], "name": name}}
                resp = await c.put("/api/project", json=body)
                assert resp.status_code == 200
                handed_out.append(resp.headers["etag"].strip('"'))
        # Guard the guard: three distinct values, so the loop below is not
        # trivially satisfied by an engine that hands out one ETag forever.
        assert len(set(handed_out)) == 3
    finally:
        await _stopped(first)

    # The box restarts. Every ETag from before the last save is now stale.
    second = await _started(str(path), monkeypatch)
    try:
        *stale, last = handed_out
        async with _client() as c:
            for token in stale:
                resp = await c.put("/api/project", json=BODY, headers={"If-Match": f'"{token}"'})
                assert resp.status_code == 409, (
                    f"ETag {token!r} from the previous run was accepted after a "
                    f"restart — a stale tab just overwrote every edit since"
                )
                assert "restarted" in resp.json()["detail"]
            assert second.project.project.name == "Test B"
            resp = await c.put("/api/project", json=BODY, headers={"If-Match": f'"{last}"'})
            assert resp.status_code == 200, resp.text
        assert second.project.project.name == "Test"
    finally:
        await _stopped(second)


@pytest.mark.asyncio
async def test_the_409_says_which_conflict_it_was(tmp_path, monkeypatch):
    """A restart and a competing writer both produce a 409, and the two want
    different sentences: after a restart nobody else touched anything, and
    naming a colleague who was never there is what makes the message useless.
    The server is the only side that can tell them apart."""
    path = str(tmp_path / "t.avc")
    eng = Engine(path)
    rest.set_engine(eng)
    ws.set_engine(eng)
    try:
        _stub_persistence(eng, monkeypatch)
        async with _client() as c:
            # Nothing saved this run: a token that does not match is from
            # before the restart.
            resp = await c.put(
                "/api/project", json=BODY, headers={"If-Match": '"from-last-run-3"'}
            )
            assert resp.status_code == 409
            assert "restarted" in resp.json()["detail"]

            # One save lands, and now a stale token really can mean somebody
            # else got there first.
            ok = await c.put("/api/project", json=BODY)
            assert ok.status_code == 200
            resp = await c.put(
                "/api/project", json=BODY, headers={"If-Match": '"from-last-run-3"'}
            )
            assert resp.status_code == 409
            assert "another session" in resp.json()["detail"]
    finally:
        rest.set_engine(None)
        ws.set_engine(None)


@pytest.mark.asyncio
async def test_the_409_names_the_revision_saved_now(engine, monkeypatch):
    """A refused save is answered with the revision the project holds now, so
    the Programmer's "save mine over it" can send the same edit again naming
    that revision, and it lands without a reload throwing the edit away."""
    _stub_persistence(engine, monkeypatch)
    async with _client() as c:
        ok = await c.put("/api/project", json=BODY)
        assert ok.status_code == 200
        current = engine._project_revision

        resp = await c.put("/api/project", json=BODY, headers={"If-Match": '"not-the-one"'})
        assert resp.status_code == 409
        assert resp.json()["code"] == "conflict"
        assert resp.json()["revision"] == current

        again = await c.put("/api/project", json=BODY, headers={"If-Match": f'"{resp.json()["revision"]}"'})
        assert again.status_code == 200, again.text


@pytest.mark.asyncio
async def test_a_restart_409_names_the_revision_saved_now(tmp_path, monkeypatch):
    """The restart refusal (nothing saved this run) names the revision too."""
    eng = Engine(str(tmp_path / "t.avc"))
    rest.set_engine(eng)
    ws.set_engine(eng)
    try:
        _stub_persistence(eng, monkeypatch)
        async with _client() as c:
            resp = await c.put("/api/project", json=BODY, headers={"If-Match": '"from-last-run-3"'})
            assert resp.status_code == 409
            assert "restarted" in resp.json()["detail"]
            assert resp.json()["revision"] == eng._project_revision
    finally:
        rest.set_engine(None)
        ws.set_engine(None)
