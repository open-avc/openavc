"""
REST API endpoints for plugin management.

Management endpoints require programmer auth (same as device management).
Static plugin assets served for iframe / audio / image loads are on the open
router — see the comment above `open_router` below.
"""

import re
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPBasicCredentials

from openavc.api import auth as _auth
from openavc.api.auth import (
    _basic as _auth_basic,
    basic_credentials,
    programmer_auth_satisfied,
    require_programmer_auth,
)
from openavc.api.errors import api_error as _api_error
from openavc.api.host_policy import EndpointPolicy, ProgrammerRoute, RenderRoute, admitted_category, endpoint_policy
from openavc.api.programmer_reply import programmer_reply
from openavc.core.host_policy import HostCategory
from openavc.api.static_files import serve_static_file
from openavc.core.plugin_extension_rules import plugin_namespace
from openavc.core.plugin_config import (
    config_problems_added,
    config_save_applied,
    missing_required_answer,
    missing_required_for_plugin,
    missing_required_warning,
    validate_config_for_plugin,
    with_plugin_defaults,
)
from openavc.core import plugin_enable, plugin_outcome
from openavc.core.plugin_catalogs import NotItsCatalogError
from openavc.core.plugin_stop import REMOVED
from openavc.core.system_plugins import PartOfSystemError
from openavc.utils.community_integrity import CommunityArtifactError
from openavc.utils.logger import get_logger
from openavc.utils.outbound import internet_failure

log = get_logger(__name__)

# Context-action names: plain identifiers, optionally dashed. Everything the
# IDE emits (declared context_actions ids, matrix route/unroute, preset
# actions) matches; event-name splicing does not.
_ACTION_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")

router = APIRouter(route_class=ProgrammerRoute, prefix="/api", dependencies=[Depends(require_programmer_auth)])
# Open router — for static plugin assets (HTML/JS/CSS/images/audio) that the
# panel runtime fetches as iframe src or media src. Browser resource loads
# can't attach Authorization headers, so requiring auth here just produces a
# native HTTP Basic dialog inside the panel iframe. The handler hardens
# against path traversal, blocks symlinks, and serves unknown extensions as
# application/octet-stream, so opening these is the same security shape as
# /api/projects/{id}/assets/* (also open).
open_router = APIRouter(route_class=RenderRoute, prefix="/api")

# Non-erroring Basic scheme: lets an open-router handler read credentials when
# present without forcing a 401 (which would summon the browser's native dialog
# on an unauthenticated panel). Imported rather than built here: this module
# used to construct its own `HTTPBasic`, which decodes ASCII, so a password
# with an accent in it reached this door as no credentials at all.
_basic = _auth_basic

_engine = None


def set_engine(engine) -> None:
    global _engine
    _engine = engine


def _get_engine():
    if _engine is None:
        raise HTTPException(status_code=503, detail="Engine not started")
    return _engine



# ──── List / Detail ────


def _project_plugins(engine):
    """The running project's plugin entries, or None with no project."""
    return engine.project.plugins if engine.project else None


def _shown(engine, listed: dict[str, Any]) -> dict[str, Any]:
    """A listed plugin as the Programmer shows it: whether the project turns
    it on, and, for one that is installed, why it may not be uninstalled now
    when it may not (the installer's rule, ``with_removal``)."""
    from openavc.core.plugin_installer import with_removal

    shown = plugin_enable.with_switch(engine.project, listed)
    return with_removal(shown, _project_plugins(engine)) if shown.get("installed") else shown


@router.get("/plugins")
@programmer_reply
async def list_plugins() -> dict[str, Any]:
    """List all plugins (installed, missing, incompatible, or installed with
    code that did not load) with status, whether the project turns each on,
    and why an installed one may not be uninstalled now."""
    engine = _get_engine()
    return {"plugins": [_shown(engine, p) for p in engine.plugin_loader.list_plugins()]}


# ──── Browse / Install / Uninstall ────
# These static paths MUST be defined before /plugins/{plugin_id}
# so FastAPI doesn't match "browse", "installed" as a plugin_id.


