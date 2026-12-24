"""The line an HTTP request reaches the generated simulator's handlers as.

Every request the generated simulator answers is written as one line,
``METHOD <target>`` then ``|`` and the body, and matched by handlers built
from the driver's declared requests. The line a handler is built for is
predicted by ``simulator/http_request_line.sent_line``: the request built by
the HTTP client the driver sends with, its target read back the way the
server reads it (``arrived_target``). These tests send each request through
the real driver and the real HTTP client to the simulator on a spare port,
so what is matched is what the driver puts on the wire.

Invented device ("acme_widget") and synthetic payloads throughout, apart from
one sweep of the driver library that names no product: the generated
simulator, with none of a driver's own handlers, answers every request each
HTTP driver sends.
"""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.command_outcome import CommandOutcomeError
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.param_validation import CommandParamError
from openavc.drivers.transport_ladder import http_settings
from openavc.drivers.udp_side import WakeAddressError
from openavc.simulator.driver_sends import query_line
from openavc.simulator.http_request_line import arrived_target, dispatched_line, sent_line
from openavc.simulator.http_simulator import HTTPSimulator
from openavc.simulator.yaml_auto import YAMLAutoSimulator
from openavc.transport.http_client import HTTPClientTransport
from tests import gates
from tests.driver_library import DRIVERS_ROOT, yaml_driver_files

BASE: dict[str, Any] = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "audio",
    "version": "1.0.0",
    "transport": "http",
    "default_config": {"host": "", "port": 80},
    "state_variables": {
        "gain": {"type": "integer", "label": "Gain"},
        "power": {"type": "integer", "label": "Power"},
    },
    "commands": {},
    "responses": [],
}


def _definition(**extra: Any) -> dict:
    definition = copy.deepcopy(BASE)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(definition.get(key), dict):
            definition[key] = {**definition[key], **value}
        else:
            definition[key] = value
    return definition


class Rig:
    """The generated simulator on a spare port, a driver talking to it over
    the real HTTP client, and every line the simulator dispatched."""

    def __init__(self, sim: YAMLAutoSimulator, driver: Any, transport: HTTPClientTransport) -> None:
        self.sim = sim
        self.driver = driver
        self.transport = transport
        self.lines: list[str] = []


async def _rig(definition: dict, device_config: dict | None = None) -> Rig:
    sim = YAMLAutoSimulator("sim1", config=device_config or {}, driver_def=copy.deepcopy(definition))
    await sim.start(0)
    cls = create_configurable_driver_class(copy.deepcopy(definition))
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    # The device's settings as a project holds them: the driver's defaults,
    # the device's own over them, pointed at the simulator.
    config = {
        **(definition.get("default_config") or {}), **(device_config or {}),
        "host": "127.0.0.1", "port": sim.port,
    }
    driver = cls("dev1", config, state, events)
    # A device served over https is simulated with a throwaway certificate,
    # which the device's connection does not check while simulated.
    settings = {**await http_settings(driver), "inter_command_delay": 0, "verify_ssl": False}
    transport = HTTPClientTransport(**settings)
    await transport.open()
    driver.transport = transport
    rig = Rig(sim, driver, transport)
    handle = sim.handle_command

    def recorded(data: bytes) -> bytes | None:
        rig.lines.append(data.decode("utf-8"))
        return handle(data)

    sim.handle_command = recorded  # type: ignore[method-assign]
    return rig


@pytest.fixture
async def rigs() -> AsyncIterator[list[Rig]]:
    made: list[Rig] = []
    yield made
    for rig in made:
        await rig.transport.close()
        await rig.sim.stop()


async def _started(rigs: list[Rig], definition: dict, device_config: dict | None = None) -> Rig:
    rig = await _rig(definition, device_config)
    rigs.append(rig)
    return rig


# ── The line, as the server reads a request ──


@pytest.mark.parametrize(
    "raw,target",
    [
        ("/api/x", "/api/x"),
        ("/a%20b", "/a b"),
        # Decoded once: a percent written as %25 stays a percent.
        ("/a%2520b", "/a%20b"),
        ("/a%2Fb", "/a/b"),
        ("/cgi?cmd=%23P1&res=1", "/cgi?cmd=#P1&res=1"),
        # Each query pair decoded apart, a + a space.
        ("/q?a=x+y&b=a%26b&c=1%2B1&d=k%3Dv&e=50%2525", "/q?a=x y&b=a&b&c=1+1&d=k=v&e=50%25"),
        ("/q?flag&e=", "/q?flag&e="),
    ],
)
def test_a_target_is_decoded_once_as_the_server_reads_it(raw: str, target: str) -> None:
    from yarl import URL

    assert arrived_target(URL(raw, encoded=True)) == target


