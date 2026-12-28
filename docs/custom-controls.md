# Writing a Custom Control

A custom control is a small web page you write yourself, running inside one element's box on a panel page, next to ordinary buttons and faders. HTML, CSS and JavaScript, nothing else to install.

Reach for one when the built-in controls cannot express what a space needs: a seating map you tap to select a zone, a diagram of the rack with live status on it, a vendor widget nobody has a driver for, a display of your own design.

For placing one and pointing it at a device, see [UI Builder](ui-builder.md#custom-controls). This page is about writing the page itself.

## Where the files live

Everything a control needs lives in the project, in a folder called `ui/`. It travels with the project: export it, back it up, restore it on another machine, and the control comes with it.

Three ways in, all writing to the same folder:

- **Write it in the IDE.** The **Code** view has a **Custom Controls** section beside Scripts and Python Drivers. Click **+**, name the file (`room_map/index.html`), and a new page opens with a working skeleton in it. Save redraws the control on the UI Builder canvas.
- **Drop it in.** Drag a file, a whole control folder, or a `.zip` onto that section. Dropping a folder keeps its structure.
- **From the element.** Select the custom control on a page and use **Add files** in the properties panel: drop onto the box, or click it to pick files or a `.zip`. (A folder has to be dropped; a file picker cannot take one.)

A control can be one file or a folder of them:

```
ui/
  room_map/
    index.html
    map.css
    map.js
    floor.png
```

Point the element at `room_map/index.html`. Everything beside it loads with relative paths (`map.css`, not `/ui/room_map/map.css`).

Allowed file types are the ones a browser needs: HTML, CSS, JavaScript, images, fonts, JSON, and a few others. Anything else is refused when you upload it, and the message says which files were skipped.

A file can be up to 5 MB, and a project's `ui/` folder up to 25 MB in all. Through Remote Access, one upload can be at most 12 MB; upload a larger `.zip` from a computer on the system's own network.

A file a page or a control still points at cannot be deleted, and the message names them. Point them at another file, or delete them first, and the file can go. Deleting a control's whole folder is refused the same way while anything inside it is in use.

**Anything in `ui/` is readable by anyone who can reach the server.** A wall panel presents no password, so these files are served without one, and panel approval does not gate them: approval decides which panels connect and control the space, not who can read a file by name. Keep credentials, customer data and anything else you would not hand out of this folder.

## The shape of a control

A control is a normal web page. It talks to the panel with `postMessage`.

```html
<!DOCTYPE html>
<html>
<body>
  <button id="lights">House Lights</button>
  <span id="level">--</span>

  <script>
    // The panel speaks first, once, when the page loads.
    window.addEventListener('message', (e) => {
      const msg = e.data;
      if (msg.type === 'openavc:init') {
        // msg.config   your settings for this control
        // msg.theme    the panel's colors
        // msg.state    the state you were granted, right now
        // msg.grant    what this control is allowed to reach
        document.getElementById('level').textContent = msg.state['device.lights.level'] ?? '--';
      }
      if (msg.type === 'openavc:state' && msg.key === 'device.lights.level') {
        document.getElementById('level').textContent = msg.value;
      }
    });

    // And the control asks the panel to act.
    document.getElementById('lights').onclick = () => {
      parent.postMessage({
        type: 'openavc:action',
        action: 'device.command',
        device: 'lights',
        command: 'preset_1',
      }, '*');
    };
  </script>
</body>
</html>
```

## What the panel sends you

### `openavc:init`

Once, when your page loads.

| Field | What it holds |
|-------|---------------|
| `config` | The settings you typed into **Settings passed to the control** on the element, verbatim |
| `theme` | The panel's twelve theme variables, as a map of CSS variable name to value |
| `state` | Every state key this control was granted, with its current value |
| `grant` | What this control may reach: `{devices, variables, macros, navigate}` |
| `elementId` | This element's id, useful when the same page runs in more than one box |
| `edit` | `true` when the control is drawing in the UI Builder's design canvas rather than on a panel |

### `openavc:state`

Every time a granted value changes.

```javascript
if (msg.type === 'openavc:state') {
  // msg.key, msg.value
}
```

You only ever receive keys you were granted. A control granted the DSP hears about the DSP and nothing else.

### `openavc:theme`

Whenever the panel's colours change while your page stays open. `msg.theme` is the same map `openavc:init` carries, with the new values. When the panel draws the page again instead, your page reloads and gets the new colours in `openavc:init`. See [Matching the panel's look](#matching-the-panels-look).

### When a device goes offline

There is nothing extra to ask for. A device that drops off the network adds keys inside the grant you already have, and they arrive like any other state change.

| Key | What it holds |
|-----|---------------|
| `device.<id>.connected` | `false` while the device is unreachable |
| `device.<id>.offline_reason` | A short code to branch on: `unreachable`, `connection_refused`, `auth_failed`, `no_response`, `invalid_config`, `bridge_offline`, and a few more |
| `device.<id>.offline_detail` | A sentence written for the person in the room: *"Can't reach 192.168.4.141:23. Check the IP address and network."* |
| `device.<id>.reconnect_attempt` | Counts up while the server keeps trying, and clears when the device comes back |

Every control also receives `system.panel_connected`, granted anything or not. It is `false` while the panel has lost its connection to OpenAVC, and nothing you send arrives until it is `true` again.

Branch on `offline_reason` and show `offline_detail`. Your control is not unmounted when a device goes away, so whatever it last drew stays on the glass until you change it, and a control still showing the old volume for a DSP that has been unplugged for an hour is telling the room something untrue.

## What you can send back

All four are `parent.postMessage(..., '*')`, and all four are refused unless the element's grant covers them.

**Command a device**

```javascript
parent.postMessage({
  type: 'openavc:action', action: 'device.command',
  device: 'projector_1', command: 'power_on', params: { source: 'hdmi1' },
}, '*');
```

**Set a variable**

```javascript
parent.postMessage({
  type: 'openavc:action', action: 'state.set',
  key: 'var.room_mode', value: 'presentation',
}, '*');
```

**Run a macro**

```javascript
parent.postMessage({ type: 'openavc:action', action: 'macro.run', macro: 'system_on' }, '*');
```

A control that may run macros also receives how each one is running, as ordinary state in `openavc:init` and `openavc:state`. Use it to draw a busy button, a loading wheel or a progress bar in your own design:

| Key | What it holds |
|-----|---------------|
| `system.macro.<macro_id>.running` | `true` while the macro runs |
| `system.macro.<macro_id>.progress` | How far through its steps it is, from 0 to 100 |
| `system.macro.<macro_id>.step` | The words for the step it is on |

When the macro or command does not work, the panel shows its message as it does for any other control, and sends the event `ui.failed.<element_id>` (see [What the Panel Does on Its Own](panel-automatic-behavior.md#show-a-message-when-a-control-fails)).

**Change the page**

```javascript
parent.postMessage({ type: 'openavc:navigate', page: 'lighting' }, '*');
```

`$back` and `$dismiss` work here the same as they do on a Page Nav button.

**Say somebody is using it**

```javascript
parent.postMessage({ type: 'openavc:activity' }, '*');
```

A panel with an idle timeout returns to its idle page, and re-locks if a PIN is set, after a stretch with nothing happening. From OpenAVC 0.42.0, a panel opened through Remote Access also ends its session after an hour with nobody using it. In OpenAVC releases after 0.42.1, a tap, a click or a key inside your page counts as somebody using the panel, with nothing for you to send.

Send this message for what the panel cannot see: somebody scrolling, or holding a drag for more than a few seconds.

```javascript
document.addEventListener('scroll', () => {
  parent.postMessage({ type: 'openavc:activity' }, '*');
}, { capture: true, passive: true });
```

On OpenAVC 0.42.1 and earlier, and on a tablet whose browser is too old to report a tap, the panel hears only what your page sends. Any message counts, so a control with buttons in it needs nothing extra. For a page that only draws, send one on `pointerdown` too.

A message counts only while your page has the focus, which it gets from a tap inside it and loses to a tap anywhere else. So this cannot hold a panel awake on its own.

## What it is allowed to reach

Nothing, until you say otherwise. A control you place and do not configure draws, gets its config and its theme, and sees an empty `state`. Everything it sends is dropped.

You grant it access in the **Can reach** section of the properties panel: tick the devices and variables this control should have, and the two switches for running macros and changing pages. **Run macros** also lets it see how each macro is running. Ticking a device gives the control both directions at once, its state and its commands.

Two things worth knowing when you write against a grant:

- A grant on a device covers everything under it, including child entities like `device.dsp1.input.03.gain`. You do not have to list them.
- Read `msg.grant` at startup and adapt. A control that hides the button for a device it was not given is much easier to commission than one that looks fine and does nothing.

Refused messages are logged to the browser console (`[panel] custom control 'room_map' attempted ...`), which is where to look when a button does nothing.

Peer instance state (`isc.*`) and panel state (`ui.*`) cannot be granted to a control. Of the system state, a control sees only `system.panel_connected` and, with **Run macros** ticked, `system.macro.*`.

Everything a control reaches goes through the panel it sits in. A connection a control opens to the system itself, such as a WebSocket to `/ws`, is closed at once, on the system's own screen as on a tablet.

## Seeing it while you build it

Your control draws for real on the Builder's design canvas, at the size you gave it and in the project's theme, so you can lay a page out around it. What it does not do there is touch the room: the canvas has no connection to it, so commands, variable writes, macros and page changes all stop at the panel. The state it receives on the canvas is a snapshot of what the room was last reporting, which is enough to see your readouts filled in.

`edit: true` in the opening message is how your page can tell. Use it to draw representative content when there is nothing live to show:

```javascript
if (msg.type === 'openavc:init') {
  const level = msg.edit ? 42 : (msg.state['device.lights.level'] ?? 0);
  draw(level);
}
```

**Preview** runs the control exactly as it will on the glass: live state, working commands, the real room. That is the one to trust before you hand a space over.

Saving a file into `ui/` redraws the control on the canvas. You do not need to reload the IDE, and you do not need to touch the panels either: any panel showing that control picks the new version up on its own.

Saving also reads the file for the handful of things that only go wrong in a real space, and lists them under the editor: a script or font loaded from the internet, an address that starts at the server root, storage that is unavailable inside the control's own window, a page sized in pixels, a file it loads that is not in `ui/`. It is a read, not a run, so it never tells you the control works. It also does not stop the save.

## When something goes wrong, say so

A control runs in its own window, so nothing outside it can see a script error inside it. Report your own in one line and the panel shows it in the element's box, and in the IDE while you are building:

```javascript
window.onerror = (message) => {
  parent.postMessage({ type: 'openavc:error', message: String(message) }, '*');
};
```

Do that in every control you write. A control that throws without it is a blank rectangle, and on a wall panel there is no console to check.

The panel raises two failures on its own. If the file the element points at is not there, the box says so and names the file. And if a command your control sends does not reach its device, the panel puts the reason across the screen for a few seconds, the same as it does for a button somebody built in the UI Builder. You do not have to report that one yourself.

## Matching the panel's look

The theme arrives in `openavc:init` as the same twelve variables the project stylesheet uses, and again in `openavc:theme` whenever it changes while your page stays open. Set them on your own page from both and the control follows a theme switch instead of fighting it:

```javascript
if (msg.type === 'openavc:init' || msg.type === 'openavc:theme') {
  for (const [name, value] of Object.entries(msg.theme)) {
    document.documentElement.style.setProperty(name, value);
  }
}
```

| Variable | What it holds |
|----------|---------------|
| `--panel-bg` | Page background |
| `--panel-text` | Default text color |
| `--panel-accent` | Accent color for active states and highlights |
| `--panel-button-bg` | Button background |
| `--panel-button-text` | Button text |
| `--panel-button-border` | Button border |
| `--panel-surface` | Surface color for tracks, inputs, and panels |
| `--panel-surface-border` | Surface border |
| `--panel-danger` | Danger or alarm color |
| `--panel-success` | Success or on color |
| `--panel-warning` | Warning color |
| `--panel-border-radius` | Default corner radius |

Your page fills the element's box exactly, so give it `margin: 0` and let it size from 100% width and height rather than fixed pixels. The box is whatever you drew in the Builder, and it changes with the panel's screen.

Content that does not fit **scrolls inside the box** rather than being cut off. That is the safer of the two failures, but it is not one you want on a wall: a scrollbar appears inside your control and whatever ran off the bottom is out of reach until somebody drags it back. If you see one, either the element is smaller than the control needs or the page is sized in pixels somewhere. The same applies to text, which wraps and then overflows on a narrow panel even when the layout is fluid.

## Rules that keep working in a real space

- **Everything ships with the project.** No web fonts from Google, no library from a CDN, no remote images. A panel on a wall may have no internet at all, and anything remote renders as nothing. Put what you need in `ui/` beside your page.
- **Relative paths only.** `map.js`, never `http://192.168.1.50:8080/...`. An absolute address works on the local network and fails through the cloud tunnel and over HTTPS.
- **Keep it small and few-file.** Every file is a separate request, and through the cloud tunnel every request is a separate relay. A control is a widget, not a web app.
- **Draw for a finger.** There is no minimum size on a custom control, because we do not know what you drew. Anything a person taps wants about 9mm on the glass, the same as the built-in controls.
- **Your code runs in its own window.** It cannot reach the panel's page, its session or the other controls. If it throws, that one box stops working and the rest of the panel carries on.
- **Test on the real glass.** Tablet browsers are not desktop Chrome. Check anything unusual on the panel the space will actually use.

## When the control does not draw

- Read the message in the box. A missing file names itself, and so does anything your control reports through `openavc:error`.
- Check the **Control** dropdown on the element. A file that was renamed or removed shows as `(missing)`.
- Open the page on its own to see it in isolation: `http://<your-server>:8080/api/projects/default/ui/room_map/index.html`.
- Open the browser console on the panel. A refused action names itself there, and so does a script error in your page.

## Writing a whole page

A page can be yours instead of a box on it. Set a page's **Contents** to *A page you wrote yourself* in the UI Builder, choose a file from `ui/`, and the panel gives that page the whole screen.

Everything above is the same: same folder, same messages, same grant, same rules. Four differences worth knowing.

- **Your page fills the screen**, so size from `100%` and `100vh` rather than from the element box.
- **The grant is on the page**, in the same **Can reach** section, and it covers everything your page does.
- **Master elements still draw over it.** A nav bar you put on every page is on this one too, which is usually how somebody gets back off it. If your page has no master element on it, give it a way out: `openavc:navigate` with the *Change pages* switch on.
- **Send `openavc:activity` if people scroll it.** A full page is where this matters most, because everything a person does is inside it. Taps count without it in OpenAVC releases after 0.42.1.

Controls already placed on the page stay in the project and are not drawn. Switch **Contents** back and they return, so the change is reversible.

The panel is still the panel underneath: overlays and sidebars open over your page, the lock screen covers it, and *System Offline* appears over it when the panel loses its connection to OpenAVC. Your page cannot suppress any of those. The project can turn the *System Offline* cover off, with **Connection lost** under **Panel Settings > Automatic behavior**. If it does, watch `system.panel_connected` and show the lost connection yourself.

## Pointing your own web app at OpenAVC instead

A custom control is not the only way to write your own interface. Everything the panel does is available over the REST and WebSocket API with an API key, so you can build a separate web app and host it yourself.

What that buys you: any framework you like, any hosting, no constraints from the element box.

What you give up: the panel app and its kiosk mode, QR pairing, themes, the project's own pages, offline operation, and the cloud tunnel. You host it, you keep it running, and a space with no internet needs it on the local network.

For one custom screen inside a project you are already building, a custom control is less work. For a product of your own that happens to control AV, the API is the right door: set an API key (see [Deployment](deployment.md#authentication)) and send it in the `X-API-Key` header.
