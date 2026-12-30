# Deployment Guide

How to deploy OpenAVC to production hardware for your AV spaces.

> For initial setup and testing, see [Getting Started](getting-started.md). This guide covers deploying to production.

## Where OpenAVC Runs

OpenAVC runs on any hardware with Python 3.11+. Choose the deployment mode that fits your environment:

| Mode | Description | Best For |
|------|-------------|----------|
| **Windows PC** | Install on a rack PC or mini PC using the Windows installer (.exe). Runs as a Windows service with a system tray app. | AV racks with a Windows PC, smaller installations |
| **Mac** | Install with the macOS installer (.pkg). Runs as a background service with a menu-bar app. | Mac-based spaces (churches, schools, studios) |
| **Linux Server** | Install via script on any Linux machine. Runs as a system service. | IT-managed infrastructure, dedicated AV servers |
| **Docker** | One container per space, orchestrated with docker-compose. | Enterprise IT, multi-space servers |
| **VM** | Install in a virtual machine. One or many instances per VM. | Organizations with virtualization infrastructure |
| **Mini PC / SBC** | Dedicated hardware (NUC, mini PC, single-board computer). One instance per space. | Permanent installations, spaces needing serial/GPIO |

All modes are functionally identical. Serial port control (RS-232/485) requires physical hardware access or USB adapters. IP-only control works in all modes including Docker and VM.

## Installation

