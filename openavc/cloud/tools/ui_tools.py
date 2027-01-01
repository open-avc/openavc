"""Mixin for AI tool handlers that manage UI pages and elements."""

from collections.abc import Iterable
from pathlib import Path
from typing import Any, NamedTuple

from pydantic import ValidationError

from openavc.cloud.tools import ToolEditError, apply_tool_edit, merge_forward_compat
from openavc.cloud.tools.ui_bindings import normalize_bindings, validate_bindings
from openavc.cloud.tools.ui_layouts import (
    apply_layouts,
    master_boxes,
    merge_master_boxes,
    place_in_primary,
    refuse_new_page_layouts,
    remove_elements,
    reparent_element,
    resolve_layout,
    restate_box,
    set_hidden,
)
from openavc.cloud.tools.ui_rewrites import scrub_page_references
from openavc.cloud.tools.ui_simulate import simulate_ui_action
from openavc.cloud.tools.ui_review import UIReview, WriteNotes
from openavc.ui.control_references import control_reference_report
from openavc.ui.matrix_model import matrix_config_problems
from openavc.ui.page_geometry import first_by_id
from openavc.ui.page_rules import subpage_container_ids
from openavc.ui.page_structure import (
    element_id_holders,
    element_id_issue,
    id_taken,
    master_parent_issue,
    page_id_issue,
    parent_issue,
    parent_issues,
)


# Geometry the model is not allowed to speak any more. 0.8.0 replaced whole-cell
# grid coordinates with percentages, and a stale prompt talking to a current
# instance would otherwise have its `grid_area` quietly parked in the
# forward-compat extras -- the element would draw full-page and nothing would
# say why. Named keys, named replacement, said out loud.
_RETIRED_GEOMETRY = {
    "grid_area": "placement {x, y, w, h} (percentages of the parent box)",
    "grid": "layouts[] with placements, plus the authoring-only snap increment",
    "grid_gap": "nothing -- pages no longer have a gap",
}


def _page_named(project: Any, page_id: str) -> Any:
    """The page with this id, or refused by name."""
    page = next((p for p in project.ui.pages if p.id == page_id), None)
    if page is None:
        raise ToolEditError({"error": f"UI page '{page_id}' not found"})
    return page


def _reject_retired_geometry(data: dict, what: str) -> None:
    """Refuse pre-0.8.0 geometry loudly instead of storing it as an extra."""
    for key, replacement in _RETIRED_GEOMETRY.items():
        if key in data:
            raise ToolEditError({
                "error": f"{what}: '{key}' was removed in project format 0.8.0. Use {replacement}."
            })


def _reject_bad_matrix_config(data: dict, what: str) -> None:
    """Refuse a matrix_config the renderer would answer by drawing less than it says.

    The other matrix checks are the page review's and only warn, because they
    are judgement ("did you mean four destinations?"). These are structure: a
    destination with no ``value`` is not a debatable destination, it is one that
    silently will not be there, and the caller cannot see that in the reply it
    gets back. So this one refuses -- the round trip it costs is cheaper than a
    panel that draws six rows where eight were written.
    """
    if "matrix_config" not in data:
        return
    problems = matrix_config_problems(data["matrix_config"])
    if problems:
        raise ToolEditError({
            "error": f"{what}: " + " ".join(problems),
            "errors": problems,
        })


def _refuse_bad_definition(data: dict, what: str) -> None:
    """What an element's definition is refused for at every door that takes one:
    geometry the format retired, and a ``matrix_config`` that draws less than
    it says."""
    _reject_retired_geometry(data, what)
    _reject_bad_matrix_config(data, what)


def _refuse_bad_master_definition(data: dict, what: str) -> None:
    """An element's refusals, and a box given the way a page element's is.

    A master is valid on every page it appears on, so its box is a percentage
    of the VIEWPORT keyed by orientation -- it borrows no page's layout, which
    is exactly what used to make the same master land somewhere different on
    each page.
    """
    _refuse_bad_definition(data, what)
    if "placement" in data:
        raise ToolEditError({
            "error": f"{what}: use 'placements' keyed by orientation, "
                     f"e.g. {{\"landscape\": {{\"x\": 2, \"y\": 2, \"w\": 20, \"h\": 8}}}}. "
                     f"A master is not part of any page's layout."
        })


def _page_element(project: Any, element_id: str) -> tuple[Any, Any]:
    """The page and element an element update names.

    The first page holding the id, the order the event runtime resolves it in.
    A master is an element too, and looking only at pages made every cross-page
    control unreachable from the element door with a "not found", which reads
    like a typo and invites a retry of the same call; a master's id is pointed
    at the door that can change it.
    """
    for page in project.ui.pages:
        for el in page.elements:
            if el.id == element_id:
                return page, el
    if any(m.id == element_id for m in project.ui.master_elements):
        raise ToolEditError({
            "error": f"'{element_id}' is a master element, not a page element. "
                     f"Use update_master_element to change it."
        })
    raise ToolEditError({"error": f"UI element '{element_id}' not found"})


def _master_named(project: Any, element_id: str) -> Any:
    """The master a master update names; a page element's id is pointed at the
    element door, the other half of :func:`_page_element`."""
    target = next((m for m in project.ui.master_elements if m.id == element_id), None)
    if target is not None:
        return target
    on_page = next(
        (p.id for p in project.ui.pages for el in p.elements if el.id == element_id),
        None,
    )
    if on_page:
        raise ToolEditError({
            "error": f"'{element_id}' is an element on page '{on_page}', not a "
                     f"master. Use update_ui_element to change it."
        })
    raise ToolEditError({"error": f"Master element '{element_id}' not found"})


