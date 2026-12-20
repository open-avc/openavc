"""What the Simulator UI is told about a generated device: the control each of
its state variables gets, and the children section of its card.

The rules worth knowing before changing anything here:

* **The server picks a variable's control; the UI picks a child's.** A flat
  variable arrives as a finished control (slider, toggle, select, power,
  indicator). A child property arrives as its declared shape (``prop_defs``)
  and ``ChildEntitiesPanel.tsx`` in ``web/simulator`` decides how to draw it,
  with its own step for a fader.
* **An invented slider step stays under 500 stops** (``slider_step``); a step
  the driver declares is used as written.
* **A child's name**: its project label, else the type's ``instances.label``
  with ``{id}`` filled in, else the type's label and the id. A project label is
  keyed by the padded id the platform uses, read through the type's id_format
  to find the roster's unpadded one (``child_roster.roster_id``): an integer
  type's ``"001"`` is child 1, a text type's ``"001"`` stays ``"001"``.
"""

from __future__ import annotations

from typing import Any, Callable, NamedTuple

from openavc.drivers.spec import value_type_traits_or_text
from openavc.drivers.usable_number import number_value
from openavc.simulator.child_roster import roster_id

#: A slider never gets more stops than this from a step the simulator invents.
MAX_STOPS = 500


def variable_control(key: str, var_def: dict, var_type: str, label: str) -> dict:
    """The control a state variable of ``var_type`` gets on the device card:
    the value type table's ``control`` for it, a slider stepping by whole
    numbers unless the type is ``real``. A type with no row is drawn as the
    text it reads as."""
    traits = value_type_traits_or_text(var_type)
    if traits.control == "slider":
        return _slider_or_indicator(key, var_def, label, integral=not traits.real)
    if traits.control == "toggle":
        return {"type": "toggle", "key": key, "label": label}
    if traits.control == "choice":
        return _enum_control(key, var_def, label)
    return _indicator(key, label)


def _indicator(key: str, label: str) -> dict:
    return {"type": "indicator", "key": key, "label": label}


def _slider_or_indicator(key: str, var_def: dict, label: str, *, integral: bool) -> dict:
    """A slider over a declared range; without both bounds, each a usable
    number (``number_value``: not an infinity, NaN or a boolean), an
    indicator. The loader names such a bound and still loads the driver."""
    v_min = var_def.get("min")
    v_max = var_def.get("max")
    if number_value(v_min) is None or number_value(v_max) is None:
        return _indicator(key, label)
    ctl = {"type": "slider", "key": key, "label": label,
           "min": v_min, "max": v_max,
           "step": slider_step(v_min, v_max, var_def.get("step"), integral=integral)}
    if var_def.get("unit"):
        ctl["unit"] = var_def["unit"]
    return ctl


def _enum_control(key: str, var_def: dict, label: str) -> dict:
    """``power`` is the card's power switch; any other enum with values a
    select, and one with none an indicator."""
    options, labels = choice_options(var_def.get("values"))
    if key == "power":
        return {"type": "power", "key": key}
    if not options:
        return _indicator(key, label)
    select = {"type": "select", "key": key, "label": label, "options": options}
    return {**select, "labels": labels} if labels else select


def choice_options(values: Any) -> tuple[list, dict[str, str]]:
    """A ``values:`` list as the values a control sets, each as declared, and
    the label of each choice that carries one, keyed by its value as text. A
    ``{value, label}`` entry's value is the choice; one with no value is none."""
    choices = [_choice(entry) for entry in (values if isinstance(values, list) else [])]
    kept = [choice for choice in choices if choice is not None]
    return [value for value, _ in kept], {str(value): label for value, label in kept if label}


def _choice(entry: Any) -> tuple[Any, str | None] | None:
    """One ``values:`` entry as (value, label), or None for a mapping with no value."""
    if not isinstance(entry, dict):
        return entry, None
    if "value" not in entry:
        return None
    label = entry.get("label")
    return entry["value"], str(label) if label else None


