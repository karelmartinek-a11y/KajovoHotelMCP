from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status

from app.security.web_access import module_manager, warehouse_module

Role = str
Permission = str

ROLE_PERMISSIONS: dict[Role, set[Permission]] = {
    'admin': {
        'dashboard:read',
        'housekeeping:read',
        'housekeeping:write',
        'breakfast:read',
        'breakfast:write',
        'lost_found:read',
        'lost_found:write',
        'issues:read',
        'issues:write',
        'inventory:read',
        'inventory:write',
        'reports:read',
        'reports:write',
        'users:read',
        'users:write',
        'settings:read',
        'settings:write',
    },
    'pokojská': {
        'housekeeping:read',
        'housekeeping:write',
        'issues:write',
        'lost_found:write',
    },
    'údržba': {
        'issues:read',
        'issues:write',
    },
    'recepce': {
        'housekeeping:read',
        'housekeeping:write',
        'breakfast:read',
        'breakfast:write',
        'lost_found:read',
        'lost_found:write',
        'reports:read',
        'reports:write',
    },
    'snídaně': {
        'breakfast:read',
        'breakfast:write',
    },
    'sklad': {
        'inventory:read',
        'inventory:write',
        'reports:read',
    },
}

ROLE_ALIASES: dict[str, str] = {
    "service": "service",
    'admin': 'admin',
    'pokojská': 'pokojská',
    'pokojska': 'pokojská',
    'housekeeping': 'pokojská',
    'údržba': 'údržba',
    'udrzba': 'údržba',
    'maintenance': 'údržba',
    'recepce': 'recepce',
    'reception': 'recepce',
    'snídaně': 'snídaně',
    'snidane': 'snídaně',
    'breakfast': 'snídaně',
    'warehouse': 'sklad',
    'sklad': 'sklad',
}

ROLE_AUDIT_EXPORT: dict[str, str] = {
    "service": "service",
    'admin': 'admin',
    'pokojská': 'housekeeping',
    'údržba': 'maintenance',
    'recepce': 'reception',
    'snídaně': 'breakfast',
    'sklad': 'warehouse',
}

WRITE_METHODS = {'POST', 'PUT', 'PATCH', 'DELETE'}

def _escaped_text(*codepoints: int) -> str:
    return ''.join(chr(codepoint) for codepoint in codepoints)


COMMON_ENCODING_DRIFT_REPAIRS: dict[str, str] = {
    _escaped_text(0x0070, 0x006f, 0x006b, 0x006f, 0x006a, 0x0073, 0x006b, 0x00c4, 0x0083, 0x00cb, 0x0087): 'pokojská',
    _escaped_text(0x0070, 0x006f, 0x006b, 0x006f, 0x006a, 0x0073, 0x006b, 0x0103, 0x02c7): 'pokojská',
    _escaped_text(0x00c4, 0x0083, 0x0139, 0x00ba, 0x0064, 0x0072, 0x00c4, 0x0085, 0x00c4, 0x00be, 0x0062, 0x0061): 'údržba',
    _escaped_text(0x0103, 0x015f, 0x0064, 0x0072, 0x013e, 0x017e, 0x0062, 0x0061): 'údržba',
    _escaped_text(0x0073, 0x006e, 0x00c4, 0x0083, 0x00c2, 0x00ad, 0x0064, 0x0061, 0x006e, 0x0102, 0x201e, 0x20ac, 0x203a): 'snídaně',
}


def _repair_text_encoding_drift(value: str) -> str:
    repaired = COMMON_ENCODING_DRIFT_REPAIRS.get(value, value)
    if repaired != value:
        return repaired
    for source_encoding in ('cp1250', 'latin-1'):
        try:
            candidate = value.encode(source_encoding).decode('utf-8')
        except UnicodeError:
            continue
        if candidate != value:
            return candidate
    return value


def parse_role(raw_role: str | None) -> str | None:
    role = _repair_text_encoding_drift(raw_role or "").strip().lower()
    if not role:
        return None
    return ROLE_ALIASES.get(role)


def normalize_role(raw_role: str | None) -> str:
    role = parse_role(raw_role)
    if role is None:
        raise ValueError(f"Unknown role: {raw_role!r}")
    return role


def role_for_audit(raw_role: str | None) -> str:
    role = parse_role(raw_role)
    if role is None:
        return "unauthenticated"
    return ROLE_AUDIT_EXPORT.get(role, "unauthenticated")


def parse_identity(request: Request) -> tuple[str, str, str]:
    from app.security.auth import require_session

    session = require_session(request)
    actor_id = session['email']
    actor_name = session['email']
    selected = session.get('active_role') or session.get('role')
    actor_role = parse_role(str(selected) if selected else None)
    if actor_role is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return actor_id, actor_name, actor_role


def has_permission(role: str, permission: Permission) -> bool:
    permissions = ROLE_PERMISSIONS.get(role, set())
    return permission in permissions


def require_permission(module: str, action: str) -> Callable[[Request], None]:
    required = f'{module}:{action}'

    def _check_permission(request: Request) -> None:
        from app.security.auth import require_session

        session = require_session(request)
        actor_id = session['email']
        selected = session.get('active_role') or session.get('role')
        actor_role = parse_role(str(selected) if selected else None)
        if actor_role is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail='Authentication required',
            )
        request.state.actor_id = actor_id
        request.state.actor_role = actor_role
        if session.get('actor_type') == 'portal' and not session.get('active_role'):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail='Active role must be selected',
            )
        permission = required
        if module == 'inventory':
            stock_module = warehouse_module(request.query_params.getlist('warehouse'))
            if stock_module is None:
                raise HTTPException(status_code=422, detail='Neplatný výběr skladu.')
            if 'cml_permissions' in session or (stock_module == 'inventory_drogerie' and actor_role != 'admin'):
                permission = f'{stock_module}:{action}'
        if permission not in session.get('cml_permissions', ROLE_PERMISSIONS.get(actor_role, set())):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f'Missing permission: {permission}',
            )

    return _check_permission


def require_actor_type(expected_actor_type: str) -> Callable[[Request], None]:
    def _check_actor_type(request: Request) -> None:
        from app.security.auth import require_session

        session = require_session(request)
        actor_type = session.get('actor_type')
        if actor_type != expected_actor_type and not (expected_actor_type == 'admin' and module_manager(request)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f'Missing actor type: {expected_actor_type}',
            )

    return _check_actor_type


def require_role(expected_role: str) -> Callable[[Request], None]:
    normalized_expected_role = normalize_role(expected_role)

    def _check_role(request: Request) -> None:
        from app.security.auth import require_session

        session = require_session(request)
        selected = session.get('active_role') or session.get('role')
        actor_role = parse_role(str(selected) if selected else None)
        if actor_role is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail='Authentication required',
            )
        if actor_role != normalized_expected_role and not (normalized_expected_role == 'admin' and module_manager(request)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f'Missing role: {normalized_expected_role}',
            )

    return _check_role


def require_module_access(module: str, request: Request) -> None:
    action = 'write' if request.method in WRITE_METHODS else 'read'
    checker = require_permission(module, action)
    checker(request)


def module_access_dependency(module: str) -> Callable[[Request], None]:
    def _module_access(request: Request) -> None:
        require_module_access(module, request)

    return _module_access


def inject_identity(request: Request) -> None:
    from app.security.auth import require_session

    session = require_session(request)
    actor_id = session['email']
    selected = session.get('active_role') or session.get('role')
    actor_role = parse_role(str(selected) if selected else None)
    if actor_role is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    request.state.actor_id = actor_id
    request.state.actor_role = actor_role


IdentityDependency = Depends(inject_identity)
