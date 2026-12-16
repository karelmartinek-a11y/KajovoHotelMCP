"""Private, resource-bound KájovoBetterHotelMCP client for synchronous Hotel jobs."""
from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ORIGIN = "https://kajovobetterhotel-mcp.hcasc.cz"
ENDPOINT = ORIGIN + "/mcp"
READ = "hotel_operations_page"
WRITE = "hotel_room_status_update"
CREDENTIALS = Path("/run/kajovo-hotel-betterhotel.json")
_lock = threading.Lock()
_cached = ("", 0.0, 0)


class BridgeError(RuntimeError):
    pass


def _connection():
    config = json.loads(CREDENTIALS.read_bytes())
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


def _token():
    global _cached
    with _lock:
        generation = CREDENTIALS.stat().st_mtime_ns
        if _cached[1] > time.monotonic() and generation == _cached[2]:
            return _cached[0]
        config = _connection()
        response = httpx.post(
            ORIGIN + "/oauth/token", auth=(config["client_id"], config["client_secret"]),
            data={"grant_type": "client_credentials", "scope": config["scope"], "resource": ENDPOINT},
            timeout=15, trust_env=False,
        )
        response.raise_for_status()
        result = response.json()
        _cached = result["access_token"], time.monotonic() + int(result["expires_in"]) - 60, generation
        return _cached[0]


async def _call(name: str, arguments: dict, token: str):
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + token},
                                 timeout=httpx.Timeout(115, connect=10), trust_env=False) as client:
        async with streamable_http_client(ENDPOINT, http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments)
    if result.isError or not isinstance(result.structuredContent, dict):
        raise BridgeError("KájovoBetterHotelMCP operaci nepotvrdil.")
    response = result.structuredContent
    if response.get("verification", {}).get("tool") != name:
        raise BridgeError("Neplatná odpověď KájovoBetterHotelMCP.")
    if name == READ and (not isinstance(response.get("data"), list)
                         or not isinstance(response.get("meta"), dict)):
        raise BridgeError("Neúplná stránka KájovoBetterHotelMCP.")
    return response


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
        if path == "/reservation":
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
    try:
        return asyncio.run(_call(name, args, _token()))
    except BridgeError:
        raise
    except Exception:
        raise BridgeError("Spojení s KájovoBetterHotelMCP selhalo. Ověřte aktuální stav.") from None
