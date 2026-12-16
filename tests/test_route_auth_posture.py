"""The app's route table, pinned where getting it wrong is silent.

Two properties, both about the whole mounted app rather than any one module:

1. **Exactly these routes are reachable without programmer auth.** Which
   router a route is registered on decides whether the world can call it, and
   nothing else in the app makes that visible — a route moved to the wrong
   router keeps working, keeps its tests green, and is simply public. That is
   the failure mode a route-module split (or a copy-pasted decorator) creates,
   so the open set is a checked-in list rather than an emergent property.

2. **No (path, method) pair is registered twice.** Duplicate registration
   makes the winner depend on include order, which is invisible at the call
   site — the first-registered handler answers and the second is dead code
   that still reads live.

Neither test says a route is *right*, only that changing its exposure has to
be deliberate. `tests/test_rate_limit_tiers.py` pins the rate-limit tiers over
the same table; this pins the auth posture underneath them.
"""

import pytest

from openavc.api.auth import require_programmer_auth
from openavc.api.host_policy import reachable_routes
from openavc.main import app

# Every (method, path) callable without a programmer credential.
#
# Adding a line here means "the world may call this". Most entries earn it:
# liveness/readiness probes, the pre-login auth handshake, the panel's own
# read paths, the CA cert (already public in every TLS handshake), the
# device push callbacks (source-IP gated instead), and the on-device setup
# and network screens (loopback-or-auth, so a fresh appliance can be
# configured from its own display before a credential exists).
#
# The idle-dim policy is open on the same loopback-or-auth terms and for the
# same reason: the caller is the thing drawing the panel on this very box (the
# appliance shell), which holds no credential of its own. It is read-only and
# says nothing a person standing at the panel cannot already see.
#
# A project's `ui/` tree (custom controls) is open for the same reason a
# plugin's panel/ directory is: it is what an iframe's src fetches, and a wall
# panel holds no credential. Read-only, traversal-proof, and unknown types are
# served as octet-stream. Writing into that tree is not open -- it requires a
# claimed credential, like the script editor.
#
# The panel lock check is open because a panel holds no credential — it is the
# same client the definition is pushed to. It takes a PIN and answers yes or no,
# which is strictly less than the old arrangement, where the PIN itself was in
# the definition every panel received. Strict rate-limit tier, so guessing a
# six-digit code is not free.
#
# The panel's check-in and its on-panel approval are open because they are
# the doors a device that holds no credential yet knocks on: the check-in
# answers whether this device may connect (and gives a new one its code), and
# the claim takes the admin password once, as Basic auth, to approve the
# device it is typed on. What either hands out is decided by
# openavc/api/panel_access.py; the claim sits on the strict rate tier.
#
# The transfer is open for the same reason: a tablet arriving at the cloud
# certificate's name holds no cookie there yet. It sets one only for a
# one-time code minted from a cookie that was already approved, at that name,
# over HTTPS; anything else is a redirect to the panel.
#
# The simulator SHELL is open for the same reason `/programmer` is: it is
# static markup, and requiring a credential for the document itself means the
# browser meets a 401 on a top-level navigation and answers with its own
# sign-in dialog before our app can run. Its control API -- everything under
# /simulator/api/ -- is authenticated, and the simulator process it proxies is
# bound to loopback. GET and HEAD only (HEAD is filtered out below, like
# every other route's); nothing here changes state.
#
# Start again is open because it is pressed on the page a failed start shows,
# the room's panel included, where nobody is signed in: the same reach as the
# power switch. It answers only a failed start (a server that is starting,
# running or stopping refuses it), only from OpenAVC's own page (a header a
# page on another site cannot send), and sits on the strict rate tier.
EXPECTED_OPEN = {
    ("DELETE", "/api/auth/session"),
    ("GET", "/"),
    ("GET", "/api/auth/required"),
    ("GET", "/api/certificate"),
    ("GET", "/api/cloud/status"),
    ("GET", "/api/health"),
    ("GET", "/api/panel/access"),
    ("GET", "/api/panel/access/transfer"),
    ("GET", "/api/plugins/extensions"),
    ("GET", "/api/plugins/{plugin_id}/ext-token"),
    ("GET", "/api/plugins/{plugin_id}/files/{file_path:path}"),
    ("GET", "/api/plugins/{plugin_id}/panel/{file_path:path}"),
    ("GET", "/api/projects/{project_id}/assets/{filename:path}"),
    ("GET", "/api/projects/{project_id}/ui/{file_path:path}"),
    ("GET", "/api/setup/status"),
    ("GET", "/api/startup-status"),
    ("GET", "/api/status"),
    ("GET", "/api/system/display-idle"),
    ("GET", "/api/system/network"),
    ("GET", "/api/themes/{theme_id}"),
    ("GET", "/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/openapi.json"),
    ("GET", "/pair"),
    ("GET", "/redoc"),
    ("GET", "/setup"),
    ("GET", "/simulator"),
    ("GET", "/simulator/{path:path}"),
    ("NOTIFY", "/api/push/{device_id}"),
    ("NOTIFY", "/api/push/{device_id}/{label}"),
    ("POST", "/api/auth/session"),
    ("POST", "/api/auth/setup"),
    ("POST", "/api/panel/access/claim"),
    ("POST", "/api/panel/unlock"),
    ("POST", "/api/push/{device_id}"),
    ("POST", "/api/push/{device_id}/{label}"),
    ("POST", "/api/start-again"),
    ("POST", "/api/system/network/hostname"),
    ("POST", "/api/system/network/ipv4"),
    ("POST", "/api/system/network/wifi/connect"),
    ("POST", "/api/system/network/wifi/radio"),
    ("POST", "/api/system/network/wifi/scan"),
}


