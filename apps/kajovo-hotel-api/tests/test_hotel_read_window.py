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
def peer(monkeypatch, request):
    server = FastMCP("read-peer", stateless_http=True, json_response=True)
    stats = Counter()
    scene = dict(status="dirty", broken=False)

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
        if dataset == "stay_board":
            groups = [{"range_type": kind, "state": s, "indices": [], "strategy": "single"}
                      for kind in ("intersect", "departure", "arrival")
                      for s in ("confirmed", "checked_out", "waiting")]
            return {"verification": {"tool": bridge.READ}, "data": [],
                    "meta": {"format": "hotel-stay-board/1", "groups": groups,
                             "has_more": scene["broken"], "day": start}}
        if dataset == "statuses":
            rows = [{"id": key, "name": rooms.STATUS_NAMES[key]} for key in ("dirty", "clean")]
        if dataset == "rooms" and scene["broken"]:
            return {"verification": {"tool": "wrong"}}
        if dataset == "rooms" and cursor == "next":
            rows = [{"room_id": "101", "room_name": "101",
                     "room_status": {"id": scene["status"], "name": rooms.STATUS_NAMES[scene["status"]]}}]
        return {"verification": {"tool": bridge.READ}, "data": rows,
                "meta": {"has_more": more, "cursor": "next" if more else None}}

    if getattr(request, "param", None) == "batch":
        from typing import Literal
        hotel_operations_page.__annotations__["dataset"] = Literal["rooms", "tags", "blocks", "stay_board", "stays", "statuses"]
    server.tool()(hotel_operations_page)

    @server.tool()
    async def hotel_room_status_update(request_id: str, room_id: str, status_id: str) -> dict[str, object]:
        stats["writes"] += 1
        if not scene.get("ignore"):
            scene["status"] = status_id
        if scene.get("lost"):
            raise ValueError("acknowledgement lost")
        return {"verification": {"tool": bridge.WRITE}, "meta": {"action": "updated"}}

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


def test_negotiated_stay_board_validates_groups_and_preserves_precedence(peer, monkeypatch):
    from copy import deepcopy
    from types import SimpleNamespace
    from app.config import get_settings
    day = rooms.current_hotel_date()
    daystr = day.isoformat()
    filters = [(kind, state) for kind in ("intersect", "departure", "arrival")
               for state in ("confirmed", "checked_out", "waiting")]
    groups = [dict(range_type=k, state=s, indices=[], strategy="single") for k, s in filters]
    groups[0].update(indices=[0], strategy="room_types")
    groups[4].update(indices=[1])
    groups[8].update(indices=[2, 3])
    raw = dict(id="1", arrival=daystr, departure=daystr, label="before")
    payload = dict(data=[raw, dict(raw, label="after"), dict(raw, id="2", reservation_status={"name": "Opce"}),
                         dict(raw, id="3")], meta=dict(format="hotel-stay-board/1", has_more=False,
                                                     groups=groups, day=daystr))
    current = SimpleNamespace(stay_board=True, strategies=[])
    client = rooms.BetterHotelHousekeepingClient(get_settings())
    seen = []

    def request(path, query):
        seen.append((path, query))
        return deepcopy(payload)

    monkeypatch.setattr(client, "_request_json", request)
    token = window.active.set(current)
    try:
        result = client.reservations_for_day(day, include_options=True)
        assert [(r["id"], r["label"]) for r in result] == [("1", "after"), ("2", "before")]
        assert seen == [("/stay-board", {"day": daystr})] and current.strategies == ["room_types"]
        for alter in (
            lambda p: p["meta"].update(day="bad"),
            lambda p: p["meta"].update(has_more=True),
            lambda p: p["meta"].update(problems=["incomplete"]),
            lambda p: p["meta"]["groups"].pop(),
            lambda p: p["meta"]["groups"].reverse(),
            lambda p: p["meta"]["groups"][1].update(indices=[True]),
            lambda p: p["meta"]["groups"][1].update(indices=[-1]),
            lambda p: p["meta"]["groups"][1].update(indices=[99]),
            lambda p: p["meta"]["groups"][1].update(indices=[0, 1]),
            lambda p: p["data"].append(raw),
        ):
            broken = deepcopy(payload)
            alter(broken)
            with pytest.raises(rooms.BetterHotelHousekeepingError):
                rooms._checked_groups(broken, day, filters, current)
    finally:
        window.active.reset(token)


@pytest.mark.parametrize("peer", ["batch"], indirect=True)
def test_sdk_board_negotiation_and_incomplete_day(peer):
    scene, stats = peer
    client = rooms.BetterHotelHousekeepingClient(Settings(_env_file=None))
    day = rooms.current_hotel_date()
    result = client.build_overview(day, include_options=True, include_blocks=True, fresh=True)
    assert result["rooms"][0]["housekeeping_status_key"] == "dirty"
    assert stats["stay_board"] == 1 and not stats["stays"]
    scene["broken"] = True
    with window.overview_session(), pytest.raises(rooms.BetterHotelHousekeepingError):
        client.reservations_for_day(day, include_options=True)
    assert stats["stay_board"] == 2 and not stats["stays"]


