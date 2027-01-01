"""The reviewer's two borrowed tables, checked against where they were borrowed from.

``page_review`` answers two questions it does not own the facts for:

* *does this element type's renderer read this binding* -- which lives in
  ``openavc/web/panel/panel.js``, in whichever render function the type dispatches to.
* *is this big enough for a finger* -- which lives in the Builder
  (``touchTarget.ts``), measured against real panel diagonals.

Both are copies, and a copy of a fact drifts silently. These tests re-derive
each from its source and fail when they part company. The failure mode they
exist for is not a crash: a stale honored-slot table hands the AI a confident
warning about a binding that works fine, or stays silent about one that does
nothing, and either way the number that gets believed is the wrong one.

Reading JavaScript with a regex is imprecise, so both derivations are
deliberately coarse and fail loud rather than guessing. If a refactor makes the
parse wrong, the fix is to teach the parse, not to loosen the assertion.
"""

from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

import pytest

from openavc.ui.page_review import (
    _EQ,
    _LOWER,
    _NE,
    _UPPER,
    HONORED_PROPERTIES,
    HONORED_SHOW_SLOTS,
    INERT_WITHOUT,
    KEYPAD_DIGITS_DEFAULT,
    KEYPAD_SEND_DELAY_DEFAULT_MS,
    LOOK_FORMS,
    MATRIX_CONFIG_KEYS,
    MINIMUM_VISIBLE_PX,
    STATE_ICON_TYPES,
    STATE_IMAGE_TYPES,
    STATE_LABEL_TYPES,
    STRUCTURAL_PROPERTIES,
    TOUCH_MIN_MM,
    TOUCH_PX_PER_INCH,
    TOUCHABLE_TYPES,
    look_carried,
)
from openavc.ui.control_minimums import (
    PORTRAIT_HEIGHT_PX,
    PORTRAIT_WIDTH_PX,
    REFERENCE_HEIGHT_PX,
    REFERENCE_WIDTH_PX,
    RULES,
    reference_box,
)
from tests import gates

OPENAVC_ROOT = Path(__file__).resolve().parents[1]
PANEL_JS = OPENAVC_ROOT / "openavc" / "web" / "panel" / "panel.js"
BUILDER_DIR = OPENAVC_ROOT / "openavc" / "web" / "programmer" / "src" / "components" / "ui-builder"

# A class method at the top level of the panel renderer. Used only to find where
# one method's body ends -- without it, the last render function's body runs to
# the end of the file and picks up every `show.` in every evaluator.
_METHOD = re.compile(r"^    (?:async\s+)?([A-Za-z_$][\w$]*)\s*\(")
_SHOW_SLOT = re.compile(r"bindings\??\.\s*show\??\.\s*(\w+)")

# `visible_when` is registered for every element from the page tree rather than
# from any render function, so it is honored everywhere and is not in the table.
_UNIVERSAL_SLOTS = {"visible_when"}


@pytest.fixture(scope="module")
def panel_own_bodies() -> dict[str, str]:
    """Each panel.js method's own text, from its signature to the next method's."""
    if not PANEL_JS.is_file():  # pragma: no cover - the repo always has it
        pytest.fail(f"panel renderer not found at {PANEL_JS}")
    lines = PANEL_JS.read_text(encoding="utf-8").split("\n")
    starts = [
        (i, match.group(1))
        for i, line in enumerate(lines)
        if (match := _METHOD.match(line))
    ]
    assert len(starts) > 50, "method scan found almost nothing -- the parse is wrong"
    starts.append((len(lines), "<eof>"))
    return {
        name: "\n".join(lines[start:end])
        for (start, name), (end, _) in zip(starts, starts[1:])
    }


@pytest.fixture(scope="module")
def panel_module_reach(panel_own_bodies: dict[str, str]) -> dict[str, str]:
    """Each method's module code: the source of everything it hands the element to."""
    return _module_reach_by_method(panel_own_bodies, PANEL_JS.parent)


@pytest.fixture(scope="module")
def panel_method_bodies(
    panel_own_bodies: dict[str, str], panel_module_reach: dict[str, str],
) -> dict[str, str]:
    """Each method's own text, with the module code it hands the element to."""
    return _with_module_reach(panel_own_bodies, panel_module_reach)


def _with_module_reach(own: dict[str, str], reach: dict[str, str]) -> dict[str, str]:
    return {name: "\n".join(filter(None, [body, reach[name]])) for name, body in own.items()}


def _module_reach_by_method(own: dict[str, str], panel_dir: Path) -> dict[str, str]:
    """The module code each panel method hands the element to, read from the panel at ``panel_dir``."""
    panel = panel_dir / PANEL_JS.name
    imported = _imports_in(panel, panel.read_text(encoding="utf-8"))
    return {name: _declarations_handed_the_element(body, imported) for name, body in own.items()}


#: A named import from a module beside the importer, or under its modules/.
_IMPORT = re.compile(r"import\s*\{([^}]*)\}\s*from\s*'\./([\w./-]+\.js)'", re.S)
#: One name in an import's list, and the name it is bound to when renamed.
_IMPORTED_NAME = re.compile(r"([\w$]+)(?:\s+as\s+([\w$]+))?")


def _imports_in(path: Path, text: str) -> dict[str, tuple[Path, str]]:
    """Each name ``text`` imports, bound to the module it comes from and its name there."""
    return {
        local or name: (path.parent / rel, name)
        for names, rel in _IMPORT.findall(text)
        for name, local in _IMPORTED_NAME.findall(names)
    }


#: A line at a module's left margin that starts something. One starting with a
#: ``}``, ``)`` or ``]`` closes what came before it instead.
_TOP_LINE = re.compile(r"[^\s})\]]")
#: A declaration at a module's left margin, and the class it extends.
_DECLARATION = re.compile(
    r"(?:export\s+)?(?:async\s+)?(?:function\s*\*?\s*|(?:class|const|let|var)\s+)"
    r"(?P<name>[\w$]+)(?:\s+extends\s+(?P<base>[\w$]+))?"
)
#: Names unpacked from a value at a module's left margin (``const { back:
#: BACK } = ...``): they hold no code of their own, so a call handing one the
#: element fails in ``_reach``.
_UNPACKED = re.compile(r"(?:export\s+)?(?:const|let|var)\s*[{\[]")
#: An import or a comment, the only other things that start at the margin.
_IMPORT_OR_COMMENT = re.compile(r"import\b[^;]*;|/\*.*?\*/|//[^\n]*", re.S)


@dataclass(frozen=True)
class _PanelModule:
    """A panel module, read as what it declares at its left margin."""

    #: Each function, class or binding: its own text, from its first line to
    #: whatever next starts at the margin.
    declarations: dict[str, str]
    #: Each class that extends another: the name of the one it extends.
    bases: dict[str, str]
    #: Each name it imports: the module it comes from and its name there.
    imports: dict[str, tuple[Path, str]]


