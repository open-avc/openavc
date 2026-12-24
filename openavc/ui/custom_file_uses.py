"""THE walk of where a project names a file in its ``ui/`` folder, and who
still shows one.

A page handed over to markup and a ``custom`` control each show a file from
the project's ``ui/`` folder. :func:`custom_file_places` lists every place that
names one: each page's own (:func:`custom_file_references`), then each custom
master element's. The reference check's missing-file finding
(``ui/page_references.py``), the folder listing, the markup review, the macro
walk and both doors that delete out of ``ui/`` (:func:`custom_file_users`) all
ask it, so none of them can disagree with the others about whether a file is
still in use.

:func:`mapping_of` and :func:`name_in` are how a page's parts are read here and
in the reference check: a model or a mapping, and a name only when it is text.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


def mapping_of(value: Any) -> Mapping[str, Any] | None:
    """``value`` as a mapping: itself, or a model's dump; None for anything else."""
    if isinstance(value, Mapping):
        return value
    dump = getattr(value, "model_dump", None)
    return dump() if callable(dump) else None


def name_in(value: Any) -> str | None:
    """The name ``value`` gives, or None: only a non-empty string names anything."""
    return value if isinstance(value, str) and value else None


@dataclass(frozen=True)
class CustomFileUse:
    """One place a page names a file in the project's ``ui/`` folder."""

    what: str
    """How it reads mid-sentence: ``page`` or ``custom control``."""

    holder_id: str
    file: str
    granted: tuple[str, ...]
    """The device and variable ids that holder's grant lets the markup reach."""


def _granted_ids(grant: Any) -> tuple[str, ...]:
    dump = mapping_of(grant) or {}
    ids: list[str] = []
    for field in ("devices", "variables"):
        value = dump.get(field)
        if isinstance(value, (list, tuple)):
            ids.extend(str(v) for v in value if isinstance(v, str))
    return tuple(ids)


def _page_file_use(page: Any) -> CustomFileUse | None:
    """The page's own file, when it has handed the screen over to markup."""
    if str(getattr(page, "render_mode", "") or "") != "custom":
        return None
    named = name_in(getattr(page, "custom_file", None))
    if not named:
        return None
    return CustomFileUse(
        "page", str(getattr(page, "id", "?")), named, _granted_ids(getattr(page, "grant", None)),
    )


def custom_file_references(page: Any) -> list[CustomFileUse]:
    """Every place this page names a file in the project's ``ui/`` folder.

    The page itself when it has handed the screen over to markup, then each
    ``custom`` element on it, in the order they are written. One walk with three
    callers -- the missing-file warning below, the tool that lists the folder
    with what uses each file, and the tool that refuses to delete a file
    something still points at. A second implementation of "where can a
    custom_file appear" is how one of them would end up disagreeing with the
    panel about whether a control is still in use.

    Each use carries its grant, because the review of the markup itself asks a
    question only the pair can answer: whether the control's own source ever
    names what it was given.
    """
    uses = [_page_file_use(page)]
    uses += [_control_file_use(element, "custom control") for element in getattr(page, "elements", []) or []]
    return [use for use in uses if use is not None]


#: How a master element's use of a ``ui/`` file reads (``CustomFileUse.what``).
MASTER_CONTROL = "master element"


def _control_file_use(element: Any, what: str) -> CustomFileUse | None:
    """The ``ui/`` file a ``custom`` element shows, as a use, or None."""
    dump = mapping_of(element)
    if dump is None or dump.get("type") != "custom":
        return None
    named = name_in(dump.get("custom_file"))
    if not named:
        return None
    return CustomFileUse(what, str(dump.get("id", "?")), named, _granted_ids(dump.get("grant")))


def custom_file_places(project: Any) -> list[tuple[Any, CustomFileUse]]:
    """THE every place a project names a file in its ``ui/`` folder, each with
    the page it is on: each page's (``custom_file_references``), then each
    ``custom`` master element's, which is drawn on every page it lists and is
    on no one page (``None``). The delete refusal, the folder listing, the
    markup review and the macro walk ask it, so a control moved onto a master
    element is still in use to all of them."""
    ui = getattr(project, "ui", None)
    places: list[tuple[Any, CustomFileUse]] = [
        (page, use) for page in getattr(ui, "pages", None) or [] for use in custom_file_references(page)
    ]
    masters = (_control_file_use(m, MASTER_CONTROL) for m in getattr(ui, "master_elements", None) or [])
    return places + [(None, use) for use in masters if use is not None]


def holder_phrase(page: Any, use: CustomFileUse) -> str:
    """How the holder of a ``custom_file_places`` use reads mid-sentence:
    "page 'lights'", "element 'roomMap' on page 'main'", "master element 'clock'"."""
    if use.what == "page":
        return f"page '{use.holder_id}'"
    if page is None:
        return f"{MASTER_CONTROL} '{use.holder_id}'"
    return f"element '{use.holder_id}' on page '{getattr(page, 'id', '?')}'"


def custom_file_users(project: Any, file_path: str) -> list[str]:
    """Who still shows ``file_path``, named the way a refusal reads.

    THE answer every door that deletes out of ``ui/`` asks before it unlinks
    anything: the AI's ``delete_ui_file`` and the REST door the IDE's Code view
    deletes through. Both used to be able to disagree about whether a control was
    still in use, and one of them did -- the REST door asked nothing at all and
    deleted a file an element was still drawing, which the panel then reports
    from the wall rather than at delete time.

    ``file_path`` may name a control's whole folder, so a use inside it counts:
    deleting ``room_map/`` takes ``room_map/index.html`` with it.

    Each phrase reads mid-sentence (``holder_phrase``) -- "page 'lights'",
    "element 'roomMap' on page 'main'", "master element 'clock'" -- and the list
    is sorted so a refusal is stable to read. Empty means nothing points at it
    and the delete may go ahead.
    """
    wanted = str(file_path).replace("\\", "/").strip("/")
    who: set[str] = set()
    for page, use in custom_file_places(project):
        named = use.file.replace("\\", "/").strip("/")
        if named == wanted or named.startswith(wanted + "/"):
            who.add(holder_phrase(page, use))
    return sorted(who)
