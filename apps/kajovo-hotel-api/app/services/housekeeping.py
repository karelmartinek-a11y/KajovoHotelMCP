from __future__ import annotations

import gettext
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timezone
from threading import Lock
from time import monotonic
from typing import Any
from zoneinfo import ZoneInfo

import pycountry

from app.config import Settings
from app.security import hotel_library
from app.services import better_hotel_mcp, hotel_read_window
from app.services.better_hotel_notes import housekeep_note
from app.services.housekeeping_reservations import reservation_details

ROOM_NUMBERS = frozenset(
    {
        "101", "102", "103", "104", "105", "106", "107", "108", "109",
        "201", "202", "203", "204", "205", "206", "207", "208", "209", "210",
        "221", "222", "223", "224",
        "301", "302", "303", "304", "305", "306", "307", "308", "309", "310",
        "321", "322", "323", "324",
    }
)

STATUS_NAMES = {
    "clean": "Uklizeno pro nájezd",
    "dirty": "Neuklizeno",
    "stay_no_linen": "Pobyt-bez ložního prádla",
    "stay_with_linen": "Uklizeno - s ložním prádlem",
    "do_not_disturb": "Nerušenka",
    "technical_issue": "Technický problém",
    "windows_cleaned": "Okna umytá",
    "painted": "Vymalováno",
}

COUNTRY_TRANSLATION = gettext.translation("iso3166-1", pycountry.LOCALES_DIR, languages=["cs"], fallback=True)


def current_hotel_date() -> date:
    return datetime.now(ZoneInfo("Europe/Prague")).date()


def _stay_read(reservation: dict[str, Any], service_date: date | None = None) -> dict[str, Any]:
    main = reservation.get("main_guest")
    guest = main if isinstance(main, dict) else next(
        (item["guest"] for item in (reservation.get("guest_list") or [])
         if isinstance(item, dict) and isinstance(item.get("guest"), dict) and item["guest"].get("id") == main),
        {},
    )
    details = reservation_details(reservation, service_date or current_hotel_date())
    code = details['country_code']
    country = pycountry.countries.get(alpha_2=code) if code else None
    action = _reservation_action(reservation)
    return {
        "reservation_id": str(reservation["id"]),
        "guest_label": str(reservation.get("label") or guest.get("full_name") or "").strip() or None,
        "persons": max(0, int(reservation.get("persons") or 0)),
        "country_name": COUNTRY_TRANSLATION.gettext(country.name) if country else None,
        "country_code": country.alpha_2 if country else None,
        "housekeeping_note": housekeep_note(reservation),
        "arrival": reservation["arrival"], "departure": reservation["departure"],
        "checked_in": action.get("checkedin"), "checked_out": action.get("checkedout"),
        "amenities": [],
        "reservation_tags": [{"id": str(tag.get("id")), "name": str(tag.get("name") or "").strip() or None, "color": str(tag.get("color") or "").strip() or None} for tag in (reservation.get("reservation_tag") or []) if isinstance(tag, dict) and tag.get("id")],
        **details,
    }


class BetterHotelHousekeepingError(RuntimeError):
    pass


class HousekeepingRoomStatusConflict(BetterHotelHousekeepingError):
    pass


