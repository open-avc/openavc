# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for OpenAVC server.

Bundles the Python server, all dependencies, frontends, drivers, themes,
and default project into a standalone directory.

Build: pyinstaller installer/openavc.spec
Output: dist/openavc/
"""

import importlib.util
import os
import sys
import sysconfig
from pathlib import Path
from PyInstaller.compat import PY3_BASE_MODULES
from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

# Project root (one level up from installer/)
PROJECT_ROOT = Path(SPECPATH).parent


def _load_driver_packages():
    """openavc/drivers/driver_packages.py, loaded by its path: importing it
    through the package would run the server's own imports at build time."""
    path = PROJECT_ROOT / 'openavc' / 'drivers' / 'driver_packages.py'
    found = importlib.util.spec_from_file_location('_openavc_driver_packages', path)
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    return module


driver_packages = _load_driver_packages()

# Collect data files: (source, dest_in_bundle)
datas = [
    (str(PROJECT_ROOT / 'openavc' / 'licenses'), 'openavc/licenses'),
    # Frontend builds
    (str(PROJECT_ROOT / 'openavc' / 'web' / 'panel'), 'openavc/web/panel'),
    (str(PROJECT_ROOT / 'openavc' / 'web' / 'programmer' / 'dist'), 'openavc/web/programmer/dist'),
    (str(PROJECT_ROOT / 'openavc' / 'web' / 'simulator' / 'dist'), 'openavc/web/simulator/dist'),
    # Simulator package (Python — runs as subprocess)
    (str(PROJECT_ROOT / 'openavc' / 'simulator'), 'openavc/simulator'),
    # Driver definitions (built-in YAML drivers)
    (str(PROJECT_ROOT / 'openavc' / 'drivers' / 'definitions'), 'openavc/drivers/definitions'),
    # Built-in starter project templates (project_library.ensure_starter_projects
    # seeds the project library from here on first run; it silently skips when
    # the directory is missing, so leaving this out ships an empty starter
    # library with no error)
    (str(PROJECT_ROOT / 'openavc' / 'templates'), 'openavc/templates'),
    # Note: driver_repo and plugin_repo are no longer bundled into _internal/.
    # Both live under the persistent data directory now (see system_config.py)
    # so user-installed community drivers and plugins survive uninstalls and
    # upgrades. The runtime creates them on first start.
    # Themes
    (str(PROJECT_ROOT / 'openavc' / 'themes'), 'openavc/themes'),
    # Clean starter project (not the dev project which may have cloud pairing,
    # assets, etc.). Lands at projects/default/, where the server's first
    # start reads it (system_config._SEED_PROJECT_CANDIDATES).
    (str(PROJECT_ROOT / 'openavc' / 'seed' / 'default'), 'projects/default'),
    # User templates
    (str(PROJECT_ROOT / 'user_templates'), 'user_templates'),
    # pyproject.toml (for version reading)
    (str(PROJECT_ROOT / 'pyproject.toml'), '.'),
]

# Filter out any source paths that don't exist
datas = [(src, dst) for src, dst in datas if os.path.exists(src)]

