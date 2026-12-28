# Device Audit

A device audit points OpenAVC at one device on your network, tests a driver against it, and
writes everything it found into a report you can send to whoever asked for it. A manufacturer
can run one on a unit on their bench to show how the driver works with their product. An
integrator can run one when a driver does not behave as expected.

The audit works with devices on the network. A device on a serial port, or one reached through
a bridge, cannot be audited.

## Before You Start

- Run OpenAVC on a computer on the same network as the device, so the audit can read the
  device's MAC address and hear its network announcements.
- Close any other software connected to the device, such as the manufacturer's control app.
  Some devices answer only one connection at a time. The audit pauses your project's devices but
  not plugins, so disable a plugin that talks to the device.
- Have someone at the device for the power and cable tests, if you run them.

A device in your project that uses the same address is paused while the audit runs, and
reconnects when you finish. While it is paused it takes no command from a panel, a macro or a
schedule, a Wake-on-LAN Power On included. Its device page says it is paused for a Device
Audit; pressing **Resume** there reconnects it, and the audit stops pausing it. While a device
in your project uses the address and is not paused, the audit does not run its network check or
connect a driver: cancel the audit and start a new one, which pauses it. If OpenAVC stops or restarts
during an audit, the audit ends and the device reconnects when OpenAVC starts again.

## Starting an Audit

Open the wizard from any of these:

- **Devices > Drivers > Audit a Device**, then type the device's IP address or host name.
- **Audit this device** on a device's page. The address and the device's saved connection
  settings are filled in.
- **Audit this device** on a Discovery result.

One audit runs at a time, and a Discovery scan cannot run during one. An audit left with no
activity for 30 minutes ends on its own, and closing the page cancels it unless the audit is
open in another tab. Either way, what it found so far is saved under **Recent reports** on the
first step. Reloading the page reopens the wizard on the audit.

## The Steps

Everything after the network check is optional, and every step after it can take you back to
the one before.

1. **Device.** The address. Under **Options**, choose **Standard** (about a minute) or
   **Extended**, which also checks every port from 1 to 1024 and reads every SNMP value. If the
   device uses its own SNMP read community, add it; `public` is always tried.
2. **Network check.** Shows each check as it runs and whether OpenAVC recognizes the device.
   **Why?** lists the signals it saw and the drivers each one points at.
3. **Which driver?** Choose the manufacturer and model, then the driver. Each driver shows the
   catalog's confidence for the model you chose. A catalog driver you have not installed can
   be installed here. If there is no driver for the device yet, choose **No driver yet: skip
   to the report**, and the report covers the network check.
4. **Connection.** The driver's connection settings, filled in from the driver's defaults or
   the paused device's saved settings. The driver always connects to the audited address over
   the network. **Save and show what connecting sends** lists what the
   driver will send when it connects, before anything is sent. For a device controlled over
   HTTP, or over OSC by UDP, that starts with the check that the device answers (`/info` for
   OSC). Each HTTP request is shown with the headers the device gets; passwords, tokens and
   keys show as `***`.
5. **Connect and listen.** Connects the way adding the device to a space does, sends none of
   the driver's commands, and listens for 45 seconds or three of the driver's status polls,
   whichever is longer (**Keep listening** adds a minute at a time, up to five minutes).
   You see each status value as the device reports it, a timeline, and the traffic both ways.
   When the driver listens for events the device sends on its own and none arrive, the step says
   so, and what to check. For a device that sends events only when something changes, that is
   after you change something in the front-panel check. The report says it either way. Anything the driver could not handle (a reply none of its
   rules matched, a status value it does not list) is listed and counts against the suggested
   confidence. A channel or zone the device reported that is not set up on this device is
   listed apart and does not count against it.
   The optional front-panel check asks you to change something on the device itself and say
   whether OpenAVC showed it, or that nothing on the device could be changed to try it.
