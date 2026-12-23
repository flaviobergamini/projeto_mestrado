import json

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from api.middleware.utc_timestamps import UtcTimestampsMiddleware, mark_utc


def _client():
    app = FastAPI()
    app.add_middleware(UtcTimestampsMiddleware)

    @app.get("/j")
    def j():
        return {"created_at": "2026-12-23T12:59:00.5", "list": ["2026-12-23T12:59:00"],
                "aware": "2026-12-23T12:59:00+00:00", "day": "2026-12-23",
                "text": 'disse "2026-12-23T12:59:00", ok'}

    @app.get("/t")
    def t():
        return PlainTextResponse('{"a":"2026-12-23T12:59:00"}')

    return TestClient(app)


def test_marks_only_naive_datetime_values():
    r = _client().get("/j")
    data = r.json()
    assert data["created_at"] == "2026-12-23T12:59:00.5Z"
    assert data["list"] == ["2026-12-23T12:59:00Z"]
    assert data["aware"] == "2026-12-23T12:59:00+00:00"
    assert data["day"] == "2026-12-23"
    assert data["text"] == 'disse "2026-12-23T12:59:00", ok'
    assert int(r.headers["content-length"]) == len(r.content)


def test_non_json_response_is_untouched():
    assert _client().get("/t").text == '{"a":"2026-12-23T12:59:00"}'


def test_object_keys_are_not_changed():
    body = json.dumps({"2026-12-23T12:59:00": 1}).encode()
    assert mark_utc(body) == body
