import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from app.api.schemas import (
    BreakfastImportLogEntry,
    BreakfastSyncRuntimeStatusRead,
    BreakfastSyncSettingsRead,
    SmtpOperationalStatusRead,
    SmtpSettingsRead,
    SmtpSettingsUpsert,
    SmtpTestEmailRequest,
    SmtpTestEmailResponse,
)
from app.config import get_settings
from app.security import hotel_library
from app.db.models import BreakfastImportRunLog, PortalSmtpSettings
from app.db.session import get_db
from app.security.rbac import module_access_dependency, require_actor_type
from app.services.breakfast.sync import (
    parse_breakfast_food_codes,
)
from app.services.mail import (
    MailMessage,
    SmtpDeliveryError,
    SmtpNotConfiguredError,
    SmtpSettingsPayload,
    StoredSmtpConfig,
    build_email_service,
    encrypt_secret,
    decrypt_secret,
    to_read_model,
    to_stored_config,
    validate_smtp_security_mode,
)

router = APIRouter(
    prefix="/api/v1/admin/settings",
    tags=["settings"],
    dependencies=[Depends(require_actor_type("admin")), Depends(module_access_dependency("settings"))],
)

logger = logging.getLogger("kajovo.api.smtp")


def _validate_smtp_payload(payload: SmtpSettingsUpsert) -> None:
    try:
        validate_smtp_security_mode(port=payload.port, use_tls=payload.use_tls, use_ssl=payload.use_ssl)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


def _stored_from_record(record: PortalSmtpSettings) -> StoredSmtpConfig:
    return StoredSmtpConfig(
        from_email=(record.from_email or "").strip().lower(),
        host=record.host,
        port=record.port,
        username=record.username,
        use_tls=record.use_tls,
        use_ssl=record.use_ssl,
        password_encrypted=record.password_encrypted,
    )


def _delivery_mode(*, smtp_enabled: bool, configured: bool) -> str:
    if not configured:
        return "unconfigured"
    if not smtp_enabled:
        return "disabled"
    return "smtp"


def _default_smtp_settings_read() -> SmtpSettingsRead:
    return SmtpSettingsRead(
        from_email="",
        host="",
        port=587,
        username="",
        use_tls=True,
        use_ssl=False,
        password_masked="",
    )


def _smtp_table_columns(db: Session) -> set[str]:
    bind = db.get_bind()
    inspector = inspect(bind)
    try:
        return {str(column["name"]) for column in inspector.get_columns("portal_smtp_settings")}
    except Exception:
        logger.exception("smtp.settings.inspect_failed")
        return set()


def _safe_load_smtp_row(db: Session) -> dict[str, object] | None:
    if not hotel_library.production():
        return _stored_smtp_fields(db)
    try:
        version, config = hotel_library.resolve("smtp")
        row = _stored_smtp_fields(db, history_only=True) or {}
        row.update({name: config[name] for name in ("from_email", "host", "port", "username", "use_tls", "use_ssl")})
        row["password_encrypted"] = encrypt_secret(config["password"], get_settings().smtp_encryption_key)
        row["library_version"] = version
        return row
    except (ValueError, KeyError, TypeError):
        raise HTTPException(503, "Nastavení SMTP v KájovoCML není dostupné.") from None


def _stored_smtp_fields(db: Session, *, history_only=False) -> dict[str, object] | None:
    columns = _smtp_table_columns(db)

    if not columns:
        return None

    wanted_columns = [
        "id",
        "from_email",
        "host",
        "port",
        "username",
        "password_encrypted",
        "use_tls",
        "use_ssl",
        "last_tested_at",
        "last_test_connected",
        "last_test_send_attempted",
        "last_test_success",
        "last_test_recipient",
        "last_test_error",
    ]
    selected_columns = [column for column in wanted_columns if column in columns
                        and (not history_only or column.startswith("last_test"))]
    if not selected_columns:
        return None

    where_clause = "WHERE id = :id" if "id" in columns else "LIMIT 1"
    query = text(f"SELECT {', '.join(selected_columns)} FROM portal_smtp_settings {where_clause}")
    params = {"id": 1} if "id" in columns else {}
    row = db.execute(query, params).mappings().first()
    return dict(row) if row is not None else None