def _http_routes():
    """(method, path, requires_programmer_auth) for every mounted HTTP route."""
    out = []
    for _route, view in reachable_routes(app.routes):
        path = getattr(view, "path", None)
        methods = getattr(view, "methods", None)
        if not path or not methods:
            continue
        dependant = getattr(view, "dependant", None)
        calls = {d.call for d in getattr(dependant, "dependencies", [])} if dependant else set()
        calls |= {getattr(d, "dependency", None) for d in getattr(view, "dependencies", []) or []}
        for method in methods - {"HEAD", "OPTIONS"}:
            out.append((method, path, require_programmer_auth in calls))
    return out


def test_only_the_listed_routes_are_unauthenticated():
    actual = {(m, p) for m, p, needs_auth in _http_routes() if not needs_auth}

    newly_open = sorted(actual - EXPECTED_OPEN)
    no_longer_open = sorted(EXPECTED_OPEN - actual)

    message = []
    if newly_open:
        message += [
            f"These routes are now callable with NO credential: {newly_open}",
            "  -> If that is intended, add them to EXPECTED_OPEN with a reason.",
            "  -> If not, they belong on the protected router, not open_router.",
        ]
    if no_longer_open:
        message += [
            f"These routes are no longer open: {no_longer_open}",
            "  -> Fine if the route was removed, renamed, or deliberately "
            "protected; drop the line. If it was accidental, a panel or probe "
            "that used to work now gets a 401.",
        ]
    assert not message, "\n".join(message)


def test_no_route_is_registered_twice():
    """A duplicate (path, method) means include order picks the winner."""
    seen = {}
    dupes = []
    for method, path, _needs_auth in _http_routes():
        if (path, method) in seen:
            dupes.append(f"{method} {path}")
        seen[(path, method)] = True
    assert not dupes, (
        "These (method, path) pairs are registered more than once, so which "
        f"handler answers depends on router include order: {sorted(dupes)}"
    )


@pytest.mark.parametrize("method,path", [
    ("PATCH", "/api/system/config"),
    ("POST", "/api/cloud/pair"),
    ("POST", "/api/system/ssh"),
    ("POST", "/api/system/tls/upload-cert"),
])
def test_representative_admin_routes_stay_protected(method, path):
    """Spot-check the shape the big list is protecting, in a form that names
    the stakes: writing system config, cloud pairing, host SSH and installing
    a certificate are where 'accidentally open' is worst.

    Matched on (method, path), not path alone — a path can carry an open read
    and a protected write, and checking the path would call that protected.
    """
    protected = {(m, p) for m, p, needs_auth in _http_routes() if needs_auth}
    assert (method, path) in protected, (
        f"{method} {path} lost its programmer-auth requirement"
    )