@functools.cache
def _panel_module(path: Path) -> _PanelModule:
    """``path`` read as its top-level declarations.

    A doc comment starts at the margin too, so it is no declaration's text:
    it says what the code does, and a read written in one draws nothing.
    Anything else at the margin fails here rather than being guessed, since a
    guess would credit its text to the declaration before it; so does code
    after a comment or an import, which is a body the margin cut short.
    """
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    starts = [i for i, line in enumerate(lines) if _TOP_LINE.match(line)]
    declarations: dict[str, str] = {}
    bases: dict[str, str] = {}
    for start, end in zip(starts, [*starts[1:], len(lines)]):
        chunk = "\n".join(lines[start:end])
        if (match := _declared(chunk, f"{path.name}:{start + 1}")) is None:
            continue
        assert match["name"] not in declarations, f"{path.name} declares {match['name']} twice -- the parse is wrong"
        declarations[match["name"]] = chunk
        if match["base"]:
            bases[match["name"]] = match["base"]
    return _PanelModule(declarations, bases, _imports_in(path, text))


def _declared(chunk: str, where: str) -> re.Match[str] | None:
    """The declaration ``chunk`` starts with; None for an import, a comment or unpacked names."""
    match = _DECLARATION.match(chunk)
    head = chunk.partition("\n")[0]
    assert match or _UNPACKED.match(chunk) or not _IMPORT_OR_COMMENT.sub("", chunk).strip(), (
        f"{where} starts something this parse cannot read: {head!r}"
    )
    return match


def _calls_of(name: str, text: str):
    """Every call of the function ``name`` in ``text``: a bare call, ``new name(``,
    or one spread into another call's arguments (``...name(``), never a method
    of something else (``x.name(``)."""
    return re.finditer(rf"(?<![\w$])(?<![^.]\.){re.escape(name)}\(", text)


def _hands_the_element(name: str, text: str) -> bool:
    """Whether ``text`` calls ``name``, or builds one, with the element among its arguments."""
    return any(_TAKES_ELEMENT.search(_positional_args(text, match.end())) for match in _calls_of(name, text))


def _reach(path: Path, name: str, found: dict[tuple[Path, str], str]) -> None:
    """Add ``name``'s code in the module at ``path`` to ``found``, with all it reaches.

    What it reaches: the class a class extends, and each function or class of
    its own module or one beside it that its code hands the element to, called
    or built with ``new``. The same argument rule as a panel method's call: a
    function not given the element cannot read its properties. So a renderer
    that builds a FaderControl is credited with that class, the LevelControl
    it extends and the functions they hand the element to, and never with the
    SliderControl beside it in modules/level.js.
    """
    module = _panel_module(path)
    if name in module.imports:
        _reach(*module.imports[name], found)
        return
    if (path, name) in found:
        return
    assert name in module.declarations, f"{path.name} declares no {name} at its left margin -- the parse is wrong"
    text = found[(path, name)] = module.declarations[name]
    if name in module.bases:
        _reach(path, module.bases[name], found)
    for other in [*module.declarations, *module.imports]:
        if other != name and _hands_the_element(other, text):
            _reach(path, other, found)


def _declarations_handed_the_element(body: str, imported: dict[str, tuple[Path, str]]) -> str:
    """The code of every module function or class this body hands the element to, and all it reaches.

    A renderer that gives its element to a module function reads whatever that
    function reads: the matrix renderer passes its element to ``createMatrix``,
    which builds the matrix the element asks for.
    """
    found: dict[tuple[Path, str], str] = {}
    for name, (path, declared) in imported.items():
        if _hands_the_element(name, body):
            _reach(path, declared, found)
    return "\n".join(found[key] for key in sorted(found))


def _run_panel_module(script: str, module: str, *args: str):
    """What ``script`` prints, as JSON, run under Node with the panel module's URL and ``args`` after it."""
    if shutil.which("node") is None:
        gates.skip_or_fail(gates.NODE, "node not installed")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, (PANEL_JS.parent / "modules" / module).as_uri(), *args],
        capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


_DISPATCH_SCRIPT = """
const { RENDERERS, EVALUATORS } = await import(process.argv[1]);
const reached = (table) => {
    const out = {};
    for (const [type, draw] of table) {
        const steps = [];
        // What the row was handed says when anything looks at it or writes to it.
        const touch = (how, answer) => (_, name) => { steps.push([`${how} ${String(name)} of what it was handed`]); return answer; };
        const handed = new Proxy({}, {
            get: touch('read', undefined), has: touch('asked for', false), getOwnPropertyDescriptor: touch('described', undefined),
            set: touch('wrote', true), deleteProperty: touch('deleted', true), defineProperty: touch('defined', true),
            ownKeys: () => { steps.push(['listed the keys of what it was handed']); return []; },
            getPrototypeOf: () => { steps.push(['asked the prototype of what it was handed']); return null; },
        });
        // The panel says every name a row looks up on it, and every call.
        const app = new Proxy({}, {
            get: (_, name) => {
                steps.push(['looked up', String(name)]);
                return function (...args) { steps.push(['called', String(name), this === app, args.length === 1 && args[0] === handed]); };
            },
        });
        draw(app, handed);
        out[type] = steps;
    }
    return out;
};
console.log(JSON.stringify({ renderers: reached(RENDERERS), evaluators: reached(EVALUATORS) }));
"""


@pytest.fixture(scope="module")
def dispatch_tables(panel_method_bodies: dict[str, str]) -> dict[str, dict[str, str]]:
    """The panel's two lookups (modules/dispatch.js), run: the method each type reaches.

    Run under Node against a stand-in panel that notes every name a row looks
    up on it and every call, and a stand-in definition or binding that notes
    anything a row reads from it or writes to it. A row has to look up one
    method of the panel and call it, on the panel, with what it was handed,
    without looking at it: a row that did more, or chose its method by what it
    was handed or by the panel's state, would draw something these tables
    cannot see, so it fails here by name, as does a row naming a method the
    panel does not have. Only the path a row takes for these stand-ins is
    seen; a row that branched on something outside both would still be read
    along one branch.
    """
    tables: dict[str, dict[str, str]] = {}
    for table, rows in _run_panel_module(_DISPATCH_SCRIPT, "dispatch.js").items():
        named: dict[str, str] = {}
        for bind_type, steps in rows.items():
            method = steps[0][1] if steps and steps[0][0] == "looked up" else None
            assert steps == [["looked up", method], ["called", method, True, True]], (
                f"{table} row {bind_type!r} must look up one panel method and call it, on "
                f"the panel, with what it was handed, without looking at it; it did {steps}"
            )
            assert method in panel_method_bodies, (
                f"{table} row {bind_type!r} calls {method}, which panel.js does not have"
            )
            named[bind_type] = method
        tables[table] = named
    return tables