def test_a_line_carries_its_body_after_a_bar() -> None:
    assert dispatched_line("GET", "/a", "") == "GET /a"
    assert dispatched_line("PUT", "/a", '{"x":1}') == 'PUT /a|{"x":1}'


@pytest.mark.parametrize(
    "request_fields,line",
    [
        (("GET", "/api/x", None, None), "GET /api/x"),
        (("get", "api/x", None, None), "GET /api/x"),
        (("GET", "/a%2520b", None, None), "GET /a%20b"),
        (("GET", "/cgi?cmd=%23P{n}&res=1", None, None), "GET /cgi?cmd=#P{n}&res=1"),
        (("GET", "/a?old=1", {"q": "{v}", "t": True, "n": None, "f": 1.5}, None),
         "GET /a?q={v}&t=true&n=&f=1.5"),
        (("PUT", "/g", None, '{"gain": {value}}'), 'PUT /g|{"gain":{value}}'),
        (("PUT", "/g", None, '{"name": "{value}", "on": true}'), 'PUT /g|{"name":"{value}","on":true}'),
        (("POST", "/g", None, "<Set>{value}</Set>"), "POST /g|<Set>{value}</Set>"),
        (("PUT", "/g", {"level": "{value:03d}"}, None), "PUT /g?level={value:03d}"),
    ],
)
def test_a_declared_request_is_predicted_with_its_placeholders_in_place(
    request_fields: tuple, line: str,
) -> None:
    assert sent_line(*request_fields) == line


# ── The prediction is the arrival: the real client against the real server ──


_SENT = [
    ("GET", "/api/x", None, None, None),
    ("GET", "api/x", None, None, None),
    ("GET", "/a b", None, None, None),
    ("GET", "/a%2520b", None, None, None),
    ("GET", "/a%2Fb", None, None, None),
    ("GET", "/cgi?cmd=%23P1&res=1", None, None, None),
    ("GET", "/a?x=1", {"y": 2}, None, None),
    ("GET", "/a", {"q": "a&b c", "t": True, "n": None, "f": 1.5, "plus": "1+1", "eq": "a=b",
                   "pc": "50%", "s": "/S/C"}, None, None),
    ("PUT", "/g", None, {"gain": 7}, None),
    ("PUT", "/g", None, None, b'{"enabled": True}'),
    ("POST", "/g", None, {"s": 'é "q"'}, None),
    ("GET", "/a#frag", None, None, None),
]


@pytest.mark.parametrize("method,path,params,json_body,content", _SENT)
async def test_the_line_predicted_for_a_request_is_the_line_that_arrives(
    rigs: list[Rig], method: str, path: str, params: Any, json_body: Any, content: Any,
) -> None:
    rig = await _started(rigs, _definition())
    await rig.transport.request(method, path, params=params, json_body=json_body, content=content)
    if json_body is not None:
        body: Any = json.dumps(json_body)
    else:
        body = content.decode("utf-8") if content else None
    assert rig.lines == [sent_line(method, path, params, body)]


async def test_a_python_simulator_is_handed_the_path_its_server_decodes(rigs: list[Rig]) -> None:
    """A hand-written simulator's ``handle_request`` is handed the path as
    its web server decodes it, once, a query's pair-splitting escapes kept:
    only the generated simulator reads each query pair apart."""
    seen: list[str] = []

    class Recorder(HTTPSimulator):
        SIMULATOR_INFO = {"driver_id": "acme_widget", "name": "Acme"}

        def handle_request(self, method: str, path: str, headers: dict, body: str) -> tuple:
            seen.append(path)
            return 200, ""

    sim = Recorder("py1", config={})
    await sim.start(0)
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{sim.port}") as client:
            for path in ("/a%2520b", "/x/%23y", "/q?b=a%26b+c"):
                await client.get(path)
    finally:
        await sim.stop()
    assert seen == ["/a%20b", "/x/#y", "/q?b=a%26b c"]


# ── What the generated simulator now answers ──


class _SilentSimulator(HTTPSimulator):
    SIMULATOR_INFO = {"driver_id": "acme_widget", "name": "Acme Widget", "transport": "http"}

    def handle_request(self, method: str, path: str, headers: dict, body: str) -> tuple:
        return (200, "") if path == "/quiet" else (204, "") if path == "/none" else (200, {"power": 1})


