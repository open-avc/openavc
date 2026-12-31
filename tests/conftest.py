"""
Shared test fixtures for OpenAVC tests.
"""


import importlib.util
import json
import logging
import os
import sys

from tests.run_data_dir import VARIABLE, named_or_made

# Pin an isolated, empty data dir BEFORE anything imports `openavc.config`.
# config.py computes TLS_ENABLED / HTTP_PORT / TLS_PORT (and friends) as
# module-level constants at *import* time. A test module that does
# `from server import config` at top level gets config.py imported during
# collection -- earlier than the session-scoped _isolated_system_config
# fixture below can run -- which would bake the developer's real
# ./data/system.json into those constants for the whole process. When that
# file has TLS enabled (e.g. after cert bench work), a later test that builds
# a plain-http loopback URL then sees TLS on and gets an https URL instead,
# so the suite fails in a way that depends on collection order and the
# developer's machine. CI never saw it (no ./data), which is exactly what
# made it look random. Setting the env var here, before the server imports
# below, guarantees the first import of config.py reads an empty dir. Honor an
# explicit override if the developer set one.
os.environ.setdefault(VARIABLE, named_or_made(os.environ))

# Run the whole suite with driver-contract violations promoted from a warning
# to a raise. A driver that writes a state variable it never declared in
# DRIVER_INFO["state_variables"] produces live state nothing can be built
# against -- no type, no binding picker entry -- and at runtime the platform
# only warns, because taking a working device offline over an author's
# omission would punish the end user for it. A test suite is exactly where
# that trade-off flips: nobody's room is on the line, and the author is
# iterating. This is the same env var a driver author sets in their own
# harness, so what fails here fails there. Honor an explicit override
# (OPENAVC_STRICT_DRIVER_STATE=0) so the warn path can still be exercised.
os.environ.setdefault("OPENAVC_STRICT_DRIVER_STATE", "1")

import pytest

from openavc.drivers.driver_loader import load_builtin_drivers
from openavc.drivers.registry import register_driver
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from tests.drivers.acme_display import AcmeDisplayDriver
from tests.drivers.acme_power_relay import AcmePowerRelayDriver
from tests.node_modules_flag import read_modules_by_their_syntax
from tests.registry_put_back import registry_put_back
from tests.simulators.acme_display_simulator import AcmeDisplaySimulator

# Before any test starts Node, and inherited by every one that does.
read_modules_by_their_syntax(os.environ)

# Register the built-in drivers (the generic tcp / serial / http devices among
# them) that a test reaching the device layer expects to find. The server does
# this once at engine startup; plenty of tests never start an engine, and the
# ones that do would still be collected against an empty registry, so the whole
# suite gets it here at conftest import.
load_builtin_drivers()

# Install the invented test drivers the moment this file is imported, before
# any test module is collected. Tests that reach the device layer by driver id
# (DeviceManager, Engine, the REST API) need a driver that is genuinely there,
# and the data dir pinned above is deliberately empty — so nothing from the
# driver library ever is, in any environment. Registering here rather than in
# a fixture means a test module can rely on it at import time too. The driver
# loader only ever adds to this registry, so a later Engine start leaves these
# in place.
register_driver(AcmeDisplayDriver)
register_driver(AcmePowerRelayDriver)


def _browser_extra_installed() -> bool:
    """Whether this machine has the Playwright test stack at all."""
    return importlib.util.find_spec("pytest_playwright") is not None


