"""What a page's bindings POINT AT, and whether any of it is there.

(Plus one thing about their SHAPE. An action list written as a single object
rather than an array is checked here because this is the module that walks every
``do`` slot and has to normalise that shape anyway; giving it a home of its own
would be a third module for one finding.)


``page_review`` answers what a page will draw wrong. This answers a different
question with the same posture: an element can be perfectly sized, perfectly
bound, and aimed at a macro that does not exist. The button draws, it takes a
press, and nothing happens -- ``ui_events``' dispatch chain ends without an
``else``, so there is no log line either.

Why this is a separate module from the review it rides beside
------------------------------------------------------------
Every check here needs the PROJECT (its pages, devices and macros) or the
driver registry, and ``review_page`` deliberately takes only a page. More to the
point, the Builder already runs these checks -- ``validateProject`` (in
``validateProject.ts``) has resolved page ids, device ids and macro ids for a
while, including recursion into ``value_map``. So this is not a mirror waiting
to be written; it is the AI door catching up to the surface a human already had.
Keeping it out of ``page_review`` keeps that straight: what lives there is
mirrored byte for byte in ``reviewPage`` and pinned by
``tests/test_ui_review_parity.py``; what lives here is answered by
``validateProject`` on the other side, in the Validate panel, in its own words.

One of these the Builder cannot do at all: nothing there compares a
``value_map`` against the select's own options. Nor does it judge a Set
Variable action's ``ui.`` key (``ui/overrides``): its picker offers only the
project's controls and the properties the panel draws on each, so a key it
writes names a control that was there. A second one it could not
either -- it has no driver command list in ``validateProject``, so a command
name is unchecked there -- and the half of that which matters most, whether a
named command has the parameters its driver requires, it now ASKS for
(``POST /api/ui/validate-actions``) rather than answering from a copy of the
rule it would have to keep in step.

What is deliberately NOT checked
--------------------------------
``var.`` keys. A script or a macro can create one at any time, so an undeclared
variable is not evidence of a mistake.

A device key's PROPERTY is checked, because a typo'd property is at least as
common as a typo'd device -- but only where the driver declares a set to check
against, and never for the platform's own device properties (``online``,
``offline_reason``, ...), which no DRIVER_INFO contains and which are the
commonest bindings on any panel.

A child ID is checked the same narrow way, and for the same reason the property
is: a page that repeats one block per output gets the NUMBER wrong far more
often than the name, and ``output.7`` on a four-output frame draws perfectly
while binding to nothing. Only against a roster the driver DECLARES -- a fixed
count or a literal list, or a config field this device has actually filled in.
Never against the live roster, because a page is usually authored before the
device is connected and an unconnected device has no children at all; and never
when ``count_from_state`` is declared beside ``count_from``, because the device
resizes the roster once it answers.

Everything here WARNS. The write lands and the findings ride back with it, for
the same reason as the rest of the review: a rejection costs a whole round trip,
a warning costs nothing.

How the checks are laid out
---------------------------
``reference_findings`` builds one ``_Project`` (the project's ids and the
lookups its caller injects), reports what the page itself names, then runs
``_ELEMENT_CHECKS`` on each element the write answers for, in that order. An
action is judged by ``_ACTION_CHECKS`` under its name, at a ``_Site`` (its
control, its path, the options a value_map answers to). A state key a control
reads is a ``_Read``, judged by ``_read_finding`` whether it is written under
``bindings.show`` or in ``matrix_config``. So a new lookup is a ``_Project``
field, its keyword on ``reference_findings`` and the line there that passes it
in; a new element check, or a new
action that names something, is one entry in its table. Which actions are
walked is ``_do_findings``: the places the press itself runs
(``ui_events.action_slots``), in the order ``ui_events.actions_in_place``
lists them: each ``do`` list, the off action and long-press action a press
action holds, each matrix row's own route, and every value_map's entries. An
action written where nothing runs it is not asked about. The page review
walks the same places (``do_action_dicts``), and
``tests/test_ui_action_slots.py`` holds both to the walk.

A page named outside the pages' controls (the idle page, a master's
``pages``, a macro's page move) is ``ui/missing_pages.py``'s, which the
Builder's Validate asks rather than answering itself.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from openavc.core.condition_eval import match_key
from openavc.core.value_words import value_words
from openavc.core.plugin_extension_rules import is_panel_element_name
from openavc.core.ui_events import (
    DESTINATION_ROUTE,
    VALUE_MAP_ENTRIES,
    ActionSlot,
    action_slots,
    actions_in_place,
)
from openavc.drivers.param_labels import param_label
from openavc.drivers.param_validation import required_param_sentence
from openavc.ui.page_review import Finding, _entry_name
from openavc.ui.missing_pages import (
    PageNames,
    no_such_container,
    no_such_subpage,
    opens_inside_itself,
    switch_inside_itself,
    wrong_move,
)
from openavc.ui.page_rules import NAVIGATION_WORDS, SUBPAGE_CONTAINER

#: Navigation targets that are not page ids and never will be: the page rules'
#: navigation words (``ui/page_rules.py``).
#:
#: The panel resolves both itself (``navigateToPage``): ``$back`` dismisses an
#: open overlay or pops the page history, ``$dismiss`` closes an overlay and
#: nothing else. ``macro_engine`` has whitelisted them since they shipped; this
#: module did not, so the one validator an authoring client actually reads
#: reported the documented spelling as a dangling page. What that costs is not
#: the warning -- it is that believing it means hardcoding a page id into a
#: confirm dialog's Cancel button, which makes the dialog single-use.
NAVIGATION_SENTINELS = frozenset(NAVIGATION_WORDS)

#: The kind of a finding about a sub-page shown in a container it is drawn
#: around: nothing is missing, and the panel still draws nothing there.
INSIDE_ITSELF = "subpage_inside_itself"

#: Every interaction slot an element can carry actions under. The same set
#: ``ui_events`` dispatches and the Builder's ACTION_SLOTS enumerates.
ACTION_SLOTS = (
    "press", "release", "hold", "change", "submit", "select",
    "route", "audio_route", "mute_route", "audio_mute_route",
)


def _mapping(value: Any) -> Mapping[str, Any] | None:
    if isinstance(value, Mapping):
        return value
    dump = getattr(value, "model_dump", None)
    return dump() if callable(dump) else None


@dataclass(frozen=True)
class _Project:
    """What the project holds, and what its drivers, plugins and ``ui/`` folder say.

    ``reference_findings`` builds one per call from its keyword arguments and
    every check below reads it, so a new question for the platform is a field
    here, its keyword there and the line that passes it in, not an argument
    passed down every function in the file. Each lookup answers None for "no
    opinion", which never warns; what an EMPTY answer means is each check's own
    call (an empty command list warns, an empty roster does not).
    """

    page_ids: set[str]
    device_ids: set[str]
    macro_ids: set[str]
    subpage_ids: set[str] | None = None
    container_ids: set[str] | None = None
    around: Callable[[str, str], list[tuple[str, str]] | None] | None = None
    device_commands: Callable[[str], set[str] | None] | None = None
    plugin_elements: Callable[[str], set[str] | None] | None = None
    undeclared_property: Callable[[str], set[str] | None] | None = None
    unknown_child_id: Callable[[str], set[str] | None] | None = None
    missing_params: Callable[[Mapping[str, Any]], list[str] | None] | None = None
    required_sentence: Callable[[Mapping[str, Any], str], str] | None = None
    file_command: Callable[[Mapping[str, Any]], str | None] | None = None
    ui_files: set[str] | None = None
    override_note: Callable[[str], str | None] | None = None

    @property
    def names(self) -> PageNames:
        """What a page move and a sub-page switch may name here."""
        return PageNames(self.page_ids, self.subpage_ids, self.container_ids, self.around)


@dataclass(frozen=True)
class _Holder:
    """What holds a reference -- a control, or the page itself -- and how a finding about it reads."""

    id: str
    what: str
    """The word in brackets after the id: the control's type, or ``page``."""

    def finding(self, kind: str, said: str, *key: str) -> Finding:
        """``<id> (<what>) <said>``, keyed by the kind, this id, then ``key``."""
        return Finding(self.id, kind, f"{self.id} ({self.what}) {said}", key=(kind, self.id, *key))


