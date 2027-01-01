"""One bounded SDK session for the independent pages of one room overview."""
import asyncio
import logging
from secrets import token_hex
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import BoundedSemaphore, Lock
from time import monotonic

import httpx
from anyio.from_thread import start_blocking_portal
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.services import better_hotel_mcp as bridge

log = logging.getLogger("kajovo.api")
BUDGET = 25
MAX_AGE = 45


@dataclass
class Window:
    portal: object
    session: ClientSession
    deadline: float
    version: int
    pages: int = 0
    live: Future | None = None
    source: str = "live"
    stay_board: bool = False
    ticket: str | None = None
    continuation: str | None = None
    strategies: list[str] = field(default_factory=list)
    failures: list[list[dict]] = field(default_factory=list)

    def remaining(self):
        left = self.deadline - monotonic()
        if left <= 0:
            raise TimeoutError
        return left

    async def initialize(self):
        async with asyncio.timeout(self.remaining()):
            await self.session.initialize()
            # ClientSession otherwise rediscovers the same schema for every concurrent first page.
            catalog = await self.session.list_tools()
            self.stay_board = any(
                tool.name == bridge.READ and 'stay_board' in tool.inputSchema.get(
                    'properties', {}).get('dataset', {}).get('enum', [])
                for tool in catalog.tools
            )

    async def page(self, args):
        self.pages += 1
        async with asyncio.timeout(self.remaining()):
            return await self.session.call_tool(bridge.READ, args)


active: ContextVar[Window | None] = ContextVar("hotel_read_window", default=None)


@contextmanager
def overview_session(*, component="housekeeping", budget=BUDGET, token=None, started=None):
    """Never share a bearer, task group or transport across two overview requests."""
    start = monotonic() if started is None else started
    stack = ExitStack()
    window = None
    outcome = "error"
    authorized = connected = None
    try:
        try:
            token = token or bridge._token()
            version = bridge.token_version(token)
            authorized = monotonic()
            portal = stack.enter_context(start_blocking_portal(name="hotel-overview"))

            def enter(cm):
                return stack.enter_context(portal.wrap_async_context_manager(cm))

            http = enter(httpx.AsyncClient(headers={"Authorization": "Bearer " + token},
                                           timeout=httpx.Timeout(budget, connect=5), trust_env=False,
                                           verify=bridge.hotel_library.tls_context()))
            read, write, _ = enter(streamable_http_client(bridge.ENDPOINT, http_client=http))
            window = Window(portal, enter(ClientSession(read, write)), start + budget, version)
            portal.call(window.initialize)
            connected = monotonic()
        except Exception as error:
            log.warning("hotel.overview.connect", extra={"context": {"code": bridge.failure_kind(error)}})
            raise bridge.BridgeError("Spojení s KájovoBetterHotelMCP selhalo.") from None
        marker = active.set(window)
        try:
            yield window
            outcome = "ok"
        finally:
            active.reset(marker)
    finally:
        try:
            stack.close()
        except Exception as error:
            log.warning("hotel.overview.close", extra={"context": {"code": bridge.failure_kind(error)}})
        log.info("hotel.overview.read", extra={"context": {
            "component": component, "code": outcome,
            "elapsed_ms": round((monotonic() - start) * 1000),
            "authorization_ms": round((authorized - start) * 1000) if authorized else None,
            "session_ms": round((connected - authorized) * 1000) if connected and authorized else None,
            "pages": window.pages if window else 0, "inputs": window.source if window else "none",
            "strategies": window.strategies if window else [],
            "attempts": [item for failure in window.failures for item in failure] if window else [],
        }})


