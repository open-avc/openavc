"""How a driver's ``discovery:`` block is read: the record a reading comes to
(``DiscoveryRead``) and the reader that fills it (``Reader``), which
``discovery_block`` reads every part of a block through.

A part that does not read records its problem and raises ``Failed`` to the
part that asked, which leaves out what depends on it, so every problem in a
block is found and a later message never follows from an earlier one.

Standard library and the contract's own ``spec`` only: vendored into the
community catalog with ``discovery_block``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from openavc.drivers.discovery_hint import DiscoveryHint
from openavc.drivers.spec import MAX_PROBE_TIMEOUT_MS


@dataclass
class DiscoveryRead:
    """What reading one block came to.

    ``hint`` holds every part that read cleanly, so a caller that wants what
    the block claims (the catalog's cross-driver checks) has it even beside
    an error; it is None for a template, a block that is not a mapping, or a
    block not read (``skipped``). The three lists are ``discovery_block``'s
    module docstring's.
    """

    hint: DiscoveryHint | None = None
    errors: list[str] = field(default_factory=list)
    authored: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped: bool = False


class Failed(Exception):
    """One value did not read; its error is already recorded."""


# What ``Reader.part`` hands back for a part that did not read, where None is
# a value the part may read as (no follow-up step, no reply port).
NOT_READ = object()


def is_int(value: Any) -> bool:
    """An integer that is not a bool (YAML's ``true`` is an int to Python)."""
    return isinstance(value, int) and not isinstance(value, bool)


def is_count(value: Any) -> bool:
    return is_int(value) and value >= 0


def is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def all_read(*values: Any) -> bool:
    return all(value is not None for value in values)


def as_list(value: Any) -> list[Any]:
    """A single-or-list input as a list. ``None`` -> ``[]``."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _out_of_bounds(value: int, minimum: int | None, maximum: int | None) -> str:
    if minimum is not None and value < minimum:
        return f"must be >= {minimum} (got {value})"
    if maximum is not None and value > maximum:
        return f"must be <= {maximum} (got {value})"
    return ""


class Reader:
    """One block's reading: each part records what is wrong with it and goes
    on, so every problem is found. A value that does not read raises
    ``Failed`` to the part that asked, which leaves out what depends on it,
    so a later message never follows from an earlier one."""

    def __init__(self, driver_id: str) -> None:
        self.driver_id = driver_id
        self.read = DiscoveryRead()

    # --- recording -------------------------------------------------------

    def error(self, message: str) -> None:
        self.read.errors.append(message)

    def authored(self, message: str) -> None:
        self.read.authored.append(message)

    def fail(self, message: str) -> Failed:
        self.error(message)
        return Failed()

    def part(self, reading, *args, default=None, **kwargs):
        """``reading(*args)``, or ``default`` when it failed (its error
        recorded)."""
        try:
            return reading(*args, **kwargs)
        except Failed:
            return default

    # --- values ----------------------------------------------------------

    def mapping(self, where: str, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise self.fail(f"discovery.{where} must be a mapping, got {type(raw).__name__}")
        return raw

    def form(self, where: str, raw: Any, forms: str) -> dict[str, Any]:
        """``raw`` as the mapping form of a value that may also be a string."""
        if not isinstance(raw, dict):
            raise self.fail(f"discovery.{where} must be {forms}, got {type(raw).__name__}")
        return raw

    def text(self, where: str, raw: Any) -> str:
        if not is_text(raw):
            raise self.fail(f"discovery.{where} must be a non-empty string")
        return raw

    def flag(self, where: str, raw: Any) -> bool:
        if raw is None:
            return False
        if not isinstance(raw, bool):
            raise self.fail(f"discovery.{where} must be a bool")
        return raw

    def integer(self, where: str, raw: Any, *, minimum: int | None = None,
                maximum: int | None = None) -> int:
        if not is_int(raw):
            raise self.fail(f"discovery.{where} must be an integer")
        bound = _out_of_bounds(raw, minimum, maximum)
        if bound:
            raise self.fail(f"discovery.{where} {bound}")
        return raw

    def timeout(self, where: str, raw: dict[str, Any], default: int) -> int:
        value = raw.get("timeout_ms")
        if value is None:
            return default
        return self.integer(f"{where}.timeout_ms", value, minimum=1, maximum=MAX_PROBE_TIMEOUT_MS)

    def hex_bytes(self, where: str, raw: str) -> bytes:
        try:
            return bytes.fromhex(raw.replace(" ", "").replace(":", ""))
        except ValueError as exc:
            raise self.fail(f"discovery.{where} is not valid hex: {exc}") from exc

    def pattern(self, where: str, raw: str) -> re.Pattern:
        try:
            return re.compile(raw)
        except re.error as exc:
            raise self.fail(f"discovery.{where} failed to compile: {exc}") from exc

    def unknown_keys(self, at: str, raw: dict[str, Any], known: frozenset[str]) -> None:
        unknown = set(raw.keys()) - known
        if unknown:
            self.error(f"discovery.{at} has unknown keys: {sorted(unknown)}")

    def entry_keys(self, at: str, raw: dict[str, Any], known: frozenset[str]) -> None:
        """A key a fingerprint entry does not read: refused where it is written."""
        unknown = set(raw.keys()) - known
        if unknown:
            self.authored(f"discovery.{at} entry has unknown keys: {sorted(unknown)}")
