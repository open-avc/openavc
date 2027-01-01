"""How a script comes by a device, a zone or a name it does not write where it
uses it: set once at the top (``AMP = "amp"``), or given by the control that
calls the function.

Read by its source alone, never imported.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterator, Mapping

_Function = ast.FunctionDef | ast.AsyncFunctionDef


def set_once(tree: ast.Module) -> Mapping[str, ast.Constant]:
    """Each name the script gives a written value at the top and never changes."""
    times = Counter(name.id for name in _names(tree, ast.Store))
    return {
        target.id: line.value for line in tree.body
        if isinstance(line, ast.Assign) and isinstance(line.value, ast.Constant)
        for target in line.targets if isinstance(target, ast.Name) and times[target.id] == 1
    }


def given_by_a_control(tree: ast.Module) -> frozenset[int]:
    """Each place a function uses an argument only a control's call can give,
    by the node's ``id``: one of a function that nothing in the script uses."""
    used = {name.id for name in _names(tree, ast.Load)}
    return frozenset(
        id(name) for node in ast.walk(tree) if isinstance(node, _Function)
        if node.name not in used and not node.decorator_list
        for name in _arguments_used(node)
    )


def _arguments_used(function: _Function) -> Iterator[ast.Name]:
    """Where a function reads its arguments, those it changes left out."""
    given = function.args
    names = {one.arg for one in (*given.posonlyargs, *given.args, *given.kwonlyargs)}
    names -= {name.id for name in _names(function, ast.Store)}
    yield from (name for name in _names(function, ast.Load) if name.id in names)


def _names(tree: ast.AST, use: type[ast.expr_context]) -> Iterator[ast.Name]:
    return (node for node in ast.walk(tree) if isinstance(node, ast.Name) and isinstance(node.ctx, use))
