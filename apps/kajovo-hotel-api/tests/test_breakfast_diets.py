import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.api.routes import breakfast, recepce
from app.api.schemas import BreakfastDietUpdate
from app.config import Settings
from app.db.models import (
    AuditTrail,
    Base,
    BreakfastOrder,
    GuestBreakfastDiet,
    ReservationBreakfastDiet,
)
from app.services.breakfast.diets import (
    change_diet,
    enrich_orders,
    ensure_diets,
    reservation_ids,
)
from app.services.breakfast.people import Selection, people
from app.services.breakfast.sync import (
    BetterHotelBreakfastAggregate,
    BetterHotelBreakfastClient,
    sync_breakfast_range,
)


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'diets.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def actor(role="recepce"):
    request = Request({"type": "http"})
    request.state.actor_id = f"{role}@example.test"
    request.state.actor_role = role
    return request


def seed(db):
    ensure_diets(db, {"stay-a": {"arrival": date(2026, 9, 15), "departure": date(2026, 9, 18)}})
    for day in range(15, 19):
        db.add(BreakfastOrder(service_date=date(2026, 9, day), source_key=f"2026-09-{day}|stay-a",
                              room_number="101" if day < 17 else "102", guest_name="Host", guest_count=1))
    db.add(BreakfastOrder(service_date=date(2026, 9, 19), source_key="2026-09-19|stay-next",
                          room_number="102", guest_name="Další", guest_count=1))
    db.commit()
    return db.scalars(select(BreakfastOrder).order_by(BreakfastOrder.service_date)).all()


@pytest.mark.parametrize("kind", ["diet_no_gluten", "diet_no_milk", "diet_no_pork"])
def test_whole_stay_toggle_excludes_arrival_follows_room_and_does_not_leak(db, kind):
    rows = seed(db)
    change_diet(db, actor(), rows[2], "stay-a", kind=kind, enabled=True, version=1)
    assert [getattr(row, kind) for row in rows] == [False, True, True, True, False]
    with Session(db.bind) as fresh:
        assert getattr(fresh.get(ReservationBreakfastDiet, "stay-a"), kind) is True
    change_diet(db, actor("admin"), rows[3], "stay-a", kind=kind, enabled=False, version=2)
    assert not any(getattr(row, kind) for row in rows)
    assert len(db.scalars(select(AuditTrail).where(AuditTrail.action == "reservation_diet")).all()) == 2
    with pytest.raises(HTTPException) as conflict:
        change_diet(db, actor(), rows[1], "stay-a", kind=kind, enabled=True, version=2)
    assert conflict.value.status_code == 409


@pytest.mark.parametrize("role", ["snídaně", "pokojská", "údržba"])
def test_forbidden_roles_cannot_update_diet(db, role):
    order = seed(db)[1]
    with pytest.raises(HTTPException) as denied:
        change_diet(db, actor(role), order, "stay-a", kind="diet_no_milk", enabled=True, version=1)
    assert denied.value.status_code == 403


def test_merged_order_or_and_missing_identity(db):
    rows = seed(db)
    ensure_diets(db, {"stay-b": {}})
    rows[1].source_key += "|stay-b"
    db.commit()
    change_diet(db, actor(), rows[1], "stay-b", kind="diet_no_gluten", enabled=True, version=1)
    change_diet(db, actor(), rows[1], "stay-a", kind="diet_no_gluten", enabled=True, version=1)
    change_diet(db, actor(), rows[1], "stay-a", kind="diet_no_gluten", enabled=False, version=2)
    assert rows[1].diet_no_gluten is True
    assert rows[2].diet_no_gluten is False
    assert len(enrich_orders(db, [rows[1]])[0].reservations) == 2
    for source in [None, "2026-09-16|unknown", "2026-09-15|stay-a"]:
        rows[1].source_key = source
        with pytest.raises(HTTPException) as invalid:
            change_diet(db, actor(), rows[1], "stay-a", kind="diet_no_gluten", enabled=True, version=3)
        assert invalid.value.status_code == 409