def e2e_availability_note() -> str | None:
    """One note when the browser tests can't run on this machine.

    The default run never collects `tests/e2e` -- pyproject ignores it, so
    the sync Playwright loop can't poison the async suite. That makes a
    machine without the browser extra look exactly like one that has it: a
    green run, and nothing said about the tests that check what the panel
    and the Builder actually draw at a given size. jsdom has no layout
    engine, so nothing else covers it and the gap is silent.

    Speaks up only when they're genuinely unavailable here. A machine that
    can run them gets no extra line -- it needs a command, not a warning.
    Quiet under CI as well: a separate job there installs the extra and runs
    the suite, so the note would be noise, and worse, would read as if that
    coverage were missing.
    """
    if os.environ.get("CI"):
        return None
    if _browser_extra_installed():
        return None
    return (
        "note: the browser tests in tests/e2e can't run here "
        "(pytest-playwright is not installed).\n"
        '      to enable:  pip install -e ".[dev]" '
        "&& python -m playwright install chromium\n"
        '      to run:     pytest tests/e2e -o addopts=""'
    )


def pytest_addoption(parser):
    parser.addoption(
        "--regen-inventory",
        action="store_true",
        default=False,
        help=(
            "Re-record tests/e2e/fixtures/ide_affordances.json from the running "
            "IDE. A re-record claims every difference in it was intended, so "
            "read the diff before committing."
        ),
    )


