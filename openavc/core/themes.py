"""
The theme rule: which themes there are and where each is looked up, what a
theme file may hold, the variables a theme sets and what the panel draws for
one a theme leaves out, the project settings that paint over a theme, and
whether a theme is light or dark.

- **Lookup.** A theme id names a built-in theme (``openavc/themes/``, shipped
  with the application) or a custom one (``themes/`` beside the project file),
  the built-in first, so a custom file can never stand in for a built-in. A
  file that cannot be read as a JSON object is no theme. An id that would leave
  the themes folder is refused (:class:`ThemeRefused`). The REST routes
  (``api/themes.py``), the AI's theme tools (``cloud/tools/system_tools.py``)
  and the walk of what still shows an uploaded file (``api/assets.py``) all
  look a theme up here.
- **A page's own theme.** A page may name one (``UIPage.theme_id``), and is
  drawn in it as it is: the project's settings over a theme are for the
  project's. A page that names none, or the project's own, is in the project's
  (:func:`page_theme_id`), and so is one whose theme cannot be had. The
  panel's copy is ``web/panel/modules/page_theme.js``.
- **A page's look.** :class:`ElementDefaults` is each control type's theme
  defaults as the panel draws them on one page of a project: its theme's, each
  one naming a variable drawn as that variable, with the project's settings
  over the project's theme. The AI's page review measures a slider's thumb and
  a Sub-page Container's border from it; the Builder's reads ``ownDefaults``
  (``views/ui-builder/builderTheme.ts``).
- **Who draws one.** :func:`project_draws` is whether the running project draws
  a theme: the one its settings name, or with none the one a project with no
  theme id draws; :func:`pages_drawing` is each page with it for its own. The
  delete door (``api/themes.py``) refuses while either does, as the asset doors
  refuse a file something still shows.
- **Shape.** :func:`check_theme` is what a theme must be before it is saved or
  imported: a JSON object with a name, a version, an id the lookup can find
  (``ID_PATTERN``) and its variables as named values, whose page picture, when
  it has one, is text. Each refusal's text is the sentence to show. An element
  or page default may name one of the theme's variables, ``var(name)``, which
  the panel draws as that variable with the project's settings over it
  (``web/panel/modules/theme.js`` ``drawnDefaults``, ``paintBackground``;
  :func:`drawn_defaults` is the server's copy, held to the panel's by
  ``tests/test_builder_paint_mirror.py``). A panel from before a control
  default could name a variable draws one as no colour, so the theme route
  answers it :func:`for_older_panels` unless asked for the theme as written.
- **Variables.** ``VARIABLES`` is every variable a theme sets: the CSS custom
  property the panel puts it on (none for the font, which goes on the page
  body) and what the panel draws when a theme leaves it out (its stylesheets'
  ``:root`` and body font, held to this table by a test). A light project
  whose theme cannot be had draws the light built-in's variables over those
  (:func:`light_fallback`).
- **Settings over a theme.** ``SETTINGS_OVER_THEME`` is the project settings
  that paint over a theme's variables, in the order they apply, and the
  variable each one sets (``theme_overrides`` names its own). A blank one
  leaves the theme's. Choosing a theme blanks every one
  (:func:`blank_settings_over_theme`), since each was tuned for the theme
  before it: the AI's ``apply_theme`` here, and the Builder's theme choice,
  the Theme Studio's preview and its clear from the generated table.
- **Light or dark.** :func:`theme_mode` is the treatment a project records
  beside a chosen theme, which the panel falls back on when the theme cannot be
  had: by the luminance of the theme's ``panel_bg``, read as the panel reads a
  colour (``web/panel/modules/lit.js``: hex or ``rgb()``), and by its id only
  when that colour cannot be read. Its two words (``MODES``) are the ones the
  project schema maps to the theme a project with no theme id draws
  (``UISettings.BLANK_FROM``).

:func:`theme_values` is the table the panel (``modules/theme_values.gen.js``)
and the Builder (``api/themeValues.gen.ts``) read, rendered by
``python -m openavc.core.themes_gen``.
"""

