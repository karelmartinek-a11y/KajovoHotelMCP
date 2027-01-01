"""Exercise both MCP entry points with the official client and isolated Hotel state."""

import asyncio
import hashlib
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import HTTPException
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.api.hotel_mcp import AUTH_METADATA
from app.db.models import (
    Base,
    BreakfastOrder,
    InventoryEggOrder,
    InventoryItem,
    Issue,
    LostFoundItem,
    LostFoundPhoto,
    PortalUser,
    PortalUserRole,
)
from app.db.session import get_db
from app.db.warehouse import STOCK_TABLES, Warehouse
from app.security.hotel_oauth import (
    BREAKFAST_READ,
    BREAKFAST_WRITE,
    CML,
    ISSUER,
    LOST_FOUND_READ,
    ORIGIN,
    RESOURCE,
)
from app.services import egg_orders, hotel_mcp_file
from tests.test_cml_web import assertion, b64, fixture_key
from tests.test_housekeeping import FakeHousekeepingClient, _reservation

DAY = date(2026, 11, 24)
CALLBACK = "https://chatgpt.com/connector_platform_oauth_redirect"
WEB_CONSENT = "/cml-web/oauth/consent"


def assert_compact_page(result):
    assert [b.type for b in result.content] == ["text"]
    assert json.loads(result.content[0].text) == result.structuredContent
    assert "\n" not in result.content[0].text


@pytest.fixture
def hotel_mcp_app(monkeypatch, tmp_path):
    from app.security.hotel_oauth import SCOPES
    from app.security.reception_grant import SCOPES as RECEPTION_SCOPES

    async def authority(actor, subject=None):
        if actor == "rooms":
            return {"recipients": []}
        return {"allowed": True, "epoch": 1, "scopes": list(RECEPTION_SCOPES if actor == "kajovorecepce" else SCOPES)}

    monkeypatch.setattr("app.security.hotel_authority.decision", authority)
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    media_root = tmp_path / "hotel-media"
    media_root.mkdir()
    portrait = media_root / "fixture.png"
    Image.new("RGB", (2, 2)).save(portrait)
    monkeypatch.setattr(
        "app.api.routes.lost_found.get_settings", lambda: SimpleNamespace(media_root=media_root)
    )
    monkeypatch.setattr(
        "app.api.routes.issues.get_settings", lambda: SimpleNamespace(media_root=media_root)
    )
    with factory.begin() as db:
        for room, guests in (("101", 2), ("102", 1), ("103", 0)):
            db.add(
                BreakfastOrder(
                    service_date=DAY,
                    room_number=room,
                    guest_count=guests,
                    guest_name="Synthetic guest",
                )
            )
        for idx, day in enumerate((23, 24, 24)):
            db.add(
                LostFoundItem(
                    item_type="found",
                    status="new",
                    description=f"Fixture detail {idx}",
                    category="other",
                    location="Reception",
                    event_at=datetime(2026, 11, day, tzinfo=timezone.utc),
                    claimant_name="Fixture claimant",
                    photos=[
                        LostFoundPhoto(
                            id=1,
                            mime_type="image/png",
                            size_bytes=portrait.stat().st_size,
                            file_path="fixture.png",
                            thumb_path="fixture.png",
                        ),
                    ]
                    if idx == 2
                    else [],
                )
            )
        db.add(
            PortalUser(
                id=1,
                email="fixture-hotel@example.invalid",
                first_name="Test",
                last_name="Member",
                is_active=True,
                password_hash="fixture",
                roles=[PortalUserRole(role="recepce")],
            )
        )
    key, jwks = fixture_key()
    keyfile = tmp_path / "hotel-mcp-fixture-jwks.json"
    keyfile.write_text(json.dumps(jwks))
    monkeypatch.setenv("CML_WEB_JWKS_PATH", str(keyfile))
    monkeypatch.setattr(main, "SessionLocal", factory)
    for name in ("initialize_database", "initialize_warehouses", "ensure_admin_profile"):
        monkeypatch.setattr(main, name, lambda *_args, **_kwargs: None)

    async def disabled():
        pass

    for name in ("breakfast_scheduler_loop", "breakfast_whatsapp_loop", "lost_found_whatsapp_loop"):
        monkeypatch.setattr(main, name, disabled)

    app = main.create_app()

    def db_override():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    try:
        yield app, key, factory
    finally:
        engine.dispose()


def signed(key, method, path, body=b"", **claims):
    return {
        "Origin": CML,
        "Content-Type": "application/json",
        "X-CML-Web-Prefix": "/sections/hotel/",
        "X-CML-Web-Assertion": assertion(
            key, "hotel", path=path, method=method, body=body, **claims
        ),
        "X-CSRF-Token": "a" * 43,
    }


class SignedFixtureMember(httpx.Auth):
    def __init__(self, key, permissions):
        self.key = key
        self.claims = {
            "sub": "user:" + str(uuid.uuid4()),
            "nativeId": "1",
            "role": "member",
            "grant": {
                "contract": "kajovo-web-grant/1",
                "permissions": permissions,
                "dataScope": {"kind": "service"},
            },
        }

    async def async_auth_flow(self, request):
        body = await request.aread()
        request.headers.update(
            signed(self.key, request.method, request.url.raw_path.decode(), body, **self.claims)
        )
        yield request


@pytest.mark.parametrize(
    ("write_access", "callback"),
    [(False, CALLBACK), (True, CALLBACK), (False, "http://127.0.0.1:39761/mailai/callback")],
)
def test_oauth_single_module_and_pkce_over_real_application(hotel_mcp_app, write_access, callback):
    app, key, _factory = hotel_mcp_app
    scopes = [BREAKFAST_READ, BREAKFAST_WRITE] if write_access else [BREAKFAST_READ]

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN) as http,
        ):
            current = await http.post("/mcp", json={})
            assert current.status_code == 401
            assert "resource_metadata=" in current.headers["www-authenticate"]
            assert (await http.post("/api/v1/breakfast", json={})).status_code == 403
            server = (await http.get(AUTH_METADATA)).json()
            assert server["issuer"] == ISSUER
            assert server["code_challenge_methods_supported"] == ["S256"]
            registration = await http.post(
                ISSUER + "/register",
                json={
                    "redirect_uris": [callback],
                    "token_endpoint_auth_method": "none",
                    "grant_types": ["authorization_code", "refresh_token"],
                    "response_types": ["code"],
                    **({} if write_access else {"scope": BREAKFAST_READ}),
                },
            )
            assert registration.status_code == 201, registration.text
            client_id = registration.json()["client_id"]
            verifier = "v" * 50
            challenge = b64(hashlib.sha256(verifier.encode()).digest())
            request = {
                "client_id": client_id,
                "response_type": "code",
                "redirect_uri": callback,
                "resource": RESOURCE,
                "code_challenge_method": "S256",
                "code_challenge": challenge,
            }
            owner = {"authzPolicy": "owner-no-additional-prompts/1"}
            if write_access:
                default = await http.get(ISSUER + "/authorize", params=request)
                assert default.status_code == 302
                default_ticket = parse_qs(urlsplit(default.headers["location"]).fragment)["ticket"][
                    0
                ]
                payload = json.dumps({"ticket": default_ticket, "action": "inspect"}).encode()
                default_consent = await http.post(
                    WEB_CONSENT,
                    content=payload,
                    headers=signed(key, "POST", WEB_CONSENT, payload, **owner),
                )
                assert default_consent.json() == {"scopes": [BREAKFAST_READ, LOST_FOUND_READ]}
                request["scope"] = " ".join(scopes)
            else:
                expanded = await http.get(
                    ISSUER + "/authorize",
                    params={**request, "scope": f"{BREAKFAST_READ} {BREAKFAST_WRITE}"},
                )
                assert expanded.status_code == 302
                assert parse_qs(urlsplit(expanded.headers["location"]).query)["error"] == [
                    "invalid_scope"
                ]
            started = await http.get(ISSUER + "/authorize", params=request)
            assert started.status_code == 302
            location = urlsplit(started.headers["location"])
            assert not location.query and location.netloc == urlsplit(CML).netloc
            ticket = parse_qs(location.fragment)["ticket"][0]

            assert (
                await http.get(WEB_CONSENT, headers=signed(key, "GET", WEB_CONSENT, **owner))
            ).status_code == 200
            inspect = json.dumps({"ticket": ticket, "action": "inspect"}).encode()
            inspected = await http.post(
                WEB_CONSENT,
                content=inspect,
                headers=signed(key, "POST", WEB_CONSENT, inspect, **owner),
            )
            expected = {"scopes": scopes}
            if callback != CALLBACK:
                expected["client"] = "MailAI"
            assert inspected.json() == expected
            approve = json.dumps({"ticket": ticket, "action": "approve"}).encode()
            approved = await http.post(
                WEB_CONSENT,
                content=approve,
                headers=signed(key, "POST", WEB_CONSENT, approve, **owner),
            )
            assert approved.status_code == 200
            code = parse_qs(urlsplit(approved.json()["redirect"]).query)["code"][0]
            payload = {
                "client_id": client_id,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": callback,
                "code_verifier": verifier,
                "resource": RESOURCE,
            }
            assert (
                await http.post(ISSUER + "/token", data={**payload, "resource": ORIGIN})
            ).status_code == 400
            exchange = await http.post(ISSUER + "/token", data=payload)
            assert exchange.status_code == 200, exchange.text
            tokens = exchange.json()
            http.headers["Authorization"] = "Bearer " + tokens["access_token"]
            async with (
                streamable_http_client(RESOURCE, http_client=http) as (read, write, *_),
                ClientSession(read, write) as sdk,
            ):
                await sdk.initialize()
                discovery = (await sdk.list_tools()).tools
                assert discovery and all(t.meta["hcasc.cz/applicationVersion"] == "0.1.3" for t in discovery)
                expected_tools = {
                    "hotel_overview_get",
                    "breakfast_day_get",
                    "breakfast_service_list",
                    "breakfast_order_get",
                    "breakfast_daily_export",
                }
                if write_access:
                    expected_tools |= {
                        "breakfast_order_create",
                        "breakfast_order_update",
                        "breakfast_order_delete",
                        "breakfast_diet_set",
                        "breakfast_orders_reactivate",
                        "breakfast_orders_delete",
                        "hotel_operation_get",
                    }
                assert {item.name for item in discovery} == expected_tools
                assert all("title" not in item.inputSchema for item in discovery)
                assert (await sdk.call_tool("hotel_locale_get", {})).isError
                assert (await sdk.call_tool("breakfast_lighting_get", {})).isError
                overview = (await sdk.call_tool("hotel_overview_get", {})).structuredContent
                assert overview.get("open_issues") is None and not overview["warehouses"]
                day = await sdk.call_tool("breakfast_day_get", {"day": DAY.isoformat(), "limit": 1})
                assert not day.isError
                assert day.structuredContent["summary"]["total_guests"] == 3
                assert day.structuredContent["summary"]["total_orders"] == 2
                first = day.structuredContent["items"][0]
                assert first["room_number"] == "101" and "guest_name" not in first
                board = await sdk.call_tool("breakfast_service_list", {"day": DAY.isoformat(), "limit": 1})
                assert not board.isError
                assert_compact_page(board)
                assert board.structuredContent["items"][0]["id"] == first["id"]
                assert board.structuredContent["items"][0]["updated_at"]
                assert board.structuredContent["next_after"] == day.structuredContent["next_after"]
                assert board.structuredContent["summary"] == day.structuredContent["summary"]
                assert (await sdk.call_tool("housekeeping_status_list", {})).isError
                assert (await sdk.call_tool("housekeeping_board_list", {"day": DAY.isoformat()})).isError
                second = await sdk.call_tool(
                    "breakfast_day_get",
                    {"day": DAY.isoformat(), "after": day.structuredContent["next_after"],
                     "revision": day.structuredContent["revision"]},
                )
                assert [item["room_number"] for item in second.structuredContent["items"]] == [
                    "102"
                ]
                data = await sdk.call_tool(
                    "breakfast_order_get", {"order_id": first["id"], "include_reservations": True}
                )
                assert data.structuredContent["reservations"] == []
                denied = await sdk.call_tool("lost_found_list", {})
                assert denied.isError
                if write_access:
                    receipt = await sdk.call_tool(
                        "hotel_operation_get", {"operation_id": str(uuid.uuid4())}
                    )
                    assert receipt.structuredContent["state"] == "not_found"
                    created = await sdk.call_tool(
                        "breakfast_order_create",
                        {
                            "operation_id": str(uuid.uuid4()),
                            "day": DAY.isoformat(),
                            "room_number": "104",
                            "guest_name": "Synthetic OAuth guest",
                            "guest_count": 1,
                        },
                    )
                    assert created.structuredContent["state"] == "completed"
                    order = await sdk.call_tool(
                        "breakfast_order_get", {"order_id": created.structuredContent["record_id"]}
                    )
                    assert order.structuredContent["room_number"] == "104"
                else:
                    scope_denied = await sdk.call_tool(
                        "breakfast_order_delete",
                        {"operation_id": str(uuid.uuid4()), "order_id": first["id"]},
                    )
                    assert scope_denied.isError
                pdf = await sdk.call_tool("breakfast_daily_export", {"day": DAY.isoformat()})
                link = pdf.structuredContent["href"].replace(CML + "/sections/hotel", "/cml-web")
                response = await http.get(link, headers=signed(key, "GET", link, **owner))
                assert response.status_code == 200 and response.content.startswith(b"%PDF-")

            refresh_params = {
                "client_id": client_id,
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
                "resource": RESOURCE,
            }
            assert (
                await http.post(
                    ISSUER + "/token",
                    data={**refresh_params, "scope": LOST_FOUND_READ},
                )
            ).status_code == 400
            revoked = await http.post(
                ISSUER + "/revoke",
                data={
                    "client_id": client_id,
                    "token": tokens["refresh_token"],
                    "token_type_hint": "refresh_token",
                },
            )
            assert revoked.status_code == 200, revoked.text
            assert (await http.post("/mcp", json={})).status_code == 401

    asyncio.run(run())


