"""The Hotel client can invoke only the dedicated Smart breakfast tool."""
import asyncio
import json
import os
import re
import stat
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.types import CallToolResult

CONFIG = Path("/app/data/credentials/breakfast-lighting.json")
TOOL = "hotel_breakfast_lighting"


def load_config() -> dict[str, str]:
    from app.security import hotel_library

    if hotel_library.production():
        config = hotel_library.resolve("lighting")[1]
    else:
        fd = os.open(CONFIG, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd) as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > 4096:
                raise ValueError("Invalid breakfast lighting configuration")
            config = json.load(stream)
    if (not isinstance(config, dict)
            or not re.fullmatch(r"https://kajovosmart-mcp\.hcasc\.cz/mcp/access/[a-f0-9-]{36}", config.get("endpoint", ""))
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", config.get("token", ""))):
        raise ValueError("Invalid breakfast lighting configuration")
    return config


def configured() -> bool:
    try:
        load_config()
    except (OSError, ValueError, TypeError):
        return False
    return True


async def smart_lighting(config: dict[str, str], arguments: dict) -> dict:
    async with asyncio.timeout(12):
        async with streamablehttp_client(
            config["endpoint"], headers={"Authorization": "Bearer " + config["token"]},
            timeout=8, sse_read_timeout=10,
        ) as (reader, writer, _):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                result = await session.call_tool(TOOL, arguments)
    return read_result(result)


def read_result(result: CallToolResult) -> dict:
    body = result.structuredContent
    if result.isError:
        error = body if isinstance(body, dict) else {}
        if not error.get("error_code"):
            for part in result.content:
                if part.type == "text":
                    try:
                        candidate = json.loads(part.text)
                    except ValueError:
                        continue
                    if isinstance(candidate, dict) and candidate.get("status") == "error":
                        error = candidate
                        break
        message = NOT_SENT.get(error.get("error_code"))
        if message:
            raise LightingNotSent(message)
        raise ValueError("Breakfast lighting command unavailable")
    if not isinstance(body, dict):
        raise ValueError("Invalid breakfast lighting response")
    if (type(body.get("active")) is not bool or type(body.get("revision")) is not int
            or body.get("status") not in {"ready", "pending", "success", "partial", "interrupted"}):
        raise ValueError("Invalid breakfast lighting status")
    state = {key: body[key] for key in ("active", "status", "revision")}
    if all(type(body.get(k)) is int for k in ("affected", "unresolved")):
        if 0 <= body["unresolved"] <= body["affected"]:
            state.update(affected=body["affected"], unresolved=body["unresolved"])
    return state


NOT_SENT = {
    "breakfast_scenario_action_unresolved": "Smart nemůže určit stav podle aktuálních scénářů.",
    "breakfast_scenario_schedule_unresolved": "Smart nemůže určit stav podle aktuálních scénářů.",
    "ha_stream_discontinuous_not_sent": "Smart nemá spojení se světly. Zkuste to znovu.",
    "catalog_unavailable": "Smart zatím nemá katalog světel. Zkuste to znovu.",
    "no_targets_not_sent": "Smart v prvním patře nenašel žádná světla.",
}


class LightingNotSent(Exception):
    pass
