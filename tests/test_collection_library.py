"""The collections kept on this system: named, replaced, renamed, and never lost to a bad one."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from openavc.core.collection_file import CollectionUnusable, open_one
from openavc.core.collection_library import Library
from openavc.core.collection_shelf import KEEP_BOTH, REPLACE, NameTaken, NoSuchCollection
from tests.collection_helpers import control, page, project, saved


def _piece(name: str = "Volume", label: str = "Up"):
    piece = saved(project(page("main", {**control("up"), "label": label})), "up").collection
    return piece.model_copy(update={"name": name})


@pytest.fixture
def library(tmp_path):
    return Library(tmp_path)


def _names(library) -> list[str]:
    return [kept.collection.name for kept in library.all()[0]]


def test_what_is_kept_is_there_for_the_next_run(library, tmp_path):
    kept = library.keep(_piece())
    again = Library(tmp_path).get(kept.collection.id)
    assert again.collection == kept.collection and again.version == kept.version
    assert open_one(library.file(kept.collection.id)).name == "Volume"


def test_they_are_listed_by_name(library):
    for name in ("b", "C", "a"):
        library.keep(_piece(name))
    assert _names(library) == ["a", "b", "C"]


def test_a_name_that_is_taken_says_which_has_it_and_changes_nothing(library):
    first = library.keep(_piece())
    with pytest.raises(NameTaken) as taken:
        library.keep(_piece("volume", "Other"))
    assert taken.value.id == first.collection.id and "Volume" in str(taken.value)
    assert library.get(first.collection.id).version == first.version


def test_replacing_keeps_its_id_and_both_takes_the_next_free_name(library):
    first = library.keep(_piece())
    replaced = library.keep(_piece(label="Louder"), REPLACE)
    assert replaced.collection.id == first.collection.id and replaced.version != first.version
    library.keep(_piece(), KEEP_BOTH)
    library.keep(_piece(), KEEP_BOTH)
    assert _names(library) == ["Volume", "Volume 2", "Volume 3"]


def test_the_longest_name_still_gets_a_second(library):
    library.keep(_piece("n" * 100))
    assert library.keep(_piece("n" * 100), KEEP_BOTH).collection.name == "n" * 98 + " 2"


def test_renaming_keeps_the_rest_and_refuses_a_name_in_use(library):
    first, second = library.keep(_piece("One")), library.keep(_piece("Two"))
    renamed = library.describe(first.collection.id, "ONE", "For the lobby")
    assert (renamed.collection.name, renamed.collection.description) == ("ONE", "For the lobby")
    assert renamed.collection.controls == first.collection.controls
    assert library.describe(first.collection.id, "Three").collection.description == "For the lobby"
    with pytest.raises(NameTaken):
        library.describe(second.collection.id, "three")


def test_one_that_cannot_be_read_is_listed_with_why_and_stops_no_other(library):
    kept = library.keep(_piece())
    broken = library.folder / f"{'0' * 32}.json"
    broken.write_text("{", encoding="utf-8")
    held, unusable = library.all()
    assert [k.collection.id for k in held] == [kept.collection.id]
    assert [(entry.id, entry.name) for entry in unusable] == [("0" * 32, "")] and "damaged" in unusable[0].why
    with pytest.raises(CollectionUnusable):
        library.get("0" * 32)
    library.remove("0" * 32)
    assert library.all()[1] == []


def test_one_from_elsewhere_is_marked_until_its_scripts_are_read(library, tmp_path):
    kept = library.keep(_piece(), unread=True)
    id_ = kept.collection.id
    assert kept.unread and library.describe(id_, "Other").unread and Library(tmp_path).get(id_).unread
    library.read(id_)
    assert not library.get(id_).unread
    library.keep(_piece("Other"), REPLACE, unread=True)
    assert library.get(id_).unread
    assert not library.keep(_piece("Other"), REPLACE).unread


@pytest.mark.parametrize("id_", ["", "nope", "../project", "f" * 32])
def test_an_id_that_is_no_collection(library, id_):
    with pytest.raises(NoSuchCollection):
        library.get(id_)


def test_a_file_put_in_the_folder_by_hand_is_seen_and_other_files_are_not(library):
    kept = library.keep(_piece())
    (library.folder / f"{'a' * 32}.json").write_bytes(library.file(kept.collection.id))
    (library.folder / "notes.json").write_text("mine", encoding="utf-8")
    held, unusable = library.all()
    assert {k.collection.id for k in held} == {kept.collection.id, "a" * 32} and unusable == []


def test_kept_at_the_same_moment_only_one_gets_the_name(library):
    def keep(_n) -> bool:
        try:
            library.keep(_piece())
        except NameTaken:
            return False
        return True

    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(keep, range(8))).count(True) == 1
    assert _names(library) == ["Volume"]
