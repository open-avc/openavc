"""Observe credential revocation through real writers, Settings and sockets."""
import asyncio
import base64
import copy
import json
from types import SimpleNamespace

from fastapi import APIRouter, FastAPI, Request
import pytest

from openavc import restart
from openavc.api import auth, session_tokens, ws
from openavc.api._engine import set_engine
from openavc.api.host_policy import (
    HostPolicyMiddleware, ProgrammerRoute, configure_policy,
    request_admission, synchronous_response_commit,
)
from openavc.api.routes import auth as auth_routes, scripts, system
from openavc.core.engine import Engine
from openavc.core.host_policy import HostPolicy, HostPolicyDenied, PolicySnapshot
from openavc.core.project_loader import ProjectConfig


class Product(HostPolicy):
    current = PolicySnapshot(1, True, True)

    def snapshot(self):
        return self.current


@pytest.fixture
def rig(tmp_path, isolated_auth_config, monkeypatch):
    cfg = isolated_auth_config
    monkeypatch.setattr(cfg, '_data', copy.deepcopy(cfg._data))
    monkeypatch.setattr(cfg, '_file_data', copy.deepcopy(cfg._file_data))
    cfg.set('auth', 'programmer_username', 'engineer')
    cfg.set('auth', 'programmer_password', 'disposable-password')
    cfg.set('auth', 'api_key', '')
    clock = [1000.0]
    monkeypatch.setattr(session_tokens, 'time', SimpleNamespace(time=lambda: clock[0]))
    store = session_tokens.SessionTokenStore(ttl=10)
    monkeypatch.setattr(session_tokens, 'store', store)
    engine = Engine(str(tmp_path / 'project.avc'))
    engine.project = ProjectConfig.model_validate({
        'project': {'id': 'example', 'name': 'Example'},
        'scripts': [{'id': 'example', 'file': 'example.py'}],
    })
    set_engine(engine)
    script = tmp_path / 'scripts/example.py'
    script.parent.mkdir()
    script.write_text('original = True\n')
    app, host = FastAPI(), Product()
    configure_policy(app, host)
    app.add_middleware(HostPolicyMiddleware)
    for router in (scripts.router, system.router, auth_routes.open_router):
        app.include_router(router, prefix='/api')
    app.include_router(ws.router)
    token, _ = store.issue(auth.credential_fingerprint())
    return SimpleNamespace(app=app, host=host, cfg=cfg, engine=engine,
                           script=script, token=token, clock=clock, store=store)


def scope(path, token='', method='GET', socket=False, headers=()):
    path, _, query = path.partition('?')
    supplied = list(headers)
    if token:
        supplied.append((b'authorization', ('Bearer ' + token).encode()))
    return {'type': 'websocket' if socket else 'http',
            'asgi': {'version': '3.0', 'spec_version': '2.4'}, 'method': method,
            'path': path, 'raw_path': path.encode(), 'root_path': '',
            'query_string': query.encode(), 'scheme': 'ws' if socket else 'http',
            'server': ('test', 80), 'client': ('192.0.2.1', 1234),
            'http_version': '1.1', 'subprotocols': [], 'headers': supplied}


