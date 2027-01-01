"""The part of a script some of its functions need, and which start by themselves.

A room's logic is usually one script, so a mute button's script call would
otherwise bring the whole room with it. :func:`part_of` is the functions
asked for with the helpers, tables and imports they use, as they are written,
comments included.

Read by its source alone, never imported.
"""

from __future__ import annotations

import ast
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from functools import lru_cache

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_TIMERS = frozenset({"every", "after"})


class ScriptUnreadable(ValueError):
    """A script that is not valid Python."""


def parse(source: str) -> ast.Module:
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        raise ScriptUnreadable(str(error)) from None


def functions_in(source: str) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    """The functions a control can call, by name."""
    return {node.name: node for node in parse(source).body if isinstance(node, _FUNCTIONS)}


# --- The part of a script some functions need ---


@dataclass(frozen=True)
class _Piece:
    """One statement at the top of a script: its lines, what it defines, what it uses."""

    node: ast.stmt
    first: int
    last: int
    defines: frozenset[str]
    uses: frozenset[str]

    @property
    def is_import(self) -> bool:
        return isinstance(self.node, (ast.Import, ast.ImportFrom))

    @property
    def runs_on_load(self) -> bool:
        """It does something when the script loads, beyond giving a name a value."""
        if isinstance(self.node, (*_FUNCTIONS, ast.ClassDef, ast.Import, ast.ImportFrom)):
            return False
        if isinstance(self.node, (ast.Assign, ast.AnnAssign)):
            return bool(self.uses & _TIMERS)
        return not _istext_of(self.node)


def _istext_of(node: ast.stmt) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)


def _defined(node: ast.stmt) -> frozenset[str]:
    if isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
        return frozenset({node.name})
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return frozenset((a.asname or a.name).partition(".")[0] for a in node.names)
    return frozenset(n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))


def _used(node: ast.stmt) -> frozenset[str]:
    names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    names |= {name for n in ast.walk(node) if isinstance(n, ast.Global) for name in n.names}
    return frozenset(names)


def _lines(source: str) -> list[str]:
    """The source's lines as Python counts them, which ``str.splitlines`` does not."""
    return [line.decode() for line in source.encode().splitlines()]


def _first_line(node: ast.stmt, lines: list[str], after: int) -> int:
    """Where the statement starts, its decorators and the comment above it included."""
    first = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])
    while first - 1 > after and lines[first - 2].lstrip().startswith("#"):
        first -= 1
    return first


@lru_cache(maxsize=8)
def _pieces(source: str) -> tuple[_Piece, ...]:
    """A script's statements. Kept for a while: saving asks for the part each
    function of a script needs, one after another."""
    lines, pieces, last = _lines(source), [], 0
    for node in parse(source).body:
        first = _first_line(node, lines, last)
        last = node.end_lineno or node.lineno
        pieces.append(_Piece(node, first, last, _defined(node), _used(node)))
    return tuple(pieces)


def _needed(pieces: Sequence[_Piece], roots: Collection[str]) -> list[_Piece]:
    """The pieces the functions in ``roots`` need, and what runs on load that
    needs nothing else of the script."""
    own = {name for piece in pieces if not piece.is_import for name in piece.defines}
    names, before = set(roots), set()
    while names != before:
        before = set(names)
        for piece in pieces:
            if _is_needed(piece, names, own):
                names |= piece.uses | piece.defines
    return [piece for piece in pieces if _is_needed(piece, names, own)]


def _is_needed(piece: _Piece, names: set[str], own: set[str]) -> bool:
    """Whether a piece gives one of ``names``, or runs on load on nothing but those."""
    needs = piece.uses & own - piece.defines
    return bool(piece.defines & names) or piece.runs_on_load and bool(needs) and needs <= names


def part_of(source: str, roots: Collection[str]) -> str:
    """The part of ``source`` the functions named in ``roots`` need. The whole
    of it, as it is, when that is every function it has."""
    pieces = _pieces(source)
    taken = _needed(pieces, roots)
    functions = [p for p in pieces if isinstance(p.node, _FUNCTIONS)]
    if all(p in taken for p in functions):
        return source
    lines, text = _lines(source), ""
    for before, piece in zip([None, *taken], taken):
        text += _gap(before, piece) + "\n".join(lines[piece.first - 1:piece.last]) + "\n"
    return text


def left_out_of(source: str, part: str) -> list[str]:
    """The functions of a script that a part of it is without."""
    held = set(functions_in(part))
    return [name for name in functions_in(source) if name not in held]


def _gap(before: _Piece | None, piece: _Piece) -> str:
    """The blank lines between two pieces: two around a function, one after the imports."""
    if before is None:
        return ""
    if isinstance(before.node, _FUNCTIONS) or isinstance(piece.node, _FUNCTIONS):
        return "\n\n"
    return "\n" if before.is_import and not piece.is_import else ""


# --- What starts by itself ---


@dataclass(frozen=True)
class Handler:
    """A function that runs by itself: what it listens for, each a state key's
    pattern (``on_state_change``) or an event's (``on_event``)."""

    name: str
    listens: tuple[tuple[str, str], ...]


def handlers_in(source: str) -> list[Handler]:
    found = []
    for name, node in functions_in(source).items():
        listens = tuple(
            (callee(d), d.args[0].value) for d in node.decorator_list
            if isinstance(d, ast.Call) and callee(d) in _LISTENERS and d.args and text_of(d.args[0]) is not None
        )
        if listens:
            found.append(Handler(name, listens))
    return found


_LISTENERS = frozenset({"on_event", "on_state_change"})


def callee(call: ast.Call) -> str:
    """``devices.send`` or ``on_event``; empty for anything less plain."""
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return f"{func.value.id}.{func.attr}"
    return ""


def text_of(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None
