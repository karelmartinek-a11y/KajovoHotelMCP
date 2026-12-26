"""Aggregate only the cards visible to this connection, as in web_ui/summary.js."""

from collections.abc import Callable
from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routes import breakfast
from app.db.models import InventoryItem, Issue, LostFoundItem
from app.db.warehouse import Warehouse
from app.security.hotel_oauth import (
    BREAKFAST_READ,
    ISSUES_READ,
    LOST_FOUND_READ,
    WAREHOUSE_READ_SCOPES,
)
from app.services.hotel_mcp_inventory import warehouse_session
from app.services.hotel_mcp_reads import PRAGUE

CARD_SCOPES = frozenset({BREAKFAST_READ, ISSUES_READ, LOST_FOUND_READ, *WAREHOUSE_READ_SCOPES})


class StockSummary(BaseModel):
    items: int
    totals_by_unit: dict[str, int]


class Overview(BaseModel):
    day: date
    breakfast_today: int | None = None
    breakfast_tomorrow: int | None = None
    open_issues: int | None = None
    new_lost_found: int | None = None
    warehouses: dict[str, StockSummary] = Field(default_factory=dict)
    unavailable: list[str] = Field(default_factory=list)


def _stock(db: Session, warehouse: Warehouse) -> StockSummary:
    with warehouse_session(db, warehouse) as stock:
        rows = stock.execute(
            select(
                InventoryItem.unit,
                func.count(),
                func.sum(InventoryItem.current_stock),
                func.min(InventoryItem.current_stock),
            ).group_by(InventoryItem.unit)
        ).all()
        if any(minimum < 0 for _, _, _, minimum in rows):
            raise ValueError("invalid_stock")
        return StockSummary(
            items=sum(row[1] for row in rows),
            totals_by_unit={unit: int(total) for unit, _, total, _ in rows},
        )


def collect(sessions: Callable[[], Session], permissions: frozenset[str]) -> Overview:
    result = Overview(day=datetime.now(PRAGUE).date())

    # One failed card must not zero out another module or poison its transaction.
    def card(name, load):
        try:
            with sessions() as db:
                return load(db)
        except (SQLAlchemyError, ValueError, OSError):
            result.unavailable.append(name)
            return None

    if BREAKFAST_READ in permissions:

        def guests(db, day):
            return breakfast.get_daily_summary(day, db).total_guests

        result.breakfast_today = card("breakfast_today", lambda db: guests(db, result.day))
        result.breakfast_tomorrow = card(
            "breakfast_tomorrow", lambda db: guests(db, result.day + timedelta(days=1))
        )
    if ISSUES_READ in permissions:
        result.open_issues = card(
            "open_issues",
            lambda db: db.scalar(
                select(func.count())
                .select_from(Issue)
                .where(Issue.status.in_(("new", "in_progress")))
            ),
        )
    if LOST_FOUND_READ in permissions:
        result.new_lost_found = card(
            "new_lost_found",
            lambda db: db.scalar(
                select(func.count()).select_from(LostFoundItem).where(LostFoundItem.status == "new")
            ),
        )
    for warehouse in Warehouse:
        if f"inventory_{warehouse}:read" in permissions:
            summary = card(warehouse.value, lambda db: _stock(db, warehouse))
            if summary is not None:
                result.warehouses[warehouse.value] = summary
    return result