def test_signed_member_discovery_follows_cml_grants_even_in_an_open_session(hotel_mcp_app):
    app, key, factory = hotel_mcp_app
    claims = {
        "sub": "user:" + str(uuid.uuid4()),
        "nativeId": "1",
        "role": "member",
        "grant": {
            "contract": "kajovo-web-grant/1",
            "permissions": ["hotel.lostfound"],
            "dataScope": {"kind": "service"},
        },
    }

    class SignedMember(httpx.Auth):
        async def async_auth_flow(self, request):
            body = await request.aread()
            request.headers.update(
                signed(key, request.method, request.url.raw_path.decode(), body, **claims)
            )
            yield request

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url=ORIGIN,
                auth=SignedMember(),
            ) as http,
            streamable_http_client(ORIGIN + "/cml-web/mcp", http_client=http) as (read, write, *_),
            ClientSession(read, write) as sdk,
        ):
            await sdk.initialize()
            names = {tool.name for tool in (await sdk.list_tools()).tools}
            assert names == {
                "hotel_locale_get",
                "hotel_locale_set",
                "hotel_overview_get",
                "lost_found_list",
                "lost_found_get",
                "lost_found_photo_get",
                "lost_found_create",
                "lost_found_update",
                "lost_found_delete",
                "lost_found_photo_add",
                "hotel_operation_get",
            }
            blocked = await sdk.call_tool("breakfast_day_get", {"day": DAY.isoformat()})
            assert blocked.isError
            first = (
                await sdk.call_tool(
                    "lost_found_list",
                    {"item_type": "found", "limit": 1},
                )
            ).structuredContent
            second = (
                await sdk.call_tool(
                    "lost_found_list",
                    {"item_type": "found", "before_id": first["next_before_id"]},
                )
            ).structuredContent
            assert [item["id"] for item in first["items"] + second["items"]] == [3, 2, 1]
            detail = (await sdk.call_tool("lost_found_get", {"item_id": 3})).structuredContent
            assert detail["description"] == "Fixture detail 2"
            assert [photo["id"] for photo in detail["photos"]] == [1]
            assert detail["handover"] is None and detail["whatsapp_notification"] is None
            handover = await sdk.call_tool(
                "lost_found_get", {"item_id": 3, "include_handover": True}
            )
            assert handover.structuredContent["handover"]["claimant_name"] == "Fixture claimant"
            photo = await sdk.call_tool(
                "lost_found_photo_get", {"item_id": 3, "photo_id": 1, "kind": "original"}
            )
            assert photo.structuredContent["kind"] == "photo"
            download = photo.structuredContent["href"].replace(CML + "/sections/hotel", "/cml-web")
            file = await http.get(download)
            assert file.status_code == 200 and file.content.startswith(b"\x89PNG")
            matches = await sdk.call_tool("lost_found_list", {"search": "DETAIL 2"})
            assert [item["id"] for item in matches.structuredContent["items"]] == [3]
            day_filter = await sdk.call_tool(
                "lost_found_list", {"start_day": DAY.isoformat(), "end_day": DAY.isoformat()}
            )
            assert [item["id"] for item in day_filter.structuredContent["items"]] == [3, 2]
            created = await sdk.call_tool(
                "lost_found_create",
                {
                    "operation_id": str(uuid.uuid4()),
                    "item": {"item_type": "lost", "description": "Synthetic member report"},
                },
            )
            assert created.structuredContent["state"] == "completed"
            blocked_write = await sdk.call_tool(
                "breakfast_orders_delete",
                {"operation_id": str(uuid.uuid4()), "start_day": DAY.isoformat()},
            )
            assert blocked_write.isError
            consent = await http.get(WEB_CONSENT)
            assert consent.status_code == 401
            with factory.begin() as db:
                db.get(PortalUser, 1).is_active = False
            assert {tool.name for tool in (await sdk.list_tools()).tools} == names
            saved = await sdk.call_tool("lost_found_create", {
                "operation_id": str(uuid.uuid4()),
                "item": {"item_type": "lost", "description": "Signed permission only"},
            })
            assert saved.structuredContent["state"] == "completed"
            operation = saved.structuredContent["operation_id"]
            assert (await sdk.call_tool("hotel_overview_get", {})).structuredContent["new_lost_found"] == 5
            claims["grant"]["permissions"] = ["hotel.breakfast"]
            changed = {tool.name for tool in (await sdk.list_tools()).tools}
            assert "breakfast_day_get" in changed and "lost_found_list" not in changed
            assert (await sdk.call_tool("lost_found_list", {"item_type": "found"})).isError
            assert (await sdk.call_tool("hotel_operation_get", {"operation_id": operation})).isError
            assert (await sdk.call_tool("hotel_overview_get", {})).structuredContent.get("new_lost_found") is None
            claims.pop("grant")
            assert (await http.post("/cml-web/mcp", json={})).status_code == 401

    asyncio.run(run())