def _take_placement(el_data: dict, what: str) -> dict | None:
    """Lift an element's box out of its definition, where the box no longer lives.

    Geometry moved off the element and onto the page's layouts in 0.8.0 -- the
    same control can sit in two different places in the landscape and portrait
    arrangements without being duplicated. Callers still describe an element and
    its box in one breath, so the tools split them back apart here. A hide lives
    on an arrangement too, and a create names none, so ``hidden: true`` is
    refused (the update door takes it with a ``layout_id``) and a false one,
    which changes nothing, is dropped rather than stored on the control.
    """
    _refuse_bad_definition(el_data, what)
    if el_data.get("hidden"):
        raise ToolEditError({
            "error": f"{what}: 'hidden' is not set on a new control, since a hide belongs "
                     f"to an arrangement. Create it, then send update_ui_element with "
                     f"hidden: true (and a layout_id for an arrangement other than the primary)."
        })
    el_data.pop("hidden", None)
    place = el_data.pop("placement", None)
    if place is None:
        return None
    if not isinstance(place, dict):
        raise ToolEditError({
            "error": f"{what}: 'placement' must be an object {{x, y, w, h}}, got {type(place).__name__}"
        })
    return place


def _checked_bindings(bindings: dict, project: Any, what: str) -> dict:
    """Bindings in the form the runtime dispatches, or refused in the door's words.

    Every door that takes bindings runs this before anything lands. One action
    written as an object becomes a list of one -- in the caller's own dict too,
    since the normalisation is in place -- and anything the runtime would not
    dispatch is refused, prefixed with whose bindings they were.
    """
    bindings = normalize_bindings(bindings)
    err = validate_bindings(bindings, project)
    if err:
        raise ToolEditError({"error": f"{what}: {err}"})
    return bindings


def _check_created_bindings(el_data: dict, project: Any, what: str) -> None:
    """A create door's bindings, checked in place in the definition it builds from.

    Bindings that are not an object are left to the model, which refuses them
    with the rest of the definition in its own words.
    """
    if isinstance(el_data.get("bindings"), dict):
        el_data["bindings"] = _checked_bindings(el_data["bindings"], project, what)


def _updated_bindings(input: dict, project: Any, what: str) -> dict:
    """An update's bindings, refused here unless they are an object.

    An update assigns fields to a model that does not validate on assignment
    (``UIElement`` has no validate_assignment), so a non-object would persist
    a structurally invalid element rather than be refused by it.
    """
    bindings = input["bindings"]
    if not isinstance(bindings, dict):
        raise ToolEditError({
            "error": f"{what}: 'bindings' must be an object, got {type(bindings).__name__}"
        })
    return _checked_bindings(bindings, project, what)


def _validated_grant(value: Any, what: str) -> Any:
    """Coerce a grant, or say what is wrong with it.

    Checked with a sentence of its own, and the reason is the panel: a grant
    is the whole reach model for author markup, the panel enforces it and
    nothing else can (a WS frame carries no element identity), and the page
    door assigns its fields without the model's check (the element and master
    doors have :func:`_assign_checked`). So a string where a list belongs would
    land intact -- and the panel asks ``grant.devices.includes(id)``, which a
    **string** answers too, matching every device id that is a substring of it.

    Shared by the field assigners of the element, master and page doors,
    which take the same grant.
    """
    if value is None:
        return None
    from openavc.core.project_loader import ElementGrant
    try:
        return ElementGrant(**value) if isinstance(value, dict) else ElementGrant(value)
    except (ValidationError, TypeError) as exc:
        raise ToolEditError({
            "error": f"{what}: 'grant' is not shaped right -- devices and variables "
                     f"are lists of ids, macros and navigate are true/false. ({exc})"
        }) from exc


def _assign_plain_fields(target: Any, fields: dict, what: str, notes: WriteNotes) -> list[str]:
    """Assign every field the caller named that the model declares; the names
    assigned come back, in the caller's order.

    The alternative -- an if-block per settable field -- is what left
    ``update_ui_element`` able to change eight properties of an existing
    element and silently drop the rest. A caller could re-range a fader, fix a
    matrix, or point a custom control at a different file, get
    ``{"status": "updated"}`` back, and have none of it land: ``min`` and
    ``max`` were even read to decide whether to run the range check, and then
    thrown away. The master-element door already worked this way for the same
    reason ("limiting it twice is what left a master image with no way to be
    given a src"); this is that rule, shared, so the two cannot drift again.

    ``fields`` is the call less what its door handles itself (:func:`_left_over`),
    because those do not live on the element: a box and a hide belong to a
    layout, a parent needs the percentage conversion, bindings need validating
    first.

    Each is checked against the model's declaration of it as it is assigned
    (:func:`_assign_checked`); the grant first, with a sentence of its own
    (:func:`_validated_grant` says why), and said back before and after.
    """
    assigned: list[str] = []
    with notes.assigning(target, fields):
        for field, value in fields.items():
            if field == "grant":
                value = _validated_grant(value, what)
            if field == "id":
                raise ToolEditError({
                    "error": f"{what}: an id cannot be changed here -- delete it and add "
                             f"it again under the new id."
                })
            if not hasattr(target, field) and field not in type(target).model_fields:
                # extra='allow' means an unknown field would be stored and never
                # read. Say so rather than accept it silently.
                raise ToolEditError({
                    "error": f"{what}: '{field}' is not a field on a UI element."
                })
            _assign_checked(target, field, value, what)
            assigned.append(field)
    return assigned