def _require_dict(value: Any, *, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise BetterHotelHousekeepingError(f"Better Hotel odpověď má neplatnou strukturu: {label} není objekt.")
    return value


def _require_list(value: Any, *, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise BetterHotelHousekeepingError(f"Better Hotel odpověď má neplatnou strukturu: {label} není pole.")
    return value


def _room_number(value: Any) -> str | None:
    match = re.match(r"^\s*(\d{3})(?:\.0)?(?:\s|$)", str(value or ""))
    if not match:
        return None
    number = match.group(1)
    return number if number in ROOM_NUMBERS else None


def _floor_for_room(room_number: str) -> str:
    if room_number.startswith("3"):
        return "3"
    if room_number.startswith("2"):
        return "2"
    if room_number.startswith("1"):
        return "1"
    return "0"


def _reservation_action(reservation: dict[str, Any]) -> dict[str, Any]:
    actions = reservation.get("reservation_action")
    if not isinstance(actions, list):
        return {}
    for action in actions:
        if isinstance(action, dict):
            return action
    return {}


def _reservation_room(reservation: dict[str, Any]) -> tuple[str, str] | None:
    room = reservation.get("room")
    if not isinstance(room, dict):
        return None
    room_id = str(room.get("id") or "").strip()
    room_number = _room_number(room.get("name"))
    if not room_id or not room_number:
        return None
    return room_id, room_number


def _is_option(reservation: dict[str, Any]) -> bool:
    status = reservation.get("reservation_status")
    return isinstance(status, dict) and str(status.get("name") or "").strip().casefold() == "opce"


def _checked_groups(board, day, filters, window):
    """Require the exact coverage and precedence of the legacy nine queries."""
    invalid = BetterHotelHousekeepingError("Neúplný přehled pobytů v Better Hotelu.")
    meta, pool = board.get("meta"), board.get("data")
    if (not isinstance(meta, dict) or meta.get("format") != "hotel-stay-board/1"
            or meta.get("day") != day.isoformat() or meta.get("has_more") is not False
            or meta.get("problems") or not isinstance(pool, list)
            or not isinstance(meta.get("groups"), list) or len(meta["groups"]) != len(filters)):
        raise invalid
    used = set()
    batches = []
    for (kind, state), group in zip(filters, meta["groups"]):
        if (not isinstance(group, dict) or (group.get("range_type"), group.get("state")) != (kind, state)
                or not isinstance(group.get("indices"), list)
                or group.get("strategy") not in ("single", "cursor", "room_types")):
            raise invalid
        items = []
        ids = set()
        for index in group["indices"]:
            if type(index) is not int or not 0 <= index < len(pool):
                raise invalid
            row = pool[index]
            if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                    or not row["id"] or row["id"] in ids):
                raise invalid
            used.add(index)
            ids.add(row["id"])
            items.append(row)
        if group["strategy"] != "single":
            window.strategies.append(group["strategy"])
        batches.append((state, items))
    if len(used) != len(pool):
        raise invalid
    return batches


def _status_fields(raw_room: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    status = raw_room.get("room_status") if isinstance(raw_room.get("room_status"), dict) else None
    status_name = str(status.get("name") or "").strip() if status else None
    status_key = next((key for key, name in STATUS_NAMES.items() if name == status_name), None)
    status_id = str((status or {}).get("id") or raw_room.get("room_status_id") or "").strip() or None
    status_color = str(status.get("color") or "").strip() or None if status else None
    is_clean = status_name in {STATUS_NAMES[key] for key in ("clean", "stay_no_linen", "stay_with_linen")}
    return {
        "housekeeping_status_id": status_id,
        "housekeeping_status": status_name,
        "housekeeping_status_key": status_key,
        "ready_for_arrival": status_name == STATUS_NAMES["clean"],
        "housekeeping_color": status_color,
    }, is_clean


# Only the latest single-hotel display projection, before DB enrichment.
# Never used for GET, concurrency checks or verification of a write.
@dataclass(frozen=True)
class _DisplaySnapshot:
    settings: Settings
    day: date
    today: date
    options: bool
    blocks: bool
    started: float
    rooms: list[dict[str, Any]]


# Only leaf reads use this pool. A worker never waits for another worker
# of the same pool. Concurrent web and MCP callers share the upstream limit.
_reads = ThreadPoolExecutor(max_workers=11, thread_name_prefix="hotel-read")
# The coordinator may wait for leaf pages, so it must have its own pool.
_occupancy = ThreadPoolExecutor(max_workers=2, thread_name_prefix="hotel-occupancy")
_snapshot_lock = Lock()
_snapshot: _DisplaySnapshot | None = None


def _submit(fn, *args, executor=_reads, **kwargs):
    # Only propagate the operation-scoped transport, never a user's identity.
    window = hotel_read_window.active.get()

    def run():
        marker = hotel_read_window.active.set(window)
        try:
            if window:
                window.remaining()
            return fn(*args, **kwargs)
        finally:
            hotel_read_window.active.reset(marker)

    return executor.submit(run)


def _wait(future):
    window = hotel_read_window.active.get()
    return future.result(timeout=window.remaining() if window else None)


class BetterHotelHousekeepingClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    def is_configured(self) -> bool:
        return better_hotel_mcp.configured()

    def _request_json(
        self,
        path: str,
        *,
        method: str = "GET",
        query: dict[str, str | list[str] | None] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            return better_hotel_mcp.request(path, query=query, method=method, body=body)
        except better_hotel_mcp.BridgeError as exc:
            raise BetterHotelHousekeepingError(str(exc)) from exc

    def _list_pages(self, path: str, query: dict[str, str | list[str] | None]) -> list[dict[str, Any]]:
        cursor: str | None = None
        seen_cursors: set[str] = set()
        result: list[dict[str, Any]] = []
        while True:
            payload = self._request_json(path, query={**query, "count": "25", "cursor": cursor})
            problems = _require_dict(payload.get("meta") or {}, label="meta").get("problems")
            if problems:
                raise BetterHotelHousekeepingError("Better Hotel API vrátilo problém při stránkování.")
            result.extend(_require_dict(item, label="data[]") for item in _require_list(payload.get("data"), label="data"))
            meta = _require_dict(payload.get("meta") or {}, label="meta")
            if not bool(meta.get("has_more")):
                return result
            next_cursor = meta.get("cursor")
            if not isinstance(next_cursor, str) or not next_cursor.strip() or next_cursor in seen_cursors:
                raise BetterHotelHousekeepingError("Better Hotel stránkování vrátilo neplatný nebo opakovaný cursor.")
            seen_cursors.add(next_cursor)
            cursor = next_cursor

    def list_current_rooms(self) -> list[dict[str, Any]]:
        return self._list_pages("/room-current-status", {"expand[]": ["room_status"]})

    def list_room_statuses(self) -> list[dict[str, Any]]:
        return self._list_pages("/room-status", {})

    def list_reservations(self, service_date: date, *, range_type: str, state: str) -> list[dict[str, Any]]:
        reservations = self._list_pages(
            "/reservation",
            {
                "filter[from]": service_date.isoformat(),
                "filter[to]": service_date.isoformat(),
                "filter[range_type]": range_type,
                "filter[mode]": "hotel",
                "filter[state]": state,
                "expand[]": ["room", "reservation_status", "reservation_action", "reservation_tag", "guest", "guest.address", "company", "company.address", "agency", "guest_list", "guest_list.guest", "guest_list.guest.address", "guest_list.guest_type", "reservation_note", "bill.bill_item"],
            },
        )
        deduplicated: dict[str, dict[str, Any]] = {}
        for reservation in reservations:
            reservation_id = str(reservation.get("id") or "").strip()
            if reservation_id:
                deduplicated[reservation_id] = reservation
        return list(deduplicated.values())

    def _read_batch(self, component, read):
        """Bound each verification separately. Never carry a session across a PATCH."""
        if not hotel_library.production() or hotel_read_window.active.get():
            return read()
        try:
            with hotel_read_window.overview_session(component=component):
                return read()
        except (better_hotel_mcp.BridgeError, TimeoutError) as error:
            raise BetterHotelHousekeepingError("Stav v Better Hotelu nelze ověřit.") from error

    def _status_inputs(self):
        before = _submit(self.list_current_rooms)
        try:
            statuses = self.list_room_statuses()
        finally:
            # Join both reads before their common SDK transport is released.
            current = _wait(before)
        return statuses, current

    def update_room_status(
        self,
        room_id: str,
        status_key: str,
        *,
        note: str | None = None,
        expected_status_key: str | None = None,
    ) -> dict[str, Any]:
        expected_name = STATUS_NAMES.get(status_key)
        if not expected_name:
            raise BetterHotelHousekeepingError("Neznámý cílový stav pokoje.")
        # No write is issued until both independent checks succeed.
        statuses, rooms_before_update = self._read_batch("housekeeping_before_change", self._status_inputs)
        matches = [item for item in statuses if str(item.get("name") or "").strip() == expected_name]
        if len(matches) != 1:
            raise BetterHotelHousekeepingError(f"Stav {expected_name!r} není v Better Hotel číselníku jednoznačný.")
        status_id = str(matches[0].get("id") or "").strip()
        if not status_id:
            raise BetterHotelHousekeepingError(f"Stav {expected_name!r} nemá platné ID.")
        expected_status_id = None
        if expected_status_key is not None:
            expected_name_before_update = STATUS_NAMES.get(expected_status_key)
            if not expected_name_before_update:
                raise BetterHotelHousekeepingError("Neznámý očekávaný stav pokoje.")
            expected_matches = [item for item in statuses if str(item.get("name") or "").strip() == expected_name_before_update]
            if len(expected_matches) != 1 or not str(expected_matches[0].get("id") or "").strip():
                raise BetterHotelHousekeepingError(f"Očekávaný stav {expected_name_before_update!r} není v Better Hotel číselníku jednoznačný.")
            expected_status_id = str(expected_matches[0]["id"]).strip()
        room_matches = [item for item in rooms_before_update if str(item.get("room_id") or "").strip() == room_id]
        if len(room_matches) != 1:
            raise BetterHotelHousekeepingError("Pokoj nelze před zápisem jednoznačně ověřit.")
        current_status = room_matches[0].get("room_status")
        current_status_id = str(room_matches[0].get("room_status_id") or "").strip()
        if isinstance(current_status, dict):
            current_status_id = str(current_status.get("id") or current_status_id).strip()
        if expected_status_id is not None and current_status_id != expected_status_id:
            raise HousekeepingRoomStatusConflict("Stav pokoje se mezitím změnil. Obnovte přehled a zkuste to znovu.")
        if current_status_id == status_id:
            return room_matches[0]
        entered_at = datetime.now(timezone.utc)
        try:
            payload = self._request_json(
                f"/room-current-status/{room_id}",
                method="PATCH",
                body={"room_status_id": status_id, "return_detail": True, **({"note": note} if note else {})},
            )
        finally:
            # Even a lost acknowledgement may have changed the remote status.
            hotel_read_window.live_boards.invalidate()
        meta = _require_dict(payload.get("meta") or {}, label="meta")
        if meta.get("action") not in {None, "updated"}:
            raise BetterHotelHousekeepingError("Better Hotel nepotvrdil aktualizaci pokoje.")
        rooms_after_update = self._read_batch("housekeeping_after_change", self.list_current_rooms)
        room_matches = [item for item in rooms_after_update if str(item.get("room_id") or "").strip() == room_id]
        if len(room_matches) != 1:
            raise BetterHotelHousekeepingError("Aktualizovaný pokoj nelze po zápisu jednoznačně ověřit.")
        current_status = room_matches[0].get("room_status")
        current_status_id = str(room_matches[0].get("room_status_id") or "").strip()
        if isinstance(current_status, dict):
            current_status_id = str(current_status.get("id") or current_status_id).strip()
        if current_status_id != status_id:
            raise BetterHotelHousekeepingError("Ověření změny stavu pokoje v Better Hotel selhalo.")
        return {**room_matches[0], "_verified_change_at": entered_at}

    def reservations_for_day(self, day: date, *, include_options: bool = False) -> list[dict[str, Any]]:
        if hotel_library.production() and not hotel_read_window.active.get():
            return self._read_batch("housekeeping_stays", lambda: self._day_records(day, include_options))
        return self._day_records(day, include_options)

    def _day_records(self, day: date, include_options: bool) -> list[dict[str, Any]]:
        records: dict[str, dict[str, Any]] = {}
        states = ["confirmed", "checked_out", "waiting"] if include_options else ["confirmed", "checked_out"]
        filters = [(kind, state) for kind in ("intersect", "departure", "arrival") for state in states]
        window = hotel_read_window.active.get()
        if include_options and window and window.stay_board:
            board = self._request_json("/stay-board", query={"day": day.isoformat()})
            batches = _checked_groups(board, day, filters, window)
        else:
            # Older SDK peers and reduced projections use the original filters.
            pending = [(state, _submit(self.list_reservations, day, range_type=kind, state=state))
                       for kind, state in filters]
            batches = [(state, _wait(batch)) for state, batch in pending]
        for state, batch in batches:
            for item in batch:
                if (not include_options and _is_option(item)) or (state == "waiting" and not _is_option(item)) or not item.get("id"):
                    continue
                if str(item.get("arrival", "")) <= day.isoformat() <= str(item.get("departure", "")):
                    records[str(item["id"])] = item
        return sorted(records.values(), key=lambda item: (str(item.get("arrival")), str(item["id"])))

    def _apply_tag_colors(self, reservations: list[dict[str, Any]], catalog_read=None) -> None:
        tags = [tag for row in reservations for tag in (row.get("reservation_tag") or [])
                if isinstance(tag, dict) and tag.get("id")]
        if not tags:
            return
        try:
            catalog = _wait(catalog_read) if catalog_read else self._list_pages("/res-tag", {})
        except (BetterHotelHousekeepingError, TimeoutError):
            # Keep the room overview usable if the optional catalogue is unavailable.
            return
        by_id = {str(entry["id"]): entry for entry in catalog if entry.get("id")}
        for tag in tags:
            entry = by_id.get(str(tag["id"]), {})
            tag["color"] = entry.get("bg_color") or entry.get("color") or tag.get("color")
            tag["name"] = entry.get("name") or tag.get("name")

    def blocks_for_day(self, day: date) -> list[dict[str, Any]]:
        records = self._list_pages('/reservation', {
            'filter[from]': day.isoformat(), 'filter[to]': day.isoformat(),
            'filter[range_type]': 'intersect', 'filter[mode]': 'block',
            'filter[state]': 'all', 'expand[]': ['room'],
        })
        blocks: dict[str, dict[str, Any]] = {}
        for item in records:
            try:
                start, end = date.fromisoformat(item['arrival']), date.fromisoformat(item['departure'])
                room = _reservation_room(item)
                if item.get('mode') != 3 or not item.get('id') or room is None or end < start:
                    raise ValueError('Invalid block')
            except (KeyError, TypeError, ValueError) as exc:
                raise BetterHotelHousekeepingError('Better Hotel vrátil neplatnou blokaci pokoje.') from exc
            if start <= day <= end:
                blocks[str(item['id'])] = {'block_id': str(item['id']), 'room_id': room[0],
                    'arrival': start.isoformat(), 'departure': end.isoformat(),
                    'coverage': 'full' if start < day < end or start == end else 'right' if start == day else 'left'}
        return list(blocks.values())

    def verified_overview(self, room: dict[str, Any], day: date, options: bool, blocks: bool) -> dict[str, Any]:
        today = current_hotel_date()
        with _snapshot_lock:
            snapshot = _snapshot
        if (snapshot and snapshot.settings is self.settings and snapshot.day == day
                and snapshot.today == today and snapshot.options == options and snapshot.blocks == blocks
                and monotonic() - snapshot.started < 60):
            matches = [r for r in snapshot.rooms if r["room_id"] == room.get("room_id")]
            if len(matches) == 1 and matches[0]["room_name"] == room.get("room_name"):
                updated = deepcopy(matches[0])
                fields, clean = _status_fields(room)
                updated.update(fields)
                if updated["occupancy_state"] == "departing":
                    updated["operational_state"] = "checkout_pending_clean" if clean else "checkout_pending"
                elif updated["occupancy_state"] == "free" and updated["checked_out"]:
                    updated["operational_state"] = "checkout_departed_clean" if clean else "checkout_departed_dirty"
                return {"date": day, "occupancy_date": today, "loaded_at": datetime.now(timezone.utc),
                        "housekeeping_status_is_current": True, "rooms": [updated]}
        return self._read_batch(
            "housekeeping_rebuild",
            lambda: self.build_overview(day, include_options=options, include_blocks=blocks, verified_room=room),
        )

    def _inputs(self, day, today, options, blocks):
        window = hotel_read_window.active.get()
        block_read = _submit(self.blocks_for_day, day) if blocks else None
        # The optional color lookup used to extend the critical path after the final cursor.
        catalog = _submit(self._list_pages, "/res-tag", {}) if window and blocks and options else None
        selected = self.reservations_for_day(day, include_options=True) if options else self.reservations_for_day(day)
        if day == today:
            current = [item for item in selected if not _is_option(item)]
        else:
            current = self.reservations_for_day(today)
        if catalog:
            self._apply_tag_colors(selected, catalog)
        else:
            self._apply_tag_colors(selected)
        return selected, current, _wait(block_read) if block_read else []

    @staticmethod
    def _statuses(rows):
        result = []
        for raw in rows:
            number = _room_number(raw.get("room_name"))
            identifier = str(raw.get("room_id") or "").strip()
            if number and identifier:
                result.append({"room_id": identifier, "room_number": number, "floor": _floor_for_room(number),
                               **_status_fields(raw)[0]})
        if not result or len({r["room_id"] for r in result}) != len(result):
            raise BetterHotelHousekeepingError("Stavy pokojů nelze jednoznačně ověřit.")
        return sorted(result, key=lambda row: int(row["room_number"]))

    def status_board(self):
        def read(window):
            return self.list_current_rooms()

        try:
            rows = hotel_read_window.live_boards.read(("status", id(self.settings)), read) if (
                hotel_library.production()) else read(None)
            return {"loaded_at": datetime.now(timezone.utc), "rooms": self._statuses(rows)}
        except (better_hotel_mcp.BridgeError, TimeoutError) as error:
            raise BetterHotelHousekeepingError("Stav pokojů nelze ověřit.") from error

    def build_overview(self, service_date: date, *, include_options: bool = False, include_blocks: bool = False,
                       verified_room: dict[str, Any] | None = None, fresh: bool = False,
                       progressive: bool = False, continuation: str | None = None) -> dict[str, Any]:
        global _snapshot
        started = monotonic()
        today = current_hotel_date()
        stamp = datetime.now(timezone.utc)

        def inputs():
            return self._inputs(service_date, today, include_options, include_blocks)

        if hotel_library.production() and verified_room is None:
            def load(window):
                def read_states():
                    rows = self.list_current_rooms()
                    if window.live is not None and window.source != "recent":
                        window.live.set_result(rows)
                    return rows

                room_read = _submit(read_states)
                if include_options and include_blocks:
                    if service_date == today:
                        batch = hotel_read_window.day_inputs.read(window, today, inputs, fresh=fresh)
                    else:
                        # Keep the two dates independent. Neither one extends the other's age.
                        live = _submit(hotel_read_window.day_inputs.read, window, today,
                                       lambda: self._inputs(today, today, True, True),
                                       fresh=fresh, executor=_occupancy)
                        try:
                            selected_stamp, selected, _, blocks = hotel_read_window.calendar_inputs.read(
                                window, (service_date, today),
                                lambda: self._inputs(service_date, service_date, True, True), fresh=fresh,
                            )
                        finally:
                            occupancy_stamp, _, current, _ = _wait(live)
                        batch = (min(selected_stamp, occupancy_stamp), selected, current, blocks)
                else:
                    batch = (stamp, *inputs())
                return (*batch, _wait(room_read))

            key = (id(self.settings), service_date, today, include_options, include_blocks, fresh)
            try:
                resume = continuation if fresh and not progressive and len(continuation or "") == 32 else None
                result = hotel_read_window.live_boards.read(key, load, progressive=progressive, continuation=resume)
                if isinstance(result, hotel_read_window.StatusPreview):
                    if current_hotel_date() != today:
                        raise BetterHotelHousekeepingError("Změnil se provozní den. Obnovte přehled.")
                    return {"date": service_date, "loaded_at": datetime.now(timezone.utc),
                            "pending_stays": True, "continuation": result.ticket if fresh else None,
                            "rooms": self._statuses(result.rows)}
                stamp, selected, current, blocks, current_rooms = result
                if service_date == today and include_options and include_blocks and not fresh:
                    age = (datetime.now(timezone.utc) - stamp).total_seconds()
                    if age >= RENEW_AFTER:
                        prepare_today()
                if current_hotel_date() != today:
                    raise BetterHotelHousekeepingError("Změnil se provozní den. Obnovte přehled.")
            except (better_hotel_mcp.BridgeError, TimeoutError) as error:
                raise BetterHotelHousekeepingError("Přehled pokojů nelze ověřit. Obnovte přehled.") from error
        else:
            room_read = _submit(self.list_current_rooms) if verified_room is None else None
            selected, current, blocks = inputs()
            current_rooms = room_read.result() if room_read else [verified_room]

        def group_by_room(items):
            grouped = defaultdict(list)
            for item in items:
                room = _reservation_room(item)
                if room is not None:
                    grouped[room[0]].append(item)
            return grouped

        by_day, by_now = group_by_room(selected), group_by_room(current)
        by_block = defaultdict(list)
        for block in blocks:
            by_block[block["room_id"]].append({k: v for k, v in block.items() if k != "room_id"})
        output_rooms: list[dict[str, Any]] = []
        for raw_room in current_rooms:
            room_id = str(raw_room.get("room_id") or "").strip()
            room_number = _room_number(raw_room.get("room_name"))
            if not room_id or not room_number:
                continue
            status_fields, is_clean = _status_fields(raw_room)

            displayed = by_day[room_id]
            live = by_now[room_id]
            departures = [item for item in displayed if item["departure"] == service_date.isoformat()]
            arrivals = [item for item in displayed if item["arrival"] == service_date.isoformat()]
            stays = [item for item in displayed if item["arrival"] < service_date.isoformat() < item["departure"]]
            live_departures = [item for item in live if item["departure"] == today.isoformat()]
            active = [item for item in live if _reservation_action(item).get("checkedin") and not _reservation_action(item).get("checkedout")]
            arrived = any(item["arrival"] == today.isoformat() for item in active)
            departing = any(not _reservation_action(item).get("checkedout") for item in live_departures)
            is_checked_out = any(_reservation_action(item).get("checkedout") for item in live_departures)
            if arrived:
                operational_state, occupancy_state = "arrived", "arrived"
            elif departing:
                operational_state = "checkout_pending_clean" if is_clean else "checkout_pending"
                occupancy_state = "departing"
            elif active:
                operational_state, occupancy_state = "occupied", "staying"
            elif is_checked_out:
                operational_state = "checkout_departed_clean" if is_clean else "checkout_departed_dirty"
                occupancy_state = "free"
            else:
                operational_state, occupancy_state = "free", "free"
            reservation = next(iter(departures or arrivals or stays), None)
            output_rooms.append(
                {
                    "room_id": room_id,
                    "room_number": room_number,
                    "room_name": str(raw_room.get("room_name") or room_number),
                    "floor": _floor_for_room(room_number),
                    **status_fields,
                    "operational_state": operational_state,
                    "occupancy_state": occupancy_state,
                    "departures": [_stay_read(item, service_date) for item in departures],
                    "arrivals": [_stay_read(item, service_date) for item in arrivals],
                    "stays": [_stay_read(item, service_date) for item in stays],
                    "blocks": by_block[room_id],
                    "arrival_today": bool(arrivals),
                    "departure_today": bool(departures),
                    "checked_out": is_checked_out,
                    "occupied": occupancy_state != "free",
                    "current_persons": sum(max(0, int(item.get("persons") or 0)) for item in (active or [item for item in live_departures if not _reservation_action(item).get("checkedout")])) if occupancy_state != "free" else 0,
                    "guest_label": str(reservation.get("label") or "").strip() or None if reservation else None,
                    "persons": int(reservation.get("persons") or 0) if reservation else 0,
                }
            )
        if verified_room is None:
            snapshot = _DisplaySnapshot(self.settings, service_date, today, include_options, include_blocks, started, deepcopy(output_rooms))
            with _snapshot_lock:
                if _snapshot is None or started >= _snapshot.started:
                    _snapshot = snapshot
        output_rooms.sort(key=lambda room: int(room["room_number"]))
        return {
            "date": service_date,
            "housekeeping_status_is_current": True,
            "occupancy_date": today,
            "loaded_at": stamp,
            "rooms": output_rooms,
        }


_prepare_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hotel-prepare")
_prepare_lock = Lock()
_prepared_at = None


RENEW_AFTER = 31


def prepare_today():
    """Refresh ahead on authorized activity. No timer, polling or reads for idle clients."""
    global _prepared_at
    if not hotel_library.production():
        return
    today = current_hotel_date()
    cache = hotel_read_window.day_inputs
    now = monotonic()
    with _prepare_lock, cache.lock:
        if (_prepared_at is not None and now - _prepared_at < RENEW_AFTER
                or cache.pending or cache.last and cache.last[0][1] == today and now - cache.last[1] < RENEW_AFTER):
            return
        _prepared_at = now

    def prepare():
        from app.config import get_settings
        try:
            client = BetterHotelHousekeepingClient(get_settings())
            with hotel_read_window.overview_session(component="housekeeping_prepare") as window:
                cache.read(window, today, lambda: client._inputs(today, today, True, True),
                           fresh=False, max_age=RENEW_AFTER)
        except Exception as error:
            hotel_read_window.log.warning("hotel.overview.prepare", extra={"context": {
                "code": better_hotel_mcp.failure_kind(error),
            }})

    _prepare_pool.submit(prepare)