6. **Commands.** Open a command, press **Send**, then watch or listen to the device and say
   whether it happened. The suggested commands come first, and the step lists the ones not tried
   yet. **Continue** first names any suggested command not tried and any command sent with no
   answer to **Did it happen?**; **Continue anyway** moves on. Send only the commands that are safe
   to run on this unit: every command but a status query changes the device, and one that
   erases or resets it needs a confirmation before it is sent. Each command is watched for 10 seconds after it
   returns, and one whose driver lists what it sets until the driver's next poll could report
   it (**Wait longer** adds time, **Stop watching** ends it). **Show the traffic** starts at what
   the command sent. **What changed** lists the values the audit left changed, to set back on
   the device yourself, and apart from them the values first reported during the audit, with no
   earlier reading to compare. **Run all status
   queries** sends every query that needs no value or file and has no warning to read first (a
   confirmation, or a restart); the rest are listed to send one at a time. **Try 3 commands
   automatically** (the number is how many can be tried now) sends, one at a time, each command whose driver lists what it sets and that can
   be put back: it moves the device to a value it does not have now (the other input, the other
   mute state, a level one step away), checks what the device reports, then sends the earlier
   value back before the next one. A route goes to another input and back. Up to 12 are tried;
   **Not tried automatically** lists the rest with the reason, before and after a run. A value that does not go back
   stops the run, and the step names it so you can set it back at the device. **Stop** ends the
   run, and a command already sent is put back first. Each command sent this way is marked
   **automatic** on its row and in the report; **Did it happen?** can still be answered for it.
   Under **Device settings**, **Write and put
   back** writes a new value, checks that the device reports it, then writes the old value back.
   A setting the driver marks secret is tested the same way and its value shows as `***`.
   A command that takes a file has a **Choose file** button; send it again by choosing the file
   again. A file a command brings back has a **Download** button on the command's row.
7. **Power and cable.** The **power cycle** and **cable pull** tests show whether OpenAVC
   notices when the device goes away and how the driver reconnects when it comes back. The step
   says when to turn the device off or unplug it, and when to put it back. Each takes a few
   minutes.
8. **Report.** A summary of what the audit found and what it could not see, with the
   confidence it suggests for this model in the driver catalog. **Full support** needs every
   command the driver has tried and confirmed, every status value reported, and every device
   setting written read back and put back. A command that asks before it is sent (one that
   erases or resets, restarts the device, or takes or hands back a file) can be left out; the
   report names it. **Partial support** needs at least one command confirmed. Under each
   suggestion is what it rests on, and what kept it from Full support. Fill in **About
   you** if you want to (every field is optional), then **Send to OpenAVC** or **Download
   report**. **Test another driver** goes back to **Which driver?** and keeps these results.
   **Finish** ends the audit and reconnects any project device it paused.

## The Report

The download is one zip file, named for the device and the time:
`openavc-device-audit-<manufacturer>-<model>-<date>.zip`. The manufacturer and model are the ones
you enter on **Which driver?**, else the ones the device reported about itself, else the driver
the network check recognized it as (`openavc-device-audit-samsung-mdc-display-<date>.zip`). When
none of these names the device, the file is named for its address and `unidentified`. A report
keeps the name it was first saved under for the rest of the audit.

| File | What it holds |
|------|---------------|
| `summary.html` | What the audit found, readable in any browser |
| `report.json` | The complete record |
| `timeline.txt` | Every event in order, with the driver's traffic |
| `log.txt` | OpenAVC's own log lines about the audit |
| `driver/` | The exact driver files that ran |
| `README.txt` | What the fields of `report.json` mean where the name does not say |

For a driver from the community catalog, the Report step also offers **Open a driver test
report on GitHub**. It opens the driver library's test report form with the results filled in.
Download the report first and attach the zip to it.

