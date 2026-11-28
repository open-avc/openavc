"""Does a hand-written simulator write its state through ``set_state``?

``BaseSimulator.set_state`` is the door a simulated value goes through: it
holds a number to the driver's declared range (``declared_ranges``) and
tells the Simulator. A ``_sim.py`` skips it two ways, both read from its
source, never imported, as the rest of ``python_parity`` reads the pair:

- a write straight into ``self._state`` (an assignment to ``self._state[key]``,
  an augmented one, ``update``, ``setdefault``, ``__setitem__``) anywhere but
  ``__init__``, where a seed is the device as its author starts it, unheld as
  a generated simulator's seeds are. It is a warning when its key is one the
  driver declares a range for (``declared_ranges.declared_variable``: a flat key, or a
  child's ``<type>.<id>.<variable>``), and one line naming it as not checked
  when the key is built in code or the driver's state variables are;
- a ``set_state`` override that never calls ``super().set_state``.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any, Iterator

from openavc.simulator.declared_ranges import declared_bounds, declared_variable
from openavc.simulator.validation_result import ValidationResult

_CHECK = "state_writes"

#: The ``self._state`` methods that write a value, and the ones whose first
#: argument is the key.
_WRITING_METHODS = ("update", "setdefault", "__setitem__")
_KEYED_METHODS = ("setdefault", "__setitem__")

_HOLDS = "self.set_state holds a value to its declared range"


@dataclass(frozen=True)
class _Write:
    """One write straight into ``self._state``: its line, and its key (None
    when the key is built in code)."""

    line: int
    key: str | None


def check_state_writes(
    result: ValidationResult, source: str, state_variables: Any, child_types: Any,
) -> None:
    """Every way the simulator's source writes past ``set_state``, judged
    against the driver's declared ``state_variables`` and
    ``child_entity_types`` (either may be the reader's ``UNEVALUATED``)."""
    tree = _parsed(source)
    if tree is None:
        return
    _check_overrides(result, tree)
    writes = list(_direct_writes(tree))
    if not writes:
        return
    if isinstance(state_variables, dict):
        _check_writes(result, writes, state_variables, child_types)
        return
    result.info(
        _CHECK,
        f"Writes straight into self._state at {_lines(writes)}, and DRIVER_INFO "
        "state_variables are computed, so whether a key written there declares a "
        f"range could not be checked; {_HOLDS}.",
    )


def _parsed(source: str) -> ast.Module | None:
    try:
        return ast.parse(source)
    except SyntaxError:
        return None


def _check_writes(
    result: ValidationResult, writes: list[_Write], state_variables: dict, child_types: Any,
) -> None:
    """Each write of a key written as text, then one line for those whose key
    is built in code."""
    for write in writes:
        if write.key is not None:
            _check_write(result, write, state_variables, child_types)
    computed = [write for write in writes if write.key is None]
    if computed and _declares_a_range(state_variables, child_types):
        result.info(
            _CHECK,
            f"Writes a key built in code straight into self._state at {_lines(computed)}, "
            f"so whether it declares a range could not be checked; {_HOLDS}.",
        )


def _check_write(
    result: ValidationResult, write: _Write, state_variables: dict, child_types: Any,
) -> None:
    low, high = declared_bounds(declared_variable(state_variables, child_types, write.key))
    if low is None and high is None:
        return
    result.warning(
        _CHECK,
        f"Writes '{write.key}' straight into self._state ({_lines([write])}), so the "
        f"value is not held to the driver's declared range ({_range(low, high)}) and "
        "the Simulator is not told of it; write it with self.set_state.",
    )


def _check_overrides(result: ValidationResult, tree: ast.Module) -> None:
    """Each class's ``set_state`` that never calls the base's."""
    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        for method in cls.body:
            if _is_method(method, "set_state") and not _calls_super_set_state(method):
                result.warning(
                    _CHECK,
                    f"{cls.name}.set_state (line {method.lineno}) never calls "
                    "super().set_state, so no value written through it is held to the "
                    "driver's declared range.",
                )


def _is_method(node: ast.AST, name: str) -> bool:
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name


def _calls_super_set_state(method: ast.AST) -> bool:
    return any(_is_super_set_state(node) for node in ast.walk(method))


def _is_super_set_state(node: ast.AST) -> bool:
    """A ``super().set_state(...)`` call."""
    return _is_method_call(node, ("set_state",)) and _is_super_call(node.func.value)


def _is_super_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "super"


def _is_method_call(node: ast.AST, names: tuple[str, ...]) -> bool:
    """A call of a method with one of ``names`` on any object."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in names


def _direct_writes(tree: ast.Module) -> Iterator[_Write]:
    """Each write straight into ``self._state`` outside ``__init__``, in the
    order the source holds them."""
    found = [
        write
        for function in _functions_but_init(tree)
        for node in _own_nodes(function)
        for write in _writes_in(node)
    ]
    yield from sorted(found, key=lambda write: write.line)


def _functions_but_init(tree: ast.Module) -> Iterator[ast.AST]:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name != "__init__":
            yield node


def _own_nodes(function: ast.AST) -> Iterator[ast.AST]:
    """The nodes of a function's own body, leaving out a function defined in
    it (``_direct_writes`` reads that one as its own)."""
    pending = list(ast.iter_child_nodes(function))
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        yield node
        pending.extend(ast.iter_child_nodes(node))


def _writes_in(node: ast.AST) -> list[_Write]:
    """The writes one node makes straight into ``self._state``."""
    if isinstance(node, ast.Assign):
        return [_subscript_write(target) for target in node.targets if _is_state_item(target)]
    if isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        return [_subscript_write(node.target)] if _is_state_item(node.target) else []
    if _is_state_method_call(node):
        return _method_writes(node)
    return []


def _is_state_method_call(node: ast.AST) -> bool:
    return _is_method_call(node, _WRITING_METHODS) and _is_state(node.func.value)


def _method_writes(call: ast.Call) -> list[_Write]:
    """The keys one ``self._state.<method>(...)`` call writes."""
    line = call.lineno
    if call.func.attr in _KEYED_METHODS:
        return [_Write(line, _literal_key(call.args[0]) if call.args else None)]
    keys: list[str | None] = [keyword.arg for keyword in call.keywords]
    for argument in call.args:
        if isinstance(argument, ast.Dict):
            keys.extend(_literal_key(key) if key is not None else None for key in argument.keys)
        else:
            keys.append(None)
    return [_Write(line, key) for key in keys]


def _subscript_write(target: ast.Subscript) -> _Write:
    return _Write(target.lineno, _literal_key(target.slice))


def _is_state_item(node: ast.AST) -> bool:
    return isinstance(node, ast.Subscript) and _is_state(node.value)


def _is_state(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "_state"
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    )


def _literal_key(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _declares_a_range(state_variables: dict, child_types: Any) -> bool:
    """Whether any variable the driver declares, a child type's included, has
    a range a computed key could name."""
    return any(
        declared_bounds(var_def) != (None, None)
        for variables in _variable_tables(state_variables, child_types)
        for var_def in variables.values() if isinstance(var_def, dict)
    )


def _variable_tables(state_variables: dict, child_types: Any) -> list[dict]:
    """The driver's own variables, then each child type's."""
    types = child_types.values() if isinstance(child_types, dict) else ()
    children = [type_def.get("state_variables") for type_def in types if isinstance(type_def, dict)]
    return [table for table in (state_variables, *children) if isinstance(table, dict)]


def _lines(writes: list[_Write]) -> str:
    numbers = list(dict.fromkeys(write.line for write in writes))
    listed = ", ".join(str(line) for line in numbers)
    return f"line {listed}" if len(numbers) == 1 else f"lines {listed}"


def _range(low: float | None, high: float | None) -> str:
    if low is not None and high is not None:
        return f"{low:g} to {high:g}"
    if low is not None:
        return f"at least {low:g}"
    return f"at most {high:g}"
