"""A restarted TLS peer must be described again before further control."""

import asyncio
import contextlib
import copy
from datetime import datetime, timedelta, timezone
import ipaddress
import ssl

from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import pytest

from openavc.core.connection_fault import ConnectionFaultError
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.equipment import EquipmentDriver
from openavc.drivers.equipment_protocol import PROTOCOL
from openavc.drivers.registry import _DRIVER_REGISTRY


def _built_model():
    """A model as the manufacturer SDK's build serves it: the product's own
    fields, an HTTP transport with its settings, and each command's request."""
    return {
        "id": "acme_equipment", "name": "Example equipment", "manufacturer": "Acme",
        "category": "audio", "version": "1.0.0", "author": "Acme",
        "description": "An example product.", "source_url": "https://example.com/acme",
        "transport": "http",
        "config_schema": {
            "url": {"type": "string", "label": "Endpoint URL", "required": True},
            "token": {"type": "string", "label": "Endpoint Credential", "required": True,
                      "secret": True},
        },
        "state_variables": {"counter": {"type": "integer", "label": "Counter"}},
        "commands": {"increment": {"label": "Increment", "params": {},
                                   "method": "POST", "path": "/v1/command"}},
    }


@pytest.fixture
async def equipment_peer(tmp_path, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Example equipment")])
    now = datetime.now(timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
        .sign(key, hashes.SHA256()))
    ca = tmp_path / "ca.pem"
    ca.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    pem = tmp_path / "server.pem"
    pem.write_bytes(ca.read_bytes() + key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(pem)
    peer = {"protocol": PROTOCOL, "identity": "example-unit", "session": "first", "model": _built_model(),
            "commands": [], "descriptions": [], "snapshot_session": None, "children": []}

    async def description(request):
        peer["descriptions"].append((peer["session"], peer["protocol"]))
        return web.json_response({"protocol": peer["protocol"], "identity": peer["identity"],
            "session": peer["session"], "capabilities": peer["model"]})

    async def snapshot(request):
        if peer.get("snapshot_fails"):
            return web.json_response({"message": "Not now."}, status=500)
        return web.json_response({"identity": peer["identity"],
            "session": peer["snapshot_session"] or peer["session"],
            "state": {"counter": len(peer["commands"])}, "children": peer["children"]})

    async def command(request):
        body = await request.json()
        peer["commands"].append(body)
        if peer.get("restart_after_command"):
            # Finishes the command, then restarts before anything else is read.
            peer["session"] = "second"
        return web.json_response({"id": body["id"], "outcome": peer.get("outcome", "completed")})

    async def outcome(request):
        identifier = int(request.match_info["identifier"])
        return web.json_response({"id": identifier, "outcome": peer.get("outcome", "completed")})

    app = web.Application()
    app.router.add_get("/v1/description", description)
    app.router.add_get("/v1/snapshot", snapshot)
    app.router.add_post("/v1/command", command)
    app.router.add_get("/v1/commands/{identifier}", outcome)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=tls)
    await site.start()
    monkeypatch.setenv("SSL_CERT_FILE", str(ca))
    monkeypatch.setattr("openavc.drivers.equipment.get_data_dir", lambda: tmp_path)
    driver = EquipmentDriver("equipment", {"host": "127.0.0.1",
        "port": site._server.sockets[0].getsockname()[1],
        "username": "example", "password": "fixture", "verify_ssl": True}, StateStore(), EventBus())
    try:
        yield driver, peer
    finally:
        await driver.disconnect()
        await runner.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["protocol", "additive", "removed"])
async def test_new_session_rechecks_protocol_and_capabilities_before_control(equipment_peer, change):
    driver, peer = equipment_peer
    await driver.connect()
    await driver.send_command("increment")
    assert len(peer["commands"]) == 1
    peer["session"] = "second"
    if change == "protocol":
        peer["protocol"] = "unsupported-example"
    else:
        peer["model"]["commands"]["advance"] = {"params": {}}
        if change == "removed":
            del peer["model"]["commands"]["increment"]
    async with asyncio.timeout(2):
        while driver._connected:
            await asyncio.sleep(.01)
    assert driver.state.get("device.equipment.counter") is None
    with pytest.raises(ConnectionError, match="connection must be restored"):
        await driver.send_command("increment")
    assert len(peer["commands"]) == 1
    if change == "protocol":
        with pytest.raises(ConnectionFaultError, match="unsupported-example"):
            await driver.connect()
        assert not driver._connected
    else:
        await driver.connect()
        assert driver._connected
        assert ("increment" in driver.DRIVER_INFO["commands"]) == (change == "additive")
        await driver.send_command("advance")
        assert peer["commands"][-1]["session"] == "second"
        assert len(peer["commands"]) == 2
    assert peer["descriptions"] == [("first", PROTOCOL), ("second", peer["protocol"])]


