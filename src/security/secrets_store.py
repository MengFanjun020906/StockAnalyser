# -*- coding: utf-8 -*-
"""应用级密钥存储：用户 API Key 的对称加密与脱敏。

密钥来源优先级：
1. 环境变量 ``APP_SECRET_KEY``（Fernet key，适合容器/托管环境）
2. ``DATA_DIR/.app_secret_key``（首次使用时生成，权限 0600）

只允许在服务端解密；接口与日志一律输出掩码。
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

APP_SECRET_KEY_ENV = "APP_SECRET_KEY"
APP_SECRET_KEY_FILENAME = ".app_secret_key"
CIPHER_PREFIX = "fernet:"
MASK_TEXT = "******"

_secret_key: Optional[bytes] = None
_secret_key_lock = threading.Lock()


def _get_data_dir() -> Path:
    """返回数据目录（与数据库文件同目录）。"""
    db_path = os.getenv("DATABASE_PATH", "./data/stock_analysis.db")
    return Path(db_path).resolve().parent


def _get_secret_key_path() -> Path:
    return _get_data_dir() / APP_SECRET_KEY_FILENAME


def _read_key_from_env() -> Optional[bytes]:
    raw = (os.getenv(APP_SECRET_KEY_ENV) or "").strip()
    return raw.encode("ascii") if raw else None


def _read_or_create_key_file() -> Optional[bytes]:
    """读取密钥文件，不存在则生成（原子写入 + 0600）。"""
    path = _get_secret_key_path()
    try:
        if path.exists():
            key = path.read_bytes().strip()
            if key:
                return key
            logger.warning("%s 为空，将重新生成", APP_SECRET_KEY_FILENAME)
        path.parent.mkdir(parents=True, exist_ok=True)
        key = Fernet.generate_key()
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_bytes(key)
        tmp_path.chmod(0o600)
        tmp_path.replace(path)
        return key
    except OSError as exc:
        logger.error("无法读取或创建 %s: %s", APP_SECRET_KEY_FILENAME, exc)
        return None


def _load_secret_key() -> Optional[bytes]:
    global _secret_key
    if _secret_key is not None:
        return _secret_key
    with _secret_key_lock:
        if _secret_key is not None:
            return _secret_key
        key = _read_key_from_env()
        source = "env"
        if key is None:
            key = _read_or_create_key_file()
            source = "file"
        if key is None:
            return None
        try:
            Fernet(key)
        except (ValueError, TypeError):
            logger.error("APP_SECRET_KEY 不是合法的 Fernet key（来源：%s）", source)
            return None
        _secret_key = key
        return _secret_key


def reset_secret_key_cache() -> None:
    """测试或密钥轮换后清理内存缓存。"""
    global _secret_key
    with _secret_key_lock:
        _secret_key = None


def is_secret_store_available() -> bool:
    """加密存储是否可用（密钥可加载且格式合法）。"""
    return _load_secret_key() is not None


def encrypt_secret(plaintext: str) -> Optional[str]:
    """加密明文；密钥不可用时返回 None。"""
    if plaintext is None or plaintext == "":
        return None
    key = _load_secret_key()
    if key is None:
        return None
    token = Fernet(key).encrypt(plaintext.encode("utf-8")).decode("ascii")
    return f"{CIPHER_PREFIX}{token}"


def decrypt_secret(cipher_text: str) -> Optional[str]:
    """解密；格式不合法、密钥不匹配或已轮换时返回 None。"""
    if not cipher_text:
        return None
    token = cipher_text[len(CIPHER_PREFIX):] if cipher_text.startswith(CIPHER_PREFIX) else cipher_text
    key = _load_secret_key()
    if key is None:
        return None
    try:
        return Fernet(key).decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        logger.warning("用户密钥解密失败（可能已轮换 APP_SECRET_KEY）")
        return None


def mask_secret(plaintext: Optional[str]) -> str:
    """生成可展示的掩码：保留前 4 后 4，过短则全掩码。"""
    value = (plaintext or "").strip()
    if not value:
        return ""
    if len(value) <= 8:
        return MASK_TEXT
    return f"{value[:4]}{MASK_TEXT}{value[-4:]}"
