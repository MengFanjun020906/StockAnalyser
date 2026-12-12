# -*- coding: utf-8 -*-
"""Authentication endpoints: multi-user login, invite registration, password management."""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from api.deps import get_request_user, get_system_config_service
from api.middlewares.auth import resolve_session_user
from src.auth import (
    COOKIE_NAME,
    SESSION_MAX_AGE_HOURS_DEFAULT,
    change_password,
    check_rate_limit,
    clear_rate_limit,
    create_session,
    get_client_ip,
    has_stored_password,
    is_auth_enabled,
    is_password_changeable,
    is_password_set,
    is_registration_allowed,
    record_login_failure,
    refresh_auth_state,
    rotate_session_secret,
    set_initial_password,
    verify_stored_password,
)
from src.config import Config, setup_env
from src.core.config_manager import ConfigManager
from src.services import user_service

logger = logging.getLogger(__name__)

router = APIRouter()

# 邀请码暴力尝试限流 key 前缀
_REGISTER_RATE_PREFIX = "register:ip:"


class LoginRequest(BaseModel):
    """Login request body. First-time bootstrap additionally requires passwordConfirm."""

    model_config = {"populate_by_name": True}

    username: str = Field(default="", description="Username (默认 admin)")
    password: str = Field(default="", description="Password")
    password_confirm: str | None = Field(default=None, alias="passwordConfirm", description="Confirm (first-time)")


class RegisterRequest(BaseModel):
    """Invite-code registration body."""

    model_config = {"populate_by_name": True}

    username: str = Field(default="")
    password: str = Field(default="")
    password_confirm: str | None = Field(default=None, alias="passwordConfirm")
    invite_code: str = Field(default="", alias="inviteCode")


class ChangePasswordRequest(BaseModel):
    """Change password request body."""

    model_config = {"populate_by_name": True}

    current_password: str = Field(default="", alias="currentPassword")
    new_password: str = Field(default="", alias="newPassword")
    new_password_confirm: str = Field(default="", alias="newPasswordConfirm")


class AuthSettingsRequest(BaseModel):
    """Update auth enablement and initial password settings."""

    model_config = {"populate_by_name": True}

    auth_enabled: bool = Field(alias="authEnabled")
    password: str = Field(default="")
    password_confirm: str | None = Field(default=None, alias="passwordConfirm")
    current_password: str = Field(default="", alias="currentPassword")


def _cookie_params(request: Request) -> dict:
    """Build cookie params including Secure based on request."""
    secure = False
    if os.getenv("TRUST_X_FORWARDED_FOR", "false").lower() == "true":
        proto = request.headers.get("X-Forwarded-Proto", "").lower()
        secure = proto == "https"
    else:
        # Check URL scheme when not behind proxy
        secure = request.url.scheme == "https"

    try:
        max_age_hours = int(os.getenv("ADMIN_SESSION_MAX_AGE_HOURS", str(SESSION_MAX_AGE_HOURS_DEFAULT)))
    except ValueError:
        max_age_hours = SESSION_MAX_AGE_HOURS_DEFAULT
    max_age = max_age_hours * 3600

    return {
        "httponly": True,
        "samesite": "lax",
        "secure": secure,
        "path": "/",
        "max_age": max_age,
    }


def _apply_auth_enabled(enabled: bool, request: Request | None = None) -> bool:
    """Persist auth toggle to .env and reload runtime config."""
    manager_applied = False
    if request is not None:
        try:
            service = get_system_config_service(request)
            service.apply_simple_updates(
                updates=[("ADMIN_AUTH_ENABLED", "true" if enabled else "false")],
                mask_token="******",
            )
            manager_applied = True
        except Exception as exc:
            logger.warning(
                "Failed to apply auth toggle via shared SystemConfigService, falling back: %s",
                exc,
                exc_info=True,
            )
            manager_applied = False

    if not manager_applied:
        try:
            manager = ConfigManager()
            manager.apply_updates(
                updates=[("ADMIN_AUTH_ENABLED", "true" if enabled else "false")],
                sensitive_keys=set(),
                mask_token="******",
            )
            manager_applied = True
        except Exception as exc:
            logger.error("Failed to apply auth toggle via ConfigManager: %s", exc, exc_info=True)
            manager_applied = False

    if not manager_applied:
        return False

    Config.reset_instance()
    setup_env(override=True)
    refresh_auth_state()
    return True


