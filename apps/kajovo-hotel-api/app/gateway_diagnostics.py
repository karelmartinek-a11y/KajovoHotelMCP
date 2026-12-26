"""One bounded, payload-free diagnostic per failed gateway response."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import httpx
from fastapi.exception_handlers import http_exception_handler

ROOT = Path(__file__).resolve().parent


def operation_ref(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def _site(exc):
    tb = exc.__traceback__
    site = None
    while tb:
        code = tb.tb_frame.f_code
        path = Path(code.co_filename)
        if path.is_relative_to(ROOT):
            site = f"{path.relative_to(ROOT)}:{tb.tb_lineno}"
        tb = tb.tb_next
    return site


def describe(error: BaseException) -> dict:
    # Preserve the causal chain across thread pools and SDK exception groups.
    pending = [error]
    chain = []
    seen = set()
    context = {}
    while pending and len(seen) < 12:
        exc = pending.pop()
        if id(exc) in seen:
            continue
        seen.add(id(exc))
        name = type(exc).__name__
        if not re.fullmatch(r"[a-zA-Z_]{1,60}", name):
            name = "Exception"
        site = _site(exc)
        chain.append(f"{name}@{site}" if site else name)
        if isinstance(exc, httpx.HTTPStatusError):
            context["upstream_status"] = exc.response.status_code
        if isinstance(exc, OSError) and isinstance(exc.errno, int):
            context["errno"] = exc.errno
        if isinstance(exc, BaseExceptionGroup):
            pending.extend(reversed(exc.exceptions[:4]))
        if exc.__cause__ is not None or exc.__context__ is not None:
            pending.append(exc.__cause__ or exc.__context__)
        from app.services.better_hotel_mcp import BridgeError
        if isinstance(exc, BridgeError) and exc.attempts and "attempts" not in context:
            context["attempts"] = exc.attempts
    context["failure_chain"] = chain
    return context


async def gateway_error(request, exc):
    request.state.gateway_failure = describe(exc)
    return await http_exception_handler(request, exc)
