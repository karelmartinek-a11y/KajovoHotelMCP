import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db.models import Base, BreakfastImportRunLog
from app.services import better_hotel_mcp
from app.services.breakfast import scheduler


@pytest.mark.parametrize("available", [True, False])
def test_scheduler_records_empty_page_or_provider_failure(monkeypatch, tmp_path, available):
    output = tmp_path / "runtime"
    settings = Settings(breakfast_runtime_artifact_dir=str(output))
    engine = create_engine(f"sqlite:///{tmp_path / 'scheduler.db'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(scheduler, "SessionLocal", sessions)
    monkeypatch.setattr(scheduler, "get_settings", lambda: settings)
    calls = []

    def request(path, *, query):
        calls.append(path)
        if not available:
            raise better_hotel_mcp.BridgeError("fixture unavailable")
        return {"data": [], "meta": {"has_more": False}}

    monkeypatch.setattr(better_hotel_mcp, "request", request)
    try:
        result = scheduler.run_breakfast_scheduler_iteration(attempt=2)
        assert calls == ["/reservation"]
        assert result.ok is available
        assert not result.imported
        saved = json.loads((output / "breakfast-scheduler-latest.json").read_text())
        assert saved["attempt"] == 2
        assert saved["ok"] is available
        assert saved["error"] == (None if available else "fixture unavailable")
        with sessions() as db:
            row = db.scalars(select(BreakfastImportRunLog)).one()
            assert row.trigger == "scheduler_api"
            assert row.ok is available
    finally:
        engine.dispose()
