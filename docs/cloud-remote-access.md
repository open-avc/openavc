# Remote Access

From a system's page in the OpenAVC Cloud portal, you can open the system's touch panel or its
Programmer in your browser, from anywhere. No port is opened on the site's firewall: the system
connects out to the cloud for each session. This page covers opening a session, who can open
each kind, password-free programming, and when a session ends.

## Open a session

1. In the portal, open **Systems** and click the system. It must be online.
2. Under **Remote Access**, click **Remote Panel** or **Remote Programming**. The button shows
   **Opening...** while the system opens the session, for up to 25 seconds.
3. When the session is **Ready**, click **Open Panel** or **Open Programmer**. It opens in a new
   browser tab.

![The Remote Access card with a panel session and a Programmer session both ready, and the two sessions listed under Recent sessions](images/cloud-remote-access.png)

Each open session has a row:

| Row | Meaning |
|-----|---------|
| **Connecting...** (amber dot) | The system is opening the session. |
| **Ready** (green dot) | Click its link to open it. |
| **No answer** (red dot) | The system has not answered in 30 seconds. Click **Close** and try again. |

A panel session and a Programmer session can be open at the same time. While a session of one
kind is open, its button is replaced by the session's row. Everyone who can open that kind of session on the
system sees the open session listed, with a link of their own, so a colleague can join it
instead of opening another. **Close** ends the session for everyone in it.

When the system is offline, the card shows "No sessions open. The system must be online to open
one." and no buttons.

## Remote Panel

**Remote Panel** opens the system's touch panel as it appears on a panel in the space. It needs
no approval under Panel access. A panel session can do whatever a panel in the space can
do, and nothing more: it cannot open the Programmer or change the project.

## Remote Programming

**Remote Programming** opens the system's Programmer. Sign in with the username and password set
up for the system, unless [password-free programming](#password-free-programming) is on. The
Programmer then works as it does on site, except that one upload through a session can be at
most 12 MB. Upload a larger file from a computer on the system's own network.

## Who can open which

| Who | Remote Panel | Remote Programming |
|-----|--------------|--------------------|
| An owner or admin on your account | Yes | Yes |
| A viewer on your account | No | No |
| A client organization's admin | With **Panel UI (Remote)** | With **Panel UI (Remote)** and **Programming UI** |
| A client organization's viewer | With **Panel UI (Remote)** | No |

On an AV Integrator account, you choose what each client organization's people can open on
its permissions page: **Organizations**, then **Permissions** for that client. **Panel UI
(Remote)** is on and **Programming UI** is off for a new client. A person sees only the buttons
they can use.

Owners and admins on your account can close any session. A client organization's admin can
close any session on that organization's systems, yours included. A client organization's
viewer can close only a panel session they opened.

## Recent sessions

**Recent sessions** has the last 20 sessions on the system, newest first: when each started,
which kind, how long it lasted, how much data it moved, and who opened it. Sessions are kept for
a year.

- A session that skipped the system's password is marked **No system password**.
- A session OpenAVC support opened is listed as **OpenAVC support**.
- On a client organization's portal, sessions your people opened are listed under your
  company's name.

## Password-free programming

With password-free programming on, people signed in to the portal open a system's Programmer
without typing the system's own password. It is off until it is turned on.

![The Password-free programming switch on the Remote Access page, turned on](images/cloud-password-free.png)

**On an Organization account,** an owner or admin turns it on under **Remote Access** in the
portal's menu.

**On an AV Integrator account,** it takes two switches, one on each side:

1. You offer it to a client: **Organizations**, then **Permissions** for that client, then
   **Password-Free Programming**.
2. The client's admin turns it on for their organization, under **Remote Access** in their
   portal.

With both on, everyone who can open Remote Programming on that organization's systems goes
straight in, your people and the client's. Until both are on, that client's **Permissions**
page in your portal shows "This organization has not turned it on", or their **Remote Access**
page shows "Your provider has not made it available yet".

Changing the system's network settings still needs the system's own password in a
password-free session.

Turning either switch off closes every password-free session open on that organization's
systems at once. Anyone in one sees "This remote session has ended", and the session is listed
as "Ended when password-free programming was switched off." Sessions opened with the system's
password stay open.

## When a session ends

A session ends when:

- someone clicks **Close** on it in the portal
- nobody has used it for an hour
- it has been open for eight hours
- the person who opened it loses access to it, or password-free programming is turned off
  while it is open without a password
- the system disconnects from the cloud or is unpaired

The tab then shows "This remote session has ended. Open it again from the portal."

On a system running OpenAVC 0.42.0 or later, only touching, clicking, typing or scrolling in
the session counts as using it. On an earlier release, a tab left open counts too, so the
session stays open until its eight hours are up.

## When a session will not open

| What you see | What to do |
|--------------|------------|
| No **Remote Panel** or **Remote Programming** button | The system is offline, or you cannot open that kind of session ([Who can open which](#who-can-open-which)). |
| "The system is not connected right now." | Wait until the system is online. |
| "The system did not answer in time." or "The system could not connect back to the cloud in time." | Try again in a minute. If it keeps happening, check the site's internet connection. |
| "The system could not find the cloud's address." | Check the DNS settings on the system's network, then try again. |
| "The system's connection back to the cloud was refused." | Try again. If it keeps happening, check whether a firewall or proxy on the system's network blocks it. |
| "The system could not make a secure connection back to the cloud." | Check that the system's date and time are correct, and that nothing on its network inspects secure connections. |
| "The system did not open the session." | Try again. |
| "Too many remote sessions open at once (50). Close one and try again." | Your account has 50 sessions open. Close ones nobody is using. |
| "You do not have remote access to this system." | Your access has changed. Ask an owner or admin on your account, or your integrator. |

After an open that failed, the card shows when and why under the buttons, such as "The last
Programmer session did not open (10:42 AM): the system did not answer in time.", until a session
of that system opens.

## OpenAVC support sessions

Nobody at OpenAVC can open a session to your systems unless you let them. On a support request
that OpenAVC is helping with, an owner or admin on your account clicks **Let OpenAVC in** on the
**OpenAVC access** card, for one system, for 1 hour, 4 hours or 1 day. A support session needs
no system password. It is listed on the system's **Remote Access** card with no link, and under
**Recent sessions** as **OpenAVC support**. Ending the access closes the session.
[Data Flows and Trust Boundaries](security-diagrams.md#diagram-3-remote-access-and-support-sessions)
covers what a support session can reach.

## More about the cloud

- [Getting Started with OpenAVC Cloud](cloud-getting-started.md): connecting a system.
- [Dashboard and Monitoring](cloud-monitoring.md): a system's page and its other cards.
- [Network & Security Cut Sheet](it-network-guide.md#remote-access-tunnels): what a session
  connects to, for the site's IT team.