from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Union

from openavc.system_config import THEMES_DIR as BUILTIN_DIR
from openavc.utils.logger import get_logger
from openavc.utils.paths import safe_path_within

log = get_logger(__name__)

__all__ = [
    "BUILTIN_DIR", "CustomDir", "ID_PATTERN", "MODES", "SETTINGS_OVER_THEME", "VARIABLES",
    "SettingOverTheme", "ThemeRefused", "ThemeVariable", "all_themes",
    "blank_settings_over_theme", "check_theme", "custom_themes", "drawn_defaults", "find_theme", "for_older_panels",
    "is_builtin", "light_fallback",
    "project_draws", "project_themes_dir", "settings_set_over_theme",
    "relative_luminance", "rgb_channels", "theme_file", "theme_mode",
    "theme_text", "theme_values",
]

#: A theme id, which is also its file's name without ``.json``.
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9\-]{0,63}$")

#: What every theme file carries, in the order a refusal names them.
REQUIRED_FIELDS = ("name", "id", "version", "variables")

_BAD_ID = "Theme ID must be lowercase alphanumeric with hyphens"
_ID_OUTSIDE = "Invalid theme id"
_NOT_A_THEME = "A theme file holds one JSON object with the theme's name, id, version and variables."
_VARIABLES_NOT_NAMED = (
    "The theme's variables must be named values, such as \"panel_bg\": \"#1a1a2e\"."
)
_PICTURE_NOT_TEXT = (
    "The theme's page background picture is not a picture name or web address. "
    "Choose the picture again, or clear it."
)


class ThemeRefused(ValueError):
    """A theme id or theme file that is not taken; its text is the sentence to show."""


@dataclass(frozen=True)
class ThemeVariable:
    """One variable a theme sets."""

    #: The key in a theme's ``variables``.
    name: str
    #: The CSS custom property the panel puts it on; None for the font, which
    #: the panel puts on the page body.
    css_property: str | None
    #: What the panel draws when the theme leaves it out.
    fallback: str
    #: ``color``, ``length`` (a number is rem) or ``font``.
    kind: str


#: Every variable a theme sets, in the order the panel puts them on.
VARIABLES: tuple[ThemeVariable, ...] = (
    ThemeVariable("panel_bg", "--panel-bg", "#1a1a2e", "color"),
    ThemeVariable("panel_text", "--panel-text", "#ffffff", "color"),
    ThemeVariable("accent", "--panel-accent", "#2196F3", "color"),
    ThemeVariable("button_bg", "--panel-button-bg", "#424242", "color"),
    ThemeVariable("button_text", "--panel-button-text", "#cccccc", "color"),
    ThemeVariable("button_border", "--panel-button-border", "#555555", "color"),
    ThemeVariable("danger", "--panel-danger", "#F44336", "color"),
    ThemeVariable("success", "--panel-success", "#4CAF50", "color"),
    ThemeVariable("warning", "--panel-warning", "#FF9800", "color"),
    ThemeVariable("surface", "--panel-surface", "#2a2a4a", "color"),
    ThemeVariable("surface_border", "--panel-surface-border", "#3a3a5c", "color"),
    ThemeVariable("border_radius", "--panel-border-radius", "0.5714rem", "length"),
    ThemeVariable("font_family", None, "'Inter', system-ui, -apple-system, sans-serif", "font"),
)


@dataclass(frozen=True)
class SettingOverTheme:
    """A project setting that paints over the theme's variables."""

    #: The setting in a project's ``ui.settings``.
    setting: str
    #: The variable it sets; None for a setting that is itself a map of
    #: variables to values.
    variable: str | None
    #: What the setting holds when it is blank, leaving the theme's own.
    blank: Any