@pytest.fixture(scope="module")
def renderer_by_type(dispatch_tables: dict[str, dict[str, str]]) -> dict[str, str]:
    # renderElement registers what it draws; RENDERERS says which renderer draws it.
    dispatch = dispatch_tables["renderers"]
    assert len(dispatch) == len(HONORED_SHOW_SLOTS), (
        "the renderer dispatches "
        f"{sorted(dispatch)}, the review table covers {sorted(HONORED_SHOW_SLOTS)}"
    )
    return dispatch


@pytest.fixture(scope="module")
def evaluator_for(dispatch_tables: dict[str, dict[str, str]]) -> dict[str, str]:
    """Each binding type's evaluator, from EVALUATORS."""
    evaluators = dispatch_tables["evaluators"]
    assert len(evaluators) > 10, "the evaluator table is almost empty -- the run is wrong"
    return evaluators


def test_every_type_reads_exactly_what_the_table_says(
    panel_method_bodies: dict[str, str], renderer_by_type: dict[str, str],
) -> None:
    """The honored-slot table, re-derived from the renderer it describes.

    Both directions matter and they fail differently. A slot the table calls
    honored that the renderer never reads means a real defect goes unwarned --
    the label carrying ONLINE / OFFLINE state text that no code draws. A slot
    the table calls ignored that the renderer does read means a false warning,
    which is worse: it teaches the caller to distrust the whole field.
    """
    named = _run_panel_module(
        "const m = await import(process.argv[1]); console.log(JSON.stringify(m.LIVE_NAME_TYPES));", "live_name.js",
    )
    derived = {
        el_type: frozenset(
            (set(_SHOW_SLOT.findall(panel_method_bodies[fn_name])) - _UNIVERSAL_SLOTS)
            | ({"label"} if el_type in named else set())
        )
        for el_type, fn_name in renderer_by_type.items()
    }
    assert derived == HONORED_SHOW_SLOTS
    # Every control is drawn through the one place that reads a live name.
    drawn_from = panel_method_bodies["renderElement"]
    assert "namedDefinition(element, this.state)" in drawn_from and "followName(" in drawn_from


def _evaluator_reach(evaluator: str, own: dict[str, str], module_reach: dict[str, str]) -> str:
    """An evaluator's body and every helper it hands the element to, as one text.

    What a look draws is decided by what its evaluator CALLS, not only what it
    writes itself: the button's evaluator gives its words and its icon to
    helpers it shares with the toggle and the page nav. Followed by the same
    rule as the property table below (``_reachable``): a helper not given the
    element cannot draw on it. A body here runs from one method's signature to
    the next, so it carries the next method's doc comment: the scans below look
    for a CALL, never a bare name, or a comment would satisfy them.
    """
    return "\n".join(
        text for name in sorted(_reachable(evaluator, own)) for text in (own[name], module_reach[name]) if text
    )


def _look_binding_types(own: dict[str, str], renderer_by_type: dict[str, str]) -> dict[str, str]:
    """The binding type each control registers its ``show.look`` as."""
    found = {}
    for el_type, fn_name in renderer_by_type.items():
        for block in _PUSH_BLOCK.findall(own[fn_name]):
            if _slot_read("look").search(block) and (m := re.search(r"type:\s*'([\w_]+)'", block)) is not None:
                found[el_type] = m.group(1)
    assert found, "no renderer registers a show.look binding"
    return found


@pytest.fixture(scope="module")
def look_reach(
    panel_own_bodies: dict[str, str], panel_module_reach: dict[str, str],
    renderer_by_type: dict[str, str], evaluator_for: dict[str, str],
) -> dict[str, str]:
    """Each type that registers a ``show.look``: its look's evaluator, and all it hands the element to."""
    return {
        el_type: _evaluator_reach(evaluator_for.get(bind_type, ""), panel_own_bodies, panel_module_reach)
        for el_type, bind_type in _look_binding_types(panel_own_bodies, renderer_by_type).items()
    }


def _types_whose_look(draws: re.Pattern[str], look_reach: dict[str, str]) -> frozenset[str]:
    """The control types whose look's evaluator, or what it hands the element to, says ``draws``."""
    return frozenset(el_type for el_type, text in look_reach.items() if draws.search(text))


#: A call that writes a control's words.
_SETS_LABEL_TEXT = re.compile(r"this\._setLabelText\(")


def test_only_the_state_text_types_can_draw_a_state_label(look_reach: dict[str, str]) -> None:
    """A look binding is honored for colour far more widely than for text.

    A status LED registers its ``show.look`` as a ``color`` binding and a select
    as a ``select_look`` one, and neither has anywhere to put a string, so a
    ``states[].label`` on those never appears. The types that CAN draw state
    text are the ones whose ``show.look`` registration lands on an evaluator
    that writes text.

    Derived that way rather than by naming ``feedback``, because there are now
    two such evaluators -- the button's, which also re-applies its chrome and
    swaps its image, and the label's, which does colour and words and nothing
    else. Naming them would mean this test needs editing to keep passing every
    time one is added, which is the opposite of what it is for.

    Keyed on the LOOK binding specifically: ``evaluateUiOverrides`` also writes
    a label, from the ``ui.<id>.label`` state key rather than from a state's
    appearance, and that is a different mechanism this table says nothing about.
    """
    assert _types_whose_look(_SETS_LABEL_TEXT, look_reach) == STATE_LABEL_TYPES


#: A call that draws the icon a look names. A control's own icon is drawn with
#: ``drawIcon`` itself, which a Label's does whenever its words are written again.
_DRAWS_ICON = re.compile(r"this\._drawLookIcon\(")

def test_only_the_state_icon_types_can_draw_a_state_icon(look_reach: dict[str, str]) -> None:
    """Narrower again than the text one, and for a structural reason.

    A state's appearance is merged into the element's style and applied, and an
    icon is not style -- it is content. It appears only where the evaluator
    goes on to rebuild the icon+text layout with the look's icon, which is
    ``_drawLookIcon``.
    The button's evaluator does; the label's does colour and words and stops,
    so an icon picked per state on a label is written to the project and never
    drawn.

    Derived the same way as the text table, by what the evaluator behind each
    look binding actually calls, so adding a third evaluator does not quietly
    leave this table wrong.
    """
    assert _types_whose_look(_DRAWS_ICON, look_reach) == STATE_ICON_TYPES


#: A read of a state's picture: ``appearance.button_image``,
#: ``activeStyle.button_image``. The element's OWN ``button_image`` is not a
#: state's, so ``elementDef.button_image`` does not count; nor does the word in
#: a comment, which is why this is a property read and not a substring.
_STATE_PICTURE_READ = re.compile(r"(?<!elementDef)(?<!elementDef\?)\.button_image\b")