def _assign_checked(target: Any, field: str, value: Any, what: str) -> None:
    """One field set, checked against the model's own declaration of it.

    The element models do not validate on assignment, so a raw ``setattr`` of
    a value the field refuses (a number past its bound, a word where a number
    belongs) would be saved as it was sent, and the next load of the project,
    which does validate, would refuse the whole file.
    """
    if field not in type(target).model_fields:
        setattr(target, field, value)
        return
    try:
        type(target).__pydantic_validator__.validate_assignment(target, field, value)
    except ValidationError as exc:
        problems = "; ".join(error["msg"] for error in exc.errors())
        raise ToolEditError({"error": f"{what}: '{field}' {problems}."}) from exc


def _left_over(input: dict, handled: set[str]) -> dict:
    """The fields of a call its door does not handle itself, in the caller's order."""
    return {field: value for field, value in input.items() if field not in handled}


def _refuse_if_locked(target: Any, input: dict, what: str) -> None:
    """A locked element cannot be moved or re-homed, exactly as on the canvas.

    ``locked`` is authoring-time protection: the Builder refuses to drag,
    resize, nudge or delete one (``lockedIdsFor`` + the guards in
    UIBuilderView), and it has no runtime meaning. Nothing here asked, so
    somebody could pin the background art and have it moved out from under
    them on the next request -- the one failure the flag exists to prevent,
    one door over. Property edits stay allowed, the way the Properties panel
    allows them, which is also how the flag gets turned back off. The fields
    refused are the two of :data:`_PLACING` that move a control, named
    placement first; a hide does not move it.
    """
    if not getattr(target, "locked", False):
        return
    blocked = [f for f in ("placement", "parent") if f in input]
    if blocked:
        raise ToolEditError({
            "error": f"{what} is locked, so its {' and '.join(blocked)} cannot be "
                     f"changed. Send locked: false first if you meant to move it."
        })


def _reparent(page: Any, layout: Any, element_id: str, parent: Any) -> None:
    """Into the container named, or onto the page for an empty one."""
    reparent_element(page, element_id, parent or None)


def _show_or_hide(page: Any, layout: Any, element_id: str, hidden: Any) -> None:
    set_hidden(page, layout, element_id, bool(hidden))


#: Where an element update puts the control, in the order it is put there:
#: its container, its box, whether it shows in the arrangement named. None of
#: the three lives on the element (:func:`_place_element` says why the order).
_PLACING = {
    "parent": _reparent,
    "placement": restate_box,
    "hidden": _show_or_hide,
}

#: The fields of an element update its door handles itself: which element and
#: which arrangement the call names, where the control goes (:data:`_PLACING`),
#: and its bindings, checked before anything moves. The rest are plain fields
#: on the element (:func:`_assign_plain_fields`).
_ELEMENT_DOOR_FIELDS = {"element_id", "layout_id", "bindings", *_PLACING}


def _place_element(page: Any, layout: Any, element_id: str, input: dict) -> list[str]:
    """Where an element update puts the control: its container, then its box,
    then whether it shows in the arrangement named; the names it changed.

    None of the three lives on the element. Percentages are of the parent box,
    so changing only the parent teleports the element: the conversion runs
    across every arrangement -- including when the caller also states a box,
    because the stated box lands in ONE layout and a variant with its own
    delta would otherwise keep a box still expressed in the old parent's
    space. The same guards apply either way; the old stated-box shortcut
    skipped them, which let a parent cycle into the project. The stated box
    comes after the reparent, so it overrides the conversion in the layout
    named and the other arrangements keep the converted one.
    """
    changed: list[str] = []
    for field, place in _PLACING.items():
        if field in input:
            place(page, layout, element_id, input[field])
            changed.append(field)
    return changed


def _refuse_locked_deletes(project: Any, ids: set) -> None:
    """A locked control is protected from deletion for the reason the canvas
    protects it from the Delete key: it was pinned on purpose. Every one in the
    call is named, because a batch of twenty that holds one pinned logo should
    say which."""
    pinned = sorted(
        el.id
        for page in project.ui.pages
        for el in page.elements
        if el.id in ids and getattr(el, "locked", False)
    )
    if pinned:
        raise ToolEditError({
            "error": "Locked, so nothing was deleted: "
                     + ", ".join(f"'{i}'" for i in pinned)
                     + ". Unlock with update_ui_element locked: false first."
        })


def _delete_elements(project: Any, ids: set) -> list[str]:
    """The controls in ``ids`` deleted from every page; each id comes back once
    per page that held it. Nothing is deleted when one is locked or none is
    there."""
    _refuse_locked_deletes(project, ids)
    deleted: list[str] = []
    for page in project.ui.pages:
        deleted.extend(remove_elements(page, ids))
    if not deleted:
        raise ToolEditError({"error": "No matching elements found"})
    return deleted


def _scripts_dir(engine: Any) -> Path | None:
    """The folder of scripts beside the loaded project file, or None with no file."""
    path = getattr(engine, "project_path", None)
    return path.parent / "scripts" if isinstance(path, Path) else None


def _still_named(project: Any, ids: Iterable[str], scripts_dir: Path | None) -> dict:
    """What ``project`` still names each deleted control in ``ids`` from, by
    id (``ui/control_references.control_reference_report``); a control named
    by nothing, or still in the project, is left out."""
    reports = {
        element_id: control_reference_report(project, element_id, scripts_dir)
        for element_id in sorted(set(ids))
    }
    return {element_id: report for element_id, report in reports.items() if report}


