# Cloud Troubleshooting

What to check when a system will not connect to OpenAVC Cloud, will not pair, or a tool in the
portal does not work, and how to look into a problem at a site from a system's page: **Network
Diagnostics**, device **Commands** and **Restart System**.

| Problem | Where to start |
|---------|----------------|
| A system shows offline in the portal | [A system shows offline](#a-system-shows-offline) |
| Pairing fails in the Programmer | [Pairing fails](#pairing-fails) |
| **Remote Panel** or **Remote Programming** will not open | [When a session will not open](cloud-remote-access.md#when-a-session-will-not-open) |
| An update sent from the portal did not install | [An update did not install](#an-update-did-not-install) |
| A button or page is missing from the portal | [Something is missing from the portal](#something-is-missing-from-the-portal) |
| A device is offline, or you need to check the site's network from afar | [Look into a problem from the portal](#look-into-a-problem-from-the-portal) |

## A system shows offline

A system is marked offline when its connection to the cloud closes or nothing has been heard
from it for two minutes ([When a system is marked offline](cloud-monitoring.md#when-a-system-is-marked-offline)).
Its page has how long it has been offline and the reason. Most tools on the page need the
system online, such as "System must be online to restart."

Check from the site:

1. Check that the computer running OpenAVC is on and that the Programmer opens. A system that is
   switched off, or whose OpenAVC is stopped, is offline in the portal.
2. Open the Programmer's **Dashboard**. Under **Services**, **Cloud connection** is
   **Running**, or **Retrying** with the reason under it (OpenAVC 0.42.0 or later).
3. Open **Cloud Connection** from the cloud icon in the left menu. Its **Status** is one of the
   states below.

| Status | What to do |
|--------|------------|
| **Connected** | The system is connected. If the portal still shows it offline, reload the portal page. |
| **Connecting…** | The system is connecting for the first time since it was paired or started. This usually takes a few seconds. Version 0.42.1 and earlier show **Disconnected** here too. |
| **Disconnected** | The system could not reach the cloud, or lost its connection, and is trying again. The reason is in the table after this one. |
| **Needs update** | The cloud needs a newer OpenAVC. Update OpenAVC on the system ([System Updates](updates.md)). |
| **Not encrypted** | The cloud address is not `https://`. Unpair, then pair again with `https://cloud.openavc.com`. |
| **Not running** | The connection did not start. Check the server log for the reason, then restart OpenAVC. |
| **Not paired**, with "The cloud no longer accepts this system's key" | The system was unpaired in the portal, its account was closed, or its space was paired to another system. Pair it again ([Getting Started](cloud-getting-started.md#3-generate-a-pairing-token)); to keep its history, choose its space under **Space** in the **Add System** card. |
| **Not set up** | The system is not paired. Pair it ([Getting Started](cloud-getting-started.md)). |

While the status is **Disconnected**, the reason is under **Cloud connection** on the Dashboard.
On a system running a version later than v0.42.1, it is under **Status** on **Cloud Connection**
too.

| Reason | What to do |
|--------|------------|
| "Cannot reach OpenAVC Cloud." | The system cannot connect. Check its internet connection and DNS, and that the firewall allows outbound connections to `cloud.openavc.com` on port 443. Also check its date and time: a clock that is far wrong stops the secure connection. |
| "Lost the connection to OpenAVC Cloud." | The connection dropped. If it happens often, check the site's internet connection. |
| "OpenAVC Cloud refused the connection." | Wait a few minutes. If it continues, open a support request. |
| "The connection to OpenAVC Cloud stopped on an error. The server log has the details." | Check the server log. |

The system needs to reach `cloud.openavc.com` on port 443, outbound only. Behind a proxy, set
`HTTPS_PROXY` for the OpenAVC service. A firewall that inspects encrypted traffic must have its
certificate trusted on the system. The
[Network & Security Cut Sheet](it-network-guide.md#cloud-platform-optional) has the details for
the site's IT team.

Reconnecting is automatic. The wait between tries grows after each one, to at most five minutes,
so once the problem is fixed the system is back online within about five minutes, without a
restart.

## Pairing fails

The Programmer's **Cloud Connection** page shows why after you click **Pair**:

| Message | What to do |
|---------|------------|
| "Could not resolve cloud API host" | Check **Cloud API URL**, and the DNS settings on the system's network. |
| "Could not reach cloud.openavc.com to pair with it" | Check the system's internet connection, and that the firewall allows outbound connections to `cloud.openavc.com` on port 443. |
| "cloud.openavc.com refused the pairing: Token expired." | Generate a new token. The first token lasts 24 hours; a token for a paid space expires at the time shown above it. |
| "cloud.openavc.com refused the pairing: Invalid or already used pairing token." | Check that the whole token was pasted. A token that already paired a system cannot pair another; generate a new one. |
| "cloud.openavc.com refused the pairing: This pairing code was cancelled." or "Payment was not completed." | Ask the account owner or integrator for a new code ([Approve the cost of a new space](cloud-billing.md#approve-the-cost-of-a-new-space)). |
| "cloud.openavc.com refused the pairing: This account is suspended, so it cannot add a system." | Sign in to the portal: the banner at the top has the reason. |
| "cloud.openavc.com refused the pairing: Too many pairing attempts. Try again later." | Wait a few minutes, then pair again. |

[Getting Started](cloud-getting-started.md) has the whole pairing procedure.

## An update did not install

An update sent from the portal is listed on **Activity**, with the system's answer on the
operation's page: whether it installed, or why it did not
([See how an update went](cloud-updates.md#see-how-an-update-went)). The system stays on its current
version when an update is not installed, and goes back to the previous version by itself when the
new one cannot start. The Programmer's **Updates** view has the system's **Update History**.

[System Updates](updates.md) covers what stops an update and how to retry it: see
[If an update cannot be installed right now](updates.md#if-an-update-cannot-be-installed-right-now),
[Automatic Rollback](updates.md#automatic-rollback) and
[Update automatically overnight](cloud-updates.md#update-automatically-overnight). A Docker or development install does
not update from the portal; the **System Update** card has how to update it.

## Something is missing from the portal

- **A banner at the top of every page.** The account is suspended or closing. The banner has the
  reason and what to do. Signing in and **Billing** still work, and the spaces keep running on site.
  A payment that did not go through does not disconnect anything
  ([When a payment does not go through](cloud-billing.md#when-a-payment-does-not-go-through)).
- **A tool on a system's page.** **Remote Access**, **Restart System**, **Network Diagnostics** and
  device **Commands** need the system online. **System Update** can be used while it is offline: the
  update is sent when the system next connects. An organization's admins see only the tools its
  **Permissions** switch on, and on an AV Integrator account the page ends with "(your company)
  chooses which tools appear on this page." A **Viewer** gets **Remote Panel** only, and the page
  ends with "Your access is view only. An administrator at your organization can give you more."
  ([What a client's people can do](cloud-organizations.md#what-a-clients-people-can-do))
- **Organizations, Billing or Alert Rules.** People at an organization do not have these, and
  a person's role decides what else they can open
  ([People and roles](cloud-organizations.md#people-and-roles)).
- **"Needs OpenAVC v… or later. Update this system."** This is shown on a card of a system's page,
  in place of its controls, when the system's release cannot do it yet. On a release older than
  the cloud supports, the Programmer's **Cloud Connection** page shows "Cloud features need OpenAVC
  v… or later. Update this system." Update OpenAVC on the system ([System Updates](updates.md)).
  **Services**, and a device's connection word, need OpenAVC 0.42.0 or later
  ([A system's page](cloud-monitoring.md#a-systems-page)).

## Look into a problem from the portal

These tools are on a system's page while it is online. An organization's admins have
**Network Diagnostics** when its **Device Diagnostics** permission is on, and **Commands** and
**Restart the system** when **Send Commands** is on.

### Network Diagnostics

Runs a check from the system's own network, as if you were at the site. Choose the check, type
the address (and the port, for a TCP check) and click **Run**.

| Check | What it does | The answer, for example |
|-------|--------------|-------------------------|
| **Ping** | Four pings to a host name or IP address | "Replies from 192.168.1.50." or "No reply from 192.168.1.50.", with the system's own ping output below |
| **TCP check** | Connects to one port, waiting up to 3 seconds | "Port 4352 on 192.168.1.50 is open.", "No answer from port 4352 on 192.168.1.50 within 3 seconds." or "Could not connect to port 4352 on 192.168.1.50: Connection refused" |
| **DNS lookup** | Looks up a host name with the system's DNS | "lobby-display.local resolves to 192.168.1.60." |
| **Traceroute** | Traces the route to a host, up to 30 hops | The system's own traceroute output |
| **Port scan** | Checks 12 common AV ports: 22, 23, 80, 443, 1515, 1702, 2001, 4352, 5000, 8080, 8443 and 9090 | "Open on 192.168.1.50: 23, 80, 4352. 12 ports checked." |

A port one of the project's devices is connected to is reported open and in use by that device,
without a connection being made to it.

For example, to check why a projector at 192.168.1.50 is offline, run **Ping** on 192.168.1.50,
then **TCP check** on 192.168.1.50 with its control port, such as 4352 for PJLink. A projector
that replies to the ping but not on the port is on the network with its control port closed,
often because network control is switched off in its own menu.

A check that takes longer than 90 seconds is stopped.

### Send a device command

The **Devices** card lists each device with its connection and current values. An offline
device's reason is under its name, such as "Can't reach 192.168.1.100:4352. Check the IP address
and network."

1. Click **Commands** beside a device to list its commands.
2. Fill in any values a command takes and click the command.

The answer appears under the list, in the words the Programmer uses for **Send Command**:

- "Power On sent." The command went out. When the device sent something back, "The device
  answered:" and its reply follow.
- "Device 'projector1' is not connected" The device is offline. Check its reason on the card,
  then try **Network Diagnostics** on its address.
- "Projector couldn't run Power On. The Device Log on its page has the details." Open the
  Programmer with **Remote Programming** and read the device's log.
- "The system has not answered yet." The system did not answer within 30 seconds. **Open the
  operation** has its answer when it comes.
- "Could not list this system's commands:" and the reason. The command list could not be read;
  click **Commands** again to retry.

A command is listed on **Activity** as a remote command.

### Restart System

Restarts OpenAVC on the system, not the computer it runs on. Panels and the Programmer reconnect
when it is back, usually within a minute. Use it when the system is online but not behaving, such
as devices that will not reconnect. People at an organization see this card as **Restart the
system**.

Click **Restart**, then confirm. The line under the button is one of these:

- "Restarting. The system shows offline here until it is back."
- "Failed:" and the system's reason, such as "A restart is already under way." Nothing was
  restarted.
- "Restart requested. The system has not answered yet." Check the system's status in a minute.

A system that does not come back stays offline in the portal: check it at the site
([A system shows offline](#a-system-shows-offline)).

## Get help

Open **Support** and click **New Support Request**, or click **Get help with this space** on a
system's page to start a request about that space. Your team's requests go to OpenAVC, and a
request from a client's people goes to their integrator. When OpenAVC is helping, an
owner or admin can let OpenAVC open a session to one system
([OpenAVC support sessions](cloud-remote-access.md#openavc-support-sessions)).

## More about the cloud

- [Getting Started with OpenAVC Cloud](cloud-getting-started.md): from a new account to a
  connected system
- [Dashboard and Monitoring](cloud-monitoring.md): a system's page and its cards
- [Remote Access](cloud-remote-access.md): opening a system's panel or Programmer from the portal
- [Alerts and Notifications](cloud-alerts.md): the alerts the cloud raises, including System
  offline and Device offline
- [Network & Security Cut Sheet](it-network-guide.md#cloud-platform-optional): what the cloud
  connection needs from the site's network
