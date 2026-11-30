"""The one write that says a driver's connection is up, and who may make it.

``_declare_up`` (drivers/liveness.py) sets the driver's connected flag, clears
the silence verdict and the reconnect's mark, and publishes ``connected``.
connect()'s declare, the end of a hold, a bridge-routed device following its
bridge (``follow_bridge``) and a product with OpenAVC built in all take it, so
whatever "up" comes to mean is written once. These tests read the package's
source: nothing else sets the flag to True or publishes ``connected`` as up,
and nothing sets another object's flag. The one other write of ``connected``
from a value is the device manager republishing what the live driver last
published (``reachable``) after a superseded bring-up.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

OPENAVC_PACKAGE = Path(__file__).resolve().parents[1] / "openavc"

#: The driver's marks for how its connection stands, set by the driver alone.
CONNECTION_MARKS = frozenset({"_connected", "_bridge_routed"})

#: Where ``connected`` is published as up, and why there.
UP_WRITERS = {
    ("drivers/liveness.py", "_declare_up"): "the up write itself",
}

#: Where ``connected`` is published from a value, and why there.
VALUE_WRITERS = {
    ("core/device_manager.py", "_discard_if_superseded"):
        "republishes what the live driver last published (reachable)",
}


def _modules() -> Iterator[tuple[str, ast.AST]]:
    for path in sorted(OPENAVC_PACKAGE.rglob("*.py")):
        if "node_modules" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        yield path.relative_to(OPENAVC_PACKAGE).as_posix(), tree


def _in_functions(tree: ast.AST) -> Iterator[tuple[str, ast.AST]]:
    """Each node with the name of the innermost function holding it."""

    def walk(node: ast.AST, function: str) -> Iterator[tuple[str, ast.AST]]:
        for child in ast.iter_child_nodes(node):
            inner = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else function
            yield inner, child
            yield from walk(child, inner)

    yield from walk(tree, "")


def _argument(call: ast.Call, position: int, keyword: str) -> ast.expr | None:
    if len(call.args) > position:
        return call.args[position]
    return next((kw.value for kw in call.keywords if kw.arg == keyword), None)


def _is_connected(name: ast.expr | None) -> bool:
    return isinstance(name, ast.Constant) and name.value == "connected"


def _connected_write(node: ast.AST) -> ast.expr | None:
    """The value ``x.set_state("connected", value)`` or
    ``x.set_states({"connected": value, ...})`` writes, else None."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return None
    if node.func.attr == "set_state":
        if _is_connected(_argument(node, 0, "property_name")):
            return _argument(node, 1, "value")
        return None
    if node.func.attr != "set_states":
        return None
    values = _argument(node, 0, "updates")
    if not isinstance(values, ast.Dict):
        return None
    return next((v for k, v in zip(values.keys, values.values) if _is_connected(k)), None)


def _flag_set_true_on_self(node: ast.AST) -> bool:
    """``self._connected = True``."""
    if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Constant):
        return False
    if node.value.value is not True:
        return False
    return any(
        isinstance(target, ast.Attribute) and target.attr == "_connected"
        and isinstance(target.value, ast.Name) and target.value.id == "self"
        for target in node.targets
    )


def _mark_set_on_another_object(node: ast.AST) -> str | None:
    """``x._connected = ...`` and the like, on anything but ``self``."""
    if not isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
        return None
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    for target in targets:
        if not isinstance(target, ast.Attribute) or target.attr not in CONNECTION_MARKS:
            continue
        if isinstance(target.value, ast.Name) and target.value.id == "self":
            continue
        return f".{target.attr}"
    return None


def test_connected_is_published_as_up_only_by_the_up_write():
    found = {}
    for module, tree in _modules():
        for function, node in _in_functions(tree):
            value = _connected_write(node)
            if value is None:
                continue
            if isinstance(value, ast.Constant) and value.value is False:
                continue
            place = (module, function)
            allowed = UP_WRITERS if isinstance(value, ast.Constant) else VALUE_WRITERS
            if place not in allowed:
                found[f"{module}:{node.lineno} ({function})"] = ast.unparse(node)
    assert found == {}, (
        "A connection comes up through the driver's one up write "
        "(drivers/liveness.py _declare_up); a bridge-routed device through "
        "follow_bridge()"
    )


#: Where a driver's flag says up while ``connected`` stays as it is, and why.
FLAG_ONLY_WRITERS = {
    ("drivers/connect_lifecycle.py", "_connect_declare"):
        "a held connection: up, published once the device answers (_announce_held)",
}


def test_drivers_set_their_connected_flag_only_in_the_up_write():
    found = []
    allowed = UP_WRITERS.keys() | FLAG_ONLY_WRITERS.keys()
    for module, tree in _modules():
        if not module.startswith("drivers/"):
            continue
        for function, node in _in_functions(tree):
            if _flag_set_true_on_self(node) and (module, function) not in allowed:
                found.append(f"{module}:{node.lineno} ({function})")
    assert found == [], "Set the connected flag through _declare_up (drivers/liveness.py)"


def test_no_module_sets_another_objects_connection_marks():
    found = []
    for module, tree in _modules():
        for node in ast.walk(tree):
            hit = _mark_set_on_another_object(node)
            if hit:
                found.append(f"{module}:{node.lineno}: {hit}")
    assert found == [], (
        "How a driver's connection stands is the driver's own: a bridge-routed "
        "device is moved with follow_bridge()"
    )
