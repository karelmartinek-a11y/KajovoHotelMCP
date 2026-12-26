"""Private service account for the three reception views only."""
import base64
import hashlib
import hmac
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

CLIENT = "kajovorecepce"
SCOPE = "reception:panel"
EDIT = "reception:record"
SCOPES = (SCOPE, EDIT)
DIGEST = Path("/run/reception-client.sha256")


def binding():
    try:
        value = DIGEST.read_text(encoding="ascii").strip()
        return value if len(value) == 64 and value.isascii() else ""
    except (OSError, ValueError):
        return ""


async def issue(request, fields, provider, resource):
    headers = {"Cache-Control": "no-store", "Pragma": "no-cache"}
    scheme, _, encoded = request.headers.get("authorization", "").partition(" ")
    try:
        auth = base64.b64decode(encoded, validate=True)
    except ValueError:
        auth = b""
    expected = binding()
    if (scheme.lower() != "basic" or len(request.headers.getlist("authorization")) != 1
            or not auth.startswith(CLIENT.encode() + b":") or len(auth) < len(CLIENT)+33
            or not hmac.compare_digest(hashlib.sha256(auth).hexdigest(), expected)):
        return JSONResponse({"error": "invalid_client"}, status_code=401,
                            headers={**headers, "WWW-Authenticate": "Basic"})
    scope = fields.get("scope", [""])[0]
    if scope not in SCOPES or fields != {"resource": [resource], "grant_type": ["client_credentials"], "scope": [scope]}:
        return JSONResponse({"error": "invalid_request"}, status_code=400, headers=headers)
    from app.security import hotel_authority

    epoch = await hotel_authority.authorize(CLIENT, [scope])
    if not epoch:
        return JSONResponse({"error": "invalid_client"}, status_code=401, headers=headers)
    token = await run_in_threadpool(provider.issue_reception_token, expected, scope, epoch)
    return JSONResponse({"access_token": token, "token_type": "Bearer", "expires_in": 300,
                         "scope": scope}, headers=headers)
