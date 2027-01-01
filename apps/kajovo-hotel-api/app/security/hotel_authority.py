"""Fresh CML decisions. Only the short-lived service bearer may be reused."""
import asyncio
import os
import re
import time
from pathlib import Path

import httpx
from fastapi import HTTPException
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


ORIGIN = "https://kajovocml.hcasc.cz"
RESOURCE = ORIGIN + "/mcp"
CLIENT = "kajovohotel-access"
CREDENTIAL = Path("/run/hotel-authority")
_cached = ("", 0.0)


async def _token(http):
    global _cached
    now = time.monotonic()
    if now < _cached[1]:
        return _cached[0]
    credential = CREDENTIAL.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", credential):
        raise ValueError()
    response = await http.post(
        ORIGIN + "/oauth/token", auth=(CLIENT, credential),
        data={"grant_type": "client_credentials", "scope": "hotel:authorize", "resource": RESOURCE},
    )
    response.raise_for_status()
    value = response.json()
    if (value.get("scope") != "hotel:authorize" or value.get("token_type") != "Bearer"
            or not 0 < value["expires_in"] <= 120 or not re.fullmatch(r"h\.[A-Za-z0-9_-]{43}", value["access_token"])):
        raise ValueError()
    _cached = value["access_token"], now + value["expires_in"] - 10
    return _cached[0]


async def decision(actor: str, subject: str | None = None, *, binding=None) -> dict:
    from app.security.hotel_library import tls_context
    global _cached
    try:
        async with asyncio.timeout(5), httpx.AsyncClient(timeout=3, follow_redirects=False, trust_env=False, verify=tls_context()) as http:
            http.headers["Authorization"] = "Bearer " + await _token(http)
            if binding:
                http.headers["X-CML-Reception-Proof"] = binding[0]
            async with (
                streamable_http_client(RESOURCE, http_client=http) as (read, write, _),
                ClientSession(read, write) as client,
            ):
                hello = await client.initialize()
                if hello.serverInfo.name != "KajovoCML":
                    raise ValueError()
                args = {"actor": actor}
                if subject is not None:
                    args["subject"] = subject
                if binding:
                    args.update(operation_id=str(binding[1]), kind=binding[2], write=binding[3])
                result = await client.call_tool("hotel_authorize", args)
                if result.isError or not isinstance(result.structuredContent, dict):
                    raise ValueError()
                return result.structuredContent
    except Exception:
        _cached = ("", 0.0)
        raise HTTPException(503, "cml_authority_unavailable") from None


async def authorize(actor, scopes, epoch=None, *, subject=None, legacy=False):
    data = await decision(actor, subject)
    if legacy and epoch is None:
        # Fixed snapshot for pre-cutover grants. Never learn a replacement epoch on first use.
        epoch = int(os.getenv("HOTEL_LEGACY_" + actor.upper() + "_EPOCH", "0"))
    if (data.get("allowed") is not True or type(data.get("epoch")) is not int or data["epoch"] < 1
            or (epoch is not None and epoch != data["epoch"])
            or not isinstance(data.get("scopes"), list) or not set(scopes) <= set(data["scopes"])):
        return None
    return data["epoch"]


async def receipt_access(subject, proof, operation_id, kind, write):
    if not proof or not re.fullmatch(r"[a-zA-Z0-9_.-]{40,2048}", proof):
        return False
    data = await decision("kajovorecepce", subject, binding=(proof, operation_id, kind, write))
    return (data.get("allowed") is True and data.get("subject") == subject
            and data.get("scopes") == ["reception:record"])


async def recipients():
    ids = (await decision("rooms")).get("recipients")
    if not isinstance(ids, list) or any(not isinstance(i, str) or not re.fullmatch("[1-9][0-9]*", i) for i in ids):
        raise HTTPException(503, "cml_authority_unavailable")
    return ids
