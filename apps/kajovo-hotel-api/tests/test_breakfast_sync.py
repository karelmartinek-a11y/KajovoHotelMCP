from datetime import date

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db.models import Base, BreakfastOrder
from app.services.breakfast import sync as breakfast_sync_service
from app.services.breakfast.sync import (
    BetterHotelBreakfastAggregate,
    BetterHotelBreakfastClient,
    build_breakfast_source_key,
    parse_breakfast_food_codes,
    sync_breakfast_range,
)


def test_better_hotel_sync_maps_food_flags_to_breakfast_days(monkeypatch) -> None:
    settings = Settings(_env_file=None)
    client = BetterHotelBreakfastClient(settings)

    def fake_list_breakfast_reservations(*, service_start: date, service_end: date):
        assert service_start == date(2026, 6, 22)
        assert service_end == date(2026, 6, 29)
        return [
            {
                "id": "res-1",
                "arrival": "2026-06-21",
                "departure": "2026-06-24",
                "room": {"name": "102 KOMFORT"},
                "company": "Příklad s.r.o.",
                "main_guest": "guest-1",
                "reservation_note": [{"note": "Interní text", "housekeep": "Prosím druhý polštář"}],
                "guest_list": [
                    {"food": 1, "guest": {"id": "guest-1", "first_name": "Jan", "last_name": "Novak", "birth_date": "1990-01-01", "address": {"country": "CZE"}}},
                    {"food": 2, "guest": {"first_name": "Eva", "last_name": "Nova", "birth_date": "2025-06-23"}},
                    {"food": 0, "guest": {"first_name": "Bez", "last_name": "Snidane", "birth_date": "2015-01-01"}},
                ],
            },
            {
                "id": "res-2",
                "arrival": "2026-06-23",
                "departure": "2026-06-24",
                "room": {"name": "205 SUPERIOR"},
                "guest_list": [
                    {"food": 3, "guest": {"first_name": "Petr", "last_name": "Host"}},
                ],
            },
        ]

    monkeypatch.setattr(client, "list_breakfast_reservations", fake_list_breakfast_reservations)

    aggregates, reservations_count, _ = client.build_aggregates(
        service_start=date(2026, 6, 22),
        service_end=date(2026, 6, 29),
    )

    assert reservations_count == 2
    assert [(item.service_date.isoformat(), item.room_number, item.guest_count) for item in aggregates] == [
        ("2026-06-22", "102", 2),
        ("2026-06-23", "102", 2),
        ("2026-06-24", "102", 2),
        ("2026-06-24", "205", 1),
    ]
    assert aggregates[0].guest_name == "Jan Novak; Eva Nova"
    assert aggregates[0].guest_names == "Jan Novak; Eva Nova; Bez Snidane"
    assert aggregates[0].country_code == "CZ"
    assert aggregates[0].reservations["res-1"]["company_name"] == "Příklad s.r.o."
    assert aggregates[0].reservations["res-1"]["breakfast_adults"] == 1
    assert aggregates[0].reservations["res-1"]["breakfast_children_0_2"] == 1
    assert aggregates[0].reservations["res-1"]["breakfast_children_3_17"] == 0
    assert aggregates[0].reservations["res-1"]["breakfast_age_unknown"] == 0
    assert aggregates[0].housekeeping_note == "Prosím druhý polštář"
    assert aggregates[0].source_key == "2026-06-22|res-1"
    assert aggregates[-1].source_key == "2026-06-24|res-2"


def test_breakfast_age_groups_follow_service_date_and_report_missing_birthdays() -> None:
    from app.services.breakfast.sync import _breakfast_guest_age_group

    assert _breakfast_guest_age_group({"guest": {"birth_date": "2024-06-23"}}, date(2026, 6, 22)) == "children_0_2"
    assert _breakfast_guest_age_group({"guest": {"birth_date": "2008-06-23"}}, date(2026, 6, 22)) == "children_3_17"
    assert _breakfast_guest_age_group({"guest": {"birth_date": "2008-06-22"}}, date(2026, 6, 22)) == "adults"
    assert _breakfast_guest_age_group({"guest": {}}, date(2026, 6, 22)) == "unknown"


def test_breakfast_sync_admin_endpoint_and_removed_mailbox(api_request) -> None:
    status, payload = api_request("/api/v1/admin/settings/breakfast-sync")
    assert status == 200
    assert isinstance(payload, dict)
    assert payload["provider"] == "kajovobetterhotel_mcp"
    assert payload["breakfast_window_days_forward"] == 7
    assert payload["breakfast_food_codes"] == [1, 2, 3]
    assert payload["scheduler_interval_seconds"] == 300
    assert "schedule_times" not in payload

    removed_status, _ = api_request("/api/v1/admin/settings/breakfast-mailbox")
    assert removed_status == 404