def _replies(sim: Any) -> list[str]:
    """What the Protocol Log shows the device answering, in order."""
    return [entry["data_text"] for entry in sim.get_protocol_log() if entry["direction"] == "out"]


async def test_an_empty_reply_is_logged_as_its_status_alone(rigs: list[Rig]) -> None:
    """The bar in a logged line stands before a body, as it does in the
    request's line; a reply with no body has none."""
    definition = _definition(simulator={"command_handlers": [
        {"match": "GET /quiet", "handler": 'respond("")'},
        {"match": "GET /full", "handler": 'respond("OK")'},
    ]})
    rig = await _started(rigs, definition)
    for path in ("/quiet", "/full", "/nowhere"):
        await rig.transport.request("GET", path)
    assert _replies(rig.sim) == ["200", "200 | OK", "404"]


async def test_a_python_simulators_empty_reply_is_logged_the_same_way() -> None:
    sim = _SilentSimulator("sim1")
    await sim.start(0)
    try:
        transport = HTTPClientTransport(base_url=f"http://127.0.0.1:{sim.port}")
        await transport.open()
        for path in ("/quiet", "/none", "/full"):
            await transport.request("GET", path)
        await transport.close()
    finally:
        await sim.stop()
    assert _replies(sim) == ["200", "204", '200 | {"power": 1}']


async def test_a_setting_write_with_a_spaced_json_body_lands(rigs: list[Rig]) -> None:
    rig = await _started(rigs, _definition(device_settings={
        "gain": {"type": "integer", "label": "Gain", "state_key": "gain",
                 "write": {"method": "PUT", "path": "/api/gain", "body": '{"gain": {value}}'}},
    }))
    response = await rig.driver.set_device_setting("gain", 7)
    assert rig.lines == ['PUT /api/gain|{"gain":7}']
    assert response.status_code == 200
    assert rig.sim.get_state("gain") == 7


async def test_a_setting_write_carrying_its_value_in_query_params_lands(rigs: list[Rig]) -> None:
    rig = await _started(rigs, _definition(device_settings={
        "gain": {"type": "integer", "label": "Gain", "state_key": "gain",
                 "write": {"path": "/api/set", "query_params": {"gain": "{value}"}}},
    }))
    response = await rig.driver.set_device_setting("gain", -12)
    assert rig.lines == ["POST /api/set?gain=-12"]
    assert response.status_code == 200
    assert rig.sim.get_state("gain") == -12


async def test_a_setting_write_whose_path_holds_an_escape_lands(rigs: list[Rig]) -> None:
    rig = await _started(rigs, _definition(device_settings={
        "gain": {"type": "integer", "label": "Gain", "state_key": "gain",
                 "write": {"method": "GET", "path": "/cgi?cmd=%23G{value:03d}&res=1"}},
    }))
    response = await rig.driver.set_device_setting("gain", 5)
    assert rig.lines == ["GET /cgi?cmd=#G005&res=1"]
    assert response.status_code == 200
    assert rig.sim.get_state("gain") == 5


async def test_a_raw_http_poll_with_query_for_is_answered(rigs: list[Rig]) -> None:
    rig = await _started(rigs, _definition(
        polling={"interval": 5, "queries": [{"send": "/api/status", "query_for": "power"}]},
        responses=[{"match": r"POWER=(\d)", "set": {"power": "$1"}}],
        simulator={"initial_state": {"power": 1}},
    ))
    for line in rig.driver._expand_query(rig.driver._definition["polling"]["queries"][0]):
        await rig.driver._dispatch_query(line)
    assert rig.lines == ["GET /api/status"]
    assert rig.driver.get_state("power") == 1


@pytest.mark.parametrize(
    "command,line",
    [
        ({"method": "POST", "path": "/cgi?cmd=%23P1&res=1"}, "POST /cgi?cmd=#P1&res=1"),
        ({"method": "POST", "path": "api/power"}, "POST /api/power"),
        ({"method": "POST", "path": "/files/a%2520b"}, "POST /files/a%20b"),
        ({"method": "POST", "path": "/api/power", "query_params": {"flag": None}}, "POST /api/power?flag="),
        ({"method": "POST", "path": "/api/power", "query_params": {"on": True}}, "POST /api/power?on=true"),
    ],
)
async def test_an_http_command_is_answered_as_the_driver_sends_it(
    rigs: list[Rig], command: dict, line: str,
) -> None:
    rig = await _started(rigs, _definition(commands={"go": {"label": "Go", **command}}))
    response = await rig.driver.send_command("go")
    assert rig.lines == [line]
    assert response.status_code == 200


