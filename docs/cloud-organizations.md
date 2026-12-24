# Organizations and Teams

In OpenAVC Cloud, every system belongs to an organization, and everyone who signs in either
works on your account or belongs to one organization. This page covers organizations and their
buildings, inviting people, what each role can do, and what a client's people are allowed to do.

## Organizations

**On an AV Integrator account,** each client has an organization of its own. Your account
starts with one, named for the company you registered.

**On an Organization account,** your account is one organization, made when you registered. It
cannot have a second: add a [building](#buildings) for another site.

An owner or admin on your account creates, edits and removes organizations.

### Create an organization

1. Open **Organizations** and click **New Organization**.
2. Enter the client's **Name**, and a **Contact Email** if you want one on record.
3. Click **Create**.

The contact email is a record, not a sign-in. To give that person a sign-in,
[invite them](#invite-people-at-a-client).

### The Organizations list

![The Organizations list with four clients, each with its systems, offline and alert counts, users and the date it was created](images/cloud-organizations.png)

Each row has the organization's systems, how many are offline, its open alerts (or **all up**
when nothing is wrong), its users and when it was created. Click the alert count to open those
alerts. **Sort: needs attention first** puts organizations with offline systems at the top, then
those with open alerts. Each row's buttons:

- **Edit**: the name and contact email.
- **Update Policy**: how its systems take a new release ([Update policy](#update-policy)).
- **Permissions**: what its people can do ([Permissions](#what-a-clients-people-can-do)).
- **Remove**: [Remove an organization](#remove-an-organization).

Click an organization's name to open its page.

### Add a system to an organization

On **Systems**, click **Add System** and choose the organization under **Organization** before
you generate the token. With one organization, it is filled in. On an organization's page with
no systems yet, **Generate a pairing token** opens the same card with that organization chosen.
[Getting Started](cloud-getting-started.md#3-generate-a-pairing-token) covers the rest.

To move a system to another client, open the system and click **Move** beside the
organization's name. Choose the client, and a building there if it has any, and click **Move**.
The system stays paired, with its history. OpenAVC support selected for it ends, and the
subscription is updated.

## An organization's page

The top of the page has the organization's systems, how many are online and offline, its users
and its open alerts. Click the open alerts to see them. **Permissions** opens
[its permissions](#what-a-clients-people-can-do), and on an AV Integrator account
**Transfer to customer** [hands it an account of its own](#transfer-a-client-to-an-account-of-its-own).

- **Systems**: its systems, with each one's status and version. When some run an older release
  than the newest, **Update This Org** updates every one that can take it, after showing how
  many will, and opens the update's progress ([Cloud Updates](cloud-updates.md)).
- **Buildings**: [Buildings](#buildings).
- **Users**: the people at the organization ([Invite people at a client](#invite-people-at-a-client)).
- **Update Policy**: [Update policy](#update-policy).
- **Activity**: the updates, template deployments and commands sent to its systems. Click one to
  see how it went on each system.

### Buildings

A building is wherever an organization's systems are: a campus, a site, a wing. On the
**Buildings** tab, enter its name, and an address if you want one, and click **Add Building**.
Then:

- Put a system in it from the system's page: **Building**, then **Change**.
- Filter **Systems** to one building under **All buildings**, and update a whole building at
  once.
- Each building lists how many spaces it holds. Click the count to see them.

A building with spaces in it cannot be removed until they are moved to another building or
taken out of it on each space's page.

### Update policy

How the organization's systems take a new release:

- **Manual**: a system installs an update only when someone starts one, from the portal or from
  the system's own Programmer.
- **Auto (maintenance window)**: each system installs a new release on its own during the window,
  such as `02:00` to `04:00` in `America/New_York`, whether or not anyone is using the space.
  Choose hours when the spaces are empty, since the system restarts to install. A system set to
  notify only in its own update settings does not install during the window, and the tab lists any
  that are, so set a space that must never restart on its own to notify only.
  [Update automatically overnight](cloud-updates.md#update-automatically-overnight) covers what a
  system on v0.42.1 or earlier does instead, and a release that was rolled back.

Click **Save Policy**. Systems connected to the cloud get the change at once, and the others when
they next connect.

## People and roles

Two kinds of people sign in to your account:

- **Your team**: people on your account. They see every organization.
- **People at an organization**: on an AV Integrator account, a client's people. They see one
  organization and nothing else on your account. On an Organization account, they are people
  limited to your organization, who cannot see billing, branding or API keys.

| Role | Who | What they can do |
|------|-----|------------------|
| **Owner** | The person who registered the account | Everything. Only the owner invites and removes people on your team, changes OpenAVC support, the billing frequency and how the account pays, and closes the account. |
| **Admin** | Your team | Every organization and space, and the **Branding**, **API Keys** and **Billing** pages. Connects and removes systems, approves the cost of a paid space, and manages organizations and their people. |
| **View only** | Your team | Sees what an admin sees and changes nothing. Cannot open a system's panel or Programmer. |
| **Admin** | An organization's people | Sees the organization's spaces, health and alerts, acknowledges and resolves alerts, and invites and removes its people. On an AV Integrator account, [requests a new space](cloud-billing.md#when-a-customer-asks-for-a-space). Uses the tools [its permissions](#what-a-clients-people-can-do) turn on. |
| **Viewer** | An organization's people | Sees the organization's spaces, health and alerts, and changes nothing. Can open a system's panel when [**Panel UI (Remote)**](#what-a-clients-people-can-do) is on, and ask for support. |

[Remote Access](cloud-remote-access.md#who-can-open-which) has who can open a system's panel or
Programmer. [Dashboard and Monitoring](cloud-monitoring.md#what-a-client-organizations-users-see)
has what a client's people see on their pages.

### Invite someone to your team

1. Open **Users** and click **Invite User**. Only the owner can.
2. Enter their **Email**.
3. Under **Access**, choose **Everything on this account**, or **One client organization only**
   (**One organization only** on an Organization account) and the **Organization**.
4. Choose the **Role**: **Admin** or **View only** for your team, **Viewer** or **Admin** for one
   organization. The sentence under the form describes what that role can see and do.
5. Click **Send Invite**.

**Users** lists your team first, then the people at each client.

### Invite people at a client

Open the organization and its **Users** tab. Enter the address under **Invite someone at**, choose
**Viewer** or **Admin**, and click **Send invite**. An owner or admin on your account can do this
for any organization, and an organization's admin for their own, from their **Users** page.

![A client organization's Users tab with the invite form, the sentence for the Viewer role and two people listed](images/cloud-organization-users.png)

### The invitation

The invitation is an email with the subject "You've been invited to" and the organization's
name, or your account's name for someone joining your team. An invitation to a client's people
is sent with your [branding](cloud-overview.md#account-types) when you have set it up. Its link
opens a page where they choose a password of at least 12 characters and click **Accept and sign
in**. If [two-step verification](#require-two-step-verification) is required, they set it up
there.

- The link works for 14 days. Until it is accepted, the person's row shows "invited, waiting for
  them to set a password". **Send again** sends a new link, and the old one stops working.
- An email address can have one sign-in on OpenAVC Cloud. An address already in use is refused
  with "Email already registered".

### Remove someone

Click **Remove** on their row. They lose access straight away, including any session they have
open. After 30 days their sign-in and email address are erased. What they did on the account
stays, under "Removed user". The account owner cannot be removed.

A person's role cannot be changed once they are invited. To give someone another role, remove
them; their address can be invited again once its sign-in is erased.

## What a client's people can do

Open **Organizations**, then **Permissions** for that organization. An owner or admin on your
account changes these; a view-only person sees them locked. They apply only to the
organization's people, not to your team. Only **Panel UI (Remote)** is on for a new organization.

The organization's admins get every tool that is on. Its viewers get **Remote Panel** and no other.

| Switch | When it is on, the organization's people get, on a system's page |
|--------|------------------------------------------------------------------|
| **Panel UI (Remote)** | **Remote Panel** |
| **Programming UI** | **Remote Programming** (with **Panel UI (Remote)** on too), and **Back up now** and the downloads under **Project Backups** |
| **Device Diagnostics** | **Network Diagnostics** |
| **System Settings** | **Rename** |
| **Show OpenAVC support coverage** | whether the space has OpenAVC support. Your prices stay private. |
| **Password-Free Programming** | **Remote Programming** without the system's own password, once they turn it on too ([Remote Access](cloud-remote-access.md#password-free-programming)) |
| **Update Systems** | **System Update** |
| **Restore Projects** | sending a stored project back to the system under **Project Backups**, and **Advanced**. [Templates](cloud-templates.md) are deployed by your account's owners and admins. |
| **Send Commands** | **Restart the system**, and the commands on the **Devices** card |

**Require Two-Step Verification** is a requirement rather than a tool: the organization's people
sign in with a code from their phone as well as their password.

Alerts, monitoring and system status are always available to an organization's people. A tool
that is off does not appear on their pages. At the bottom of a system's page they see that you
choose which tools appear, and to ask you for one that is not there. Turning **Panel UI (Remote)**
or **Programming UI** off closes the sessions of that kind its people have open.

On an Organization account, the page covers the people limited to your organization, and has no
**Show OpenAVC support coverage** or **Password-Free Programming** row.

## Require two-step verification

For your own team, an owner or admin turns on **Require two-step verification** in
**My Account**. For a client's people, turn on **Require Two-Step Verification** on that
organization's **Permissions** page. Anyone who has not set it up is walked through it the next
time they sign in, and someone accepting an invitation sets it up before they reach the portal.

## Transfer a client to an account of its own

On an AV Integrator account, an owner or admin can hand a client an OpenAVC Cloud account of
their own: open the organization and click **Transfer to customer**. The client needs an
organization admin first, whose email address does not already have an OpenAVC Cloud account;
the longest-standing admin is asked to accept. They [review and accept their own Cloud cost and
payment](cloud-billing.md#accept-a-transfer-from-your-integrator) before anything moves. Until then you remain responsible, and their spaces, history and
people stay with you. Their spaces stay paired and keep their history. You can cancel a transfer
that has not been accepted.

Until it completes, the button shows **Waiting for customer acceptance**, then **Transfer in
progress**. Click it to see where it is.

## Remove an organization

Click **Remove** on its row. An organization that still has paired spaces or people who can sign
in cannot be removed. The message gives how many of each: unpair the spaces on **Systems**, and
remove the people on its **Users** tab.

A removed organization leaves your Organizations list, every picker and every count. Its spaces'
reports, activity and backups are deleted a year after each was unpaired, and the organization
itself a year after it was removed. To use it again, create it again.

## More about the cloud

- [Getting Started with OpenAVC Cloud](cloud-getting-started.md): from a new account to a
  connected system
- [Dashboard and Monitoring](cloud-monitoring.md): the Dashboard, the Systems list and a system's
  page
- [Remote Access](cloud-remote-access.md): opening a system's panel or Programmer from the portal
- [Billing](cloud-billing.md): what Cloud costs, approving a paid space, support, payment and
  invoices
- [Alerts and Notifications](cloud-alerts.md): the alerts the cloud raises, your own rules, and who
  is emailed