@pytest.mark.parametrize("peer", ["batch"], indirect=True)
def test_status_change_uses_fresh_read_windows_and_single_write(peer, monkeypatch):
    scene, stats = peer
    client = rooms.BetterHotelHousekeepingClient(Settings(_env_file=None))
    started = []
    initialize = window.Window.initialize

    async def observe(self):
        started.append(self)
        await initialize(self)

    monkeypatch.setattr(window.Window, "initialize", observe)
    updated = client.update_room_status("101", "clean", expected_status_key="dirty")
    assert updated["room_status"]["id"] == "clean"
    assert stats["writes"] == 1 and stats["rooms"] == 4 and stats["statuses"] == 1
    assert len(started) == 2 and started[0] is not started[1]
    assert [w.pages for w in started] == [3, 2]
    assert window.active.get() is None
    with pytest.raises(rooms.HousekeepingRoomStatusConflict):
        client.update_room_status("101", "dirty", expected_status_key="dirty")
    assert stats["writes"] == 1
    scene["ignore"] = True
    with pytest.raises(rooms.BetterHotelHousekeepingError):
        client.update_room_status("101", "dirty", expected_status_key="clean")
    assert stats["writes"] == 2
    scene.update(ignore=False, lost=True)
    with pytest.raises(rooms.BetterHotelHousekeepingError):
        client.update_room_status("101", "dirty", expected_status_key="clean")
    assert stats["writes"] == 3 and scene["status"] == "dirty" and window.active.get() is None
    scene["broken"] = True
    with pytest.raises(rooms.BetterHotelHousekeepingError):
        client.update_room_status("101", "clean", expected_status_key="dirty")
    assert stats["writes"] == 3


@pytest.mark.parametrize("peer", ["batch"], indirect=True)
def test_standalone_confirmation_and_expired_display_use_one_board(peer, monkeypatch):
    scene, stats = peer
    client = rooms.BetterHotelHousekeepingClient(Settings(_env_file=None))
    day = rooms.current_hotel_date()
    assert client.reservations_for_day(day, include_options=True) == []
    assert stats["stay_board"] == 1 and stats["stays"] == 0
    monkeypatch.setattr(rooms, "_snapshot", None)
    actual = {"room_id": "101", "room_name": "101",
              "room_status": {"id": "clean", "name": rooms.STATUS_NAMES["clean"]}}
    row = client.verified_overview(actual, day, True, True)["rooms"][0]
    assert row["housekeeping_status_key"] == "clean"
    assert stats["stay_board"] == 2 and not stats["rooms"] and not stats["stays"]


def test_delayed_manual_followup_uses_its_own_stays_with_new_room_states(peer, monkeypatch):
    scene, counts = peer
    client = rooms.BetterHotelHousekeepingClient(Settings(_env_file=None))
    day = rooms.current_hotel_date()
    finish = Event()
    inputs = client._inputs

    def blocked(*args):
        assert finish.wait(5)
        return inputs(*args)

    monkeypatch.setattr(client, "_inputs", blocked)
    args = dict(include_blocks=True, include_options=True, fresh=True)
    try:
        preview = client.build_overview(day, progressive=True, **args)
        assert preview["pending_stays"] and len(preview["continuation"]) == 32
    finally:
        finish.set()
    deadline = time.monotonic() + 5
    while window.live_boards.pending and time.monotonic() < deadline:
        time.sleep(.01)
    assert not window.live_boards.pending
    scene["status"] = "clean"
    second = client.build_overview(day, continuation=preview["continuation"], **args)
    assert second["rooms"][0]["housekeeping_status_key"] == "clean"
    assert (counts["rooms"], counts["stays"], counts["blocks"]) == (4, 9, 1)
    client.build_overview(day, continuation=preview["continuation"], **args)
    assert (counts["rooms"], counts["stays"], counts["blocks"]) == (6, 18, 2)


@pytest.mark.parametrize("difference", ["ticket", "day", "version", "time"])
def test_continuation_rejects_another_snapshot_or_expiry(difference, monkeypatch):
    now = [30.]
    monkeypatch.setattr(window, "monotonic", lambda: now[0])
    cache = window.DayInputs()
    source = window.Window(None, None, 100, 1, ticket="abc")
    cache.read(source, 1, lambda: ("old",), fresh=True)
    future = window.Window(None, None, 100, 2 if difference == "version" else 1,
                           continuation="xyz" if difference == "ticket" else "abc")
    if difference == "time":
        now[0] += 5
    assert cache.read(future, 2 if difference == "day" else 1, lambda: ("new",), fresh=True)[1] == "new"
