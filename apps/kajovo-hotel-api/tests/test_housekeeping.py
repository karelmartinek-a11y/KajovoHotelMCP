from datetime import date

import pytest

from app.config import Settings
from app.services.better_hotel_notes import housekeep_note
from app.services.housekeeping import STATUS_NAMES, BetterHotelHousekeepingClient


def test_housekeeper_note_uses_only_housekeep_field() -> None:
    assert housekeep_note({"reservation_note": [{"note": "Interní text", "housekeep": "  Přistýlka  "}, {"housekeep": "Přistýlka"}]}) == "Přistýlka"
    assert housekeep_note({"reservation_note": [{"note": "Interní text", "housekeep": "  "}]}) is None


@pytest.fixture(autouse=True)
def hotel_today(monkeypatch):
    monkeypatch.setattr("app.services.housekeeping.current_hotel_date", lambda: date(2026, 9, 17))


@pytest.mark.parametrize("status", list(STATUS_NAMES))
def test_only_arrival_clean_is_ready_for_arrival(status):
    client = FakeHousekeepingClient()
    client.current_status_key = status
    room = client.build_overview(date(2026, 9, 17))["rooms"][0]
    assert room["ready_for_arrival"] is (status == "clean")


def _reservation(
    reservation_id: str,
    room_id: str,
    room_name: str,
    *,
    arrival: str,
    departure: str,
    checkedin: str | None = None,
    checkedout: str | None = None,
    label: str = "Host",
    persons: int = 1,
) -> dict:
    return {
        "id": reservation_id,
        "arrival": arrival,
        "departure": departure,
        "label": label,
        "persons": persons,
        "room": {"id": room_id, "name": room_name},
        "reservation_status": {"name": "Check-in" if checkedin else "Potvrzeno"},
        "reservation_action": [{"checkedin": checkedin, "checkedout": checkedout}],
    }


class FakeHousekeepingClient(BetterHotelHousekeepingClient):
    def __init__(self) -> None:
        super().__init__(Settings(_env_file=None))
        self.patch_body: dict | None = None
        self.current_status_key = "dirty"

    def list_current_rooms(self) -> list[dict]:
        return [
            {
                "room_id": "room-101",
                "room_name": "101 KOMFORT",
                "room_status_id": f"{self.current_status_key}-id",
                "room_status": {
                    "id": f"{self.current_status_key}-id",
                    "name": STATUS_NAMES[self.current_status_key],
                    "color": "#F57621",
                },
            },
            {
                "room_id": "room-102",
                "room_name": "102 KOMFORT",
                "room_status_id": "clean-id",
                "room_status": {"id": "clean-id", "name": STATUS_NAMES["clean"], "color": "#138B43"},
            },
            {
                "room_id": "room-103",
                "room_name": "103 KOMFORT",
                "room_status_id": "dirty-id",
                "room_status": {"id": "dirty-id", "name": STATUS_NAMES["dirty"], "color": "#F57621"},
            },
            {"room_id": "heading", "room_name": "PRVNÍ PATRO", "room_status_id": None, "room_status": None},
            {"room_id": "test", "room_name": 999.0, "room_status_id": "dirty-id", "room_status": None},
        ]

    def list_room_statuses(self) -> list[dict]:
        return [{"id": f"{key}-id", "name": name} for key, name in STATUS_NAMES.items()]

    def list_reservations(self, service_date: date, *, range_type: str, state: str) -> list[dict]:
        assert service_date == date(2026, 9, 17)
        departure_101 = _reservation(
            "dep-101", "room-101", "101 KOMFORT", arrival="2026-09-16", departure="2026-09-17",
            checkedin="2026-09-16T12:00:00+00:00", checkedout="2026-09-17T09:00:00+00:00",
            label="Novákovi", persons=2,
        )
        departure_102 = _reservation(
            "dep-102", "room-102", "102 KOMFORT", arrival="2026-09-16", departure="2026-09-17",
            checkedin="2026-09-16T12:00:00+00:00", label="Svoboda", persons=1,
        )
        arrival_102 = _reservation(
            "arr-102", "room-102", "102 KOMFORT", arrival="2026-09-17", departure="2026-09-18",
            label="Svoboda", persons=1,
        )
        stay_103 = _reservation(
            "stay-103", "room-103", "103 KOMFORT", arrival="2026-09-15", departure="2026-09-19",
            checkedin="2026-09-15T12:00:00+00:00", label="Dvořák", persons=3,
        )
        if range_type == "departure" and state == "confirmed":
            return [departure_101, departure_102]
        if range_type == "departure" and state == "checked_out":
            return [departure_101]
        if range_type == "arrival":
            return [arrival_102]
        if range_type == "intersect":
            return [stay_103]
        raise AssertionError((range_type, state))

    def _request_json(self, path: str, *, method: str = "GET", query=None, body=None) -> dict:
        assert path == "/room-current-status/room-101"
        assert method == "PATCH"
        self.patch_body = body
        self.current_status_key = str(body["room_status_id"]).removesuffix("-id")
        return {"data": [], "meta": {"action": "updated"}}


