"""Tests for project library — saved project file management."""

import io
import json
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

import openavc.core.project_library as plib
from openavc.core import project_unit, whole_project
from openavc.core.project_library import (
    sanitize_id,
    list_projects,
    get_project,
    save_to_library,
    delete_project,
    update_project_meta,
    duplicate_project,
    create_blank_project,
    ensure_starter_projects,
    import_project,
    open_from_library,
    _install_bundled_drivers,
    _project_meta,
)
from tests import gates
from tests.helpers import folder_link_kinds, make_folder_link


# --- Fixtures ---


@pytest.fixture
def tmp_lib(tmp_path):
    """Patch SAVED_PROJECTS_DIR to a temp directory for isolation."""
    lib_dir = tmp_path / "saved_projects"
    lib_dir.mkdir()
    with patch("openavc.core.project_library.config") as mock_config:
        mock_config.SAVED_PROJECTS_DIR = lib_dir
        yield lib_dir


@pytest.fixture
def sample_project_data():
    """Minimal valid project data dict."""
    return {
        "openavc_version": "0.4.0",
        "project": {
            "id": "test_room",
            "name": "Test Room",
            "description": "A test project",
            "created": "2025-01-01T00:00:00",
            "modified": "2025-01-01T00:00:00",
        },
        "devices": [
            {
                "id": "proj1",
                "driver": "pjlink_class1",
                "name": "Projector",
                "config": {},
                "enabled": True,
            }
        ],
        "variables": [],
        "macros": [
            {"id": "on", "name": "System On", "steps": []},
        ],
        "ui": {
            "pages": [
                {"id": "main", "name": "Main", "elements": []},
                {"id": "audio", "name": "Audio", "elements": []},
            ],
        },
        "scripts": [],
    }


@pytest.fixture
def sample_project_config():
    """A minimal ProjectConfig object."""
    return create_blank_project("test_room", "Test Room")


def _seed_project(lib_dir: Path, project_id: str, data: dict, scripts: dict[str, str] | None = None):
    """Helper to write a project directly into the library dir."""
    project_dir = lib_dir / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "project.avc").write_text(
        json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8"
    )
    if scripts:
        scripts_dir = project_dir / "scripts"
        scripts_dir.mkdir(exist_ok=True)
        for fname, source in scripts.items():
            (scripts_dir / fname).write_text(source, encoding="utf-8")


# --- sanitize_id tests ---


class TestSanitizeId:
    def test_clean_id_unchanged(self):
        assert sanitize_id("my_project") == "my_project"

    def test_spaces_replaced(self):
        assert sanitize_id("my project") == "my_project"

    def test_special_chars_replaced(self):
        assert sanitize_id("my@project!name") == "my_project_name"

    def test_multiple_underscores_collapsed(self):
        assert sanitize_id("my___project") == "my_project"

    def test_leading_trailing_stripped(self):
        assert sanitize_id("  _hello_ ") == "hello"

    def test_empty_string_returns_untitled(self):
        assert sanitize_id("") == "untitled"

    def test_all_special_returns_untitled(self):
        assert sanitize_id("@#$%^") == "untitled"

    def test_hyphens_preserved(self):
        assert sanitize_id("my-project") == "my-project"

    def test_lowercased_for_case_insensitive_filesystems(self):
        # Ids are lowercased so 'Lobby' and 'lobby' map to one project instead
        # of spuriously colliding on case-insensitive filesystems.
        assert sanitize_id("Room101") == "room101"
        assert sanitize_id("Lobby") == sanitize_id("lobby")

    def test_windows_reserved_names_get_suffix(self):
        # Bare Windows device names can't be created as directories.
        assert sanitize_id("NUL") == "nul_project"
        assert sanitize_id("con") == "con_project"
        assert sanitize_id("COM1") == "com1_project"
        # A name that merely contains a reserved word is fine.
        assert sanitize_id("console") == "console"


# --- list_projects tests ---


class TestListProjects:
    def test_empty_library(self, tmp_lib):
        result = list_projects()
        assert result == []

    def test_lists_valid_projects(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "room_a", sample_project_data)
        result = list_projects()
        assert len(result) == 1
        assert result[0]["id"] == "room_a"
        assert result[0]["name"] == "Test Room"
        assert result[0]["device_count"] == 1
        assert result[0]["page_count"] == 2
        assert result[0]["macro_count"] == 1

    def test_lists_multiple_projects(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "room_a", sample_project_data)
        data_b = dict(sample_project_data)
        data_b = json.loads(json.dumps(sample_project_data))
        data_b["project"]["name"] = "Room B"
        _seed_project(tmp_lib, "room_b", data_b)
        result = list_projects()
        assert len(result) == 2
        ids = [p["id"] for p in result]
        assert "room_a" in ids
        assert "room_b" in ids

    def test_skips_non_directories(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "room_a", sample_project_data)
        # Create a stray file in lib dir
        (tmp_lib / "stray_file.txt").write_text("hello")
        result = list_projects()
        assert len(result) == 1

    def test_skips_dirs_without_project_avc(self, tmp_lib):
        (tmp_lib / "empty_dir").mkdir()
        result = list_projects()
        assert len(result) == 0

    def test_handles_corrupt_json_gracefully(self, tmp_lib):
        project_dir = tmp_lib / "corrupt"
        project_dir.mkdir()
        (project_dir / "project.avc").write_text("not valid json{{{", encoding="utf-8")
        result = list_projects()
        assert len(result) == 1
        assert result[0]["id"] == "corrupt"
        assert result[0]["name"] == "corrupt"  # Falls back to dir name
        assert result[0]["device_count"] == 0

    def test_counts_script_files(self, tmp_lib, sample_project_data):
        _seed_project(
            tmp_lib, "scripted", sample_project_data,
            scripts={"startup.py": "print('hello')", "shutdown.py": "print('bye')"}
        )
        result = list_projects()
        assert result[0]["script_count"] == 2


# --- get_project tests ---


class TestGetProject:
    def test_get_existing_project(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "room_a", sample_project_data)
        data, scripts = get_project("room_a")
        assert data["project"]["name"] == "Test Room"
        assert scripts == {}

    def test_get_project_with_scripts(self, tmp_lib, sample_project_data):
        _seed_project(
            tmp_lib, "room_a", sample_project_data,
            scripts={"main.py": "# main script"}
        )
        data, scripts = get_project("room_a")
        assert "main.py" in scripts
        assert scripts["main.py"] == "# main script"

    def test_get_missing_project_raises(self, tmp_lib):
        with pytest.raises(FileNotFoundError, match="not found"):
            get_project("nonexistent")

    def test_sanitizes_project_id(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "my_project", sample_project_data)
        # Passing an ID with special chars should still work if it sanitizes to the right thing
        data, _ = get_project("my project")
        assert data["project"]["name"] == "Test Room"


# --- save_to_library tests ---