@router.get("/plugins/browse")
async def browse_plugins(refresh: bool = False) -> dict[str, Any]:
    """The plugins every plugin catalog lists, each naming its catalog, and
    the catalogs themselves (cached; ``refresh`` fetches them now)."""
    from openavc.core.plugin_browse import browse_catalogs

    return await browse_catalogs(force=refresh)


@router.get("/plugins/updates")
async def plugin_updates(refresh: bool = False) -> dict[str, Any]:
    """Each installed plugin with a newer version in the catalog it came
    from, and what that version needs that this system lacks (cached
    catalogs; ``refresh`` fetches them now)."""
    from openavc.core.plugin_updates import available

    return await available(force=refresh)


@router.get("/plugins/capability-words")
async def capability_words() -> dict[str, Any]:
    """Each capability a plugin can declare and the words the Programmer
    shows for it, in the capability table's order."""
    from openavc.core.plugin_capabilities import CAPABILITIES

    return {"capabilities": [{"name": c.name, "words": c.words} for c in CAPABILITIES]}


@router.get("/plugins/installed")
@programmer_reply
async def list_installed() -> dict[str, Any]:
    """List all installed plugins in plugin_repo/, each with why it may not
    be uninstalled now when it may not."""
    from openavc.core.plugin_installer import list_installed_plugins, with_removal

    project_plugins = _project_plugins(_get_engine())
    return {"plugins": [with_removal(item, project_plugins) for item in list_installed_plugins()]}


# Open router (no auth): the panel runtime fetches this on every load to learn
# each plugin panel-element's sandbox permissions before the first render. The
# room panel holds no programmer credential (the panel gate admits it), so
# requiring auth here returns 401 WWW-Authenticate: Basic to a standalone panel,
# which makes the browser pop its native HTTP Basic dialog (an unfillable
# username/password prompt). The payload
# is read-only UI metadata — the same security shape as the plugin panel/files
# assets already on the open router. Registered before the protected
# /plugins/{plugin_id}, and the open router is mounted first, so "extensions" is
# never matched as a plugin_id.
@open_router.get("/plugins/extensions")
async def get_all_extensions() -> dict[str, Any]:
    """Get all UI extensions from running plugins."""
    engine = _get_engine()
    return {"extensions": engine.plugin_loader.get_all_extensions()}


@router.get("/plugins/macro-actions")
async def get_all_macro_actions() -> dict[str, Any]:
    """Get all macro actions registered by running plugins.

    Used by the macro builder to populate the action picker with plugin actions.
    """
    engine = _get_engine()
    return {"actions": engine.plugin_loader.get_all_macro_actions()}


@router.get("/plugins/script-api")
async def get_all_script_api() -> dict[str, Any]:
    """Get all SCRIPT_API methods registered by running plugins.

    Used by the script editor to power autocomplete and hover docs for
    `openavc.plugins.<plugin_id>.<method>(...)` calls.
    """
    engine = _get_engine()
    return {"methods": engine.plugin_loader.get_all_script_api()}


# ──── Plugin Static Files ────


def _serve_plugin_file(plugin_id: str, subdir: str, file_path: str, request: Request):
    """Shared helper: serve a static file from a plugin directory subtree.

    The guards and the content-type table live in ``api/static_files.py`` —
    the project's ``ui/`` tree serves author-supplied files the same way and
    the two must not drift. That includes the revalidate header: a plugin
    update replaces these files at the same URLs, and a panel that is already
    open must not go on running the version it loaded before the update.
    """
    from openavc.config import get_config
    from openavc.core.checked_names import checked_plugin_id

    # The id becomes a directory name below, and the containment check in
    # serve_static_file is against that directory. An id that is not a plain
    # plugin id names nothing this route may serve.
    checked = checked_plugin_id(plugin_id)
    if checked is None:
        raise HTTPException(status_code=404, detail="Plugin not found")

    config = get_config()
    base_dir = Path(config.plugin_repo_path) / checked
    if subdir:
        base_dir = base_dir / subdir
    return serve_static_file(base_dir, file_path, no_cache=True, request=request)


