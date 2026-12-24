"""How a generated simulator reads one driver command into its handler.

``yaml_auto`` builds a ``CommandHandler`` (command_handler.py) for each
command in the driver's ``commands:`` section from the pattern its send
template inverts to (``send_templates.send_regex``) and what the command does,
read here: as it declares itself (``sets:`` / ``query_for:``), or, when it
declares neither, from its parameter names and its own name
(``command_names``). Either way each parameter reads the capture its
placeholder makes, in template order (``send_templates.send_param_groups``),
and a capture decodes back to the value the driver sent in the order
``CommandHandler.read_capture`` gives: the parameter's map, a format spec's
base, its scale and offset. A command carrying exactly one ``child_id``
parameter is addressed to that child (``ChildAddress``, which yaml_auto reads
from the driver's child types); without a capture for the id it routes flat.

It logs nothing and keeps no state beyond the one command it reads.
"""

from __future__ import annotations

import re
from typing import Any, NamedTuple

from openavc.drivers.compiled_protocol import param_conversion
from openavc.drivers.spec import bare_placeholder, value_type_traits_or_text
from openavc.drivers.truth_words import read_truth
from openavc.simulator.command_handler import CommandHandler
from openavc.simulator.command_names import infer_state_var, name_switch
from openavc.simulator.enum_choices import choice_options
from openavc.simulator.send_templates import send_param_groups, send_param_specs, spec_int_base


class ChildAddress(NamedTuple):
    """The child a command addresses: its one child_id param, that param's
    child type, the wire -> local id map, the type's variables, and the keys
    a declared ``sets:`` or ``query_for`` may name as the child's: those
    variables and the properties every child has, as the checker reads them
    (``declared_names.child_writable_props``)."""

    param_name: str | None
    child_type: str | None
    wire_map: dict[str, str] | None
    child_vars: dict[str, dict]
    writable: frozenset[str]


def infers_nothing(handler: CommandHandler) -> bool:
    """A handler read as writing nothing and reporting nothing."""
    return not handler.state_changes and not handler.response_var