def _set_session_cookie(response: Response, session_value: str, request: Request) -> None:
    """Attach the session cookie to a response."""
    params = _cookie_params(request)
    response.set_cookie(
        key=COOKIE_NAME,
        value=session_value,
        httponly=params["httponly"],
        samesite=params["samesite"],
        secure=params["secure"],
        path=params["path"],
        max_age=params["max_age"],
    )


def _admin_user() -> dict | None:
    """返回启用状态的管理员账号公开字段（优先启用的账号）。"""
    users = user_service.list_users(limit=200)
    admins = [user for user in users if user.get("role") == "admin"]
    for user in admins:
        if user.get("is_active"):
            return user
    return admins[0] if admins else None


def _get_auth_status_dict(request: Request | None = None) -> dict:
    """Helper to build consistent auth status response body."""
    auth_enabled = is_auth_enabled()
    current_user = None
    logged_in = False
    if auth_enabled and request:
        try:
            current_user = resolve_session_user(request)
        except Exception as exc:
            logger.warning("读取会话用户失败: %s", exc)
        logged_in = current_user is not None

    # setupState determination:
    # - enabled: auth is active with an admin account
    # - password_retained: auth disabled but admin account exists
    # - no_password: no admin account yet
    stored_password = has_stored_password()
    if auth_enabled and stored_password:
        setup_state = "enabled"
    elif stored_password:
        setup_state = "password_retained"
    else:
        setup_state = "no_password"

    return {
        "authEnabled": auth_enabled,
        "loggedIn": logged_in,
        "passwordSet": bool(auth_enabled and stored_password),
        "passwordChangeable": is_password_changeable() if auth_enabled else False,
        "setupState": setup_state,
        "registrationEnabled": bool(auth_enabled and is_registration_allowed()),
        "user": (
            {
                "id": current_user["id"],
                "username": current_user["username"],
                "role": current_user["role"],
            }
            if current_user
            else None
        ),
    }


@router.get(
    "/status",
    summary="Get auth status",
    description="Returns whether auth is enabled, current user and registration availability.",
)
async def auth_status(request: Request):
    """Return authEnabled, loggedIn, user, registrationEnabled, setupState without requiring auth."""
    return _get_auth_status_dict(request)


