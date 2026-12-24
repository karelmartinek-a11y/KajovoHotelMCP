import json
import logging

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db.models import Base, BreakfastImportRunLog
from app.services import better_hotel_mcp
from app.services.breakfast import scheduler


@pytest.mark.parametrize("writable", [True, False])
@pytest.mark.parametrize("available", [True, False])
def test_scheduler_records_empty_page_or_provider_failure(monkeypatch, tmp_path, caplog, available, writable):
    # Alembic can disable already registered loggers in the full test process.
    logger = logging.Logger(scheduler.log.name)
    logger.addHandler(caplog.handler)
    monkeypatch.setattr(scheduler, "log", logger)
    output = tmp_path / "runtime"
    if not writable:
        output.write_text("unchanged")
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
        assert result.error == (None if available else "fixture unavailable")
        if writable:
            saved = json.loads((output / "breakfast-scheduler-latest.json").read_text())
            assert saved["attempt"] == 2
            assert saved["ok"] is available
            assert saved["error"] == (None if available else "fixture unavailable")
        else:
            assert output.read_text() == "unchanged"
            assert caplog.messages.count("Breakfast scheduler artifact unavailable") == 1
        with sessions() as db:
            row = db.scalars(select(BreakfastImportRunLog)).one()
            assert row.trigger == "scheduler_api"
            assert row.ok is available
    finally:
        engine.dispose()


def test_app_runs_and_cancels_both_breakfast_workers(monkeypatch, tmp_path):
    import asyncio
    from contextlib import nullcontext
    from types import SimpleNamespace

    from app import main
    from app.services.breakfast import whatsapp

    settings = Settings(
        breakfast_scheduler_enabled=True,
        breakfast_runtime_artifact_dir=str(tmp_path / "runtime"),
        breakfast_whatsapp_config_path=str(tmp_path / "whatsapp.json"),
        lost_found_whatsapp_enabled=False,
    )
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(scheduler, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "SessionLocal", nullcontext)
    for name in ("initialize_database", "initialize_warehouses", "ensure_admin_profile"):
        monkeypatch.setattr(main, name, lambda *_args, **_kwargs: None)

    async def verify():
        loop = asyncio.get_running_loop()
        synced, notified = asyncio.Event(), asyncio.Event()

        def run(*, attempt):
            assert attempt == 1
            loop.call_soon_threadsafe(synced.set)
            return SimpleNamespace(ok=True)

        async def notify():
            notified.set()

        monkeypatch.setattr(scheduler, "run_breakfast_scheduler_iteration", run)
        monkeypatch.setattr(whatsapp, "notification_iteration", notify)
        app = main.create_app()
        async with app.router.lifespan_context(app):
            await asyncio.wait_for(asyncio.gather(synced.wait(), notified.wait()), timeout=5)
        assert app.state.breakfast_scheduler_task.cancelled()
        assert app.state.breakfast_whatsapp_task.cancelled()

    asyncio.run(verify())
