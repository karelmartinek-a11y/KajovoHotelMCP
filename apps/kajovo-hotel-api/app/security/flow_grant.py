"""Confidential service binding for the personal Flow agent."""
import base64
import hashlib
import hmac
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

DIGEST = Path("/run/flow-client.sha256")
CLIENT = "kajovoflow"


async def issue_flow(request, fields, provider, resource, scopes):
    headers = {"Cache-Control": "no-store", "Pragma": "no-cache"}
    scheme, _, encoded = request.headers.get("authorization", "").partition(" ")
    try:
        auth = base64.b64decode(encoded, validate=True)
        expected = DIGEST.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        auth, expected = b"", ""
    if (scheme.lower() != "basic" or len(request.headers.getlist("authorization")) != 1
            or not auth.startswith(CLIENT.encode() + b":")
            or not hmac.compare_digest(hashlib.sha256(auth).hexdigest(), expected)):
        return JSONResponse({"error": "invalid_client"}, status_code=401,
                            headers={**headers, "WWW-Authenticate": "Basic"})
    if fields != {"resource": [resource], "grant_type": ["client_credentials"],
                  "scope": [" ".join(scopes)]}:
        return JSONResponse({"error": "invalid_request"}, status_code=400, headers=headers)
    from app.security import hotel_authority

    epoch = await hotel_authority.authorize(CLIENT, scopes)
    if not epoch:
        return JSONResponse({"error": "invalid_client"}, status_code=401, headers=headers)
    token = await run_in_threadpool(provider.issue_flow_token, epoch)
    return JSONResponse({"access_token": token, "token_type": "Bearer", "expires_in": 300,
                         "scope": " ".join(scopes)}, headers=headers)