@dataclass(frozen=True)
class _Control(_Holder):
    """One element of the page being checked, as the page walk found it."""

    dump: Mapping[str, Any]
    page_id: str
    shows: CustomFileUse | None
    """The ``ui/`` file ``custom_file_references`` found under this id, if any."""


@dataclass(frozen=True)
class _Site:
    """Where one action sits: its control, its path, and the options a value_map answers to."""

    control: _Control
    where: str
    options: set[str] | None

    def finding(self, kind: str, said: str, *key: str) -> Finding:
        """A finding about the action here: its path is in the sentence and the key."""
        return self.control.finding(kind, f"{self.where} {said}", self.where, *key)


def _where(slot: ActionSlot, place: int) -> str:
    """The path to the action at ``place`` in ``slot``: ``do.press[0]``, the
    off action that press action holds as ``do.press[0].off_action``, a
    value_map's entry as ``do.change[0]['hdmi']``, a matrix row's own route as
    ``matrix_config.destinations['Hall'].route[0]``. A ``do`` list written as
    one action is a list of one here, as it is at runtime."""
    if slot.kind == "do":
        return f"do.{slot.interaction}[{place}]"
    if slot.kind == DESTINATION_ROUTE:
        return f"matrix_config.destinations['{_entry_name(slot.destination or {})}'].route[{place}]"
    holder = _where(*slot.held_by) if slot.held_by else "do"
    if slot.kind == VALUE_MAP_ENTRIES:
        return f"{holder}['{slot.key}']"
    return f"{holder}.{slot.kind}"


