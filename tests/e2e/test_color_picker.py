"""A Color Picker used by a person, in a real browser.

The real panel, its stylesheets and a stand-in socket that records what is sent
(the page test_slider_fader_send_rate.py builds). What these hold:

- a place on the wheel or the rectangle is the color drawn there, and that is
  the color sent, with a marker left where the finger was;
- a drag sends at its rate and the last color sent is the one shown;
- a swatch and the brightness bar send what they show;
- the color a device reports is the one drawn, never under a finger, and a
  device that is away or a command that is refused leaves no color it does not
  have.
"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")

from tests.e2e.test_slider_fader_send_rate import (  # noqa: E402
    CONNECTED_KEY,
    FRAME_MS,
    PRESENCE_KEY,
    REF_H,
    REF_W,
    _open,
    _sends,
)

COLOR_KEY = "device.acme_amp.color"
#: What the browser says a computed color is, for the codes used here.
CSS = {"#FF0000": "rgb(255, 0, 0)", "#0000FF": "rgb(0, 0, 255)", "#00FF00": "rgb(0, 255, 0)"}


@pytest.fixture
def panel_page(browser):
    context = browser.new_context(viewport={"width": REF_W, "height": REF_H})
    page = _open(context)
    # The harness notes what the control showed at each send; here that is the chip.
    page.evaluate("() => { window.__shown = () => document.querySelector('#box .color-chip').style.backgroundColor; }")
    yield page
    context.close()


def _picker(**extra) -> dict:
    return {
        "id": "ctl", "type": "color_picker", "label": "Color",
        "bindings": {"show": {"value": {"key": COLOR_KEY}}, "do": {"change": [
            {"action": "device.command", "device": "acme_amp", "command": "set_color", "params": {"color": "$value"}},
        ]}},
        **extra,
    }


def _mount(page, element: dict, color="#FFFFFF", size=(320, 460), online=True) -> None:
    state = {CONNECTED_KEY: online, PRESENCE_KEY: "online" if online else "offline"}
    if color is not None:
        state[COLOR_KEY] = color
    page.evaluate("([el, w, h, state]) => window.__mount(el, w, h, state)", [element, *size, state])


def _report(page, color) -> None:
    """The device's color, as a state update brings it."""
    page.evaluate(
        "([key, value]) => window.__openavcPanel._takeChanges({ changes: { [key]: value } })", [COLOR_KEY, color],
    )
    page.clock.run_for(2 * FRAME_MS)


def _at(page, selector: str, x: float, y: float) -> tuple[float, float]:
    box = page.locator(f"#box {selector}").bounding_box()
    return box["x"] + box["width"] * x, box["y"] + box["height"] * y


def _tap(page, selector: str, x: float, y: float) -> str:
    """Tap a place on a part, given in shares of it; the code that was sent."""
    before = len(_sends(page))
    page.mouse.move(*_at(page, selector, x, y))
    page.mouse.down()
    page.mouse.up()
    sent = [send["value"] for send in _sends(page)[before:]]
    assert len(sent) == 1, f"one tap sent {sent}"
    page.clock.run_for(500)
    assert len(_sends(page)) == before + 1, "the tap was sent again later"
    return sent[0]


def _drawn(page) -> dict:
    return page.evaluate("""() => {
      const q = (s) => document.querySelector('#box ' + s);
      const marker = q('.color-area .color-marker');
      const control = q('.panel-color-picker');
      return {
        chip: q('.color-chip').style.backgroundColor, words: q('.color-chip').textContent,
        marker: marker && getComputedStyle(marker).visibility === 'visible' ? getComputedStyle(marker).backgroundColor : null,
        lit: Array.from(document.querySelectorAll('#box .color-swatch.lit'), (s) => s.style.backgroundColor),
        away: control.classList.contains('device-offline'),
        shade: q('.color-area-shade') ? Number(q('.color-area-shade').style.opacity) : null,
      };
    }""")


