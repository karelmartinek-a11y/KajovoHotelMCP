import asyncio

import pytest

from app.security import hotel_authority, hotel_library
from app.services import better_hotel_mcp, egg_orders, lost_found_whatsapp
from app.services.breakfast import lighting, whatsapp_client


def test_revocation_never_falls_back_to_provider_files(monkeypatch):
    seen = []

    def revoked(name):
        seen.append(name)
        raise hotel_library.LibraryUnavailable()

    monkeypatch.setattr(hotel_library, "production", lambda: True)
    monkeypatch.setattr(hotel_library, "resolve", revoked)
    for load in (better_hotel_mcp._token, egg_orders.mail_config, lighting.load_config,
                 lost_found_whatsapp._token, whatsapp_client.load_config):
        with pytest.raises((hotel_library.LibraryUnavailable, whatsapp_client.NotificationUnavailable)):
            load()
    assert seen == ["betterhotel", "eggs", "lighting", "finds", "breakfast"]


def test_no_reception_binding_or_cml_proof_denies(monkeypatch):
    async def decision(actor, subject, **kwargs):
        return {"allowed": True, "epoch": 1, "scopes": ["reception:record"]}

    monkeypatch.setattr(hotel_authority, "decision", decision)
    for proof in (None, "short", "fixture" * 10):
        assert not asyncio.run(hotel_authority.receipt_access("KRMAR78", proof, "id", "diet", True))


def test_sync_limited_to_smtp():
    with pytest.raises(hotel_library.LibraryUnavailable):
        hotel_library.resolve("lighting", (1, {}))


def test_smtp_cml_versioned_readback_without_local_write(monkeypatch):
    from app.api.routes import settings
    from app.api.schemas import SmtpSettingsUpsert

    current = {"from_email": "a@example.org", "username": "a@example.org", "password": "synthetic",
               "host": "smtp.example.org", "port": 587, "use_tls": True, "use_ssl": False}
    attempts = []

    def store(name, change=None):
        assert name == "smtp"
        if change:
            attempts.append(change[0])
            current.update(change[1])
            raise hotel_library.LibraryUnavailable()
        return 2 + len(attempts), current.copy()

    monkeypatch.setattr(hotel_library, "production", lambda: True)
    monkeypatch.setattr(hotel_library, "resolve", store)
    monkeypatch.setattr(settings, "_stored_smtp_fields", lambda db, history_only: {})
    result = settings.put_smtp_settings(SmtpSettingsUpsert(**dict(current, password="synthetic-new")), None)
    assert attempts == [2] and current["password"] == "synthetic-new"
    assert result.host == current["host"] and "synthetic-new" not in repr(result)
