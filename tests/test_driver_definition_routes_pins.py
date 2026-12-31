"""What the driver-definition routes, the installed listing and the help route
do today, held exactly.

The definition routes (list, get, create, replace, patch, delete, reload) are
the Driver Builder's doors. Each save refuses in a fixed order (the first
refusal that applies wins, and nothing is written), then saves, removes the
other copies of the id, registers the class, reconnects the devices on the
driver and tells every Programmer, in that order. These pins record each door's
refusals, its side effects in order with the ids they carry, and the answer,
so the routes can be restructured without any of it moving.

The installed listing reads the driver folder as it is today, including what
it does with a file that is not UTF-8 (it raises).
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi import HTTPException

import openavc.drivers.driver_loader as driver_loader
import openavc.system_config as system_config
from openavc.api.models import DriverDefinitionRequest
from openavc.api.routes import driver_definitions as ROUTES
from openavc.api.routes import drivers as INSTALL_ROUTES
from openavc.drivers import driver_change, refused_files
from tests.helpers import save_driver_definition

WIDGET = {"id": "acme_widget", "name": "Acme Widget", "transport": "tcp",
          "commands": {"power_on": {"send": "PWR ON\\r"}}}
GADGET = {"id": "acme_gadget", "name": "Acme Gadget", "transport": "tcp",
          "commands": {"power_on": {"send": "GPWR 1\\r"}}}
TOO_NEW = "99.0.0"


class Env(SimpleNamespace):
    def files(self) -> list[str]:
        """The files in the driver folder (the staging folder a save writes
        beside them while it runs aside)."""
        return sorted(p.name for p in self.repo.iterdir() if p.is_file())


@pytest.fixture()
def env(tmp_path: Path, monkeypatch) -> Env:
    builtin = tmp_path / "definitions"
    repo = tmp_path / "driver_repo"
    builtin.mkdir()
    # Each test's own record of the files that did not load: a reload of a
    # broken acme_widget would otherwise say "did not load" to later tests.
    monkeypatch.setattr(refused_files, "_refused", {})
    monkeypatch.setattr(refused_files, "_noticed", {})
    repo.mkdir()
    e = Env(builtin=builtin, repo=repo, events=[], restored=False, register_error=None)

    monkeypatch.setattr(ROUTES, "_get_driver_dirs", lambda: (builtin, repo))
    monkeypatch.setattr(system_config, "DRIVER_DEFINITIONS_DIR", builtin)

    def _register(cls):
        e.events.append(("register", cls.DRIVER_INFO["id"], tuple(e.files())))
        if e.register_error is not None:
            raise e.register_error

    async def _reload_driver(driver_id: str) -> list[str]:
        e.events.append(("reload", driver_id))
        return [f"{driver_id}-dev"]

    async def _retry() -> list[str]:
        e.events.append(("retry",))
        return []

    async def _simulation(driver_ids) -> bool:
        e.events.append(("simulation", tuple(driver_ids)))
        return False

    async def _refresh() -> None:
        e.events.append(("refresh",))

    async def _announce(driver_id: str | None = None) -> None:
        e.events.append(("announce", driver_id))

    def _restore(driver_id, dirs):
        e.events.append(("restore", driver_id, tuple(Path(d) for d in dirs)))
        return e.restored

    e.engine = SimpleNamespace(
        devices=SimpleNamespace(
            reload_driver=_reload_driver,
            retry_all_orphans=_retry,
            get_devices_using_driver=lambda driver_id: [],
            status_of=lambda device_id: "running",
            request_bringup=None,
        ),
        simulation=SimpleNamespace(drivers_changed=_simulation),
    )
    monkeypatch.setattr(ROUTES, "register_driver", _register)
    monkeypatch.setattr(driver_change, "register_driver", _register)
    monkeypatch.setattr(driver_change, "_running_engine", lambda: e.engine)
    monkeypatch.setattr(driver_change, "announce", _announce)
    monkeypatch.setattr("openavc.api.discovery.refresh_all_device_matches", _refresh)
    monkeypatch.setattr(driver_loader, "restore_driver_registration", _restore)
    return e


def _followed(*driver_ids: str) -> list:
    """What follows every Builder door's change (``driver_change.changed``):
    the simulation told, the devices on each id built again, the waiting
    devices brought up, Discovery matched again, every Programmer told."""
    return [
        ("simulation", driver_ids),
        *[("reload", driver_id) for driver_id in driver_ids],
        ("retry",),
        ("refresh",),
        ("announce", driver_ids[0]),
    ]


def _refusal(exc: pytest.ExceptionInfo[HTTPException]) -> tuple[int, str, list[str] | None]:
    return (
        exc.value.status_code,
        exc.value.detail,
        getattr(exc.value, "fields", {}).get("errors"),
    )


def _saved(env: Env, name: str) -> dict:
    return yaml.safe_load((env.repo / name).read_text(encoding="utf-8"))


def _stored(env: Env, name: str) -> str:
    """The revision a save answers: the stored file's (driver_change.revision)."""
    return driver_change.file_revision(env.repo / name)


# --- GET /driver-definitions ------------------------------------------------


async def test_the_listing_tags_each_definition_by_the_folder_it_came_from(env):
    save_driver_definition(dict(WIDGET), env.builtin)
    save_driver_definition(dict(GADGET), env.repo)

    listing = (await ROUTES.list_driver_definitions())["definitions"]

    by_id = {d["id"]: d for d in listing}
    assert [d["id"] for d in listing] == ["acme_widget", "acme_gadget"]
    assert by_id["acme_widget"]["source"] == "builtin"
    assert by_id["acme_gadget"]["source"] == "user"
    assert all("_source_file" not in d for d in listing)
    assert all("_comment_lines" in d for d in listing)


async def test_the_listing_reads_built_in_as_a_path_that_starts_with_the_folders(env, tmp_path, monkeypatch):
    """A folder whose path only starts with the built-in folder's path reads
    as built-in: the tag compares text, not folders."""
    sibling = tmp_path / "definitions_extra"
    sibling.mkdir()
    save_driver_definition(dict(GADGET), sibling)
    monkeypatch.setattr(ROUTES, "_get_driver_dirs", lambda: (env.builtin, sibling))

    listing = (await ROUTES.list_driver_definitions())["definitions"]

    assert [(d["id"], d["source"]) for d in listing] == [("acme_gadget", "builtin")]


async def test_the_listing_tags_a_path_it_cannot_resolve_as_user(env, monkeypatch):
    saved = save_driver_definition(dict(GADGET), env.repo)
    real_resolve = Path.resolve

    def _resolve(self, *args, **kwargs):
        if self.name == saved.name:
            raise OSError("gone")
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", _resolve)

    listing = (await ROUTES.list_driver_definitions())["definitions"]

    assert [(d["id"], d["source"]) for d in listing] == [("acme_gadget", "user")]


