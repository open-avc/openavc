# Device Simulator

The Device Simulator lets you develop and test projects without real AV hardware. It runs virtual projectors, displays, switchers, DSPs, and cameras on your local machine, each answering commands the way its driver expects. Build and try a project against them before the equipment arrives, then check it on the real equipment: a simulated pass does not prove the real device behaves the same way.

## Starting Simulation

### From the Programmer IDE

Click **Simulate Devices** (the play button at the bottom of the sidebar). Choose which devices to simulate, then click **Start Simulation**. All devices are checked by default. Use **Find devices**, **Select all** or **Clear selection** to choose a smaller set, such as a simulated display beside a real controller.

1. The simulator starts with the devices you selected
2. Their connections redirect to the simulated devices; unselected devices keep their real connections
3. The Simulator UI opens in a new browser tab
4. The selected devices' drivers reconnect and start talking to virtual hardware

When all devices are selected, new devices added to the project are also simulated. When you select only some devices, new devices use their real connections. The dialog says which will happen. To choose a different set, stop simulation and start it again.

An IR device is simulated together with the bridge it sends through. Checking or unchecking either one does the same to the other, and to every other IR device on that bridge. The IR device's row says **Sends through** and the bridge's name. Its codes go to the simulated bridge, so they show in the bridge's protocol log in the Simulator UI, and none reach the real bridge. A device on a bridge's serial port is chosen on its own and has a simulator of its own.

If you close the Simulator UI tab, click **Open Simulator UI**, just above the stop button, to open it again.

Click the **stop button** (same location) to stop simulation and restore real device connections. The values the simulator reported are cleared, so a device's page and your panels show them blank until the real equipment reports its own.

### While Simulation Is On

Simulation stays on until you stop it, including through a restart of the server, an update or a power cut. Your selection is kept: when the server starts again, the selected devices go straight back to their simulators without reaching the real equipment, and the others use their real connections. So a system left simulating cannot be missed, it is marked in three places:

- A bar across the top of every Programmer view, with a **Stop Simulation** button.
- A small **Simulated** tag in the bottom-left corner of every touch panel.
- **Simulating** beside the system's name on its page in OpenAVC Cloud.