def _site(control: _Control, slot: ActionSlot, place: int, options: set[str] | None) -> _Site:
    """Where one action sits. Only an action of a ``do`` list answers to the
    select's options: they choose WHICH value_map entry runs, and an entry, or
    an action another holds, is not picked from them."""
    return _Site(control, _where(slot, place), options if slot.kind == "do" else None)


def _shape_finding(do_map: Mapping[str, Any], slot: str, control: _Control) -> Finding | None:
    """An action list written as a single object rather than an array.

    It RUNS -- ``ui_events.py`` wraps a non-list before executing it, and the
    dict form is handled explicitly for ``off_action`` and ``hold_action``. So
    this warns and does not reject: refusing a shape the runtime executes would
    be the review inventing a rule the platform does not have.

    What it costs is real but smaller than it looks: an object holds exactly one
    action, so a second can never be added without rewriting it, and the Builder
    stores the array form on the next edit either way.
    """
    if not isinstance(do_map.get(slot), Mapping):
        return None
    return control.finding(
        "object_action_list",
        f"writes do.{slot} as an object, not an array. The panel does run "
        f"it -- a single action is wrapped before it executes -- but an object holds exactly "
        f"one, so a second cannot be added without rewriting it, and the Builder stores the "
        f"array form on the next edit anyway. Write do.{slot} as [{{...}}].",
        slot,
    )


def device_of(key: str, device_ids: Iterable[str]) -> str | None:
    """The device a state key belongs to, or None if no declared device owns it.

    Resolved by the longest id that prefixes it (``device.<id>.``) rather than
    by splitting on dots: a child-entity key looks exactly like a nested one.
    The AI's lookups read keys by the same two parts
    (``cloud/tools/ui_lookups.bound_key``): they sort once, with
    :func:`ids_longest_first`, and match each key with :func:`first_device_of`.
    """
    return first_device_of(key, ids_longest_first(device_ids))


def ids_longest_first(device_ids: Iterable[str]) -> list[str]:
    """Device ids in the order a key is matched against them: longest first."""
    return sorted(device_ids, key=len, reverse=True)


def first_device_of(key: str, device_ids: Iterable[str]) -> str | None:
    """The first id, in the order given, whose ``device.<id>.`` prefixes ``key``."""
    for device_id in device_ids:
        if key.startswith(f"device.{device_id}."):
            return device_id
    return None


def plugin_element_finding(
    dump: Mapping[str, Any],
    el_id: str,
    plugin_elements: Callable[[str], set[str] | None] | None,
) -> Finding | None:
    """A ``plugin`` element that will draw the unconfigured placeholder.

    ``plugin`` is a real type and passes the type check, so nothing here used to
    look inside it. But the renderer needs BOTH ``plugin_id`` and
    ``plugin_type``, both names it accepts (``is_panel_element_name``, which
    the panel's copy is held to), and it builds
    ``/api/plugins/<id>/panel/<type>.html`` out of them. Miss either, or invent a
    type the plugin does not declare, and the panel draws a dashed grey box that
    says "Plugin" -- which reads as a loading state, not as a mistake.

    This is the one type the authoring guide singles out as easy to get wrong,
    which is exactly why leaving it unchecked was the wrong call.
    """
    if str(dump.get("type", "")) != "plugin":
        return None
    plugin_id = dump.get("plugin_id")
    plugin_type = dump.get("plugin_type")

    missing = [
        name for name, value in (("plugin_id", plugin_id), ("plugin_type", plugin_type))
        if not isinstance(value, str) or not value.strip()
    ]
    if missing:
        return Finding(
            el_id, "plugin_element_unconfigured",
            f"{el_id} (plugin) has no {' and no '.join(missing)}, so the panel draws its "
            f"unconfigured placeholder instead of anything. A plugin element needs both, "
            f"read off the installed plugin.",
            key=("plugin_element_unconfigured", el_id, "missing"),
        )

    malformed = [
        f"{name} '{value}'"
        for name, value in (("plugin_id", plugin_id), ("plugin_type", plugin_type))
        if not is_panel_element_name(value)
    ]
    if malformed:
        return Finding(
            el_id, "plugin_element_unconfigured",
            f"{el_id} (plugin): {' and '.join(malformed)} is not a name the panel accepts "
            f"-- letters, digits, underscore and hyphen only -- so it draws its unconfigured "
            f"placeholder.",
            key=("plugin_element_unconfigured", el_id, "malformed"),
        )

    if plugin_elements is None:
        return None
    declared = plugin_elements(str(plugin_id))
    if declared is None:
        # The plugin is not loaded here. That is a deployment fact, not an
        # authoring mistake -- it may simply be stopped or not installed yet.
        return None
    if str(plugin_type) not in declared:
        return Finding(
            el_id, "plugin_element_unconfigured",
            f"{el_id} (plugin) asks '{plugin_id}' for a '{plugin_type}' element, which it "
            f"does not declare, so the panel loads a renderer that is not there. "
            f"{plugin_id} declares: {_listed(declared)}.",
            key=("plugin_element_unconfigured", el_id, "undeclared"),
        )
    return None