def test_tile_colors_follow_catalog_by_id(monkeypatch):
    client = FakeHousekeepingClient()
    day = date(2026, 9, 17)
    rows = client.reservations_for_day(day)
    for row in rows:
        row["reservation_tag"] = [{"id": "green", "name": "Old"}, {"id": "orange"}]
    monkeypatch.setattr(client, "reservations_for_day", lambda day: rows)
    calls = []

    def catalog(path, query):
        calls.append(path)
        return [{"id": "orange", "name": "A", "color": "#F57722"},
                {"id": "green", "name": "B", "bg_color": "#148B43"}]

    monkeypatch.setattr(client, "_list_pages", catalog)
    rooms = client.build_overview(day)["rooms"]
    assert calls == ["/res-tag"]
    for group in ("stays", "departures", "arrivals"):
        stay = next(item for room in rooms for item in room[group])
        assert [(tag["name"], tag["color"]) for tag in stay["reservation_tags"]] == [
            ("B", "#148B43"), ("A", "#F57722")]


def test_housekeeping_overview_combines_schedule_and_current_cleaning_state() -> None:
    overview = FakeHousekeepingClient().build_overview(date(2026, 9, 17))

    assert overview["housekeeping_status_is_current"] is True
    assert [room["room_number"] for room in overview["rooms"]] == ["101", "102", "103"]
    by_number = {room["room_number"]: room for room in overview["rooms"]}
    assert by_number["101"]["operational_state"] == "checkout_departed_dirty"
    assert by_number["101"]["guest_label"] == "Novákovi"
    assert by_number["102"]["operational_state"] == "checkout_pending_clean"
    assert by_number["102"]["arrival_today"] is True
    assert by_number["103"]["operational_state"] == "occupied"
    assert by_number["103"]["persons"] == 3
    assert by_number["101"]["occupancy_state"] == "free"
    assert by_number["102"]["departures"][0]["reservation_id"] == "dep-102"
    assert by_number["102"]["arrivals"][0]["reservation_id"] == "arr-102"
    assert by_number["103"]["stays"][0]["reservation_id"] == "stay-103"


@pytest.mark.parametrize("departure_out,arrival_in,arrival_out,clean,expected", [
    (False, False, False, "dirty", "checkout_pending"),
    (False, False, False, "clean", "checkout_pending_clean"),
    (False, False, False, "stay_no_linen", "checkout_pending_clean"),
    (False, False, False, "stay_with_linen", "checkout_pending_clean"),
    (False, True, False, "dirty", "arrived"),
    (False, True, False, "clean", "arrived"),
    (True, True, False, "dirty", "arrived"),
    (True, False, False, "dirty", "checkout_departed_dirty"),
    (True, False, False, "clean", "checkout_departed_clean"),
    (True, True, True, "clean", "checkout_departed_clean"),
])
def test_occupancy_precedence(departure_out, arrival_in, arrival_out, clean, expected):
    client = FakeHousekeepingClient()
    client.current_status_key = clean
    dep = _reservation("dep", "room-101", "101", arrival="2026-09-15", departure="2026-09-17", checkedin="2026-09-15T12:00:00Z", checkedout="2026-09-17T09:00:00Z" if departure_out else None)
    arr = _reservation("arr", "room-101", "101", arrival="2026-09-17", departure="2026-09-18", checkedin="2026-09-17T12:00:00Z" if arrival_in else None, checkedout="2026-09-17T13:00:00Z" if arrival_out else None)
    client.reservations_for_day = lambda day: [dep, arr]
    room = client.build_overview(date(2026, 9, 17))["rooms"][0]
    assert room["operational_state"] == expected
    assert room["occupied"] == (expected in {"arrived", "checkout_pending", "checkout_pending_clean"})