@open_router.get("/plugins/{plugin_id}/panel/{file_path:path}")
async def serve_plugin_panel_file(plugin_id: str, file_path: str, request: Request):
    """Serve static files from a plugin's panel/ directory for iframe rendering."""
    return _serve_plugin_file(plugin_id, "panel", file_path, request)


@open_router.get("/plugins/{plugin_id}/files/{file_path:path}")
async def serve_plugin_file(plugin_id: str, file_path: str, request: Request):
    """Serve any static file from inside a plugin's directory.

    Used for plugin-bundled assets (sound libraries, images, fonts,
    JSON data, etc.) that need to be fetched by the panel runtime.
    Path traversal and symlinks are rejected. Unknown extensions are
    served as application/octet-stream so browsers won't auto-execute
    unexpected file types.
    """
    return _serve_plugin_file(plugin_id, "", file_path, request)


# ──── Detail (dynamic path — must come after all static /plugins/* routes) ────


@router.get("/plugins/{plugin_id}")
@programmer_reply
async def get_plugin(plugin_id: str) -> dict[str, Any]:
    """Get detailed plugin info."""
    engine = _get_engine()
    info = engine.plugin_loader.get_plugin_info(plugin_id)
    if info is None:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")
    return _shown(engine, info)


# ──── Enable / Disable ────


@router.post("/plugins/{plugin_id}/enable")
@programmer_reply
async def enable_plugin(plugin_id: str) -> dict[str, Any]:
    """Enable a plugin. Builds default config if first time."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY

    plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
    if plugin_class is None:
        failed = engine.plugin_loader.get_plugin_info(plugin_id) or {}
        if failed.get("status") == plugin_outcome.LOAD_FAILED:
            raise HTTPException(status_code=409, detail=plugin_outcome.enable_refusal(plugin_id, failed["error"]))
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not installed")

    # The change first, and its reconcile starts the plugin; a start that
    # failed is then saved as turned off (core/plugin_enable.py).
    outcome = await engine.apply_project_edit(plugin_enable.turn_on(plugin_id, plugin_class))
    success = await plugin_enable.started(engine, plugin_id, outcome)

    return {
        "status": "enabled" if success else "error",
        "plugin_id": plugin_id,
        "config": plugin_enable.entry_config(engine, plugin_id),
    }


@router.post("/plugins/{plugin_id}/disable")
async def disable_plugin(plugin_id: str) -> dict[str, Any]:
    """Disable a plugin (config preserved)."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    def mutate(project):
        if plugin_id not in project.plugins:
            raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not in project")
        project.plugins[plugin_id].enabled = False

    # The plugins-section reconcile stops the running plugin.
    await engine.apply_project_edit(mutate)

    return {"status": "disabled", "plugin_id": plugin_id}


# ──── Configuration ────