def _named(value: Any) -> str | None:
    """The name ``value`` gives, or None: only a non-empty string names anything."""
    return value if isinstance(value, str) and value else None


def _grant_findings(
    holder: _Holder, grant: Any, who: str, project: _Project,
) -> list[Finding]:
    """Each device a grant names that the project does not have.

    A control or a custom page whose grant names a device that is not here sees
    nothing from it and cannot command it -- with no error anywhere, because a
    grant that matches nothing is indistinguishable at runtime from a grant
    nobody set. ``who`` is what can then neither read nor control it: the
    control itself, or the page a custom page shows. Variables are not checked,
    for the same reason bound ``var.`` keys are not: a script can create one.
    """
    grant = _mapping(grant)
    granted = (grant.get("devices") or []) if grant else []
    return [
        holder.finding(
            "dangling_reference",
            f"is granted device '{device}', which is not in this "
            f"project, so {who} can neither read nor control it. The "
            f"devices are: {_listed(project.device_ids)}.",
            f"grant.devices.{device}",
        )
        for device in granted
        if _named(device) is not None and device not in project.device_ids
    ]


def _navigation_finding(
    at: _Holder | _Site, target: Any, project: _Project, key: str,
) -> Finding | None:
    """A move that cannot land (a page that does not exist, or a sub-page),
    said the same wherever it is written. Whether it lands and how the
    sentence ends is ``ui/missing_pages.wrong_move``, which a macro step's
    move asks too.

    A target that is not a name says nothing.
    """
    target = _named(target)
    wrong = None if target is None else wrong_move(target, project.names)
    return at.finding("dangling_reference", f"navigates to {wrong}", key) if wrong else None


def _subpage_finding(
    at: _Holder | _Site, said: str, target: Any, project: _Project, key: str,
) -> Finding | None:
    """A Sub-page Container shown a page that is no sub-page, ``said`` as the
    place that names it does (``ui/missing_pages.no_such_subpage``)."""
    target = _named(target)
    wrong = None if target is None else no_such_subpage(target, project.names)
    return at.finding("dangling_reference", f"{said} {wrong}", key) if wrong else None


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
    dump = _mapping(grant) or {}
    ids: list[str] = []
    for field in ("devices", "variables"):
        value = dump.get(field)
        if isinstance(value, (list, tuple)):
            ids.extend(str(v) for v in value if isinstance(v, str))
    return tuple(ids)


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
    found: list[CustomFileUse] = []
    if str(getattr(page, "render_mode", "") or "") == "custom":
        named = _named(getattr(page, "custom_file", None))
        if named:
            found.append(CustomFileUse(
                "page", str(getattr(page, "id", "?")), named,
                _granted_ids(getattr(page, "grant", None)),
            ))
    for element in getattr(page, "elements", []) or []:
        use = _control_file_use(element, "custom control")
        if use is not None:
            found.append(use)
    return found


#: How a master element's use of a ``ui/`` file reads (``CustomFileUse.what``).
MASTER_CONTROL = "master element"


def _control_file_use(element: Any, what: str) -> CustomFileUse | None:
    """The ``ui/`` file a ``custom`` element shows, as a use, or None."""
    dump = _mapping(element)
    if dump is None or dump.get("type") != "custom":
        return None
    named = _named(dump.get("custom_file"))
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


def _missing_file_finding(
    use: CustomFileUse, page_id: str, ui_files: set[str] | None,
) -> Finding | None:
    """A custom control or page pointed at a file that is not in ``ui/``.

    ``ui_files`` is None for "no opinion" and must never warn -- the same rule
    every injected lookup here follows. A renamed file is the whole reason this
    exists: the element keeps drawing, the box comes up empty, and the only
    other thing that says so is the Builder's picker showing ``(missing)`` to
    somebody who is not looking at it.

    Filed under the page's id, with the holder's own id in its sentence and key.
    """
    if ui_files is None:
        return None
    if use.file.replace("\\", "/").strip("/") in ui_files:
        return None
    listed = _listed(sorted(ui_files)) if ui_files else "none yet"
    return Finding(
        page_id, "dangling_reference",
        f"{use.holder_id} ({use.what}) shows '{use.file}', which is not in the project's ui/ "
        f"folder, so it draws an empty box. The files there are: {listed}.",
        key=("dangling_reference", use.holder_id, f"custom_file.{use.file}"),
    )