def test_api_revalidates_reservation_and_version(db, monkeypatch):
    order = seed(db)[1]
    aggregate = BetterHotelBreakfastAggregate(order.service_date, order.source_key, order.room_number, 1, "Host",
        {"stay-a": {"arrival": date(2026, 9, 15), "departure": date(2026, 9, 18)}})
    monkeypatch.setattr(breakfast, "BetterHotelBreakfastClient", lambda settings: SimpleNamespace(
        build_aggregates=lambda **kwargs: ([aggregate], 1, "hash")))
    payload = BreakfastDietUpdate(kind="diet_no_milk", enabled=True, version=1)
    updated = breakfast.update_reservation_diet(order.id, "stay-a", payload, actor(), db)
    assert updated.diet_no_milk is True
    assert updated.reservations[0].version == 2
    with pytest.raises(HTTPException) as conflict:
        breakfast.update_reservation_diet(order.id, "stay-a", payload, actor(), db)
    assert conflict.value.status_code == 409
    monkeypatch.setattr(breakfast, "BetterHotelBreakfastClient", lambda settings: SimpleNamespace(
        build_aggregates=lambda **kwargs: ([], 0, "hash")))
    with pytest.raises(HTTPException) as moved:
        breakfast.update_reservation_diet(order.id, "stay-a", payload, actor(), db)
    assert moved.value.status_code == 409


def test_sync_projects_persisted_diets_into_new_days_and_preserves_disabled(db, monkeypatch):
    import app.services.breakfast.sync as sync
    order = seed(db)[1]
    change_diet(db, actor(), order, "stay-a", kind="diet_no_pork", enabled=True, version=1)
    day = date(2026, 9, 20)
    aggregate = BetterHotelBreakfastAggregate(day, "2026-09-20|stay-a", "303", 1, "Host",
        {"stay-a": {"arrival": date(2026, 9, 15), "departure": day}})
    monkeypatch.setattr(sync, "BetterHotelBreakfastClient", lambda settings: SimpleNamespace(
        is_configured=lambda: True, build_aggregates=lambda **kwargs: ([aggregate], 1, "hash")))
    sync_breakfast_range(db, settings=Settings(_env_file=None), range_start=day, range_end=day, trigger="test", note="")
    new_order = db.scalar(select(BreakfastOrder).where(BreakfastOrder.service_date == day))
    assert new_order.diet_no_pork is True
    change_diet(db, actor(), new_order, "stay-a", kind="diet_no_pork", enabled=False, version=2)
    sync_breakfast_range(db, settings=Settings(_env_file=None), range_start=day, range_end=day, trigger="test", note="")
    assert db.scalar(select(BreakfastOrder).where(BreakfastOrder.service_date == day)).diet_no_pork is False


def test_api_aggregation_breakfast_days_and_metadata(monkeypatch):
    client = BetterHotelBreakfastClient(Settings(_env_file=None))
    monkeypatch.setattr(client, "list_breakfast_reservations", lambda **kwargs: [{
        "id": "one", "arrival": "2026-09-17", "departure": "2026-09-18",
        "room": {"name": "101"}, "guest_list": [{"food": 1, "guest": {"first_name": "A", "last_name": "B"}}],
    }])
    rows, _, _ = client.build_aggregates(service_start=date(2026, 9, 17), service_end=date(2026, 9, 19))
    assert [row.service_date for row in rows] == [date(2026, 9, 18)]
    assert rows[0].reservations["one"]["arrival"] == date(2026, 9, 17)
    assert reservation_ids(rows[0].source_key, rows[0].service_date) == ["one"]


