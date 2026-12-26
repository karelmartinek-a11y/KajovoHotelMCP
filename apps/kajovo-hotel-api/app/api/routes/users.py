import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from app.api.schemas import (
    PortalUserCreate,
    PortalUserRead,
    PortalUserStatusUpdate,
    PortalUserUpdate,
    UserPasswordResetLinkResponse,
)
from app.config import get_settings
from app.db.models import (
    AuthLockoutState,
    AuthUnlockToken,
    ChatParticipant,
    PortalUser,
    PortalUserRole,
)
from app.db.session import get_db
from app.security.auth import revoke_sessions_for_portal_user
from app.security.passwords import hash_password
from app.security.rbac import (
    module_access_dependency,
    normalize_role,
    parse_identity,
    require_actor_type,
)
from app.services.mail import (
    SmtpDeliveryError,
    SmtpNotConfiguredError,
    StoredSmtpConfig,
    build_email_service,
    send_portal_onboarding,
    send_user_password_reset_link,
)
from app.time_utils import utc_now

router = APIRouter(
    prefix="/api/v1/users",
    tags=["users"],
    dependencies=[Depends(require_actor_type("admin")), Depends(module_access_dependency("users"))],
)


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _is_locked_until(value: datetime | None) -> bool:
    locked_until = _as_utc(value)
    return locked_until is not None and locked_until > utc_now()


def _stored_smtp_config(db: Session) -> StoredSmtpConfig | None:
    bind = db.get_bind()
    inspector = inspect(bind)
    try:
        columns = {str(column["name"]) for column in inspector.get_columns("portal_smtp_settings")}
    except Exception:
        db.rollback()
        return None
    if not columns:
        return None
    selected_columns = [
        column
        for column in ["from_email", "host", "port", "username", "password_encrypted", "use_tls", "use_ssl"]
        if column in columns
    ]
    if not selected_columns:
        return None
    row = db.execute(
        text(f"SELECT {', '.join(selected_columns)} FROM portal_smtp_settings WHERE id = :id"),
        {"id": 1},
    ).mappings().first()
    if row is None:
        return None
    return StoredSmtpConfig(
        from_email=str(row.get("from_email") or "").strip().lower(),
        host=str(row.get("host") or ""),
        port=int(row.get("port") or 587),
        username=str(row.get("username") or ""),
        use_tls=bool(True if row.get("use_tls") is None else row.get("use_tls")),
        use_ssl=bool(False if row.get("use_ssl") is None else row.get("use_ssl")),
        password_encrypted=str(row.get("password_encrypted") or ""),
    )


def _lockout_map_for_users(db: Session, emails: list[str]) -> dict[tuple[str, str], datetime | None]:
    principals = [_normalize_email(email) for email in emails if email.strip()]
    if not principals:
        return {}
    rows = db.execute(
        select(AuthLockoutState).where(AuthLockoutState.principal.in_(principals))
    ).scalars().all()
    lockouts: dict[tuple[str, str], datetime | None] = {}
    for row in rows:
        key = (row.actor_type, _normalize_email(row.principal))
        candidate = _as_utc(row.locked_until)
        current = lockouts.get(key)
        if current is None or (candidate is not None and candidate > current):
            lockouts[key] = candidate
    return lockouts


def _lockout_map_for_user(db: Session, email: str) -> dict[tuple[str, str], datetime | None]:
    return _lockout_map_for_users(db, [email])


def _reset_lockout(db: Session, *, actor_type: str, principal: str) -> None:
    records = db.execute(
        select(AuthLockoutState).where(
            AuthLockoutState.actor_type == actor_type,
            AuthLockoutState.principal == principal,
        )
    ).scalars().all()
    now = utc_now()
    for record in records:
        record.failed_attempts = 0
        record.first_failed_at = None
        record.last_failed_at = None
        record.locked_until = None
        record.updated_at = now
        db.add(record)


def _to_read_model(
    user: PortalUser,
    lockouts: dict[tuple[str, str], datetime | None] | None = None,
) -> PortalUserRead:
    roles = [role.role for role in user.roles]
    primary_role = roles[0] if roles else None
    email = _normalize_email(user.email)
    lockout_map = lockouts or {}
    portal_locked_until = lockout_map.get(("portal", email))
    admin_locked_until = lockout_map.get(("admin", email)) if _is_admin_user(user) else None
    return PortalUserRead(
        id=user.id,
        first_name=user.first_name,
        last_name=user.last_name,
        email=user.email,
        role=primary_role,
        roles=roles,
        phone=user.phone,
        note=user.note,
        is_active=user.is_active,
        created_at=user.created_at,
        updated_at=user.updated_at,
        last_login_at=user.last_login_at,
        portal_locked_until=portal_locked_until,
        admin_locked_until=admin_locked_until,
        is_locked=_is_locked_until(portal_locked_until) or _is_locked_until(admin_locked_until),
    )


