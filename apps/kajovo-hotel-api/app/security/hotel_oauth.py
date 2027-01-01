"""OAuth for the dedicated hotel MCP resource. CML authorizes the owner."""

from __future__ import annotations

import hashlib
import re
import secrets
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode, urlsplit

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db.models import HotelOAuthClient, HotelOAuthGrant
from app.db.warehouse import Warehouse
from app.security import hotel_authority

ORIGIN = "https://hotel.hcasc.cz"
ISSUER = ORIGIN + "/hotel-oauth"
RESOURCE = ORIGIN + "/mcp"
CML = "https://kajovocml.hcasc.cz"
OWNER = "KRMAR78"
BREAKFAST_READ = "breakfast:read"
LOST_FOUND_READ = "lost_found:read"
BREAKFAST_WRITE = "breakfast:write"
LOST_FOUND_WRITE = "lost_found:write"
ISSUES_READ = "issues:read"
ISSUES_WRITE = "issues:write"
HOUSEKEEPING_READ = "housekeeping:read"
HOUSEKEEPING_WRITE = "housekeeping:write"
WAREHOUSE_READ_SCOPES = tuple(f"inventory_{warehouse}:read" for warehouse in Warehouse)
WAREHOUSE_WRITE_SCOPES = tuple(f"inventory_{warehouse}:write" for warehouse in Warehouse)
DEFAULT_SCOPES = (BREAKFAST_READ, LOST_FOUND_READ)
SCOPES = (
    *DEFAULT_SCOPES,
    BREAKFAST_WRITE,
    LOST_FOUND_WRITE,
    ISSUES_READ,
    ISSUES_WRITE,
    HOUSEKEEPING_READ,
    HOUSEKEEPING_WRITE,
    *WAREHOUSE_READ_SCOPES,
    *WAREHOUSE_WRITE_SCOPES,
)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


MAILAI_CALLBACK = "http://127.0.0.1:39761/mailai/callback"


def _callback(value: str) -> bool:
    if value == MAILAI_CALLBACK:
        return True
    url = urlsplit(value)
    return (
        url.scheme == "https"
        and url.netloc == "chatgpt.com"
        and not url.query
        and not url.fragment
        and (
            url.path == "/connector_platform_oauth_redirect"
            or re.fullmatch(r"/connector/oauth/[A-Za-z0-9_-]+", url.path) is not None
        )
    )


def _put(db: Session, kind: str, family: str, ttl: int, payload: dict[str, Any]) -> str:
    value = secrets.token_urlsafe(32)
    db.add(
        HotelOAuthGrant(
            digest=_digest(value),
            kind=kind,
            family=family,
            client_id=payload["client_id"],
            expires_at=int(time.time()) + ttl,
            payload=payload,
        )
    )
    return value


def _grant(db: Session, kind: str, value: str, *, lock: bool = False) -> HotelOAuthGrant | None:
    statement = select(HotelOAuthGrant).where(
        HotelOAuthGrant.digest == _digest(value),
        HotelOAuthGrant.kind == kind,
        HotelOAuthGrant.expires_at > int(time.time()),
    )
    return db.scalar(statement.with_for_update() if lock else statement)


def access_digest(token: AccessToken) -> str:
    return _digest(token.token)


def check_active_scope(db: Session, digest: str, permission: str | None) -> bool:
    query = select(HotelOAuthGrant).where(
        HotelOAuthGrant.digest == digest,
        HotelOAuthGrant.kind == "access",
        HotelOAuthGrant.expires_at > int(time.time()),
    )
    row = db.scalar(query.with_for_update() if permission is not None else query)
    return bool(
        row is not None
        and row.payload["resource"] == RESOURCE
        and (row.payload["subject"] == ("kajovoflow" if row.client_id == "kajovoflow" else OWNER)
             or (row.client_id == "kajovoflow" and row.payload["subject"] == OWNER and "epoch" not in row.payload))
        and (permission is None or permission in row.payload["scopes"])
    )


def _lock_client(db: Session, client_id: str) -> bool:
    return (
        db.scalar(
            select(HotelOAuthClient.id).where(HotelOAuthClient.id == client_id).with_for_update()
        )
        is not None
    )