def test_only_the_state_image_types_can_draw_a_state_picture(look_reach: dict[str, str]) -> None:
    """A per-state picture appears only where the look's evaluator reads one.

    The button's evaluator draws a state's ``button_image`` as its artwork, the
    image's draws it in place of ``src``, and the label's, the LED's and the
    select's never read it. Derived from the evaluators the same way as the
    text and icon tables, so the Builder offers the Image field exactly where
    the panel draws it.
    """
    assert _types_whose_look(_STATE_PICTURE_READ, look_reach) == STATE_IMAGE_TYPES


# --- The look table ----------------------------------------------------------

_LOOK_FORMS_SCRIPT = """
const looks = await import(process.argv[1]);
const button = await import(new URL('./button.js', process.argv[1]).href);
const table = JSON.parse(process.argv[2]);
const { words, picture } = table.carries;
// An on/off look whose every word is named after the field it is written in.
const onOff = (beside) => {
    const look = { condition: { equals: 'on' } };
    for (const half of table.halves) {
        look[half.entry] = { [words]: `${half.entry}.${words}` };
        if (beside) look[half.words] = half.words;
    }
    return look;
};
const drawn = [];
for (const beside of [true, false]) {
    for (const reading of ['on', 'off']) {
        const binding = onOff(beside);
        const look = looks.pickLook(binding, reading);
        const shown = looks.withTwoStateWords(binding, look);
        drawn.push({
            reading, beside, active: look.isActive,
            words: [shown.appearance.label, shown.wordsPath],
            button: button.lookWords({}, binding, look, { ...look.appearance }),
        });
    }
}
const state = looks.pickLook({ [table.states]: { on: { [words]: 'on words' } } }, 'on');
// Both forms on one look: the on/off words, beside and inside, are never read.
const both = { ...onOff(true), [table.states]: { on: {} } };
const bothLook = looks.pickLook(both, 'on');
const pictures = { [table.states]: { lit: { [picture]: 'lit picture' } } };
for (const half of table.halves) pictures[half.entry] = { [picture]: `${half.name} picture` };
console.log(JSON.stringify({
    drawn,
    state: [state.appearance.label, state.wordsPath],
    both: [
        looks.withTwoStateWords(both, bothLook).appearance.label ?? null,
        button.lookWords({}, both, bothLook, { ...bothLook.appearance }),
    ],
    pictures: looks.lookPictures(pictures),
}));
"""

#: A read of a look entry's icon where the panel draws one (``_withLookIcon``).
_LOOK_ICON_READ = re.compile(r"\bappearance\??\.(\w+)\s*\|\|\s*elementDef\??\.icon\b")


def test_the_look_table_is_where_the_panel_reads_a_look(
    panel_method_bodies: dict[str, str],
) -> None:
    """Each form of a look, and each field an entry carries, where the panel reads it.

    Run under Node against the panel's own modules/looks.js and the button's
    words (modules/button.js), with looks built from LOOK_FORMS alone: the
    on/off half named ``active`` is the one drawn while the reading equals the
    condition; its words beside the entry are drawn over the entry's own, on a
    label and on a button alike, and an edit of either goes back where it was
    written; a state's words are read from its entry under the ``states``
    map, and a look with one is read in that form alone; and every picture is read from the states' entries and the two
    halves', in the order the review names them. The icon field is read where
    the panel swaps a control's icon for a look's.
    """
    look = ["bindings", "show", "look"]
    words = LOOK_FORMS.carries["words"]
    read = _run_panel_module(_LOOK_FORMS_SCRIPT, "looks.js", json.dumps(asdict(LOOK_FORMS)))
    half = {h.name: h for h in LOOK_FORMS.halves}
    assert set(half) == {"active", "inactive"}
    expected = []
    for beside in (True, False):
        for reading, name in (("on", "active"), ("off", "inactive")):
            h = half[name]
            at = [*look, h.words] if beside else [*look, h.entry, words]
            said = h.words if beside else f"{h.entry}.{words}"
            expected.append({
                "reading": reading, "beside": beside, "active": name == "active",
                "words": [said, at], "button": [said, at],
            })
    assert read["drawn"] == expected
    assert read["state"] == ["on words", [*look, LOOK_FORMS.states, "on", words]]
    # A look with a states map is in that form alone: the panel draws no on/off
    # words from it, and the review reads none. The button draws its own words
    # instead, none for one with no label.
    assert read["both"] == [None, ["", ["label"]]]
    both = {**{h.words: h.words for h in LOOK_FORMS.halves}, LOOK_FORMS.states: {"on": {}}}
    assert look_carried(both, "words") == []
    assert read["pictures"] == ["lit picture", *(f"{h.name} picture" for h in LOOK_FORMS.halves)]
    assert _LOOK_ICON_READ.findall(panel_method_bodies["_withLookIcon"]) == [
        LOOK_FORMS.carries["icon"],
    ]


# --- The property table ----------------------------------------------------
#
# Harder to derive than the slot table, because a render function is not where
# the reading stops. It hands the element to shared helpers
# (`drawIcon` in modules/words.js draws the icon for a dozen types) and it registers
# bindings whose evaluators run later against `elementDef` -- which is how a
# label's `display_decimals` is read two hops from `renderLabel`. Both hops are
# followed here, or the table would call correct properties unread and the
# warning would fire on working panels.

#: A call that hands the element (or its definition) to another method. The
#: argument test is what keeps the walk from wandering: a helper that reads
#: element properties has to be given the element, and one that is not given it
#: cannot read any.
_CALL_HEAD = re.compile(r"this\.(\w+)\(")
_TAKES_ELEMENT = re.compile(r"\belement(Def)?\b")
#: `?.` is not optional here -- `elementDef?.display_decimals` is how the
#: helpers actually spell it, and a parse that misses it under-reports.
_PROP_READ = re.compile(r"\b(?:element|elementDef)\??\.([a-z_][a-z0-9_]*)")
#: Inside an evaluator `element` is the DOM node and `elementDef` is the
#: definition, so reading both there collects `value`, `_dragging` and `class`.
#: The same holds in any helper that is handed both: one that calls
#: `element.querySelector` would have the wider pattern read it as `query`.
_PROP_READ_DEF = re.compile(r"\belementDef\??\.([a-z_][a-z0-9_]*)")
_NAMES_ELEMENT_DEF = re.compile(r"\belementDef\b")
_REGISTERED_BINDING = re.compile(r"type:\s*'([\w_]+)'")
#: One ``this.bindings.push({ ... })`` call, or the same entry handed to the
#: panel's ``_register`` or ``_registerPictureLook``, so a registration's binding
#: type can be read together with the slot it was registered from.
_PUSH_BLOCK = re.compile(r"this\.(?:bindings\.push|_register(?:PictureLook)?)\(\{.*?\}\);", re.S)


