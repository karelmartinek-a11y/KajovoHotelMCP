from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pycountry
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import (
    BreakfastImportProcessedAttachment,
    BreakfastImportRunLog,
    BreakfastOrder,
    BreakfastStatus,
)
from app.security import hotel_library
from app.services import better_hotel_mcp, hotel_read_window
from app.services.better_hotel_notes import housekeep_note
from app.services.breakfast.diets import ensure_diets, project_flags
from app.time_utils import utc_now

log = logging.getLogger("kajovo.breakfast.sync")

PRAGUE_TZ = ZoneInfo("Europe/Prague")
DEFAULT_BREAKFAST_FOOD_CODES = frozenset({1, 2, 3})


class BetterHotelSyncError(RuntimeError):
    pass


@dataclass(frozen=True)
class BetterHotelBreakfastAggregate:
    service_date: date
    source_key: str
    room_number: str
    guest_count: int
    guest_name: str | None
    reservations: dict[str, dict] = field(default_factory=dict)
    guest_names: str | None = None
    country_code: str | None = None
    housekeeping_note: str | None = None


@dataclass(frozen=True)
class BetterHotelSyncResult:
    ok: bool
    trigger: str
    range_start: date
    range_end: date
    processed_days: int
    imported_days: int
    imported_rows: int
    replaced_future_count: int
    reservations_count: int
    errors: list[str]
    source_imported_at: datetime


def prague_today() -> date:
    return utc_now().astimezone(PRAGUE_TZ).date()


def default_sync_range(*, today: date | None = None, settings: Settings | None = None) -> tuple[date, date]:
    current_day = today or prague_today()
    active_settings = settings or get_settings()
    forward_days = max(0, int(active_settings.better_hotel_breakfast_window_days_forward))
    return current_day, current_day + timedelta(days=forward_days)


def parse_breakfast_food_codes(raw: str) -> set[int]:
    codes: set[int] = set()
    for item in re.split(r"[,\s;]+", raw or ""):
        normalized = item.strip()
        if not normalized:
            continue
        try:
            codes.add(int(normalized))
        except ValueError as exc:
            raise BetterHotelSyncError(f"Neplatná konfigurace breakfast food codes: {normalized}") from exc
    effective_codes = codes | set(DEFAULT_BREAKFAST_FOOD_CODES)
    if not effective_codes:
        raise BetterHotelSyncError("Chybí konfigurace Better Hotel breakfast food codes.")
    return effective_codes


