"""THE rule for a port a plugin needs open in the host firewall, and who holds it.

A plugin that bundles a sidecar listens on ports the platform knows nothing
about. The Video Panel's MediaMTX binds **UDP 8189** for WebRTC media, and
neither installer covered it: Windows scopes its firewall rule to
``openavc-server.exe`` and the port belongs to ``mediamtx.exe``, while the Linux
helper only ever opened TCP. Every test of that feature ran loopback to
loopback, where no firewall is consulted, so nothing caught it -- the failure
lands on a real wall panel, and on Windows it lands silently, because a service
has no session for the firewall to prompt in.

So a plugin **declares** what it needs, in ``PLUGIN_INFO``:

    "network_ports": [
        {"port": 8189, "protocol": "udp", "reason": "WebRTC video to panels"},
    ]

Declared rather than requested at runtime, for a reason that is not style: the
Linux helper runs as ``ExecStartPre``, *before* the server exists, so it cannot
ask a running plugin anything. It reads what the last run left behind. That also
means a newly enabled plugin's port opens on the next service start on Linux,
which the caller is told rather than left to discover.

``reason`` is required and is not decoration -- it is what an administrator reads
in ``plugin_ports.json`` or a firewall rule comment when they find a port open
and want to know who asked for it. A port with no stated reason is one nobody
can safely close later.

What a valid declaration is, and the host ports none may name, is
``core/plugin_declarations.py``'s. This module decides which of a running
plugin's declared ports it is given: one that something on this server
already holds is refused (:class:`PluginPorts`). Three things hold a port:

* the server's own web listeners (:func:`web_ports`): the HTTP port, the HTTPS
  port while HTTPS is on, and 80 while Short URLs are on, as this process was
  started with. The Linux helper opens the same three from ``system.json``
  (``tests/test_firewall_sync.py`` holds the two together);
* a project device that sends its updates to the port (a push port,
  ``core/push_ports.py``), asked through the hook the engine sets;
* a plugin that started earlier.

The verdict is reached when the plugin starts and kept until it stops, like its
short guest address (core/plugin_routes.py): the plugin that started first is
the one whose listener has the port, and a port freed later does not reach a
listener that already failed to get it. A refused port is left out of what the
firewall opens for the plugin, the plugin keeps running, and its page says
which port, what holds it and what to do (``problems["network_ports"]``).

What the running plugins are given is the one list the firewall acts on
(:meth:`PluginPorts.entries`): written here for the Linux helper
(``installer/firewall-sync.sh``) and handed to :mod:`openavc.system.firewall`
on Windows. Neither applies the declaration rule again.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from openavc.core.plugin_declarations import network_ports_problem
from openavc.utils.fileio import atomic_write_text
from openavc.utils.logger import get_logger

# The loader's logger, which the plugin page's log filters on.
log = get_logger("openavc.core.plugin_loader")

#: The file the Linux firewall helper reads. Beside system.json in the data
#: directory, because that is the pair of files describing "what this instance
#: listens on" and the helper already reads the other one.
PORTS_FILENAME = "plugin_ports.json"

#: The subject of a refused port on the plugin's problem record.
PROBLEM_SUBJECT = "network_ports"

PortKey = tuple[int, str]

#: What the engine hands over: each port the project's devices send updates
#: to, with the names of the devices on it.
DevicePorts = Callable[[], dict[PortKey, list[str]]]


def validate_declaration(entries) -> tuple[bool, str]:
    """Check a ``network_ports`` declaration, returning (valid, error). The rule,
    and the ports no plugin may ask for, are
    ``plugin_declarations.network_ports_problem``'s."""
    problem = network_ports_problem(entries)
    return (False, problem) if problem else (True, "")


def declared_ports(plugin_class) -> list[dict]:
    """The validated declaration on a plugin class, or [] when it makes none."""
    info = getattr(plugin_class, "PLUGIN_INFO", None) or {}
    entries = info.get("network_ports") or []
    ok, _ = validate_declaration(entries)
    if not ok:
        return []
    return [
        {
            "port": e["port"],
            "protocol": e.get("protocol", "tcp"),
            "reason": e["reason"].strip(),
        }
        for e in entries
    ]


@dataclass(frozen=True)
class Holder:
    """What already uses a port, as the refused plugin's page says it."""

    #: Completes "Port 8080 (TCP) ...".
    says: str
    #: What the integrator can do about it.
    remedy: str

    def refusal(self, port: int, protocol: str) -> str:
        return (
            f"Port {port} ({protocol.upper()}) {self.says}, so this plugin cannot "
            f"use it. {self.remedy}"
        )


def _listed(names: list[str]) -> str:
    """``A``, ``A and B``, ``A, B and C``."""
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _moved_by_disabling(what: str) -> str:
    return (
        f"To move the port to this plugin, disable {what}, then disable and "
        "enable this plugin."
    )


def device_holder(names: list[str]) -> Holder:
    """Project devices that send their updates to the port."""
    listed = _listed(names)
    return Holder(
        f"is where OpenAVC receives updates from {listed}", _moved_by_disabling(listed),
    )


def plugin_holder(name: str) -> Holder:
    """A plugin that started earlier and was given the port."""
    return Holder(f"is already used by the plugin {name}", _moved_by_disabling(name))