class DayInputs:
    """A single property's stays and blocks. Never room states, access or DB decorations."""

    def __init__(self):
        self.lock = Lock()
        self.pending = {}
        self.preparing = set()
        self.last = None
        self.completion = None

    def read(self, window, day, loader, *, fresh, max_age=None):
        window.remaining()
        key = (window.version, day)
        ttl = MAX_AGE if max_age is None else min(max_age, MAX_AGE)
        start = monotonic()
        with self.lock:
            flight = self.pending.get(key)
            cached = self.last
            # A delayed second half of a progressive refresh may arrive after
            # the first session closed. Only its own complete stay inputs qualify.
            # Consume once, for the same day and credential generation. No room
            # states or local requirements are retained here.
            resumed = bool(fresh and flight is None and cached and cached[0] == key
                           and self.completion and start < self.completion[1]
                           and start - cached[1] < ttl
                           and self.completion[0] == getattr(window, "continuation", None))
            if resumed:
                self.completion = None
            reuse = resumed or (not fresh and (flight is None or key in self.preparing) and cached
                     and cached[0] == key and start - cached[1] < ttl)
            if not reuse and flight is None:
                self.pending[key] = owner = Future()
                if max_age is not None:
                    self.preparing.add(key)
        if reuse:
            window.source = "continued" if resumed else "recent"
            return deepcopy(cached[2])
        if flight is not None:
            window.source = "joined"
            return deepcopy(flight.result(timeout=window.remaining()))
        try:
            stamp = datetime.now(timezone.utc)
            value = (stamp, *loader())
            window.remaining()
            with self.lock:
                if self.last is None or start >= self.last[1]:
                    self.last = (key, start, deepcopy(value))
                    ticket = getattr(window, "ticket", None)
                    self.completion = (ticket, monotonic() + 5) if fresh and ticket else None
            owner.set_result(value)
            return value
        except BaseException as error:
            with self.lock:
                if self.last and self.last[0] == key:
                    self.last = None
                    self.completion = None
            owner.set_exception(error)
            raise
        finally:
            with self.lock:
                del self.pending[key]
                self.preparing.discard(key)


day_inputs = DayInputs()
# Keep the latest other date separate. It must not evict today's snapshot.
calendar_inputs = DayInputs()


@dataclass
class StatusPreview:
    rows: list[dict]
    ticket: str


@dataclass
class Flight:
    ticket: str = field(default_factory=lambda: token_hex(16))
    complete: Future = field(default_factory=Future)
    live: Future = field(default_factory=Future)


# No queue of abandoned HTTP requests. Overflow stays synchronous.
_builders = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hotel-board")
_capacity = BoundedSemaphore(4)


class LiveBoards:
    """One in-flight fetch per query and Library version. Never retain completed states."""

    def __init__(self):
        self.lock = Lock()
        self.pending = {}
        self.generation = 0

    def invalidate(self):
        with self.lock:
            self.generation += 1

    def read(self, key, load, *, progressive=False, continuation=None):
        started = monotonic()
        try:
            token = bridge._token()
            version = bridge.token_version(token)
        except Exception as error:
            log.warning("hotel.overview.authorize", extra={"context": {"code": bridge.failure_kind(error)}})
            raise bridge.BridgeError("Spojení s KájovoBetterHotelMCP selhalo.") from None
        with self.lock:
            generation = self.generation
            group = (generation, key, version)
            flight = self.pending.get(group)
            if continuation and (flight is None or flight.ticket != continuation):
                # Never let a new explicit refresh join a completed continuation.
                group = (*group, continuation)
                flight = self.pending.get(group)
            owner = flight is None
            if owner:
                self.pending[group] = flight = Flight()

        def run():
            try:
                with overview_session(token=token, started=started) as window:
                    window.live = flight.live
                    window.ticket = flight.ticket if progressive else None
                    window.continuation = continuation
                    value = load(window)
                    window.remaining()
                bridge.token_version(token)
            except BaseException as error:
                with self.lock:
                    self.pending.pop(group, None)
                flight.complete.set_exception(error)
            else:
                with self.lock:
                    self.pending.pop(group, None)
                flight.complete.set_result(value)

        if owner:
            if progressive and _capacity.acquire(blocking=False):
                try:
                    task = _builders.submit(run)
                except RuntimeError:
                    _capacity.release()
                    run()
                else:
                    task.add_done_callback(lambda _: _capacity.release())
            else:
                run()

        def remaining():
            return max(0, BUDGET - (monotonic() - started))

        if progressive:
            wait([flight.complete, flight.live], timeout=remaining(), return_when=FIRST_COMPLETED)
            # If everything is ready, avoid a second request for the same screen.
            if flight.live.done() and not flight.complete.done():
                wait([flight.complete], timeout=min(.04, remaining()))
        if progressive and flight.live.done() and not flight.complete.done():
            data = StatusPreview(flight.live.result(), flight.ticket)
            log.info("hotel.overview.preview", extra={"context": {
                "elapsed_ms": round((monotonic() - started) * 1000),
            }})
        else:
            data = flight.complete.result(timeout=remaining())
        if not owner:
            log.info("hotel.overview.join", extra={"context": {
                "elapsed_ms": round((monotonic() - started) * 1000),
            }})
        bridge.token_version(token)
        # Recheck after the copy. A PATCH could have overtaken either caller.
        result = deepcopy(data)
        with self.lock:
            if generation != self.generation:
                raise bridge.BridgeError("Stav pokoje se mezitím změnil. Obnovte přehled.")
        if monotonic() - started >= BUDGET:
            raise TimeoutError
        return result


live_boards = LiveBoards()