# Hidden imports that PyInstaller can't detect (dynamic imports in FastAPI, uvicorn, etc.)
hiddenimports = [
    # Driver-owned protocol and project-import libraries are loaded at runtime.
    'xknx',
    'pyzipper',
    # Community BACnet/IP drivers and simulators import this stack at runtime.
    'bacpypes3.app',
    'bacpypes3.ipv4.bvll',
    'bacpypes3.ipv4.service',
    'bacpypes3.local.device',
    'bacpypes3.local.networkport',
    'bacpypes3.local.analog',
    'bacpypes3.local.binary',
    'bacpypes3.local.multistate',
    # Uvicorn protocol implementations (loaded dynamically)
    'uvicorn.protocols.http.h11_impl',
    'uvicorn.protocols.http.httptools_impl',
    'uvicorn.protocols.websockets.websockets_impl',
    'uvicorn.lifespan.on',
    'uvicorn.lifespan.off',
    'uvicorn.loops.auto',
    'uvicorn.loops.asyncio',
    # FastAPI/Starlette dynamic imports
    'starlette.responses',
    'starlette.routing',
    'starlette.middleware',
    'starlette.middleware.cors',
    'starlette.middleware.base',
    'starlette.staticfiles',
    'starlette.exceptions',
    'starlette.formparsers',
    'multipart',
    'multipart.multipart',
    # Pydantic (uses dynamic model compilation)
    'pydantic',
    'pydantic.deprecated',
    'pydantic_core',
    'annotated_types',
    # Encoding support
    'encodings.idna',
    # A plugin's requirements are read with these when the build installs
    # them itself (pip is excluded below).
    'packaging.requirements',
    'packaging.specifiers',
    'packaging.markers',
    'packaging.version',
    'packaging.utils',
    'packaging.tags',
    # IANA tz database — zoneinfo loads it dynamically (cloud maintenance-window
    # timezones), so PyInstaller's static analysis misses it. Listing it here
    # makes the bundled hook-tzdata collect the data files into the frozen app.
    'tzdata',
    # Our server modules (some loaded dynamically)
    'openavc.main',
    'openavc.config',
    'openavc.system_config',
    'openavc.version',
    'openavc.cli_put_back',
    'openavc.core.engine',
    'openavc.core.state_store',
    'openavc.core.event_bus',
    'openavc.core.device_manager',
    'openavc.core.setup_actions',
    'openavc.core.macro_engine',
    'openavc.core.script_engine',
    'openavc.core.script_api',
    'openavc.core.trigger_engine',
    'openavc.core.isc',
    'openavc.core.plugin_api',
    'openavc.core.plugin_loader',
    'openavc.core.plugin_registry',
    'openavc.core.plugin_installer',
    'openavc.core.plugin_artifacts',
    'openavc.core.plugin_wheels',
    'openavc.core.plugin_requirements',
    'openavc.core.plugin_native_deps',
    'openavc.core.project_loader',
    'openavc.core.project_migration',
    'openavc.core.project_library',
    'openavc.transport.tcp',
    'openavc.transport.serial_transport',
    'openavc.transport.udp',
    'openavc.transport.device_names',
    'openavc.transport.multicast_listener',
    'openavc.transport.tcp_listener',
    'openavc.transport.udp_listener',
    'openavc.transport.http_listener',
    'openavc.transport.http_client',
    'openavc.transport.http_line',
    'openavc.transport.osc',
    'openavc.transport.osc_codec',
    'openavc.transport.ssh',
    'openavc.transport.ssh_identity',
    # The programs a transport runs, installed on appliance hardware (imported
    # inside Engine.start and the fault classifier).
    'openavc.system.os_programs',
    'openavc.system.firewall',
    'openavc.system.network',
    'openavc.system.address_safety_net',
    'openavc.transport.mqtt',
    'openavc.transport.snmp',
    'openavc.transport.snmp_codec',
    # GPIO: refused in words on Windows and macOS; the pin library is Linux's
    # alone and imported only at connect there.
    'openavc.transport.gpio',
    'openavc.transport.gpio_chips',
    'openavc.transport.gpio_faults',
    'openavc.transport.gpio_wire',
    'openavc.transport.frame_parsers',
    'openavc.transport.binary_helpers',
    'openavc.transport.wire_log',
    'openavc.transport.write_drain',
    'openavc.transport.handler_runs',
    'openavc.transport.endpoint',
    'openavc.transport.pacing',
    'openavc.transport.ir_codec',
    'openavc.transport.ir_render',
    'openavc.drivers.base',
    'openavc.drivers.actions',
    'openavc.drivers.configurable',
    'openavc.drivers.driver_loader',
    'openavc.drivers.registry',
    'openavc.discovery.engine',
    'openavc.discovery.network_scanner',
    'openavc.discovery.port_scanner',
    'openavc.discovery.snmp_scanner',
    'openavc.discovery.mdns_scanner',
    'openavc.discovery.ssdp_scanner',
    'openavc.discovery.amx_ddp_scanner',
    'openavc.discovery.tier_matcher',
    'openavc.discovery.community_index',
    'openavc.discovery.hints',
    'openavc.discovery.oui_database',
    'openavc.discovery.result',
    'openavc.discovery.probe_runner',
    'openavc.discovery.companion',
    'openavc.updater',
    'openavc.updater.checker',
    'openavc.updater.manager',
    'openavc.updater.backup',
    'openavc.updater.rollback',
    'openavc.updater.platform',
    'openavc.cloud.agent',
    'openavc.cloud.config',
    'openavc.cloud.crypto',
    'openavc.cloud.protocol',
    'openavc.cloud.handshake',
    'openavc.cloud.session',
    'openavc.cloud.sequencer',
    'openavc.cloud.heartbeat',
    'openavc.cloud.state_relay',
    'openavc.cloud.command_handler',
    'openavc.cloud.alert_monitor',
    'openavc.cloud.tunnel',
    'openavc.cloud.ai_tool_handler',
    'openavc.cloud.tools',
    'openavc.cloud.tools.project_tools',
    'openavc.cloud.tools.device_tools',
    'openavc.cloud.tools.driver_tools',
    'openavc.cloud.tools.catalog_tools',
    'openavc.cloud.tools.script_tools',
    'openavc.cloud.tools.custom_ui_tools',
    'openavc.cloud.tools.ui_tools',
    'openavc.cloud.tools.ui_bindings',
    'openavc.cloud.tools.ui_layouts',
    'openavc.cloud.tools.ui_lookups',
    'openavc.cloud.tools.ui_rewrites',
    'openavc.cloud.tools.ui_review',
    'openavc.cloud.tools.ui_simulate',
    'openavc.cloud.tools.plugin_tools',
    'openavc.cloud.tools.macro_tools',
    'openavc.cloud.tools.system_tools',
    'openavc.api.rest',
    'openavc.api.ws',
    'openavc.api.isc_ws',
    'openavc.api.discovery',
    'openavc.api.plugins',
    'openavc.api.assets',
    'openavc.api.themes',
    'openavc.api.auth',
    'openavc.api.models',
    'openavc.api.driver_catalog',
    # Every module under openavc/api/routes/ — keep this in step when adding one.
    'openavc.api.routes.auth',
    'openavc.api.routes.cloud',
    'openavc.api.routes.devices',
    'openavc.api.routes.driver_definitions',
    'openavc.api.routes.driver_test',
    'openavc.api.routes.drivers',
    'openavc.api.routes.host',
    'openavc.api.routes.ir_db',
    'openavc.api.routes.isc',
    'openavc.api.routes.macros',
    'openavc.api.routes.network',
    'openavc.api.routes.pair',
    'openavc.api.routes.project',
    'openavc.api.routes.push',
    'openavc.api.routes.python_drivers',
    'openavc.api.routes.root',
    'openavc.api.routes.scripts',
    'openavc.api.routes.setup',
    'openavc.api.routes.simulation',
    'openavc.api.routes.system',
    'openavc.api.routes.tls',
    'openavc.api.routes.updates',
    'openavc.api.routes.variables',
    'openavc.utils.logger',
    'openavc.utils.log_buffer',
    'openavc.middleware.rate_limit',
    # Simulator package (launched as subprocess via python -m openavc.simulator)
    'openavc.simulator',
    'openavc.simulator.server',
    'openavc.simulator.engine',
    'openavc.simulator.api',
    'openavc.simulator.base',
    'openavc.simulator.tcp_simulator',
    'openavc.simulator.http_simulator',
    'openavc.simulator.osc_simulator',
    'openavc.simulator.udp_simulator',
    'openavc.simulator.yaml_auto',
    'openavc.simulator.network_conditions',
    'openavc.simulator.scaffold',
    'openavc.simulator.validate',
    'openavc.simulator._runtime',
    # httptools (C extension, sometimes missed)
    'httptools',
    'httptools.parser',
    'httptools.parser.parser',
    # Serial (pyserial) — list_ports lazily imports a per-OS backend, so bundle
    # every platform's so a frozen build enumerates ports wherever it runs.
    'serial',
    'serial.tools',
    'serial.tools.list_ports',
    'serial.tools.list_ports_windows',
    'serial.tools.list_ports_posix',
    'serial.tools.list_ports_linux',
    'serial.tools.list_ports_osx',
    # croniter
    'croniter',
    # yaml
    'yaml',
    # aiohttp (simulator HTTP device servers)
    'aiohttp',
    'aiohttp.web',
    'aiohttp.web_app',
    'aiohttp.web_runner',
    # defusedxml
    'defusedxml',
    'defusedxml.ElementTree',
    # ifaddr (network interface detection for discovery)
    'ifaddr',
    # psutil (system metrics for cloud heartbeat)
    'psutil',
    # httpx
    'httpx',
    'httpcore',
    'h11',
    'anyio',
    'anyio._backends',
    'anyio._backends._asyncio',
    'sniffio',
    'certifi',
    # truststore (the OS certificate store for internet requests,
    # utils/outbound.py); its per-OS backends are imported by platform.
    'truststore',
    'truststore._api',
    'truststore._windows',
    'truststore._macos',
    'truststore._openssl',
    'truststore._ssl_constants',
    # gmqtt (MQTT transport) — imported lazily inside the transport, so list
    # every submodule so the frozen build bundles the whole client.
    'gmqtt',
    'gmqtt.client',
    'gmqtt.mqtt',
    'gmqtt.mqtt.connection',
    'gmqtt.mqtt.constants',
    'gmqtt.mqtt.handler',
    'gmqtt.mqtt.package',
    'gmqtt.mqtt.property',
    'gmqtt.mqtt.protocol',
    'gmqtt.mqtt.utils',
    'gmqtt.storage',
]