def _page_delete_impact(project: Any, deleted: Any, scripts_dir: Path | None) -> dict:
    """What a page delete took: how many controls, and what ``project`` still
    names each of them from (:func:`_still_named`); empty for a page with none."""
    taken = [el.id for el in deleted.elements]
    if not taken:
        return {}
    named = _still_named(project, taken, scripts_dir)
    return {"elements_removed": len(taken), **({"still_named": named} if named else {})}


def _element_ids_refusal(element_ids: Any) -> str | None:
    """Why a delete's ``element_ids`` cannot be used, or None. Checked before
    the edit: an id that is not a string can match nothing, and the reply that
    sorts the ids not found must not fail after the delete has landed."""
    if not isinstance(element_ids, list):
        return f"element_ids must be a list of element id strings, got {type(element_ids).__name__}"
    for n, el_id in enumerate(element_ids, 1):
        if not isinstance(el_id, str):
            return (f"element_ids must be a list of element id strings; "
                    f"item {n} is {type(el_id).__name__}")
    return None


def _deleted_reply(ids: set, deleted: list[str]) -> dict:
    """What a delete says back: the ids it deleted, and each one it did not find.

    The deletes that DID land are kept -- an id that is already gone is not a
    reason to put twenty-seven elements back. But it is said, because the
    caller otherwise has to diff two lists to notice.
    """
    result = {"status": "deleted", "element_ids": sorted(deleted)}
    missing = sorted(ids - set(deleted))
    if missing:
        result["not_found"] = missing
        result["warnings"] = [
            f"No element with id '{el_id}' on any page, so nothing was deleted for it."
            for el_id in missing
        ]
    return result


def _problem(exc: Exception, el_id: str) -> str:
    """One rejected element, said the way the single-element path says it."""
    if isinstance(exc, ToolEditError):
        return str(exc.result.get("error", exc))
    return f"Element '{el_id}': {exc}"


def _batch_error(problems: list[str], verb: str) -> ToolEditError:
    """Every offender in one reply, rather than the first one N times over.

    A batch write is atomic, so a rejected call used to teach the caller about
    exactly one problem while throwing away the other twenty-nine they could
    have fixed in the same turn. Thirty elements with three mistakes in them
    cost three round trips; they should cost one.

    The full list goes in ``error`` as well as ``errors``, because a caller that
    only reads the message would otherwise still be hunting them one at a time.
    """
    count = f"{len(problems)} elements" if len(problems) > 1 else "1 element"
    return ToolEditError({
        "error": f"{count} could not be {verb}: " + "; ".join(problems),
        "errors": problems,
    })


class _NewElements:
    """One create call's new controls, every one checked before any lands.

    The write is atomic either way; the only question is whether the caller
    learns about one mistake or all of them, so each refusal is kept and they
    come back together. Every definition goes through the same three checks,
    in this order: what every door refuses (retired geometry, a matrix that
    draws less than it says), its box lifted out of it, and its bindings
    checked in place. A door that builds each control itself hands ``build``,
    whose refusal is kept the same way.
    """

    def __init__(self, project: Any) -> None:
        self.project = project
        self.problems: list[str] = []
        self.id_holders = element_id_holders(project.ui.pages, project.ui.master_elements)
        self.seen: set = set()

    def refuse(self, problem: str) -> None:
        self.problems.append(problem)

    def taken(self, el_id: Any) -> str | None:
        """Why a new control cannot have this id, or None when it can: it is
        not spelled as an id may be (``page_structure.element_id_issue``), a
        control already holds it (``page_structure.id_taken``), or another in
        this call does."""
        issue = element_id_issue(el_id) or id_taken(el_id, self.id_holders.get(el_id, ()))
        if issue is not None:
            return issue.message
        if el_id in self.seen:
            # Two elements with one id: the second silently replaced the first at
            # render time, and nothing said so.
            return f"Element '{el_id}' appears twice in this batch"
        return None

    def claim(self, el_id: Any) -> bool:
        """Take the id for this call, or refuse it (the refusal kept); True when
        taken. A definition with no id is left to the model, which refuses it
        as required."""
        if el_id is None:
            return True
        taken = self.taken(el_id)
        if taken:
            self.refuse(taken)
            return False
        self.seen.add(el_id)
        return True

    def prepare(self, el_data: dict, build: Any = None) -> tuple[Any, Any] | None:
        """(its box, the control ``build`` made) for one definition, or None
        when it was refused, the refusal kept."""
        el_id = el_data.get("id", "?")
        what = f"Element '{el_id}'"
        try:
            place = _take_placement(el_data, what)
            _check_created_bindings(el_data, self.project, what)
            return place, (build(el_data) if build else None)
        except (ToolEditError, ValueError) as exc:
            self.problems.append(_problem(exc, el_id))
            return None

    def check(self) -> None:
        """Refuse the whole batch, naming every offender, when any was refused."""
        if self.problems:
            raise _batch_error(self.problems, "added")

    def checked_boxes(self, elements: list) -> dict[str, dict]:
        """A new page's controls checked, and their boxes by id.

        The page's model builds the controls, so one that is not an object is
        left to it, refused with the rest of the page.
        """
        boxes: dict[str, dict] = {}
        for el_data in elements:
            if isinstance(el_data, dict) and not self.claim(el_data.get("id")):
                continue
            made = self.prepare(el_data) if isinstance(el_data, dict) else None
            if made and made[0] is not None:
                boxes[el_data.get("id", "?")] = made[0]
        self.check()
        return boxes


