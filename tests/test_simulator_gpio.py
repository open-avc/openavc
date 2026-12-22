"""A GPIO device in simulation: the transport against the simulator's GPIO
server over loopback, as a simulated device runs.

The driver's side claims lines; the card shows each one as it is claimed; an
input the integrator flips reaches the driver at once; an output the driver
sets shows on the card.
"""

from __future__ import annotations

import asyncio

import pytest

from openavc.core.connection_fault import ConnectionFaultError
from openavc.simulator.gpio_simulator import GPIOSimulator, line_key, line_of_key
from openavc.transport.gpio import GPIOTransport


class AcmeIOSimulator(GPIOSimulator):
    SIMULATOR_INFO = {"driver_id": "acme_io", "name": "Acme IO", "transport": "gpio"}
    LINE_LABELS = {17: "Door contact"}


@pytest.fixture
async def device():
    simulator = AcmeIOSimulator("acme_io_1")
    changes: list[tuple[str, dict]] = []
    simulator.add_change_listener(lambda kind, data: changes.append((kind, data)))
    await simulator.start(0)
    transport = await GPIOTransport.create(chip="/dev/gpiochip0", host="127.0.0.1", port=simulator.port)
    yield simulator, transport, changes
    await transport.close()
    await simulator.stop()


async def _until(predicate, seconds: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while not predicate():
        assert asyncio.get_running_loop().time() < deadline, "timed out"
        await asyncio.sleep(0.01)


async def test_an_input_the_integrator_flips_reaches_the_driver(device):
    simulator, transport, _ = device
    heard: list[tuple[int, bool]] = []
    assert await transport.watch_input(17, lambda line, value: heard.append((line, value))) is False

    simulator.set_state(line_key(17), True)
    await _until(lambda: heard)

    assert heard == [(17, True)]
    assert transport.read(17) is True


async def test_an_output_the_driver_sets_shows_on_the_card(device):
    simulator, transport, _ = device
    await transport.claim_output(27, initial=True)
    assert simulator.get_state(line_key(27)) is True

    await transport.set(27, False)
    assert simulator.get_state(line_key(27)) is False


async def test_each_line_appears_on_the_card_as_it_is_claimed(device):
    simulator, transport, changes = device
    assert simulator.to_info_dict()["controls"] == []

    await transport.watch_input(17, lambda line, value: None)
    await transport.claim_output(27)

    expected = [
        {"type": "toggle", "key": "line_17", "label": "Door contact (input)"},
        {"type": "indicator", "key": "line_27", "label": "Line 27 (output)", "color_map": {"true": "#22c55e"}},
    ]
    assert simulator.to_info_dict()["controls"] == expected
    assert simulator.to_info_dict()["push_state"] is True
    told = [data for kind, data in changes if kind == "controls"]
    assert told[-1] == {"device_id": "acme_io_1", "controls": expected}


async def test_a_line_claimed_twice_is_refused_as_busy(device):
    _, transport, _ = device
    await transport.claim_output(27)
    with pytest.raises(ConnectionFaultError, match="is in use by another program or another device"):
        await transport.watch_input(27, lambda line, value: None)


async def test_a_line_the_simulated_chip_does_not_have_is_refused(device):
    _, transport, _ = device
    with pytest.raises(ConnectionFaultError, match="has no line 1024") as caught:
        await transport.claim_output(1024)
    assert caught.value.fault_code == "invalid_config"


async def test_a_released_line_leaves_the_card(device):
    simulator, transport, _ = device
    await transport.claim_output(27)
    await transport.release(27)

    assert simulator.to_info_dict()["controls"] == []


async def test_a_driver_that_connects_again_claims_its_lines_again(device):
    simulator, transport, _ = device
    await transport.claim_output(27, initial=True)
    await transport.close()

    again = await GPIOTransport.create(chip="/dev/gpiochip0", host="127.0.0.1", port=simulator.port)
    await again.claim_output(27, initial=True)
    assert simulator.get_state(line_key(27)) is True
    await again.close()


async def test_the_simulator_stopping_tells_the_driver(device):
    simulator, transport, _ = device
    dropped: list[str] = []
    transport._on_disconnect = lambda: dropped.append("lost")
    await transport.watch_input(17, lambda line, value: None)

    await simulator.stop()
    await _until(lambda: dropped)

    assert transport.connected is False


def test_a_line_key_names_its_line():
    assert line_of_key(line_key(17)) == 17
    assert line_of_key("power") is None
    assert line_of_key("line_") is None


def test_the_card_offers_no_capacity_or_connections_setting():
    info = AcmeIOSimulator("acme_io_1").to_info_dict()
    assert (info["capacity"], info["single_client"]) == (None, None)
