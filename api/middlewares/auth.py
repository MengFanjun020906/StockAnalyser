# -*- coding: utf-8 -*-
"""
Auth middleware: protect /api/v1/* when admin auth is enabled.

会话解析成功后把用户公开字段写入 ``request.state.user``，供路由做用户级隔离。
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from src.auth import COOKIE_NAME, get_session_claims, is_auth_enabled
from src.services import user_service

logger = logging.getLogger(__name__)

EXEMPT_PATHS = frozenset({
    "/api/v1/auth/login",
    "/api/v1/auth/status",
    "/api/v1/auth/register",
    "/api/health",
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
})


def _path_exempt(path: str) -> bool:
    """Check if path is exempt from auth."""
    normalized = path.rstrip("/") or "/"
    return normalized in EXEMPT_PATHS


def resolve_session_user(request: Request) -> Optional[dict]:
    """从会话 Cookie 解析并校验当前用户（含 session epoch 与启用状态）。"""
    cookie_val = request.cookies.get(COOKIE_NAME)
    if not cookie_val:
        return None
    claims = get_session_claims(cookie_val)
    if claims is None:
        return None
    user_id, session_epoch = claims
    user = user_service.get_user_by_id(user_id)
    if user is None or not user.get("is_active"):
        return None
    if int(user.get("session_epoch") or 0) != session_epoch:
        return None
    return user


class AuthMiddleware(BaseHTTPMiddleware):
    """Require valid session for /api/v1/* when auth is enabled."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable,
    ):
        request.state.user = None

        if request.method == "OPTIONS":
            return await call_next(request)

        if not is_auth_enabled():
            return await call_next(request)

        path = request.url.path
        if _path_exempt(path):
            try:
                request.state.user = resolve_session_user(request)
            except Exception as exc:
                logger.warning("解析会话失败（exempt path）: %s", exc)
            return await call_next(request)

        if not path.startswith("/api/v1/"):
            return await call_next(request)

        try:
            user = resolve_session_user(request)
        except Exception as exc:
            logger.error("认证后端不可用: %s", exc, exc_info=True)
            return JSONResponse(
                status_code=503,
                content={"error": "auth_unavailable", "message": "认证服务暂时不可用"},
            )

        if user is None:
            return JSONResponse(
                status_code=401,
                content={
                    "error": "unauthorized",
                    "message": "Login required",
                },
            )

        request.state.user = user
        return await call_next(request)


def add_auth_middleware(app):
    """Add auth middleware to protect API routes.

    The middleware is always registered; whether auth is enforced is determined
    at request time by is_auth_enabled() so the decision stays consistent across
    any runtime configuration reload.
    """
    app.add_middleware(AuthMiddleware)