async def test_a_command_value_in_a_query_holding_a_separator_is_read(rigs: list[Rig]) -> None:
    rig = await _started(rigs, _definition(
        state_variables={"label": {"type": "string", "label": "Label"}},
        commands={"name": {
            "label": "Name", "method": "POST", "path": "/api/name",
            "query_params": {"text": "{text}", "zone": "1"},
            "params": {"text": {"type": "string"}},
            "sets": {"label": "{text}"},
        }},
    ))
    response = await rig.driver.send_command("name", {"text": "Rock & Roll"})
    assert rig.lines == ["POST /api/name?text=Rock & Roll&zone=1"]
    assert response.status_code == 200
    assert rig.sim.get_state("label") == "Rock & Roll"


async def test_a_generic_devices_status_poll_with_query_params_is_answered(rigs: list[Rig]) -> None:
    device_config = {
        "commands": {
            "get_status": {"label": "Get Status", "method": "GET", "path": "/api/status",
                           "query_params": {"fmt": "json"}, "poll": True},
        },
        "responses": [{"mode": "json", "field": "lux", "state": "lux", "type": "integer"}],
    }
    definition = _definition(id="acme_generic_http", name="Acme Generic HTTP")
    rig = await _started(rigs, definition, device_config)
    rig.sim.set_state("lux", 300)
    answer = await rig.transport.request("GET", "/api/status", params={"fmt": "json"})
    assert rig.lines == ["GET /api/status?fmt=json"]
    assert json.loads(answer.text) == {"lux": 300}


async def test_a_registration_with_its_port_in_query_params_is_recognised(rigs: list[Rig]) -> None:
    rig = await _started(rigs, _definition(
        commands={"subscribe": {"label": "Subscribe", "method": "GET", "path": "/api/event",
                                "query_params": {"connect": "start", "port": "{listener_port}"}}},
        push={"type": "tcp_listener", "register": "subscribe"},
    ))
    await rig.transport.request("GET", "/api/event", params={"connect": "start", "port": "39999"})
    assert rig.lines == ["GET /api/event?connect=start&port=39999"]
    assert ("127.0.0.1", 39999) in rig.sim._push_tcp_subscribers


@pytest.mark.parametrize(
    "setting,value,line",
    [
        # A boolean with no map fills as True, which JSON cannot read.
        ({"type": "boolean", "label": "On", "state_key": "power",
          "write": {"method": "PUT", "path": "/api/on", "body": '{"on": {value}}'}},
         True, 'PUT /api/on|{"on": True}'),
        # A zero-padded number is not a JSON number either.
        ({"type": "integer", "label": "Gain", "state_key": "gain",
          "write": {"method": "PUT", "path": "/api/gain", "body": '{"gain": {value:02d}}'}},
         7, 'PUT /api/gain|{"gain": 07}'),
    ],
)
async def test_a_write_whose_filled_body_is_not_json_goes_as_written_and_is_refused(
    rigs: list[Rig], setting: dict, value: Any, line: str,
) -> None:
    """The body is predicted as JSON, written compactly; a value that makes
    the filled body something JSON cannot read goes out as written, and the
    simulated device refuses it, as the device would refuse that body."""
    rig = await _started(rigs, _definition(device_settings={"s": setting}))
    with pytest.raises(CommandOutcomeError):
        await rig.driver.set_device_setting("s", value)
    assert rig.lines == [line]


async def test_a_request_the_client_will_not_build_gets_no_handler(rigs: list[Rig]) -> None:
    """A control character in a path, or a body JSON cannot write, is a
    request the driver cannot send; the simulated device builds the rest."""
    rig = await _started(rigs, _definition(
        commands={
            "broken": {"label": "Broken", "method": "POST", "path": "/api/x\tz"},
            "go": {"label": "Go", "method": "POST", "path": "/api/go"},
        },
        device_settings={
            "gain": {"type": "integer", "label": "Gain", "state_key": "gain",
                     "write": {"method": "PUT", "path": "/api/gain", "body": '{"gain": {value}, "x": NaN}'}},
        },
        polling={"interval": 5, "queries": [{"send": "/api/a\tb", "query_for": "power"}]},
    ))
    assert sent_line("POST", "/api/x\tz") is None
    assert sent_line("PUT", "/g", None, '{"x": NaN}') is None
    assert not any("gain" in h.name for h in rig.sim._command_handlers)
    response = await rig.driver.send_command("go")
    assert response.status_code == 200