def _upsert_smtp_row(db: Session, stored: StoredSmtpConfig) -> None:
    columns = _smtp_table_columns(db)
    if not columns:
        raise RuntimeError("SMTP settings table is unavailable")

    values = {
        "id": 1,
        "from_email": stored.from_email,
        "host": stored.host,
        "port": stored.port,
        "username": stored.username,
        "password_encrypted": stored.password_encrypted,
        "use_tls": stored.use_tls,
        "use_ssl": stored.use_ssl,
    }
    writable_columns = [column for column in values if column in columns]
    if "id" not in writable_columns:
        raise RuntimeError("SMTP settings table is missing id column")

    existing_row = db.execute(
        text("SELECT 1 FROM portal_smtp_settings WHERE id = :id"),
        {"id": 1},
    ).first()
    if existing_row is None:
        insert_columns = ", ".join(writable_columns)
        insert_placeholders = ", ".join(f":{column}" for column in writable_columns)
        db.execute(
            text(f"INSERT INTO portal_smtp_settings ({insert_columns}) VALUES ({insert_placeholders})"),
            {column: values[column] for column in writable_columns},
        )
    else:
        update_columns = [column for column in writable_columns if column != "id"]
        assignments = ", ".join(f"{column} = :{column}" for column in update_columns)
        db.execute(
            text(f"UPDATE portal_smtp_settings SET {assignments} WHERE id = :id"),
            {column: values[column] for column in writable_columns},
        )
    db.commit()


def _safe_load_smtp_record(db: Session) -> PortalSmtpSettings | None:
    try:
        return db.get(PortalSmtpSettings, 1)
    except Exception:
        logger.exception("smtp.settings.orm_load_failed")
        db.rollback()
        return None


def _persist_smtp_test_result(
    db: Session,
    record: PortalSmtpSettings,
    *,
    recipient: str,
    connected: bool | None,
    send_attempted: bool | None,
    success: bool,
    error: str | None,
) -> None:
    record.last_tested_at = datetime.now(timezone.utc)
    record.last_test_connected = connected
    record.last_test_send_attempted = send_attempted
    record.last_test_success = success
    record.last_test_recipient = recipient
    record.last_test_error = error
    db.add(record)
    db.commit()


def _compat_smtp_settings_read(record: PortalSmtpSettings | None) -> SmtpSettingsRead:
    if record is None:
        return _default_smtp_settings_read()

    try:
        port = int(record.port) if record.port is not None else 587
    except (TypeError, ValueError):
        port = 587

    return SmtpSettingsRead(
        from_email=(getattr(record, "from_email", "") or "").strip().lower(),
        host=(record.host or "").strip(),
        port=port,
        username=(record.username or "").strip(),
        use_tls=True if record.use_tls is None else bool(record.use_tls),
        use_ssl=False if record.use_ssl is None else bool(record.use_ssl),
        password_masked="",
    )


@router.get("/smtp", response_model=SmtpSettingsRead)
def get_smtp_settings(db: Session = Depends(get_db)) -> SmtpSettingsRead:
    settings = get_settings()
    row = _safe_load_smtp_row(db)
    if row is None:
        return _default_smtp_settings_read()
    try:
        stored = StoredSmtpConfig(
            from_email=str(row.get("from_email") or "").strip().lower(),
            host=str(row.get("host") or ""),
            port=int(row.get("port") or 587),
            username=str(row.get("username") or ""),
            use_tls=bool(True if row.get("use_tls") is None else row.get("use_tls")),
            use_ssl=bool(False if row.get("use_ssl") is None else row.get("use_ssl")),
            password_encrypted=str(row.get("password_encrypted") or ""),
        )
        read_model = to_read_model(stored, settings.smtp_encryption_key)
        return SmtpSettingsRead(**read_model.__dict__)
    except Exception:
        # Keep the form editable even if the stored secret or legacy row is malformed.
        return _compat_smtp_settings_read(SimpleNamespace(**row))


@router.get("/smtp/status", response_model=SmtpOperationalStatusRead)
def get_smtp_status(db: Session = Depends(get_db)) -> SmtpOperationalStatusRead:
    settings = get_settings()
    row = _safe_load_smtp_row(db)
    configured = row is not None
    last_tested_at = row.get("last_tested_at") if isinstance(row, dict) else None
    if not isinstance(last_tested_at, datetime):
        last_tested_at = None
    return SmtpOperationalStatusRead(
        configured=configured,
        smtp_enabled=settings.smtp_enabled,
        delivery_mode=_delivery_mode(smtp_enabled=settings.smtp_enabled, configured=configured),
        can_send_real_email=bool(configured and settings.smtp_enabled),
        last_test_connected=bool(row["last_test_connected"]) if isinstance(row, dict) and row.get("last_test_connected") is not None else None,
        last_test_send_attempted=bool(row["last_test_send_attempted"]) if isinstance(row, dict) and row.get("last_test_send_attempted") is not None else None,
        last_tested_at=last_tested_at,
        last_test_success=bool(row["last_test_success"]) if isinstance(row, dict) and row.get("last_test_success") is not None else None,
        last_test_recipient=str(row["last_test_recipient"]) if isinstance(row, dict) and row.get("last_test_recipient") is not None else None,
        last_test_error=str(row["last_test_error"]) if isinstance(row, dict) and row.get("last_test_error") is not None else None,
    )