@pytest.mark.asyncio
async def test_a_product_whose_child_type_declares_no_readings_reconnects_after_a_restart(
        equipment_peer, monkeypatch):
    driver, peer = equipment_peer
    peer["model"]["child_entity_types"] = {"zone": {"label": "Zone"}}
    peer["children"] = [{"type": "zone", "id": 1, "state": {}}]
    monkeypatch.setitem(_DRIVER_REGISTRY, "openavc_equipment", EquipmentDriver)
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    manager = DeviceManager(state, events)
    try:
        await manager.add_device({"id": "amp", "driver": "openavc_equipment", "name": "Amp",
                                  "config": dict(driver.config)})
        assert state.get("device.amp.connected") is True
        peer["session"] = "second"
        async with asyncio.timeout(10):
            while len(peer["descriptions"]) < 2 or not state.get("device.amp.connected"):
                await asyncio.sleep(.05)
    finally:
        await manager.disconnect_all()
    assert peer["descriptions"] == [("first", PROTOCOL), ("second", PROTOCOL)]


@pytest.mark.asyncio
async def test_session_change_during_initial_description_refuses_connection(equipment_peer):
    driver, peer = equipment_peer
    peer["snapshot_session"] = "different-from-description"
    with pytest.raises(ConnectionError, match="equipment restarted"):
        await driver.connect()
    assert not driver._connected
    assert peer["commands"] == []


@pytest.mark.asyncio
async def test_a_command_that_completed_stays_completed_when_the_product_restarts_after_it(
        equipment_peer):
    """The product finished the command, then restarted before the refresh that
    follows it. The command still answers completed; the restart reconnects."""
    driver, peer = equipment_peer
    await driver.connect()
    peer["restart_after_command"] = True
    result = await driver.send_command("increment")
    assert result["outcome"] == "completed"
    assert len(peer["commands"]) == 1
    peer["restart_after_command"] = False
    # The poll meets the new session and stops trusting the old capabilities.
    async with asyncio.timeout(2):
        while driver._connected:
            await asyncio.sleep(.01)
    await driver.connect()
    assert peer["descriptions"] == [("first", PROTOCOL), ("second", PROTOCOL)]


@pytest.mark.asyncio
async def test_a_command_that_finishes_after_the_connection_dropped_leaves_the_product_offline(
        equipment_peer):
    """The poll lost the product while a command waited for its outcome, and
    the command finished after. Nothing polls the product now and the
    reconnect reads it afresh, so it stays offline with its readings cleared."""
    driver, peer = equipment_peer
    await driver.connect()
    peer["outcome"] = "pending"
    command = asyncio.create_task(driver.send_command("increment"))
    async with asyncio.timeout(2):
        while not peer["commands"]:
            await asyncio.sleep(.01)
    peer["snapshot_fails"] = True
    async with asyncio.timeout(2):
        while driver.get_state("connected"):
            await asyncio.sleep(.01)
    peer["snapshot_fails"] = False
    peer["outcome"] = "completed"

    result = await command

    assert result["outcome"] == "completed"
    assert driver.get_state("connected") is False
    assert driver.get_state("counter") is None


@contextlib.asynccontextmanager
async def _managed(driver, monkeypatch):
    """A device manager holding the peer's product as device 'amp'."""
    monkeypatch.setitem(_DRIVER_REGISTRY, "openavc_equipment", EquipmentDriver)
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    manager = DeviceManager(state, events)
    try:
        await manager.add_device({"id": "amp", "driver": "openavc_equipment", "name": "Amp",
                                  "config": dict(driver.config)})
        yield manager, state
    finally:
        await manager.disconnect_all()


@pytest.mark.asyncio
async def test_the_card_of_a_product_that_dropped_during_a_command_stays_offline(
        equipment_peer, monkeypatch):
    """The same drop through the device manager: the card keeps the reason
    the drop published, and connected stays False beside it until the
    reconnect dials the product again."""
    driver, peer = equipment_peer
    async with _managed(driver, monkeypatch) as (manager, state):
        peer["outcome"] = "pending"
        command = asyncio.create_task(manager.send_command("amp", "increment"))
        async with asyncio.timeout(2):
            while not peer["commands"]:
                await asyncio.sleep(.01)
        peer["snapshot_fails"] = True
        async with asyncio.timeout(2):
            while state.get("device.amp.offline_reason") is None:
                await asyncio.sleep(.01)
        peer["snapshot_fails"] = False
        peer["outcome"] = "completed"

        await command

        assert state.get("device.amp.connected") is False
        assert state.get("device.amp.offline_reason") is not None


@pytest.mark.asyncio
async def test_a_model_the_sdk_builds_connects_with_nothing_named(equipment_peer, monkeypatch, caplog):
    """Everything the SDK's build serves is the equipment surface: its
    transport, settings and command requests included."""
    driver, peer = equipment_peer
    async with _managed(driver, monkeypatch) as (manager, state):
        assert state.get("device.amp.connected") is True
        assert "model_notices" not in manager.get_device_info("amp")
    assert not [r for r in caplog.records if "describes" in r.getMessage()]