class HotelOAuth(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    def __init__(self, sessions: Callable[[], Session]) -> None:
        self.sessions = sessions

    def _client(self, client_id: str) -> OAuthClientInformationFull | None:
        with self.sessions() as db:
            if client_id in {"kajovoflow", "kajovorecepce"}:
                return None
            row = db.get(HotelOAuthClient, client_id)
            return OAuthClientInformationFull.model_validate(row.payload) if row else None

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return await run_in_threadpool(self._client, client_id)

    def chatgpt_grant(self, digest: str) -> dict | None:
        """Only full, current owner grants with exclusively ChatGPT callbacks."""
        with self.sessions() as db:
            row = db.get(HotelOAuthGrant, digest)
            if (not row or row.kind != "access" or row.expires_at <= int(time.time())
                    or row.payload.get("resource") != RESOURCE or row.payload.get("subject") != OWNER
                    or set(row.payload.get("scopes", ())) != set(SCOPES)
                    or row.payload.get("client_id") != row.client_id
                    or row.client_id in {"kajovoflow", "kajovorecepce"}):
                return None
            client = db.get(HotelOAuthClient, row.client_id)
            redirects = client.payload.get("redirect_uris") if client else None
            if (not isinstance(redirects, list) or not redirects
                    or not all(isinstance(uri, str) and uri != MAILAI_CALLBACK and _callback(uri)
                               for uri in redirects)):
                return None
            return dict(row.payload)

    def _register(self, client: OAuthClientInformationFull) -> None:
        if (
            not client.client_id
            or client.client_id in {"kajovoflow", "kajovorecepce"}
            or client.token_endpoint_auth_method != "none"
            or not client.redirect_uris
            or len(client.redirect_uris) > 4
            or not all(_callback(str(uri)) for uri in client.redirect_uris)
            or not set((client.scope or " ".join(DEFAULT_SCOPES)).split()) <= set(SCOPES)
        ):
            raise RegistrationError("invalid_client_metadata")
        with self.sessions() as db, db.begin():
            now = int(time.time())
            db.execute(delete(HotelOAuthGrant).where(HotelOAuthGrant.expires_at <= now))
            db.execute(
                delete(HotelOAuthClient).where(
                    HotelOAuthClient.created_at < now - 30 * 86400,
                    ~select(HotelOAuthGrant.digest)
                    .where(HotelOAuthGrant.client_id == HotelOAuthClient.id)
                    .exists(),
                )
            )
            db.add(
                HotelOAuthClient(
                    id=client.client_id, created_at=now, payload=client.model_dump(mode="json")
                )
            )

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        await run_in_threadpool(self._register, client_info)

    def _authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        registered = set((client.scope or " ".join(DEFAULT_SCOPES)).split())
        scopes = (
            set(params.scopes)
            if params.scopes is not None
            else registered.intersection(DEFAULT_SCOPES)
        )
        if (
            not _callback(str(params.redirect_uri))
            or params.resource not in (None, RESOURCE)
            or not scopes
            or not scopes <= registered <= set(SCOPES)
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", params.code_challenge)
        ):
            raise AuthorizeError("invalid_request", "Neplatný cíl, rozsah nebo PKCE.")
        with self.sessions() as db, db.begin():
            if not _lock_client(db, client.client_id):
                raise AuthorizeError("invalid_request", "Registrace klienta už neplatí.")
            db.execute(
                delete(HotelOAuthGrant).where(HotelOAuthGrant.expires_at <= int(time.time()))
            )
            ticket = _put(
                db,
                "pending",
                secrets.token_hex(24),
                600,
                {
                    "client_id": client.client_id,
                    "params": {**params.model_dump(mode="json"), "scopes": sorted(scopes)},
                },
            )
        return CML + "/sections/hotel/oauth/consent#" + urlencode({"ticket": ticket})

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        return await run_in_threadpool(self._authorize, client, params)

    def approve(self, ticket: str, subject: str, epoch: int) -> str:
        if subject != OWNER or not re.fullmatch(r"[A-Za-z0-9_-]{43}", ticket):
            raise PermissionError("Připojení vyžaduje ověřeného vlastníka.")
        with self.sessions() as db, db.begin():
            row = _grant(db, "pending", ticket, lock=True)
            if row is None:
                raise PermissionError("Připojení vypršelo.")
            params = AuthorizationParams.model_validate(row.payload["params"])
            code = _put(
                db,
                "code",
                row.family,
                90,
                {
                    "client_id": row.payload["client_id"],
                    "scopes": params.scopes or list(DEFAULT_SCOPES),
                    "resource": RESOURCE,
                    "subject": OWNER, "epoch": epoch,
                    "code_challenge": params.code_challenge,
                    "redirect_uri": str(params.redirect_uri),
                    "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
                },
            )
            db.delete(row)
        query = {"code": code, "iss": ISSUER}
        if params.state is not None:
            query["state"] = params.state
        return str(params.redirect_uri) + "?" + urlencode(query)

    def pending_details(self, ticket: str) -> dict[str, list[str] | str]:
        with self.sessions() as db:
            row = _grant(db, "pending", ticket)
            if row is None:
                raise PermissionError("Připojení vypršelo.")
            params = AuthorizationParams.model_validate(row.payload["params"])
            result: dict[str, list[str] | str] = {"scopes": params.scopes or list(DEFAULT_SCOPES)}
            if str(params.redirect_uri) == MAILAI_CALLBACK:
                result["client"] = "MailAI"
            return result

    def _load(self, kind: str, value: str) -> dict[str, Any] | None:
        with self.sessions() as db:
            row = _grant(db, kind, value)
            return {**row.payload, "expires_at": row.expires_at} if row else None

    async def load_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: str,
    ) -> AuthorizationCode | None:
        values = await run_in_threadpool(self._load, "code", authorization_code)
        if values is None or values["client_id"] != client.client_id:
            return None
        return AuthorizationCode.model_validate({**values, "code": authorization_code})

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        values = await run_in_threadpool(self._load, "refresh", refresh_token)
        if values is None or values["client_id"] != client.client_id:
            return None
        return RefreshToken.model_validate({**values, "token": refresh_token})

    def issue_flow_token(self, epoch: int) -> str:
        from sqlalchemy import delete

        with self.sessions() as db, db.begin():
            if db.get_bind().dialect.name == "sqlite":
                from sqlalchemy.dialects.sqlite import insert
            else:
                from sqlalchemy.dialects.postgresql import insert

            db.execute(insert(HotelOAuthClient).values(
                id="kajovoflow", created_at=int(time.time()),
                payload={"client_id": "kajovoflow", "grant_types": ["client_credentials"]},
            ).on_conflict_do_nothing(index_elements=["id"]))
            db.execute(delete(HotelOAuthGrant).where(HotelOAuthGrant.expires_at <= int(time.time())))
            return _put(db, "access", secrets.token_urlsafe(32), 300, {
                "client_id": "kajovoflow", "scopes": list(SCOPES),
                "resource": RESOURCE, "subject": "kajovoflow", "epoch": epoch,
            })

    def issue_reception_token(self, binding: str, scope: str, epoch: int) -> str:
        from sqlalchemy import delete

        from app.security.reception_grant import CLIENT
        from app.security.reception_grant import SCOPES as RECEPTION_SCOPES

        if scope not in RECEPTION_SCOPES:
            raise ValueError("invalid_scope")

        with self.sessions() as db, db.begin():
            if db.get_bind().dialect.name == "sqlite":
                from sqlalchemy.dialects.sqlite import insert
            else:
                from sqlalchemy.dialects.postgresql import insert

            db.execute(insert(HotelOAuthClient).values(
                id=CLIENT, created_at=int(time.time()),
                payload={"client_id": CLIENT, "grant_types": ["client_credentials"]},
            ).on_conflict_do_nothing(index_elements=["id"]))
            db.execute(delete(HotelOAuthGrant).where(
                HotelOAuthGrant.client_id == CLIENT, HotelOAuthGrant.expires_at <= int(time.time())
            ))
            return _put(db, "access", secrets.token_urlsafe(32), 300, {
                "client_id": CLIENT, "scopes": [scope], "binding": binding,
                "resource": RESOURCE, "subject": CLIENT, "epoch": epoch,
            })

    async def load_access_token(self, token: str) -> AccessToken | None:
        values = await run_in_threadpool(self._load, "access", token)
        from app.security.reception_grant import CLIENT, binding
        from app.security.reception_grant import SCOPES as RECEPTION_SCOPES

        if values and values["client_id"] == CLIENT:
            digest = values.pop("binding", None)
            if (not digest or digest != binding() or values["scopes"] not in ([s] for s in RECEPTION_SCOPES)
                    or values["subject"] != CLIENT):
                return None
        if values is None or values["resource"] != RESOURCE:
            return None
        client = values["client_id"]
        actor = client if client in (CLIENT, "kajovoflow") else "owner"
        if actor == "kajovoflow" and values["subject"] == OWNER and "epoch" not in values:
            # Previously minted machine tokens remain service tokens for their final 300 seconds.
            values["subject"] = actor
        if values["subject"] != (OWNER if actor == "owner" else actor):
            return None
        if not await hotel_authority.authorize(actor, values["scopes"], values.get("epoch"), legacy=True):
            return None
        return AccessToken.model_validate({**values, "token": token})

    async def _verified_exchange(self, client_id, kind, value, scopes):
        stored = await run_in_threadpool(self._load, kind, value)
        if not stored or stored["client_id"] != client_id or stored["subject"] != OWNER:
            raise TokenError("invalid_grant")
        epoch = await hotel_authority.authorize("owner", scopes, stored.get("epoch"), legacy=True)
        if not epoch:
            raise TokenError("invalid_grant")
        return await run_in_threadpool(self._exchange, client_id, kind, value, scopes, epoch)

    def _exchange(self, client_id: str, kind: str, value: str, scopes: list[str], epoch: int) -> OAuthToken:
        with self.sessions() as db, db.begin():
            if not _lock_client(db, client_id):
                raise TokenError("invalid_grant")
            row = _grant(db, kind, value, lock=True)
            if (
                row is None
                or row.payload["client_id"] != client_id
                or not scopes
                or not set(scopes) <= set(row.payload["scopes"])
            ):
                raise TokenError("invalid_grant")
            family = row.family
            if kind == "code":
                db.delete(row)
            else:
                # Retain inactive digests so a concurrent revocation can find its family.
                for active in ("access", "refresh"):
                    db.execute(
                        update(HotelOAuthGrant)
                        .where(
                            HotelOAuthGrant.family == family,
                            HotelOAuthGrant.kind == active,
                        )
                        .values(kind="old_" + active)
                    )
            base = {
                "client_id": client_id,
                "scopes": scopes,
                "resource": RESOURCE,
                "subject": OWNER, "epoch": epoch,
            }
            access = _put(db, "access", family, 3600, base)
            refresh = _put(db, "refresh", family, 30 * 86400, base)
        return OAuthToken(
            access_token=access,
            refresh_token=refresh,
            token_type="Bearer",
            expires_in=3600,
            scope=" ".join(scopes),
        )

    async def exchange_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: AuthorizationCode,
    ) -> OAuthToken:
        return await self._verified_exchange(
            client.client_id,
            "code",
            authorization_code.code,
            authorization_code.scopes,
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        return await self._verified_exchange(
            client.client_id, "refresh", refresh_token.token, scopes
        )

    def _revoke(self, token: RefreshToken | AccessToken) -> None:
        kind = "refresh" if isinstance(token, RefreshToken) else "access"
        with self.sessions() as db, db.begin():
            if not _lock_client(db, token.client_id):
                return
            row = _grant(db, kind, token.token, lock=True) or _grant(
                db, "old_" + kind, token.token, lock=True
            )
            if row is not None and row.payload["client_id"] == token.client_id:
                db.execute(delete(HotelOAuthGrant).where(HotelOAuthGrant.family == row.family))

    async def revoke_token(self, token: RefreshToken | AccessToken) -> None:
        await run_in_threadpool(self._revoke, token)
