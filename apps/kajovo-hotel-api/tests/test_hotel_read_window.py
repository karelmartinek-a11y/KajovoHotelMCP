"""Integration with a real stateless Streamable HTTP MCP peer on loopback."""
import asyncio
import socket
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread

import pytest
import uvicorn
from mcp.server.fastmcp import FastMCP

from app.config import Settings
from app.services import better_hotel_mcp as bridge
from app.services import hotel_read_window as window
from app.services import housekeeping as rooms


@pytest.fixture
def peer(monkeypatch):
    server = FastMCP("read-peer", stateless_http=True, json_response=True)
    stats = Counter()
    scene = dict(status="dirty", broken=False)

    @server.tool()
    async def hotel_operations_page(dataset: str, cursor: str | None = None, start: str | None = None,
                                    end: str | None = None, state: str | None = None,
                                    range_type: str | None = None) -> dict[str, object]:
        stats[dataset] += 1
        stats["active"] += 1
        stats["peak"] = max(stats["active"], stats["peak"])
        await asyncio.sleep(.035)
        stats["active"] -= 1
        more = dataset == "rooms" and cursor is None
        rows = []
        if dataset == "rooms" and scene["broken"]:
            return {"verification": {"tool": "wrong"}}
        if dataset == "rooms" and cursor == "next":
            rows = [{"room_id": "101", "room_name": "101",
                     "room_status": {"id": scene["status"], "name": rooms.STATUS_NAMES[scene["status"]]}}]
        return {"verification": {"tool": bridge.READ}, "data": rows,
                "meta": {"has_more": more, "cursor": "next" if more else None}}

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        api = uvicorn.Server(uvicorn.Config(server.streamable_http_app(), log_config=None, ws="none"))
        worker = Thread(target=api.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            for _ in range(100):
                if api.started:
                    break
                time.sleep(.02)
            assert api.started
            monkeypatch.setattr(bridge, "ENDPOINT", f"http://127.0.0.1:{port}/mcp")
            monkeypatch.setattr(bridge, "_cached", ("fixture", time.monotonic() + 300, 41))
            monkeypatch.setattr(bridge, "_token", lambda: "fixture")
            monkeypatch.setattr(bridge.hotel_library, "production", lambda: True)
            monkeypatch.setattr(window, "day_inputs", window.DayInputs())
            monkeypatch.setattr(window, "calendar_inputs", window.DayInputs())
            yield scene, stats
        finally:
            api.should_exit = True
            worker.join(timeout=3)
            assert not worker.is_alive()


def test_room_status_live_on_each_request_and_stays_refreshed_explicitly(peer, monkeypatch):
    scene, stats = peer
    client = rooms.BetterHotelHousekeepingClient(Settings(_env_file=None))

    def board(fresh=False):
        return client.build_overview(rooms.current_hotel_date(), include_options=True, include_blocks=True, fresh=fresh)

    one = board()
    assert one["rooms"][0]["housekeeping_status_key"] == "dirty"
    assert stats["peak"] > 1 and stats["stays"] == 9
    scene["status"] = "clean"
    two = board()
    assert two["rooms"][0]["housekeeping_status_key"] == "clean"
    assert stats["rooms"] == 4 and stats["stays"] == 9 and stats["blocks"] == 1
    assert two["loaded_at"] == one["loaded_at"]
    assert board(True)["loaded_at"] > one["loaded_at"]
    assert stats["stays"] == 18 and stats["blocks"] == 2
    scene["broken"] = True
    with pytest.raises(rooms.BetterHotelHousekeepingError):
        board()
    monkeypatch.setattr(bridge, "_token", lambda: "revoked")
    with pytest.raises(rooms.BetterHotelHousekeepingError):
        board()
    assert stats["rooms"] == 7 and window.active.get() is None


def test_cold_concurrency_and_isolation(monkeypatch):
    cache = window.DayInputs()
    entered, finish = Event(), Event()
    calls = []

    def data():
        calls.append(1)
        entered.set()
        assert finish.wait(3)
        return [{"nested": []}], [], []

    def read(w):
        return cache.read(w, 1, data, fresh=False)

    one, two = (window.Window(None, None, time.monotonic() + 5, 1) for _ in range(2))
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(read, one)
        assert entered.wait(1)
        b = pool.submit(read, two)
        for _ in range(100):
            if two.source == "joined":
                break
            time.sleep(.005)
        finish.set()
        first, second = a.result(), b.result()
    assert len(calls) == 1 and two.source == "joined"
    first[1][0]["nested"].append("local")
    assert second[1] == read(one)[1] == [{"nested": []}]
    assert one.source == "recent"
    one.version = 2
    read(one)
    cache.read(one, 2, data, fresh=False)
    monkeypatch.setattr(window, "MAX_AGE", 0)
    cache.read(one, 2, data, fresh=False)
    assert len(calls) == 4
    one.deadline = 0
    with pytest.raises(TimeoutError):
        read(one)
    assert not cache.pending


def test_breakfast_session_uses_its_own_budget_and_no_room_cache(peer):
    from app.services.breakfast.sync import BetterHotelBreakfastClient

    _, stats = peer
    client = BetterHotelBreakfastClient(Settings(_env_file=None))
    day = rooms.current_hotel_date()
    for _ in range(2):
        data, count, _ = client.build_aggregates(service_start=day, service_end=day)
        assert not data and count == 0
    assert stats['breakfast'] == 2 and window.day_inputs.last is None


def test_transport_diagnostics_pair_server_failures_without_raw_payloads():
    import json
    import logging

    from app.observability import JsonFormatter, RepeatedErrorFilter, SafeTransportFilter, transport_id

    filt, repeated = SafeTransportFilter(), RepeatedErrorFilter()
    token = transport_id.set("a" * 32)
    try:
        for message, phase in [("Error processing JSON response", "json_response"),
                               ("Received exception from stream: private", "receive")]:
            record = logging.LogRecord("mcp.server.streamable_http", logging.ERROR, "", 1,
                                       message, ("private",), (ValueError, ValueError("private"), None))
            record.context = {"secret": "private"}
            assert filt.filter(record) and repeated.filter(record)
            rendered = JsonFormatter().format(record)
            assert "private" not in rendered and record.exc_info is None
            event = json.loads(rendered)
            assert event["transport_id"] == "a" * 32 and event["phase"] == phase
            assert event["code"] == "invalid_message"
    finally:
        transport_id.reset(token)


def test_lighting_partial_preserves_counts_but_never_exposes_devices():
    from mcp.types import CallToolResult

    from app.services.breakfast.lighting import read_result
    from app.services.hotel_mcp_operations import LightingState

    data = {"active": False, "status": "partial", "revision": 9, "unresolved": 1, "affected": 30}
    actual = read_result(CallToolResult(content=[], structuredContent={**data, "devices": ["private"]}))
    assert actual == data == LightingState.model_validate(actual).model_dump()


def test_thirty_two_overlapping_requests_share_only_current_load(peer):
    from threading import Barrier

    scene, stats = peer
    client = rooms.BetterHotelHousekeepingClient(Settings(_env_file=None))
    barrier = Barrier(32, timeout=5)

    def read(_):
        barrier.wait()
        return client.build_overview(rooms.current_hotel_date(), include_options=True, include_blocks=True)

    with ThreadPoolExecutor(32) as pool:
        boards = list(pool.map(read, range(32)))
    assert (stats["rooms"], stats["stays"], stats["blocks"]) == (2, 9, 1)
    assert len({id(board["rooms"][0]) for board in boards}) == 32
    assert {board["rooms"][0]["housekeeping_status_key"] for board in boards} == {"dirty"}
    scene["status"] = "clean"
    assert client.build_overview(rooms.current_hotel_date(), include_options=True,
                                 include_blocks=True)["rooms"][0]["housekeeping_status_key"] == "clean"
    assert stats["rooms"] == 4 and stats["stays"] == 9 and not window.live_boards.pending


def test_invalidation_separates_new_read_and_rejects_old_result(peer):
    entered, finish = Event(), Event()
    boards = window.LiveBoards()

    def before(_):
        entered.set()
        assert finish.wait(5)
        return "dirty"

    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(boards.read, 1, before)
        try:
            assert entered.wait(3)
            boards.invalidate()
            assert boards.read(1, lambda _: "clean") == "clean"
        finally:
            finish.set()
        with pytest.raises(bridge.BridgeError):
            first.result(timeout=3)
    assert not boards.pending


def test_prepare_today_bounded_without_status_reuse(peer, monkeypatch):
    _, stats = peer
    monkeypatch.setattr(rooms, "_prepared_at", None)
    with ThreadPoolExecutor(1) as pool:
        monkeypatch.setattr(rooms, "_prepare_pool", pool)
        for _ in range(32):
            rooms.prepare_today()
    assert stats["rooms"] == 0 and stats["stays"] == 9 and stats["blocks"] == 1
    rooms.prepare_today()
    client = rooms.BetterHotelHousekeepingClient(Settings(_env_file=None))
    board = client.build_overview(rooms.current_hotel_date(), include_options=True, include_blocks=True)
    assert board["rooms"][0]["housekeeping_status_key"] == "dirty"
    assert stats["rooms"] == 2 and stats["stays"] == 9


def test_fast_status_view_and_pending_stays_are_not_empty_occupancy(peer, monkeypatch):
    from app.api.schemas import HousekeepingPreview, HousekeepingStatuses

    scene, counts = peer
    client = rooms.BetterHotelHousekeepingClient(Settings(_env_file=None))
    day = rooms.current_hotel_date()
    assert HousekeepingStatuses.model_validate(client.status_board()).rooms[0].housekeeping_status_key == "dirty"
    assert counts["rooms"] == 2 and counts["stays"] == counts["blocks"] == 0
    scene["status"] = "clean"
    finish = Event()
    inputs = client._inputs

    def blocked(*args):
        assert finish.wait(4)
        return inputs(*args)

    monkeypatch.setattr(client, "_inputs", blocked)
    args = dict(include_blocks=True, include_options=True, fresh=True)
    with ThreadPoolExecutor(1) as pool:
        try:
            board = client.build_overview(day, progressive=True, **args)
            preview = HousekeepingPreview.model_validate(board)
            assert preview.pending_stays and preview.rooms[0].housekeeping_status_key == "clean"
            assert not {"occupied", "arrivals", "stays", "blocks", "guest_label"} & board["rooms"][0].keys()
            follow = pool.submit(client.build_overview, day, **args)
        finally:
            finish.set()
        complete = follow.result(timeout=5)
    assert complete["rooms"][0]["occupied"] is False and "pending_stays" not in complete
    assert (counts["rooms"], counts["stays"], counts["blocks"]) == (4, 9, 1)
    assert not window.live_boards.pending
    previous = complete["loaded_at"]
    assert client.build_overview(day, progressive=True, include_options=True,
                                 include_blocks=True)["loaded_at"] == previous


def test_separate_days_share_only_current_inputs_and_keep_live_status(peer):
    from datetime import timedelta

    scene, counts = peer
    client = rooms.BetterHotelHousekeepingClient(Settings(_env_file=None))
    day = rooms.current_hotel_date()
    other = day + timedelta(days=1)

    def visit(selected, fresh=False):
        result = client.build_overview(selected, include_blocks=True, include_options=True, fresh=fresh)
        assert result["date"] == selected and result["occupancy_date"] == day
        assert result["rooms"][0]["housekeeping_status_key"] == scene["status"]

    visit(other)
    assert counts["stays"] == 18 and counts["blocks"] == 2
    for target in [day, other, day]:
        scene["status"] = "clean" if scene["status"] == "dirty" else "dirty"
        visit(target)
    assert counts["rooms"] == 8 and counts["stays"] == 18
    visit(other, True)
    assert counts["rooms"] == 10 and counts["stays"] == 36


def test_refresh_ahead_never_hides_an_expired_day_or_explicit_refresh(monkeypatch):
    start = time.monotonic()
    now = [start]
    monkeypatch.setattr(window, "monotonic", lambda: now[0])
    cache = window.DayInputs()
    w = window.Window(None, None, start + 200, 1)
    cache.read(w, 1, lambda: (1,), fresh=False)
    now[0] += 34
    entered, finish = Event(), Event()

    def renew():
        entered.set()
        assert finish.wait(3)
        return (2,)

    with ThreadPoolExecutor(3) as pool:
        task = pool.submit(cache.read, w, 1, renew, fresh=False, max_age=rooms.RENEW_AFTER)
        try:
            assert entered.wait(1)
            assert cache.read(w, 1, lambda: (3,), fresh=False)[1] == 1
            explicit = pool.submit(cache.read, w, 1, lambda: (4,), fresh=True)
            now[0] += 12
            expired = pool.submit(cache.read, w, 1, lambda: (5,), fresh=False)
            time.sleep(.04)
            assert not explicit.done() and not expired.done()
        finally:
            finish.set()
        assert task.result() == explicit.result() == expired.result()
    assert not cache.preparing and not cache.pending