def test_parse_breakfast_food_codes_always_includes_half_and_full_board() -> None:
    assert parse_breakfast_food_codes("1") == {1, 2, 3}
    assert parse_breakfast_food_codes("5") == {1, 2, 3, 5}


def test_better_hotel_sync_replaces_local_notes_with_housekeeping_note(
    tmp_path, monkeypatch
) -> None:
    target_day = date(2026, 7, 24)
    engine = create_engine(f"sqlite:///{tmp_path / 'breakfast-sync-notes.db'}")
    Base.metadata.create_all(bind=engine)
    session_local = sessionmaker(bind=engine)

    with session_local() as db:
        from app.db.models import ReservationBreakfastDiet
        db.add_all([
            ReservationBreakfastDiet(reservation_id="res-101", diet_no_gluten=True, diet_no_pork=True),
            ReservationBreakfastDiet(reservation_id="res-102", diet_no_milk=True),
        ])
        db.add(
            BreakfastOrder(
                service_date=target_day,
                source_key="2026-07-24|res-101",
                room_number="101",
                guest_name="Puvodni host",
                guest_count=1,
                status="pending",
                note="Rucni poznamka recepce",
                diet_no_gluten=True,
                diet_no_milk=False,
                diet_no_pork=True,
            )
        )
        db.add(
            BreakfastOrder(
                service_date=target_day,
                source_key="2026-07-24|res-102",
                room_number="102",
                guest_name="Systemovy host",
                guest_count=1,
                status="pending",
                note="Automatická synchronizace Better Hotel API",
                diet_no_gluten=False,
                diet_no_milk=True,
                diet_no_pork=False,
            )
        )
        db.commit()

    class FakeBetterHotelBreakfastClient:
        def __init__(self, settings):
            self.settings = settings

        def build_aggregates(self, *, service_start: date, service_end: date):
            assert service_start == target_day
            assert service_end == target_day
            return (
                [
                    BetterHotelBreakfastAggregate(
                        service_date=target_day,
                        source_key="2026-07-24|res-101",
                        room_number="101",
                        guest_count=2,
                        guest_name="Novy host",
                        housekeeping_note="Pokojská: polštář navíc",
                        reservations={"res-101": {
                            "arrival": date(2026, 7, 22),
                            "departure": date(2026, 7, 25),
                            "guest_name": "Novy host",
                            "company_name": "Příklad s.r.o.",
                            "breakfast_adults": 1,
                            "breakfast_children_0_2": 1,
                            "breakfast_children_3_17": 0,
                            "breakfast_age_unknown": 0,
                        }},
                    ),
                    BetterHotelBreakfastAggregate(
                        service_date=target_day,
                        source_key="2026-07-24|res-102",
                        room_number="102",
                        guest_count=1,
                        guest_name="Bez poznamky",
                    ),
                ],
                2,
                "source-hash",
            )

    monkeypatch.setattr(breakfast_sync_service, "BetterHotelBreakfastClient", FakeBetterHotelBreakfastClient)
    monkeypatch.setattr(breakfast_sync_service, "prague_today", lambda: target_day)

    with session_local() as db:
        original_ids = {row.room_number: row.id for row in db.scalars(select(BreakfastOrder)).all()}
        result = sync_breakfast_range(
            db,
            settings=Settings(_env_file=None),
            range_start=target_day,
            range_end=target_day,
            trigger="test",
            note="Automaticka synchronizace Better Hotel API",
        )

    assert result.imported_rows == 2
    with session_local() as db:
        rows = db.scalars(
            select(BreakfastOrder)
            .where(BreakfastOrder.service_date == target_day)
            .order_by(BreakfastOrder.room_number.asc())
        ).all()
        assert {row.room_number: row.id for row in rows} == original_ids
        assert [(row.room_number, row.note) for row in rows] == [
            ("101", "Pokojská: polštář navíc"),
            ("102", None),
        ]
        assert rows[0].diet_no_gluten is True
        assert rows[0].diet_no_pork is True
        assert rows[1].diet_no_milk is True
        from app.services.breakfast.diets import enrich_orders
        enrich_orders(db, rows)
        assert rows[0].reservations[0].company_name == "Příklad s.r.o."
        assert rows[0].reservations[0].breakfast_adults == 1
        assert rows[0].reservations[0].breakfast_children_0_2 == 1