@router.post(
    "/settings",
    summary="Update auth settings",
    description=(
        "Enable or disable password login. When enabling without an existing admin account, "
        "password + passwordConfirm are required. When re-enabling with an admin account, "
        "currentPassword is required."
    ),
)
async def auth_update_settings(request: Request, body: AuthSettingsRequest):
    """Manage auth enablement from the settings page."""
    target_enabled = body.auth_enabled
    current_enabled = is_auth_enabled()
    stored_password_exists = has_stored_password()

    password = (body.password or "").strip()
    confirm = (body.password_confirm or "").strip()
    current_password = (body.current_password or "").strip()

    def _session_is_valid() -> bool:
        """仅管理员会话可以免密切换认证开关。"""
        try:
            user = resolve_session_user(request)
        except Exception as exc:
            logger.warning("校验会话失败: %s", exc)
            return False
        return bool(user and user.get("role") == "admin")

    def _require_current_password(message: str):
        """未持有有效会话时必须提供当前管理员密码。返回错误响应或 None。"""
        if _session_is_valid():
            return None
        if not current_password:
            return JSONResponse(
                status_code=400,
                content={"error": "current_required", "message": message},
            )
        ip = get_client_ip(request)
        ip_key = f"ip:{ip}"
        if not check_rate_limit(ip_key):
            return JSONResponse(
                status_code=429,
                content={
                    "error": "rate_limited",
                    "message": "Too many failed attempts. Please try again later.",
                },
            )
        if not verify_stored_password(current_password):
            record_login_failure(ip_key)
            return JSONResponse(
                status_code=401,
                content={"error": "invalid_password", "message": "当前密码错误"},
            )
        clear_rate_limit(ip_key)
        return None

    if target_enabled:
        if password or confirm:
            if stored_password_exists:
                return JSONResponse(
                    status_code=400,
                    content={
                        "error": "password_already_set",
                        "message": "已存在管理员账号，请启用认证后通过修改密码功能更新",
                    },
                )
            if not password:
                return JSONResponse(
                    status_code=400,
                    content={"error": "password_required", "message": "请输入要设置的管理员密码"},
                )
            if password != confirm:
                return JSONResponse(
                    status_code=400,
                    content={"error": "password_mismatch", "message": "两次输入的密码不一致"},
                )
            if has_stored_password():
                return JSONResponse(
                    status_code=400,
                    content={
                        "error": "password_already_set",
                        "message": "已存在管理员账号，请启用认证后通过修改密码功能更新",
                    },
                )
            err = set_initial_password(password)
            if err:
                return JSONResponse(
                    status_code=400,
                    content={"error": "invalid_password", "message": err},
                )
        elif not stored_password_exists:
            return JSONResponse(
                status_code=400,
                content={"error": "password_required", "message": "开启密码登录前请先设置密码"},
            )
        else:
            err_response = _require_current_password("重新开启认证前请输入当前密码")
            if err_response is not None:
                return err_response
    elif current_enabled:
        err_response = _require_current_password("关闭认证前请输入当前密码")
        if err_response is not None:
            return err_response

    if target_enabled != current_enabled:
        if not _apply_auth_enabled(target_enabled, request=request):
            return JSONResponse(
                status_code=500,
                content={"error": "internal_error", "message": "Failed to update auth settings"},
            )
        if not rotate_session_secret():
            rollback_ok = _apply_auth_enabled(current_enabled, request=request)
            if not rollback_ok:
                logger.error("Failed to roll back auth state after session secret rotation failure")
            return JSONResponse(
                status_code=500,
                content={"error": "internal_error", "message": "Failed to rotate session secret"},
            )
    else:
        if not _apply_auth_enabled(target_enabled, request=request):
            return JSONResponse(
                status_code=500,
                content={"error": "internal_error", "message": "Failed to update auth settings"},
            )

    if target_enabled:
        admin = _admin_user()
        session_val = create_session(admin["id"], admin.get("session_epoch", 0)) if admin else ""
        if not session_val:
            rollback_ok = _apply_auth_enabled(current_enabled, request=request)
            if not rollback_ok:
                logger.error("Failed to roll back auth state after session creation failure")
            return JSONResponse(
                status_code=500,
                content={"error": "internal_error", "message": "Failed to create session"},
            )
        # We manually set loggedIn=True because the cookie is being set in this response
        # and won't be visible in request.cookies until the NEXT request.
        content = _get_auth_status_dict(request)
        content["loggedIn"] = True
        content["user"] = {
            "id": admin["id"],
            "username": admin["username"],
            "role": admin["role"],
        }
        resp = JSONResponse(content=content)
        _set_session_cookie(resp, session_val, request)
        return resp

    resp = JSONResponse(content=_get_auth_status_dict(request))
    resp.delete_cookie(key=COOKIE_NAME, path="/")
    return resp