def xdist_group_for(module) -> str | None:
    """The xdist group a test file's tests run in, or None to spread them.

    The file's own name, unless it sets ``XDIST_SPREAD = True`` (spread across
    workers) or ``XDIST_GROUP = "<name>"`` (one group shared with every other
    file that names it, so none of them ever runs beside another).
    """
    if getattr(module, "XDIST_SPREAD", False):
        return None
    return getattr(module, "XDIST_GROUP", module.__name__)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Under ``pytest -n auto --dist loadgroup``, keep each file on one worker.

    The tests in one file may share what a parallel run would race on: a
    module-scoped fixture, a fixed registry key or firewall rule, a check that
    the machine holds none of something. So each file is one xdist group,
    unless it sets ``XDIST_SPREAD = True``: every test in it builds its own
    world (its own simulator on its own port), and it is long enough that
    keeping it on one worker would make the whole run wait for it. Files that
    must not run at the same moment as each other share an ``XDIST_GROUP``.

    tryfirst, because xdist reads the groups in its own hook of the same name.
    """
    if not config.getoption("loadgroup", default=False):
        return
    for item in items:
        module = getattr(item, "module", None)
        group = None if module is None else xdist_group_for(module)
        if group is not None:
            item.add_marker(pytest.mark.xdist_group(group))


#: pytest writes each test's id into the PYTEST_CURRENT_TEST environment
#: variable as "<id> (teardown)", and Windows refuses a variable longer than
#: 32767 characters: the test errors at setup and teardown there and nowhere
#: else. Held here so a long generated id fails on every platform, with room
#: for the "@<module>" group name a parallel run appends after collection.
_MAX_TEST_ID = 32767 - len("PYTEST_CURRENT_TEST=") - len(" (teardown)") - 256


def pytest_itemcollected(item):
    if len(item.nodeid) > _MAX_TEST_ID:
        item.fixturenames.insert(0, "_test_id_too_long_for_windows")


@pytest.fixture
def _test_id_too_long_for_windows(request):
    pytest.fail(
        f"This test's id is {len(request.node.nodeid)} characters, too long for "
        "Windows to run it: give its parametrize short ids=.",
        pytrace=False,
    )


def pytest_terminal_summary(terminalreporter):
    note = e2e_availability_note()
    if note:
        terminalreporter.write_line(note, yellow=True)


# The name the test client addresses the system by.
TEST_CLIENT_NAME = "testserver"


@pytest.fixture(autouse=True, scope="session")
def _isolated_system_config(tmp_path_factory):
    """Pin OPENAVC_DATA_DIR to an empty temp dir for the test session.

    Without this, `get_system_config()` reads from the developer's local
    `./data/system.json` (which typically has a real programmer_password,
    cloud config, etc. set). That leaks the dev environment into the test
    suite -- routes protected by `require_programmer_auth` start returning
    401 to test requests that don't authenticate, and tests that exercise
    route logic (state CRUD, themes, scripts, assets) fail in ways that
    depend on the developer's machine. CI passes because the runner has
    no `data/` directory, so the singleton falls back to defaults.

    Pinning the data dir here makes the test environment deterministic:
    fresh defaults, no auth, no cloud, no kiosk. Tests that need to
    exercise specific config (e.g. test_api_auth.py) override values
    explicitly via monkeypatch.

    The module-level ``OPENAVC_DATA_DIR`` pin at the top of this file already
    covers config.py's *import-time* constants; this fixture re-pins to a
    tidy per-session tmp dir (auto-cleaned by pytest) and resets the config
    singleton so ``get_system_config()`` callers see the same isolation.

    One setting is not a default: the test client addresses the system as
    ``testserver`` (its default base URL, and the name every socket it opens
    uses), which is listed under Names for this system
    (``network.host_names``). An instance with no password admits a caller
    only at one of its own names (``utils/system_names.py``), so this is how
    the suite's anonymous tests reach it, as a browser at the system's own
    name would. A test of a name that is not one uses another host.

    Yields the folder, which every test is given back
    (``put_back_the_session_system_config``).
    """
    from openavc.system_config import reset_system_config
    data_dir = tmp_path_factory.mktemp("openavc_test_data")
    _write_session_system_json(data_dir)
    prior = os.environ.get("OPENAVC_DATA_DIR")
    os.environ["OPENAVC_DATA_DIR"] = str(data_dir)
    reset_system_config()
    yield data_dir
    if prior is None:
        os.environ.pop("OPENAVC_DATA_DIR", None)
    else:
        os.environ["OPENAVC_DATA_DIR"] = prior
    reset_system_config()


@pytest.fixture(autouse=True, scope="session")
def _no_service_manager():
    """Run the session as a process nothing starts again
    (restart.is_service_managed reads False), whatever started the test run.
    A CI runner is itself a systemd unit, so the runner's INVOCATION_ID would
    otherwise make every test's server look installed: a failed start would
    wait its minute before ending, and the updater would offer to update.
    Tests that need a service manager set it themselves (``under_its_service``)."""
    with pytest.MonkeyPatch.context() as patch:
        for name in ("OPENAVC_SERVICE_MANAGED", "INVOCATION_ID"):
            patch.delenv(name, raising=False)
        yield


@pytest.fixture(autouse=True, scope="session")
def _isolated_launch_file_sweep(tmp_path_factory):
    """Point the start's sweep of leftover simulator launch files at an empty
    folder for the session. The real one is the machine's temp folder, where a
    test run of an earlier version in another checkout on this machine keeps
    the launch files it is still using."""
    from openavc.core import simulation
    folder = tmp_path_factory.mktemp("simulator_launch_files")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(simulation, "_leftover_launch_folder", lambda: folder)
        yield


@pytest.fixture(autouse=True)
def _reset_log_level(_isolated_system_config):
    """Put back the Log level a test saved or applied, which every logger
    follows: the next test would hear nothing below it."""
    from openavc.utils import logger
    log_level = logger._log_level
    yield
    if logger._log_level != log_level:
        logger.set_log_level(logging.getLevelName(log_level))


@pytest.fixture(autouse=True)
def _driver_registry_put_back():
    """Put back the drivers registered before this test: one it leaves behind
    would answer for that id in every later test in the process."""
    with registry_put_back():
        yield


@pytest.fixture(autouse=True)
def _forget_push_listeners():
    """Drop a push listener a test left open. It belongs to that test's event
    loop, which has ended: on Windows, a later test's cleanup fails closing it."""
    yield
    tcp_listener = sys.modules.get("openavc.transport.tcp_listener")
    if tcp_listener is not None:
        tcp_listener._registry._listeners.clear()


