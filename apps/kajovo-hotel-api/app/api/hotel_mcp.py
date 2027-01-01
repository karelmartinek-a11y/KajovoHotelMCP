"""Official MCP Streamable HTTP transport for scoped Hotel capabilities."""

import json
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal, TypeVar, cast
from uuid import UUID

from anyio import from_thread
from fastapi import HTTPException
from mcp.server.auth.handlers.revoke import RevocationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.routes import (
    build_metadata,
    cors_middleware,
    create_auth_routes,
    create_protected_resource_routes,
)
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations
from pydantic_core import to_json
from pydantic import UUID4, AnyHttpUrl, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from app.api.routes import auth, breakfast, breakfast_whatsapp, egg_orders, inventory, issues, recepce, settings
from app.api.schemas import (
    BreakfastDietUpdate,
    BreakfastSyncSettingsRead,
    SmtpOperationalStatusRead,
    SmtpSettingsRead,
    SmtpSettingsUpsert,
    SmtpTestEmailRequest,
    BreakfastOrderCreate,
    BreakfastStatus,
    HousekeepingRoomStatus,
    HousekeepingRoomStatusUpdate,
    InventoryCardCreate,
    InventoryMovementCreate,
    InventoryMovementRead,
    IssueCreate,
    IssueUpdate,
    LocaleUpdate,
    LostFoundItemCreate,
    LostFoundItemUpdate,
    ReservationAmenityKind,
    ReservationAmenityState,
    ReservationRequirementConfirm,
)
from app.config import get_settings
from app.db.models import (
    InventoryCardType,
    IssuePriority,
    IssueStatus,
    LostFoundItemType,
    LostFoundStatus,
)
from app.db.warehouse import Warehouse
from app.security import hotel_authority, reception_grant
from app.security.cml_requests import ReceiptFault, WebRequests, owner_key
from app.security.hotel_oauth import (
    BREAKFAST_READ,
    BREAKFAST_WRITE,
    CML,
    HOUSEKEEPING_READ,
    HOUSEKEEPING_WRITE,
    ISSUER,
    ISSUES_READ,
    ISSUES_WRITE,
    LOST_FOUND_READ,
    LOST_FOUND_WRITE,
    ORIGIN,
    OWNER,
    RESOURCE,
    SCOPES,
    WAREHOUSE_READ_SCOPES,
    WAREHOUSE_WRITE_SCOPES,
    HotelOAuth,
    access_digest,
)
from app.services import hotel_approvals as approvals
from app.services import hotel_mcp_inventory as stock
from app.services import hotel_mcp_operations as ops
from app.services import hotel_mcp_overview as overview
from app.services import hotel_mcp_reads as reads
from app.services import hotel_mcp_rooms as rooms
from app.services import hotel_mcp_writes as writes
from app.services.hotel_mcp_file import ChatFile

ISSUER_PATH = "/hotel-oauth"
AUTH_METADATA = "/.well-known/oauth-authorization-server" + ISSUER_PATH
RESOURCE_METADATA = "/.well-known/oauth-protected-resource/mcp"
ALLOWED_ORIGINS = {ORIGIN, CML, "https://chatgpt.com"}
READ = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
READ_EXTERNAL = READ.model_copy(update={"openWorldHint": True})
CREATE = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
CHANGE = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=True,
    openWorldHint=False,
)
SETTINGS_READ = "settings:read"
SETTINGS_WRITE = "settings:write"
LOCALE_WRITE = "profile_locale:write"
WRITE_SCOPES = frozenset(
    {
        LOCALE_WRITE,
        SETTINGS_WRITE,
        BREAKFAST_WRITE,
        HOUSEKEEPING_WRITE,
        ISSUES_WRITE,
        LOST_FOUND_WRITE,
        *WAREHOUSE_WRITE_SCOPES,
    }
)
Guest = Annotated[str, Field(min_length=1, max_length=255)]
GuestCount = Annotated[int, Field(strict=True, ge=1, le=20)]
Reservation = Annotated[str, Field(min_length=1, max_length=128)]
Identifier = Annotated[int, Field(strict=True, ge=1, le=2**31 - 1)]
After = Annotated[int, Field(strict=True, ge=0, le=2**31 - 1)]
PageSize = Annotated[int, Field(strict=True, ge=1, le=40)]
Category = Annotated[str, Field(min_length=1, max_length=64)]
Room = Annotated[str, Field(min_length=1, max_length=32)]
Result = TypeVar("Result")
EGG_ORDER_SCOPE = f"inventory_{Warehouse.BREAKFAST}:write"
EGG_TOOLS = {"inventory_egg_order_latest", "inventory_egg_order_status", "inventory_egg_order_submit"}

TOOL_SCOPES = {
    approvals.REVIEW: SETTINGS_WRITE,
    "hotel_process_log_get": SETTINGS_READ,
    "hotel_breakfast_sync_get": SETTINGS_READ,
    "hotel_breakfast_imports_list": SETTINGS_READ,
    "hotel_whatsapp_get": SETTINGS_READ,
    "hotel_whatsapp_preview": SETTINGS_READ,
    "hotel_whatsapp_set": SETTINGS_WRITE,
    "hotel_smtp_get": SETTINGS_READ,
    "hotel_smtp_status": SETTINGS_READ,
    "hotel_smtp_sender_set": SETTINGS_WRITE,
    "hotel_smtp_configure": SETTINGS_WRITE,
    "hotel_smtp_test": SETTINGS_WRITE,
    "hotel_locale_get": LOCALE_WRITE,
    "hotel_locale_set": LOCALE_WRITE,
    "breakfast_lighting_get": BREAKFAST_WRITE,
    "breakfast_lighting_set": BREAKFAST_WRITE,
    "breakfast_day_get": BREAKFAST_READ,
    "breakfast_service_list": BREAKFAST_READ,
    "breakfast_order_get": BREAKFAST_READ,
    "breakfast_daily_export": BREAKFAST_READ,
    "lost_found_list": LOST_FOUND_READ,
    "lost_found_get": LOST_FOUND_READ,
    "lost_found_photo_get": LOST_FOUND_READ,
    "issue_list": ISSUES_READ,
    "issue_get": ISSUES_READ,
    "issue_photo_get": ISSUES_READ,
    "issue_create": ISSUES_WRITE,
    "issue_update": ISSUES_WRITE,
    "issue_delete": ISSUES_WRITE,
    "issue_photo_add": ISSUES_WRITE,
    "housekeeping_status_list": HOUSEKEEPING_READ,
    "housekeeping_rooms_list": HOUSEKEEPING_READ,
    "housekeeping_board_list": HOUSEKEEPING_READ,
    "housekeeping_room_get": HOUSEKEEPING_READ,
    "housekeeping_room_status_set": HOUSEKEEPING_WRITE,
    "housekeeping_requirement_confirm": HOUSEKEEPING_WRITE,
    "housekeeping_amenity_set": HOUSEKEEPING_WRITE,
    "breakfast_order_create": BREAKFAST_WRITE,
    "breakfast_order_update": BREAKFAST_WRITE,
    "breakfast_order_delete": BREAKFAST_WRITE,
    "breakfast_diet_set": BREAKFAST_WRITE,
    "breakfast_orders_reactivate": BREAKFAST_WRITE,
    "breakfast_orders_delete": BREAKFAST_WRITE,
    "lost_found_create": LOST_FOUND_WRITE,
    "lost_found_update": LOST_FOUND_WRITE,
    "lost_found_delete": LOST_FOUND_WRITE,
    "lost_found_photo_add": LOST_FOUND_WRITE,
}
WAREHOUSE_READ_TOOLS = frozenset(
    {
        "inventory_items_list",
        "inventory_item_get",
        "inventory_movements_list",
        "inventory_movement_get",
        "inventory_item_activity",
        "inventory_cards_list",
        "inventory_card_get",
        "inventory_pictogram_get",
        "inventory_stocktake_pdf",
    }
)
WAREHOUSE_WRITE_TOOLS = frozenset(
    {
        "inventory_item_create",
        "inventory_item_update",
        "inventory_item_delete",
        "inventory_movement_add",
        "inventory_movement_delete",
        "inventory_card_create",
        "inventory_card_delete",
        "inventory_pictogram_set",
    }
)


@dataclass(frozen=True)
class Principal(ops.Actor):
    breakfast_manager: bool = False
    chatgpt: bool = False


reception_proof = ContextVar("reception_proof", default=None)
principal: ContextVar[Principal | None] = ContextVar("hotel_mcp_principal", default=None)


def _strip_schema_titles(value: Any) -> Any:
    if isinstance(value, list):
        return [_strip_schema_titles(item) for item in value]
    if isinstance(value, dict):
        return {
            key: item
            if key in {"default", "const", "enum", "examples"}
            else _strip_schema_titles(item)
            for key, item in value.items()
            if key != "title" or not isinstance(item, str)
        }
    return value


def _egg_scope(actor: Principal) -> str:
    # The two signed web warehouses share this action. Existing OAuth consents
    # only cover egg orders under the breakfast warehouse write scope.
    if actor.cml_subject and EGG_ORDER_SCOPE not in actor.permissions:
        return f"inventory_{Warehouse.DRUGSTORE}:write"
    return EGG_ORDER_SCOPE