#: The settings over a theme, in the order they apply: each one a later entry
#: names wins over the theme's variables and the entries before it.
SETTINGS_OVER_THEME: tuple[SettingOverTheme, ...] = (
    SettingOverTheme("theme_overrides", None, {}),
    SettingOverTheme("accent_color", "accent", ""),
    SettingOverTheme("font_family", "font_family", ""),
)


def blank_settings_over_theme() -> dict[str, Any]:
    """Each setting over a theme at its blank, keyed by setting: what choosing a
    theme writes. A fresh copy each call, so a caller's write to a map stays its own."""
    return {entry.setting: copy.deepcopy(entry.blank) for entry in SETTINGS_OVER_THEME}


def settings_set_over_theme(settings: Any) -> list[str]:
    """The settings over a theme that ``settings`` (a project's ``ui.settings``) sets,
    in the table's order: each one holding anything but its blank."""
    return [
        entry.setting for entry in SETTINGS_OVER_THEME
        if getattr(settings, entry.setting, entry.blank) not in (entry.blank, None)
    ]


# --- The lookup ---------------------------------------------------------------


def _themes_beside(project_path: str | Path) -> Path:
    """The custom themes folder beside a project file, whether or not it is there."""
    return Path(project_path).parent / "themes"


def project_themes_dir(project_path: str | Path) -> Path:
    """The custom themes folder beside a project file, made if it is not there."""
    themes_dir = _themes_beside(project_path)
    themes_dir.mkdir(parents=True, exist_ok=True)
    return themes_dir


def theme_file(base: Path, theme_id: str) -> Path:
    """``<base>/<theme_id>.json``, refused when the id would leave ``base``."""
    path = safe_path_within(base, f"{theme_id}.json") if isinstance(theme_id, str) else None
    if path is None:
        raise ThemeRefused(_ID_OUTSIDE)
    return path


def is_builtin(theme_id: str) -> bool:
    """Whether a built-in theme has this id."""
    return theme_file(BUILTIN_DIR, theme_id).exists()


#: The custom themes folder, or what finds it only when a lookup gets past the
#: built-ins (an open route answers a built-in theme without the project).
CustomDir = Union[Path, Callable[[], Path], None]


def _places(custom_dir: CustomDir) -> Iterator[tuple[str, Path]]:
    """Where themes are looked up, in order, with the source each one is."""
    yield "builtin", BUILTIN_DIR
    folder = custom_dir() if callable(custom_dir) else custom_dir
    if folder is not None:
        yield "custom", folder


def _read(path: Path, source: str) -> dict[str, Any] | None:
    """The theme in a file, marked with its source; None when it is no theme."""
    try:
        theme = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        log.warning(f"Theme file {path.name} could not be read: {exc}")
        return None
    if not isinstance(theme, dict):
        log.warning(f"Theme file {path.name} holds no theme")
        return None
    theme["_source"] = source
    return theme


def find_theme(theme_id: str, custom_dir: CustomDir) -> dict[str, Any] | None:
    """The theme with this id, built-in first, then custom; None when there is none."""
    for source, base in _places(custom_dir):
        path = theme_file(base, theme_id)
        if path.exists():
            return _read(path, source)
    return None


def custom_themes(folder: Path) -> dict[str, dict[str, Any]]:
    """The themes in a project's own folder as their files have them, each by
    the id it is found under, which is its file's name. One that cannot be
    read has nothing in it."""
    read = {path.stem: _read(path, "custom") or {} for path in sorted(folder.glob("*.json"))} if folder.is_dir() else {}
    return {id_: {name: value for name, value in theme.items() if name != "_source"} for id_, theme in read.items()}


def theme_text(theme: dict[str, Any]) -> str:
    """What a theme's file holds."""
    return json.dumps(theme, indent=4, ensure_ascii=False)


