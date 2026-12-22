"""A project saved while a simulation starts or stops leaves no device on the
wrong side.

A save's devices come up in a round of their own, whose first step points
simulated devices at the simulator. Asked while Stop Simulation was handing the
devices back, that step moved them to the simulator again, which then exited:
simulation read off, and every device stayed offline on a closed local port
until the server restarted. Asked while a simulation was still starting, the
step was skipped, so a device added then was dialed at its real address and
stayed there under a simulation that said it covered every device.
"""

from __future__ import annotations

import asyncio

import pytest

from tests.test_simulation_restart import _DialRecorder, _boot, _real, _simulated, rig  # noqa: F401
from tests.test_simulation_stop_during_start import _assert_stopped, _hold_the_spawn, _until


def _add_device(eng, i: int):
    def add(project):
        added = project.devices[0].model_copy(deep=True)
        added.id, added.name = f"d{i}", f"Device {i}"
        added.config = {**added.config, "host": f"10.0.0.{i}"}
        project.devices.append(added)
    return eng.apply_project_edit(add)


@pytest.mark.asyncio
async def test_a_round_asked_for_while_a_stop_reconnects_the_devices_leaves_them_on_their_own(
    rig, monkeypatch,  # noqa: F811
):
    eng = await _boot(rig)
    try:
        await eng.simulation.start()
        await eng.wait_for_device_bringup()
        released = asyncio.Event()
        connect = _DialRecorder.connect

        async def slow_to_answer(self):
            await connect(self)
            if self.config.get("host") != "127.0.0.1":
                await released.wait()

        monkeypatch.setattr(_DialRecorder, "connect", slow_to_answer)
        _DialRecorder.attempts.clear()
        stop = asyncio.ensure_future(eng.simulation.stop())
        await _until(lambda: _real(1) in _DialRecorder.attempts)

        eng._schedule_device_bringup()
        for _ in range(20):
            await asyncio.sleep(0)
        released.set()
        await asyncio.wait_for(stop, 10)
        await eng.wait_for_device_bringup()

        _assert_stopped(rig, eng)
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_a_device_added_while_a_simulation_starts_joins_it(rig, monkeypatch):  # noqa: F811
    eng = await _boot(rig)
    try:
        released = _hold_the_spawn(rig, monkeypatch)
        start = asyncio.ensure_future(eng.simulation.start())
        await _until(lambda: rig.spawn_waiting)

        await _add_device(eng, 3)
        await eng.wait_for_device_bringup()
        released.set()
        await asyncio.wait_for(start, 10)
        await eng.wait_for_device_bringup()

        assert eng.simulation.is_redirected("d3")
        last = [attempt for attempt in _DialRecorder.attempts if attempt[0] == "d3"][-1]
        assert last == _simulated(3)
    finally:
        await eng.stop()
