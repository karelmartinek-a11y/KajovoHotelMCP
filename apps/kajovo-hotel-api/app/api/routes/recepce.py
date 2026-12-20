"""Hotel views and reception operations under the signed CML section."""

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routes.breakfast import list_breakfast_orders
from app.api.routes.housekeeping import get_housekeeping_rooms
from app.api.routes.lost_found import list_lost_found_items
from app.api.schemas import HousekeepingRoomsOverview, LostFoundItemType, LostFoundStatus
from app.db.models import (
    LostFoundItem,
    PortalUser,
    PortalUserRole,
    ReceptionContact,
    ReceptionRoomChange,
)
from app.db.session import get_db
from app.security.cml_assertion import central_administrator
from app.security.rbac import parse_role
from app.services.breakfast.people import Selection, people, set_diet


def require_reception(request: Request):
    claims = getattr(request.state, "cml_web_claims", None)
    session = getattr(request.state, "_kajovo_auth_session", {})
    if not claims:
        raise HTTPException(403, "Přihlaste se přes KájovoCML.")
    if claims.get("sub") == "KRMAR78" or central_administrator(claims):
        return
    if "recepce:read" not in session.get("cml_permissions", []):
        raise HTTPException(403, "Nemáte přístup do KájovoRecepce.")


router = APIRouter(prefix="/api/v1/recepce", dependencies=[Depends(require_reception)])


def today():
    return datetime.now(ZoneInfo("Europe/Prague")).date()


@router.get("/rooms")
def rooms(db: Session = Depends(get_db)):
    day = today()
    view = HousekeepingRoomsOverview.model_validate(get_housekeeping_rooms(day, db=db))
    if view.date != day or not view.housekeeping_status_is_current:
        raise HTTPException(503, "Stavy pokojů nejsou aktuální.")
    fields = {"reservation_id", "guest_label", "checked_in", "checked_out"}
    result = view.model_dump(
        include={
            "date": True,
            "rooms": {
                "__all__": {
                    "room_number": True,
                    "housekeeping_status": True,
                    "housekeeping_status_key": True,
                    **{k: {"__all__": fields} for k in ("stays", "arrivals", "departures")},
                }
            },
        }
    )

    changes = {r.room_id: r for r in db.scalars(select(ReceptionRoomChange))}
    for row, room in zip(result["rooms"], view.rooms, strict=True):
        change = changes.get(room.room_id)
        if change and change.status_key == room.housekeeping_status_key:
            dt = change.entered_at
            row["status_entered_at"] = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        for group in ("stays", "arrivals", "departures"):
            row[group] = [
                guest for guest in row[group] if guest["checked_in"] and not guest["checked_out"]
            ]
    return result


@router.get("/breakfast")
def breakfast(db: Session = Depends(get_db)):
    orders = list_breakfast_orders(today() + timedelta(days=1), None, db)
    return [
        {
            **{
                k: getattr(row, k)
                for k in (
                    "id",
                    "service_date",
                    "room_number",
                    "guest_name",
                    "guest_count",
                    "diet_no_milk",
                    "diet_no_pork",
                    "diet_no_gluten",
                )
            },
            "diners": people(db, row),
        }
        for row in orders
        if row.status != "cancelled"
    ]


@router.get("/finds")
def finds(request: Request, db: Session = Depends(get_db)):
    items = list_lost_found_items(request, LostFoundItemType.FOUND, LostFoundStatus.NEW, None, db)
    return uncontacted(db, items)


def uncontacted(db: Session, items: list[LostFoundItem]):
    if not items:
        return []
    resolved = set(
        db.scalars(
            select(ReceptionContact.item_id).where(
                ReceptionContact.item_id.in_([item.id for item in items])
            )
        )
    )
    return [
        {
            k: getattr(row, k)
            for k in (
                "id",
                "room_number",
                "location",
                "category",
                "description",
                "event_at",
                "status",
            )
        }
        for row in items
        if row.id not in resolved
    ]


