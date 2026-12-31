"""What runs a script in a collection, said beside it before it is added."""

from __future__ import annotations

from openavc.core.collection_calls import runs_of
from openavc.core.collection_file import Collection, CollectionScript
from openavc.core.project_loader import MacroConfig, UIPage
from tests.collection_helpers import control, press

SOURCE = '''from openavc import devices, on_event, on_state_change


@on_event("custom.ready")
@on_state_change("device.mixer.power")
async def follow(event):
    pass


async def quiet(event):
    pass


def helper():
    pass
'''


def _call(function: str) -> dict:
    return {"action": "script.call", "script": "room", "function": function}


def test_each_control_step_and_function_of_its_own_is_a_line():
    held = Collection(
        name="Night",
        controls=UIPage.model_validate({"id": "controls", "name": "", "elements": [
            control("mute", bindings=press(_call("quiet"))), control("lamp", bindings=press({"action": "macro", "macro": "night"}))]}),
        macros=[MacroConfig.model_validate({"id": "night", "name": "Night", "steps": [{"action": "delay", "seconds": 1}, _call("quiet")]})],
        scripts={"room": CollectionScript(source=SOURCE), "alone": CollectionScript(source="x = 1\n")},
    )
    assert runs_of(held) == {
        "room": [
            "follow runs by itself on the event custom.ready.",
            "follow runs by itself when device.mixer.power changes.",
            "Mute runs quiet.",
            "Night (step 2) runs quiet.",
        ],
        "alone": [],
    }
