# Security Policy

How to report a vulnerability in OpenAVC, and how OpenAVC LLC handles the report.

## Scope

In scope:

- The OpenAVC platform in this repository: the server, the Programmer, the panel,
  and the installers, images and update files published with each release.
- The OpenAVC Panel apps for Android and iOS.
- OpenAVC Cloud at `cloud.openavc.com`, and the connection a paired system makes to it.
- The community [driver](https://github.com/open-avc/openavc-drivers/security/policy)
  and [plugin](https://github.com/open-avc/openavc-plugins/security/policy) libraries,
  which take reports in their own repositories.

Out of scope:

- A vulnerability in AV equipment itself, such as a projector's firmware. Report it to
  the manufacturer.
- The limits listed under
  [Limits to plan around](https://docs.openavc.com/security-overview/#limits-to-plan-around),
  such as an approved panel sending any device command, or a plugin running with the
  server's rights. A way around one of those limits is in scope.
- A finding that starts from the admin password, the API key or the inter-system key,
  unless it reaches beyond what that key already allows, such as root on a Linux host.
- Flooding OpenAVC Cloud with traffic, social engineering, and physical attacks.

## Reporting a vulnerability

Do not open a public issue. Use GitHub's private vulnerability reporting: open the
**Security** tab of this repository and click **Report a vulnerability**. The report is
visible only to the maintainers. Report problems in OpenAVC Cloud and the panel apps
here too.

Include what you found, how to reproduce it, the version, and how the system is
installed (operating system and install method).

## Testing

- Test on an OpenAVC system you installed yourself, never on one in someone else's space.
- In OpenAVC Cloud, use an account you created. Do not open or change another account's
  data. If you reach any, stop, keep none of it, and say so in your report.
- Send `cloud.openavc.com` only the traffic that showing the problem needs. No automated
  scanning or load testing.

## After you report

| Step | Target |
|---|---|
| We confirm we received the report | 3 business days |
| We confirm whether it is a vulnerability, and its severity | 10 business days |
| A critical vulnerability is fixed or mitigated | 30 days from that confirmation |
| A high vulnerability is fixed or mitigated | 90 days from that confirmation |
| A medium or low vulnerability is fixed | In a regular release |

You hear from us when the fix is released, and we agree with you when the details are
published. We credit you in the advisory unless you ask us not to.

## Severity

Severity is the CVSS v4.0 base score: critical 9.0 to 10.0, high 7.0 to 8.9, medium 4.0
to 6.9, low 0.1 to 3.9. Where the way OpenAVC is deployed changes the risk, the rating
is adjusted and the reason is given in the advisory. A finding reachable only from the AV
network the system sits on is one example.

## Supported versions

| Product | Security fixes go into |
|---|---|
| OpenAVC | The next release. Older releases do not receive separate patches; update to the release with the fix. |
| OpenAVC pre-releases (the Beta update channel) | The next pre-release or release |
| OpenAVC Panel apps | The next version in the App Store, Google Play and the [panel app releases](https://github.com/open-avc/openavc-panel-app/releases) |
| OpenAVC Cloud | The service itself. There is nothing to install. |

How a release reaches a system: [System Updates](https://docs.openavc.com/updates/).

## How a fix is announced

For a vulnerability rated high or critical in software we release (OpenAVC, the panel
apps, a driver or a plugin):

- A GitHub security advisory is published on the affected repository when the fix is
  released, with a CVE requested through GitHub.
- The fixing release's notes list it as a security fix and link the advisory.

A medium or low fix is listed in the release notes. By default every OpenAVC system checks
for new releases once a day and shows an available update in the Programmer, and a system
paired with OpenAVC Cloud can be updated from the portal.

A vulnerability in OpenAVC Cloud is fixed on the service, with nothing to install. If it
exposed an account's data, that is a security incident (below).

Published advisories: [Security advisories](https://github.com/open-avc/openavc/security/advisories).

## Security incidents

Any of these is a security incident, whether it came from a vulnerability, a stolen
password or key, a mistake by OpenAVC staff, or a breach at one of OpenAVC Cloud's
[service providers](https://docs.openavc.com/cloud-security-and-data/#service-providers):

- Someone without the account's permission reads, changes or deletes an account's data in
  OpenAVC Cloud, or uses OpenAVC Cloud to reach one of the account's systems.
- A secret OpenAVC Cloud keeps for an account is exposed, such as a paired system's key or
  a webhook signing secret.
- A key that signs OpenAVC software, or the account that publishes it, is in someone else's
  hands, so a file OpenAVC LLC did not publish could be offered to systems as an update.

We act on an incident we have confirmed, and on one our records cannot rule out. The 72
hours below start when we confirm it or find that our records cannot rule it out.

| Incident | Who is told, and when |
|---|---|
| An account's data or systems | The account's owners, by email within 72 hours: what was exposed, over what period, what we have done, and what they should do |
| A signing key or the publishing account | A security advisory on this repository within 72 hours, listing the releases and files not to trust and what to do, and an email to the owners of every OpenAVC Cloud account |

Not covered here: an outage in which no data was exposed, and a problem on a system you run
yourself. If OpenAVC software caused that problem, report it as a vulnerability.

## Safe harbor

If you make a good-faith effort to follow this policy, we treat your research as
authorized, we will not take legal action against you over it, and if anyone else does,
we will say that you had our permission.
