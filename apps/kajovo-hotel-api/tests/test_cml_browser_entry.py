"""Cutover denies legacy browser business APIs; native cookies carry no business authority; voice belongs to CML."""

import json

import pytest
from fastapi import FastAPI
from tests.asgi_client import asgi_client
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.auth import router as auth_router
from app.api.routes.users import router as users_router
from app.db.models import AuthSession, Base, PortalUser, PortalUserRole
from app.db.session import get_db
from app.security import auth
from app.security.cml_web import CmlWebBoundary
from app.services.cml_identity import resolve_identity
from tests.test_cml_web import assertion, fixture_key


@pytest.fixture
def entry_backend(tmp_path, monkeypatch):
    monkeypatch.setenv("CML_BROWSER_ENTRY_ONLY", "1")
    monkeypatch.setenv("KAJOVO_API_SESSION_SECRET", "synthetic-entry-session-secret-2026")
    key, jwks = fixture_key()
    keyfile = tmp_path / "public.json"
    keyfile.write_text(json.dumps(jwks))
    monkeypatch.setenv("CML_WEB_JWKS_PATH", str(keyfile))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(auth, "SessionLocal", factory)
    with factory() as db:
        db.add(PortalUser(id=1, first_name="Synthetic", last_name="Local identity", email="entry@example.invalid", password_hash="unused", is_active=True, roles=[PortalUserRole(role="admin")]))
        cookies = {}
        for name, web in [("native", False), ("browser", True)]:
            record = auth.create_session_record(db, principal="entry@example.invalid", role="admin", actor_type="admin", roles=["admin"], active_role="admin", portal_user_id=1, web_activity_session=web)
            cookies[name] = auth.create_session_cookie(record.session_id)
        db.commit()
    app = FastAPI()

    def database():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = database
    app.include_router(auth_router)
    app.include_router(users_router)

    boundary = CmlWebBoundary(app, audience="hotel", session_factory=factory, resolve_identity=resolve_identity, ui_root=tmp_path)
    try:
        with asgi_client(boundary) as client:
            yield client, factory, cookies, key
    finally:
        engine.dispose()


@pytest.mark.parametrize("headers", [{"Sec-Fetch-Site": "same-origin"}, {"Sec-Fetch-Mode": "navigate"}, {"Sec-Fetch-Dest": "empty"}, {"Origin": "https://hotel.hcasc.cz"}, {"User-Agent": "Mozilla/5.0 Safari/605.1"}])
def test_browser_cannot_reuse_native_cookie_for_original_business_api(entry_backend, headers):
    client, factory, cookies, _ = entry_backend
    client.cookies.set(auth.SESSION_COOKIE_NAME, cookies["native"])
    before = None
    with factory() as db:
        before = db.get(PortalUser, 1).first_name
    denied = client.get("/api/v1/users", headers=headers)
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "cml_browser_entry_required"
    assert "entry@example.invalid" not in denied.text
    assert client.patch("/api/v1/users/1", headers=headers, json={"first_name": "Forbidden"}).status_code == 403
    with factory() as db:
        assert db.get(PortalUser, 1).first_name == before
        assert db.scalar(select(AuthSession).where(AuthSession.revoked_at.is_not(None))) is None


