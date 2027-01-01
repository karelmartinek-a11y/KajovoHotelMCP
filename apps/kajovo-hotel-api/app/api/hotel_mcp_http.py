"""Per-request HTTP binding over Hotel's stateless FastMCP dispatcher.

Authentication and current grants are resolved before this adapter. Both wire
formats use the same SDK tool registry, validators, approvals and transport
security. No synthetic lifecycle RPCs, session state or server-side replay.
"""
from base64 import b64decode
from binascii import Error as EncodingError
import json

from mcp.shared.version import SUPPORTED_PROTOCOL_VERSIONS
from starlette.requests import Request
from starlette.responses import JSONResponse

VERSION = "2026-07-28"
PREFIX = "io.modelcontextprotocol/"
LIMIT = 65536
SUPPORTED = [VERSION, *reversed(SUPPORTED_PROTOCOL_VERSIONS)]


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _matches(header, name):
    if not header or not isinstance(name, str) or not name:
        return False
    if header.startswith("=?base64?") and header.endswith("?="):
        try:
            header = b64decode(header[9:-2], validate=True).decode("utf-8")
        except (EncodingError, ValueError):
            return False
    return header == name


async def dispatch(transport, scope, receive, send, version):
    request = Request(scope, receive)
    headers = request.headers
    wire = headers.get("mcp-protocol-version")
    ident = None

    async def reject(code, message, status=400, data=None):
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        value = {"jsonrpc": "2.0", "error": error}
        if ident is not None:
            value["id"] = ident
        await JSONResponse(value, status_code=status, headers={"Cache-Control": "no-store"})(scope, receive, send)

    if request.method != "POST":
        if wire == VERSION:
            return await reject(-32600, "Method not allowed", 405)
        return await transport(scope, receive, send)

    # Read once, capped even if chunked. Replay the original bytes to the SDK
    # only once. Never modify tool arguments or reserved authorization metadata.
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > LIMIT:
            return await reject(-32600, "Request too large", 413)
        buf.extend(chunk)
    raw = bytes(buf)
    delivered = False

    async def replay():
        nonlocal delivered
        if delivered:
            return await receive()
        delivered = True
        return {"type": "http.request", "body": raw, "more_body": False}

    try:
        rpc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        return await reject(-32700, "Parse error")
    if not isinstance(rpc, dict):
        return await reject(-32600, "Invalid request")
    params = rpc.get("params", {})
    meta = params.get("_meta", {}) if isinstance(params, dict) else {}
    method = rpc.get("method")
    if any(len(headers.getlist(key)) > 1 for key in ("mcp-protocol-version", "mcp-method", "mcp-name")):
        return await reject(-32020, "Duplicate MCP header")
    if (wire != VERSION and method != "server/discover" and "mcp-method" not in headers
            and not (isinstance(meta, dict) and (PREFIX+"protocolVersion" in meta
                                                 or PREFIX+"clientCapabilities" in meta))):
        return await transport(scope, replay, send)
    if (rpc.get("jsonrpc") != "2.0" or not isinstance(method, str)
            or type(rpc.get("id")) not in (int, str) or "result" in rpc or "error" in rpc):
        return await reject(-32600, "Invalid request")
    ident = rpc["id"]
    if (not isinstance(params, dict) or not isinstance(meta, dict)
            or not isinstance(meta.get(PREFIX+"clientCapabilities"), dict)
            or not isinstance(meta.get(PREFIX+"protocolVersion"), str)):
        return await reject(-32602, "Missing per-request metadata")
    if headers.get("mcp-method") != method or meta[PREFIX+"protocolVersion"] != wire:
        return await reject(-32020, "MCP headers do not match request")
    if wire != VERSION:
        return await reject(-32022, "Unsupported protocol version", data={"supportedVersions": SUPPORTED})
    info = meta.get(PREFIX+"clientInfo", {"name": "client", "version": "0"})
    if not isinstance(info, dict) or not all(isinstance(info.get(k), str) for k in ("name", "version")):
        return await reject(-32602, "Invalid clientInfo")
    if PREFIX+"logLevel" in meta and meta[PREFIX+"logLevel"] not in (
            "debug", "info", "notice", "warning", "error", "critical", "alert", "emergency"):
        return await reject(-32602, "Invalid logLevel")
    if method == "tools/call" and not _matches(headers.get("mcp-name"), params.get("name")):
        return await reject(-32020, "Mcp-Name does not match tool")
    if method not in ("tools/list", "tools/call", "server/discover", "ping"):
        return await reject(-32601, "Method not found", 404)

    # Send discovery through the SDK's ping route so DNS, origin and media
    # type checks are identical. Discovery never enumerates or invokes tools.
    if method == "server/discover":
        raw = json.dumps({"jsonrpc": "2.0", "id": ident, "method": "ping"}).encode()
    internal = dict(scope)
    internal["headers"] = [(k, v) for k, v in scope["headers"]
                           if k.lower() not in (b"mcp-protocol-version", b"content-length")]
    internal["headers"].extend([(b"mcp-protocol-version", b"2025-11-25"),
                                (b"content-length", str(len(raw)).encode())])
    start = None
    parts = []

    async def complete(event):
        nonlocal start
        if event["type"] == "http.response.start" and event["status"] == 200:
            start = event
            return
        if start is None:
            return await send(event)
        parts.append(event.get("body", b""))
        if event.get("more_body"):
            return
        response = json.loads(b"".join(parts))
        if "result" in response:
            result = response["result"]
            if method == "server/discover":
                result.update(supportedVersions=SUPPORTED, capabilities={"tools": {}})
            if method in ("server/discover", "tools/list"):
                result.update(ttlMs=0, cacheScope="private")
            result["resultType"] = "complete"
            result.setdefault("_meta", {})[PREFIX+"serverInfo"] = {"name": "KájovoHotel", "version": version}
        output = JSONResponse(response)
        output.raw_headers.extend((k, v) for k, v in start["headers"]
                                  if k.lower() not in (b"content-type", b"content-length", b"cache-control"))
        output.headers["Cache-Control"] = "no-store"
        await output(scope, receive, send)

    await transport(internal, replay, complete)
