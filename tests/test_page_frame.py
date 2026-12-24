"""How large a page is drawn: the box the page review measures its controls in.

A regular page fills the screen; a dialog and a sidebar draw in a box of their
own; a sub-page is as large as the Sub-page Container showing it, the smallest
of them when several do. The server (``openavc/ui/page_frame.py``) and the
Builder (``pageFrame.ts``) each work it out, and one project holds both to the
same numbers: ``tests/fixtures/page_frame_cases.json``, which
``pageFrame.test.ts`` runs too. The numbers that matter are also written out
here by hand, so the corpus is not its own witness.

Every page and container here is invented. This tests a platform capability.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.core.project_loader import ProjectConfig
from openavc.ui.page_frame import PageFrames

CORPUS = json.loads(
    (Path(__file__).parent / "fixtures" / "page_frame_cases.json").read_text(encoding="utf-8")
)
PROJECT = ProjectConfig.model_validate({
    "project": {"id": "acme_room", "name": "Acme Room", "description": ""},
    "ui": CORPUS["ui"],
    "macros": CORPUS["macros"],
})
FRAMES = PageFrames(PROJECT.ui, PROJECT.macros)


def _frame(page_id: str, orientation: str = "landscape"):
    page = next(page for page in PROJECT.ui.pages if page.id == page_id)
    return FRAMES.of(page)(orientation)


def _size(page_id: str, orientation: str = "landscape") -> tuple[float, float]:
    frame = _frame(page_id, orientation)
    return frame.width_px, frame.height_px


@pytest.mark.parametrize("page_id", sorted(CORPUS["frames"]))
def test_the_corpus_is_measured_as_written(page_id) -> None:
    for orientation, written in CORPUS["frames"][page_id].items():
        frame = _frame(page_id, orientation)
        assert (frame.width_px, frame.height_px) == pytest.approx((written["width"], written["height"]))
        assert frame.said == written["said"]


def test_a_border_the_theme_gives_every_container_is_taken_off_too() -> None:
    """The panel draws a container's own style over the theme's, so a width or
    a line of its own wins (``web/panel/modules/theme.js`` ``styleFor``). Each
    number is worked out by hand: 14px (1 rem) off each side of the box."""
    themed = CORPUS["themed"]
    frames = PageFrames(PROJECT.ui, PROJECT.macros, themed["theme_defaults"]["subpage_container"])
    for page_id, written in themed["frames"].items():
        page = next(page for page in PROJECT.ui.pages if page.id == page_id)
        frame = frames.of(page)("landscape")
        assert (frame.width_px, frame.height_px) == pytest.approx((written["width"], written["height"])), page_id
        assert frame.said == written["said"]


def test_every_page_of_the_corpus_is_measured() -> None:
    assert sorted(CORPUS["frames"]) == sorted(page.id for page in PROJECT.ui.pages)


def test_a_regular_page_fills_the_screen_and_says_nothing() -> None:
    assert _size("main") == (1280, 800)
    assert _size("main", "portrait") == (800, 1280)
    assert _frame("main").said == ""


def test_a_dialog_and_a_sidebar_are_measured_in_their_own_box() -> None:
    assert _size("dlg") == (640, 480)
    assert _frame("dlg").said == " Measured at 640x480px, the box this dialog draws in."
    assert _size("side_wide") == (512, 800)
    assert _frame("side_wide").said == " Measured at 512x800px, the box this sidebar draws in."


def test_a_sub_page_is_as_large_as_the_container_showing_it() -> None:
    assert _size("sub_half") == (640, 400)
    assert _frame("sub_half").said == (
        " Measured at 640x400px, as Sub-page Container 'half' draws this sub-page "
        "(the smallest box that shows it)."
    )
    # The arrangement the panel picks for a screen turned the other way.
    assert _size("sub_half", "portrait") == (800, 320)
    # A container a macro's step switches counts as one a default opens.
    assert _size("sub_macro") == (640, 400)


def test_a_container_that_keeps_the_screen_s_shape_draws_that_shape_inside_its_box() -> None:
    # 320x800 of box, as wide as it is: 320 across, and 200 down at 16:10.
    assert _size("sub_fit") == (320, 200)
    # 640x80 of box, as tall as it is: 80 down, and 128 across.
    assert _size("sub_tall_fit") == (128, 80)
    # Turned: the screen's shape is the portrait one.
    assert _size("sub_fit", "portrait") == (200, 320)


def test_a_container_s_border_is_taken_off_its_box_and_its_padding_is_not() -> None:
    """The panel draws the sub-page inside the container's border and over its
    padding (measured in Chromium, ``tests/e2e/test_subpage_container.py``)."""
    # 640x240 of box, less a 7px border (0.5 rem) each side; 14px of padding stays.
    assert _size("sub_framed") == (626, 226)
    assert _frame("sub_framed").said.startswith(" Measured at 626x226px, as Sub-page Container 'framed'")
    # 320x240 less the border is 306x226; the screen's shape inside it is 306 across.
    assert _size("sub_framed_fit") == (306, 191.25)
    # A border drawn as no line takes no room.
    assert _size("sub_framed_none") == (320, 240)


def test_of_several_containers_the_smallest_is_measured_and_of_two_as_small_the_first_by_id() -> None:
    # The whole screen on the main page, and a quarter of a dialog.
    assert _size("sub_two") == (320, 240)
    assert "'in_dlg'" in _frame("sub_two").said
    # 256x80 and 128x160 cover the same area.
    assert _size("sub_tie") == (128, 160)
    assert "'tie_a'" in _frame("sub_tie").said


def test_a_container_on_a_sub_page_is_a_share_of_that_sub_page_as_drawn() -> None:
    assert _size("sub_nested") == (320, 200)
    assert _size("sub_nested", "portrait") == (400, 160)


def test_a_master_element_s_container_is_a_share_of_the_screen() -> None:
    assert _size("sub_master") == (320, 200)
    assert _size("sub_master", "portrait") == (800, 128)


@pytest.mark.parametrize("page_id", [
    "sub_unshown", "sub_hidden", "sub_no_box", "sub_zero", "sub_master_hidden", "sub_self",
])
def test_a_sub_page_nothing_draws_is_measured_against_the_screen(page_id) -> None:
    """No container names it, or the only one is hidden in the arrangement, has
    no box there, has no size, is a hidden master element, or sits on the
    sub-page itself, where the panel draws nothing."""
    assert _size(page_id) == (1280, 800)
    assert _frame(page_id).said == ""


def test_a_container_hidden_one_way_round_still_counts_the_other() -> None:
    assert _size("sub_hidden", "portrait") == (400, 320)


def test_two_sub_pages_that_show_each_other_are_each_measured_once() -> None:
    """Each is measured in the other's container, with the other taken at the
    size of the screen: the walk outward stops where it would come round."""
    assert _size("loop_a") == (640, 400)
    assert _size("loop_b") == (640, 400)