def _calls(body: str) -> list[tuple[str, str]]:
    """Every ``this.method(...)`` call in a body, with its arguments.

    The argument list is read by balancing parentheses rather than by stopping
    at the end of the line, because the two iframe types hand the element to
    the frame renderer they share over a multi-line options object. A walk that
    stopped at the newline never reached it, so `grant` -- read there, and the
    whole of what a custom control or a plugin panel may see and send -- was
    derived as read by nothing and the review said so out loud.

    Only the positional part counts as handing the element over: `element`
    named inside a callback body is a closure, not an argument, and a helper
    that was not given the element cannot read its properties.
    """
    return [
        (match.group(1), _positional_args(body, match.end()))
        for match in _CALL_HEAD.finditer(body)
    ]


def _positional_args(body: str, start: int) -> str:
    """The arguments of the call whose ``(`` ends just before ``start``, up to any callback or options object."""
    depth, i = 1, start
    while i < len(body) and depth:
        if body[i] == "(":
            depth += 1
        elif body[i] == ")":
            depth -= 1
        i += 1
    return re.split(r"\{|=>", body[start:i - 1], maxsplit=1)[0]


def _reachable(entry: str, bodies: dict[str, str], seen: set[str] | None = None) -> set[str]:
    seen = set() if seen is None else seen
    if entry in seen or entry not in bodies:
        return seen
    seen.add(entry)
    for callee, args in _calls(bodies[entry]):
        if callee in bodies and _TAKES_ELEMENT.search(args):
            _reachable(callee, bodies, seen)
    return seen


@pytest.fixture(scope="module")
def properties_read_by(
    panel_own_bodies: dict[str, str], renderer_by_type: dict[str, str], evaluator_for: dict[str, str],
):
    """The property table, derived from panel.js and the modules in a given panel folder."""
    def derive(panel_dir: Path) -> dict[str, frozenset[str]]:
        module_reach = _module_reach_by_method(panel_own_bodies, panel_dir)
        return {
            el_type: _properties_read(_methods_drawing(fn_name, panel_own_bodies, evaluator_for), panel_own_bodies, module_reach)
            for el_type, fn_name in renderer_by_type.items()
        }
    return derive


def test_every_type_reads_exactly_the_properties_the_table_says(properties_read_by) -> None:
    """The property table, re-derived from the renderer it describes.

    The failure this guards is the one that produced it. `label` is settable on
    every element type and drawn by nearly every renderer -- except the `label`
    element, which draws `text`. Nothing anywhere said so, so an AI-authored
    panel put four header strings on `label` masters, they rendered blank, and
    the workaround cost three variables, a macro and two triggers.

    Drift in either direction is a defect, and they fail differently: a
    property the table calls unread that IS read produces a confident warning
    about working authoring, which teaches the caller to ignore the field;
    one the table calls read that is NOT leaves the original silence in place.
    """
    assert properties_read_by(PANEL_JS.parent) == HONORED_PROPERTIES


def _methods_drawing(renderer: str, own: dict[str, str], evaluator_for: dict[str, str]) -> set[str]:
    """A renderer's methods, and those of the evaluator of each binding it registers."""
    methods = _reachable(renderer, own)
    for bind_type in _REGISTERED_BINDING.findall(own[renderer]):
        methods |= _reachable(evaluator_for.get(bind_type, ""), own)
    return methods


def _properties_read(methods: set[str], own: dict[str, str], module_reach: dict[str, str]) -> frozenset[str]:
    """The definition's properties these panel methods read, and the module code they hand it to.

    A panel method is read by its own name for the definition. The module code
    it hands the element to is read for ``element`` whoever calls it: a panel
    module reads a definition only through a parameter of that name and gives
    a DOM node none (level.js, list.js, web.js and frames.js say so of
    themselves).
    """
    found: set[str] = set()
    for method in methods:
        signature = own[method].split("\n", 1)[0]
        def_only = method.startswith("evaluate") or _NAMES_ELEMENT_DEF.search(signature)
        pattern = _PROP_READ_DEF if def_only else _PROP_READ
        found |= set(pattern.findall(own[method])) | set(_PROP_READ.findall(module_reach[method]))
    return frozenset(found - STRUCTURAL_PROPERTIES)


#: Where a read is planted in modules/level.js, and the rows it must move:
#: each control's own class moves its row alone, and what both share moves
#: both.
_LEVEL_PLANTS = {
    "SliderControl": {"slider"},
    "FaderControl": {"fader"},
    "displayRange": {"slider", "fader", "color_picker"},
    "LevelControl": {"slider", "fader"},
    "levelSettings": {"slider", "fader"},
}


def _plant(source: str, declaration: str, read: str) -> str:
    """``source`` with ``read`` written in ``declaration``: a function's first
    line, or a class's constructor."""
    lines = source.split("\n")
    head = re.compile(rf"(?:export\s+)?(?:class|function)\s+{declaration}\b")
    at = next(i for i, line in enumerate(lines) if head.match(line))
    if re.match(r"(?:export\s+)?class\b", lines[at]):
        at = next(i for i in range(at, len(lines)) if lines[i].lstrip().startswith("constructor("))
    assert lines[at].rstrip().endswith("{"), f"cannot plant in {declaration}: {lines[at]!r}"
    return "\n".join([*lines[:at + 1], f"        void {read};", *lines[at + 1:]])


@pytest.mark.parametrize("declaration", sorted(_LEVEL_PLANTS))
def test_a_read_in_one_controls_code_moves_that_controls_row_alone(
    declaration: str, tmp_path: Path, properties_read_by,
) -> None:
    """Guard the guard: a module holding two controls credits each with its own code.

    The slider and the fader share modules/level.js: a scale, a send rate and a
    base class, and a class each. A property read in the fader's class alone
    is the fader's, and the review must go on calling it unread on a slider; a
    whole module credited to both would hide a setting the slider stops
    reading for as long as the fader still reads it.
    """
    copied = tmp_path / "panel"
    shutil.copytree(PANEL_JS.parent / "modules", copied / "modules")
    shutil.copy(PANEL_JS, copied / PANEL_JS.name)
    level = copied / "modules" / "level.js"
    level.write_text(_plant(level.read_text(encoding="utf-8"), declaration, "element.planted_read"), encoding="utf-8")

    derived = properties_read_by(copied)
    moved = {el_type for el_type, read in derived.items() if read != HONORED_PROPERTIES[el_type]}
    assert moved == _LEVEL_PLANTS[declaration]
    for el_type in moved:
        assert derived[el_type] == HONORED_PROPERTIES[el_type] | {"planted_read"}


