# Alerts and Notifications

OpenAVC Cloud raises an alert when something in a space needs attention: a system or its devices
going offline, a reading past a limit, or someone pressing a help button. Alerts are listed on
**Alerts** in the portal at [cloud.openavc.com](https://cloud.openavc.com), and sent by email or
to a webhook. This page covers where alerts come from, the **Alerts** list, the built-in alerts,
writing your own rules, pausing alerts, and who is notified.

## Where alerts come from

- **Built-in alerts**, listed under **System Alerts** on **Alert Rules**: a system or its devices
  going offline, and high CPU, memory or disk use on the computer OpenAVC runs on.
- **Your own rules**, under **Custom Rules** on **Alert Rules**.
- **Readings monitored in the project**: a reading tagged with **Monitor** in the Programmer, with
  limits, raises an alert while it is outside them
  ([Monitor a reading](variables-and-state.md#monitor-a-reading)).
- **Help requests**: an **Ask for Help** step in a macro, usually behind a Help button on the touch
  panel ([Ask for Help](macros-and-triggers.md#ask-for-help)).

Every alert has a severity: **Info**, **Warning**, **Error** or **Critical**. A help request is
marked **help** instead. The severity decides which notification routes send the alert
([Who is notified](#who-is-notified)).

## The Alerts list

**Alerts** lists the alerts on every space, newest first, and refreshes every 10 seconds.

![The Alerts list with a help request at the top, then a warning and four critical alerts, each with Ack and Pause or turn off](images/cloud-alerts.png)

- The first filter is the status: **Active** (the default), **Acknowledged**, **Resolved**,
  **Open** for active and acknowledged together, or **All Status**.
- **All Severity** narrows the list to one severity, and **All Kinds** to **Help requests**,
  **Device**, **System** or **Service** alerts.
- **All Clients**, on an AV Integrator account, and **All Systems** narrow it to one client or one
  space.
- Type in **Search alerts...** to find an alert by its words or by the space's name.

Each row has the severity, the alert's message, the space, the device, the client and how long
ago it started. Click the message to open the alert's page, or the space to open its page. A row
also shows who acknowledged it, and **alerts paused until** a time when the space's alerts are
paused.

When someone is waiting for help, a line such as **People are waiting for help in 2 spaces.**
appears above the list. Click **Show them** to list only the help requests.

Until the account has a notification route, **Alert notifications are sent to the account owner
by default.** appears at the top of the page, with a link to set up routes.

### Acknowledge an alert

Click **Ack** on a row, or tick several rows (or **Select all on this page**) and click
**Acknowledge**. An acknowledged alert records who acknowledged it and when, and leaves the
**Active** list. It is still open: the space's dot stays amber until the alert is resolved.

On a help request the button is **Acknowledge & tell the room**. The space is told that someone
is coming, with the email address of the person who acknowledged it, which the touch panel can
show ([Ask for Help](macros-and-triggers.md#ask-for-help)). If the space is offline, nobody there
is told, and the row shows this before you click.

Everyone who can see an alert can acknowledge it, except a **View only** person on your team and a
client's **Viewer**.

### An alert's page

Click an alert's message to open its page:

- **Started**, the **Device** and the **Rule** that raised it.
- **Acknowledged**: when, by whom, and how long after it started.
- **Still happening**: **Yes** while it is open. Once it has ended, how: cleared after how long,
  marked resolved by whom, or ended because its rule was deleted or its device was deleted or
  edited.
- **What the space reported**: the values behind the alert, such as the reading and the limit.
- **History**: how many times this alert has happened in the space, and each time with how it
  ended.

### Mark an alert resolved

An alert clears by itself when the space reports that the condition is over. **Mark resolved**,
on an alert's page, closes one that cannot clear by itself, such as an alert from a space that
was rebuilt or removed. To close every open alert on a space at once, click **Mark them all
resolved** on the space's **Recent Alerts** card.

A System offline alert, or a Device offline alert for a whole space, comes back only if the fault
starts again, so marking one resolved only tidies the list. Any other alert from a space that is
still reporting the fault is raised again: straight away on OpenAVC 0.42.0 or later, and on an
earlier release after the reading recovers and goes wrong again, or after OpenAVC restarts there.
Marking a help request resolved closes it in the portal and sends nothing to the space.

Resolved alerts are kept for 90 days.

## Built-in alerts

Every account has five built-in alerts, under **System Alerts** on **Alert Rules**.

![The Alert Rules page: the five System Alerts, two custom rules, and two readings set in a project](images/cloud-alert-rules.png)

| Alert | Severity | Raised when | Cleared when |
|-------|----------|-------------|--------------|
| **System offline** | Critical | A system has been offline for 10 minutes, once it has been online for a full day | The system connects again |
| **Device offline** | Critical | Every device in a space has been offline for 10 minutes, once the space has run normally for a full day | A device connects again |
| **High CPU usage** | Warning | CPU use stays over 95% for 5 minutes | It drops below 90% |
| **High memory usage** | Critical | Memory use stays over 90% for 5 minutes | It drops below 85% |
| **High disk usage** | Critical | Disk use is over 90% | It drops below 85% |

A built-in alert cannot be deleted. Click **Enabled** on its row to switch it off for every space,
and **Disabled** to switch it back on. On an account made before a built-in alert existed, that
alert starts switched off.

Click **Edit** on a CPU, memory or disk alert to change its **Alert threshold (%)**, its **Resolve
threshold (%)** and its **Severity**. With a gap between the two, a reading that hovers near the
line raises the alert once rather than over and over.

### Device offline

Click **Edit** on **Device offline** for its settings:

- **Alert when**: **Every device in a space is offline** raises one alert for the space, and a
  single device going offline raises nothing. **Any device is offline** raises an alert for each
  device that goes offline, and one alert for the space when every device in it is offline.
- **Alert when a device has been offline for** a number of **minutes**.
- **Wait for a full day of normal running first**: a space is watched after a full day with its
  devices connected, and again a full day after each alert. Switched off, a space is watched from
  the first time a device connects.
- **Spaces**: each space with its choice, **Every device in a space**, **Any device** or **Off**.
  Spaces added later take the choice under **Alert when**.

A device that OpenAVC has put to sleep, or that is restarting, is not counted as offline, and
neither is one paused for Live Test or a Device Audit, for up to an hour. Equipment that drops off
the network in standby raises an alert each time it does when a space is set to **Any device**.

**Make a copy** starts a new Device offline rule with the same settings, for example one with
another severity for some spaces. A space in both rules alerts once, from the rule that fires
first, so turn the space off in the other rule.

**Set up an alert** appears on a space's **Health** card while a device is in error and nothing
alerts for each device in that space yet
([Dashboard and Monitoring](cloud-monitoring.md#health)).

### System offline

Click **Edit** on **System offline** for its settings:

- **Alert when a system has been offline for** a number of minutes, from 5 to 1440.
- **Spaces**: each space **On** or **Off**. Spaces added later are on.

A space is watched once it has been online for a full day. A system restarting for an update has
30 minutes to come back. The alert is raised once when a system goes offline, and cleared when it
connects again. An outage already under way when the alert is switched on or changed raises
nothing.

When a large share of all the systems connected to OpenAVC Cloud go offline within a few minutes
of each other, no System offline alert is raised and OpenAVC staff are told instead.

How a system is marked offline is on [Dashboard and Monitoring](cloud-monitoring.md#when-a-system-is-marked-offline).

## Write your own rule

An owner or admin on your account writes rules:

1. On **Alert Rules**, click **Create Rule**.
2. Enter a **Rule name**.
3. Choose its **Type** (below), its **Severity** and, except for Device offline, its
   **Category**: **Device**, **System** or **Service**.
4. Fill in what the type watches.
5. Under **Applies to**, leave **All spaces** or choose one space.
6. Click **Create Rule**.

Until every box the rule needs is filled in, the line beside **Create Rule** shows what is missing,
such as "Add a name, a state key and a value."

| Type | Raises an alert when | Clears when |
|------|----------------------|-------------|
| **Threshold** | A state key compares true with a value, such as `device.*.lamp_hours` `>` `2000` | The comparison is no longer true |
| **Pattern** | A state key stays at one value (**Match value**) for **Duration (s)** seconds | The key changes |
| **Absence** | A device under a key prefix, such as `device.`, reports nothing for **Timeout (s)** seconds. One alert for each device | The device reports again |
| **Device offline** | A device, or every device in a space, has been offline for a number of minutes (Device offline, above) | A device connects again |

**The state key.** Type it, or choose a system under **Pick from** and then a key from **Choose a
key...**, where the keys are grouped by device, then **Variables** and **System**. A `*` in place of
the device ID watches that value on every device: `device.*.lamp_hours` covers every projector
that reports lamp hours. When a rule for all spaces has one device's key, a link under the key
changes it to the `*` version.

**The comparison.** A threshold compares with `>`, `<`, `>=`, `<=`, `=`, `!=`, **contains**,
**doesn't contain**, **matches (regex)**, **is one of** or **isn't one of**. The first four need a
number. For **is one of** and **isn't one of**, separate the values with commas. From OpenAVC
0.42.0, `=`, `!=`, **is one of**, **isn't one of** and a Pattern's **Match value** ignore capitals,
and 1 and 1.0 are the same number. A space on an earlier release matches the exact text, and the
rule's row shows how many spaces do, such as "7 spaces match exact text. Update them to v0.42.0."

**What counts as reporting.** An Absence rule times each device from the last reading it sent, even
one that had not changed. A device that is asleep, restarting or turned off in the project does not
raise the alert, nor does one paused for less than an hour. Deleting a device clears it.

This needs OpenAVC 0.43.0 on the system. On an earlier release only a reading that changes counts,
so a device that keeps giving the same answer raises the alert, and so does one that is turned off
in the project or deleted. Set a longer **Timeout (s)**, or update the system.

A Threshold, Pattern or Absence rule is checked on the system itself. On OpenAVC 0.42.0 or later,
an alert raised while the space is offline is sent once it is back online, with the time it was
raised.

On a custom rule's row, **Edit** opens the rule's form (its type cannot change), **Disable** and
**Enable** switch it off and on, and **Delete** removes it after you confirm. Deleting a rule
closes its open alerts.

### Readings set in the project

Below the custom rules, **Set in the project** lists each space whose project monitors a reading
with limits: the reading, its normal range, and how long it must be outside the range before it
alerts. These are changed in the Programmer, under **Monitor** on the reading
([Monitor a reading](variables-and-state.md#monitor-a-reading)), not on this page. Their alerts
appear on **Alerts** like any other.

## Pause alerts or turn one off

Click **Pause or turn off** on an alert's row, or open the alert's page. On a space's page, click
**Pause alerts for this space** under **Recent Alerts**. The email for a Device offline or System
offline alert links to the same choices. An owner or admin on your account can pause or turn off
alerts.

**Pause alerts for** a space, **Until tomorrow, 8:00 AM**, **For a week**, or until a time you
choose with **Pick a date**. Until then, no alert from the space is emailed or sent to a webhook.
Its alerts are still listed, and help requests are still sent. An alert raised during the pause
is not sent when the pause ends. A paused space shows **Alerts paused until** a time wherever it is
listed. Open the same choices again to change the end, or click **Resume now**.

**Turn off** the rule behind the alert: **For** the space **only** (a Device offline or System
offline rule), or **For every space**. It stays off until it is turned back on in **Alert Rules**.
**Undo** on the line that confirms it turns it straight back on. A space's page lists each Device
offline or System offline rule that is off for that space.

On a device's alert from a Device offline rule set to **Any device**, **Alert only when every
device in** the space **is offline** changes the space to one alert for the whole space, with the
rule still on.

## Who is notified

Until the account has a notification route, every alert is emailed to the account owner. On
**Notifications**, an owner or admin on your account sets who receives which alerts:

1. Click **Add Route**.
2. Choose the **Channel**, **Email** or **Webhook**, and the **Minimum Severity**: **Info (all
   alerts)**, **Warning+**, **Error+** or **Critical only**.
3. For an email route, choose the **Recipient**: someone on your team, someone at a client (listed
   under the client's name), or **An email address (no portal login)...** for an address such as a
   dispatch inbox. For a webhook route, enter the **Webhook URL** and an optional **Signing secret**
   ([Receiving Cloud Alert Webhooks](cloud-alert-webhooks.md)).
4. Under **Organization Scope**, leave **All Organizations** or choose one. Someone at a client
   receives alerts from their own organization only.
5. Optionally set **Quiet Hours**, a **Start**, an **End** and a **Timezone**. During quiet hours the
   route sends nothing, and alerts raised then are not sent later. With **Critical alerts and help
   requests still come through** ticked, those two are sent anyway.
6. Click **Create Route**.

An alert goes to every enabled route that covers its space. Alerts from a space that no enabled
route covers go to the account owner. An alert that a covering route holds back, for its
severity or its quiet hours, is not sent to the owner instead.

Each route has **Send test**, which sends a sample alert marked as a test, **Enabled** to switch it
off and on, and **Delete**, and a webhook route has **Edit** to change its URL or secret. Under the route is when it last delivered, or **Not delivering** and
the reason. **Pause All** switches every route off.

### The alert email

An alert's email has a subject such as **[OpenAVC Cloud] Warning at Gymnasium, Ridgeview Schools:**
followed by the alert's message, or **Help needed at** the space for a help request. The email
gives the space and its organization, what happened, the severity, the kind, the device and the
time in UTC, with a link to the alert's page. The email for a Device offline or
System offline alert also links to the choices to pause the space or turn the alert off.

An email to someone at a client is sent in your company's name (the name on **Branding**, or your
account's name) in place of OpenAVC Cloud, with replies going to your account's owner, and has no
link to pause or turn off.

When a Device offline alert for a whole space, or a System offline alert, clears, the people who
were emailed about it are emailed again: **Devices connected again** or **System connected again**
at the space. Other alerts send nothing when they clear.

### What is not emailed

- Alerts from a space whose alerts are paused, except help requests.
- Alerts below a route's minimum severity, or during its quiet hours.
- Alerts from one rule in one space after the tenth in five minutes.
- More than 10 alert emails to one address in an hour. **Not delivering** is then shown on the
  route.

Everything that is not emailed is still on **Alerts**.

## What a client's people see

On an AV Integrator account, a client's people see their organization's alerts on **Alerts** and
on each space's page. Its admins can acknowledge them and mark them resolved. They have no **Alert
Rules** or **Notifications** pages, and cannot pause alerts or turn them off. They are emailed only
when they are the recipient of a notification route.

## More about the cloud

- [Dashboard and Monitoring](cloud-monitoring.md): status dots, health and a system's page
- [Receiving Cloud Alert Webhooks](cloud-alert-webhooks.md): sending alerts to a ticketing
  system or chat channel
- [Organizations and Teams](cloud-organizations.md): roles, and what a client's people can do
- [Cloud Security and Data Handling](cloud-security-and-data.md): what is stored and for how long