class TestSaveToLibrary:
    def test_save_new_project(self, tmp_lib, sample_project_config):
        scripts_dir = tmp_lib / "_tmp_scripts"
        scripts_dir.mkdir()
        (scripts_dir / "test.py").write_text("# test", encoding="utf-8")

        save_to_library("new_room", sample_project_config, scripts_dir, "New Room", "A new room")

        # Verify it was written
        avc_path = tmp_lib / "new_room" / "project.avc"
        assert avc_path.exists()
        data = json.loads(avc_path.read_text(encoding="utf-8"))
        assert data["project"]["name"] == "New Room"
        assert data["project"]["description"] == "A new room"
        assert data["project"]["id"] == "new_room"

        # Verify scripts were copied
        assert (tmp_lib / "new_room" / "scripts" / "test.py").exists()

    def test_save_duplicate_raises(self, tmp_lib, sample_project_config):
        scripts_dir = tmp_lib / "_tmp_scripts"
        scripts_dir.mkdir()

        save_to_library("dup_test", sample_project_config, scripts_dir, "Room", "")
        with pytest.raises(ValueError, match="already exists"):
            save_to_library("dup_test", sample_project_config, scripts_dir, "Room", "")


# --- delete_project tests ---


class TestDeleteProject:
    def test_delete_existing(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "to_delete", sample_project_data)
        result = delete_project("to_delete")
        assert result is True
        assert not (tmp_lib / "to_delete").exists()

    def test_delete_nonexistent_returns_false(self, tmp_lib):
        result = delete_project("nope")
        assert result is False

    def test_delete_removes_scripts_too(self, tmp_lib, sample_project_data):
        _seed_project(
            tmp_lib, "scripted", sample_project_data,
            scripts={"test.py": "# code"}
        )
        assert (tmp_lib / "scripted" / "scripts" / "test.py").exists()
        delete_project("scripted")
        assert not (tmp_lib / "scripted").exists()


# --- update_project_meta tests ---


class TestUpdateProjectMeta:
    def test_update_name(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "room_a", sample_project_data)
        update_project_meta("room_a", name="Updated Name", description=None)
        data, _ = get_project("room_a")
        assert data["project"]["name"] == "Updated Name"
        assert data["project"]["description"] == "A test project"  # unchanged

    def test_update_description(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "room_a", sample_project_data)
        update_project_meta("room_a", name=None, description="New desc")
        data, _ = get_project("room_a")
        assert data["project"]["name"] == "Test Room"  # unchanged
        assert data["project"]["description"] == "New desc"

    def test_update_both(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "room_a", sample_project_data)
        update_project_meta("room_a", name="New Name", description="New desc")
        data, _ = get_project("room_a")
        assert data["project"]["name"] == "New Name"
        assert data["project"]["description"] == "New desc"

    def test_update_sets_modified_timestamp(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "room_a", sample_project_data)
        update_project_meta("room_a", name="Updated", description=None)
        data, _ = get_project("room_a")
        # modified should be updated (different from original)
        assert data["project"]["modified"] != "2025-01-01T00:00:00"

    def test_update_missing_project_raises(self, tmp_lib):
        with pytest.raises(FileNotFoundError, match="not found"):
            update_project_meta("nonexistent", name="Foo", description=None)


# --- duplicate_project tests ---


class TestDuplicateProject:
    def test_duplicate_creates_copy(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "original", sample_project_data)
        duplicate_project("original", "copy", "Copy of Room")
        data, _ = get_project("copy")
        assert data["project"]["name"] == "Copy of Room"
        assert data["project"]["id"] == "copy"

    def test_duplicate_with_scripts(self, tmp_lib, sample_project_data):
        _seed_project(
            tmp_lib, "original", sample_project_data,
            scripts={"startup.py": "# boot"}
        )
        duplicate_project("original", "copy", "Copy")
        _, scripts = get_project("copy")
        assert "startup.py" in scripts
        assert scripts["startup.py"] == "# boot"

    def test_duplicate_to_existing_raises(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "original", sample_project_data)
        _seed_project(tmp_lib, "existing", sample_project_data)
        with pytest.raises(ValueError, match="already exists"):
            duplicate_project("original", "existing", "Dup")


# --- create_blank_project tests ---


class TestCreateBlankProject:
    def test_creates_valid_project(self):
        from openavc.core.project_migration import CURRENT_VERSION
        project = create_blank_project("lobby", "Lobby")
        assert project.project.id == "lobby"
        assert project.project.name == "Lobby"
        # New projects are stamped with the current schema version (no spurious
        # migrate-and-resave on first load).
        assert project.openavc_version == CURRENT_VERSION
        assert len(project.devices) == 0
        assert len(project.macros) == 0
        assert len(project.ui.pages) == 1
        assert project.ui.pages[0].id == "main"

    def test_sets_timestamps(self):
        project = create_blank_project("lobby", "Lobby")
        assert project.project.created != ""
        assert project.project.modified != ""


# --- Opening a copy replaces the scripts ---


class TestOpenReplacesScripts:
    def test_the_copy_s_scripts_replace_the_old_ones(self, tmp_lib, tmp_path, sample_project_data):
        _seed_project(tmp_lib, "lib", sample_project_data)
        (tmp_lib / "lib" / "scripts").mkdir(exist_ok=True)
        (tmp_lib / "lib" / "scripts" / "new.py").write_text("# new", encoding="utf-8")
        active_path = tmp_path / "active" / "project.avc"
        (active_path.parent / "scripts").mkdir(parents=True)
        (active_path.parent / "scripts" / "old.py").write_text("# old", encoding="utf-8")

        open_from_library("lib", active_path, "lib", "Lib")

        scripts = active_path.parent / "scripts"
        assert sorted(f.name for f in scripts.glob("*.py")) == ["new.py"]
        assert (scripts / "new.py").read_text(encoding="utf-8") == "# new"

    def test_a_copy_with_no_scripts_leaves_an_empty_folder(self, tmp_lib, tmp_path, sample_project_data):
        _seed_project(tmp_lib, "lib", sample_project_data)
        active_path = tmp_path / "active" / "project.avc"
        active_path.parent.mkdir(parents=True)

        open_from_library("lib", active_path, "lib", "Lib")

        assert list((active_path.parent / "scripts").glob("*.py")) == []


# --- ensure_starter_projects tests ---


class TestEnsureStarterProjects:
    def test_seeds_avc_files(self, tmp_lib, sample_project_data):
        """Seeding from .avc template files."""
        seed_dir = tmp_lib.parent / "templates"
        seed_dir.mkdir()
        (seed_dir / "starter.avc").write_text(
            json.dumps(sample_project_data), encoding="utf-8"
        )

        with patch("openavc.core.project_library._SEED_DIR", seed_dir):
            ensure_starter_projects()

        assert (tmp_lib / "starter" / "project.avc").exists()
        # Marker should be created
        assert (tmp_lib / ".seeded").exists()

    def test_does_not_reseed(self, tmp_lib, sample_project_data):
        """If marker exists, don't seed again."""
        seed_dir = tmp_lib.parent / "templates"
        seed_dir.mkdir()
        (seed_dir / "starter.avc").write_text(
            json.dumps(sample_project_data), encoding="utf-8"
        )

        # Create marker
        (tmp_lib / ".seeded").touch()

        with patch("openavc.core.project_library._SEED_DIR", seed_dir):
            ensure_starter_projects()

        # Should NOT have seeded
        assert not (tmp_lib / "starter").exists()

    def test_no_templates_dir_is_noop(self, tmp_lib):
        """If templates dir doesn't exist, nothing happens."""
        with patch("openavc.core.project_library._SEED_DIR", tmp_lib / "nonexistent"):
            ensure_starter_projects()
        # No marker either
        assert not (tmp_lib / ".seeded").exists()

    def test_seeds_with_scripts_dir(self, tmp_lib, sample_project_data):
        """Seeds .avc file + matching .scripts/ directory."""
        seed_dir = tmp_lib.parent / "templates"
        seed_dir.mkdir()
        (seed_dir / "starter.avc").write_text(
            json.dumps(sample_project_data), encoding="utf-8"
        )
        scripts_seed = seed_dir / "starter.scripts"
        scripts_seed.mkdir()
        (scripts_seed / "boot.py").write_text("# boot script", encoding="utf-8")

        with patch("openavc.core.project_library._SEED_DIR", seed_dir):
            ensure_starter_projects()

        assert (tmp_lib / "starter" / "scripts" / "boot.py").exists()


