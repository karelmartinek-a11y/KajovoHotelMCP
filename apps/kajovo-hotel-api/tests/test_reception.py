from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from tests.asgi_client import asgi_client
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import recepce
from app.db.models import Base, LostFoundItem, ReceptionContact


def test_contact_synchronization_and_partial_snapshot(monkeypatch):
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for i in [1, 2]:
            db.add(
                LostFoundItem(
                    id=i,
                    category="Klíče",
                    location="201",
                    description="Test",
                    event_at=datetime.now(timezone.utc),
                )
            )
        db.commit()

    def get_test_db():
        with Session(engine) as db:
            yield db

    app = FastAPI()
    app.include_router(recepce.router)
    app.dependency_overrides[recepce.get_db] = get_test_db

    @app.middleware("http")
    async def signed(request, call_next):
        request.state.cml_web_claims = {"role": "member", "sub": "user:1"}
        request.state._kajovo_auth_session = {"cml_permissions": ["recepce:read", "recepce:write"]}
        return await call_next(request)

    def downstream_error(db):
        raise HTTPException(502, "provider")

    monkeypatch.setattr(recepce, "rooms", downstream_error)
    monkeypatch.setattr(recepce, "breakfast", lambda db: [])
    a, b = asgi_client(app), asgi_client(app)
    prefix = "/api/v1/recepce/"
    r = a.get(prefix + "overview")
    assert r.headers["cache-control"] == "private, no-store"
    assert r.json()["errors"] == {"rooms": "BetterHotel"}
    assert r.json()["data"]["rooms"] is None
    assert len(r.json()["data"]["finds"]) == 2
    op = str(uuid4())
    path = prefix + "finds/1/contact"
    assert a.post(path, json={"operation_id": op, "outcome": " "}).status_code == 422
    body = {"operation_id": op, "outcome": "Host se neozval"}
    for client in (a, b):
        assert client.post(path, json=body).json()["operation_id"] == op
    assert b.post(path, json=dict(body, operation_id=str(uuid4()))).status_code == 409
    assert [x["id"] for x in b.get(prefix + "overview").json()["data"]["finds"]] == [2]
    with Session(engine) as db:
        assert db.get(LostFoundItem, 1).status == "new"
        assert db.get(ReceptionContact, 1).subject == "user:1"
        assert db.get(ReceptionContact, 1).outcome == body["outcome"]
    engine.dispose()
