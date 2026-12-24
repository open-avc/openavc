# Creating Plugins

Developer guide for building OpenAVC plugins. Plugins are Python packages that extend the platform with system-wide integrations, control surfaces, and services.

> For installing and using plugins as an end user, see [Plugins](plugins.md).

## Plugin Extensions

Plugins can contribute content to several places in the Programmer IDE and the touch panel.

### Plugin Views

Plugins can add their own views to the sidebar (below the standard sections). These might show a monitoring dashboard, a routing matrix, or a live state table. Plugin views appear automatically when the plugin is running.

A view is drawn by the IDE from what the plugin declares (a state table, a log, a control surface), or it is a page the plugin draws itself: see [A Page of Your Own in the IDE](#a-page-of-your-own-in-the-ide).

### Status Cards

Plugins can add status cards to the Dashboard. These show key metrics (connection status, message counts, device counts) as compact cards alongside the standard system status. Each metric shows one of the plugin's own state keys (`plugin.<plugin_id>.<name>`); a metric that names any other key is left off the card.

### Device Panels

Plugins can add panels to the device detail page. These appear below the standard device sections and only show when relevant (e.g., a Dante plugin adds audio channel info to Dante-compatible devices).

### Context Actions

Plugins can add action buttons to the Programmer IDE. An action's `context` decides where it appears: a `device` action on the page of each device its `match` names (e.g., "Identify on Dante"), and a `global` or `plugin` action under **Actions** on the plugin's own page (e.g., "Scan Dante Network"). Clicking an action sends the plugin the event it names, and an action can declare a `confirm` question the IDE asks first (e.g., "Clear every route?"). If the action can't be sent, the reason appears below the buttons.

### Panel Elements

Plugins can provide custom panel elements that appear on the touch panel alongside built-in elements like buttons, labels, and faders. Panel elements are rendered in sandboxed iframes, giving the plugin full control over its visual presentation.

Use cases include video previews (NDI/IP camera), custom routing matrices, live audio meters, floor plan overlays, or any domain-specific widget the built-in elements don't cover.

Plugin panel elements appear in the Element Palette under a **Plugins** category. Drag them onto the canvas like any other element. In the Properties panel, you can configure the plugin-specific settings (e.g., source name, display mode) that the plugin author defined.

---

## Panel Element Development

Plugin panel elements use an **iframe-based renderer**. The plugin provides an HTML page that runs inside a sandboxed iframe on the touch panel. The panel and the iframe communicate through a `postMessage` API. The panel sends state updates and configuration to the iframe, and the iframe can send commands and state changes back.

This architecture keeps plugins fully isolated from the panel DOM. A plugin cannot break the panel layout or interfere with other elements.

### Defining Panel Elements

Panel elements are declared in the plugin's `EXTENSIONS` dictionary under the `panel_elements` key:

```python
EXTENSIONS = {
    "panel_elements": [
        {
            "type": "status_display",
            "label": "Status Display",
            "renderer": "iframe",
            "default_size": {"w": 25, "h": 25},
            "config_schema": [
                {
                    "key": "title",
                    "label": "Title",
                    "type": "string",
                    "default": "System Status"
                },
                {
                    "key": "state_key",
                    "label": "State Key",
                    "type": "state_key",
                    "default": ""
                },
                {
                    "key": "style",
                    "label": "Display Style",
                    "type": "select",
                    "options": ["compact", "detailed", "minimal"],
                    "default": "compact"
                }
            ]
        }
    ]
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `type` | Yes | Element type name, unique within this plugin (another plugin may use the same one). Letters, digits, underscores and hyphens only: the Element Palette does not offer an element with any other name, and the panel draws a placeholder for one already on a page. **This also names the renderer file** — the panel loads `panel/<type>.html` (see note below). |
| `label` | Yes | Human-readable name shown in the Element Palette |
| `renderer` | No | `"iframe"`, the only renderer a panel element has |
| `default_size` | Yes | How big the element is when dropped, as a percentage of the page it lands on: `{"w": N, "h": N}`. The UI Builder uses this on drop and on click-to-add; if you omit it the element falls back to roughly a third of the page wide by a bit over a third tall. |
| `config_schema` | No | Array of configuration fields shown in the UI Builder Properties panel. Field types match plugin config (see "Config field types" below): `string`, `text`, `integer`, `float`, `boolean`, `select`, `state_key`, `device_ref`, `macro_ref`. See "Select options" below for static vs. dynamic dropdowns. |
| `sandbox_permissions` | No | Extra `iframe.sandbox` tokens beyond the default `allow-scripts`. See "Iframe Permissions" below for the whitelist. |
| `allow_features` | No | Permissions-Policy tokens applied via the iframe's `allow` attribute. See "Iframe Permissions" below for the whitelist. |
| `ext_auth` | No | `true` when the element's page calls your plugin's own `/ext/*` routes: the panel hands it a token for them in `openavc:init` (see "postMessage API" below). |

An element may hold only these fields. `validate.py` in the plugin library refuses any other, so a misspelled field is caught before you publish.

**Renderer file:** the panel loads `panel/<type>.html` for each element — an element with `type: "status_display"` loads `panel/status_display.html` from your plugin directory. Name the HTML file to match the element's `type`. (There is no separate URL field; the file name is the contract.)

**Config field types:** the Properties panel renders each `config_schema` field by its `type`, the same way the plugin CONFIG_SCHEMA form does:

| Type | Control |
|------|---------|
| `string` | Single-line text input |
| `text` | Multi-line textarea |
| `integer` / `float` | Number input |
| `boolean` | Checkbox |
| `select` | Dropdown (see "Select options" below) |
| `state_key` | State-key picker |
| `device_ref` | Device picker |
| `macro_ref` | Macro picker |

### Select Options

A `select` field can populate its dropdown from a static list or from runtime state.

**Static options** — fixed list set at declaration time:

```python
{"key": "fit", "label": "Fit", "type": "select",
 "options": ["contain", "cover"], "default": "contain"}
```

**Dynamic options from state** — list driven by one of the plugin's own state keys (`plugin.<plugin_id>.<name>`; an `options_source` naming any other key is ignored). State values must be flat primitives, so the plugin publishes the option list as a JSON-encoded string of `[{"value": ..., "label": ...}, ...]`:

```python
{"key": "stream_id", "label": "Stream", "type": "select",
 "options_source": "plugin.my_plugin.stream_ids"}
```

And in the plugin code, when the list changes:

```python
self.api.set_state(
    "plugin.my_plugin.stream_ids",
    json.dumps([{"value": s.id, "label": s.name} for s in streams]),
)
```

The Properties panel re-renders the dropdown whenever the source state changes. If the currently-selected value isn't in the published list (e.g. the plugin hasn't started yet, or the user renamed the option), the stale value still shows as a selectable option so it doesn't silently switch. This mirrors the convention used by plugin macro action params.

### Iframe Permissions

By default, plugin iframes get only `sandbox="allow-scripts"` and no `allow` attribute. That's enough for most widgets — they can run JavaScript and call `postMessage` back to the panel — but it blocks anything that needs a same-origin context, autoplay-eligible media, or other delegated features. Two optional fields opt into extra permissions; the server filters both against whitelists, so anything outside these tables is silently dropped.

**`sandbox_permissions`** — extra iframe sandbox tokens:

| Token | What it enables |
|-------|-----------------|
| `allow-same-origin` | Iframe shares your origin; required for `fetch` against the OpenAVC server with session cookies, or for `localStorage` |
| `allow-forms` | Form submission |
| `allow-modals` | `alert()`, `confirm()`, `prompt()` |
| `allow-popups` | `window.open` |

Tokens that would let an iframe escape the sandbox (`allow-popups-to-escape-sandbox`, `allow-top-navigation`, `allow-pointer-lock`) are deliberately excluded.

**`allow-same-origin` is a trust grant, not a routine flag.** Combined with the always-present `allow-scripts`, it gives your element's UI the same origin as the panel page itself — the panel's storage, its cookies, credentialed fetches against the server — which effectively removes the iframe sandbox boundary in the browser. The cookie that marks a panel as approved is among them: your element's script cannot read it, but the element's same-origin fetches carry it, so they are answered as that approved panel. That is an accepted posture: a plugin is already arbitrary Python running on the server, so the iframe sandbox is defense-in-depth, not the trust boundary. It does mean the grant is part of the trust a user extends when installing your plugin: the Programmer IDE shows each plugin's sandbox permissions in its details alongside capabilities, and reviewers will expect a plugin declaring `allow-same-origin` to clearly need it (same-origin fetches or storage). If your element works without it, don't declare it.

**`allow_features`** — Permissions-Policy tokens:

| Token | What it enables |
|-------|-----------------|
| `autoplay` | `<video autoplay muted>` works without a user gesture |
| `encrypted-media` | EME (DRM playback) |
| `fullscreen` | `element.requestFullscreen()` |
| `picture-in-picture` | PiP API |

`camera`, `microphone`, `geolocation`, and similar sensor-access tokens are deliberately excluded — no v1 use case needs them, and they have non-obvious privacy implications.

Example: a video-streaming plugin needing same-origin fetches (to a WHEP signaling endpoint hosted on the same OpenAVC server) plus autoplay would declare:

```python
"sandbox_permissions": ["allow-same-origin"],
"allow_features": ["autoplay"]
```

Stay minimal — only request what you need. Unknown tokens log a warning in the system log so plugin authors can diagnose typos.

### File Structure

Plugin panel files (HTML, CSS, JavaScript, images) are served from:

```
/api/plugins/{plugin_id}/panel/{file_path}
```

Place your panel files in a `panel/` directory inside your plugin folder:

```
plugin_repo/
└── my_plugin/
    ├── __init__.py       # Plugin class
    └── panel/
        ├── index.html    # Main renderer page
        ├── style.css     # Styles
        └── app.js        # Logic
```

If your plugin's Python code spans several files, import the extra modules with a relative import (`from . import helpers` or `from .helpers import Thing`). Each plugin loads in its own isolated namespace, so a plain `import helpers` won't find a sibling file.

### postMessage API

The panel and the plugin iframe communicate through `window.postMessage`. All messages are JSON objects with a `type` field.

**Panel to iframe (incoming messages):**

| Message Type | When Sent | Payload |
|-------------|-----------|---------|
| `openavc:init` | When the iframe loads, and again whenever the iframe asks via `openavc:request-init` | `{config, theme, state, elementId, grant, ext_token}`: the element's `plugin_config` values, the active theme's CSS variables, the state this element may see, this element's ID, what it was granted, and for plugins that declare `ext_auth` a token for calling the plugin's own `/ext/*` routes (on a standalone panel, a token that opens only the routes the plugin declared reachable from a panel, and only once the panel is approved) |
| `openavc:state` | When a key this element may see changes | `{key, value}`: the changed key and its new value |
| `openavc:theme` | When the panel's colours change while the iframe stays open (when the panel draws the page again instead, the iframe reloads and gets them in `openavc:init`) | `{theme}`: the same CSS variables `openavc:init` carries, with their new values |

The state an element may see is its own plugin's namespace (`plugin.<plugin_id>.*`), always, plus whatever the person who placed the element granted it. The init snapshot and the `openavc:state` updates use the same rule, so a key missing from the snapshot never arrives later.

**iframe to panel (outgoing messages):**

Outgoing messages use `type: "openavc:action"` for both device commands and state writes, with an `action` field selecting the operation. Page navigation uses its own message type.

| Message Type | `action` | Purpose | Payload |
|-------------|----------|---------|---------|
| `openavc:action` | `device.command` | Send a device command | `{device, command, params}` |
| `openavc:action` | `state.set` | Write a state key | `{key, value}` |
| `openavc:action` | `macro.run` | Run a macro | `{macro}` |
| `openavc:navigate` | — | Navigate to a page | `{page}` |
| `openavc:request-init` | — | Ask the panel to re-send `openavc:init` with a freshly-minted `ext_token` — send it when an `/ext/*` call starts returning 401 mid-session (the token expired; panels often outlive the token lifetime) | — |
| `openavc:activity` | — | Say somebody is using the element (see [Keeping the Panel Awake](#keeping-the-panel-awake)) | — |

What these can reach is set on the element, not by your plugin. Whoever places it on a page ticks the devices and variables it may touch and the switches for running a macro and changing pages, in **Can reach** in the UI Builder properties panel. Your plugin's `capabilities` gate the Python API on the server; they do not gate this bridge.

- `device.command` reaches a device on that list, and nothing else.
- `state.set` writes your own `plugin.<plugin_id>.*` keys always, and a `var.<name>` key only when that variable is on the list. `device.*`, `system.*`, `isc.*`, `ui.*` and other plugins' keys are always dropped.
- `macro.run` and `openavc:navigate` need their switches.

An element can be placed with nothing ticked, so read `grant` from `openavc:init` and hide what you cannot use. A dropped action writes a `[panel]` warning to the browser console.

### Keeping the Panel Awake

A panel with an idle timeout returns to its idle page, and locks again if a PIN is set, after a stretch with nobody using it. A panel opened through Remote Access ends its session after an hour with nobody using it.

In OpenAVC releases after 0.42.1, a tap, a click or a key inside your element counts as somebody using the panel. You do not need to send anything.

Send `openavc:activity` for what the panel cannot see: somebody scrolling your element, or holding a drag for more than a few seconds.

```javascript
document.addEventListener('scroll', () => {
  parent.postMessage({ type: 'openavc:activity' }, '*');
}, { capture: true, passive: true });
```

On OpenAVC 0.42.1 and earlier, and on a tablet whose browser is too old to report a tap, the panel hears only what your element sends. Any message counts, so send this one on `pointerdown` too if your element has controls that send the panel nothing, such as buttons that only call your plugin's own routes. A message counts only while your element has the focus, which it gets from a tap inside it and loses to a tap anywhere else.

### Example: Custom Status Display

A minimal panel element that shows a state value with a colored background:

**panel/index.html:**
```html
<!DOCTYPE html>
<html>
<head>
    <style>
        body {
            margin: 0;
            display: flex;
            align-items: center;
            justify-content: center;
            font-family: Inter, sans-serif;
            color: #fff;
            height: 100vh;
        }
        .status {
            text-align: center;
        }
        .title { font-size: 12px; opacity: 0.7; }
        .value { font-size: 24px; font-weight: bold; }
    </style>
</head>
<body>
    <div class="status">
        <div class="title" id="title">Status</div>
        <div class="value" id="value">--</div>
    </div>
    <script>
        let config = {};

        window.addEventListener('message', (event) => {
            const msg = event.data;
            switch (msg.type) {
                case 'openavc:init':
                    config = msg.config || {};
                    document.getElementById('title').textContent = config.title || 'Status';
                    document.body.style.backgroundColor = msg.theme?.['--panel-bg'] || '#1a1a2e';
                    break;

                case 'openavc:theme':
                    document.body.style.backgroundColor = msg.theme?.['--panel-bg'] || '#1a1a2e';
                    break;

                case 'openavc:state':
                    if (msg.key === config.state_key) {
                        document.getElementById('value').textContent = msg.value;
                    }
                    break;
            }
        });
    </script>
</body>
</html>
```

### Security

Plugin iframes are sandboxed with `allow-scripts`. This gives the iframe an opaque origin, which means:

- The iframe can run JavaScript
- The iframe **cannot** access the parent panel DOM
- The iframe **cannot** read or write cookies, localStorage, or any same-origin resources
- The iframe **cannot** navigate the parent page
- The iframe **cannot** open popups
- Network requests are subject to CORS like any cross-origin request

All interaction with the panel goes through the postMessage API. This prevents a plugin from accidentally or intentionally breaking the panel interface.

---

## A Page of Your Own in the IDE

A plugin that needs its own editor or dashboard in the Programmer declares a view whose `renderer` is `page`. The IDE lists the view in the sidebar and shows your HTML file in a frame that fills the view. You write the page; the IDE hands it the theme, your plugin's state and a way to reach your plugin's own routes.

```python
EXTENSIONS = {
    "views": [
        {
            "id": "designer",
            "label": "Widget Designer",
            "renderer": "page",
            "page": "ui/designer.html",
            "sandbox_permissions": ["allow-same-origin"],
            "ext_auth": True,
        },
    ],
}
```

| Field | Required | Description |
|-------|----------|-------------|
| `id` | Yes | Unique among your plugin's views |
| `label` | Yes | The name in the sidebar and at the top of the view |
| `renderer` | Yes | `"page"` |
| `page` | Yes | The page's file, as a path inside your plugin's folder: `ui/designer.html`. An `.html` file, with `/` between folders and no `..` |
| `state_pattern` | No | Which of your plugin's state keys the page is sent (`plugin.my_plugin.design.*`). Left out, it is sent all of them |
| `sandbox_permissions`, `allow_features` | No | What the frame is granted, from the same lists a panel element chooses from ([Iframe Permissions](#iframe-permissions)) |
| `ext_auth` | No | `True` to be handed a token for your plugin's own `/ext/*` routes |

The page and everything it loads (scripts, styles, images) are served from your plugin's folder at `/api/plugins/{plugin_id}/files/{path}`, so relative links in the page work as they do on any site.

The `page` renderer is new in OpenAVC 0.42.0. An earlier release lists the view and says its renderer is not supported.

### What the IDE Sends the Page

| Message Type | When Sent | Payload |
|-------------|-----------|---------|
| `openavc:init` | When the page loads, and again whenever it asks with `openavc:request-init` | `{plugin_id, view_id, theme, scheme, state, ext_token}`: the IDE's theme as CSS variables, `"dark"` or `"light"`, your plugin's state, and the token when the view declares `ext_auth` |
| `openavc:state` | When one of your plugin's state keys changes | `{key, value}`; `value` is `null` when the key is gone |
| `openavc:theme` | When the IDE's theme changes while the page is open | `{theme, scheme}` |
| `openavc:token` | A few minutes before the token ends | `{ext_token}`: the next one. Use it from then on |

`theme` holds the IDE's own variables, so a page that sets them on itself matches the Programmer in both themes:

```javascript
if (msg.type === 'openavc:init' || msg.type === 'openavc:theme') {
  for (const [name, value] of Object.entries(msg.theme)) {
    document.documentElement.style.setProperty(name, value);
  }
  document.documentElement.style.colorScheme = msg.scheme;
}
```

The variables are the backgrounds (`--bg-base`, `--bg-surface`, `--bg-elevated`, `--bg-hover`, `--bg-selected`), the text colours (`--text-primary`, `--text-secondary`, `--text-muted`, `--text-on-accent`), the accent (`--accent`, `--accent-hover`, `--accent-dim`, `--accent-bg`, `--accent-bg-hover`), the status colours (`--color-success`, `--color-warning`, `--color-error`, `--color-info`, each with a `-bg` version), `--border-color` and `--border-radius`, and the type (`--font-family`, `--font-mono`, `--font-size-sm`, `--font-size-base`, `--font-size-lg`).

Live values reach the page as state. Publish what the page should follow as your plugin's own state keys (`api.state_set`), and the page hears each change in `openavc:state`.

### What the Page Can Send

| Message Type | Purpose | Payload |
|-------------|---------|---------|
| `openavc:unsaved` | Say whether the page holds changes it has not saved | `{unsaved}`: `true` or `false` |
| `openavc:navigate` | Open another view of the IDE | `{view}`: `dashboard`, `project`, `devices`, `variables`, `ui-builder`, `macros`, `scripts`, `plugins`, `isc`, `ai`, `cloud`, `log`, `settings` or `updates` |
| `openavc:request-init` | Ask for `openavc:init` again, with a new token | None |
| `openavc:error` | Show the person a failure, under the view's name | `{message}` |

While the page has said `unsaved: true`, the IDE asks before leaving the view (**Stay** or **Discard & Leave**) and the browser asks before the tab closes. Send `unsaved: false` once the work is saved. The page is loaded again each time the view opens, so keep what must last on the server.

Keys pressed in the page stay in the page: its shortcuts and its undo are its own, and the IDE's shortcuts do not fire while the page has the keyboard.

The mouse wheel is the page's own too. In the IDE, scrolling over a number box that has the cursor leaves its number alone: the box lets go of the cursor first. Your page does not get that, so a page with number boxes adds it:

```javascript
document.addEventListener('wheel', (event) => {
  const box = event.target;
  if (box.tagName === 'INPUT' && box.type === 'number' && box === document.activeElement) box.blur();
}, { capture: true, passive: true });
```

### Reaching Your Plugin's Own Routes

A page calls the routes your plugin registered with `api.register_router()`. These are HTTP routes only: in OpenAVC releases after 0.42.1, a plugin that registers a WebSocket route there does not start, and its message names the route. For live values, publish state and read it from `openavc:state`. A WebSocket goes on `api.register_guest_router()`, where your plugin checks who is connecting. Declare `"sandbox_permissions": ["allow-same-origin"]` so the page may call the server, and `"ext_auth": True` to be handed the token those routes take on a system with a Programmer password. The page cannot send the IDE's own sign-in.

```javascript
// The plugin's routes sit beside its files: .../files/ui/designer.html -> .../ext
const EXT = location.pathname.replace(/\/files\/.*$/, '/ext');
let token;

window.addEventListener('message', (event) => {
  const msg = event.data;
  if (msg.type === 'openavc:init' || msg.type === 'openavc:token') token = msg.ext_token;
});

async function load() {
  const res = await fetch(EXT + '/design', {
    headers: token ? { 'x-openavc-plugin-token': token } : {},
  });
  if (res.status === 401) {
    parent.postMessage({ type: 'openavc:request-init' }, '*');   // the token ended
    return null;
  }
  return res.json();
}
```

An open system (no Programmer password) hands over no token and needs none. `allow-same-origin` is the trust grant described under [Iframe Permissions](#iframe-permissions), and the plugin's page in the Programmer lists it with the plugin's other permissions. A page that only shows state needs neither field.

---

## Including a Driver in a Plugin

A plugin whose controls belong on a device can include the driver for that device. Put the driver file in a `drivers` folder inside the plugin:

```
my_plugin/
├── my_plugin_plugin.py
└── drivers/
    └── my_plugin_gateway.avcdriver
```

Every `.avcdriver` file and Python driver in that folder is installed with the plugin. Each is written as any other driver is (see [Creating Drivers](creating-drivers.md)), and shows in Add Device and in Driver Library > Installed as **Part of the My Plugin plugin**. It is updated and uninstalled with the plugin, never on its own, and the plugin can't be uninstalled while a device in the project uses it.

To add a device of one of those drivers to the project, call `api.add_device()` with the driver's ID, the new device's ID, its name and its settings:

```python
await self.api.add_device(
    "my_plugin_gateway", "lighting_gateway", "Lighting Gateway", {"host": "127.0.0.1", "port": 9000},
)
```

The settings are the ones Add Device would save. From then on it is an ordinary device: the integrator binds controls to it, renames it, edits it and can delete it. Four rules:

- A plugin adds a device only of a driver in its own `drivers` folder. Any other driver ID raises `PluginPermissionError`.
- A device ID already in the project raises `ValueError`. The integrator can delete the device, so add it once (the first time the plugin runs in a project, for example) rather than at every start, and catch the error where the device may already be there.
- While OpenAVC is applying a project change (a project being opened, the plugin being enabled, or a settings change that restarts it), the device is added right after that change, and a refusal goes to the Log instead of being raised. `start()` runs inside a change in each of those cases, and outside one when the server starts or the plugin is updated, so it can run either way.
- Give each driver an ID no other driver has. A driver whose ID is already on the system is not loaded, and the Log says so.

A driver file can't import the plugin's own modules. It reaches the plugin the way it would reach any equipment, for example a TCP port the plugin listens on at `127.0.0.1`.

Both are new in OpenAVC 0.42.0. An earlier release ignores the `drivers` folder and has no `api.add_device()`.

---

## Connecting to Devices on the Network

On a computer connected to more than one network, Settings > Network > **Reach devices through** can send all device traffic out through one adapter. A connection your plugin opens to AV equipment follows it by asking `api.local_address(host)` and binding to the answer:

```python
ip = self.api.local_address(host)
local_addr = (ip, 0) if ip else None
reader, writer = await asyncio.open_connection(host, port, local_addr=local_addr)
sock = socket.create_connection((host, port), timeout=5, source_address=local_addr)
client = httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(local_address=ip)) if ip else httpx.AsyncClient()
```

It returns the chosen adapter's address, or `None` when no adapter is chosen and for a host on this computer (a sidecar your plugin runs, a local service). For a host at a 169.254 address it returns the adapter's own 169.254 address when the adapter has one, and for a host at an IPv6 address one of the adapter's IPv6 addresses (in OpenAVC releases after 0.42.1). It does not look names up: for a host whose name has only an IPv6 address, pass the address. While the chosen adapter has no address at all (unplugged before it ever had one, Wi-Fi off), or no IPv6 address for a host at one, it raises `ConnectionError` with a sentence naming the adapter, so the connection is refused rather than sent through another network: handle it where your plugin handles a connection that failed. Ask for each connection rather than once at start, so a new address from DHCP is picked up. Leave connections to services on the internet (a cloud API, a broker someone hosts elsewhere) unbound: the chosen adapter may have no route to them.

In tests, `PluginTestHarness` answers `local_address()` from `harness.reach_devices_address`, `harness.reach_devices_link_local_address` and `harness.reach_devices_ipv6_addresses`, never from this computer's settings.

An `httpx` client given a `transport=` ignores the `verify`, `cert`, `limits`, `http2` and `trust_env` you pass the client itself, so pass those to `AsyncHTTPTransport` instead. `local_address()` is new in OpenAVC 0.37.0: set `min_openavc_version` to at least `"0.37.0"` in a plugin that calls it.

### Saying why a connection failed

When a connection your plugin opened to a device fails before it opens, pass what connecting raised (an `OSError`, an `asyncio.TimeoutError` or an `httpx` error) to `api.describe_connection_failure(host, port, exc)` to get the device card's wording for it. The result is `{"code": ..., "message": ...}`, where `code` is one of the device card's offline reasons (`unreachable`, `connection_refused`, `tls_cert_untrusted`, ...) and `message` is the card's sentence, or `None` when nothing is known beyond the error itself.

Some of these sentences need information only OpenAVC has. For a device at a 169.254 address that the adapter chosen in **Reach devices through** has no 169.254 address to reach, the sentence gives the adapter's name and the fix. Some sentences mention a device setting, such as Verify SSL Certificate, so use the codes whose wording fits what your plugin shows, and your own wording for the rest:

```python
describe = getattr(self.api, "describe_connection_failure", None)
said = describe(host, port, exc) if describe else None
if said and said["code"] in ("unreachable", "connection_refused"):
    reason = said["message"]
```

`describe_connection_failure()` is new in OpenAVC releases after 0.42.1 and needs no capability. Feature-detect it with `getattr` as above, so the plugin uses its own wording on an earlier release, or set `min_openavc_version` to the release that has it. In tests, `PluginTestHarness` gives the same result, with the 169.254 sentence decided by the `harness.reach_devices_address` and `harness.reach_devices_link_local_address` your test sets, never by this computer's settings.

### A listener of your own

Routes your plugin registers are served by OpenAVC itself and follow Settings > Network > **Accept connections from**. A port your plugin opens itself (a media server, a receiver for a protocol of its own) binds to `api.listen_address()`:

```python
read = getattr(self.api, "listen_address", None)
host = read() if read else "0.0.0.0"
server = await asyncio.start_server(handle, host, port)
```

It returns `"0.0.0.0"` for **Any network**, the chosen adapter's address for one adapter, and `"127.0.0.1"` when nothing on the network can connect (**This computer only**, or the chosen adapter is unplugged). Any other answer is also the address to give people for this computer: a join link, an address a browser connects back to. Read it when your plugin starts: a change to Accept connections from takes a restart, and your plugin is started again with it. `listen_address()` is new in OpenAVC 0.42.1; the `getattr` above keeps a plugin working on an earlier release, where it listens on every adapter.

---

## Keeping a Login Out of the Project

Declare every setting that holds a password, an API key or a token, and OpenAVC keeps it on the system instead of in the project file. The project then holds `<saved on this system>` in its place, so a backup, an export, a template and every copy the cloud keeps carry no login.

- **A settings field:** mark it `"secret": True` in `CONFIG_SCHEMA`, at the top level or inside a `group`. A field named `password` counts without the mark. A secret `text` field takes several lines, such as a client key, and hides them.
- **A list the plugin keeps in its config** (cameras, displays): declare it in `CONFIG_SECRETS`, keyed by the list's config key, with the key that holds each item's id and the item fields that hold a login. Add `"generated": True` when the plugin makes those values itself, so nobody is asked for one.

```python
CONFIG_SECRETS = {
    "streams": {"id": "stream_id", "fields": ["password"]},
}
```

`api.config` holds each saved login, and `api.save_config()` moves each one back to the system, so a plugin reads and saves its config as it always did. A login that is not saved on this system is handed to the plugin as an empty value, never as the placeholder. A `mapping_list` row cannot hold a login, since its rows have no id to keep one under. An older OpenAVC ignores both declarations and keeps the values in the project.

A plugin that answers HTTP requests with its own config answers with `<saved on this system>` in place of a login, and reads that value sent back as "keep the saved one".

## Settings in a Group

A `group` in `CONFIG_SCHEMA` is a heading on the settings form. The values of the fields inside it are saved under the group's key, not beside it:

```python
CONFIG_SCHEMA = {
    "connection": {
        "type": "group",
        "label": "Connection",
        "fields": {
            "host": {"type": "string", "label": "Host", "required": True},
            "port": {"type": "integer", "label": "Port", "default": 1883},
        },
    },
}


class BrokerPlugin:
    async def start(self, api):
        connection = api.config.get("connection", {})
        host = connection.get("host")  # api.config.get("host") is not set
```

A field marked `"required": True` with no `default` is one the integrator must fill in. From OpenAVC 0.42.0, until it has a value, the plugin's page in the Programmer says what is missing by the field's label ("Needs: Host"), and the AI assistant is told the same; a field its `visible_when` hides is not listed. OpenAVC still starts the plugin, so check for the value in `start()` and raise `PluginRefusal` when it is not set (see the next section).

## A Setting a New Version Adds

A project saved before your plugin's update holds no value for a setting the new version adds. From OpenAVC 0.42.0, `api.config` holds that setting's `default`, at its place (inside its group for a field in a group), and the plugin's settings form shows the same value. The project is not changed until the integrator next saves the plugin's settings. A value the saved config already holds is kept, an empty one or `null` included. A field inside a group is also left out when the saved config has the same key at the top level, written there by hand. So is a `default` of the wrong type for its field (`"5"` for an `integer`), which a save would refuse: give each `default` the field's own type.

On OpenAVC 0.41.0 and earlier the new setting is missing from `api.config` until the settings are saved, so read it with the same fallback as its default:

```python
retain = api.config.get("retain", True)  # "default": True in CONFIG_SCHEMA
```

## When a Plugin Can't Start

When `start()` can't go on because of something the integrator can put right (an API key not entered, a device not connected, a library not installed), raise `PluginRefusal` with a sentence that says what to do:

```python
try:
    from openavc.core.plugin_api import PluginRefusal
except ImportError:  # OpenAVC before 0.38.0
    PluginRefusal = RuntimeError


class WeatherPlugin:
    async def start(self, api):
        self.api = api
        if not api.config.get("api_key"):
            raise PluginRefusal("Enter the weather service API key in this plugin's settings.")
```

The plugin's card in the Programmer shows the sentence, and the AI assistant answers with it as written, so it can tell the integrator what to change. Anything else `start()` raises still shows on the card, and the AI assistant is told only that the plugin couldn't start and that the Programmer's Log has the details.

From OpenAVC 0.42.0, a package in `dependencies` or a library in `native_dependencies` that could not be installed does not stop the install. The plugin is installed, and its page in the Programmer names the package and why under **Needs Attention**, with a **Retry** that installs it again. Import such a package inside `start()` or where it is used, and raise `PluginRefusal` saying what is missing when the import fails: a plugin that imports it at the top of its module does not load at all until the package is there.

A download in `native_dependencies` that names a `sha256` (the SHA-256 of the file at its `url`) is installed only when the file matches it, from OpenAVC 0.42.1; a file that does not match is not installed, and the plugin's page names the library under **Needs Attention**.

From OpenAVC releases after 0.42.1, a file such a download put in place is not downloaded again while it is unchanged: installing or updating a plugin, or a **Retry**, leaves the file as it is when its entry names the same `sha256` and `extract`, so two plugins that bundle the same build fetch it once. Change the `url` and `sha256` and the file is downloaded again. Plugins share one `.deps` folder, so two that name different downloads of the same file replace each other's copy on each install: pin the same build as the other plugin.

`PluginRefusal` is new in OpenAVC 0.38.0. With the import above, the plugin still installs and runs on earlier releases, where the card shows the sentence as before, so it needs no `min_openavc_version`.

## Knowing Why a Plugin Is Stopped

From OpenAVC 0.42.0, OpenAVC tells a plugin why it is stopping it. Give `stop()` a `reason` parameter and it is handed one of these words:

| Reason | When |
|--------|------|
| `switched_off` | The plugin was switched off: in the Programmer, by the AI assistant, or by loading a project that has it switched off. |
| `not_in_project` | The project no longer lists the plugin: its settings were removed from the project, or a project was loaded that does not have it. |
| `removed` | The plugin is being uninstalled while it runs. A plugin the project has switched on must be switched off before it can be uninstalled, so most plugins hear `switched_off` first and are not running when they are removed. |
| `settings` | The plugin is being restarted to take new settings. `start()` follows. |
| `update` | A new version of the plugin is being installed. The new version's `start()` follows; when it does not start, the previous version is put back and its `start()` runs again. |
| `server_stopping` | The server is stopping or restarting. |
| `failures` | OpenAVC stopped the plugin after its callbacks failed 10 times in a row. |
| `start_failed` | The plugin's own `start()` raised or timed out. |

A plugin that keeps something running outside the server, such as a helper process, can leave it running through a restart or an update and end it only when someone switches the plugin off:

```python
class RelayPlugin:
    async def stop(self, reason=None):
        await self.connection.close()
        if reason == "switched_off":
            await end_helper(self.api.config)

    @classmethod
    async def on_switched_off_while_stopped(cls, config):
        await end_helper(config)
```

`on_switched_off_while_stopped` covers the plugin that is not running when it is switched off, because its `start()` failed or OpenAVC stopped it after repeated failures. There is no instance to call `stop()` on, so OpenAVC calls this method on the class. It is handed a copy of the plugin's saved settings, with saved logins filled in, and no `api`. It must be `async`, and OpenAVC gives it 10 seconds. A running plugin is told through `stop()` only.

Write the parameter as `reason=None`. An earlier release calls `stop()` with nothing and never calls the class method, so the plugin runs there as it did and needs no `min_openavc_version`. A `stop()` with no `reason` parameter is called as before.

## Naming Macros and Devices in Your Settings

Before someone deletes a macro or a device, the Programmer lists what still uses it, and so does the AI assistant. From OpenAVC 0.42.0 that list includes your plugin's settings.

- **A settings field:** give it the type `macro_ref` for a macro, `device_ref` for a device, or `state_key` for a state key (a `device.<id>.<property>` key names that device), at the top level, inside a `group`, or as a column of a `mapping_list`. Each field with a value chosen is listed under the field's label, such as "Inbound, row 2, Macro". A field its `visible_when` hides is not listed, since the settings form keeps a hidden field's value. A `command_ref` field holds a command's name; the `device_ref` field beside it is the one a device delete lists.
- **A layout no schema describes** (the keys of a control surface): define `config_references` on your plugin's class. It is handed a copy of the plugin's saved settings and returns one entry for each macro they run (`macro_ref`), each device they send commands to (`device_ref`) and each state key they read (`state_key`), with the place an integrator finds it in your plugin's own words.

```python
class KeypadPlugin:
    @classmethod
    def config_references(cls, config):
        refs = []
        for i, key in enumerate(config.get("keys", [])):
            if key.get("macro"):
                refs.append({"type": "macro_ref", "value": key["macro"], "where": f"Key {i + 1}"})
            if key.get("device"):
                refs.append({"type": "device_ref", "value": key["device"], "where": f"Key {i + 1}"})
        return refs
```

Deleting the macro that key 3 runs then lists "Plugin "Keypad": Key 3", and so does deleting the device it sends to. A place that names the same device more than once is listed once. Make it a `@classmethod` or a `@staticmethod`, and keep it synchronous and quick: it is called on the class, whether or not the plugin is running, each time someone deletes a macro or a device. An entry with no value or no place is skipped, and a method that raises lists nothing for your layout, so the Programmer's Log is where to look when a key is missing from the list. An earlier release never calls it, so it needs no `min_openavc_version`.

---

## Contributing Plugins

For the full guide on plugin structure, manifest format, testing, and submitting to the community repository, see the [Contributing Plugins](https://github.com/open-avc/openavc-plugins/blob/main/docs/contributing-plugins.md) guide.

---

## See Also

- [Plugins](plugins.md). Installing and configuring plugins as an end user
- [Creating Drivers](creating-drivers.md). Building device drivers
- [Scripting API Reference](scripting-api-reference.md). The `openavc` module reference