def reference_findings(
    page: Any,
    *,
    touched: set[str] | None = None,
    page_ids: set[str],
    device_ids: set[str],
    macro_ids: set[str],
    subpage_ids: set[str] | None = None,
    container_ids: set[str] | None = None,
    around: Callable[[str, str], list[tuple[str, str]] | None] | None = None,
    device_commands: Callable[[str], set[str] | None] | None = None,
    plugin_elements: Callable[[str], set[str] | None] | None = None,
    undeclared_property: Callable[[str], set[str] | None] | None = None,
    unknown_child_id: Callable[[str], set[str] | None] | None = None,
    missing_params: Callable[[Mapping[str, Any]], list[str] | None] | None = None,
    required_sentence: Callable[[Mapping[str, Any], str], str] | None = None,
    ui_files: set[str] | None = None,
    file_command: Callable[[Mapping[str, Any]], str | None] | None = None,
    override_note: Callable[[str], str | None] | None = None,
) -> list[Finding]:
    """Every binding on this page that names something that is not there.

    ``touched`` scopes it the way ``review_page`` is scoped: a write answers for
    what it wrote. Re-reporting the other fifty elements on every call is how a
    caller learns to skip the field.

    ``ui_files`` is every path in the project's ``ui/`` folder, or None for the
    same "no opinion" -- a caller that cannot enumerate it must not turn every
    custom control into a warning.

    ``subpage_ids`` is the pages of type ``subpage`` and ``container_ids``
    every Sub-page Container in the project, its masters included; None is the
    same "no opinion", for a caller that holds one page and not the project.
    ``around`` answers how a sub-page comes to be drawn around a container
    (``subpage_shows.SubpageShows.chain_around``), for a container told to
    show a sub-page it is drawn inside; None is "no opinion" again.

    ``device_commands`` returns a driver's declared command names, or None for
    "no opinion" -- a device with no driver loaded, one that is disabled, a
    driver that enumerates nothing. None must never become a warning: the
    commonest reason to have it is that the device is simply not connected yet.

    ``missing_params`` answers the question after it: the command exists and is
    spelled right, and the driver still refuses it because a parameter it
    declares required was never filled in. Same "None is no opinion" contract,
    and for the same reason. ``required_sentence`` is how the runtime refuses
    that press, quoted in the finding. ``file_command`` answers the case no press can
    run: a command that takes or hands back a file, which runs only from the
    device page. See ``core/command_params``.

    ``override_note`` says when a ``ui.`` key a Set Variable action writes
    changes nothing on a panel (``ui/overrides.override_notes``), or None for
    no opinion.
    """
    project = _Project(
        page_ids=page_ids, device_ids=device_ids, macro_ids=macro_ids,
        subpage_ids=subpage_ids, container_ids=container_ids, around=around,
        device_commands=device_commands, plugin_elements=plugin_elements,
        undeclared_property=undeclared_property, unknown_child_id=unknown_child_id,
        missing_params=missing_params, required_sentence=required_sentence,
        file_command=file_command, ui_files=ui_files, override_note=override_note,
    )
    page_id = str(getattr(page, "id", "?"))
    # What the page itself names is not scoped by `touched`: the page is not one
    # of its elements, and a write that never mentions it is still a write onto
    # a page that can no longer reach what it was given.
    findings = _grant_findings(
        _Holder(page_id, "page"), getattr(page, "grant", None), "the page it shows", project,
    )
    # One walk says what the page and its controls show, so what counts as
    # naming a file lives in one place -- see custom_file_references.
    uses = custom_file_references(page)
    findings.extend(_page_file_findings(uses, page_id, project))
    for control in _controls(page, page_id, uses, touched):
        for check in _ELEMENT_CHECKS:
            findings.extend(check(control, project))
    return findings


def _page_file_findings(
    uses: list[CustomFileUse], page_id: str, project: _Project,
) -> list[Finding]:
    """The file a custom page shows, when it is not in ``ui/``.

    A page that hands the screen to markup names its file the same way an
    element does, and loses it the same way. Its grant is judged beside it,
    by the same rule as a control's (``_grant_findings``).
    """
    shown = next((use for use in uses if use.what == "page"), None)
    return _found(_missing_file_finding(shown, page_id, project.ui_files)) if shown else []


def _controls(
    page: Any, page_id: str, uses: list[CustomFileUse], touched: set[str] | None,
) -> Iterator[_Control]:
    """Each element the write answers for, in the order the page holds them."""
    shows = {use.holder_id: use for use in uses if use.what != "page"}
    for element in getattr(page, "elements", []) or []:
        dump = _mapping(element)
        if dump is None:
            continue
        el_id = str(dump.get("id", "?"))
        if touched is None or el_id in touched:
            yield _Control(el_id, str(dump.get("type", "?")), dump, page_id, shows.get(el_id))


def _found(*findings: Finding | None) -> list[Finding]:
    """The findings that were made, for a check that asks a single-answer rule."""
    return [finding for finding in findings if finding]


@dataclass(frozen=True)
class _Read:
    """One state key a control reads, and what its driver is asked about it."""

    where: str
    """The field holding the key, as the sentence and the finding's key name it."""
    key: Any
    asked: str | None
    """The key the driver is asked whether it declares, or None not to ask."""
    by_child: bool
    """Whether the key's child id is checked against the declared roster first."""


