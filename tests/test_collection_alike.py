"""When two names say the same: the words, their order where it says
something, and the signs."""

import pytest

from openavc.core.collection.alike import Named, closest_first, is_same_value, said, the_same


@pytest.mark.parametrize("one, other", [
    ("recall_preset", "Preset Recall"), ("setInput", "set_input"), ("hdmi1", "HDMI-1"), ("input_01", "Input 1"),
    ("Vol +", "Vol+"), ("Größe", "GRÖSSE"), ("音量", "音量"), ("-10 dB", "(-10 db)"),
])
def test_the_words_are_what_it_says(one, other):
    assert said(one) == said(other)


@pytest.mark.parametrize("one, other", [
    ("1x2", "2x1"), ("-10 dB", "+10 dB"), ("10 dB", "-10 dB"), ("Zoom", "Zoom +"), ("Zoom +", "Zoom -"), ("PC to TV", "TV to PC"),
    ("mute_on", "mute_off"), ("音量", "入力"), ("hdmi1", "hdmi2"), ("volume", "volume_up"), ("Pan (-)", "Pan"),
])
def test_another_order_sign_or_alphabet_says_something_else(one, other):
    assert said(one) != said(other)


@pytest.mark.parametrize("one, other, same", [
    (("mute_on", "Mute"), ("mute_on", "Mute On"), True),  # the same id, and nothing in the labels to tell them apart
    (("zoom", "Zoom"), ("zoom", "Zoom +"), False),
    (("preset_1", "Preset 1"), ("preset_1", "Preset 2"), False),
    (("a1", "Recall"), ("b2", "Recall"), True),
    (("recall", ""), ("cmd_7", "Recall"), True),
    (("on", "Power On"), ("off", "Power Off"), False),
    (("", ""), ("", ""), False),
    # The same id, and each label says something the other does not.
    (("set_mute", "Set Audio Mute"), ("set_mute", "Set Picture Mute"), False),
    (("power", "Power"), ("power", "Power Draw"), True),  # one says more, so it is looked at
])
def test_a_thing_is_the_same_by_its_id_or_by_its_label(one, other, same):
    assert Named(*one).is_same(Named(*other)) is same


@pytest.mark.parametrize("one, other, same", [
    (("1", "HDMI 1"), ("1", "VGA"), False),
    (("hdmi1", ""), ("31", "HDMI 1"), True),
    (("hdmi1", "HDMI 1"), ("hdmi1", "Laptop"), False),
    (("1", ""), ("1", ""), True),
    (("1", ""), ("1", "HDMI 1"), False),
    (("on", ""), ("1", "On"), True),
    (("1", "Camera over Laptop"), ("1", "Laptop over Camera"), False),
    (("1", "Left | Right"), ("1", "Right | Left"), False),
    (("a", "Laptop Camera"), ("a", "Camera Laptop"), False),
])
def test_a_listed_value_is_the_same_by_its_label_never_by_a_code(one, other, same):
    assert is_same_value(Named(*one), Named(*other)) is same


def test_one_of_two_that_say_the_same_is_neither():
    two = [Named("recall_a", "Recall"), Named("recall_b", "Recall")]
    assert the_same(Named("recall"), two) == ""
    assert the_same(Named("recall"), two[:1]) == "recall_a"


def test_the_closest_are_listed_first():
    assert closest_first(["focus_in"], {"mute": "Mute", "focus_near": "Focus Near"}) == ["focus_near", "mute"]


def test_of_those_as_close_one_that_fits_less_comes_after_and_a_closer_one_does_not():
    others = {"a": "Mute", "b": "Volume", "c": "Main Level"}
    assert closest_first(["Level"], others, {"a", "c"}) == ["c", "b", "a"]


@pytest.mark.parametrize("one, other, surely", [
    (("power", "Power"), ("power", "Power Draw"), False), (("mute", "Mute"), ("mute", "Set Mute"), True),
    (("a1", "Recall"), ("b2", "Recall"), True), (("power", ""), ("power", "Power"), True),
])
def test_one_that_says_more_is_worth_a_look(one, other, surely):
    assert Named(*one).is_surely(Named(*other)) is surely


def test_as_close_as_each_other_they_are_in_the_order_a_person_counts():
    others = {str(n): f"Cue {n}" for n in (10, 2, 1)}
    assert closest_first(["Lights"], others) == ["1", "2", "10"]
