# OpenAVC Cloud Overview

OpenAVC Cloud is an optional service at [cloud.openavc.com](https://cloud.openavc.com). An
OpenAVC system connected to it can be checked on, reached and backed up from a browser anywhere.
The system still runs its space on its own hardware: devices, touch panels, macros, schedules and
scripts work the same without the cloud, and continue if the internet connection drops.

## What it adds

- **Monitoring.** Every connected system is listed on **Systems**, online or offline, with the
  OpenAVC version it runs. A system's page has its devices and whether each is connected, its
  CPU, memory and disk use with their history, and its uptime
  ([Dashboard and Monitoring](cloud-monitoring.md)).
- **Alerts.** Built-in alerts cover a system that stops reaching the cloud (**System offline**),
  devices going offline, and high CPU, memory or disk use. You can add your own rules on any
  device state or variable, such as a projector's lamp hours.
  Alerts are listed in the portal and sent by email or to a webhook
  ([Alerts and Notifications](cloud-alerts.md)).
- **Remote access.** Open a system's touch panel with **Remote Panel**, or its Programmer with
  **Remote Programming**, from its page in the portal. No port is opened on the site's firewall:
  the system connects out to the cloud ([Remote Access](cloud-remote-access.md)).
- **Project backups.** A copy of each connected system's project is stored every day it has
  changed, and when you click **Back up now**. A copy can be downloaded or sent back to the
  system ([Project Backups](cloud-backups.md)).
- **System updates.** **Update Systems** updates one system or many: every outdated system, one
  organization, one building or a list you pick, now or at a scheduled time
  ([Cloud Updates](cloud-updates.md)).
- **Templates.** Save a finished space as a template and deploy it to other systems, each with its
  own addresses and name. Add a new version and update every system that runs it
  ([Templates](cloud-templates.md)).
- **AI Assistant.** In the Programmer of a connected system, ask the assistant to configure
  devices, build touch panel pages or write scripts, or to look into a problem using the project
  and its logs. [AI Assistant](cloud-ai-assistant.md) covers what to ask and how to undo a change.
- **Reports.** Usage and service reports for each space over a period, including a printable
  service report to send a client.

## Account types

You choose one when you sign up:

- **Organization**, for a school, business, house of worship or anyone managing their own
  spaces.
- **AV Integrator**, for a company managing systems for its clients. Each client gets an
  organization of its own ([Organizations and Teams](cloud-organizations.md)). A client's staff
  can be invited to a portal that shows only their organization, and **Branding** puts your logo
  and colour on their sign-in page, portal, invitations and service reports.

## What a system needs

- OpenAVC installed and running, and the username and password for its Programmer.
- Outbound access to `cloud.openavc.com` on port 443. The
  [Network & Security Cut Sheet](it-network-guide.md#cloud-platform-optional) lists what to allow
  through a firewall or proxy.

## What it costs

Your first Cloud space is free. Each space after it has a monthly cost, shown before it connects
([pricing](https://openavc.com/pricing), [Billing](cloud-billing.md)). A free account includes an allowance of AI Assistant
use, and adding a paid space lifts it ([How AI Usage Works](how-ai-usage-works.md)).

## Next steps

- [Getting Started with OpenAVC Cloud](cloud-getting-started.md): from a new account to a
  connected system
- [Dashboard and Monitoring](cloud-monitoring.md): what the portal has about each system
- [Remote Access](cloud-remote-access.md): opening a system's panel or Programmer from the portal
- [Organizations and Teams](cloud-organizations.md): clients, buildings, inviting people and roles
- [Alerts and Notifications](cloud-alerts.md): the alerts the cloud raises, your own rules, and who
  is emailed
- [Billing](cloud-billing.md): what Cloud costs, approving a paid space, support, payment and
  invoices
- [Project Backups](cloud-backups.md): the copies of each project, restoring one, and setting up a
  replacement system
- [AI Assistant](cloud-ai-assistant.md): building and troubleshooting a space from a description, and
  undoing what it changed
- [Templates](cloud-templates.md): deploying one project to many systems, updating them, and undoing a
  deploy
- [Cloud Updates](cloud-updates.md): updating one system or many, trying an update on a few first, and
  updating overnight
- [Cloud Troubleshooting](cloud-troubleshooting.md): a system that will not connect or pair, and
  looking into a problem at a site from the portal
- [Cloud Security and Data Handling](cloud-security-and-data.md): what is stored and for how long
