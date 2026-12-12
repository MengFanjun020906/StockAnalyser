# -*- coding: utf-8 -*-
"""
Web 认证基础模块。

职责：
1. 密码哈希（PBKDF2-SHA256，迭代次数写入哈希串，支持平滑升级）
2. 会话 Cookie 签名与校验（`user_id.nonce.ts.signature`）
3. 登录限流（IP + 用户名双维度，内存滑动窗口）
4. 认证开关与 session secret 管理

账号数据、邀请码与审计日志存放在数据库，由 `src.services.user_service` 维护。
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import hmac
import logging
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

from dotenv import dotenv_values

logger = logging.getLogger(__name__)

COOKIE_NAME = "dsa_session"
HASH_SCHEME = "pbkdf2_sha256"
PBKDF2_ITERATIONS = 210_000
LEGACY_PBKDF2_ITERATIONS = 100_000
RATE_LIMIT_WINDOW_SEC = 300
RATE_LIMIT_MAX_FAILURES = 5
SESSION_MAX_AGE_HOURS_DEFAULT = 24
MIN_PASSWORD_LEN = 10

# Lazy-loaded state
_auth_enabled: Optional[bool] = None
_session_secret: Optional[bytes] = None
# 旧版单管理员凭证缓存（仅用于迁移到 app_users）
_password_hash_salt: Optional[bytes] = None
_password_hash_stored: Optional[bytes] = None
_rate_limit: dict[str, Tuple[int, float]] = {}
_rate_limit_lock = None


def _get_lock():
    """Lazy init threading lock for rate limit dict."""
    global _rate_limit_lock
    if _rate_limit_lock is None:
        import threading
        _rate_limit_lock = threading.Lock()
    return _rate_limit_lock


def _ensure_env_loaded() -> None:
    """Ensure .env is loaded before reading config."""
    from src.config import setup_env
    setup_env()


def _get_data_dir() -> Path:
    """Return DATA_DIR as parent of DATABASE_PATH."""
    db_path = os.getenv("DATABASE_PATH", "./data/stock_analysis.db")
    return Path(db_path).resolve().parent


def _get_credential_path() -> Path:
    """Path to legacy stored password hash file."""
    return _get_data_dir() / ".admin_password_hash"


def _is_auth_enabled_from_env() -> bool:
    """Read ADMIN_AUTH_ENABLED from .env file."""
    _ensure_env_loaded()
    env_file = os.getenv("ENV_FILE")
    env_path = Path(env_file) if env_file else Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return False
    values = dotenv_values(env_path)
    val = (values.get("ADMIN_AUTH_ENABLED") or "").strip().lower()
    return val in ("true", "1", "yes")


def is_registration_allowed() -> bool:
    """邀请码注册开关（默认关闭；P1 完成用户级隔离后按需开启）。"""
    _ensure_env_loaded()
    val = (os.getenv("ALLOW_REGISTRATION") or "false").strip().lower()
    return val in ("true", "1", "yes")


def rotate_session_secret() -> bool:
    """Rotate the session signing secret to invalidate all active sessions."""
    global _session_secret
    data_dir = _get_data_dir()
    secret_path = data_dir / ".session_secret"
    data_dir.mkdir(parents=True, exist_ok=True)
    new_secret = secrets.token_bytes(32)
    try:
        tmp_path = secret_path.with_suffix(".tmp")
        tmp_path.write_bytes(new_secret)
        tmp_path.chmod(0o600)
        tmp_path.replace(secret_path)
        _session_secret = new_secret
        logger.info("Session secret rotated successfully")
        return True
    except OSError as e:
        logger.error("Failed to rotate .session_secret: %s", e)
        return False


def _load_session_secret() -> Optional[bytes]:
    """Load or create session secret."""
    global _session_secret
    if _session_secret is not None:
        return _session_secret

    data_dir = _get_data_dir()
    secret_path = data_dir / ".session_secret"

    try:
        if secret_path.exists():
            _session_secret = secret_path.read_bytes()
            if len(_session_secret) != 32:
                logger.warning("Invalid .session_secret length, regenerating")
                _session_secret = None
                if rotate_session_secret():
                    return _session_secret
                return None
            return _session_secret

        data_dir.mkdir(parents=True, exist_ok=True)
        new_secret = secrets.token_bytes(32)
        try:
            with open(secret_path, "xb") as f:
                f.write(new_secret)
            secret_path.chmod(0o600)
        except FileExistsError:
            _session_secret = secret_path.read_bytes()
        else:
            _session_secret = new_secret
        return _session_secret
    except OSError as e:
        logger.error("Failed to create or read .session_secret: %s", e)
        return None


def _parse_password_hash(value: str) -> Optional[Tuple[bytes, bytes]]:
    """Parse legacy `salt_b64:hash_b64`. Returns (salt, hash) or None."""
    if not value or ":" not in value:
        return None
    parts = value.strip().split(":", 1)
    if len(parts) != 2:
        return None
    try:
        salt_b64, hash_b64 = parts[0].strip(), parts[1].strip()
        salt = base64.standard_b64decode(salt_b64)
        stored_hash = base64.standard_b64decode(hash_b64)
        if salt and stored_hash:
            return (salt, stored_hash)
    except (ValueError, TypeError):
        pass
    return None


def _verify_password_hash(
    submitted: str,
    salt: bytes,
    stored_hash: bytes,
    iterations: int = PBKDF2_ITERATIONS,
) -> bool:
    """Verify submitted password against stored pbkdf2 hash."""
    computed = hashlib.pbkdf2_hmac(
        "sha256",
        submitted.encode("utf-8"),
        salt=salt,
        iterations=iterations,
    )
    return hmac.compare_digest(computed, stored_hash)


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    """生成带迭代次数的密码哈希串：pbkdf2_sha256$iterations$salt$hash。"""
    salt = secrets.token_bytes(32)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt=salt,
        iterations=iterations,
    )
    salt_b64 = base64.standard_b64encode(salt).decode("ascii")
    hash_b64 = base64.standard_b64encode(derived).decode("ascii")
    return f"{HASH_SCHEME}${iterations}${salt_b64}${hash_b64}"


def parse_password_hash(encoded: str) -> Optional[Tuple[int, bytes, bytes]]:
    """解析哈希串，返回 (iterations, salt, hash)；兼容旧版 salt:hash（100k）。"""
    value = (encoded or "").strip()
    if not value:
        return None
    if value.startswith(f"{HASH_SCHEME}$"):
        parts = value.split("$")
        if len(parts) != 4:
            return None
        try:
            iterations = int(parts[1])
            salt = base64.standard_b64decode(parts[2])
            stored_hash = base64.standard_b64decode(parts[3])
        except (ValueError, TypeError):
            return None
        if iterations <= 0 or not salt or not stored_hash:
            return None
        return (iterations, salt, stored_hash)
    legacy = _parse_password_hash(value)
    if legacy is None:
        return None
    return (LEGACY_PBKDF2_ITERATIONS, legacy[0], legacy[1])


def verify_password_hash(password: str, encoded: str) -> bool:
    """校验密码与哈希串是否匹配。"""
    parsed = parse_password_hash(encoded)
    if parsed is None:
        return False
    iterations, salt, stored_hash = parsed
    return _verify_password_hash(password, salt, stored_hash, iterations=iterations)


def needs_rehash(encoded: str) -> bool:
    """迭代次数低于当前策略时需要重新哈希。"""
    parsed = parse_password_hash(encoded)
    if parsed is None:
        return True
    return parsed[0] < PBKDF2_ITERATIONS


def legacy_hash_to_encoded(raw: str) -> Optional[str]:
    """把旧版 `salt:hash` 转成带迭代次数的哈希串。"""
    parsed = _parse_password_hash(raw)
    if parsed is None:
        return None
    salt, stored_hash = parsed
    salt_b64 = base64.standard_b64encode(salt).decode("ascii")
    hash_b64 = base64.standard_b64encode(stored_hash).decode("ascii")
    return f"{HASH_SCHEME}${LEGACY_PBKDF2_ITERATIONS}${salt_b64}${hash_b64}"


def _load_credential_from_file() -> bool:
    """Load credential from file into module globals. Returns True if loaded."""
    global _password_hash_salt, _password_hash_stored

    path = _get_credential_path()
    if not path.exists():
        _password_hash_salt = None
        _password_hash_stored = None
        return False

    try:
        raw = path.read_text().strip()
        parsed = _parse_password_hash(raw)
        if parsed is None:
            logger.warning("Invalid .admin_password_hash format, ignoring")
            return False
        _password_hash_salt, _password_hash_stored = parsed
        return True
    except OSError as e:
        logger.error("Failed to read credential file: %s", e)
        return False


def read_legacy_password_hash() -> Optional[str]:
    """读取旧版单管理员凭证（未迁移时返回哈希串）。"""
    if not _load_credential_from_file():
        return None
    path = _get_credential_path()
    try:
        return path.read_text().strip()
    except OSError:
        return None


def mark_legacy_password_hash_migrated() -> None:
    """迁移完成后改名，避免重复导入。"""
    global _password_hash_salt, _password_hash_stored
    path = _get_credential_path()
    if not path.exists():
        return
    try:
        path.replace(path.with_suffix(".migrated"))
    except OSError as e:
        logger.warning("Failed to rename legacy credential file: %s", e)
    _password_hash_salt = None
    _password_hash_stored = None


def refresh_auth_state() -> None:
    """Reload auth-related state from disk and env."""
    global _auth_enabled, _session_secret
    _auth_enabled = None
    _session_secret = None
    _load_credential_from_file()


def is_auth_enabled() -> bool:
    """Return whether admin authentication is enabled (ADMIN_AUTH_ENABLED=true)."""
    global _auth_enabled
    if _auth_enabled is not None:
        return _auth_enabled
    _auth_enabled = _is_auth_enabled_from_env()
    return _auth_enabled


def has_stored_password() -> bool:
    """Return whether an admin account exists in the database."""
    from src.services import user_service
    return user_service.admin_user_exists()


def verify_stored_password(password: str) -> bool:
    """Verify password against the admin credential even when auth is disabled."""
    from src.services import user_service
    return user_service.verify_admin_password(password)


def is_password_set() -> bool:
    """Return whether the admin account has been initialized."""
    if not is_auth_enabled():
        return False
    return has_stored_password()


def is_password_changeable() -> bool:
    """Return whether password can be changed via web/CLI (always True when auth enabled)."""
    return is_auth_enabled()


def _get_session_secret() -> Optional[bytes]:
    """Return session signing secret."""
    if not is_auth_enabled():
        return None
    return _load_session_secret()


def _validate_password(pwd: str) -> Optional[str]:
    """Return error message if invalid, None if valid."""
    if not pwd or not pwd.strip():
        return "密码不能为空"
    if len(pwd) < MIN_PASSWORD_LEN:
        return f"密码至少 {MIN_PASSWORD_LEN} 位"
    if len(pwd) > 128:
        return "密码过长（最多 128 位）"
    if pwd.strip() != pwd:
        return "密码首尾不能包含空格"
    return None


def validate_password_policy(pwd: str) -> Optional[str]:
    """公开的密码策略校验。"""
    return _validate_password(pwd)


def set_initial_password(password: str, username: str = "admin") -> Optional[str]:
    """
    首次初始化管理员账号。已存在管理员时返回错误信息。
    """
    err = _validate_password(password)
    if err:
        return err
    from src.services import user_service
    return user_service.create_initial_admin(username=username, password=password)


def verify_password(password: str) -> bool:
    """Verify password against the admin credential. Constant-time where applicable."""
    if not is_auth_enabled():
        return True
    return verify_stored_password(password)


def change_password(current: str, new: str, user_id: Optional[int] = None) -> Optional[str]:
    """修改密码（默认管理员），返回错误信息或 None。"""
    if not is_auth_enabled():
        return "认证功能未启用"

    if not current or not current.strip():
        return "请输入当前密码"

    err = _validate_password(new)
    if err:
        return err

    from src.services import user_service
    return user_service.change_password(user_id=user_id, current=current, new=new)


def overwrite_password(new_password: str, username: str = "admin") -> Optional[str]:
    """CLI 重置密码，不校验当前密码。"""
    if not is_auth_enabled():
        return "认证功能未启用"
    err = _validate_password(new_password)
    if err:
        return err
    from src.services import user_service
    return user_service.reset_password(username=username, new=new_password)


def create_session(user_id: int, session_epoch: int = 0) -> str:
    """Create a signed session payload. Format: user_id.epoch.nonce.ts.signature."""
    secret = _get_session_secret()
    if not secret or user_id is None:
        return ""
    nonce = secrets.token_urlsafe(32)
    ts = str(int(time.time()))
    payload = f"{int(user_id)}.{int(session_epoch)}.{nonce}.{ts}"
    sig = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def get_session_claims(value: str) -> Optional[Tuple[int, int]]:
    """校验会话签名与过期时间，返回 (user_id, session_epoch)；无效返回 None。"""
    secret = _get_session_secret()
    if not secret or not value:
        return None
    parts = value.split(".")
    if len(parts) != 5:
        return None
    user_id_str, epoch_str, nonce, ts_str, sig = parts
    payload = f"{user_id_str}.{epoch_str}.{nonce}.{ts_str}"
    expected = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        user_id = int(user_id_str)
        session_epoch = int(epoch_str)
        ts = int(ts_str)
    except ValueError:
        return None
    if user_id <= 0 or session_epoch < 0:
        return None
    try:
        max_age_hours = int(os.getenv("ADMIN_SESSION_MAX_AGE_HOURS", str(SESSION_MAX_AGE_HOURS_DEFAULT)))
    except ValueError:
        max_age_hours = SESSION_MAX_AGE_HOURS_DEFAULT
    if time.time() - ts > max_age_hours * 3600:
        return None
    return (user_id, session_epoch)


def get_session_user_id(value: str) -> Optional[int]:
    """校验会话签名与过期时间，返回 user_id；无效返回 None。"""
    claims = get_session_claims(value)
    return claims[0] if claims else None


def verify_session(value: str) -> bool:
    """Verify session cookie and check expiry."""
    return get_session_claims(value) is not None


def get_client_ip(request) -> str:
    """Get client IP, respecting TRUST_X_FORWARDED_FOR.

    When behind a single trusted reverse proxy, the proxy appends the real
    client IP as the rightmost entry in X-Forwarded-For.  We use [-1] instead
    of [0] so that an attacker cannot spoof an arbitrary leftmost value to
    rotate rate-limit buckets and bypass brute-force protection.
    """
    if os.getenv("TRUST_X_FORWARDED_FOR", "false").lower() == "true":
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    if request.client:
        return request.client.host or "127.0.0.1"
    return "127.0.0.1"


def _normalize_rate_key(key: str) -> str:
    """允许调用方传裸 IP，也允许显式 `ip:` / `user:` 前缀。"""
    raw = (key or "").strip().lower()
    if not raw:
        return "ip:unknown"
    return raw if ":" in raw else f"ip:{raw}"


def check_rate_limit(key: str) -> bool:
    """Return True if under limit, False if rate limited."""
    rate_key = _normalize_rate_key(key)
    lock = _get_lock()
    now = time.time()
    with lock:
        expired_keys = [k for k, (_, ts) in _rate_limit.items() if now - ts > RATE_LIMIT_WINDOW_SEC]
        for k in expired_keys:
            del _rate_limit[k]
        if rate_key in _rate_limit:
            count, first_ts = _rate_limit[rate_key]
            if count >= RATE_LIMIT_MAX_FAILURES:
                return False
        return True


def record_login_failure(key: str) -> None:
    """Record a failed login attempt for rate limiting."""
    rate_key = _normalize_rate_key(key)
    lock = _get_lock()
    now = time.time()
    with lock:
        if rate_key in _rate_limit:
            count, first_ts = _rate_limit[rate_key]
            if now - first_ts > RATE_LIMIT_WINDOW_SEC:
                _rate_limit[rate_key] = (1, now)
            else:
                _rate_limit[rate_key] = (count + 1, first_ts)
        else:
            _rate_limit[rate_key] = (1, now)


def clear_rate_limit(key: str) -> None:
    """Clear rate limit for a key after successful login."""
    rate_key = _normalize_rate_key(key)
    lock = _get_lock()
    with lock:
        _rate_limit.pop(rate_key, None)


def reset_rate_limit_state() -> None:
    """清空内存限流状态（测试用）。"""
    lock = _get_lock()
    with lock:
        _rate_limit.clear()


def reset_password_cli() -> int:
    """Interactive CLI to reset password. Returns exit code."""
    _ensure_env_loaded()
    if not _is_auth_enabled_from_env():
        print("Error: Auth is not enabled. Set ADMIN_AUTH_ENABLED=true in .env", file=sys.stderr)
        return 1

    print("Enter new admin password (will not echo):", end=" ")
    pwd = getpass.getpass("")
    err = _validate_password(pwd)
    if err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    print("Confirm new password:", end=" ")
    pwd2 = getpass.getpass("")
    if pwd != pwd2:
        print("Error: Passwords do not match", file=sys.stderr)
        return 1

    err = overwrite_password(pwd)
    if err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    print("Password has been reset successfully.")
    return 0


def _main() -> int:
    """CLI entry: reset_password subcommand."""
    if len(sys.argv) > 1 and sys.argv[1] == "reset_password":
        return reset_password_cli()
    print("Usage: python -m src.auth reset_password", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(_main())
