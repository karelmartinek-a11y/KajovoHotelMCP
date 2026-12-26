from datetime import date
from threading import Barrier
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.services import better_hotel_mcp as bridge
from app.services.breakfast.sync import BetterHotelBreakfastClient
from app.services.housekeeping import BetterHotelHousekeepingClient, BetterHotelHousekeepingError


def test_full_overview_and_breakfast(monkeypatch):
    calls = []
    simultaneous = Barrier(9, timeout=5)

    async def call(name, arguments, token):
        assert name == bridge.READ
        if arguments["dataset"] == "stays":
            simultaneous.wait()
        calls.append(arguments)
        more = arguments["dataset"] == "breakfast" and "cursor" not in arguments
        return {"data": [], "meta": {"has_more": more, "cursor": "next" if more else None}}

    monkeypatch.setattr(bridge, "_call", call)
    monkeypatch.setattr(bridge, "_token", lambda: "fixture")
    settings = Settings(_env_file=None)
    today = date(2026, 12, 16)
    rooms = BetterHotelHousekeepingClient(settings)
    rooms.list_current_rooms()
    rooms.list_room_statuses()
    rooms.blocks_for_day(today)
    rooms.reservations_for_day(today, include_options=True)
    rooms._list_pages("/res-tag", {})
    BetterHotelBreakfastClient(settings).list_breakfast_reservations(service_start=today, service_end=today)
    assert [a["dataset"] for a in calls] == ["rooms", "statuses", "blocks"] + ["stays"] * 9 + ["tags", "breakfast", "breakfast"]
    assert len({(a["state"], a["range_type"]) for a in calls if a["dataset"] == "stays"}) == 9
    assert calls[-1]["cursor"] == "next"


def test_missing_machine_connection_never_uses_provider(monkeypatch, tmp_path):
    monkeypatch.setattr(bridge, "CREDENTIALS", tmp_path / "missing")
    with pytest.raises(BetterHotelHousekeepingError):
        BetterHotelHousekeepingClient(Settings(_env_file=None)).list_current_rooms()


def test_room_write_never_retried_on_disconnect(monkeypatch):
    calls = []

    async def call(name, arguments, token):
        calls.append((name, arguments))
        raise TimeoutError

    monkeypatch.setattr(bridge, "_call", call)
    monkeypatch.setattr(bridge, "_token", lambda: "fixture")
    with pytest.raises(bridge.BridgeError):
        bridge.request("/room-current-status/42", method="PATCH", body={"room_status_id": "4"})
    assert len(calls) == 1 and calls[0][0] == bridge.WRITE
    assert calls[0][1]["request_id"] and calls[0][1]["room_id"] == "42"


@pytest.mark.parametrize("duration", [4.898, 29.54, 42.387])
def test_read_interruption_retries_only_the_page(monkeypatch, duration):
    clock = iter([0, duration, duration + 0.25])
    monkeypatch.setattr(bridge, "time", SimpleNamespace(monotonic=clock.__next__, sleep=lambda _: None))
    calls = []

    async def call(name, arguments, token):
        calls.append((name, arguments))
        if len(calls) == 1:
            raise bridge.ReadInterrupted()
        return {"data": [], "meta": {}}

    monkeypatch.setattr(bridge, "_call", call)
    monkeypatch.setattr(bridge, "_token", lambda: "fixture")
    bridge.request("/room-status", query={"cursor": "page2"})
    assert calls == [(bridge.READ, {"dataset": "statuses", "cursor": "page2"})] * 2


def test_provider_rejection_does_not_retry(monkeypatch):
    calls = []

    async def call(name, arguments, token):
        calls.append(name)
        raise bridge.BridgeError()

    monkeypatch.setattr(bridge, "_call", call)
    monkeypatch.setattr(bridge, "_token", lambda: "fixture")
    with pytest.raises(bridge.BridgeError):
        bridge.request("/room-status")
    assert calls == [bridge.READ]


@pytest.mark.parametrize(("times", "attempts"), [([0, 51], 1), ([0, 42, 101], 1), ([0, 42, 43], 2)])
def test_page_retry_exhausted(monkeypatch, times, attempts):
    calls = []
    clock = iter([*times, times[-1]])
    monkeypatch.setattr(bridge, "time", SimpleNamespace(monotonic=clock.__next__, sleep=lambda _: None))
    monkeypatch.setattr(bridge, "_token", lambda: "fixture")

    async def call(name, arguments, token):
        calls.append(name)
        raise bridge.ReadInterrupted()

    monkeypatch.setattr(bridge, "_call", call)
    with pytest.raises(bridge.ReadInterrupted):
        bridge.request("/room-status")
    assert calls == [bridge.READ] * attempts