# ── The validator reads a raw line as it arrives ──


@pytest.mark.parametrize(
    "text,line",
    [
        ("/api/status", "GET /api/status"),
        ("api/status", "GET /api/status"),
        ("/files/a%2520b", "GET /files/a%20b"),
        ("/cgi?cmd=%23Q&res=1", "GET /cgi?cmd=#Q&res=1"),
        ('POST /api/q {"a": 1}', 'POST /api/q|{"a":1}'),
    ],
)
async def test_the_validators_raw_line_is_the_line_that_arrives(
    rigs: list[Rig], text: str, line: str,
) -> None:
    rig = await _started(rigs, _definition())
    await rig.driver._dispatch_query(text)
    assert rig.lines == [line]
    assert query_line(text, {}, "http") == line


# ── Across the driver library ──


def _http_yaml_files() -> list[Path]:
    """The library's YAML drivers that talk HTTP."""
    files = []
    for path in yaml_driver_files():
        definition = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(definition, dict) and definition.get("transport") == "http":
            files.append(path)
    return files


HTTP_DRIVER_FILES = _http_yaml_files()


def _sample(declared: Any) -> Any:
    """A value to send for a parameter or a setting: its default, else its
    lowest, else one of its type."""
    if not isinstance(declared, dict):
        return "abc"
    if "default" in declared:
        return declared["default"]
    kind = declared.get("type", "string")
    if kind in ("integer", "child_id", "number"):
        return declared.get("min", 1)
    if kind == "boolean":
        return True
    if kind == "enum":
        values = declared.get("values") or ["a"]
        return values[0].get("value") if isinstance(values[0], dict) else values[0]
    return "abc"


def _requests(definition: dict, driver: Any) -> list[tuple[str, Any]]:
    """Every command and every device setting write the driver can send,
    each with sample values, as (name, a call that sends it)."""
    sends: list[tuple[str, Any]] = []
    for name, command in (definition.get("commands") or {}).items():
        if isinstance(command, dict):
            values = {p: _sample(d) for p, d in (command.get("params") or {}).items()}
            sends.append((f"command {name}", lambda n=name, v=values: driver.send_command(n, v)))
    for name, setting in (definition.get("device_settings") or {}).items():
        if isinstance(setting, dict) and isinstance(setting.get("write"), dict):
            sends.append((f"setting {name}", lambda n=name, s=setting: driver.set_device_setting(n, _sample(s))))
    return sends


# A missing driver library is a skip (tests/gates.py has the rule).
@gates.skipif_missing(
    gates.DRIVER_CORPUS,
    None if HTTP_DRIVER_FILES else f"no HTTP drivers found at {DRIVERS_ROOT}",
)
@pytest.mark.parametrize("driver_path", HTTP_DRIVER_FILES, ids=lambda p: p.name)
async def test_the_generated_simulator_answers_every_request_a_driver_sends(
    rigs: list[Rig], driver_path: Path,
) -> None:
    """With no handlers of its own, the generated simulator answers every
    command and setting write the driver puts on the wire: each is built for
    the line its request arrives as. A request the driver refuses before it
    is sent (``_NOT_SENT``) reaches no device and is not judged."""
    definition = yaml.safe_load(driver_path.read_text(encoding="utf-8"))
    definition.pop("simulator", None)
    rig = await _started(rigs, definition)
    unanswered = []
    reached = 0
    requests = _requests(definition, rig.driver)
    for name, send in requests:
        rig.lines.clear()
        try:
            await asyncio.wait_for(send(), 5)
        except _NOT_SENT:
            continue
        except CommandOutcomeError as refused:
            unanswered.append(f"{name}: {rig.lines[:1]} answered as {refused.outcome}")
        except Exception as error:  # noqa: BLE001 -- the sweep names every failure
            unanswered.append(f"{name}: {rig.lines[:1]} raised {error!r}")
        reached += bool(rig.lines)
    assert unanswered == []
    assert reached or not requests, "no request reached the simulator"


#: What the driver refuses before anything is sent: a sample value it will
#: not take, a wake with no address to send to.
_NOT_SENT = (CommandParamError, WakeAddressError)