def test_migration_unifies_flags_and_preserves_unlinked_rows(tmp_path, caplog):
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text
    path = Path(__file__).parents[1] / "alembic/versions/0032_reservation_breakfast_diets.py"
    spec = importlib.util.spec_from_file_location("diet_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    BreakfastOrder.__table__.create(engine)
    with engine.begin() as connection:
        for day, source, gluten, milk in [(16, "2026-09-16|a", True, False),
                                           (17, "2026-09-17|a", False, True),
                                           (18, None, False, True)]:
            connection.execute(BreakfastOrder.__table__.insert().values(
                service_date=date(2026, 9, day), source_key=source, room_number="101", guest_name="Host",
                guest_count=1, diet_no_gluten=gluten, diet_no_milk=milk))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        rows = connection.execute(text("SELECT diet_no_gluten, diet_no_milk FROM breakfast_orders ORDER BY service_date")).all()
        assert rows == [(1, 1), (1, 1), (0, 1)]
        assert connection.execute(text("SELECT version FROM reservation_breakfast_diets")).scalar() == 1
    assert "preserved_unlinked_orders=1" in caplog.text
    engine.dispose()


D = date(2026, 12, 12)


@pytest.fixture
def vt(monkeypatch, tmp_path):
    import os

    from sqlalchemy import text
    from sqlalchemy.engine import make_url

    raw = os.getenv("HOTEL_BREAKFAST_TEST_DATABASE_URL")
    if raw:
        url = make_url(raw)
        assert url.drivername == "postgresql+psycopg" and url.database and url.database.endswith("_test")
        assert url.host in {"localhost", "127.0.0.1"} or (
            not url.host and os.getenv("PGHOST", "").startswith("/tmp/vtpg-")
        )
        assert not url.query
        schema = "breakfast_" + uuid4().hex
        admin = create_engine(url, isolation_level="AUTOCOMMIT")
        with admin.connect() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    else:
        engine = create_engine(f"sqlite:///{tmp_path / 'guest.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(recepce, "today", lambda: D - timedelta(days=1))
    with Session(engine) as db:
        row = BreakfastOrder(
            service_date=D,
            source_key=f"{D}|stay",
            room_number="101",
            guest_name="Synthetic",
            guest_count=1,
            reservation_details_json=json.dumps({"stay": {"diners": [{"id": "guest"}]}}),
            status="pending",
        )
        db.add(row)
        db.commit()
        oid = row.id
    p = Selection(
        reservation_id="stay",
        guest_id="guest",
        revision=0,
        operation_id=uuid4(),
        lactose=False,
        gluten=False,
        pork=False,
    )

    def submit(payload, order=oid, barrier=None, actor="synthetic"):
        request = Request({"type": "http"})
        request.state.cml_web_claims = {"sub": actor}
        with Session(engine) as db:
            if barrier:
                assert people(db, db.get(BreakfastOrder, oid))[0]["revision"] == payload.revision
                barrier.wait(timeout=10)
            return recepce.guest_diet(order, payload, request, db)

    def read():
        with Session(engine) as db:
            return [
                (e.operation_id, e.revision, e.lactose)
                for e in db.scalars(
                    select(GuestBreakfastDiet).order_by(GuestBreakfastDiet.revision)
                )
            ]

    try:
        yield submit, read, p, oid, engine
    finally:
        engine.dispose()
        if raw:
            with admin.connect() as conn:
                conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            admin.dispose()


def test_vt_opakovani(vt):
    submit, read, p, oid, engine = vt
    for i in (0, 1):
        submit(p.model_copy(update={"operation_id": uuid4(), "revision": i}))
    p = p.model_copy(update={"revision": 2, "lactose": True})
    before = read()
    first = submit(p)
    assert first == submit(p) and first["revision"] == 3
    assert read() == before + [(str(p.operation_id), 3, True)]
    print("hotel-snidane-opakovani same receipt 3 one new event")


def test_vt_zmena(vt):
    submit, read, p, *_ = vt
    submit(p)
    for payload, owner in [(p.model_copy(update={"lactose": True}), "synthetic"), (p, "other")]:
        with pytest.raises(HTTPException) as e:
            submit(payload, actor=owner)
        assert e.value.status_code == 409 and read() == [(str(p.operation_id), 1, False)]
    print("hotel-snidane-zmena changed content or actor 409 only original event")


def test_vt_soubeh(vt):
    submit, read, p, *_ = vt
    barrier = Barrier(2)

    def worker(flag):
        q = p.model_copy(update={"operation_id": uuid4(), "lactose": flag})
        try:
            return submit(q, barrier=barrier)
        except HTTPException as e:
            return e.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, [True, False]))
    assert results.count(409) == 1
    winner = next(x for x in results if isinstance(x, dict))
    assert read() == [(winner["operation_id"], 1, winner["lactose"])]
    print("hotel-snidane-soubeh concurrent sessions: 1 saved, 1 HTTP 409")