async def http(rig, path, *, token=None, method='GET', body=None, before_body=None, headers=()):
    sent = []
    request = scope(path, rig.token if token is None else token, method, headers=headers)
    if body is not None:
        request['headers'].append((b'content-type', b'application/json'))
    async def receive():
        if before_body:
            await before_body()
        return {'type': 'http.request', 'body': json.dumps(body).encode(), 'more_body': False}
    async def send(message):
        sent.append(message)
    await asyncio.wait_for(rig.app(request, receive, send), 2)
    return sent[0]['status'], json.loads(b''.join(m.get('body', b'') for m in sent))


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['logout', 'expiry', 'password', 'key'])
async def test_revoked_upload_does_not_write_or_inherit_another_grant(rig, change):
    headers, token = [], rig.token
    if change == 'key':
        rig.cfg.set('auth', 'api_key', 'first-key')
        token = ''
        headers = [(b'x-api-key', b'first-key'), (b'authorization', b'Basic ' +
                   base64.b64encode(b'engineer:disposable-password'))]
    async def invalidate():
        if change == 'expiry':
            rig.clock[0] += 11
        elif change == 'logout':
            assert (await http(rig, '/api/auth/session', method='DELETE'))[1]['revoked']
        else:
            field = {'programmer_password': 'replacement-password'} if change == 'password' else {'api_key': ''}
            assert (await http(rig, '/api/system/config', method='PATCH', body={'auth': field}))[0] == 200
    result = await http(rig, '/api/scripts/example/source', method='PUT', token=token,
                        body={'source': 'forbidden = True\n'}, before_body=invalidate, headers=headers)
    assert result[0] == 401
    assert result[1]['code'] == 'authentication_required'
    assert rig.script.read_text() == 'original = True\n'


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['logout', 'expiry', 'password'])
async def test_existing_socket_stops_mutating_when_its_grant_ends(rig, change):
    queue, sent = asyncio.Queue(), []
    ready, ack, closed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    await queue.put({'type': 'websocket.connect'})
    async def send(message):
        sent.append(message)
        if message['type'] == 'websocket.close':
            closed.set()
        if message['type'] == 'websocket.send':
            kind = json.loads(message.get('text', '{}')).get('type')
            if kind == 'ui.definition':
                ready.set()
            if kind == 'state.set.ack':
                ack.set()
    task = asyncio.create_task(rig.app(scope('/ws?client=programmer', rig.token, socket=True), queue.get, send))
    try:
        await asyncio.wait_for(ready.wait(), 1)
        await queue.put({'type': 'websocket.receive', 'text': json.dumps({
            'type': 'state.set', 'key': 'var.authority', 'value': 1})})
        await asyncio.wait_for(ack.wait(), 1)
        assert rig.engine.state.get('var.authority') == 1
        if change == 'logout':
            assert (await http(rig, '/api/auth/session', method='DELETE'))[1]['revoked']
        elif change == 'expiry':
            rig.clock[0] += 9
            await asyncio.sleep(.15)  # A watcher must not renew an idle session.
            rig.clock[0] += 2
        else:
            result = await http(rig, '/api/system/config', method='PATCH', body={
                'auth': {'programmer_password': 'replacement-password'}})
            assert result == (200, {'status': 'updated', 'updated_sections': ['auth'], 'restart_pending': []})
            assert auth._check_credentials('engineer', 'replacement-password')
        await asyncio.wait_for(closed.wait(), 1)
        await queue.put({'type': 'websocket.receive', 'text': json.dumps({
            'type': 'state.set', 'key': 'var.authority', 'value': 99})})
        await asyncio.wait_for(task, 1)
        assert rig.engine.state.get('var.authority') == 1
        assert sent[-1]['code'] == 4001
        assert (await http(rig, '/api/scripts/example/source'))[0] == 401
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize('disable', [False, True])
async def test_committed_settings_acknowledgement_preserves_host_revocation(rig, monkeypatch, disable):
    entered, release = asyncio.Event(), asyncio.Event()
    async def reconcile():
        entered.set()
        await release.wait()
    monkeypatch.setattr(rig.engine, 'reconcile_runtime_services', reconcile)
    pending = asyncio.create_task(http(rig, '/api/system/config', method='PATCH', body={
        'auth': {'programmer_password': 'replacement-password'}, 'discovery': {'advertise': rig.cfg.get('discovery', 'advertise')}}))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        assert auth._check_credentials('engineer', 'replacement-password')
        assert (await http(rig, '/api/scripts/example/source'))[0] == 401
        if disable:
            rig.host.current = PolicySnapshot(2, False, True)
            rig.host.refresh()
        release.set()
        result = await asyncio.wait_for(pending, 1)
        assert result[0] == (403 if disable else 200)
        assert not rig.host._commits and not rig.host._admissions
    finally:
        release.set()
        if not pending.done():
            pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize('interaction', ['press', 'change'])
