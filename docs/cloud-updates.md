# Cloud Updates

From the portal you can see which systems run an older version of OpenAVC and update them without
going to the site: one system, one client, one building or all of them, now or at a time you pick.
This page covers starting an update, trying it on a few systems first, following it, and letting
systems update themselves overnight.

A system does not need the cloud to update. The **Updates** view in its Programmer checks for a new
release and installs it ([System Updates](updates.md)).

## See which systems are behind

The cloud looks for a new OpenAVC release every six hours, and each system reports the version it
runs when it connects. On **Systems**:

- **Update Available** names the newest release and how many systems are on an older one.
- **Version Health** shows how many systems run each version.
- A version in amber in the list is older than the newest release.
- **Notify only** beside a version means the system is set not to install updates by itself. You can
  still update it from the portal.

## Update one system

Open the system's page and click **Update to v…** on the **System Update** card. It installs the
update at once and restarts, so check that the space is not in use. If the system is offline, the
update [waits for it](#when-a-system-is-offline).

## Update many systems

On **Systems**, click **Update Systems**. The button is there when at least one system is behind.

![The Update Systems form set to update the three systems at Ridgeview Schools to v0.42.1, with Phased rollout and Auto-restart after update checked and Run now chosen](images/cloud-update-systems.png)

1. **What version?** The newest release is already chosen. **Release Notes** shows what changed in it.
2. **Which systems?** Choose **All systems**, **By organization**, **By building** or
   **Manual selection**. The form lists how many systems will be updated, and any that will be
   skipped with the reason. A system already on that version, or a newer one, is skipped.
3. **Options.** Leave **Auto-restart after update** on to install the update as soon as it is sent.
   Turn it off to [install it at each system instead](#install-at-each-system-instead).
   **Phased rollout** is [below](#try-an-update-on-a-few-systems-first).
4. **When?** Choose **Run now**, or **Schedule for later** and a date and time on your computer's
   clock. If the time is outside an organization's
   [maintenance window](cloud-organizations.md#update-policy), the form says so.
5. Click **Start Update** or **Schedule Update**, then **View Details** to follow it.

To update everything at one client, open the organization's page and click **Update This Org**.

### Try an update on a few systems first

**Phased rollout** updates about a tenth of the systems first, at least one, then pauses. Check those
spaces, then open the update under **Activity** and click **Continue to Phase 2**, or
**Cancel Operation** to leave the rest on the version they run.

To choose the first systems yourself, update them on their own with **Manual selection**, and the rest
afterwards.

### Install at each system instead

With **Auto-restart after update** off, nothing is installed yet. The update appears in the
**Updates** view of each system's Programmer as staged from the cloud, and somebody clicks
**Install** there when it suits the space. Until then, the update's page in the portal says
"Waiting to be installed from the system's Programmer."

### When a system is offline

An update for a system that is offline waits, and is sent within a minute of the system connecting.
The system then installs it and restarts, whatever the time of day. For a space that must not restart
unexpectedly, send the update from **Update Systems** with **Auto-restart after update** off, and
[install it at the system](#install-at-each-system-instead).

- A newer update sent to the same system replaces the one that is waiting.
- A system is sent one update at a time. The next goes out when the first has finished.
- **Cancel Operation** on the update's page under **Activity** ends the wait.
- An update that has waited 90 days is dropped.

## What happens on the system

Each system backs up its projects, drivers and settings, downloads the release, checks the download,
installs it and restarts. The space has no control while it restarts. Its touch panels reconnect by
themselves.

If the new version cannot start, the system goes back to the version it was running, with its projects
as they were ([Automatic Rollback](updates.md#automatic-rollback)).

Drivers and plugins stay at the versions you installed.

## See how an update went

Open **Activity** and click the **System Update** entry. Each system has its own row:

| Status | What it means |
|--------|---------------|
| **pending** | Waiting for the scheduled time, or for **Continue to Phase 2**. |
| **waiting** | The system is offline. It is sent the update when it connects. |
| **sent** | The system has the update and has not come back on the new version yet. |
| **succeeded** | The system is running the new version, or has the update waiting in its Programmer. The row says which. |
| **skipped** | Nothing was sent, such as when the system already runs a newer version. The row shows why. |
| **failed** | The update did not install, or was rolled back. The row shows why, with the reason from the system's own update history when it has one. |

A system that has not come back on the new version within 30 minutes is shown as failed. If it comes
back later, the row changes to match.

For a system that failed, fix the cause, then click **Retry Failed** or start the update again.
[An update did not install](cloud-troubleshooting.md#an-update-did-not-install) has where to look.

**Cancel** stops an update that is scheduled, waiting or still being sent. Systems it has not reached are
skipped, and a system that already has the update still installs it.

An update has no **Rollback** in the portal. To put a system back on its previous version, open its
Programmer, with **Remote Programming** if you are not on site, and use **Rollback** in the **Updates**
view ([Manual Rollback](updates.md#manual-rollback)).

An entry stays under **Activity** for 90 days.

## Update automatically overnight

On an organization's page, open **Update Policy** and choose **Auto (maintenance window)**. Set hours
when the spaces are empty, such as `02:00` to `04:00`, and the time zone, then click **Save Policy**.
Each system then installs a new release by itself during those hours.

- Systems do this on their own, so these updates are not listed under **Activity**. Each system's
  version on **Systems** shows what it runs, and the **Update History** in its Programmer shows when
  it updated.
- The restart happens whether or not the space is in use. For a space that must never restart by
  itself, turn on **Notify only** in its Programmer, under **Settings > Updates**.
- A release that was rolled back on a system is not installed there again. The next newer release is.

A system on v0.42.1 or earlier works differently. It does not install an update while a touch panel or
a Programmer is connected to it, so a space with a panel on the wall may never update by itself, and
after seven nights without an install it stops checking until it next connects to the cloud. It also
installs a release again after a rollback. Update these systems from the portal until they run a later
version.

## Systems the cloud does not update

These are skipped, with the reason. Update them at the system:

- **Docker**: pull the new image ([Docker](updates.md#docker)).
- **A development checkout**: run `git pull`.
- **A copy of OpenAVC started by hand** instead of as its service.
- **A system whose product firmware carries OpenAVC**: update the product's firmware.

## Panel software on appliance hardware

A touch panel that runs OpenAVC itself has panel software of its own, which updates separately. Its
system page has a **Panel Software** card. Choose **Install when nobody is using the panel**, which
installs it once the panel has not been touched for 10 minutes, or **Wait for somebody at the panel to
install it**, then click **Update panel software to …**. To update every panel at a client, use
**Update Panel Software** on the organization's page. A panel that is offline is sent the update when it
connects.

## Who can update systems

| Who | Can update |
|-----|------------|
| An owner or admin on your account | Every system, and panel software |
| A viewer on your account | Nothing. They can see each update under **Activity**. |
| A client organization's admin, with [**Update Systems**](cloud-organizations.md#what-a-clients-people-can-do) on | Their own systems, one at a time from the system's page |
| A client organization's admin with it off, or its viewer | Nothing |

## More about the cloud

- [Dashboard and Monitoring](cloud-monitoring.md): the Dashboard, the Systems list and a system's
  page
- [Organizations and Teams](cloud-organizations.md): clients, buildings, people and permissions
- [Templates](cloud-templates.md): deploying one project to many systems, updating them, and undoing a
  deploy
- [Cloud Troubleshooting](cloud-troubleshooting.md): a system that will not connect or pair, and
  looking into a problem at a site from the portal