# --- _project_meta tests ---


class TestProjectMeta:
    def test_extracts_metadata(self, sample_project_data):
        meta = _project_meta("room_a", sample_project_data)
        assert meta["id"] == "room_a"
        assert meta["name"] == "Test Room"
        assert meta["device_count"] == 1
        assert meta["page_count"] == 2
        assert meta["macro_count"] == 1
        assert meta["description"] == "A test project"

    def test_handles_missing_fields(self):
        data = {"project": {"name": "Minimal"}}
        meta = _project_meta("minimal", data)
        assert meta["name"] == "Minimal"
        assert meta["device_count"] == 0
        assert meta["page_count"] == 0
        assert meta["macro_count"] == 0

    def test_extracts_driver_deps(self):
        data = {
            "project": {"name": "Test"},
            "driver_dependencies": [
                {"driver_id": "pjlink_class1", "driver_name": "PJLink"},
                {"driver_id": "samsung_mdc", "driver_name": "Samsung MDC"},
            ],
        }
        meta = _project_meta("test", data)
        assert "pjlink_class1" in meta["required_drivers"]
        assert "samsung_mdc" in meta["required_drivers"]


# --- Hardening regressions (asset propagation, zip safety, transactional import) ---


def _zip_bytes(files: dict[str, object]) -> bytes:
    """Build an in-memory .zip from {archive_name: str-or-bytes content}."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            if isinstance(content, str):
                content = content.encode("utf-8")
            zf.writestr(name, content)
    return buf.getvalue()


def _valid_avc(pid: str = "imported", plugins: dict | None = None) -> str:
    """A valid project.avc JSON string, optionally with a plugins section."""
    data = create_blank_project(pid, pid).model_dump(mode="json")
    if plugins is not None:
        data["plugins"] = plugins
    return json.dumps(data)


class TestAssetPropagation:
    def test_save_to_library_copies_assets(self, tmp_lib, tmp_path, sample_project_config):
        active = tmp_path / "active"
        (active / "scripts").mkdir(parents=True)
        assets = active / "assets"
        assets.mkdir()
        (assets / "logo.png").write_bytes(b"PNGDATA")

        save_to_library("proj", sample_project_config, active / "scripts",
                        "Proj", "", assets_dir=assets)

        assert (tmp_lib / "proj" / "assets" / "logo.png").read_bytes() == b"PNGDATA"

    @pytest.mark.parametrize("kind", folder_link_kinds())
    def test_a_saved_copy_holds_no_linked_folder(self, tmp_lib, tmp_path, sample_project_config, kind):
        """The library copy carries what is in the project, not what a linked
        folder in it points to elsewhere on the disk."""
        active = tmp_path / "active"
        (active / "scripts").mkdir(parents=True)
        (active / "assets").mkdir()
        (active / "assets" / "logo.png").write_bytes(b"PNGDATA")
        (active / "ui" / "dial").mkdir(parents=True)
        (active / "ui" / "dial" / "index.html").write_text("<b>dial</b>", encoding="utf-8")
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("not the project's", encoding="utf-8")
        make_folder_link(kind, active / "assets" / "shared", outside)
        make_folder_link(kind, active / "ui" / "shared", outside)

        save_to_library("proj", sample_project_config, active / "scripts", "Proj", "",
                        assets_dir=active / "assets", ui_dir=active / "ui")

        saved = tmp_lib / "proj"
        assert sorted(
            p.relative_to(saved).as_posix()
            for tree in ("assets", "ui") for p in (saved / tree).rglob("*") if p.is_file()
        ) == ["assets/logo.png", "ui/dial/index.html"]

    @gates.skipif_missing(gates.SYMLINKS, gates.symlink_reason())
    def test_a_saved_copy_holds_no_linked_file(self, tmp_lib, tmp_path, sample_project_config):
        active = tmp_path / "active"
        (active / "scripts").mkdir(parents=True)
        (active / "assets").mkdir()
        (active / "assets" / "logo.png").write_bytes(b"PNGDATA")
        secret = tmp_path / "secret.png"
        secret.write_bytes(b"not the project's")
        (active / "assets" / "alias.png").symlink_to(secret)

        save_to_library("proj", sample_project_config, active / "scripts", "Proj", "",
                        assets_dir=active / "assets")

        assert (tmp_lib / "proj" / "assets" / "logo.png").exists()
        assert not (tmp_lib / "proj" / "assets" / "alias.png").exists()

    def test_duplicate_project_copies_assets(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "src", sample_project_data)
        (tmp_lib / "src" / "assets").mkdir()
        (tmp_lib / "src" / "assets" / "bg.jpg").write_bytes(b"JPGDATA")

        duplicate_project("src", "copy", "Copy")

        assert (tmp_lib / "copy" / "assets" / "bg.jpg").read_bytes() == b"JPGDATA"

    def test_open_from_library_copies_assets(self, tmp_lib, tmp_path, sample_project_data):
        _seed_project(tmp_lib, "lib", sample_project_data)
        (tmp_lib / "lib" / "assets").mkdir()
        (tmp_lib / "lib" / "assets" / "wall.png").write_bytes(b"WALLDATA")

        active_path = tmp_path / "active" / "project.avc"
        active_path.parent.mkdir(parents=True)
        open_from_library("lib", active_path, "lib", "Lib")

        assert (active_path.parent / "assets" / "wall.png").read_bytes() == b"WALLDATA"

    def test_open_from_library_replaces_stale_assets(self, tmp_lib, tmp_path, sample_project_data):
        _seed_project(tmp_lib, "lib", sample_project_data)
        (tmp_lib / "lib" / "assets").mkdir()
        (tmp_lib / "lib" / "assets" / "new.png").write_bytes(b"NEW")

        active_path = tmp_path / "active" / "project.avc"
        active_assets = active_path.parent / "assets"
        active_assets.mkdir(parents=True)
        (active_assets / "stale.png").write_bytes(b"STALE")

        open_from_library("lib", active_path, "lib", "Lib")

        assert (active_assets / "new.png").exists()
        assert not (active_assets / "stale.png").exists()  # replaced, not merged


class TestZipBombGuard:
    def test_import_rejects_too_many_members(self, tmp_lib, monkeypatch):
        monkeypatch.setattr(plib, "_MAX_ZIP_MEMBERS", 2)
        files = {"project.avc": _valid_avc(), "a.txt": "x", "b.txt": "y", "c.txt": "z"}
        with pytest.raises(ValueError, match="more files than a project can"):
            import_project(_zip_bytes(files), "x.zip")

    def test_import_rejects_oversize_decompressed(self, tmp_lib, monkeypatch):
        monkeypatch.setattr(plib, "_MAX_DECOMPRESSED_SIZE", 50)  # avc alone exceeds this
        with pytest.raises(ValueError, match="larger than a project can be"):
            import_project(_zip_bytes({"project.avc": _valid_avc()}), "x.zip")


class TestTransactionalImport:
    def test_import_zip_rolls_back_project_dir_on_write_failure(self, tmp_lib, monkeypatch):
        def _boom(path, content):
            raise OSError("disk full")

        monkeypatch.setattr(plib, "_atomic_write_text", _boom)
        with pytest.raises(OSError):
            import_project(_zip_bytes({"project.avc": _valid_avc("rollback_me")}), "x.zip")

        assert not (tmp_lib / "rollback_me").exists()  # cleaned up, no half-written project


class TestImportNameCollision:
    """A room the machine already has is not a bad file, and must not read as one.

    Importing the same bundle twice is ordinary -- an integrator moving a room
    onto a bench that already had it -- and the answer has to name the
    collision, because the only fix is in the library, not in the file.
    """

    def test_the_collision_carries_the_id_it_collided_on(self, tmp_lib):
        content = _zip_bytes({"project.avc": _valid_avc("lobby")})
        import_project(content, "lobby.zip")
        with pytest.raises(plib.ProjectExistsError) as excinfo:
            import_project(content, "lobby.zip")
        assert excinfo.value.project_id == "lobby"

    def test_the_avc_door_collides_the_same_way(self, tmp_lib):
        content = _valid_avc("lobby").encode("utf-8")
        import_project(content, "lobby.avc")
        with pytest.raises(plib.ProjectExistsError):
            import_project(content, "lobby.avc")

    def test_the_import_route_answers_409_and_says_where_to_fix_it(self, tmp_lib):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from openavc.api.routes import project as project_routes

        app = FastAPI()
        app.include_router(project_routes.router, prefix="/api")
        client = TestClient(app)
        content = _zip_bytes({"project.avc": _valid_avc("lobby")})

        first = client.post("/api/library/import", files={"file": ("lobby.zip", content)})
        assert first.status_code == 200, first.text

        second = client.post("/api/library/import", files={"file": ("lobby.zip", content)})
        assert second.status_code == 409, second.text
        detail = second.json()["detail"]
        assert "lobby" in detail
        assert "Project Library" in detail
        # The sentence this replaced. It sent people to inspect a good file.
        assert "Invalid project file" not in detail


class TestMissingPluginParity:
    def test_import_avc_reports_missing_plugins(self, tmp_lib):
        avc = _valid_avc("withplugin", plugins={"acme_widget": {"enabled": True}})
        result = import_project(avc.encode("utf-8"), "withplugin.avc")
        # missing_plugins is an object list mirroring missing_drivers, not a
        # bare list of id strings — clients get a consistent shape.
        assert result["missing_plugins"] == [
            {"plugin_id": "acme_widget", "plugin_name": ""}
        ]
        assert any("acme_widget" in w for w in result["warnings"])

    def test_missing_plugin_carries_name_from_dependencies(self, tmp_lib):
        data = json.loads(
            _valid_avc("named", plugins={"acme_widget": {"enabled": True}})
        )
        data["plugin_dependencies"] = [
            {"plugin_id": "acme_widget", "plugin_name": "Acme Widget"}
        ]
        result = import_project(json.dumps(data).encode("utf-8"), "named.avc")
        assert result["missing_plugins"] == [
            {"plugin_id": "acme_widget", "plugin_name": "Acme Widget"}
        ]
        # The warning prefers the human-readable name when the project has one.
        assert any("Acme Widget" in w for w in result["warnings"])


class TestBundledPluginReporting:
    """What the import says about a plugin it carried, and what it packs.

    Both come from one bench import: the response named the same plugin in
    ``installed_plugins`` and ``missing_plugins`` at once, told the reader to
    go and install what it had just written to disk, and the bundle it came
    out of was carrying the plugin's ``__pycache__``.
    """

    _PLUGIN_SRC = (
        "class AcmeWidgetPlugin:\n"
        "    PLUGIN_INFO = {'id': 'acme_widget', 'name': 'Acme Widget',\n"
        "                   'version': '1.0.0'}\n"
    )

    @pytest.fixture
    def plugin_repo(self, tmp_path, monkeypatch):
        from openavc.core import plugin_installer

        repo = tmp_path / "plugin_repo"
        repo.mkdir()
        monkeypatch.setattr(plib, "_PLUGIN_REPO_DIR", repo)
        monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", repo)
        monkeypatch.setattr("openavc.system_config.PLUGIN_REPO_DIR", repo)
        return repo

    @staticmethod
    async def _import(content: bytes, filename: str) -> tuple[dict, list[str], list[str]]:
        """Both halves of an import, as its door runs them: the answer, the
        plugins the bundle installed, and every warning."""
        result = import_project(content, filename)
        brought = await plib.bring_imported_plugins(content, filename)
        return result, brought.installed, result["warnings"] + brought.warnings

    @pytest.fixture(autouse=True)
    def _clean_registry(self):
        from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY
        before = dict(_PLUGIN_CLASS_REGISTRY)
        yield
        _PLUGIN_CLASS_REGISTRY.clear()
        _PLUGIN_CLASS_REGISTRY.update(before)

    async def test_a_bundled_plugin_is_not_reported_missing(self, tmp_lib, plugin_repo):
        """It was installed from this very bundle. Saying it is missing, and
        telling the user to install it, is a false sentence."""
        content = _zip_bytes({
            "project.avc": _valid_avc("hasplugin", plugins={"acme_widget": {"enabled": True}}),
            "plugins/acme_widget/__init__.py": self._PLUGIN_SRC,
        })
        result, installed, warnings = await self._import(content, "hasplugin.zip")

        assert installed == ["acme_widget"]
        assert result["missing_plugins"] == []
        assert not any("install it from the community" in w.lower() for w in warnings)

    async def test_a_bundled_plugin_is_usable_without_a_restart(self, tmp_lib, plugin_repo):
        """A bundled driver registers as it lands; a plugin has to as well, or
        opening the project it arrived with logs 'class not found in registry'."""
        from openavc.core.plugin_loader import get_plugin_registry

        content = _zip_bytes({
            "project.avc": _valid_avc("hasplugin", plugins={"acme_widget": {"enabled": True}}),
            "plugins/acme_widget/__init__.py": self._PLUGIN_SRC,
        })
        await self._import(content, "hasplugin.zip")

        assert "acme_widget" in get_plugin_registry()

    async def test_a_plugin_that_will_not_load_says_so_instead(self, tmp_lib, plugin_repo):
        """Still on disk, so 'install it' stays wrong -- but silence would be
        wrong too. It gets its own sentence."""
        content = _zip_bytes({
            "project.avc": _valid_avc("badplugin", plugins={"acme_widget": {"enabled": True}}),
            "plugins/acme_widget/__init__.py": "raise RuntimeError('boom')\n",
        })
        result, installed, warnings = await self._import(content, "badplugin.zip")

        assert installed == ["acme_widget"]
        assert result["missing_plugins"] == []
        assert any("did not load" in w for w in warnings)
        assert not any("community repository" in w for w in warnings)

    async def test_a_plugin_the_bundle_never_carried_still_says_install_it(
        self, tmp_lib, plugin_repo
    ):
        """The original sentence is right for the case it was written for."""
        content = _zip_bytes({
            "project.avc": _valid_avc("noplugin", plugins={"acme_widget": {"enabled": True}}),
        })
        result, installed, warnings = await self._import(content, "noplugin.zip")

        assert installed == []
        assert [p["plugin_id"] for p in result["missing_plugins"]] == ["acme_widget"]
        assert any("community repository" in w for w in warnings)

    def test_the_export_leaves_python_bytecode_behind(self, plugin_repo):
        """A .pyc is stamped with the interpreter that wrote it. In a file
        whose whole purpose is to move to another machine, it is only weight."""
        pdir = plugin_repo / "acme_widget"
        (pdir / "__pycache__").mkdir(parents=True)
        (pdir / "__init__.py").write_text(self._PLUGIN_SRC, encoding="utf-8")
        (pdir / "__pycache__" / "__init__.cpython-312.pyc").write_bytes(b"\x00" * 64)

        packed = [name for name, _ in whole_project.plugin_files(
            [{"plugin_id": "acme_widget"}], plugin_repo
        )]
        assert packed == ["plugins/acme_widget/__init__.py"]


class TestBundledDriverIdDedup:
    def test_bundled_driver_does_not_clobber_existing_id(self, tmp_path, monkeypatch):
        from openavc.drivers.registry import _DRIVER_REGISTRY

        repo = tmp_path / "driver_repo"
        repo.mkdir()
        monkeypatch.setattr(plib, "_DRIVER_REPO_DIR", repo)
        monkeypatch.setitem(sys.modules, "openavc_driver_renamed", None)  # put back after

        existing = type("ExistingDriver", (), {"DRIVER_INFO": {"id": "dup_id"}})
        monkeypatch.setitem(_DRIVER_REGISTRY, "dup_id", existing)

        # A bundle file under a NEW name but declaring the already-registered id.
        renamed = (
            "from openavc.drivers.base import BaseDriver\n\n\n"
            "class NewDriver(BaseDriver):\n"
            "    async def send_command(self, command, params=None): ...\n"
            "    DRIVER_INFO = {'id': 'dup_id', 'name': 'New', 'transport': 'tcp'}\n"
        )
        with zipfile.ZipFile(io.BytesIO(_zip_bytes({"drivers/renamed.py": renamed}))) as zf:
            outcome = _install_bundled_drivers(zf)

        assert _DRIVER_REGISTRY["dup_id"] is existing  # not overwritten
        assert outcome.installed == [] and outcome.refused == {}
        assert not (repo / "renamed.py").exists()  # the colliding file never landed


class TestFindDriverFilesById:
    def test_resolves_by_declared_id_when_stem_differs(self, tmp_path, monkeypatch):
        """An uploaded driver keeps its original filename, so its stem can
        differ from its declared id. The export bundler must still find it
        (by declared id) — a stem-only match would drop it from the .zip and
        produce a broken handoff."""
        repo = tmp_path / "driver_repo"
        repo.mkdir()

        (repo / "uploaded_file.avcdriver").write_text(
            "id: acme_widget\nname: Acme\ntransport: tcp\n", encoding="utf-8"
        )
        deps = [{"driver_id": "acme_widget", "source": "community"}]
        found = whole_project.driver_files(deps, repo)
        assert found == [("uploaded_file.avcdriver", repo / "uploaded_file.avcdriver")]

    def test_skips_builtin_source(self, tmp_path, monkeypatch):
        repo = tmp_path / "driver_repo"
        repo.mkdir()

        (repo / "uploaded_file.avcdriver").write_text(
            "id: acme_widget\nname: Acme\ntransport: tcp\n", encoding="utf-8"
        )
        deps = [{"driver_id": "acme_widget", "source": "builtin"}]
        assert whole_project.driver_files(deps, repo) == []


@pytest.mark.parametrize("export_source", ["active", "library"])
@pytest.mark.parametrize("driver_format", ["python", "yaml"])
def test_export_import_carries_driver_companions(
    tmp_lib, tmp_path, monkeypatch, export_source, driver_format,
):
    """A fresh import can load the driver and retains its supporting files.

    Uploaded filenames can differ from declared IDs. YAML companions can
    also have their own declared names, and must land before driver loading.
    """
    import sys

    from openavc.drivers import registry

    monkeypatch.setattr(registry, "_DRIVER_REGISTRY", {})
    monkeypatch.setitem(sys.modules, "openavc_driver_uploaded", None)
    source = tmp_path / "source_drivers"
    source.mkdir()
    monkeypatch.setattr(plib, "_DRIVER_REPO_DIR", source)
    if driver_format == "python":
        files = {
            "uploaded.py": (
                "from openavc.drivers.base import BaseDriver\n"
                "class PortableDriver(BaseDriver):\n"
                "    async def send_command(self, command, params=None): ...\n"
                "    DRIVER_INFO = {'id': 'portable_widget', 'name': 'Portable Widget', "
                "'transport': 'tcp', 'commands': {}, 'state_variables': {}}\n"
            ),
            "uploaded_sim.py": "# Simulator companion\n",
            "uploaded_discovery.py": "# Discovery companion\n",
        }
    else:
        files = {
            "uploaded.avcdriver": (
                "id: portable_widget\nname: Portable Widget\ntransport: tcp\n"
                "commands:\n  power_on:\n    send: 'ON'\n"
                "discovery:\n  python: ./widget_probe_discovery.py\n"
            ),
            "widget_probe_discovery.py": "async def probe(ctx):\n    return None\n",
        }
    # As bytes: text mode writes \r\n on Windows, and the bundle carries the
    # bytes on disk.
    for name, content in files.items():
        (source / name).write_bytes(content.encode("utf-8"))
    # Other installed drivers, private helpers and notes do not travel.
    for name in ("unrelated.py", "unrelated_sim.py", "_helper.py", "notes.txt"):
        (source / name).write_bytes(b"# unrelated\n")
    data = json.loads(_valid_avc("portable"))
    data["devices"] = [{
        "id": "widget", "name": "Widget", "driver": "portable_widget", "config": {},
    }]
    dep = {"driver_id": "portable_widget", "source": "community"}
    data["driver_dependencies"] = [dep, dep]  # One archive member per file.
    _seed_project(tmp_lib, "portable", data)
    if export_source == "active":
        content, filename, _ = plib.export_active_project(tmp_lib / "portable/project.avc")
    else:
        content, filename, _ = plib.export_project("portable")
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert sorted(archive.namelist()) == sorted([
            "project.avc", *(f"drivers/{name}" for name in files),
        ])
        for name, expected in files.items():
            assert archive.read(f"drivers/{name}") == expected.encode("utf-8")

    destination = tmp_path / "fresh_drivers"
    monkeypatch.setattr(plib, "_DRIVER_REPO_DIR", destination)
    imported = import_project(content, filename, override_id="received")
    assert imported["installed_drivers"] == ["portable_widget"]
    assert imported["missing_drivers"] == []
    assert set(registry._DRIVER_REGISTRY) == {"portable_widget"}
    for name, expected in files.items():
        assert (destination / name).read_bytes() == expected.encode("utf-8")


class TestABadBodyIsARequestError:
    """A missing field is the caller's mistake, and the reply should say so.

    These four routes read the raw JSON and built their model by hand, so
    pydantic's ValidationError escaped as a 500 Internal Server Error naming
    nothing. `POST /api/project/open-from-library` with the wrong key was ten
    minutes of reading a traceback for what is one line of feedback: which
    field is missing.
    """

    def _client(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from openavc.api.routes import project as project_routes

        app = FastAPI()
        app.include_router(project_routes.router, prefix="/api")
        return TestClient(app)

    @pytest.mark.parametrize(
        "method,path,body,missing",
        [
            ("post", "/api/library", {}, "id"),
            ("post", "/api/project/open-from-library", {"project_id": "x"}, "library_id"),
            ("post", "/api/library/lobby/duplicate", {"new_id": "x"}, "new_name"),
        ],
    )
    def test_a_missing_field_is_422_and_is_named(self, method, path, body, missing):
        response = getattr(self._client(), method)(path, json=body)
        assert response.status_code == 422, response.text
        assert missing in response.text

    def test_a_body_that_is_not_an_object_is_also_422(self):
        """`Model(**body)` raised TypeError on this one, not ValidationError,
        so it stayed a 500 even after the validation half was fixed."""
        response = self._client().post("/api/project/open-from-library", json=["nope"])
        assert response.status_code == 422, response.text

    def test_a_good_body_still_reaches_the_handler(self, tmp_lib):
        """The guard above is worthless if the routes now reject everything.

        This one gets past validation and fails on the library lookup, which
        is the handler's own 404 rather than the request's.
        """
        response = self._client().post(
            "/api/library/nosuchproject/duplicate",
            json={"new_id": "copy", "new_name": "Copy"},
        )
        assert response.status_code == 404, response.text


class TestNestedAssetsSurviveEveryPath:
    """A nested asset is carried, not flattened, however the project moves.

    Save, duplicate and export always kept the folders; a template seed and a
    bundle import flattened onto the basename, so two assets with the same
    name in different folders landed on each other and one was lost. The rules
    now live in ``core/asset_tree.py``, one place, the way ``ui/`` has one.
    """

    NESTED = {
        "assets/rooms/plan.png": b"rooms plan",
        "assets/floors/plan.png": b"floors plan",
        "assets/logo.png": b"top level",
    }

    def test_bundle_import_keeps_the_folders(self, tmp_lib):
        files = {"project.avc": _valid_avc("nested"), **self.NESTED}
        import_project(_zip_bytes(files), "nested.zip")

        assets = tmp_lib / "nested" / "assets"
        assert (assets / "rooms" / "plan.png").read_bytes() == b"rooms plan"
        assert (assets / "floors" / "plan.png").read_bytes() == b"floors plan"
        assert (assets / "logo.png").read_bytes() == b"top level"
        # Flattened, these two would have collided at the top of the tree.
        assert not (assets / "plan.png").exists()

    def test_bundle_import_skips_an_asset_that_would_escape(self, tmp_lib, tmp_path):
        files = {
            "project.avc": _valid_avc("escapee"),
            "assets/../../escaped.png": b"nope",
            "assets/logo.png": b"fine",
        }
        import_project(_zip_bytes(files), "escapee.zip")

        assert (tmp_lib / "escapee" / "assets" / "logo.png").is_file()
        assert not (tmp_path / "escaped.png").exists()
        assert not (tmp_lib / "escaped.png").exists()

    def test_template_seed_keeps_the_folders(self, tmp_lib, tmp_path):
        bundle = tmp_path / "starter.zip"
        bundle.write_bytes(_zip_bytes({"project.avc": _valid_avc("starter"), **self.NESTED}))

        plib._seed_zip_to_library(bundle, "starter", tmp_lib)

        assets = tmp_lib / "starter" / "assets"
        assert (assets / "rooms" / "plan.png").read_bytes() == b"rooms plan"
        assert (assets / "floors" / "plan.png").read_bytes() == b"floors plan"
        assert not (assets / "plan.png").exists()

    def test_export_then_import_is_a_round_trip(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "src", sample_project_data)
        for rel, content in self.NESTED.items():
            target = tmp_lib / "src" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

        content, _filename, _mime = plib.export_project("src")
        import_project(content, "src.zip", override_id="round_trip")

        assets = tmp_lib / "round_trip" / "assets"
        assert (assets / "rooms" / "plan.png").read_bytes() == b"rooms plan"
        assert (assets / "floors" / "plan.png").read_bytes() == b"floors plan"
        assert (assets / "logo.png").read_bytes() == b"top level"


class TestAnArchiveBringsInOnlyWhatTheProjectCouldHold:
    """An import, a starter seed and a starter's bundled-driver refresh read a
    file name and a file type from an archive. Each takes the same name rule
    as the doors a person uses (``plain_file_in`` for a script, the driver
    file name rule for a driver) and the same asset types. A colon is refused
    on every platform, so these fail on any OS without it.
    """

    def test_bundle_import_leaves_out_an_asset_the_upload_would_refuse(self, tmp_lib):
        files = {
            "project.avc": _valid_avc("typed"),
            "assets/logo.png": b"image",
            "assets/page.html": b"<html></html>",
            "assets/old_backup.zip": b"PK",
        }
        import_project(_zip_bytes(files), "typed.zip")

        assets = tmp_lib / "typed" / "assets"
        assert sorted(p.name for p in assets.iterdir()) == ["logo.png"]

    def test_template_seed_leaves_out_a_script_named_for_another_drive(self, tmp_lib, tmp_path):
        bundle = tmp_path / "starter.zip"
        bundle.write_bytes(_zip_bytes({
            "project.avc": _valid_avc("starter"),
            "scripts/main.py": "OK = 1",
            "scripts/D:escape.py": "ESCAPE = 1",
        }))

        plib._seed_zip_to_library(bundle, "starter", tmp_lib)

        scripts = tmp_lib / "starter" / "scripts"
        assert sorted(p.name for p in scripts.iterdir()) == ["main.py"]

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="the stand-in file cannot be made on Windows: D:x.py names drive D:",
    )
    def test_a_superseded_starter_driver_named_for_another_drive_is_not_touched(
        self, tmp_path, monkeypatch,
    ):
        # On Windows driver_repo / "D:x.py" is a file on drive D:, which the
        # byte match would then delete. A POSIX file of that name stands in;
        # the name rule refuses the colon before it reaches the disk, so the
        # same answer holds on Windows.
        repo = tmp_path / "driver_repo"
        repo.mkdir()
        monkeypatch.setattr(plib, "_DRIVER_REPO_DIR", repo)
        (repo / "D:x.py").write_bytes(b"X = 1")
        old_bundle = tmp_path / "old.zip"
        old_bundle.write_bytes(_zip_bytes({"drivers/D:x.py": "X = 1"}))
        new_bundle = tmp_path / "new.zip"
        new_bundle.write_bytes(_zip_bytes({"project.avc": "{}"}))

        from openavc.core import project_drivers

        project_drivers.refresh_starter(old_bundle, new_bundle, repo)

        assert (repo / "D:x.py").read_bytes() == b"X = 1"

    def test_a_starter_driver_named_for_another_drive_is_not_installed(
        self, tmp_path, monkeypatch,
    ):
        from openavc.drivers import registry

        repo = tmp_path / "driver_repo"
        repo.mkdir()
        monkeypatch.setattr(plib, "_DRIVER_REPO_DIR", repo)
        monkeypatch.setattr(registry, "_DRIVER_REGISTRY", {k: v for k, v in registry._DRIVER_REGISTRY.items() if not k.startswith("acme")})
        monkeypatch.setitem(sys.modules, "openavc_driver_acme_widget", None)  # put back after
        bundle = _zip_bytes({
            "drivers/D:x.py": "X = 1",
            "drivers/acme_widget.py": (
                "from openavc.drivers.base import BaseDriver\n\n\n"
                "class AcmeWidget(BaseDriver):\n"
                "    async def send_command(self, command, params=None): ...\n"
                "    DRIVER_INFO = {'id': 'acme_widget', 'name': 'Acme', 'transport': 'tcp'}\n"
            ),
        })

        with zipfile.ZipFile(io.BytesIO(bundle)) as zf:
            outcome = _install_bundled_drivers(zf)

        assert outcome.installed == ["acme_widget"]
        assert sorted(p.name for p in repo.iterdir() if p.name != "__pycache__") == ["acme_widget.py"]


class TestReplaceInLibrary:
    """Saving a room you saved earlier.

    Save As prefills the running project's own id, so the button's commonest
    use answered "already exists" and left the dialog open: the ways through
    were a second copy under a new id or deleting the saved one first.
    """

    def _running(self, tmp_lib, name="Huddle 101"):
        """A running project with one script, one asset and one custom control."""
        scripts_dir = tmp_lib / "_live_scripts"
        scripts_dir.mkdir(exist_ok=True)
        (scripts_dir / "room.py").write_text("# new", encoding="utf-8")
        assets_dir = tmp_lib / "_live_assets"
        assets_dir.mkdir(exist_ok=True)
        (assets_dir / "logo.png").write_bytes(b"new logo")
        ui_dir = tmp_lib / "_live_ui"
        (ui_dir / "dial").mkdir(parents=True, exist_ok=True)
        (ui_dir / "dial" / "index.html").write_text("<b>new</b>", encoding="utf-8")
        return create_blank_project("huddle_101", name), scripts_dir, assets_dir, ui_dir

    def test_it_overwrites_and_keeps_the_id(self, tmp_lib, sample_project_data):
        sample_project_data["project"]["name"] = "Huddle 101 (old)"
        _seed_project(tmp_lib, "huddle_101", sample_project_data, {"gone.py": "# old"})
        project, scripts, assets, ui = self._running(tmp_lib)

        plib.replace_in_library(
            "huddle_101", project, scripts, "Huddle 101", "Finished",
            assets_dir=assets, ui_dir=ui,
        )

        saved = json.loads((tmp_lib / "huddle_101" / "project.avc").read_text(encoding="utf-8"))
        assert saved["project"]["id"] == "huddle_101"
        assert saved["project"]["name"] == "Huddle 101"
        assert saved["project"]["description"] == "Finished"
        # The whole tree is the running one, not a merge over the old one.
        assert (tmp_lib / "huddle_101" / "scripts" / "room.py").exists()
        assert not (tmp_lib / "huddle_101" / "scripts" / "gone.py").exists()
        assert (tmp_lib / "huddle_101" / "assets" / "logo.png").read_bytes() == b"new logo"
        assert (tmp_lib / "huddle_101" / "ui" / "dial" / "index.html").exists()

    def test_it_keeps_the_date_the_room_was_first_saved(self, tmp_lib, sample_project_data):
        sample_project_data["project"]["created"] = "2026-01-04T09:00:00"
        _seed_project(tmp_lib, "huddle_101", sample_project_data)
        project, scripts, assets, ui = self._running(tmp_lib)

        plib.replace_in_library("huddle_101", project, scripts, "Huddle 101", "")

        saved = json.loads((tmp_lib / "huddle_101" / "project.avc").read_text(encoding="utf-8"))
        assert saved["project"]["created"] == "2026-01-04T09:00:00"
        assert saved["project"]["modified"] != "2026-01-04T09:00:00"

    def test_it_refuses_when_there_is_nothing_to_replace(self, tmp_lib):
        project, scripts, assets, ui = self._running(tmp_lib)
        with pytest.raises(FileNotFoundError):
            plib.replace_in_library("never_saved", project, scripts, "Nope", "")

    def test_a_failure_part_way_leaves_the_saved_copy_alone(self, tmp_lib, sample_project_data):
        """A library entry is a tree, not a file: the new one is built beside
        the old one and swapped in, so a write that dies half way cannot leave
        a room half-overwritten."""
        sample_project_data["project"]["name"] = "Huddle 101 (old)"
        _seed_project(tmp_lib, "huddle_101", sample_project_data, {"keep.py": "# old"})
        project, scripts, assets, ui = self._running(tmp_lib)

        with patch.object(plib, "_copy_tree", side_effect=OSError("disk full")):
            with pytest.raises(OSError):
                plib.replace_in_library(
                    "huddle_101", project, scripts, "Huddle 101", "",
                    assets_dir=assets, ui_dir=ui,
                )

        saved = json.loads((tmp_lib / "huddle_101" / "project.avc").read_text(encoding="utf-8"))
        assert saved["project"]["name"] == "Huddle 101 (old)"
        assert (tmp_lib / "huddle_101" / "scripts" / "keep.py").exists()
        assert not (tmp_lib / "huddle_101" / "scripts" / "room.py").exists()

    def test_a_replace_in_flight_is_not_a_project(self, tmp_lib, sample_project_data):
        """The staging and rollback directories are dot-prefixed, and
        sanitize_id can never produce such a name."""
        _seed_project(tmp_lib, ".huddle_101.previous", sample_project_data)
        _seed_project(tmp_lib, "huddle_101", sample_project_data)
        assert [p["id"] for p in list_projects()] == ["huddle_101"]


class TestReplaceThatStopsPartWay:
    """A replace moves the saved copy aside, then renames the new one into
    its place. When that rename is refused and the saved copy cannot be put
    back either (a file held open by another program), or the server stops
    between the two, the saved copy is the room's only one in the library."""

    def _old_copy(self, tmp_lib, sample_project_data):
        sample_project_data["project"]["name"] = "Huddle 101 (old)"
        _seed_project(tmp_lib, "huddle_101", sample_project_data, {"keep.py": "# old"})

    def _old_name(self, folder: Path) -> str:
        return json.loads((folder / "project.avc").read_text(encoding="utf-8"))["project"]["name"]

    def test_a_saved_copy_that_cannot_be_put_back_is_kept_and_a_start_puts_it_back(self, tmp_lib, sample_project_data):
        self._old_copy(tmp_lib, sample_project_data)
        project, scripts, assets, ui = TestReplaceInLibrary()._running(tmp_lib)
        real_rename = Path.rename

        def refused_but_the_first(src, dst):
            if src.name != "huddle_101":
                raise PermissionError(13, "The file is in use by another process")
            return real_rename(src, dst)

        with patch.object(Path, "rename", refused_but_the_first):
            with pytest.raises(OSError):
                plib.replace_in_library("huddle_101", project, scripts, "Huddle 101", "")

        aside = tmp_lib / ".huddle_101.previous"
        assert self._old_name(aside) == "Huddle 101 (old)"
        assert (aside / "scripts" / "keep.py").exists()

        plib.clear_passing_folders()

        assert self._old_name(tmp_lib / "huddle_101") == "Huddle 101 (old)"
        assert [p["id"] for p in list_projects()] == ["huddle_101"]
        assert not aside.exists()

    def test_a_start_after_a_stop_between_the_renames_puts_the_saved_copy_back(self, tmp_lib, sample_project_data):
        sample_project_data["project"]["name"] = "Huddle 101 (old)"
        _seed_project(tmp_lib, ".huddle_101.previous", sample_project_data, {"keep.py": "# old"})
        _seed_project(tmp_lib, ".huddle_101.replacing", sample_project_data)

        plib.clear_passing_folders()

        assert self._old_name(tmp_lib / "huddle_101") == "Huddle 101 (old)"
        assert sorted(p.name for p in tmp_lib.iterdir()) == ["huddle_101"]

    def test_a_start_after_the_new_copy_arrived_removes_the_old_one(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, ".huddle_101.previous", sample_project_data)
        sample_project_data["project"]["name"] = "Huddle 101 (new)"
        _seed_project(tmp_lib, "huddle_101", sample_project_data)

        plib.clear_passing_folders()

        assert self._old_name(tmp_lib / "huddle_101") == "Huddle 101 (new)"
        assert sorted(p.name for p in tmp_lib.iterdir()) == ["huddle_101"]

    def test_the_new_copy_is_on_disk_before_the_saved_one_is_moved_aside(self, tmp_lib, sample_project_data):
        """Otherwise a power cut just after the swap can bring the new copy's
        scripts and files back empty, with the saved copy already removed."""
        self._old_copy(tmp_lib, sample_project_data)
        project, scripts, assets, ui = TestReplaceInLibrary()._running(tmp_lib)
        events: list[str] = []
        real_rename = Path.rename

        def renamed(src, dst):
            events.append(f"rename {src.name}")
            return real_rename(src, dst)

        with patch.object(plib, "flush_tree", lambda root: events.append(f"flush {root.name}")), \
                patch.object(Path, "rename", renamed):
            plib.replace_in_library("huddle_101", project, scripts, "Huddle 101", "", assets_dir=assets, ui_dir=ui)

        assert events[:2] == ["flush .huddle_101.replacing", "rename huddle_101"]