# --- GET /driver-definitions/{id} --------------------------------------------


async def test_get_answers_the_definition_without_its_source_file(env):
    save_driver_definition(dict(WIDGET), env.builtin)
    save_driver_definition(dict(GADGET), env.repo)

    answer = await ROUTES.get_driver_definition("acme_gadget")

    assert answer["id"] == "acme_gadget"
    assert answer["name"] == "Acme Gadget"
    assert "_source_file" not in answer
    assert "_comment_lines" in answer
    assert "source" not in answer


async def test_get_of_an_unknown_id_is_a_404(env):
    with pytest.raises(HTTPException) as exc:
        await ROUTES.get_driver_definition("acme_nothing")

    assert (exc.value.status_code, exc.value.detail) == (
        404, "Driver definition 'acme_nothing' not found",
    )


# --- POST /driver-definitions --------------------------------------------------


async def test_create_saves_registers_reconnects_and_announces_in_that_order(env):
    body = DriverDefinitionRequest(**{**GADGET, "source": "user", "_source_file": "x"})

    answer = await ROUTES.create_driver_definition(body)

    assert answer == {
        "status": "created", "driver_id": "acme_gadget",
        "devices_reconnected": ["acme_gadget-dev"],
        "revision": _stored(env, "acme_gadget.avcdriver"),
    }
    assert env.events == [
        ("register", "acme_gadget", ("acme_gadget.avcdriver",)),
        *_followed("acme_gadget"),
    ]
    saved = _saved(env, "acme_gadget.avcdriver")
    assert "source" not in saved and "_source_file" not in saved
    assert "manufacturer" not in saved  # only what the client sent


async def test_create_leaves_a_file_that_declares_the_id_but_does_not_load(env):
    """The taken-id check reads the listing, which skips a file that does not
    load, and a create removes no other copy of the id."""
    broken = env.repo / "broken_gadget.avcdriver"
    broken.write_text(yaml.safe_dump({**GADGET, "transport": 7}), encoding="utf-8")

    await ROUTES.create_driver_definition(DriverDefinitionRequest(**GADGET))

    assert env.files() == ["acme_gadget.avcdriver", "broken_gadget.avcdriver"]
    assert yaml.safe_load(broken.read_text(encoding="utf-8"))["transport"] == 7


async def test_create_refuses_a_taken_id_before_checking_the_definition(env):
    save_driver_definition(dict(GADGET), env.builtin)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.create_driver_definition(
            DriverDefinitionRequest(**{**GADGET, "bogus_key": 1, "min_platform_version": TOO_NEW})
        )

    status, _detail, errors = _refusal(exc)
    assert (status, errors) == (
        409, ['Another driver named "acme_gadget" already exists. Choose a different ID.'],
    )
    assert env.files() == [] and env.events == []


async def test_create_refuses_an_invalid_definition_before_its_floor(env):
    with pytest.raises(HTTPException) as exc:
        await ROUTES.create_driver_definition(
            DriverDefinitionRequest(**{**GADGET, "bogus_key": 1, "min_platform_version": TOO_NEW})
        )

    status, detail, errors = _refusal(exc)
    assert status == 422
    assert detail.startswith("The driver was not saved. Fix this first:\n")
    assert errors and any("bogus_key" in e for e in errors)
    assert env.files() == [] and env.events == []


async def test_create_refuses_a_floor_above_this_platform(env):
    with pytest.raises(HTTPException) as exc:
        await ROUTES.create_driver_definition(
            DriverDefinitionRequest(**{**GADGET, "min_platform_version": TOO_NEW})
        )

    assert exc.value.status_code == 422
    assert exc.value.detail.startswith("This driver requires OpenAVC 99.0.0 or later.")
    assert env.files() == [] and env.events == []


# --- PUT /driver-definitions/{id} ----------------------------------------------


async def test_replace_of_an_unknown_id_is_a_404_before_anything_else(env):
    save_driver_definition(dict(WIDGET), env.builtin)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.update_driver_definition(
            "acme_nothing", DriverDefinitionRequest(**{**WIDGET, "bogus_key": 1})
        )

    assert (exc.value.status_code, exc.value.detail) == (
        404, "Driver definition 'acme_nothing' not found",
    )
    assert env.events == []


async def test_replace_of_a_built_in_is_refused_before_the_rename_checks(env):
    save_driver_definition(dict(WIDGET), env.builtin)
    save_driver_definition(dict(GADGET), env.builtin)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.update_driver_definition(
            "acme_widget", DriverDefinitionRequest(**{**GADGET, "bogus_key": 1})
        )

    assert (exc.value.status_code, exc.value.detail) == (
        403, "Built-in drivers are read-only. Customize a copy to edit.",
    )
    assert env.files() == [] and env.events == []


async def test_a_rename_onto_a_built_ins_id_is_refused_before_the_taken_id(env):
    save_driver_definition(dict(WIDGET), env.repo)
    save_driver_definition(dict(GADGET), env.builtin)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.update_driver_definition("acme_widget", DriverDefinitionRequest(**GADGET))

    assert (exc.value.status_code, exc.value.detail) == (
        403, "Driver id 'acme_gadget' belongs to a read-only built-in driver.",
    )
    assert env.files() == ["acme_widget.avcdriver"] and env.events == []


async def test_a_rename_onto_a_taken_id_is_refused_before_the_definition_check(env):
    save_driver_definition(dict(WIDGET), env.repo)
    save_driver_definition(dict(GADGET), env.repo)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.update_driver_definition(
            "acme_widget", DriverDefinitionRequest(**{**GADGET, "bogus_key": 1})
        )

    status, _detail, errors = _refusal(exc)
    assert (status, errors) == (
        409, ['Another driver named "acme_gadget" already exists. Choose a different ID.'],
    )
    assert env.events == []


PYTHON_GADGET = (
    "from openavc.drivers.base import BaseDriver\n"
    "class AcmeGadget(BaseDriver):\n"
    "    DRIVER_INFO = {'id': 'acme_gadget', 'name': 'Acme Gadget'}\n"
)


async def test_create_refuses_an_id_a_python_driver_serves(env):
    """A definition saved over a Python driver's id would serve until the
    next start and then lose the id to the Python file again."""
    (env.repo / "gadget_driver.py").write_text(PYTHON_GADGET, encoding="utf-8")

    with pytest.raises(HTTPException) as exc:
        await ROUTES.create_driver_definition(DriverDefinitionRequest(**GADGET))

    status, _detail, errors = _refusal(exc)
    assert (status, errors) == (
        409, ['Another driver named "acme_gadget" already exists. Choose a different ID.'],
    )
    assert env.files() == ["gadget_driver.py"] and env.events == []