def test_sync_preserves_matching_manual_state_but_removes_missing_rows(monkeypatch, tmp_path) -> None:
    target_day = date(2026, 6, 22)
    engine = create_engine(f"sqlite:///{tmp_path / 'breakfast-sync-served.db'}")
    Base.metadata.create_all(bind=engine)
    session_local = sessionmaker(bind=engine)

    class FakeClient:
        def __init__(self, settings) -> None:
            del settings

        def build_aggregates(self, *, service_start: date, service_end: date):
            assert (service_start, service_end) == (target_day, target_day)
            return (
                [
                    BetterHotelBreakfastAggregate(target_day, "2026-06-22|res-101", "101", 2, "Novy host"),
                    BetterHotelBreakfastAggregate(target_day, "2026-06-22|res-102", "102", 1, "Novy host 2"),
                ],
                2,
                "source-hash",
            )

    monkeypatch.setattr(breakfast_sync_service, "BetterHotelBreakfastClient", FakeClient)
    monkeypatch.setattr(breakfast_sync_service, "prague_today", lambda: date(2026, 6, 23))

    with session_local() as db:
        db.add_all(
            [
                BreakfastOrder(service_date=target_day, source_key="2026-06-22|res-101", room_number="101", guest_name="Puvodni host", guest_count=1, status="served"),
                BreakfastOrder(service_date=target_day, source_key="manual:fixture", room_number="401", guest_name="Manual", guest_count=1, status="served"),
                BreakfastOrder(service_date=target_day, source_key="2026-06-22|res-999", room_number="999", guest_name="Vydany mimo zdroj", guest_count=1, status="served"),
            ]
        )
        db.commit()

        sync_breakfast_range(
            db,
            settings=Settings(_env_file=None),
            range_start=target_day,
            range_end=target_day,
            trigger="test",
            note="Test synchronizace",
        )

        orders = {
            order.room_number: order
            for order in db.scalars(select(BreakfastOrder).where(BreakfastOrder.service_date == target_day))
        }
        assert orders["101"].status == "served"
        assert orders["101"].guest_name == "Novy host"
        assert orders["102"].status == "pending"
        assert "999" not in orders
        assert orders["401"].status == "served"


def test_sync_preserves_unattributed_legacy_order_without_reassigning_served_status(monkeypatch, tmp_path) -> None:
    target_day = date(2026, 7, 1)
    engine = create_engine(f"sqlite:///{tmp_path / 'breakfast-sync-legacy-room.db'}")
    Base.metadata.create_all(bind=engine)
    session_local = sessionmaker(bind=engine)

    class FakeClient:
        def __init__(self, settings) -> None:
            del settings

        def build_aggregates(self, *, service_start: date, service_end: date):
            assert (service_start, service_end) == (target_day, target_day)
            return (
                [
                    BetterHotelBreakfastAggregate(
                        target_day,
                        build_breakfast_source_key(service_date=target_day, reservation_ids={"res-legacy"}),
                        "101",
                        2,
                        "Novy host",
                    ),
                ],
                1,
                "source-hash",
            )

    monkeypatch.setattr(breakfast_sync_service, "BetterHotelBreakfastClient", FakeClient)
    monkeypatch.setattr(breakfast_sync_service, "prague_today", lambda: target_day)

    with session_local() as db:
        db.add(
            BreakfastOrder(
                service_date=target_day,
                room_number="101",
                guest_name="Legacy host",
                guest_count=1,
                status="served",
                note="Legacy note",
                diet_no_gluten=True,
            )
        )
        db.commit()

        import pytest

        with pytest.raises(breakfast_sync_service.BetterHotelSyncError, match="Neověřený původ"):
            sync_breakfast_range(db, settings=Settings(_env_file=None), range_start=target_day,
                                 range_end=target_day, trigger="test", note="Test synchronizace")
        assert len(db.scalars(select(BreakfastOrder)).all()) == 1
        order = db.scalar(select(BreakfastOrder).where(BreakfastOrder.service_date == target_day))
        assert order is not None
        assert order.status == "served"
        assert order.note == "Legacy note" and order.diet_no_gluten
        assert order.guest_name == "Legacy host" and order.source_key is None


def test_repeated_cursor_and_incomplete_batches_fail_closed(monkeypatch):
    import pytest

    client = BetterHotelBreakfastClient(Settings(_env_file=None))
    day = date(2026, 12, 31)
    for meta in ({"has_more": True, "cursor": "stuck"}, {"problems": ["read_interrupted"]}):
        pages = []

        def page(path, query):
            pages.append(query["cursor"])
            assert len(pages) <= 2
            return {"meta": meta, "data": []}

        monkeypatch.setattr(client, "_request_json", page)
        with pytest.raises(breakfast_sync_service.BetterHotelSyncError):
            client.list_breakfast_reservations(service_start=day, service_end=day)
        assert len(pages) == (2 if "cursor" in meta else 1)