def web_ports(
    *, http_port: int, https_port: int | None = None, short_urls: bool = False,
) -> dict[PortKey, Holder]:
    """The ports the server's web listeners hold: ``http_port`` always,
    ``https_port`` when HTTPS is on (None when it is off), 80 when Short URLs
    are on. The HTTP port is held whether or not HTTPS redirects from it, as
    the Linux helper opens it either way. A port that is two of them is said
    as the HTTP port, then the HTTPS port."""
    held: dict[PortKey, Holder] = {}
    if short_urls:
        held[(80, "tcp")] = Holder(
            "is the port Short URLs use",
            "Turn off Short URLs in Settings > Network, or disable this plugin.",
        )
    if https_port is not None:
        held[(int(https_port), "tcp")] = Holder(
            "is OpenAVC's HTTPS port",
            "Change the HTTPS port in Settings > Security, or disable this plugin.",
        )
    held[(int(http_port), "tcp")] = Holder(
        "is OpenAVC's HTTP port",
        "Change the HTTP port in Settings > Network, or disable this plugin.",
    )
    return held


def _serving_web_ports() -> dict[PortKey, Holder]:
    """:func:`web_ports` for the listeners this process serves on
    (``listen.running``), since a changed port takes effect at a restart,
    which starts every plugin again."""
    from openavc import listen

    serving = listen.running()
    return web_ports(
        http_port=serving.http_port,
        https_port=serving.https_port,
        short_urls=serving.port80_redirect,
    )


class PluginPorts:
    """Each running plugin's ports: those it was given, in the order the
    plugins started, and the sentence for those it was refused."""

    def __init__(self) -> None:
        self._given: dict[str, list[dict]] = {}
        self._names: dict[str, str] = {}
        self._refused: dict[str, str] = {}
        self._device_ports: DevicePorts | None = None

    def set_device_ports(self, fn: DevicePorts | None) -> None:
        """What the engine answers for the ports its devices send updates to.
        None (a loader with no engine) holds none."""
        self._device_ports = fn

    def judge(self, plugin_id: str, plugin_class: type) -> None:
        """Give a starting plugin each declared port nothing holds, and keep
        a sentence for each one something does."""
        self.release(plugin_id)
        held = self._held()
        given: list[dict] = []
        refused: list[str] = []
        for entry in declared_ports(plugin_class):
            key = (entry["port"], entry["protocol"])
            holder = held.get(key)
            if holder is None:
                given.append(entry)
            else:
                refused.append(holder.refusal(*key))
        info = getattr(plugin_class, "PLUGIN_INFO", None) or {}
        self._names[plugin_id] = str(info.get("name") or plugin_id)
        self._given[plugin_id] = given
        if refused:
            self._refused[plugin_id] = " ".join(refused)
            log.warning(f"Plugin '{plugin_id}': {self._refused[plugin_id]}")

    def release(self, plugin_id: str) -> None:
        """A plugin's end: its ports are free and its verdict is gone."""
        self._given.pop(plugin_id, None)
        self._names.pop(plugin_id, None)
        self._refused.pop(plugin_id, None)

    def entries(self) -> list[dict]:
        """THE list the host firewall opens for the plugins: one entry a port,
        sorted, each naming the plugin given it and its reason."""
        return sorted(
            (
                {"port": e["port"], "protocol": e["protocol"], "plugin": plugin_id,
                 "reason": e["reason"]}
                for plugin_id, given in self._given.items()
                for e in given
            ),
            key=lambda e: (e["port"], e["protocol"]),
        )

    def add_problems(self, plugin_id: str, entry: dict[str, Any]) -> None:
        """Add a refused port to a listing's ``problems``, beside any its
        routes left (core/plugin_routes.py)."""
        sentence = self._refused.get(plugin_id)
        if sentence:
            entry.setdefault("problems", {})[PROBLEM_SUBJECT] = sentence

    def _held(self) -> dict[PortKey, Holder]:
        """Every port something holds; the web listeners first, then a
        device, then a plugin, when two say the same port."""
        held: dict[PortKey, Holder] = {}
        for plugin_id, given in self._given.items():
            for e in given:
                held[(e["port"], e["protocol"])] = plugin_holder(self._names[plugin_id])
        for key, names in self._devices().items():
            held[key] = device_holder(names)
        try:
            held.update(_serving_web_ports())
        except Exception:  # Never fatal: a plugin's start must not fail on this
            log.exception("Could not read which ports the web listeners use")
        return held

    def _devices(self) -> dict[PortKey, list[str]]:
        if self._device_ports is None:
            return {}
        try:
            return self._device_ports()
        except Exception:  # Never fatal: a port judged without them still opens
            log.exception("Could not read which ports the project's devices use")
            return {}


def write(data_dir: Path, entries: list[dict]) -> Path | None:
    """Persist the given set beside system.json. Returns the path, or None.

    Written even when empty, and that is the point: an empty list is how the
    helper learns to CLOSE a port whose plugin has been disabled. Skipping the
    write on empty would leave the last non-empty list standing forever.
    """
    path = Path(data_dir) / PORTS_FILENAME
    payload = {
        "comment": (
            "Ports declared by installed plugins. Written by OpenAVC; read by "
            "the host firewall helper. Editing this file does not change what a "
            "plugin listens on."
        ),
        "ports": entries,
    }
    try:
        atomic_write_text(path, json.dumps(payload, indent=2) + "\n")
        return path
    except OSError as exc:
        # Never fatal. A plugin that cannot get its port opened still runs, and
        # on the LAN it may well work anyway -- the failure is a firewall that
        # was not updated, not a broken plugin.
        log.warning(f"Could not write {path}: {exc}")
        return None


def read(data_dir: Path) -> list[dict]:
    """What was last written, or [] if there is nothing readable there."""
    path = Path(data_dir) / PORTS_FILENAME
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ports = payload.get("ports") if isinstance(payload, dict) else None
    return ports if isinstance(ports, list) else []