@router.post(
    "/register",
    summary="Register with invite code",
    description="Create a normal user account with a one-time invite code, then sign in.",
)
async def auth_register(request: Request, body: RegisterRequest):
    """Invite-code registration."""
    if not is_auth_enabled():
        return JSONResponse(
            status_code=400,
            content={"error": "auth_disabled", "message": "认证未启用，无需注册"},
        )
    if not is_registration_allowed():
        return JSONResponse(
            status_code=403,
            content={"error": "registration_disabled", "message": "当前未开放注册"},
        )

    username = user_service.normalize_username(body.username)
    password = (body.password or "").strip()
    confirm = (body.password_confirm or "").strip()
    invite_code = (body.invite_code or "").strip()

    if not username:
        return JSONResponse(
            status_code=400,
            content={"error": "username_required", "message": "请输入用户名"},
        )
    if not password:
        return JSONResponse(
            status_code=400,
            content={"error": "password_required", "message": "请输入密码"},
        )
    if password != confirm:
        return JSONResponse(
            status_code=400,
            content={"error": "password_mismatch", "message": "两次输入的密码不一致"},
        )
    if not invite_code:
        return JSONResponse(
            status_code=400,
            content={"error": "invite_required", "message": "请输入邀请码"},
        )

    ip = get_client_ip(request)
    register_key = f"{_REGISTER_RATE_PREFIX}{ip}"
    if not check_rate_limit(register_key):
        return JSONResponse(
            status_code=429,
            content={"error": "rate_limited", "message": "尝试次数过多，请稍后再试"},
        )

    try:
        user = user_service.register_with_invite(
            username=username,
            password=password,
            invite_code=invite_code,
            ip=ip,
            user_agent=(request.headers.get("user-agent") or "")[:255] or None,
        )
    except user_service.UserServiceError as exc:
        record_login_failure(register_key)
        status_code = 409 if exc.code == "username_taken" else 400
        return JSONResponse(status_code=status_code, content={"error": exc.code, "message": exc.message})
    except Exception as exc:
        logger.error("注册失败: %s", exc, exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"error": "internal_error", "message": "注册失败，请稍后再试"},
        )

    session_val = create_session(user["id"], user.get("session_epoch", 0))
    if not session_val:
        return JSONResponse(
            status_code=500,
            content={"error": "internal_error", "message": "Failed to create session"},
        )
    resp = JSONResponse(
        content={
            "ok": True,
            "user": {"id": user["id"], "username": user["username"], "role": user["role"]},
        }
    )
    _set_session_cookie(resp, session_val, request)
    return resp


@router.post(
    "/login",
    summary="Login or initialize admin",
    description="Verify username/password and set session cookie. First login initializes the admin account.",
)
async def auth_login(request: Request, body: LoginRequest):
    """Verify credentials or initialize the admin account, set cookie on success."""
    if not is_auth_enabled():
        return JSONResponse(
            status_code=400,
            content={"error": "auth_disabled", "message": "Authentication is not configured"},
        )

    username = user_service.normalize_username(body.username) or user_service.DEFAULT_ADMIN_USERNAME
    password = (body.password or "").strip()
    if not password:
        return JSONResponse(
            status_code=400,
            content={"error": "password_required", "message": "请输入密码"},
        )

    ip = get_client_ip(request)
    ip_key = f"ip:{ip}"
    user_key = f"user:{username}"
    for key in (ip_key, user_key):
        if not check_rate_limit(key):
            return JSONResponse(
                status_code=429,
                content={
                    "error": "rate_limited",
                    "message": "Too many failed attempts. Please try again later.",
                },
            )

    password_set = is_password_set()
    user: dict | None = None

    if not password_set:
        # First-time setup: initialize the admin account
        confirm = (body.password_confirm or "").strip()
        if password != confirm:
            record_login_failure(ip_key)
            return JSONResponse(
                status_code=400,
                content={"error": "password_mismatch", "message": "两次输入的密码不一致"},
            )
        err = set_initial_password(password, username=username)
        if err:
            record_login_failure(ip_key)
            return JSONResponse(
                status_code=400,
                content={"error": "invalid_password", "message": err},
            )
        user = _admin_user()
        if user is None:
            return JSONResponse(
                status_code=500,
                content={"error": "internal_error", "message": "初始化管理员失败"},
            )
        user_service.record_audit(
            "auth.login.success",
            user_id=user["id"],
            username=user["username"],
            request=request,
            detail="bootstrap_admin",
        )
    else:
        try:
            user = user_service.authenticate(
                username=username,
                password=password,
                ip=ip,
                user_agent=(request.headers.get("user-agent") or "")[:255] or None,
            )
        except user_service.AuthenticationError as exc:
            record_login_failure(ip_key)
            record_login_failure(user_key)
            status_code = 429 if exc.locked else 401
            return JSONResponse(
                status_code=status_code,
                content={"error": exc.code, "message": exc.message},
            )
        except Exception as exc:
            logger.error("登录失败（内部错误）: %s", exc, exc_info=True)
            return JSONResponse(
                status_code=500,
                content={"error": "internal_error", "message": "登录失败，请稍后再试"},
            )

    clear_rate_limit(ip_key)
    clear_rate_limit(user_key)
    session_val = create_session(user["id"], user.get("session_epoch", 0))
    if not session_val:
        return JSONResponse(
            status_code=500,
            content={"error": "internal_error", "message": "Failed to create session"},
        )

    resp = JSONResponse(
        content={
            "ok": True,
            "user": {"id": user["id"], "username": user["username"], "role": user["role"]},
        }
    )
    _set_session_cookie(resp, session_val, request)
    return resp