class _NewControls(_NewElements):
    """New controls for a page that already exists, built here and landed together.

    An id must be spelled as one may be, free on every page and master, and
    used once in the call (``taken``). A container must be a group on the page or one accepted
    earlier in the same call: a container and its children can arrive
    together, so each control accepted becomes a candidate parent for the next
    (``holders`` grows as they are).
    """

    def __init__(self, project: Any, page: Any) -> None:
        super().__init__(project)
        self.page = page
        self.holders = first_by_id(page.elements)
        self.accepted: list[tuple[Any, dict | None]] = []

    def accept(self, elements: list) -> None:
        """Every definition taken in order, then the batch refused if any was."""
        for el_data in elements:
            self._take(el_data)
        self.check()

    def _take(self, el_data: dict) -> None:
        if not self.claim(el_data.get("id")):
            return
        made = self.prepare(el_data, self._build)
        if made is not None:
            place, element = made
            self.accepted.append((element, place))
            self.holders[element.id] = element

    def _build(self, el_data: dict) -> Any:
        from openavc.core.project_loader import UIElement

        element = UIElement(**el_data)
        issue = parent_issue(element.id, element.parent, self.holders, self.page.id)
        if issue is not None:
            raise ToolEditError({"error": issue.message})
        return element

    def land(self, notes: WriteNotes) -> None:
        """The accepted controls onto the page, in the order they came, each
        with what it may reach named, their boxes in the primary."""
        for element, _ in self.accepted:
            self.page.elements.append(element)
            # A grant arriving on a create is no more visible afterwards for
            # having arrived early.
            notes.created_on(element)
        place_in_primary(self.page, {
            element.id: place for element, place in self.accepted if place is not None
        })


def _refuse_master_parent(master_id: Any, data: dict) -> None:
    """A master sits on the screen, so a definition giving it a container is
    refused."""
    issue = master_parent_issue(master_id, data.get("parent"))
    if issue is not None:
        raise ToolEditError({"error": issue.message})


def _new_master(project: Any, el_data: dict) -> Any:
    """A master built from its definition, refused in this order: what its
    definition may not say, an id not spelled as one may be, an id already
    taken (a master draws on every page it names, so its id may be no page's
    control and no other master's), a container, its bindings."""
    from openavc.core.project_loader import MasterElement

    what = f"Master element '{el_data['id']}'"
    _refuse_bad_master_definition(el_data, what)
    holders = element_id_holders(project.ui.pages, project.ui.master_elements)
    taken = element_id_issue(el_data["id"], master=True) or id_taken(
        el_data["id"], holders.get(el_data["id"], ()), master=True,
    )
    if taken is not None:
        raise ToolEditError({"error": taken.message})
    _refuse_master_parent(el_data["id"], el_data)
    _check_created_bindings(el_data, project, what)
    if isinstance(el_data.get("placements"), dict):
        el_data["placements"] = master_boxes(el_data["placements"])
    return MasterElement(**el_data)


def _set_master_bindings(project: Any, target: Any, input: dict, what: str) -> None:
    """Refused unless the runtime would dispatch them."""
    target.bindings = _updated_bindings(input, project, what)


def _merge_master_placements(project: Any, target: Any, input: dict, what: str) -> None:
    """Merged per orientation, so moving the landscape box does not blank the
    portrait one."""
    merge_master_boxes(target, input["placements"], what)


#: The fields of a master update checked or merged rather than assigned, in
#: the order they apply (:func:`_master_own_fields`).
_MASTER_OWN = {
    "bindings": _set_master_bindings,
    "placements": _merge_master_placements,
}

#: The fields of a master update its door handles itself: which master the
#: call names, and :data:`_MASTER_OWN`. ``placement`` is kept from the plain
#: assigner too, though :func:`_refuse_bad_master_definition` refuses it first.
_MASTER_DOOR_FIELDS = {"element_id", "placement", *_MASTER_OWN}


def _master_own_fields(project: Any, target: Any, input: dict, what: str) -> list[str]:
    """Every field of :data:`_MASTER_OWN` the call names, in the table's
    order; the names it changed."""
    changed: list[str] = []
    for field, apply in _MASTER_OWN.items():
        if field in input:
            apply(project, target, input, what)
            changed.append(field)
    return changed


def _new_page(project: Any, page_id: str, input: dict) -> Any:
    """A new page built from the call, its controls' boxes in its primary.

    Refused in this order: an id already taken or one starting with ``$``,
    page geometry the format retired, then every inline control (what
    ``add_ui_elements`` puts each through -- otherwise a page created with its
    elements in one call keeps bindings nothing validated, and buttons
    silently do nothing), then an overlay box outside its range, in the words
    the update door uses, then the page itself as the model sees it, then its
    arrangements as the update door refuses them, then its controls'
    containers as the element doors refuse them.
    """
    taken = page_id_issue(page_id, [p.id for p in project.ui.pages])
    if taken is not None:
        raise ToolEditError({"error": taken.message})
    _reject_retired_geometry(input, f"Page '{page_id}'")
    elements = input.get("elements", [])
    boxes = _NewElements(project).checked_boxes(elements)
    if isinstance(input.get("overlay"), dict):
        _overlay_model(input["overlay"], f"Page '{page_id}'")
    page = _page_model(page_id, elements, {
        name: input[name] for name in _PAGE_FIELDS if name in input
    })
    _refuse_new_page_structure(page)
    place_in_primary(page, boxes)
    return page