@pytest.mark.asyncio
async def test_a_key_outside_the_equipment_surface_is_left_out_and_named(
        equipment_peer, monkeypatch):
    """A key the surface does not declare never reaches the device, and one
    whose value a check refuses (a routing block with no planes) never
    refuses the model."""
    driver, peer = equipment_peer
    peer["model"]["commands"]["increment"]["send"] = "INC"
    peer["model"]["web_ui"] = False
    peer["model"]["routing"] = {"planes": 5}
    async with _managed(driver, monkeypatch) as (manager, state):
        assert state.get("device.amp.connected") is True
        info = manager.get_device_info("amp")
        assert info["model_notices"] == [
            "This device describes settings OpenAVC does not use: "
            "commands.increment.send, web_ui, routing.",
        ]
        assert not {"web_ui", "routing"} & set(info["driver_info"])
        assert "send" not in info["driver_info"]["commands"]["increment"]
        await manager.send_command("amp", "increment")
        assert peer["commands"][-1]["command"] == "increment"


@pytest.mark.asyncio
async def test_the_mistakes_a_model_is_worked_around_for_are_named_once(
        equipment_peer, monkeypatch, caplog):
    """The fix is in the product's firmware, never in the integrator's hands:
    the device connects, the device page names what is wrong while the model
    says it, and the log says it once."""
    driver, peer = equipment_peer
    peer["model"]["state_variables"]["counter"] = {"type": "bool", "label": "Counter"}
    peer["model"]["push"] = {"type": "tcp_listner", "port": 0}
    async with _managed(driver, monkeypatch) as (manager, state):
        assert state.get("device.amp.connected") is True
        await manager.reconnect_device("amp")
        assert state.get("device.amp.connected") is True
        assert manager.get_device_info("amp")["model_notices"] == [
            "This device describes settings OpenAVC does not use: push.",
            "This device describes itself with mistakes OpenAVC works around: "
            "State variable 'counter': unknown type 'bool'; use 'boolean'.",
        ]
    said = [r.getMessage() for r in caplog.records if "describes" in r.getMessage()]
    assert len(said) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("refused, why", [
    ({"actions": [{"id": "go", "command": "nope"}]},
     "actions[0]: command 'nope' is not a declared command"),
    ({"state_variables": {"_sdk_model": {"type": "string", "label": "Model"}}},
     "state variable '_sdk_model' uses a name OpenAVC keeps for itself"),
    ({"commands": {"load": {"label": "Load", "params": {"show": {"type": "file"}}}}},
     "command 'load' takes or hands back a file, which equipment cannot declare"),
])
async def test_a_refused_model_says_why_on_the_device_card_and_connects_once_corrected(
        equipment_peer, monkeypatch, refused, why):
    driver, peer = equipment_peer
    corrected = copy.deepcopy(peer["model"])
    peer["model"].update(refused)
    async with _managed(driver, monkeypatch) as (manager, state):
        assert state.get("device.amp.connected") is False
        assert state.get("device.amp.offline_reason") == "no_response"
        assert state.get("device.amp.offline_detail") == (
            f"OpenAVC can't use how this product describes itself: {why}. "
            "Ask its manufacturer for firmware that corrects this."
        )
        # New firmware: the retry connects, with no one pressing Reconnect.
        peer["model"] = corrected
        async with asyncio.timeout(10):
            while not state.get("device.amp.connected"):
                await asyncio.sleep(.05)


@pytest.mark.asyncio
async def test_a_product_on_another_protocol_says_which_on_its_card_and_keeps_trying(
        equipment_peer, monkeypatch):
    driver, peer = equipment_peer
    peer["protocol"] = "openavc-device-9"
    async with _managed(driver, monkeypatch) as (_manager, state):
        async with asyncio.timeout(10):
            while len(peer["descriptions"]) < 2:
                await asyncio.sleep(.05)
        assert state.get("device.amp.offline_reason") == "no_response"
        assert state.get("device.amp.offline_detail") == (
            f"This product uses device protocol 'openavc-device-9', and this OpenAVC uses "
            f"'{PROTOCOL}'. Update the product's firmware or OpenAVC so the two match."
        )


@pytest.mark.asyncio
async def test_a_different_unit_at_the_address_is_named_on_the_card_at_every_try(
        equipment_peer, monkeypatch):
    """The poll meets it first, then every reconnect's description: the card
    names both units each time, never a dropped connection."""
    driver, peer = equipment_peer
    # Unit IDs clear of the fixture's username, which the card masks.
    peer["identity"] = "unit-a"
    async with _managed(driver, monkeypatch) as (_manager, state):
        assert state.get("device.amp.connected") is True
        peer["identity"] = "unit-b"
        async with asyncio.timeout(10):
            while len(peer["descriptions"]) < 3:
                await asyncio.sleep(.05)
        assert state.get("device.amp.connected") is False
        assert state.get("device.amp.offline_reason") == "no_response"
        assert state.get("device.amp.offline_detail") == (
            "A different unit answers at this address: Equipment ID 'unit-b', where this "
            "device connected to 'unit-a'. If the unit moved, correct its Host. If this unit "
            "replaced it, restart OpenAVC to connect to it."
        )
    # What a restart does: the device built again from its saved settings,
    # which hold no unit, connects to the one that answers.
    async with _managed(driver, monkeypatch) as (_manager, state):
        assert state.get("device.amp.connected") is True
        assert state.get("device.amp._sdk_identity") == "unit-b"