@router.get("/plugins/{plugin_id}/config")
async def get_plugin_config(plugin_id: str) -> dict[str, Any]:
    """Get plugin configuration."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    entry = engine.project.plugins.get(plugin_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not in project")

    from openavc.core.device_logins import plugin_logins_waiting

    # The config as the plugin runs with it, before its logins: each setting
    # the saved config holds no value for (one a plugin update added) at its
    # default, which the next save writes. A login the project marks as saved
    # on this system holds the marker here, never the login
    # (core/device_logins). needs_login names the ones this system does not
    # have, which the form asks for instead. The required settings still
    # unset are the page's "Needs: ..." line.
    config = with_plugin_defaults(plugin_id, entry.config)
    return {
        "plugin_id": plugin_id,
        "config": config,
        "needs_login": plugin_logins_waiting(plugin_id, config, engine.device_logins),
        **missing_required_answer(missing_required_for_plugin(plugin_id, config)),
    }


@router.put("/plugins/{plugin_id}/config")
async def update_plugin_config(plugin_id: str, request: Request) -> dict[str, Any]:
    """Update plugin configuration. The project change that saves it hands
    it to the running plugin, hot or by a restart (or starts a plugin turned
    on but stopped), so a change that is refused or not saved leaves the
    plugin on the config the project holds."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    if plugin_id not in engine.project.plugins:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not in project")

    new_config = await request.json()
    if not isinstance(new_config, dict):
        raise HTTPException(status_code=400, detail="Plugin config must be a JSON object")

    # Same CONFIG_SCHEMA validation the cloud AI path applies. Wrong types
    # are rejected; required fields that aren't set yet only warn — the
    # config form saves incrementally during first-time setup, so a
    # partially-filled config must persist (the plugin just can't start
    # until it's complete).
    err = validate_config_for_plugin(plugin_id, new_config)
    if err:
        raise HTTPException(status_code=400, detail=err)
    # The plugin's own judgement: refuse what this save adds, keep and
    # report what the stored config already carried.
    added, kept = config_problems_added(
        plugin_id, new_config, engine.project.plugins[plugin_id].config,
    )
    if added:
        raise HTTPException(status_code=400, detail=" ".join(added))
    missing = missing_required_for_plugin(plugin_id, new_config)

    def mutate(project):
        if plugin_id not in project.plugins:
            raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not in project")
        project.plugins[plugin_id].config = new_config

    applied = config_save_applied(
        await engine.apply_project_edit(mutate), plugin_id, engine.plugin_loader,
    )

    result: dict[str, Any] = {"status": "updated", "plugin_id": plugin_id, "applied": applied}
    if kept:
        result["config_problems"] = kept
    if missing:
        # The IDE tells "setup still in progress" (its page says what is
        # missing) from a real restart failure by missing_required.
        result.update(missing_required_answer(missing))
        result["warning"] = missing_required_warning(plugin_id, missing)
    elif applied == "start_failed":
        result["warning"] = (
            f"Config saved, but plugin '{plugin_id}' failed to start with it "
            f"and is stopped. Check the config values and plugin logs."
        )
    return result


@router.delete("/plugins/{plugin_id}/config")
async def remove_plugin_config(plugin_id: str) -> dict[str, Any]:
    """Remove a plugin's reference (config + enabled flag) from the project.

    This is how a project drops a plugin that isn't installed — the
    missing-plugin banner's "Remove Plugin Config" — without having to
    install it first. Works for installed plugins too: a running plugin is
    stopped before its entry is removed. Plugin files and persistent data
    are untouched; use DELETE /plugins/{plugin_id} to uninstall.
    """
    engine = _get_engine()
    if not engine.project or plugin_id not in engine.project.plugins:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not in project")

    def mutate(project):
        if plugin_id not in project.plugins:
            raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not in project")
        del project.plugins[plugin_id]
        project.plugin_dependencies = [
            d for d in project.plugin_dependencies
            if d.plugin_id != plugin_id
        ]

    # The plugins-section reconcile stops a running plugin and drops its
    # missing/incompatible tracking + broadcast state keys, and the revision
    # bump 409s an open editor's stale full-project PUT instead of letting it
    # restore the entry. A change that was not applied is answered by the
    # server's own handler (main.py).
    await engine.apply_project_edit(mutate)
    return {"status": "removed", "plugin_id": plugin_id}


# ──── Health ────


@router.get("/plugins/{plugin_id}/health")
@programmer_reply
async def get_plugin_health(plugin_id: str) -> dict[str, Any]:
    """Get plugin health check result."""
    engine = _get_engine()
    return await engine.plugin_loader.get_health(plugin_id)


# ──── Activate After Install ────