def _is_admin_user(user: PortalUser) -> bool:
    return any(normalize_role(role.role) == "admin" for role in user.roles)


def _count_active_admins(db: Session) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(PortalUserRole)
            .join(PortalUser)
            .where(
                PortalUserRole.role == "admin",
                PortalUser.is_active.is_(True),
            )
        )
        or 0
    )


def _issue_portal_reset_token(db: Session, principal: str) -> str:
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = utc_now()
    db.add(
        AuthUnlockToken(
            actor_type="portal",
            principal=principal,
            purpose="password_reset",
            token_hash=token_hash,
            expires_at=now + timedelta(hours=24),
        )
    )
    return token


def _portal_login_url(request: Request) -> str:
    return f"{str(request.base_url).rstrip('/')}/login"


@router.get("", response_model=list[PortalUserRead])
def list_users(db: Session = Depends(get_db)) -> list[PortalUserRead]:
    users = db.execute(select(PortalUser).order_by(PortalUser.email.asc())).scalars().all()
    lockouts = _lockout_map_for_users(db, [user.email for user in users])
    return [_to_read_model(user, lockouts) for user in users]


@router.get("/{user_id}", response_model=PortalUserRead)
def get_user(user_id: int, db: Session = Depends(get_db)) -> PortalUserRead:
    user = db.get(PortalUser, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uživatel nebyl nalezen.")
    return _to_read_model(user, _lockout_map_for_user(db, user.email))


@router.post("", response_model=PortalUserRead, status_code=status.HTTP_201_CREATED)
def create_user(payload: PortalUserCreate, request: Request, db: Session = Depends(get_db)) -> PortalUserRead:
    email = _normalize_email(payload.email)
    existing = db.execute(select(PortalUser).where(PortalUser.email == email)).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail už používá jiný uživatel.")
    password = payload.password or secrets.token_urlsafe(24)
    user = PortalUser(
        first_name=payload.first_name,
        last_name=payload.last_name,
        email=email,
        phone=payload.phone,
        note=payload.note,
        password_hash=hash_password(password),
        is_active=True,
        roles=[PortalUserRole(role=role) for role in payload.roles],
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    response_model = _to_read_model(user, _lockout_map_for_user(db, user.email))
    normalized_roles = sorted(normalize_role(role) for role in payload.roles)
    request.state.audit_detail_override = json.dumps({
        "user_id": user.id,
        "email": user.email,
        "roles": normalized_roles,
        "admin_role": "admin" in normalized_roles,
    })
    settings = get_settings()
    try:
        service = build_email_service(settings, _stored_smtp_config(db))
        send_portal_onboarding(
            service=service,
            recipient=user.email,
            login_url=_portal_login_url(request),
        )
    except Exception:
        # CRUD uzivatele nesmi spadnout na volitelnem onboarding e-mailu.
        db.rollback()
    return response_model


@router.patch("/{user_id}", response_model=PortalUserRead)
def update_user(
    request: Request,
    user_id: int,
    payload: PortalUserUpdate,
    db: Session = Depends(get_db),
) -> PortalUserRead:
    user = db.get(PortalUser, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uživatel nebyl nalezen.")
    previous_roles = sorted(normalize_role(role.role) for role in user.roles)
    was_admin = "admin" in previous_roles
    new_roles = [normalize_role(role) for role in payload.roles]
    email = _normalize_email(payload.email)
    conflict = db.execute(
        select(PortalUser).where(PortalUser.email == email, PortalUser.id != user_id)
    ).scalar_one_or_none()
    if conflict is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail už používá jiný uživatel.")
    if not getattr(request.state, "cml_web_claims", None) and was_admin and "admin" not in new_roles and user.is_active and _count_active_admins(db) <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Nelze odebrat administrátorskou roli poslednímu aktivnímu administrátorovi.",
        )
    user.first_name = payload.first_name
    user.last_name = payload.last_name
    user.email = email
    user.phone = payload.phone
    user.note = payload.note
    user.roles = [PortalUserRole(role=role) for role in new_roles]
    if payload.password is not None:
        user.password_hash = hash_password(payload.password)
        revoke_sessions_for_portal_user(db, user.id)
    user.updated_at = utc_now()
    db.add(user)
    db.commit()
    db.refresh(user)
    return _to_read_model(user, _lockout_map_for_user(db, user.email))


@router.patch("/{user_id}/active", response_model=PortalUserRead)
def set_user_active(
    request: Request,
    user_id: int,
    payload: PortalUserStatusUpdate,
    db: Session = Depends(get_db),
) -> PortalUserRead:
    user = db.get(PortalUser, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uživatel nebyl nalezen.")
    if not getattr(request.state, "cml_web_claims", None) and _is_admin_user(user) and user.is_active and not payload.is_active and _count_active_admins(db) <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Nelze deaktivovat posledního aktivního administrátora.",
        )
    user.is_active = payload.is_active
    if not payload.is_active:
        revoke_sessions_for_portal_user(db, user.id)
    user.updated_at = utc_now()
    db.add(user)
    db.commit()
    db.refresh(user)
    return _to_read_model(user, _lockout_map_for_user(db, user.email))


@router.post("/{user_id}/password/reset-link", response_model=UserPasswordResetLinkResponse)
def send_user_reset_link(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> UserPasswordResetLinkResponse:
    user = db.get(PortalUser, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uživatel nebyl nalezen.")
    if _is_admin_user(user):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Připomenutí hesla administrátorského účtu se řeší pouze přes nápovědu přihlášení administrace.",
        )
    settings = get_settings()
    login_url = _portal_login_url(request)
    token = _issue_portal_reset_token(db, _normalize_email(user.email))
    reset_link = (
        f"{login_url}/reset?"
        f"{urlencode({'token': token})}"
    )
    try:
        service = build_email_service(settings, _stored_smtp_config(db))
        result = send_user_password_reset_link(
            service=service,
            recipient=user.email,
            reset_link=reset_link,
            login_url=login_url,
        )
        db.commit()
        return UserPasswordResetLinkResponse(
            ok=True,
            connected=result.connected,
            send_attempted=result.send_attempted,
            message=f"Resetovací odkaz byl reálně odeslán na {user.email}.",
        )
    except SmtpNotConfiguredError:
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SMTP není aktivní. Resetovací token byl vytvořen, ale e-mail nebyl odeslán.",
        )
    except SmtpDeliveryError as exc:
        db.commit()
        if exc.connected and exc.send_attempted:
            detail = "SMTP je aktivní, proběhl reálný pokus o odeslání, ale resetovací odkaz se nepodařilo doručit."
        elif exc.connected:
            detail = "SMTP spojení proběhlo, ale k odeslání resetovacího odkazu nedošlo."
        else:
            detail = "SMTP se nepodařilo připojit, resetovací odkaz nebyl odeslán."
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=detail,
        ) from exc
    except Exception:
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SMTP je aktivní, ale odeslání resetovacího odkazu selhalo.",
        )