def test_writes_reuse_native_actions_and_resume_only_the_original_receipt(
    hotel_mcp_app, monkeypatch
):
    app, key, _factory = hotel_mcp_app

    decoded = BytesIO()
    Image.new("RGB", (2, 2)).save(decoded, format="PNG")
    raw_image = decoded.getvalue()
    monkeypatch.setattr(
        hotel_mcp_file, "_address", lambda url: ("files.example.invalid", "192.0.2.1", "/photo")
    )
    monkeypatch.setattr(hotel_mcp_file, "_receive", lambda *_: BytesIO(raw_image))

    class SignedOwner(httpx.Auth):
        async def async_auth_flow(self, request):
            body = await request.aread()
            request.headers.update(
                signed(
                    key,
                    request.method,
                    request.url.raw_path.decode(),
                    body,
                    authzPolicy="owner-no-additional-prompts/1",
                )
            )
            yield request

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url=ORIGIN,
                auth=SignedOwner(),
            ) as http,
            streamable_http_client(ORIGIN + "/cml-web/mcp", http_client=http) as (
                stream,
                writer,
                *_,
            ),
            ClientSession(stream, writer) as sdk,
        ):
            await sdk.initialize()

            async def run_tool(name, **args):
                result = await sdk.call_tool(name, args)
                assert not result.isError, result.content
                return result.structuredContent

            existing_ids = {
                item["id"]
                for item in (await run_tool("breakfast_day_get", day=DAY.isoformat()))["items"]
            }
            order_input = {
                "operation_id": str(uuid.uuid4()),
                "day": DAY.isoformat(),
                "room_number": "104",
                "guest_name": "Synthetic booking",
                "guest_count": 2,
            }
            created = await run_tool("breakfast_order_create", **order_input)
            assert created["state"] == "completed" and created["http_status"] == 201
            assert created["record_id"] not in existing_ids
            assert await run_tool("breakfast_order_create", **order_input) == created
            assert (
                await run_tool(
                    "hotel_operation_get",
                    operation_id=order_input["operation_id"],
                )
                == created
            )
            altered = await sdk.call_tool(
                "breakfast_order_create",
                {**order_input, "guest_count": 3},
            )
            assert altered.isError and "WEB_REQUEST_CONFLICT" in altered.content[0].text

            order_id = created["record_id"]
            updated = await run_tool(
                "breakfast_order_update",
                operation_id=str(uuid.uuid4()),
                order_id=order_id,
                expected_updated_at=created["updated_at"],
                changes={"guest_count": 4},
            )
            assert updated["state"] == "completed", updated
            detail = await run_tool("breakfast_order_get", order_id=order_id)
            assert detail["guest_count"] == 4
            served = await run_tool(
                "breakfast_order_update",
                operation_id=str(uuid.uuid4()),
                order_id=order_id,
                expected_updated_at=detail["updated_at"],
                changes={"status": "served"},
            )
            assert served["state"] == "completed"
            page = await run_tool("breakfast_day_get", day=DAY.isoformat(), limit=1)
            assert (page["served_guests"], page["remaining_guests"]) == (4, 3)
            reset = await run_tool(
                "breakfast_orders_reactivate",
                operation_id=str(uuid.uuid4()),
                day=DAY.isoformat(),
            )
            assert reset["state"] == "completed" and reset["http_status"] == 204
            assert (await sdk.call_tool("breakfast_day_get", {
                "day": DAY.isoformat(), "revision": page["revision"], "after": page["next_after"],
            })).isError
            assert (await run_tool("breakfast_order_get", order_id=order_id))["status"] == "pending"
            diet = await run_tool(
                "breakfast_diet_set",
                operation_id=str(uuid.uuid4()),
                order_id=order_id,
                reservation_id="fixture-no-reservation",
                version=1,
                kind="diet_no_milk",
                enabled=True,
            )
            assert diet["state"] == "rejected" and diet["http_status"] == 409

            deleted = await run_tool(
                "breakfast_order_delete",
                operation_id=str(uuid.uuid4()),
                order_id=order_id,
            )
            assert deleted["state"] == "completed" and deleted["http_status"] == 204
            assert (await sdk.call_tool("breakfast_order_get", {"order_id": order_id})).isError
            next_day = (DAY + timedelta(days=1)).isoformat()
            outside = await run_tool(
                "breakfast_order_create",
                **{**order_input, "operation_id": str(uuid.uuid4()), "day": next_day},
            )
            invalid_range = await run_tool(
                "breakfast_orders_delete",
                operation_id=str(uuid.uuid4()),
                start_day=next_day,
                end_day=DAY.isoformat(),
            )
            assert invalid_range["state"] == "rejected" and invalid_range["http_status"] == 400
            assert (await run_tool("breakfast_day_get", day=DAY.isoformat()))["items"]
            cleared = await run_tool(
                "breakfast_orders_delete",
                operation_id=str(uuid.uuid4()),
                start_day=(DAY - timedelta(days=1)).isoformat(),
                end_day=DAY.isoformat(),
            )
            assert cleared["state"] == "completed" and cleared["http_status"] == 204
            assert not (await run_tool("breakfast_day_get", day=DAY.isoformat()))["items"]
            assert (await run_tool("breakfast_order_get", order_id=outside["record_id"]))[
                "room_number"
            ] == "104"

            saved = await run_tool(
                "lost_found_create",
                operation_id=str(uuid.uuid4()),
                item={
                    "item_type": "lost",
                    "description": "Synthetic property",
                    "room_number": "104",
                },
            )
            assert saved["state"] == "completed", saved
            item_id = saved["record_id"]
            upload = {
                "operation_id": str(uuid.uuid4()),
                "item_id": item_id,
                "file": {
                    "file_id": "synthetic-file",
                    "download_url": "https://files.example.invalid/photo",
                },
            }
            photo = await run_tool("lost_found_photo_add", **upload)
            assert photo["state"] == "completed" and photo["photo_id"]
            assert await run_tool("lost_found_photo_add", **upload) == photo
            entry = await run_tool("lost_found_get", item_id=item_id)
            assert [asset["id"] for asset in entry["photos"]] == [photo["photo_id"]]
            schema = next(
                item
                for item in (await sdk.list_tools()).tools
                if item.name == "lost_found_photo_add"
            )
            assert schema.model_dump(mode="json", by_alias=True)["_meta"]["openai/fileParams"] == [
                "file"
            ]
            denied = await run_tool(
                "lost_found_update",
                operation_id=str(uuid.uuid4()),
                item_id=item_id,
                expected_updated_at="2000-01-01T00:00:00",
                changes={"description": "Too old"},
            )
            assert denied["state"] == "rejected" and denied["http_status"] == 409
            applied = await run_tool(
                "lost_found_update",
                operation_id=str(uuid.uuid4()),
                item_id=item_id,
                expected_updated_at=saved["updated_at"],
                changes={"description": "Updated property"},
            )
            assert applied["state"] == "completed"
            data = await run_tool("lost_found_get", item_id=item_id)
            assert data["description"] == "Updated property"
            deleted = await run_tool(
                "lost_found_delete", operation_id=str(uuid.uuid4()), item_id=item_id
            )
            assert deleted["state"] == "completed"
            assert (await sdk.call_tool("lost_found_get", {"item_id": item_id})).isError

    asyncio.run(run())


def test_photo_url_cannot_resolve_to_a_private_address():
    reference = hotel_mcp_file.ChatFile(
        file_id="synthetic",
        download_url="https://127.0.0.1/photo",
    )
    with pytest.raises(HTTPException) as error:
        hotel_mcp_file.download_photo(reference)
    assert error.value.status_code == 422


def test_issues_member_has_only_the_granted_catalog_and_uses_native_actions(
    hotel_mcp_app, monkeypatch
):
    app, key, factory = hotel_mcp_app
    with factory.begin() as db:
        db.add_all(
            [
                Issue(title="Synthetic issue one", location="Corridor", room_number="104"),
                Issue(title="Synthetic issue two", location="Reception", room_number="104"),
            ]
        )
    raw = BytesIO()
    Image.new("RGB", (2, 2)).save(raw, format="PNG")
    monkeypatch.setattr(
        hotel_mcp_file, "_address", lambda _: ("files.example.invalid", "192.0.2.1", "/image")
    )
    monkeypatch.setattr(hotel_mcp_file, "_receive", lambda *_: BytesIO(raw.getvalue()))

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url=ORIGIN,
                auth=SignedFixtureMember(key, ["hotel.issues"]),
            ) as http,
            streamable_http_client(ORIGIN + "/cml-web/mcp", http_client=http) as (read, write, *_),
            ClientSession(read, write) as sdk,
        ):
            await sdk.initialize()
            catalog = (await sdk.list_tools()).tools
            assert {tool.name for tool in catalog} == {
                "hotel_locale_get",
                "hotel_locale_set",
                "hotel_overview_get",
                "issue_list",
                "issue_get",
                "issue_photo_get",
                "issue_create",
                "issue_update",
                "issue_delete",
                "issue_photo_add",
                "hotel_operation_get",
            }
            denied = await sdk.call_tool("breakfast_day_get", {"day": DAY.isoformat()})
            assert denied.isError

            async def call(name, **args):
                result = await sdk.call_tool(name, args)
                assert not result.isError, result.content
                return result.structuredContent

            assert (await call("issue_list", search="%"))["items"] == []
            assert (await call("hotel_overview_get"))["open_issues"] == 2
            first = await call("issue_list", room_number="104", limit=1)
            second = await call(
                "issue_list", room_number="104", limit=1, before_id=first["next_before_id"]
            )
            assert [item["id"] for item in first["items"] + second["items"]] == [2, 1]
            created = await call(
                "issue_create",
                operation_id=str(uuid.uuid4()),
                issue={"title": "Test door", "location": "Third corridor", "priority": "high"},
            )
            assert created["state"] == "completed"
            issue_id = created["record_id"]
            stale = await call(
                "issue_update",
                issue_id=issue_id,
                operation_id=str(uuid.uuid4()),
                expected_updated_at="2000-01-01T00:00:00",
                changes={"status": "resolved"},
            )
            assert stale["http_status"] == 409
            update = await call(
                "issue_update",
                issue_id=issue_id,
                operation_id=str(uuid.uuid4()),
                expected_updated_at=created["updated_at"],
                changes={"status": "in_progress"},
            )
            assert update["state"] == "completed"

            upload = {
                "issue_id": issue_id,
                "operation_id": str(uuid.uuid4()),
                "file": {
                    "file_id": "fixture",
                    "download_url": "https://files.example.invalid/image",
                },
            }
            photo = await call("issue_photo_add", **upload)
            assert photo["state"] == "completed"
            assert await call("issue_photo_add", **upload) == photo
            detail = await call("issue_get", issue_id=issue_id)
            assert detail["status"] == "in_progress" and detail["in_progress_at"]
            assert [item["id"] for item in detail["photos"]] == [photo["photo_id"]]
            assert "file_path" not in detail["photos"][0]
            link = await call(
                "issue_photo_get", issue_id=issue_id, photo_id=photo["photo_id"], kind="original"
            )
            response = await http.get(link["href"].replace(CML + "/sections/hotel", "/cml-web"))
            assert response.status_code == 200 and response.content == raw.getvalue()
            deleted = await call("issue_delete", issue_id=issue_id, operation_id=str(uuid.uuid4()))
            assert deleted["http_status"] == 204
            assert (await sdk.call_tool("issue_get", {"issue_id": issue_id})).isError

    asyncio.run(run())


