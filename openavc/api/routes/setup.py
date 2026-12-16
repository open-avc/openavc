"""Device setup screen.

Served at GET /setup (no /api prefix). This is the screen an appliance
deployment (Pi image kiosk, dedicated panel) shows on its own display until
the device is programmed: connection info, the Programmer URL, and the
first-run claim instructions. It replaces the static info page the Pi kiosk
script used to generate — the data here is live, so plugging in an ethernet
cable or claiming the instance updates the screen without a reboot.

The page polls GET /api/setup/status. Host/network identifiers (IP, hostname,
URLs) follow the same disclosure rule as /api/status — authenticated callers
get them, anonymous remote callers on a claimed instance do not — with one
addition: loopback callers always get them, because a loopback caller is the
device's own kiosk browser rendering the device's own address.

The page auto-switches to /panel as soon as the loaded project has panel
content, so an appliance display flips from setup screen to room panel the
moment the integrator's UI arrives — live, no reboot, no kiosk toggle.
Open /setup?stay=1 to read the screen without being redirected.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from openavc.api.host_policy import PublicProgrammerRoute
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasicCredentials

from openavc import host_control, listen
from openavc.api._engine import _get_engine
from openavc.api.auth import (
    _basic,
    auth_state,
    is_claimed,
    programmer_auth_satisfied,
)
from openavc.api.routes.system import cloud_remote_access_set_up, own_screen_opens_programmer
from openavc.ui.page_review import RENDERED_TYPES
from openavc.ui.page_rules import any_master_draws
from openavc.updater.panel_software import panel_software_summary
from openavc.utils.hostnames import resolvable_hostname
from openavc.api.auth import local_console_auth_satisfied
from openavc.version import __version__

router = APIRouter(route_class=PublicProgrammerRoute)
open_router = APIRouter(route_class=PublicProgrammerRoute)

# ssh_status() shells out to systemctl on a Pi; don't do that for every
# 3-second poll from the kiosk. Cached with a short TTL.
_SSH_CACHE_TTL = 10.0
_ssh_cache: tuple[float, dict] | None = None


def _ssh_info() -> dict:
    global _ssh_cache
    now = time.monotonic()
    if _ssh_cache is not None and now - _ssh_cache[0] < _SSH_CACHE_TTL:
        return _ssh_cache[1]
    info = host_control.ssh_status()
    _ssh_cache = (now, info)
    return info


def _effective_endpoint() -> tuple[str, int]:
    """Return (protocol, port) for the URLs shown on the setup screen.

    The setup screen's URL is read off a display and typed by hand, so prefer
    the form that is shortest to type and lands best. When TLS is on, its
    HTTP redirect listener upgrades a typed http URL to HTTPS — and to the
    certified hostname when a trusted certificate is active — so the http
    form is both shorter and lands with no browser warning whenever that is
    possible. Only when the redirect listener is disabled is the direct HTTPS
    URL the one to show. The port-80 listener (when actually bound — it is
    best-effort) lets the URL drop the port entirely. Always what the server
    is listening on (``listen.running``): a port or HTTPS saved in Settings
    moves nothing until the restart.
    """
    return listen.running().typed_endpoint()


def _base_url(proto: str, host: str, port: int) -> str:
    if (proto == "http" and port == 80) or (proto == "https" and port == 443):
        return f"{proto}://{host}"
    return f"{proto}://{host}:{port}"


def _panel_has_content(engine) -> bool:
    """Whether the loaded project has anything for the panel to show.

    This is the signal an appliance display uses to decide between the setup
    screen and the panel. Three things count, because three things draw: an
    element on a page, a master element that draws on one of the pages, and a
    custom page, which fills the screen from the author's own file and carries
    no elements at all. The shipped seed project has a single empty page, so a
    fresh appliance stays on the setup screen until the integrator builds UI.

    Whether a master draws on a page is the page rules' ``master_draws_on``,
    which the panel's ``masterDrawsOn`` is held to: a hidden master, one whose
    ``pages`` names no regular page there is, and one of a type the panel does
    not draw leave the display on the setup screen, rather than switching it to
    a panel that says only that the page has no controls yet.

    The custom-page arm is what keeps a finished project off the setup
    screen: without it an integrator who builds the room entirely out of
    their own pages has a working panel that no appliance display will show.
    The panel's ``isCustomPage`` (``web/panel/modules/pages.js``) reads the
    same two fields.
    """
    project = getattr(engine, "project", None)
    if project is None:
        return False
    ui = getattr(project, "ui", None)
    if ui is None:
        return False
    for page in ui.pages:
        if page.elements:
            return True
        if getattr(page, "render_mode", "") == "custom" and getattr(page, "custom_file", None):
            return True
    return any_master_draws(ui.master_elements, ui.pages, RENDERED_TYPES)


@open_router.get("/setup/status")
async def setup_status(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(_basic),
) -> dict[str, Any]:
    """Live data for the device setup screen.

    Open so the kiosk browser can poll it before the instance is claimed.
    The ``network`` block (IP, hostname, access URLs, SSH state) is included
    only for the device's own console or authenticated callers — same
    anti-reconnaissance posture as /api/status. A request proxied in over a
    cloud tunnel arrives from loopback but is not the console, so it needs
    the credential like any other remote caller.
    """
    engine = _get_engine()
    state = auth_state()

    project_name = engine.project.project.name if engine.project is not None else None

    payload: dict[str, Any] = {
        "state": state,
        "claimed": is_claimed(),
        "project_name": project_name,
        "panel_has_content": _panel_has_content(engine),
        "version": __version__,
        "panel_software": panel_software_summary(getattr(engine, "state", None)),
        "network": None,
    }

    if not (local_console_auth_satisfied(request) or programmer_auth_satisfied(request, credentials)):
        return payload

    # Re-detect rather than serve the startup cache: a device that boots
    # before its network is up must show the address as soon as the cable
    # goes in. Detection blocks (route lookup + gethostname), so off-loop.
    local_ip, hostname, all_ips = await asyncio.to_thread(engine.refresh_network_info)
    online = local_ip != "127.0.0.1"
    proto, port = _effective_endpoint()

    # The name to type, decided once in utils.hostnames: ".local" belongs on a
    # bare name only, and this screen is read on macOS and on FQDN-configured
    # hosts as well as on an appliance. Empty when the host has no real name
    # of its own (a chroot answers "localhost").
    mdns_name = resolvable_hostname(hostname) or None

    # A server accepting connections from this computer only serves NOTHING
    # on any of the addresses below -- the kernel refuses the connection --
    # and this screen's whole job is telling somebody which URL to open. So
    # the address it offers is the one that works, and the page says why the
    # others are missing. With one adapter chosen, only its addresses work.
    plan = listen.running().plan
    local_only = plan.local_only
    if plan.mode == listen.MODE_ADAPTER and not local_only:
        all_ips = listen.adapter_addresses(plan, all_ips)
        local_ip = all_ips[0]

    # The appliance's own screen shows only the panel: it has no address bar
    # to type localhost into, so under this computer only there is no URL to
    # offer at all, and the page names the ways into the Programmer that are
    # left.
    own_screen = await asyncio.to_thread(own_screen_opens_programmer)
    cloud = await asyncio.to_thread(cloud_remote_access_set_up)

    # Prefer the routable IP; fall back to mDNS when there is a usable name.
    if local_only and not own_screen:
        base = None
    elif local_only:
        base = _base_url(proto, "localhost", port)
    elif online:
        base = _base_url(proto, local_ip, port)
    elif mdns_name:
        base = _base_url(proto, mdns_name, port)
    else:
        base = None

    # On a multi-homed controller the top pick is only a best guess — which
    # address works depends on which network the person reading the screen is
    # on. Send every leg with its own Programmer URL so they can pick. The
    # addresses stay on the screen when the bind is loopback (they are still
    # true of the machine, and they are what the integrator needs once the
    # bind is opened); the URLs built from them do not.
    ips = all_ips if online else []
    other_urls = (
        []
        if local_only
        else [f"{_base_url(proto, addr, port)}/programmer" for addr in ips[1:]]
    )

    payload["network"] = {
        "online": online,
        "local_only": local_only,
        "bind_address": plan.legacy_bind,
        "listen_label": plan.label,
        "listen_problem": plan.problem.message if plan.problem else None,
        "own_screen_opens_programmer": own_screen,
        "cloud_remote_access": cloud,
        "ip": local_ip if online else None,
        "ips": ips,
        "hostname": mdns_name,
        "protocol": proto,
        "port": port,
        "programmer_url": f"{base}/programmer" if base else None,
        "panel_url": f"{base}/panel" if base else None,
        "other_programmer_urls": other_urls,
        "ssh": await asyncio.to_thread(_ssh_info),
    }
    return payload


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#1a1a2e">
<title>OpenAVC Setup</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  /* Everything is sized in rem, and the rem grows with the screen: this page
     is read off whatever display the box drives, and a small one (800x480)
     showed it at a size nobody could read. 16px on a phone, up to 22px from a
     600px-tall screen up. */
  html { height: 100%; font-size: clamp(16px, calc(2.5vmin + 9px), 22px); }
  /* min-height, not height: when the page is taller than the screen the body
     grows and scrolls from the top. A fixed height centres the overflow, which
     pushes the top of the page above the screen where scrolling cannot reach. */
  body {
    min-height: 100%;
    background: #1a1a2e;
    color: #e0e0e0;
    font-family: 'Inter', system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    display: flex; align-items: center; justify-content: center;
    padding: 1.5rem;
    -webkit-font-smoothing: antialiased;
  }
  .container { width: 100%; max-width: 35rem; text-align: center; }
  .logo {
    font-size: 2rem; font-weight: 700; color: #8AB493;
    margin-bottom: 0.15rem; letter-spacing: -0.5px;
  }
  .subtitle { font-size: 0.85rem; color: #888; margin-bottom: 1.5rem; }
  .headline { font-size: 1.15rem; font-weight: 600; color: #fff; margin-bottom: 0.5rem; }
  .lede { font-size: 0.85rem; color: #aaa; line-height: 1.5; margin-bottom: 1.25rem; }
  .lede strong { color: #8AB493; font-family: 'SF Mono', 'Consolas', 'Liberation Mono', monospace; }
  .card {
    background: #16213e; border: 1px solid #2a2a4a; border-radius: 10px;
    padding: 1rem 1.25rem; margin-bottom: 1rem; text-align: left;
  }
  .card h2 {
    font-size: 0.75rem; text-transform: uppercase; letter-spacing: 1px;
    color: #8AB493; margin-bottom: 0.75rem;
  }
  .field {
    display: flex; justify-content: space-between; align-items: baseline;
    padding: 0.4rem 0; border-bottom: 1px solid #2a2a4a;
  }
  .field:last-child { border-bottom: none; }
  .label { color: #888; font-size: 0.8rem; flex-shrink: 0; margin-right: 1rem; }
  .value {
    font-family: 'SF Mono', 'Consolas', 'Liberation Mono', monospace;
    font-size: 0.8rem; color: #fff; text-align: right; word-break: break-all;
  }
  /* Multi-homed hosts list one address per line. */
  .value.multiline { white-space: pre-line; }
  .btn {
    display: inline-block; padding: 0.875rem 2.5rem; border-radius: 12px;
    font-size: 1rem; font-weight: 500; text-decoration: none;
    background: #8AB493; color: #fff; margin-bottom: 1rem;
  }
  .hint {
    background: #1a2340; border: 1px solid #2a2a4a; border-radius: 10px;
    padding: 1rem 1.25rem; text-align: center;
  }
  .hint p { color: #888; font-size: 0.8rem; line-height: 1.4; }
  .hint strong { color: #8AB493; }
  .version { margin-top: 1.25rem; font-size: 0.7rem; color: #555; }
  .netcfg-toggle {
    background: none; border: 1px solid #2a2a4a; border-radius: 10px;
    color: #8AB493; font-size: 0.8rem; font-family: inherit;
    padding: 0.6rem 1.25rem; width: 100%; cursor: pointer; margin-bottom: 1rem;
  }
  .iface-block { padding: 0.5rem 0; border-bottom: 1px solid #2a2a4a; }
  .iface-block:last-child { border-bottom: none; }
  .iface-title { font-size: 0.8rem; color: #fff; font-weight: 600; margin-bottom: 0.4rem; }
  .iface-state { color: #888; font-weight: 400; }
  .net-form { display: grid; grid-template-columns: 7.5rem 1fr; gap: 0.45rem 0.75rem; align-items: center; margin: 0.5rem 0; }
  .net-form label { color: #888; font-size: 0.8rem; }
  .net-form input[type=text], .net-form input[type=password] {
    background: #1a1a2e; border: 1px solid #2a2a4a; border-radius: 6px;
    color: #fff; font-family: 'SF Mono', 'Consolas', monospace; font-size: 0.8rem;
    padding: 0.45rem 0.6rem; width: 100%;
  }
  .net-form input[disabled] { opacity: 0.4; }
  .net-form .radio-row { display: flex; gap: 1.25rem; color: #ccc; font-size: 0.8rem; }
  .net-btn {
    background: #8AB493; border: none; border-radius: 8px; color: #fff;
    font-size: 0.8rem; font-family: inherit; font-weight: 500;
    padding: 0.5rem 1.25rem; cursor: pointer;
  }
  .net-btn.secondary { background: #2a2a4a; color: #ccc; }
  .net-btn[disabled] { opacity: 0.5; cursor: default; }
  .net-msg { font-size: 0.75rem; line-height: 1.4; margin-top: 0.5rem; }
  .net-msg.ok { color: #8AB493; }
  .net-msg.warn { color: #d0b070; }
  .net-msg.err { color: #d08080; }
  .wifi-list { list-style: none; margin-top: 0.5rem; }
  .wifi-list li {
    display: flex; justify-content: space-between; align-items: center;
    padding: 0.5rem 0.25rem; border-bottom: 1px solid #2a2a4a;
    color: #fff; font-size: 0.8rem; cursor: pointer;
  }
  .wifi-list li:last-child { border-bottom: none; }
  .wifi-meta { color: #888; font-size: 0.75rem; font-family: 'SF Mono', 'Consolas', monospace; }
  .offline-banner {
    display: none;
    background: #3a2a2a; border: 1px solid #5a3a3a; border-radius: 10px;
    color: #d0a0a0; font-size: 0.8rem; padding: 0.75rem 1rem; margin-bottom: 1rem;
  }
  body.server-offline .offline-banner { display: block; }
  body.server-offline .card, body.server-offline .hint { opacity: 0.5; }
  [hidden] { display: none !important; }
</style>
</head>
<body>
<div class="container">
  <div class="logo">OpenAVC</div>
  <div class="subtitle">Room Control System</div>

  <div class="offline-banner">Waiting for the OpenAVC server&hellip; this screen will recover automatically.</div>

  <div class="headline" id="headline">Starting&hellip;</div>
  <p class="lede" id="lede"></p>
  <a class="btn" id="open-panel" href="/panel" hidden>Open Panel</a>

  <div class="card" id="network-card" hidden>
    <h2>Network</h2>
    <div class="field" id="row-ip"><span class="label">IP Address</span><span class="value" id="net-ip"></span></div>
    <div class="field" id="row-other-ips" hidden><span class="label">Other Addresses</span><span class="value multiline" id="net-other-ips"></span></div>
    <div class="field" id="row-host" hidden><span class="label">Hostname</span><span class="value" id="net-host"></span></div>
    <div class="field"><span class="label">Port</span><span class="value" id="net-port"></span></div>
  </div>

  <div class="card" id="access-card" hidden>
    <h2 id="access-title">Access Over the Network</h2>
    <div class="field"><span class="label">Programmer</span><span class="value" id="url-programmer"></span></div>
    <div class="field"><span class="label">Panel</span><span class="value" id="url-panel"></span></div>
    <div class="field" id="row-other-urls" hidden><span class="label">Or Try</span><span class="value multiline" id="url-others"></span></div>
    <div class="field" id="row-ssh" hidden><span class="label">SSH</span><span class="value" id="ssh-state"></span></div>
  </div>

  <button class="netcfg-toggle" id="netcfg-toggle" hidden>Network Settings</button>

  <div class="card" id="netcfg-card" hidden>
    <h2>Network Settings</h2>
    <div id="netcfg-interfaces"></div>
    <div class="net-msg" id="netcfg-msg"></div>
    <div id="netcfg-wifi" hidden>
      <div class="iface-title" style="margin-top:0.75rem">WiFi</div>
      <label style="display:flex;align-items:center;gap:0.5rem;color:#ccc;font-size:0.85rem;margin-bottom:0.5rem">
        <input type="checkbox" id="wifi-radio"> Enable WiFi
      </label>
      <div id="wifi-controls" hidden>
        <button class="net-btn secondary" id="wifi-scan">Scan for Networks</button>
        <ul class="wifi-list" id="wifi-list"></ul>
        <div class="net-form" id="wifi-join" hidden>
          <label id="wifi-join-label">Password</label>
          <input type="password" id="wifi-psk" autocomplete="off">
          <span></span>
          <span><button class="net-btn" id="wifi-connect">Connect</button>
          <button class="net-btn secondary" id="wifi-cancel">Cancel</button></span>
        </div>
        <div class="net-msg" id="wifi-msg"></div>
      </div>
      <div class="net-msg" id="wifi-radio-msg"></div>
    </div>
  </div>

  <div class="hint" id="hint" hidden>
    <p>This display will switch to the <strong>Panel UI</strong> automatically<br>once a project with panel content is loaded.</p>
  </div>

  <div class="version" id="version"></div>
</div>

<script>
(function () {
  'use strict';
  var failures = 0;
  // ?stay=1 disables the auto-switch to /panel (for reading device info
  // while a project is running).
  var stayHere = /[?&]stay=1/.test(window.location.search);

  // The release this page came from. The screen stays up for months and its
  // polling outlives a restart, so after an update it would go on running
  // the page it loaded before against the updated server. The first version
  // a page hears is its own (it was loaded from that server a moment
  // before); a later one that differs loads the page again. A page loaded
  // again starts with none, so it loads once for each update, never in a
  // loop.
  var ownVersion = null;
  function servesAnotherRelease(version) {
    if (typeof version !== 'string' || !version) return false;
    if (ownVersion === null) {
      ownVersion = version;
      return false;
    }
    return version !== ownVersion;
  }

  function text(id, value) { document.getElementById(id).textContent = value; }
  function show(id, visible) { document.getElementById(id).hidden = !visible; }

  // The lede when nothing on the network can connect and this screen cannot
  // open the Programmer itself.
  function panelOnlyLede(net, state) {
    var cloud = ' Remote access through OpenAVC Cloud keeps working.';
    if (net.listen_problem) {
      return net.listen_problem + ' Once it is back, open the Programmer from a browser on that network and ' +
        (state === 'setup' ? 'create the admin password to claim this controller.' : 'sign in to program this controller.') +
        (net.cloud_remote_access ? cloud : '');
    }
    return net.cloud_remote_access
      ? 'This controller accepts connections from this computer only, so only remote access through OpenAVC Cloud can open the Programmer. To open it from the network, change Accept connections from in Settings > Network and restart.'
      : 'This controller accepts connections from this computer only, and remote access through OpenAVC Cloud isn\\'t set up, so nobody can open the Programmer.';
  }

  function render(s) {
    document.body.classList.remove('server-offline');

    if (s.panel_has_content && !stayHere) {
      window.location.replace('/panel');
      return;
    }

    if (s.state === 'setup') {
      text('headline', 'Set up this controller');
    } else if (s.panel_has_content) {
      text('headline', s.project_name ? '"' + s.project_name + '" is running' : 'Project is running');
    } else {
      text('headline', 'Ready to program');
    }
    show('open-panel', !!s.panel_has_content);
    show('hint', !s.panel_has_content);

    var net = s.network;
    show('network-card', !!net);
    show('access-card', !!(net && net.programmer_url));

    var others = (net && net.other_programmer_urls) || [];
    var lede = document.getElementById('lede');
    if (!net) {
      lede.textContent = 'Connection details are shown on the device itself, or sign in to view them here.';
    } else if (net.local_only && net.own_screen_opens_programmer === false) {
      // This screen shows only the panel, so there is no address to open
      // here: name the ways into the Programmer that are left.
      lede.textContent = s.panel_has_content && s.state !== 'setup' ? '' : panelOnlyLede(net, s.state);
    } else if (!net.online && !net.programmer_url) {
      lede.textContent = 'No network connection detected. Connect an Ethernet cable. This screen updates automatically.';
    } else {
      var url = net.programmer_url;
      // Multi-homed: the address below is the best guess, not the only
      // answer, and nobody is standing here to correct it. A loopback bind
      // has the opposite problem -- there is exactly one address and it is
      // not on the network -- so say that instead of listing alternates.
      var tail = net.listen_problem
        ? ' ' + net.listen_problem + ' Only this device can open it until then.'
        : net.local_only
        ? ' This controller accepts connections from this computer only, so nothing else on the network can reach it. To open it from another machine, change Accept connections from in Settings > Network and restart.'
        : (others.length
          ? ' This controller is on more than one network. If that address does not open, try the others listed below.'
          : '');
      var where = net.local_only
        ? 'From a browser on this device, open '
        : 'From a browser on the same network, open ';
      if (s.state === 'setup') {
        lede.innerHTML = '<span></span><strong></strong> and create the admin password to claim this controller.';
        lede.querySelector('span').textContent = where;
        lede.querySelector('strong').textContent = url;
        lede.appendChild(document.createTextNode(tail));
      } else if (!s.panel_has_content) {
        lede.innerHTML = '<span></span><strong></strong> and sign in to program this controller.';
        lede.querySelector('span').textContent = where;
        lede.querySelector('strong').textContent = url;
        lede.appendChild(document.createTextNode(tail));
      } else {
        lede.textContent = '';
      }
    }

    if (net) {
      show('row-ip', true);
      text('net-ip', net.online ? net.ip : 'No connection detected');
      var otherIps = (net.ips || []).slice(1);
      show('row-other-ips', otherIps.length > 0);
      if (otherIps.length) text('net-other-ips', otherIps.join('\\n'));
      show('row-other-urls', others.length > 0);
      if (others.length) text('url-others', others.join('\\n'));
      show('row-host', !!net.hostname);
      // Already the resolvable form -- the server decides the ".local"
      // suffix, because appending one here doubled it on any host whose
      // name already carried a domain.
      if (net.hostname) text('net-host', net.hostname);
      text('net-port', String(net.port));
      text('access-title', net.local_only ? 'Access From This Device' : 'Access Over the Network');
      if (net.programmer_url) {
        text('url-programmer', net.programmer_url);
        text('url-panel', net.panel_url);
      }
      var ssh = net.ssh || {};
      show('row-ssh', !!ssh.supported);
      if (ssh.supported) {
        text('ssh-state', ssh.enabled ? (net.hostname ? 'ssh openavc@' + net.hostname : 'On') : 'Off (turn on in Settings > Access > SSH access)');
      }
    }

    var ps = s.panel_software;
    text('version', (s.version ? 'v' + s.version : '') +
      (ps && ps.version ? ' \u00b7 Panel software ' + ps.version +
        (ps.pending_version ? ' (update to ' + ps.pending_version + ' ready)' : '') : ''));

    if (net && netAvailable === null) probeNetcfg();
  }

  // --- Network settings (on-device configuration) ---
  // Shown only when /api/system/network answers (a host network backend
  // exists AND this caller is loopback or authenticated). This is how an
  // appliance gets onto a network it isn't on yet: static IP or WiFi
  // credentials entered on the device's own screen.
  var netAvailable = null;
  var wifiPick = null;

  function el(tag, cls, textValue) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (textValue !== undefined) node.textContent = textValue;
    return node;
  }

  function probeNetcfg() {
    netAvailable = false;
    fetch('/api/system/network', { cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) {
        netAvailable = true;
        show('netcfg-toggle', true);
        renderNetcfg(data);
      })
      .catch(function () { netAvailable = false; });
  }

  function refreshNetcfg() {
    fetch('/api/system/network', { cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(renderNetcfg)
      .catch(function () {});
  }

  function renderNetcfg(data) {
    var container = document.getElementById('netcfg-interfaces');
    container.textContent = '';
    (data.interfaces || []).forEach(function (iface) {
      var block = el('div', 'iface-block');
      var title = el('div', 'iface-title',
        iface.device + ' (' + iface.type + ') ');
      title.appendChild(el('span', 'iface-state', iface.state +
        (iface.ip4 && iface.ip4.addresses.length ? ' · ' + iface.ip4.addresses.join(', ') : '')));
      block.appendChild(title);

      if (iface.type === 'ethernet' && !(data.capabilities && data.capabilities.ipv4 === false)) {
        if (!iface.connection) {
          // No editable profile — only blame the cable when the link is
          // actually down.
          var linkUp = iface.state === 'connected' ||
            iface.state.indexOf('connecting') === 0 ||
            !!(iface.ip4 && iface.ip4.addresses.length);
          block.appendChild(el('div', 'net-msg', linkUp
            ? iface.device + ' is connected, but its settings cannot be edited from this screen.'
            : 'No connection profile. Connect a cable and it will appear here.'));
        } else {
          block.appendChild(buildIpv4Form(iface, data.capabilities || {}));
        }
      }
      container.appendChild(block);
    });
    var hasWifi = !!(data.capabilities && data.capabilities.wifi);
    show('netcfg-wifi', hasWifi);
    if (hasWifi) {
      document.getElementById('wifi-radio').checked = data.wifi_enabled === true;
      show('wifi-controls', data.wifi_enabled !== false);
    }
  }

  function buildIpv4Form(iface, caps) {
    var cfg = iface.config || { method: 'auto', addresses: [], gateway: null, dns: [] };
    var form = el('div');
    var radios = el('div', 'net-form');
    var radioRow = el('div', 'radio-row');
    var name = 'method-' + iface.device;

    function radio(value, labelText, checked) {
      var lab = el('label');
      var input = document.createElement('input');
      input.type = 'radio'; input.name = name; input.value = value;
      input.checked = checked;
      lab.appendChild(input);
      lab.appendChild(document.createTextNode(' ' + labelText));
      return lab;
    }
    radioRow.appendChild(radio('auto', 'Automatic (DHCP)', cfg.method !== 'manual'));
    radioRow.appendChild(radio('manual', 'Static IP', cfg.method === 'manual'));
    radios.appendChild(el('label', null, 'Address mode'));
    radios.appendChild(radioRow);
    form.appendChild(radios);

    var fields = el('div', 'net-form');
    function input(labelText, value, placeholder) {
      fields.appendChild(el('label', null, labelText));
      var node = document.createElement('input');
      node.type = 'text'; node.value = value || ''; node.placeholder = placeholder || '';
      node.autocapitalize = 'off'; node.autocomplete = 'off';
      fields.appendChild(node);
      return node;
    }
    var addr = input('Address', cfg.addresses[0] || (iface.ip4 && iface.ip4.addresses[0]) || '', '192.168.1.50/24');
    var gw = input('Gateway', cfg.gateway || (iface.ip4 && iface.ip4.gateway) || '', '192.168.1.1');
    var dns = input('DNS', (cfg.dns && cfg.dns.length ? cfg.dns : (iface.ip4 ? iface.ip4.dns : [])).join(', '), '8.8.8.8, 1.1.1.1');
    form.appendChild(fields);

    var staticOnly = [addr, gw, dns];
    function syncFields() {
      var manual = form.querySelector('input[value=manual]').checked;
      staticOnly.forEach(function (f) { f.disabled = !manual; });
    }
    form.addEventListener('change', syncFields);
    syncFields();

    var applyBtn = el('button', 'net-btn', 'Apply');
    var msg = el('div', 'net-msg');
    form.appendChild(applyBtn);
    if (caps.ipv4_apply === 'reboot') {
      form.appendChild(el('div', 'net-msg', 'Applying a change restarts the device.'));
    }
    form.appendChild(msg);

    var pendingConfirm = false;
    applyBtn.addEventListener('click', function () {
      var manual = form.querySelector('input[value=manual]').checked;
      var body = {
        connection: iface.connection,
        method: manual ? 'manual' : 'auto',
        address: addr.value.trim() || null,
        gateway: gw.value.trim() || null,
        dns: dns.value.split(',').map(function (s) { return s.trim(); }).filter(Boolean),
        confirmed: pendingConfirm
      };
      applyBtn.disabled = true;
      msg.className = 'net-msg';
      msg.textContent = pendingConfirm ? 'Applying…' : 'Checking…';
      fetch('/api/system/network/ipv4', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, body: j }; }); })
        .then(function (resp) {
          applyBtn.disabled = false;
          if (!resp.ok) {
            msg.className = 'net-msg err';
            msg.textContent = resp.body.detail || 'Invalid configuration.';
            pendingConfirm = false; applyBtn.textContent = 'Apply';
            return;
          }
          var b = resp.body;
          if (!pendingConfirm) {
            if (b.warnings && b.warnings.length) {
              msg.className = 'net-msg warn';
              msg.textContent = b.warnings.join(' ') + ' Tap again to apply anyway.';
              pendingConfirm = true; applyBtn.textContent = 'Apply Anyway';
              return;
            }
            pendingConfirm = true;
            applyBtn.click();
            return;
          }
          pendingConfirm = false; applyBtn.textContent = 'Apply';
          // The interface list re-renders after an apply, so the result
          // goes to the shared status line that survives the refresh.
          var shared = document.getElementById('netcfg-msg');
          // Every host network call answers `success` (with `error` beside
          // it when the host said no); `ok` is the backends' own word and
          // never reaches this screen.
          if (b.success && b.reboot) {
            // Saved to the boot configuration; the device is restarting.
            // Skip the refresh — the server is going down with it, and
            // this screen recovers on its own after the boot.
            shared.className = 'net-msg ok';
            shared.textContent = iface.device + ': saved. The device is restarting to apply the new settings.';
            return;
          }
          if (b.success) {
            shared.className = 'net-msg ok';
            shared.textContent = iface.device + ': applied.';
          } else if (b.rolled_back) {
            shared.className = 'net-msg err';
            shared.textContent = iface.device + ': change failed and the previous settings were restored: ' + (b.error || '');
          } else {
            shared.className = 'net-msg err';
            shared.textContent = iface.device + ': ' + (b.error || 'failed to apply.');
          }
          refreshNetcfg();
        })
        .catch(function () {
          applyBtn.disabled = false;
          pendingConfirm = false; applyBtn.textContent = 'Apply';
          msg.className = 'net-msg err';
          msg.textContent = 'Request failed. If the address changed, this screen will recover on its own.';
          refreshNetcfg();
        });
    });
    return form;
  }

  document.getElementById('netcfg-toggle').addEventListener('click', function () {
    var card = document.getElementById('netcfg-card');
    card.hidden = !card.hidden;
    if (!card.hidden) refreshNetcfg();
  });

  document.getElementById('wifi-scan').addEventListener('click', function () {
    var btn = document.getElementById('wifi-scan');
    var msgEl = document.getElementById('wifi-msg');
    btn.disabled = true; btn.textContent = 'Scanning…';
    msgEl.className = 'net-msg'; msgEl.textContent = '';
    fetch('/api/system/network/wifi/scan', { method: 'POST' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) {
        btn.disabled = false; btn.textContent = 'Scan for Networks';
        var list = document.getElementById('wifi-list');
        list.textContent = '';
        (data.networks || []).forEach(function (n) {
          var item = el('li');
          item.appendChild(el('span', null, (n.in_use ? '✓ ' : '') + n.ssid));
          item.appendChild(el('span', 'wifi-meta',
            n.signal + '%' + (n.secured ? ' 🔒' : '')));
          item.addEventListener('click', function () { pickWifi(n); });
          list.appendChild(item);
        });
        if (!(data.networks || []).length) {
          msgEl.textContent = 'No networks found.';
        }
      })
      .catch(function () {
        btn.disabled = false; btn.textContent = 'Scan for Networks';
        msgEl.className = 'net-msg err';
        msgEl.textContent = 'Scan failed.';
      });
  });

  function pickWifi(n) {
    wifiPick = n;
    var join = document.getElementById('wifi-join');
    if (n.secured) {
      join.hidden = false;
      text('wifi-join-label', 'Password for ' + n.ssid);
      document.getElementById('wifi-psk').value = '';
      document.getElementById('wifi-psk').focus();
    } else {
      join.hidden = true;
      connectWifi();
    }
  }

  function connectWifi() {
    if (!wifiPick) return;
    var msgEl = document.getElementById('wifi-msg');
    var btn = document.getElementById('wifi-connect');
    btn.disabled = true;
    msgEl.className = 'net-msg';
    msgEl.textContent = 'Connecting to ' + wifiPick.ssid + '…';
    fetch('/api/system/network/wifi/connect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ssid: wifiPick.ssid, psk: document.getElementById('wifi-psk').value || null })
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, body: j }; }); })
      .then(function (resp) {
        btn.disabled = false;
        if (resp.ok && resp.body.success) {
          msgEl.className = 'net-msg ok';
          msgEl.textContent = 'Connected to ' + wifiPick.ssid + '.';
          document.getElementById('wifi-join').hidden = true;
          refreshNetcfg();
        } else {
          msgEl.className = 'net-msg err';
          msgEl.textContent = resp.body.error || resp.body.detail || 'Connection failed.';
        }
      })
      .catch(function () {
        btn.disabled = false;
        msgEl.className = 'net-msg err';
        msgEl.textContent = 'Connection failed.';
      });
  }

  document.getElementById('wifi-connect').addEventListener('click', connectWifi);
  document.getElementById('wifi-cancel').addEventListener('click', function () {
    document.getElementById('wifi-join').hidden = true;
    wifiPick = null;
  });

  document.getElementById('wifi-radio').addEventListener('change', function () {
    var box = this;
    var enabled = box.checked;
    var msgEl = document.getElementById('wifi-radio-msg');
    box.disabled = true;
    msgEl.className = 'net-msg';
    msgEl.textContent = enabled ? 'Turning WiFi on…' : 'Turning WiFi off…';
    show('wifi-controls', enabled);
    fetch('/api/system/network/wifi/radio', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: enabled })
    })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(new Error('http')); })
      .then(function (d) {
        box.disabled = false;
        if (d && d.success === false) {
          box.checked = !enabled;
          show('wifi-controls', !enabled);
          msgEl.className = 'net-msg err';
          msgEl.textContent = d.error || 'Could not change WiFi.';
          return;
        }
        msgEl.textContent = '';
        setTimeout(refreshNetcfg, 800);
      })
      .catch(function () {
        box.disabled = false;
        box.checked = !enabled;
        show('wifi-controls', !enabled);
        msgEl.className = 'net-msg err';
        msgEl.textContent = 'Could not change WiFi.';
      });
  });

  function tick() {
    fetch('/api/setup/status', { cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (s) {
        failures = 0;
        if (servesAnotherRelease(s.version)) {
          window.location.reload();
          return;
        }
        render(s);
      })
      .catch(function () {
        failures += 1;
        if (failures >= 3) document.body.classList.add('server-offline');
      });
  }

  tick();
  setInterval(tick, 3000);
})();
</script>
</body>
</html>
"""


@router.get("/setup", response_class=HTMLResponse)
async def setup_page() -> HTMLResponse:
    """The device setup screen. All live data arrives via /api/setup/status,
    so the page itself is static and renders even while the engine is busy."""
    return HTMLResponse(_PAGE)