@router.put("/smtp", response_model=SmtpSettingsRead)
def put_smtp_settings(
    payload: SmtpSettingsUpsert,
    db: Session = Depends(get_db),
) -> SmtpSettingsRead:
    settings = get_settings()
    _validate_smtp_payload(payload)
    row = _safe_load_smtp_row(db)
    password = (payload.password or "").strip()
    if row is None and not password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="SMTP password is required for new configuration",
        )
    if row is None:
        stored = to_stored_config(
            SmtpSettingsPayload(
                from_email=payload.from_email,
                host=payload.host,
                port=payload.port,
                username=payload.username,
                password=password,
                use_tls=payload.use_tls,
                use_ssl=payload.use_ssl,
            ),
            settings.smtp_encryption_key,
        )
    else:
        password_encrypted = str(row.get("password_encrypted") or "")
        if password:
            password_encrypted = to_stored_config(
                SmtpSettingsPayload(
                    from_email=payload.from_email,
                    host=payload.host,
                    port=payload.port,
                    username=payload.username,
                    password=password,
                    use_tls=payload.use_tls,
                    use_ssl=payload.use_ssl,
                ),
                settings.smtp_encryption_key,
            ).password_encrypted
        stored = StoredSmtpConfig(
            from_email=payload.from_email.strip().lower(),
            host=payload.host.strip(),
            port=payload.port,
            username=payload.username.strip(),
            use_tls=payload.use_tls,
            use_ssl=payload.use_ssl,
            password_encrypted=password_encrypted,
        )

    if hotel_library.production():
        new = dict(stored.__dict__)
        new["password"] = decrypt_secret(new.pop("password_encrypted"), settings.smtp_encryption_key)
        if not password and any(new[k] != row[k] for k in ("host", "port", "username", "use_tls", "use_ssl")):
            raise HTTPException(422, "Pro jiný cíl připojení zadej jeho vlastní přístup SMTP.")
        try:
            expected = row["library_version"]
            if not password and all(new[k] == row[k] for k in new if k != "password"):
                return SmtpSettingsRead(**to_read_model(stored, settings.smtp_encryption_key).__dict__)
            try:
                hotel_library.resolve("smtp", (expected, new))
            except hotel_library.LibraryUnavailable:
                pass  # Lost response or conflict. Only read back, never retry a write.
            version, actual = hotel_library.resolve("smtp")
            if version != expected + 1 or actual != new:
                raise HTTPException(409, "Uložení SMTP nepotvrzeno. Obnov nastavení v CML.")
        except hotel_library.LibraryUnavailable:
            raise HTTPException(503, "Uložení SMTP nepotvrzeno. Ověř nastavení v CML.") from None
    else:
        _upsert_smtp_row(db, stored)

    try:
        read_model = to_read_model(stored, settings.smtp_encryption_key)
        return SmtpSettingsRead(**read_model.__dict__)
    except Exception:
        return _compat_smtp_settings_read(SimpleNamespace(**stored.__dict__))


@router.post("/smtp/test-email", response_model=SmtpTestEmailResponse)
def test_smtp_email(
    payload: SmtpTestEmailRequest,
    db: Session = Depends(get_db),
) -> SmtpTestEmailResponse:
    settings = get_settings()
    row = _safe_load_smtp_row(db)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="SMTP settings not configured",
        )

    delivery_mode = _delivery_mode(smtp_enabled=settings.smtp_enabled, configured=True)
    if not settings.smtp_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SMTP is disabled in this environment",
        )
    stored = StoredSmtpConfig(
        from_email=str(row.get("from_email") or "").strip().lower(),
        host=str(row.get("host") or ""),
        port=int(row.get("port") or 587),
        username=str(row.get("username") or ""),
        use_tls=bool(True if row.get("use_tls") is None else row.get("use_tls")),
        use_ssl=bool(False if row.get("use_ssl") is None else row.get("use_ssl")),
        password_encrypted=str(row.get("password_encrypted") or ""),
    )
    try:
        service = build_email_service(settings, stored)
        result = service.send(
            MailMessage(
                recipient=payload.recipient,
                subject="Kájovo Hotel SMTP test",
                body="Toto je testovaci email SMTP konfigurace.",
            )
        )
        record = _safe_load_smtp_record(db)
        if record is None:
            logger.warning("smtp.test_email.skip_persist_success")
        else:
            try:
                _persist_smtp_test_result(
                    db,
                    record,
                    recipient=payload.recipient,
                    connected=result.connected,
                    send_attempted=result.send_attempted,
                    success=True,
                    error=None,
                )
            except Exception:
                db.rollback()
                logger.exception("smtp.test_email.persist_success_failed")
    except SmtpDeliveryError as exc:
        record = _safe_load_smtp_record(db)
        if record is None:
            logger.warning("smtp.test_email.skip_persist_failure")
        else:
            try:
                _persist_smtp_test_result(
                    db,
                    record,
                    recipient=payload.recipient,
                    connected=exc.connected,
                    send_attempted=exc.send_attempted,
                    success=False,
                    error=str(exc),
                )
            except Exception:
                db.rollback()
                logger.exception("smtp.test_email.persist_failure_failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"SMTP test delivery failed: {exc}",
        ) from exc
    except (SmtpNotConfiguredError, Exception) as exc:
        record = _safe_load_smtp_record(db)
        if record is None:
            logger.warning("smtp.test_email.skip_persist_failure")
        else:
            try:
                _persist_smtp_test_result(
                    db,
                    record,
                    recipient=payload.recipient,
                    connected=False,
                    send_attempted=False,
                    success=False,
                    error=str(exc),
                )
            except Exception:
                db.rollback()
                logger.exception("smtp.test_email.persist_failure_failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"SMTP test delivery failed: {exc}",
        ) from exc

    message = "Testovaci e-mail byl odeslan pres realne SMTP."
    return SmtpTestEmailResponse(
        ok=True,
        delivery_mode=delivery_mode,
        connected=result.connected,
        send_attempted=result.send_attempted,
        message=message,
    )