def _read_finding(control: _Control, read: _Read, project: _Project) -> Finding | None:
    """What one key a control reads gets wrong: its device, else its child, else its property.

    At most one finding a key: one binding, one thing to fix. Only a device key
    is judged; a ``var.`` key can be created by a script at any time.
    """
    key = read.key
    if not isinstance(key, str) or not key.startswith("device."):
        return None
    said = f"reads {read.where} from '{key}', and"
    if device_of(key, project.device_ids) is None:
        return _no_device_finding(control, read, said, project.device_ids)
    # The child id before the property, because a page repeating one block
    # per output gets the NUMBER wrong, not the name -- and reported first
    # it names the actual mistake instead of a property that is spelled
    # right on a child that does not exist. Reported instead of, not as well
    # as, the property complaint: one binding, one thing to fix.
    roster = (
        project.unknown_child_id(key)
        if read.by_child and project.unknown_child_id is not None else None
    )
    if roster:
        return control.finding(
            "dangling_reference",
            f"{said} its driver declares no such child. It declares: {_listed(roster)}.",
            f"{read.where}.child",
        )
    # The device resolved; the property after it is checked as closely, because
    # a typo'd property is at least as common as a typo'd device.
    declared = (
        project.undeclared_property(read.asked)
        if read.asked is not None and project.undeclared_property is not None else None
    )
    if declared:
        return control.finding(
            "dangling_reference",
            f"{said} its driver does not declare that. It declares: {_listed(declared)}.",
            f"{read.where}.property",
        )
    return None


def _no_device_finding(control: _Control, read: _Read, said: str, device_ids: set[str]) -> Finding:
    """A key that names no device of the project. One that stops at a device
    the project has is missing its property instead, and saying the device is
    missing would send somebody to fix the wrong half."""
    key, where = read.key, read.where
    alone = key[len("device."):]
    if alone in device_ids:
        return control.finding(
            "dangling_reference",
            f"{said} that names device '{alone}' with no property, so it reads "
            f"nothing. Name the property after it: '{key}.<property>'.",
            f"{where}.property",
        )
    named = key.split(".")[1] if key.count(".") >= 1 else key
    return control.finding(
        "dangling_reference",
        f"{said} no device '{named}' is in this project. The devices are: "
        f"{_listed(device_ids)}.",
        where,
    )


def _show_reads(control: _Control) -> Iterator[_Read]:
    """The keys a control shows, its value then its look."""
    show = _bindings(control.dump, "show")
    for slot in ("value", "look"):
        binding = _mapping(show.get(slot))
        key = binding.get("key") if binding else None
        yield _Read(f"show.{slot}", key, asked=key, by_child=True)


#: The `matrix_config` keys that hold a state-key GLOB rather than a plain key.
#:
#: Each is a state key with the input or output number replaced by `*`, which
#: the panel substitutes 1..count over. They are the only bindings on a panel
#: that point at state without living under `bindings.show`, which is exactly
#: why nothing checked them.
MATRIX_KEY_PATTERNS = (
    "route_key_pattern",
    "audio_route_key_pattern",
    "input_key_pattern",
    "output_key_pattern",
)

#: What `*` is replaced with to make a pattern into a checkable key. Every
#: matrix is 1-based and has at least one of each, so index 1 always exists if
#: any does -- and a child type whose roster is dynamic answers "no opinion"
#: rather than guessing, so this cannot invent a complaint.
_PROBE_INDEX = "1"


def _matrix_reads(control: _Control) -> Iterator[_Read]:
    """State-key globs inside `matrix_config`, checked like any other binding.

    A matrix is the one control that reads state from somewhere other than
    `bindings.show`, so the property check that catches a typo'd key everywhere
    else has never seen these. The gap is not theoretical: a build authored
    `input_key_pattern: device.<id>.input.*.label` against a driver that
    declares no `label` on its input children. Nothing failed -- the renderer
    only writes a header when the key resolves, so the columns silently keep
    their default captions and the author believes the labels are live.

    Checked by substituting `*` for index 1 and asking the same question
    `show.value` asks. A pattern with no `*` is not asked about its property:
    it is a plain key, it will be read for every row, and saying "this is not a
    glob" is a different complaint. The child id is not checked here.
    """
    if control.what != "matrix":
        return
    config = _mapping(control.dump.get("matrix_config"))
    if not config:
        return
    for name in MATRIX_KEY_PATTERNS:
        pattern = config.get(name)
        probe = (
            pattern.replace("*", _PROBE_INDEX, 1)
            if isinstance(pattern, str) and "*" in pattern else None
        )
        yield _Read(f"matrix_config.{name}", pattern, asked=probe, by_child=False)


def _state_key_findings(control: _Control, project: _Project) -> list[Finding]:
    """Every state key the control reads that names a device, child or property not there."""
    findings = []
    for reads in (_matrix_reads, _show_reads):
        for read in reads(control):
            findings.extend(_found(_read_finding(control, read, project)))
    return findings


def _bindings(dump: Mapping[str, Any], part: str) -> Mapping[str, Any]:
    """One half of an element's bindings (``show`` or ``do``), or empty."""
    bindings = _mapping(dump.get("bindings")) or {}
    return _mapping(bindings.get(part)) or {}


def _plugin_findings(control: _Control, project: _Project) -> list[Finding]:
    return _found(plugin_element_finding(control.dump, control.id, project.plugin_elements))


