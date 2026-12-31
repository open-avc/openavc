"""
OpenAVC REST API endpoints.

Aggregator module that imports domain-specific routers and exposes
the two top-level routers (open_router, router) for main.py to mount.
"""

from openavc.api.host_policy import ProgrammerRoute, PublicProgrammerRoute
from fastapi import APIRouter, Depends

import openavc.api._engine as _engine_mod
from openavc.api import panel_access as _panel_access
from openavc.api.auth import require_programmer_auth

from openavc.api.routes import ai_undo as _ai_undo_routes
from openavc.api.routes import audit as _audit_routes
from openavc.api.routes import auth as _auth_routes
from openavc.api.routes import cloud as _cloud_routes
from openavc.api.routes import cloud_backup_files as _cloud_backup_files_routes
from openavc.api.routes import cloud_backup_logins as _cloud_backup_logins_routes
from openavc.api.routes import color_lights as _color_lights_routes
from openavc.api.routes import command_files as _command_files_routes
from openavc.api.routes import devices as _devices_routes
from openavc.api.routes import driver_definitions as _driver_definitions_routes
from openavc.api.routes import driver_test as _driver_test_routes
from openavc.api.routes import drivers as _drivers_routes
from openavc.api.routes import events as _events_routes
from openavc.api.routes import host as _host_routes
from openavc.api.routes import ir_db as _ir_db_routes
from openavc.api.routes import isc as _isc_routes
from openavc.api.routes import macros as _macros_routes
from openavc.api.routes import page_issues as _page_issues_routes
from openavc.api.routes import problem_reports as _problem_reports_routes
from openavc.api.routes import project as _project_routes
from openavc.api.routes import python_drivers as _python_drivers_routes
from openavc.api.routes import driver_collections as _driver_collections_routes
from openavc.api.routes import saved_collections as _saved_collections_routes
from openavc.api.routes import saved_params as _saved_params_routes
from openavc.api.routes import push as _push_routes
from openavc.api.routes import scripts as _scripts_routes
from openavc.api.routes import settings_notice as _settings_notice_routes
from openavc.api.routes import setup as _setup_routes
from openavc.api.routes import simulation as _simulation_routes
from openavc.api.routes import system as _system_routes
from openavc.api.routes import tls as _tls_routes
from openavc.api.routes import ui_files as _ui_files_routes
from openavc.api.routes import updates as _updates_routes
from openavc.api.routes import variables as _variables_routes


def set_engine(engine) -> None:
    """Set the engine reference (called by main.py at startup)."""
    _engine_mod.set_engine(engine)


def __getattr__(name):
    """Backward compat for lazy imports from other modules."""
    if name == "_engine":
        return _engine_mod._engine
    if name == "CommunityDriverInstallRequest":
        from openavc.api.models import CommunityDriverInstallRequest
        return CommunityDriverInstallRequest
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# Open router — no auth required (status, health, setup/auth bootstrap)
open_router = APIRouter(route_class=PublicProgrammerRoute, prefix="/api")
# Protected router — requires programmer auth when configured
router = APIRouter(route_class=ProgrammerRoute, prefix="/api", dependencies=[Depends(require_programmer_auth)])

# Include domain routers (protected)
router.include_router(_variables_routes.router)
router.include_router(_macros_routes.router)
router.include_router(_events_routes.router)
router.include_router(_scripts_routes.router)
router.include_router(_devices_routes.router)
router.include_router(_command_files_routes.router)
router.include_router(_drivers_routes.router)
router.include_router(_driver_definitions_routes.router)
router.include_router(_driver_test_routes.router)
router.include_router(_python_drivers_routes.router)
router.include_router(_ir_db_routes.router)
router.include_router(_project_routes.router)
router.include_router(_ai_undo_routes.router)
router.include_router(_page_issues_routes.router)
router.include_router(_color_lights_routes.router)
router.include_router(_isc_routes.router)
router.include_router(_cloud_routes.router)
router.include_router(_cloud_backup_files_routes.router)
router.include_router(_cloud_backup_logins_routes.router)
router.include_router(_system_routes.router)
router.include_router(_settings_notice_routes.router)
router.include_router(_tls_routes.router)
router.include_router(_host_routes.router)
router.include_router(_updates_routes.router)
router.include_router(_simulation_routes.router)
router.include_router(_ui_files_routes.router)
router.include_router(_panel_access.router)
router.include_router(_audit_routes.router)
router.include_router(_problem_reports_routes.router)
router.include_router(_saved_params_routes.router)
router.include_router(_saved_collections_routes.router)
router.include_router(_driver_collections_routes.router)

# Include open (unauthenticated) sub-routers
open_router.include_router(_project_routes.open_router)
open_router.include_router(_panel_access.open_router)
open_router.include_router(_push_routes.open_router)
open_router.include_router(_setup_routes.open_router)
open_router.include_router(_system_routes.open_router)
open_router.include_router(_auth_routes.open_router)
open_router.include_router(_cloud_routes.open_router)
open_router.include_router(_tls_routes.open_router)
open_router.include_router(_ui_files_routes.open_router)

# Backward compat re-export (used by openavc.api.discovery)
install_community_driver = _drivers_routes.install_community_driver