def _themes_in(source: str, base: Path) -> list[dict[str, Any]]:
    """The themes in one folder, by file name; none when there is no folder."""
    if not base.is_dir():
        return []
    read = (_read(path, source) for path in sorted(base.glob("*.json")))
    return [theme for theme in read if theme is not None]


def all_themes(custom_dir: CustomDir) -> list[dict[str, Any]]:
    """Every theme there is: the built-ins, then the custom ones, each by file name."""
    return [theme for source, base in _places(custom_dir) for theme in _themes_in(source, base)]


# --- Who draws a theme ----------------------------------------------------------


def project_draws(project: Any, theme_id: str) -> bool:
    """Whether ``project`` draws the theme ``theme_id``: the one its settings
    name, or with none the one a project with no theme id draws (``drawn_theme_id``).
    No project draws nothing."""
    settings = getattr(getattr(project, "ui", None), "settings", None)
    return settings is not None and settings.drawn_theme_id() == theme_id


def page_theme_id(project: Any, page: Any) -> str:
    """The theme ``page`` is drawn in: its own, or the project's for one that names none."""
    return getattr(page, "theme_id", "") or project.ui.settings.drawn_theme_id()


def pages_drawing(project: Any, theme_id: str) -> list[Any]:
    """Each page of ``project`` that has the theme ``theme_id`` for its own."""
    pages = getattr(getattr(project, "ui", None), "pages", None) or ()
    return [page for page in pages if getattr(page, "theme_id", "") == theme_id]


# --- The shape ------------------------------------------------------------------


def _resolve_variable(value: Any, variables: dict[str, Any]) -> Any:
    """A ``var(name)`` reference's value, as the panel resolves one (None when
    the theme has no such variable); any other value as it is."""
    if not isinstance(value, str):
        return value
    match = re.fullmatch(r"var\(([^)]+)\)", value)
    if not match:
        return value
    return variables.get(match.group(1).strip())


_REFERENCE = re.compile(r"var\(([^)]+)\)")


def _names_variable(value: Any) -> bool:
    """Whether ``value`` is ``var(name)`` naming a theme variable, not a CSS custom property."""
    match = _REFERENCE.fullmatch(value) if isinstance(value, str) else None
    return bool(match) and not match.group(1).strip().startswith("--")


def drawn_defaults(defaults: Any, variables: Any) -> dict[str, Any]:
    """A control type's theme defaults as the panel draws them over ``variables``
    (``web/panel/modules/theme.js`` ``drawnDefaults``): a default naming a theme
    variable is that variable, the stylesheet's own for one ``variables`` leaves
    out or blank; a CSS custom property, ``var(--name)``, stays as written; a
    name that is no variable is no default."""
    drawn = {variable.name: variable.fallback for variable in VARIABLES}
    if isinstance(variables, dict):
        drawn.update({name: value for name, value in variables.items() if value not in (None, "")})
    out: dict[str, Any] = {}
    for key, value in (defaults if isinstance(defaults, dict) else {}).items():
        if not _names_variable(value):
            out[key] = value
            continue
        resolved = _resolve_variable(value, drawn)
        if resolved is not None:
            out[key] = resolved
    return out


def _variables_over(theme: dict[str, Any], settings: Any) -> dict[str, Any]:
    """``theme``'s variables with a project's settings over them, in the table's
    order; a blank setting or override leaves the theme's
    (``web/panel/modules/theme.js`` ``variablesOver``)."""
    own = theme.get("variables")
    drawn = dict(own) if isinstance(own, dict) else {}
    for entry in SETTINGS_OVER_THEME:
        value = getattr(settings, entry.setting, entry.blank)
        given = value if entry.variable is None else {entry.variable: value}
        if isinstance(given, dict):
            drawn.update({name: v for name, v in given.items() if v not in (None, "")})
    return drawn