class TestReplaceRoute:
    """PUT /api/library/{id} — the door the Save to Library dialog presses."""

    def _client(self, tmp_lib, project):
        import asyncio
        from types import SimpleNamespace

        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from openavc.api.routes import project as project_routes

        live = tmp_lib / "_live" / "project.avc"
        live.parent.mkdir(parents=True, exist_ok=True)
        (live.parent / "scripts").mkdir(exist_ok=True)
        # The hold a library save takes (Engine.holding_project_files).
        files_hold = asyncio.Lock()
        engine = SimpleNamespace(project=project, project_path=live, holding_project_files=lambda: files_hold)
        app = FastAPI()
        app.include_router(project_routes.router, prefix="/api")
        with patch.object(project_routes, "_get_engine", return_value=engine):
            yield TestClient(app)

    def test_it_replaces_and_says_so(self, tmp_lib, sample_project_data):
        _seed_project(tmp_lib, "huddle_101", sample_project_data)
        project = create_blank_project("huddle_101", "Huddle 101")
        for client in self._client(tmp_lib, project):
            resp = client.put(
                "/api/library/huddle_101",
                json={"name": "Huddle 101", "description": "Finished"},
            )
            assert resp.status_code == 200, resp.text
            assert resp.json() == {"status": "replaced", "project_id": "huddle_101"}

        saved = json.loads((tmp_lib / "huddle_101" / "project.avc").read_text(encoding="utf-8"))
        assert saved["project"]["description"] == "Finished"

    def test_an_id_the_library_does_not_hold_is_a_404(self, tmp_lib):
        project = create_blank_project("nope", "Nope")
        for client in self._client(tmp_lib, project):
            resp = client.put("/api/library/nope", json={"name": "Nope"})
            assert resp.status_code == 404, resp.text
            assert "not found in library" in resp.json()["detail"]