def test_housekeeping_keeps_the_native_room_and_amenity_checks(hotel_mcp_app, monkeypatch):
    app, key, factory = hotel_mcp_app
    day = date(2026, 9, 17)
    client = FakeHousekeepingClient()
    reservation = _reservation(
        "stay-101",
        "room-101",
        "101 KOMFORT",
        arrival=day.isoformat(),
        departure="2026-09-18",
        label="Fixture guest",
        persons=2,
    )
    reservation["bill"] = {"bill_item": [{"label": "Dětská postýlka", "quantity": 1}]}
    monkeypatch.setattr(client, "blocks_for_day", lambda day: [])
    monkeypatch.setattr(client, "reservations_for_day", lambda day, **_: [reservation])
    monkeypatch.setattr("app.services.housekeeping.current_hotel_date", lambda: day)
    monkeypatch.setattr("app.api.routes.housekeeping._client", lambda: client)
    with factory.begin() as db:
        db.get(PortalUser, 1).roles[0].role = "snídaně"

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url=ORIGIN,
                auth=SignedFixtureMember(key, ["hotel.rooms"]),
            ) as http,
            streamable_http_client(ORIGIN + "/cml-web/mcp", http_client=http) as (read, write, *_),
            ClientSession(read, write) as sdk,
        ):
            await sdk.initialize()
            assert {item.name for item in (await sdk.list_tools()).tools} == {
                "hotel_locale_get",
                "hotel_locale_set",
                "housekeeping_status_list",
                "housekeeping_rooms_list",
                "housekeeping_board_list",
                "housekeeping_room_get",
                "housekeeping_room_status_set",
                "housekeeping_requirement_confirm",
                "housekeeping_amenity_set",
                "hotel_operation_get",
            }
            assert (await sdk.call_tool("issue_list", {})).isError

            async def call(name, **args):
                result = await sdk.call_tool(name, args)
                assert not result.isError, result.content
                if name in {"housekeeping_status_list", "housekeeping_rooms_list", "housekeeping_board_list"}:
                    assert_compact_page(result)
                return result.structuredContent

            same_day = {"day": day.isoformat()}
            live = await call("housekeeping_status_list")
            assert live["rooms"][0]["housekeeping_status_key"] == "dirty"
            assert all(set(item) == {"room_id", "room_number", "floor", "housekeeping_status_key",
                                     "housekeeping_status"} for item in live["rooms"])
            page = await call("housekeeping_rooms_list", **same_day, limit=1)
            assert page["items"][0]["room_id"] == "room-101"
            assert page["items"][0]["arrival_count"] == 1
            assert "guest_label" not in page["items"][0]
            board = await call("housekeeping_board_list", **same_day, number_contains="01")
            assert [v["room"]["room_id"] for v in board["items"]] == ["room-101"]
            assert len(board["items"][0]["reservations"]["arrivals"]) == 1
            assert (await sdk.call_tool("breakfast_service_list", same_day)).isError
            next_page = await call(
                "housekeeping_rooms_list", **same_day, after_room_id=page["next_after_room_id"]
            )
            assert next_page["items"][0]["room_id"] == "room-102"
            room = {"room_id": "room-101", **same_day}
            detail = await call("housekeeping_room_get", **room)
            assert detail["room"]["housekeeping_status_key"] == "dirty"
            assert detail["reservations"] is None

            rejected = await call(
                "housekeeping_room_status_set",
                **room,
                operation_id=str(uuid.uuid4()),
                status="clean",
                expected_status="painted",
            )
            assert rejected["http_status"] == 409 and client.patch_body is None
            change = {
                **room,
                "operation_id": str(uuid.uuid4()),
                "status": "clean",
                "expected_status": "dirty",
            }
            saved = await call("housekeeping_room_status_set", **change)
            assert saved["state"] == "completed"
            assert client.patch_body["room_status_id"] == "clean-id"
            client.patch_body = None
            assert await call("housekeeping_room_status_set", **change) == saved
            assert client.patch_body is None
            detail = await call("housekeeping_room_get", **room, include_reservations=True)
            assert detail["room"]["housekeeping_status_key"] == "clean"
            assert detail["reservations"]["arrivals"][0]["reservation_id"] == "stay-101"

            ready = {
                **room,
                "reservation_id": "stay-101",
                "kind": "cot",
                "version": 0,
                "quantity": 1,
            }
            wrong = await call(
                "housekeeping_requirement_confirm",
                **{**ready, "quantity": 2},
                operation_id=str(uuid.uuid4()),
            )
            assert wrong["http_status"] == 409
            confirmed = await call(
                "housekeeping_requirement_confirm", **ready, operation_id=str(uuid.uuid4())
            )
            assert confirmed["state"] == "completed"
            stay = (await call("housekeeping_room_get", **room, include_reservations=True))[
                "reservations"
            ]["arrivals"][0]
            assert stay["amenities"] == [
                {"kind": "cot", "state": "green", "version": 1, "active": True}
            ]
            manual = {**room, "reservation_id": "stay-101", "kind": "dog"}
            for action, version, extra in (
                ("add", 0, {}),
                ("set_state", 1, {"state": "green"}),
                ("remove", 2, {}),
            ):
                changed = await call(
                    "housekeeping_amenity_set",
                    **manual,
                    action=action,
                    version=version,
                    operation_id=str(uuid.uuid4()),
                    **extra,
                )
                assert changed["state"] == "completed"
            stay = (await call("housekeeping_room_get", **room, include_reservations=True))[
                "reservations"
            ]["arrivals"][0]
            dog = next(amenity for amenity in stay["amenities"] if amenity["kind"] == "dog")
            assert dog == {"kind": "dog", "state": "green", "version": 3, "active": False}

    asyncio.run(run())


def test_inventory_resolves_only_the_scoped_warehouse_and_reuses_native_transactions(
    hotel_mcp_app, monkeypatch, tmp_path
):
    app, key, _factory = hotel_mcp_app
    media_root = tmp_path / "inventory-media"
    monkeypatch.setattr(
        "app.api.routes.inventory.get_settings", lambda: SimpleNamespace(media_root=media_root)
    )
    monkeypatch.setattr("app.db.warehouse.separate_warehouse_databases", lambda: True)
    monkeypatch.setattr("app.api.routes.inventory.separate_warehouse_databases", lambda: True)
    engines = {
        warehouse: create_engine(f"sqlite:///{tmp_path / (warehouse.value + '.sqlite')}")
        for warehouse in Warehouse
    }
    for engine in engines.values():
        Base.metadata.create_all(engine, tables=STOCK_TABLES)
    monkeypatch.setattr("app.db.warehouse.warehouse_engine", lambda _, value: engines[value])
    with sessionmaker(engines[Warehouse.BREAKFAST]).begin() as db:
        db.add_all(
            [
                InventoryItem(name="Synthetic oat", unit="g", current_stock=12, min_stock=12),
                InventoryItem(name="Synthetic oat", unit="g", current_stock=8, min_stock=2),
            ]
        )
    with sessionmaker(engines[Warehouse.DRUGSTORE]).begin() as db:
        db.add(InventoryItem(name="Other warehouse", unit="ks", current_stock=99, min_stock=1))
    raw = BytesIO()
    Image.new("RGB", (2, 2)).save(raw, format="PNG")
    monkeypatch.setattr(
        hotel_mcp_file, "_address", lambda _: ("files.example.invalid", "192.0.2.1", "/image")
    )
    monkeypatch.setattr(hotel_mcp_file, "_receive", lambda *_: BytesIO(raw.getvalue()))

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url=ORIGIN,
                auth=SignedFixtureMember(key, ["hotel.inventory.snidane"]),
            ) as http,
            streamable_http_client(ORIGIN + "/cml-web/mcp", http_client=http) as (read, write, *_),
            ClientSession(read, write) as sdk,
        ):
            await sdk.initialize()
            catalog = {item.name: item.inputSchema for item in (await sdk.list_tools()).tools}
            assert len(catalog) == 24 and "issue_list" not in catalog
            result = await sdk.call_tool("hotel_overview_get", {})
            assert result.structuredContent["warehouses"] == {
                "snidane": {"items": 2, "totals_by_unit": {"g": 20}}
            }
            assert catalog["inventory_items_list"]["$defs"]["Warehouse"]["enum"] == ["snidane"]
            assert catalog["inventory_movement_add"]["$defs"]["Warehouse"]["enum"] == ["snidane"]
            denied = await sdk.call_tool(
                "inventory_item_get", {"warehouse": "drogerie", "item_id": 1}
            )
            assert denied.isError

            async def call(name, **args):
                result = await sdk.call_tool(name, {"warehouse": "snidane", **args})
                assert not result.isError, result.content
                return result.structuredContent

            assert not (await call("inventory_items_list", below_minimum=True))["items"]
            assert [r["id"] for r in (await call("inventory_items_list", low_stock=True))["items"]] == [1]
            page = await call("inventory_items_list", search="synthetic oat", limit=1)
            second = await call("inventory_items_list", limit=1, after_id=page["next_id"])
            assert [item["id"] for item in page["items"] + second["items"]] == [1, 2]
            item = await call("inventory_item_get", item_id=1)
            updated = await call(
                "inventory_item_update",
                operation_id=str(uuid.uuid4()),
                item_id=1,
                expected_updated_at=item["updated_at"],
                changes={"min_stock": 6},
            )
            assert updated["state"] == "completed"
            move = {
                "operation_id": str(uuid.uuid4()),
                "item_id": 1,
                "movement": {
                    "movement_type": "out",
                    "quantity": 3,
                    "document_date": DAY.isoformat(),
                },
            }
            receipt = await call("inventory_movement_add", **move)
            assert receipt["state"] == "completed"
            assert await call("inventory_movement_add", **move) == receipt
            assert (await call("inventory_item_get", item_id=1))["current_stock"] == 9
            movement_id = receipt["record_id"]
            movement = await call("inventory_movement_get", movement_id=movement_id)
            assert movement["quantity"] == 3 and movement["document_number"].startswith("VY-")

            created = await call(
                "inventory_card_create",
                operation_id=str(uuid.uuid4()),
                card={
                    "card_type": "out",
                    "card_date": DAY.isoformat(),
                    "items": [
                        {"ingredient_id": 1, "quantity_base": 2},
                        {"ingredient_id": 2, "quantity_base": 4},
                    ],
                },
            )
            assert created["state"] == "completed"
            card_id = created["record_id"]
            assert (await call("inventory_cards_list"))["items"][0]["id"] == card_id
            card = await call("inventory_card_get", card_id=card_id, limit=1)
            other_line = await call(
                "inventory_card_get", card_id=card_id, after_id=card["lines"]["next_id"]
            )
            assert {
                line["ingredient_id"]
                for line in card["lines"]["items"] + other_line["lines"]["items"]
            } == {1, 2}
            filtered = await call("inventory_movements_list", search="Synthetic oat", movement_type=movement["movement_type"])
            assert movement_id in {row["id"] for row in filtered["items"]}
            assert not (await call("inventory_movements_list", search="%_"))["items"]
            first_move = await call("inventory_movements_list", item_id=1, limit=1)
            next_move = await call(
                "inventory_movements_list", item_id=1, before_id=first_move["next_id"], limit=1
            )
            assert next_move["items"][0]["id"] == movement_id
            assert (await call("inventory_item_get", item_id=2))["current_stock"] == 4
            card_deleted = await call(
                "inventory_card_delete", operation_id=str(uuid.uuid4()), card_id=card_id
            )
            assert card_deleted["http_status"] == 204
            assert (await call("inventory_item_get", item_id=2))["current_stock"] == 8
            move_deleted = await call(
                "inventory_movement_delete",
                operation_id=str(uuid.uuid4()),
                item_id=1,
                movement_id=movement_id,
            )
            assert move_deleted["http_status"] == 204
            assert (await call("inventory_item_get", item_id=1))["current_stock"] == 12
            activity = await call("inventory_item_activity", item_id=1)
            assert "movement_delete" in {row["action"] for row in activity["items"]}
            blocked = await call("inventory_item_delete", operation_id=str(uuid.uuid4()), item_id=1)
            assert blocked["http_status"] == 400

            photo = await call(
                "inventory_pictogram_set",
                operation_id=str(uuid.uuid4()),
                item_id=2,
                file={
                    "file_id": "inventory-fixture",
                    "download_url": "https://files.example.invalid/image",
                },
            )
            assert photo["state"] == "completed"
            image_link = await call("inventory_pictogram_get", item_id=2, kind="original")
            assert image_link["href"].endswith("warehouse=snidane")
            pdf = await call("inventory_stocktake_pdf")
            assert pdf["href"].endswith("stocktake/pdf?warehouse=snidane")

    try:
        asyncio.run(run())
    finally:
        for engine in engines.values():
            engine.dispose()