def test_persisted_web_session_denies_business_and_has_no_voice_host(entry_backend):
    client, _, cookies, _ = entry_backend
    client.cookies.set(auth.SESSION_COOKIE_NAME, cookies["browser"])
    assert client.get("/api/v1/users").status_code == 403
    assert client.get("/api/auth/profile").status_code == 403
    assert client.get("/api/v1/admin/voice-core/original-identity", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 404
    assert client.get("/api/auth/me").status_code == 403


def test_only_signed_cml_accesses_real_data_and_native_headers_cannot_forge_cml(entry_backend):
    client, _, cookies, key = entry_backend
    client.cookies.set(auth.SESSION_COOKIE_NAME, cookies["native"])
    native = client.get("/api/v1/users", headers={"User-Agent": "hotel-integration-test"})
    assert native.status_code == 403
    assert "entry@example.invalid" not in native.text
    path = "/cml-web/api/v1/users"
    signed = {"Origin": "https://kajovocml.hcasc.cz", "X-CML-Web-Prefix": "/sections/hotel/", "X-CML-Web-Assertion": assertion(key, "hotel", path=path, method="GET", body=b"")}
    assert client.get("/api/v1/users", headers=signed).status_code == 403
    assert client.get(path).status_code == 401
    result = client.get(path, headers=signed)
    assert result.status_code == 200
    assert result.json()[0]["email"] == "entry@example.invalid"
    assert client.get(path, headers=signed).status_code == 401


def test_invalid_cutover_flag_fails_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("CML_BROWSER_ENTRY_ONLY", "mistyped")
    monkeypatch.delenv("CML_WEB_JWKS_PATH", raising=False)
    with pytest.raises(RuntimeError, match="CML_BROWSER_ENTRY_ONLY"):
        CmlWebBoundary(FastAPI(), audience="hotel", session_factory=None, resolve_identity=None, ui_root=tmp_path)


@pytest.mark.parametrize(("method", "suffix"), [
    ("POST", ""), ("PATCH", "/1"), ("PATCH", "/1/active"), ("DELETE", "/1"),
    ("POST", "/1/password/reset-link"), ("POST", "/1/unlock"),
])
def test_native_admin_cannot_change_central_accounts(entry_backend, method, suffix):
    client, factory, cookies, _ = entry_backend
    client.cookies.set(auth.SESSION_COOKIE_NAME, cookies["native"])
    result = client.request(method, "/api/v1/users" + suffix, json={"roles": ["admin"]})
    assert result.status_code == 403
    assert result.json()["detail"]["code"] == "cml_account_management_required"
    with factory() as db:
        assert db.get(PortalUser, 1).email == "entry@example.invalid"


def test_production_cannot_disable_central_account_management(tmp_path, monkeypatch):
    monkeypatch.setenv("CML_BROWSER_ENTRY_ONLY", "0")
    monkeypatch.delenv("CML_WEB_JWKS_PATH", raising=False)
    boundary = CmlWebBoundary(FastAPI(), audience="hotel", session_factory=None,
                              resolve_identity=None, ui_root=tmp_path, production=True)
    with asgi_client(boundary) as client:
        assert client.patch("/api/v1/users/1", json={}).status_code == 403


@pytest.mark.parametrize("route", [
    "auth/login", "auth/admin/login", "auth/request-password-reset", "auth/reset-password",
    "auth/admin/hint", "auth/profile", "auth/unlock", "auth/change-password", "auth/locale",
    "v1/device/register", "v1/device/verify", "v1/device/challenge", "v1/device/status", "v1/admin/profile",
])
def test_local_account_endpoints_are_closed_even_with_a_cookie(entry_backend, route):
    client, _, cookies, _ = entry_backend
    client.cookies.set(auth.SESSION_COOKIE_NAME, cookies["native"])
    for method in ("GET", "POST", "PATCH"):
        response = client.request(method, "/api/" + route)
        assert response.status_code == 403
        assert "set-cookie" not in response.headers


def test_production_worker_handover_and_route_inventory(monkeypatch, tmp_path):
    import asyncio

    from app import main

    marker = tmp_path / "active"
    monkeypatch.setenv("HOTEL_WORKER_GATE", str(marker))
    monkeypatch.setattr(main.settings, "environment", "production")
    monkeypatch.setattr(main.settings, "breakfast_scheduler_enabled", True)
    monkeypatch.setattr(main.settings, "lost_found_whatsapp_enabled", True)
    for name in ("initialize_database", "initialize_warehouses", "ensure_admin_profile"):
        monkeypatch.setattr(main, name, lambda *_args, **_kwargs: pytest.fail("unexpected initialization"))
    started = []

    async def loop():
        started.append(True)
        await asyncio.sleep(60)

    for name in ("breakfast_scheduler_loop", "breakfast_whatsapp_loop", "lost_found_whatsapp_loop"):
        monkeypatch.setattr(main, name, loop)
    app = main.create_app()
    paths = app.openapi()["paths"]
    assert {p for p in paths if p.startswith("/api/auth")} == {"/api/auth/locale"}
    assert not any(p.startswith(("/api/v1/admin/profile", "/api/v1/device")) for p in paths)
    assert all(set(spec) <= {"get", "patch"} for p, spec in paths.items() if p.startswith("/api/v1/users"))

    async def verify():
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0.1)
            assert not started
            marker.touch()
            await asyncio.wait_for(app.state.worker_gate, 2)
            await asyncio.sleep(0)
            assert len(started) == 3
        assert app.state.breakfast_scheduler_task.cancelled()

    asyncio.run(verify())
