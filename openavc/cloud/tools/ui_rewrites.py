"""When the AI deletes a page, what the rest of the project says about it follows.

A page is named by a page nav's target, by the ``ui.navigate`` actions a
control or a master keeps (in every ``do`` slot, in the off and long press
actions an action carries, in a value_map's options and in a matrix row's own
route: every place one is written, which is more than the places a press runs,
``core/ui_events.action_slots``, so nothing left behind names the page), by each master's
page list, by a macro's ``ui.navigate`` steps, by trigger conditions that match
on it being the current page, by the idle page and by each page group. A
sub-page is named by a Sub-page Container's default and by the ``ui.subpage``
actions and steps that show it, in the same places; and a page takes the
Sub-page Containers it held with it, so a ``ui.subpage`` that switched one of
them goes too (``_Gone`` is the page and those containers together). Each
holder is one function here, so a new place a page id can sit is one line in
:func:`scrub_page_references`.

A control's press mode and what the mode needs (hold-repeat's interval, a
toggle's key, labels and off action, a long press's action) ride on the first
action of ``do.press``. When that action is one the delete takes, they are
handed to the action that is first now, which sheds any it carried itself;
with no action left, they stay as the list's one entry when the press still
runs something from them, an off or a long press action
(:func:`_press_with_settings`). So a hold or toggle button stays one, and
keeps the action its mode runs.

The Builder's twin is ``removePageAndScrubRefs`` in ``projectRewrites.ts`` (the
idle page is reset beside it, by ``settingsWithoutPage``): a page the AI deletes
must not leave masters pinned to a ghost or nav buttons that go nowhere, and an
AI delete and a Builder delete leave the same project
(``tests/fixtures/page_delete_cases.json`` holds both to it).
"""

from collections.abc import Iterable
from typing import Any, NamedTuple

from openavc.core.ui_events import PRESS_HELD_ACTIONS, option_action
from openavc.ui.page_rules import SUBPAGE_CONTAINER, fallback_page
from openavc.ui.press_settings import PRESS_SETTING_FIELDS, press_settings_alone, without_press_settings

#: A slot whose every action moved to the deleted page: it is removed.
_DROP = object()


class _Gone(NamedTuple):
    """What a page delete took: the page, and the Sub-page Containers it held."""

    page_id: str
    containers: frozenset[str]

    def ends(self, action: Any, page: Any, container: Any) -> bool:
        """Whether an action or a step written as these three is dead: a
        ``ui.navigate`` to the page, or a ``ui.subpage`` that shows it or
        switches a container it held."""
        if action == "ui.navigate":
            return page == self.page_id
        if action == "ui.subpage":
            return page == self.page_id or (isinstance(container, str) and container in self.containers)
        return False


def scrub_page_references(project: Any, page_id: str, containers: Iterable[str] = ()) -> None:
    """Clear everything in ``project`` that pointed at the deleted ``page_id``
    or at one of ``containers``, the Sub-page Containers that page held
    (``page_rules.subpage_container_ids``).

    The page itself is already gone from ``project.ui.pages``.
    """
    gone = _Gone(page_id, frozenset(containers))
    for master in project.ui.master_elements:
        _master_without_page(master, page_id)
        _control_without_page(master, gone)
    for page in project.ui.pages:
        for el in page.elements:
            _control_without_page(el, gone)
    for macro in project.macros:
        _macro_without_page(macro, gone)
    _idle_page_without(project.ui, page_id)
    for group in project.ui.page_groups:
        _group_without_page(group, page_id)


def _master_without_page(master: Any, page_id: str) -> None:
    """A master's page list without the page. A master shown nowhere is
    invisible with no way to see why, so one left with no page shows on every
    page ("*"), the least surprising repair."""
    if isinstance(master.pages, list) and page_id in master.pages:
        remaining = [pid for pid in master.pages if pid != page_id]
        master.pages = remaining if remaining else "*"


def _control_without_page(el: Any, gone: _Gone) -> None:
    if el.type == "page_nav" and el.target_page == gone.page_id:
        el.target_page = ""
    # A container whose default was the sub-page deleted opens empty, as one
    # never given a default does.
    if el.type == SUBPAGE_CONTAINER and el.default_page == gone.page_id:
        el.default_page = ""
    _without_moves_to(el, gone)
    _rows_without_moves(el, gone)


def _without_moves_to(el: Any, gone: _Gone) -> None:
    """A control's ``do`` slots without their moves to the page, every slot and
    either shape (an array, or the legacy single object); a slot left empty is
    removed. One spelling each to look for: the binding action is
    ``ui.navigate`` or ``ui.subpage``, the same as the macro step and the WS
    frame."""
    bindings = el.bindings if isinstance(el.bindings, dict) else None
    do_map = bindings.get("do") if bindings else None
    if not isinstance(do_map, dict):
        return
    for slot in list(do_map.keys()):
        _rewrite_slot(do_map, slot, gone)


def _rewrite_slot(do_map: dict, slot: str, gone: _Gone) -> None:
    """One ``do`` slot without its moves to the page, removed when that leaves
    it empty; a press keeps its settings."""
    raw = do_map[slot]
    kept = _slot_without_moves(raw, gone)
    if slot == "press":
        kept = _press_with_settings(raw, kept, gone)
    if kept is _DROP:
        del do_map[slot]
    elif kept is not raw:
        do_map[slot] = kept