@pytest.fixture(autouse=True)
def _reset_global_state(_isolated_system_config):
    """Reset all global module-level state after each test to prevent leakage."""
    yield
    # Reset API module engine references
    from openavc.api import rest, ws, plugins, themes, assets
    rest.set_engine(None)
    ws.set_engine(None)
    ws._log_subscriptions.clear()
    plugins.set_engine(None)
    themes.set_engine(None)
    assets.set_engine(None)
    # Reset discovery engine reference
    try:
        from openavc.api import discovery
        discovery._app_engine = None
    except (ImportError, AttributeError):
        pass
    # Reset plugin class registry to prevent test cross-contamination
    from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY, _REGISTRY_LOCK
    with _REGISTRY_LOCK:
        _PLUGIN_CLASS_REGISTRY.clear()
    # The record of driver files that did not load: a test's file outlives it
    # (pytest keeps its temp folders), so a later test naming the same driver
    # would be told its file is installed but did not load.
    from openavc.drivers import driver_readings, refused_files
    refused_files.forget_all()
    # What a driver file's text came to, which a test may have read with a
    # part of the check replaced.
    driver_readings.forget_all()
    # The listen plan is resolved once per process; a test that set one
    # (tests/listen_helpers.py) must not leave it for the next.
    from openavc import listen
    listen.reset()
    # Same for the Reach devices through address it keeps.
    from openavc import reach_devices
    reach_devices.forget()
    # The restart door, armed by a boot a test drove: the next test's
    # requests would otherwise reach that test's engine, or be refused as
    # already under way.
    from openavc import restart
    restart.reset()
    # The run-state record a lifespan a test ran (`with TestClient(app)`)
    # left on openavc.main's app and engine. It ends saying stopping, so the
    # next test that reaches that app without a lifespan of its own would be
    # turned away as not ready (the WebSocket's close, the splash's 503).
    main = sys.modules.get("openavc.main")
    if main is not None:
        if hasattr(main.app.state, "run_state"):
            del main.app.state.run_state
        main.engine.run_state = None
    # Device logins saved in the session's data folder, and the per-folder
    # stores holding them: an engine built on that folder would otherwise
    # start the next test with the last one's logins, and a project it loads
    # would keep them over its own (core/device_logins.py). Each store is
    # emptied in place too, since an engine built at import (openavc.main's)
    # holds its store directly.
    from openavc.core import device_logins
    from openavc.system_config import get_data_dir
    for store in device_logins._stores.values():
        store._entries = {}
        store._loaded = False
        store._unreadable = None
    device_logins._stores.clear()
    for name in (device_logins.LOGINS_FILENAME, device_logins.KEY_FILENAME):
        try:
            (get_data_dir() / name).unlink()
        except FileNotFoundError:
            pass
    # The process-wide registry of what to mask: a login or saved command
    # parameter a test leaves in it is read as every later test's secret on
    # the same worker, whatever device that test names.
    from openavc.utils.log_redaction import get_secret_registry
    get_secret_registry().clear()
    left = put_back_the_session_system_config(_isolated_system_config)
    if left:
        pytest.fail(
            "This test left " + "; ".join(left) + ". Put back for the next test, which "
            "would otherwise be refused as reached at a name the system does not "
            "answer to; restore it in the test's own teardown.",
            pytrace=False,
        )


def _write_session_system_json(data_dir) -> None:
    (data_dir / "system.json").write_text(
        json.dumps({"network": {"host_names": [TEST_CLIENT_NAME]}}), encoding="utf-8",
    )


def _lists_the_test_client(settings) -> bool:
    network = settings.get("network") if isinstance(settings, dict) else None
    names = network.get("host_names") if isinstance(network, dict) else None
    return isinstance(names, list) and TEST_CLIENT_NAME in names


