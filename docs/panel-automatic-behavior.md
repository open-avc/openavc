# What the Panel Does on Its Own

A panel shows some things without being told to. A button pulses while its macro runs, a fader greys out when its device is unreachable, and a message appears when a press does not work. All of it is on by default, and each one can be turned off and replaced with your own.

## Turn something off

- **For the whole panel:** click **Settings** in the UI Builder toolbar and open **Automatic behavior**. The page beside the list shows what each one looks like, in your theme. Click **Show me** on a row, then touch the sample controls. Nothing is sent to a device.
- **For one control:** select it and open **Style > Automatic behavior**. Each choice starts as **Same as panel**.

When you turn one off, its row opens and shows what to use instead, with a button that adds a working example to your stylesheet or your scripts.

| Behavior | What people see | One control too |
|---|---|---|
| Device away | The control greys out with a dashed edge, and its value shows `--` | Yes |
| No value yet | The value shows `--` until the device reports one | Yes |
| While a macro runs | The button pulses and takes no press. **Loading wheel** and **Progress bar** are the other two looks | Yes |
| Command refused | The control goes back to the value the system knows | Yes |
| Show a message when a control fails | A band across the panel names the device and what went wrong | Yes |
| Connection lost | A cover goes over the page, which takes no touches | No |
| Connected tag | The word Connected or Disconnected in the corner | No |
| Simulated tag | The word Simulated in the corner while devices are simulated | No |
| Touch effects | A control changes when it is touched or pointed at | Yes |
| Notes | Words such as "This page has no controls yet", and the ones in place of a picture or a web page that did not load | Yes |

## Three ways to do your own

**Style it.** The panel puts a name on a control when something happens to it, whether or not the panel's own look is on. Use the name in the [project stylesheet](ui-builder.md#custom-styling).

**Show it in a control.** Each of these is a state key, so a label, gauge or level meter can show it, and **Visible when** can use it. No script is needed.

**Use it in a script or macro.** A script can act on the same keys, and a failed control sends an event.

These names do not change between versions:

| Name | Where | When |
|---|---|---|
| `.device-offline` | control | The device it shows a value from is away. In a matrix, each destination whose device is away has it |
| `.action-offline` | control | The device it sends commands to is away |
| `data-presence` | control | With either one above: `offline`, `asleep`, `restarting` or another word from `device.<id>.presence` |
| `.no-value` | control | Nothing has been reported for the key it shows |
| `.macro-busy` | control | A macro its press runs is running |
| `data-macro-busy` | control | The ID of that macro |
| `data-macro-step` | control | The words for the step it is on |
| `--macro-progress` | control | How far it is, from 0 to 1 |
| `.command-refused` | control | Its command did not work. It stays for a second and a half |
| `.content-missing` | control | Its picture or web page did not load |
| `.panel-offline` | page | The panel has lost its connection |
| `.panel-simulated` | page | Devices are simulated |
| `data-element-type` | control | Always: `button`, `fader`, `label` and so on |
| `data-element-id` | control | Always: the control's ID |

## Device away

With this off, a control keeps its last value and your colors, and its presses are still sent.

```css
/* Device away. The control fades and says which: offline, asleep, restarting. */
.device-offline,
.action-offline {
  opacity: 0.6;
}
.device-offline::after,
.action-offline::after {
  content: attr(data-presence);
  position: absolute;
  top: 0.25rem;
  right: 0.5rem;
  font-size: 1.2rem;
  color: var(--panel-warning);
}
```

To show it in a control, use these keys:

| Key | What it holds |
|---|---|
| `device.<id>.presence` | One word: `online`, `offline`, `asleep`, `restarting` and [others](variables-and-state.md#is-the-device-there) |
| `device.<id>.offline_detail` | The reason, written for the people in the space |
| `device.<id>.restart_seconds` | While the device restarts, the most seconds it should still take. It is updated each time OpenAVC tries to reconnect |

To cover the whole control with a word instead, use `content`:

```css
.device-offline::after {
  content: "Not available";
  position: absolute;
  inset: 0;
  z-index: 10; /* over the handle of a slider or fader */
  display: grid;
  place-items: center;
  background: var(--panel-surface);
}
```

To use different words for one device, give its controls a class of your own under **Style > Custom Classes**, such as `projector`, and put it in front:

```css
.projector.device-offline::after,
.projector.action-offline::after {
  content: "Projector unavailable";
}
```

## No value yet

With this off, the value is blank until the device reports one, a fader or slider rests at its lowest point, and a color picker shows no color.

```css
/* No value yet. */
.no-value {
  opacity: 0.6;
}
```

## While a macro runs

Choose **Pulse**, **Loading wheel** or **Progress bar**. With **Off**, the button looks the same while its macro runs, and a second press starts the macro again. To ignore that press, set the macro's **Overlap** to **Skip**, or use the example below, which has a line for it.

```css
/* Macro running. The button fills as the steps go: --macro-progress is 0 to 1. */
.macro-busy {
  background-image: linear-gradient(var(--panel-accent), var(--panel-accent));
  background-repeat: no-repeat;
  background-size: calc(var(--macro-progress) * 100%) 100%;
  pointer-events: none; /* take no press until it ends */
}
```

To write the step on the button:

```css
.macro-busy::after {
  content: attr(data-macro-step);
  position: absolute;
  bottom: 0.25rem;
  left: 0;
  right: 0;
  font-size: 1.2rem;
}
```

Every macro also has three keys. In the state picker they are under **Macro**, by the macro's name.

| Key | What it holds |
|---|---|
| `system.macro.<macro_id>.running` | `true` while the macro runs |
| `system.macro.<macro_id>.progress` | How far through its steps it is, from 0 to 100 |
| `system.macro.<macro_id>.step` | The words for the step it is on |

For a bar anywhere on the page, add a **Level Meter**, set its value to `progress` and click **Match range**, which makes it run from 0 to 100. Set **Orientation** to **Horizontal** and turn off **Hold peak level indicator**. A **Gauge** makes a ring of it. Both read 100 for a second when the macro finishes, then 0. Set a label's **Visible when** to `running` for a sentence that shows only while the macro runs.

Each step is an equal share of the progress. During a **Delay** it moves steadily. During a **Wait Until** it stays where it is, because the wait has no set length, so a loading wheel suits a macro that spends its time there.

## Command refused

With this off, a control stays where the person left it until the device reports a value.

```css
/* Command refused. The control shakes. */
.command-refused {
  animation: refused-shake 0.4s;
}
@keyframes refused-shake {
  25% { transform: translateX(-6px); }
  75% { transform: translateX(6px); }
}
```

## Show a message when a control fails

With this off, nothing is said on the panel. The event `ui.failed.<element_id>` is sent either way, once for each use of a control, whether its own action failed or a step in the macro it started did. It carries:

| Field | What it holds |
|---|---|
| `element_id` | The control's ID |
| `interaction` | What was done to it: `press`, `change`, `route` and so on. `macro` and `command` are a matrix preset or a custom control |
| `device` | The ID of the device that did not take the command, when there was one |
| `message` | The sentence the panel would show |

This script puts the message in a variable for a few seconds. Bind a label's text to `var.failure_message` to show it.

```python
"""Put why a control did not work in var.failure_message, then clear it.

Bind a label's text to var.failure_message to show it.
"""
from openavc import after, cancel_timer, on_event, state

SHOW_FOR = 8  # seconds
clearing = None


def clear():
    state.set("var.failure_message", "")


@on_event("ui.failed.*")
async def show(event):
    global clearing
    if clearing:
        cancel_timer(clearing)
    state.set("var.failure_message", event.get("message", ""))
    clearing = after(SHOW_FOR, clear)
```

A macro can do the same without a script. Give it an **Event** trigger on **Control Events > Any control did not work**, and a **Set Variable** step with the value `$trigger.message`. To clear the words after a few seconds, add a **Delay** and a second **Set Variable** with no value. Then set the trigger's **Overlap**, under **Advanced**, to **Allow concurrent**, and give the macro a **Cancel group** of its own. A new failure then replaces the one before it and shows for the full time.

A variable shows on every panel. To open a page on only the panel that was pressed, add a macro with an **Event** trigger on `ui.failed.*`, and a **Navigate Panel** step to an overlay with **Panels** set to **The panel that was pressed**.

## Connection lost

With this off, the page stays as it was and still takes touches. Nothing is sent until the connection is back: a control that is touched goes back to the value the system knows. A macro that was running shows as not running until the connection is back. The word Disconnected in the corner has its own switch, **Connected tag**.

A macro or script cannot reach a panel that has lost its connection. Use the stylesheet, or a control bound to `system.panel_connected`, which is `true` on a panel that is connected and `false` on one that is not.

```css
/* Connection lost. The page dims under a word at the top. */
.panel-offline #panel-root {
  opacity: 0.5;
}
.panel-offline::after {
  content: "Reconnecting";
  position: fixed;
  top: 1rem;
  left: 50%;
  transform: translateX(-50%);
  padding: 0.5rem 1.5rem;
  border-radius: 2rem;
  background: var(--panel-danger);
  color: #fff;
}
```

To show a message of your own, put a label on the page and set its **Visible when** to `system.panel_connected` is `false`.

## Connected and Simulated tags

Bind a label or a status LED to `system.panel_connected` or `system.simulation_active` to put the same thing where you want it.

## Touch effects

With this off, a control does not change when it is touched or pointed at. It still works.

```css
/* Touch effects. A button sinks while a finger is on it. */
[data-element-type="button"]:active {
  transform: scale(0.96);
}
```

## Notes

With this off, an empty page is blank, and a control whose picture or web page did not load is an empty box. The notes always show while you design a page.

```css
/* A picture or web page that did not load. */
.content-missing {
  outline: 2px dashed var(--panel-warning);
  outline-offset: -2px;
}
```

## See it before it happens

In the **Stylesheet** editor, set **Show as** above the preview to **Device away**, **No value yet**, **While a macro runs**, **Command refused**, **Connection lost**, **Simulated tag** or **Notes**. The preview shows your own page that way as you type.

## Looks that are already yours

These are set where the control or the page is, so they have no switch here:

- The color of a toggle that is on: **Shows > Appearance**
- The highlight on the current page's button: the button's **Style**
- Idle return, the PIN and page transitions: **Panel Settings > General**

The PIN screen shows only when the project has a PIN. It follows the theme, and the stylesheet can change it with `.lock-overlay`, `.lock-icon`, `.lock-title`, `.lock-input`, `.lock-submit` and `.lock-error`, which do not change between versions either. This one has its own words:

```css
.lock-icon { display: none; }
.lock-title { font-size: 0; }
.lock-title::before {
  content: "Staff only";
  font-size: 2rem;
}
```

The screens for approving a panel, starting up and ending a remote session cannot be changed, and neither can the one the panel app shows when it cannot reach the system.

## See Also

- [UI Builder](ui-builder.md): custom styling, bindings and panel settings
- [Variables and State](variables-and-state.md): every state key
- [Macros and Triggers](macros-and-triggers.md): event triggers and Navigate Panel
- [Scripting Guide](scripting-guide.md): events and timers
- [Writing a Custom Control](custom-controls.md): draw anything else