async def test_a_rename_onto_an_id_a_python_driver_serves_is_refused(env):
    save_driver_definition(dict(WIDGET), env.repo)
    (env.repo / "gadget_driver.py").write_text(PYTHON_GADGET, encoding="utf-8")

    with pytest.raises(HTTPException) as exc:
        await ROUTES.update_driver_definition("acme_widget", DriverDefinitionRequest(**GADGET))

    status, _detail, errors = _refusal(exc)
    assert (status, errors) == (
        409, ['Another driver named "acme_gadget" already exists. Choose a different ID.'],
    )
    assert env.files() == ["acme_widget.avcdriver", "gadget_driver.py"] and env.events == []


async def test_reload_of_an_id_a_python_driver_serves_names_the_python_file(env):
    save_driver_definition(dict(GADGET), env.repo)
    (env.repo / "gadget_driver.py").write_text(PYTHON_GADGET, encoding="utf-8")

    with pytest.raises(HTTPException) as exc:
        await ROUTES.reload_driver_definition("acme_gadget")

    assert (exc.value.status_code, exc.value.detail) == (
        409,
        "Driver 'acme_gadget' runs from the Python file gadget_driver.py. "
        "Reload it from the Code view.",
    )
    assert env.events == []


async def test_replace_refuses_an_invalid_definition_before_its_floor(env):
    save_driver_definition(dict(WIDGET), env.repo)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.update_driver_definition(
            "acme_widget",
            DriverDefinitionRequest(**{**WIDGET, "bogus_key": 1, "min_platform_version": TOO_NEW}),
        )

    status, detail, errors = _refusal(exc)
    assert status == 422 and detail.startswith("The driver was not saved.")
    assert errors and any("bogus_key" in e for e in errors)
    assert _saved(env, "acme_widget.avcdriver") == WIDGET
    assert env.events == []


async def test_replace_refuses_a_floor_above_this_platform(env):
    save_driver_definition(dict(WIDGET), env.repo)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.update_driver_definition(
            "acme_widget", DriverDefinitionRequest(**{**WIDGET, "min_platform_version": TOO_NEW})
        )

    assert exc.value.status_code == 422
    assert exc.value.detail.startswith("This driver requires OpenAVC 99.0.0 or later.")
    assert _saved(env, "acme_widget.avcdriver") == WIDGET
    assert env.events == []


async def test_replace_in_place_removes_other_copies_and_reconnects_once(env):
    save_driver_definition(dict(WIDGET), env.repo)
    (env.repo / "widget_copy.avcdriver").write_text(yaml.safe_dump(WIDGET), encoding="utf-8")

    answer = await ROUTES.update_driver_definition(
        "acme_widget", DriverDefinitionRequest(**{**WIDGET, "name": "Acme Widget 2", "source": "user"})
    )

    assert answer == {
        "status": "updated", "driver_id": "acme_widget",
        "devices_reconnected": ["acme_widget-dev"],
        "revision": _stored(env, "acme_widget.avcdriver"),
    }
    assert env.events == [
        ("register", "acme_widget", ("acme_widget.avcdriver",)),
        *_followed("acme_widget"),
    ]
    assert _saved(env, "acme_widget.avcdriver")["name"] == "Acme Widget 2"
    assert "source" not in _saved(env, "acme_widget.avcdriver")


async def test_a_rename_restores_the_old_id_and_reconnects_both(env):
    save_driver_definition(dict(WIDGET), env.repo)

    answer = await ROUTES.update_driver_definition(
        "acme_widget", DriverDefinitionRequest(**{**WIDGET, "id": "acme_widget_two"})
    )

    assert answer == {
        "status": "updated", "driver_id": "acme_widget_two",
        "devices_reconnected": ["acme_widget_two-dev", "acme_widget-dev"],
        "revision": _stored(env, "acme_widget_two.avcdriver"),
    }
    assert env.events == [
        ("register", "acme_widget_two", ("acme_widget_two.avcdriver",)),
        ("restore", "acme_widget", (env.builtin, env.repo)),
        *_followed("acme_widget_two", "acme_widget"),
    ]


async def test_a_rename_that_changes_only_the_case_of_the_id_keeps_the_saved_file(env):
    """Where the folder ignores case, the old id's file is the new one's: the
    save must not take away the file it just wrote."""
    probe = env.repo / "Case_Probe"
    probe.write_text("")
    ignores_case = (env.repo / "case_probe").exists()
    probe.unlink()
    if not ignores_case:
        pytest.skip("this folder tells names apart by case")
    (env.repo / "Acme_Widget.avcdriver").write_text(
        yaml.safe_dump({**WIDGET, "id": "Acme_Widget"}), encoding="utf-8")

    await ROUTES.update_driver_definition("Acme_Widget", DriverDefinitionRequest(**WIDGET))

    assert [p.name.lower() for p in env.repo.iterdir() if p.is_file()] == ["acme_widget.avcdriver"]
    saved = next(p for p in env.repo.iterdir() if p.is_file())
    assert yaml.safe_load(saved.read_text(encoding="utf-8"))["id"] == "acme_widget"


async def test_a_class_that_fails_to_register_keeps_the_copy_that_worked(env):
    save_driver_definition(dict(WIDGET), env.repo)
    (env.repo / "widget_copy.avcdriver").write_text(yaml.safe_dump(WIDGET), encoding="utf-8")
    env.register_error = RuntimeError("no class")

    with pytest.raises(HTTPException) as exc:
        await ROUTES.update_driver_definition(
            "acme_widget", DriverDefinitionRequest(**{**WIDGET, "name": "Acme Widget 2"})
        )

    assert (exc.value.status_code, exc.value.detail) == (
        500,
        "The driver was not saved, and the copy you had is unchanged. "
        "The Programmer's Log has the details.",
    )
    assert env.files() == ["acme_widget.avcdriver", "widget_copy.avcdriver"]
    assert _saved(env, "acme_widget.avcdriver") == WIDGET
    assert env.events == [("register", "acme_widget", ("acme_widget.avcdriver",))]


# --- a discovery file the definition names ------------------------------------


def _naming_a_discovery_file(definition: dict) -> dict:
    return {**definition, "discovery": {"python": {"file": "./acme_widget_discovery.py"}}}