# --- Replacing the live project replaces all of its file trees --------------


def _seed_live_trees(project_dir: Path) -> None:
    """Plant one file in each tree that belongs to the live project."""
    (project_dir / "assets").mkdir(parents=True, exist_ok=True)
    (project_dir / "assets" / "logo.png").write_bytes(b"\x89PNG stand-in")
    (project_dir / "ui" / "dial").mkdir(parents=True, exist_ok=True)
    (project_dir / "ui" / "dial" / "index.html").write_text("<p>a control</p>")
    (project_dir / "themes").mkdir(parents=True, exist_ok=True)
    (project_dir / "themes" / "house.json").write_text('{"id": "house"}')


def _live_tree_files(project_dir: Path) -> set[str]:
    return {
        str(f.relative_to(project_dir))
        for tree in project_unit.FILE_TREES
        for f in (project_dir / tree).rglob("*")
        if f.is_file()
    }


def test_opening_a_copy_swaps_in_its_trees_and_leaves_none_of_the_old(tmp_lib, tmp_path, sample_project_data):
    """Opening a saved project takes its files and leaves none of the old:
    its images, custom controls and themes."""
    project_dir = tmp_path / "projects" / "default"
    project_dir.mkdir(parents=True)
    _seed_live_trees(project_dir)
    assert _live_tree_files(project_dir)  # the fixture actually planted them
    _seed_project(tmp_lib, "other", sample_project_data)
    source = tmp_lib / "other"
    (source / "assets").mkdir(parents=True)
    (source / "assets" / "backdrop.jpg").write_bytes(b"jpg stand-in")
    (source / "themes").mkdir(parents=True)
    (source / "themes" / "night.json").write_text('{"id": "night"}')

    open_from_library("other", project_dir / "project.avc", "other", "Other")

    assert _live_tree_files(project_dir) == {
        str(Path("assets") / "backdrop.jpg"),
        str(Path("themes") / "night.json"),
    }


def test_opening_a_copy_with_no_trees_clears_the_live_ones(tmp_lib, tmp_path, sample_project_data):
    project_dir = tmp_path / "projects" / "default"
    project_dir.mkdir(parents=True)
    _seed_live_trees(project_dir)
    _seed_project(tmp_lib, "bare", sample_project_data)

    open_from_library("bare", project_dir / "project.avc", "bare", "Bare")

    assert _live_tree_files(project_dir) == set()


def test_an_export_copies_a_driver_file_byte_for_byte(tmp_path, monkeypatch):
    """A driver file goes into the bundle as the bytes on disk, whatever
    encoding its text is in: here latin-1, as its own coding line says."""
    driver = tmp_path / "acme_widget.py"
    content = b"# -*- coding: latin-1 -*-\nNAME = 'Acme Caf\xe9'\n"
    driver.write_bytes(content)
    monkeypatch.setattr(whole_project, "driver_files", lambda _deps, _repo: [("acme_widget.py", driver)])
    data = {"project": {"id": "acme", "name": "Acme"}, "driver_dependencies": ["acme_widget"]}
    payload = plib._bundle_bytes(data, {}, tmp_path / "acme")
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        assert zf.read("drivers/acme_widget.py") == content