# Excludes: things we don't need in the bundle
excludes = sorted(driver_packages.FROZEN_BUILD_EXCLUDES) + [
    # Runtime CFFI uses prebuilt libraries through dlopen. Its optional C
    # compiler support would import setuptools' distutils, excluded above.
    'cffi._shimmed_dist_utils',
    'numpy',
    'scipy',
    'matplotlib',
    'pandas',
    'PIL',  # Pillow not needed at runtime
]

# Every package a driver may import ships whole (openavc/drivers/driver_packages.py).
# The analysis bundles only what the platform's own code imports, so a catalog
# driver that imports a part the platform never touches would install on
# Linux and fail to load here. XKNX's data-type registry, which imports its
# implementations dynamically, is one of them. The walk imports each package
# to find its modules, openavc included, so the project goes on its path.
sys.path.insert(0, str(PROJECT_ROOT))
promised_modules = sorted({
    name
    for package in sorted(driver_packages.DRIVER_PACKAGES)
    for name in collect_submodules(package, filter=driver_packages.promised_module)
})
# A package the walk could not import yields nothing, and the check after the
# analysis would pass it unseen.
_not_found = sorted(driver_packages.DRIVER_PACKAGES - set(promised_modules))
if _not_found:
    raise SystemExit(
        'The build could not find packages drivers may import '
        '(openavc/drivers/driver_packages.py): ' + ', '.join(_not_found)
    )
