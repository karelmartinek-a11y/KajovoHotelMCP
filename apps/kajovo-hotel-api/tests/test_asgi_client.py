import gzip
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response

from tests.asgi_client import asgi_client


def test_lifespan_without_identity_leak_and_single_decompression():
    events = []

    @asynccontextmanager
    async def lifespan(app):
        events.append("start")
        yield {"label": "ok"}
        events.append("stop")

    app = FastAPI(lifespan=lifespan)

    @app.get("/")
    async def entry(request: Request):
        assert request.state.label == "ok" and not hasattr(request.state, "owner")
        request.state.owner = True
        return Response(gzip.compress(b"real"), headers={"Content-Encoding": "gzip"})

    with asgi_client(app) as client:
        for _ in range(2):
            assert client.get("/").content == b"real"
            assert events == ["start"]
    assert events == ["start", "stop"]
