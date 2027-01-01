import asyncio
import contextlib
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.hotel_mcp import HotelMCP
from app.api.routes.auth import router as auth_router
from app.api.routes.breakfast import router as breakfast_router
from app.api.routes.breakfast_whatsapp import router as breakfast_whatsapp_router
from app.api.routes.device import router as device_router
from app.api.routes.egg_orders import router as egg_orders_router
from app.api.routes.health import router as health_router
from app.api.routes.housekeeping import router as housekeeping_router
from app.api.routes.inventory import router as inventory_router
from app.api.routes.issues import router as issues_router
from app.api.routes.lost_found import router as lost_found_router
from app.api.routes.profile import router as profile_router
from app.api.routes.recepce import router as recepce_router
from app.api.routes.settings import router as settings_router
from app.api.routes.users import router as users_router
from app.config import get_settings
from app.db.session import SessionLocal, initialize_database
from app.db.warehouse import initialize_warehouses
from app.gateway_diagnostics import gateway_error
from app.observability import RequestContextMiddleware, configure_logging
from app.security.auth import ensure_csrf
from app.services.admin_credentials import ensure_admin_profile
from app.services.breakfast.scheduler import breakfast_scheduler_loop
from app.services.breakfast.whatsapp import breakfast_whatsapp_loop
from app.services.lost_found_whatsapp import scheduler_loop as lost_found_whatsapp_loop

settings = get_settings()


def has_explicit_admin_env() -> bool:
    return bool(
        (os.getenv("KAJOVO_API_ADMIN_EMAIL") or os.getenv("HOTEL_ADMIN_EMAIL"))
        and (os.getenv("KAJOVO_API_ADMIN_PASSWORD") or os.getenv("HOTEL_ADMIN_PASSWORD"))
    )


def create_app() -> FastAPI:
    configure_logging()
    app = FastAPI(title=settings.app_name, version=settings.app_version)
    app.add_exception_handler(502, gateway_error)
    app.add_middleware(RequestContextMiddleware)
    hotel_mcp = HotelMCP(SessionLocal)
    mcp_routes = hotel_mcp.routes()
    mcp_paths = frozenset(route.path for route in mcp_routes)
    app.router.routes.extend(mcp_routes)
    native_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(service):
        async with native_lifespan(service), hotel_mcp.server.session_manager.run():
            await startup_scheduler()
            try:
                yield
            finally:
                await shutdown_scheduler()

    app.router.lifespan_context = lifespan

    @app.exception_handler(RequestValidationError)
    async def safe_validation_error(request: Request, exc: RequestValidationError):
        if request.url.path.startswith(("/api/v1/admin/voice-core", "/api/v1/admin/voice-memory")):
            return JSONResponse(status_code=422, content={"detail": {"code": "invalid_configuration"}},
                                headers={"Cache-Control": "no-store"})
        return await request_validation_exception_handler(request, exc)


    if settings.trusted_hosts:
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=settings.trusted_hosts,
        )

    if settings.cors_allow_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_allow_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        if request.url.path.startswith(("/api/v1/admin/voice-core", "/api/v1/admin/voice-memory")):
            if request.method in {"GET", "HEAD"}:
                return RedirectResponse("https://kajovocml.hcasc.cz/#account-voice", status_code=303, headers={"Cache-Control": "no-store"})
            return JSONResponse(status_code=410, content={"detail": {"code": "voice_moved_to_cml"}}, headers={"Cache-Control": "no-store"})
        try:
            # These exact routes use OAuth or the signed CML boundary and ignore web cookies.
            if request.url.path not in mcp_paths:
                ensure_csrf(request)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

        response = await call_next(request)
        if request.url.path.startswith(("/api/v1/admin/voice-core", "/api/v1/admin/voice-memory")):
            response.headers["Cache-Control"] = "no-store"
        response.headers.setdefault("Content-Security-Policy", settings.content_security_policy)
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Permissions-Policy", "geolocation=()")
        if settings.environment.lower() == "production":
            response.headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains; preload")
        return response

    # Only the isolated historical client suite builds a native authentication surface.
    central = settings.environment.lower() != "test" or os.getenv("CML_BROWSER_ENTRY_ONLY") == "1"
    if central:
        from app.api.routes.auth import update_portal_locale

        app.add_api_route("/api/auth/locale", update_portal_locale, methods=["PATCH"])
    else:
        app.include_router(auth_router)
        app.include_router(device_router)
        app.include_router(profile_router)
    app.include_router(health_router)
    app.include_router(breakfast_router)
    app.include_router(breakfast_whatsapp_router)
    app.include_router(housekeeping_router)
    app.include_router(recepce_router)
    app.include_router(lost_found_router)
    app.include_router(issues_router)
    app.include_router(egg_orders_router)
    app.include_router(inventory_router)
    if central:
        # Keep router dependencies. CML provisions new profiles via the signed profile contract.
        from fastapi import APIRouter

        profiles = APIRouter()
        profiles.routes.extend(route for route in users_router.routes
                               if route.methods <= {"GET", "PATCH"} and "/password" not in route.path)
        app.include_router(profiles)
    else:
        app.include_router(users_router)
    app.include_router(settings_router)

    async def startup_scheduler() -> None:
        gate = os.getenv("HOTEL_WORKER_GATE")
        if not gate:
            initialize_database()
            initialize_warehouses()
        if not central:
            with SessionLocal() as db:
                ensure_admin_profile(db, settings, sync_from_env=has_explicit_admin_env())
        if gate:
            app.state.worker_gate = asyncio.create_task(await_handover(Path(gate)))
        else:
            start_workers()

    async def await_handover(marker: Path) -> None:
        # The operator releases this version only after the previous writer has drained.
        while not marker.is_file():
            await asyncio.sleep(0.5)
        start_workers()

    def start_workers() -> None:
        if settings.breakfast_scheduler_enabled:
            app.state.breakfast_scheduler_task = asyncio.create_task(breakfast_scheduler_loop())
        if settings.lost_found_whatsapp_enabled:
            app.state.lost_found_whatsapp_task = asyncio.create_task(lost_found_whatsapp_loop())
        app.state.breakfast_whatsapp_task = asyncio.create_task(breakfast_whatsapp_loop())

    async def shutdown_scheduler() -> None:
        gate = getattr(app.state, "worker_gate", None)
        if gate is not None:
            gate.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await gate
        notification_task = getattr(app.state, "breakfast_whatsapp_task", None)
        if notification_task is not None:
            notification_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await notification_task
        task = getattr(app.state, "breakfast_scheduler_task", None)
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        whatsapp_task = getattr(app.state, "lost_found_whatsapp_task", None)
        if whatsapp_task is not None:
            whatsapp_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await whatsapp_task



    from app.security.cml_web import CmlWebBoundary
    from app.services.cml_identity import resolve_identity
    app.add_middleware(
        CmlWebBoundary, audience='hotel', session_factory=SessionLocal,
        resolve_identity=resolve_identity, ui_root=Path(__file__).parent / 'web_ui',
        hotel_oauth=hotel_mcp.provider, production=central,
    )
    return app



app = create_app()
