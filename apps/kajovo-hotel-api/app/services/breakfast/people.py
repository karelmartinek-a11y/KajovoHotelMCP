"""Only stable guest IDs within the specific stay can carry dietary requirements."""

import json
from collections import Counter
from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.models import AuditTrail, BreakfastOrder, GuestBreakfastDiet
from app.services.breakfast.diets import reservation_ids

KINDS = ("lactose", "gluten", "pork")


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: UUID
    reservation_id: str = Field(min_length=1, max_length=128)
    guest_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0)
    lactose: StrictBool
    gluten: StrictBool
    pork: StrictBool


def people(db, order):
    if order.status == "cancelled" or order.guest_count <= 0:
        return []
    try:
        details = json.loads(order.reservation_details_json or "{}")
    except (ValueError, TypeError):
        return []
    if not isinstance(details, dict):
        return []
    rows = []
    for stay in reservation_ids(order.source_key, order.service_date):
        info = details.get(stay)
        if not isinstance(info, dict) or not isinstance(info.get("diners"), list):
            continue
        guests = info["diners"]
        if not all(isinstance(g, dict) and isinstance(g.get("id"), str) for g in guests):
            continue
        counts = Counter(g["id"] for g in guests)
        latest = {}
        for ev in db.scalars(
            select(GuestBreakfastDiet)
            .where(
                GuestBreakfastDiet.reservation_id == stay,
                GuestBreakfastDiet.effective <= order.service_date,
            )
            .order_by(GuestBreakfastDiet.revision)
        ):
            latest[ev.guest_id] = ev
        for g in guests:
            key = g["id"].strip()
            valid = key == g["id"] and 0 < len(key) <= 128 and counts[key] == 1
            ev = latest.get(key) if valid else None
            rows.append(
                dict(
                    reservation_id=stay,
                    guest_id=key if valid else None,
                    name=g.get("name") or "Neurčený host",
                    revision=ev.revision if ev else 0,
                    **{kind: bool(ev and getattr(ev, kind)) for kind in KINDS},
                )
            )
    return rows if len(rows) == order.guest_count else []


def set_diet(db, order_id, p, actor, day):
    oid = str(p.operation_id)
    values = {k: getattr(p, k) for k in KINDS}

    resource = f"breakfast/{order_id}/diet"

    def receipt(ev):
        if ev.effective != day:
            raise HTTPException(409, "Změna patří jinému dni.")
        if (ev.actor, ev.reservation_id, ev.guest_id, ev.revision) != (
            actor,
            p.reservation_id,
            p.guest_id,
            p.revision + 1,
        ) or any(getattr(ev, k) != v for k, v in values.items()):
            raise HTTPException(409, "Změna má jiný obsah.")
        targets = db.scalars(
            select(AuditTrail.resource).filter_by(
                module="breakfast", action="guest_diet", request_id=oid
            )
        ).all()
        if targets:
            matches_order = targets == [resource]
        else:
            # Older receipts predate the atomic order binding. Require one
            # unambiguous order for this guest and stay on the original day.
            orders = db.scalars(select(BreakfastOrder).filter_by(service_date=day))
            matches_order = [
                order.id
                for order in orders
                for guest in people(db, order)
                if guest["reservation_id"] == ev.reservation_id and guest["guest_id"] == ev.guest_id
            ] == [order_id]
        if not matches_order:
            raise HTTPException(409, "Účtenka nepotvrzuje tuto objednávku.")
        return dict(operation_id=oid, effective=ev.effective, revision=ev.revision, **values)

    old = db.scalar(select(GuestBreakfastDiet).filter_by(operation_id=oid))
    if old:
        return receipt(old)
    order = db.get(BreakfastOrder, order_id, with_for_update=True, populate_existing=True)
    if not order or order.service_date != day or order.status not in ("pending", "preparing"):
        raise HTTPException(409, "Obnovte zítřejší snídaně.")
    matches = [
        r
        for r in people(db, order)
        if r["reservation_id"] == p.reservation_id and r["guest_id"] == p.guest_id
    ]
    if len(matches) != 1 or matches[0]["revision"] != p.revision:
        raise HTTPException(409, "Osoba nebo nastavení diety se změnilo.")
    db.add(
        GuestBreakfastDiet(
            reservation_id=p.reservation_id,
            guest_id=p.guest_id,
            revision=p.revision + 1,
            operation_id=oid,
            effective=day,
            actor=actor,
            recorded_at=datetime.now(timezone.utc),
            **values,
        )
    )
    # Store only the order binding here, never the guest or diet details.
    db.add(
        AuditTrail(
            request_id=oid,
            actor=actor,
            actor_id=actor,
            actor_role="",  # Only the subject, not a local role, is supplied by both channels.
            module="breakfast",
            action="guest_diet",
            resource=resource,
            status_code=200,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
    saved = db.scalar(select(GuestBreakfastDiet).filter_by(operation_id=oid))
    if not saved:
        raise HTTPException(409, "Obnovte nastavení diety.")
    return receipt(saved)