# A device audit sends traffic to an address the programmer picks and pauses
# project devices: the privilege of adding a device, never open.
AUDIT_ROUTES = {
    ("GET", "/api/audit/conflicts"),
    ("GET", "/api/audit/devices/{device_id}"),
    ("POST", "/api/audit/sessions"),
    ("GET", "/api/audit/sessions/current"),
    ("DELETE", "/api/audit/sessions/{session_id}"),
    ("POST", "/api/audit/sessions/{session_id}/network-check"),
    ("PATCH", "/api/audit/sessions/{session_id}/tester"),
    ("POST", "/api/audit/sessions/{session_id}/driver"),
    ("POST", "/api/audit/sessions/{session_id}/next-driver"),
    ("GET", "/api/audit/sessions/{session_id}/saved-settings"),
    ("POST", "/api/audit/sessions/{session_id}/connection"),
    ("POST", "/api/audit/sessions/{session_id}/connect"),
    ("POST", "/api/audit/sessions/{session_id}/listen/extend"),
    ("POST", "/api/audit/sessions/{session_id}/front-panel"),
    ("POST", "/api/audit/sessions/{session_id}/command-files"),
    ("POST", "/api/audit/sessions/{session_id}/commands/{name}"),
    ("GET", "/api/audit/sessions/{session_id}/commands/{number}/file"),
    ("POST", "/api/audit/sessions/{session_id}/queries"),
    ("POST", "/api/audit/sessions/{session_id}/auto"),
    ("POST", "/api/audit/sessions/{session_id}/auto/stop"),
    ("POST", "/api/audit/sessions/{session_id}/watch/extend"),
    ("POST", "/api/audit/sessions/{session_id}/watch/stop"),
    ("POST", "/api/audit/sessions/{session_id}/answers"),
    ("POST", "/api/audit/sessions/{session_id}/settings/{key}"),
    ("POST", "/api/audit/sessions/{session_id}/settings/{key}/restore"),
    ("POST", "/api/audit/sessions/{session_id}/power-cycle"),
    ("POST", "/api/audit/sessions/{session_id}/cable-pull"),
    ("POST", "/api/audit/sessions/{session_id}/outage/mark"),
    ("POST", "/api/audit/sessions/{session_id}/outage/stop"),
    ("GET", "/api/audit/sessions/{session_id}/children/{child_type}"),
    ("GET", "/api/audit/sessions/{session_id}/report"),
    ("GET", "/api/audit/reports"),
    ("GET", "/api/audit/reports/{name}"),
    ("DELETE", "/api/audit/reports/{name}"),
    ("POST", "/api/audit/sessions/{session_id}/report/send"),
    ("POST", "/api/audit/reports/{name}/send"),
}


def test_every_device_audit_route_needs_a_programmer_credential():
    routes = {(m, p): needs_auth for m, p, needs_auth in _http_routes()
              if p.startswith("/api/audit")}
    assert set(routes) == AUDIT_ROUTES
    open_ones = sorted(route for route, needs_auth in routes.items() if not needs_auth)
    assert not open_ones, f"Device audit routes open without a credential: {open_ones}"


# A problem report holds a device's settings, address and traffic, and Send
# delivers it off the system: a programmer's act, never an open door.
PROBLEM_REPORT_ROUTES = {
    ("GET", "/api/devices/{device_id}/problem-report"),
    ("POST", "/api/devices/{device_id}/problem-report"),
    ("GET", "/api/problem-reports/{name}"),
    ("POST", "/api/problem-reports/{name}/send"),
}


def test_every_problem_report_route_needs_a_programmer_credential():
    routes = {(m, p): needs_auth for m, p, needs_auth in _http_routes()
              if "problem-report" in p}
    assert set(routes) == PROBLEM_REPORT_ROUTES
    open_ones = sorted(route for route, needs_auth in routes.items() if not needs_auth)
    assert not open_ones, f"Problem report routes open without a credential: {open_ones}"
