"""The simulator check names a hand-written simulator that skips the range.

Platform test: invented driver ("acme_widget"), no real device.

A simulated device holds a number to its driver's declared range in
``set_state`` (``BaseSimulator``). A hand-written simulator skips that when it
writes straight into ``self._state``, or overrides ``set_state`` without
calling the base's, so ``python -m openavc.simulator.validate`` says so, read
from the simulator's source as the rest of its checks are.
"""

from __future__ import annotations

from pathlib import Path

from openavc.simulator.validate import validate_python_driver

_DRIVER = (
    "class AcmeWidgetDriver:\n"
    "    DRIVER_INFO = {\n"
    "        'id': 'acme_widget',\n"
    "        'name': 'Acme Widget',\n"
    "        'transport': 'tcp',\n"
    "        'state_variables': {\n"
    "            'volume': {'type': 'integer', 'label': 'Volume', 'min': 0, 'max': 100},\n"
    "            'name': {'type': 'string', 'label': 'Name'},\n"
    "        },\n"
    "        'child_entity_types': {\n"
    "            'zone': {'label': 'Zone', 'state_variables': {\n"
    "                'level': {'type': 'number', 'label': 'Level', 'min': -80},\n"
    "            }},\n"
    "        },\n"
    "        'commands': {},\n"
    "    }\n"
)

_HEAD = (
    "from openavc.simulator.tcp_simulator import TCPSimulator\n\n"
    "class AcmeWidgetSimulator(TCPSimulator):\n"
    "    SIMULATOR_INFO = {\n"
    "        'driver_id': 'acme_widget',\n"
    "        'name': 'Acme Widget',\n"
    "        'transport': 'tcp',\n"
    "        'initial_state': {'volume': 50, 'name': 'w'},\n"
    "    }\n\n"
)


def _validate(tmp_path: Path, body: str, driver: str = _DRIVER):
    (tmp_path / "acme_widget.py").write_text(driver, encoding="utf-8")
    (tmp_path / "acme_widget_sim.py").write_text(_HEAD + body, encoding="utf-8")
    result = validate_python_driver(tmp_path / "acme_widget.py")
    return [i for i in result.issues if i.check == "state_writes"]


def test_a_direct_write_of_a_ranged_key_is_a_warning(tmp_path):
    found = _validate(tmp_path, (
        "    def handle_command(self, data):\n"
        "        self._state['volume'] = int(data)\n"
        "        return b'OK'\n"
    ))

    assert [i.severity for i in found] == ["warning"]
    message = found[0].message
    assert "'volume'" in message and "line 12" in message
    assert "0 to 100" in message
    assert "self.set_state" in message


def test_every_way_of_writing_past_set_state_is_named(tmp_path):
    found = _validate(tmp_path, (
        "    def handle_command(self, data):\n"
        "        self._state['volume'] += 1\n"
        "        self._state.update({'volume': 5})\n"
        "        self._state.update(volume=6)\n"
        "        self._state.setdefault('volume', 7)\n"
        "        self._state.__setitem__('volume', 8)\n"
        "        self._state['zone.1.level'] = -90\n"
        "        return b'OK'\n"
    ))

    assert [i.severity for i in found] == ["warning"] * 6
    assert "'zone.1.level'" in found[-1].message
    assert "at least -80" in found[-1].message


def test_a_key_with_no_declared_range_is_not_named(tmp_path):
    found = _validate(tmp_path, (
        "    def handle_command(self, data):\n"
        "        self._state['name'] = data.decode()\n"
        "        self._state['firmware'] = '1.0'\n"
        "        return b'OK'\n"
    ))

    assert found == []


def test_a_seed_written_in_init_is_not_named(tmp_path):
    found = _validate(tmp_path, (
        "    def __init__(self, device_id, config=None):\n"
        "        super().__init__(device_id, config)\n"
        "        self._state['volume'] = 127\n\n"
        "    def handle_command(self, data):\n"
        "        return None\n"
    ))

    assert found == []


def test_a_computed_key_says_it_could_not_be_checked(tmp_path):
    found = _validate(tmp_path, (
        "    def handle_command(self, data):\n"
        "        key = data.decode()\n"
        "        self._state[key] = 1\n"
        "        self._state[f'zone.{key}.level'] = 2\n"
        "        return b'OK'\n"
    ))

    assert [i.severity for i in found] == ["info"]
    assert "lines 13, 14" in found[0].message
    assert "could not be checked" in found[0].message


def test_computed_state_variables_say_they_could_not_be_checked(tmp_path):
    driver = _DRIVER.replace(
        "        'state_variables': {\n"
        "            'volume': {'type': 'integer', 'label': 'Volume', 'min': 0, 'max': 100},\n"
        "            'name': {'type': 'string', 'label': 'Name'},\n"
        "        },\n",
        "        'state_variables': dict(VARIABLES),\n",
    )
    found = _validate(tmp_path, (
        "    def handle_command(self, data):\n"
        "        self._state['volume'] = int(data)\n"
        "        return b'OK'\n"
    ), driver=driver)

    assert [i.severity for i in found] == ["info"]
    assert "computed" in found[0].message and "line 12" in found[0].message


def test_a_set_state_override_without_the_base_s_is_a_warning(tmp_path):
    found = _validate(tmp_path, (
        "    def set_state(self, key, value):\n"
        "        self._model[key] = value\n\n"
        "    def handle_command(self, data):\n"
        "        return None\n"
    ))

    assert [i.severity for i in found] == ["warning"]
    assert "AcmeWidgetSimulator.set_state" in found[0].message
    assert "super().set_state" in found[0].message


def test_a_set_state_override_that_calls_the_base_s_is_silent(tmp_path):
    found = _validate(tmp_path, (
        "    def set_state(self, key, value):\n"
        "        super().set_state(key, value)\n"
        "        self._model = self.get_state(key)\n\n"
        "    def handle_command(self, data):\n"
        "        self.set_state('volume', int(data))\n"
        "        return b'OK'\n"
    ))

    assert found == []
