"""What a device supervisor says about itself, and the files it lets this server write.

A supervisor that takes updates from this server writes
``supervisor/supervisor.json`` in the data directory at every start: a flat
JSON object with its version, the one file it installs from, the file that
asks for an install, and the result of its last attempt. Every path comes
from that file; a declared file anywhere but the declaration's own folder is
refused (``Declaration.targets``), so a damaged declaration cannot aim a
download at a project or a login file.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openavc.utils.paths import is_link, plain_file_in

DECLARATION_NAME = "supervisor.json"
DECLARATION_SCHEMA = 1

# The suffix a download is written under until its hash matches.
PARTIAL_SUFFIX = ".partial"

DEFAULT_IDLE_SECONDS = 600

HEX64 = re.compile(r"^[0-9a-f]{64}$")
_TEXT_LIMIT = 500


class DeclarationError(ValueError):
    """A declaration exists but cannot be used."""


@dataclass(frozen=True)
class Declaration:
    """What the supervisor says about itself (schema 1)."""

    version: str
    version_code: int
    signers: frozenset[str]
    update_file: str
    request_file: str
    idle_seconds: int
    last_result: str
    last_result_version: str
    last_result_message: str
    last_result_at: str

    def targets(self, folder: Path) -> tuple[Path, Path] | None:
        """The update file and the request file, when both are files directly
        in ``folder`` and neither is a link; None otherwise."""
        update = _declared_file(folder, self.update_file)
        request = _declared_file(folder, self.request_file)
        if update is None or request is None:
            return None
        if update.name == request.name:
            return None
        return update, request


def one_line(value: Any) -> str:
    """A value as text for one line of the screen, cut to a length that fits one."""
    if value is None:
        return ""
    return str(value).replace("\r", " ").replace("\n", " ")[:_TEXT_LIMIT]


def positive_int(value: Any) -> int | None:
    """``value`` when it is a whole number above zero, else None."""
    # A bool is an int to Python, and never a count.
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def signer_set(value: Any) -> frozenset[str]:
    """A comma-joined list of lowercase hex SHA-256 values. Anything else is
    an unknown signer, which is never a match."""
    if not isinstance(value, str) or not value.strip():
        return frozenset()
    parts = {p.strip().lower() for p in value.split(",") if p.strip()}
    if not parts or not all(HEX64.fullmatch(p) for p in parts):
        return frozenset()
    return frozenset(parts)


def _reserved_name(name: str) -> bool:
    """The declaration's own name, or a name a file has only while it is written."""
    return name == DECLARATION_NAME or name.endswith((PARTIAL_SUFFIX, ".tmp"))


def _absolute_path(raw: str) -> Path | None:
    if not raw:
        return None
    declared = Path(raw)
    return declared if declared.is_absolute() else None


def _directly_in(folder: Path, declared: Path) -> bool:
    try:
        return declared.parent.resolve() == folder.resolve()
    except OSError:
        return False


def _declared_file(folder: Path, raw: str) -> Path | None:
    declared = _absolute_path(raw)
    if declared is None:
        return None
    name = declared.name
    if _reserved_name(name) or plain_file_in(folder, name) is None:
        return None
    if not _directly_in(folder, declared):
        return None
    target = folder / name
    if is_link(folder) or is_link(target):
        return None
    return target


def _json_object(text: str) -> dict:
    try:
        data = json.loads(text)
    except ValueError as e:
        raise DeclarationError("is not valid JSON") from e
    if not isinstance(data, dict):
        raise DeclarationError("is not a JSON object")
    return data


def _path_field(data: dict, key: str) -> str:
    """A declared path as written, or "" when it is not text."""
    value = data.get(key)
    return value if isinstance(value, str) else ""


def parse_declaration(text: str) -> Declaration:
    """Read a declaration's text. Raises DeclarationError when it cannot be used."""
    data = _json_object(text)
    if data.get("schema") != DECLARATION_SCHEMA:
        raise DeclarationError(
            f"has schema {data.get('schema')!r}; this version reads schema {DECLARATION_SCHEMA}"
        )
    code = positive_int(data.get("version_code"))
    if code is None:
        raise DeclarationError("has no usable version_code")
    return Declaration(
        version=one_line(data.get("version")),
        version_code=code,
        signers=signer_set(data.get("signer_sha256")),
        update_file=_path_field(data, "update_file"),
        request_file=_path_field(data, "request_file"),
        idle_seconds=positive_int(data.get("auto_install_idle_seconds")) or DEFAULT_IDLE_SECONDS,
        last_result=one_line(data.get("last_result")),
        last_result_version=one_line(data.get("last_result_version")),
        last_result_message=one_line(data.get("last_result_message")),
        last_result_at=one_line(data.get("last_result_at")),
    )


def read_declaration(folder: Path) -> Declaration | None:
    """The declaration in ``folder``, or None when there is none."""
    try:
        text = (folder / DECLARATION_NAME).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as e:
        raise DeclarationError(f"could not be read: {e}") from e
    return parse_declaration(text)