def _shown_file_findings(control: _Control, project: _Project) -> list[Finding]:
    if control.shows is None:
        return []
    return _found(_missing_file_finding(control.shows, control.page_id, project.ui_files))


def _page_nav_findings(control: _Control, project: _Project) -> list[Finding]:
    if control.what != "page_nav":
        return []
    return _found(_navigation_finding(
        control, control.dump.get("target_page"), project, "target_page",
    ))


def _container_findings(control: _Control, project: _Project) -> list[Finding]:
    """A Sub-page Container whose default is no sub-page, or a sub-page the
    container is drawn inside: either way it opens empty."""
    if control.what != SUBPAGE_CONTAINER:
        return []
    default = _named(control.dump.get("default_page"))
    inside = None if default is None else opens_inside_itself(control.id, default, project.names)
    return _found(
        _subpage_finding(control, "opens with", default, project, "default_page"),
        control.finding(INSIDE_ITSELF, f"opens with {inside}", "default_page") if inside else None,
    )


def _control_grant_findings(control: _Control, project: _Project) -> list[Finding]:
    return _grant_findings(control, control.dump.get("grant"), "it", project)


def _do_findings(control: _Control, project: _Project) -> list[Finding]:
    """Each ``do`` list written as one action, then every action a press can
    run (``ui_events.actions_in_place``), each asked about at its own path."""
    do_map = _bindings(control.dump, "do")
    options = _option_values(control.dump)
    findings = [
        finding
        for slot in action_slots(control.dump) if slot.kind == "do"
        for finding in _found(_shape_finding(do_map, slot.interaction, control))
    ]
    for slot, place, action in actions_in_place(control.dump):
        findings.extend(_action_findings(action, _site(control, slot, place, options), project))
    return findings


#: What is checked on each element, in the order it is reported.
_ELEMENT_CHECKS: tuple[Callable[[_Control, _Project], list[Finding]], ...] = (
    _plugin_findings,
    _shown_file_findings,
    _page_nav_findings,
    _container_findings,
    _control_grant_findings,
    _state_key_findings,
    _do_findings,
)


def _option_values(dump: Mapping[str, Any]) -> set[str] | None:
    """A select's own option values as the panel sends each, or None when it
    declares none.

    The panel's dropdown sends an option's value as JavaScript spells it
    (``value_words``: a boolean is "true", 1.0 is "1"). None is not an empty
    set: a select with no options has nothing to compare a value_map against,
    and saying its whole map is unreachable would be blaming the wrong half.
    """
    options = dump.get("options")
    if not isinstance(options, list) or not options:
        return None
    values = {
        value_words(opt["value"]) for opt in options
        if isinstance(opt, Mapping) and opt.get("value") is not None
    }
    return values or None


def _action_findings(
    action: Mapping[str, Any], site: _Site, project: _Project,
) -> list[Finding]:
    """What one action names that is not there, asked of the check for its kind.
    What it holds (an off action, a long press's action, a value_map's
    entries) is a place of its own, asked about in its turn (``_do_findings``).

    Only a string is looked up. A nested action object written where the name
    goes (``{"action": {"action": ...}}``) is a shape that does arrive, and it
    cannot be a key in a table: asking would raise inside the one function whose
    job is turning bad input into a sentence.
    """
    name = action.get("action")
    check = _ACTION_CHECKS.get(name) if isinstance(name, str) else None
    return check(action, site, project) if check else []


def _navigate_findings(
    action: Mapping[str, Any], site: _Site, project: _Project,
) -> list[Finding]:
    moved = _navigation_finding(site, action.get("page"), project, "page")
    return _found(moved)


def _switch_findings(
    action: Mapping[str, Any], site: _Site, project: _Project,
) -> list[Finding]:
    """A ``ui.subpage`` naming a container that is not one, then a page that
    is no sub-page, then a sub-page the container is drawn inside: the press
    reaches no container, empties the one it reaches, or changes nothing."""
    container = _named(action.get("container"))
    target = _named(action.get("page"))
    wrong = None if container is None else no_such_container(container, project.names)
    inside = (
        None if None in (container, target)
        else switch_inside_itself(container, target, project.names)
    )
    return _found(
        site.finding("dangling_reference", f"switches {wrong}", "container") if wrong else None,
        _subpage_finding(site, "shows", target, project, "page"),
        site.finding(INSIDE_ITSELF, f"shows {inside}", "page") if inside else None,
    )


def _macro_findings(
    action: Mapping[str, Any], site: _Site, project: _Project,
) -> list[Finding]:
    macro = _named(action.get("macro"))
    if macro is None or macro in project.macro_ids:
        return []
    return [site.finding(
        "dangling_reference",
        f"runs macro '{macro}', which does not exist. "
        f"The macros are: {_listed(project.macro_ids)}.",
        "macro",
    )]