@pytest.mark.parametrize("place,code", [
    ((0.999, 0.5), "#FF0000"), ((0.5, 0.5), "#FFFFFF"), ((0.001, 0.5), "#00FFFF"),
    ((0.5 + 0.25, 0.5), "#FF8080"),
])
def test_a_place_on_the_wheel_is_its_color(panel_page, place, code) -> None:
    _mount(panel_page, _picker(), color="#123456")
    assert _near(_tap(panel_page, ".color-area", *place), code)


@pytest.mark.parametrize("place,code", [
    ((0.001, 0.5), "#FF8080"), ((1 / 3, 0.001), "#00FF00"), ((2 / 3, 0.5), "#8080FF"), ((0.4, 0.999), "#FFFFFF"),
])
def test_a_place_on_the_rectangle_is_its_color(panel_page, place, code) -> None:
    _mount(panel_page, _picker(picker_shape="rectangle"), color="#123456")
    assert _near(_tap(panel_page, ".color-area", *place), code)


def _near(sent: str, code: str, within: int = 4) -> bool:
    """A tap lands on a whole pixel, which is a few steps of a channel."""
    channels = [(int(sent[i:i + 2], 16), int(code[i:i + 2], 16)) for i in (1, 3, 5)]
    assert all(abs(a - b) <= within for a, b in channels), f"{sent} is not {code}"
    return True


@pytest.mark.parametrize("shape", ["wheel", "rectangle"])
def test_the_marker_stays_where_the_finger_was(panel_page, shape: str) -> None:
    _mount(panel_page, _picker(picker_shape=shape))
    for place in ((0.3, 0.35), (0.7, 0.6), (0.45, 0.8)):
        _tap(panel_page, ".color-area", *place)
        # The marker grows under a finger and settles back.
        panel_page.wait_for_function(
            "() => getComputedStyle(document.querySelector('#box .color-marker')).transform === 'none'")
        box = panel_page.locator("#box .color-area .color-marker").bounding_box()
        x, y = _at(panel_page, ".color-area", *place)
        assert box["x"] + box["width"] / 2 == pytest.approx(x, abs=2)
        assert box["y"] + box["height"] / 2 == pytest.approx(y, abs=2)


def test_a_drag_sends_at_its_rate_and_ends_on_the_color_shown(panel_page) -> None:
    _mount(panel_page, _picker())
    panel_page.mouse.move(*_at(panel_page, ".color-area", 0.9, 0.5))
    panel_page.mouse.down()
    for i in range(1, 41):
        panel_page.clock.run_for(FRAME_MS)
        # Off the wheel at the end: a finger past the rim is still on the color at the rim.
        panel_page.mouse.move(*_at(panel_page, ".color-area", 0.9, 0.5 + i / 50))
    sends = _sends(panel_page)
    gaps = [b["t"] - a["t"] for a, b in zip(sends, sends[1:])]
    assert 5 <= len(sends) <= 8, f"40 frames at one send per 100 ms sent {len(sends)}"
    assert min(gaps) >= 100
    panel_page.mouse.up()
    panel_page.clock.run_for(500)
    last = _sends(panel_page)[-1]["value"]
    assert panel_page.evaluate("(code) => { const p = document.createElement('p'); p.style.color = code; return p.style.color; }", last) \
        == _drawn(panel_page)["chip"]


def test_on_release_only_sends_one_color(panel_page) -> None:
    _mount(panel_page, _picker(send_on_release=True))
    panel_page.mouse.move(*_at(panel_page, ".color-area", 0.9, 0.5))
    panel_page.mouse.down()
    for i in range(10):
        panel_page.clock.run_for(FRAME_MS)
        panel_page.mouse.move(*_at(panel_page, ".color-area", 0.9 - i / 20, 0.5))
    assert _sends(panel_page) == []
    panel_page.mouse.up()
    panel_page.clock.run_for(500)
    assert len(_sends(panel_page)) == 1