def _loader_refused(definition: dict) -> list[str]:
    """The loader's reasons for ``definition`` alone in a folder, asked of the
    loader rather than copied."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = save_driver_definition(definition, Path(tmp))
        return list(driver_loader.read_driver_file(path).reasons)


@pytest.mark.parametrize("door", ["create", "replace", "patch"])
async def test_a_save_naming_a_discovery_file_not_here_is_refused_and_keeps_what_was_there(env, door):
    """The loader would skip the driver at the next start, so the save says so
    now, in the import's words, with the copy that was there unchanged."""
    if door != "create":
        save_driver_definition(dict(WIDGET), env.repo)
    named = _naming_a_discovery_file(WIDGET)

    with pytest.raises(HTTPException) as exc:
        if door == "create":
            await ROUTES.create_driver_definition(DriverDefinitionRequest(**named))
        elif door == "replace":
            await ROUTES.update_driver_definition("acme_widget", DriverDefinitionRequest(**named))
        else:
            await ROUTES.patch_driver_definition("acme_widget", {"discovery": named["discovery"]})

    reasons = _loader_refused(named)
    assert reasons == [
        "It names the discovery file './acme_widget_discovery.py' (discovery.python.file), "
        "which is not in the driver folder. Add that file first."
    ]
    assert _refusal(exc) == (
        422, "The driver was not saved. Fix this first:\n" + reasons[0], reasons,
    )
    assert env.files() == ([] if door == "create" else ["acme_widget.avcdriver"])
    if door != "create":
        assert _saved(env, "acme_widget.avcdriver") == WIDGET
    assert env.events == []


async def test_a_save_naming_a_discovery_file_that_is_here_is_saved(env):
    (env.repo / "acme_widget_discovery.py").write_text("async def probe(ctx):\n    return None\n")
    named = _naming_a_discovery_file(WIDGET)

    await ROUTES.create_driver_definition(DriverDefinitionRequest(**named))

    assert env.files() == ["acme_widget.avcdriver", "acme_widget_discovery.py"]
    assert _saved(env, "acme_widget.avcdriver") == named


async def test_the_check_names_a_discovery_file_not_here_as_the_save_does(env, monkeypatch):
    monkeypatch.setattr(system_config, "DRIVER_REPO_DIR", env.repo)
    named = _naming_a_discovery_file(WIDGET)

    issues = (await ROUTES.validate_driver_definition_draft(named))["issues"]

    assert issues == [{
        "severity": "error",
        "message": _loader_refused(named)[0],
        "path": "discovery.python.file",
    }]
    (env.repo / "acme_widget_discovery.py").write_text("async def probe(ctx):\n    return None\n")
    assert (await ROUTES.validate_driver_definition_draft(named))["issues"] == []


@pytest.mark.parametrize("where", ["above", "absolute", "below"])
async def test_the_check_names_a_discovery_file_outside_the_driver_folder_as_not_here(
    env, monkeypatch, where,
):
    """Only a file beside the driver travels with it and is found by the
    loader, so a path that leaves the folder, or goes down into a folder of
    its own, is not the driver's discovery file wherever it points; and the
    check never says whether a file exists anywhere else on the server."""
    monkeypatch.setattr(system_config, "DRIVER_REPO_DIR", env.repo)
    elsewhere = {
        "above": env.repo.parent / "acme_widget_discovery.py",
        "absolute": env.repo.parent / "acme_widget_discovery.py",
        "below": env.repo / "sub" / "acme_widget_discovery.py",
    }[where]
    elsewhere.parent.mkdir(exist_ok=True)
    elsewhere.write_text("async def probe(ctx):\n    return None\n")
    named_path = {
        "above": "../acme_widget_discovery.py",
        "absolute": str(elsewhere),
        "below": "sub/acme_widget_discovery.py",
    }[where]
    named = {**WIDGET, "discovery": {"python": {"file": named_path}}}

    issues = (await ROUTES.validate_driver_definition_draft(named))["issues"]

    assert issues == [{
        "severity": "error",
        "message": (
            f"The discovery file {named_path!r} (discovery.python.file) is in "
            "another folder. A discovery file goes beside the driver: write "
            "'acme_widget_discovery.py' and put the file there."
        ),
        "path": "discovery.python.file",
    }]
    assert _loader_refused(named) == [issues[0]["message"]]


@pytest.mark.parametrize("named_path", ["..", "../", "sub/.."])
async def test_a_discovery_path_with_no_file_name_is_told_to_write_one(env, named_path):
    named = {**WIDGET, "discovery": {"python": {"file": named_path}}}

    issues = (await ROUTES.validate_driver_definition_draft(named))["issues"]

    assert [issue["message"] for issue in issues] == [
        f"The discovery file {named_path!r} (discovery.python.file) is in "
        "another folder. A discovery file goes beside the driver: write its file "
        "name alone and put the file there."
    ]


@pytest.mark.parametrize("named_path", ["./acme_widget_discovery.py", "acme_widget_discovery.py"])
async def test_the_check_takes_a_discovery_file_beside_the_driver_written_either_way(
    env, monkeypatch, named_path,
):
    monkeypatch.setattr(system_config, "DRIVER_REPO_DIR", env.repo)
    (env.repo / "acme_widget_discovery.py").write_text("async def probe(ctx):\n    return None\n")
    named = {**WIDGET, "discovery": {"python": named_path}}

    assert (await ROUTES.validate_driver_definition_draft(named))["issues"] == []


# --- PATCH /driver-definitions/{id} --------------------------------------------


async def test_patch_of_an_unknown_id_is_a_404(env):
    with pytest.raises(HTTPException) as exc:
        await ROUTES.patch_driver_definition("acme_nothing", {"bogus_key": 1})

    assert (exc.value.status_code, exc.value.detail) == (
        404, "Driver definition 'acme_nothing' not found",
    )
    assert env.events == []


async def test_patch_of_a_built_in_is_refused_before_the_merge_is_checked(env):
    save_driver_definition(dict(WIDGET), env.builtin)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.patch_driver_definition("acme_widget", {"bogus_key": 1})

    assert (exc.value.status_code, exc.value.detail) == (
        403, "Built-in drivers are read-only. Customize a copy to edit.",
    )
    assert env.files() == [] and env.events == []


async def test_patch_refuses_an_invalid_merge_before_its_floor(env):
    save_driver_definition(dict(WIDGET), env.repo)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.patch_driver_definition(
            "acme_widget", {"bogus_key": 1, "min_platform_version": TOO_NEW}
        )

    status, _detail, errors = _refusal(exc)
    assert status == 422 and errors and any("bogus_key" in e for e in errors)
    assert _saved(env, "acme_widget.avcdriver") == WIDGET
    assert env.events == []


