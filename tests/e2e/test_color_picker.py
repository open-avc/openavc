"""A Color Picker used by a person, in a real browser.

The real panel, its stylesheets and a stand-in socket that records what is sent
(the page test_slider_fader_send_rate.py builds). What these hold:

- a place on the wheel or the rectangle is the color drawn there, and that is
  the color sent, with a marker left where the finger was;
- a drag sends at its rate and the last color sent is the one shown;
- a swatch and the brightness bar send what they show, and a bar connected to
  the light's own dimmer sends that, and leaves the color alone;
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
LEVEL_KEY = "device.acme_amp.level"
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


def _dimmed(**extra) -> dict:
    """A picker whose brightness bar runs the light's own dimmer."""
    picker = _picker(show_brightness=True, **extra)
    picker["bindings"]["show"]["brightness"] = {"key": LEVEL_KEY}
    picker["bindings"]["do"]["brightness"] = [
        {"action": "device.command", "device": "acme_amp", "command": "set_level", "params": {"level": "$value"}},
    ]
    return picker


def _mount(page, element: dict, color="#FFFFFF", size=(320, 460), online=True, level=None) -> None:
    state = {CONNECTED_KEY: online, PRESENCE_KEY: "online" if online else "offline"}
    if level is not None:
        state[LEVEL_KEY] = level
    if color is not None:
        state[COLOR_KEY] = color
    page.evaluate("([el, w, h, state]) => window.__mount(el, w, h, state)", [element, *size, state])


def _report(page, value, key=COLOR_KEY) -> None:
    """The device's color, or its dimmer's level, as a state update brings it."""
    page.evaluate(
        "([key, value]) => window.__openavcPanel._takeChanges({ changes: { [key]: value } })", [key, value],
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


def _bar(page) -> dict:
    """Where the brightness bar's handle is (0 to 1) and its color, or None for no handle, and the chip's."""
    return page.evaluate("""() => {
        const handle = document.querySelector('#box .color-brightness .color-marker');
        const seen = getComputedStyle(handle);
        return {
            at: seen.visibility === 'hidden' ? null : parseFloat(handle.style.left) / 100,
            handle: seen.backgroundColor,
            chip: document.querySelector('#box .color-chip').style.backgroundColor,
            says: handle.getAttribute('aria-valuetext'),
        };
    }""")


def test_a_connected_bar_runs_the_lights_dimmer(panel_page) -> None:
    _mount(panel_page, _dimmed(), color="#FF0000", size=(320, 520), level=100)
    assert _bar(panel_page) == {"at": 1, "handle": CSS["#FF0000"], "chip": CSS["#FF0000"], "says": "100%"}
    assert _tap(panel_page, ".color-brightness-track", 0.4, 0.5) == 40
    assert [send["type"] for send in _sends(panel_page)] == ["ui.brightness"]
    # The whole control shows the light at that level: the wheel, the handle and the chip.
    assert _drawn(panel_page)["shade"] == pytest.approx(0.42, abs=0.01)
    dim = _bar(panel_page)
    assert dim["at"] == pytest.approx(0.4, abs=0.005) and dim["handle"] == dim["chip"] == "rgb(102, 0, 0)"
    # A color picked now is that color, not a dark one: the dimmer does the dimming.
    assert _near(_tap(panel_page, ".color-area", 0.999, 0.5), "#FF0000")
    assert _bar(panel_page)["at"] == pytest.approx(0.4, abs=0.005)


def test_the_dimmer_follows_the_light(panel_page) -> None:
    _mount(panel_page, _dimmed(), color="#0000FF", size=(320, 520), level=100)
    _report(panel_page, 25, LEVEL_KEY)
    assert (_bar(panel_page)["at"], _bar(panel_page)["says"]) == (0.25, "25%")
    assert _drawn(panel_page)["marker"] == "rgb(0, 0, 64)"
    _report(panel_page, None, LEVEL_KEY)
    assert _bar(panel_page)["at"] is None, "a level is claimed with none reported"
    assert _drawn(panel_page)["marker"] == CSS["#0000FF"], "the color went with the level"


@pytest.mark.parametrize("low,high,sent", [(1, 100, 51), (0, 255, 128), (0, 1, 0.5)])
def test_the_dimmer_is_sent_its_own_range(panel_page, low, high, sent) -> None:
    _mount(panel_page, _dimmed(min=low, max=high), color="#FFFFFF", size=(320, 520), level=high)
    assert _bar(panel_page)["at"] == 1
    assert _tap(panel_page, ".color-brightness-track", 0.5, 0.5) == pytest.approx(sent)


@pytest.mark.parametrize("low,high,level,said", [
    (0, 100, 40, "40%"), (1, 100, 40, "40%"), (0, 254, 127, "50%"), (0, 254, 1, "1%"), (0, 254, 0, "0%"),
    (0, 80, 80, "100%"), (0, 100, None, ""),
])
def test_the_bar_says_how_bright_the_light_is(panel_page, low, high, level, said) -> None:
    _mount(panel_page, _dimmed(min=low, max=high), color="#FF0000", size=(320, 520), level=level)
    header = panel_page.locator("#box .color-percent")
    assert header.text_content() == said
    assert (panel_page.locator("#box .color-brightness .color-marker").get_attribute("aria-valuetext") or "") == said


def test_a_bar_that_darkens_the_color_says_how_much_is_left(panel_page) -> None:
    _mount(panel_page, _picker(show_brightness=True), color="#800000", size=(320, 520))
    assert panel_page.locator("#box .color-percent").text_content() == "50%"
    _mount(panel_page, _picker(), color="#800000")
    assert panel_page.locator("#box .color-percent").count() == 0


def test_a_dimmer_with_no_reading_shows_what_was_picked(panel_page) -> None:
    picker = _dimmed()
    del picker["bindings"]["show"]["brightness"]
    _mount(panel_page, picker, color="#FF0000", size=(320, 520))
    assert _bar(panel_page)["at"] is None
    _tap(panel_page, ".color-brightness-track", 0.5, 0.5)
    assert _bar(panel_page)["at"] == pytest.approx(0.5, abs=0.005)


def test_a_dimmer_that_is_away_claims_no_level(panel_page) -> None:
    _mount(panel_page, _dimmed(), color="#FF0000", size=(320, 520), online=False, level=60)
    assert _bar(panel_page)["at"] is None
    _tap(panel_page, ".color-brightness-track", 0.5, 0.5)
    assert _bar(panel_page)["at"] is None, "a level the light never got is shown as its own"


def test_a_reading_does_not_move_the_bar_under_a_finger(panel_page) -> None:
    _mount(panel_page, _dimmed(), color="#FF0000", size=(320, 520), level=100)
    panel_page.mouse.move(*_at(panel_page, ".color-brightness-track", 0.3, 0.5))
    panel_page.mouse.down()
    _report(panel_page, 90, LEVEL_KEY)
    assert _bar(panel_page)["at"] == pytest.approx(0.3, abs=0.005)
    panel_page.mouse.up()
    _report(panel_page, 80, LEVEL_KEY)
    assert _bar(panel_page)["at"] == 0.8


def test_the_arrow_keys_move_the_dimmer(panel_page) -> None:
    _mount(panel_page, _dimmed(), color="#FF0000", size=(320, 520), level=100)
    panel_page.locator("#box .color-brightness .color-marker").focus()
    panel_page.keyboard.press("ArrowLeft")
    panel_page.clock.run_for(500)
    assert [(send["type"], send["value"]) for send in _sends(panel_page)] == [("ui.brightness", 95)]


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
