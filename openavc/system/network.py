"""Host network configuration backends.

Lets OpenAVC view and change the network configuration of the machine it
runs on — IP address, gateway, DNS, WiFi — so an appliance can be brought
onto a network from its own screen (the /setup page) or from the Programmer's
Network settings, with no SSH or desktop required.

Backends are capability-detected at runtime:

- A deployment-provided backend: an image can ship its own implementation
  and point ``network.backend_module`` in system.json at it (a module
  exposing ``create_backend() -> NetworkBackend | None``). Checked first so
  appliance images take precedence over the generic probes.
- ``NmcliBackend`` — any POSIX host with NetworkManager running (the Pi
  appliance image, most desktop Linux). Talks to ``nmcli``; on the Pi image a
  polkit rule authorizes the unprivileged service user for NetworkManager and
  hostnamed actions (``sudo`` is unusable under ``NoNewPrivileges``).

Where no backend is available (Windows, Docker, generic servers without
NetworkManager) ``get_backend()`` returns ``None``, the API answers 404, and
every UI surface hides itself.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import shutil
import subprocess
import sys

from openavc.utils.logger import get_logger
from openavc.utils.spawn import CREATE_NO_WINDOW

log = get_logger(__name__)

# How long to give `nmcli connection up` before treating the activation as
# failed and rolling back. NetworkManager's own default (90 s) is far past
# the point where a human concludes the box is bricked.
_ACTIVATION_WAIT_S = 20
_SCAN_TIMEOUT_S = 45
_CONNECT_TIMEOUT_S = 60
# How long a WiFi join waits for NetworkManager's verdict. It gives a wrong
# password up about 25 s into the join (measured on the Pi image), so a
# shorter wait ran out while it was still trying, and left it trying.
_WIFI_JOIN_WAIT_S = 40


def _join_failure(ssid: str, password_given: bool, said: str) -> str | None:
    """The sentence a WiFi join NetworkManager gave up on shows, or None for
    any other failure (shown as nmcli said it). It gives up the same two ways
    on a wrong password and on a network that stopped answering (measured on
    the Pi image): secrets it says were not provided, or a wait that ran out."""
    secrets = "Secrets were required" in said
    if not secrets and "Error: Timeout" not in said:
        return None
    if password_given:
        return f"Could not join {ssid}. Check the password and that the network is in range, then try again."
    if secrets:
        return f"{ssid} needs a password."
    return f"Could not join {ssid}. Check that the network is in range, then try again."


# --- Terse-output parsing (nmcli -t) ---


def split_terse_line(line: str) -> list[str]:
    """Split one ``nmcli -t`` line on unescaped colons.

    Terse mode escapes literal colons and backslashes in values (``\\:`` and
    ``\\\\``), e.g. MAC addresses in ``GENERAL.HWADDR``.
    """
    fields: list[str] = []
    current: list[str] = []
    escaped = False
    for ch in line:
        if escaped:
            current.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(ch)
    fields.append("".join(current))
    return fields


_INDEXED_KEY = re.compile(r"^(?P<key>.+?)\[\d+\]$")


def parse_keyed_terse(output: str) -> dict[str, list[str]]:
    """Parse ``nmcli -t`` KEY:VALUE output into ``{key: [values...]}``.

    Multi-value fields arrive as indexed keys (``IP4.DNS[1]``, ``IP4.DNS[2]``)
    — the index is stripped and values collect in order. Values containing
    colons (MACs) are unescaped by :func:`split_terse_line`.
    """
    result: dict[str, list[str]] = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        parts = split_terse_line(line)
        if len(parts) < 2:
            continue
        key, value = parts[0], ":".join(parts[1:])
        m = _INDEXED_KEY.match(key)
        if m:
            key = m.group("key")
        result.setdefault(key, []).append(value)
    return result


def _split_list_value(value: str) -> list[str]:
    """Split a connection-profile list value ("8.8.8.8,1.1.1.1" or with
    spaces) into clean entries."""
    return [v.strip() for v in value.split(",") if v.strip()]


# --- Validation (pure, shared by every backend) ---


_HOSTNAME_LABEL = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")


def _marked_in_use(listing: str) -> str | None:
    """The SSID of the row ``nmcli -t -f IN-USE,SSID device wifi list`` marks
    ``*`` (the network the WiFi is on), or None when no named row is marked."""
    rows = (split_terse_line(line) + ["", ""] for line in listing.splitlines())
    marked = (ssid for in_use, ssid, *_ in rows if in_use.strip() == "*")
    return next((ssid for ssid in marked if ssid), None)


def validate_hostname(name: str) -> str:
    name = (name or "").strip()
    if not name or len(name) > 253:
        raise ValueError("Hostname must be 1-253 characters.")
    for label in name.split("."):
        if not _HOSTNAME_LABEL.fullmatch(label):
            raise ValueError(
                "Hostname may contain letters, digits, and hyphens, and "
                "must not start or end with a hyphen."
            )
    return name


def validate_static_ipv4(
    address: str, gateway: str | None, dns: list[str] | None
) -> tuple[str, str | None, list[str], list[str]]:
    """Validate a static IPv4 request.

    Returns ``(address_cidr, gateway, dns_list, warnings)``. Raises
    ``ValueError`` for anything unusable; soft concerns (gateway outside the
    subnet) come back as warnings for the confirmation step instead.
    """
    address = (address or "").strip()
    if "/" not in address:
        raise ValueError(
            "Address must include a prefix length, e.g. 192.168.1.50/24."
        )
    try:
        iface = ipaddress.IPv4Interface(address)
    except (ipaddress.AddressValueError, ipaddress.NetmaskValueError, ValueError):
        raise ValueError(f"'{address}' is not a valid IPv4 address/prefix.")
    if iface.ip.is_loopback or iface.ip.is_multicast:
        raise ValueError("Address must be a routable host address.")

    warnings: list[str] = []
    gw: str | None = None
    if gateway and gateway.strip():
        try:
            gw_addr = ipaddress.IPv4Address(gateway.strip())
        except (ipaddress.AddressValueError, ValueError):
            raise ValueError(f"'{gateway}' is not a valid gateway address.")
        gw = str(gw_addr)
        if gw_addr not in iface.network:
            warnings.append(
                f"Gateway {gw} is outside the {iface.network} subnet."
            )

    dns_list: list[str] = []
    for entry in dns or []:
        entry = entry.strip()
        if not entry:
            continue
        try:
            dns_list.append(str(ipaddress.IPv4Address(entry)))
        except (ipaddress.AddressValueError, ValueError):
            raise ValueError(f"'{entry}' is not a valid DNS server address.")

    return str(iface), gw, dns_list, warnings


# --- Backend interface ---


class NetworkBackend:
    """One implementation per OS family. All methods are async; backends run
    their OS tooling off-loop. Methods return plain dicts ready for the API.
    """

    name = "none"

    #: Whether an IPv4 change takes effect at once and can be put back later
    #: (:meth:`ipv4_config` and :meth:`restore_ipv4`), which is what lets
    #: ``address_safety_net.py`` undo one nobody could follow.
    can_restore_ipv4 = False

    async def get_status(self) -> dict:
        raise NotImplementedError

    async def ipv4_config(self, connection: str) -> dict | None:
        """The connection's saved IPv4 settings (``method``, ``addresses``,
        ``gateway``, ``dns``), or None when there is no such connection."""
        raise NotImplementedError

    async def restore_ipv4(self, connection: str, config: dict) -> dict:
        """Save and bring up what :meth:`ipv4_config` answered earlier.
        ``ok`` once it is saved; an ``error`` beside it is why the connection
        is not up yet."""
        raise NotImplementedError

    async def set_ipv4(
        self,
        connection: str,
        method: str,
        address: str | None = None,
        gateway: str | None = None,
        dns: list[str] | None = None,
    ) -> dict:
        raise NotImplementedError

    async def wifi_scan(self) -> list[dict]:
        raise NotImplementedError

    async def wifi_connect(self, ssid: str, psk: str | None = None) -> dict:
        raise NotImplementedError

    async def wifi_set_enabled(self, enabled: bool) -> dict:
        raise NotImplementedError

    async def set_hostname(self, name: str) -> dict:
        raise NotImplementedError


class NmcliBackend(NetworkBackend):
    """NetworkManager via ``nmcli`` (Pi image, desktop Linux)."""

    name = "nmcli"
    can_restore_ipv4 = True

    async def _run(self, *args: str, timeout: float = 20) -> tuple[int, str, str]:
        """Run nmcli with the given args. Never a shell; args go straight to
        exec, so values from requests cannot be interpreted."""
        proc = await asyncio.create_subprocess_exec(
            "nmcli",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return 124, "", f"nmcli timed out after {timeout}s"
        return (
            proc.returncode or 0,
            out.decode("utf-8", "replace"),
            err.decode("utf-8", "replace"),
        )

    @staticmethod
    def _error_text(err: str, out: str) -> str:
        lines = (err or out).strip().splitlines()
        # nmcli can print a Warning before the Error it ends on.
        error = next((line for line in lines if line.startswith("Error:")), None)
        return error or (lines[0] if lines else "nmcli failed")

    # --- status ---

    async def get_status(self) -> dict:
        rc, out, err = await self._run(
            "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"
        )
        if rc != 0:
            raise RuntimeError(self._error_text(err, out))

        interfaces = []
        has_wifi = False
        for line in out.splitlines():
            parts = split_terse_line(line)
            if len(parts) < 4:
                continue
            device, dev_type, state, connection = parts[0], parts[1], parts[2], parts[3]
            if dev_type not in ("ethernet", "wifi"):
                continue
            if dev_type == "wifi":
                has_wifi = True
            entry: dict = {
                "device": device,
                "type": dev_type,
                "state": state,
                "connection": connection or None,
                "mac": None,
                "ip4": {"addresses": [], "gateway": None, "dns": []},
                "config": None,
            }

            rc2, out2, _ = await self._run(
                "-t",
                "-f",
                "GENERAL.HWADDR,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS",
                "device",
                "show",
                device,
            )
            if rc2 == 0:
                fields = parse_keyed_terse(out2)
                mac = fields.get("GENERAL.HWADDR", [""])[0]
                entry["mac"] = mac or None
                entry["ip4"] = {
                    "addresses": fields.get("IP4.ADDRESS", []),
                    "gateway": (fields.get("IP4.GATEWAY", [""])[0] or None),
                    "dns": fields.get("IP4.DNS", []),
                }

            if connection:
                entry["config"] = await self.ipv4_config(connection)

            interfaces.append(entry)

        hostname = None
        rc3, out3, _ = await self._run("general", "hostname")
        if rc3 == 0:
            hostname = out3.strip() or None

        wifi_enabled = None
        if has_wifi:
            rc4, out4, _ = await self._run("-t", "radio", "wifi")
            if rc4 == 0:
                wifi_enabled = out4.strip() == "enabled"

        return {
            "backend": self.name,
            "hostname": hostname,
            "wifi_enabled": wifi_enabled,
            # ipv4_apply tells the UI how an IPv4 change takes effect:
            # "live" (applied immediately, rolled back on failure) or
            # "reboot" (saved, applied by restarting the device) — some
            # appliance backends have no runtime apply path.
            "capabilities": {
                "ipv4": True,
                "wifi": has_wifi,
                "hostname": True,
                "ipv4_apply": "live",
            },
            "interfaces": interfaces,
        }

    async def ipv4_config(self, connection: str) -> dict | None:
        rc, out, _ = await self._run(
            "-t",
            "-f",
            "ipv4.method,ipv4.addresses,ipv4.gateway,ipv4.dns",
            "connection",
            "show",
            connection,
        )
        if rc != 0:
            return None
        fields = parse_keyed_terse(out)

        def first(key: str) -> str:
            return fields.get(key, [""])[0]

        return {
            "method": first("ipv4.method") or "auto",
            "addresses": _split_list_value(first("ipv4.addresses")),
            "gateway": first("ipv4.gateway") or None,
            "dns": _split_list_value(first("ipv4.dns")),
        }

    # --- ipv4 ---

    async def set_ipv4(
        self,
        connection: str,
        method: str,
        address: str | None = None,
        gateway: str | None = None,
        dns: list[str] | None = None,
    ) -> dict:
        snapshot = await self.ipv4_config(connection)
        if snapshot is None:
            return {"ok": False, "error": f"Connection '{connection}' not found."}

        if method == "manual":
            config = {
                "method": "manual",
                "addresses": [address] if address else [],
                "gateway": gateway,
                "dns": dns or [],
            }
        else:
            config = {"method": "auto", "addresses": [], "gateway": None, "dns": []}

        rc, out, err = await self._save_ipv4(connection, config)
        if rc != 0:
            return {"ok": False, "error": self._error_text(err, out)}

        rc, out, err = await self._activate(connection)
        if rc == 0:
            return {"ok": True, "rolled_back": False}

        # Activation failed — the address never came up. Put the previous
        # configuration back so the device stays reachable.
        failure = self._error_text(err, out)
        log.warning(
            f"Network change on '{connection}' failed to activate "
            f"({failure}); rolling back"
        )
        restored = await self.restore_ipv4(connection, snapshot)
        if not restored["ok"] or restored.get("error"):
            log.error(
                f"Rollback of '{connection}' also failed; device may be "
                "unreachable until the network is fixed locally"
            )
            return {
                "ok": False,
                "rolled_back": False,
                "error": f"{failure} (rollback also failed)",
            }
        return {"ok": False, "rolled_back": True, "error": failure}

    async def restore_ipv4(self, connection: str, config: dict) -> dict:
        rc, out, err = await self._save_ipv4(connection, config)
        if rc != 0:
            return {"ok": False, "error": self._error_text(err, out)}
        rc, out, err = await self._activate(connection)
        if rc != 0:
            return {"ok": True, "error": self._error_text(err, out)}
        return {"ok": True}

    async def _save_ipv4(self, connection: str, config: dict) -> tuple[int, str, str]:
        return await self._run(
            "connection", "modify", connection,
            "ipv4.method", config["method"],
            "ipv4.addresses", ",".join(config["addresses"]),
            "ipv4.gateway", config["gateway"] or "",
            "ipv4.dns", " ".join(config["dns"]),
        )

    async def _activate(self, connection: str) -> tuple[int, str, str]:
        return await self._run(
            "--wait", str(_ACTIVATION_WAIT_S),
            "connection", "up", connection,
            timeout=_ACTIVATION_WAIT_S + 15,
        )

    # --- wifi ---

    async def wifi_scan(self) -> list[dict]:
        rc, out, err = await self._run(
            "-t",
            "-f",
            "IN-USE,SSID,SIGNAL,SECURITY",
            "device",
            "wifi",
            "list",
            "--rescan",
            "yes",
            timeout=_SCAN_TIMEOUT_S,
        )
        if rc != 0:
            raise RuntimeError(self._error_text(err, out))

        by_ssid: dict[str, dict] = {}
        for line in out.splitlines():
            parts = split_terse_line(line)
            if len(parts) < 4:
                continue
            in_use, ssid, signal, security = parts[0], parts[1], parts[2], parts[3]
            if not ssid:  # hidden networks
                continue
            try:
                strength = int(signal)
            except ValueError:
                strength = 0
            secured = bool(security and security != "--")
            existing = by_ssid.get(ssid)
            if existing is None or strength > existing["signal"]:
                by_ssid[ssid] = {
                    "ssid": ssid,
                    "signal": strength,
                    "secured": secured,
                    "in_use": in_use.strip() == "*" or bool(existing and existing["in_use"]),
                }
            elif in_use.strip() == "*":
                existing["in_use"] = True
        return sorted(by_ssid.values(), key=lambda n: -n["signal"])

    async def _ssid_in_use(self) -> str | None:
        """The network the WiFi is on now, read from what NetworkManager
        already knows (no rescan); None when it is on none or the read fails."""
        try:
            rc, out, _ = await self._run(
                "-t", "-f", "IN-USE,SSID", "device", "wifi", "list", "--rescan", "no",
            )
        except OSError:
            return None
        return _marked_in_use(out) if rc == 0 else None

    async def wifi_connect(self, ssid: str, psk: str | None = None) -> dict:
        # Joining the network the WiFi is already on is done before it starts.
        # `device wifi connect` for a network with a saved profile rewrites
        # that profile, and NetworkManager refuses the rewrite
        # ("802-11-wireless-security.key-mgmt: property is missing") while the
        # host stays joined, so a second press of Connect would read as a
        # failure. A failed read falls through to the join.
        if await self._ssid_in_use() == ssid:
            return {"ok": True, "already_connected": True}
        # The same refusal meets every join to a network with a saved profile,
        # joined or not: one saved on another day, or by a join whose password
        # was wrong (the profile is saved before the password is tried), so
        # the right password failed after a wrong one. Such a join puts the
        # password in that profile and brings it up, which also keeps the
        # rest of the profile (an address set for it here).
        saved = await self._saved_wifi_profile(ssid)
        if saved:
            return await self._rejoin_saved(ssid, *saved, psk)
        args = ["device", "wifi", "connect", ssid]
        if psk:
            args += ["password", psk]
        return await self._joined(ssid, psk, *args)

    async def _saved_wifi_profile(self, ssid: str) -> tuple[str, str] | None:
        """The UUID and key management of the profile NetworkManager has
        saved for ``ssid``, or None when it has none or the read fails."""
        rc, out, _ = await self._run("-t", "-f", "UUID,TYPE", "connection", "show")
        if rc != 0:
            return None
        for line in out.splitlines():
            uuid, kind = (split_terse_line(line) + [""])[:2]
            if kind != "802-11-wireless":
                continue
            rc, out, _ = await self._run(
                "-t", "-f", "802-11-wireless.ssid,802-11-wireless-security.key-mgmt",
                "connection", "show", uuid,
            )
            fields = parse_keyed_terse(out) if rc == 0 else {}
            if fields.get("802-11-wireless.ssid", [""])[0] == ssid:
                return uuid, fields.get("802-11-wireless-security.key-mgmt", [""])[0]
        return None

    async def _rejoin_saved(self, ssid: str, uuid: str, key_mgmt: str, psk: str | None) -> dict:
        if psk:
            security = ["802-11-wireless-security.psk", psk]
            if key_mgmt not in ("wpa-psk", "sae"):
                # Saved while the network was open: nothing to use a password.
                security = ["802-11-wireless-security.key-mgmt", "wpa-psk", *security]
            rc, out, err = await self._run("connection", "modify", uuid, *security)
            if rc != 0:
                return {"ok": False, "error": self._error_text(err, out)}
        return await self._joined(ssid, psk, "connection", "up", uuid)

    async def _joined(self, ssid: str, psk: str | None, *join: str) -> dict:
        rc, out, err = await self._run(
            "--wait", str(_WIFI_JOIN_WAIT_S), *join, timeout=_CONNECT_TIMEOUT_S
        )
        if rc != 0:
            error = _join_failure(ssid, bool(psk), f"{err}\n{out}") or self._error_text(err, out)
            return {"ok": False, "error": error}
        return {"ok": True}

    async def wifi_set_enabled(self, enabled: bool) -> dict:
        rc, out, err = await self._run("radio", "wifi", "on" if enabled else "off")
        if rc != 0:
            return {"ok": False, "error": self._error_text(err, out)}
        return {"ok": True, "enabled": enabled}

    # --- hostname ---

    async def set_hostname(self, name: str) -> dict:
        rc, out, err = await self._run("general", "hostname", name)
        if rc != 0:
            return {"ok": False, "error": self._error_text(err, out)}
        return {"ok": True}


# --- Backend resolution ---


_backend_resolved = False
_backend: NetworkBackend | None = None


def _nmcli_running() -> bool:
    if sys.platform == "win32":
        return False
    nmcli = shutil.which("nmcli")
    if not nmcli:
        return False
    try:
        proc = subprocess.run(
            [nmcli, "-g", "RUNNING", "general"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and proc.stdout.strip().lower() == "running"


def _deployment_backend() -> NetworkBackend | None:
    """Load a deployment-provided backend, if one is configured.

    ``network.backend_module`` names an importable module exposing
    ``create_backend() -> NetworkBackend | None``. Only an administrator can
    set it (system.json / config PATCH are credentialed surfaces), and it
    runs with the server's own privileges — same trust level as a plugin.
    """
    from openavc.system_config import get_system_config

    module_name = str(
        get_system_config().get("network", "backend_module", "") or ""
    ).strip()
    if not module_name:
        return None
    try:
        import importlib

        module = importlib.import_module(module_name)
        backend = module.create_backend()
    except Exception:
        log.exception(
            f"network.backend_module '{module_name}' failed to load; "
            "falling back to built-in detection"
        )
        return None
    if backend is not None and not isinstance(backend, NetworkBackend):
        log.error(
            f"network.backend_module '{module_name}' returned "
            f"{type(backend).__name__}, not a NetworkBackend; ignoring"
        )
        return None
    return backend


def get_backend() -> NetworkBackend | None:
    """Resolve the host network backend, once per process.

    Blocking (probes the OS on first call) — call via ``asyncio.to_thread``
    from request handlers.
    """
    global _backend_resolved, _backend
    if _backend_resolved:
        return _backend
    backend: NetworkBackend | None = _deployment_backend()
    if backend is None and _nmcli_running():
        backend = NmcliBackend()
    _backend = backend
    _backend_resolved = True
    if backend:
        log.info(f"Host network configuration available (backend: {backend.name})")
    return _backend


def reset_backend_cache() -> None:
    """Test hook: force re-detection on the next get_backend() call."""
    global _backend_resolved, _backend
    _backend_resolved = False
    _backend = None