def _file_lists_the_test_client(path) -> bool:
    try:
        return _lists_the_test_client(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return False


def put_back_the_session_system_config(data_dir) -> list[str]:
    """Give the next test the session's system config, in ``data_dir``
    (``_isolated_system_config``), and say what this test left otherwise.

    Left otherwise, the settings lack the name the test client uses, and every
    later anonymous request on the worker is refused as made at another name.
    Three things can be left, each put back and named: OPENAVC_DATA_DIR
    pointing elsewhere, the session's ``system.json`` without the name (every
    later fresh read of the settings loses it), and the loaded settings
    without it. A config a test read from a data folder of its own is
    forgotten without a word: a test that points OPENAVC_DATA_DIR at its own
    folder through ``monkeypatch`` has it put back before this runs, and the
    settings it read there go with it. Reads the loaded settings without
    loading them, so a test that never read them still starts the next one
    unloaded."""
    from openavc import system_config

    left: list[str] = []
    session = str(data_dir)
    pointed = os.environ.get("OPENAVC_DATA_DIR")
    if pointed != session:
        left.append(f"OPENAVC_DATA_DIR pointing at {pointed!r}")
        os.environ["OPENAVC_DATA_DIR"] = session
    if not _file_lists_the_test_client(data_dir / "system.json"):
        left.append(f"the session's system.json without {TEST_CLIENT_NAME!r} under host_names")
        _write_session_system_json(data_dir)
        system_config.reset_system_config()
    held = system_config._instance
    if held is None:
        return left
    if held.data_dir != data_dir:
        system_config.reset_system_config()
    elif not _lists_the_test_client(held._data):
        left.append(f"the loaded system config without {TEST_CLIENT_NAME!r} under host_names")
        system_config.reset_system_config()
    return left


@pytest.fixture(autouse=True)
def _reset_rate_limit_buckets():
    """Clear per-IP rate-limiter buckets before each test.

    The limiter keeps module-level state (`_ip_buckets`, `_warn_dedup`) that
    persists across requests within the single in-process test run. The
    TestClient sends requests as the IP 'testclient', which the localhost
    exemption doesn't cover, so buckets filled by earlier tests spill over and
    return 429 to unrelated tests (notably test_assets.py). Clearing before
    each test gives every test a fresh budget. Tests that exercise the limiter
    itself (test_rate_limit.py) trip the limit from a clean bucket within their
    own test, so this stays compatible with them.
    """
    from openavc.middleware.rate_limit import _ip_buckets, _warn_dedup
    _ip_buckets.clear()
    _warn_dedup.clear()
    # Also clear the per-key macro/trigger "fire now" debounce (a separate
    # module-level window in api/_engine). Two tests firing the same macro or
    # trigger id within 2s would otherwise spill a 429 / throttle-error into
    # the second one.
    from openavc.api._engine import _test_endpoint_last_call
    _test_endpoint_last_call.clear()
    yield


@pytest.fixture
def unrowed_push_allowed():
    """Asked for by a test that sends a message type with no audience row on
    purpose, so the check below lets it through."""


@pytest.fixture(autouse=True)
def _every_push_has_an_audience_row(request):
    """Fail any test whose run pushed a message type with no row in
    ``core/ws_hub.MESSAGE_AUDIENCE``: such a type reaches the Programmer only,
    which is a decision nobody made. ``tests/test_ws_audience.py`` sweeps the
    code; this catches a type built at run time that the sweeps cannot read.

    Patched by hand, not through ``monkeypatch``: an autouse fixture that asks
    for ``monkeypatch`` creates it before every test's own fixtures, which
    moves when those fixtures' patches are undone."""
    from openavc.core.ws_hub import WSHub

    unrowed: list = []
    note = WSHub.__dict__["_no_row"]

    def recording(hub, msg_type):
        unrowed.append(msg_type)
        note(hub, msg_type)

    WSHub._no_row = recording
    try:
        yield
    finally:
        WSHub._no_row = note
    if unrowed and "unrowed_push_allowed" not in request.fixturenames:
        pytest.fail(
            f"Pushed with no row in core/ws_hub.MESSAGE_AUDIENCE: {sorted(set(map(str, unrowed)))}"
        )


@pytest.fixture
def claimed_engine(tmp_path, monkeypatch):
    """A real engine wired into the app on an instance with a password set,
    its panel device store in the test's own directory. The panel approval
    tests; the body is tests/panel_access_helpers.py."""
    from tests.panel_access_helpers import claimed_engine_fixture

    yield from claimed_engine_fixture(tmp_path, monkeypatch)


@pytest.fixture
def under_its_service(monkeypatch):
    """This process runs under its service, which starts the server again once
    it exits (restart.is_service_managed): what an installed system's update
    and rollback stand on. A test process has nothing of the kind, so the
    updater would refuse to update it."""
    monkeypatch.setenv("OPENAVC_SERVICE_MANAGED", "1")


@pytest.fixture
def kept_installers_signed(monkeypatch):
    """Windows answers that every installer it is asked about carries OpenAVC
    LLC's valid signature (updater/installer_signature.py). For a test of
    which installer a Windows rollback picks, whose cached installers are
    stand-ins that carry no signature; tests/test_rollback_installer_signature.py
    holds whether one may run."""
    from openavc.updater import installer_signature
    from tests.test_updater_installer_signature import GOOD

    monkeypatch.setattr(installer_signature, "read_signature", lambda path: dict(GOOD))


@pytest.fixture
def access_mode():
    """``panels.access`` set for one test and put back afterwards, the file
    included. Yields a setter taking "approved" or "open"."""
    from tests.panel_access_helpers import access_mode_fixture

    yield from access_mode_fixture()


@pytest.fixture
def host_names():
    """``network.host_names`` (the names added in Settings that this system
    answers to) set for one test and put back afterwards. Yields a setter
    taking the list."""
    from tests.panel_access_helpers import setting_fixture

    yield from setting_fixture("network", "host_names")


@pytest.fixture
def isolated_auth_config():
    """Snapshot and restore the auth credential around a test.

    `SystemConfig` keeps two layers: `_data`, the effective runtime view, and
    `_file_data`, the pre-env layer that `save()` serializes to system.json.
    `set()` writes BOTH. So a test that puts an admin password on the config
    and then restores only `_data` still leaves it sitting in the persisted
    layer, and the next `save()` writes it to the session data dir. Nothing
    looks wrong yet: the live singleton is clean, so the file that follows
    ends green.

    The bill arrives later. Any test that calls `reset_system_config()` --
    the simulator port tests do, in the middle of the alphabet -- makes the
    next `get_system_config()` rebuild the singleton off that file, and the
    password is back for the rest of the session. From there every route
    guarded by `require_programmer_auth` answers an unauthenticated request
    with 401, so tests in three unrelated files that assert 403 or 400 fail
    with `assert 401 == 403` and pass again the moment you run them alone.

    Restoring both layers is the fix; putting the file back byte for byte
    covers the tests that persist through `claim_instance()` or the config
    PATCH route rather than through `set()`.
    """
    from openavc.api import auth
    from openavc.system_config import get_system_config

    cfg = get_system_config()
    saved_data = dict(cfg._data.get("auth", {}))
    saved_file_data = dict(cfg._file_data.get("auth", {}))
    saved_bytes = cfg.file_path.read_bytes() if cfg.file_path.exists() else None
    auth._deployment_is_dev.cache_clear()
    yield cfg
    cfg._data["auth"] = saved_data
    cfg._file_data["auth"] = saved_file_data
    auth._deployment_is_dev.cache_clear()
    if saved_bytes is None:
        cfg.file_path.unlink(missing_ok=True)
    else:
        cfg.file_path.write_bytes(saved_bytes)


@pytest.fixture
def state():
    """Fresh StateStore instance."""
    return StateStore()


@pytest.fixture
def events():
    """Fresh EventBus instance."""
    return EventBus()


@pytest.fixture
def wired(state, events):
    """StateStore and EventBus wired together."""
    state.set_event_bus(events)
    return state, events


@pytest.fixture
async def acme_sim():
    """Running Acme Display simulator on an ephemeral port. Auto-cleaned up."""
    sim = AcmeDisplaySimulator(port=0, warmup_time=0.3, cooldown_time=0.2)
    await sim.start()
    yield sim
    await sim.stop()