class CommandRead:
    """What one command does, as it is read: the child it addresses, which
    capture writes which variable and how each capture decodes, and the
    variable its reply reports."""

    def __init__(self, send_template: str, params: Any, address: ChildAddress) -> None:
        self.send_template = send_template
        self.params = params
        self.specs = send_param_specs(send_template, params)
        self.child_param_name = address.param_name
        self.child_type = address.child_type
        self.child_wire_map = address.wire_map
        self.child_vars = address.child_vars
        self.child_writable = address.writable
        self.child_id_group = 0
        self.state_changes: dict[str, Any] = {}
        self.child_state_keys: set[str] = set()
        self.response_var: str | None = None
        self.response_is_child = False
        self.group_bases: dict[int, int] = {}
        self.group_conversions: dict[int, dict] = {}
        self.group_value_maps: dict[int, dict] = {}

    def read(self, cmd_name: str, cmd_def: dict, state_vars: dict[str, Any]) -> None:
        """Read the command as it declares itself, or by its names when it
        declares nothing. ``state_vars`` is the driver's own variables, each
        with its declaration."""
        if isinstance(cmd_def.get("sets"), dict) or cmd_def.get("query_for"):
            self.read_declared(cmd_def)
        else:
            self.read_from_names(cmd_name, state_vars)

    def handler(self, name: str, pattern: re.Pattern) -> CommandHandler:
        """The handler, with no child routing when no capture holds the
        child id: a child-addressed handler needs the id capture to route
        by, so without it the child's own writes are dropped and the rest
        behaves as a plain command."""
        if not self.child_id_group:
            self._drop_child_routing()
        routes_child = self.child_state_keys or self.response_is_child
        return CommandHandler(
            name=name,
            pattern=pattern,
            state_changes=self.state_changes,
            response_var=self.response_var,
            group_bases=self.group_bases,
            group_conversions=self.group_conversions,
            group_value_maps=self.group_value_maps,
            child_type=self.child_type if routes_child else None,
            child_id_group=self.child_id_group,
            child_wire_map=self.child_wire_map,
            child_state_keys=self.child_state_keys,
            response_is_child=self.response_is_child,
        )

    def _drop_child_routing(self) -> None:
        self.child_type = None
        self.child_wire_map = None
        if not self.child_state_keys:
            return
        for var_name in self.child_state_keys:
            self.state_changes.pop(var_name, None)
        self.child_state_keys = set()
        self.response_is_child = False

    def _decode_captures(self, group_of: dict[str, int]) -> None:
        """How each param's capture decodes back to the value the driver
        sent: its ``map:`` read in reverse (the runtime sends the device's
        word for the value, ``map_word``; the addressed child's id goes
        through ``child_wire_map`` instead), a non-decimal format spec's
        base (``{level:02X}`` put hex on the wire) and the param's scale /
        offset. ``group_of`` names each param's capture; a param with none,
        or declared as no mapping, decodes nothing."""
        for param_name, param_def in self.params.items():
            group = group_of.get(param_name)
            if group is not None and isinstance(param_def, dict):
                self._decode_capture(group, param_name, param_def)

    def _decode_capture(self, group: int, param_name: str, param_def: dict) -> None:
        value_map = _value_map(param_def)
        if value_map and param_name != self.child_param_name:
            self.group_value_maps[group] = value_map
        if param_def.get("type", "string") in ("integer", "child_id"):
            base = spec_int_base(self.specs.get(param_name, ""))
            if base:
                self.group_bases[group] = base
        conversion = param_conversion(param_def)
        if conversion:
            self.group_conversions[group] = conversion

    # ── A command that declares what it does ──

    def read_declared(self, cmd_def: dict) -> None:
        """Wired exactly as authored, no name-guessing. Group indices come
        from placeholder order in the template (that's how send_regex
        numbers its captures)."""
        declared_sets = cmd_def.get("sets")
        declared_query_for = cmd_def.get("query_for")
        param_groups = send_param_groups(self.send_template, self.params)
        if self.child_param_name:
            self.child_id_group = param_groups.get(self.child_param_name, 0)
        self._decode_captures(param_groups)
        if isinstance(declared_sets, dict):
            for var_name, set_value in declared_sets.items():
                self._declared_set(var_name, set_value, param_groups)
        self.response_var = declared_query_for or next(iter(self.state_changes), None)
        self.response_is_child = bool(
            self.child_type
            and self.response_var is not None
            and self._reports_child_variable(declared_query_for)
        )

    def _declared_set(self, var_name: str, set_value: Any, param_groups: dict[str, int]) -> None:
        """One ``sets:`` entry: a ``{param}`` reference writes that param's
        capture, anything else is a literal."""
        # On a child-addressed command the child's own keys (its type's
        # variables and the properties every child has) win the name; flat
        # vars stay reachable for any other name.
        if self.child_type and var_name in self.child_writable:
            self.child_state_keys.add(var_name)
        ref = bare_placeholder(set_value)
        if ref is None:
            # Literal, wrapped so an integer literal can't be mistaken for a
            # capture-group index.
            self.state_changes[var_name] = ("literal", set_value)
            return
        group = param_groups.get(ref)
        if group:
            self.state_changes[var_name] = group  # capture group
        # An unresolvable "{param}" reference declares nothing (the
        # validator flags it at load).

    def _reports_child_variable(self, declared_query_for: Any) -> bool:
        if self.response_var in self.child_state_keys:
            return True
        return bool(declared_query_for) and self.response_var in self.child_writable

    # ── A command that declares nothing: read from its names ──

    def read_from_names(self, cmd_name: str, state_vars: dict[str, Any]) -> None:
        """A param named after a variable writes it (the addressed child
        type's variables first, flat second), else the command's own name
        says the variable it reports and what it sets. Each param reads the
        capture its placeholder makes (``send_param_groups``, template
        order, as a declared command's do); a param the template does not
        carry has none and writes nothing. Params are read in the order they
        are declared, which decides the reply variable."""
        param_groups = send_param_groups(self.send_template, self.params)
        self._decode_captures(param_groups)
        for param_name in self.params:
            group = param_groups.get(param_name)
            if group:
                self._param_by_name(param_name, group, state_vars)
        if not self.state_changes:
            # Also how a command with no params is read as a query for the
            # variable its name says.
            self._read_command_name(cmd_name, state_vars, param_groups)

    def _param_by_name(self, param_name: str, group: int, state_vars: dict[str, Any]) -> None:
        if param_name == self.child_param_name:
            self.child_id_group = group
            return
        is_child = bool(self.child_type) and param_name in self.child_vars
        if not is_child and param_name not in state_vars:
            return
        self.state_changes[param_name] = group  # capture group
        if is_child:
            self.child_state_keys.add(param_name)
        if not self.response_var:
            # Only a child variable marks the reply as the child's; a flat
            # one leaves it as it was (an earlier child variable named ""
            # left the reply variable falsy and the mark set).
            self.response_var = param_name
            if is_child:
                self.response_is_child = True

    def _read_command_name(
        self, cmd_name: str, state_vars: dict[str, Any], param_groups: dict[str, int]
    ) -> None:
        """What a command's name says it does: the variable it reports, and
        the value a switching word sets (``_switched_to``), nothing for a
        toggle, or the first param that is not the child id."""
        target = self._name_target(cmd_name, state_vars)
        if not target:
            return
        self.response_var = target
        self.response_is_child = bool(self.child_type and target in self.child_vars)
        if self.response_is_child:
            self.child_state_keys.add(target)
        switches, on = name_switch(cmd_name)
        if on is not None:
            declared = (self.child_vars if self.response_is_child else state_vars).get(target)
            self.state_changes.update(_switched_to(target, declared, on))
        elif not switches and self.params:
            # set_X with params: the first param that is not the child id
            self._write_first_value_param(target, param_groups)
        # A toggle reports the current value and sets nothing.

    def _name_target(self, cmd_name: str, state_vars: dict[str, Any]) -> str | None:
        """The variable a command's name says, against the addressed child
        type's variables when it targets a child, then the flat ones."""
        if not self.child_type:
            return infer_state_var(cmd_name, set(state_vars))
        return (
            infer_state_var(cmd_name, set(self.child_vars))
            or infer_state_var(cmd_name, set(state_vars))
        )

    def _write_first_value_param(self, target: str, param_groups: dict[str, int]) -> None:
        """``target`` written from the first declared param that is not the
        child id and that the template carries, at its own capture."""
        value_group = next(
            (
                param_groups[pname] for pname in self.params
                if pname != self.child_param_name and param_groups.get(pname)
            ),
            0,
        )
        if value_group:
            self.state_changes[target] = value_group
        else:
            self.state_changes.pop(target, None)
            self.child_state_keys.discard(target)


def _switched_to(target: str, var_def: Any, on: bool) -> dict[str, Any]:
    """The state change a switching word makes to a variable, in the
    variable's own value, so the driver reads the reply that reports it: a
    boolean as it is, an enum's first member that reads as on or off
    (``truth_words.read_truth``), a number 1 or 0, text ``on`` or ``off``.
    None when no member of the enum fits."""
    declared = var_def if isinstance(var_def, dict) else {}
    control = value_type_traits_or_text(declared.get("type")).control
    if control == "toggle":
        return {target: on}
    if control == "slider":
        return {target: ("literal", int(on))}
    if control == "text":
        return {target: ("literal", "on" if on else "off")}
    members, _ = choice_options(declared.get("values"))
    fits = [member for member in members if read_truth(member) is on]
    return {target: ("literal", fits[0])} if fits else {}


def _value_map(param_def: dict) -> dict | None:
    """A param's value -> device word table, when it declares one."""
    value_map = param_def.get("map")
    return value_map if isinstance(value_map, dict) and value_map else None
