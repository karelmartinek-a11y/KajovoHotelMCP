"""HTTPX sync transport for the test suite. Exercise real ASGI and lifespan events."""
from contextlib import ExitStack

import httpx
from anyio.from_thread import start_blocking_portal
from asgi_lifespan import LifespanManager


class ApplicationTransport(httpx.BaseTransport):
    def __init__(self, app):
        self.app = app
        self.portal = None
        self.stack = ExitStack()

    async def scoped_app(self, scope, receive, send):
        # ASGI servers shallow-copy lifespan state for each request. Request-local
        # identity and grants must never become part of the next request.
        if scope["type"] != "lifespan":
            scope["state"] = scope.get("state", {}).copy()
        await self.app(scope, receive, send)

    def __enter__(self):
        with ExitStack() as stack:
            portal = stack.enter_context(start_blocking_portal())
            lifespan = portal.call(LifespanManager, self.scoped_app)
            stack.enter_context(portal.wrap_async_context_manager(lifespan))
            self.stack = stack.pop_all()
            self.portal = portal
            self.running = lifespan.app
        return self

    @staticmethod
    async def dispatch(app, request, body):
        async with httpx.ASGITransport(app=app, client=("testclient", 50000)) as transport:
            outbound = httpx.Request(request.method, request.url, headers=request.headers,
                                     content=body, extensions=request.extensions)
            response = await transport.handle_async_request(outbound)
            try:
                # Preserve raw encoding. The receiving Client decodes the body exactly once.
                raw = b"".join([part async for part in response.aiter_raw()])
                return httpx.Response(response.status_code, headers=response.headers,
                                      stream=httpx.ByteStream(raw), extensions=response.extensions)
            finally:
                await response.aclose()

    def handle_request(self, request):
        body = request.read()
        if self.portal is not None:
            return self.portal.call(self.dispatch, self.running, request, body)
        # One-shot requests outside a context do not own application startup.
        with start_blocking_portal() as portal:
            return portal.call(self.dispatch, self.app, request, body)

    def close(self):
        self.stack.close()
        self.portal = None


def asgi_client(app, *, follow_redirects=True):
    return httpx.Client(transport=ApplicationTransport(app), base_url="http://testserver",
                        headers={"user-agent": "testclient"}, follow_redirects=follow_redirects)
