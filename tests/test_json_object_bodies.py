"""A route that takes its body as a JSON object reads it through
``api.errors.json_object``: a body that is not JSON, or JSON of another kind,
is the caller's mistake and is answered with the route's own sentence, never
a server error. Read bare, ``request.json()`` turned a body a client got
wrong (quotes lost on the way through a shell) into a 500."""

from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from openavc.api.errors import json_object


def _client() -> TestClient:
    app = FastAPI()

    @app.post("/plain")
    async def plain(request: Request) -> dict:
        return {"got": await json_object(request, "Send a JSON object.")}

    @app.post("/strict")
    async def strict(request: Request) -> dict:
        return {"got": await json_object(request, "Overrides must be a JSON object", 422)}

    return TestClient(app)


@pytest.mark.parametrize("body", [b"{level: 3}", b"", b"\xff\xfe", b"[1, 2]", b'"text"', b"null", b"7"])
def test_a_body_that_is_not_a_json_object_gets_the_routes_own_sentence(body):
    response = _client().post("/plain", content=body, headers={"Content-Type": "application/json"})

    assert response.status_code == 400
    assert response.json() == {"detail": "Send a JSON object."}


def test_a_route_may_answer_with_another_status():
    response = _client().post("/strict", content=b"{level: 3}", headers={"Content-Type": "application/json"})

    assert response.status_code == 422
    assert response.json() == {"detail": "Overrides must be a JSON object"}


def test_a_json_object_comes_through_as_it_was_sent():
    response = _client().post("/plain", json={"level": 3, "mode": {"on": True}})

    assert response.status_code == 200
    assert response.json() == {"got": {"level": 3, "mode": {"on": True}}}
