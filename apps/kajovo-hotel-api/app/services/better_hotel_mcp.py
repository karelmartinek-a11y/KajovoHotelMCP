"""Private, resource-bound KájovoBetterHotelMCP client for synchronous Hotel jobs."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
import uuid
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.security import hotel_library

ORIGIN = "https://kajovobetterhotel.hcasc.cz"
ENDPOINT = ORIGIN + "/mcp"
READ = "hotel_operations_page"
WRITE = "hotel_room_status_update"
CREDENTIALS = Path("/run/kajovo-hotel-betterhotel.json")
_lock = threading.Lock()
_cached = ("", 0.0, 0)


class BridgeError(RuntimeError):
    def __init__(self, message="", *, code="bridge_error", trace=None):
        super().__init__(message)
        self.code = code
        self.trace = trace
        self.attempts = []


class ReadInterrupted(BridgeError):
    pass


def _connection(config=None):
    if config is None:
        config = (hotel_library.resolve("betterhotel")[1] if hotel_library.production()
                  else json.loads(CREDENTIALS.read_bytes()))
    if (config["endpoint"] != ENDPOINT or config["resource"] != ENDPOINT
            or config["token_endpoint"] != ORIGIN + "/oauth/token"
            or config["principal"] != "kajovo-hotel-operations"
            or set(config["allowed_tools"]) != {READ, WRITE}):
        raise BridgeError("Neplatné připojení ke KájovoBetterHotelMCP.")
    return config


def configured() -> bool:
    try:
        _connection()
        return True
    except (OSError, KeyError, ValueError, TypeError, BridgeError):
        return False


_resolving: Future | None = None
_resolve_lock = threading.Lock()


def _token():
    """Share only a currently running lookup. The next batch checks Library again."""
    global _resolving
    with _resolve_lock:
        flight = _resolving
        if flight is None:
            _resolving = Future()
    if flight is not None:
        return flight.result(timeout=25)
    try:
        token = _load_token()
        _resolving.set_result(token)
        return token
    except BaseException as exc:
        _resolving.set_exception(exc)
        raise
    finally:
        with _resolve_lock:
            _resolving = None


def _load_token():
    global _cached
    if hotel_library.production():
        generation, resolved = hotel_library.resolve("betterhotel")
    else:
        generation, resolved = CREDENTIALS.stat().st_mtime_ns, None
    with _lock:
        if _cached[1] > time.monotonic() and generation == _cached[2]:
            return _cached[0]
        config = _connection(resolved)
        response = httpx.post(
            ORIGIN + "/oauth/token", auth=(config["client_id"], config["client_secret"]),
            data={"grant_type": "client_credentials", "scope": config["scope"], "resource": ENDPOINT},
            timeout=15, trust_env=False,
        )
        response.raise_for_status()
        result = response.json()
        _cached = result["access_token"], time.monotonic() + int(result["expires_in"]) - 60, generation
        return _cached[0]


def token_version(token):
    with _lock:
        if token != _cached[0] or _cached[1] <= time.monotonic():
            raise BridgeError("Platnost připojení vypršela.")
        return _cached[2]


def failure_kind(error):
    if isinstance(error, BaseExceptionGroup):
        kinds = {failure_kind(e) for e in error.exceptions}
        return next(iter(kinds)) if len(kinds) == 1 else "multiple"
    if isinstance(error, httpx.HTTPStatusError):
        return "http_" + str(error.response.status_code)
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return "timeout"
    if isinstance(error, httpx.TransportError):
        return "transport"
    if isinstance(error, hotel_library.LibraryUnavailable):
        return "library"
    return "sdk"


async def _call(name: str, arguments: dict, token: str):
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + token},
                                 timeout=httpx.Timeout(115, connect=10), trust_env=False) as client:
        async with streamable_http_client(ENDPOINT, http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments)
    return _validated(name, result)


def _validated(name, result):
    if result.isError or not isinstance(result.structuredContent, dict):
        data = result.structuredContent if isinstance(result.structuredContent, dict) else {}
        error = data.get("error") or {}
        code = error.get("code") if isinstance(error, dict) else None
        if not isinstance(code, str) or code not in {"internal_operation_error", "provider_http_error", "CREDENTIAL_INVALID",
                        "access_denied", "audit_unavailable"}:
            code = "other"
        trace = str(error.get("trace_id", "")) if isinstance(error, dict) else ""
        if not re.fullmatch(r"[a-f0-9]{32}", trace):
            trace = "unknown"
        logging.getLogger(__name__).warning("BetterHotel tool=%s code=%s trace=%s", name, code, trace)
        if (name == READ and code == "internal_operation_error" and data.get("status") == "failed"
                and error.get("effect_state") == "not_observed"):
            raise ReadInterrupted("Čtení Better Hotelu bylo přerušeno.", code=code, trace=trace)
        raise BridgeError("KájovoBetterHotelMCP operaci nepotvrdil.", code=code, trace=trace)
    response = result.structuredContent
    if response.get("verification", {}).get("tool") != name:
        raise BridgeError("Neplatná odpověď KájovoBetterHotelMCP.", code="verification_mismatch")
    if name == READ and (not isinstance(response.get("data"), list)
                         or not isinstance(response.get("meta"), dict)):
        raise BridgeError("Neúplná stránka KájovoBetterHotelMCP.", code="incomplete_page")
    return response


async def _retry_page(args: dict, token: str, remaining: float):
    async with asyncio.timeout(min(45, remaining)):
        return await _call(READ, args, token)


def _transient_read(error: BaseException) -> bool:
    # AnyIO groups transport failures when an SDK stream exits. Never infer a
    # retry from an arbitrary exception in a provider rejection's cause chain.
    if isinstance(error, BaseExceptionGroup):
        return all(_transient_read(child) for child in error.exceptions)
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        return status in {408, 500, 502, 503, 504} and "retry-after" not in error.response.headers
    return isinstance(error, (ReadInterrupted, httpx.TransportError, TimeoutError))


def request(path: str, *, method="GET", query=None, body=None) -> dict[str, Any]:
    query = query or {}
    args = {}
    if method == "PATCH" and path.startswith("/room-current-status/"):
        name = WRITE
        args = {"request_id": str(uuid.uuid4()), "room_id": path.removeprefix("/room-current-status/"),
                "status_id": body["room_status_id"]}
        if body.get("note"):
            args["note"] = body["note"]
    elif method == "GET":
        name = READ
        if path == "/stay-board":
            args = {"dataset": "stay_board", "start": query["day"], "end": query["day"]}
        elif path == "/reservation":
            mode = query.get("filter[mode]")
            args = {"dataset": {None: "breakfast", "block": "blocks", "hotel": "stays"}[mode],
                    "start": query["filter[from]"], "end": query["filter[to]"]}
            if mode == "hotel":
                args.update(state=query["filter[state]"], range_type=query["filter[range_type]"])
        else:
            args["dataset"] = {"/room-current-status": "rooms", "/room-status": "statuses",
                               "/res-tag": "tags"}[path]
        if query.get("cursor"):
            args["cursor"] = query["cursor"]
    else:
        raise BridgeError("Nepodporovaná operace Hotelu.")
    from app.services.hotel_read_window import active
    window = active.get() if name == READ else None
    started = time.monotonic()
    attempts = []
    for index in range(2):
        stage = "credentials"
        try:
            if window:
                stage = "mcp"
                window.remaining()
                return _validated(READ, window.portal.call(window.page, args))
            token = _token()
            stage = "mcp"
            if index == 0:
                return asyncio.run(_call(name, args, token))
            remaining = 100 - (time.monotonic() - started)
            if remaining <= 0:
                raise ReadInterrupted("Čtení Better Hotelu bylo přerušeno.", code="budget_exhausted")
            return asyncio.run(_retry_page(args, token, remaining))
        except Exception as exc:
            elapsed = time.monotonic() - started
            attempt = {"stage": stage, "tool": name, "dataset": args.get("dataset"),
                       "elapsed_ms": round(elapsed * 1000), "page": "next" if "cursor" in args else "first"}
            if isinstance(exc, BridgeError):
                attempt.update(code=exc.code, trace_id=exc.trace)
            else:
                attempt["code"] = failure_kind(exc)
            attempts.append(attempt)
            if (index == 0 and name == READ and elapsed <= 50
                    and (window is None or window.deadline - time.monotonic() > 1)
                    and _transient_read(exc)):
                time.sleep(0.25)
                continue
            # HTTP gateways emit their own single failure record with the full chain.
            # Attach page evidence to the SDK window for clients without a gateway response.
            if window:
                window.failures.append(attempts)
            if isinstance(exc, BridgeError):
                exc.attempts = attempts
                raise
            failure = BridgeError("Spojení s KájovoBetterHotelMCP selhalo. Ověřte aktuální stav.")
            failure.attempts = attempts
            raise failure from None
    raise AssertionError("invalid attempt count")
