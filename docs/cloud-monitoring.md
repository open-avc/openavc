# Dashboard and Monitoring

Once a system is connected to OpenAVC Cloud, you can check on it from the portal at
[cloud.openavc.com](https://cloud.openavc.com): whether it is online, whether its devices are
connected, and how the computer it runs on is doing. This page covers the **Dashboard**, the
**Systems** list and a system's own page.

## Dashboard

**Dashboard** is the first page after you sign in.

![The Dashboard with seven systems: five online, two offline, and six unacknowledged alerts](images/cloud-dashboard.png)

The figures across the top:

- **Total Systems**: every paired system on the account.
- **Online** and **Offline**: how many of them are connected to the cloud now.
- **Unacknowledged alerts**: open alerts nobody has acknowledged yet.
- **Organizations**: how many organizations the account has. On an AV Integrator account, each
  client is one.

Click a figure to open the list behind it: **Offline**, for example, opens **Systems** filtered to
the offline systems. The figures refresh every 15 seconds.

Below them, each system is listed with its status dot, its status and when it was last heard
from, any open alerts, and the OpenAVC version it runs. On an AV Integrator account, each line
starts with the system's organization. Type in **Search spaces...** to find a system by name.

## Status dots

Every list of systems in the portal has a dot beside each name:

| Dot | Meaning |
|-----|---------|
| Green | Online, with no open alerts. |
| Amber | Online, with at least one open alert. The line beside it has the count, such as **3 alerts**, or **1 alert, acknowledged** once someone has acknowledged it. |
| Red | Offline. Any open alerts are counted after its status. |
| Grey | Unpaired. Unpaired systems are listed only when **Systems** is filtered to **Unpaired**. |

An alert stays open until it is resolved, so acknowledging it does not turn the dot green.
**Unacknowledged alerts** on the Dashboard counts only the alerts nobody has acknowledged, so it
can be 0 while some dots are amber.

### When a system is marked offline

A connected system reports to the cloud every 30 seconds. It is marked offline when its
connection to the cloud closes or is lost, usually within about a minute, and in any case once
nothing has been heard from it for two minutes. It is marked online again as soon as it
reconnects.

A system's page has how long it has been offline and the reason: **agent disconnected** when
its connection closed or was lost, or **stopped responding** when it stopped reporting.

When a system that has been online for a full day stays offline for 10 minutes, the built-in
**System offline** alert is raised, at Critical, and cleared when the system connects again. The
wait, from 5 minutes to 24 hours, is set on **Alert Rules**. On an account made before this
alert existed, it is switched off there until someone turns it on
([System offline](cloud-alerts.md#system-offline)).

## Systems

**Systems** has every paired system, a page at a time.

- Type in **Search spaces...** to find a system by name.
- Under **All statuses**, choose **Needs attention** for only the amber systems (the choice
  includes their count), or **Online**, **Offline** or **Unpaired**.
- Under **All buildings**, choose one building, once the account has buildings.
- Above the list, **3 spaces need attention** and **2 unpaired** set the status filter in one
  click.

Each row has the system's dot and name, its building, its status or open alerts, and its
OpenAVC version. On an AV Integrator account, the system's organization is on the row too, and
the row ends with when the system last reported. A version older than the newest OpenAVC release
is amber, and **Notify only** beside it means the system is set to be told about updates rather
than install them.

Beside a system's name:

- **Demo**: a demo space. It is not billed and is left off the service report.
- **Alerts paused until** a time: alerts for the space are paused until then.
- **OpenAVC support** or **No per-space support**: whether the space has OpenAVC support.

When some systems are behind the newest release, **Update Available** has how many, **Version
Health** has how many systems run each version, and **Update Systems** updates them
([Cloud Updates](cloud-updates.md)).

## A system's page

Click a system in either list to open its page. The page refreshes every 10 seconds.

![The page of a system named Auditorium: online, with 13 of 14 devices connected, 1 in error, and charts of its CPU, memory and disk use](images/cloud-system-health.png)

### Status and details

Under the system's name is its status: **Online**; offline, with for how long and the reason;
or **Unpaired**, with the date. Below that:

- **System ID**.
- **Building**: click **Change** to put the system in another of its organization's buildings.
- **Paired**: when it was paired.
- **Last Heartbeat**: when it last reported.
- **Version** and **OS**: the OpenAVC version it runs and the operating system of its computer.

**Rename** changes the system's name in the portal. On an AV Integrator account with more than one
client, **Move**, beside the organization's name, moves the system to another client
organization.

### Health

- **Devices**: how many of the project's devices are connected, such as **All 14 connected** or
  **13 of 14 connected**, and how many are **in error**. While a device is in error and the
  space has no alert for each device yet, **Set up an alert** is under the count: click it to
  be emailed when a device goes offline, choose **this space** or **any space**, then click
  **Alert for each device**. **When devices were in error** charts when
  faults happened over the period, with **Up to 3 at the same time** when more than one device
  was in error at once.
- **Monitored**: each reading tagged with **Monitor** in the project, with its value and a
  chart ([Monitor a reading](variables-and-state.md#monitor-a-reading)). A reading with limits
  has a green or amber dot, and beside the heading is how many are **outside normal**. Hover
  over a reading for its normal range. Projects that tag nothing have no Monitored section.
- **Host**: **CPU**, **Memory** and **Disk** use of the computer OpenAVC runs on, each with a
  chart.
- **Temperature**, when the computer has a sensor, **Uptime**, and **Active clients**: how many
  panels, Programmer windows and other connections to the system are open.

**24h**, **3d** and **7d** at the top right set how far back the charts go. Readings are kept
for 7 days ([Cloud Security and Data Handling](cloud-security-and-data.md)). Beside them is
**now** while the readings are current. Once the latest reading is more than five minutes old,
or the system is offline, the reading's age is there instead, such as **last reading 3h ago**,
and the counts are grey. Under the charts is how much of the period had no readings.

### Recent Alerts

The system's last ten alerts, each with its severity, message and status. **All alerts for this
space** opens every alert for the system on **Alerts**. **Pause or turn off** beside an open
alert, **Mark them all resolved** and **Pause alerts for this space** are also on this card
([Alerts and Notifications](cloud-alerts.md)).

### Services

For a system on OpenAVC 0.42.0 or later, while it is online: a line for each service that is on,
or off for a reason, as in the Programmer's Dashboard. The services are **Cloud connection**,
**Inter-System**, **Advertise on the network**, **Trusted certificate**, **Check for updates**
and **Panel software updates**. Each is **Running**, **Retrying**, **Stopped trying**, **Did not
start** or **Off**, with the reason under it when it is not running.

### Devices

Each device in the project, with its ID, its driver and its connection: **Connected**,
**Offline**, **Restarting**, **Asleep**, **Paused**, **Disabled** or **Driver not installed**,
as in the Programmer. On a system running a release earlier than OpenAVC 0.42.0, the connection
is **Connected**, **Offline** or **Error**. The reason a device is offline and its current
values are under its name.

While the system is online, click **Commands** beside a device to list its commands. Fill in any
values a command takes and click the command to send it. The system's answer appears under the
list.

### The rest of the page

- **Remote Access**: **Remote Panel** opens the system's touch panel, and **Remote Programming**
  its Programmer ([Remote Access](cloud-remote-access.md)).
- **System Update**: the update available for the system, and the button that installs it
  ([Cloud Updates](cloud-updates.md)).
- **Restart System**: restarts OpenAVC on the system.
- **Network Diagnostics**: runs **Ping**, **TCP check**, **DNS lookup**, **Traceroute** or **Port
  scan** from the system's own network, such as to check that it can reach a device.

[Cloud Troubleshooting](cloud-troubleshooting.md#look-into-a-problem-from-the-portal) covers
these tools and device **Commands**, with what each answer means.
- **Project Backups**: the stored copies of the project, and **Back up now**
  ([Project Backups](cloud-backups.md)).
- **Advanced**, and **Unpair System** under **Danger Zone**.

## What a client organization's users see

On an AV Integrator account, a client's users see only their organization's spaces. Their
Dashboard has **Your Systems** in place of **Total Systems**, no **Organizations** figure, and
**Get help** beside a space that is not online. A space's page has its **Building** and when it
was **Connected since**, and its health in plain words: **Equipment** that is **responding**,
**Running for** in place of **Uptime**, and **Panels open** in place of **Active clients**. Which
tools appear on the page is the integrator's choice
([What a client's people can do](cloud-organizations.md#what-a-clients-people-can-do)). A client's
admin asks for a new space under **Space requests** on **Systems**
([When a customer asks for a space](cloud-billing.md#when-a-customer-asks-for-a-space)).

## More about the cloud

- [Getting Started with OpenAVC Cloud](cloud-getting-started.md): from a new account to a
  connected system
- [Remote Access](cloud-remote-access.md): opening a system's panel or Programmer from the portal
- [Alerts and Notifications](cloud-alerts.md): the alerts the cloud raises, your own rules, and who
  is emailed
- [Receiving Cloud Alert Webhooks](cloud-alert-webhooks.md): sending alerts to a ticketing
  system or chat channel
- [Project Backups](cloud-backups.md): the copies of each project, restoring one, and setting up a
  replacement system
- [Cloud Troubleshooting](cloud-troubleshooting.md): a system that will not connect or pair, and
  looking into a problem at a site from the portal
- [Cloud Security and Data Handling](cloud-security-and-data.md): what is stored and for how long