@pytest.mark.parametrize("warehouse", ["snidane", "drogerie"])
def test_egg_order_mcp_reuses_pending_mail_receipt_and_exact_repeat_confirmation(
    hotel_mcp_app, monkeypatch, warehouse
):
    app, key, factory = hotel_mcp_app
    recipient = "supplier@example.invalid"
    calls = []

    async def fake_mail(config, payload):
        assert config == {"recipient": recipient}
        order_id = payload["send_intent_id"]
        calls.append((payload["kind"], order_id))
        if payload["kind"] == "send":
            raise TimeoutError
        with factory() as db:
            order = db.get(InventoryEggOrder, order_id)
            assert order is not None
            digest = order.content_hash
        return {
            "receipt": {
                "send_intent_id": order_id,
                "idempotency_key": order_id,
                "content_hash": digest,
                "smtp_state": "accepted",
                "operation_id": str(uuid.uuid4()),
                "accepted_recipient_addresses": [recipient],
            }
        }

    monkeypatch.setattr(egg_orders, "mail_config", lambda: {"recipient": recipient})
    monkeypatch.setattr(egg_orders, "call_mail", fake_mail)

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url=ORIGIN,
                auth=SignedFixtureMember(key, ["hotel.inventory." + warehouse]),
            ) as http,
            streamable_http_client(ORIGIN + "/cml-web/mcp", http_client=http) as (read, write, *_),
            ClientSession(read, write) as sdk,
        ):
            await sdk.initialize()

            async def call(name, **args):
                result = await sdk.call_tool(name, args)
                assert not result.isError, result.content
                return result.structuredContent

            assert "inventory_egg_order_submit" in {t.name for t in (await sdk.list_tools()).tools}
            assert (await call("inventory_egg_order_latest"))["order"] is None
            ident = str(uuid.uuid4())
            first = await call("inventory_egg_order_submit", operation_id=ident)
            assert first["outcome"]["state"] == "unknown"
            assert await call("inventory_egg_order_submit", operation_id=ident) == first
            repeat = str(uuid.uuid4())
            busy = await call("inventory_egg_order_submit", operation_id=repeat)
            assert busy["outcome"] == {"state": "busy", "id": ident}
            resolved = await call("inventory_egg_order_status", order_id=ident)
            assert resolved["state"] == "sent"
            assert (await call("inventory_egg_order_latest"))["order"] == resolved
            confirmation = await call("inventory_egg_order_submit", operation_id=repeat)
            details = confirmation["outcome"]
            assert details["state"] == "confirm" and details["previous_id"] == ident
            wrong = await call(
                "inventory_egg_order_submit",
                operation_id=repeat,
                confirmed_previous_id=ident,
                confirmed_delivery_date="2000-01-01",
            )
            assert wrong == confirmation
            assert calls == [("send", ident), ("status", ident)]
            authorized = await call(
                "inventory_egg_order_submit",
                operation_id=repeat,
                confirmed_previous_id=ident,
                confirmed_delivery_date=details["delivery_date"],
            )
            assert authorized["outcome"]["state"] == "unknown"
            assert calls[-1] == ("send", repeat)

    asyncio.run(run())


def test_reception_machine_binding(hotel_mcp_app, monkeypatch, tmp_path):
    import secrets

    from app.security import reception_grant as grant

    app, _, _ = hotel_mcp_app
    secret = secrets.token_urlsafe(32)
    digest = tmp_path / "digest"
    digest.write_text(hashlib.sha256(f"{grant.CLIENT}:{secret}".encode()).hexdigest())
    monkeypatch.setattr(grant, "DIGEST", digest)
    monkeypatch.setattr("app.api.routes.recepce.today", lambda: DAY - timedelta(days=1))

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN) as http,
        ):
            fields = dict(resource=RESOURCE, grant_type="client_credentials", scope=grant.SCOPE)
            auth = (grant.CLIENT, secret)
            url = ISSUER + "/token"
            assert (await http.post(url, data=fields, auth=(grant.CLIENT, "bad"))).status_code == 401
            assert (await http.post(url, data=dict(fields, resource=CML), auth=auth)).status_code == 400
            result = await http.post(url, data=fields, auth=auth)
            assert result.status_code == 200
            assert result.json()["expires_in"] == 300
            http.headers["Authorization"] = "Bearer " + result.json()["access_token"]
            async with (
                streamable_http_client(RESOURCE, http_client=http) as (read, write, *_),
                ClientSession(read, write) as sdk,
            ):
                await sdk.initialize()
                assert {t.name for t in (await sdk.list_tools()).tools} == {
                    "reception_panel", "reception_service_context"}
                stay = dict(reservation_id="stay", checked_in="2026-11-20T14:00:00Z", checked_out=None)
                monkeypatch.setattr("app.api.routes.recepce.rooms", lambda db: {
                    "date": DAY-timedelta(days=1), "rooms": [
                        dict(room_number="101", arrivals=[], departures=[], stays=[stay])]})
                selection = dict(room="101", reservation_id="stay", service="linen")
                ctx = await sdk.call_tool("reception_service_context", {"selection": selection})
                assert not ctx.isError, ctx.content
                assert ctx.structuredContent["selection"] == selection
                assert ctx.structuredContent["recipients"] == []
                stay["checked_out"] = "2026-11-23T09:00:00Z"
                assert (await sdk.call_tool("reception_service_context", {"selection": selection})).isError
                assert (await sdk.call_tool("breakfast_day_get", {"day": str(DAY)})).isError
                assert (await sdk.call_tool("reception_panel", {"section": "other"})).isError
                for section in ("finds", "breakfast"):
                    part = await sdk.call_tool("reception_panel", {"section": section})
                    assert not part.isError, part.content
                    assert len(part.structuredContent["items"]) == (3 if section == "finds" else 2)
                    assert "claimant_name" not in str(part.structuredContent)
            digest.unlink()
            assert (await http.post("/mcp", json={})).status_code == 401

    asyncio.run(run())


def test_reception_scoped_writes_and_receipt(hotel_mcp_app, monkeypatch, tmp_path):
    import secrets

    from app.security import reception_grant as grant

    app, _, factory = hotel_mcp_app
    with factory.begin() as db:
        order = db.get(BreakfastOrder, 1)
        order.source_key = f"{DAY}|stay"
        order.reservation_details_json = json.dumps({"stay": {"diners": [
            {"id": "a", "name": "First"}, {"id": "b", "name": "Second"}]}})
    secret = secrets.token_urlsafe(32)
    digest = tmp_path / "digest"
    digest.write_text(hashlib.sha256(f"{grant.CLIENT}:{secret}".encode()).hexdigest())
    monkeypatch.setattr(grant, "DIGEST", digest)
    monkeypatch.setattr("app.api.routes.recepce.today", lambda: DAY - timedelta(days=1))

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN) as http,
        ):
            subject = "user:" + str(uuid.uuid4())
            async def decision(actor, subject_arg=None, *, binding=None):
                if not binding:
                    return {"allowed": True, "epoch": 1, "scopes": [grant.EDIT]}
                assert binding[0] == "synthetic" * 8
                return {"allowed": True, "subject": subject, "scopes": [grant.EDIT]}

            monkeypatch.setattr("app.security.hotel_authority.decision", decision)
            http.headers["X-CML-Reception-Proof"] = "synthetic" * 8
            fields = dict(resource=RESOURCE, grant_type="client_credentials", scope=grant.EDIT)
            result = await http.post(ISSUER + "/token", data=fields, auth=(grant.CLIENT, secret))
            assert result.status_code == 200
            http.headers["Authorization"] = "Bearer " + result.json()["access_token"]
            async with (
                streamable_http_client(RESOURCE, http_client=http) as (read, write, *_),
                ClientSession(read, write) as sdk,
            ):
                await sdk.initialize()
                assert {t.name for t in (await sdk.list_tools()).tools} == {
                    "reception_contact", "reception_diet", "reception_receipt"}
                assert (await sdk.call_tool("reception_panel", {"section": "rooms"})).isError
                for kind in ("contact", "diet"):
                    oid = str(uuid.uuid4())
                    data = (dict(item_id=1, contact=dict(operation_id=oid, outcome="fixture"))
                            if kind == "contact" else dict(order_id=1, selection=dict(
                                operation_id=oid, reservation_id="stay", guest_id="a", revision=0,
                                lactose=True, gluten=False, pork=True)))
                    for _ in range(2):
                        saved = await sdk.call_tool("reception_" + kind, dict(subject=subject, **data))
                        assert not saved.isError, saved.content
                    query = dict(subject=subject, kind=kind, operation_id=oid)
                    readback = await sdk.call_tool("reception_receipt", query)
                    assert readback.structuredContent["confirmed"]
                    assert readback.structuredContent["operation_id"] == oid
                    query["subject"] = "user:" + str(uuid.uuid4())
                    assert (await sdk.call_tool("reception_receipt", query)).isError
                    if kind == "contact":
                        data["contact"]["outcome"] = "changed"
                    else:
                        data["selection"]["gluten"] = True
                    assert (await sdk.call_tool("reception_" + kind, dict(subject=subject, **data))).isError
    asyncio.run(run())