async def test_patch_refuses_a_merged_floor_above_this_platform(env):
    save_driver_definition({**WIDGET, "min_platform_version": TOO_NEW}, env.repo)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.patch_driver_definition("acme_widget", {"name": "Renamed"})

    assert exc.value.status_code == 422
    assert exc.value.detail.startswith("This driver requires OpenAVC 99.0.0 or later.")
    assert env.events == []


async def test_patch_keeps_the_id_strips_the_listing_keys_and_saves_the_merge(env):
    save_driver_definition({**WIDGET, "min_platform_version": TOO_NEW}, env.repo)
    (env.repo / "widget_copy.avcdriver").write_text(yaml.safe_dump(WIDGET), encoding="utf-8")

    answer = await ROUTES.patch_driver_definition("acme_widget", {
        "id": "acme_other", "name": "Patched", "min_platform_version": None,
        "source": "user", "_source_file": "x", "_comment_lines": 3,
    })

    assert answer == {
        "status": "updated", "driver_id": "acme_widget",
        "devices_reconnected": ["acme_widget-dev"],
        "revision": _stored(env, "acme_widget.avcdriver"),
    }
    assert env.events == [
        ("register", "acme_widget", ("acme_widget.avcdriver",)),
        *_followed("acme_widget"),
    ]
    assert _saved(env, "acme_widget.avcdriver") == {**WIDGET, "name": "Patched"}


@pytest.mark.parametrize("door", ["replace", "patch"])
async def test_a_built_in_that_does_not_load_is_not_found_before_it_is_read_only(env, door):
    """The not-found answer reads the listing, which skips a file that does
    not load; the read-only refusal reads the files, and comes second."""
    (env.builtin / "acme_widget.avcdriver").write_text(
        yaml.safe_dump({**WIDGET, "transport": 7}), encoding="utf-8")

    with pytest.raises(HTTPException) as exc:
        if door == "replace":
            await ROUTES.update_driver_definition("acme_widget", DriverDefinitionRequest(**WIDGET))
        else:
            await ROUTES.patch_driver_definition("acme_widget", {"name": "Renamed"})

    assert (exc.value.status_code, exc.value.detail) == (
        404, "Driver definition 'acme_widget' not found",
    )


@pytest.mark.parametrize("door", ["create", "replace", "patch"])
async def test_the_engine_is_asked_only_once_the_class_is_registered(env, monkeypatch, door):
    asked: list[list] = []

    def _running_engine():
        asked.append(list(env.events))
        return env.engine

    monkeypatch.setattr(driver_change, "_running_engine", _running_engine)
    if door != "create":
        save_driver_definition(dict(WIDGET), env.repo)

    async def _save(body):
        if door == "create":
            return await ROUTES.create_driver_definition(DriverDefinitionRequest(**body))
        if door == "replace":
            return await ROUTES.update_driver_definition("acme_widget", DriverDefinitionRequest(**body))
        return await ROUTES.patch_driver_definition("acme_widget", body)

    with pytest.raises(HTTPException):
        await _save({**WIDGET, "min_platform_version": TOO_NEW})
    assert asked == []

    await _save({**WIDGET, "name": "Saved"})
    assert asked == [[("register", "acme_widget", ("acme_widget.avcdriver",))]]


# --- DELETE /driver-definitions/{id} -------------------------------------------


async def test_delete_of_a_built_in_is_refused(env):
    save_driver_definition(dict(WIDGET), env.builtin)

    with pytest.raises(HTTPException) as exc:
        await ROUTES.delete_driver_definition_endpoint("acme_widget")

    assert (exc.value.status_code, exc.value.detail) == (403, "Built-in drivers can't be deleted.")
    assert env.events == []


async def test_delete_of_an_unknown_id_is_a_404(env):
    with pytest.raises(HTTPException) as exc:
        await ROUTES.delete_driver_definition_endpoint("acme_nothing")

    assert (exc.value.status_code, exc.value.detail) == (
        404, "Driver definition 'acme_nothing' not found",
    )
    assert env.events == []


@pytest.mark.parametrize("restored", [False, True])
async def test_delete_restores_reconnects_only_a_restored_id_and_announces(env, restored):
    save_driver_definition(dict(WIDGET), env.repo)
    env.restored = restored

    answer = await ROUTES.delete_driver_definition_endpoint("acme_widget")

    assert answer == {"status": "deleted", "driver_id": "acme_widget", "builtin_restored": restored}
    assert env.files() == []
    assert env.events == [
        ("restore", "acme_widget", (env.builtin, env.repo)),
        *(
            _followed("acme_widget") if restored
            else [("simulation", ()), ("refresh",), ("announce", "acme_widget")]
        ),
    ]


# --- POST /driver-definitions/{id}/reload ---------------------------------------


async def test_reload_of_an_id_with_no_file_is_a_404(env):
    with pytest.raises(HTTPException) as exc:
        await ROUTES.reload_driver_definition("acme_nothing")

    assert (exc.value.status_code, exc.value.detail) == (
        404, "No .avcdriver file declaring 'acme_nothing' found on disk",
    )
    assert env.events == []