@pytest.mark.parametrize('hold', [0, 10])
@pytest.mark.parametrize('change', ['logout', 'host', 'disconnect'])
async def test_slow_ui_work_drains_with_its_connection(rig, monkeypatch, hold, change, interaction):
    monkeypatch.setattr(ws, 'UI_EVENT_HOLD_SEC', hold)
    # A press is held up to UI_EVENT_HOLD_SEC; a fader's change never is, and
    # a second value waits behind the first. Neither outlives the connection.
    element = 'button' if interaction == 'press' else 'fader'
    rig.engine.project.ui.pages = ProjectConfig.model_validate({
        'project': {'id': 'example', 'name': 'Example'},
        'ui': {'pages': [{'id': 'page', 'name': 'Page', 'elements': [{
            'id': element, 'type': 'button' if interaction == 'press' else 'fader',
            'bindings': {'do': {interaction: [
                {'action': 'state.set', 'key': 'var.late_effect', 'value': 1},
            ]}},
        }]}]},
    }).ui.pages
    entered, cleaning, release_cleanup, ready = (asyncio.Event() for _ in range(4))

    async def subscriber(event, payload):
        if payload.get('value') == 2:
            return  # the fader's waiting value: it would set var.late_effect
        entered.set()
        try:
            await asyncio.Future()
        finally:
            cleaning.set()
            await release_cleanup.wait()

    handler = rig.engine.events.on(f'ui.{interaction}.{element}', subscriber)
    queue = asyncio.Queue()
    await queue.put({'type': 'websocket.connect'})

    async def send(message):
        if message['type'] == 'websocket.send' and json.loads(message.get('text', '{}')).get('type') == 'ui.definition':
            ready.set()

    task = asyncio.create_task(rig.app(scope('/ws?client=programmer', rig.token, socket=True), queue.get, send))
    try:
        await asyncio.wait_for(ready.wait(), 1)
        first = {'type': f'ui.{interaction}', 'element_id': element}
        if interaction == 'change':
            first['value'] = 1
        await queue.put({'type': 'websocket.receive', 'text': json.dumps(first)})
        await asyncio.wait_for(entered.wait(), 1)
        if interaction == 'change':
            await queue.put({'type': 'websocket.receive', 'text': json.dumps({**first, 'value': 2})})
        # hold=0 has returned to receive; hold=10 has not, unless it is a change.
        await asyncio.sleep(.02)
        if change == 'logout':
            assert (await http(rig, '/api/auth/session', method='DELETE'))[1]['revoked']
        elif change == 'host':
            rig.host.current = PolicySnapshot(2, False, True)
            rig.host.refresh()
        else:
            if hold and interaction == 'press':
                # Transport disconnect arrives through receive after the hold.
                task.cancel()
            else:
                await queue.put({'type': 'websocket.disconnect', 'code': 1000})
        await asyncio.wait_for(cleaning.wait(), 1)
        assert rig.host._admissions and not task.done()
        assert rig.engine.state.get('var.late_effect') is None
        release_cleanup.set()
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 1)
        assert not rig.host._admissions
        assert rig.engine.state.get('var.late_effect') is None
        assert not ws._ui_events_running
        assert not ws._ui_changes
    finally:
        release_cleanup.set()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        rig.engine.events.off(handler)


@pytest.mark.asyncio
@pytest.mark.parametrize('fail', [False, True])
async def test_completed_save_only_allows_its_response(rig, fail):
    router = APIRouter(route_class=ProgrammerRoute)
    @router.post('/finish')
    async def finish(request: Request):
        lease = request_admission(request)
        try:
            with synchronous_response_commit(request):
                if fail:
                    raise OSError('injected save failure')
        except OSError:
            assert not lease.response_only
            assert not rig.host._commits
            return {'failed': True}
        with pytest.raises(HostPolicyDenied):
            lease.begin_commit()
        with pytest.raises(asyncio.CancelledError):
            await request.body()
        return {'finished': True}
    rig.app.include_router(router)
    result = await http(rig, '/finish', method='POST')
    assert result == (200, {'failed': True} if fail else {'finished': True})