def test_other_date_keeps_live_occupancy_and_separate_guests():
    client = FakeHousekeepingClient()
    future = _reservation("future", "room-101", "101", arrival="2026-09-20", departure="2026-09-22", label="Budoucí host", persons=4)
    live = _reservation("live", "room-101", "101", arrival="2026-09-17", departure="2026-09-19", checkedin="2026-09-17T12:00:00Z")
    client.reservations_for_day = lambda day: [live] if day == date(2026, 9, 17) else [future]
    overview = client.build_overview(date(2026, 9, 20))
    room = overview["rooms"][0]
    assert room["occupancy_state"] == "arrived"
    assert room["arrivals"][0]["guest_label"] == "Budoucí host"
    assert room["persons"] == 4
    assert room["current_persons"] == 1
    assert overview["occupancy_date"] == date(2026, 9, 17)


def test_country_uses_first_lodged_guest_before_main_guest():
    from app.services.housekeeping import _stay_read
    reservation = _reservation("r", "room-101", "101", arrival="2026-09-17", departure="2026-09-20")
    reservation.update(main_guest="main", guest_list=[{"guest": {"id": "other", "address": {"country": "DEU"}}}, {"guest": {"id": "main", "address": {"country": "CZE"}}}])
    assert _stay_read(reservation)["country_name"] == "Německo"
    reservation["main_guest"] = "missing"
    assert _stay_read(reservation)["country_name"] == "Německo"


def test_planned_arrival_without_checkin_and_empty_room_are_free():
    client = FakeHousekeepingClient()
    client.reservations_for_day = lambda day: [_reservation("r", "room-101", "101", arrival="2026-09-17", departure="2026-09-20")]
    rooms = client.build_overview(date(2026, 9, 17))["rooms"]
    assert all(room["occupancy_state"] == "free" for room in rooms)


@pytest.mark.parametrize("status_key", list(STATUS_NAMES))
def test_housekeeping_status_update_uses_exact_catalogue_name_and_verifies_result(status_key: str) -> None:
    client = FakeHousekeepingClient()
    client.current_status_key = "clean" if status_key == "dirty" else "dirty"
    updated = client.update_room_status("room-101", status_key)

    assert client.patch_body == {"room_status_id": f"{status_key}-id", "return_detail": True}
    assert updated["room_status"]["name"] == STATUS_NAMES[status_key]


def test_housekeeping_status_update_skips_same_status_without_history_side_effect() -> None:
    client = FakeHousekeepingClient()

    updated = client.update_room_status("room-101", "dirty")

    assert client.patch_body is None
    assert updated["room_status"]["name"] == "Neuklizeno"


def test_housekeeping_status_update_accepts_matching_expected_status() -> None:
    client = FakeHousekeepingClient()
    client.current_status_key = "clean"

    updated = client.update_room_status("room-101", "dirty", expected_status_key="clean")

    assert client.patch_body == {"room_status_id": "dirty-id", "return_detail": True}
    assert updated["room_status"]["name"] == "Neuklizeno"


def test_housekeeping_status_update_rejects_changed_expected_status_before_patch() -> None:
    from app.services.housekeeping import HousekeepingRoomStatusConflict

    client = FakeHousekeepingClient()
    client.current_status_key = "clean"

    with pytest.raises(HousekeepingRoomStatusConflict):
        client.update_room_status("room-101", "dirty", expected_status_key="do_not_disturb")

    assert client.patch_body is None


def test_housekeeping_status_update_contract_requires_expected_status() -> None:
    from pydantic import ValidationError

    from app.api.schemas import HousekeepingRoomStatusUpdate

    with pytest.raises(ValidationError):
        HousekeepingRoomStatusUpdate.model_validate({"status": "clean"})


