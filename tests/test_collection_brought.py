"""A driver's collections when the driver comes in again: what a person changed
here stays, the rest follows the driver, and nothing is lost without a word."""

import pytest

from openavc.core.collection_brought import as_it_came, bring, changed_since, put_back, put_one_back
from openavc.core.collection_file import MAX_COLLECTIONS, open_file, write_file
from openavc.drivers.collections_beside import file_beside, library_copy
from tests.collection_helpers import control, device, page, press, project, saved, send


def _one(name, label="Go", id_=""):
    room = project(page("main", {**control("go", bindings=press(send("display", "power_on"))), "label": label}),
                   devices=(device("display", "acme_display"),))
    return saved(room, "go").collection.model_copy(update={"name": name, "id": id_ or name.encode().hex().ljust(32, "0")})


A, B, C = _one("A"), _one("B"), _one("C")


def _other(collection, label="Changed"):
    return _one(collection.name, label, collection.id)


@pytest.fixture(params=[".avcdriver", ".py"])
def main(tmp_path, request):
    path = tmp_path / f"acme_display{request.param}"
    path.write_text("")
    return path


def _here(main):
    path = file_beside(main)
    held = open_file(path.read_bytes()).collections if path.is_file() else []
    return {one.name: one.controls.elements[0].label for one in held}


def _mine(main, *collections):
    file_beside(main).write_bytes(write_file(list(collections)))


def _library(main, *collections, **how):
    return bring(main, write_file(list(collections)) if collections else None, from_library=True, **how)


def _import(main, *collections, **how):
    return bring(main, write_file(list(collections)) if collections else None, from_library=False, **how)


def test_the_first_time_they_come_as_they_are(main):
    theirs = write_file([B, A])
    assert bring(main, theirs, from_library=True) == ((), "", ("B", "A"))
    assert file_beside(main).read_bytes() == as_it_came(main) == theirs


def test_an_update_changes_adds_and_drops_what_nobody_changed_here(main):
    _library(main, A, B)
    assert _library(main, _other(A), C) == ((), "", ("A", "C"))
    assert _here(main) == {"A": "Changed", "C": "Go"}
    assert _library(main) == ((), "", ())
    assert not file_beside(main).exists()


def test_what_was_changed_added_or_removed_here_stays_and_only_a_real_choice_is_said(main):
    mine = _one("Mine")
    _library(main, A, B, C)
    _mine(main, _other(A, "My A"), C, mine)
    assert _library(main, _other(A, "New A"), _other(B, "New B"), _other(C, "New C")).stayed == ("A",)
    assert _here(main) == {"A": "My A", "C": "New C", "Mine": "Go"}


def test_what_stayed_is_said_of_a_file_somebody_brought_though_nothing_in_it_is_new(main):
    _import(main, A, B)
    _mine(main, _other(A, "My A"), B)
    assert _import(main, A, B) == (("A",), "", ())
    assert _library(main, A, B).stayed == ()


def test_one_changed_here_that_the_library_dropped_stays(main):
    _library(main, A, B)
    _mine(main, _other(A, "My A"), B)
    assert _library(main, B).stayed == ()
    assert _here(main) == {"A": "My A", "B": "Go"}


def test_putting_them_back_takes_what_came_and_keeps_what_was_added(main):
    _library(main, A, B)
    _mine(main, _other(A, "My A"), _one("Mine"))
    _library(main, _other(A, "New A"), B)
    assert changed_since(main) == {A.id: "A", B.id: "B"}
    assert put_back(main) == ((), "", ("A", "B"))
    assert _here(main) == {"A": "New A", "B": "Go", "Mine": "Go"} and changed_since(main) == {}


@pytest.mark.parametrize("bring_in", [_library, _import])
def test_one_is_put_back_alone_and_has_its_own_name_again(main, bring_in):
    bring_in(main, A, B, C)
    renamed = _other(A, "My A").model_copy(update={"name": "Mine"})
    _mine(main, renamed, _one("a", id_="1" * 32), _other(B, "My B"))
    assert put_one_back(main, A.id).new == ("A",)
    assert _here(main) == {"A": "Go", "a 2": "Go", "B": "My B"} and changed_since(main) == {B.id: "B", C.id: "C"}
    put_one_back(main, C.id)
    assert _here(main)["C"] == "Go"
    with pytest.raises(KeyError):
        put_one_back(main, "1" * 32)


def test_what_the_driver_is_called_is_no_change(main):
    _library(main, A)
    called = {"driver": "my_copy", "driver_name": "My Copy", "category": "other"}
    _mine(main, A.model_copy(update={"devices": {id_: role.model_copy(update=called) for id_, role in A.devices.items()}}))
    _library(main, _other(A))
    assert _here(main) == {"A": "Changed"}


def test_a_file_from_somebody_never_drops_one_and_one_without_any_changes_nothing(main):
    _library(main, A, B)
    assert _import(main) == ((), "", ())
    assert _here(main) == {"A": "Go", "B": "Go"}
    _import(main, _other(A))
    assert _here(main) == {"A": "Changed", "B": "Go"}


def test_a_second_file_from_somebody_replaces_what_nobody_changed_here(main):
    _import(main, A, B)
    _import(main, _other(A), B)
    assert _here(main) == {"A": "Changed", "B": "Go"} and not library_copy(main).exists()


def test_the_library_does_not_drop_what_somebodys_file_had(main):
    _import(main, A, B)
    _library(main, _other(A))
    assert _here(main) == {"A": "Changed", "B": "Go"}


def test_two_with_one_name_are_told_apart_and_what_came_keeps_its_own(main):
    _mine(main, _one("Volume", id_="1" * 32))
    _library(main, _one("volume", id_="2" * 32))
    assert set(_here(main)) == {"volume", "Volume 2"}


@pytest.mark.parametrize("damaged", [b"{", write_file([A]).replace(b'"0.19.0"', b'"9.0.0"')], ids=["damaged", "newer"])
def test_what_cannot_be_used_leaves_the_ones_here_and_says_why(main, damaged):
    _library(main, A)
    assert "were left out" in bring(main, damaged, from_library=True).problem
    assert _here(main) == {"A": "Go"} and as_it_came(main) == write_file([A])


def test_what_cannot_be_used_is_still_put_beside_a_driver_that_has_none(main):
    """A newer release can use it, so it is listed with why and is there after an update."""
    newer = write_file([A]).replace(b'"0.19.0"', b'"9.0.0"')
    assert bring(main, newer, from_library=True) == ((), "", ())
    assert file_beside(main).read_bytes() == newer


def test_a_damaged_file_here_is_left_and_putting_them_back_mends_it(main):
    _library(main, A)
    file_beside(main).write_bytes(b"{")
    assert "cannot be used" in _library(main, _other(A)).problem
    assert file_beside(main).read_bytes() == b"{"
    assert put_back(main).problem == ""
    assert _here(main) == {"A": "Changed"}


def test_too_many_together_leaves_the_ones_here(main):
    ours = [_one(f"Mine {n}") for n in range(MAX_COLLECTIONS)]
    _mine(main, *ours)
    assert "up to" in _library(main, A).problem
    assert len(_here(main)) == MAX_COLLECTIONS


def test_one_that_cannot_be_written_is_said_and_stops_nothing(main, monkeypatch):
    def full(*_args, **_how):
        raise OSError("disk full")

    monkeypatch.setattr("openavc.core.collection_brought.atomic_write_bytes", full)
    assert "could not be saved" in _library(main, A).problem