def _available(name: str, actor: Principal) -> bool:
    if name == approvals.REVIEW:
        return actor.cml_subject == OWNER and SETTINGS_WRITE in actor.permissions
    if name == "hotel_process_log_get":
        return actor.cml_subject == OWNER and SETTINGS_READ in actor.permissions
    if name in EGG_TOOLS:
        return _egg_scope(actor) in actor.permissions
    if name == "hotel_overview_get":
        return not actor.permissions.isdisjoint(overview.CARD_SCOPES)
    if name in {"breakfast_lighting_get", "breakfast_lighting_set"}:
        return bool(actor.cml_subject and BREAKFAST_WRITE in actor.permissions and breakfast.lighting.configured())
    if name in {"reception_contact", "reception_diet", "reception_receipt"}:
        return reception_grant.EDIT in actor.permissions
    if name in {"reception_panel", "reception_service_context"}:
        return reception_grant.SCOPE in actor.permissions
    if name == "hotel_operation_get":
        return bool(WRITE_SCOPES & actor.permissions)
    if name in WAREHOUSE_READ_TOOLS:
        return not actor.permissions.isdisjoint(WAREHOUSE_READ_SCOPES)
    if name in WAREHOUSE_WRITE_TOOLS:
        return not actor.permissions.isdisjoint(WAREHOUSE_WRITE_SCOPES)
    return TOOL_SCOPES[name] in actor.permissions and (
        name != "breakfast_daily_export" or actor.breakfast_manager
    )


def _via_cml(actor: Principal, name: str) -> bool:
    return bool(actor.chatgpt and actor.key == OWNER + ":owner" and actor.oauth_digest
                and not actor.cml_subject and actor.permissions == frozenset(SCOPES)
                and name in approvals.GUARDED)


def _board_result(page) -> CallToolResult:
    """One validated projection for both legacy text readers and structured clients."""
    data = page.model_dump(mode="json", by_alias=True)
    return CallToolResult(
        content=[TextContent(type="text", text=to_json(data).decode("utf-8"))],
        structuredContent=data,
    )


class HotelTools(FastMCP):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.approvals = approvals.Approvals()

    async def call_tool(self, name, arguments):
        actor = principal.get()
        if actor and _via_cml(actor, name):
            definition = next((t for t in await self.list_tools() if t.name == name), None)
            if not definition:
                raise ToolError("hotel_scope_denied")
            return self.approvals.submit(actor.oauth_digest, name, arguments, definition.inputSchema)
        return await super().call_tool(name, arguments)

    async def list_tools(self) -> list[Tool]:
        actor = principal.get()
        if actor is None:
            return []
        # Only the SDK definitions are immutable. Grant, warehouse enum and
        # integration availability are resolved anew for every signed request.
        if not hasattr(self, "_definitions"):
            self._definitions = tuple(
                tool.model_copy(update={"inputSchema": _strip_schema_titles(tool.inputSchema),
                                        "outputSchema": _strip_schema_titles(tool.outputSchema)})
                for tool in await super().list_tools()
            )
        lights = bool((actor.cml_subject or _via_cml(actor, "breakfast_lighting_get"))
                      and BREAKFAST_WRITE in actor.permissions
                      and await run_in_threadpool(breakfast.lighting.configured))
        result = []
        version = get_settings().app_version
        for tool in self._definitions:
            if tool.name in {"breakfast_lighting_get", "breakfast_lighting_set"}:
                if not lights:
                    continue
            elif not _via_cml(actor, tool.name) and not _available(tool.name, actor):
                continue
            if _via_cml(actor, tool.name):
                tool = tool.model_copy(update={
                    "description": "Vyžaduje osobní potvrzení vlastníka v KájovoCML. "
                    "Po potvrzení zopakuj stejné parametry pro převzetí výsledku. " + (tool.description or ""),
                    "outputSchema": approvals.with_pending(tool.outputSchema or {}),
                    "meta": {**(tool.meta or {}), "hcasc.cz/approval": "signed-cml-owner"},
                })
            inputs = tool.inputSchema
            warehouse = inputs.get("$defs", {}).get("Warehouse")
            if warehouse is not None:
                mode = "write" if tool.name in WAREHOUSE_WRITE_TOOLS else "read"
                warehouse = dict(warehouse)
                inputs = {**inputs, "$defs": {**inputs["$defs"], "Warehouse": warehouse}}
                warehouse["enum"] = [
                    value
                    for value in warehouse["enum"]
                    if f"inventory_{value}:{mode}" in actor.permissions
                ]
            result.append(
                tool.model_copy(
                    update={
                        "meta": {**(tool.meta or {}), "hcasc.cz/applicationVersion": version},
                        "inputSchema": inputs,
                    }
                )
            )
        return sorted(
            result,
            key=lambda tool: (tool.name.split("_")[0], not tool.annotations.readOnlyHint, tool.name),
        )