@router.post("/plugins/{plugin_id}/activate")
@programmer_reply
async def activate_plugin(plugin_id: str) -> dict[str, Any]:
    """Activate a previously-missing plugin after install."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    # Re-scan to pick up newly installed plugins
    engine.plugin_loader.scan_plugins()

    # Get saved config
    entry = engine.project.plugins.get(plugin_id)
    config = entry.config if entry else {}

    result = await engine.plugin_loader.activate_plugin(plugin_id, config)
    return result


# ──── Validation ────


@router.get("/project/validate-plugins")
async def validate_plugins() -> dict[str, Any]:
    """Return available/missing/incompatible plugins."""
    engine = _get_engine()
    if not engine.project:
        raise HTTPException(status_code=503, detail="No project loaded")

    plugins_dict = {
        pid: pc.model_dump() if hasattr(pc, "model_dump") else pc
        for pid, pc in engine.project.plugins.items()
    }
    return engine.plugin_loader.validate_plugins(plugins_dict)


@router.post("/plugins/{plugin_id}/context-action/{action_id}")
async def emit_context_action(plugin_id: str, action_id: str, request: Request) -> dict[str, Any]:
    """Emit a context action event for a plugin."""
    engine = _get_engine()

    # Only plugins in the project can receive action events — an arbitrary
    # id would let one session emit into any plugin namespace it invents.
    if not engine.project or plugin_id not in engine.project.plugins:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not in project")

    # Action names are plain identifiers (declared context_actions, matrix
    # route/unroute, preset actions all match); anything else would splice
    # extra segments into the event name.
    if not _ACTION_ID_RE.fullmatch(action_id):
        raise HTTPException(status_code=400, detail=(
            f"The plugin names this action '{action_id}', which is not an action name: a name "
            "starts with a letter, followed only by letters, digits, '_' or '-'. Ask the "
            "plugin's author to correct it."
        ))

    # Build payload from request body (if any). Event payloads are dicts
    # everywhere in the runtime — a non-dict body would make every
    # subscriber (triggers, scripts, the plugin itself) throw instead of run.
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Action payload must be a JSON object")

    # Emit as plugin event: plugin.<id>.action.<action_id>
    event = f"{plugin_namespace(plugin_id)}action.{action_id}"
    await engine.events.emit(event, payload)

    return {"status": "emitted", "event": event}


async def _install_body(request: Request) -> dict[str, Any]:
    """The JSON body of an install/update request, or {} when there isn't one.

    `request.json()` raises on an absent or malformed body, which used to
    escape as a 500 with a stack trace — and it raised BEFORE the endpoint's
    own `422 file_url is required` could fire, so that 422 was unreachable for
    exactly the case it was written for. Swallowing the parse error here lets
    the endpoint answer with its own message.
    """
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


@router.post("/plugins/{plugin_id}/install")
@programmer_reply
async def install_plugin_endpoint(plugin_id: str, request: Request) -> dict[str, Any]:
    """Install a plugin from the plugin catalog its ``file_url`` names."""
    from openavc.core.plugin_installer import install_plugin

    file_url = (await _install_body(request)).get("file_url")
    if not file_url:
        raise HTTPException(status_code=422, detail="file_url is required")

    try:
        result = await install_plugin(plugin_id, file_url)
        return result
    except httpx.HTTPStatusError as e:
        # The catalog URL resolved to something that isn't there (a stale entry,
        # a moved file, a typo). Same reasoning as the CommunityArtifactError
        # branch below: the request was fine, the upstream wasn't — and the
        # useful part is which URL and what it said, not a blanket failure.
        raise _api_error(
            502,
            f"Could not fetch plugin '{plugin_id}' from {e.request.url}: "
            f"upstream returned {e.response.status_code}",
            e,
        )
    except CommunityArtifactError as e:
        # The download didn't match the published manifest. 502, not 500: the
        # request was fine, the upstream served something else. The message
        # names the offending file, which is the only useful thing here.
        raise _api_error(502, str(e), e)
    except ValueError as e:
        # Validation failures (bad id, non-catalog URL, unsafe dependency) and
        # the already-installed conflict all raise ValueError; surface the
        # actual reason rather than a blanket "already installed".
        if "already installed" in str(e) or isinstance(e, PartOfSystemError):
            raise _api_error(409, str(e), e)
        raise _api_error(400, str(e), e)
    except httpx.RequestError as e:
        # The download never arrived. A certificate or proxy refusal says so.
        raise _api_error(
            502,
            internet_failure(e, "raw.githubusercontent.com")
            or f"Could not download plugin '{plugin_id}'. Check that this system can reach the internet.",
            e,
        )
    except Exception as e:
        raise _api_error(500, f"Failed to install plugin '{plugin_id}'", e)


@router.post("/plugins/{plugin_id}/update")
@programmer_reply
async def update_plugin_endpoint(plugin_id: str, request: Request) -> dict[str, Any]:
    """Update an installed plugin to a newer version, preserving config. The
    installer's update stops a running plugin and starts it again, keeping
    the working version until the new one has started
    (core/plugin_update.py)."""
    from openavc.core.plugin_update import update_plugin

    file_url = (await _install_body(request)).get("file_url")
    if not file_url:
        raise HTTPException(status_code=422, detail="file_url is required")

    engine = _get_engine()

    try:
        return await update_plugin(plugin_id, file_url, plugin_enable.UpdateRun(engine, plugin_id))
    except (PartOfSystemError, NotItsCatalogError) as e:
        raise _api_error(409, str(e), e)
    except ValueError as e:
        # Not installed, or an address that is no plugin catalog's.
        raise _api_error(404 if "is not installed" in str(e) else 400, str(e), e)
    except Exception as e:
        raise _api_error(500, f"Failed to update plugin '{plugin_id}'", e)


@router.post("/plugins/{plugin_id}/retry-dependencies")
@programmer_reply
async def retry_plugin_dependencies_endpoint(plugin_id: str) -> dict[str, Any]:
    """Install an installed plugin's dependencies again, and nothing else:
    answered as an install is, with what still needs attention. A plugin the
    project turns on whose code loads now is listed ready to enable."""
    from openavc.core.plugin_installer import retry_dependencies

    loader = _get_engine().plugin_loader
    did_not_load = loader.get_plugin_status(plugin_id) == plugin_outcome.LOAD_FAILED
    try:
        answer = await retry_dependencies(plugin_id)
    except ValueError as e:
        raise _api_error(404 if "is not installed" in str(e) else 400, str(e), e)
    except Exception as e:
        raise _api_error(500, f"Failed to install the dependencies of plugin '{plugin_id}'", e)
    if did_not_load and answer["status"] == "installed":
        # Its code loads now, and a plugin whose code did not load never ran:
        # what the loader kept about it is stale, and forgotten.
        loader.remove_plugin_tracking(plugin_id)
    return answer


@router.get("/plugins/{plugin_id}/data-info")
async def get_plugin_data_info_endpoint(plugin_id: str) -> dict[str, Any]:
    """Return whether the plugin has a persistent data directory and its size.

    Used by the IDE uninstall dialog to show a "discard X MB of plugin data?"
    prompt with an accurate size.
    """
    from openavc.core.plugin_installer import get_plugin_data_info

    try:
        return get_plugin_data_info(plugin_id)
    except ValueError as e:
        raise _api_error(422, f"Invalid plugin id '{plugin_id}'", e)


# Open router (no auth) so a standalone room panel can fetch it without a 401 —
# a 401 here would pop the browser's native Basic dialog. A full plugin token is
# still only minted for an authenticated caller; a panel the panel gate admits
# gets a panel-scoped token that the /ext/* guard honors only for routes the
# plugin declared panel-reachable (or an empty token when it declared none), so
# the rest of the plugin's ext surface stays programmer-only. A panel the gate
# refuses gets the empty token: this is what reaches a camera feed, and a
# device that is still waiting for approval must not get one.
def _token_host_category(scope):
    admitted = admitted_category(scope)
    if admitted is not None:
        return admitted
    request = Request(scope)
    return (HostCategory.PROGRAMMER
            if _auth.programmer_authority(request, basic_credentials(request), refresh_session=False)
            is not None else HostCategory.PANEL)


@open_router.get("/plugins/{plugin_id}/ext-token")
@endpoint_policy(EndpointPolicy(_token_host_category))
async def get_plugin_ext_token(
    plugin_id: str,
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(_basic),
) -> dict[str, Any]:
    """Mint a short-lived, plugin-scoped token for the plugin's panel iframe.

    The panel runtime fetches this and hands it to the plugin iframe via
    `openavc:init.ext_token`; the iframe presents it to the plugin's
    `/api/plugins/{id}/ext/*` routes, which can't otherwise carry programmer
    credentials.

    - Open instance (no auth): empty token, `auth_required: false`.
    - Claimed instance, authenticated caller (Programmer IDE, or a panel
      embedded in it): a full plugin token (`scope: "full"`).
    - Claimed instance, unauthenticated caller (standalone room panel): a
      panel-scoped token (`scope: "panel"`) when the plugin declared
      panel-reachable ext paths and the panel gate admits this caller (open
      mode, the box's own screen, a tunnel, or an approved panel cookie) —
      the guard only honors it for those routes. Otherwise an empty token
      with `auth_required: true` and a 200 — never a 401, so the browser
      stays quiet.
    """
    from openavc.api.panel_access import admit as admit_panel
    from openavc.api.plugin_ext import (
        auth_required,
        has_panel_paths,
        mint_panel_token,
        mint_plugin_token,
    )

    if not auth_required():
        return {"token": "", "expires_at": 0, "auth_required": False, "scope": ""}
    if programmer_auth_satisfied(request, credentials):
        token, expires_at = mint_plugin_token(plugin_id)
        return {
            "token": token,
            "expires_at": expires_at,
            "auth_required": True,
            "scope": "full",
        }
    admission = admit_panel(request, authenticated=False) if has_panel_paths(plugin_id) else None
    if admission is not None and admission.admitted:
        token, expires_at = mint_panel_token(plugin_id, admission)
        return {
            "token": token,
            "expires_at": expires_at,
            "auth_required": True,
            "scope": "panel",
        }
    return {"token": "", "expires_at": 0, "auth_required": True, "scope": ""}


def _refuse_uninstall(plugin_id: str, project_plugins) -> None:
    """Refuse (422) an uninstall the installer's rule does not allow, with
    its own sentence, which says what to do instead."""
    from openavc.core.plugin_installer import uninstall_refusal

    try:
        refusal = uninstall_refusal(plugin_id, project_plugins)
    except ValueError as e:  # an id that could not be a plugin's
        raise _api_error(422, f"Failed to uninstall plugin '{plugin_id}'", e)
    if refusal:
        raise HTTPException(status_code=422, detail=refusal)


@router.delete("/plugins/{plugin_id}")
async def uninstall_plugin_endpoint(
    plugin_id: str,
    remove_data: bool = False,
) -> dict[str, Any]:
    """Uninstall a plugin and remove it from the project.

    Query parameter `remove_data=true` also deletes the plugin's persistent
    data directory (sidecar binaries, cached state, etc.). Default is to
    keep it so a future reinstall doesn't need to re-download large assets.
    """
    from openavc.core.plugin_installer import uninstall_plugin

    engine = _get_engine()
    project_plugins = _project_plugins(engine)

    # Asked before anything stops: a plugin that may not go keeps running.
    _refuse_uninstall(plugin_id, project_plugins)
    try:
        # Stopped if running, and forgotten: its files go next, whether or
        # not the project has an entry for it.
        await engine.plugin_loader.stop_plugin(plugin_id, REMOVED)

        result = await uninstall_plugin(
            plugin_id, project_plugins, remove_data=remove_data
        )
    except ValueError as e:
        raise _api_error(422, f"Failed to uninstall plugin '{plugin_id}'", e)
    except Exception as e:
        raise _api_error(500, f"Failed to uninstall plugin '{plugin_id}'", e)

    # Remove from project file so it doesn't show as "missing" on restart.
    # The apply bumps the revision (a stale editor PUT would otherwise
    # silently restore the entry). A change that was not applied is answered
    # by the server's own handler (main.py).
    if engine.project and plugin_id in engine.project.plugins:
        def mutate(project):
            project.plugins.pop(plugin_id, None)
            project.plugin_dependencies = [
                d for d in project.plugin_dependencies
                if d.plugin_id != plugin_id
            ]

        await engine.apply_project_edit(mutate)

    return result