def _press_with_settings(before: Any, kept: Any, gone: _Gone) -> Any:
    """A press the delete changed, with the press's settings where the panel
    reads them.

    They ride on the first action (``PRESS_SETTING_FIELDS``). When the delete
    took that action, the one that is first now sheds any it carried itself,
    which were never read, and is handed each one the first carried. With no
    action left (``kept`` is ``_DROP``), the settings stay as the list's one
    entry when the press still runs something from them
    (``press_settings_alone``), so a button whose tap went to the page keeps
    its long press or off action. An off or long press action that moved to
    the page goes with it, as one a kept action carries does. ``kept`` as it
    is when the first action stayed.
    """
    first = before[0] if isinstance(before, list) and before else before
    if not _moves_to(first, gone):
        return kept
    settings = {field: first[field] for field in PRESS_SETTING_FIELDS if field in first}
    _nested_without_moves(settings, gone)
    if kept is _DROP:
        return [settings] if press_settings_alone(settings) else _DROP
    if isinstance(kept[0], dict):
        kept[0] = {**without_press_settings(kept[0]), **settings}
    return kept


def _slot_without_moves(raw: Any, gone: _Gone) -> Any:
    """One slot without its moves to the page: ``raw`` itself when nothing in
    it moves there, ``_DROP`` when nothing else is left. What each action kept
    carries is cleaned in place."""
    if isinstance(raw, list):
        kept = _actions_without_moves(raw, gone)
        if kept is raw:
            return raw
        return kept if kept else _DROP
    if _moves_to(raw, gone):
        return _DROP
    _carried_without_moves(raw, gone)
    return raw


def _actions_without_moves(actions: list, gone: _Gone) -> list:
    """A list of actions without its moves to the page, ``actions`` itself
    when it held none; what each action kept carries is cleaned in place.
    Whatever is not an action is kept."""
    kept = [a for a in actions if not _moves_to(a, gone)]
    for action in kept:
        _carried_without_moves(action, gone)
    return actions if len(kept) == len(actions) else kept


def _carried_without_moves(action: Any, gone: _Gone) -> None:
    """The moves to the page dropped from what an action carries: its off and
    long press actions, then a value_map's options."""
    if isinstance(action, dict):
        _nested_without_moves(action, gone)
        _options_without_moves(action, gone)


def _nested_without_moves(action: dict, gone: _Gone) -> None:
    """Its off and long press actions (``ui_events.PRESS_HELD_ACTIONS``),
    each removed when it moved to the page."""
    for field in PRESS_HELD_ACTIONS:
        if _moves_to(action.get(field), gone):
            del action[field]
        else:
            _carried_without_moves(action.get(field), gone)


def _options_without_moves(action: dict, gone: _Gone) -> None:
    """A value_map's options, each one whose action moved to the page removed.
    An option holds one action (``ui_events.option_action``): one that holds
    none, a list of actions included, runs nothing and is left as written."""
    mapped = action.get("map") if action.get("action") == "value_map" else None
    if not isinstance(mapped, dict):
        return
    for option, written in list(mapped.items()):
        held = option_action(written)
        if _moves_to(held, gone):
            del mapped[option]
        else:
            _carried_without_moves(held, gone)


def _rows_without_moves(el: Any, gone: _Gone) -> None:
    """A matrix's rows without their own route's moves to the page. A row whose
    route held nothing else keeps an empty one, which the panel reads as a row
    made to do nothing; taking the route away would hand the row to the
    matrix's own route instead."""
    for row in _routed_rows(el):
        row["route"] = _actions_without_moves(row["route"], gone)


def _routed_rows(el: Any) -> list:
    """A matrix's rows that carry their own route. Only a list of rows: a
    generated axis has no route of its own."""
    config = getattr(el, "matrix_config", None) if getattr(el, "type", "") == "matrix" else None
    rows = config.get("destinations") if isinstance(config, dict) else None
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict) and isinstance(row.get("route"), list)]


def _moves_to(action: Any, gone: _Gone) -> bool:
    return isinstance(action, dict) and gone.ends(
        action.get("action"), action.get("page"), action.get("container"),
    )


def _macro_without_page(macro: Any, gone: _Gone) -> None:
    """The macro's steps without those that move to the page, its branches
    included, and each trigger's conditions without those that matched on the
    page being the current one, whatever their operator."""
    if macro.steps:
        macro.steps = _steps_without_page(macro.steps, gone)
    for trigger in macro.triggers or []:
        if trigger.conditions:
            trigger.conditions = [
                c for c in trigger.conditions if not _matches_current_page(c, gone.page_id)
            ]


def _steps_without_page(steps: list, gone: _Gone) -> list:
    """Steps without those that move to the page, ``steps`` itself when none
    did; each branch kept is cleaned in place."""
    kept = [step for step in steps if not _step_moves_to(step, gone)]
    for step in kept:
        _branches_without_page(step, gone)
    return steps if len(kept) == len(steps) else kept


def _step_moves_to(step: Any, gone: _Gone) -> bool:
    return gone.ends(
        getattr(step, "action", None), getattr(step, "page", None), getattr(step, "container", None),
    )


def _branches_without_page(step: Any, gone: _Gone) -> None:
    for branch in ("then_steps", "else_steps"):
        if getattr(step, branch, None):
            setattr(step, branch, _steps_without_page(getattr(step, branch), gone))


def _matches_current_page(condition: Any, page_id: str) -> bool:
    return (
        getattr(condition, "key", None) == "system.current_page"
        and getattr(condition, "value", None) == page_id
    )


def _group_without_page(group: Any, page_id: str) -> None:
    if page_id in group.pages:
        group.pages = [pid for pid in group.pages if pid != page_id]


def _idle_page_without(ui: Any, page_id: str) -> None:
    """An idle page that was the deleted one falls to the page that stands in
    for it (``fallback_page``: the first regular page left, else the first
    page a move can land on, so never a sub-page), or to none when no page
    is."""
    if ui.settings.idle_page == page_id:
        stand_in = fallback_page(ui.pages)
        ui.settings.idle_page = stand_in.id if stand_in else ""