**Send to OpenAVC** sends the report to the OpenAVC team over the internet and shows its
reference, such as `R-7K3QXM`; quote it if you write to support@openavc.com. No cloud account or
pairing is needed. The OpenAVC server sends it; when it cannot reach the internet, your browser
sends the same file instead (not through Remote Access). When neither can, or the report is
refused, the step says why: download it and email it to support@openavc.com. An audit that ends
while its page is open offers both buttons for the report it saved. The name and email you leave
here, or on a [problem report](devices-and-drivers.md#reporting-a-problem), are remembered in
this browser and filled in next time.

An audit started from a problem report's **Run a Device Audit** names that report in its own, so
the two are read together.

OpenAVC keeps the ten newest reports, listed under **Recent reports** on the first step. On a
version later than v0.42.0, only the account the OpenAVC service runs as, and an administrator,
can open the saved reports on the host.

## Privacy

- The report stays on the OpenAVC system until you download it or press **Send to OpenAVC**.
  Nothing is sent on its own.
- Every password and credential you type, and any SNMP community other than `public`, is
  replaced with `[redacted]` everywhere in the report (`***` in the traffic). So is the value of
  a device setting the driver marks secret, such as an access code, whether the audit wrote it
  or the device only reported it. A status value the driver names like a credential (a session
  token, a password, a username) shows as `***` wherever the report lists it as that status value,
  unless the driver marks it as no secret, and stays as the device sent it in the traffic. A driver file that matches the catalog is included as the
  catalog publishes it. If a password you typed is the driver's published default, the Report step says
  so before you download.
- **Leave the serial number out of the report** removes every serial number the audit heard,
  from the network check and from the driver, the same way. It applies as soon as you tick it,
  including to the report saved if you cancel.
- The report never includes OpenAVC's own settings.
- A file sent with a command, or brought back by one, is never in the report. The report and
  its traffic name the file and its size only.
- The audit listens for network announcements and WS-Discovery answers, but keeps only the ones
  from the device being audited.

## What the Audit Sends on the Network

Everything goes to the device's address, except the reverse DNS lookup (to your DNS server),
the multicast queries, and the driver catalog.

**The network check:**

- A ping, a reverse DNS lookup, and a NetBIOS name query (UDP 137).
- A TCP connection to each port on Discovery's thorough port list, started 50 ms apart (with
  **Extended**, also every port from 1 to 1024).
- On each open port, a connection that only listens for a few seconds.
- On web ports, and on a port the device names in an announcement, a `GET /`, and a `GET` of
  the page it redirects to when that page is on the same address and port (one redirect, never
  another address); the certificate on TLS ports.
- SNMP v2c reads (UDP 161) with `public`, then any community you added.
- mDNS queries (each up to five times in the first 30 seconds) and SSDP queries, and listening
  for mDNS, SSDP and AMX DDP announcements until the audit ends.
- A `GET` of each UPnP description address the device announces.
- A WS-Discovery question (UDP 3702) for each device type a catalog driver names, such as a
  network camera. It goes to the device's address and, when the device is on this computer's
  network, to the WS-Discovery multicast group (239.255.255.250). The audit waits up to four
  seconds for the answer.
- Each catalog driver's identification check: TCP probes on the device's open ports, and UDP
  probes sent to the device's address. Each sends that driver's own query, one at a time on a
  port. A plain TCP check that sends nothing and only reads what the port says is matched against
  what the port said on the listening connection above; a port that said nothing is listened to
  once more. A check for a Telnet device that waits for its options to be answered opens its own
  connection and sends only Telnet's refusal of each option the device offers. A port that asks for a user name or password gets only the checks that look for
  that prompt, and the report lists the others as not sent.
- The identification checks of installed drivers that come with their own discovery code. One
  of those can send its own multicast query, which reaches every device of that kind on the
  network segment (a camera driver's WS-Discovery, for instance).
- A request to `raw.githubusercontent.com` to read the community driver catalog.

**The driver test** sends what the driver sends when a device is added to a space: its sign-in,
start-up steps and status polls, and, as for any device added, a TCP connection to ports 443,
80 and 8080 to find its web page. A command or a setting is sent only when you press **Send**,
**Run all status queries**, the automatic commands' **Try** button or **Write and put back**. During a
power or cable test, the audit pings the device once a second
if it answered ping in the network check.

To network monitoring, the network check looks like a port scan of one host. See the
[Network and Security Cut Sheet](it-network-guide.md) if you need to clear it with IT first.