hiddenimports += promised_modules

# Every pure-Python module of the standard library ships too, but the parts the
# build leaves out (openavc/drivers/driver_packages.py). The analysis bundles
# only what each operating system's own code imports, so the Windows installer
# and the macOS app held different parts of it, and a driver importing a part
# only one of them held failed to load on the other. The interpreter's start-up
# modules (PY3_BASE_MODULES) always ship, in base_library.zip, which the
# analysis keeps apart from the modules it lists.
standard_library = [
    name
    for name in driver_packages.standard_library_modules(Path(sysconfig.get_paths()['stdlib']))
    if name.split('.')[0] not in PY3_BASE_MODULES
]
hiddenimports += standard_library

a = Analysis(
    [str(PROJECT_ROOT / 'openavc' / 'main.py')],
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)


def _bundled_modules(analysis):
    """Every module name in the bundle: its Python modules and packages, and
    its compiled ones, named by their path (``pkg/_ext.abi3.so``): extension
    modules, and the libraries a package loads itself (Cryptodome's)."""
    names = {entry[0] for entry in analysis.pure}
    for name, _path, _typecode in analysis.binaries:
        folder, _, file_name = name.replace('\\', '/').rpartition('/')
        names.add('.'.join([*filter(None, folder.split('/')), file_name.split('.')[0]]))
    return names


# A promised module the analysis could not bundle fails the build here, not on
# an integrator's machine when a driver imports it.
_left_out = sorted(set(promised_modules + standard_library) - _bundled_modules(a))
if _left_out:
    raise SystemExit(
        'The frozen build leaves out modules drivers may import '
        '(openavc/drivers/driver_packages.py): ' + ', '.join(_left_out)
    )

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='openavc-server',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,  # Console app (service runs headless)
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='openavc',
)
