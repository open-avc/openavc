"""The project format's 0.19.0 step: a condition's value that names a key.

From 0.19.0 a condition's value starting with ``$`` (``$var.wanted``) compares
with what that key holds, at a macro step's Skip If, a Conditional and a Wait
Until, a trigger's conditions and a State Change trigger's own value, and a
control's ``visible_when`` (``condition_eval.read_value``). Before 0.19.0 it
was compared as the text, so ``label == $50`` held while the label read "$50".

Nothing in a project moves, since the step cannot tell a value written as text
from one written as a key on a release that did not read one. It names each
such condition in a note for the Programmer's notice, and the version records
which meaning the project was written against: a 0.19.0 project opened on a
platform that reads the value as text takes the other branch there, as
0.14.0's press context does. An operator that reads no value, and a trigger
that fires on any change, mean what they did and are not named.

``core/project_migration.py`` runs it in its chain. The names are the step's
own, as they stood at 0.19.0, for the reason that module gives.
"""

from __future__ import annotations

from collections.abc import Iterator

from openavc.core.box_migration import element_places_0_17
from openavc.core.event_migration import Place0_18, dicts_0_18, elements_0_18, macro_place_0_18, steps_0_18
from openavc.core.project_update import MigrationNotes

# The operators that read no value at 0.19.0.
_VALUELESS_0_19 = ("truthy", "falsy")
# The step whose own condition is read, by its action, and what it is called.
_CONDITION_STEPS_0_19 = {"conditional": "Conditional", "wait_until": "Wait Until"}


def migrate_0_18_to_0_19(data: dict, notes: MigrationNotes | None = None) -> dict:
    """Migrate from 0.18.0 to 0.19.0: a version stamp, and a note for each
    condition value that now names a key (this module's docstring)."""
    notes = MigrationNotes() if notes is None else notes
    for macro in dicts_0_18(data.get("macros")):
        _note_all_0_19(_step_conditions_0_19(macro), Place0_18(macro_place_0_18(macro)), notes)
        for trigger in dicts_0_18(macro.get("triggers")):
            place = Place0_18(f"{macro_place_0_18(macro)} > {trigger.get('id', '')}")
            _note_all_0_19(_trigger_conditions_0_19(trigger), place, notes)
    places = element_places_0_17(data.get("ui"))
    for el in elements_0_18(data.get("ui")):
        page, page_id = places.get(id(el), ("", ""))
        element_id = str(el.get("id", ""))
        place = Place0_18(f"{page} > {element_id}", page_id, element_id)
        _note_all_0_19(_control_conditions_0_19(el), place, notes)
    data["openavc_version"] = "0.19.0"
    return data


def _step_conditions_0_19(macro: dict) -> Iterator[tuple[str, object]]:
    """Each condition in a macro's steps, with what the note calls it."""
    for label, step in steps_0_18(macro.get("steps"), "Step"):
        yield f"{label} (Skip If)", step.get("skip_if")
        own = _CONDITION_STEPS_0_19.get(str(step.get("action")))
        if own:
            yield f"{label} ({own})", step.get("condition")


def _trigger_conditions_0_19(trigger: dict) -> Iterator[tuple[str, object]]:
    """A State Change trigger's own test, unless it fires on any change (an
    operator left out does), then its conditions."""
    operator = trigger.get("state_operator")
    if trigger.get("type") == "state_change" and operator not in (None, "", "any"):
        yield "The trigger's value", {
            "key": trigger.get("state_key"), "operator": operator, "value": trigger.get("state_value"),
        }
    for i, condition in enumerate(dicts_0_18(trigger.get("conditions"))):
        yield f"Condition {i + 1}", condition


def _control_conditions_0_19(el: dict) -> Iterator[tuple[str, object]]:
    """Each condition in a control's ``visible_when``: its own, then its groups'."""
    bindings = el.get("bindings")
    show = bindings.get("show") if isinstance(bindings, dict) else None
    block = show.get("visible_when") if isinstance(show, dict) else None
    if isinstance(block, dict):
        for condition in (block, *dicts_0_18(block.get("all")), *dicts_0_18(block.get("any"))):
            yield "Visible when", condition


def _note_all_0_19(
    conditions: Iterator[tuple[str, object]], place: Place0_18, notes: MigrationNotes,
) -> None:
    for what, condition in conditions:
        value = _names_a_key_0_19(condition)
        if value is not None:
            notes.found(
                f"{what} compares with '{value}', which now {_meaning_0_19(value[1:])}. Before this "
                f"update it was compared as text. To match the text itself, keep it in a variable "
                f"and name that variable here ('$var.<name>').",
                place.location, page_id=place.page_id, element_id=place.element_id,
            )


def _names_a_key_0_19(condition: object) -> str | None:
    """The value of a condition that is read and now names a key, else None."""
    if not isinstance(condition, dict) or condition.get("key") in (None, ""):
        return None
    value = condition.get("value")
    if condition.get("operator") in _VALUELESS_0_19 or not isinstance(value, str):
        return None
    return value if value.startswith("$") else None


def _meaning_0_19(key: str) -> str:
    if not key:
        return "names a key and has none after it, so there is no value to compare with"
    return f"means the value of the key '{key}'"
