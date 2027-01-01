import json
import logging
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from tests.asgi_client import asgi_client

from app import observability
from app.gateway_diagnostics import describe, gateway_error
from app.services import better_hotel_mcp as bridge
from app.services.housekeeping import BetterHotelHousekeepingError


def test_repeated_gateway_failures_keep_two_provider_attempts(monkeypatch):
    from app.main import app as production
    assert production.exception_handlers[502] is gateway_error
    app = FastAPI()
    app.add_middleware(observability.RequestContextMiddleware)
    app.add_exception_handler(502, gateway_error)
    monkeypatch.setattr(observability, 'parse_identity', lambda r: (None, None, None))
    monkeypatch.setattr(bridge, '_token', lambda: 'fixture')
    ids = iter([f"{n:032x}" for n in range(4)])

    async def fail(name, arguments, token):
        raise bridge.ReadInterrupted("private-cause", code="internal_operation_error", trace=next(ids))

    monkeypatch.setattr(bridge, '_call', fail)

    @app.get('/api/v1/housekeeping/{room}')
    def load(room: str):
        try:
            bridge.request('/room-status', query={'cursor': 'private-cursor'})
        except bridge.BridgeError as e:
            try:
                raise BetterHotelHousekeepingError('private-wrapper') from e
            except BetterHotelHousekeepingError as exc:
                raise HTTPException(502, "private-detail") from exc

    from io import StringIO
    out = StringIO()
    handler = logging.StreamHandler(out)
    handler.addFilter(observability.RepeatedErrorFilter())
    handler.setFormatter(observability.JsonFormatter())
    observability.logger.addHandler(handler)
    try:
        with asgi_client(app) as client:
            for n in (1, 2):
                response = client.get('/api/v1/housekeeping/private-room?param=private-query',
                                      headers={'X-Request-ID': str(n)*32})
                assert response.status_code == 502 and response.headers["x-request-id"] == str(n)*32
                assert response.json() == {"detail": "private-detail"}
    finally:
        observability.logger.removeHandler(handler)
    assert 'private-' not in out.getvalue()
    records = [json.loads(line) for line in out.getvalue().splitlines()]
    assert len(records) == 2
    for i, record in enumerate(records):
        assert record["request_id"] == str(i+1)*32
        assert record["route"] == "/api/v1/housekeeping/{room}"
        assert record["release"] and record["code"] == 'http_502'
        assert [x['trace_id'] for x in record['attempts']] == [f"{n:032x}" for n in (i*2, i*2+1)]
        assert all(x['dataset']=='statuses' and x['page']=='next' for x in record['attempts'])
        assert any('ReadInterrupted@services/better_hotel_mcp.py:' in s for s in record["failure_chain"])


def test_sdk_error_metadata_and_trace_allowlist(monkeypatch):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def streams(*args, **kwargs):
        yield (None, None, None)
    data = {"status": "failed", "error": {"code": "internal_operation_error", "effect_state": "not_observed",
                                          "trace_id": "a"*32, "message": "private-data"}}
    class Session:
        async def initialize(self):
            pass

        async def call_tool(self, name, args):
            return SimpleNamespace(isError=True, structuredContent=data)

    @asynccontextmanager
    async def session(*args):
        yield Session()
    monkeypatch.setattr(bridge, 'ClientSession', session)
    monkeypatch.setattr(bridge, 'streamable_http_client', streams)
    monkeypatch.setattr(bridge, '_token', lambda: 'fixture')
    with pytest.raises(bridge.ReadInterrupted) as result:
        bridge.request('/room-status')
    assert result.value.attempts[1]['trace_id'] == 'a'*32
    data['error'].update(code='private-code', trace_id='private-identifier')
    with pytest.raises(bridge.BridgeError) as result:
        bridge.request('/room-status')
    assert len(result.value.attempts) == 1
    assert result.value.attempts[0]['trace_id'] == 'unknown'
    assert 'private' not in json.dumps(describe(result.value))


def test_grant_failure_distinct_from_provider_error(monkeypatch):
    def unavailable():
        raise bridge.hotel_library.LibraryUnavailable("private-config")
    monkeypatch.setattr(bridge, '_token', unavailable)
    with pytest.raises(bridge.BridgeError) as result:
        bridge.request('/room-status')
    detail = describe(result.value)
    assert detail["attempts"][0]["stage"] == "credentials"
    assert 'LibraryUnavailable' in str(detail) and "private-config" not in str(detail)
    group = ExceptionGroup('private-exception', [httpx.ReadTimeout("private-server")])
    assert describe(group)["failure_chain"] == ["ExceptionGroup", "ReadTimeout"]


def test_gateway_log_fields():
    folder = Path(__file__).resolve().parents[3]
    text = (folder/'infra/reverse-proxy/production-host.conf').read_text()
    fmt = text.split("log_format hotel_safe escape=json '")[1].split("';")[0]
    for field in ('$request_id', '$time_iso8601', '$connection', '$upstream_status', '$upstream_header_time'):
        assert field in fmt
    for field in ('$args', '$request_uri', '$uri', '$http_', '$remote_addr'):
        assert field not in fmt
    assert 'if=$hotel_gateway_failure;' in text
    assert 'if=$hotel_mcp_access;' in text.split('location ~ ^/(mcp|')[1].split('}')[0]
    assert 'default $hotel_gateway_failure;' in text and '/mcp 1;' in text
    assert '$request_completion' in fmt and '$gzip_ratio' in fmt
