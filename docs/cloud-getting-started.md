# Getting Started with OpenAVC Cloud

OpenAVC Cloud connects to OpenAVC systems running on your own hardware, for remote monitoring,
alerts, remote access, project backups and the AI Assistant. A system does everything in its
space without it. This page goes from a new account to a system connected to it.

Before you start, you need an OpenAVC system that is installed and running, and the username and
password for its Programmer. [Getting Started](getting-started.md) covers installing one.

## 1. Create your account

Go to [cloud.openavc.com](https://cloud.openavc.com) and click **Register**.

![The Create Account form with Organization chosen as the account type](images/cloud-create-account.png)

1. Choose the **Account Type**:
   - **Organization (manage own systems)**, for a school, business, house of worship or anyone
     managing their own spaces. The **Organization Name** you enter becomes your organization.
   - **AV Integrator (manage client systems)**, for a company managing systems for its clients.
     The **Company Name** you enter becomes your first organization. Each client gets an
     organization of its own, and you manage its Cloud billing.
2. Enter your email and a password of at least 12 characters, and click **Create Account**.

Your first Cloud space is free. The cost of each one after it is shown before it connects
([pricing](https://openavc.com/pricing), [Billing](cloud-billing.md)).

## 2. Verify your email

An email with the subject **[OpenAVC Cloud] Verify your email address** is sent to you. Click
the link in it. In the browser you signed up in, the link opens your dashboard; in any other,
click **Sign In** and sign in with your new email and password. The portal cannot be used until
the email is verified. If the email does not arrive, check your spam folder,
or click **Resend Verification Email** on the **Check your email** page.

## 3. Generate a pairing token

A pairing token connects one OpenAVC system to your account. Generating one takes an account
owner or admin.

1. Open **Systems**. On a new account, the **Add System** card is on that page.
2. Check the organization. On a new account it is already filled in: the one made from the
   name you entered at signup. An integrator adds each client under **Organizations** > **New
   Organization** ([Organizations and Teams](cloud-organizations.md)), then chooses it under
   **Organization**. A space connected under the wrong
   organization can be moved later with **Move** on its page.
3. Click **Add System**. (An account with no organization is asked to type one first, and the
   button reads **Create and add system**.)
4. Click **Copy** beside the token.

![The Add System card with No Cloud charge and the new pairing token](images/cloud-add-system-token.png)

The token for your first space expires 24 hours after it is made. Each token pairs one system,
once.

For each space after the first, click **Add System** at the top of **Systems**. The added
monthly cost is shown under **Review Cloud cost before pairing**, and **Approve cost and get
pairing code** makes the token. If the account has no payment method yet, a Stripe page opens to
save one first ([Approve the cost of a new space](cloud-billing.md#approve-the-cost-of-a-new-space)). A token that is never used is not charged. A token for a paid space expires sooner, at
the time shown above it, so create it when you are ready to paste it in.

## 4. Pair the system in the Programmer

1. Open the system's Programmer, such as `http://192.168.1.100:8080/programmer`, and sign in with
   the Programmer's own username and password. Your cloud account does not sign in here.
2. Click the cloud icon in the left menu to open **Cloud Connection**.
3. Paste the token into **Pairing Token**. Leave **Cloud API URL** as `https://cloud.openavc.com`.
4. Click **Pair**.

![The Programmer's Cloud Connection page with a pairing token pasted in](images/cloud-programmer-pair.png)

**Status** is **Connecting…** at first and changes to **Connected** within a few seconds. (Version
0.42.1 and earlier show **Disconnected** until the system connects.) Under **Next step: get a trusted
certificate**, **Open Security settings** goes to the optional
[trusted HTTPS certificate](it-network-guide.md#trusted-certificates-cloud-issued-optional).

## 5. Check the system in the portal

The system is listed on **Systems** with a green dot, **online**, and the OpenAVC version it
runs. It is named after the project open in the Programmer when it paired. To give it another
name, open it and click **Rename**. Renaming the project afterwards does not change the name in
the portal. [Dashboard and Monitoring](cloud-monitoring.md) covers what the portal has about it.

![The Systems page listing Main Hall, online, on OpenAVC 0.42.0](images/cloud-system-online.png)

## If it does not connect

- **cloud.openavc.com refused the pairing: Token expired**: generate a new token in step 3.
- **cloud.openavc.com refused the pairing: Invalid or already used pairing token**: check that
  the whole token was pasted. A token that already paired a system cannot pair another; generate
  a new one.
- **Status is Disconnected**: the system needs to reach `cloud.openavc.com` on port 443. The
  [Network & Security Cut Sheet](it-network-guide.md#cloud-platform-optional) lists what to
  allow through a firewall or proxy.

[Cloud Troubleshooting](cloud-troubleshooting.md) has every pairing message and connection state.

To disconnect a system, click **Unpair** on its **Cloud Connection** page. It leaves the list on
**Systems** and is counted under **unpaired**. To connect it again, generate a new token and
choose it under **Space** in the **Add System** card. Its uptime, alerts and reports are kept.

If you set up computers by copying a disk or a virtual machine, copy first and then pair each
computer with its own token. A copy of a paired computer uses the same pairing, and the two take
turns being connected.

## More about the cloud

- [Dashboard and Monitoring](cloud-monitoring.md): what the portal has about each system
- [Remote Access](cloud-remote-access.md): opening a system's panel or Programmer from the portal
- [Alerts and Notifications](cloud-alerts.md): the alerts the cloud raises, your own rules, and who
  is emailed
- [Receiving Cloud Alert Webhooks](cloud-alert-webhooks.md): sending alerts to a ticketing
  system or chat channel
- [Billing](cloud-billing.md): what Cloud costs, approving a paid space, support, payment and
  invoices
- [Project Backups](cloud-backups.md): the copies of each project, restoring one, and setting up a
  replacement system
- [Cloud Troubleshooting](cloud-troubleshooting.md): a system that will not connect or pair, and
  looking into a problem at a site from the portal
- [AI Assistant](cloud-ai-assistant.md): building and troubleshooting a space from a description, and
  undoing what it changed
- [Templates](cloud-templates.md): deploying one project to many systems, updating them, and undoing a
  deploy
- [Cloud Updates](cloud-updates.md): updating one system or many, trying an update on a few first, and
  updating overnight
- [Cloud Security and Data Handling](cloud-security-and-data.md): what is stored and for how long
- [AI Assistant: What Is Sent and Kept](ai-assistant-data.md)