def test_cml_personal_preferences_and_physical_effect_boundary(hotel_mcp_app, monkeypatch):
    from app.services.breakfast import lighting

    app, key, factory = hotel_mcp_app
    auth = SignedFixtureMember(key, ["hotel.breakfast"])
    sent = []

    async def simulate(config, arguments):
        if arguments["operation"] == "set":
            sent.append(arguments)
            if arguments["revision"] == 6:
                raise TimeoutError
            return {"active": True, "status": "partial", "revision": 6}
        return {"active": False, "status": "ready", "revision": 5}

    monkeypatch.setattr(lighting, "load_config", lambda: {})
    monkeypatch.setattr(lighting, "smart_lighting", simulate)
    with factory.begin() as db:
        db.get(PortalUser, 1).is_active = False

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN, auth=auth) as http,
            streamable_http_client(ORIGIN + "/cml-web/mcp", http_client=http) as (read, write, *_),
            ClientSession(read, write) as sdk,
        ):
            await sdk.initialize()

            async def call(name, **args):
                result = await sdk.call_tool(name, args)
                assert not result.isError, result.content
                return result.structuredContent

            tools = {t.name: t for t in (await sdk.list_tools()).tools}
            assert tools["breakfast_lighting_set"].annotations.openWorldHint
            assert tools["breakfast_lighting_get"].annotations.readOnlyHint
            assert (await call("hotel_locale_get"))["locale"] == "cs"
            operation = str(uuid.uuid4())
            assert (await call("hotel_locale_set", operation_id=operation, locale="ml"))["locale"] == "ml"
            assert (await call("hotel_locale_get"))["locale"] == "ml"
            assert (await http.get("/cml-web/identity")).json()["preferred_locale"] == "ml"
            assert (await sdk.call_tool("hotel_locale_set", {"operation_id": operation, "locale": "uk"})).isError
            assert (await call("breakfast_lighting_get"))["revision"] == 5
            args = dict(operation_id=str(uuid.uuid4()), change={"active": True, "revision": 5})
            first = await call("breakfast_lighting_set", **args)
            assert first["lighting"]["status"] == "partial"
            assert first == await call("breakfast_lighting_set", **args)
            assert first == await call("hotel_operation_get", operation_id=args["operation_id"])
            assert len(sent) == 1 and sent[0]["actor"] == auth.claims["sub"]
            args = dict(operation_id=str(uuid.uuid4()), change={"active": False, "revision": 6})
            for _ in range(2):
                assert (await call("breakfast_lighting_set", **args))["state"] == "uncertain"
            auth.claims["grant"]["permissions"] = ["hotel.rooms"]
            assert "breakfast_lighting_set" not in {t.name for t in (await sdk.list_tools()).tools}
            assert (await sdk.call_tool("breakfast_lighting_set", args)).isError
            assert (await sdk.call_tool("hotel_overview_get", {})).isError
            assert len(sent) == 2

    asyncio.run(run())


def test_complete_catalog_and_profile_boundaries(monkeypatch):
    from pathlib import Path
    from runpy import run_path

    from mcp.server.fastmcp import FastMCP

    from app.api.hotel_mcp import HotelMCP, Principal, _available
    from app.security.hotel_oauth import SCOPES
    from app.services.breakfast import lighting

    api = Path(__file__).resolve().parents[1]
    render = run_path(str(api / "scripts" / "export_hotel_catalog.py"))["render"]
    assert asyncio.run(render()) == (api.parents[1] / "docs" / "HOTEL_NASTROJE.md").read_text()
    tools = asyncio.run(FastMCP.list_tools(HotelMCP(lambda: None).server))
    declarations = {t.name for t in tools}
    assert len(declarations) == len(tools)
    assert all(t.description and t.annotations and t.inputSchema for t in tools)
    monkeypatch.setattr(lighting, "configured", lambda: True)

    def visible(scopes, **context):
        actor = Principal(
            key="synthetic", permissions=frozenset(scopes), session={},
            breakfast_manager=BREAKFAST_WRITE in scopes, **context,
        )
        return {name for name in declarations if _available(name, actor)}

    assert not visible([])
    oauth = visible(SCOPES)
    assert not any(n.startswith(("reception_", "hotel_locale_", "breakfast_lighting_")) for n in oauth)
    member = visible([*SCOPES, "profile_locale:write"], cml_subject="user:" + str(uuid.uuid4()))
    assert member - oauth == {
        "hotel_locale_get", "hotel_locale_set", "breakfast_lighting_get", "breakfast_lighting_set"
    }
    admin_tools = visible(["settings:read", "settings:write"], cml_subject="synthetic") - {"hotel_operation_get"}
    assert admin_tools == {
        "hotel_smtp_get", "hotel_smtp_status", "hotel_smtp_sender_set", "hotel_smtp_configure", "hotel_smtp_test",
        "hotel_whatsapp_get", "hotel_whatsapp_preview", "hotel_whatsapp_set",
        "hotel_breakfast_sync_get", "hotel_breakfast_imports_list",
    }
    assert not admin_tools.intersection(member | oauth)
    from app.security.hotel_oauth import OWNER
    assert visible(["settings:read"], cml_subject=OWNER) - visible(["settings:read"], cml_subject="synthetic") == {
        "hotel_process_log_get",
    }
    assert declarations - member - admin_tools == {
        "hotel_process_log_get", "hotel_cml_request_review",
        "reception_panel", "reception_service_context", "reception_contact",
        "reception_diet", "reception_receipt",
    }
    assert not any(n.startswith("inventory_egg_") for n in visible(["inventory_drogerie:write"]))
    monkeypatch.setattr(lighting, "configured", lambda: False)
    assert "breakfast_lighting_set" not in visible(SCOPES, cml_subject="synthetic")


def test_overview_keeps_working_cards_when_one_store_fails(hotel_mcp_app, monkeypatch):
    from app.services import hotel_mcp_overview as overview

    _, _, factory = hotel_mcp_app
    accessed = []

    def unavailable(db, store):
        accessed.append(store)
        raise OSError("synthetic outage")

    monkeypatch.setattr(overview, "_stock", unavailable)
    result = overview.collect(factory, frozenset({"lost_found:read", "inventory_drogerie:read"}))
    assert accessed == [Warehouse.DRUGSTORE]
    assert result.new_lost_found == 3 and result.open_issues is None
    assert result.unavailable == ["drogerie"] and not result.warehouses


def test_flow_is_a_revocable_service_with_separate_receipts(hotel_mcp_app, monkeypatch, tmp_path):
    from app.db.models import CmlWebRequest
    from app.security import flow_grant
    from app.security.hotel_oauth import OWNER, SCOPES

    app, _, factory = hotel_mcp_app
    secret = uuid.uuid4().hex
    digest = tmp_path / "binding"
    digest.write_text(hashlib.sha256((flow_grant.CLIENT + ":" + secret).encode()).hexdigest())
    monkeypatch.setattr(flow_grant, "DIGEST", digest)
    legacy = str(uuid.uuid4())
    with factory.begin() as db:
        db.add(CmlWebRequest(owner=OWNER + ":owner", request_id=legacy, fingerprint="a"*64,
                             permission="issues:write", state="completed", response_status=201,
                             response_json='{"id":321}'))

    async def run():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN) as http,
        ):
            fields = dict(resource=RESOURCE, grant_type="client_credentials", scope=" ".join(SCOPES))
            result = await http.post(ISSUER + "/token", data=fields, auth=(flow_grant.CLIENT, secret))
            assert result.status_code == 200
            http.headers["Authorization"] = "Bearer " + result.json()["access_token"]
            async with (
                streamable_http_client(RESOURCE, http_client=http) as (read, write, *_),
                ClientSession(read, write) as sdk,
            ):
                await sdk.initialize()
                names = {t.name for t in (await sdk.list_tools()).tools}
                assert "issue_create" in names and "hotel_locale_set" not in names
                old = await sdk.call_tool("hotel_operation_get", {"operation_id": legacy})
                assert old.structuredContent["state"] == "uncertain"
                assert "321" not in str(old.structuredContent.get("record_id"))
                oid = str(uuid.uuid4())
                args = {"operation_id": oid, "issue": {"title": "Fixture", "location": "Fixture", "priority": "high"}}
                created = await sdk.call_tool("issue_create", args)
                assert not created.isError, created.content
                assert created.structuredContent["state"] == "completed"
                with factory() as db:
                    assert db.get(CmlWebRequest, ("service:kajovoflow", oid))
                    assert not db.get(CmlWebRequest, (OWNER + ":owner", oid))

                async def revoked(actor, subject=None):
                    return {"allowed": False, "scopes": []}

                monkeypatch.setattr("app.security.hotel_authority.decision", revoked)
                assert (await http.post("/mcp", json={})).status_code == 401

    asyncio.run(run())


def test_cml_epoch_revocation_and_legacy_cutover(monkeypatch):
    from app.security import hotel_authority

    async def authority(actor, subject=None):
        return {"epoch": 5, "allowed": True, "scopes": [BREAKFAST_READ]}

    monkeypatch.setattr(hotel_authority, "decision", authority)
    monkeypatch.setenv("HOTEL_LEGACY_OWNER_EPOCH", "4")
    check = hotel_authority.authorize
    assert asyncio.run(check("owner", [BREAKFAST_READ], 5)) == 5
    assert asyncio.run(check("owner", [BREAKFAST_READ], 4)) is None
    assert asyncio.run(check("owner", [BREAKFAST_READ], legacy=True)) is None
    assert asyncio.run(check("owner", [BREAKFAST_WRITE], 5)) is None
    monkeypatch.setenv("HOTEL_LEGACY_OWNER_EPOCH", "5")
    assert asyncio.run(check("owner", [BREAKFAST_READ], legacy=True)) == 5