def _command_findings(
    action: Mapping[str, Any], site: _Site, project: _Project,
) -> list[Finding]:
    """A command for a device that is not here, one its driver does not have, or one it refuses.

    Each question is asked only once the one before it passed: a missing device
    is the whole story, and a command the driver does not have cannot be asked
    about its parameters.
    """
    device = action.get("device")
    command = action.get("command")
    if _named(device) is not None and device not in project.device_ids:
        return [site.finding(
            "dangling_reference",
            f"commands device '{device}', which is not in "
            f"this project. The devices are: {_listed(project.device_ids)}.",
            "device",
        )]
    if not isinstance(device, str) or not isinstance(command, str):
        return []
    declared = project.device_commands(device) if project.device_commands else None
    if declared is not None and command not in declared:
        return [site.finding(
            "dangling_reference",
            f"sends '{command}' to '{device}', which its "
            f"driver does not have. Its commands are: {_listed(declared)}.",
            "command",
        )]
    refusal = _refusal(action, site, project)
    return _found(refusal)


def _refusal(action: Mapping[str, Any], site: _Site, project: _Project) -> Finding | None:
    """A command the driver has, which every press is still refused.

    Nothing else on the page says so, and the control draws and takes a press
    exactly like a working one. No press can run a command that takes or hands
    back a file, so that one is not asked about its parameters as well.
    """
    device, command = action.get("device"), action.get("command")
    refused = project.file_command(action) if project.file_command else None
    if refused:
        return site.finding(
            "unrunnable_command",
            f"sends '{command}' to '{device}', "
            f"and every press is refused with \"{refused}\"",
        )
    unsupplied = project.missing_params(action) if project.missing_params else None
    if unsupplied:
        if project.required_sentence is not None:
            refused = project.required_sentence(action, unsupplied[0])
        else:
            refused = required_param_sentence(str(command), param_label(unsupplied[0]))
        return _unrunnable_finding(site, action, unsupplied, refused)
    return None


def _value_map_findings(
    action: Mapping[str, Any], site: _Site, project: _Project,
) -> list[Finding]:
    """The map's values the select cannot pick. Each entry is run as an action
    of its own, so it is asked about at its own place (``_do_findings``):
    that is where the AI's unreachable device command was hiding."""
    return _stray_findings(_mapping(action.get("map")) or {}, site)


def _stray_findings(mapped: Mapping[Any, Any], site: _Site) -> list[Finding]:
    """The map's keys that none of the select's own options picks.

    An option picks the key the server's value map runs for it (``match_key``):
    the exact key, then one apart from case. A key another one wins over for
    every option is never run.
    """
    if site.options is None:
        return []
    picked = {match_key(mapped, option) for option in site.options}
    stray = sorted(str(k) for k in mapped if k not in picked)
    if not stray:
        return []
    one = len(stray) == 1
    return [site.finding(
        "dangling_reference",
        f"maps "
        f"{', '.join(repr(s) for s in stray)}, which {'is' if one else 'are'} "
        f"not among its options ({_listed(site.options)}), so nothing the user can pick "
        f"reaches {'it' if one else 'them'}.",
        "value_map",
    )]


def _override_findings(
    action: Mapping[str, Any], site: _Site, project: _Project,
) -> list[Finding]:
    """A Set Variable action on a ``ui.`` key that changes nothing on a panel:
    the control is not in the project, or the panel does not draw that
    property on it."""
    key = action.get("key")
    if project.override_note is None or not isinstance(key, str):
        return []
    note = project.override_note(key)
    return [site.finding("override_draws_nothing", f"sets '{key}'. {note}", "key")] if note else []


#: The check for each action that names something, by the action's name. An
#: action not listed here names nothing this module can look up.
_ACTION_CHECKS: dict[
    str, Callable[[Mapping[str, Any], _Site, _Project], list[Finding]],
] = {
    "ui.navigate": _navigate_findings,
    "ui.subpage": _switch_findings,
    "macro": _macro_findings,
    "device.command": _command_findings,
    "value_map": _value_map_findings,
    "state.set": _override_findings,
}


def _unrunnable_finding(
    site: _Site, action: Mapping[str, Any], unsupplied: list[str], refused: str,
) -> Finding:
    """A command the driver has, that the driver will still refuse.

    One finding for the action rather than one per parameter: they are filled in
    on the same form, in the same visit, and two sentences about one card would
    read as two mistakes. The parameters are named by key, the names a binding
    is written in; the refusal (``refused``, the runtime's own sentence for the
    first of them) is quoted verbatim because it is what somebody sees on the
    panel when they finally press the control, and matching the two makes the
    connection without explaining it.
    """
    named = " and ".join(f"'{name}'" for name in unsupplied)
    them = "it" if len(unsupplied) == 1 else "them"
    return site.finding(
        "unrunnable_command",
        f"sends '{action.get('command')}' to '{action.get('device')}' without {named}. "
        f"Its driver requires {them}, so the device refuses every press with "
        f"\"{refused}\"",
    )


def _listed(names: Iterable[str]) -> str:
    """The valid set, named. An empty one says so rather than trailing off."""
    ordered = sorted(names)
    return ", ".join(ordered) if ordered else "none"