If simulation cannot come back after a restart (the simulator's port is taken by another program, for example), the devices connect to the real equipment and the bar says why. Click **Start Simulation** to choose devices and try again, or **Turn Off Simulation** so the next restart does not simulate either. The same bar appears if the simulator stops by itself while it is running.

When you change a driver while simulation is on (save it in the Driver Builder, import a new copy, or install or update it from the community library), each simulated device that uses it is started again from the new file, and its simulated state starts over.

### Standalone

You can also run the simulator directly from the command line:

```bash
python -m openavc.simulator --driver-paths path/to/openavc-drivers
```

Or with a configuration file:

```bash
python -m openavc.simulator --config sim_config.json
```

`--config -` reads the same JSON from standard input instead of a file.

**Config file format:**

```json
{
  "driver_paths": ["path/to/openavc-drivers"],
  "devices": [
    { "device_id": "projector_1", "driver_id": "pjlink_class1" },
    { "device_id": "switcher_1", "driver_id": "extron_sis" },
    { "device_id": "display_1", "driver_id": "lg_sicp" }
  ]
}
```

The Simulator UI opens from the Programmer sidebar and is served by OpenAVC
itself, at `/simulator/` on the same address you use for the Programmer. So
if you reach OpenAVC at `http://openavc.local:8080`, the Simulator UI is at
`http://openavc.local:8080/simulator/`. It works from any machine on your
network, and through a cloud remote session, exactly like the rest of the IDE.

It needs the same sign-in as the Programmer. Opening it from the sidebar signs
you in automatically; opening the address directly asks for your password.

## Simulator UI

The Simulator UI shows your virtual devices and lets you interact with them from the "hardware side" — as if you were pressing buttons on the actual equipment.

**Device cards** show state and provide interactive controls based on the device category:

- **Projectors** — Power LED (animates during warmup), input selector, lamp hours
- **Displays** — Screen visual, power, input, volume slider, mute
- **Switchers** — Input port grid with active route, signal indicator, volume, mute
- **Audio/DSPs** — Level meters, level slider, mute
- **Cameras** — Tally light, zoom slider, power

**Children** — a device whose driver declares child entities (a matrix's outputs, an amp's zones) gets a collapsible Children section listing each child with its own state values. Edit a value to change that child's state directly; drivers polling per-child status pick the change up on the next cycle.

**Protocol log** at the bottom shows raw protocol traffic between your drivers and the simulated devices, with timestamps and direction indicators.

**Network conditions** dropdown in the header lets you simulate degraded network connections (latency, packet drops, jitter) using presets from "Perfect" to "Barely Working."

**Error injection** on each device card lets you toggle error conditions (corrupted data, device-specific errors) to test how your macros and triggers handle failures. Every device offers **Device stops responding**: the device accepts connections but sends nothing, no replies and no unsolicited updates, until you turn it off. Use it to test how OpenAVC reports a device that hangs, and that the device comes back once it answers again. A device whose driver signs in, and skips the sign-in when its password is left blank, also offers **Device asks for a sign-in (even with none set)**: switched on, the next connection gets a login prompt whatever the device's settings say, the way a unit with a password set behaves. With the password left blank, OpenAVC shows the device as refusing the login and names the setting to fill in.

**Capacity** on each device card, except an HTTP, MQTT, WebSocket or GPIO device, limits how much the device can take in. Switch on **Limit what this device can take in** and the device holds only **Receive buffer** bytes it has not read yet, takes one message per **Time per message**, and loses what arrives while the buffer is full. The card counts the bytes lost. **When full** sets what the device does then: **Discard what does not fit**, or **Stop answering until it reconnects** (on a UDP, OSC or SNMP device, **Stop answering until this is switched off**). Use it to check that a driver paces what it sends: a poll that floods the device leaves values unfilled, or takes the device offline. The numbers come from the driver when it declares them; otherwise the card shows the simulator's own, which are not any device's. Changes apply at once, to connections already open.

**Connections** on each TCP device card counts the device's open connections and sets what it does when another one arrives. Many displays and projectors serve one control connection at a time. **When another arrives**: **Answer it too** (every connection is answered), **Answer only the new one** (the connection already open gets no more answers and is not closed), **Ignore the new one** (it stays open and gets no answers, not even a greeting) or **Close the new one** (it is closed as soon as it opens). The card counts the connections not answered and the ones closed. A connection that stops getting answers gets none until it reconnects. Use it to check what happens to a device when something else connects to it: with **Answer only the new one**, a second connection takes the device from its driver, which goes offline once it notices the silence and takes the device back when it reconnects. The setting starts from the driver's declaration when it has one. A change applies at once: with two or more connections open, **Answer only the new one** keeps the most recent and the others keep the first.

## How It Works

The simulator runs real protocol servers -- a simulated PJLink projector runs a TCP server that speaks the actual PJLink protocol. Your driver connects to `localhost` instead of the real device IP and talks the same protocol. From the driver's perspective, it's real hardware.

A device's **Open Web UI** button still opens the real equipment's web page, at the address in your project, so the page loads only if that equipment is on your network. A button OpenAVC adds by finding a device's web page on its own appears once simulation stops, if it was not already there when simulation started.

When you change state from the Simulator UI (adjusting a slider, toggling a button, etc.), simulators with `push_state: true` in their driver definition push the update to connected drivers immediately, and so do simulators whose driver has a `notifications:` message for that value. This matches real devices that send unsolicited updates (verbose mode, subscriptions, notifications). Your driver picks up the change through its existing response matchers, the same way it would from real hardware. Drivers with neither are poll-only, matching devices where the driver must query for state. Each device's card in the Simulator UI says which: **Pushes state changes** or **Poll-only (no push)**. HTTP simulators are poll-based unless the driver declares an SSE or HTTP-listener push block.

Drivers that declare a `push:` block (devices that deliver notifications on a channel of their own rather than the control connection) are simulated faithfully too. With a multicast push block, the simulator emits the driver's notification templates to the same group and port. With an SSE push block, the simulated HTTP device serves the declared event-stream paths and delivers the templates to subscribers. With a TCP-listener push block, the simulated device plays the dial-back loop the real one does: it accepts the driver's registration, then opens a connection back to the driver's listener port for each notification, framed exactly as the real device frames it. When the registration names the port, each simulated device gets a listener port of its own, so several devices set to share one port each update only their own OpenAVC device. With an HTTP-listener push block, the simulated device posts the templates to the callback URL the driver registered on it, webhook style. With a UDP-listener push block, the simulated device sends each template as a packet to the listener port in the device's settings, and each simulated device's packets reach only its own OpenAVC device, even when several share one port. In every case, push updates flow end to end exactly as they would from the real device.

When you add or remove devices while simulation is active, the simulator automatically syncs. Removed devices are cleaned up; new devices are simulated only if you started with all devices selected, or if a new IR device is on a simulated bridge. An IR device moved to another bridge brings that bridge into the simulation, so none of its codes reach real equipment. Editing a device or disabling and re-enabling it keeps it in or out of the selection. A selected device removed and later added with the same ID rejoins the simulation.

A simulated device whose settings you change on its page (a module table, a channel count, a credential) gets its simulator restarted with the new settings. Installing a missing driver counts too, including one you install after simulation has started: a selected device it was holding up joins the running simulation and connects to its simulator rather than the real address in the project. No restart needed.

## Which Drivers Support Simulation

All YAML drivers (`.avcdriver`) get basic simulation automatically — the simulator reverses their command and response definitions to generate protocol handlers. This handles simple request/response patterns out of the box. For more realistic behavior (correct state tracking, conditional responses, realistic delays), add a `simulator:` section to your `.avcdriver` file. All community drivers include this section.

Python drivers need a companion simulator file (`_sim.py`) placed alongside the driver.

While simulation runs, a selected device the simulator can't run stays disconnected, and its page says why:

- **The driver has no simulator.** The page names the driver. Add a simulator for it.
- **The simulator could not be built.** The driver has a simulator, but building it for this device failed, for example on a `simulator:` section the simulator can't read, or a `_sim.py` file that fails to load. The page shows the error. Fix the driver, then stop simulation and start it again.
- **The simulator could not start it.** The simulator was built but couldn't open a port for the device. The page shows the error. Stop simulation and start it again to retry.

To control the real device instead, stop simulation and leave it unchecked when starting again.

Check the Browse Drivers view for the simulator badge (play icon) to see which community drivers include enhanced simulation support.

For information on adding simulation support to your own drivers, see the Writing Simulators guide in the driver repository documentation.

## API Reference

The simulator exposes a REST API under `/simulator/api/` on your OpenAVC
address (for example `http://openavc.local:8080/simulator/api/status`). It
requires the same credentials as the rest of the API.

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/status` | GET | Overall simulator status |
| `/api/available` | GET | Discovered drivers |
| `/api/drivers/rescan` | POST | Read the driver folders again. OpenAVC asks after a driver changes; the next start of a device builds it from the file there now |
| `/api/devices` | GET | Running simulator instances (`devices`), and each device the simulator was asked to run and could not (`refused`: `device_id`, `driver_id`, `cause` and `detail`, the error). `cause` is `no_simulator`, `build_failed` or `start_failed` |
| `/api/devices/{id}` | GET | Single device state |
| `/api/devices/{id}/start` | POST | Start simulating a device. Answers 422 with the same `cause` and `detail` when the device can't be run, and 400 when it is already simulated |
| `/api/devices/{id}/stop` | POST | Stop simulating a device |
| `/api/devices/{id}/state` | POST | Change device state: `{"key": "volume", "value": 40}`. A number is held to the `min` and `max` the driver declares for that state variable, so `500` on a 0 to 100 volume stores 100 |
| `/api/devices/{id}/errors/{mode}` | POST | Inject or clear an error |
| `/api/devices/{id}/capacity` | POST | Switch a device's capacity limit and set its numbers: `{"enabled": true, "rx_buffer": 64, "process_ms": 20, "on_overflow": "discard"}`, any subset. Answers 400, with the reason, for a number out of range or a device with no capacity setting (HTTP, MQTT, WebSocket) |
| `/api/devices/{id}/single-client` | POST | Set what a TCP device does when another connection arrives: `{"mode": "newest"}`, `"oldest"`, `"reject"`, or `null` to answer every connection. Answers 400, with the reason, for an unknown mode or a device that is not TCP |
| `/api/devices/{id}/log` | GET | Protocol log for a device |
| `/api/network` | GET/POST | Network condition settings |
| `/api/network/preset` | POST | Apply a named preset |
| `/api/shutdown` | POST | Shut down the simulator process |
| `/ws` | WebSocket | Real-time state and protocol updates |

## See Also

- [Getting Started](getting-started.md). Installation and first steps with the simulator
- [Devices and Drivers](devices-and-drivers.md). Adding equipment and managing drivers
- [Creating Drivers](creating-drivers.md). Building device drivers with simulation support