See [Getting Started](getting-started.md) for detailed installation steps covering every method. Every installer and image is on the [OpenAVC download page](https://openavc.com/download/).

| Method | Install Command / Action |
|--------|--------------------------|
| **Windows Installer** | Download from the [download page](https://openavc.com/download/#windows) and run the `.exe` |
| **macOS Installer** | Download the `.pkg` from the [download page](https://openavc.com/download/#macos) (Apple Silicon or Intel) and double-click it |
| **Docker** | `curl -fsSL https://raw.githubusercontent.com/open-avc/openavc/main/installer/docker-compose.yml -o docker-compose.yml && docker compose up -d` |
| **Linux** | `curl -sSL https://get.openavc.com \| sudo bash` |
| **Raspberry Pi** | Flash the SD card image from the [download page](https://openavc.com/download/#raspberry-pi), then see [First Boot](#first-boot-raspberry-pi-image) |
| **From Source** | `git clone`, `pip install`, `npm run build`, `python -m openavc.main` |

## Network Configuration

| Port | Protocol | Purpose | Required? |
|------|----------|---------|-----------|
| 8080 | HTTP/WS | Web UI, REST API, WebSocket | Yes |
| 19500 | HTTP/WS | Device simulator, internal only (the Simulator UI is served on the main port at `/simulator/`) | No |
| 19872 | UDP | ISC auto-discovery (multi-instance setups only) | No |

Ensure port 8080 is accessible from:
- Touchscreens and tablets (Panel UI)
- Programmer workstations (Programmer IDE)
- Any external integrations using the REST API

On a computer connected to more than one network, Settings > Network > **Accept connections from** chooses which of them can reach port 8080: see [More than one network adapter](hardened-deployment.md#more-than-one-network-adapter).

For multi-instance setups using ISC auto-discovery, allow UDP broadcast on port 19872 within the same subnet. For cross-subnet ISC, configure peer addresses manually and allow TCP on each instance's HTTP port.

### Host firewall: handled for you

The standard installs keep the OS firewall in step with the features you enable — turning on HTTPS or Short URLs in Settings never needs a manual firewall edit:

- **Windows installer:** adds one program-scoped rule for `openavc-server.exe` with no fixed port list. Inbound traffic is accepted only on ports the server is actually listening on, so HTTPS (8443 or custom), Short URLs (80) and custom HTTP ports work the moment they're enabled, and nothing is left open that the server isn't serving. A port that a plugin's own program listens on, such as the Video Panel's UDP 8189, gets a rule of its own (`OpenAVC plugin UDP 8189`) while the plugin needs it; uninstalling OpenAVC removes these rules. Installs made before this rule shipped are upgraded automatically the next time the installer runs. An update keeps the rule as you left it, including the addresses it allows ([Hardened Deployment Profile](hardened-deployment.md#windows)).
- **Linux (service installs) and Raspberry Pi:** a root helper (`firewall-sync.sh`) runs each time the service starts and syncs ufw or firewalld (whichever is active) with the configured listeners: the HTTP port, the HTTPS port when TLS is on, and port 80 when Short URLs are on, as saved in Settings or as set by an `OPENAVC_*` variable in the service's environment. It also opens the ports a plugin needs and the ports devices send updates to (a Panasonic PTZ camera's notification port, an Audio-Technica mixer's notification port), for every enabled device in the project, and the UDP ports a Discovery scan hears answers on (1900, 5353, 9131 and 28400–28463, and a port a driver's device answers on, from the next restart after a scan first needs it). Feature toggles take a restart to apply, so the firewall follows automatically; a device added or changed in the Programmer has its port opened at the next restart too. Ports the helper opened are closed again when the feature is turned off; rules you added yourself are never touched. With firewalld, the ports are opened in the default zone and in each other zone that has a network adapter, so panels and devices on every adapter can connect. A zone set to drop or reject traffic (such as `drop` or `block`) or to accept all of it (`trusted`) is left as it is. An adapter moved to another zone has its ports opened there at the next restart. Hosts with no active firewall are left alone. Existing installs pick this up with their next in-app update.
- **Docker:** the container cannot (and should not) manage the host firewall. With the single-room compose file (host networking), open the ports on the host exactly as you would for a native install. With bridge networking (multi-room), Docker's published ports handle reachability itself.
- **macOS:** the macOS application firewall is app-based and off by default; when enabled, its default settings automatically allow signed software — which the OpenAVC server is — to receive incoming connections. If your organization disables that auto-allow, approve OpenAVC once in System Settings > Network > Firewall.

### Behind a proxy or an inspecting firewall

OpenAVC's own internet connections (updates, the driver and plugin libraries, the cloud) trust the operating system's certificate store and take a proxy from the service's environment. Where a network inspects encrypted traffic or only reaches the internet through a proxy, the [Network & Security Cut Sheet](it-network-guide.md#behind-a-proxy-or-a-firewall-that-inspects-encrypted-traffic) has the setting for each install type.

## Data Directory

OpenAVC separates application code from user data. The application directory contains server code and built frontends. The data directory contains your projects, drivers, configuration, and backups. Updates replace application files but never touch the data directory.

**Data directory locations by platform:**

| Platform | Data Directory |
|----------|---------------|
| Linux | `/var/lib/openavc` |
| Windows | `C:\ProgramData\OpenAVC` |
| macOS | `/Library/Application Support/OpenAVC` |
| Docker | `/data` (volume mount) |
| Development | `./data` (relative to repo root) |

Override with the `OPENAVC_DATA_DIR` environment variable.

**What lives in the data directory:**

```
{data_dir}/
├── projects/          # .avc project files + scripts
├── driver_repo/       # Community and custom drivers (installed from the IDE)
├── plugin_repo/       # Community and custom plugins (installed from the IDE)
├── collections/       # The collections saved on this system
├── backups/           # Automatic pre-update backups
├── logs/              # Log files (rotated)
├── status/            # The ports the server listens on, whether it is starting, running or stopping, and why it last failed to start
├── system.json        # System configuration
└── update-cache/      # Downloaded update packages; on Windows, the installers rollback uses
```

On Windows, the installer restricts the data directory to the service and
administrators at every install and update, so other accounts signed in to the
PC cannot read the project, `system.json` or the logs. `status/` is the one
folder every account can read, for the tray app; nothing secret is written there.

`driver_repo/` and `plugin_repo/` live under the data directory so the content
you install from the Programmer IDE survives application upgrades. On Docker
this is essential — `/app` is rewritten by every image pull, but `/data` is on
a mounted volume.

## System Configuration

System-level configuration controls the server itself: networking, authentication, logging, updates, and cloud connectivity. It is separate from project configuration and stored in the data directory so it persists across updates.

**Location:** `{data_dir}/system.json` (created with defaults on first startup if missing).

```json
{
    "network": {
        "http_port": 8080,
        "accept_connections_from": "any",
        "accept_connections_adapter": {},
        "reach_devices_through": {},
        "trust_forwarded_for": false,
        "trusted_proxies": [],
        "host_names": [],
        "backend_module": ""
    },
    "auth": {
        "programmer_username": "",
        "programmer_password": "",
        "api_key": "",
        "allow_anonymous": "auto"
    },
    "isc": {
        "enabled": true
    },
    "logging": {
        "level": "info",
        "file_enabled": true,
        "max_size_mb": 50,
        "max_files": 5
    },
    "updates": {
        "check_enabled": true,
        "channel": "stable",
        "auto_check_interval_hours": 24,
        "notify_only": false,
        "panel_software_auto_install": false
    },
    "cloud": {
        "enabled": false,
        "endpoint": "wss://cloud.openavc.com/agent/v1",
        "system_key": "",
        "system_id": ""
    },
    "kiosk": {
        "enabled": false,
        "cursor_visible": false
    },
    "discovery": {
        "advertise": true
    },
    "panels": {
        "access": "approved"
    },
    "plugins": {
        "part_of_system": []
    },
    "tls": {
        "enabled": false,
        "port": 8443,
        "auto_generate": true,
        "cert_file": "",
        "key_file": "",
        "redirect_http": true
    }
}
```

A few keys deserve a note:

- `network.accept_connections_from` is **Accept connections from** in Settings > Network: `"any"`, `"adapter"` (the adapter in `network.accept_connections_adapter`, as `{"name", "mac"}`, plus this computer) or `"this_computer"`. When the file has no value, the server writes the default at its next start: `"any"` on an installed system, `"this_computer"` on a run from source. `network.reach_devices_through` is **Reach devices through**: `{}` for every connected adapter, or one adapter as `{"name", "mac"}`. Choose both in Settings, which lists the adapters by name. The server also writes `network.bind_address` and `network.control_interface`, for an earlier version to read after a rollback; editing them changes nothing.
- `auth.allow_anonymous` controls whether an instance with no credentials serves the Programmer IDE openly. The default `"auto"` means a from-source development checkout runs open, while every packaged install (Windows, macOS, Linux, Docker, Pi) requires the first-run setup screen to set an admin password before the IDE is reachable. Set `true` or `false` to force either behavior. An instance running open, with no admin password, opens the Programmer and its API only at the system's address, its computer name, a name on its certificate or a name in `network.host_names`; at any other name it refuses with HTTP 403 and says where to open it. Setting `true` opens the full admin surface to everyone who can reach the instance, not just the Programmer IDE but the configuration API, including the ability to set or overwrite the admin credential, change who can connect, and disable TLS. Open an instance only where reachability is already restricted (This computer only under Accept connections from, or an authenticating reverse proxy in front of it) rather than trusting the network to be friendly.
- `auth.programmer_username` is optional. When empty, any username is accepted with the correct password. Set it to require a specific username at the login prompt.
- `discovery.advertise` controls the mDNS advertisement that lets panel apps find this server on the network. Set to `false` to hide the server from discovery (devices then connect by IP address).
- `panels.access` decides who can open the room panel. `approved`, the default, makes a new tablet or browser wait until it is approved once in the Programmer (or with the admin password typed on the panel); `open` admits anyone who can reach the port at one of the system's own names (`network.host_names`, next). The screen on the device itself, a panel opened through OpenAVC Cloud and the Programmer's own preview never need approval. The same setting is **Panel access** under Settings > Access, and a change applies at once.
- `network.host_names` lists names the system is reached at besides its addresses, its computer name (with and without `.local`) and the names on its certificate, such as a name your own DNS gives it: `["av-room1.example.edu"]`, with no `http://` and no port. With `panels.access` set to `open`, a browser that opens the panel at any other name is approved once, as with `approved`. With no admin password, the Programmer opens only at these names as well. The same setting is **Names for this system** under Settings > Access > Panel access, and a change applies at once.
- `network.trust_forwarded_for` should be `true` only when OpenAVC runs behind a reverse proxy that sets `X-Forwarded-For`, so per-client rate limiting sees the real client address. A proxy that does not reach OpenAVC over loopback (one on another machine, or any proxy in front of Docker with published ports) also goes in `network.trusted_proxies` (addresses or ranges); OpenAVC reads the header from no other address. The proxy has to set the header and be the only way to reach OpenAVC: see [Behind a reverse proxy](hardened-deployment.md#behind-a-reverse-proxy). A change to either takes effect when the server restarts. One saved through `PATCH /api/system/config` shows in Settings as waiting for a restart until then; one made in this file or the environment is read at the next start.
- `network.backend_module` is reserved for specialized deployments that supply their own host-network configuration backend. Leave it empty.
- `plugins.part_of_system` lists, by id, the plugins a system is built around. Whoever installs such a system writes the list, for example `["acme_widget"]`. A listed plugin cannot be uninstalled from the Programmer, the REST API or the AI assistant, is not installed or updated from the community catalog, and keeps its switch and settings when a project that does not include it is loaded. It is enabled and disabled as usual. Only this file sets the list: Settings and `PATCH /api/system/config` do not change it.

**Configuration priority:** Environment variables override system.json values. This lets Docker and CI environments inject config without modifying the file. Settings shows a field set this way locked, with the variable's name, and `PATCH /api/system/config` refuses a change to it.

| system.json path | Environment Variable | Default |
|---|---|---|
| `network.http_port` | `OPENAVC_PORT` | `8080` |
| `network.accept_connections_from` | `OPENAVC_BIND` (`0.0.0.0`, `127.0.0.1`, or one of this computer's addresses) | `any` installed, `this_computer` from source |
| `network.reach_devices_through` | `OPENAVC_CONTROL_INTERFACE` (one of this computer's addresses) | `{}` |
| `network.trust_forwarded_for` | `OPENAVC_TRUST_FORWARDED_FOR` | `false` |
| `network.trusted_proxies` | `OPENAVC_TRUSTED_PROXIES` (comma-separated) | `[]` |
| `network.host_names` | `OPENAVC_HOST_NAMES` (comma-separated) | `[]` |
| `auth.programmer_username` | `OPENAVC_PROGRAMMER_USERNAME` | `""` |
| `auth.programmer_password` | `OPENAVC_PROGRAMMER_PASSWORD` | `""` |
| `auth.api_key` | `OPENAVC_API_KEY` | `""` |
| `auth.allow_anonymous` | `OPENAVC_ALLOW_ANONYMOUS` | `auto` |
| `logging.level` | `OPENAVC_LOG_LEVEL` | `info` |
| `updates.check_enabled` | `OPENAVC_UPDATE_CHECK` | `true` |
| `updates.channel` | `OPENAVC_UPDATE_CHANNEL` | `stable` |
| `cloud.enabled` | `OPENAVC_CLOUD_ENABLED` | `false` |
| `cloud.endpoint` | `OPENAVC_CLOUD_ENDPOINT` | `wss://cloud.openavc.com/agent/v1` |
| `cloud.system_key` | `OPENAVC_CLOUD_SYSTEM_KEY` | `""` |
| `cloud.system_id` | `OPENAVC_CLOUD_SYSTEM_ID` | `""` |
| `discovery.advertise` | `OPENAVC_MDNS_ADVERTISE` | `true` |
| `panels.access` | `OPENAVC_PANEL_ACCESS` | `approved` |
| `tls.enabled` | `OPENAVC_TLS_ENABLED` | `false` |
| `tls.port` | `OPENAVC_TLS_PORT` | `8443` |
| `tls.auto_generate` | `OPENAVC_TLS_AUTO_GENERATE` | `true` |
| `tls.cert_file` | `OPENAVC_TLS_CERT_FILE` | `""` |
| `tls.key_file` | `OPENAVC_TLS_KEY_FILE` | `""` |
| `tls.redirect_http` | `OPENAVC_TLS_REDIRECT_HTTP` | `true` |

A cloud pairing set through `OPENAVC_CLOUD_*` is unpaired like any other: from the Cloud Connection page, or when the cloud stops accepting its key. After that the system ignores those variables while they hold the same key, at every restart, and logs which variables to change. To pair it again, pair it on the Cloud Connection page, or set the variables to a new pairing's system ID and key.

You can also read and modify system configuration through the REST API:

- `GET /api/system/config` returns the current configuration (sensitive fields redacted)
- `PATCH /api/system/config` updates individual sections and saves to disk

> **Who can connect:** an installed system accepts connections from any network, so touch panels on other devices can reach it. A from-source run accepts them from this computer only. Change it in Settings > Network > **Accept connections from**. When it reaches a network and no admin password or API key is set, the server logs a warning at startup. With This computer only, the startup banner's `LAN access` line and the `/setup` screen say so and name the setting, rather than offering an address nothing on the network can open.

## Updates

OpenAVC checks for updates automatically (once a day by default) via the GitHub Releases API. The request carries only the OpenAVC version.

**Check for updates:** `GET /api/system/updates/check`

When an update is available, the response includes the version, changelog, and whether the installation supports self-update.

**Deployment types and update behavior:**

| Deployment | Self-Update | What Happens |
|---|---|---|
| Windows installer | Yes | Downloads and runs new installer silently |
| macOS installer | Yes | Downloads an archive, writes an instruction file, restarts. The launchd wrapper swaps the app bundle before the server starts. |
| Linux package | Yes | Downloads archive, writes instruction file, restarts. A helper script applies the update before the service starts. |
| Docker | No | Shows notification with `docker compose pull` command |
| Git/dev | No | Shows notification with `git pull` instructions |

**Pre-update backups:** Before applying any update, OpenAVC backs up your projects (a project kept outside the data directory included), drivers, plugins and `system.json` to the `backups/` directory. [What each backup holds](updates.md#what-each-backup-holds) lists the rest, and how to get a project back from one. Logs are not in it: on Linux they are kept at `/var/log/openavc` and rotated separately.

**Rollback:** If the server fails to start after an update, it automatically rolls back to the previous version. You can also manually rollback via `POST /api/system/updates/rollback`.

## Linux Service

On Linux, OpenAVC runs as a systemd service that starts automatically on boot:

```ini
# /etc/systemd/system/openavc.service
[Unit]
Description=OpenAVC Room Control Server
After=network-online.target
Wants=network-online.target

[Service]
Type=exec
User=openavc
Group=openavc
WorkingDirectory=/opt/openavc
ExecStartPre=-+/opt/openavc/update-helper.sh /var/lib/openavc
ExecStartPre=-+/opt/openavc/firewall-sync.sh /var/lib/openavc
ExecStart=/opt/openavc/venv/bin/python -m openavc.main
TimeoutStartSec=30min
Restart=always
RestartSec=5
KillMode=mixed
KillSignal=SIGTERM
TimeoutStopSec=20
Environment=OPENAVC_DATA_DIR=/var/lib/openavc
Environment=OPENAVC_LOG_DIR=/var/log/openavc
Environment=OPENAVC_PROJECT=/var/lib/openavc/projects/default/project.avc
Environment=OPENAVC_ALLOW_ANONYMOUS=false
Environment=OPENAVC_SERVICE_MANAGED=1
NoNewPrivileges=true
AmbientCapabilities=CAP_NET_RAW CAP_NET_BIND_SERVICE
ProtectSystem=strict
ReadWritePaths=/var/lib/openavc /var/log/openavc -/opt/openavc/driver_repo -/opt/openavc/plugin_repo
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
```

Enable and start the service:

```bash
sudo systemctl enable openavc
sudo systemctl start openavc
```

**Why the unit grants `CAP_NET_RAW`:** device discovery's ICMP ping sweep
needs to open an ICMP/raw socket to find live hosts. The service runs as the
unprivileged `openavc` user, and `NoNewPrivileges=true` strips the file
capability from `/bin/ping` when it execs — so the sweep can only send echo
requests if the process holds `CAP_NET_RAW` directly. The installer's unit
grants it (scoped to OpenAVC alone). If you hand-write your own unit, keep
this line: without it the kernel's default `ping_group_range` excludes the
service's group and scans silently return zero devices. (LXC containers and
minimal hosts hit the same wall — this one line fixes them all, with no
host-wide sysctl change.)

## macOS Service

On macOS, the `.pkg` installer sets everything up for you. The server runs as a
system LaunchDaemon (`com.openavc.server`) that starts at boot, and a menu-bar
app runs as a per-user LaunchAgent (`com.openavc.menubar`) that starts at login.
The installer also creates the data directory at `/Library/Application Support/OpenAVC`
and seeds the default project.

The menu-bar app shows server status and device count and provides quick links
to the Programmer IDE and Panel, an update check, start/stop/restart controls,
and an **Uninstall OpenAVC** item (all of which prompt for your password, since
the server runs as root).

### The menu bar app and the server are separate

Quitting the menu bar app does not stop the server. That is deliberate. On a Mac
that controls a real space, the server is what answers the touch panels, so
closing a status icon must never take the space offline. The menu bar app is a
status readout and a set of shortcuts, and the server runs whether it is open or
not.

Two menu items reflect the difference:

- **Quit Menu Bar App** closes the icon. The server keeps running.
- **Stop Server and Quit** shuts down both.

To put the icon back, open OpenAVC from Applications or Spotlight. The app has no
window. Its only job is to return the icon to the menu bar, so nothing else
appears when you open it. It also comes back on its own at your next login.

To control the service manually from Terminal (this works with the menu bar app
closed, and is the way to stop the server if you would rather not use it):

```bash
# Status
sudo launchctl print system/com.openavc.server
# Restart
sudo launchctl kickstart -k system/com.openavc.server
# Stop / start
sudo launchctl bootout system/com.openavc.server
sudo launchctl bootstrap system /Library/LaunchDaemons/com.openavc.server.plist
```

Updates and rollback work the same as on Windows and Linux: the server downloads
the new build, and on restart the daemon's wrapper swaps the app bundle in place
(keeping the previous version for one-step rollback).

### Uninstalling on macOS

Because OpenAVC runs as a background service, dragging the app to the Trash is
not enough on its own. Use one of these:

- **Menu bar:** click the OpenAVC menu-bar icon and choose **Uninstall OpenAVC**,
  then enter your password. This stops the service and the menu-bar app, removes
  the application, and keeps your projects and settings.
- **Terminal:** run the bundled uninstaller.

```bash
# Keep your projects and settings
sudo bash /Applications/OpenAVC.app/Contents/Resources/macos-uninstall.sh

# Remove everything, including projects, settings, and logs
sudo bash /Applications/OpenAVC.app/Contents/Resources/macos-uninstall.sh --purge
```

Your projects and settings live in `/Library/Application Support/OpenAVC`. They
are kept unless you pass `--purge`, so reinstalling picks up where you left off.

## Docker

Download the maintained compose file and start the container. This is the supported install path -- the compose file pins the network and capability settings discovery needs, so don't try to translate it back into `docker run` flags or strip pieces out:

```bash
curl -fsSL https://raw.githubusercontent.com/open-avc/openavc/main/installer/docker-compose.yml -o docker-compose.yml
docker compose up -d          # Start
docker compose pull           # Update to latest
docker compose up -d          # Restart with new image
```

For serial/USB device passthrough, uncomment the `devices:` and `group_add:` lines in the compose file. The adapter (`/dev/ttyUSB0`) belongs to the host's `dialout` group, and `group_add` gives the container's user that group so OpenAVC can open it; without it, the device card says OpenAVC isn't allowed to open the port. If `stat -c %g /dev/ttyUSB0` prints a number other than 20 on your host, put that number in place of `dialout`. The port then appears in the device's connection settings like any other.

### Why the compose file uses host networking and NET_RAW

Device discovery, mDNS, and SSDP all need the container to be reachable on, and able to send packets to, the same physical network as your AV equipment. With Docker's default bridge network the container sits behind NAT on a private 172.x subnet and cannot see your LAN, so scans return zero devices. `network_mode: host` puts the container directly on the host's network stack so discovery works. `cap_add: NET_RAW` lets OpenAVC's unprivileged user run the ICMP ping sweep that finds live hosts.

### Time zone

Both compose files mount the host's `/etc/localtime`, so the container's clock, and every schedule, runs in the host computer's time zone. To use a different zone, delete that line and name one from the time zone database instead:

```yaml
    environment:
      TZ: America/Chicago
```

Without either, the container runs on UTC, and a schedule set for 10 PM fires at 10 PM UTC. On Docker Desktop, if the mount is refused, use `TZ`.

### A device that sends to a UDP port

Some devices send each change as a UDP packet to a port set on the device, such as SNMP traps to port 162. OpenAVC listens on the port in that device's settings, and Docker changes what it can open:

- **Host networking (the single-room compose file):** from version 0.40.0 the image can listen on a port below 1024, the way a Linux service install can. Two cases cannot: an older image, and a container that drops its capabilities (`cap_drop` in the compose file, or a hardened platform that removes them); the server then starts as usual and only the low port is out of reach. The device still works at poll speed, and the log says the port could not be opened. Where the device lets you choose its destination port, set it to 1024 or above and enter the same port in the device's settings in OpenAVC. Otherwise, let programs on the host use the lower port: `sudo sysctl -w net.ipv4.ip_unprivileged_port_start=162`, kept after a reboot by putting `net.ipv4.ip_unprivileged_port_start=162` in a file in `/etc/sysctl.d/`. That setting applies to every program on the host, not only OpenAVC.
- **Bridge networking (the multi-room compose file):** any port works inside the container, but it has to be published with its protocol, the same number on both sides: `"162:162/udp"`. A host port goes to one container only, so give each room's devices a port of their own, for example `"1162:1162/udp"` for the second room with 1162 in its devices' settings. Packets keep the sending device's address through a published port, which is how OpenAVC knows which device sent each one.

With host networking, also open the port in the host's firewall, as for any other port ([Host firewall: handled for you](#host-firewall-handled-for-you) covers what Docker leaves to you).

### What a container off the LAN cannot do

With bridge networking (the multi-room compose file), and on Docker Desktop, the container sits behind NAT on a private address. It still opens connections to your equipment, so control works. It cannot hear the LAN or send to all of it:

- Device discovery finds nothing, and panel apps cannot find the server on their own: enter its address in the app.
- Wake-on-LAN's broadcast, Art-Net broadcast and sACN multicast reach no device. A driver that wakes its own equipment (a display, a projector) also sends a copy straight to the device's address, and that copy does get out: it reaches a device that still answers on the network while it is off, but not one that has dropped off the network. The Wake-on-LAN driver sends only to its Broadcast Address.
- A device that sends its changes to OpenAVC (a callback to OpenAVC's web port, a connection back to OpenAVC, a multicast group) never reaches it. The exception is a device that sends to one fixed port, once that port is published ([A device that sends to a UDP port](#a-device-that-sends-to-a-udp-port)). A device OpenAVC also polls still updates, at poll speed.

To have all of these, give each container its own address on the LAN with macvlan networking, or run one OpenAVC per computer with the single-room compose file.

### Docker Desktop on Windows or Mac

Docker Desktop runs the container inside a Linux virtual machine that is not on your LAN, so even with `network_mode: host` it has the limits in [What a container off the LAN cannot do](#what-a-container-off-the-lan-cannot-do). If you need any of them on Windows or a Mac, use the native installer. Docker Desktop is fine for evaluating OpenAVC, or for a space whose devices you add by address and OpenAVC connects to.

A container with published ports, rather than host networking, has a computer name of its own. With Panel access set to Anyone on the network, add the name panels open the system at under Settings > Access > **Names for this system**, or each one is approved once. Before the admin password is set, open the Programmer at the host's address rather than its name: first-run setup opens only at one of the system's own names.

### Multi-space deployments

For several spaces on one host, use separate containers with different ports and data volumes. They use bridge networking (with host networking every container would take port 8080), so each has the limits in [What a container off the LAN cannot do](#what-a-container-off-the-lan-cannot-do) and its devices are added by address.

```yaml
services:
  room-101:
    image: ghcr.io/open-avc/openavc:latest
    ports: ["8081:8080"]
    volumes: ["room-101-data:/data"]
  room-102:
    image: ghcr.io/open-avc/openavc:latest
    ports: ["8082:8080"]
    volumes: ["room-102-data:/data"]
```

## First Boot (Raspberry Pi Image)

The Raspberry Pi image is ready to run the moment it boots. There is nothing to install and no terminal to open. The flow from a freshly flashed card to a working device is:

1. **Flash and boot.** Write the `openavc-<version>-pi.img.xz` image to an SD card, insert it, connect an HDMI display and a network cable, and power on. The first boot runs a one-time setup (creating the data directory and starting the service), so allow an extra minute before the device is ready.

2. **Read the device's address off the screen.** With no project loaded yet, the HDMI display shows the **setup screen**: the device's IP address, the Programmer and Panel URLs, and what to do next. The IP also prints on the HDMI text console during boot, so you can find the device even without a display manager. On networks with mDNS, the device is also reachable at `http://openavc.local:8080`.

3. **Open the Programmer and create a password.** Browse to `http://openavc.local:8080/programmer` (or the IP from the screen) from a computer on the same network. Because shipped devices are closed by default, the first visit shows a **Create admin password** screen. Set a password here. This claims the device, and the same password becomes the operating-system login for the `openavc` user (see [Raspberry Pi: OS login and SSH](#raspberry-pi-os-login-and-ssh)).

4. **Build your project.** Add devices, design the panel, and save. As soon as the project has panel content, the on-device display switches from the setup screen to the Panel UI on its own. You never have to touch the device to finish setup.

What ships locked down on a fresh image:

- **No usable OS password, and SSH off.** The `openavc` account is locked until you set the admin password in step 3, and `sshd` does not start. Enable SSH later from **Settings > Access** if you need remote console access.
- **The admin surface is closed.** Until you complete step 3, the Programmer and REST API require the credential you are about to set. The device's own screen needs no approval and never shows a login. A tablet in the space waits for approval, which you give once from the Programmer after step 3.

To set the IP, hostname, or WiFi without attaching a keyboard, see [Changing the device's network settings](#changing-the-devices-network-settings). To force the display back to the setup screen while a project is running, open `/setup?stay=1`.

## Touchscreen Kiosk Setup

For dedicated touchscreen displays, turn on kiosk mode in Programmer > Settings > **Kiosk**, or in system.json:

```json
{
    "kiosk": {
        "enabled": true,
        "cursor_visible": false
    }
}
```

With no `target_url` (the **Target URL** field left empty), the display opens this system's Panel UI on whatever port and HTTPS setting the server uses. Set `target_url` only to open a different page, for example `"http://localhost:8080/panel?page=lobby"`.

On Linux with a desktop environment, the `openavc-panel.service` auto-launches Chromium in kiosk mode. The Raspberry Pi image includes this pre-configured. On other Linux installs, create the service manually:

```ini
# /etc/systemd/system/openavc-panel.service
[Unit]
Description=OpenAVC Panel Kiosk Display
After=openavc.service graphical.target
Wants=openavc.service

[Service]
Type=simple
User=openavc
Environment=DISPLAY=:0
ExecStart=/opt/openavc/scripts/panel-kiosk.sh
Restart=on-failure
RestartSec=10

[Install]
WantedBy=graphical.target
```

The `panel-kiosk.sh` script reads the kiosk settings from `system.json`, waits for the server to be ready, hides the cursor (for touch-only panels), and launches Chromium in fullscreen kiosk mode. Touch input via USB HID (including HDMI monitors with a USB touch cable) is handled by the Linux kernel automatically.

While kiosk mode is off (the default on a fresh device), the display shows the **setup screen** (`/setup`) instead of the panel: the device's IP address, the Programmer and Panel URLs, and first-run instructions. The screen updates live — connecting a network cable or claiming the device refreshes it automatically, no reboot needed. Once your project has panel content, the display switches to the Panel UI on its own; you never have to touch the device to complete setup. (To read the setup screen while a project is running, open `/setup?stay=1`.)

### Changing the device's network settings

On the Pi appliance (and any Linux install running NetworkManager), OpenAVC can configure the machine's own network — no SSH or terminal needed:

- **From the device's screen:** the setup screen has a **Network Settings** section with a DHCP/static form and WiFi scan-and-join. This works before the device has any network connection at all, which is how you bring a device onto a static-only network or a WiFi-only site. Text entry needs a keyboard (USB, or the on-screen keyboard on panel hardware).
- **From a browser:** Programmer > Settings > Network > **This Device's Network** offers the same controls plus a hostname field. When you change the address you're connected through, the Programmer becomes unreachable at the old address — the confirmation dialog shows the new URL to reconnect to.

On the Pi appliance and Linux installs, changes apply immediately, and settings that fail to activate are rolled back to the previous configuration automatically.

A static address set from a browser also goes back if nobody can reach the device there. After you select **Apply**, open the Programmer at the new address (the page shows the link) and sign in. That keeps the address. If nobody opens the Programmer within 10 minutes, the device goes back to its previous settings, and the Programmer says so the next time it opens. Through Remote Access, wait for the page to come back or open the system again from OpenAVC Cloud. To set a device up for a network it isn't on yet, select **Keep the new address anyway** in the confirmation dialog. A change made on the device's own screen always stays.

On appliance hardware where the network is managed by the device firmware, the form notes that applying a change restarts the device — settings are saved to the boot configuration and the device comes back up on the new address; if the new settings are wrong, fix them from the device's own setup screen. On deployments where OpenAVC doesn't manage the host (Windows, Docker, Linux without NetworkManager), these controls don't appear — configure the host's network as you normally would.

On the Raspberry Pi image, an `openavc-info.service` also displays the IP address and access URLs on the HDMI console at boot, so you can find the device on the network even without mDNS.

### Panel brightness and dimming

A panel that shows the same page all day and all night can leave a faint permanent ghost of that page on the screen. Dimming the picture when nobody is using it slows that down considerably, so **it is on by default**: five minutes with no touch, dimmed to 20%.

On hardware where OpenAVC drives its own touch screen, Programmer > Settings > **Panel Display** offers:

- **Brightness** — the panel's normal brightness, set here for every panel the project is deployed to. Until you set it, each panel keeps whatever its own screen is set to. Once you have set it, the panel's own brightness control still works on top of it, and keeps working until you change this value again.
- **Dim the panel when idle**, and **Dim after** — the minutes of no touch before it fades.
- **Dim to** — a percentage of the panel's normal brightness. It is a percentage rather than a fixed level so a panel already turned down for a dark space dims further instead of getting brighter. **Set it to 0 to black the screen out instead**: the backlight goes as low as the panel allows and the page is covered, so it reads as switched off from across the room. A touch brings it straight back.
- **Stay bright while** — an optional state value that holds the panel at full brightness while it is on. A meeting in progress generates no touches, so a plain timer would dim the panel in the middle of a presentation. Point this at whatever your project already sets when the space is in use: a system-on variable, or a display's power state.
- **Waking touch also presses the button** — off by default, so the first touch on a dimmed panel only brings the brightness back. Nobody mutes a live room by tapping a screen they could not read.

The screen is never put to sleep, even when blacked out. On panel hardware a sleeping screen cannot be woken by touching it, only by the power button, which on a wall-mounted panel is no better than a dead one.

The section appears only on hardware where OpenAVC drives the display itself. On a panel running the OpenAVC Panel app against a server elsewhere, screen timeout and brightness are the tablet's own settings.

### Settings that travel with the project

Panel display settings, and the device retry interval, are stored **in the project file** rather than per system. Set them once, and every system you deploy that project to gets them: a cloud template pushed to a hundred panels carries them, and so does a project you export and open somewhere else.

That is deliberately limited to settings whose worst case is a panel that looks wrong. Anything that decides how a system is *reached* stays with the individual system and never travels: network address and ports, passwords and API keys, cloud pairing, and certificates. A project file moves around, so a mistake in one of those would take a whole fleet off the network at once with no way to undo it from the panel.

### Raspberry Pi: OS login and SSH

The Pi appliance image ships with the operating-system login locked down:

- There is **no default OS password**. The `openavc` Linux account is locked in the image, so there is no `openavc/openavc` shared login to exploit. The kiosk display still auto-starts (auto-login does not use a password).
- The admin password you set on the first-run **Create admin password** screen becomes the OS console/SSH login for the `openavc` user as well — one credential for both. Changing it in **Settings > Access > Programmer login** re-syncs the OS login. A forgotten one is reset from the SD card ([Forgot the Programmer Password](getting-started.md#forgot-the-programmer-password)).
- **SSH is off by default.** Enable it with the **Enable SSH** toggle in **Settings > Access** when you need remote console access; log in as `openavc` with the admin password. Turn it off from the same toggle.

This applies only to the Pi appliance image. A generic Linux `install.sh` host runs OpenAVC as an unprivileged service account and does not manage the OS login or `sshd` — set those up yourself as usual.

## Authentication

Packaged installs (Windows, macOS, Linux, Docker, Pi) start unclaimed: the first person to open the Programmer IDE sees a setup screen that sets the admin password, so a shipped controller is never left open on the network. The setup screen opens at the system's address, its computer name, a name on its certificate or a name in `network.host_names`; at any other name the Programmer says to open it at the address. A from-source development checkout runs open by default; set a programmer password before letting it accept connections from the network. To run an instance intentionally open (for example behind your own SSO reverse proxy), set `auth.allow_anonymous` to `true` and restrict reachability at the proxy.

The Panel UI never asks an end user for a password. Who may open it is **Panel access** (Settings > Access). With **Approved panels only**, the default, a new tablet or browser waits on a screen showing a six-digit code until you approve it once, from the notice in the Programmer, from the Dashboard's **Panels** list (from the office through OpenAVC Cloud too), or with the admin password typed on the panel; it then stays approved until revoked. With **Anyone on the network**, any device that can reach the port opens the panel at the system's address, at its computer name, or at a name on its certificate. A browser that opens it at any other name, such as one your own DNS gives the system, is approved once like a new tablet; to let panels in at that name without approval, add it under **Names for this system** below the Panel access choices. The device's own screen, a panel opened through OpenAVC Cloud and the Programmer's preview never wait.

A system updated from a version before Panel access existed keeps its panels connected: it comes up as **Anyone on the network**, the Programmer says so once, and you switch to **Approved panels only** when you are ready. A fresh install starts as **Approved panels only**. The decision is written to `system.json` on that first start, so it is made once.

### When to set each credential

| Setting | Environment Variable | When to use it |
|---------|---------------------|----------------|
| `auth.programmer_password` | `OPENAVC_PROGRAMMER_PASSWORD` | **Set this when the server is network-accessible** and you want to prevent other people on the network from opening the Programmer IDE and modifying your project. The browser will prompt for a password. This is for humans logging in via a browser. Optionally set `auth.programmer_username` (`OPENAVC_PROGRAMMER_USERNAME`) to require a specific username; when it is unset, any username is accepted with the correct password. First-run setup and **Settings > Access > Programmer login** take a password of at least 8 characters. Stored as a salted scrypt hash, so it cannot be read back out of `system.json`; a plain password written into that file by hand still works and is converted to a hash on the next start. |
| `auth.api_key` | `OPENAVC_API_KEY` | **Set this if you have third-party integrations** (control scripts, middleware, or external software) that connect to the OpenAVC REST API or WebSocket. Provide the key to those systems via the `X-API-Key` header. Not needed unless you are building custom integrations. Set a programmer password alongside it — a key on its own cannot open the Programmer in a browser. **Settings > Access** generates one on request; copy it before saving, because it is stored as a salted hash and cannot be read back. A key written into `system.json` by hand still works and is converted on the next start. |

If the admin password is lost, [Forgot the Programmer Password](getting-started.md#forgot-the-programmer-password) has the reset for each kind of install. The instance returns to unclaimed and offers the "create admin password" screen again.

If the API key is lost, generate a new one in **Settings > Access** and update whatever integrations use it. It cannot be read back out of `system.json` either.

If a system ends up with an API key and no password — from `OPENAVC_API_KEY`, or a hand-written `system.json` — the Programmer will not open in a browser. Set a password using the key you still hold:

```bash
curl -X PATCH http://<host>:8080/api/system/config \
  -H "X-API-Key: <your key>" -H "Content-Type: application/json" \
  -d '{"auth": {"programmer_password": "<new password>"}}'
```

Or set `auth.programmer_password` in `system.json` and restart; it is converted to a hash on that start.

The password is for humans (browser login), the API key is for machines (HTTP headers). If both are set, either credential is accepted.

**An API key is not a substitute for the password.** It is only accepted in the `X-API-Key` header, which a browser cannot send when you open a page, and the Programmer's sign-in screen only takes a password. So a system with a key and no password answers integrations normally and cannot be opened in any browser. Settings refuses to save a key unless a password is set as well, and refuses to clear the password while a key is set. A key supplied through `OPENAVC_API_KEY`, or written into `system.json` by hand, is not stopped that way, so the server writes a warning to the log at startup instead.

### What gets protected

When at least one credential is configured:
- `/api/status` and `/api/health` remain open (no auth), along with the bootstrap endpoints the login and setup screens need (`/api/auth/required`, `/api/startup-status`, `/api/setup/status`, `/api/cloud/status`) and the CA certificate download at `/api/certificate`
- All other REST endpoints, including `/api/library`, require HTTP Basic or `X-API-Key`
- The `/programmer` static files are served without credentials; the IDE shows a login screen, and every API call it makes requires credentials
- A panel WebSocket connection carries no credential and is restricted to touch-panel interactions. It is admitted by Panel access (an approved panel, the device's own screen, a cloud tunnel, or the **Anyone on the network** setting, for a browser that opened the panel at one of the system's own names); anything else is closed with code 4010 and the page shows the waiting screen. A socket a page at another address opens (another website, a custom control's frame) gets none of these and is closed with code 4015, unless it presents the admin credential. Programmer WebSocket connections authenticate via the `X-API-Key` header, the browser's cached HTTP Basic credentials, or an `auth.`-prefixed WebSocket subprotocol token
- The Panel UI at `/panel` is served to anyone; whether it connects is Panel access, never a login (it's a touch screen, not a config tool)

## HTTPS

HTTPS is off by default. OpenAVC typically runs on an isolated AV VLAN where plain HTTP is the convention (Crestron and Extron web UIs also default to HTTP). Turn HTTPS on when you need it: corporate or higher-ed networks that block HTTP, public Wi-Fi between the panel and the server, or browser features that require a secure context (clipboard, notifications).

### Enabling from the Programmer IDE

The supported path:

1. Open the Programmer IDE and go to **Settings > Security**.
2. Toggle **Enable HTTPS** on.
3. Leave **Auto-generate (recommended)** selected unless your organization has its own CA.
4. Click **Save**.
5. Restart the server (the banner tells you a restart is required).
6. Reopen the IDE at `https://<host>:8443/programmer`. The browser shows a one-time warning the first time it sees the self-signed cert; click through, or install the CA cert on each device that needs warning-free access (see "Installing the CA" below).

The Security card shows live cert details (subject, issuer, fingerprint, SAN list, expiry, warnings) once the TLS listener is running.

### Enabling without the IDE

For headless deployments, set the environment variables before starting the server:

```bash
export OPENAVC_TLS_ENABLED=true
export OPENAVC_TLS_PORT=8443                 # optional, defaults to 8443
```

Or edit `{data_dir}/system.json`:

```json
"tls": {
    "enabled": true,
    "port": 8443
}
```

Then restart the server. On first start with TLS on, OpenAVC generates a self-signed CA and server cert under `{data_dir}/tls/`. The server certificate is valid for 397 days and the CA for ten years. The certificate covers `localhost`, `127.0.0.1`, the computer's name (and its `.local` form, the name the setup screen shows) and its network addresses. The server signs it again by itself, with no restart, when an address or name changes and before it expires.

### Providing your own certificate

If your organization has an internal CA and you'd rather use a cert signed by it, switch to **Use my own certificate** in the IDE (or set `tls.auto_generate` to false in `system.json`) and point `tls.cert_file` / `tls.key_file` at the PEM files. Both must be absolute paths on the server's filesystem. Wildcard certs work as long as the SAN matches the hostname clients use.

If the cert is missing, unreadable, or malformed, OpenAVC refuses to start the TLS listener and writes a precise error to the startup log. It does **not** silently fall back to HTTP. Fix the cert configuration and restart. An expired certificate is still served, with a warning in the log.

### HTTP-to-HTTPS redirect

When HTTPS is enabled, OpenAVC also runs a tiny HTTP listener on the original port (8080 by default) that redirects every request to the HTTPS URL with a temporary redirect (302/307), so nothing caches a permanent redirect that would outlive a later decision to turn HTTPS back off. This keeps old bookmarks, printed QR codes, and panel apps pointed at `http://` working without any user action. Disable it in Settings > Security if you want to take port 8080 down entirely.

A panel page already open in a browser on the plain address when HTTPS is turned on displays the address it is served at now, such as `https://192.168.1.20:8443/panel`, and reconnects by itself if HTTPS is turned off again. Open that address on the panel and accept the certificate warning once, or install the CA on the panel device (see "Installing the CA" below). With a trusted certificate from OpenAVC Cloud the page moves by itself (see "Trusted certificates without any client setup").

A browser **on the server itself** (`http://localhost:8080`, `http://127.0.0.1:8080`) is served the interface directly instead of being redirected. Two reasons. HTTPS uses a self-signed certificate unless you supply one, and a browser will not open a WebSocket to a certificate it does not trust, so a panel running on the machine's own screen would draw and then sit there offline. And if a certificate ever goes wrong, the machine itself is still a way in without editing files by hand. Nothing is exposed by this: the request has to come from the machine, and anything already on the machine can read the certificate off disk. Everything arriving over the network is redirected to HTTPS exactly as before.

### Installing the CA on panel devices

Auto-generated certs are signed by an internal CA that no client trusts out of the box. Until you install the CA, browsers and the panel apps show a warning. To install it warning-free:

1. From any browser on the same network, visit `https://<server>:8443/api/certificate` (no auth required) — or click **Download CA certificate** in Settings > Security.
2. Transfer the downloaded `openavc-ca.crt` to the panel device (email, AirDrop, USB).
3. **iOS:** open the file, then **Settings > General > VPN & Device Management > Install Profile**. After install, also enable trust under **Settings > General > About > Certificate Trust Settings**.
4. **Android:** open the file via **Settings > Security > Encryption & credentials > Install a certificate > CA certificate** (path varies by manufacturer).
5. **Windows / macOS / Linux:** add the cert to the system trust store (or browser trust store, depending on the browser).

Each device needs this once. When the server's address or name changes, it signs a new certificate with the same CA within about a minute, with no restart, and renews that certificate the same way before it expires. The CA itself is good for ten years.

The server makes a new CA, which every device then needs installed, in these cases:

- Its certificate was made by OpenAVC 0.42 or earlier. The first restart after an address change makes a new CA one last time.
- It moves to a public address it did not have when the CA was made. A fixed address or a DHCP reservation prevents this.
- The `tls` folder in its data folder is deleted, or the server is installed again without it.

The server keeps a signing key so it can do this (`tls/signer.key`, readable only by the account OpenAVC runs as and by administrators). That key can sign certificates only for private and local addresses, `.local` names, the name `openavc`, and the server's own name and public address, so a copy of it cannot be used to imitate a website on the internet. It is in no backup, export or support report. If someone may have copied it, delete the `tls` folder, restart the server, remove the old CA from each device and install the new one.

Safari on an iPhone, iPad or Mac refuses a certificate made by OpenAVC 0.42 or earlier even with its CA installed. To replace it, delete the `tls` folder, restart the server and install the new CA.

A computer name made only of letters, such as `boardroom`, is left off the certificate, because a name like that can also be the ending of internet addresses. Open the server at `boardroom.local` or at its IP address instead.

### Trusted certificates without any client setup

If the system is paired with OpenAVC Cloud, you can skip CA installs entirely: **Settings > Security** offers a one-click trusted certificate. The cloud obtains a publicly trusted certificate for the system (the private key never leaves the server), and the HTTP listener sends clients to a certified URL that any browser accepts with a normal padlock. Browsers first get a quick in-page reachability check, so a device that cannot resolve the certified name (blocked resolver, no internet at the venue) automatically lands on the bare-IP HTTPS URL with the standard warning instead of a dead page. After the restart that turns HTTPS on, a panel page left open on the plain address reloads and goes to the certified URL, and a panel approved before stays approved there. Nothing needs to be installed on client devices, which makes it the right choice for guest and BYOD scenarios. Network details, including the DNS rebind exception some routers need, are in the [network and security cut sheet](it-network-guide.md).

### Reverse-proxy deployments

If you front OpenAVC with nginx, Caddy, or another reverse proxy that terminates TLS for you, leave OpenAVC's `tls.enabled` at false and let the proxy do the work. Set `tls.redirect_http` to false if you want OpenAVC to skip its own redirect listener (the proxy will handle that too). The proxy must pass on the address the browser opened, or panels and first-run setup are refused. For that and the client addresses OpenAVC sees behind it, see [Behind a reverse proxy](hardened-deployment.md#behind-a-reverse-proxy).

## Short URLs (port 80 redirect)

By default, people have to include the port when typing an address: `http://192.168.1.20:8080/panel`. Turning on **Short URLs** in **Settings > Network** adds a small listener on port 80 that forwards every request to the real port, so `http://192.168.1.20/panel` just works. It composes with HTTPS and trusted certificates: with those on, typing the bare IP lands directly on the padlocked page. The listener serves no content, only redirects, and it is best-effort: if something else on the machine owns port 80, OpenAVC logs a warning and starts normally without it. Changing the toggle takes effect after a restart. Also set the environment variable `OPENAVC_PORT80_REDIRECT=true` for headless setups.

While the listener is up, the addresses OpenAVC shows people — the Panel Access card, its QR code and printed poster, the device setup screen, and the startup log — drop the port automatically. If the listener could not bind, those surfaces keep showing the full address with the port, so a displayed URL always works as shown. A device that opens the panel through either address waits for approval like any other.

Platform notes:

- **Windows:** works as-is when port 80 is free (IIS or other web servers may own it).
- **Linux (service installs):** binding port 80 as a non-root service needs `CAP_NET_BIND_SERVICE`. The service unit grants it on fresh installs and Raspberry Pi images, and an existing install picks it up with its next in-app update, which brings the service unit up to date.
- **Docker:** with the single-room compose file (host networking), an image from version 0.40.0 opens port 80 the way a Linux service install does, unless the container drops its capabilities. With an older image, a container that drops them, or bridge networking, front it with a reverse proxy instead.

## Health Check

`GET /api/health` returns server health with no authentication required. Use this for monitoring tools, load balancers, and container orchestration health checks.

It answers `200` only while the server is running. While the server is starting, after a start that failed, and from the moment a restart or a stop begins, it answers `503` with what the server is doing (`starting`, `failed` or `stopping`) and the version:

```json
{ "status": "stopping", "version": "0.22.0" }
```

`GET /api/startup-status` gives the reason when a start failed.

### When a start fails

A start that fails shows its reason on every OpenAVC page (the Programmer, the panel and the screen on the system itself), and on the Windows tray icon and the Mac menu bar, once. After **Restart now** in Settings, the restart dialog shows the reason and what happens next, and reconnects once a start succeeds; a Programmer tab already open shows the reason until then, and a touch panel already open switches to the reason and back to its page once a start succeeds. What happens next:

- **Installed as a service** (Windows, Linux, the Raspberry Pi image, macOS, Docker, appliance hardware): the page shows the reason and counts down for about a minute, then OpenAVC starts again by itself, up to three times in a row. If those fail too, it stays on the page with the reason and a **Start again** button.
- **Run by hand** (`python -m openavc.main`): it stays on the page with the reason and **Start again** at once.

The reason stays on the tray and the menu bar through each try, until a start succeeds. **Start again**, a restart of the service and a restart of the computer each make a fresh start, with its own three tries. Anyone who can see the page can press **Start again**; it does nothing unless the start failed.

`GET /api/startup-status` says which: `held` is `true` while it waits for **Start again**, and `retry_in` is the number of seconds until it tries again (`null` otherwise).

### When part of a start fails

Some parts of a start can fail without stopping it: the cloud connection, the announcement panels use to find the server, Inter-System Communication, the update checks, panel software updates, the start-up backup, the scripts, the driver library or the plugins. OpenAVC starts without that part and keeps running, except the first start after an update without its update checks, which rolls the update back ([System Updates](updates.md#automatic-rollback)). The Programmer then says which parts did not start, each with a sentence about what is missing, when it opens and again after each restart, until you close the notice. The [log file](logging-and-backups.md#logs) has the reason. `GET /api/startup-status` lists them as `problems`.

The Docker image's own health check asks `/api/startup-status` on the port the server is listening on (the HTTPS port when HTTPS is on), so it follows a port changed in Settings or set with `OPENAVC_PORT`. The container reports healthy only while the server is running, and `docker inspect` shows what the server last said, with the reason when a start failed:

```bash
docker inspect --format '{{json .State.Health}}' openavc
```

A running server answers:

```json
{
    "status": "healthy",
    "version": "0.22.0",
    "uptime_seconds": 3600.5,
    "update_available": "",
    "devices": {
        "total": 5,
        "connected": 4,
        "disconnected": 1,
        "orphaned": 0,
        "disabled": 0
    },
    "cloud": { "connected": true }
}
```

`update_available` is the version of a newer release if the periodic update check has found one, or an empty string when the server is up to date. It reflects the last cached check result and never triggers a network check itself. The device counts add up to `total`: `connected` and `disconnected` cover enabled devices (a device whose driver could not set it up, or whose settings could not be worked out, counts as disconnected), `orphaned` counts devices whose driver is not installed, and `disabled` counts devices turned off in the project.

## Security Notes

- Communication is HTTP by default, suitable for isolated AV VLANs.
- HTTPS is available as a built-in opt-in (see the HTTPS section above). Auto-generated self-signed cert by default, or supply your own cert/key for environments with an internal CA. Reverse-proxy TLS is still supported for deployments that prefer it.
- ISC (inter-system communication) uses a shared auth key for system-to-system traffic, and switches to `wss://` automatically when peers advertise HTTPS.
- Packaged installs accept connections from any network so panels on other devices can connect; set a Programmer password (the first-run prompt) on any networked deployment, and an API key as well if you have integrations. A from-source install accepts connections from this computer only until you change it. Settings > Network > **Accept connections from** narrows either to one adapter.

## See Also

- [Getting Started](getting-started.md). Installation and first run
- [Programmer Overview](programmer-overview.md). IDE walkthrough
- [System Updates](updates.md). Update management and rollback
- [Network & Security Cut Sheet](it-network-guide.md). IT network requirements and firewall rules
- [Hardened Deployment Profile](hardened-deployment.md). The settings, firewall commands and checklist for a locked-down system
- [Security Overview](security-overview.md). What each part of OpenAVC is trusted with, and what runs code on the server
- [Device Simulator](simulator.md). Test without real hardware
