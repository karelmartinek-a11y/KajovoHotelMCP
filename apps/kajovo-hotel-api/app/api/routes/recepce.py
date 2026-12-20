"""Read-only shift views. Only the signed CML section can establish request.state."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.routes.breakfast import list_breakfast_orders
from app.api.routes.housekeeping import get_housekeeping_rooms
from app.api.routes.lost_found import list_lost_found_items
from app.api.schemas import HousekeepingRoomsOverview, LostFoundItemType, LostFoundStatus
from app.db.session import get_db
from app.security.cml_assertion import central_administrator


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
    return view.model_dump(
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


@router.get("/breakfast")
def breakfast(db: Session = Depends(get_db)):
    orders = list_breakfast_orders(today() + timedelta(days=1), None, db)
    return [
        {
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
        }
        for row in orders
    ]


@router.get("/finds")
def finds(request: Request, db: Session = Depends(get_db)):
    items = list_lost_found_items(request, LostFoundItemType.FOUND, LostFoundStatus.NEW, None, db)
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
    ]
