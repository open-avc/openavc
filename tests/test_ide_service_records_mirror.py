"""The Programmer reads a service's record through one module, holding the server's names and states.

``core/runtime_services.py`` keeps one record per service beside the project
(``system.service.<name>.state``, ``.reason``, ``.since``). The Dashboard
draws a line for each through ``serviceRecords.ts``, and the cloud service's
system page runs that same file on the heartbeat's copy of the records. Its
name and state lists are the server's, in the server's order, so a service or
a state added on one side and not the other fails here.

Read with a regex rather than executed, like ``test_ide_presence_mirror.py``.
"""

from __future__ import annotations

import re
from pathlib import Path

from openavc.core.runtime_services import SERVICE_STATES, SERVICES

REPO = Path(__file__).resolve().parents[1]
READER = REPO / "openavc" / "web" / "programmer" / "src" / "components" / "shared" / "serviceRecords.ts"


def _array(name: str) -> list[str]:
    src = READER.read_text(encoding="utf-8")
    match = re.search(r"export const " + name + r"\s*=\s*\[([^\]]*)\]", src)
    assert match, f"serviceRecords.ts has no {name} array"
    return re.findall(r'"([^"]+)"', match.group(1))


def _record_keys(name: str) -> list[str]:
    src = READER.read_text(encoding="utf-8")
    match = re.search(r"export const " + name + r"[^=]*=\s*\{([^}]*)\}", src)
    assert match, f"serviceRecords.ts has no {name} table"
    return re.findall(r"^\s*(\w+):", match.group(1), re.MULTILINE)


def test_the_names_are_the_servers_in_its_order() -> None:
    assert _array("SERVICE_NAMES") == list(SERVICES)


def test_the_states_are_the_servers_in_its_order() -> None:
    assert _array("SERVICE_STATES") == list(SERVICE_STATES)


def test_every_service_has_a_label_and_every_state_a_word_and_a_tone() -> None:
    assert sorted(_record_keys("SERVICE_LABEL")) == sorted(SERVICES)
    assert sorted(_record_keys("SERVICE_STATE_WORD")) == sorted(SERVICE_STATES)
    assert sorted(_record_keys("SERVICE_TONE")) == sorted(SERVICE_STATES)


def test_the_reader_imports_nothing() -> None:
    """The cloud service runs the file as it stands, outside the Programmer."""
    assert not re.search(r"^\s*import\b", READER.read_text(encoding="utf-8"), re.MULTILINE)