@pytest.mark.asyncio
async def test_settings_replace_failure_does_not_authorize_a_success_response(rig, monkeypatch):
    from openavc import system_config
    rig.cfg.save()
    previous = rig.cfg.file_path.read_bytes()
    admissions = []
    replace = system_config.os.replace
    def fail_replace(source, destination):
        if str(destination) == str(rig.cfg.file_path):
            admissions.extend(rig.host._admissions)
            raise OSError('injected settings replacement failure')
        return replace(source, destination)
    monkeypatch.setattr(system_config.os, 'replace', fail_replace)
    status, answer = await http(rig, '/api/system/config', method='PATCH', body={
        'auth': {'programmer_password': 'replacement-password'}})
    assert status == 500 and 'nothing was changed' in answer['detail']
    assert rig.cfg.file_path.read_bytes() == previous
    assert admissions and all(not lease.response_only for lease in admissions)
    assert not rig.host._commits and not rig.host._admissions


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['restart', 'plugin'])
async def test_revoked_optional_body_cannot_be_recovered_as_an_action(rig, monkeypatch, kind):
    from openavc.api import plugins
    from openavc.core.project_loader import PluginConfig
    rig.app.include_router(plugins.router)
    monkeypatch.setattr(plugins, '_engine', rig.engine)
    rig.engine.project.plugins['example'] = PluginConfig()
    path = '/api/system/restart' if kind == 'restart' else '/api/plugins/example/context-action/apply'
    effects = []
    if kind == 'restart':
        # The real restart door, armed with the rig's engine; the exit it
        # starts is recorded instead of run.
        async def exit_after(wait, engine):
            effects.append(('exit', wait))
        monkeypatch.setattr(restart, '_exit_after', exit_after)
        restart.accept_restarts(rig.engine)
    else:
        rig.engine.events.on(
            'plugin.example.action.apply', lambda name, payload: effects.append((name, payload)))

    async def settle():
        await asyncio.gather(*restart._exiting)
        for _ in range(3):
            await asyncio.sleep(0)

    assert (await http(rig, path, method='POST', body=None))[0] == 200
    await settle()
    assert len(effects) == 1
    effects.clear()

    async def logout():
        assert (await http(rig, '/api/auth/session', method='DELETE'))[1]['revoked']

    result = await http(rig, path, method='POST', body=None, before_body=logout)
    await settle()
    assert result[0] == 401
    assert effects == []