def slider_step(v_min: float, v_max: float, declared, integral: bool):
    """The step for an auto-generated slider, when the driver names none.

    A declared step is the author's call and is returned untouched. What is
    left is the step WE invent, and inventing 0.1 for every number was
    wrong in a way that only shows up on a real driver: an amplifier
    reporting AC line voltage over 0-300 V got 3000 stops, and its power
    draw over 0-5000 W got 50,000. A range input fires a change per pixel
    of travel, so those became a control that could not be placed and a
    flood of writes on the way.

    So pick the finest step off a 1/2/5 ladder that keeps the slider under
    MAX_STOPS. 0-300 V lands on 1 V, 0-5000 W on 10 W, -80-0 dBFS on 0.5 dB
    -- each the resolution a person would have chosen. Integers never go
    below 1. Exactness is not lost: the readout beside the slider is
    typeable, which is where an exact 440 Hz comes from.
    """
    if isinstance(declared, (int, float)) and not isinstance(declared, bool):
        return declared
    span = float(v_max) - float(v_min)
    if span <= 0:
        return 1 if integral else 0.1
    for step in _ladder(integral):
        if span / step <= MAX_STOPS:
            # Keep integer ranges on integer steps, and trim binary float
            # dust (3 * 0.1 is not 0.3) so the value that reaches the UI is
            # the one written here.
            return int(step) if integral or step >= 1 else round(step, 10)
    return int(span) or 1


def _ladder(integral: bool):
    """1, 2 and 5 at each power of ten, finest first: from 0.01, or from 1 for
    an integer, up to 5 * 10**9."""
    for exp in range(0 if integral else -2, 10):
        for mult in (1, 2, 5):
            yield mult * (10 ** exp)


def children_info(
    roster: dict[str, list[str]],
    child_types: dict[str, dict],
    child_vars: Callable[[str], dict[str, dict]],
    project_children: dict[str, dict[str, dict]],
) -> dict[str, Any]:
    """The card's children section: each child type in the roster with its
    label, its children by name, and its properties' declared shapes."""
    children: dict[str, Any] = {}
    for ctype, ids in roster.items():
        tdef = child_types.get(ctype) or {}
        cvars = child_vars(ctype)
        names = _ChildNames.of(ctype, tdef, project_children.get(ctype) or {})
        children[ctype] = {
            "label": names.type_label,
            "entries": [names.entry(cid) for cid in ids],
            "props": list(cvars.keys()),
            # The declared shape of each property, so the UI can draw a mute
            # as a switch instead of a box you type "true" into. `props` stays
            # as it is -- it is the key list the device panel uses to tell
            # child state from device state.
            "prop_defs": {name: prop_def(cdef) for name, cdef in cvars.items()},
        }
    return children


class _ChildNames(NamedTuple):
    """How one child type's children are named on the card."""

    type_label: str
    template: str | None
    project: dict[str, str]

    @classmethod
    def of(cls, ctype: str, tdef: dict, project_entries: dict) -> _ChildNames:
        inst = tdef.get("instances") if isinstance(tdef.get("instances"), dict) else {}
        template = inst.get("label") if isinstance(inst.get("label"), str) else None
        type_label = tdef.get("label") or ctype.replace("_", " ").title()
        return cls(type_label, template, _project_labels(tdef, project_entries))

    def entry(self, cid: str) -> dict:
        """The project's label, else the type's template, else type and id."""
        label = self.project.get(cid)
        if not label and self.template:
            label = self.template.replace("{id}", cid)
        return {"id": cid, "label": label or f"{self.type_label} {cid}"}


def _project_labels(tdef: dict, entries: dict[str, Any]) -> dict[str, str]:
    """The project's labels for one child type, keyed by the roster's id
    (``child_roster.roster_id``, the rule the roster adds project children
    by), so a text id ``"001"`` keeps its label and an integer type's ``"001"``
    labels child 1."""
    labels: dict[str, str] = {}
    for pid, meta in entries.items():
        label = meta.get("label") if isinstance(meta, dict) else None
        if not label:
            continue
        labels[roster_id(tdef, pid)] = str(label)
    return labels


#: The declared fields a child property's shape carries after its type.
_PROP_FIELDS = ("label", "min", "max", "step", "unit", "values")


def prop_def(cdef: dict | None) -> dict:
    """A child property's declared shape, the fields it leaves out omitted. An
    enum's choices go as their values, with the labels any of them carry."""
    fields = cdef or {}
    shape = {"type": fields.get("type", "string"), **{k: fields.get(k) for k in _PROP_FIELDS}}
    if "values" in fields:
        options, labels = choice_options(fields["values"])
        shape.update(values=[str(v) for v in options] or None, labels=labels or None)
    return {k: v for k, v in shape.items() if v is not None}
