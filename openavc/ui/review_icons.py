"""THE page-review check for an icon name the panel draws nothing for.

The panel draws a control's icon by its name from its sprite
(``web/panel/icons.svg``), draws an old Lucide name as the sprite id it has
now, and draws an uploaded picture (``assets://``) as it is
(``web/panel/modules/words.js``). A name in neither list draws nothing, while
the UI Builder may still preview it: Lucide's React icons answer to more names
than the sprite has. ``PANEL_ICON_NAMES`` is every name the panel draws, written
by the Builder's ``scripts/build-icons.mjs`` beside the sprite.

The warning names the closest icon the panel has (``closest_icon``) when one is
close enough to be what was meant. The rule is written out here, not taken from
``difflib`` as ``drivers/declared_names.closest_name`` is, because the Builder
says the same sentence without ``difflib``, and likeness by letters alone reads
``display`` as ``play`` and ``people`` as ``droplet``.

What is read is what ``drawIcon`` draws: the style's icon over the control's
own, and each state's icon in a ``show.look``, in either of the look's forms. A
value that is not text names no icon (``namesIcon``), so it is not a name to
warn about. ``page_review.icon_findings`` lists this check and hands it what a
type draws: whether its own icon, and each state's icon as the look table
(``page_review.look_carried``) reads it, so this module never reads a look's
shape itself. A type that draws neither is warned by the property and look
checks instead.

Mirrored by the Builder's ``reviewIcons.ts``, message for message
(``tests/test_ui_review_parity.py``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from os.path import commonprefix
from typing import Any

from openavc.ui.panel_icon_names import PANEL_ICON_NAMES, SPRITE_ICON_NAMES
from openavc.ui.review_finding import Finding

UPLOADED_ICON = "assets://"

KIND = "unknown_icon"

_REMEDY = "Use one the icon picker offers (the panel's icons are Lucide's)."

#: Words that say where or which way, in many icons' names: sharing only one of
#: these is not being alike.
_PLACE_WORDS = frozenset({"on", "off", "in", "out", "up", "down", "left", "right"})

#: The shortest name read as another with one letter wrong: in a shorter one,
#: one letter is most of the word.
_SLIP_LENGTH = 4


def draws_nothing(icon: Any) -> bool:
    """Whether the panel draws nothing for an icon written as ``icon``: text that
    names neither a sprite icon nor an old name for one, nor an uploaded picture."""
    return (
        isinstance(icon, str)
        and icon != ""
        and not icon.startswith(UPLOADED_ICON)
        and icon not in PANEL_ICON_NAMES
    )


def _as_the_panel_spells(name: str) -> str:
    """``VolumeX``, ``Volume X`` and ``volume_x`` as ``volume-x``."""
    split = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", name)
    return re.sub(r"[^a-z0-9]+", "-", split.lower()).strip("-")


def _one_slip_apart(name: str, other: str) -> bool:
    """One letter added, dropped or changed, or two side by side swapped, past a
    first letter they share."""
    at = len(commonprefix([name, other]))
    mine, its = name[at:], other[at:]
    swapped = mine[1:2] + mine[:1] + mine[2:]
    slips = (mine[1:] == its, mine == its[1:], mine[1:] == its[1:], swapped == its)
    return at > 0 and any(slips)


def _likeness(words: Sequence[str], candidate: str) -> tuple[int, int, int, int, str]:
    """Smallest for the icon most like ``words``: the most words shared over
    words of its own, then the one starting as they do, then the shortest."""
    its = candidate.split("-")
    shared = sum(word in words for word in its)
    return (len(its) - 2 * shared, its[0] != words[0], len(its), len(candidate), candidate)


def closest_icon(name: str) -> str | None:
    """The icon the panel has that ``name`` most likely meant, or None when none is close.

    Spelled the panel's way it may be one already. Else an icon the picker
    offers one slip away, and else one whose first word is a word of the name:
    a match further in reads ``close`` as ``panel-top-close``."""
    spelled = _as_the_panel_spells(name)
    if spelled in PANEL_ICON_NAMES:
        return spelled
    if len(spelled) >= _SLIP_LENGTH:
        slips = [icon for icon in SPRITE_ICON_NAMES if _one_slip_apart(spelled, icon)]
        if slips:
            return min(slips, key=lambda icon: (len(icon), icon))
    words = spelled.split("-")
    telling = {word for word in words if len(word) > 1 and word not in _PLACE_WORDS}
    alike = [icon for icon in SPRITE_ICON_NAMES if icon.split("-")[0] in telling]
    return min(alike, key=lambda icon: _likeness(words, icon), default=None)


def _set(value: Any) -> bool:
    """A value JavaScript's ``||`` would take, for a value read off JSON."""
    return value not in (None, "", False, 0)


def _drawn_icon(element: Mapping[str, Any]) -> Any:
    """The icon ``drawIcon`` draws for the control itself: the style's, else its own."""
    style = element.get("style")
    style_icon = style.get("icon") if isinstance(style, Mapping) else None
    return style_icon if _set(style_icon) else element.get("icon")


def _state_says(state: str, icon: str) -> str:
    closest = closest_icon(icon)
    return f"{state} ('{icon}'; the closest is '{closest}')" if closest else f"{state} ('{icon}')"


def unknown_icon_findings(
    element: Mapping[str, Any], *, own: bool, state_icons: Sequence[tuple[str, Any]],
) -> list[Finding]:
    """An icon name the panel draws nothing for: the control's own (``own``: its
    type draws one) and each state's (``state_icons``: the states its type draws
    an icon for, each with the icon written there)."""
    el_id = str(element.get("id", ""))
    el_type = str(element.get("type", ""))
    findings: list[Finding] = []
    icon = _drawn_icon(element) if own else None
    if draws_nothing(icon):
        closest = closest_icon(icon)
        hint = f" (the closest is '{closest}')" if closest else ""
        findings.append(Finding(
            el_id, KIND,
            f"{el_id} ({el_type}): the panel has no icon named '{icon}'{hint}, so it draws "
            f"none. {_REMEDY}",
            key=(KIND, el_id, "icon"),
        ))
    unknown = [_state_says(name, icon) for name, icon in state_icons if draws_nothing(icon)]
    if unknown:
        findings.append(Finding(
            el_id, KIND,
            f"{el_id} ({el_type}): show.look names an icon the panel does not have for "
            f"{', '.join(unknown)}, and draws none there. {_REMEDY}",
            key=(KIND, el_id, "look.icon"),
        ))
    return findings