def test_a_swatch_sends_its_own_color_and_is_ringed(panel_page) -> None:
    _mount(panel_page, _picker(swatches=["#ff0000", "#102030", "blue-ish"]))
    assert panel_page.locator("#box .color-swatch").nth(2).is_disabled(), "a swatch that names no color can be tapped"
    panel_page.locator("#box .color-swatch").nth(1).click()
    panel_page.clock.run_for(500)
    assert [send["value"] for send in _sends(panel_page)] == ["#102030"]
    assert _drawn(panel_page)["lit"] == ["rgb(16, 32, 48)"]


def test_brightness_keeps_the_color_and_dims_the_wheel(panel_page) -> None:
    _mount(panel_page, _picker(show_brightness=True), color="#FF0000", size=(320, 520))
    assert _drawn(panel_page)["shade"] == 0
    assert _near(_tap(panel_page, ".color-brightness-track", 0.5, 0.5), "#800000")
    assert 0.3 < _drawn(panel_page)["shade"] < 0.4
    # Down to nothing and back up: the hue is still red.
    assert _tap(panel_page, ".color-brightness-track", 0.0001, 0.5) == "#000000"
    assert _drawn(panel_page)["shade"] == pytest.approx(0.7, abs=0.01)
    assert _near(_tap(panel_page, ".color-brightness-track", 0.999, 0.5), "#FF0000")


def test_a_color_chosen_with_the_brightness_at_nothing_is_seen(panel_page) -> None:
    _mount(panel_page, _picker(show_brightness=True), color="#000000", size=(320, 520))
    assert _near(_tap(panel_page, ".color-area", 0.999, 0.5), "#FF0000")


def test_the_color_a_device_reports_is_drawn(panel_page) -> None:
    _mount(panel_page, _picker(), color="#0000FF")
    assert _drawn(panel_page) == {
        "chip": CSS["#0000FF"], "words": "", "marker": CSS["#0000FF"], "lit": [CSS["#0000FF"]], "away": False, "shade": 0,
    }
    _report(panel_page, "00ff00")
    assert _drawn(panel_page)["marker"] == CSS["#00FF00"]
    _report(panel_page, "255, 0, 0")
    assert _drawn(panel_page)["marker"] == CSS["#FF0000"]


def test_a_reading_does_not_move_the_color_under_a_finger(panel_page) -> None:
    _mount(panel_page, _picker(), color="#FFFFFF")
    panel_page.mouse.move(*_at(panel_page, ".color-area", 0.999, 0.5))
    panel_page.mouse.down()
    held = _drawn(panel_page)["marker"]
    _report(panel_page, "#0000FF")
    assert _drawn(panel_page)["marker"] == held
    panel_page.mouse.up()
    _report(panel_page, "#00FF00")
    assert _drawn(panel_page)["marker"] == CSS["#00FF00"]


@pytest.mark.parametrize("color,online", [(None, True), ("not a color", True), ("#FF0000", False)])
def test_no_color_is_claimed_without_one(panel_page, color, online) -> None:
    _mount(panel_page, _picker(), color=color, online=online)
    drawn = _drawn(panel_page)
    assert (drawn["words"], drawn["marker"], drawn["lit"], drawn["chip"]) == ("--", None, [], "")
    assert drawn["away"] is not online


def test_a_refused_color_goes_back_to_the_lights_own(panel_page) -> None:
    _mount(panel_page, _picker(), color="#0000FF")
    panel_page.locator("#box .color-swatch").first.click()
    assert _drawn(panel_page)["marker"] == CSS["#FF0000"]
    panel_page.evaluate("() => window.__openavcPanel._redrawElement('ctl')")
    assert _drawn(panel_page)["marker"] == CSS["#0000FF"]


def test_the_arrow_keys_change_the_color(panel_page) -> None:
    _mount(panel_page, _picker(show_brightness=True), color="#FF0000", size=(320, 520))
    panel_page.locator("#box .color-area .color-marker").focus()
    panel_page.keyboard.press("ArrowRight")
    panel_page.clock.run_for(500)
    panel_page.locator("#box .color-brightness .color-marker").focus()
    panel_page.keyboard.press("ArrowLeft")
    panel_page.clock.run_for(500)
    assert [send["value"] for send in _sends(panel_page)] == ["#FF1500", "#F21400"]