@router.get("/overview")
def overview(request: Request, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    start = today()
    values = {}
    errors = {}
    for key, read in (
        ("breakfast", lambda: breakfast(db)),
        ("finds", lambda: finds(request, db)),
        ("rooms", lambda: rooms(db)),
    ):
        try:
            values[key] = read()
        except (HTTPException, SQLAlchemyError, ValueError, OSError) as exc:
            if isinstance(exc, HTTPException) and exc.status_code < 500:
                raise
            db.rollback()
            values[key] = None
            errors[key] = (
                "BetterHotel"
                if key == "rooms" and isinstance(exc, HTTPException)
                else "KájovoHotel"
            )
    now = datetime.now(ZoneInfo("Europe/Prague"))
    if now.date() != start:
        raise HTTPException(409, "Začal nový den. Obnovte přehled.")
    return {"date": start, "generated_at": now, "data": values, "errors": errors}


class Contact(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    operation_id: UUID
    outcome: str = Field(min_length=1, max_length=1000)


@router.post("/finds/{item_id}/contact")
def record_contact(item_id: int, payload: Contact, request: Request, db: Session = Depends(get_db)):
    return save_contact(item_id, payload, request.state.cml_web_claims["sub"], db)


def save_contact(item_id: int, payload: Contact, subject: str, db: Session):
    item = db.get(LostFoundItem, item_id, with_for_update=True)
    if not item or item.item_type != "found":
        raise HTTPException(404, "Nález neexistuje.")
    attempt = db.get(ReceptionContact, item_id)
    if not attempt:
        if item.status != "new":
            raise HTTPException(409, "Stav nálezu se změnil.")
        attempt = ReceptionContact(
            item_id=item_id,
            operation_id=str(payload.operation_id),
            subject=subject,
            outcome=payload.outcome,
            contacted_at=datetime.now(timezone.utc),
        )
        db.add(attempt)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
        attempt = db.get(ReceptionContact, item_id, populate_existing=True)
    if not attempt or (attempt.operation_id, attempt.subject, attempt.outcome) != (
        str(payload.operation_id),
        subject,
        payload.outcome,
    ):
        raise HTTPException(409, "Výsledek již byl zaznamenán nebo se změnilo zadání.")
    return {
        "id": item_id,
        "operation_id": attempt.operation_id,
        "recorded_at": attempt.contacted_at,
    }


class RoomService(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reservation_id: str = Field(min_length=1, max_length=128)
    room: str = Field(min_length=1, max_length=32)
    service: Literal["linen", "clean", "laundry", "kettle", "dog", "cot"]


@router.post("/service")
def service_context(payload: RoomService, db: Session = Depends(get_db)):
    """Revalidate the selected stay. CML owns delivery and identity links."""
    current = rooms(db)
    matches = {
        s["reservation_id"]
        for room in current["rooms"]
        if room["room_number"] == payload.room
        for group in ("stays", "arrivals", "departures")
        for s in room[group]
        if s["checked_in"] and not s["checked_out"]
    }
    if payload.reservation_id not in matches or current["date"] != today():
        raise HTTPException(409, "Pobyt není aktuální. Obnovte seznam pokojů.")
    roles = db.execute(
        select(PortalUserRole.user_id, PortalUserRole.role)
        .join(PortalUser)
        .where(PortalUser.is_active.is_(True))
    )
    recipients = sorted({str(uid) for uid, role in roles if parse_role(role) == "pokojská"})
    return {"selection": payload.model_dump(), "recipients": recipients, "day": current["date"]}


@router.post("/breakfast/{order_id}/diet")
def guest_diet(order_id: int, payload: Selection, request: Request, db: Session = Depends(get_db)):
    return set_diet(
        db, order_id, payload, request.state.cml_web_claims["sub"], today() + timedelta(days=1)
    )
