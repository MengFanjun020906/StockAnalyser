# -*- coding: utf-8 -*-
"""多用户账号、邀请码与安全审计服务。

职责：
1. `app_users` 的创建、查询、禁用与密码维护
2. 旧版 `.admin_password_hash` 单管理员凭证的一次性迁移
3. 一次性邀请码的签发、核销与吊销
4. 安全审计写入与过期清理（默认保留 90 天）
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import threading
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from src.auth import (
    hash_password,
    legacy_hash_to_encoded,
    mark_legacy_password_hash_migrated,
    needs_rehash,
    read_legacy_password_hash,
    validate_password_policy,
    verify_password_hash,
)
from src.security.secrets_store import decrypt_secret, encrypt_secret, is_secret_store_available
from src.storage import (
    AppInvite,
    AppUser,
    DatabaseManager,
    SecurityAuditLog,
    UserModelSetting,
)

logger = logging.getLogger(__name__)

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")
DEFAULT_ADMIN_USERNAME = "admin"
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
AUDIT_RETENTION_DAYS = 90
INVITE_TTL_HOURS_DEFAULT = 24
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
INVITE_CODE_LENGTH = 16

_bootstrap_lock = threading.Lock()
_bootstrapped = False
_audit_write_counter = 0
_dummy_hash: Optional[str] = None


class UserServiceError(Exception):
    """可直接展示给用户的业务错误。"""

    def __init__(self, message: str, code: str = "invalid_request"):
        super().__init__(message)
        self.message = message
        self.code = code


class AuthenticationError(UserServiceError):
    """登录失败（用户名/密码错误、禁用、锁定）。"""

    def __init__(self, message: str, code: str = "invalid_credentials", locked: bool = False):
        super().__init__(message, code=code)
        self.locked = locked


def _db():
    return DatabaseManager.get_instance().session_scope()


def _get_dummy_hash() -> str:
    """未知用户名时使用，保证校验成本与真实账号一致。"""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password("dummy-password-for-timing-only")
    return _dummy_hash


def normalize_username(username: str) -> str:
    """统一小写并去除首尾空白。"""
    return (username or "").strip().lower()


def validate_username(username: str) -> Optional[str]:
    """返回错误信息；合法返回 None。"""
    value = normalize_username(username)
    if not value:
        return "请输入用户名"
    if len(value) < 3 or len(value) > 32:
        return "用户名长度需为 3-32 位"
    if not USERNAME_PATTERN.match(value):
        return "用户名只能包含小写字母、数字、下划线、点或连字符，且需以字母或数字开头"
    return None


def ensure_auth_bootstrap() -> None:
    """首次运行时把旧版单管理员凭证迁移成 admin 账号，并保证至少有一个管理员。"""
    global _bootstrapped
    if _bootstrapped:
        return
    with _bootstrap_lock:
        if _bootstrapped:
            return

        migrated_legacy = False
        with _db() as db:
            user_count = db.query(AppUser).count()
            if user_count == 0:
                legacy_raw = read_legacy_password_hash()
                encoded = legacy_hash_to_encoded(legacy_raw) if legacy_raw else None
                if encoded:
                    db.add(
                        AppUser(
                            username=DEFAULT_ADMIN_USERNAME,
                            password_hash=encoded,
                            role="admin",
                            is_active=True,
                        )
                    )
                    db.flush()
                    migrated_legacy = True
                    logger.info("已把旧版 .admin_password_hash 迁移为 app_users 中的 admin 账号")

            active_admin_count = (
                db.query(AppUser)
                .filter(AppUser.role == "admin", AppUser.is_active.is_(True))
                .count()
            )
            if active_admin_count == 0:
                candidate = (
                    db.query(AppUser)
                    .filter(AppUser.is_active.is_(True))
                    .order_by(AppUser.id.asc())
                    .first()
                )
                if candidate is not None:
                    candidate.role = "admin"
                    logger.warning("未找到启用的管理员账号，已自动提升用户 %s 为管理员", candidate.username)

        if migrated_legacy:
            mark_legacy_password_hash_migrated()
        _bootstrapped = True


def reset_bootstrap_state() -> None:
    """测试用：允许重新执行初始化。"""
    global _bootstrapped
    with _bootstrap_lock:
        _bootstrapped = False


def admin_user_exists() -> bool:
    ensure_auth_bootstrap()
    with _db() as db:
        return db.query(AppUser).filter(AppUser.role == "admin").count() > 0


def _get_admin(db) -> Optional[AppUser]:
    return (
        db.query(AppUser)
        .filter(AppUser.role == "admin")
        .order_by(AppUser.id.asc())
        .first()
    )


def _serialize_user(user: AppUser) -> Dict[str, Any]:
    return user.to_dict()


def _create_user_row(
    db,
    username: str,
    password: str,
    role: str = "user",
) -> AppUser:
    username_err = validate_username(username)
    if username_err:
        raise UserServiceError(username_err, code="invalid_username")
    password_err = validate_password_policy(password)
    if password_err:
        raise UserServiceError(password_err, code="invalid_password")

    normalized = normalize_username(username)
    exists = db.query(AppUser).filter(AppUser.username == normalized).first()
    if exists is not None:
        raise UserServiceError("用户名已被占用", code="username_taken")

    user = AppUser(
        username=normalized,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def create_initial_admin(username: str = DEFAULT_ADMIN_USERNAME, password: str = "") -> Optional[str]:
    """首次初始化管理员；已存在管理员时返回错误信息。"""
    ensure_auth_bootstrap()
    if admin_user_exists():
        return "已存在管理员账号"
    try:
        with _db() as db:
            _create_user_row(db, username or DEFAULT_ADMIN_USERNAME, password, role="admin")
        return None
    except UserServiceError as exc:
        return exc.message


def create_user(username: str, password: str, role: str = "user") -> Dict[str, Any]:
    """创建用户，返回公开字段。"""
    ensure_auth_bootstrap()
    with _db() as db:
        user = _create_user_row(db, username, password, role=role)
        return _serialize_user(user)


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    if not user_id:
        return None
    with _db() as db:
        user = db.query(AppUser).filter(AppUser.id == int(user_id)).first()
        return _serialize_user(user) if user is not None else None


def list_users(limit: int = 200) -> List[Dict[str, Any]]:
    ensure_auth_bootstrap()
    with _db() as db:
        users = db.query(AppUser).order_by(AppUser.id.asc()).limit(max(1, int(limit))).all()
        return [_serialize_user(user) for user in users]


def set_user_active(user_id: int, active: bool, actor_id: Optional[int] = None) -> Dict[str, Any]:
    ensure_auth_bootstrap()
    with _db() as db:
        user = db.query(AppUser).filter(AppUser.id == int(user_id)).first()
        if user is None:
            raise UserServiceError("用户不存在", code="not_found")
        if not active:
            if user.role == "admin":
                other_admins = (
                    db.query(AppUser)
                    .filter(
                        AppUser.role == "admin",
                        AppUser.id != user.id,
                        AppUser.is_active.is_(True),
                    )
                    .count()
                )
                if other_admins == 0:
                    raise UserServiceError("不能禁用唯一的管理员账号", code="last_admin")
            if actor_id is not None and int(actor_id) == user.id:
                raise UserServiceError("不能禁用当前登录账号", code="self_disable")
        user.is_active = bool(active)
        user.failed_login_count = 0
        user.locked_until = None
        db.flush()
        return _serialize_user(user)


def _verify_user_password(db, user: AppUser, password: str) -> bool:
    ok = verify_password_hash(password, user.password_hash)
    if ok and needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return ok


def authenticate(
    username: str,
    password: str,
    ip: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> Dict[str, Any]:
    """校验账号密码，返回用户公开字段；失败抛 AuthenticationError。"""
    ensure_auth_bootstrap()
    normalized = normalize_username(username)
    if not normalized or not password:
        raise AuthenticationError("请输入用户名和密码")

    payload: Optional[Dict[str, Any]] = None
    failure: Optional[AuthenticationError] = None
    audit_action = "auth.login.failed"
    audit_user_id: Optional[int] = None
    audit_username: Optional[str] = normalized
    audit_detail: Optional[str] = None

    with _db() as db:
        user = db.query(AppUser).filter(AppUser.username == normalized).first()
        now = datetime.now()

        if user is None:
            verify_password_hash(password, _get_dummy_hash())
            audit_detail = "unknown_user"
            failure = AuthenticationError("用户名或密码错误")
        elif not user.is_active:
            audit_user_id = user.id
            audit_username = user.username
            audit_detail = "account_disabled"
            failure = AuthenticationError("账号已被禁用", code="account_disabled")
        elif user.locked_until is not None and user.locked_until > now:
            audit_user_id = user.id
            audit_username = user.username
            audit_detail = "account_locked"
            failure = AuthenticationError(
                f"登录失败次数过多，请于 {LOCKOUT_MINUTES} 分钟后重试",
                code="account_locked",
                locked=True,
            )
        elif not _verify_user_password(db, user, password):
            audit_user_id = user.id
            audit_username = user.username
            user.failed_login_count = int(user.failed_login_count or 0) + 1
            if user.failed_login_count >= MAX_FAILED_LOGINS:
                user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
                user.failed_login_count = 0
                audit_detail = "account_locked"
                failure = AuthenticationError(
                    f"登录失败次数过多，请于 {LOCKOUT_MINUTES} 分钟后重试",
                    code="account_locked",
                    locked=True,
                )
            else:
                audit_detail = "wrong_password"
                failure = AuthenticationError("用户名或密码错误")
            db.flush()
        else:
            user.failed_login_count = 0
            user.locked_until = None
            user.last_login_at = now
            db.flush()
            payload = _serialize_user(user)
            audit_action = "auth.login.success"
            audit_user_id = user.id
            audit_username = user.username

    _write_audit(
        audit_action,
        user_id=audit_user_id,
        username=audit_username,
        ip=ip,
        user_agent=user_agent,
        detail=audit_detail,
    )

    if failure is not None:
        raise failure
    return payload or {}


def invalidate_user_sessions(user_id: int) -> Optional[int]:
    """递增用户的 session epoch，使其已签发的会话立即失效。"""
    if not user_id:
        return None
    with _db() as db:
        user = db.query(AppUser).filter(AppUser.id == int(user_id)).first()
        if user is None:
            return None
        user.session_epoch = int(user.session_epoch or 0) + 1
        db.flush()
        return int(user.session_epoch)


def verify_admin_password(password: str) -> bool:
    """仅校验管理员密码，不产生锁定副作用（用于设置页二次确认）。"""
    ensure_auth_bootstrap()
    if not password:
        return False
    with _db() as db:
        admin = _get_admin(db)
        if admin is None or not admin.is_active:
            return False
        return verify_password_hash(password, admin.password_hash)


def change_password(user_id: Optional[int], current: str, new: str) -> Optional[str]:
    """修改指定用户（默认管理员）的密码，返回错误信息或 None。"""
    ensure_auth_bootstrap()
    password_err = validate_password_policy(new)
    if password_err:
        return password_err

    audit_user: Optional[Tuple[int, str]] = None
    with _db() as db:
        if user_id is None:
            user = _get_admin(db)
        else:
            user = db.query(AppUser).filter(AppUser.id == int(user_id)).first()
        if user is None:
            return "用户不存在"
        if not verify_password_hash(current, user.password_hash):
            return "当前密码错误"
        user.password_hash = hash_password(new)
        user.failed_login_count = 0
        user.locked_until = None
        user.session_epoch = int(user.session_epoch or 0) + 1
        db.flush()
        audit_user = (user.id, user.username)

    if audit_user:
        _write_audit("auth.password.change", user_id=audit_user[0], username=audit_user[1])
    return None


def reset_password(username: str, new: str) -> Optional[str]:
    """管理员密码重置（CLI），返回错误信息或 None。"""
    ensure_auth_bootstrap()
    password_err = validate_password_policy(new)
    if password_err:
        return password_err
    normalized = normalize_username(username or DEFAULT_ADMIN_USERNAME)
    audit_user: Optional[Tuple[int, str]] = None
    with _db() as db:
        user = db.query(AppUser).filter(AppUser.username == normalized).first()
        if user is None and normalized == DEFAULT_ADMIN_USERNAME:
            user = _get_admin(db)
        if user is None:
            return "账号不存在"
        user.password_hash = hash_password(new)
        user.failed_login_count = 0
        user.locked_until = None
        user.session_epoch = int(user.session_epoch or 0) + 1
        db.flush()
        audit_user = (user.id, user.username)
    if audit_user:
        _write_audit("auth.password.reset", user_id=audit_user[0], username=audit_user[1])
    return None


# ---------------------------------------------------------------- 邀请码


def _normalize_invite_code(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


def _invite_hash(code: str) -> str:
    normalized = _normalize_invite_code(code)
    return hashlib.sha256(f"app_invite:{normalized}".encode("utf-8")).hexdigest()


def _generate_invite_code() -> str:
    raw = "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_CODE_LENGTH))
    return "-".join(raw[i:i + 4] for i in range(0, INVITE_CODE_LENGTH, 4))


def create_invite(
    created_by: Optional[int] = None,
    note: Optional[str] = None,
    ttl_hours: int = INVITE_TTL_HOURS_DEFAULT,
    max_uses: int = 1,
) -> Tuple[Dict[str, Any], str]:
    """签发邀请码，返回 (记录, 明文码)。明文仅此一次返回。"""
    code = _generate_invite_code()
    expires_at = datetime.now() + timedelta(hours=max(1, int(ttl_hours or INVITE_TTL_HOURS_DEFAULT)))
    with _db() as db:
        invite = AppInvite(
            code_hash=_invite_hash(code),
            code_hint=code[-4:],
            created_by=created_by,
            max_uses=max(1, int(max_uses or 1)),
            used_count=0,
            expires_at=expires_at,
            note=(note or "").strip()[:128] or None,
        )
        db.add(invite)
        db.flush()
        payload = invite.to_dict()
    _write_audit(
        "admin.invite.create",
        user_id=created_by,
        detail=f"invite_id={payload['id']} expires_at={expires_at.isoformat()}",
    )
    return payload, code


def redeem_invite(code: str) -> Tuple[bool, str]:
    """核销邀请码，返回 (是否成功, 失败原因)。"""
    normalized = _normalize_invite_code(code)
    if not normalized:
        return False, "请输入邀请码"
    code_hash = _invite_hash(code)
    now = datetime.now()
    with _db() as db:
        invite = db.query(AppInvite).filter(AppInvite.code_hash == code_hash).first()
        if invite is None:
            return False, "邀请码无效"
        if invite.revoked_at is not None:
            return False, "邀请码已被吊销"
        if invite.expires_at is not None and invite.expires_at <= now:
            return False, "邀请码已过期"
        if int(invite.used_count or 0) >= int(invite.max_uses or 1):
            return False, "邀请码已被使用"
        updated = (
            db.query(AppInvite)
            .filter(
                AppInvite.id == invite.id,
                AppInvite.used_count < AppInvite.max_uses,
                AppInvite.revoked_at.is_(None),
            )
            .update({AppInvite.used_count: AppInvite.used_count + 1}, synchronize_session=False)
        )
        if not updated:
            return False, "邀请码已被使用"
    return True, ""


def list_invites(limit: int = 100) -> List[Dict[str, Any]]:
    with _db() as db:
        invites = (
            db.query(AppInvite)
            .order_by(AppInvite.id.desc())
            .limit(max(1, int(limit)))
            .all()
        )
        return [invite.to_dict() for invite in invites]


def revoke_invite(invite_id: int, actor_id: Optional[int] = None) -> bool:
    with _db() as db:
        invite = db.query(AppInvite).filter(AppInvite.id == int(invite_id)).first()
        if invite is None:
            return False
        if invite.revoked_at is None:
            invite.revoked_at = datetime.now()
            db.flush()
    _write_audit("admin.invite.revoke", user_id=actor_id, detail=f"invite_id={int(invite_id)}")
    return True


def register_with_invite(
    username: str,
    password: str,
    invite_code: str,
    ip: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> Dict[str, Any]:
    """邀请码注册普通用户。"""
    ensure_auth_bootstrap()
    username_err = validate_username(username)
    if username_err:
        raise UserServiceError(username_err, code="invalid_username")
    password_err = validate_password_policy(password)
    if password_err:
        raise UserServiceError(password_err, code="invalid_password")

    normalized = normalize_username(username)
    with _db() as db:
        if db.query(AppUser).filter(AppUser.username == normalized).first() is not None:
            raise UserServiceError("用户名已被占用", code="username_taken")

    ok, reason = redeem_invite(invite_code)
    if not ok:
        raise UserServiceError(reason, code="invalid_invite")

    with _db() as db:
        user = _create_user_row(db, normalized, password, role="user")
        payload = _serialize_user(user)

    _write_audit(
        "auth.register",
        user_id=payload["id"],
        username=payload["username"],
        ip=ip,
        user_agent=user_agent,
        detail="invite",
    )
    return payload


# ---------------------------------------------------------------- 审计


def _client_ip(request: Any) -> Optional[str]:
    if request is None:
        return None
    try:
        from src.auth import get_client_ip
        return get_client_ip(request)
    except Exception:
        return None


def _user_agent(request: Any) -> Optional[str]:
    if request is None:
        return None
    try:
        return (request.headers.get("user-agent") or "")[:255] or None
    except Exception:
        return None


def record_audit(
    action: str,
    *,
    user_id: Optional[int] = None,
    username: Optional[str] = None,
    request: Any = None,
    detail: Optional[str] = None,
) -> None:
    """记录安全审计（失败不影响主流程）。"""
    _write_audit(
        action,
        user_id=user_id,
        username=username,
        ip=_client_ip(request),
        user_agent=_user_agent(request),
        detail=detail,
    )


def _write_audit(
    action: str,
    *,
    user_id: Optional[int] = None,
    username: Optional[str] = None,
    ip: Optional[str] = None,
    user_agent: Optional[str] = None,
    detail: Optional[str] = None,
) -> None:
    global _audit_write_counter
    try:
        with _db() as db:
            db.add(
                SecurityAuditLog(
                    user_id=user_id,
                    username=username,
                    action=action[:48],
                    ip=(ip or "")[:64] or None,
                    user_agent=(user_agent or "")[:255] or None,
                    detail=(detail or "")[:2000] or None,
                )
            )
        _audit_write_counter += 1
        if _audit_write_counter % 100 == 0:
            purge_old_audit_logs()
    except Exception as exc:
        logger.warning("写入安全审计失败: %s", exc)


def purge_old_audit_logs(days: int = AUDIT_RETENTION_DAYS) -> int:
    """删除超过保留期的审计日志，返回删除条数。"""
    cutoff = datetime.now() - timedelta(days=max(1, int(days)))
    try:
        with _db() as db:
            deleted = (
                db.query(SecurityAuditLog)
                .filter(SecurityAuditLog.created_at < cutoff)
                .delete(synchronize_session=False)
            )
            return int(deleted or 0)
    except Exception as exc:
        logger.warning("清理安全审计日志失败: %s", exc)
        return 0


def count_audit_actions_today(user_id: Optional[int], action: str) -> int:
    """统计某用户当天（本地时区）指定审计动作的次数，用于每日配额。"""
    if user_id is None:
        return 0
    start_of_day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        with _db() as db:
            return int(
                db.query(SecurityAuditLog)
                .filter(
                    SecurityAuditLog.user_id == int(user_id),
                    SecurityAuditLog.action == action,
                    SecurityAuditLog.created_at >= start_of_day,
                )
                .count()
            )
    except Exception as exc:
        logger.warning("统计当日审计动作失败: %s", exc)
        return 0


# ============================================================
# 用户级模型配置（API Key 加密存储，接口只返回掩码）
# ============================================================

MODEL_SETTINGS_MASK = "******"
MODEL_NAME_MAX_LENGTH = 128
API_BASE_MAX_LENGTH = 255
API_KEY_MIN_LENGTH = 8
API_KEY_MAX_LENGTH = 512


def _key_hint(plaintext: str) -> str:
    """只保留末 4 位用于展示，其余全部掩码。"""
    value = (plaintext or "").strip()
    if len(value) < API_KEY_MIN_LENGTH:
        return MODEL_SETTINGS_MASK
    return f"{MODEL_SETTINGS_MASK}{value[-4:]}"


def _serialize_model_settings(row: Optional[UserModelSetting]) -> Dict[str, Any]:
    if row is None:
        return {
            "configured": False,
            "provider": "",
            "model": "",
            "apiBase": "",
            "apiKeyMasked": "",
            "updatedAt": None,
        }
    configured = bool(row.api_key_cipher)
    return {
        "configured": configured,
        "provider": row.provider or "",
        "model": row.model or "",
        "apiBase": row.api_base_url or "",
        "apiKeyMasked": (row.key_hint or MODEL_SETTINGS_MASK) if configured else "",
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
    }


def get_model_settings(user_id: Optional[int]) -> Dict[str, Any]:
    """读取用户模型配置（掩码，不含明文 Key）。"""
    if not user_id:
        return _serialize_model_settings(None)
    with _db() as db:
        row = db.query(UserModelSetting).filter(UserModelSetting.user_id == int(user_id)).first()
        return _serialize_model_settings(row)


def get_model_settings_secret(user_id: Optional[int]) -> Optional[Dict[str, str]]:
    """仅供服务端运行时使用：解密出明文 Key，接口层不得调用。"""
    if not user_id:
        return None
    with _db() as db:
        row = db.query(UserModelSetting).filter(UserModelSetting.user_id == int(user_id)).first()
        if row is None or not row.api_key_cipher:
            return None
        api_key = decrypt_secret(row.api_key_cipher)
        if not api_key:
            return None
        return {
            "provider": row.provider or "",
            "model": row.model or "",
            "api_base": row.api_base_url or "",
            "api_key": api_key,
        }


def _validate_api_base(api_base: Optional[str]) -> str:
    value = (api_base or "").strip()
    if not value:
        return ""
    if not value.lower().startswith(("http://", "https://")):
        raise UserServiceError("API Base 需以 http:// 或 https:// 开头", code="invalid_api_base")
    if any(ch.isspace() for ch in value) or len(value) > API_BASE_MAX_LENGTH:
        raise UserServiceError("API Base 格式不合法", code="invalid_api_base")
    return value


def _validate_model_identity(provider: str, model: str) -> None:
    from src.agent.llm_runtime import build_litellm_model

    if not (provider or "").strip():
        raise UserServiceError("请选择模型提供方", code="invalid_provider")
    if not (model or "").strip():
        raise UserServiceError("请填写模型名称", code="invalid_model")
    if len((model or "").strip()) > MODEL_NAME_MAX_LENGTH:
        raise UserServiceError("模型名称过长", code="invalid_model")
    try:
        build_litellm_model(provider, model)
    except ValueError as exc:
        raise UserServiceError(str(exc), code="invalid_model") from exc


def update_model_settings(
    user_id: int,
    *,
    provider: str,
    model: str,
    api_base: Optional[str] = None,
    api_key: Optional[str] = None,
    clear_api_key: bool = False,
) -> Dict[str, Any]:
    """保存用户模型配置；``api_key`` 为空表示保留原 Key。"""
    if not user_id:
        raise UserServiceError("未登录", code="unauthorized")
    _validate_model_identity(provider, model)
    base_url = _validate_api_base(api_base)

    plaintext = (api_key or "").strip()
    if plaintext and not (API_KEY_MIN_LENGTH <= len(plaintext) <= API_KEY_MAX_LENGTH):
        raise UserServiceError("API Key 长度不合法", code="invalid_api_key")

    with _db() as db:
        row = db.query(UserModelSetting).filter(UserModelSetting.user_id == int(user_id)).first()
        if row is None:
            row = UserModelSetting(user_id=int(user_id))
            db.add(row)
        row.provider = (provider or "").strip().lower()
        row.model = (model or "").strip()
        row.api_base_url = base_url or None

        if clear_api_key:
            row.api_key_cipher = None
            row.key_hint = None
        elif plaintext:
            if not is_secret_store_available():
                raise UserServiceError(
                    "服务端未配置 APP_SECRET_KEY，暂时无法保存 API Key",
                    code="secret_store_unavailable",
                )
            cipher = encrypt_secret(plaintext)
            if not cipher:
                raise UserServiceError("API Key 加密失败，请稍后重试", code="secret_store_unavailable")
            row.api_key_cipher = cipher
            row.key_hint = _key_hint(plaintext)
        db.flush()
        return _serialize_model_settings(row)


def clear_model_settings(user_id: int) -> bool:
    """删除用户模型配置（含 Key）。"""
    if not user_id:
        return False
    with _db() as db:
        deleted = (
            db.query(UserModelSetting)
            .filter(UserModelSetting.user_id == int(user_id))
            .delete(synchronize_session=False)
        )
        return bool(deleted)

