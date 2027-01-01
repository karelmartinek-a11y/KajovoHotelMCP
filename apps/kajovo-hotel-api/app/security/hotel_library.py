"""Hotel integration grants. Neither a provider value nor an error body leaves this module's caller."""
import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.config import get_settings
from app.security.hotel_authority import ORIGIN, RESOURCE

CLIENT = "kajovohotel-runtime"
CREDENTIAL = Path("/run/hotel-library")
TARGETS = {
    "betterhotel": "https://kajovobetterhotel.hcasc.cz/oauth/token",
    "lighting": "https://kajovosmart-mcp.hcasc.cz/mcp",
    "eggs": "https://kajovomail-mcp.hcasc.cz/mcp",
    "breakfast": "https://kajovokomunikace.hcasc.cz/mcp",
    "finds": "https://kajovokomunikace.hcasc.cz/mcp",
    "smtp": "https://hotel.hcasc.cz/api/v1/admin/settings/smtp",
}


@lru_cache(maxsize=1)
def tls_context():
    # The release ships its immutable CA bundle. Reuse only the TLS policy,
    # never clients, cookies, bearer tokens or SDK sessions across requests.
    return httpx.create_ssl_context(verify=True, trust_env=False)


def production():
    return get_settings().environment.lower() == "production"


def reference(name):
    return {"alias": "kajovohotel." + name, "slot": "HOTEL_" + name.upper(),
            "purpose": "runtime:kajovohotel:" + name, "target": TARGETS[name]}


class LibraryUnavailable(ValueError):
    pass


async def request(name, change=None):
    ref = reference(name)
    if change is not None and name != "smtp":
        raise LibraryUnavailable()
    try:
        async with asyncio.timeout(7), httpx.AsyncClient(timeout=4, follow_redirects=False, trust_env=False, verify=tls_context()) as http:
            credential = CREDENTIAL.read_text(encoding="ascii").strip()
            response = await http.post(ORIGIN + "/oauth/token", auth=(CLIENT, credential),
                                       data={"grant_type": "client_credentials", "scope": "secrets:read",
                                             "resource": RESOURCE})
            response.raise_for_status()
            value = response.json()
            if (value.get("scope") != "secrets:read" or value.get("token_type") != "Bearer"
                    or not 0 < value["expires_in"] <= 120 or not re.fullmatch(r"[A-Za-z0-9_-]{43}", value["access_token"])):
                raise LibraryUnavailable()
            http.headers["Authorization"] = "Bearer " + value["access_token"]
            async with (
                streamable_http_client(RESOURCE, http_client=http) as (read, write, _),
                ClientSession(read, write) as client,
            ):
                if (await client.initialize()).serverInfo.name != "KajovoCML":
                    raise LibraryUnavailable()
                tool = "secret_resolve"
                if change is not None:
                    tool = "secret_sync"
                    ref.update(expectedVersion=change[0], operationId=str(uuid4()),
                               value=json.dumps(change[1], ensure_ascii=False))
                result = await client.call_tool(tool, ref)
                data = result.structuredContent
                contract = "kajovo-secret-" + ("resolution" if change is None else "sync") + "/1"
                if (result.isError or data["contract"] != contract or data["status"] != "UPDATED"
                        or type(data["version"]) is not int or data["version"] < 1):
                    raise LibraryUnavailable()
                if change is not None:
                    if data["version"] != change[0] + 1:
                        raise LibraryUnavailable()
                    return data["version"], None
                config = json.loads(data["value"])
                if not isinstance(config, dict):
                    raise LibraryUnavailable()
                return data["version"], config
    except Exception:
        raise LibraryUnavailable("CML_LIBRARY_UNAVAILABLE") from None


def resolve(name, change=None):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(request(name, change))
    # Sync integration callbacks may also be entered from the SDK thread.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, request(name, change)).result()
