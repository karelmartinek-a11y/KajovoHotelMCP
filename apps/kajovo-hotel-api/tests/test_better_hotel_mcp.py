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


@pytest.mark.parametrize("code,count", [(401, 1), (403, 1), (429, 1), (502, 2), (503, 2)])
def test_nested_http_read_failure_preserves_cursor_and_denials(monkeypatch, code, count):
    import httpx

    attempts = []
    monkeypatch.setattr(bridge, "_token", lambda: "fixture")

    async def call(name, arguments, token):
        attempts.append(arguments.copy())
        response = httpx.Response(code, request=httpx.Request("POST", "https://example.invalid"))
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as failure:
            raise ExceptionGroup("isolated", [ExceptionGroup("stream", [failure])])

    monkeypatch.setattr(bridge, "_call", call)
    with pytest.raises(bridge.BridgeError):
        bridge.request("/room-status", query={"cursor": "next"})
    assert attempts == [{"dataset": "statuses", "cursor": "next"}] * count


def test_parallel_token_lookups_share_only_the_current_flight(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    calls = []
    started, waiting = Event(), Event()

    class ObservedFuture(bridge.Future):
        def result(self, *args, **kwargs):
            waiting.set()
            return super().result(*args, **kwargs)

    def resolve():
        calls.append(1)
        started.set()
        assert waiting.wait(3)
        return "fixture"

    monkeypatch.setattr(bridge, "Future", ObservedFuture)
    monkeypatch.setattr(bridge, "_load_token", resolve)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(bridge._token)
        assert started.wait(3)
        second = pool.submit(bridge._token)
        assert first.result() == second.result() == "fixture"
    assert len(calls) == 1
    assert bridge._token() == "fixture" and len(calls) == 2