def test_vt_datum(vt, monkeypatch):
    submit, read, p, oid, engine = vt
    with Session(engine) as db:
        db.get(BreakfastOrder, oid).status = "preparing"
        db.commit()
    monkeypatch.setattr(recepce, "today", lambda: D)
    with pytest.raises(HTTPException) as e:
        submit(p)
    assert e.value.status_code == 409 and not read()
    print("hotel-snidane-datum D+1 HTTP 409 zero events")


@pytest.mark.parametrize("other", ["date", "order"])
def test_vt_opakovani_other_target(vt, monkeypatch, other):
    submit, read, p, oid, engine = vt
    submit(p)
    if other == "date":
        monkeypatch.setattr(recepce, "today", lambda: D)
    else:
        oid += 10000
    with pytest.raises(HTTPException) as e:
        submit(p, oid)
    assert e.value.status_code == 409 and read() == [(str(p.operation_id), 1, False)]
    print("hotel-snidane-opakovani", other, "HTTP 409 only original event")


def test_vt_bound_order_and_legacy(vt):
    submit, read, p, oid, engine = vt
    original = submit(p)
    with Session(engine) as db:
        event = db.scalar(select(AuditTrail).filter_by(request_id=str(p.operation_id)))
        assert event.resource == f"breakfast/{oid}/diet" and event.detail is None
        row = BreakfastOrder(
            service_date=D,
            source_key=f"{D}|stay",
            room_number="102",
            guest_name="Synthetic",
            guest_count=1,
            reservation_details_json=json.dumps({"stay": {"diners": [{"id": "guest"}]}}),
            status="pending",
        )
        db.add(row)
        db.commit()
        other = row.id
    assert submit(p) == original
    with pytest.raises(HTTPException) as e:
        submit(p, other)
    assert e.value.status_code == 409 and len(read()) == 1


def test_vt_legacy_receipt(vt):
    from datetime import datetime, timezone

    submit, read, p, oid, engine = vt
    with Session(engine) as db:
        db.add(
            GuestBreakfastDiet(
                operation_id=str(p.operation_id),
                reservation_id="stay",
                guest_id="guest",
                revision=1,
                actor="synthetic",
                effective=D,
                lactose=False,
                gluten=False,
                pork=False,
                recorded_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
    assert submit(p)["revision"] == 1
    with pytest.raises(HTTPException) as e:
        submit(p, oid + 42)
    assert e.value.status_code == 409 and len(read()) == 1


def test_day_specific_reservation_details_and_cml_module_grant(db):
    from app.services.breakfast.diets import enrich_orders

    rows = seed(db)
    for count, order in enumerate(rows[:3], 1):
        order.reservation_details_json = json.dumps({"stay-a": {"breakfast_adults": count}})
    enriched = enrich_orders(db, rows[:3])
    assert [row.reservations[0].breakfast_adults for row in enriched] == [1, 2, 3]
    request = actor("snídaně")
    request.state._kajovo_auth_session = {"cml_permissions": ["breakfast:write"]}
    change_diet(db, request, rows[1], "stay-a", kind="diet_no_milk", enabled=True, version=1)
    assert rows[1].diet_no_milk
