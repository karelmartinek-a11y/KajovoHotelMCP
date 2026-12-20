import json
from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Base, BreakfastOrder
from app.services.breakfast.people import Selection, people, set_diet
from app.services.pdf.breakfast import build_breakfast_schedule_pdf


def test_individual_diets():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        day = date(2026, 12, 21)

        def breakfast(when, stay="stay"):
            details = {stay: dict(diners=[dict(id=str(n), name=f"Host {n}") for n in range(4)])}
            row = BreakfastOrder(
                service_date=when,
                source_key=f"{when}|{stay}",
                room_number="101",
                guest_name="Host",
                guest_count=4,
                reservation_details_json=json.dumps(details),
                diet_no_milk=True,
            )
            db.add(row)
            db.commit()
            return row

        old = breakfast(day - timedelta(days=1))
        tomorrow = breakfast(day)
        p = Selection(
            reservation_id="stay",
            guest_id="1",
            revision=0,
            operation_id=uuid4(),
            lactose=True,
            gluten=True,
            pork=False,
        )
        for _ in range(2):
            assert set_diet(db, tomorrow.id, p, "a", day)["revision"] == 1
        with pytest.raises(HTTPException):
            set_diet(db, tomorrow.id, p.model_copy(update={"operation_id": uuid4()}), "a", day)
        later = breakfast(day + timedelta(days=1))
        assert not any(row["gluten"] for row in people(db, old))
        for order in [tomorrow, later]:
            order.diners = people(db, order)
            assert [r["lactose"] for r in order.diners] == [False, True, False, False]
            assert order.diners[1]["gluten"]
        assert build_breakfast_schedule_pdf([later], service_date=later.service_date).startswith(
            b"%PDF"
        )
        off = p.model_copy(
            update=dict(operation_id=uuid4(), revision=1, lactose=False, gluten=False)
        )
        set_diet(db, later.id, off, "b", later.service_date)
        assert not people(db, later)[1]["gluten"] and people(db, tomorrow)[1]["gluten"]
        assert not people(db, breakfast(day, "other"))[1]["lactose"]
        assert tomorrow.diet_no_milk
        tomorrow.reservation_details_json = None
        assert not people(db, tomorrow)
