"""The capability table (``core/plugin_capabilities.py``) is what every gate
reads: each public PluginAPI method is gated by the table or named as taking
no capability, each gate asks the table for its own method, and each
``PLUGIN_INFO`` field the table names is refused without its capability."""

import ast
import asyncio
import inspect
import re
from pathlib import Path

import pytest

from openavc.core import plugin_api, plugin_capabilities, plugin_declarations
from openavc.core.plugin_api import PluginAPI, PluginPermissionError
from openavc.core.plugin_capabilities import (
    CAPABILITIES,
    CAPABILITY_NAMES,
    UNGATED_METHODS,
    capability_for,
    capability_for_field,
)
from openavc.core.plugin_declarations import Declared, first_problem

GATED = {method for c in CAPABILITIES for method in c.methods}


def _public_names() -> set[str]:
    return {name for name in vars(PluginAPI) if not name.startswith("_")}


def _api_methods() -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    tree = ast.parse(Path(plugin_api.__file__).read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "PluginAPI")
    return {
        n.name: n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _require_args(func: ast.AST) -> list:
    """The argument of each ``self._require(...)`` call inside ``func``."""
    return [
        node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else None
        for node in ast.walk(func)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "_require"
    ]


def test_every_public_method_is_gated_by_the_table_or_named_as_ungated():
    assert GATED.isdisjoint(UNGATED_METHODS), sorted(GATED & UNGATED_METHODS)
    assert _public_names() == GATED | UNGATED_METHODS, (
        "not in the table: " + repr(sorted(_public_names() - GATED - UNGATED_METHODS))
        + "; in the table, not on PluginAPI: " + repr(sorted((GATED | UNGATED_METHODS) - _public_names()))
    )


def test_each_gated_method_asks_the_table_for_its_own_name():
    for name, func in _api_methods().items():
        if name == "_require":
            continue
        expected = [name] if name in GATED else []
        assert _require_args(func) == expected, name


def test_the_list_a_plugin_is_judged_against_is_the_tables():
    assert plugin_declarations.VALID_CAPABILITIES == CAPABILITY_NAMES
    assert len(CAPABILITY_NAMES) == len(CAPABILITIES)


def test_the_test_harness_gates_its_stand_in_by_the_table():
    from openavc.core import plugin_test_harness

    source = Path(plugin_test_harness.__file__).read_text(encoding="utf-8")
    assert _require_args(ast.parse(source)) == ["mdns_browse"]


def _api(capabilities: list[str]) -> PluginAPI:
    return PluginAPI(
        plugin_id="acme",
        capabilities=capabilities,
        config={},
        registry=None,
        state_store=None,
        event_bus=None,
        macro_engine=None,
        device_manager=None,
        platform_id="test",
    )


def _call(api: PluginAPI, name: str):
    method = getattr(api, name)
    args = [
        None for p in inspect.signature(method).parameters.values()
        if p.default is inspect.Parameter.empty and p.kind is not p.VAR_KEYWORD
    ]
    result = method(*args)
    if inspect.iscoroutine(result):
        asyncio.run(result)


@pytest.mark.parametrize(
    "capability, method",
    [(c.name, m) for c in CAPABILITIES for m in c.methods],
)
def test_a_gated_method_refuses_a_plugin_without_its_capability(capability, method):
    others = sorted(CAPABILITY_NAMES - {capability})
    with pytest.raises(PluginPermissionError) as refused:
        _call(_api(others), method)
    assert str(refused.value) == (
        f"Plugin 'acme' requires capability '{capability}' but only declared: {others}"
    )


def test_each_gated_methods_docstring_names_the_tables_capability():
    for name in GATED:
        doc = inspect.getdoc(getattr(PluginAPI, name)) or ""
        assert re.findall(r"Requires: (\w+)", doc) == [capability_for(name)], name
    for name in UNGATED_METHODS:
        doc = inspect.getdoc(getattr(PluginAPI, name)) or ""
        assert "Requires:" not in doc, name


# A value each table field accepts, so the only problem left is the capability.
FIELD_VALUES = {
    "network_ports": [{"port": 9000, "protocol": "udp", "reason": "media"}],
    "guest_alias": "acme",
}


def _info(**fields) -> dict:
    return {
        "id": "acme", "name": "Acme", "version": "1.0.0", "author": "Acme",
        "description": "Acme widget.", "category": "utility", "license": "MIT",
        "platforms": ["all"], **fields,
    }


@pytest.mark.parametrize("field", sorted(FIELD_VALUES))
def test_a_field_is_refused_without_the_capability_the_table_gives_it(field):
    capability = capability_for_field(field)
    without = _info(capabilities=[], **{field: FIELD_VALUES[field]})
    assert first_problem(Declared(without)) == f"{field} requires the {capability} capability"
    granted = _info(capabilities=[capability], **{field: FIELD_VALUES[field]})
    assert first_problem(Declared(granted)) is None


def test_every_field_the_table_names_is_proved_above():
    assert set(FIELD_VALUES) == {f for c in CAPABILITIES for f in c.fields}


def test_a_method_or_field_the_table_does_not_gate_is_a_key_error():
    with pytest.raises(KeyError):
        capability_for("create_task")
    with pytest.raises(KeyError):
        plugin_capabilities.capability_for_field("capabilities")


# --- the words the Programmer shows for each capability ---------------------------------

IDE_SOURCE = Path(plugin_api.__file__).resolve().parents[1] / "web" / "programmer" / "src"


def test_every_capability_has_words_of_its_own():
    words = [c.words for c in CAPABILITIES]
    for c in CAPABILITIES:
        assert c.words.strip() == c.words and c.words, c.name
        assert c.words[0].isupper() and not c.words.endswith("."), c.name
    assert len(set(words)) == len(words)


async def test_the_programmer_is_served_each_capabilitys_words_in_the_tables_order():
    import httpx

    from openavc.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        response = await http.get("/api/plugins/capability-words")
    assert response.status_code == 200
    assert response.json() == {
        "capabilities": [{"name": c.name, "words": c.words} for c in CAPABILITIES],
    }


def test_the_programmer_keeps_no_copy_of_the_words():
    sources = [
        path for path in IDE_SOURCE.rglob("*.ts*")
        if ".test." not in path.name and path.suffix in {".ts", ".tsx"}
    ]
    assert sources, IDE_SOURCE
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for c in CAPABILITIES:
            assert c.words not in text, f"{path.relative_to(IDE_SOURCE)} repeats {c.name}'s words"
