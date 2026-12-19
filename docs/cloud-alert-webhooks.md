# Receiving Cloud Alert Webhooks

OpenAVC Cloud can send each alert to a web address you choose, as a JSON `POST`, so it reaches a
ticketing system, a chat channel or a monitoring board. This page is for whoever writes the
program at that address: what arrives, how to check it came from OpenAVC Cloud, and what to
answer.

## Set up the route

An account owner or admin sets up the route in the portal:

1. Open **Notifications** and click **Add Route**.
2. Set **Channel** to **Webhook** and enter the **Webhook URL**.
3. Enter a **Signing secret**: any string. Put the same string in your receiver. Without one,
   the requests are not signed, and a request from anyone else looks the same as one from
   OpenAVC Cloud.
4. Choose the **Minimum Severity**, the **Organization Scope** and any **Quiet Hours**, then
   click **Create Route**.
5. Click **Send test** on the new route. The result is shown under the route.

Which alerts a route sends, and the other kinds of route, are on
[Alerts and Notifications](cloud-alerts.md#who-is-notified).

The URL must be reachable from the internet. One that resolves to a private, loopback or
link-local address, such as `192.168.1.20` or `localhost`, is refused. Redirects are not
followed, so your receiver must answer at that URL itself: a redirect, such as `http://` to
`https://`, counts as a failed delivery. Use `https://`, so the alert cannot be read on the way.

## What arrives

Each alert is one `POST` with these headers:

| Header | Value |
|---|---|
| `Content-Type` | `application/json` |
| `User-Agent` | `OpenAVC-Cloud-Webhook/1` |
| `X-OpenAVC-Event` | `alert.fired`, or `alert.test` from **Send test** |
| `X-OpenAVC-Delivery` | A unique ID for this delivery. A retry of the delivery has the same ID. |
| `X-OpenAVC-Timestamp` | When the delivery was signed, in Unix seconds |
| `X-OpenAVC-Signature` | `sha256=` and the signature in hex. Only sent when the route has a signing secret. |

And this body:

```json
{
  "event": "alert.fired",
  "test": false,
  "sent_at": "2026-12-16T15:46:02.418305+00:00",
  "alert": {
    "id": "6f1c2a9e-3b4d-4e8f-9a1b-2c3d4e5f6a7b",
    "severity": "warning",
    "category": "system",
    "status": "active",
    "message": "CPU usage is 97%",
    "device_id": null,
    "fired_at": "2026-12-16T15:46:00+00:00",
    "raised_while_offline": false,
    "detail": {"key": "system.cpu_percent", "value": 97, "threshold": 95}
  },
  "system": {
    "id": "0b7d3e2a-5c6f-4a1b-8d9e-1f2a3b4c5d6e",
    "name": "Main Auditorium"
  },
  "organization": {
    "id": "9a8b7c6d-5e4f-4a3b-9c2d-1e0f9a8b7c6d",
    "name": "Riverside Church"
  }
}
```

| Field | Meaning |
|---|---|
| `event` | `alert.fired`, or `alert.test` from **Send test** |
| `test` | `true` from **Send test** |
| `sent_at` | When this delivery was sent, in UTC |
| `alert.id` | The alert's ID in OpenAVC Cloud. An alert sent to two webhook routes has the same ID in both. |
| `alert.severity` | `info`, `warning`, `error` or `critical` |
| `alert.category` | `device`, `system`, `service`, or `help` when someone in the space asked for help |
| `alert.status` | `active`, or `acknowledged` if someone acknowledged it in the portal before it was sent |
| `alert.message` | The alert as the system wrote it |
| `alert.device_id` | The ID of the device in the project, or `null` when the alert is not about one device |
| `alert.fired_at` | When the system raised the alert, in UTC |
| `alert.raised_while_offline` | `true` when the space was offline at the time. The alert was sent once the space was back online, so `fired_at` can be well before `sent_at`. |
| `alert.detail` | What the alert rule saw. Its keys depend on the rule. `null` when there is none, or when the body would be over 64 KB. |
| `system.id`, `system.name` | The space the alert came from, by its ID and the name shown in the portal |
| `organization.id`, `organization.name` | The organization the space belongs to |

The `system` and `organization` values can be `null`, for example in a test from a route that
covers every organization.

## Check the signature

The signature is an HMAC-SHA256, with the signing secret as the key, of the
`X-OpenAVC-Timestamp` value, a period, and the request body. Check it against the body exactly
as it arrived, before parsing the JSON: the same JSON written out again does not match. In
Python:

```python
import hashlib
import hmac
import time

SIGNING_SECRET = b"the signing secret entered on the route"

def is_from_openavc(headers, body: bytes) -> bool:
    timestamp = headers.get("X-OpenAVC-Timestamp", "")
    signature = headers.get("X-OpenAVC-Signature", "")
    if not timestamp.isdecimal() or abs(time.time() - int(timestamp)) > 300:
        return False
    signed = timestamp.encode() + b"." + body
    expected = "sha256=" + hmac.new(SIGNING_SECRET, signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature.encode(), expected.encode())
```

`headers` is the request's headers (`request.headers` in Flask or FastAPI) and `body` is the
raw request body. Answer `401` when it returns `False`. The five-minute limit on the timestamp
stops a copied request from being sent to you again later; keep the server's clock set
automatically.

## Answer, and what happens on a failure

Answer with any `2xx` within 10 seconds. If your receiver does slow work, such as opening a
ticket in another system, answer first and do the work afterwards.

- **Tried again:** no connection, no answer within 10 seconds, `429`, or any `5xx`. The second
  try is 1 second after the first, and the third 3 seconds after that. All the tries for one
  delivery end within 20 seconds.
- **Not tried again:** any other answer, such as `400`, `401`, `404` or a redirect.

A retry is the same request: the same `X-OpenAVC-Delivery`, timestamp and signature. If you count
or store alerts, skip a delivery ID you have already received.

When the last try fails, that alert is not sent to the route again. **Not delivering** and the
reason are shown on the route on the **Notifications** page, and the alert is still on the
**Alerts** list.

## What is not sent

- **A change to an alert after it is raised.** Nothing is sent when an alert clears, or when
  someone acknowledges or resolves it.
- **Alerts below the route's Minimum Severity, or during its Quiet Hours.** With **Critical
  alerts and help requests still come through** ticked, those two are sent during quiet hours.
- **Alerts from a space whose alerts are paused.** Help requests are sent anyway.
- **Alerts from one rule in one space after the tenth in five minutes.** They are on the
  **Alerts** list.
- **Deliveries to one URL after the 240th in an hour.** **Not delivering** and the reason are
  shown on the route.

## Send test

**Send test** on a route sends a sample alert to the URL, with `"event": "alert.test"`,
`"test": true`, severity `warning` and the message *Test alert, sent because somebody pressed
Test on this route*. It is signed like a real alert. Its `alert.id` is not an alert in the
portal.