class ElementDefaults:
    """Each control type's theme defaults as the panel draws ``project``, by
    type and by page: what it merges under a control's own style
    (``web/panel/modules/theme.js`` ``styleFor``). Empty for a project whose
    theme cannot be had, which the panel draws with none. ``project_path``
    finds the custom themes beside the project. Each theme is read once."""

    def __init__(self, project: Any, project_path: str | Path | None) -> None:
        self._project = project
        self._beside = _themes_beside(project_path) if project_path else None
        self._read: dict[str, dict[str, dict[str, Any]] | None] = {}

    def of(self, page: Any = None) -> dict[str, dict[str, Any]]:
        """On one page, or on a page in the project's theme."""
        own = self._in(page_theme_id(self._project, page))
        if own is None:
            own = self._in(self._project.ui.settings.drawn_theme_id())
        return own or {}

    def _in(self, theme_id: str) -> dict[str, dict[str, Any]] | None:
        if theme_id not in self._read:
            self._read[theme_id] = self._drawn(theme_id)
        return self._read[theme_id]

    def _drawn(self, theme_id: str) -> dict[str, dict[str, Any]] | None:
        """One theme's, None for one that cannot be had."""
        try:
            theme = find_theme(theme_id, self._beside)
        except ThemeRefused:
            theme = None
        if theme is None:
            return None
        defaults = theme.get("element_defaults")
        variables = self._variables(theme_id, theme)
        return {
            kind: drawn_defaults(values, variables)
            for kind, values in (defaults if isinstance(defaults, dict) else {}).items()
        }

    def _variables(self, theme_id: str, theme: dict[str, Any]) -> Any:
        """Its variables, with the project's settings over them when it is the project's."""
        settings = self._project.ui.settings
        return _variables_over(theme, settings) if theme_id == settings.drawn_theme_id() else theme.get("variables")


def for_older_panels(theme: dict[str, Any]) -> dict[str, Any]:
    """``theme`` as a panel from before a control default could name a variable
    reads it: each element default naming one written as the theme's own value
    for it (:func:`drawn_defaults` over the theme's variables), where such a
    panel would draw the reference as no colour. Its page defaults stay as
    written, since that panel resolves those itself."""
    out = copy.deepcopy(theme)
    defaults = out.get("element_defaults")
    if isinstance(defaults, dict):
        out["element_defaults"] = {
            kind: drawn_defaults(values, out.get("variables")) if isinstance(values, dict) else values
            for kind, values in defaults.items()
        }
    return out


def _check_page_picture(data: dict[str, Any]) -> None:
    defaults = data.get("page_defaults")
    if not isinstance(defaults, dict):
        return
    picture = _resolve_variable(defaults.get("background_image"), data["variables"])
    if picture is not None and not isinstance(picture, str):
        raise ThemeRefused(_PICTURE_NOT_TEXT)


def _check_fields(data: dict[str, Any]) -> None:
    missing = [field for field in REQUIRED_FIELDS if field not in data]
    if missing:
        raise ThemeRefused(f"Missing required fields: {', '.join(missing)}")


def _check_id(data: dict[str, Any]) -> None:
    theme_id = data["id"]
    if not isinstance(theme_id, str) or not ID_PATTERN.fullmatch(theme_id):
        raise ThemeRefused(_BAD_ID)


def _check_variables(data: dict[str, Any]) -> None:
    if not isinstance(data["variables"], dict):
        raise ThemeRefused(_VARIABLES_NOT_NAMED)


#: What a theme is checked for, in order: each later check reads what the
#: earlier ones made sure of.
_CHECKS = (_check_fields, _check_id, _check_variables, _check_page_picture)


def check_theme(data: Any) -> None:
    """Refuse a theme that cannot be saved or imported as it is."""
    if not isinstance(data, dict):
        raise ThemeRefused(_NOT_A_THEME)
    for check in _CHECKS:
        check(data)


# --- Light or dark ----------------------------------------------------------------

LIGHT = "light"
DARK = "dark"
MODES = (LIGHT, DARK)

