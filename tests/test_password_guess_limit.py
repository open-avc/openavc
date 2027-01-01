"""One address gets the strict rate of wrong passwords, whatever door it uses.

Run on the real app, from an address on the network. A door here is any HTTP
route that checks the Programmer's password or the API key: the limit belongs
to the check (api/auth.py), so a path the rate limiter passes over is held to
it too, and guesses sent together are counted as they are checked.
"""

import asyncio
import base64
import socket

import httpx
import pytest

from openavc import config
from openavc.api import auth, simulator_proxy
from openavc.main import app
from openavc.middleware import rate_limit

LIMIT = 10
PASSWORD = "the-right-password"
KEY = "the-right-key"

DOORS = [
    ("GET", "/api/project"),
    ("POST", "/api/auth/session"),
    ("GET", "/simulator/api/devices"),
    ("GET", "/api/status"),
]


@pytest.fixture(autouse=True)
def _limited(monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(config, "RATE_LIMIT_STRICT_PER_MINUTE", LIMIT)
    monkeypatch.setattr(auth, "_get_username", lambda: "")
    monkeypatch.setattr(auth, "_get_password", lambda: PASSWORD)
    monkeypatch.setattr(auth, "_get_api_key", lambda: KEY)
    rate_limit._ip_buckets.clear()
    rate_limit._warn_dedup.clear()
    yield
    rate_limit._ip_buckets.clear()
    rate_limit._warn_dedup.clear()


@pytest.fixture(autouse=True)
def _no_simulator(monkeypatch):
    """The simulator's address is one where nothing answers, even on a computer running one."""
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        monkeypatch.setattr(simulator_proxy, "active_simulator_ui_port", lambda: held.getsockname()[1])
        yield


@pytest.fixture
def checked(monkeypatch):
    """Every password and key that was compared with the real one."""
    seen = []
    for name in ("verify_password", "verify_api_key"):
        real = getattr(auth, name)

        def counting(provided, stored, real=real):
            seen.append(provided)
            return real(provided, stored)

        monkeypatch.setattr(auth, name, counting)
    return seen


def _basic(password: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()}


def _send(requests, *, together: bool, address: str = "10.9.9.9") -> list[httpx.Response]:
    async def run():
        transport = httpx.ASGITransport(app=app, client=(address, 5000))
        async with httpx.AsyncClient(transport=transport, base_url="http://10.0.0.2:8080") as client:
            calls = [client.request(method, path, headers=headers) for method, path, headers in requests]
            if together:
                return await asyncio.gather(*calls)
            return [await call for call in calls]

    return asyncio.run(run())


def _guesses(method: str, path: str, count: int):
    return [(method, path, _basic(f"wrong-{i}")) for i in range(count)]


@pytest.mark.parametrize("together", [False, True], ids=["one by one", "together"])
@pytest.mark.parametrize("method,path", DOORS)
def test_only_the_strict_rate_of_wrong_passwords_is_checked(checked, method, path, together):
    _send(_guesses(method, path, 40), together=together)
    assert len(checked) == LIMIT


def test_wrong_keys_sent_together_are_held_to_the_same_rate(checked):
    keys = [("GET", "/simulator/api/devices", {"X-API-Key": f"wrong-{i}"}) for i in range(40)]
    _send(keys, together=True)
    assert len(checked) == LIMIT


def test_a_guesser_moving_between_doors_has_one_budget(checked):
    guesses = [(m, p, _basic(f"wrong-{i}")) for i in range(10) for m, p in DOORS]
    _send(guesses, together=True)
    assert len(checked) == LIMIT


@pytest.mark.parametrize("method,path", DOORS[:3])
def test_a_guess_past_the_limit_is_told_to_wait(method, path):
    last = _send(_guesses(method, path, LIMIT + 1), together=False)[-1]
    assert last.status_code == 429
    assert int(last.headers["Retry-After"]) >= 1
    assert "Too many" in last.json()["detail"]


def test_another_address_still_signs_in():
    _send(_guesses("POST", "/api/auth/session", 40), together=True)
    answer = _send([("POST", "/api/auth/session", _basic(PASSWORD))], together=False, address="10.9.9.10")
    assert answer[0].status_code == 200


def test_a_signed_in_programmer_is_not_a_guess(checked):
    token = _send([("POST", "/api/auth/session", _basic(PASSWORD))], together=False)[0].json()["token"]
    checked.clear()
    bearer = {"Authorization": f"Bearer {token}"}
    answers = _send([("GET", "/simulator/api/devices", bearer)] * 40, together=True)
    assert checked == []
    # Let in: the simulator is not running, which is its own answer.
    assert {a.status_code for a in answers} == {503}


def test_the_machines_own_screen_is_not_metered(checked):
    answers = _send(_guesses("GET", "/simulator/api/devices", 40), together=True, address="127.0.0.1")
    assert len(checked) == 40
    assert {a.status_code for a in answers} == {401}
