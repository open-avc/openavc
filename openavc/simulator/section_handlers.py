"""How one hand-written entry of a ``simulator:`` section's
``command_handlers`` is read.

An entry with an ``address`` and a ``handler`` is an OSC script. Any other is a
line handler: ``receive`` (or ``match``) is its pattern, which must match the
whole line, with ``handler`` a Python script and without one a template
(``respond:`` / ``set_state:``). An entry whose pattern or code does not
compile is one the simulator skips.

The simulator reads its entries with these (``yaml_auto._read_section_handlers``)
and so do the validator's checks (``handler_checks``, ``handler_replies``,
``send_coverage``, ``osc_coverage``), so what a check says of an entry is what
the simulator does with it.
"""

from __future__ import annotations

from types import CodeType
from typing import Any

#: What ``compiled_code`` raises for a ``handler:`` that is not Python: a
#: syntax error, a value that is not text (``handler: 5``), or text no source
#: may hold (a null byte, a ValueError before Python 3.12).
CODE_REFUSALS = (SyntaxError, TypeError, ValueError)


def is_osc_script(entry: dict) -> bool:
    """Whether the entry answers an OSC address; without a ``handler`` its
    ``address`` is not read."""
    return "address" in entry and "handler" in entry


def line_pattern(entry: dict) -> Any:
    """A line handler's pattern as written, falsy when it has none (nothing
    ever reaches it)."""
    return entry.get("receive") or entry.get("match", "")


def in_answering_order(entries: list[dict]) -> list[dict]:
    """The line handlers in the order the simulator offers them a line: every
    template before any script, each in the order written
    (``yaml_auto._HANDLER_CHAIN``)."""
    return sorted(entries, key=lambda entry: "handler" in entry)


def whole_line(pattern: Any) -> str:
    """The regex a pattern is matched with: the whole line, so a flag written
    at the pattern's start (``(?i)``) is no longer at the regex's."""
    return f"^{pattern}$"


def compiled_code(source: Any, name: str) -> CodeType:
    """A ``handler:``'s Python, compiled exactly as written: an indented body
    is a syntax error. Raises one of ``CODE_REFUSALS``."""
    return compile(source, name, "exec")