#: A page background brighter than this is a light theme.
_LIGHT_ABOVE = 0.5
#: An id that reads as light when its background cannot be: one with "light"
#: in it, or one of these.
_LIGHT_IDS = frozenset({"minimal"})

_HEX = re.compile(r"#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})")
_FUNCTION = re.compile(r"rgba?\(([^)]+)\)")
# The leading number JavaScript's parseFloat reads from a channel, 0-9 alone.
_LEADING_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?", re.ASCII)


def _leading_number(text: str) -> float | None:
    match = _LEADING_NUMBER.match(text)
    return float(match.group(0)) if match else None


def _channel(text: str) -> int | None:
    """One channel, 0-255, from a number or a percentage; None when it is not a number."""
    number = _leading_number(text)
    if number is None:
        return None
    if text.endswith("%"):
        number = number / 100 * 255
    return math.floor(max(0.0, min(255.0, number)) + 0.5)


def _hex_channels(digits: str) -> tuple[int, int, int]:
    wide = len(digits) > 4
    pairs = [digits[i * 2:i * 2 + 2] if wide else digits[i] * 2 for i in range(3)]
    r, g, b = (int(pair, 16) for pair in pairs)
    return r, g, b


def _function_channels(inside: str) -> tuple[int, int, int] | None:
    parts = [part for part in re.split(r"[,/\s]+", inside) if part]
    if len(parts) < 3:
        return None
    channels = [_channel(part) for part in parts[:3]]
    if None in channels:
        return None
    r, g, b = channels
    return r, g, b


def rgb_channels(colour: Any) -> tuple[int, int, int] | None:
    """Red, green and blue (0-255) of a hex or ``rgb()``/``rgba()`` colour, or None."""
    if not isinstance(colour, str):
        return None
    text = colour.strip().lower()
    hex_match = _HEX.fullmatch(text)
    if hex_match:
        return _hex_channels(hex_match.group(1))
    function = _FUNCTION.fullmatch(text)
    return _function_channels(function.group(1)) if function else None


def relative_luminance(rgb: tuple[int, int, int]) -> float:
    """WCAG relative luminance of red, green and blue (0-255)."""
    def linear(channel: int) -> float:
        s = channel / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _reads_light(theme_id: str) -> bool:
    return "light" in theme_id or theme_id in _LIGHT_IDS


def _mode_by_id(theme_id: Any) -> str:
    if not isinstance(theme_id, str):
        return DARK
    return LIGHT if _reads_light(theme_id) else DARK


def theme_mode(theme: dict[str, Any]) -> str:
    """``light`` or ``dark``: the treatment a project records beside this theme."""
    variables = theme.get("variables")
    background = variables.get("panel_bg") if isinstance(variables, dict) else None
    rgb = rgb_channels(background)
    if rgb is None:
        return _mode_by_id(theme.get("id"))
    return LIGHT if relative_luminance(rgb) > _LIGHT_ABOVE else DARK


# --- The table the panel and the Builder read -------------------------------------


def light_fallback() -> dict[str, Any]:
    """The variables a panel draws for a light project whose theme cannot be
    had: the light built-in's own, which a light project with no theme id
    draws. A dark project draws the stylesheet's, each variable's ``fallback``."""
    # The project schema names the light built-in; imported here, not at the
    # top, so the theme rule does not load the project schema for its routes.
    from openavc.core.project_loader import UISettings

    _, by_mode = UISettings.BLANK_FROM["theme_id"]
    own = find_theme(by_mode[LIGHT], None)["variables"]
    return {variable.name: own[variable.name] for variable in VARIABLES if variable.name in own}


def theme_values() -> dict[str, Any]:
    """The variables, the light look and the settings over a theme, as the generated files carry them."""
    return {
        "variables": [asdict(variable) for variable in VARIABLES],
        "light_fallback": light_fallback(),
        "settings_over_theme": [asdict(setting) for setting in SETTINGS_OVER_THEME],
    }