@pytest.mark.parametrize(
    "raw, errors",
    [
        ({**WIDGET, "transport": 7}, "validator"),
        (["not", "a", "mapping"], ["The file holds no driver definition: its top level is not a YAML mapping."]),
        ("unreadable", "yaml"),
    ],
    ids=["the validator's errors", "not a mapping", "unreadable"],
)
async def test_reload_of_a_file_that_does_not_load_names_the_file(env, monkeypatch, raw, errors):
    """The answer is the loader's own reasons, whatever stopped the file: the
    checker's errors, a top level that is not a mapping, YAML that does not
    parse."""
    path = env.repo / "acme_widget.avcdriver"
    if raw == "unreadable":
        path.write_text("key: [unclosed", encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setattr(driver_loader, "serving_file", lambda dirs, did, refused_too=False: path)
    if errors == "validator":
        errors = driver_loader.validate_driver_definition(raw)
        assert errors
    elif errors == "yaml":
        errors = list(driver_loader.read_driver_file(path).reasons)
        assert len(errors) == 1 and errors[0].startswith("The file is not valid YAML: ")

    with pytest.raises(HTTPException) as exc:
        await ROUTES.reload_driver_definition("acme_widget")

    status, detail, got = _refusal(exc)
    fix = "Fix this first" if len(errors) == 1 else "Fix these first"
    preamble = f"Driver file 'acme_widget.avcdriver' did not load. {fix}"
    assert status == 422 and got == errors
    assert detail == f"{preamble}:\n" + "\n".join(errors)
    assert env.events == []


async def test_reload_registers_reconnects_and_announces(env):
    save_driver_definition(dict(WIDGET), env.repo)

    answer = await ROUTES.reload_driver_definition("acme_widget")

    assert answer == {
        "status": "reloaded", "driver_id": "acme_widget",
        "file": "acme_widget.avcdriver", "devices_reconnected": ["acme_widget-dev"],
    }
    assert env.events == [
        ("register", "acme_widget", ("acme_widget.avcdriver",)),
        *_followed("acme_widget"),
    ]


async def test_reload_of_a_file_now_declaring_another_id_reconnects_both(env, monkeypatch):
    path = save_driver_definition({**WIDGET, "id": "acme_renamed"}, env.repo)
    monkeypatch.setattr(driver_loader, "serving_file", lambda dirs, did, refused_too=False: path)

    answer = await ROUTES.reload_driver_definition("acme_widget")

    assert answer == {
        "status": "reloaded", "driver_id": "acme_renamed", "file": "acme_renamed.avcdriver",
        "devices_reconnected": ["acme_renamed-dev", "acme_widget-dev"],
    }
    assert env.events == [
        ("register", "acme_renamed", ("acme_renamed.avcdriver",)),
        *_followed("acme_renamed", "acme_widget"),
    ]


# --- the assistant's create, update and read are the Builder's ------------------
#
# The AI's create_driver_definition and update_driver_definition are the
# Builder's create and replace: each case runs through both doors and holds
# them to one outcome (the files left, what followed, the refusal), the AI
# saying a refusal in its own shape, ``{"error": ...}``.


def _said(refused: HTTPException) -> str:
    """A refusal as the AI says it: the reasons beneath it when it has them,
    else its sentence."""
    errors = getattr(refused, "fields", {}).get("errors")
    return "; ".join(errors) if errors else refused.detail


def _assistant(monkeypatch, env: Env):
    from unittest.mock import MagicMock

    from openavc.cloud.ai_tool_handler import AIToolHandler

    monkeypatch.setattr(system_config, "DRIVER_REPO_DIR", env.repo)
    return AIToolHandler(MagicMock(), MagicMock(), MagicMock())


class _Builder:
    async def create(self, definition: dict) -> str | None:
        try:
            await ROUTES.create_driver_definition(DriverDefinitionRequest(**definition))
        except HTTPException as refused:
            return _said(refused)
        return None

    async def replace(self, driver_id: str, definition: dict) -> str | None:
        try:
            await ROUTES.update_driver_definition(driver_id, DriverDefinitionRequest(**definition))
        except HTTPException as refused:
            return _said(refused)
        return None


class _Assistant:
    def __init__(self, tools) -> None:
        self.tools = tools

    async def create(self, definition: dict) -> str | None:
        answer = await self.tools._create_driver_definition({"definition": definition})
        return answer.get("error")

    async def replace(self, driver_id: str, definition: dict) -> str | None:
        """As the AI is told to: the driver read first, and the definition
        sent with the revision that read answered."""
        read = await self.tools._get_driver_definition({"driver_id": driver_id})
        read_at = {"_revision": read["_revision"]} if "_revision" in read else {}
        answer = await self.tools._update_driver_definition(
            {"driver_id": driver_id, "definition": {**definition, **read_at}},
        )
        return answer.get("error")


@pytest.fixture(params=["builder", "assistant"])
def door(request, env, monkeypatch):
    return _Builder() if request.param == "builder" else _Assistant(_assistant(monkeypatch, env))


async def test_each_door_saves_a_new_definition_and_follows_it(env, door):
    assert await door.create(dict(GADGET)) is None

    assert env.files() == ["acme_gadget.avcdriver"]
    assert _saved(env, "acme_gadget.avcdriver") == GADGET
    assert env.events == [
        ("register", "acme_gadget", ("acme_gadget.avcdriver",)),
        *_followed("acme_gadget"),
    ]


@pytest.mark.parametrize("case", ["create", "replace"])
async def test_each_door_refuses_a_floor_above_this_platform(env, door, case):
    if case == "replace":
        save_driver_definition(dict(WIDGET), env.repo)
    too_new = {**(GADGET if case == "create" else WIDGET), "min_platform_version": TOO_NEW}

    refusal = await (door.create(too_new) if case == "create" else door.replace("acme_widget", too_new))

    assert refusal.startswith("This driver requires OpenAVC 99.0.0 or later.")
    assert env.files() == ([] if case == "create" else ["acme_widget.avcdriver"])
    assert env.events == []


@pytest.mark.parametrize("case", ["create", "replace"])
async def test_each_door_refuses_a_discovery_file_not_here(env, door, case):
    if case == "replace":
        save_driver_definition(dict(WIDGET), env.repo)
    named = _naming_a_discovery_file(WIDGET)

    refusal = await (door.create(named) if case == "create" else door.replace("acme_widget", named))

    assert refusal == "; ".join(_loader_refused(named))
    assert env.files() == ([] if case == "create" else ["acme_widget.avcdriver"])
    assert env.events == []


async def test_each_door_refuses_an_invalid_definition(env, door):
    invalid = {**GADGET, "bogus_key": 1}

    refusal = await door.create(invalid)

    assert refusal == "; ".join(driver_loader.validate_driver_definition(invalid, strict=True))
    assert env.files() == [] and env.events == []


async def test_each_door_refuses_an_id_a_python_driver_serves(env, door):
    (env.repo / "gadget_driver.py").write_text(PYTHON_GADGET, encoding="utf-8")

    refusal = await door.create(dict(GADGET))

    assert refusal == 'Another driver named "acme_gadget" already exists. Choose a different ID.'
    assert env.files() == ["gadget_driver.py"] and env.events == []


async def test_each_door_saves_over_an_id_registered_with_no_file(env, door):
    """An id still registered after its file was removed outside the
    Programmer is not taken: no file serves it now, or would at the next
    start. Neither door says what kind of driver it was."""
    from openavc.drivers import registry
    from openavc.drivers.configurable import create_configurable_driver_class

    registry.register_driver(create_configurable_driver_class(dict(GADGET)))
    try:
        assert await door.create({**GADGET, "name": "Acme Gadget 2"}) is None
    finally:
        registry.unregister_driver("acme_gadget")

    assert env.files() == ["acme_gadget.avcdriver"]
    assert _saved(env, "acme_gadget.avcdriver")["name"] == "Acme Gadget 2"


async def test_the_assistant_reads_a_definition_whose_file_is_gone_as_one(env, monkeypatch):
    """A YAML driver still registered after its file was removed is not called
    a Python driver: its read says the file is gone and a new definition can
    be saved under the id, which the create then does."""
    from openavc.drivers import registry
    from openavc.drivers.configurable import create_configurable_driver_class

    tools = _assistant(monkeypatch, env)
    registry.register_driver(create_configurable_driver_class(dict(GADGET)))
    try:
        read = await tools._get_driver_definition({"driver_id": "acme_gadget"})
    finally:
        registry.unregister_driver("acme_gadget")

    assert (read["format"], read["editable"]) == ("avcdriver", False)
    assert "Python" not in read["note"]
    assert "create_driver_definition" in read["note"]


async def test_the_assistant_reads_a_python_driver_as_one(env, monkeypatch):
    from openavc.drivers import registry
    from openavc.drivers.base import BaseDriver

    class AcmeGadget(BaseDriver):
        DRIVER_INFO = {"id": "acme_gadget", "name": "Acme Gadget", "transport": "tcp"}

        async def connect(self) -> None: ...
        async def disconnect(self) -> None: ...
        async def send_command(self, command, params=None): ...

    tools = _assistant(monkeypatch, env)
    registry.register_driver(AcmeGadget)
    try:
        read = await tools._get_driver_definition({"driver_id": "acme_gadget"})
    finally:
        registry.unregister_driver("acme_gadget")

    assert (read["format"], read["editable"]) == ("python", False)
    assert "Python-format driver" in read["note"]


async def test_the_assistant_s_create_of_a_reserved_id_is_refused_in_the_manufacturer_s_words(
    env, monkeypatch,
):
    """An id the manufacturer's integration holds is refused by the save's own
    check, and the AI is told that refusal as written."""
    import asyncio
    from unittest.mock import AsyncMock

    from openavc.cloud.protocol import AI_TOOL_CALL, AI_TOOL_RESULT, _now_iso
    from openavc.drivers import registry
    from openavc.drivers.configurable import create_configurable_driver_class

    tools = _assistant(monkeypatch, env)
    tools._agent.send_message = AsyncMock()
    registry.reserve_driver(create_configurable_driver_class(dict(GADGET)))
    try:
        await tools.handle({
            "type": AI_TOOL_CALL, "ts": _now_iso(), "seq": 1, "session": "test",
            "payload": {
                "request_id": "req-1",
                "tool_name": "create_driver_definition",
                "tool_input": {"definition": dict(GADGET)},
            },
        })
        for _ in range(5):
            await asyncio.sleep(0)
    finally:
        registry._RESERVED_DRIVERS.discard("acme_gadget")
        registry.unregister_driver("acme_gadget")

    kind, payload = tools._agent.send_message.await_args.args
    assert kind == AI_TOOL_RESULT
    assert (payload["success"], payload["error"]) == (
        False,
        "This integration is installed by the manufacturer and cannot be replaced or uninstalled.",
    )
    assert env.files() == [] and env.events == []


async def test_each_door_replaces_in_place_and_removes_the_other_copy(env, door):
    save_driver_definition(dict(WIDGET), env.repo)
    (env.repo / "widget_copy.avcdriver").write_text(yaml.safe_dump(WIDGET), encoding="utf-8")

    assert await door.replace("acme_widget", {**WIDGET, "name": "Acme Widget 2"}) is None

    assert env.files() == ["acme_widget.avcdriver"]
    assert _saved(env, "acme_widget.avcdriver")["name"] == "Acme Widget 2"
    assert env.events == [
        ("register", "acme_widget", ("acme_widget.avcdriver",)),
        *_followed("acme_widget"),
    ]


async def test_each_door_renames_restores_the_old_id_and_follows_both(env, door):
    save_driver_definition(dict(WIDGET), env.repo)

    assert await door.replace("acme_widget", {**WIDGET, "id": "acme_widget_two"}) is None

    assert env.files() == ["acme_widget_two.avcdriver"]
    assert env.events == [
        ("register", "acme_widget_two", ("acme_widget_two.avcdriver",)),
        ("restore", "acme_widget", (env.builtin, env.repo)),
        *_followed("acme_widget_two", "acme_widget"),
    ]


@pytest.mark.parametrize(
    "case, refusal",
    [
        ("unknown", "Driver definition 'acme_nothing' not found"),
        ("built-in", "Built-in drivers are read-only. Customize a copy to edit."),
        ("onto a built-in", "Driver id 'acme_gadget' belongs to a read-only built-in driver."),
        ("onto another", 'Another driver named "acme_gadget" already exists. Choose a different ID.'),
    ],
)
async def test_each_door_refuses_a_replace_that_is_not_its_to_make(env, door, case, refusal):
    save_driver_definition(dict(WIDGET), env.builtin if case == "built-in" else env.repo)
    save_driver_definition(dict(GADGET), env.repo if case == "onto another" else env.builtin)
    driver_id = "acme_nothing" if case == "unknown" else "acme_widget"
    sent = dict(GADGET) if case.startswith("onto") else {**WIDGET, "name": "Acme Widget 2"}

    assert await door.replace(driver_id, sent) == refusal
    assert env.events == []


async def test_the_assistant_reads_what_the_builder_reads_and_saves_it_back(env, monkeypatch):
    """A definition the AI read is one it can save back as it is: the marks
    its read adds (the format, that it can be edited) and the listing's own
    keys are not saved."""
    save_driver_definition(dict(WIDGET), env.repo)
    tools = _assistant(monkeypatch, env)

    read = await tools._get_driver_definition({"driver_id": "acme_widget"})
    assert read == {
        **await ROUTES.get_driver_definition("acme_widget"), "format": "avcdriver", "editable": True,
    }

    answer = await tools._update_driver_definition({"driver_id": "acme_widget", "definition": read})

    assert answer == {
        "status": "updated", "id": "acme_widget", "issues": [],
        "devices_reconnected": ["acme_widget-dev"],
        "_revision": _stored(env, "acme_widget.avcdriver"),
    }
    assert _saved(env, "acme_widget.avcdriver") == WIDGET


def test_the_assistant_s_read_marks_are_no_driver_key():
    """A driver key of the same name would be dropped from every AI save."""
    from openavc.cloud.tools.driver_tools import READ_MARKS
    from openavc.drivers.avcdriver_semantic import unknown_key_errors

    assert len(unknown_key_errors({"id": "acme_widget", **dict.fromkeys(READ_MARKS, 1)})) == len(READ_MARKS)


# --- GET /drivers/installed ------------------------------------------------------


@pytest.fixture()
def installed(tmp_path: Path, monkeypatch):
    repo = tmp_path / "driver_repo"
    repo.mkdir()
    monkeypatch.setattr(INSTALL_ROUTES, "_get_driver_repo_dir", lambda: repo)
    classes: list[tuple[str, type]] = []
    monkeypatch.setattr(INSTALL_ROUTES, "registered_driver_classes", lambda: list(classes))
    return SimpleNamespace(repo=repo, classes=classes)


def _driver_class(module: str, info: dict) -> type:
    return type("Driver", (), {"__module__": module, "DRIVER_INFO": info})


async def test_installed_is_empty_without_a_driver_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(INSTALL_ROUTES, "_get_driver_repo_dir", lambda: tmp_path / "missing")

    assert await INSTALL_ROUTES.list_installed_community_drivers() == {"drivers": []}


async def test_installed_lists_definitions_then_python_drivers_by_file_name(installed):
    repo = installed.repo
    (repo / "b_widget.avcdriver").write_text(
        yaml.safe_dump({"id": "acme_widget", "name": "Acme Widget", "version": "2.1.0", "load_error": None}), encoding="utf-8")
    (repo / "a_bare.avcdriver").write_text(yaml.safe_dump({"transport": "tcp"}), encoding="utf-8")
    (repo / "c_list.avcdriver").write_text(yaml.safe_dump(["not", "a", "mapping"]), encoding="utf-8")
    (repo / "d_broken.avcdriver").write_text("key: [unclosed", encoding="utf-8")
    (repo / "acme_box.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "acme_box_sim.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "acme_box_discovery.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "_helper.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "acme_cube.py").write_text("x = 1\n", encoding="utf-8")
    installed.classes.extend([
        ("other", _driver_class("openavc_driver_other", {"id": "other"})),
        ("noid", _driver_class("openavc_driver_acme_cube", {"name": "No Id"})),
        ("cube", _driver_class("openavc_driver_acme_cube", {"id": "acme_cube_id", "name": "Acme Cube", "version": "3.0", "load_error": None})),
        ("cube2", _driver_class("openavc_driver_acme_cube", {"id": "second", "name": "Second"})),
    ])

    answer = await INSTALL_ROUTES.list_installed_community_drivers()

    assert answer == {"drivers": [
        {"id": "a_bare", "name": "a_bare", "format": "avcdriver", "filename": "a_bare.avcdriver", "version": "", "load_error": None, "load_notices": [], "collections_hash": ""},
        {"id": "acme_widget", "name": "Acme Widget", "format": "avcdriver", "filename": "b_widget.avcdriver",
         "version": "2.1.0", "load_error": None, "load_notices": [], "collections_hash": ""},
        {"id": "d_broken", "name": "d_broken", "format": "avcdriver", "filename": "d_broken.avcdriver", "version": "", "load_error": None, "load_notices": [], "collections_hash": ""},
        {"id": "acme_box", "name": "Acme Box", "format": "python", "filename": "acme_box.py", "version": "", "load_error": None, "load_notices": [], "collections_hash": ""},
        {"id": "acme_cube_id", "name": "Acme Cube", "format": "python", "filename": "acme_cube.py",
         "version": "3.0", "load_error": None, "load_notices": [], "collections_hash": ""},
    ]}


async def test_installed_matches_a_python_driver_by_its_whole_module_name(installed):
    """A class is a file's only when it was imported from that file:
    ``box.py`` is not ``openavc_driver_acme_box``'s, so it keeps its own name."""
    (installed.repo / "box.py").write_text("x = 1\n", encoding="utf-8")
    installed.classes.append(("acme_box", _driver_class("openavc_driver_acme_box", {"id": "acme_box"})))

    answer = await INSTALL_ROUTES.list_installed_community_drivers()

    assert answer == {"drivers": [
        {"id": "box", "name": "Box", "format": "python", "filename": "box.py", "version": "", "load_error": None, "load_notices": [], "collections_hash": ""},
    ]}


async def test_installed_lists_a_definition_that_is_not_utf8_by_its_file_name(installed):
    """A definition saved in another encoding is listed the way an unreadable
    one is, and the rest of the list still answers."""
    (installed.repo / "acme_widget.avcdriver").write_bytes(b"id: acme_widget\nname: Caf\xe9\n")
    (installed.repo / "acme_gadget.avcdriver").write_text(
        yaml.safe_dump({"id": "acme_gadget", "name": "Acme Gadget", "version": "1.0.0", "load_error": None}), encoding="utf-8")

    answer = await INSTALL_ROUTES.list_installed_community_drivers()

    assert answer == {"drivers": [
        {"id": "acme_gadget", "name": "Acme Gadget", "format": "avcdriver", "filename": "acme_gadget.avcdriver",
         "version": "1.0.0", "load_error": None, "load_notices": [], "collections_hash": ""},
        {"id": "acme_widget", "name": "acme_widget", "format": "avcdriver", "filename": "acme_widget.avcdriver",
         "version": "", "load_error": None, "load_notices": [], "collections_hash": ""},
    ]}


# --- GET /drivers/{id}/help ------------------------------------------------------


@pytest.mark.parametrize(
    "drivers, answer",
    [
        ([{"id": "acme_widget", "help": {"overview": "O", "setup": "S"}}],
         {"driver_id": "acme_widget", "overview": "O", "setup": "S"}),
        ([{"id": "acme_widget", "help": {"overview": "O"}}],
         {"driver_id": "acme_widget", "overview": "O", "setup": ""}),
        ([{"id": "acme_widget", "help": "text"}], (404, "Driver has no help information")),
        ([{"id": "acme_widget"}, {"id": "acme_widget", "help": {"overview": "late"}}],
         (404, "Driver has no help information")),
        ([{"id": "acme_gadget", "help": {"overview": "O"}}], (404, "Driver not found")),
    ],
    ids=["both", "overview only", "not a mapping", "first match wins", "unknown"],
)
async def test_help_answers_the_first_registered_match(monkeypatch, drivers, answer):
    monkeypatch.setattr(INSTALL_ROUTES, "list_registered_drivers", lambda: drivers)

    if isinstance(answer, tuple):
        with pytest.raises(HTTPException) as exc:
            await INSTALL_ROUTES.get_driver_help("acme_widget")
        assert (exc.value.status_code, exc.value.detail) == answer
    else:
        assert await INSTALL_ROUTES.get_driver_help("acme_widget") == answer


def test_this_file_reaches_the_module_that_defines_each_route():
    """A patch on the wrong module would leave the real folders and registry
    in reach; every route these pins drive is defined where they patch."""
    for name in ("list_driver_definitions", "get_driver_definition", "create_driver_definition",
                 "update_driver_definition", "patch_driver_definition",
                 "delete_driver_definition_endpoint", "reload_driver_definition"):
        assert getattr(ROUTES, name).__module__ == ROUTES.__name__
    for name in ("list_installed_community_drivers", "get_driver_help"):
        assert getattr(INSTALL_ROUTES, name).__module__ == INSTALL_ROUTES.__name__
    assert sys.modules[ROUTES.__name__] is ROUTES