def test_housekeeping_route_returns_http_409_for_stale_status_without_provider_patch(monkeypatch) -> None:
    from types import SimpleNamespace

    from fastapi import FastAPI
    from tests.asgi_client import asgi_client

    from app.api.routes import housekeeping as route
    from app.db.session import get_db
    from app.services.housekeeping import HousekeepingRoomStatusConflict

    class FakeDatabase:
        bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

        def __init__(self) -> None:
            self.locked_resources: list[str] = []

        def execute(self, _statement, parameters):
            self.locked_resources.append(parameters["resource"])

    class StaleStatusClient:
        patch_attempted = False

        def update_room_status(self, *_args, **_kwargs) -> None:
            raise HousekeepingRoomStatusConflict("Stav pokoje se změnil. Obnovte přehled.")

    database = FakeDatabase()
    provider = StaleStatusClient()
    app = FastAPI()
    app.add_api_route("/rooms/{room_id}", route.update_housekeeping_room_status, methods=["PATCH"])
    app.dependency_overrides[get_db] = lambda: database
    monkeypatch.setattr(route, "_client", lambda: provider)

    response = asgi_client(app).patch(
        "/rooms/room-101?date=2026-09-17",
        json={"status": "dirty", "expected_status": "do_not_disturb"},
    )

    assert response.status_code == 409
    assert "změnil" in response.json()["detail"]
    assert database.locked_resources == ["housekeeping:room:room-101"]
    assert provider.patch_attempted is False


@pytest.mark.parametrize(('arrival', 'departure', 'coverage'), [
    ('2026-09-17', '2026-09-20', 'right'),
    ('2026-09-14', '2026-09-17', 'left'),
    ('2026-09-14', '2026-09-20', 'full'),
    ('2026-09-17', '2026-09-17', 'full'),
    ('2026-09-18', '2026-09-20', None),
])
def test_block_projection_is_room_bound_and_does_not_change_occupancy(monkeypatch, arrival, departure, coverage):
    client = FakeHousekeepingClient()
    calls = []
    def pages(path, query):
        calls.append((path, query))
        return [{'id': 'block-1', 'mode': 3, 'arrival': arrival, 'departure': departure,
                 'room': {'id': 'room-103', 'name': '103 KOMFORT'}}]
    monkeypatch.setattr(client, '_list_pages', pages)
    original = client.build_overview(date(2026, 9, 17))
    assert calls == []
    projected = client.build_overview(date(2026, 9, 17), include_blocks=True)
    assert len(calls) == 1
    assert calls[0] == ('/reservation', {'filter[from]': '2026-09-17', 'filter[to]': '2026-09-17',
        'filter[range_type]': 'intersect', 'filter[mode]': 'block', 'filter[state]': 'all', 'expand[]': ['room']})
    for before, after in zip(original['rooms'], projected['rooms']):
        assert {k: v for k, v in before.items() if k != 'blocks'} == {k: v for k, v in after.items() if k != 'blocks'}
        assert after['blocks'] == ([{'block_id': 'block-1', 'arrival': arrival, 'departure': departure, 'coverage': coverage}]
            if coverage and after['room_id'] == 'room-103' else [])


@pytest.mark.parametrize('changes', [{'mode': 1}, {'room': None}, {'arrival': 'bad'}, {'departure': '2026-09-16'}, {'id': ''}])
def test_invalid_block_is_an_error_not_an_empty_room(monkeypatch, changes):
    from app.services.housekeeping import BetterHotelHousekeepingError
    client = FakeHousekeepingClient()
    block = {'id': 'block-1', 'mode': 3, 'arrival': '2026-09-17', 'departure': '2026-09-20',
             'room': {'id': 'room-103', 'name': '103 KOMFORT'}, **changes}
    monkeypatch.setattr(client, '_list_pages', lambda *_: [block])
    with pytest.raises(BetterHotelHousekeepingError, match='blokaci'):
        client.build_overview(date(2026, 9, 17), include_blocks=True)


def test_verified_response_reuses_only_display_context(monkeypatch):
    client = FakeHousekeepingClient()
    day = date(2026, 9, 17)
    overview = client.build_overview(day)
    overview["rooms"][0]["departures"].clear()
    verified = client.update_room_status("room-101", "clean", expected_status_key="dirty")
    monkeypatch.setattr(client, "list_current_rooms", lambda: pytest.fail("redundant room read"))
    calls = []
    original = client.reservations_for_day
    monkeypatch.setattr(client, "reservations_for_day", lambda d: calls.append(d) or original(d))
    room, = client.verified_overview(verified, day, False, False)["rooms"]
    assert room["ready_for_arrival"] and room["housekeeping_status_key"] == "clean"
    assert room["departures"] and room["operational_state"] == "checkout_departed_clean"
    assert calls == []
    monkeypatch.setattr("app.services.housekeeping.monotonic", lambda: float("inf"))
    assert client.verified_overview(verified, day, False, False)["rooms"] == [room]
    assert calls == [day]