def test_a_comment_at_the_margin_inside_a_body_fails_the_module_parse(tmp_path: Path) -> None:
    """Guard the guard: a body the margin cuts short is refused, not dropped.

    A declaration runs to whatever next starts at the left margin, so a comment
    written there inside a class would end the class early, and what follows it
    would be read as part of the comment and credited to nobody.
    """
    module = tmp_path / "cut.js"
    module.write_text(
        "export class Cut {\n"
        "    constructor(element) {\n"
        "        this.id = element.id;\n"
        "    }\n"
        "// a note written at the margin\n"
        "    draw(element) {\n"
        "        return element.label;\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match=r"cut\.js:5 starts something this parse cannot read"):
        _panel_module(module)


def test_the_label_element_is_the_one_that_does_not_draw_label(
    panel_method_bodies: dict[str, str], renderer_by_type: dict[str, str],
) -> None:
    """Guard the guard: the asymmetry that motivates the whole table.

    A derivation test passes just as happily against a table that says every
    type reads everything. This pins the specific shape worth catching, so a
    parse that quietly went permissive fails here instead of going green.
    """
    assert "label" not in HONORED_PROPERTIES["label"]
    assert "text" in HONORED_PROPERTIES["label"]
    # ...and it really is the odd one out, so the warning is worth writing.
    draws_label = {t for t, props in HONORED_PROPERTIES.items() if "label" in props}
    assert len(draws_label) > 10, "if most types stopped drawing `label`, revisit the message"


# --- The content table -----------------------------------------------------
#
# INERT_WITHOUT says what else gives a control what it draws: a `show` slot, or
# what a look carries. Each is a claim about the renderer, and a wrong one is a
# silence: the review stays quiet about a control the panel draws empty.

#: Which table says a type's look draws each thing it carries, each held to the
#: look's evaluator above.
_DRAWN_FROM_A_LOOK = {"words": STATE_LABEL_TYPES, "icon": STATE_ICON_TYPES, "picture": STATE_IMAGE_TYPES}


def _slot_read(slot: str) -> re.Pattern[str]:
    """Where a renderer reads one ``show`` slot."""
    return re.compile(rf"bindings\??\.\s*show\??\.\s*{slot}\b")


def _block_end(body: str, opener: int) -> int:
    """The index of the ``}`` that closes the ``{`` at ``opener``."""
    depth = 0
    for i in range(opener, len(body)):
        depth += {"{": 1, "}": -1}.get(body[i], 0)
        if depth == 0:
            return i
    raise AssertionError("unbalanced braces in a renderer -- the parse is wrong")


def _drawn_only_with(body: str, prop: str, at: int) -> bool:
    """Whether the code at ``at`` runs only when the element's ``prop`` is set.

    It does inside an ``if (element.<prop>) { ... }`` block, or after an
    ``if (!element.<prop>) { ... return ... }`` that leaves before it. Either way
    what it registers is drawn alongside the property, never in its place.
    """
    guard = re.compile(rf"if\s*\((\s*!?)[^)]*?\belement\??\.{prop}\b[^)]*\)\s*\{{")
    return any(_guards(body, match, at) for match in guard.finditer(body, 0, at))


def _guards(body: str, guard: re.Match[str], at: int) -> bool:
    """Whether one ``if`` on the property keeps the code at ``at`` from running without it."""
    end = _block_end(body, guard.end() - 1)
    if not guard.group(1).strip():
        return end > at
    if end > at:
        return False
    return "return" in body[guard.end():end]


@pytest.mark.parametrize("el_type", sorted(INERT_WITHOUT))
def test_each_content_source_is_drawn_in_the_propertys_place(
    el_type: str, panel_own_bodies: dict[str, str], renderer_by_type: dict[str, str],
) -> None:
    """Every content source in a row is one the type's renderer draws without the property.

    The property itself is one the renderer reads (the property table, held to
    the renderer above). A slot is one it reads (the slot table), and reads
    whether or not the property is set. A look's words, icon or picture are
    ones its look's evaluator draws (the STATE_* tables), from a look the
    renderer registers whether or not the property is set: a page nav with no
    target draws "No Target", greyed, and never registers its look at all, so
    words in that look give it nothing.
    """
    rule = INERT_WITHOUT[el_type]
    body = panel_own_bodies[renderer_by_type[el_type]]
    assert rule.prop in HONORED_PROPERTIES[el_type]
    stand_ins = []
    for slot in rule.slots:
        assert slot in HONORED_SHOW_SLOTS[el_type], (
            f"a {el_type} is quiet when show.{slot} is bound, and its renderer never reads it"
        )
        if slot != "label":  # a live name, read before the renderer runs (modules/live_name.js)
            stand_ins.append(slot)
    if rule.look:
        assert el_type in _DRAWN_FROM_A_LOOK[rule.look], (
            f"a {el_type} is quiet when its look carries {rule.look}, and its look draws none"
        )
        stand_ins.append("look")
    for slot in stand_ins:
        read = _slot_read(slot).search(body)
        assert read is not None, f"{renderer_by_type[el_type]} reads show.{slot} somewhere this scan cannot see"
        assert not _drawn_only_with(body, rule.prop, read.start()), (
            f"a {el_type} draws show.{slot} only when {rule.prop} is set, so it cannot stand in for {rule.prop}"
        )


def test_the_content_scan_sees_a_look_drawn_only_with_the_property(
    panel_own_bodies: dict[str, str], renderer_by_type: dict[str, str],
) -> None:
    """Guard the guard: the one renderer today that draws its look only with the
    property set is seen doing so, so a row crediting that look would fail above."""
    body = panel_own_bodies[renderer_by_type["page_nav"]]
    read = _slot_read("look").search(body)
    assert read is not None and _drawn_only_with(body, "target_page", read.start())
    assert "page_nav" in STATE_LABEL_TYPES, "the look draws words once it has a page to go to"


def test_the_two_frame_types_read_the_grant_they_were_placed_with() -> None:
    """Guard the guard, from the other side: a right property called unread.

    The walk above only ever reached a render function's own body and the
    helpers it named on one line, so it could not see the frame renderer that
    a custom control and a plugin panel share -- and the table said no element
    type reads `grant`. The review then told an author, in a sentence, that
    their control's device access was being dropped, which reads as an
    instruction to delete the one field that holds it. Nothing else in this
    module is load-bearing for what a page can reach into the room.
    """
    for el_type in ("custom", "plugin"):
        assert "grant" in HONORED_PROPERTIES[el_type], (
            f"a {el_type} element is placed with a grant and the panel reads it; "
            "calling it unread invites deleting it"
        )


def test_the_matrix_config_keys_match_the_renderer(
    panel_method_bodies: dict[str, str], renderer_by_type: dict[str, str],
) -> None:
    """`matrix_config` has no schema anywhere, so this table is the only one.

    Every other element property is declared on `UIElement`; this one is a bare
    `dict[str, Any]`, which is how an 8x8 switcher authored with `inputs[]` /
    `outputs[]` stored clean and drew as an unbound 4x4.
    """
    body = panel_method_bodies[renderer_by_type["matrix"]]
    derived = set(re.findall(r"\bconfig\??\.([a-z_][a-z0-9_]*)", body))
    derived |= set(re.findall(r"matrix_config\??\.([a-z_][a-z0-9_]*)", body))
    assert derived == set(MATRIX_CONFIG_KEYS)


def test_resolve_press_agrees_with_that_rule() -> None:
    """The server's copy of the panel's toggle comparison, exercised.

    The panel's own decision (`modules/press.js`) is run against this one over
    a wider corpus in tests/test_press_parity.py.
    """
    from openavc.core.press_rule import resolve_press

    class _El:
        bindings = {"do": {"press": [{
            "action": "macro", "macro": "m", "mode": "toggle",
            "toggle_key": "device.x.power", "toggle_value": True,
        }]}}

    class _State:
        """The toggle's key reads `value`; nothing else has been reported."""
        def __init__(self, value): self.value = value
        def get(self, key, default=None): return self.value if key == "device.x.power" else default

    # A driver's boolean, a device that reports strings, and mixed case: all
    # three are the same toggle to the panel, so all three must be here.
    for reported in (True, "true", "True", "TRUE"):
        event, why = resolve_press(_El(), _State(reported))
        assert event == "toggle_off", f"{reported!r} should have read as on"
        assert why
    for reported in (False, "false", None, "off"):
        event, _ = resolve_press(_El(), _State(reported))
        assert event == "press", f"{reported!r} should have read as off"


def _builder(module: str) -> str:
    """The source of the Builder module that holds the twin a test reads."""
    path = BUILDER_DIR / f"{module}.ts"
    if not path.is_file():  # pragma: no cover - the repo always has it
        pytest.fail(f"Builder module not found at {path}")
    return path.read_text(encoding="utf-8")


def test_the_finger_rule_matches_the_builders() -> None:
    """Same millimetres, same density, so both surfaces reach the same verdict.

    These were re-measured in the Builder against real panel diagonals (a
    1280x800 panel in the field is 10.1 inches, not 15), and the old figure
    reported a control as half again more finger than it gets. A Python copy
    that missed that correction would be the same bug on the other side.
    """
    builder_source = _builder("touchTarget")
    reference = re.search(
        r"TOUCH_REFERENCE\s*=\s*\{\s*width:\s*(\d+),\s*height:\s*(\d+),"
        r"\s*pxPerInch:\s*(\d+)\s*\}",
        builder_source,
    )
    assert reference, "could not find TOUCH_REFERENCE in the Builder"
    assert (int(reference.group(1)), int(reference.group(2))) == (
        REFERENCE_WIDTH_PX, REFERENCE_HEIGHT_PX,
    )
    assert float(reference.group(3)) == TOUCH_PX_PER_INCH

    minimum = re.search(r"TOUCH_MIN_MM\s*=\s*([\d.]+)", builder_source)
    assert minimum, "could not find TOUCH_MIN_MM in the Builder"
    assert float(minimum.group(1)) == TOUCH_MIN_MM


def test_a_turned_panel_swaps_its_pixels_and_keeps_its_density() -> None:
    """Portrait is the same glass on its side, on both surfaces.

    Two claims, and the second is the one worth a test. The pixels swap: a
    portrait arrangement is 800x1280 because it is the landscape panel turned,
    not a second measurement of a different product. The DENSITY does not:
    rotating a tablet does not change its DPI, so the 9mm finger rule means the
    same thing either way round and `pxPerInch` stays out of the swap. Keying
    the density on orientation is the plausible-looking edit this exists to
    stop -- it would quietly move the touch verdict on every portrait page.
    """
    assert (PORTRAIT_WIDTH_PX, PORTRAIT_HEIGHT_PX) == (
        REFERENCE_HEIGHT_PX, REFERENCE_WIDTH_PX,
    )
    assert reference_box("portrait") == (PORTRAIT_WIDTH_PX, PORTRAIT_HEIGHT_PX)
    assert reference_box("landscape") == (REFERENCE_WIDTH_PX, REFERENCE_HEIGHT_PX)
    # Anything that is not portrait is landscape, including the empty string a
    # layout with no orientation resolves to.
    assert reference_box("") == (REFERENCE_WIDTH_PX, REFERENCE_HEIGHT_PX)

    builder_source = _builder("touchTarget")

    turned = re.search(
        r'return orientation === "portrait"\s*'
        r"\?\s*\{\s*width:\s*TOUCH_REFERENCE\.(\w+),\s*height:\s*TOUCH_REFERENCE\.(\w+)\s*\}\s*"
        r":\s*\{\s*width:\s*TOUCH_REFERENCE\.(\w+),\s*height:\s*TOUCH_REFERENCE\.(\w+)\s*\}",
        builder_source,
    )
    assert turned, "could not find referenceBox's swap in the Builder"
    assert turned.groups() == ("height", "width", "width", "height"), (
        "the Builder's portrait box is not the landscape one turned"
    )
    assert "pxPerInch" not in turned.group(0), (
        "the density must not be keyed on orientation -- a rotated panel has "
        "the same DPI, and the finger rule is physical"
    )


def test_the_same_types_are_treated_as_touchable() -> None:
    builder_source = _builder("touchTarget")
    block = re.search(
        r"const TOUCHABLE_TYPES = new Set\(\[(.*?)\]\)", builder_source, re.S,
    )
    assert block, "could not find TOUCHABLE_TYPES in the Builder"
    assert frozenset(re.findall(r'"([\w_]+)"', block.group(1))) == TOUCHABLE_TYPES


def test_the_degenerate_threshold_matches_the_builders() -> None:
    builder_source = _builder("reviewGeometry")
    found = re.search(r"MINIMUM_VISIBLE_PX = ([\d.]+)", builder_source)
    assert found, "could not find MINIMUM_VISIBLE_PX in the Builder"
    assert float(found.group(1)) == MINIMUM_VISIBLE_PX


def test_the_degenerate_threshold_stays_under_every_measured_floor() -> None:
    """The one relationship that keeps the two size checks from arguing.

    The degenerate check exists for the types with no floor, and it is written to
    be type-independent so it does not quietly become a floor of its own. If it
    ever rose above a measured one, an element could be told it is invisible at a
    size the browser has been observed drawing it whole -- the same inflated-floor
    failure the e2e minimums test exists to catch, arriving by a different door.
    """
    smallest = min(
        value
        for rule in RULES.values()
        for value in (rule.base_width_px, rule.base_height_px)
    )
    assert MINIMUM_VISIBLE_PX < smallest, (
        f"the degenerate threshold ({MINIMUM_VISIBLE_PX}px) has reached the smallest "
        f"measured floor ({smallest}px); one of them is now wrong"
    )


def test_the_guide_states_the_off_values_the_led_renderer_uses(
    panel_method_bodies: dict[str, str],
) -> None:
    """The authoring guide names the values that leave a status LED unlit.

    Worth pinning because it is prose rather than a generated table, and because
    it documents the one thing about an LED that is NOT the colour map: the map
    picks the colour, the value alone decides whether the dot is drawn lit. An
    LED bound to a boolean whose healthy state is ``false`` therefore keeps its
    green and never lights, which cost a real panel a status row that read as
    dead. If ``evaluateColor`` ever changes which values count as off, this
    fails rather than leaving the guide quietly wrong.
    """
    from openavc.system_config import PACKAGE_DIR

    body = panel_method_bodies["evaluateColor"]
    guide = (PACKAGE_DIR / "ui" / "panel_authoring_guide.md").read_text(encoding="utf-8")

    # The literal strings the renderer treats as off, read out of the source.
    off_strings = re.findall(r"\[([^\]]*)\]\.includes\(value", body)
    assert off_strings, "evaluateColor no longer tests a list of off-like strings"
    literals = re.findall(r"'([^']*)'", off_strings[0])
    assert set(literals) == {"", "off", "false", "0", "no"}, literals

    # ...and the non-string values it also treats as off: null and a missing
    # reading through the panel's no-reading rule (modules/readings.js).
    normalized = re.sub(r"\s+", "", body)
    for token in ("noReading=nothingToShow(value,offline)", "noReading||", "value===false", "value===0"):
        assert token in normalized, f"evaluateColor no longer checks {token}"
    readings = (PACKAGE_DIR / "web" / "panel" / "modules" / "readings.js").read_text(encoding="utf-8")
    rule = re.sub(r"\s+", "", readings.partition("export function nothingToShow")[2].partition("}")[0])
    assert "value===undefined||value===null" in rule, "the no-reading rule no longer reads null and missing as none"

    section = guide.partition("## A status LED lights on its value")[2]
    assert section, "the guide no longer documents the LED lit/unlit rule"
    for token in ("null", "undefined", "false", "0", '""', '"off"', '"false"', '"no"'):
        assert token in section, f"the guide's off-value list omits {token}"


# --- What a visibility operator means, and a keypad's defaults ---------------

#: Readings tried against a target of 1, which tell every meaning apart: the
#: numeric word "1" is equal to it (equality is loose, as the review reasons),
#: and a null is never above or below it (a bound needs both sides set).
_PROBES = [0, 1, 2, -1, "1", None]

#: What each meaning answers for those readings.
_MEANING_BY_ANSWERS = {
    (False, True, False, False, True, False): "eq",
    (True, False, True, True, False, True): "ne",
    (False, False, True, False, False, False): ">",
    (False, True, True, False, True, False): ">=",
    (True, False, False, True, False, False): "<",
    (True, True, False, True, True, False): "<=",
    (False, True, True, True, True, False): "truthy",
    (True, False, False, False, False, True): "falsy",
}

_OPERATORS_SCRIPT = """
const visibility = await import(process.argv[1]);
const probes = JSON.parse(process.argv[2]);
const out = {};
for (const spelling of visibility.OPERATORS.keys()) {
    out[spelling] = probes.map((reading) => visibility.conditionHolds(spelling, reading, 1));
}
console.log(JSON.stringify(out));
"""


def _panel_meanings() -> dict[str, str]:
    """Each spelling the panel's visible_when evaluates, by what it answers when run."""
    answers = _run_panel_module(_OPERATORS_SCRIPT, "visibility.js", json.dumps(_PROBES))
    return {spelling: _MEANING_BY_ANSWERS.get(tuple(got), f"unread: {got}") for spelling, got in answers.items()}


def _review_meanings() -> dict[str, str]:
    meanings = {spelling: "eq" for spelling in _EQ}
    meanings.update({spelling: "ne" for spelling in _NE})
    meanings.update({s: ">=" if inclusive else ">" for s, inclusive in _LOWER.items()})
    meanings.update({s: "<=" if inclusive else "<" for s, inclusive in _UPPER.items()})
    meanings.update({"truthy": "truthy", "falsy": "falsy"})
    return meanings


def test_the_visibility_operators_are_the_ones_the_panel_evaluates() -> None:
    """Every operator spelling the panel's visible_when knows, read as the panel reads it.

    The review stays quiet about two stacked elements only when their
    conditions provably cannot both hold, reasoning about each operator the way
    the panel will evaluate it. A spelling the panel learns that the review does
    not know is read as undecidable, which costs a warning; one the review reads
    differently from the panel can hide a real overlap. Both are caught here.
    """
    panel = _panel_meanings()
    assert len(panel) > 10, "the panel's operator table is almost empty -- the run is wrong"
    assert panel == _review_meanings()


def test_the_builder_reads_the_same_visibility_operators() -> None:
    builder_source = _builder("reviewStacking")

    def spellings(name: str) -> set[str]:
        block = re.search(rf"const {name} = new Set\(\[(.*?)\]\)", builder_source, re.S)
        assert block, f"could not find {name} in the Builder"
        return set(re.findall(r'"([^"]+)"', block.group(1)))

    def bounds(name: str) -> dict[str, bool]:
        block = re.search(rf"const {name}: Record<string, boolean> = \{{(.*?)\}};", builder_source)
        assert block, f"could not find {name} in the Builder"
        pairs = re.findall(r'"?([^\s":,]+)"?:\s*(true|false)', block.group(1))
        return {spelling: value == "true" for spelling, value in pairs}

    assert spellings("EQ_OPS") == set(_EQ)
    assert spellings("NE_OPS") == set(_NE)
    assert bounds("LOWER_OPS") == _LOWER
    assert bounds("UPPER_OPS") == _UPPER


def test_the_keypad_defaults_are_the_panels(panel_method_bodies: dict[str, str]) -> None:
    """The defaults the panel fills in, which the review also uses as its threshold.

    A Send Delay under the panel's own default is what the review warns about,
    so the two numbers moving apart would warn about the default itself, or
    stop warning about a delay that sends a PIN early.
    """
    body = panel_method_bodies["renderKeypad"]
    digits = re.search(r"element\.digits \?\? (\d+)", body)
    delay = re.search(r"element\.auto_send_delay_ms \?\? (\d+)", body)
    assert digits and delay, "could not find the keypad's defaults in renderKeypad"
    assert int(digits.group(1)) == KEYPAD_DIGITS_DEFAULT
    assert int(delay.group(1)) == KEYPAD_SEND_DELAY_DEFAULT_MS
    builder_source = _builder("reviewProperties")
    for name, value in (
        ("KEYPAD_DIGITS_DEFAULT", KEYPAD_DIGITS_DEFAULT),
        ("KEYPAD_SEND_DELAY_DEFAULT_MS", KEYPAD_SEND_DELAY_DEFAULT_MS),
    ):
        found = re.search(rf"const {name} = (\d+);", builder_source)
        assert found, f"could not find {name} in the Builder"
        assert int(found.group(1)) == value