def test_settings_are_confined_to_signed_cml_and_current_write_grant(hotel_mcp_app, monkeypatch):
    import time

    from app.api.routes import breakfast_whatsapp, settings
    from app.api.schemas import SmtpTestEmailResponse

    app, key, factory = hotel_mcp_app
    attempts = []
    monkeypatch.setattr(breakfast_whatsapp, "configured", lambda: True)
    monkeypatch.setattr(breakfast_whatsapp, "fetch_plan", lambda db, day: 14)

    def fake_mail(payload, db):
        attempts.append(payload.recipient)
        return SmtpTestEmailResponse(connected=True, send_attempted=True,
                                     message="accepted", delivery_mode="smtp")

    monkeypatch.setattr(settings, "test_smtp_email", fake_mail)

    async def run():
        auth = SignedFixtureMember(key, ["hotel.breakfast"])
        member = auth.claims
        auth.claims = dict(sub="user:" + str(uuid.uuid4()), role="admin", nativeId=None,
                           grant={"contract": "kajovo-settings-administration/1",
                                  "permissions": ["settings.access"], "dataScope": {"kind": "service"}})
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN, auth=auth) as http,
            streamable_http_client(ORIGIN + "/cml-web/mcp", http_client=http) as (read, write, *_),
            ClientSession(read, write) as sdk,
        ):
            await sdk.initialize()
            assert {t.name for t in (await sdk.list_tools()).tools} == {
                "hotel_whatsapp_get", "hotel_whatsapp_preview", "hotel_smtp_get", "hotel_smtp_status",
                "hotel_breakfast_sync_get", "hotel_breakfast_imports_list",
            }
            assert (await sdk.call_tool("breakfast_service_list", {"day": str(DAY)})).isError
            assert (await http.get("/cml-web/api/overview")).status_code == 401
            assert (await sdk.call_tool("hotel_whatsapp_get", {})).structuredContent["revision"] == 0
            assert (await sdk.call_tool("hotel_whatsapp_preview", {})).structuredContent["breakfast_count"] == 14
            from app.api.schemas import BreakfastImportLogEntry
            from app.services import better_hotel_mcp
            monkeypatch.setattr(better_hotel_mcp, "configured", lambda: False)
            assert not (await sdk.call_tool("hotel_breakfast_sync_get", {})).isError
            when = "2027-01-01T04:00:00Z"
            monkeypatch.setattr(settings, "get_breakfast_import_logs", lambda limit, db: [
                BreakfastImportLogEntry(id=9, started_at=when, finished_at=when, ok=False,
                                        trigger="scheduler", details_json='{"imported_rows":7,"errors":["private"]}'),
                BreakfastImportLogEntry(id=8, started_at=when, finished_at=when, ok=False,
                                        trigger="private", details_json="damaged private"),
            ][:limit])
            imports = await sdk.call_tool("hotel_breakfast_imports_list", {"limit": 2})
            assert not imports.isError and "private" not in str(imports)
            assert imports.structuredContent["result"][0]["counts"] == {"imported_rows": 7}
            assert imports.structuredContent["result"][1]["error_count"] is None
            assert (await sdk.call_tool("hotel_breakfast_imports_list", {"limit": 501})).isError
            assert not (await sdk.call_tool("hotel_smtp_status", {})).isError
            assert not (await sdk.call_tool("hotel_smtp_get", {})).isError
            args = {"operation_id": str(uuid.uuid4()), "recipient": "isolated@example.invalid"}
            assert (await sdk.call_tool("hotel_smtp_test", args)).isError
            auth.claims["reauthUntil"] = int(time.time()) + 90
            tools = (await sdk.list_tools()).tools
            assert len(tools) == 11
            assert (await sdk.call_tool("hotel_process_log_get", {})).isError
            config = next(t for t in tools if t.name == "hotel_smtp_configure")
            assert "password" not in str(config.inputSchema).lower() and "ctx" not in config.inputSchema["properties"]
            connection = dict(operation_id=str(uuid.uuid4()), from_email="sender@example.invalid",
                              host="smtp.example.invalid", username="test", port=587, use_tls=True, use_ssl=False)
            denied = await sdk.call_tool(config.name, connection)
            assert denied.structuredContent["state"] == "rejected"
            connection["operation_id"] = str(uuid.uuid4())
            private = {"hcasc.cz/smtpPassword": str(uuid.uuid4())}
            for _ in range(2):
                applied = await sdk.call_tool(config.name, connection, meta=private)
                assert private["hcasc.cz/smtpPassword"] not in str(applied)
                assert applied.structuredContent["state"] == "completed"
            saved = (await sdk.call_tool("hotel_smtp_get", {})).structuredContent
            assert saved["host"] == connection["host"] and saved["password_masked"] == "********"
            other = dict(connection, operation_id=str(uuid.uuid4()), host="other.example.invalid")
            assert (await sdk.call_tool(config.name, other)).structuredContent["state"] == "rejected"
            assert (await sdk.call_tool(config.name, other, meta={"hcasc.cz/smtpPassword": 7})).isError
            for _ in range(2):
                result = await sdk.call_tool("hotel_smtp_test", args)
                assert result.structuredContent["state"] == "completed"
            assert attempts == [args["recipient"]]
            schedule = {"operation_id": str(uuid.uuid4()), "schedule": {
                "enabled": False, "send_time": "17:59", "recipients": [], "revision": 0,
            }}
            for _ in range(2):
                result = await sdk.call_tool("hotel_whatsapp_set", schedule)
                assert result.structuredContent["state"] == "completed"
            assert (await sdk.call_tool("hotel_whatsapp_get", {})).structuredContent["revision"] == 1
            schedule["operation_id"] = str(uuid.uuid4())
            assert (await sdk.call_tool("hotel_whatsapp_set", schedule)).structuredContent["state"] == "rejected"
            auth.claims = member
            assert (await sdk.call_tool("hotel_smtp_test", args)).isError
            assert (await sdk.call_tool("hotel_whatsapp_get", {})).isError
            assert attempts == [args["recipient"]]
            response = await http.get("/cml-web/api/overview")
            assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
            cards = response.json()
            assert cards["breakfast_today"] is not None
            assert cards["new_lost_found"] is None and not cards["warehouses"]
            assert "guest_name" not in response.text

    asyncio.run(run())


def _chat_session(factory, callbacks=None, scopes=None):
    from app.security import hotel_oauth as oauth
    key = str(uuid.uuid4())
    with factory.begin() as db:
        db.add(oauth.HotelOAuthClient(id=key, created_at=1, payload={
            "client_id": key, "redirect_uris": callbacks or [CALLBACK],
        }))
        db.flush()
        return oauth._put(db, "access", key, 3600, {
            "client_id": key, "scopes": list(scopes or oauth.SCOPES),
            "resource": RESOURCE, "subject": oauth.OWNER, "epoch": 1,
        })