@router.post(
    "/change-password",
    summary="Change password",
    description="Change the current user's password. Requires valid session.",
)
async def auth_change_password(request: Request, body: ChangePasswordRequest):
    """Change password for the signed-in user. Requires login."""
    if not is_password_changeable():
        return JSONResponse(
            status_code=400,
            content={"error": "not_changeable", "message": "Password cannot be changed via web"},
        )

    current_user = get_request_user(request)
    if current_user is None:
        if is_auth_enabled():
            return JSONResponse(
                status_code=401,
                content={"error": "unauthorized", "message": "Login required"},
            )
        current_user = {"id": None, "role": "admin"}

    current = (body.current_password or "").strip()
    new_pwd = (body.new_password or "").strip()
    new_confirm = (body.new_password_confirm or "").strip()

    if not current:
        return JSONResponse(
            status_code=400,
            content={"error": "current_required", "message": "请输入当前密码"},
        )
    if new_pwd != new_confirm:
        return JSONResponse(
            status_code=400,
            content={"error": "password_mismatch", "message": "两次输入的新密码不一致"},
        )

    err = change_password(current, new_pwd, user_id=current_user.get("id"))
    if err:
        return JSONResponse(
            status_code=400,
            content={"error": "invalid_password", "message": err},
        )
    # 密码变更会递增 session epoch，当前会话立即失效，前端需重新登录
    resp = Response(status_code=204)
    resp.delete_cookie(key=COOKIE_NAME, path="/")
    return resp


@router.post(
    "/logout",
    summary="Logout",
    description="Invalidate the current user's sessions and clear cookie.",
)
async def auth_logout(request: Request):
    """Invalidate current user's sessions (other users unaffected)."""
    if is_auth_enabled():
        current_user = get_request_user(request)
        try:
            if current_user is not None:
                user_service.invalidate_user_sessions(int(current_user["id"]))
                user_service.record_audit(
                    "auth.logout",
                    user_id=current_user.get("id"),
                    username=current_user.get("username"),
                    request=request,
                )
            else:
                # 无有效会话时兜底：轮换全局 secret，确保旧 Cookie 不能继续使用
                if not rotate_session_secret():
                    return JSONResponse(
                        status_code=500,
                        content={"error": "internal_error", "message": "Failed to invalidate session"},
                    )
        except Exception as exc:
            logger.error("退出登录失败: %s", exc, exc_info=True)
            return JSONResponse(
                status_code=500,
                content={"error": "internal_error", "message": "Failed to invalidate session"},
            )
    resp = Response(status_code=204)
    resp.delete_cookie(key=COOKIE_NAME, path="/")
    return resp