@router.post("/{user_id}/unlock", response_model=PortalUserRead)
def unlock_user_account(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> PortalUserRead:
    user = db.get(PortalUser, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uživatel nebyl nalezen.")
    principal = _normalize_email(user.email)
    _reset_lockout(db, actor_type="portal", principal=principal)
    if _is_admin_user(user):
        _reset_lockout(db, actor_type="admin", principal=principal)
    db.commit()
    db.refresh(user)
    request.state.audit_detail_override = json.dumps({"lockout_action": "unlock", "user_id": user_id})
    return _to_read_model(user, _lockout_map_for_user(db, user.email))


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _admin: None = Depends(require_actor_type("admin")),
) -> None:
    user = db.get(PortalUser, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Uživatel nebyl nalezen.")
    actor_email, _, _ = parse_identity(request)
    target_email = user.email.strip().lower()

    if actor_email and actor_email.strip().lower() == target_email:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nelze smazat vlastní účet.",
        )

    if _is_admin_user(user) and user.is_active and _count_active_admins(db) <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Nelze smazat posledního aktivního administrátora.",
        )

    audit_payload = json.dumps({"user_id": user.id, "email": user.email})
    chat_identity = db.execute(
        select(ChatParticipant).where(
            ChatParticipant.principal_type == "portal",
            ChatParticipant.principal_id == user.id,
        )
    ).scalar_one_or_none()
    if chat_identity is not None:
        chat_identity.principal_type = "portal_deleted"
        chat_identity.principal_id = -chat_identity.id
        chat_identity.is_active = False
        db.add(chat_identity)
    revoke_sessions_for_portal_user(db, user.id)
    db.delete(user)
    db.commit()
    request.state.audit_detail_override = audit_payload