def _load_breakfast_runtime_status() -> BreakfastSyncRuntimeStatusRead | None:
    runtime_path = Path(get_settings().breakfast_runtime_artifact_dir) / "breakfast-scheduler-latest.json"
    if not runtime_path.is_file():
        return None
    try:
        payload = json.loads(runtime_path.read_text(encoding="utf-8"))
    except Exception:
        logger.exception("breakfast.sync.runtime_artifact_read_failed")
        return None

    try:
        generated_at_raw = payload.get("generated_at")
        generated_at = (
            datetime.fromisoformat(str(generated_at_raw))
            if isinstance(generated_at_raw, str) and generated_at_raw
            else None
        )
        return BreakfastSyncRuntimeStatusRead(
            ok=bool(payload.get("ok")),
            range_start=date.fromisoformat(str(payload.get("range_start"))),
            range_end=date.fromisoformat(str(payload.get("range_end"))),
            attempt=int(payload.get("attempt") or 1),
            imported=bool(payload.get("imported")),
            imported_days=int(payload.get("imported_days") or 0),
            imported_rows=int(payload.get("imported_rows") or 0),
            replaced_future_count=int(payload.get("replaced_future_count") or 0),
            reservations_count=int(payload.get("reservations_count") or 0),
            processed_days=int(payload.get("processed_days") or 0),
            generated_at=generated_at,
            error=str(payload.get("error")) if payload.get("error") else None,
        )
    except Exception:
        logger.exception("breakfast.sync.runtime_artifact_parse_failed")
        return None


@router.get("/breakfast-sync", response_model=BreakfastSyncSettingsRead)
def get_breakfast_sync_settings() -> BreakfastSyncSettingsRead:
    settings = get_settings()
    from app.services import better_hotel_mcp
    connected = better_hotel_mcp.configured()
    food_codes = sorted(parse_breakfast_food_codes(settings.better_hotel_breakfast_food_codes))
    return BreakfastSyncSettingsRead(
        provider="kajovobetterhotel_mcp",
        connector_base_url=better_hotel_mcp.ENDPOINT,
        scheduler_enabled=settings.breakfast_scheduler_enabled,
        access_token_configured=connected,
        client_token_configured=connected,
        breakfast_window_days_forward=max(0, int(settings.better_hotel_breakfast_window_days_forward)),
        breakfast_food_codes=food_codes,
        scheduler_interval_seconds=max(60, int(settings.breakfast_scheduler_interval_seconds)),
        scheduler_retry_seconds=max(5, int(settings.breakfast_scheduler_retry_seconds)),
        scheduler_max_retries=max(1, int(settings.breakfast_scheduler_max_retries)),
        runtime_status=_load_breakfast_runtime_status(),
    )


@router.get("/breakfast-import-logs", response_model=list[BreakfastImportLogEntry])
def get_breakfast_import_logs(
    limit: int = 100,
    db: Session = Depends(get_db),
) -> list[BreakfastImportLogEntry]:
    safe_limit = max(1, min(limit, 500))
    rows = db.scalars(
        select(BreakfastImportRunLog)
        .order_by(BreakfastImportRunLog.id.desc())
        .limit(safe_limit)
    ).all()
    return [
        BreakfastImportLogEntry(
            id=row.id,
            started_at=row.started_at,
            finished_at=row.finished_at,
            ok=bool(row.ok),
            trigger=row.trigger,
            details_json=row.details_json,
        )
        for row in rows
    ]