def _refuse_new_page_structure(page: Any) -> None:
    """A new page's arrangements as the update door refuses them, then its
    controls' containers as the element doors refuse them, each control
    named."""
    refuse_new_page_layouts(page)
    containers = parent_issues(page)
    if containers:
        raise _batch_error([issue.message for issue in containers], "added")


def _page_model(page_id: str, elements: list, given: dict) -> Any:
    """A page built through the model from the fields the AI may set.

    Through the model rather than field by field, so a page can be created as
    one that draws its own markup instead of having to be created and then
    converted. Pydantic answers for the Literal and the grant shape here; the
    update door checks them by hand because assignment does not.
    """
    from openavc.core.project_loader import UIPage

    try:
        return UIPage(
            id=page_id,
            elements=elements,
            **{"name": page_id, "snap": {}, "layouts": [], **given},
        )
    except ValidationError as exc:
        raise ToolEditError({
            "error": f"Page '{page_id}' is not shaped right: {exc}"
        }) from exc


def _set_layouts(page: Any, value: Any, what: str) -> None:
    """Every setter takes ``what`` (whose field it is), the table's one shape;
    the layouts write names each arrangement itself."""
    apply_layouts(page, value)


def _set_snap(page: Any, value: Any, what: str) -> None:
    """Partial merge: omitted fields keep their values (the increment is not
    reset to the defaults) and forward-compat keys survive."""
    from openavc.core.project_loader import SnapConfig
    page.snap = merge_forward_compat(page.snap, SnapConfig, value)


def _set_overlay(page: Any, value: Any, what: str) -> None:
    page.overlay = _overlay_model(value, what) if value else None


def _overlay_model(value: dict, what: str) -> Any:
    """The overlay settings built through the model, a width or height
    outside the range it takes refused in the door's words: at 0 or less the
    panel draws the dialog as nothing over a dimmed screen. Any other shape
    the model refuses is its to say."""
    from openavc.core.project_loader import OVERLAY_BOX_MAX, OVERLAY_BOX_MIN, OverlayConfig

    try:
        return OverlayConfig(**value)
    except ValidationError as exc:
        sides = [e["loc"][0] for e in exc.errors() if e["loc"] and e["loc"][0] in ("width", "height")]
        if not sides:
            raise
        raise ToolEditError({
            "error": f"{what}: overlay {sides[0]} is a percentage of the screen, from "
                     f"{OVERLAY_BOX_MIN} to {OVERLAY_BOX_MAX}, not {value[sides[0]]!r}. "
                     f"Leave it out for the default size."
        }) from exc


def _set_theme(page: Any, value: Any, what: str) -> None:
    """None is the project's theme again. That there is such a theme is asked
    before the write (``UIToolsMixin._page_theme_problem``)."""
    page.theme_id = value or ""


def _set_background(page: Any, value: Any, what: str) -> None:
    from openavc.core.project_loader import PageBackground
    page.background = PageBackground(**value) if value else None


def _set_render_mode(page: Any, value: Any, what: str) -> None:
    """Checked rather than assigned: the model keeps any word (a later release's), so
    "Custom" or a typo would land and the page would quietly draw its elements."""
    from openavc.core.project_loader import UIPage, choice_rule

    if value not in choice_rule(UIPage, "render_mode").words:
        raise ToolEditError({
            "error": f"{what}: render_mode is 'elements' (draw the page's own "
                     f"controls) or 'custom' (give the screen to a page in the "
                     f"project's ui/ folder), not {value!r}."
        })
    page.render_mode = value


def _set_grant(page: Any, value: Any, what: str) -> None:
    page.grant = _validated_grant(value, what)


def _set_plain(field: str) -> Any:
    def assign(page: Any, value: Any, what: str) -> None:
        setattr(page, field, value)
    return assign


class _PageField(NamedTuple):
    """How an update assigns one page field, and whether writing it hands the
    page over: what the page draws, or what its markup may reach, changes
    though nothing moved, the write whose mistake is invisible, so it is
    reviewed."""

    assign: Any
    hands_over: bool = False


#: Every page field the AI may set, in the order an update applies them and
#: names them in its reply. The create door hands the same fields to the
#: model, which validates as it constructs; an update assigns, which validates
#: nothing, so the fields a wrong value would break are converted or checked
#: here. What the page DRAWS (its own controls, or one page out of the
#: project's ui/ folder given the whole screen) is settable at both doors: a
#: page the AI can read as ``render_mode: "custom"`` and cannot set back is the
#: element door's old defect one level up.
_PAGE_FIELDS = {
    "name": _PageField(_set_plain("name")),
    "layouts": _PageField(_set_layouts),
    "snap": _PageField(_set_snap),
    "page_type": _PageField(_set_plain("page_type")),
    "overlay": _PageField(_set_overlay),
    "theme_id": _PageField(_set_theme),
    "background": _PageField(_set_background),
    "render_mode": _PageField(_set_render_mode, hands_over=True),
    "custom_file": _PageField(_set_plain("custom_file"), hands_over=True),
    "custom_config": _PageField(_set_plain("custom_config")),
    "grant": _PageField(_set_grant, hands_over=True),
}