class HotelMCP:
    def __init__(self, sessions: Callable[[], Session]) -> None:
        self.sessions = sessions
        self.provider = HotelOAuth(sessions)
        self.journal = WebRequests(sessions)
        self.server = HotelTools(
            "KájovoHotel",
            instructions="Přehled načti pro zvolený provozní den nebo sklad. Detail vyber podle ID. "
            "Pro běžné zápisy použij UUIDv4 a po nejistém výsledku hotel_operation_get. "
            "Pro samotné stavy úklidu použij housekeeping_status_list. Pro hromadný přehled pobytů použij housekeeping_board_list nebo breakfast_service_list. Objednávku vajec ověř přes inventory_egg_order_status a recepční zápis přes reception_receipt.",
            stateless_http=True,
            json_response=True,
            max_request_body_size=65_536,
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=["hotel.hcasc.cz", "testserver", "localhost:*", "127.0.0.1:*"],
                allowed_origins=sorted(ALLOWED_ORIGINS),
            ),
        )
        self._register_ui()
        self._register_settings()
        self._register()
        self._register_stock_reads()
        self._register_writes()
        self._register_stock_writes()
        self._register_egg_orders()
        self.transport = self.server.streamable_http_app()

    def routes(self) -> list[Route]:
        registration = ClientRegistrationOptions(
            enabled=True,
            valid_scopes=list(SCOPES),
            # Dynamic clients can omit scope during registration. An authorization
            # request still needs to explicitly ask for any scope above the read default.
            default_scopes=list(SCOPES),
        )
        revocation = RevocationOptions(enabled=True)
        issuer = AnyHttpUrl(ISSUER)
        sdk_routes = create_auth_routes(
            self.provider,
            issuer,
            client_registration_options=registration,
            revocation_options=revocation,
        )
        authenticator = ClientAuthenticator(self.provider)
        token_handler = TokenHandler(self.provider, authenticator)
        revoke_handler = RevocationHandler(self.provider, authenticator)

        async def token(request: Request) -> Response:
            if request.method == "POST":
                form = await request.form()
                if "client_credentials" in form.getlist("grant_type"):
                    if form.get("scope") in reception_grant.SCOPES:
                        return await reception_grant.issue(
                            request, {k: form.getlist(k) for k in form}, self.provider, RESOURCE
                        )
                    from app.security.flow_grant import issue_flow

                    return await issue_flow(
                        request, {k: form.getlist(k) for k in form}, self.provider, RESOURCE, SCOPES
                    )
                resources = form.getlist("resource")
                if resources and resources != [RESOURCE]:
                    return JSONResponse({"error": "invalid_target"}, status_code=400)
            return cast(Response, await token_handler.handle(request))

        async def revoke(request: Request) -> Response:
            form = await request.form()
            client = await self.provider.get_client(str(form.get("client_id", "")))
            if (
                client is not None
                and client.token_endpoint_auth_method == "none"
                and "client_secret" not in form
            ):
                request._form = FormData([*form.multi_items(), ("client_secret", "")])
            return await revoke_handler.handle(request)

        async def auth_metadata(_request: Request) -> JSONResponse:
            data = build_metadata(issuer, None, registration, revocation).model_dump(
                mode="json",
                exclude_none=True,
            )
            data.update(
                grant_types_supported=["authorization_code", "refresh_token", "client_credentials"],
                token_endpoint_auth_methods_supported=["none", "client_secret_basic"],
                revocation_endpoint_auth_methods_supported=["none"],
                authorization_response_iss_parameter_supported=True,
            )
            return JSONResponse(data, headers={"Cache-Control": "no-store"})

        oauth_routes = [
            Route(ISSUER_PATH + route.path, route.app, methods=route.methods)
            for route in sdk_routes
            if route.path not in ("/.well-known/oauth-authorization-server", "/token", "/revoke")
        ]
        oauth_routes.extend(
            [
                Route(
                    ISSUER_PATH + "/token",
                    cors_middleware(token, ["POST", "OPTIONS"]),
                    methods=["POST", "OPTIONS"],
                ),
                Route(
                    ISSUER_PATH + "/revoke",
                    cors_middleware(revoke, ["POST", "OPTIONS"]),
                    methods=["POST", "OPTIONS"],
                ),
            ]
        )
        return [
            Route("/mcp", self, methods=["GET", "POST", "DELETE"], name="hotel_mcp"),
            Route(
                AUTH_METADATA,
                cors_middleware(auth_metadata, ["GET", "OPTIONS"]),
                methods=["GET", "OPTIONS"],
            ),
            *create_protected_resource_routes(
                AnyHttpUrl(RESOURCE),
                [issuer],
                scopes_supported=list(SCOPES),
                resource_name="KájovoHotel",
            ),
            *oauth_routes,
        ]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = Headers(scope=scope)
        origins = headers.getlist("origin")
        if origins and (len(origins) != 1 or origins[0] not in ALLOWED_ORIGINS):
            await JSONResponse({"error": "invalid_origin"}, status_code=403)(scope, receive, send)
            return
        state = scope.get("state", {})
        cml_permissions = state.get("hotel_mcp_permissions")
        if cml_permissions is not None and state.get("cml_web_claims"):
            permissions = frozenset(cml_permissions).intersection(SCOPES)
            if state.get("hotel_settings_grant") in {"read", "write"}:
                permissions = permissions | {SETTINGS_READ}
                if state["hotel_settings_grant"] == "write":
                    permissions = permissions | {SETTINGS_WRITE}
            if state["_kajovo_auth_session"].get("portal_user_id"):
                permissions = permissions | {LOCALE_WRITE}
            actor = Principal(
                key=owner_key(state["cml_web_claims"]),
                cml_subject=state["cml_web_claims"]["sub"],
                permissions=permissions,
                session=state["_kajovo_auth_session"],
                breakfast_manager=state.get("hotel_mcp_breakfast_manager", False),
            )
        else:
            values = headers.getlist("authorization")
            authenticated = (
                await self.provider.load_access_token(values[0][7:])
                if len(values) == 1
                and values[0].startswith("Bearer ")
                and not scope.get("query_string")
                else None
            )
            if (
                authenticated is not None
                and authenticated.resource == RESOURCE
                and authenticated.client_id == reception_grant.CLIENT
                and authenticated.subject == reception_grant.CLIENT
                and authenticated.scopes in ([s] for s in reception_grant.SCOPES)
            ):
                actor = Principal(
                    key=reception_grant.CLIENT,
                    permissions=frozenset(authenticated.scopes),
                    session={"actor_type": "service"},
                    oauth_digest=access_digest(authenticated),
                )
            elif (authenticated is not None and authenticated.resource == RESOURCE
                  and authenticated.client_id == authenticated.subject == "kajovoflow"
                  and authenticated.scopes and set(authenticated.scopes) <= set(SCOPES)):
                actor = Principal(
                    key="service:kajovoflow",
                    permissions=frozenset(authenticated.scopes),
                    session={"actor_type": "service", "email": "service:kajovoflow",
                             "role": "service", "active_role": "service", "cml_permissions": authenticated.scopes},
                    oauth_digest=access_digest(authenticated),
                    breakfast_manager=BREAKFAST_WRITE in authenticated.scopes,
                )
            elif (
                authenticated is None
                or authenticated.resource != RESOURCE
                or authenticated.subject != OWNER
                or not set(authenticated.scopes).intersection(SCOPES)
            ):
                challenge = f'Bearer resource_metadata="{ORIGIN}{RESOURCE_METADATA}"'
                await JSONResponse(
                    {"error": "invalid_token"},
                    status_code=401,
                    headers={"WWW-Authenticate": challenge, "Cache-Control": "no-store"},
                )(scope, receive, send)
                return
            else:
                actor = Principal(
                    key=OWNER + ":owner",
                    permissions=frozenset(authenticated.scopes).intersection(SCOPES),
                    session={
                        "email": OWNER,
                        "active_role": "admin",
                        "role": "admin",
                        "actor_type": "admin",
                        "cml_permissions": authenticated.scopes,
                    },
                    oauth_digest=access_digest(authenticated),
                    breakfast_manager=True,
                    chatgpt=(set(authenticated.scopes) == set(SCOPES)
                             and bool(await run_in_threadpool(self.provider.chatgpt_grant,
                                                             access_digest(authenticated)))),
                )
        proofs = headers.getlist("x-cml-reception-proof") if actor.key == reception_grant.CLIENT else []
        evidence = reception_proof.set(proofs[0] if len(proofs) == 1 else None)
        bound = principal.set(actor)
        try:
            from app.api.hotel_mcp_http import dispatch
            await dispatch(self.transport, scope, receive, send, get_settings().app_version)
        finally:
            principal.reset(bound)
            reception_proof.reset(evidence)

    def _read(
        self,
        permission: str,
        operation: Callable[[Session], Result],
        *,
        breakfast_manager: bool = False,
    ) -> Result:
        actor = principal.get()
        if (
            actor is None
            or permission not in actor.permissions
            or (breakfast_manager and not actor.breakfast_manager)
        ):
            raise ToolError("hotel_scope_denied")
        with self.sessions() as db:
            try:
                return operation(db)
            except HTTPException as error:
                raise ToolError(str(error.detail)) from None

    def _register_settings(self) -> None:
        """Only signed CML administration can obtain these non-OAuth grants."""
        base = "/api/v1/admin/settings/"

        @self.server.tool(annotations=CHANGE.model_copy(update={"openWorldHint": True, "idempotentHint": False}))
        async def hotel_cml_request_review(
            ref: UUID4, action: Literal["inspect", "cancel", "execute"], confirmation: UUID4 | None = None,
        ) -> dict[str, Any]:
            """Pouze pro vlastníka v CML. Zkontroluj žádost ChatGPT a její argumenty, zruš ji nebo výslovně povol jediné provedení a předání výsledku původní relaci. Vyžaduje poslední potvrzovací kód z kontroly."""
            actor = principal.get()
            if not actor or not _available(approvals.REVIEW, actor):
                raise ToolError("hotel_scope_denied")
            queue = self.server.approvals
            item = queue.lookup(ref)
            if item.name not in approvals.GUARDED or not await run_in_threadpool(_available, item.name, actor):
                raise ToolError("hotel_scope_denied")
            grant = await run_in_threadpool(self.provider.chatgpt_grant, item.digest)
            if not grant or not await hotel_authority.authorize(
                "owner", grant["scopes"], grant.get("epoch"), legacy=True
            ):
                raise ToolError("hotel_scope_denied")
            status = queue.review(item, action, confirmation)
            if status is not None:
                return status
            # Reuse the handler and the current signed context, including native
            # write receipts, _meta-only inputs and the original operation UUID.
            result = None
            try:
                result = await FastMCP.call_tool(self.server, item.name, json.loads(item.encoded))
            finally:
                queue.finish(item, result)
            return {"state": item.state, "tool": item.name}


        @self.server.tool(annotations=READ)
        async def hotel_process_log_get(ref: UUID | None = None) -> reads.ProcessLog:
            """Otevři chráněný provozní protokol Hotelu ve vlastnickém CML. Volitelné ref omezí zobrazení na korelaci požadavku. Protokol ověřuje CML při otevření."""
            actor = principal.get()
            if not actor or not _available("hotel_process_log_get", actor):
                raise ToolError("hotel_scope_denied")
            return reads.ProcessLog(href=reads.SECTION + "/process-log" + (f"?ref={ref}" if ref else ""))

        @self.server.tool(annotations=READ_EXTERNAL)
        async def hotel_breakfast_sync_get() -> BreakfastSyncSettingsRead:
            """Nastavení CML. Zjisti parametry plánovače, dostupnost spojení a výsledek synchronizace snídaní."""
            def load(_db):
                config = settings.get_breakfast_sync_settings()
                if config.runtime_status and config.runtime_status.error:
                    config.runtime_status.error = "import_failed"
                return config

            return await run_in_threadpool(self._read, SETTINGS_READ, load)

        @self.server.tool(annotations=READ)
        async def hotel_breakfast_imports_list(
            limit: Annotated[int, Field(ge=1, le=500)] = 100,
        ) -> list[reads.BreakfastImportRecord]:
            """Nastavení CML. Poslední běhy importu snídaní od nejnovějšího, časy, výsledek, rozsah a počty bez textů poskytovatele."""
            def load(db):
                return [reads.breakfast_import_record(row) for row in settings.get_breakfast_import_logs(limit, db)]

            return await run_in_threadpool(self._read, SETTINGS_READ, load)

        @self.server.tool(annotations=READ_EXTERNAL)
        async def hotel_whatsapp_get() -> breakfast_whatsapp.BreakfastWhatsappRead:
            """Nastavení CML. Načti čas, příjemce, revizi a stav posledního souhrnu snídaní."""
            return await run_in_threadpool(self._read, SETTINGS_READ, breakfast_whatsapp.read_settings)

        @self.server.tool(annotations=READ_EXTERNAL)
        async def hotel_whatsapp_preview() -> breakfast_whatsapp.BreakfastWhatsappPreview:
            """Nastavení CML. Ověř v BetterHotelu náhled zítřejšího souhrnu bez odeslání."""
            return await run_in_threadpool(
                self._read, SETTINGS_READ, lambda db: breakfast_whatsapp.preview(Response(), db)
            )

        @self.server.tool(annotations=CHANGE.model_copy(update={"openWorldHint": True}))
        async def hotel_whatsapp_set(
            operation_id: UUID4, schedule: breakfast_whatsapp.BreakfastWhatsappUpdate
        ) -> ops.OperationOut:
            """Nastavení CML. Ulož rozvrh a příjemce denního WhatsAppu s aktuální revizí. Zapnutí povolí následné automatické zprávy."""
            def save(_request, db):
                actual = breakfast_whatsapp.put_settings(schedule, Response(), db)
                if (actual.revision != schedule.revision + 1 or actual.enabled != schedule.enabled
                        or actual.send_time != schedule.send_time or actual.recipients != schedule.recipients):
                    raise HTTPException(502, "Nastavení souhrnu nebylo ověřeno.")
                return {"message": "Rozvrh byl ověřen."}

            return await run_in_threadpool(
                self._write, operation_id, "hotel_whatsapp_set", "PUT",
                base + "breakfast-whatsapp", schedule.model_dump(mode="json"), save, success_status=200,
            )

        @self.server.tool(annotations=READ_EXTERNAL)
        async def hotel_smtp_get() -> SmtpSettingsRead:
            """Nastavení CML. Načti cílové připojení SMTP bez hesla."""
            def read(db):
                current = settings.get_smtp_settings(db)
                return current.model_copy(update={"password_masked": "********" if current.password_masked else ""})

            return await run_in_threadpool(self._read, SETTINGS_READ, read)

        @self.server.tool(annotations=READ_EXTERNAL)
        async def hotel_smtp_status() -> SmtpOperationalStatusRead:
            """Nastavení CML. Načti dostupnost a poslední výsledek SMTP bez surového textu chyby poskytovatele."""
            def read(db):
                result = settings.get_smtp_status(db)
                return result.model_copy(update={"last_test_error": "SMTP_ERROR" if result.last_test_error else None})

            return await run_in_threadpool(self._read, SETTINGS_READ, read)

        @self.server.tool(annotations=CHANGE.model_copy(update={"openWorldHint": True}))
        async def hotel_smtp_sender_set(operation_id: UUID4, from_email: Guest) -> ops.OperationOut:
            """Nastavení CML. Změň odesílatele uloženého SMTP. Pro celé připojení použij hotel_smtp_configure."""
            def save(_request, db):
                current = settings.get_smtp_settings(db)
                if not current.password_masked:
                    raise HTTPException(422, "Nejdříve nastav připojení v chráněném formuláři CML.")
                fields = current.model_dump(exclude={"password_masked"})
                fields["from_email"] = from_email
                try:
                    change = SmtpSettingsUpsert.model_validate(fields)
                except ValueError:
                    raise HTTPException(422, "Neplatné nastavení odesílatele.") from None
                settings.put_smtp_settings(change, db)
                if settings.get_smtp_settings(db).from_email != change.from_email:
                    raise HTTPException(502, "Změna odesílatele nebyla ověřena.")
                return {"message": "Odesílatel byl ověřen."}

            return await run_in_threadpool(
                self._write, operation_id, "hotel_smtp_sender_set", "PUT", base + "smtp",
                {"from_email": from_email}, save, success_status=200,
            )

        @self.server.tool(annotations=CHANGE.model_copy(update={"openWorldHint": True}))
        async def hotel_smtp_configure(
            ctx: Context, operation_id: UUID4, from_email: Guest, host: Guest, port: Annotated[int, Field(ge=1, le=65535)],
            username: Guest, use_tls: bool, use_ssl: bool,
        ) -> ops.OperationOut:
            """Nastavení CML. Ulož kompletní připojení SMTP. Nové heslo vkládá výhradně chráněný klient mimo chat. Pro jiný server, účet nebo zabezpečení je povinné. Použij nové ID i při pouhé výměně hesla."""
            meta = ctx.request_context.meta
            secret = (meta.model_extra or {}).get("hcasc.cz/smtpPassword") if meta else None
            if secret is not None and (not isinstance(secret, str) or not secret.strip() or len(secret) > 1024):
                raise ToolError("hotel_smtp_private_input_invalid")
            fields = dict(from_email=from_email, host=host.strip(), port=port, username=username.strip(),
                          use_tls=use_tls, use_ssl=use_ssl)
            try:
                payload = SmtpSettingsUpsert(**fields, password=secret)
            except ValueError:
                raise ToolError("hotel_smtp_invalid") from None

            def save(_request, db):
                # The credential stays outside model arguments, operation fingerprints and receipts.
                expected = payload.model_dump(exclude={"password"})
                if not secret:
                    prior = settings.get_smtp_settings(db)
                    if not prior.password_masked or any(
                        getattr(prior, key) != expected[key] for key in expected if key != "from_email"
                    ):
                        raise HTTPException(422, "Pro nový cíl použij chráněný vstup klienta.")
                settings.put_smtp_settings(payload, db)
                actual = settings.get_smtp_settings(db)
                if not actual.password_masked or actual.model_dump(exclude={"password_masked"}) != expected:
                    raise HTTPException(502, "Nastavení SMTP nebylo ověřeno.")
                return {"message": "Nastavení SMTP bylo ověřeno."}

            return await run_in_threadpool(
                self._write, operation_id, "hotel_smtp_configure", "PUT", base + "smtp",
                {**fields, "replace_credential": bool(secret)}, save, success_status=200,
            )

        @self.server.tool(annotations=CHANGE.model_copy(update={"openWorldHint": True}))
        async def hotel_smtp_test(operation_id: UUID4, recipient: Guest) -> ops.OperationOut:
            """Nastavení CML. Odešli skutečný zkušební e-mail. Přijetí serverem nepotvrzuje doručení."""
            def send(_request, db):
                result = settings.test_smtp_email(SmtpTestEmailRequest(recipient=recipient), db)
                if not result.ok or not result.connected or not result.send_attempted:
                    raise HTTPException(502, "Přijetí testu nebylo ověřeno.")
                return {"message": "SMTP přijalo zkušební zprávu. Doručení není ověřeno."}

            return await run_in_threadpool(
                self._write, operation_id, "hotel_smtp_test", "POST", base + "smtp/test-email",
                {"recipient": recipient}, send, success_status=200,
            )

    def _register_ui(self) -> None:
        @self.server.tool(annotations=READ)
        async def hotel_overview_get() -> overview.Overview:
            """Přehled podle práv. Snídaně dnes a zítra v Praze, otevřené závady, nové ztráty i nálezy a zásoby po jednotkách. Nedostupné karty uvádí unavailable."""
            actor = principal.get()
            if actor is None or not _available("hotel_overview_get", actor):
                raise ToolError("hotel_scope_denied")
            cards = await run_in_threadpool(overview.collect, self.sessions, actor.permissions)
            if HOUSEKEEPING_READ in actor.permissions:
                from app.services.housekeeping import prepare_today
                prepare_today()
            return cards

        @self.server.tool(annotations=READ)
        async def hotel_locale_get() -> LocaleUpdate:
            """Zjisti uložený jazyk vlastního členského profilu v CML."""
            def read(db: Session) -> LocaleUpdate:
                actor = principal.get()
                request = actor.request("GET", "/api/auth/locale", "")
                return LocaleUpdate(locale=auth.preferred_locale_for_session(request, db))
            return await run_in_threadpool(self._read, LOCALE_WRITE, read)

        @self.server.tool(annotations=CHANGE)
        async def hotel_locale_set(operation_id: UUID4, locale: Literal["cs", "en", "uk", "ml"]) -> ops.OperationOut:
            """Ulož jazyk vlastního členského profilu v CML. Výsledek ověř přes hotel_locale_get."""
            def save(request: Request, db: Session) -> dict:
                result = auth.update_portal_locale(LocaleUpdate(locale=locale), request, db)
                return {"locale": result.preferred_locale}
            return await run_in_threadpool(
                self._write, operation_id, "hotel_locale_set", "PATCH", "/api/auth/locale",
                {"locale": locale}, save,
            )

        @self.server.tool(annotations=READ_EXTERNAL)
        async def breakfast_lighting_get() -> ops.LightingState:
            """Zjisti stav světel snídaní v KájovoSmart a aktuální revision pro změnu. Jen podepsané CML."""
            actor = principal.get()
            if actor is None or not await run_in_threadpool(_available, "breakfast_lighting_get", actor):
                raise ToolError("hotel_scope_denied")
            request = actor.request("GET", "/api/v1/breakfast/lighting", "")
            try:
                return ops.LightingState.model_validate(await breakfast.get_breakfast_lighting(request))
            except HTTPException as error:
                raise ToolError(str(error.detail)) from None

        @self.server.tool(annotations=CHANGE.model_copy(update={"openWorldHint": True}))
        async def breakfast_lighting_set(
            operation_id: UUID4, change: breakfast.BreakfastLightingChange
        ) -> ops.OperationOut:
            """Nastav fyzická světla snídaní podle active a poslední revision. Jen podepsané CML. Stav příkazu je v lighting.status. Při nejistotě čti účtenku a stav světel."""
            actor = principal.get()
            if actor is None or not await run_in_threadpool(_available, "breakfast_lighting_set", actor):
                raise ToolError("hotel_scope_denied")

            def send(request: Request, db: Session) -> dict:
                result = from_thread.run(breakfast.set_breakfast_lighting, request, change)
                return {"lighting": ops.LightingState.model_validate(result).model_dump()}

            return await run_in_threadpool(
                self._write, operation_id, "breakfast_lighting_set", "POST",
                "/api/v1/breakfast/lighting", change.model_dump(), send, success_status=200,
            )

    def _register(self) -> None:
        async def acting(subject, operation_id, kind, write):
            actor = principal.get()
            if (not actor or actor.key != reception_grant.CLIENT or reception_grant.EDIT not in actor.permissions
                    or not await hotel_authority.receipt_access(
                        subject, reception_proof.get(), operation_id, kind, write)):
                raise ToolError("reception_actor_invalid")

        @self.server.tool(annotations=CREATE)
        async def reception_contact(subject: str, item_id: int, contact: recepce.Contact) -> dict[str, Any]:
            """Zaznamenej pokus recepčního o kontakt. Nález nevracej a nikoho nekontaktuj."""
            await acting(subject, contact.operation_id, "contact", True)
            return await run_in_threadpool(
                self._read, reception_grant.EDIT,
                lambda db: recepce.save_contact(item_id, contact, subject, db),
            )

        @self.server.tool(annotations=CHANGE)
        async def reception_diet(subject: str, order_id: int, selection: recepce.Selection) -> dict[str, Any]:
            """Změň dietu jednoho hosta od zítřka do konce stejného pobytu."""
            await acting(subject, selection.operation_id, "diet", True)
            return await run_in_threadpool(
                self._read, reception_grant.EDIT,
                lambda db: recepce.set_diet(
                    db, order_id, selection, subject, recepce.today() + timedelta(days=1)
                ),
            )

        @self.server.tool(annotations=READ)
        async def reception_receipt(subject: str, operation_id: UUID4, kind: Literal["contact", "diet"]) -> dict[str, Any]:
            """Ověř uložení konkrétního výsledku recepčního bez opakování zápisu."""
            await acting(subject, operation_id, kind, False)
            def load(db: Session) -> dict[str, Any]:
                from sqlalchemy import select

                from app.db.models import GuestBreakfastDiet, ReceptionContact

                model = ReceptionContact if kind == "contact" else GuestBreakfastDiet
                entry = db.scalar(select(model).filter_by(operation_id=str(operation_id)))
                if not entry or (entry.subject if kind == "contact" else entry.actor) != subject:
                    return {"confirmed": False}
                common = dict(confirmed=True, operation_id=str(operation_id), kind=kind)
                if kind == "contact":
                    return dict(common, id=entry.item_id, recorded_at=entry.contacted_at, outcome=entry.outcome)
                return dict(common, reservation_id=entry.reservation_id, guest_id=entry.guest_id,
                            revision=entry.revision, effective=entry.effective, lactose=entry.lactose,
                            gluten=entry.gluten, pork=entry.pork)

            return await run_in_threadpool(self._read, reception_grant.EDIT, load)

        @self.server.tool(annotations=READ_EXTERNAL)
        async def reception_service_context(selection: recepce.RoomService) -> dict[str, Any]:
            """Znovu ověř aktuální pobyt a zjisti aktivní pokojské pro zprávu CML."""
            return await run_in_threadpool(
                self._read, reception_grant.SCOPE, lambda db: recepce.service_context(selection, db)
            )

        @self.server.tool(annotations=READ)
        async def reception_panel(section: Literal["rooms", "breakfast", "finds"]) -> dict[str, Any]:
            """Přehled recepce pro dnešek. Snídaně jsou na zítřek, nálezy bez kontaktu."""

            actor = principal.get()
            if actor is None or reception_grant.SCOPE not in actor.permissions:
                raise ToolError("hotel_scope_denied")


            def load(db: Session) -> dict[str, Any]:
                start = recepce.today()
                if section == "rooms":
                    data = recepce.rooms(db)["rooms"]
                elif section == "breakfast":
                    data = recepce.breakfast(db)
                else:
                    from sqlalchemy import select

                    from app.db.models import LostFoundItem

                    items = db.scalars(
                        select(LostFoundItem).where(
                            LostFoundItem.item_type == "found", LostFoundItem.status == "new"
                        ).order_by(LostFoundItem.event_at.desc(), LostFoundItem.id.desc())
                    )
                    data = recepce.uncontacted(db, list(items))
                if start != recepce.today():
                    raise ToolError("hotel_day_changed")
                return {"date": start.isoformat(), "section": section, "items": data}

            return await run_in_threadpool(self._read, reception_grant.SCOPE, load)

        @self.server.tool(annotations=READ)
        async def breakfast_day_get(
            day: date, after: After = 0, limit: PageSize = 10, revision: Annotated[str, Field(pattern="^[0-9a-f]{64}$")] | None = None
        ) -> reads.BreakfastDay:
            """Přečti vydané a zbývající porce za celý den a stránku objednávek. Pokračuj pomocí next_after a revision. Při změně revize začni znovu."""
            return await run_in_threadpool(
                self._read,
                BREAKFAST_READ,
                lambda db: reads.breakfast_day(db, day, after, limit, revision=revision),
            )

        @self.server.tool(annotations=READ)
        async def breakfast_service_list(
            day: date, after: After = 0, limit: PageSize = 10, revision: Annotated[str, Field(pattern="^[0-9a-f]{64}$")] | None = None
        ) -> Annotated[CallToolResult, reads.BreakfastServicePage]:
            """Denní výdej včetně hostů, počtů podle věku, diet pobytů, poznámek a verzí pro změny. Pokračuj přes next_after a revision. Při změně revize začni znovu. Pro součty bez osobních údajů použij breakfast_day_get."""
            page = await run_in_threadpool(
                self._read, BREAKFAST_READ,
                lambda db: reads.breakfast_day(db, day, after, limit, revision=revision, detailed=True),
            )
            return _board_result(page)

        @self.server.tool(annotations=READ)
        async def breakfast_order_get(
            order_id: Identifier,
            include_reservations: bool = False,
        ) -> reads.BreakfastOrderDetail:
            """Přečti snídani a updated_at. include_reservations přidá pobyty, hosty, zemi a diety včetně verzí."""
            return await run_in_threadpool(
                self._read,
                BREAKFAST_READ,
                lambda db: reads.breakfast_order(db, order_id, include_reservations),
            )

        @self.server.tool(annotations=READ)
        async def breakfast_daily_export(day: date) -> reads.FileLink:
            """Vrať odkaz na aktuální denní PDF snídaní v přihlášeném CML."""
            return await run_in_threadpool(
                self._read,
                BREAKFAST_READ,
                lambda _db: reads.breakfast_export(day),
                breakfast_manager=True,
            )

        @self.server.tool(annotations=READ)
        async def lost_found_list(
            item_type: LostFoundItemType | None = None,
            status: LostFoundStatus | None = None,
            category: Category | None = None,
            room_number: Room | None = None,
            search: Guest | None = None,
            before_id: Identifier | None = None,
            limit: PageSize = 10,
            start_day: date | None = None,
            end_day: date | None = None,
        ) -> reads.LostFoundPage:
            """Najdi ztráty nebo nálezy podle dne události, stavu a pokoje. search hledá i v popisu a předání. Pokračuj pomocí next_before_id."""
            return await run_in_threadpool(
                self._read,
                LOST_FOUND_READ,
                lambda db: reads.lost_found_list(
                    db,
                    item_type=item_type,
                    status=status,
                    category=category,
                    room_number=room_number,
                    before_id=before_id,
                    search=search,
                    limit=limit,
                    start_day=start_day,
                    end_day=end_day,
                ),
            )

        @self.server.tool(annotations=READ)
        async def lost_found_get(
            item_id: Identifier,
            include_handover: bool = False,
        ) -> reads.LostFoundDetail:
            """Přečti popis, stav a fotografie. include_handover přidá údaje o převzetí."""
            return await run_in_threadpool(
                self._read,
                LOST_FOUND_READ,
                lambda db: reads.lost_found_detail(db, item_id, include_handover),
            )

        @self.server.tool(annotations=READ)
        async def lost_found_photo_get(
            item_id: Identifier,
            photo_id: Identifier,
            kind: Literal["thumb", "original"] = "thumb",
        ) -> reads.FileLink:
            """Vrať odkaz na vybraný náhled nebo původní fotografii v přihlášeném CML."""
            return await run_in_threadpool(
                self._read,
                LOST_FOUND_READ,
                lambda db: reads.lost_found_photo(db, item_id, photo_id, kind),
            )

        @self.server.tool(annotations=READ)
        async def issue_list(
            priority: IssuePriority | None = None,
            status: IssueStatus | None = None,
            location: Guest | None = None,
            room_number: Room | None = None,
            search: Guest | None = None,
            before_id: Identifier | None = None,
            limit: PageSize = 10,
        ) -> reads.IssuePage:
            """Najdi závady podle pokoje, stavu či priority. search hledá i v popisu, místě a přiřazení. Pokračuj pomocí next_before_id."""
            return await run_in_threadpool(
                self._read,
                ISSUES_READ,
                lambda db: reads.issue_list(
                    db,
                    priority=priority,
                    status=status,
                    location=location,
                    room_number=room_number,
                    before_id=before_id,
                    search=search,
                    limit=limit,
                ),
            )

        @self.server.tool(annotations=READ)
        async def issue_get(issue_id: Identifier) -> reads.IssueDetail:
            """Přečti popis závady, přiřazení, průběh a seznam fotografií."""
            return await run_in_threadpool(
                self._read, ISSUES_READ, lambda db: reads.issue_detail(db, issue_id)
            )

        @self.server.tool(annotations=READ)
        async def issue_photo_get(
            issue_id: Identifier,
            photo_id: Identifier,
            kind: Literal["thumb", "original"] = "thumb",
        ) -> reads.FileLink:
            """Vrať odkaz na náhled nebo původní fotografii závady v přihlášeném CML."""
            return await run_in_threadpool(
                self._read, ISSUES_READ, lambda db: reads.issue_photo(db, issue_id, photo_id, kind)
            )

        @self.server.tool(annotations=READ_EXTERNAL)
        async def housekeeping_status_list() -> Annotated[CallToolResult, rooms.HousekeepingStatuses]:
            """Rychle přečti současné stavy úklidu všech pokojů včetně čísel a pater. Bez hostů a pobytů. Stav úklidu neurčuje obsazenost. Pro pobyty použij housekeeping_board_list."""
            page = await run_in_threadpool(self._read, HOUSEKEEPING_READ, rooms.status_board)
            return _board_result(page)

        @self.server.tool(annotations=READ_EXTERNAL)
        async def housekeeping_rooms_list(
            day: date,
            floor: Room | None = None,
            room_number: Room | None = None,
            after_room_id: Reservation | None = None,
            limit: PageSize = 10,
            fresh: bool = False,
        ) -> Annotated[CallToolResult, rooms.RoomPage]:
            """Přečti stavy pokojů a součty pobytů. Pokračuj pomocí next_after_room_id. Stav úklidu je živý. Pro nové načtení pobytů i blokací do 45 s od minulého dotazu zvol fresh."""
            page = await run_in_threadpool(
                self._read,
                HOUSEKEEPING_READ,
                lambda db: rooms.list_rooms(db, day, floor, room_number, after_room_id, limit, fresh=fresh),
            )
            return _board_result(page)

        @self.server.tool(annotations=READ_EXTERNAL)
        async def housekeeping_board_list(
            day: date,
            floor: Room | None = None,
            number_contains: Room | None = None,
            after_room_id: Reservation | None = None,
            limit: PageSize = 10,
            fresh: bool = False,
        ) -> Annotated[CallToolResult, rooms.RoomBoard]:
            """Přehled úklidu včetně pobytů, hostů, blokací, požadavků a poznámek. Filtruj patrem a částí čísla pokoje. Pokračuj přes next_after_room_id. Stav úklidu je živý. Pro nové načtení pobytů i blokací do 45 s od minulého dotazu zvol fresh. Bez hostů použij housekeeping_rooms_list."""
            page = await run_in_threadpool(
                self._read, HOUSEKEEPING_READ,
                lambda db: rooms.list_rooms(db, day, floor, None, after_room_id, limit,
                                            fresh=fresh, detailed=True, number_contains=number_contains),
            )
            return _board_result(page)

        @self.server.tool(annotations=READ_EXTERNAL)
        async def housekeeping_room_get(
            day: date, room_id: Reservation, include_reservations: bool = False
        ) -> rooms.RoomDetail:
            """Přečti stav a blokace pokoje. include_reservations přidá podklady k pobytům."""
            return await run_in_threadpool(
                self._read,
                HOUSEKEEPING_READ,
                lambda db: rooms.detail(db, day, room_id, include_reservations),
            )

    def _stock_read(self, warehouse: Warehouse, operation: Callable[[Session], Result]) -> Result:
        def read(db: Session) -> Result:
            with stock.warehouse_session(db, warehouse) as stock_db:
                return operation(stock_db)

        return self._read(f"inventory_{warehouse}:read", read)

    def _register_stock_reads(self) -> None:
        @self.server.tool(annotations=READ)
        async def inventory_items_list(
            warehouse: Warehouse,
            search: Guest | None = None,
            low_stock: bool = False,
            after_id: Identifier | None = None,
            limit: PageSize = 10,
            below_minimum: bool = False,
        ) -> stock.Page[stock.ItemSummary]:
            """Najdi skladové položky podle názvu. below_minimum odpovídá filtru Pod minimem v CML. low_stock zahrne i rovnost. Pokračuj pomocí next_id."""
            return await run_in_threadpool(
                self._stock_read,
                warehouse,
                lambda db: stock.list_items(db, search, low_stock, after_id, limit, below_minimum),
            )

        @self.server.tool(annotations=READ)
        async def inventory_item_get(warehouse: Warehouse, item_id: Identifier) -> stock.ItemDetail:
            """Přečti přesný stav, jednotku a minimum jedné skladové položky."""
            return await run_in_threadpool(
                self._stock_read, warehouse, lambda db: stock.item_detail(db, item_id)
            )

        @self.server.tool(annotations=READ)
        async def inventory_movements_list(
            warehouse: Warehouse,
            item_id: Identifier | None = None,
            before_id: Identifier | None = None,
            limit: PageSize = 10,
            movement_type: stock.InventoryMovementType | None = None,
            search: Guest | None = None,
        ) -> stock.Page[stock.MovementSummary]:
            """Filtruj pohyby podle položky, typu a textu v názvu, čísle dokladu, referenci či poznámce. Pokračuj přes next_id jako before_id."""
            return await run_in_threadpool(
                self._stock_read,
                warehouse,
                lambda db: stock.list_movements(db, item_id, before_id, limit, movement_type, search),
            )

        @self.server.tool(annotations=READ)
        async def inventory_movement_get(
            warehouse: Warehouse,
            movement_id: Identifier,
        ) -> InventoryMovementRead:
            """Přečti skladový pohyb, označení dokladu a poznámku."""
            return await run_in_threadpool(
                self._stock_read, warehouse, lambda db: stock.movement_detail(db, movement_id)
            )

        @self.server.tool(annotations=READ)
        async def inventory_item_activity(
            warehouse: Warehouse,
            item_id: Identifier,
            before_id: Identifier | None = None,
            limit: PageSize = 10,
        ) -> stock.Page[stock.AuditEntry]:
            """Přečti historii změn skladové položky. Pokračuj pomocí next_id."""
            return await run_in_threadpool(
                self._stock_read,
                warehouse,
                lambda db: stock.item_activity(db, item_id, before_id, limit),
            )

        @self.server.tool(annotations=READ)
        async def inventory_cards_list(
            warehouse: Warehouse,
            card_type: InventoryCardType | None = None,
            before_id: Identifier | None = None,
            limit: PageSize = 10,
        ) -> stock.Page[stock.CardSummary]:
            """Najdi skladové doklady, případně jen zvolený typ. Pokračuj pomocí next_id."""
            return await run_in_threadpool(
                self._stock_read,
                warehouse,
                lambda db: stock.list_cards(db, card_type, before_id, limit),
            )

        @self.server.tool(annotations=READ)
        async def inventory_card_get(
            warehouse: Warehouse,
            card_id: Identifier,
            after_id: Identifier | None = None,
            limit: PageSize = 10,
        ) -> stock.CardDetail:
            """Přečti skladový doklad a stránku řádků. Pokračuj pomocí lines.next_id."""
            return await run_in_threadpool(
                self._stock_read,
                warehouse,
                lambda db: stock.card_detail(db, card_id, after_id, limit),
            )

        @self.server.tool(annotations=READ)
        async def inventory_pictogram_get(
            warehouse: Warehouse,
            item_id: Identifier,
            kind: Literal["thumb", "original"] = "thumb",
        ) -> reads.FileLink:
            """Vrať odkaz na náhled nebo originál piktogramu v přihlášeném CML."""
            return await run_in_threadpool(
                self._stock_read,
                warehouse,
                lambda db: stock.pictogram(db, warehouse, item_id, kind),
            )

        @self.server.tool(annotations=READ)
        async def inventory_stocktake_pdf(warehouse: Warehouse) -> reads.FileLink:
            """Vrať odkaz na aktuální inventurní PDF vybraného skladu v přihlášeném CML."""
            return await run_in_threadpool(
                self._read, f"inventory_{warehouse}:read", lambda _db: stock.stocktake(warehouse)
            )

    def _egg_order(self, action: Callable[[str, Session], Result]) -> Result:
        actor = principal.get()
        if actor is None:
            raise ToolError("hotel_scope_denied")
        with self.sessions() as db:
            try:
                ops.require_current(db, actor, _egg_scope(actor))
                return action(actor.key, db)
            except HTTPException as error:
                raise ToolError(str(error.detail or "Objednávka nebyla nalezena.")) from None

    def _register_egg_orders(self) -> None:
        @self.server.tool(annotations=READ)
        async def inventory_egg_order_latest() -> stock.EggLatest:
            """Přečti poslední vlastní objednávku vajec. Oba sklady v CML sdílejí historii odeslání."""
            return await run_in_threadpool(
                self._egg_order,
                lambda owner, db: stock.EggLatest(order=egg_orders.latest_for_owner(owner, db)),
            )

        @self.server.tool(annotations=READ_EXTERNAL)
        async def inventory_egg_order_status(order_id: UUID4) -> egg_orders.OrderStatus:
            """Ověř odeslání podle původního ID objednávky vajec. Nový e-mail nevytvoří."""
            return await run_in_threadpool(
                self._egg_order, lambda _owner, db: egg_orders.recover_status(order_id, db)
            )

        @self.server.tool(
            annotations=ToolAnnotations(
                readOnlyHint=False,
                destructiveHint=True,
                idempotentHint=True,
                openWorldHint=True,
            )
        )
        async def inventory_egg_order_submit(
            operation_id: UUID4,
            confirmed_previous_id: UUID4 | None = None,
            confirmed_delivery_date: date | None = None,
        ) -> stock.EggSubmission:
            """Odešli objednávku 180 vajec. Při opakované objednávce potvrď předchozí ID a nový den."""
            click = egg_orders.OrderClick(
                id=operation_id,
                confirmed_previous_id=confirmed_previous_id,
                confirmed_delivery_date=confirmed_delivery_date,
            )
            return await run_in_threadpool(
                self._egg_order,
                lambda owner, db: stock.EggSubmission(
                    outcome=egg_orders.submit_for_owner(click, owner, db)
                ),
            )

    def _operation_get(self, operation_id: UUID4) -> ops.OperationOut:
        actor = principal.get()
        if actor is None:
            raise ToolError("hotel_scope_denied")
        with self.sessions() as db:
            try:
                return ops.lookup(db, self.journal, actor, str(operation_id))
            except (ReceiptFault, HTTPException) as error:
                raise ToolError(getattr(error, "code", "hotel_scope_denied")) from None

    def _write(
        self,
        operation_id: UUID4,
        tool: str,
        method: str,
        path: str,
        arguments: dict[str, Any],
        effect: Callable[[Request, Session], dict[str, Any]],
        *,
        success_status: int | None = None,
        permission: str | None = None,
    ) -> ops.OperationOut:
        actor = principal.get()
        if actor is None:
            raise ToolError("hotel_scope_denied")
        with self.sessions() as db:
            try:
                return ops.execute(
                    db,
                    self.journal,
                    actor,
                    operation_id=str(operation_id),
                    tool=tool,
                    permission=permission or TOOL_SCOPES[tool],
                    method=method,
                    path=path,
                    arguments=arguments,
                    change=effect,
                    success_status=(
                        success_status
                        if success_status is not None
                        else {"POST": 201, "DELETE": 204}.get(method, 200)
                    ),
                )
            except ReceiptFault as error:
                raise ToolError(error.code) from None
            except HTTPException as error:
                raise ToolError(str(error.detail)) from None

    def _stock_write(
        self,
        warehouse: Warehouse,
        operation_id: UUID4,
        tool: str,
        method: str,
        suffix: str,
        arguments: dict[str, Any],
        operation: Callable[[Request, Session], dict[str, Any]],
        *,
        success_status: int | None = None,
    ) -> ops.OperationOut:
        def apply(request: Request, db: Session) -> dict:
            with stock.warehouse_session(db, warehouse) as stock_db:
                return operation(request, stock_db)

        return self._write(
            operation_id,
            tool,
            method,
            f"/api/v1/inventory{suffix}?warehouse={warehouse}",
            {"warehouse": warehouse.value, **arguments},
            apply,
            permission=f"inventory_{warehouse}:write",
            success_status=success_status,
        )

    def _register_stock_writes(self) -> None:
        @self.server.tool(annotations=CREATE)
        async def inventory_item_create(
            warehouse: Warehouse,
            operation_id: UUID4,
            item: stock.ItemCreate,
        ) -> ops.OperationOut:
            """Založ skladovou položku s jednotkou, počátečním stavem a minimem."""
            return await run_in_threadpool(
                self._stock_write,
                warehouse,
                operation_id,
                "inventory_item_create",
                "POST",
                "",
                item.model_dump(mode="json"),
                lambda _request, db: stock.item_receipt(inventory.create_item(item.native(), db)),
            )

        @self.server.tool(annotations=CHANGE)
        async def inventory_item_update(
            warehouse: Warehouse,
            operation_id: UUID4,
            item_id: Identifier,
            expected_updated_at: datetime,
            changes: stock.ItemPatch,
        ) -> ops.OperationOut:
            """Uprav údaje položky podle updated_at. Změnu množství zaeviduj jako pohyb."""
            return await run_in_threadpool(
                self._stock_write,
                warehouse,
                operation_id,
                "inventory_item_update",
                "PUT",
                f"/{item_id}",
                {
                    "item_id": item_id,
                    "expected_updated_at": expected_updated_at.isoformat(),
                    "changes": changes.model_dump(mode="json", exclude_none=True),
                },
                lambda _request, db: stock.update_item(db, item_id, changes, expected_updated_at),
            )

        @self.server.tool(annotations=CHANGE)
        async def inventory_item_delete(
            warehouse: Warehouse,
            operation_id: UUID4,
            item_id: Identifier,
        ) -> ops.OperationOut:
            """Smaž skladovou položku bez historie pohybů nebo dokladů."""
            return await run_in_threadpool(
                self._stock_write,
                warehouse,
                operation_id,
                "inventory_item_delete",
                "DELETE",
                f"/{item_id}",
                {"item_id": item_id},
                lambda request, db: stock.delete_item(db, request, item_id),
            )

        @self.server.tool(annotations=CHANGE)
        async def inventory_movement_add(
            warehouse: Warehouse,
            operation_id: UUID4,
            item_id: Identifier,
            movement: InventoryMovementCreate,
        ) -> ops.OperationOut:
            """Zaúčtuj příjem, výdej nebo odpis jedné položky. Příjem vyžaduje číslo dokladu."""
            return await run_in_threadpool(
                self._stock_write,
                warehouse,
                operation_id,
                "inventory_movement_add",
                "POST",
                f"/{item_id}/movements",
                {"item_id": item_id, **movement.model_dump(mode="json")},
                lambda _request, db: {
                    "record_id": inventory.record_movement(item_id, movement, db)
                },
                success_status=200,
            )

        @self.server.tool(annotations=CHANGE)
        async def inventory_movement_delete(
            warehouse: Warehouse,
            operation_id: UUID4,
            item_id: Identifier,
            movement_id: Identifier,
        ) -> ops.OperationOut:
            """Vrať samostatný skladový pohyb. Pro pohyb z dokladu použij smazání dokladu."""
            return await run_in_threadpool(
                self._stock_write,
                warehouse,
                operation_id,
                "inventory_movement_delete",
                "DELETE",
                f"/{item_id}/movements/{movement_id}",
                {"item_id": item_id, "movement_id": movement_id},
                lambda request, db: stock.delete_movement(db, request, item_id, movement_id),
            )

        @self.server.tool(annotations=CHANGE)
        async def inventory_card_create(
            warehouse: Warehouse,
            operation_id: UUID4,
            card: InventoryCardCreate,
        ) -> ops.OperationOut:
            """Ulož příjemku, výdejku nebo odpis s vybranými položkami v jednom dokladu."""
            return await run_in_threadpool(
                self._stock_write,
                warehouse,
                operation_id,
                "inventory_card_create",
                "POST",
                "/cards",
                card.model_dump(mode="json"),
                lambda _request, db: {"record_id": inventory.create_card(card, db).id},
            )

        @self.server.tool(annotations=CHANGE)
        async def inventory_card_delete(
            warehouse: Warehouse,
            operation_id: UUID4,
            card_id: Identifier,
        ) -> ops.OperationOut:
            """Smaž skladový doklad podle ID a vrať jeho pohyby."""
            return await run_in_threadpool(
                self._stock_write,
                warehouse,
                operation_id,
                "inventory_card_delete",
                "DELETE",
                f"/cards/{card_id}",
                {"card_id": card_id},
                lambda request, db: stock.delete_card(db, request, card_id),
            )

        @self.server.tool(
            annotations=ToolAnnotations(
                readOnlyHint=False,
                destructiveHint=True,
                idempotentHint=True,
                openWorldHint=True,
            ),
            meta={"openai/fileParams": ["file"]},
        )
        async def inventory_pictogram_set(
            warehouse: Warehouse,
            operation_id: UUID4,
            item_id: Identifier,
            file: ChatFile,
        ) -> ops.OperationOut:
            """Nahraj nebo nahraď piktogram vybrané skladové položky."""
            return await run_in_threadpool(
                self._stock_write,
                warehouse,
                operation_id,
                "inventory_pictogram_set",
                "POST",
                f"/{item_id}/pictogram",
                {"item_id": item_id, "file_id": file.file_id},
                lambda _request, db: stock.upload_pictogram(db, warehouse, item_id, file),
                success_status=200,
            )

    def _register_writes(self) -> None:
        @self.server.tool(annotations=READ)
        async def hotel_operation_get(operation_id: UUID4) -> ops.OperationOut:
            """Ověř účtenku vlastního zápisu. Nejistý účinek neopakuj pod novým ID."""
            return await run_in_threadpool(self._operation_get, operation_id)

        @self.server.tool(annotations=CREATE)
        async def issue_create(operation_id: UUID4, issue: IssueCreate) -> ops.OperationOut:
            """Založ závadu s názvem a místem. Popis a fotografie lze doplnit."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "issue_create",
                "POST",
                "/api/v1/issues",
                issue.model_dump(mode="json"),
                lambda request, db: writes.receipt(issues.create_issue(issue, request, db)),
            )

        @self.server.tool(annotations=CHANGE)
        async def issue_update(
            operation_id: UUID4,
            issue_id: Identifier,
            expected_updated_at: datetime,
            changes: IssueUpdate,
        ) -> ops.OperationOut:
            """Uprav údaje nebo stav závady podle updated_at z detailu."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "issue_update",
                "PUT",
                f"/api/v1/issues/{issue_id}",
                {
                    "issue_id": issue_id,
                    "expected_updated_at": expected_updated_at.isoformat(),
                    "changes": changes.model_dump(mode="json", exclude_unset=True),
                },
                lambda request, db: writes.update_issue(
                    db, request, issue_id, changes, expected_updated_at
                ),
            )

        @self.server.tool(annotations=CHANGE)
        async def issue_delete(operation_id: UUID4, issue_id: Identifier) -> ops.OperationOut:
            """Smaž záznam závady podle ID."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "issue_delete",
                "DELETE",
                f"/api/v1/issues/{issue_id}",
                {"issue_id": issue_id},
                lambda request, db: writes.delete_issue(db, request, issue_id),
            )

        @self.server.tool(
            annotations=ToolAnnotations(
                readOnlyHint=False,
                destructiveHint=False,
                idempotentHint=True,
                openWorldHint=True,
            ),
            meta={"openai/fileParams": ["file"]},
        )
        async def issue_photo_add(
            operation_id: UUID4,
            issue_id: Identifier,
            file: ChatFile,
        ) -> ops.OperationOut:
            """Připoj fotografii k vybrané závadě. Limit jsou tři fotografie."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "issue_photo_add",
                "POST",
                f"/api/v1/issues/{issue_id}/photos",
                {"issue_id": issue_id, "file_id": file.file_id},
                lambda request, db: writes.add_issue_photo(db, request, issue_id, file),
            )

        @self.server.tool(
            annotations=ToolAnnotations(
                readOnlyHint=False,
                destructiveHint=True,
                idempotentHint=True,
                openWorldHint=True,
            )
        )
        async def housekeeping_room_status_set(
            operation_id: UUID4,
            day: date,
            room_id: Reservation,
            status: HousekeepingRoomStatus,
            expected_status: HousekeepingRoomStatus,
            note: Annotated[str | None, Field(max_length=500)] = None,
        ) -> ops.OperationOut:
            """Změň stav úklidu pokoje. Použij aktuální housekeeping_status_key."""
            payload = HousekeepingRoomStatusUpdate(
                status=status, expected_status=expected_status, note=note
            )
            return await run_in_threadpool(
                self._write,
                operation_id,
                "housekeeping_room_status_set",
                "PATCH",
                f"/api/v1/housekeeping/rooms/{room_id}",
                {"day": day.isoformat(), "room_id": room_id, **payload.model_dump(mode="json")},
                lambda _request, db: rooms.set_status(db, day, room_id, payload),
            )

        @self.server.tool(
            annotations=ToolAnnotations(
                readOnlyHint=False,
                destructiveHint=False,
                idempotentHint=True,
                openWorldHint=True,
            )
        )
        async def housekeeping_requirement_confirm(
            operation_id: UUID4,
            day: date,
            room_id: Reservation,
            reservation_id: Reservation,
            kind: ReservationAmenityKind,
            quantity: Identifier,
            version: After,
        ) -> ops.OperationOut:
            """Potvrď připravenou postýlku nebo psy u konkrétní rezervace a verze."""
            payload = ReservationRequirementConfirm(quantity=quantity, version=version)
            return await run_in_threadpool(
                self._write,
                operation_id,
                "housekeeping_requirement_confirm",
                "POST",
                f"/api/v1/housekeeping/reservations/{reservation_id}/requirements/{kind}/confirm",
                {
                    "day": day.isoformat(),
                    "room_id": room_id,
                    "reservation_id": reservation_id,
                    "kind": kind.value,
                    **payload.model_dump(mode="json"),
                },
                lambda request, db: rooms.confirm_requirement(
                    db,
                    request,
                    day,
                    room_id,
                    reservation_id,
                    kind,
                    payload,
                ),
                success_status=200,
            )

        @self.server.tool(
            annotations=ToolAnnotations(
                readOnlyHint=False,
                destructiveHint=True,
                idempotentHint=True,
                openWorldHint=True,
            )
        )
        async def housekeeping_amenity_set(
            operation_id: UUID4,
            day: date,
            room_id: Reservation,
            reservation_id: Reservation,
            kind: ReservationAmenityKind,
            action: Literal["add", "set_state", "remove"],
            version: After,
            state: ReservationAmenityState | None = None,
        ) -> ops.OperationOut:
            """Přidej, označ nebo odeber ruční ikonu psa či postýlky. state patří k set_state."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "housekeeping_amenity_set",
                {"add": "POST", "set_state": "PATCH", "remove": "DELETE"}[action],
                f"/api/v1/housekeeping/reservations/{reservation_id}/amenities/{kind}",
                {
                    "day": day.isoformat(),
                    "room_id": room_id,
                    "reservation_id": reservation_id,
                    "kind": kind.value,
                    "action": action,
                    "version": version,
                    "state": state.value if state is not None else None,
                },
                lambda request, db: rooms.set_amenity(
                    db,
                    request,
                    day,
                    room_id,
                    reservation_id,
                    kind,
                    action,
                    version,
                    state,
                ),
                success_status=200,
            )

        @self.server.tool(annotations=CREATE)
        async def breakfast_order_create(
            operation_id: UUID4,
            day: date,
            room_number: Room,
            guest_name: Guest,
            guest_count: GuestCount,
            status: BreakfastStatus = BreakfastStatus.PENDING,
        ) -> ops.OperationOut:
            """Založ ruční objednávku snídaně pro den a pokoj."""
            payload = BreakfastOrderCreate(
                service_date=day,
                room_number=room_number,
                guest_name=guest_name,
                guest_count=guest_count,
                status=status,
            )
            return await run_in_threadpool(
                self._write,
                operation_id,
                "breakfast_order_create",
                "POST",
                "/api/v1/breakfast",
                payload.model_dump(mode="json"),
                lambda request, db: writes.receipt(
                    breakfast.create_breakfast_order(payload, request, db)
                ),
            )

        @self.server.tool(annotations=CHANGE)
        async def breakfast_order_update(
            operation_id: UUID4,
            order_id: Identifier,
            expected_updated_at: datetime,
            changes: writes.BreakfastPatch,
        ) -> ops.OperationOut:
            """Změň objednávku. Použij updated_at z detailu nebo breakfast_service_list. Diety mají vlastní nástroj."""
            path = f"/api/v1/breakfast/{order_id}"
            return await run_in_threadpool(
                self._write,
                operation_id,
                "breakfast_order_update",
                "PUT",
                path,
                {
                    "order_id": order_id,
                    "expected_updated_at": expected_updated_at.isoformat(),
                    "changes": changes.model_dump(mode="json", exclude_none=True),
                },
                lambda request, db: writes.update_breakfast(
                    db,
                    request,
                    order_id,
                    changes,
                    expected_updated_at,
                ),
            )

        @self.server.tool(annotations=CHANGE)
        async def breakfast_order_delete(
            operation_id: UUID4,
            order_id: Identifier,
        ) -> ops.OperationOut:
            """Smaž jednu objednávku podle ID z hotelového přehledu."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "breakfast_order_delete",
                "DELETE",
                f"/api/v1/breakfast/{order_id}",
                {"order_id": order_id},
                lambda request, db: writes.delete_breakfast(db, request, order_id),
            )

        @self.server.tool(annotations=CHANGE)
        async def breakfast_diet_set(
            operation_id: UUID4,
            order_id: Identifier,
            reservation_id: Reservation,
            version: Identifier,
            kind: Literal["diet_no_gluten", "diet_no_milk", "diet_no_pork"],
            enabled: bool,
        ) -> ops.OperationOut:
            """Nastav dietu ověřené rezervace. Její ID a verzi zjisti v detailu objednávky."""
            payload = BreakfastDietUpdate(kind=kind, enabled=enabled, version=version)
            return await run_in_threadpool(
                self._write,
                operation_id,
                "breakfast_diet_set",
                "PATCH",
                f"/api/v1/breakfast/{order_id}/reservations/{reservation_id}/diet",
                {
                    "order_id": order_id,
                    "reservation_id": reservation_id,
                    **payload.model_dump(mode="json"),
                },
                lambda request, db: writes.receipt(
                    breakfast.update_reservation_diet(
                        order_id, reservation_id, payload, request, db
                    )
                ),
            )

        @self.server.tool(annotations=CREATE.model_copy(update={"openWorldHint": True}))
        async def lost_found_create(
            operation_id: UUID4,
            item: LostFoundItemCreate,
        ) -> ops.OperationOut:
            """Založ ztrátu nebo nález. Nový nález spouští oznámení přes WhatsApp. Stav ověř přes lost_found_get."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "lost_found_create",
                "POST",
                "/api/v1/lost-found",
                item.model_dump(mode="json"),
                lambda _request, db: writes.create_lost_found(db, item),
            )

        @self.server.tool(annotations=CHANGE)
        async def lost_found_update(
            operation_id: UUID4,
            item_id: Identifier,
            expected_updated_at: datetime,
            changes: LostFoundItemUpdate,
        ) -> ops.OperationOut:
            """Změň údaje záznamu. Použij aktuální updated_at z detailu."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "lost_found_update",
                "PUT",
                f"/api/v1/lost-found/{item_id}",
                {
                    "item_id": item_id,
                    "expected_updated_at": expected_updated_at.isoformat(),
                    "changes": changes.model_dump(mode="json", exclude_unset=True),
                },
                lambda request, db: writes.update_lost_found(
                    db,
                    request,
                    item_id,
                    changes,
                    expected_updated_at,
                ),
            )

        @self.server.tool(annotations=CHANGE)
        async def lost_found_delete(
            operation_id: UUID4,
            item_id: Identifier,
        ) -> ops.OperationOut:
            """Smaž jeden záznam a ukonči jeho čekající oznámení podle pravidel Hotelu."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "lost_found_delete",
                "DELETE",
                f"/api/v1/lost-found/{item_id}",
                {"item_id": item_id},
                lambda request, db: writes.delete_lost_found(db, request, item_id),
            )

        @self.server.tool(
            annotations=ToolAnnotations(
                readOnlyHint=False,
                destructiveHint=False,
                idempotentHint=True,
                openWorldHint=True,
            ),
            meta={"openai/fileParams": ["file"]},
        )
        async def lost_found_photo_add(
            operation_id: UUID4,
            item_id: Identifier,
            file: ChatFile,
        ) -> ops.OperationOut:
            """Připoj jednu fotografii k záznamu. U nálezu se fotografie předává i přes WhatsApp."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "lost_found_photo_add",
                "POST",
                f"/api/v1/lost-found/{item_id}/photos",
                {"item_id": item_id, "file_id": file.file_id},
                lambda _request, db: writes.add_lost_found_photo(db, item_id, file),
            )

        @self.server.tool(annotations=CHANGE)
        async def breakfast_orders_reactivate(
            operation_id: UUID4,
            day: date,
        ) -> ops.OperationOut:
            """Přepni vydané snídaně zadaného dne zpět na čekající."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "breakfast_orders_reactivate",
                "POST",
                "/api/v1/breakfast/reactivate-all",
                {"day": day.isoformat()},
                lambda request, db: writes.reactivate_breakfast_day(request, db, day),
                success_status=204,
            )

        @self.server.tool(annotations=CHANGE)
        async def breakfast_orders_delete(
            operation_id: UUID4,
            start_day: date,
            end_day: date | None = None,
        ) -> ops.OperationOut:
            """Smaž objednávky snídaní za den nebo uzavřený interval."""
            return await run_in_threadpool(
                self._write,
                operation_id,
                "breakfast_orders_delete",
                "DELETE",
                "/api/v1/breakfast/day/delete"
                if end_day is None
                else "/api/v1/breakfast/period/delete",
                {
                    "start_day": start_day.isoformat(),
                    "end_day": end_day.isoformat() if end_day else None,
                },
                lambda request, db: writes.delete_breakfast_days(request, db, start_day, end_day),
            )