def test_chat_owner_bridge_over_both_transports(hotel_mcp_app, monkeypatch):
    from app.security import hotel_oauth as oauth
    from app.services import hotel_approvals as approvals
    from app.api.routes import settings
    from app.api.schemas import SmtpTestEmailResponse

    app, key, factory = hotel_mcp_app
    attempts = []

    def fake_mail(payload, db):
        attempts.append(payload.recipient)
        return SmtpTestEmailResponse(connected=True, send_attempted=True,
                                     message="accepted", delivery_mode="smtp")

    monkeypatch.setattr(settings, "test_smtp_email", fake_mail)
    monkeypatch.setattr("app.services.breakfast.lighting.configured", lambda: True)
    from app.services.breakfast import lighting
    from app.services import better_hotel_mcp
    from app.api.routes import breakfast_whatsapp

    lights = []

    async def simulate(config, arguments):
        if arguments["operation"] == "set":
            lights.append(arguments["actor"])
            return {"active": True, "status": "ready", "revision": 6}
        return {"active": False, "status": "ready", "revision": 5}

    monkeypatch.setattr(lighting, "load_config", lambda: {})
    monkeypatch.setattr(lighting, "smart_lighting", simulate)
    monkeypatch.setattr(breakfast_whatsapp, "configured", lambda: True)
    monkeypatch.setattr(breakfast_whatsapp, "fetch_plan", lambda db, day: 14)
    monkeypatch.setattr(better_hotel_mcp, "configured", lambda: False)
    token = _chat_session(factory)
    other = _chat_session(factory)
    mailai = _chat_session(factory, [oauth.MAILAI_CALLBACK, CALLBACK])
    limited = _chat_session(factory, scopes=[BREAKFAST_READ])

    async def run():
        auth = SignedFixtureMember(key, ["hotel.breakfast"])
        member = auth.claims
        owner = {"authzPolicy": "owner-no-additional-prompts/1"}
        auth.claims = owner

        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN, auth=auth) as http,
            streamable_http_client(ORIGIN + "/cml-web/mcp", http_client=http) as (read, write, *_),
            ClientSession(read, write) as signed_sdk,
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN,
                              headers={"Authorization": "Bearer " + token}) as chat_http,
            streamable_http_client(RESOURCE, http_client=chat_http) as (rd, wr, *_),
            ClientSession(rd, wr) as chat,
        ):
            await signed_sdk.initialize()
            await chat.initialize()
            direct = {t.name for t in (await chat.list_tools()).tools}
            full = {t.name for t in (await signed_sdk.list_tools()).tools}
            assert direct == full - {approvals.REVIEW}
            assert approvals.GUARDED <= direct

            def switch(token):
                chat_http.headers["Authorization"] = "Bearer " + token

            async def submit(name, args):
                reply = await chat.call_tool(name, args)
                assert not reply.isError and reply.structuredContent["performed"] is False
                assert reply.structuredContent["status"] == "hotel_cml_approval_required"
                assert json.loads(reply.content[0].text) == reply.structuredContent
                return str(uuid.UUID(reply.structuredContent["ref"]))

            async def check(ref, action="inspect", confirmation=None, ok=True, **kwargs):
                reply = await signed_sdk.call_tool(approvals.REVIEW, {
                    "ref": ref, "action": action, "confirmation": confirmation,
                }, **kwargs)
                assert reply.isError is not ok, reply.content
                return reply.structuredContent

            name = "hotel_process_log_get"
            ref = await submit(name, {})
            assert await submit(name, {}) == ref
            assert (await chat.call_tool(approvals.REVIEW, {"ref": ref, "action": "inspect"})).isError
            auth.claims = member
            await check(ref, ok=False)
            auth.claims = owner
            first = await check(ref)
            assert first["tool"] == name and first["arguments"] == {}
            second = await check(ref)
            await check(ref, "execute", first["confirmation"], ok=False)
            await check(ref, "execute", ok=False)
            assert (await check(ref, "execute", second["confirmation"]))["state"] == "completed"
            await check(ref, "execute", second["confirmation"], ok=False)
            switch(other)
            assert await submit(name, {}) != ref
            switch(token)
            result = await chat.call_tool(name, {})
            assert not result.isError and result.structuredContent["href"].endswith("/process-log")
            assert await submit(name, {}) != ref
            for value in (mailai, limited):
                switch(value)
                assert not approvals.GUARDED.intersection(t.name for t in (await chat.list_tools()).tools)
                assert (await chat.call_tool(name, {})).isError
            switch(token)
            async def approved(tool, args=None, **kwargs):
                args = args or {}
                rid = await submit(tool, args)
                review = await check(rid)
                assert review["arguments"] == args
                if tool == "breakfast_lighting_set":
                    assert not lights
                await check(rid, "execute", review["confirmation"], **kwargs)
                answer = await chat.call_tool(tool, args)
                assert not answer.isError, answer.content
                if "operation_id" in args:
                    assert answer.structuredContent["state"] == "completed", tool
                return answer.structuredContent

            await approved("hotel_breakfast_sync_get")
            assert (await approved("hotel_breakfast_imports_list"))["result"] == []
            assert (await approved("hotel_whatsapp_preview"))["breakfast_count"] == 14
            assert (await approved("hotel_whatsapp_get"))["revision"] == 0
            await approved("hotel_whatsapp_set", {"operation_id": str(uuid.uuid4()), "schedule": {
                "enabled": False, "send_time": "17:59", "recipients": [], "revision": 0,
            }})
            assert (await approved("hotel_whatsapp_get"))["revision"] == 1
            await approved("hotel_smtp_status")
            secret = str(uuid.uuid4())
            connection = dict(operation_id=str(uuid.uuid4()), from_email="sender@example.invalid",
                              host="smtp.example.invalid", username="test", port=587, use_tls=True, use_ssl=False)
            result = await approved("hotel_smtp_configure", connection, meta={"hcasc.cz/smtpPassword": secret})
            assert secret not in str(result)
            await approved("hotel_smtp_sender_set", dict(operation_id=str(uuid.uuid4()), from_email="two@example.invalid"))
            actual = await approved("hotel_smtp_get")
            assert actual["from_email"] == "two@example.invalid" and actual["password_masked"] == "********"
            assert (await approved("breakfast_lighting_get"))["revision"] == 5
            await approved("breakfast_lighting_set", {"operation_id": str(uuid.uuid4()),
                                                      "change": {"revision": 5, "active": True}})
            assert lights == [oauth.OWNER]
            name = "hotel_smtp_test"
            args = {"operation_id": str(uuid.uuid4()), "recipient": "isolated@example.invalid"}
            denied = await chat.call_tool(name, {**args, "password": "forbidden"})
            assert denied.isError and "approval_required" not in str(denied)
            ref = await submit(name, args)
            details = await check(ref)
            assert details["arguments"] == args
            assert attempts == []
            auth.claims = member
            await check(ref, "execute", details["confirmation"], ok=False)
            auth.claims = owner
            await check(ref, "execute", details["confirmation"])
            assert attempts == [args["recipient"]]
            assert (await chat.call_tool(name, args)).structuredContent["state"] == "completed"
            # Same write ID with new approval still uses the original receipt.
            ref = await submit(name, args)
            await check(ref, "execute", (await check(ref))["confirmation"])
            assert attempts == [args["recipient"]]
            ref = await submit(name, dict(args, operation_id=str(uuid.uuid4())))
            confirmation = (await check(ref))["confirmation"]
            await check(ref, "cancel", confirmation)
            await check(ref, "execute", confirmation, ok=False)
            ref = await submit(name, dict(args, operation_id=str(uuid.uuid4())))
            confirmation = (await check(ref))["confirmation"]
            with factory.begin() as db:
                db.get(oauth.HotelOAuthGrant, oauth._digest(token)).kind = "revoked"
            await check(ref, "execute", confirmation, ok=False)
            assert attempts == [args["recipient"]]

    asyncio.run(run())


def test_approval_capacity_timeout_and_single_claim(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from mcp.server.fastmcp.exceptions import ToolError
    from app.services import hotel_approvals as approvals

    queue = approvals.Approvals()
    monkeypatch.setattr(approvals, "CAPACITY", 1)

    async def run():
        submitted = queue.submit("one", "hotel_process_log_get", {}, {"type": "object"})
        assert submitted.structuredContent["performed"] is False
        with pytest.raises(ToolError, match="busy"):
            queue.submit("two", "hotel_process_log_get", {}, {"type": "object"})
        item = next(iter(queue.items.values()))
        queue.review(item, "inspect", None)
        code = item.confirmation

        def execute(_):
            try:
                queue.review(item, "execute", code)
                return True
            except ToolError:
                return False

        with ThreadPoolExecutor(max_workers=8) as workers:
            assert sum(workers.map(execute, range(32))) == 1
        queue.finish(item)
        assert item.state == "unconfirmed"
        monkeypatch.setattr(approvals, "monotonic", lambda: item.expires)
        with pytest.raises(ToolError):
            queue.lookup(item.id)
        assert not queue.items

    asyncio.run(run())


def test_navigation_prepares_only_for_authorized_actor(hotel_mcp_app, monkeypatch):
    app, key, _ = hotel_mcp_app
    calls = []
    monkeypatch.setattr("app.services.housekeeping.prepare_today", lambda: calls.append(1))

    async def run():
        auth = SignedFixtureMember(key, ["hotel.lostfound"])
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN, auth=auth) as http,
        ):
            target = "/cml-web/identity?lighting=defer"
            assert (await http.get(target)).status_code == 200 and not calls
            auth.claims["grant"]["permissions"] = ["hotel.rooms"]
            assert (await http.get(target)).status_code == 200 and calls == [1]
            auth.claims["grant"]["permissions"] = ["hotel.breakfast"]
            assert (await http.get(target)).status_code == 200 and calls == [1]

    asyncio.run(run())


def test_per_request_sdk_binding_with_real_grants(hotel_mcp_app):
    from app.api.hotel_mcp_http import PREFIX, VERSION
    from app.security import hotel_oauth
    app, _, factory = hotel_mcp_app
    meta = {PREFIX+"protocolVersion": VERSION, PREFIX+"clientCapabilities": {},
            PREFIX+"clientInfo": {"name": "integration", "version": "1"}}

    async def run():
        token = _chat_session(factory)
        restricted = _chat_session(factory, scopes=["breakfast:read"])
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=ORIGIN) as http,
        ):
            async def rpc(method, args=None, *, extra=None, token=token):
                value = {"_meta": meta, **(args or {})}
                headers = {"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream",
                           "Mcp-Method": method, "MCP-Protocol-Version": VERSION}
                if method == "tools/call":
                    headers["Mcp-Name"] = value["name"]
                return await http.post("/mcp", headers={**headers, **(extra or {})}, json={
                    "jsonrpc": "2.0", "id": 29, "method": method, "params": value,
                })
            discovery = await rpc("server/discover")
            assert discovery.status_code == 200 and discovery.json()["id"] == 29
            result = discovery.json()["result"]
            assert VERSION in result["supportedVersions"] and "tools" in result["capabilities"]
            assert result["ttlMs"] == 0 and result["cacheScope"] == "private"
            assert result["_meta"][PREFIX+"serverInfo"]["name"] == "KájovoHotel"
            listing, limited = await asyncio.gather(rpc("tools/list"), rpc("tools/list", token=restricted))
            def names(reply):
                return {item["name"] for item in reply.json()["result"]["tools"]}
            assert "housekeeping_board_list" in names(listing) - names(limited)
            assert "breakfast_service_list" in names(limited)
            args = {"name": "breakfast_service_list", "arguments": {"day": DAY.isoformat(), "limit": 40}}
            call = await rpc("tools/call", args)
            value = call.json()["result"]
            assert value["resultType"] == "complete" and not value["isError"]
            assert json.loads(value["content"][0]["text"]) == value["structuredContent"]
            assert value["structuredContent"]["summary"]["total_orders"] == 2
            denied = await rpc("tools/call", {"name": "housekeeping_status_list"}, token=restricted)
            assert denied.json()["result"]["isError"]
            guarded = await rpc("tools/call", {"name": "hotel_process_log_get", "arguments": {}})
            assert guarded.json()["result"]["structuredContent"]["performed"] is False
            for extra in ({"Mcp-Name": "hotel_smtp_test"}, {"Mcp-Method": "tools/list"},
                          {"MCP-Protocol-Version": "2025-11-25"}):
                bad = await rpc("tools/call", args, extra=extra)
                assert bad.status_code == 400 and bad.json()["error"]["code"] == -32020
            for bad in ({}, {**meta, PREFIX+"clientInfo": {}}, {**meta, PREFIX+"logLevel": "bad"}):
                response = await rpc("tools/list", {"_meta": bad})
                assert response.status_code == 400 and response.json()["error"]["code"] == -32602
            assert (await rpc("initialize")).status_code == 404
            assert (await rpc("tools/list", extra={"Origin": "https://foreign.invalid"})).status_code == 403
            assert (await rpc("tools/list", extra={"Host": "foreign.invalid"})).status_code == 400
            assert (await rpc("tools/list", {"cursor": "a" * 65537})).status_code == 413
            assert (await rpc("tools/list", token="not-authorized")).status_code == 401
            with factory.begin() as db:
                db.execute(hotel_oauth.delete(hotel_oauth.HotelOAuthGrant))
            assert (await rpc("tools/call", args)).status_code == 401

    asyncio.run(run())