def _assign_page_fields(page: Any, input: dict, what: str, notes: WriteNotes) -> list[str]:
    """Assign every page field the caller named, the way the table says; the
    names assigned come back in the table's order, and a grant is said back
    before and after."""
    assigned: list[str] = []
    with notes.assigning(page, input):
        for name, field in _PAGE_FIELDS.items():
            if name in input:
                field.assign(page, input[name], what)
                assigned.append(name)
    return assigned


def _page_update_touches(input: dict) -> set[str] | None:
    """The elements a page update answers for, or None when it has nothing to review.

    Only a layouts edit moves anything, and it answers for the boxes it named
    -- a rename or a background swap has no geometry to measure. A write of a
    field that hands the page over (``_PageField.hands_over``) is reviewed even
    though nothing moved.
    """
    moved = {
        el_id
        for entry in (input.get("layouts") or [])
        if isinstance(entry, dict)
        for el_id in (entry.get("placements") or {})
    } if "layouts" in input else set()
    hands_over = any(name in input for name, field in _PAGE_FIELDS.items() if field.hands_over)
    return moved if moved or hands_over else None


class UIToolsMixin:
    """UI page CRUD, element management, master elements, and action simulation."""

    def _review_of(self, engine: Any, project: Any) -> UIReview:
        """The review a write or ``review_ui`` asks of this project: the engine
        for its ui/ folder, this handler's devices for what drivers declare."""
        return UIReview(engine, self._devices, project)

    async def _apply_ui_edit(self, engine: Any, mutate: Any) -> dict | None:
        """``apply_tool_edit`` for a write that reviews what it wrote: the
        mutate is handed the project it writes and that project's review.

        So a write reviews the copy it is changing and nothing else; the
        engine's own project is still the one from before the write. The
        review asks nothing until a check runs, so a write refused before
        it reviews costs nothing.
        """
        return await apply_tool_edit(
            engine, lambda project: mutate(project, self._review_of(engine, project)),
        )

    def _page_theme_problem(self, input: dict) -> dict | None:
        """Why a page cannot have the theme a write names for it: the panel
        draws a page whose theme is not there in the project's, and nothing
        would say so. None for one it can, and for none named."""
        found = self._find_theme(input) if input.get("theme_id") else {}
        return found if "error" in found else None

    async def _get_ui_page(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}
        page_id = input.get("page_id", "")
        for p in engine.project.ui.pages:
            if p.id == page_id:
                # Unset fields left out: an element carries some sixty optional
                # ones, and a page sent with every one as null ran to four times
                # its size.
                return p.model_dump(mode="json", exclude_none=True)
        return {"error": f"UI page '{page_id}' not found"}

    async def _add_ui_page(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        page_id = input.get("id", "")
        if not page_id:
            return {"error": "Page ID is required"}
        problem = self._page_theme_problem(input)
        if problem:
            return problem

        notes = WriteNotes()

        def mutate(project, review):
            new_page = _new_page(project, page_id, input)
            # A UI-only change just swaps the project and pushes the new
            # ui.definition to connected panels.
            project.ui.pages.append(new_page)
            notes.created(new_page)
            # Each inline control's grant, as add_ui_elements says back.
            for element in new_page.elements:
                notes.created_on(element)
            notes.add(*review.write(new_page, {el.id for el in new_page.elements}))

        err = await self._apply_ui_edit(engine, mutate)
        if err:
            return err

        return notes.reply({"status": "created", "id": page_id})

    async def _update_ui_page(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        problem = self._page_theme_problem(input)
        if problem:
            return problem

        page_id = input.get("page_id", "")
        changed = []
        notes = WriteNotes()

        def mutate(project, review):
            page = _page_named(project, page_id)
            what = f"Page '{page_id}'"
            _reject_retired_geometry(input, what)
            changed.extend(_assign_page_fields(page, input, what, notes))
            if not changed:
                raise ToolEditError({"error": "No fields to update"})

            # Nothing here expresses a range, so no auto-fill.
            touched = _page_update_touches(input)
            if touched is not None:
                notes.add(*review.write(page, touched, ranges=False))

        err = await self._apply_ui_edit(engine, mutate)
        if err:
            return err

        return notes.reply({"status": "updated", "page_id": page_id, "changed": changed})

    async def _delete_ui_page(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        page_id = input.get("page_id", "")
        impact: dict = {}

        def mutate(project):
            deleted = _page_named(project, page_id)
            project.ui.pages = [p for p in project.ui.pages if p.id != page_id]
            scrub_page_references(project, page_id, subpage_container_ids([deleted]))
            impact.update(_page_delete_impact(project, deleted, _scripts_dir(engine)))

        err = await apply_tool_edit(engine, mutate)
        if err:
            return err

        result: dict = {"status": "deleted", "id": page_id}
        if impact:
            result["impact"] = impact
        return result

    async def _add_ui_elements(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        page_id = input.get("page_id", "")
        elements = input.get("elements", [])
        if not elements:
            return {"error": "No elements provided"}

        notes = WriteNotes()

        def mutate(project, review):
            batch = _NewControls(project, _page_named(project, page_id))
            batch.accept(elements)
            batch.land(notes)
            notes.add(*review.write(batch.page, {el.get("id", "") for el in elements}))

        err = await self._apply_ui_edit(engine, mutate)
        if err:
            return err

        return notes.reply({
            "status": "created", "page_id": page_id,
            "element_ids": [el.get("id", "") for el in elements],
        })

    async def _update_ui_element(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        element_id = input.get("element_id", "")
        notes = WriteNotes()
        # What actually landed, named in the reply. A caller that asked for a
        # grant change and a range change should not have to re-read the
        # element to find out which of them the door accepted.
        changed: list[str] = []
        # An edit that says nothing about a control's range gets no auto-fill:
        # completing a bound the caller never mentioned would be a surprise
        # mutation on an unrelated update.
        touches_range = any(
            field in input for field in ("bindings", "min", "max", "step", "unit")
        )

        def mutate(project, review):
            target_page, target_el = _page_element(project, element_id)
            _refuse_bad_definition(input, f"Element '{element_id}'")
            # Geometry and per-layout visibility belong to one arrangement. The
            # primary is where a box lives unless the caller is authoring a
            # variant and says so.
            layout = resolve_layout(target_page, input.get("layout_id"))

            # Bindings are checked before any field moves, so a refused update
            # changes nothing.
            if "bindings" in input:
                bindings = _updated_bindings(input, project, f"Element '{element_id}'")

            _refuse_if_locked(target_el, input, f"Element '{element_id}'")
            changed.extend(_place_element(target_page, layout, element_id, input))
            if "bindings" in input:
                target_el.bindings = bindings
                changed.append("bindings")

            # Everything else is a plain field on the element.
            changed.extend(_assign_plain_fields(
                target_el, _left_over(input, _ELEMENT_DOOR_FIELDS),
                f"Element '{element_id}'", notes,
            ))

            notes.add(*review.write(target_page, {element_id}, ranges=touches_range))

        err = await self._apply_ui_edit(engine, mutate)
        if err:
            return err

        return notes.reply({
            "status": "updated", "element_id": element_id, "changed": sorted(changed),
        })

    async def _delete_ui_elements(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        element_ids = input.get("element_ids", [])
        if not element_ids:
            return {"error": "No element_ids provided"}
        refusal = _element_ids_refusal(element_ids)
        if refusal:
            return {"error": refusal}

        ids_set = set(element_ids)
        deleted: list[str] = []
        impact: dict = {}

        def mutate(project):
            deleted.extend(_delete_elements(project, ids_set))
            impact.update(_still_named(project, deleted, _scripts_dir(engine)))

        err = await apply_tool_edit(engine, mutate)
        if err:
            return err
        result = _deleted_reply(ids_set, deleted)
        if impact:
            result["impact"] = impact
        return result

    async def _add_master_element(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        element_id = input.get("id", "")
        if not element_id:
            return {"error": "Element ID is required"}

        el_data = {k: v for k, v in input.items() if k != "id"}
        el_data["id"] = element_id
        notes = WriteNotes()

        def mutate(project):
            new_el = _new_master(project, el_data)
            project.ui.master_elements.append(new_el)
            notes.created(new_el)
            notes.add(self._review_of(engine, project).master(new_el))

        err = await apply_tool_edit(engine, mutate)
        if err:
            return err

        return notes.reply({"status": "created", "id": element_id})

    async def _update_master_element(self, input: dict) -> Any:
        """Change a master element in place.

        Its absence was not a small gap. ``update_ui_element`` looks only at
        pages, so the only way to change a master was to delete it and build it
        again -- re-sending its style, placements, bindings and page list from
        scratch every time, with anything forgotten silently gone. A logo whose
        `src` needed setting could not be reached at all.

        Partial, like ``update_ui_element``: fields absent from the call keep
        their current values, and ``placements`` merges per orientation so
        moving the landscape box does not blank the portrait one.
        """
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        element_id = input.get("element_id", "")
        if not element_id:
            return {"error": "element_id is required"}
        changed: list[str] = []
        notes = WriteNotes()

        def mutate(project):
            what = f"Master element '{element_id}'"
            target = _master_named(project, element_id)
            _refuse_bad_master_definition(input, what)
            _refuse_master_parent(element_id, input)
            changed.extend(_master_own_fields(project, target, input, what))

            # Everything else is a plain field on the element. Anything the
            # model declares is settable -- the schema is what limits the
            # caller, and limiting it twice is what left a master image with no
            # way to be given a src. Shared with update_ui_element, which had
            # exactly that defect until the rule moved into one place. A
            # master can be a custom control too, drawn on every page, so its
            # grant is said back the same way.
            changed.extend(_assign_plain_fields(
                target, _left_over(input, _MASTER_DOOR_FIELDS), what, notes,
            ))

            if not changed:
                raise ToolEditError({"error": "No fields to update"})
            notes.add(self._review_of(engine, project).master(target))

        err = await apply_tool_edit(engine, mutate)
        if err:
            return err

        return notes.reply({"status": "updated", "element_id": element_id, "changed": changed})

    async def _delete_master_element(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        element_id = input.get("element_id", "")
        impact: dict = {}

        def mutate(project):
            original_count = len(project.ui.master_elements)
            project.ui.master_elements = [
                el for el in project.ui.master_elements if el.id != element_id
            ]
            if len(project.ui.master_elements) == original_count:
                raise ToolEditError({"error": f"Master element '{element_id}' not found"})
            impact.update(_still_named(project, [element_id], _scripts_dir(engine)))

        err = await apply_tool_edit(engine, mutate)
        if err:
            return err

        result = {"status": "deleted", "element_id": element_id}
        if impact:
            result["impact"] = impact
        return result

    async def _review_ui(self, input: dict) -> Any:
        """Re-run every UI check across the whole project, or one page, on demand."""
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}
        return self._review_of(engine, engine.project).whole(input.get("page_id"))

    async def _simulate_ui_action(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine:
            return {"error": "Engine not available"}
        return await simulate_ui_action(engine, self._agent.state, input)