@pytest.mark.asyncio
@pytest.mark.parametrize('during_connect', [False, True])
async def test_simulator_proxy_releases_acquired_upstream_and_pumps_on_revocation(rig, monkeypatch, during_connect):
    from openavc.api import simulator_proxy
    rig.app.include_router(simulator_proxy.ws_router)
    closed, pumping, pump_finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
    accepted = asyncio.Event()

    class Upstream:
        async def close(self):
            closed.set()
        def __aiter__(self):
            return self
        async def __anext__(self):
            pumping.set()
            try:
                await asyncio.Future()
            finally:
                pump_finished.set()
        async def send(self, message):
            raise AssertionError('No client payload is supplied')

    async def connect(*args, **kwargs):
        if during_connect:
            assert (await http(rig, '/api/auth/session', method='DELETE'))[1]['revoked']
        return Upstream()
    monkeypatch.setattr(simulator_proxy.websockets, 'connect', connect)
    queue, sent = asyncio.Queue(), []
    await queue.put({'type': 'websocket.connect'})
    async def send(message):
        sent.append(message)
        if message['type'] == 'websocket.accept':
            accepted.set()
    task = asyncio.create_task(rig.app(scope('/simulator/ws', rig.token, socket=True), queue.get, send))
    try:
        if not during_connect:
            await asyncio.wait_for(accepted.wait(), 1)
            await asyncio.wait_for(pumping.wait(), 1)
            assert (await http(rig, '/api/auth/session', method='DELETE'))[1]['revoked']
        await asyncio.wait_for(task, 1)
        assert closed.is_set()
        assert pump_finished.is_set() is (not during_connect)
        assert sent[-1]['code'] == 4001
        assert not rig.host._admissions
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize('credential', ['basic', 'session'])
async def test_plugin_stream_polling_retains_its_grant_without_renewal_or_hashing(rig, monkeypatch, credential):
    from starlette.responses import StreamingResponse
    from openavc.api.plugin_ext import mount_plugin_router, unmount_plugin_router
    router, ready, finished = APIRouter(), asyncio.Event(), asyncio.Event()
    checks = []
    check = auth._check_credentials
    def checked(user, password):
        checks.append(True)
        return check(user, password)
    monkeypatch.setattr(auth, '_check_credentials', checked)
    auth.store_admin_password('disposable-password')
    # Hashing the configured password invalidates the original fixture session.
    rig.token, _ = rig.store.issue(auth.credential_fingerprint())

    @router.get('/stream')
    async def stream():
        async def chunks():
            try:
                yield b'initial'
                ready.set()
                await asyncio.Future()
            finally:
                finished.set()
        return StreamingResponse(chunks())
    mount_plugin_router(rig.app, 'example', router)
    headers = [(b'authorization', b'Basic ' + base64.b64encode(b'engineer:disposable-password'))] if credential == 'basic' else []
    request = scope('/api/plugins/example/ext/stream', rig.token if credential == 'session' else '', headers=headers)
    sent = []
    async def receive():
        await asyncio.Future()
    async def send(message):
        sent.append(message)
    task = asyncio.create_task(rig.app(request, receive, send))
    try:
        await asyncio.wait_for(ready.wait(), 1)
        admitted_checks = len(checks)
        rig.clock[0] += 9
        await asyncio.sleep(.15)
        assert not task.done()
        assert len(checks) == admitted_checks
        if credential == 'session':
            rig.clock[0] += 2
        else:
            auth.store_admin_password('replacement-password')
        await asyncio.wait_for(task, 1)
        assert finished.is_set()
        assert sent[-1] == {'type': 'http.response.body', 'body': b'', 'more_body': False}
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        unmount_plugin_router(rig.app, 'example')


@pytest.mark.asyncio
async def test_optional_auth_claim_rechecks_after_panel_sweep(rig, monkeypatch, tmp_path):
    from openavc.api import panel_access
    from openavc.core.panel_devices import PanelDeviceStore
    rig.app.include_router(panel_access.open_router, prefix='/api')
    rig.cfg.set('panels', 'access', 'approved')
    panels = PanelDeviceStore(tmp_path / 'panel_devices.json')
    rig.engine.panel_devices = panels
    expired = panels.check_in(None, address='192.0.2.2', user_agent='expired fixture')
    expired.device.last_checkin = -1000000
    broadcast = rig.engine.ws.broadcast
    async def revoke_at_sweep(message, **kwargs):
        if message.get('reason') == 'expired':
            assert (await http(rig, '/api/auth/session', method='DELETE'))[1]['revoked']
        await broadcast(message, **kwargs)
    # The current hub queues synchronously. Inject a logout at its await boundary
    # to test post-wait admission without relying on the periodic watcher.
    monkeypatch.setattr(rig.engine.ws, 'broadcast', revoke_at_sweep)
    result = await http(rig, '/api/panel/access/claim', method='POST', body={'name': 'refused'})
    assert result[0] == 401
    assert not panels.list_devices().get('approved')


@pytest.mark.asyncio
async def test_setup_sensitive_response_rechecks_after_real_thread_wait(rig, monkeypatch):
    import threading
    from openavc.api.routes import setup
    rig.app.include_router(setup.open_router, prefix='/api')
    entered, release = threading.Event(), threading.Event()
    def network_info():
        entered.set()
        assert release.wait(2)
        return '192.0.2.30', 'private-name', ['192.0.2.30']
    monkeypatch.setattr(rig.engine, 'refresh_network_info', network_info)
    pending = asyncio.create_task(http(rig, '/api/setup/status'))
    try:
        assert await asyncio.to_thread(entered.wait, 1)
        assert (await http(rig, '/api/auth/session', method='DELETE'))[1]['revoked']
        release.set()
        status, payload = await pending
        assert status == 401
        assert 'private-name' not in json.dumps(payload)
    finally:
        release.set()
        if not pending.done():
            pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