def _require_dict(value: Any, *, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise BetterHotelSyncError(f"Better Hotel odpověď má neplatnou strukturu: {label} není objekt.")
    return value


def _require_list(value: Any, *, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise BetterHotelSyncError(f"Better Hotel odpověď má neplatnou strukturu: {label} není pole.")
    return value


def _parse_iso_date(value: Any, *, label: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise BetterHotelSyncError(f"Better Hotel odpověď má neplatné datum: {label}.")
    try:
        return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise BetterHotelSyncError(f"Better Hotel odpověď má neplatné datum: {label}={value!r}.") from exc


def _extract_room_number(raw_room: str, *, reservation_id: str) -> str:
    normalized = re.sub(r"\s+", " ", (raw_room or "").strip())
    if not normalized:
        raise BetterHotelSyncError(f"Rezervace {reservation_id} nemá vyplněný pokoj.")
    match = re.search(r"\d{1,4}", normalized)
    if match:
        return match.group(0)
    return normalized[:32]


def _extract_guest_name(item: dict[str, Any]) -> str:
    guest = item.get("guest")
    if isinstance(guest, dict):
        first_name = str(guest.get("first_name") or "").strip()
        last_name = str(guest.get("last_name") or "").strip()
        full_name = " ".join(part for part in (first_name, last_name) if part).strip()
        if full_name:
            return full_name
        label = str(guest.get("label") or "").strip()
        if label:
            return label
    label = str(item.get("label") or "").strip()
    return label


def _country_code(reservation: dict[str, Any]) -> str | None:
    main = reservation.get("main_guest")
    guest = main if isinstance(main, dict) else next(
        (item["guest"] for item in (reservation.get("guest_list") or [])
         if isinstance(item, dict) and isinstance(item.get("guest"), dict) and str(item["guest"].get("id")) == str(main)),
        None,
    )
    address = guest.get("address") if isinstance(guest, dict) else None
    code = str(address.get("country") or "").upper() if isinstance(address, dict) else ""
    country = pycountry.countries.get(**({"alpha_3": code} if len(code) == 3 else {"alpha_2": code})) if len(code) in {2, 3} else None
    return country.alpha_2 if country else None


def _breakfast_guest_age_group(guest_item: dict[str, Any], service_date: date) -> str:
    guest = guest_item.get("guest")
    raw_birth_date = guest.get("birth_date") if isinstance(guest, dict) else None
    try:
        birth_date = date.fromisoformat(str(raw_birth_date))
    except (TypeError, ValueError):
        return "unknown"
    age = service_date.year - birth_date.year - ((service_date.month, service_date.day) < (birth_date.month, birth_date.day))
    if age < 0:
        return "unknown"
    if age <= 2:
        return "children_0_2"
    if age <= 17:
        return "children_3_17"
    return "adults"


# Date-prefixed keys belong to Better Hotel. Local additions cannot be
# reconciled to a reservation by room number, or deleted by the next import.
MANUAL_PREFIX = "manual:"


def build_breakfast_source_key(*, service_date: date, reservation_ids: set[str]) -> str:
    normalized_ids = sorted({reservation_id.strip() for reservation_id in reservation_ids if reservation_id.strip()})
    if not normalized_ids:
        raise BetterHotelSyncError("Chybí stabilní identita rezervace pro synchronizaci snídaně.")
    return f"{service_date.isoformat()}|{'|'.join(normalized_ids)}"


class BetterHotelBreakfastClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.breakfast_food_codes = parse_breakfast_food_codes(settings.better_hotel_breakfast_food_codes)

    def is_configured(self) -> bool:
        return better_hotel_mcp.configured()

    def _request_json(self, path: str, query: dict[str, str | list[str] | None]) -> dict[str, Any]:
        try:
            return better_hotel_mcp.request(path, query=query)
        except better_hotel_mcp.BridgeError as exc:
            raise BetterHotelSyncError(str(exc)) from exc

    def list_breakfast_reservations(
        self,
        *,
        service_start: date,
        service_end: date,
    ) -> list[dict[str, Any]]:
        query_from = service_start - timedelta(days=1)
        cursor: str | None = None
        reservations: list[dict[str, Any]] = []
        seen: set[str] = set()

        while True:
            payload = self._request_json(
                "/reservation",
                {
                    "count": "25",
                    "cursor": cursor,
                    "filter[state]": "all",
                    "filter[from]": query_from.isoformat(),
                    "filter[to]": service_end.isoformat(),
                    "filter[range_type]": "intersect",
                    "expand[]": ["guest_list", "guest_list.guest", "guest_list.guest.address", "room", "reservation_note"],
                },
            )
            data = _require_list(payload.get("data"), label="data")
            meta = _require_dict(payload.get("meta") or {}, label="meta")

            if meta.get("problems"):
                raise BetterHotelSyncError("Zdroj snídaní vrátil neúplná data.")
            for item in data:
                reservations.append(_require_dict(item, label="reservation"))

            has_more = bool(meta.get("has_more"))
            next_cursor = meta.get("cursor")
            if not has_more:
                return reservations
            if not isinstance(next_cursor, str) or not next_cursor.strip():
                raise BetterHotelSyncError("Better Hotel stránkování vrátilo has_more bez cursoru.")
            if next_cursor in seen:
                raise BetterHotelSyncError("Zdroj snídaní opakuje kurzor stránky.")
            seen.add(next_cursor)
            cursor = next_cursor

    def build_aggregates(
        self,
        *,
        service_start: date,
        service_end: date,
    ) -> tuple[list[BetterHotelBreakfastAggregate], int, str]:
        if hotel_library.production():
            try:
                with hotel_read_window.overview_session(component="breakfast", budget=95):
                    reservations = self.list_breakfast_reservations(service_start=service_start, service_end=service_end)
            except (better_hotel_mcp.BridgeError, TimeoutError) as error:
                raise BetterHotelSyncError("Zdroj snídaní nebyl ověřen. Import se neprovedl.") from error
        else:
            reservations = self.list_breakfast_reservations(service_start=service_start, service_end=service_end)
        grouped: dict[tuple[date, str], dict[str, Any]] = {}

        for reservation in reservations:
            reservation_id = str(reservation.get("id") or reservation.get("uuid") or "").strip() or "unknown"
            if reservation_id == "unknown" or "|" in reservation_id or len(reservation_id) > 128:
                raise BetterHotelSyncError("Rezervace nemá platnou stabilní identitu.")
            arrival = _parse_iso_date(reservation.get("arrival"), label=f"reservation[{reservation_id}].arrival")
            departure = _parse_iso_date(
                reservation.get("departure"),
                label=f"reservation[{reservation_id}].departure",
            )
            if departure <= arrival:
                raise BetterHotelSyncError(
                    f"Rezervace {reservation_id} má neplatné období {arrival.isoformat()}-{departure.isoformat()}."
                )

            room_payload = _require_dict(reservation.get("room") or {}, label=f"reservation[{reservation_id}].room")
            room_number = _extract_room_number(str(room_payload.get("name") or ""), reservation_id=reservation_id)

            guest_list = _require_list(
                reservation.get("guest_list") or [],
                label=f"reservation[{reservation_id}].guest_list",
            )
            breakfast_guest_names: list[str] = []
            all_guest_names = [name for item in guest_list if isinstance(item, dict) if (name := _extract_guest_name(item))]
            country_code = _country_code(reservation)
            breakfast_guest_items: list[dict[str, Any]] = []
            for guest_item_raw in guest_list:
                guest_item = _require_dict(guest_item_raw, label=f"reservation[{reservation_id}].guest_list[]")
                try:
                    food_code = int(guest_item.get("food"))
                except (TypeError, ValueError) as exc:
                    raise BetterHotelSyncError(
                        f"Rezervace {reservation_id} má neplatný food kód v guest_list."
                    ) from exc
                if food_code not in self.breakfast_food_codes:
                    continue
                breakfast_guest_items.append(guest_item)
                guest_name = _extract_guest_name(guest_item)
                if guest_name:
                    breakfast_guest_names.append(guest_name)

            breakfast_guest_count = len(breakfast_guest_items)
            if breakfast_guest_count <= 0:
                continue

            company = reservation.get("company")
            company_name = str(company).strip()[:255] or None if isinstance(company, str) else None

            current_day = max(service_start, arrival + timedelta(days=1))
            last_day = min(service_end, departure)
            while current_day <= last_day:
                key = (current_day, room_number)
                current = grouped.setdefault(
                    key,
                    {"count": 0, "names": [], "all_names": [], "country_codes": [], "housekeeping_notes": [], "reservation_ids": set(), "reservations": {}},
                )
                current["count"] += breakfast_guest_count
                current["names"].extend(breakfast_guest_names)
                current["all_names"].extend(all_guest_names)
                if country_code:
                    current["country_codes"].append(country_code)
                if note := housekeep_note(reservation):
                    current["housekeeping_notes"].append(note)
                current["reservation_ids"].add(reservation_id)
                age_counts = {"adults": 0, "children_0_2": 0, "children_3_17": 0, "unknown": 0}
                for guest_item in breakfast_guest_items:
                    age_counts[_breakfast_guest_age_group(guest_item, current_day)] += 1
                current["reservations"][reservation_id] = {
                    "arrival": arrival, "departure": departure,
                    "guest_name": "; ".join(dict.fromkeys(breakfast_guest_names))[:255] or None,
                    "company_name": company_name,
                    "diners": [
                        {"id": str((g.get("guest") or {}).get("id") or "")
                         if isinstance(g.get("guest"), dict) else "",
                         "name": _extract_guest_name(g)}
                        for g in breakfast_guest_items
                    ],
                    "breakfast_adults": age_counts["adults"],
                    "breakfast_children_0_2": age_counts["children_0_2"],
                    "breakfast_children_3_17": age_counts["children_3_17"],
                    "breakfast_age_unknown": age_counts["unknown"],
                }
                current_day += timedelta(days=1)

        aggregates = [
            BetterHotelBreakfastAggregate(
                service_date=service_date,
                source_key=build_breakfast_source_key(
                    service_date=service_date,
                    reservation_ids=set(payload["reservation_ids"]),
                ),
                room_number=room_number,
                guest_count=int(payload["count"]),
                guest_name="; ".join(dict.fromkeys(str(name).strip() for name in payload["names"] if str(name).strip())) or None,
                guest_names="; ".join(dict.fromkeys(str(name).strip() for name in payload["all_names"] if str(name).strip())) or None,
                country_code=next(iter(dict.fromkeys(payload["country_codes"])), None),
                housekeeping_note="\n".join(dict.fromkeys(payload["housekeeping_notes"])) or None,
                reservations=payload["reservations"],
            )
            for (service_date, room_number), payload in grouped.items()
        ]
        aggregates.sort(key=lambda item: (item.service_date.isoformat(), item.room_number))
        source_hash = hashlib.sha256(
            json.dumps(
                [
                    {
                        "service_date": item.service_date.isoformat(),
                        "source_key": item.source_key,
                        "room_number": item.room_number,
                        "guest_count": item.guest_count,
                        "guest_name": item.guest_name,
                        "guest_names": item.guest_names,
                        "country_code": item.country_code,
                        "housekeeping_note": item.housekeeping_note,
                        "reservations": item.reservations,
                    }
                    for item in aggregates
                ],
                ensure_ascii=False,
                sort_keys=True,
                default=lambda value: value.isoformat() if isinstance(value, date) else str(value),
            ).encode("utf-8")
        ).hexdigest()
        return aggregates, len(reservations), source_hash


def sync_breakfast_range(
    db: Session,
    *,
    settings: Settings,
    range_start: date,
    range_end: date,
    trigger: str,
    note: str | None = None,
    progress: Callable[[str, str], None] | None = None,
) -> BetterHotelSyncResult:
    if range_end < range_start:
        raise BetterHotelSyncError("Rozsah synchronizace snídaní je neplatný.")

    started_at = utc_now()
    source_imported_at = utc_now()
    client = BetterHotelBreakfastClient(settings)
    errors: list[str] = []

    def report(step: str, message: str) -> None:
        if progress is not None:
            progress(step, message)

    report("api", "Načítám rezervace z Better Hotel API.")
    try:
        aggregates, reservations_count, source_hash = client.build_aggregates(
            service_start=range_start,
            service_end=range_end,
        )
    except Exception as exc:
        errors.append(str(exc))
        _persist_run_log(
            db,
            started_at=started_at,
            finished_at=utc_now(),
            ok=False,
            trigger=trigger,
            details={
                "range_start": range_start.isoformat(),
                "range_end": range_end.isoformat(),
                "processed_days": (range_end - range_start).days + 1,
                "imported_days": 0,
                "imported_rows": 0,
                "replaced_future_count": 0,
                "reservations_count": 0,
                "errors": errors,
            },
        )
        raise

    report("transform", "Mapuji rezervace na denní snídaňové položky.")
    rows_by_day: dict[date, list[BetterHotelBreakfastAggregate]] = defaultdict(list)
    for item in aggregates:
        rows_by_day[item.service_date].append(item)

    today_local = prague_today()
    replaced_future_count = 0
    imported_days = 0
    imported_rows = 0
    processed_days = (range_end - range_start).days + 1

    try:
        ensure_diets(db, {
            reservation_id: {
                key: value[key]
                for key in ("arrival", "departure", "guest_name")
                if key in value
            }
            for aggregate in aggregates
            for reservation_id, value in aggregate.reservations.items()
        })
        for day_offset in range(processed_days):
            target_day = range_start + timedelta(days=day_offset)
            existing_rows = db.scalars(
                select(BreakfastOrder).where(
                    BreakfastOrder.service_date == target_day,
                    BreakfastOrder.source_key.is_(None) | ~BreakfastOrder.source_key.startswith(MANUAL_PREFIX),
                ).order_by(BreakfastOrder.id).with_for_update().execution_options(populate_existing=True)
            ).all()
            # A room number cannot identify a stay or prove that a historic order was imported.
            # Roll back the range intact if an operator needs to reconcile the origin first.
            if any(not (row.source_key or "").strip() for row in existing_rows):
                raise BetterHotelSyncError(f"Neověřený původ objednávek pro {target_day.isoformat()}.")
            if target_day > today_local and existing_rows:
                replaced_future_count += 1

            day_rows = rows_by_day.get(target_day, [])
            if day_rows:
                imported_days += 1
            existing_by_key = {row.source_key: row for row in existing_rows if row.source_key}
            retained_ids: set[int] = set()
            for row in day_rows:
                existing = existing_by_key.get(row.source_key)
                if existing is None:
                    existing = BreakfastOrder(
                        service_date=row.service_date,
                        source_key=row.source_key,
                        status=BreakfastStatus.PENDING.value,
                        note=row.housekeeping_note,
                    )
                    db.add(existing)
                existing.room_number = row.room_number
                existing.note = row.housekeeping_note
                existing.guest_name = (row.guest_name or f"Pokoj {row.room_number}")[:255]
                existing.guest_names = row.guest_names
                existing.country_code = row.country_code
                existing.guest_count = max(1, int(row.guest_count))
                existing.reservation_details_json = json.dumps(
                    row.reservations,
                    ensure_ascii=False,
                    default=lambda value: value.isoformat() if isinstance(value, date) else str(value),
                )
                if existing.id is not None:
                    retained_ids.add(existing.id)
                imported_rows += 1
            for existing in existing_rows:
                if existing.id not in retained_ids:
                    db.delete(existing)
            db.flush()
            project_flags(db, list(db.scalars(select(BreakfastOrder).where(BreakfastOrder.service_date == target_day))))
            stamp_key = f"better-hotel:current:{target_day.isoformat()}"
            stamp = db.scalar(select(BreakfastImportProcessedAttachment).where(BreakfastImportProcessedAttachment.message_uid == stamp_key))
            if stamp is None:
                stamp = BreakfastImportProcessedAttachment(message_uid=stamp_key, parsed_day=target_day)
                db.add(stamp)
            stamp.attachment_hash = source_hash
            stamp.imported_at = source_imported_at

        finished_at = utc_now()
        details = {
            "range_start": range_start.isoformat(),
            "range_end": range_end.isoformat(),
            "processed_days": processed_days,
            "imported_days": imported_days,
            "imported_rows": imported_rows,
            "replaced_future_count": replaced_future_count,
            "reservations_count": reservations_count,
            "errors": errors,
        }
        db.add(
            BreakfastImportRunLog(
                started_at=started_at,
                finished_at=finished_at,
                ok=True,
                trigger=trigger,
                details_json=json.dumps(details, ensure_ascii=False),
            )
        )
        db.commit()
    except Exception as error:
        db.rollback()
        details = {
            "range_start": range_start.isoformat(),
            "range_end": range_end.isoformat(),
            "processed_days": processed_days,
            "imported_days": 0,
            "imported_rows": 0,
            "replaced_future_count": 0,
            "reservations_count": reservations_count,
            "errors": [str(error) if isinstance(error, BetterHotelSyncError) else "Transakce synchronizace byla vrácena zpět."],
        }
        _persist_run_log(
            db,
            started_at=started_at,
            finished_at=utc_now(),
            ok=False,
            trigger=trigger,
            details=details,
        )
        raise

    report(
        "done",
        (
            f"Synchronizace dokončena pro {range_start.isoformat()} až {range_end.isoformat()}: "
            f"{imported_rows} položek, {imported_days} dnů."
        ),
    )
    return BetterHotelSyncResult(
        ok=True,
        trigger=trigger,
        range_start=range_start,
        range_end=range_end,
        processed_days=processed_days,
        imported_days=imported_days,
        imported_rows=imported_rows,
        replaced_future_count=replaced_future_count,
        reservations_count=reservations_count,
        errors=errors,
        source_imported_at=source_imported_at,
    )


def _persist_run_log(
    db: Session,
    *,
    started_at: datetime,
    finished_at: datetime,
    ok: bool,
    trigger: str,
    details: dict[str, Any],
) -> None:
    db.add(
        BreakfastImportRunLog(
            started_at=started_at,
            finished_at=finished_at,
            ok=ok,
            trigger=trigger,
            details_json=json.dumps(details, ensure_ascii=False),
        )
    )
    db.commit()
