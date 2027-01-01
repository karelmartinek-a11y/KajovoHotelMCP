from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.schemas import (
    HousekeepingPreview,
    HousekeepingRoomRead,
    HousekeepingRoomsOverview,
    HousekeepingRoomStatusUpdate,
    ReservationAmenityKind,
    ReservationAmenityRead,
    ReservationAmenityUpdate,
    ReservationRequirementConfirm,
)
from app.config import get_settings
from app.db.models import ReceptionRoomChange
from app.db.session import get_db
from app.security.rbac import module_access_dependency
from app.security.web_access import module_manager
from app.services.housekeeping import (
    BetterHotelHousekeepingClient,
    BetterHotelHousekeepingError,
    HousekeepingRoomStatusConflict,
)
from app.services.housekeeping_reservations import reservation_details
from app.services.reservation_amenities import change_amenity, enrich_overview

router = APIRouter(
    prefix="/api/v1/housekeeping",
    tags=["housekeeping"],
    dependencies=[Depends(module_access_dependency("housekeeping"))],
)


def _client() -> BetterHotelHousekeepingClient:
    return BetterHotelHousekeepingClient(get_settings())


@router.get("/rooms", response_model=HousekeepingRoomsOverview | HousekeepingPreview)
def get_housekeeping_rooms(
    service_date: date = Query(alias="date"),
    include_options: bool = False,
    include_blocks: bool = False,
    db: Session = Depends(get_db),
    fresh: bool = False,
    progressive: bool = False,
    continuation: str | None = None,
) -> dict:
    """With progressive, pending_stays signals live statuses only. Repeat without progressive for details."""
    try:
        client = _client()
        if progressive and include_options and include_blocks:
            overview = client.build_overview(service_date, include_options=True, include_blocks=True,
                                             fresh=fresh, progressive=True)
            if overview.get("pending_stays"):
                return overview
        elif include_blocks and include_options and fresh and continuation:
            # This identifier only selects an earlier stay read. A new room status
            # read, database enrichment and all ordinary access checks still run.
            overview = client.build_overview(service_date, include_options=True, include_blocks=True,
                                             fresh=True, continuation=continuation)
        elif include_blocks:
            overview = client.build_overview(service_date, include_options=include_options, include_blocks=True, fresh=fresh)
        else:
            overview = client.build_overview(service_date, include_options=True) if include_options else client.build_overview(service_date)
        return enrich_overview(db, overview)
    except BetterHotelHousekeepingError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.patch("/rooms/{room_id}", response_model=HousekeepingRoomRead)
def update_housekeeping_room_status(
    room_id: str,
    payload: HousekeepingRoomStatusUpdate,
    service_date: date = Query(alias="date"),
    include_options: bool = False,
    include_blocks: bool = False,
    db: Session = Depends(get_db),
) -> dict:
    client = _client()
    try:
        if db.bind and db.bind.dialect.name == "postgresql":
            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:resource, 0))"),
                {"resource": f"housekeeping:room:{room_id}"},
            )
        verified = client.update_room_status(
            room_id,
            payload.status.value,
            note=payload.note,
            expected_status_key=payload.expected_status.value if payload.expected_status else None,
        )
        changed_at = verified.pop("_verified_change_at", None)
        if changed_at is not None:
            db.merge(ReceptionRoomChange(room_id=room_id, status_key=payload.status.value, entered_at=changed_at))
            db.commit()
        overview = client.verified_overview(verified, service_date, include_options, include_blocks)
        overview = enrich_overview(db, overview)
    except HousekeepingRoomStatusConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except BetterHotelHousekeepingError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    updated = next((item for item in overview["rooms"] if item["room_id"] == room_id), None)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Aktualizovaný pokoj nebyl nalezen v přehledu.")
    return updated


def _verify_reservation(reservation_id: str, room_id: str, service_date: date) -> None:
    try:
        reservations = _client().reservations_for_day(service_date)
    except BetterHotelHousekeepingError as exc:
        raise HTTPException(502, str(exc)) from exc
    if not any(str(item.get("id")) == reservation_id and isinstance(item.get("room"), dict)
               and str(item["room"].get("id")) == room_id for item in reservations):
        raise HTTPException(409, "Pobyt již není přiřazen k tomuto pokoji a dni. Obnovte přehled.")


@router.post("/reservations/{reservation_id}/requirements/{kind}/confirm", response_model=ReservationAmenityRead)
def confirm_reservation_requirement(reservation_id: str, kind: ReservationAmenityKind,
                                    payload: ReservationRequirementConfirm, request: Request,
                                    room_id: str, service_date: date = Query(alias="date"),
                                    db: Session = Depends(get_db)) -> dict:
    try:
        reservations = _client().reservations_for_day(service_date, include_options=True)
    except BetterHotelHousekeepingError as exc:
        raise HTTPException(502, str(exc)) from exc
    reservation = next((item for item in reservations if str(item.get("id")) == reservation_id
                        and isinstance(item.get("room"), dict) and str(item["room"].get("id")) == room_id), None)
    if reservation is None:
        raise HTTPException(409, "Pobyt již není přiřazen k tomuto pokoji a dni. Obnovte přehled.")
    details = reservation_details(reservation, service_date)
    quantity = details["dog_count"] if kind == ReservationAmenityKind.DOG else None if details["cot_required"] is None else int(details["cot_required"])
    if quantity is None:
        raise HTTPException(502, "Požadavek z účtu rezervace se nepodařilo ověřit.")
    if quantity < 1 or quantity != payload.quantity:
        raise HTTPException(409, "Požadavek v účtu rezervace se změnil. Obnovte přehled.")
    return change_amenity(db, request, reservation_id, kind.value, operation="confirm", version=payload.version)


@router.post("/reservations/{reservation_id}/amenities/{kind}", response_model=ReservationAmenityRead)
def add_reservation_amenity(reservation_id: str, kind: ReservationAmenityKind, request: Request,
                            room_id: str, service_date: date = Query(alias="date"),
                            version: int = Query(default=0, ge=0), db: Session = Depends(get_db)) -> dict:
    if not module_manager(request, "housekeeping") and request.state.actor_role not in {"admin", "recepce"}:
        raise HTTPException(403, "Ikony může přidávat jen recepce nebo administrátor.")
    _verify_reservation(reservation_id, room_id, service_date)
    return change_amenity(db, request, reservation_id, kind.value, operation="add", version=version)


@router.patch("/reservations/{reservation_id}/amenities/{kind}", response_model=ReservationAmenityRead)
def update_reservation_amenity(reservation_id: str, kind: ReservationAmenityKind, payload: ReservationAmenityUpdate,
                               request: Request, room_id: str, service_date: date = Query(alias="date"),
                               db: Session = Depends(get_db)) -> dict:
    _verify_reservation(reservation_id, room_id, service_date)
    return change_amenity(db, request, reservation_id, kind.value, operation="color", version=payload.version, state=payload.state.value)


@router.delete("/reservations/{reservation_id}/amenities/{kind}", response_model=ReservationAmenityRead)
def remove_reservation_amenity(reservation_id: str, kind: ReservationAmenityKind, request: Request,
                               room_id: str, service_date: date = Query(alias="date"),
                               version: int = Query(ge=1), db: Session = Depends(get_db)) -> dict:
    if not module_manager(request, "housekeeping") and request.state.actor_role not in {"admin", "recepce"}:
        raise HTTPException(403, "Ikony může odebírat jen recepce nebo administrátor.")
    _verify_reservation(reservation_id, room_id, service_date)
    return change_amenity(db, request, reservation_id, kind.value, operation="remove", version=version)
